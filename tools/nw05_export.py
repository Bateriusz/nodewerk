#!/usr/bin/env python3
"""NW-05 capability-profile export, size attribution, and player embedding.

The exporter consumes the existing NW-02 graph and NW-03 `.nwp` v1 package
pipeline.  It does not define a second package format, runtime graph parser, or
portable physical-resource layout.

One artifact is produced per requested capability profile.  Every artifact is
keyed by the stable profile ID, the canonical requirements digest, and the exact
emitted requirements.  The common artifact never includes optional profile
code, shaders, dependencies, or budget accounting.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from os import environ as _process_environ
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import nw03_compiler as nw03
import nw03_oracle as oracle
import nwp_package as nwp
import nw05_optimizer as optimizer
import nw05_schedule as schedule
import nw06_export
import dependency_check
import audio_song


EXPORT_FORMAT = "nw05-export-report"
EXPORT_VERSION = 1
COMMON_PROFILE_ID = nwp.COMMON_PROFILE_ID
COMMON_REQUIREMENTS_DIGEST = nwp.COMMON_REQUIREMENTS_DIGEST
EMBED_MAGIC = b"NWEMB1\x00\x00"
EMBED_VERSION = 1
EMBED_FOOTER = struct.Struct("<8sIQQ32s32s")
EMBED_FOOTER_SIZE = EMBED_FOOTER.size
# A compiler-owned, read-only record. A zero value is never executable
# manifest evidence. Finalization replaces exactly the middle uint64.
MANIFEST_BINDING_HEAD = 0x4E574D42494E4431
MANIFEST_BINDING_TAIL = 0xB1A8B2BDB6B1BBCE
MANIFEST_BINDING_RECORD = struct.Struct("<QQQ")
MANIFEST_BINDING_PLACEHOLDER = MANIFEST_BINDING_RECORD.pack(
    MANIFEST_BINDING_HEAD, 0, MANIFEST_BINDING_TAIL)

DEFAULT_BYTE_CEILING = 48 * 1024 * 1024
DEFAULT_MEMORY_BUDGET = 256 * 1024 * 1024
NATIVE_FILM_MEMORY_BUDGET = 512 * 1024 * 1024
NATIVE_UHD_MEMORY_BUDGET = 2 * 1024 * 1024 * 1024
REPO_ROOT = Path(__file__).resolve().parent.parent

# Render-target dimension settings.  These are intentionally separate from the
# procedural material texture dimensions: NW-06 sizes its proof from the
# material texture, while NW-07 opts into a presentation surface whose size is
# independent of that texture.  The names are contract keys, not heuristics;
# renaming or merging them requires updating the canonical graph, the frozen
# NW-07 configuration, and the dimension-precedence tests.
NW07_OUTPUT_WIDTH_SETTING = "nw07_output_width"
NW07_OUTPUT_HEIGHT_SETTING = "nw07_output_height"
NW07_DEFAULT_OUTPUT_WIDTH = 1920
NW07_DEFAULT_OUTPUT_HEIGHT = 1080
NW05_OUTPUT_WIDTH_SETTING = "nw05_output_width"
NW05_OUTPUT_HEIGHT_SETTING = "nw05_output_height"
NW05_DEFAULT_OUTPUT_WIDTH = 256
NW05_DEFAULT_OUTPUT_HEIGHT = 256


def _graph_image_oracle_sha256(document: nw03.GraphDocument) -> str:
    """CPU oracle digest of the graph-derived procedural image expression."""
    try:
        generated, diagnostics = nw03.lower_to_fused_hlsl(document)
        if diagnostics or not generated:
            return ""
        digest = hashlib.sha256()
        for shader in sorted(generated, key=lambda item: item.specialization_id):
            expression = oracle.parse_expression(shader.root_expression)
            digest.update(shader.specialization_id.encode("utf-8"))
            for y in range(16):
                for x in range(16):
                    value = oracle.evaluate(
                        expression,
                        variables={
                            "uv": (x / 16.0, y / 16.0),
                            "time": 0.0,
                            "seed": 0.0,
                        },
                        float32=True,
                    )
                    components = (
                        value if isinstance(value, tuple) else (value,)
                    )
                    digest.update(
                        struct.pack("<" + "f" * len(components), *components)
                    )
        return "sha256:v1:" + digest.hexdigest()
    except (oracle.ExpressionError, nw03.CompilerError, TypeError, ValueError):
        # The GPU compiler may support operations outside the CPU oracle's
        # vocabulary.  That is unavailable evidence, not an export failure.
        return ""

KNOWN_PROFILES: dict[str, str] = {
    nwp.COMMON_PROFILE_ID: nwp.COMMON_REQUIREMENTS_DIGEST,
}
KNOWN_PROFILES.update(optimizer.OPTIONAL_PROFILES)


class ExportError(RuntimeError):
    """Raised when an export fails closed."""

    def __init__(
        self,
        message: str,
        diagnostics: Sequence[dict[str, Any]] | None = None,
        *,
        dependency_path: Sequence[str] = (),
        rejected_size: Mapping[str, Any] | None = None,
    ):
        super().__init__(message)
        self.diagnostics = list(diagnostics or [])
        self.dependency_path = list(dependency_path)
        self.rejected_size = rejected_size


@dataclass(frozen=True)
class ExportSettings:
    byte_ceiling: int | None = DEFAULT_BYTE_CEILING
    memory_budget: int | None = None  # auto: resolve from reachable production profile
    quantization_tolerance: float | None = None
    target_profile: str = nwp.COMMON_PROFILE_ID
    requirements_digest: str = nwp.COMMON_REQUIREMENTS_DIGEST
    optional_profiles: tuple[str, ...] = ()
    generation_overrides: tuple[tuple[str, str], ...] = ()
    bake_overrides: tuple[tuple[str, str], ...] = ()
    frames_in_flight: int = 2
    player_template: str = ""
    # Empty means "inherit the player template's CMake build directory".
    # NW-07 clean-directory reproducibility sets an independent empty root.
    specialized_build_root: str = ""
    # DXGI Present sync interval frozen by the production configuration.
    present_sync_interval: int = 1
    # NW-07 freezes the exact embedded package hash into the generated main.
    # This permits the native release build to omit the second, redundant
    # semantic-validation pass after the bounded .nwp decoder accepted those
    # exact bytes. Generic NW-05 exports keep the full runtime validator.
    frozen_embedded_specialization: bool = False
    allow_optional_profiles: bool = False
    include_optional_artifacts: bool = True
    fusion_enabled: bool = True
    fusion_max_nodes: int = optimizer.DEFAULT_FUSION_MAX_NODES
    fusion_max_expression_bytes: int = optimizer.DEFAULT_FUSION_MAX_EXPRESSION_BYTES
    packaged_checkpoint_ticks: tuple[int, ...] = ()
    audio_song_path: str = ""
    film_inline_ray_payload_dir: str = ""
    reconstruction_mode: str = "native"
    streamline_include_dir: str = ""

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "byte_ceiling": self.byte_ceiling,
            "memory_budget": self.memory_budget,
            "quantization_tolerance": self.quantization_tolerance,
            "target_profile": self.target_profile,
            "requirements_digest": self.requirements_digest,
            "optional_profiles": list(self.optional_profiles),
            "generation_overrides": dict(self.generation_overrides),
            "bake_overrides": dict(self.bake_overrides),
            "frames_in_flight": self.frames_in_flight,
            "player_template": self.player_template,
            "specialized_build_root": self.specialized_build_root,
            "present_sync_interval": self.present_sync_interval,
            "frozen_embedded_specialization": self.frozen_embedded_specialization,
            "allow_optional_profiles": self.allow_optional_profiles,
            "include_optional_artifacts": self.include_optional_artifacts,
            "fusion_enabled": self.fusion_enabled,
            "fusion_max_nodes": self.fusion_max_nodes,
            "fusion_max_expression_bytes": self.fusion_max_expression_bytes,
        }
        # History-free exports keep the exact NW-08A report surface.  The
        # checkpoint request is an explicit stateful-only extension.
        if self.packaged_checkpoint_ticks:
            payload["packaged_checkpoint_ticks"] = list(
                self.packaged_checkpoint_ticks
            )
        if self.reconstruction_mode != "native":
            payload["reconstruction_mode"] = self.reconstruction_mode
        if self.audio_song_path:
            payload["audio_enabled"] = True
        return payload


@dataclass
class ProfileArtifact:
    profile_id: str
    requirements_digest: str
    emitted_requirements: dict[str, Any]
    artifact_key: str
    package_bytes: bytes
    package: nwp.NwpPackage
    manifest: dict[str, Any]
    logical_schedule: schedule.LogicalSchedule
    physical_realization: schedule.PhysicalRealization
    size_report: dict[str, Any]
    executable_bytes: bytes | None = None
    executable_name: str = ""
    generation_decisions: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "requirements_digest": self.requirements_digest,
            "emitted_requirements": self.emitted_requirements,
            "artifact_key": self.artifact_key,
            "package_sha256": hashlib.sha256(self.package_bytes).hexdigest(),
            "package_size_bytes": len(self.package_bytes),
            "manifest_sha256": self.manifest["manifest_sha256"],
            "executable_sha256": (
                hashlib.sha256(self.executable_bytes).hexdigest()
                if self.executable_bytes is not None
                else ""
            ),
            "executable_size_bytes": (
                len(self.executable_bytes) if self.executable_bytes is not None else 0
            ),
            "executable_name": self.executable_name,
            "size_report": self.size_report,
            "generation_decisions": list(self.generation_decisions),
            "logical_schedule_sha256": schedule.schedule_digest(self.logical_schedule),
            "physical_realization": self.physical_realization.to_dict(),
        }


@dataclass
class ExportResult:
    output_directory: str
    settings: ExportSettings
    artifacts: dict[str, ProfileArtifact]
    report: dict[str, Any]
    common_artifact_key: str

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.report,
            "output_directory": self.output_directory,
            "artifacts": {
                key: artifact.to_dict() for key, artifact in sorted(self.artifacts.items())
            },
        }


# ---------------------------------------------------------------------------
# Identity and budget helpers
# ---------------------------------------------------------------------------


def canonical_profile_identity(
    profile_id: str,
    requirements_digest: str | None = None,
) -> tuple[str, str]:
    known = KNOWN_PROFILES.get(profile_id)
    if known is None:
        raise ExportError(
            f"unknown or unsupported capability profile '{profile_id}'",
            [
                nwp.package_diagnostic(
                    "export_profile_unknown",
                    f"unknown capability profile '{profile_id}'",
                )
            ],
            dependency_path=["capability_profile", profile_id],
        )
    digest = requirements_digest or known
    if digest != known:
        raise ExportError(
            f"capability profile '{profile_id}' requires digest '{known}', got '{digest}'",
            [
                nwp.package_diagnostic(
                    "export_profile_digest_mismatch",
                    f"capability profile '{profile_id}' digest mismatch",
                )
            ],
            dependency_path=["capability_profile", profile_id, "requirements_digest"],
        )
    return profile_id, digest


def emitted_requirements(package: nwp.NwpPackage) -> dict[str, Any]:
    capability = package.capability
    payload = {
        "profile_id": capability.profile_id,
        "requirements_digest": capability.requirements_digest,
        "optional_profile_id": capability.optional_profile_id,
        "optional_requirements_digest": capability.optional_requirements_digest,
        "profiles": {
            "common": {
                "profile_id": nwp.COMMON_PROFILE_ID,
                "requirements_digest": nwp.COMMON_REQUIREMENTS_DIGEST,
            },
            "optional": (
                {
                    "profile_id": capability.optional_profile_id,
                    "requirements_digest": capability.optional_requirements_digest,
                }
                if capability.optional_profile_id
                else None
            ),
        },
        "required_dxgi_formats": sorted(capability.required_dxgi_formats),
        "max_cbv_srv_uav_descriptors_per_frame": capability.max_cbv_srv_uav_descriptors_per_frame,
        "max_sampler_descriptors_per_frame": capability.max_sampler_descriptors_per_frame,
        "max_root_signature_dword_cost": capability.max_root_signature_dword_cost,
        "limit_max_texture_2d_dimension": capability.limit_max_texture_2d_dimension,
        "limit_max_compute_threads_per_group": capability.limit_max_compute_threads_per_group,
        "limit_max_buffer_bytes": capability.limit_max_buffer_bytes,
        "limit_swap_chain_buffer_count": capability.limit_swap_chain_buffer_count,
        "emitted_shader_targets": sorted(capability.emitted_shader_targets),
        "required_init_instructions": sorted(capability.required_init_instructions),
        "required_frame_instructions": sorted(capability.required_frame_instructions),
        "runtime_dxc_dependency": capability.runtime_dxc_dependency,
        "runtime_slang_dependency": capability.runtime_slang_dependency,
        "agility_sdk_required": capability.agility_sdk_required,
        "compiler_fingerprint": capability.compiler_fingerprint,
        "toolchain_identity": capability.toolchain_identity,
        "toolchain_dxc_version": capability.toolchain_dxc_version,
    }
    if package.audio_song is not None:
        payload["audio_capability"] = {
            "format": "NWAS", "version": int.from_bytes(package.audio_song[4:8], "little"), "clock": "wasapi_endpoint",
            "song_sha256": hashlib.sha256(package.audio_song).hexdigest(),
        }
    return payload


def artifact_key(profile_id: str, requirements_digest: str, requirements: Mapping[str, Any]) -> str:
    payload = {
        "profile_id": profile_id,
        "requirements_digest": requirements_digest,
        "emitted_requirements": dict(requirements),
    }
    return "sha256:v1:" + hashlib.sha256(
        nwp.canonical_json_bytes(payload)
    ).hexdigest()


def section_sizes(data: bytes) -> dict[str, dict[str, int]]:
    if len(data) < nwp.HEADER_SIZE:
        raise ExportError("package is truncated")
    section_count = struct.unpack_from("<I", data, 40)[0]
    result: dict[str, dict[str, int]] = {}
    for index in range(section_count):
        entry = nwp.HEADER_SIZE + index * nwp.SECTION_ENTRY_SIZE
        if entry + nwp.SECTION_ENTRY_SIZE > len(data):
            raise ExportError("package section directory is truncated")
        section_id = data[entry : entry + 4].decode("ascii", errors="replace")
        records, offset, size = struct.unpack_from("<IQQ", data, entry + 8)
        result[section_id] = {
            "records": int(records),
            "offset": int(offset),
            "size_bytes": int(size),
        }
    return result


def analyze_package_size(
    package: nwp.NwpPackage,
    package_bytes: bytes,
    *,
    manifest_bytes: int = 0,
    executable_bytes: int = 0,
    player_template_bytes: int = 0,
    byte_ceiling: int | None = DEFAULT_BYTE_CEILING,
    runtime_dependencies: Sequence[str] | None = None,
    dependency_source: str = "package-phase-requirements",
    artifact_files: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    sections = section_sizes(package_bytes)
    resource_bytes = sum(resource.size_bytes for resource in package.resources)
    shader_blob_bytes = sum(len(shader.blob) for shader in package.shaders)
    unique_shader_bytes = len({shader.blob for shader in package.shaders})
    root_signature_bytes = sum(len(record.blob) for record in package.root_signatures)
    parameter_bytes = sum(len(parameter.value) for parameter in package.parameters)
    artifact_files = dict(artifact_files or {})
    executable_growth = max(0, executable_bytes - player_template_bytes)
    auxiliary_bytes = sum(artifact_files.values())
    distributed = (
        len(package_bytes)
        + manifest_bytes
        + executable_bytes
        + auxiliary_bytes
    )
    payload_bytes = sum(item["size_bytes"] for item in sections.values())
    directory_bytes = len(sections) * nwp.SECTION_ENTRY_SIZE
    structure_bytes = nwp.HEADER_SIZE + directory_bytes + nwp.CHECKSUM_SIZE
    dependency_names = (
        sorted(set(runtime_dependencies))
        if runtime_dependencies is not None
        else ["kernel32", "d3d12", "dxgi", "user32"]
    )
    dependencies = [
        {
            "name": name,
            "kind": "windows_inbox" if name != "ucrtbase" else "windows_runtime",
            "distributed_bytes": 0,
            "included": True,
            "reason": "reachable player/dependency-closure import",
        }
        for name in dependency_names
    ] + [
        {
            "name": "runtime-dxc",
            "kind": "forbidden_runtime_dependency",
            "distributed_bytes": 0,
            "included": False,
            "reason": "offline compile only; never redistributed",
        },
        {
            "name": "nodewerk-studio-authoring",
            "kind": "excluded_authoring",
            "distributed_bytes": 0,
            "included": False,
            "reason": "authoring infrastructure is not part of the player closure",
        },
    ]
    return {
        "format": "nw05-size-report",
        "version": 1,
        "package_sha256": hashlib.sha256(package_bytes).hexdigest(),
        "package_size_bytes": len(package_bytes),
        "sections": {
            key: {
                **value,
                "percentage": (
                    round(100.0 * value["size_bytes"] / max(1, len(package_bytes)), 3)
                ),
            }
            for key, value in sorted(sections.items())
        },
        "section_summary": {
            key.strip(): value["size_bytes"]
            for key, value in sorted(sections.items())
        },
        "structure": {
            "header_bytes": nwp.HEADER_SIZE,
            "section_directory_bytes": directory_bytes,
            "checksum_bytes": nwp.CHECKSUM_SIZE,
            "section_payload_bytes": payload_bytes,
            "attributed_bytes": payload_bytes + structure_bytes,
            "package_bytes": len(package_bytes),
            "all_bytes_attributed": payload_bytes + structure_bytes == len(package_bytes),
        },
        "content": {
            "resource_count": len(package.resources),
            "resource_bytes": resource_bytes,
            "shader_count": len(package.shaders),
            "shader_blob_bytes": shader_blob_bytes,
            "unique_shader_blob_bytes": unique_shader_bytes,
            "root_signature_bytes": root_signature_bytes,
            "parameter_value_bytes": parameter_bytes,
            "initialization_instruction_count": len(package.initialization),
            "frame_instruction_count": len(package.frame),
        },
        "distribution": {
            "package_bytes": len(package_bytes),
            "manifest_bytes": manifest_bytes,
            "executable_bytes": executable_bytes,
            "player_template_bytes": player_template_bytes,
            "artifact_files": artifact_files,
            "artifact_file_bytes": auxiliary_bytes,
            "embedded_package_growth_bytes": executable_growth,
            "total_distributed_bytes": distributed,
            "byte_ceiling": byte_ceiling,
            "within_byte_ceiling": None if byte_ceiling is None else distributed <= byte_ceiling,
        },
        "dependencies": dependencies,
        "dependency_source": dependency_source,
        "dependency_distributed_bytes": sum(
            item["distributed_bytes"] for item in dependencies if item["included"]
        ),
        "dependency_cost_total_bytes": distributed + sum(
            item["distributed_bytes"] for item in dependencies if item["included"]
        ),
        "excluded_optional_implementations": sorted(
            optimizer.OPTIONAL_IMPLEMENTATIONS
        ),
    }


def size_observation(size_report: Mapping[str, Any], executable: bytes | None, *,
                     profile: str, accounting_phase: str) -> dict[str, Any]:
    """Attribute measured bytes while preserving the gate's exact counting convention."""
    distribution = size_report["distribution"]
    if accounting_phase == "stateful-informational-finalized":
        manifest_entry = "link-manifest.json"
        repeated_entries, excluded = [], []
    elif accounting_phase == "stateful-prepublication":
        manifest_entry = "link-manifest.json"
        # This is one actual file: the stateful gate counts it once as a
        # separate manifest and again as an auxiliary entry. Preserve the gate.
        repeated_entries = [manifest_entry] if manifest_entry in distribution["artifact_files"] else []
        excluded = ["size-report.json"]
    elif accounting_phase in {"stateless-pre-finalization", "stateless-finalized"}:
        stem = _profile_file_stem(profile)
        manifest_entry = f"{stem}.manifest.json"
        repeated_entries = []
        excluded = []
        if accounting_phase == "stateless-pre-finalization":
            excluded = [name for name in _artifact_auxiliary_names(stem, common=profile == nwp.COMMON_PROFILE_ID)
                        if name not in distribution["artifact_files"]]
            if profile == nwp.COMMON_PROFILE_ID:
                excluded.append("any in-directory export report requested by the caller")
    else:
        raise ValueError(f"unknown size accounting phase: {accounting_phase}")
    result: dict[str, Any] = {
        "distribution": distribution,
        "distribution_accounting": {
            "phase": accounting_phase,
            "counted_manifest_path": manifest_entry,
            "counted_auxiliary_paths": dict(distribution["artifact_files"]),
            "counted_more_than_once": repeated_entries,
            "not_counted_at_this_phase": excluded,
            "total_kind": ("unique_export_file_inventory" if distribution["byte_ceiling"] is None
                           else "exporter_gate_total_not_unique_file_inventory"),
        },
        "shader_blob_bytes": size_report["content"]["shader_blob_bytes"],
        "package_sha256": size_report["package_sha256"],
        "package_sections": size_report["section_summary"],
        "executable": None,
    }
    if executable is not None:
        parsed = None
        try:
            parsed = dependency_check.parse_pe64_sections_and_imports(executable)
        except (ValueError, struct.error):
            # Test/invalid templates have no attributable PE sections. Never
            # substitute estimates for a missing PE ledger.
            pass
        embedded_package, embedded_manifest = extract_embedded_package(executable)
        result["executable"] = {
            "sha256": hashlib.sha256(executable).hexdigest(),
            "byte_count": len(executable),
            "linked_pe_bytes": len(executable) - len(embedded_package) - len(embedded_manifest) - EMBED_FOOTER_SIZE,
            "embedded_package_bytes": len(embedded_package),
            "embedded_manifest_bytes": len(embedded_manifest),
            "footer_bytes": EMBED_FOOTER_SIZE,
            "sections": None if parsed is None else [
                {key: row[key] for key in ("name", "raw_size_bytes", "virtual_size_bytes")}
                for row in parsed["sections"]
            ],
            "runtime_import_libraries": None if parsed is None else sorted(
                {name.lower() for field in ("imports_by_dll", "delay_imports_by_dll") for name in parsed[field]}
            ),
        }
    return result


def _byte_ceiling_error(profile: str, size_report: Mapping[str, Any], executable: bytes | None,
                        dependency_path: Sequence[str], *, accounting_phase: str, label: str | None = None) -> ExportError:
    distribution = size_report["distribution"]
    return ExportError(
        f"artifact '{label or profile}' exceeds the byte ceiling "
        f"({distribution['total_distributed_bytes']} > {distribution['byte_ceiling']})",
        [nwp.package_diagnostic("export_byte_ceiling_exceeded", "distributed bytes exceed the configured ceiling")],
        dependency_path=dependency_path, rejected_size=size_observation(
            size_report, executable, profile=profile, accounting_phase=accounting_phase,
        ),
    )


def _export_file_binding(package: bytes, manifest: bytes, executable: bytes | None) -> dict[str, str | None]:
    return {
        "package_sha256": hashlib.sha256(package).hexdigest(),
        "manifest_file_sha256": hashlib.sha256(manifest).hexdigest(),
        "executable_sha256": hashlib.sha256(executable).hexdigest() if executable is not None else None,
    }


def _publication_path_key(name: str) -> str:
    # Windows names may alias by case even when the output does not exist yet.
    return os.path.normcase(name.rstrip(" .") if os.name == "nt" else name)


def _report_member(report_path: str | os.PathLike[str] | None, directory: Path,
                   reserved: Sequence[str]) -> Path | None:
    if report_path is None:
        return None
    try:
        relative = Path(report_path).resolve().relative_to(directory.resolve())
    except ValueError:
        return None
    if not relative.parts or _publication_path_key(relative.parts[0]) in {
        _publication_path_key(name) for name in reserved
    }:
        raise ExportError("requested export report would replace an existing artifact path")
    return relative


def _finalize_informational_stateful_size(
    size_report: dict[str, Any], export_report: Mapping[str, Any], relative_report: Path | None,
) -> tuple[bytes, bytes | None]:
    distribution = size_report["distribution"]
    files = distribution["artifact_files"]
    files["size-report.json"] = 0
    report_name = relative_report.as_posix() if relative_report is not None else None
    if report_name is not None:
        files[report_name] = 0
    for _ in range(64):
        distribution["artifact_file_bytes"] = sum(files.values())
        total = (distribution["package_bytes"] + distribution["manifest_bytes"]
                 + distribution["executable_bytes"] + distribution["artifact_file_bytes"])
        distribution["total_distributed_bytes"] = total
        size_report["dependency_cost_total_bytes"] = total + size_report["dependency_distributed_bytes"]
        size_payload = json.dumps(size_report, indent=2, sort_keys=True).encode("utf-8")
        export_payload = (json.dumps(export_report, indent=2, sort_keys=True).encode("utf-8")
                          if report_name is not None else None)
        measured = {"size-report.json": len(size_payload)}
        if report_name is not None and export_payload is not None:
            measured[report_name] = len(export_payload)
        if all(files[name] == length for name, length in measured.items()):
            return size_payload, export_payload
        files.update(measured)
    raise ExportError("informational stateful size accounting did not converge")


# ---------------------------------------------------------------------------
# Generation versus bake (explicit, never heuristic)
# ---------------------------------------------------------------------------


def _override_map(settings: ExportSettings) -> dict[str, str]:
    result: dict[str, str] = {}
    for node_id, mode in settings.generation_overrides:
        result[node_id] = mode
    for node_id, mode in settings.bake_overrides:
        result[node_id] = mode
    return result


def _node_bakeable(
    optimized: optimizer.OptimizedGraph, node: optimizer.IRNode
) -> bool:
    """Whether the existing v1 package can carry this node as baked content.

    Only fully constant scalar/vector fields have a defined package
    representation today: an initialization parameter record followed by
    literal constant consumers.  Shader roots and dynamic outputs keep the
    generated path; arbitrary payloads are rejected rather than silently
    ignored.
    """
    # The existing v1 player has no runtime consumer that can read a baked node
    # record independently of the generated shader closure.  Bake requests are
    # therefore rejected explicitly instead of being silently rewritten to
    # generation or emitting unconsumed parameter bytes.
    _ = optimized
    _ = node
    return False


def _generation_mode_map(
    optimized: optimizer.OptimizedGraph, settings: ExportSettings
) -> dict[str, str]:
    overrides = _override_map(settings)
    modes: dict[str, str] = {}
    node_by_id = {node.node_id: node for node in optimized.nodes}

    for node_id, mode in overrides.items():
        node = node_by_id.get(node_id)
        if node is None:
            raise ExportError(
                f"generation override references node '{node_id}' that is not "
                "present in the reachable optimised graph",
                dependency_path=["generation_override", node_id],
            )
        if mode not in {"bake", "generate"}:
            raise ExportError(
                f"unsupported generation override '{mode}' for node '{node_id}'",
                dependency_path=["generation_override", node_id],
            )
        if mode == "bake" and not _node_bakeable(optimized, node):
            raise ExportError(
                f"bake override for node '{node_id}' is unsupported: no "
                "runtime consumer exists in the .nwp v1 player",
                dependency_path=["generation_override", node_id, "bake"],
            )
        modes[node_id] = mode
    return modes


def _runtime_dependencies(
    package: nwp.NwpPackage, template_bytes: bytes
) -> tuple[list[str], str]:
    """Derive the player dependency closure from the template or package."""
    if template_bytes:
        try:
            imports = dependency_check.parse_pe64_sections_and_imports(
                template_bytes
            ).get("imports", [])
            names = sorted(
                {
                    str(name).lower().removesuffix(".dll")
                    for name in imports
                    if str(name)
                }
            )
            if names:
                return names, "template-pe-imports"
        except (ValueError, KeyError, struct.error):
            pass
    # Portable fallback: the release player closure is determined by package
    # phase requirements.  Window/display dependencies are only present when
    # the package emits frame.present.
    dependencies = {"kernel32", "d3d12", "dxgi", "user32"}
    if any(instruction.opcode == "frame.present" for instruction in package.frame):
        dependencies.add("gdi32")
    return sorted(dependencies), "package-phase-requirements"


def plan_generation_vs_bake(
    optimized: optimizer.OptimizedGraph,
    settings: ExportSettings,
    *,
    shader_blob_bytes: int = 0,
) -> tuple[dict[str, Any], ...]:
    """Record explicit bake/generate decisions without an automatic cost oracle."""
    overrides = _override_map(settings)
    decisions: list[dict[str, Any]] = []
    for node in sorted(optimized.nodes, key=lambda item: item.node_id):
        requested = overrides.get(node.node_id)
        requested_mode = requested or "generate"
        if requested is not None:
            if requested not in {"bake", "generate"}:
                raise ExportError(
                    f"unsupported generation override '{requested}' for node '{node.node_id}'",
                    dependency_path=["generation_override", node.node_id],
                )
            if requested == "bake":
                raise ExportError(
                    f"bake override for node '{node.node_id}' is unsupported: "
                    "the .nwp v1 player has no runtime consumer for baked "
                    "node records",
                    dependency_path=[
                        "generation_override",
                        node.node_id,
                        "bake",
                    ],
                )
            mode = "generate"
            reason = "explicit generate override"
        else:
            mode = "generate"
            reason = "default explicit generate; no automatic bake oracle is applied"
        payload = nwp.canonical_json_bytes(node.to_dict())
        bake_requested = requested_mode == "bake"
        decisions.append(
            {
                "node_id": node.node_id,
                "operator_id": node.operator_id,
                "mode": mode,
                "requested_mode": requested_mode,
                "replaces_generation": mode == "bake",
                "reason": reason,
                "incremental_compressed_content_bytes": 0,
                "introduced_code_bytes": 0,
                "introduced_shader_bytes": 0,
                "startup_cost_bytes": 0,
                "peak_memory_bytes": 0,
                "baked_content_emitted_bytes": 0,
                "requested_bake_compressed_bytes": 0,
                "requested_bake_startup_bytes": 0,
                "requested_bake_peak_memory_bytes": 0,
                "measured_expression_bytes": len(payload),
                "measurement_status": "unavailable",
                "measurement_detail": (
                    "shader/resource closure costs are attributed by the "
                    "package and link-manifest reports, not per node; bake "
                    "content has no runtime consumer"
                ),
                "automatic_cost_oracle": False,
            }
        )
    return tuple(decisions)


# ---------------------------------------------------------------------------
# Player linkage and embedding
# ---------------------------------------------------------------------------


def embed_package(template: bytes, package_bytes: bytes, manifest_bytes: bytes) -> bytes:
    footer = EMBED_FOOTER.pack(
        EMBED_MAGIC,
        EMBED_VERSION,
        len(package_bytes),
        len(manifest_bytes),
        hashlib.sha256(package_bytes).digest(),
        hashlib.sha256(manifest_bytes).digest(),
    )
    return template + package_bytes + manifest_bytes + footer


def extract_embedded_package(executable: bytes) -> tuple[bytes, bytes]:
    if len(executable) < EMBED_FOOTER_SIZE:
        raise ExportError("executable has no embedded package footer")
    magic, version, package_size, manifest_size, package_sha, manifest_sha = EMBED_FOOTER.unpack_from(
        executable, len(executable) - EMBED_FOOTER_SIZE
    )
    if magic != EMBED_MAGIC or version != EMBED_VERSION:
        raise ExportError("executable embedded package footer is invalid")
    total = package_size + manifest_size + EMBED_FOOTER_SIZE
    if total > len(executable):
        raise ExportError("executable embedded package lengths are invalid")
    start = len(executable) - total
    package_bytes = executable[start : start + package_size]
    manifest_bytes = executable[
        start + package_size : start + package_size + manifest_size
    ]
    if hashlib.sha256(package_bytes).digest() != package_sha:
        raise ExportError("embedded package checksum mismatch")
    if hashlib.sha256(manifest_bytes).digest() != manifest_sha:
        raise ExportError("embedded link manifest checksum mismatch")
    return package_bytes, manifest_bytes


def _specialized_implementation_flags(
    manifest: Mapping[str, Any] | None,
) -> dict[str, bool]:
    manifest = manifest or {}
    retained = manifest.get("retained", {})
    operators = {str(item) for item in retained.get("code", [])}
    runtime_implementations = {
        str(item) for item in retained.get("runtime_implementations", [])
    }
    texture_formats = {str(item) for item in manifest.get("texture_formats", [])}
    procedural_upload = (
        "nw.texture.procedural" in operators
        and "nw.residency.upload_texture" in operators
    )
    return {
        "NW05_COMPILE_PROCEDURAL_TEXTURE_UPLOAD": procedural_upload,
        "NW05_COMPILE_PROCEDURAL_TEXTURE_R8": (
            procedural_upload and "DXGI_FORMAT_R8G8B8A8_UNORM" in texture_formats
        ),
        "NW05_COMPILE_PROCEDURAL_TEXTURE_RGBA32F": (
            procedural_upload
            and "DXGI_FORMAT_R32G32B32A32_FLOAT" in texture_formats
        ),
        "NW06_COMPILE_GPU_INITIALIZATION": (
            "player.nw06.gpu-initialization" in runtime_implementations
        ),
        "NW06_COMPILE_INDEXED_INSTANCED_INDIRECT": (
            "player.nw06.indexed-instanced-indirect"
            in runtime_implementations
        ),
        "NW06_COMPILE_ANALYTIC_LIGHTING_TWIST": (
            "player.nw06.analytic-lighting-twist"
            in runtime_implementations
        ),
        "NW06_COMPILE_ABSOLUTE_TICK_CAMERA": (
            "player.nw06.absolute-tick-camera" in runtime_implementations
        ),
        "NW06_COMPILE_HALF_RESOLUTION_BLOOM": (
            "player.nw06.half-resolution-bloom"
            in runtime_implementations
        ),
        "NW06_COMPILE_TONEMAP": (
            "player.nw06.tonemap" in runtime_implementations
        ),
    }


def _specialized_implementation_mask(
    manifest: Mapping[str, Any] | None,
) -> int:
    flags = _specialized_implementation_flags(manifest)
    return (
        (1 if flags["NW05_COMPILE_PROCEDURAL_TEXTURE_UPLOAD"] else 0)
        | (2 if flags["NW05_COMPILE_PROCEDURAL_TEXTURE_R8"] else 0)
        | (4 if flags["NW05_COMPILE_PROCEDURAL_TEXTURE_RGBA32F"] else 0)
        | (8 if flags["NW06_COMPILE_GPU_INITIALIZATION"] else 0)
        | (16 if flags["NW06_COMPILE_INDEXED_INSTANCED_INDIRECT"] else 0)
        | (32 if flags["NW06_COMPILE_ANALYTIC_LIGHTING_TWIST"] else 0)
        | (64 if flags["NW06_COMPILE_ABSOLUTE_TICK_CAMERA"] else 0)
        | (128 if flags["NW06_COMPILE_HALF_RESOLUTION_BLOOM"] else 0)
        | (256 if flags["NW06_COMPILE_TONEMAP"] else 0)
    )

def _attach_audio_manifest(manifest: dict[str, Any], song: bytes,
                           presentation_cues: Mapping[str, Any] | None = None) -> None:
    """Explicit opt-in CPU/audio capability; the GPU profile is unchanged."""
    if not song:
        return
    decoded = audio_song.decode_song(song)
    duration = int(decoded["duration_ticks"])
    timeline = manifest.get("timeline", {})
    if int(timeline.get("ticks_per_second", 48000)) != 48000:
        raise ExportError("audio requires a 48000 Hz absolute timeline")
    if int(timeline.get("duration_ticks", 0)) not in (0, duration):
        raise ExportError("song duration must match the visual timeline")
    manifest["audio"] = {
        "format": "NWAS", "version": int(decoded["version"]),
        "duration_ticks": duration,
        "sample_rate": 48000, "channels": 1 if decoded["version"] == 1 else 2,
        "bits_per_sample": 16,
        "clock": "wasapi_endpoint", "initialization_failure": "fail",
        "song_sha256": hashlib.sha256(song).hexdigest(),
        "song_bytes": len(song), "package_section": "AUDI",
    }
    if decoded["version"] == 3:
        # The generated specialized player binds this exact immutable payload;
        # its pool can use the actual admitted peak rather than the default host
        # budget. An unrelated score cannot borrow it: the digest is checked.
        manifest["audio"]["active_voice_budget"] = audio_song.peak_voices(decoded)
    if presentation_cues is not None:
        manifest["audio"]["presentation_cues"] = dict(presentation_cues)
    retained = manifest["retained"]
    for key, values in (
        ("code", ["audio.procedural_pcm", "audio.wasapi_output"]),
        ("data", ["audio.song.nwas"]),
    ):
        retained[key] = sorted(set(retained.get(key, [])) | set(values))


def _audio_playback_source(audio: Mapping[str, Any], *, benchmark=False) -> str:
    expected = audio["song_sha256"]
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        raise ExportError("invalid audio manifest digest")
    resources = ""
    if audio.get("version") == 3:
        active = audio.get("active_voice_budget")
        if type(active) is not int or not 1 <= active <= int(audio["song_bytes"]) // 28:
            raise ExportError("invalid specialized active voice budget")
        resources = f", nw::audio::AudioResources{{{int(audio['song_bytes'])}u, {active}u}}"
    return f"""    const auto& song_bytes = player.package().audio_song;
    nw::audio::Song song{{}};
    if (!song_bytes || song_bytes->size() != {int(audio["song_bytes"])}u ||
        nw::package::Sha256Hex(*song_bytes) != "{expected}" ||
        !nw::audio::DecodeSong(song_bytes->data(), song_bytes->size(), song{resources})) return 70;
#if NW_AUDIO_MEASURE_SYNTHESIS_ONLY
    // Nonshipping attribution probe: retain the real decoder/synthesis path
    // with the identical input, without linking the Windows output layer.
    // The probe renders a fixed PCM block, not the normal frame loop.
    (void)max_frames;
    std::int16_t pcm[{256 * int(audio["channels"])}]{{}};
    if (!nw::audio::RenderPcm(song, nw::audio::SongPcmFormat(song), 0, pcm, 256)) return 70;
    std::uint64_t checksum = 0;
    for (const auto sample : pcm)
        checksum = checksum * 1099511628211ULL + static_cast<std::uint16_t>(sample);
    std::printf("AUDIO_SYNTHESIS_PROBE=%llu\\n", static_cast<unsigned long long>(checksum));
#else
    auto window = static_cast<HWND>(player.playback_window_handle());
    const auto display = audio_evidence ? nw::audio::GetPlaybackDisplay(window)
                                        : nw::audio::PlaybackDisplay{{}};
    bool same_display = display.monitor != nullptr;
    bool finished_song = false;
    nw::audio::WasapiOutput audio_output;
    {"if (audio_evidence) { for (unsigned i=0;i<3;++i) if (player.window_closed() || player.renderAtTick(0)!=nw::player::ExitCode::Success || player.window_closed()) return 80; }" if benchmark else ""}
    if (!audio_output.start(song, 0, audio_evidence)) {{
        std::fprintf(stderr, "NW_AUDIO_INITIALIZATION_FAILED\\n");
        return 80;
    }}
    {"nw::player::FilmBenchmark bench; if (audio_evidence) bench.Start();" if benchmark else ""}
    std::uint64_t frames = 0;
    std::uint64_t previous = UINT64_MAX;
    while (!player.window_closed() && !audio_output.failed()) {{
        const auto tick = audio_output.now_ticks();
        if (tick >= song.duration_ticks) {{ finished_song = true; break; }}
        if (tick == previous) {{ ::Sleep(1); continue; }}
        previous = tick;
        {"if (audio_evidence) bench.Begin();" if benchmark else ""}
        const auto frame = player.renderAtTick(tick);
        if (frame != nw::player::ExitCode::Success) return static_cast<int>(frame);
        {"if (audio_evidence) bench.End(tick, window, player.width()==player.present_source_width() && player.height()==player.present_source_height(), player.allocation_stats().present_qpc_before, player.allocation_stats().present_qpc_after);" if benchmark else ""}
        if (same_display && !nw::audio::IsWindowOnPlaybackMonitor(window, display.monitor))
            same_display = false;
        if (max_frames != 0 && ++frames >= max_frames) break;
    }}
    audio_output.stop();
    {'if (audio_evidence) { if (!finished_song || audio_output.failed()) return 80; for (unsigned i=0;i<3;++i) if (player.window_closed() || player.renderAtTick(song.duration_ticks-1)!=nw::player::ExitCode::Success || player.window_closed()) return 80; std::puts("NW14_ETW_GUARD_PRESENTS=6"); }' if benchmark else ""}
    {"if (audio_evidence) bench.Report(finished_song);" if benchmark else ""}
    const auto endpoint = audio_output.selected_endpoint_id();
    const auto presents = player.allocation_stats().frames_presented;
    if (audio_evidence && !audio_output.failed() && finished_song && presents != 0 &&
        !endpoint.empty() && same_display && display == nw::audio::GetPlaybackDisplay(window)) {{
        const auto digest = [](std::wstring_view value) {{
            return nw::package::Sha256Hex(
                reinterpret_cast<const std::uint8_t*>(value.data()),
                value.size() * sizeof(wchar_t));
        }};
        std::printf("AUDIO_PLAYBACK_EVIDENCE_V1=%s,%s,%u,%u,%llu,%llu\\n",
            digest(endpoint).c_str(), digest(display.device_path.data()).c_str(),
            display.refresh_numerator, display.refresh_denominator,
            static_cast<unsigned long long>(presents),
            static_cast<unsigned long long>(audio_output.now_ticks()));
    }}
    std::printf("AUDIO_STARVATION_OBSERVATIONS=%llu\\nAUDIO_CLOCK_DISCONTINUITIES=%llu\\nAUDIO_SYNTHESIS_CPU_100NS=%llu\\n",
        static_cast<unsigned long long>(audio_output.starvation_observations()),
        static_cast<unsigned long long>(audio_output.clock_discontinuities()),
        static_cast<unsigned long long>(audio_output.synthesis_cpu_100ns()));
    std::printf("AUDIO_OBSERVED_UNDERRUNS=%llu\\nAUDIO_MISSING_SAMPLES_LOWER_BOUND=%llu\\nAUDIO_PHYSICAL_UNDERRUNS=unavailable\\nAUDIO_SYNTHESIS_CPU_AVAILABLE=%u\\n",
        static_cast<unsigned long long>(audio_output.observed_underruns()),
        static_cast<unsigned long long>(audio_output.missing_samples_lower_bound()),
        audio_output.synthesis_cpu_available() ? 1u : 0u);
    std::printf("AUDIO_WORKER_CPU_100NS=%llu\\nAUDIO_WORKER_CPU_AVAILABLE=%u\\n",
        static_cast<unsigned long long>(audio_output.worker_cpu_100ns()),
        audio_output.worker_cpu_available() ? 1u : 0u);
    if (audio_output.failed()) return 81;
#endif
"""


def _manifest_fnv64(payload: bytes) -> int:
    value = 1469598103934665603
    for byte in payload:
        value = ((value ^ byte) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return value


FROZEN_RPT5_ASSET_VERIFICATION = "embedded-cpu-v1"



def frozen_rpt5_asset_record(package_sha256: str) -> tuple[str, str, str]:
    """The typed linked image contains this one NUL-separated literal record."""
    if len(package_sha256) != 64 or any(c not in "0123456789abcdef" for c in package_sha256):
        raise ExportError("frozen RPT5 asset record requires an exact SHA-256")
    return ("NW05_RPT5_FROZEN_CPU_V1", "NW05_FROZEN_ASSETS_INVALID_ARGS",
            "NW05_FROZEN_ASSETS=verified hardware:not_run package_sha256:" + package_sha256)


def generate_player_source(
    *,
    package_sha256: str,
    manifest_sha256: str,
    manifest: Mapping[str, Any] | None = None,
    memory_budget_bytes: int = 0,
    width: int = 1280,
    height: int = 720,
    present_sync_interval: int = 1,
    deferred_manifest_binding: bool = False,
) -> str:
    """Generate a specialized-player main with no per-demo content logic.

    The generated compile-time flags come from the linked manifest: unused
    optional feature queries are not enabled in the common artifact, and the
    runtime checks the embedded manifest hash before initializing the player.
    """
    manifest = manifest or {}
    if present_sync_interval not in (0, 1):
        raise ExportError(
            "generated player present sync interval must be 0 (uncapped) or 1 (vsync)"
        )
    frozen_asset_mode = manifest.get("rpt5_frozen_asset_verification")
    if frozen_asset_mode not in (None,FROZEN_RPT5_ASSET_VERIFICATION):
        raise ExportError("unsupported frozen RPT5 asset verification mode")
    frozen_rpt5 = frozen_asset_mode == FROZEN_RPT5_ASSET_VERIFICATION
    frozen_rpt5_headers = (
        "#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
        '#error "RPT5 CPU verification requires the frozen package/player ABI"\n'
        "#endif\n"
        '#include "package/nwp_format.h"\n'
    ) if frozen_rpt5 else ""
    frozen_rpt5_markers = ""
    if frozen_rpt5:
        magic, failure, success = frozen_rpt5_asset_record(package_sha256)
        frozen_rpt5_markers = (
            "#if defined(_MSC_VER)\n"
            '#pragma section(".rdata$NWR5", read)\n'
            '__declspec(allocate(".rdata$NWR5"))\n'
            "#endif\n"
            "static const volatile char nw_rpt5_cpu_record[] =\n"
            f'    "{magic}\\0" "{failure}\\0" "{success}";\n'
            f'static constexpr std::size_t nw_rpt5_bad_args = sizeof("{magic}");\n'
            f'static constexpr std::size_t nw_rpt5_verified = nw_rpt5_bad_args + sizeof("{failure}");\n'
            "static void nw_rpt5_cpu_line(std::size_t offset, std::FILE* out) {\n"
            "    while (offset < sizeof(nw_rpt5_cpu_record)) {\n"
            "        const char byte = nw_rpt5_cpu_record[offset++];\n"
            "        if (byte == '\\0') break;\n"
            "        std::fputc(byte, out);\n"
            "    }\n"
            "    std::fputc('\\n', out);\n"
            "}\n"
            "static void nw_rpt5_cpu_argv0(const char* invoked, std::FILE* out) {\n"
            "    const auto sha = nw::package::Sha256Hex(\n"
            "        reinterpret_cast<const std::uint8_t*>(invoked), std::strlen(invoked));\n"
            '    std::fprintf(out, "NW05_FROZEN_ASSETS_ARGV0_SHA256=%s\\n", sha.c_str());\n'
            "}\n\n"
        )
    frozen_rpt5_args = (
        "    bool verify_assets = false;\n"
        "    for (int index = 1; index < argc; ++index) {\n"
        '        if (std::strncmp(argv[index], "--verify-assets", sizeof("--verify-assets") - 1u) != 0) continue;\n'
        '        if (argc != 2 || index != 1 || std::strcmp(argv[index], "--verify-assets") != 0) {\n'
        "            nw_rpt5_cpu_argv0(argv[0], stderr);\n"
        "            nw_rpt5_cpu_line(nw_rpt5_bad_args, stderr);\n"
        "            return static_cast<int>(nw::player::ExitCode::InvalidArguments);\n"
        "        }\n"
        "        verify_assets = true;\n"
        "    }\n"
    ) if frozen_rpt5 else ""
    frozen_rpt5_verify = (
        "    if (verify_assets) {\n"
        "        nw::package::Package decoded;\n"
        "        std::vector<nw::package::Diagnostic> diagnostics;\n"
        "        if (embedded.manifest_size != 32u || !nw::package::DecodePackage(\n"
        "                embedded.bytes, embedded.size, decoded, diagnostics, /*allow_dev=*/false,\n"
        "                nw::package::kMaxPackageBytes, nw::package::kMaxSectionBytes, /*verify_integrity=*/true)) {\n"
        '            std::fputs("NW05_FROZEN_ASSETS_DECODE_FAILED\\n", stderr);\n'
        "            return 70;\n"
        "        }\n"
        "        nw_rpt5_cpu_argv0(argv[0], stdout);\n"
        "        nw_rpt5_cpu_line(nw_rpt5_verified, stdout);\n"
        "        return 0;\n"
        "    }\n"
    ) if frozen_rpt5 else ""
    feature_requirements = manifest.get("feature_requirements", {})
    link_wave_ops = bool(feature_requirements.get("wave_ops", False))
    link_fp16 = bool(feature_requirements.get("fp16_shader_ops", False))
    link_int64 = bool(feature_requirements.get("int64_shader_ops", False))
    implementation_mask = _specialized_implementation_mask(manifest)
    retained = manifest.get("retained", {})
    film_controls = "nw.shader.film" in retained.get("code", ())
    gpu_stage_controls = film_controls and manifest.get("film_workload", {}).get("profile") == "production-v1"
    runtime_implementations = {
        str(item) for item in retained.get("runtime_implementations", [])
    }
    temporal_fixed_step = (
        "player.nw09.fixed-step-timeline" in runtime_implementations
    )
    nw06_runtime = not temporal_fixed_step and (
        "player.nw06.absolute-tick-camera" in runtime_implementations
        or bool(set(retained.get("code", ())) & nw06_export.RENDER_OPERATORS)
    )
    timeline = manifest.get("timeline", {})
    ticks_per_second = int(timeline.get("ticks_per_second", 48_000))
    frame_step_numerator = int(
        timeline.get("frame_step_numerator", 1)
    )
    frame_step_denominator = int(
        timeline.get("frame_step_denominator", 1)
    )
    duration_ticks = int(timeline.get("duration_ticks", 0))
    if nw06_runtime and (
        ticks_per_second != 48_000
        or duration_ticks <= 0
        or frame_step_numerator <= 0
        or frame_step_denominator <= 0
    ):
        raise ExportError(
            "NW-06 generated playback requires the fixed 48,000 Hz rational "
            "timeline"
        )
    if manifest.get("audio"):
        clock_includes = ('#include "audio/procedural_audio.h"\n'
                          '#if !NW_AUDIO_MEASURE_SYNTHESIS_ONLY\n'
                          '#include "audio/wasapi_output.h"\n#endif\n')
        native_benchmark = manifest.get("film_workload", {}).get("profile") == "production-v1"
        if native_benchmark:
            clock_includes += '#if !NW_AUDIO_MEASURE_SYNTHESIS_ONLY\n#include "player/film_benchmark.h"\n#endif\n'
        playback_loop = _audio_playback_source(manifest["audio"], benchmark=native_benchmark)
    elif temporal_fixed_step:
        if ticks_per_second != 48_000:
            raise ExportError(
                "NW-09 generated playback requires the fixed 48,000 Hz "
                "absolute timeline"
            )
        clock_includes = (
            "#include \"player/clock_provider.h\"\n"
            "#include <chrono>\n"
            "#include <cstdint>\n"
            "#include <thread>\n"
        )
        # Presentation cadence never selects the simulation tick: every frame
        # converts monotonic wall time to the established 48,000-Hz absolute
        # timeline and the PackagePlayer processes every required fixed tick
        # in order.  A slower/irregular presentation rate therefore lags
        # presentation, it does not slow simulation.
        playback_loop = (
            "    const auto playback_start = std::chrono::steady_clock::now();\n"
            "    std::uint64_t presented_frames = 0u;\n"
            "    std::uint64_t last_timeline_tick = 0u;\n"
            "    bool have_tick = false;\n"
            "    while (!player.window_closed()) {\n"
            "        const auto elapsed = std::chrono::duration_cast<std::chrono::nanoseconds>(\n"
            "            std::chrono::steady_clock::now() - playback_start);\n"
            "        if (elapsed.count() < 0) {\n"
            "            std::fprintf(stderr, \"NW09_CLOCK_BACKWARDS\\n\");\n"
            "            return 70;\n"
            "        }\n"
            "        std::uint64_t tick = 0u;\n"
            "        if (!nw::player::CheckedTicksFromNanoseconds(\n"
            "                static_cast<std::uint64_t>(elapsed.count()),\n"
            f"                {ticks_per_second}u, &tick)) {{\n"
            "            std::fprintf(stderr, \"NW09_CLOCK_OVERFLOW\\n\");\n"
            "            return 70;\n"
            "        }\n"
            "        if (!have_tick || tick != last_timeline_tick) {\n"
            "            have_tick = true;\n"
            "            last_timeline_tick = tick;\n"
            "            const auto frame = player.renderAtTick(tick);\n"
            "            if (frame != nw::player::ExitCode::Success) {\n"
            "#if NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
            "                return static_cast<int>(frame);\n"
            "#else\n"
            "                return player.Report(true);\n"
            "#endif\n"
            "            }\n"
            "            ++presented_frames;\n"
            "            if (max_frames != 0 && presented_frames >= max_frames) {\n"
            "                break;\n"
            "            }\n"
            "        }\n"
            "        std::this_thread::sleep_for(std::chrono::milliseconds(1));\n"
            "    }\n"
        )
    elif nw06_runtime:
        clock_includes = (
            "#include \"player/clock_provider.h\"\n"
            "#include <chrono>\n"
            "#include <cstdint>\n"
        )
        playback_loop = (
            "    if (max_frames != 0) {\n"
            f"        const std::uint64_t frame_step_numerator = {frame_step_numerator}ULL;\n"
            f"        const std::uint64_t frame_step_denominator = {frame_step_denominator}ULL;\n"
            "        for (std::uint64_t frame_index = 0; frame_index < max_frames; ++frame_index) {\n"
            "            if (frame_step_numerator != 0ULL &&\n"
            "                frame_index > UINT64_MAX / frame_step_numerator) {\n"
            "                std::fprintf(stderr, \"NW06_TICK_OVERFLOW\\n\");\n"
            "                return 70;\n"
            "            }\n"
            "            const std::uint64_t tick =\n"
            "                ((frame_step_numerator * frame_index) / frame_step_denominator) %\n"
            f"                {duration_ticks}ULL;\n"
            "            const auto frame = player.renderAtTick(tick);\n"
            "            if (frame != nw::player::ExitCode::Success) {\n"
            "#if NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
            "                return static_cast<int>(frame);\n"
            "#else\n"
            "                return player.Report(true);\n"
            "#endif\n"
            "            }\n"
            "            if (player.window_closed()) break;\n"
            "        }\n"
            "    } else {\n"
            "        const auto playback_start = std::chrono::steady_clock::now();\n"
            "        while (!player.window_closed()) {\n"
            "            const auto elapsed = std::chrono::duration_cast<std::chrono::nanoseconds>(\n"
            "                std::chrono::steady_clock::now() - playback_start);\n"
            "            if (elapsed.count() < 0) {\n"
            "                std::fprintf(stderr, \"NW06_CLOCK_BACKWARDS\\n\");\n"
            "                return 70;\n"
            "            }\n"
            "            std::uint64_t tick = 0u;\n"
            "            if (!nw::player::CheckedTicksFromNanoseconds(\n"
            "                    static_cast<std::uint64_t>(elapsed.count()),\n"
            f"                    {ticks_per_second}u, &tick)) {{\n"
            "                std::fprintf(stderr, \"NW06_CLOCK_OVERFLOW\\n\");\n"
            "                return 70;\n"
            "            }\n"
            f"            tick %= {duration_ticks}ULL;\n"
            "            const auto frame = player.renderAtTick(tick);\n"
            "            if (frame != nw::player::ExitCode::Success) {\n"
            "#if NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
            "                return static_cast<int>(frame);\n"
            "#else\n"
            "                return player.Report(true);\n"
            "#endif\n"
            "            }\n"
            "        }\n"
            "    }\n"
        )
    else:
        clock_includes = ""
        playback_loop = (
            "    for (std::uint64_t tick = 0; max_frames == 0 || tick < max_frames; ++tick) {\n"
            "        const auto frame = player.renderAtTick(tick);\n"
            "        if (frame != nw::player::ExitCode::Success) return player.Report(true);\n"
            "        if (player.window_closed()) break;\n"
            "    }\n"
        )
    manifest_payload = optimizer.manifest_bytes(manifest) if manifest else b""
    frozen_manifest_binding = hashlib.sha256(manifest_payload).digest()

    manifest_fnv = 0 if deferred_manifest_binding else _manifest_fnv64(manifest_payload)
    frozen_manifest_fnv = 0 if deferred_manifest_binding else _manifest_fnv64(frozen_manifest_binding)
    return (
        "// Generated by nodewerkc export NW-05. Do not edit.\n"
        "// The graph is the sole demo source; this main only binds the\n"
        "// embedded .nwp v1 package and drives the existing PackagePlayer.\n"
        "#include \"player/package_player.h\"\n"
        "#include \"player/embedded_package.h\"\n"
        "#include \"player/exit_codes.h\"\n"
        "#include \"player/nw07_capture_controls.h\"\n"
        + frozen_rpt5_headers + clock_includes +
        "#include <chrono>\n"
        "#ifdef _WIN32\n"
        "#include <windows.h>\n"
        "#else\n"
        "#include <thread>\n"
        "#endif\n"
        "#include <cstdio>\n"
        "#include <cstdlib>\n"
        "#include <cstring>\n"
        "#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION || NW07_CAPTURE_CONTROLS\n"
        "#include <string>\n"
        "#include <vector>\n"
        "#endif\n\n"
        "#if defined(_MSC_VER)\n"
        '#pragma section(".rdata$NWMB", read)\n'
        '__declspec(allocate(".rdata$NWMB"))\n'
        "#endif\n"
        "static const volatile std::uint64_t nw_manifest_binding[3] = {\n"
        f"    {MANIFEST_BINDING_HEAD}ULL,\n"
        "#if NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
        f"    {frozen_manifest_fnv}ULL,\n"
        "#else\n"
        f"    {manifest_fnv}ULL,\n"
        "#endif\n"
        f"    {MANIFEST_BINDING_TAIL}ULL\n"
        "};\n\n"
        + frozen_rpt5_markers +
        "int main(int argc, char** argv) {\n"
        + frozen_rpt5_args +
        "    nw::player::EmbeddedPackage embedded;\n"
        "    if (!nw::player::LoadEmbeddedPackage(&embedded)) {\n"
        "        std::fprintf(stderr, \"embedded package invalid\\n\");\n"
        "        return 70;\n"
        "    }\n"
        "#if NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
        f"    if (nw::package::Sha256Hex(embedded.bytes, embedded.size) != \"{package_sha256}\") {{\n"
        "        std::fprintf(stderr, \"NW05_FROZEN_PACKAGE_MISMATCH\\n\");\n"
        "        return 70;\n"
        "    }\n"
        "#endif\n"
        "    std::uint64_t manifest_hash = 1469598103934665603ULL;\n"
        "    for (std::size_t i = 0; i < embedded.manifest_size; ++i) {\n"
        "        manifest_hash ^= embedded.manifest[i];\n"
        "        manifest_hash *= 1099511628211ULL;\n"
        "    }\n"
        "    const std::uint64_t expected_manifest_hash = nw_manifest_binding[1];\n"
        f"    if (nw_manifest_binding[0] != {MANIFEST_BINDING_HEAD}ULL ||\n"
        f"        nw_manifest_binding[2] != {MANIFEST_BINDING_TAIL}ULL ||\n"
        "        expected_manifest_hash == 0 || manifest_hash != expected_manifest_hash) {\n"
        "        std::fprintf(stderr, \"NW05_LINK_MANIFEST_MISMATCH\\n\");\n"
        "        return 70;\n"
        "    }\n"
        "#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
        "    nw::player::EmbeddedLinkMetadata link_metadata;\n"
        "    if (!nw::player::ParseEmbeddedLinkMetadata(embedded, &link_metadata)) {\n"
        "        std::fprintf(stderr, \"NW05_LINK_METADATA_INVALID\\n\");\n"
        "        return 70;\n"
        "    }\n"
        f"    if (link_metadata.wave_ops != {'true' if link_wave_ops else 'false'} ||\n"
        f"        link_metadata.fp16_shader_ops != {'true' if link_fp16 else 'false'} ||\n"
        f"        link_metadata.int64_shader_ops != {'true' if link_int64 else 'false'} ||\n"
        f"        link_metadata.memory_budget_bytes != {int(memory_budget_bytes)}ULL) {{\n"
        "        std::fprintf(stderr, \"NW05_LINK_METADATA_MISMATCH\\n\");\n"
        "        return 70;\n"
        "    }\n"
        "#endif\n"
        f"    if (nw::player::PackagePlayer::specialized_implementation_mask() != {implementation_mask}u) {{\n"
        "        std::fprintf(stderr, \"NW05_SPECIALIZED_IMPLEMENTATION_MISMATCH\\n\");\n"
        "        return 70;\n"
        "    }\n"
        "    std::printf(\"NW05_LINK_MANIFEST_VERIFIED=1\\n\");\n"
        "    std::printf(\"NW05_RUNTIME_IMPLEMENTATION_MASK=%u\\n\", nw::player::PackagePlayer::specialized_implementation_mask());\n"
        + frozen_rpt5_verify +
        "    nw::player::PlayerConfig config;\n"
        + ("    config.allow_audio_package = true;\n" if manifest.get("audio") else "") +
        "    config.window_title = \"Nodewerk NW-05 Procedural Image\";\n"
        f"    config.width = {int(width)}u;\n"
        f"    config.height = {int(height)}u;\n"
        f"    config.present_sync_interval = {int(present_sync_interval)}u;\n"
        f"    config.query_optional_wave_ops = {'true' if link_wave_ops else 'false'};\n"
        f"    config.query_optional_fp16_shader_ops = {'true' if link_fp16 else 'false'};\n"
        f"    config.query_optional_int64_shader_ops = {'true' if link_int64 else 'false'};\n"
        f"    config.memory_budget_bytes = {int(memory_budget_bytes)}ULL;\n"
        "    unsigned long long max_frames = 0;\n"
        "    unsigned long long explicit_tick = 0;\n"
        "    bool has_explicit_tick = false;\n"
        + ("#if !NW_AUDIO_MEASURE_SYNTHESIS_ONLY\n"
           "    bool audio_evidence = false;\n#endif\n" if manifest.get("audio") else "") +
        "#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
        + ("    const char* film_capture = nullptr;\n" if film_controls else "") +
        ("    std::vector<std::uint64_t> stage_ticks;\n"
         "    bool cold_history = false;\n" if gpu_stage_controls else "") +
        "    bool emit_image_hash = false;\n"
        "#if NW07_CAPTURE_CONTROLS\n"
        "    std::string capture_directory;\n"
        "    std::vector<std::uint64_t> capture_ticks;\n"
        "#endif\n"
        "    for (int index = 1; index < argc; ++index) {\n"
        "        if (std::string(argv[index]) == \"--frames\" && index + 1 < argc) {\n"
        "            max_frames = std::strtoull(argv[++index], nullptr, 10);\n"
        "        } else if (std::string(argv[index]) == \"--tick\" && index + 1 < argc) {\n"
        "            explicit_tick = std::strtoull(argv[++index], nullptr, 10);\n"
        "            has_explicit_tick = true;\n"
        "        } else if (std::strcmp(argv[index], \"--borderless\") == 0) {\n"
        "            config.borderless_window = true;\n"
        "            config.maximized_window = false;\n"
        "        } else if (std::strcmp(argv[index], \"--maximized\") == 0) {\n"
        "            config.maximized_window = true;\n"
        "            config.borderless_window = false;\n"

        "        } else if (std::string(argv[index]) == \"--allow-software-adapter\") {\n"
        "            config.allow_software_adapter = true;\n"
        + ("        } else if (std::string(argv[index]) == \"--headless\") {\n"
           "            config.headless = true;\n"
           "            config.visible_window = false;\n"
           "            config.create_window = false;\n"
           "        } else if (std::strcmp(argv[index], \"--film-capture\") == 0 && index + 1 < argc) {\n"
           "            film_capture = argv[++index];\n"
           "            emit_image_hash = true;\n" if film_controls else "")
        + ("        } else if (std::strcmp(argv[index], \"--gpu-stage-profile\") == 0) {\n"
           "            config.profile_gpu_stages = true;\n"
           "        } else if (std::strcmp(argv[index], \"--gpu-stage-tick\") == 0) {\n"
           "            if (index + 1 >= argc) return 10;\n"
           "            const char* value = argv[++index]; char* end = nullptr;\n"
           "            const auto tick = std::strtoull(value, &end, 10);\n"
           "            if (*value < '0' || *value > '9' || *end != 0 || tick > 0xffffffffULL) return 10;\n"
           "            stage_ticks.push_back(tick);\n"
           "        } else if (std::strcmp(argv[index], \"--gpu-stage-cold-history\") == 0) {\n"
           "            cold_history = true;\n" if gpu_stage_controls else "")
        +
        "        } else if (std::string(argv[index]) == \"--force-non-aliased-plan\") {\n"
        "            config.force_non_aliased_plan = true;\n"
        "        } else if (std::string(argv[index]) == \"--validation\") {\n"
        "            config.enable_validation = true;\n"
        "        } else if (std::string(argv[index]) == \"--emit-image-hash\") {\n"
        "            emit_image_hash = true;\n"
        + ("#if !NW_AUDIO_MEASURE_SYNTHESIS_ONLY\n"
           "        } else if (std::strcmp(argv[index], \"--audio-evidence\") == 0) {\n"
           "            audio_evidence = true;\n#endif\n" if manifest.get("audio") else "") +
        "#if NW07_CAPTURE_CONTROLS\n"
        "        } else if (std::string(argv[index]) == \"--capture-dir\" && index + 1 < argc) {\n"
        "            capture_directory = argv[++index];\n"
        "        } else if (std::string(argv[index]) == \"--capture-tick\" && index + 1 < argc) {\n"
        "            capture_ticks.push_back(std::strtoull(argv[++index], nullptr, 10));\n"
        "#endif\n"
        "        }\n"
        "    }\n"
        "#else\n"
        "    for (int index = 1; index < argc; ++index) {\n"
        "        if (std::strcmp(argv[index], \"--frames\") == 0 && index + 1 < argc) {\n"
        "            max_frames = std::strtoull(argv[++index], nullptr, 10);\n"
        "        } else if (std::strcmp(argv[index], \"--tick\") == 0 && index + 1 < argc) {\n"
        "            explicit_tick = std::strtoull(argv[++index], nullptr, 10);\n"
        "            has_explicit_tick = true;\n"
        "        } else if (std::strcmp(argv[index], \"--borderless\") == 0) {\n"
        "            config.borderless_window = true;\n"
        "            config.maximized_window = false;\n"
        "        } else if (std::strcmp(argv[index], \"--maximized\") == 0) {\n"
        "            config.maximized_window = true;\n"
        "            config.borderless_window = false;\n"

        "        }\n"
        "    }\n"
        "#endif\n"
        + ("#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION && !NW_AUDIO_MEASURE_SYNTHESIS_ONLY\n"
           "    config.record_present_qpc = audio_evidence;\n#endif\n" if manifest.get("audio") and native_benchmark else "")
        + ("#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
           "    if (!stage_ticks.empty()) {\n"
           "        if (!config.profile_gpu_stages || has_explicit_tick || max_frames != 0) return 10;\n"
           "        has_explicit_tick = true;\n"
           "        config.profile_history_reuse = !cold_history;\n"
           "    } else if (cold_history) return 10;\n"
           "    if (config.profile_gpu_stages && !has_explicit_tick) {\n"
           "        std::fprintf(stderr, \"NW_GPU_STAGE_REQUIRES_FIXED_TICK\\n\");\n"
           "        return 10;\n"
           "    }\n"
           "#if NW07_CAPTURE_CONTROLS\n"
           "    if (config.profile_gpu_stages && !capture_ticks.empty()) return 10;\n"
           "#endif\n"
           + ("#if !NW_AUDIO_MEASURE_SYNTHESIS_ONLY\n"
              "    if (config.profile_gpu_stages && audio_evidence) return 10;\n"
              "#endif\n" if manifest.get("audio") else "")
           + "#endif\n" if gpu_stage_controls else "")
        + "    nw::player::PackagePlayer player(config);\n"
        + ("#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
           "    const auto startup_begin = std::chrono::steady_clock::now();\n"
           "#endif\n" if film_controls else "")
        +
        "    const auto status = player.initialize(embedded.bytes, embedded.size);\n"
        + ("#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
           "    const auto startup = std::chrono::steady_clock::now() - startup_begin;\n"
           "    std::printf(\"NW13_STARTUP_US=%lld\\n\", static_cast<long long>(\n"
           "        std::chrono::duration_cast<std::chrono::microseconds>(startup).count()));\n"
           "#endif\n" if film_controls else "")
        +
        "    if (status != nw::player::ExitCode::Success) {\n"
        "#if NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
        "        return static_cast<int>(status);\n"
        "#else\n"
        "        return player.Report(true);\n"
        "#endif\n"
        "    }\n"
        "#if NW07_CAPTURE_CONTROLS\n"
        "    if (!capture_ticks.empty()) {\n"
        "        const int capture_status = nw::player::nw07::WriteFixedTickCaptures(\n"
        "            &player, capture_directory, capture_ticks);\n"
        "        const auto capture_shutdown = player.shutdown();\n"
        "        if (capture_status != 0) return capture_status;\n"
        "        return capture_shutdown == nw::player::ExitCode::Success ? 0 : player.Report(true);\n"
        "    }\n"
        "#endif\n"
        "    if (has_explicit_tick) {\n"
        + ("#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
           "        const auto repeats = !stage_ticks.empty() ? static_cast<unsigned long long>(stage_ticks.size()) :\n"
           "            (config.profile_gpu_stages && max_frames != 0 ? max_frames : 1ULL);\n"
           "        for (unsigned long long repeat = 0; repeat < repeats; ++repeat) {\n"
           "            if (!stage_ticks.empty()) explicit_tick = stage_ticks[static_cast<std::size_t>(repeat)];\n"
           "#endif\n" if gpu_stage_controls else "")
        +
        "        const auto frame = player.renderAtTick(static_cast<std::uint64_t>(explicit_tick));\n"
        "        if (frame != nw::player::ExitCode::Success) {\n"
        "#if NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
        "            return static_cast<int>(frame);\n"
        "#else\n"
        "            return player.Report(true);\n"
        "#endif\n"
        "        }\n"
        + ("#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
           "        }\n"
           "        if (config.profile_gpu_stages && player.frames_rendered() != repeats) {\n"
           "            std::fprintf(stderr, \"NW_GPU_STAGE_INCOMPLETE_FRAMES\\n\");\n"
           "            return 60;\n"
           "        }\n"
           "#endif\n" if gpu_stage_controls else "")
        +
        "        std::printf(\"NW05_EXPLICIT_TICK=%llu\\n\", static_cast<unsigned long long>(explicit_tick));\n"
        "#ifdef _WIN32\n"
        + ("#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
           "        if (!config.headless) ::Sleep(1500u);\n"
           "#else\n" if film_controls else "") +
        "        ::Sleep(1500u);\n"
        + ("#endif\n" if film_controls else "") +
        "#else\n"
        "        std::this_thread::sleep_for(std::chrono::milliseconds(1500));\n"
        "#endif\n"
        "    } else {\n"
        + playback_loop +
        "    }\n"
        "#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
        "    if (emit_image_hash) {\n"
        "        std::vector<std::uint8_t> image;\n"
        "        const auto readback = player.readbackPresentedOutput(&image);\n"
        "        if (readback != nw::player::ExitCode::Success) {\n"
        "            std::fprintf(stderr, \"NW05_IMAGE_READBACK_FAILED=%d\\n\", static_cast<int>(readback));\n"
        "            const int reported = player.Report(true);\n"
        "            (void)player.shutdown();\n"
        "            return reported;\n"
        "        }\n"
        + ("        if (film_capture != nullptr) {\n"
           "            std::FILE* file = nullptr;\n"
           "#if defined(_MSC_VER)\n"
           "            if (::fopen_s(&file, film_capture, \"wb\") != 0) return 70;\n"
           "#else\n"
           "            file = std::fopen(film_capture, \"wb\");\n"
           "#endif\n"
           "            if (!file) return 70;\n"
           "            const auto written = std::fwrite(image.data(), 1, image.size(), file);\n"
           "            if (std::fclose(file) != 0 || written != image.size()) return 70;\n"
           "        }\n" if film_controls else "")
        +
        "        std::uint64_t hash = 1469598103934665603ULL;\n"
        "        std::uint64_t nonzero_bytes = 0u;\n"
        "        for (const std::uint8_t byte : image) {\n"
        "            if (byte != 0u) ++nonzero_bytes;\n"
        "            hash ^= static_cast<std::uint64_t>(byte);\n"
        "            hash *= 1099511628211ULL;\n"
        "        }\n"
        "        std::printf(\"NW05_IMAGE_BYTES=%llu\\n\", static_cast<unsigned long long>(image.size()));\n"
        "        std::printf(\"NW05_IMAGE_NONZERO_BYTES=%llu\\n\", static_cast<unsigned long long>(nonzero_bytes));\n"
        "        std::printf(\"NW05_IMAGE_FNV64=%016llx\\n\", static_cast<unsigned long long>(hash));\n"
        "    }\n"
        "#endif\n"
        "#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
        + ("    std::printf(\"NW14_SOURCE_WIDTH=%u\\nNW14_SOURCE_HEIGHT=%u\\nNW14_PRESENT_WIDTH=%u\\nNW14_PRESENT_HEIGHT=%u\\n\",\n"
           "        player.present_source_width(),player.present_source_height(),player.width(),player.height());\n"
           "    const auto& stats = player.allocation_stats();\n"
           "    std::printf(\"NW13_MANAGED_COMMITTED_BYTES=%llu\\n\", static_cast<unsigned long long>(\n"
           "        stats.engine_resource_bytes + stats.engine_upload_bytes));\n"
           if film_controls else "")
        +
        "    std::printf(\"NW05_ADAPTER=%s\\n\", player.queried_capabilities().adapter_description.c_str());\n"
        "    std::printf(\"NW05_DRIVER=%s\\n\", player.queried_capabilities().driver_version.c_str());\n"
        "    std::printf(\"NW05_VENDOR_ID=%u\\n\", player.queried_capabilities().vendor_id);\n"
        "    std::printf(\"NW05_DEVICE_ID=%u\\n\", player.queried_capabilities().device_id);\n"
        "    std::printf(\"NW05_ALIASED_PLAN=%d\\n\", player.using_aliased_plan() ? 1 : 0);\n"
        "    std::printf(\"NW05_ALIAS_BARRIERS=%llu\\n\", static_cast<unsigned long long>(player.resource_plan().alias_barriers.size()));\n"
        "    std::printf(\"NW05_ALIAS_ACTIVATIONS=%llu\\n\", static_cast<unsigned long long>(player.allocation_stats().alias_barrier_count));\n"
        "    std::printf(\"NW05_UAV_BARRIERS=%llu\\n\", static_cast<unsigned long long>(player.allocation_stats().uav_barrier_count));\n"
        "    std::printf(\"NW05_VALIDATION_ENABLED=%d\\n\", player.validation_enabled() ? 1 : 0);\n"
        "#endif\n"
        + (
            "    std::printf(\"NW05_HISTORY_SIMULATION_TICK=%llu\\n\", static_cast<unsigned long long>(player.history_simulation_tick()));\n"
            "    std::printf(\"NW05_HISTORY_PENDING_TICKS=%llu\\n\", static_cast<unsigned long long>(player.history_pending_ticks()));\n"
            if temporal_fixed_step
            else ""
        )
        +
        "    std::printf(\"NW05_PRESENT_SYNC_INTERVAL=%u\\n\", config.present_sync_interval);\n"
        "    const auto shutdown = player.shutdown();\n"
        "#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
        "    std::printf(\"NW05_FRAMES=%llu\\n\", static_cast<unsigned long long>(player.frames_rendered()));\n"
        "    std::printf(\"NW05_PRESENTS=%llu\\n\", static_cast<unsigned long long>(player.frames_presented()));\n"
        "    return shutdown == nw::player::ExitCode::Success ? 0 : player.Report(true);\n"
        "#else\n"
        "    return static_cast<int>(shutdown);\n"
        "#endif\n"
        "}\n"
        f"// package_sha256={package_sha256}\n"
        f"// link_manifest_sha256={'deferred' if deferred_manifest_binding else manifest_sha256}\n"
    )


# ---------------------------------------------------------------------------
# Export pipeline
# ---------------------------------------------------------------------------


def _compose_display_stream(package: nwp.NwpPackage) -> nwp.NwpPackage:
    """Append the established NW-04 display/present stream to a package.

    The input package is entirely graph-derived.  This function only appends
    the display-phase instructions required to observe the graph's UAV output;
    it never substitutes fixture resources, shaders, or output content.
    """
    initialization = list(package.initialization)
    uploaded = {
        instruction.operands[0].value
        for instruction in initialization
        if instruction.opcode == "init.upload_resource"
        and instruction.operands
        and instruction.operands[0].type == "resource_ref"
    }
    for resource in package.resources:
        if resource.usage not in {"cbv", "uav"} or resource.kind != "buffer":
            continue
        if resource.resource_id in uploaded:
            continue
        initialization.append(
            nwp.Instruction(
                "init.upload_resource",
                (nwp.InstructionOperand("resource_ref", resource.resource_id),),
            )
        )
    frame = list(package.frame)
    if package.parameters and not any(
        instruction.opcode == "frame.set_timeline" for instruction in frame
    ):
        frame.insert(
            0,
            nwp.Instruction(
                "frame.set_timeline",
                (
                    nwp.InstructionOperand(
                        "u32", package.parameters[0].parameter_id
                    ),
                    nwp.InstructionOperand("u64", 0),
                ),
            ),
        )
    outputs = [
        resource
        for resource in package.resources
        if resource.usage == "uav" and resource.kind == "buffer"
    ]
    if not outputs:
        raise ValueError("package has no UAV buffer output for display")
    present_ids = [
        instruction.operands[0].value
        for instruction in frame
        if instruction.opcode == "frame.present" and instruction.operands
    ]
    present_target = next(
        (
            resource
            for resource in outputs
            if present_ids and resource.resource_id == present_ids[0]
        ),
        None,
    )
    preferred = [resource for resource in outputs if resource.name == "output"]
    if present_target is not None:
        output = present_target
    elif len(preferred) == 1:
        output = preferred[0]
    elif len(outputs) == 1:
        output = outputs[0]
    else:
        raise ValueError(
            "graph package is ambiguous: multiple UAV buffer outputs exist and "
            "none is the compiler's explicit 'output' display target"
        )
    # If an authoring/compute package already carried a present instruction for
    # a non-UAV (or otherwise unusable) target, rewrite it to the package's
    # verified display output instead of leaving the old target in place.
    normalized_frame: list[nwp.Instruction] = []
    for instruction in frame:
        if instruction.opcode == "frame.present":
            normalized_frame.append(
                nwp.Instruction(
                    "frame.present",
                    (
                        nwp.InstructionOperand(
                            "resource_ref", output.resource_id
                        ),
                    ),
                )
            )
        else:
            normalized_frame.append(instruction)
    frame = normalized_frame
    if not any(instruction.opcode == "frame.barrier" for instruction in frame):
        barrier_index = next(
            (
                index
                for index, instruction in enumerate(frame)
                if instruction.opcode == "frame.set_descriptor_table"
            ),
            len(frame) - 1,
        )
        frame.insert(
            barrier_index + 1,
            nwp.Instruction(
                "frame.barrier",
                (
                    nwp.InstructionOperand("u32", 4),
                    nwp.InstructionOperand("resource_ref", output.resource_id),
                ),
            ),
        )
    if not any(instruction.opcode == "frame.present" for instruction in frame):
        frame.append(
            nwp.Instruction(
                "frame.present",
                (nwp.InstructionOperand("resource_ref", output.resource_id),),
            )
        )
    derived = nwp.derive_capability_requirements(
        package.resources,
        initialization,
        frame,
        package.shaders,
        package.root_signatures,
    )
    capability = replace(package.capability, **derived)
    capability = replace(
        capability,
        required_init_instructions=tuple(
            sorted({instruction.opcode for instruction in initialization})
        ),
        required_frame_instructions=tuple(
            sorted({instruction.opcode for instruction in frame})
        ),
    )
    capability = replace(
        capability, profile_fingerprint=capability.computed_profile_fingerprint()
    )
    return replace(
        package,
        capability=capability,
        initialization=initialization,
        frame=frame,
        flags=1,
    )


def _refresh_manifest_sha256(manifest: dict[str, Any]) -> None:
    manifest["manifest_sha256"] = "sha256:v1:" + hashlib.sha256(
        nwp.canonical_json_bytes(
            {key: value for key, value in manifest.items() if key != "manifest_sha256"}
        )
    ).hexdigest()


def _bind_specialized_manifest(image: bytes, manifest_data: bytes, *, frozen: bool) -> bytes:
    """Seal the one-link image; never edit instructions, imports or signed PEs.

    MSVC/clang-cl allocate the volatile record in a read-only .rdata
    subsection. Search the loaded bytes, not padding or arbitrary overlays.
    Only an exact, unique zero-valued record can be finalized. The runtime
    rejects an unfinalized image. Full PE facts are rechecked after sealing.
    """
    try:
        facts = dependency_check.parse_pe64_sections_and_imports(image)
        pe = struct.unpack_from("<I", image, 0x3C)[0]
        optional = pe + 24
        if facts["machine"] != 0x8664:
            raise ValueError("manifest binding requires x64 PE")
        if struct.unpack_from("<I", image, optional + 64)[0] != 0:
            raise ValueError("refusing to alter a checksummed PE")
        directories = struct.unpack_from("<I", image, optional + 108)[0]
        if directories > 4 and any(struct.unpack_from("<II", image, optional + 112 + 8 * 4)):
            raise ValueError("refusing to alter a signed PE")
        sections = [s for s in facts["sections"] if s["name"] == ".rdata"]
        if len(sections) != 1:
            raise ValueError("expected exactly one read-only .rdata section")
        section = sections[0]
        flags = section["characteristics_flags"]
        if flags & 0xA0000000 or not flags & 0x40000000 or not flags & 0x40:
            raise ValueError("manifest binding section must be initialized, read-only data")
        start = section["raw_ptr"]
        end = start + min(section["raw_size_bytes"], section["virtual_size_bytes"])
        if start <= 0 or end > len(image) or end <= start:
            raise ValueError("invalid manifest binding section extent")
        record = MANIFEST_BINDING_PLACEHOLDER
        data = image[start:end]
        position = data.find(record)
        if position < 0 or data.find(record, position + 1) != -1:
            raise ValueError("missing or duplicate unbound manifest record")
        slot = start + position + 8
        if slot % 8:
            raise ValueError("unaligned manifest binding slot")
        payload = hashlib.sha256(manifest_data).digest() if frozen else manifest_data
        value = _manifest_fnv64(payload)
        if value == 0:
            raise ValueError("manifest hash collides with the unbound sentinel")
        result = image[:slot] + struct.pack("<Q", value) + image[slot + 8:]
        if (len(result) != len(image) or
                dependency_check.parse_pe64_sections_and_imports(result) != facts):
            raise ValueError("manifest sealing changed the PE structure or imports")
        return result
    except (ValueError, KeyError, struct.error) as error:
        raise ExportError(f"specialized player manifest sealing failed: {error}",
                          dependency_path=["specialized_player", "manifest_binding"]) from error


def _link_specialized_manifest(template_path, package_bytes, manifest, profile_id,
                               *, memory_budget_bytes, width, height,
                               present_sync_interval, **build_options):
    """Single native link, exact import discovery, then deterministic sealing."""
    frozen = bool(build_options.get("frozen_embedded_specialization", False))
    # The non-frozen preprocessor path never consumes this package SHA.
    # Normalize it and the manifest comment so identical runtime specializations
    # can reuse Ninja's existing object and unbound image in a private root.
    package_sha = hashlib.sha256(package_bytes).hexdigest() if frozen else "0" * 64

    def source():
        return generate_player_source(
            package_sha256=package_sha, manifest_sha256=manifest["manifest_sha256"],
            manifest=manifest, memory_budget_bytes=memory_budget_bytes,
            width=width, height=height, present_sync_interval=present_sync_interval,
            deferred_manifest_binding=True)

    before = source()
    image = _build_specialized_player(template_path, before, manifest, profile_id, **build_options)
    imports = _pe_runtime_dependencies(image)
    manifest["retained"]["dependencies"] = imports
    manifest["dependencies_source"] = "specialized-pe-imports"
    _refresh_manifest_sha256(manifest)
    if source() != before:
        raise ExportError("dependency discovery changed generated executable semantics",
                          dependency_path=["specialized_player", "manifest_binding"])
    result = _bind_specialized_manifest(image, optimizer.manifest_bytes(manifest), frozen=frozen)
    if _pe_runtime_dependencies(result) != imports:
        raise ExportError("sealed executable changed its dependency closure",
                          dependency_path=["specialized_player", "imports"])
    return result


def _cmake_build_root_from_template(template_path: Path) -> Path:
    for candidate in (template_path.parent, *template_path.parents):
        if (candidate / "CMakeCache.txt").is_file():
            return candidate
    raise ExportError(
        "player template is not inside a configured CMake build tree",
        dependency_path=["specialized_player", "cmake_build_tree"],
    )


def _pe_runtime_dependencies(executable: bytes) -> list[str]:
    try:
        imports = dependency_check.parse_pe64_sections_and_imports(executable).get(
            "imports", []
        )
    except (ValueError, KeyError, struct.error) as exc:
        raise ExportError(
            f"specialized player PE dependency inspection failed: {exc}",
            dependency_path=["specialized_player", "imports"],
        ) from exc
    dependencies = sorted(
        {
            str(name).lower().removesuffix(".dll")
            for name in imports
            if str(name)
        }
    )
    if not dependencies:
        raise ExportError(
            "specialized player exposes no inspectable PE import closure",
            dependency_path=["specialized_player", "imports"],
        )
    return dependencies


_SPECIALIZED_TOOL_KEYS = (
    "CMAKE_COMMAND", "CMAKE_CXX_COMPILER", "CMAKE_LINKER",
    "CMAKE_TOOLCHAIN_FILE", "CMAKE_MAKE_PROGRAM", "NW_DXC_EXECUTABLE",
)


def _template_build_configuration(template_path: Path) -> dict[str, str]:
    """Read the exact toolchain/profile settings from the template build tree.

    Clean reproducibility builds must not inherit a stale CMake cache, but they
    still have to reproduce the same toolchain and profile decisions as the
    built template.  Only explicit, known cache entries are carried forward.
    """
    build_root = _cmake_build_root_from_template(template_path)
    cache_path = build_root / "CMakeCache.txt"
    values: dict[str, str] = {}
    for line in cache_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line or line.startswith(("#", "//")) or "=" not in line:
            continue
        key_type, value = line.split("=", 1)
        key = key_type.split(":", 1)[0].strip()
        if key in {
            *_SPECIALIZED_TOOL_KEYS,
            "CMAKE_BUILD_TYPE",
            "CMAKE_GENERATOR",
            "NW_ACTIVE_TOOLCHAIN_ID",
            "NW_BUILD_PROFILE",
            "NW_ENFORCE_PINNED_TOOLCHAIN",
            "NW_ENABLE_CRT_ELIMINATION_EXPERIMENT",
            "NW_USE_INBOX_UCRT",
            "NW07_CAPTURE_CONTROLS",
            "NW10_COMPACT_PACKAGE",
            "NW13_NATIVE_UHD_READER",
            "NW_CI_FAST_BUILD",
        }:
            values[key] = value
    # Older template caches predate the explicit reader option. Their effective
    # full-reader default is ON, which a fresh configure now writes explicitly.
    # Compare and propagate that same effective value across the cache upgrade.
    values.setdefault("NW13_NATIVE_UHD_READER", "ON")
    values.setdefault("NW_CI_FAST_BUILD", "OFF")
    if values.get("NW_ENFORCE_PINNED_TOOLCHAIN", "").upper() != "ON":
        raise ExportError(
            "release player template was configured without "
            "NW_ENFORCE_PINNED_TOOLCHAIN=ON; the release export cannot prove "
            "the frozen toolchain",
            dependency_path=["specialized_player", "toolchain_enforcement"],
        )
    for key in _SPECIALIZED_TOOL_KEYS:
        path = Path(values.get(key, ""))
        if not path.is_absolute() or not path.is_file():
            raise ExportError(f"release template has no resolved {key}; rebuild it with the pinned toolchain")
        values[key] = str(path.resolve())
    return values


def _specialized_tool_hashes(configuration: Mapping[str, str]) -> dict[str, str]:
    hashes = {}
    for key in _SPECIALIZED_TOOL_KEYS:
        with Path(configuration[key]).open("rb") as stream:
            hashes[key] = hashlib.file_digest(stream, "sha256").hexdigest()
    return hashes


CI_NATIVE_BUILD_JOBS = 2
_CI_BUILD_PARALLELISM = ContextVar("ci-native-export-build-parallelism", default=None)
_CI_FAST_EXPORT = ContextVar("ci-nonshipping-functional-export", default=False)


@contextmanager
def ci_functional_build():
    """Permit the separate, nonshipping test template only in a functional proof."""
    token = _CI_FAST_EXPORT.set(True)
    try:
        yield
    finally:
        _CI_FAST_EXPORT.reset(token)


@contextmanager
def bounded_ci_native_build(jobs=CI_NATIVE_BUILD_JOBS):
    """Apply the validated per-build Ninja cap only inside a controlled CI proof."""
    if type(jobs) is not int or jobs < 1:
        raise ValueError("controlled CMake jobs must be a positive integer")
    token = _CI_BUILD_PARALLELISM.set(jobs)
    try:
        yield
    finally:
        _CI_BUILD_PARALLELISM.reset(token)


def _build_specialized_player(
    template_path: Path,
    source_text: str,
    manifest: Mapping[str, Any],
    profile_id: str,
    *,
    build_root_override: Path | None = None,
    frozen_embedded_specialization: bool = False,
    audio_measure_synthesis_only: bool = False,
    film_inline_ray_payload_dir: str = "",
    streamline_include_dir: str = "",
) -> bytes:
    if audio_measure_synthesis_only and not manifest.get("audio"):
        raise ExportError("synthesis-only measurement requires audio manifest")
    if os.name != "nt":
        raise ExportError(
            "production specialized-player linking requires the pinned Windows build",
            dependency_path=["specialized_player", "platform"],
        )
    template_root = _cmake_build_root_from_template(template_path)
    build_root = (
        Path(build_root_override)
        if build_root_override is not None
        else template_root
    )
    parallelism = _CI_BUILD_PARALLELISM.get()
    if parallelism is not None and (build_root_override is None or build_root.resolve() == template_root.resolve()):
        raise ExportError("bounded native export requires a private specialized build root")
    build_root.mkdir(parents=True, exist_ok=True)
    inherited = _template_build_configuration(template_path)
    if inherited["NW_CI_FAST_BUILD"].upper() == "ON" and not _CI_FAST_EXPORT.get():
        raise ExportError("CI fast template is restricted to nonshipping functional proofs")
    if (inherited.get("NW10_COMPACT_PACKAGE", "OFF").upper() == "ON"
            and manifest.get("film_workload", {}).get("profile") == "production-v1"
            and manifest.get("present_geometry") == {"width": 3840, "height": 2160}):
        raise ExportError("native UHD requires the full non-compact package reader",
                          dependency_path=["native_uhd", "specialized_player", "NW10_COMPACT_PACKAGE"])
    if (inherited.get("NW13_NATIVE_UHD_READER", "ON").upper() != "ON"
            and manifest.get("film_workload", {}).get("profile") == "production-v1"
            and manifest.get("present_geometry") == {"width": 3840, "height": 2160}):
        raise ExportError("native UHD requires NW13_NATIVE_UHD_READER=ON",
                          dependency_path=["native_uhd", "specialized_player", "NW13_NATIVE_UHD_READER"])
    inherited_hashes = _specialized_tool_hashes(inherited)
    if build_root.resolve() != template_root.resolve() and (build_root / "CMakeCache.txt").exists():
        # Reject a reused child cache that already belongs to a different
        # toolchain. Do not silently repair it during configure.
        child_entries = (build_root / "CMakeCache.txt").read_text(encoding="utf-8").splitlines()
        for line in child_entries:
            if ":" not in line or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.split(":", 1)[0]
            if key in _SPECIALIZED_TOOL_KEYS and Path(value).resolve() != Path(inherited[key]):
                raise ExportError(f"stale specialized build cache for {key}; use a fresh build directory")
    generated_dir = build_root / "nw05-generated-src"
    generated_dir.mkdir(parents=True, exist_ok=True)
    source_path = generated_dir / f"{_profile_file_stem(profile_id)}.cpp"
    source_bytes = source_text.encode("utf-8")
    if not source_path.is_file() or source_path.read_bytes() != source_bytes:
        source_path.write_bytes(source_bytes)

    requirements = manifest.get("feature_requirements", {})
    flags = {
        "NW05_COMPILE_WAVE_OPS_QUERY": bool(requirements.get("wave_ops", False)),
        "NW05_COMPILE_FP16_SHADER_OPS_QUERY": bool(
            requirements.get("fp16_shader_ops", False)
        ),
        "NW05_COMPILE_INT64_SHADER_OPS_QUERY": bool(
            requirements.get("int64_shader_ops", False)
        ),
        **_specialized_implementation_flags(manifest),
    }
    configure = [inherited["CMAKE_COMMAND"]]
    if inherited.get("CMAKE_GENERATOR"):
        configure.extend(["-G", inherited["CMAKE_GENERATOR"]])
    configure.extend(
        [
            "-S",
            str(REPO_ROOT),
            "-B",
            str(build_root),
            f"-DNW05_GENERATED_PLAYER_SOURCE:FILEPATH={source_path}",
            "-DNW_GENERATED_PLAYER_AUDIO:BOOL=" + ("ON" if manifest.get("audio") else "OFF"),
            "-DNW_AUDIO_MEASURE_SYNTHESIS_ONLY:BOOL=" + ("ON" if audio_measure_synthesis_only else "OFF"),
            "-DNW05_FROZEN_EMBEDDED_SPECIALIZATION:BOOL="
            + ("ON" if frozen_embedded_specialization else "OFF"),
        ]
    )
    for name in (
        "CMAKE_TOOLCHAIN_FILE",
        "CMAKE_CXX_COMPILER",
        "CMAKE_LINKER",
        "CMAKE_BUILD_TYPE",
        "CMAKE_MAKE_PROGRAM",
        "NW_DXC_EXECUTABLE",
        "NW_BUILD_PROFILE",
        "NW_ENFORCE_PINNED_TOOLCHAIN",
        "NW_ENABLE_CRT_ELIMINATION_EXPERIMENT",
        "NW_USE_INBOX_UCRT",
        "NW07_CAPTURE_CONTROLS",
        "NW10_COMPACT_PACKAGE",
        "NW13_NATIVE_UHD_READER",
        "NW_CI_FAST_BUILD",
    ):
        if name in inherited:
            value = inherited[name]
            # CMake cache variable names are typed by CMake itself; FILEPATH
            # and BOOL are accepted as generic -D values.
            configure.append(f"-D{name}={value}")
    configure.extend(
        f"-D{name}:BOOL={'ON' if enabled else 'OFF'}"
        for name, enabled in sorted(flags.items())
    )
    if film_inline_ray_payload_dir:
        configure.append(f"-DNW13_INLINE_RAY_PAYLOAD_DIR:PATH={film_inline_ray_payload_dir}")
    # The inherited build directory may previously have linked an optional
    # variant. Always reset this option for an ordinary Common export.
    configure.append("-DNW_ENABLE_DLSS:BOOL=" + ("ON" if streamline_include_dir else "OFF"))
    if streamline_include_dir:
        configure.append(f"-DNW_STREAMLINE_INCLUDE_DIR:PATH={Path(streamline_include_dir).resolve()}")
    build = [inherited["CMAKE_COMMAND"], "--build", str(build_root), "--target", "nw05_generated_player"]
    hosted = sys.platform == "win32" and _process_environ.get("GITHUB_ACTIONS") == "true"
    if hosted:
        from ci.runner_budget import build_slots
        # An independently scheduled export cannot consume the full host
        # budget when its parent has divided that budget between workers.
        inner = parallelism if parallelism is not None else build_slots()
        configure.append(f"-DNW_CI_SPECIALIZED_LINK_THREADS={inner}")
        print(f"[specialized] {build_root}: Ninja={inner} link-budget={inner}", flush=True)
    if parallelism is not None:
        build.extend(("--parallel", str(parallelism)))
    for command in (configure, build):
        if command is build:
            # CMake may ignore a command-line compiler override in a toolchain
            # file. Inspect its effective cache before starting native linking.
            configured = _template_build_configuration(build_root / "staging/procedural_image_player/nw_procedural_image_player.exe")
            if configured != inherited or _specialized_tool_hashes(configured) != inherited_hashes:
                raise ExportError("specialized player effective toolchain/profile differs from its verified template")
        began = time.perf_counter()
        completed = subprocess.run(
            command,
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            # CMake/compiler output is UTF-8 on the pinned Windows toolchain,
            # but localized tool and linker messages can still contain bytes
            # that are not valid UTF-8 (for example a lone 0x88 from a legacy
            # code page).  Decode through one explicit policy so a diagnostic
            # failure is reported as readable text instead of an unrelated
            # UnicodeDecodeError.
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if completed.returncode != 0:
            raise ExportError(
                "specialized player configure/build failed: "
                + (completed.stderr.strip() or completed.stdout.strip()),
                dependency_path=["specialized_player", "build"],
            )

        if hosted:
            phase = "build" if command is build else "configure"
            print(f"[specialized] {phase} completed in {time.perf_counter()-began:.3f}s: {build_root}", flush=True)
            if command is build:
                # Successful native builds formerly discarded all linker output.
                # Keep the Ninja work/no-work and /TIME phase lines visible.
                for line in (completed.stdout + "\n" + completed.stderr).splitlines():
                    lowered = line.lower()
                    if any(term in lowered for term in ("time", "pass ", "linking", "no work to do", "code generation")):
                        print(f"[specialized] {line}", flush=True)

    executable = build_root / "nw05-generated" / "nw05_generated_player.exe"
    if not executable.is_file():
        raise ExportError(
            f"specialized player build did not produce '{executable}'",
            dependency_path=["specialized_player", "output"],
        )
    return executable.read_bytes()


_PACKAGE_RESOURCE_OPERATORS = {
    "nw.texture.procedural",
    "nw.buffer.recipe",
    "nw.mesh.recipe",
}

_PACKAGE_UPLOAD_OPERATORS = {
    "nw.residency.upload_texture",
    "nw.residency.upload_buffer",
    "nw.residency.upload_mesh",
    "nw.residency.cpu_to_gpu",
    "nw.residency.gpu_to_cpu",
}

_PACKAGE_RENDER_OPERATORS = {
    "nw.render.fullscreen",
    "nw.render.film",
    "nw.render.gbuffer",
    "nw.render.composite",
    "nw.render.present",
}


def _node_int(
    node: nw03.GraphNode,
    name: str,
    default: int,
    *,
    minimum: int = 1,
    maximum: int = 8192,
) -> int:
    tokens = node.params.get(name, [])
    if not tokens:
        return default
    text = tokens[0].strip()
    try:
        value = int(text, 0)
    except ValueError:
        try:
            numeric = float(text)
        except ValueError as exc:
            raise ExportError(
                f"node '{node.node_id}' parameter '{name}' is not numeric",
                dependency_path=["graph", node.node_id, name],
            ) from exc
        if not math.isfinite(numeric) or not numeric.is_integer():
            raise ExportError(
                f"node '{node.node_id}' parameter '{name}' is not an integer",
                dependency_path=["graph", node.node_id, name],
            )
        value = int(numeric)
    if not minimum <= value <= maximum:
        raise ExportError(
            f"node '{node.node_id}' parameter '{name}' {value} is outside "
            f"{minimum}..{maximum}",
            dependency_path=["graph", node.node_id, name],
        )
    return value


def _node_float(node: nw03.GraphNode, name: str, default: float) -> float:
    tokens = node.params.get(name, [])
    if not tokens:
        return default
    try:
        return float(tokens[0])
    except ValueError:
        return default


def _graph_render_dimensions(
    document: nw03.GraphDocument,
    optimized: optimizer.OptimizedGraph,
) -> tuple[int, int]:
    """Resolve the rendered raster, never the actual presentation window.

    Film uses the authored dispatch contract rather than legacy settings.

    The precedence below is part of the NW-06/NW-07 contract and must not be
    reordered by later graph passes:

    1. NW-07 presentation settings win.  If either ``nw07_output_width`` or
       ``nw07_output_height`` exists, the graph has explicitly opted into a
       presentation-sized render target.  The missing axis falls back to the
       NW-07 default (1920x1080); axes are never mixed with the material
       texture size.  This is what lets a 256x256 procedural material render
       into the certified 1920x1080 production surface.
    2. For the actual NW-06 raster path, an authored complete NW-06 output
       pair sets the raster independently of the material texture.
    3. Otherwise the first reachable NW-06 ``nw.texture.procedural`` or
       ``nw.texture.noise2d`` texture supplies both dimensions.  This preserves
       the NW-06 proof's 256x256 output semantics.
    4. Otherwise explicit NW-05 output settings apply, defaulting to 256x256.

    Keys are matched exactly.  A misspelled or newly introduced dimension key
    deliberately does not opt into presentation-sized output, so an accidental
    graph-pass rename cannot silently change the certified artifact size.
    """

    if any(node.operator_id in nw06_export.RENDER_OPERATORS for node in optimized.nodes):
        import nw06_raster
        return nw06_raster.effective_render_extent(document)

    film_roots = [document.nodes[node.node_id] for node in optimized.nodes
                  if node.operator_id == "nw.shader.film"]
    if film_roots:
        import nw13_film
        try:
            if len(film_roots) != 1:
                raise ValueError("a film export requires exactly one authored film root")
            return nw13_film.resolve_dispatch(document, film_roots[0]).extent
        except (KeyError, ValueError, TypeError) as error:
            raise ExportError(str(error), dependency_path=["graph", film_roots[0].node_id, "raster"]) from error

    def setting_dimension(name: str, default: int) -> int:
        raw = str(document.settings.get(name, default)).strip()
        try:
            value = float(raw)
        except ValueError:
            return default
        if not math.isfinite(value) or not value.is_integer():
            return default
        return max(1, min(8192, int(value)))

    nw07_dimension_keys = (NW07_OUTPUT_WIDTH_SETTING, NW07_OUTPUT_HEIGHT_SETTING)
    if any(name in document.settings for name in nw07_dimension_keys):
        # Deliberate precedence: NW-07 presentation dimensions override the
        # NW-06 material texture dimensions even when only one axis is present.
        return (
            setting_dimension(NW07_OUTPUT_WIDTH_SETTING, NW07_DEFAULT_OUTPUT_WIDTH),
            setting_dimension(NW07_OUTPUT_HEIGHT_SETTING, NW07_DEFAULT_OUTPUT_HEIGHT),
        )

    if nw06_export.uses_nw06(optimized):
        nw06_settings = nw03.normalise_nw06_settings(document.settings)
        if "nw06_output_width" in nw06_settings:
            return (int(nw06_settings["nw06_output_width"]),
                    int(nw06_settings["nw06_output_height"]))

    reachable = set(optimized.reachable_node_ids) | set(
        optimized.constants_folded
    )
    textures = [
        document.nodes[node_id]
        for node_id in sorted(document.nodes)
        if node_id in reachable
        and document.nodes[node_id].operator_id
        in {"nw.texture.procedural", "nw.texture.noise2d"}
    ]
    if textures:
        # NW-06 fallback: the material texture size is the render size unless
        # the graph opted into the distinct NW-07 presentation namespace above.
        return (
            _node_int(textures[0], "width", 256),
            _node_int(textures[0], "height", 256),
        )

    return (
        setting_dimension(NW05_OUTPUT_WIDTH_SETTING, NW05_DEFAULT_OUTPUT_WIDTH),
        setting_dimension(NW05_OUTPUT_HEIGHT_SETTING, NW05_DEFAULT_OUTPUT_HEIGHT),
    )


def _resource_format(format_name: str) -> str:
    return {
        "r8g8b8a8_unorm": "DXGI_FORMAT_R8G8B8A8_UNORM",
        "rgba32f": "DXGI_FORMAT_R32G32B32A32_FLOAT",
        "r32_uint": "DXGI_FORMAT_R32_UINT",
    }.get(format_name, "DXGI_FORMAT_R32_UINT")


def _parameter_type(values: Sequence[float]) -> str:
    return {1: "float", 2: "float2", 3: "float3", 4: "float4"}[len(values)]


def _parameter_value_bytes(values: Sequence[float]) -> bytes:
    return struct.pack("<" + "f" * len(values), *values)


def _numeric_parameter_values(node: nw03.GraphNode) -> dict[str, tuple[float, ...]]:
    result: dict[str, tuple[float, ...]] = {}
    skip = {"expression", "keys", "interpolation", "format", "entries"}
    for name in sorted(node.params):
        if name.startswith("__") or name in skip:
            continue
        tokens: list[str] = []
        for token in node.params[name]:
            tokens.extend(part for part in token.replace(",", " ").split() if part)
        try:
            values = tuple(float(token) for token in tokens)
        except ValueError:
            continue
        if 1 <= len(values) <= 4:
            result[name] = values
    return result


_PACKAGE_SUPPORTED_UNSUPPORTED = {
    "nw.readback.scalar",
    "nw.render.composite",
}

_FORMAT_BYTES_PER_ELEMENT = {
    "DXGI_FORMAT_R8G8B8A8_UNORM": 4,
    "DXGI_FORMAT_R32G32B32A32_FLOAT": 16,
    "DXGI_FORMAT_R32_UINT": 4,
    "DXGI_FORMAT_D32_FLOAT": 4,
}


def _texture_storage_bytes(
    width: int,
    height: int,
    *,
    depth: int = 1,
    array_size: int = 1,
    mip_levels: int = 1,
    bytes_per_element: int = 4,
) -> int:
    total = 0
    for mip in range(max(1, mip_levels)):
        level_width = max(1, width >> mip)
        level_height = max(1, height >> mip)
        level_depth = max(1, depth >> mip) if depth > 1 else 1
        total += (
            level_width
            * level_height
            * level_depth
            * max(1, array_size)
            * max(1, bytes_per_element)
        )
    return max(1, total)


def _shader_execution_plan(
    shader_rows: Sequence[Mapping[str, Any]],
    shader_records: Sequence[nwp.ShaderRecord],
) -> tuple[list[str], list[dict[str, Any]]]:
    if all(row.get("shader_id") is not None for row in shader_rows):
        rows = sorted(shader_rows, key=lambda item: int(item["shader_id"]))
    else:
        rows = sorted(
            shader_rows,
            key=lambda item: str(item.get("specialization_id", "")),
        )
    ordered_records = sorted(shader_records, key=lambda item: item.shader_id)
    if len(rows) != len(ordered_records):
        raise ExportError(
            "compile report and package disagree about compiled shader count",
            dependency_path=["graph", "shader", "compile_report"],
        )
    records_by_blob: dict[str, list[nwp.ShaderRecord]] = {}
    records_by_id = {record.shader_id: record for record in ordered_records}
    for record in ordered_records:
        records_by_blob.setdefault(
            hashlib.sha256(record.blob).hexdigest(), []
        ).append(record)
    roots: list[str] = []
    execution: list[dict[str, Any]] = []
    for row in rows:
        specialization_id = str(row["specialization_id"])
        root = str(row.get("execution_root") or specialization_id)
        blob_sha256 = str(row.get("blob_sha256", ""))
        report_shader_id = row.get("shader_id")
        record = None
        if report_shader_id is not None:
            record = records_by_id.get(int(report_shader_id))
            if record is not None and blob_sha256 and (
                hashlib.sha256(record.blob).hexdigest() != blob_sha256
            ):
                record = None
        if record is None:
            candidates = records_by_blob.get(blob_sha256)
            if not candidates:
                raise ExportError(
                    "compile report shader blob does not exist in the package",
                    dependency_path=[
                        "graph",
                        "shader",
                        specialization_id,
                        "blob_sha256",
                    ],
                )
            record = candidates.pop(0)
        if root not in roots:
            roots.append(root)
        execution.append(
            {
                "root": root,
                "specialization_id": specialization_id,
                "shader_id": record.shader_id,
                "execution_order": int(row.get("execution_order", 0)),
                "output_region": int(row.get("output_region", 0)),
                "region_count": max(1, int(row.get("region_count", 1))),
                "unfused": bool(row.get("unfused", False)),
            }
        )
    return sorted(roots), execution


def _append_render_output_clone(
    resources: list[nwp.ResourceDescriptor],
    *,
    source_resource_id: int,
    new_resource_id: int,
    render_node_id: str,
) -> int:
    """Clone the output resource resolved for a repeated render instance.

    The source may come from the direct shader-root allocation or from an
    already-lowered producer output.  Using the resolved resource identity
    keeps repeated render instances independent without assuming that every
    valid path is present in resource_by_shader.
    """
    template = next(
        (
            resource
            for resource in resources
            if resource.resource_id == source_resource_id
        ),
        None,
    )
    if template is None:
        raise ExportError(
            f"render node '{render_node_id}' resolved missing output resource "
            f"{source_resource_id}",
            dependency_path=["graph", render_node_id, "output"],
        )
    resources.append(nwp.replace(template, resource_id=new_resource_id))
    return new_resource_id


def _build_graph_derived_package(
    document: nw03.GraphDocument,
    optimized: optimizer.OptimizedGraph,
    compiled_package: nwp.NwpPackage,
    compile_report: Mapping[str, Any],
    *,
    width: int,
    height: int,
    dispatch_groups: tuple[int, int, int],
) -> nwp.NwpPackage:
    """Lower reachable graph semantics into the existing .nwp v1 payload.

    Shader roots get independent UAV destinations.  Resource recipes become
    actual SRV allocations, upload nodes bind to their producer resource, and
    render nodes resolve their declared input dependencies.  Operations with no
    implemented package lowering fail closed rather than silently becoming
    metadata parameters.
    """
    used_operators = {node.operator_id for node in optimized.nodes}
    # Export only semantics the current package/player actually executes.
    # Rich resource/material/mesh/camera/render operators are valid NW-02
    # authoring vocabulary, but until their consumers exist NW-05 must reject
    # them instead of publishing metadata-only semantics.
    supported = (
        set(nw03.SHADER_OPERATORS)
        | {
            "nw.texture.procedural",
            "nw.residency.upload_texture",
            "nw.render.fullscreen",
            "nw.render.film",
            "nw.render.present",
        }
    )
    if "nw.shader.film" in used_operators:
        supported.update(operator for operator in used_operators if operator.startswith("nw.geom."))
    unsupported = sorted(used_operators - supported)
    if unsupported:
        raise ExportError(
            "reachable graph uses an operator with no package lowering",
            [
                nwp.package_diagnostic(
                    "missing_implementation",
                    f"no executable .nwp v1 lowering for {operator_id}",
                )
                for operator_id in unsupported
            ],
            dependency_path=["graph", unsupported[0]],
        )

    initialization_shaders = sorted(
        node.node_id
        for node in optimized.nodes
        if node.operator_id in nw03.SHADER_OPERATORS
        and node.frequency == "initialization"
    )
    if initialization_shaders:
        raise ExportError(
            "initialization-frequency shader execution is not representable by "
            "the .nwp v1 player",
            [
                nwp.package_diagnostic(
                    "missing_implementation",
                    f"shader node {node_id} requires initialization-phase dispatch",
                )
                for node_id in initialization_shaders
            ],
            dependency_path=["graph", initialization_shaders[0], "frequency"],
        )

    shader_rows = sorted(
        compile_report.get("fixture", {}).get("shaders", []),
        key=lambda item: item.get("specialization_id", ""),
    )
    shader_records = sorted(compiled_package.shaders, key=lambda item: item.shader_id)
    if not shader_rows or not shader_records:
        raise ExportError(
            "graph lowering produced no compiled shader rows",
            dependency_path=["graph", "shader"],
        )

    params = nwp.ResourceDescriptor(
        resource_id=1,
        name="params",
        kind="buffer",
        format="DXGI_FORMAT_R32G32B32A32_FLOAT",
        usage="cbv",
        pass_family=nw03.PASS_FAMILY,
        binding_slot=0,
        binding_space=0,
        size_bytes=256,
    )
    resources: list[nwp.ResourceDescriptor] = [params]
    resource_by_node: dict[str, int] = {}
    texture_seed_by_resource: dict[int, int] = {}
    resource_by_output: dict[tuple[str, str], int] = {}
    resource_by_shader: dict[str, int] = {}
    next_resource_id = 2
    specs, shader_execution = _shader_execution_plan(shader_rows, shader_records)
    for spec in specs:
        root = document.nodes.get(spec)
        if root is not None and root.frequency == "initialization":
            raise ExportError(
                f"initialization-frequency shader root '{spec}' has no "
                "initialization-phase dispatch instruction in the .nwp v1 "
                "player",
                dependency_path=["graph", spec, "frequency"],
            )

    # One UAV allocation per terminal shader root. Rejected/unmeasured fusion
    # uses multiple deterministic image-sized regions inside that allocation:
    # dependencies write non-zero regions, while the final root always writes
    # region zero so presentation/readback sees the canonical output.
    for spec in specs:
        region_count = max(
            (
                int(item["region_count"])
                for item in shader_execution
                if item["root"] == spec
            ),
            default=1,
        )
        resource_by_shader[spec] = next_resource_id
        resources.append(
            nwp.ResourceDescriptor(
                resource_id=next_resource_id,
                name="output",
                kind="buffer",
                format="DXGI_FORMAT_R32_UINT",
                usage="uav",
                pass_family=nw03.PASS_FAMILY,
                binding_slot=0,
                binding_space=0,
                size_bytes=width * height * 16 * region_count,
            )
        )
        next_resource_id += 1

    reachable = set(optimized.reachable_node_ids) | set(optimized.constants_folded)
    for node_id in sorted(document.nodes):
        if node_id not in reachable:
            continue
        node = document.nodes[node_id]
        if node.operator_id == "nw.texture.procedural":
            format_name = node.params.get("format", ["r8g8b8a8_unorm"])[0]
            resource_format = _resource_format(format_name)
            if resource_format not in {
                "DXGI_FORMAT_R8G8B8A8_UNORM",
                "DXGI_FORMAT_R32G32B32A32_FLOAT",
            }:
                raise ExportError(
                    f"procedural texture '{node_id}' uses unsupported sampled "
                    f"format '{format_name}'",
                    dependency_path=["graph", node_id, "format"],
                )
            texture_width = _node_int(node, "width", 256)
            texture_height = _node_int(node, "height", 256)
            texture_seed = _node_int(
                node, "seed", 0, minimum=0, maximum=0xFFFFFFFF
            )
            resource_by_node[node_id] = next_resource_id
            texture_seed_by_resource[next_resource_id] = texture_seed
            resources.append(
                nwp.ResourceDescriptor(
                    resource_id=next_resource_id,
                    name=f"texture_{node_id}",
                    kind="texture2d",
                    format=resource_format,
                    usage="srv",
                    pass_family=nw03.PASS_FAMILY,
                    binding_slot=0,
                    binding_space=0,
                    size_bytes=_texture_storage_bytes(
                        texture_width,
                        texture_height,
                        bytes_per_element=_FORMAT_BYTES_PER_ELEMENT[resource_format],
                    ),
                    width=texture_width,
                    height=texture_height,
                )
            )
            next_resource_id += 1

    uploaded_resources: list[int] = []
    for node_id in sorted(document.nodes):
        if node_id not in reachable:
            continue
        node = document.nodes[node_id]
        if node.operator_id not in _PACKAGE_UPLOAD_OPERATORS:
            continue
        if node.frequency != "initialization":
            raise ExportError(
                f"upload node '{node_id}' is frequency '{node.frequency}'; "
                "the .nwp v1 player supports initialization uploads only",
                dependency_path=["graph", node_id, "frequency"],
            )
        connection = next(iter(sorted(node.inputs.values())), None)
        source_id = resource_by_node.get(connection[0]) if connection else None
        if source_id is None:
            raise ExportError(
                f"upload node '{node_id}' has no lowered producer resource",
                dependency_path=["graph", node_id, "input"],
            )
        if node.operator_id != "nw.residency.upload_texture":
            raise ExportError(
                f"upload node '{node_id}' has no executable package lowering",
                dependency_path=["graph", node_id],
            )
        source_resource = next(
            resource for resource in resources if resource.resource_id == source_id
        )
        if source_resource.kind != "texture2d":
            raise ExportError(
                f"texture upload node '{node_id}' does not resolve to texture2d",
                dependency_path=["graph", node_id, "texture"],
            )
        resource_by_node[node_id] = source_id
        uploaded_resources.append(source_id)

    # Render dependencies resolve to the resource produced by their declared
    # input nodes.  Present follows its image input rather than "last dispatch".
    node_lookup = optimized.node_map()
    texture_by_render: dict[str, int] = {}
    render_outputs_by_shader: dict[str, list[int]] = {}
    for node in sorted(document.nodes.values(), key=lambda item: item.node_id):
        if node.operator_id not in _PACKAGE_RENDER_OPERATORS:
            continue
        if node.frequency == "initialization":
            raise ExportError(
                f"render node '{node.node_id}' is initialization-frequency; "
                "the .nwp v1 player has no initialization-phase dispatch",
                dependency_path=["graph", node.node_id, "frequency"],
            )
        if node.operator_id in {"nw.render.composite", "nw.render.gbuffer"}:
            raise ExportError(
                f"render node '{node.node_id}' has no complete package output "
                "lowering",
                dependency_path=["graph", node.node_id],
            )
        shader_connection = node.inputs.get("shader")
        if shader_connection is not None:
            source = node_lookup.get(shader_connection[0])
            spec = source.node_id if source is not None else shader_connection[0]
            output_id = resource_by_shader.get(spec)
            if output_id is None:
                output_id = resource_by_output.get((shader_connection[0], "image"))
            if output_id is None:
                raise ExportError(
                    f"render node '{node.node_id}' has no lowered shader output",
                    dependency_path=["graph", node.node_id, "shader"],
                )
            render_outputs = render_outputs_by_shader.setdefault(spec, [])
            if render_outputs:
                output_id = _append_render_output_clone(
                    resources,
                    source_resource_id=output_id,
                    new_resource_id=next_resource_id,
                    render_node_id=node.node_id,
                )
                next_resource_id += 1
            render_outputs.append(output_id)
            resource_by_output[(node.node_id, "image")] = output_id
        if node.operator_id == "nw.render.fullscreen":
            texture_connection = node.inputs.get("texture")
            if texture_connection is None:
                raise ExportError(
                    f"fullscreen render node '{node.node_id}' has no texture input",
                    dependency_path=["graph", node.node_id, "texture"],
                )
            if texture_connection[0] not in resource_by_node:
                raise ExportError(
                    f"fullscreen render node '{node.node_id}' references an "
                    "unlowered texture",
                    dependency_path=["graph", node.node_id, "texture"],
                )
            candidate_id = resource_by_node[texture_connection[0]]
            candidate = next(
                (
                    resource
                    for resource in resources
                    if resource.resource_id == candidate_id
                ),
                None,
            )
            source_node = document.nodes.get(texture_connection[0])
            if (
                source_node is not None
                and source_node.operator_id == "nw.texture.procedural"
            ):
                raise nw03.CompilerError(
                    f"fullscreen render node '{node.node_id}' must bind procedural "
                    "textures through nw.residency.upload_texture"
                )
            if (
                candidate is None or candidate.kind != "texture2d"
            ) and source_node is not None:
                producer = next(iter(sorted(source_node.inputs.values())), None)
                producer_id = (
                    resource_by_node.get(producer[0])
                    if producer is not None
                    else None
                )
                producer_resource = next(
                    (
                        resource
                        for resource in resources
                        if resource.resource_id == producer_id
                    ),
                    None,
                )
                if (
                    producer_resource is not None
                    and producer_resource.kind == "texture2d"
                ):
                    candidate = producer_resource
            if candidate is None or candidate.kind != "texture2d":
                raise ExportError(
                    f"fullscreen render node '{node.node_id}' does not "
                    "resolve to a texture2d producer resource",
                    dependency_path=["graph", node.node_id, "texture"],
                )
            shader_connection_for_texture = node.inputs.get("shader")
            texture_spec = (
                node_lookup.get(shader_connection_for_texture[0]).node_id
                if shader_connection_for_texture is not None
                and node_lookup.get(shader_connection_for_texture[0]) is not None
                else (
                    shader_connection_for_texture[0]
                    if shader_connection_for_texture is not None
                    else None
                )
            )
            if texture_spec is None:
                raise ExportError(
                    f"fullscreen render node '{node.node_id}' has no shader "
                    "root for texture binding",
                    dependency_path=["graph", node.node_id, "shader"],
                )
            texture_by_render[node.node_id] = candidate.resource_id

    def shader_for_render_node(node_id: str) -> str | None:
        node = document.nodes.get(node_id)
        if node is None:
            return None
        connection = node.inputs.get("shader")
        if connection is not None:
            source = node_lookup.get(connection[0])
            return source.node_id if source is not None else connection[0]
        image = node.inputs.get("image")
        if image is not None:
            source = node_lookup.get(image[0])
            if source is not None and source.node_id in resource_by_shader:
                return source.node_id
            for (producer, _port), _resource_id in resource_by_output.items():
                if producer == image[0]:
                    producer_node = document.nodes.get(producer)
                    if producer_node is not None:
                        shader = producer_node.inputs.get("shader")
                        if shader is not None:
                            source = node_lookup.get(shader[0])
                            return (
                                source.node_id if source is not None else shader[0]
                            )
        return None

    film_clock = "nw.shader.film" in used_operators
    parameters: list[nwp.ParameterRecord] = [
        nwp.ParameterRecord(
            parameter_id=1,
            name="time",
            type="uint" if film_clock else "float",
            phase="frame",
            component_count=1,
            value=bytes(4),
            timeline_start_frame=0,
            timeline_end_frame=0,
            timeline_step=0,
            timeline_interpolation="none",
        )
    ]
    next_parameter_id = 2
    for name, value in (
        ("nw05.present.width", width),
        ("nw05.present.height", height),
    ):
        parameters.append(
            nwp.ParameterRecord(
                parameter_id=next_parameter_id,
                name=name,
                type="uint",
                phase="initialization",
                component_count=1,
                value=struct.pack("<I", int(value)),
                timeline_start_frame=0,
                timeline_end_frame=0,
                timeline_step=0,
                timeline_interpolation="none",
            )
        )
        next_parameter_id += 1
    for resource_id, seed in sorted(texture_seed_by_resource.items()):
        parameters.append(
            nwp.ParameterRecord(
                parameter_id=next_parameter_id,
                name=f"nw05.texture_seed.{resource_id}",
                type="uint",
                phase="initialization",
                component_count=1,
                value=struct.pack("<I", seed),
                timeline_start_frame=0,
                timeline_end_frame=0,
                timeline_step=0,
                timeline_interpolation="none",
            )
        )
        next_parameter_id += 1
    node_by_id = {node.node_id: node for node in optimized.nodes}
    for node_id in sorted(document.nodes):
        if node_id not in reachable:
            continue
        node = document.nodes[node_id]
        if node.operator_id in (set(nw03.SHADER_OPERATORS) | _PACKAGE_RENDER_OPERATORS):
            continue
        values_by_name: dict[str, tuple[float, ...]] = {}
        optimized_node = node_by_id.get(node_id)
        if optimized_node is not None and optimized_node.constant:
            for port, values in sorted(optimized_node.constant.items()):
                if 1 <= len(values) <= 4:
                    values_by_name[f"const_{port}"] = tuple(values)
        values_by_name.update(_numeric_parameter_values(node))
        for name, values in sorted(values_by_name.items()):
            parameters.append(
                nwp.ParameterRecord(
                    parameter_id=next_parameter_id,
                    name=f"nw05.{node_id}.{name}",
                    type=_parameter_type(values),
                    phase=(
                        "initialization"
                        if node.frequency == "initialization"
                        else "frame"
                    ),
                    component_count=len(values),
                    value=_parameter_value_bytes(values),
                    timeline_start_frame=0,
                    timeline_end_frame=0,
                    timeline_step=0,
                    timeline_interpolation="none",
                )
            )
            next_parameter_id += 1

    table_parameter=next((p for p in compiled_package.parameters if p.type=="film_scene_v1"),None)
    prepared_resource=next((r for r in compiled_package.resources if r.name=="film_prepared"),None)
    prepare_id=next((s.shader_id for s in shader_records if s.entry_point=="FilmPrepare"),None)
    refit_id=next((s.shader_id for s in shader_records if s.entry_point=="FilmRefit"),None)
    particle_id=next((s.shader_id for s in shader_records if s.entry_point=="FilmParticles"),None)
    prepared_groups=refit_grid=particle_grid=None
    if table_parameter is not None:
        from film_scene_table import RESOURCE_ID
        if any(r.resource_id==RESOURCE_ID for r in resources) or texture_by_render:
            raise ExportError("film scene input cannot alias another graph input")
        resources.append(next(r for r in compiled_package.resources if r.resource_id==RESOURCE_ID))
        uploaded_resources.append(RESOURCE_ID)
        parameters.append(nwp.replace(table_parameter,parameter_id=next_parameter_id))
        if prepared_resource is not None:
            from film_scene_table import prepared_layout_from_blob,refit_groups_from_blob,particle_groups_from_blob
            if prepare_id is None or any(r.resource_id==prepared_resource.resource_id for r in resources):
                raise ExportError("prepared film state cannot alias another graph resource")
            resources.append(prepared_resource)
            _,prepared_groups=prepared_layout_from_blob(table_parameter.value,False,refit=refit_id is not None,
                                                       particles=particle_id is not None)
            if refit_id is not None:
                if refit_id!=prepare_id+1:
                    raise ExportError("refit shader must follow prepared shader identity")
                refit_grid=refit_groups_from_blob(table_parameter.value,False)
            if particle_id is not None:
                if refit_id is None or particle_id!=refit_id+1:
                    raise ExportError("particle shader must follow refit shader identity")
                particle_grid=particle_groups_from_blob(table_parameter.value,False)
                if particle_grid is None:
                    raise ExportError("particle projection requires a nonempty velocity table")
    root_signatures = list(compiled_package.root_signatures)
    if not root_signatures:
        raise ExportError(
            "compiled package has no root signature",
            dependency_path=["graph", "root_signature"],
        )
    root_signature = root_signatures[0]
    texture_ids = set(texture_by_render.values())
    if texture_ids:
        # RootBinding names are semantic names for the fixed pass-family slot,
        # not unique resource identities. Multiple texture resources may share
        # t0 as long as frame.set_descriptor_table binds exactly one resource
        # before each dispatch; resource_id preserves the per-pass identity.
        resources = [
            nwp.replace(resource, name="input")
            if resource.resource_id in texture_ids
            else resource
            for resource in resources
        ]
        bindings = list(root_signature.bindings) + [
            nwp.RootBinding("input", "srv", 0, 0, 2)
        ]
        root_signature = nwp.replace(
            root_signature,
            bindings=tuple(bindings),
            blob=nwp.make_root_signature_blob(
                root_signature.family, bindings
            ),
            dword_cost=root_signature.dword_cost + 1,
        )
        root_signatures[0] = root_signature

    initialization: list[nwp.Instruction] = [
        nwp.Instruction(
            "init.create_resource",
            (nwp.InstructionOperand("resource_ref", resource.resource_id),),
        )
        for resource in resources
    ]
    initialization.append(
        nwp.Instruction(
            "init.create_root_signature",
            (
                nwp.InstructionOperand(
                    "root_signature_ref", root_signature.root_signature_id
                ),
            ),
        )
    )
    initialization.append(
        nwp.Instruction(
            "init.upload_resource",
            (nwp.InstructionOperand("resource_ref", 1),),
        )
    )
    for resource_id in sorted(set(uploaded_resources)):
        initialization.append(
            nwp.Instruction(
                "init.upload_resource",
                (nwp.InstructionOperand("resource_ref", resource_id),),
            )
        )
    for shader in shader_records:
        initialization.append(
            nwp.Instruction(
                "init.create_pipeline",
                (
                    nwp.InstructionOperand("shader_ref", shader.shader_id),
                    nwp.InstructionOperand(
                        "root_signature_ref", shader.root_signature_id
                    ),
                ),
            )
        )

    frame: list[nwp.Instruction] = [
        nwp.Instruction(
            "frame.set_timeline",
            (
                nwp.InstructionOperand("u32", parameters[0].parameter_id),
                nwp.InstructionOperand("u64", 0),
            ),
        ),
        nwp.Instruction(
            "frame.set_root_signature",
            (
                nwp.InstructionOperand(
                    "root_signature_ref", root_signature.root_signature_id
                ),
            ),
        ),
        nwp.Instruction(
            "frame.set_root_constants",
            (
                nwp.InstructionOperand("u32", 0),
                nwp.InstructionOperand("resource_ref", 1),
                nwp.InstructionOperand("u32", 4),
            ),
        ),
    ]
    dispatch_passes: list[tuple[str | None, str]] = []
    rendered_specs: set[str] = set()
    ordered_partitions = (
        list(optimized.partitions.get("initialization", ()))
        + list(optimized.partitions.get("frame", ()))
    )
    for node_id in ordered_partitions:
        node = document.nodes.get(node_id)
        if node is None or node.operator_id not in _PACKAGE_RENDER_OPERATORS:
            continue
        if node.operator_id == "nw.render.present":
            continue
        spec = shader_for_render_node(node_id)
        if spec in resource_by_shader:
            # Render nodes are execution instances. One compiled shader may be
            # dispatched repeatedly with different resource bindings.
            dispatch_passes.append((node_id, spec))
            rendered_specs.add(spec)
    # Shader-only graphs still execute roots that have no render pass.
    for spec in specs:
        if spec not in rendered_specs:
            dispatch_passes.append((None, spec))
    if not dispatch_passes:
        raise ExportError(
            "reachable graph has no executable shader root",
            dependency_path=["graph", "shader"],
        )

    screen_entries={s.shader_id:s.entry_point for s in shader_records if s.entry_point.startswith("FilmSurface")}
    screen_grids={}
    if screen_entries:
        from film_surface_screen import entry_groups
        screen_grids={shader_id:entry_groups(entry,width,height) for shader_id,entry in screen_entries.items()}

    last_dispatch_output_id: int | None = None
    prepared_done=False
    for render_node_id, spec in dispatch_passes:
        output_id = (
            resource_by_output.get((render_node_id, "image"))
            if render_node_id is not None
            else None
        )
        if output_id is None:
            output_id = resource_by_shader[spec]
        last_dispatch_output_id = output_id
        executions = sorted(
            (item for item in shader_execution if item["root"] == spec),
            key=lambda item: (
                int(item["execution_order"]),
                str(item["specialization_id"]),
            ),
        )
        if not executions:
            raise ExportError(
                f"shader root '{spec}' has no compiled execution plan",
                dependency_path=["graph", spec, "shader"],
            )
        frame.append(
            nwp.Instruction(
                "frame.set_descriptor_table",
                (
                    nwp.InstructionOperand("u32", 1),
                    nwp.InstructionOperand("string", "cbv_srv_uav"),
                    nwp.InstructionOperand("resource_ref", output_id),
                ),
            )
        )
        texture_id = (
            texture_by_render.get(render_node_id)
            if render_node_id is not None
            else None
        )
        if table_parameter is not None:
            texture_id=RESOURCE_ID
        if texture_id is not None:
            frame.append(
                nwp.Instruction(
                    "frame.set_descriptor_table",
                    (
                        nwp.InstructionOperand("u32", 2),
                        nwp.InstructionOperand("string", "cbv_srv_uav"),
                        nwp.InstructionOperand("resource_ref", texture_id),
                    ),
                )
            )
        if prepared_resource is not None and not prepared_done:
            frame.extend(nwp.prepared_scene_commands(prepared_groups,prepare_id,refit_groups=refit_grid,
                                                      particle_groups=particle_grid))
            prepared_done=True
        for execution in executions:
            shader_id=int(execution["shader_id"])
            if shader_id in (prepare_id,refit_id,particle_id):
                continue
            # The output remains full sized; each post kernel nevertheless
            # has its own admitted raster launch (full, half, or quarter).
            groups=screen_grids.get(shader_id,dispatch_groups)
            if shader_id in screen_grids:
                frame.append(nwp.Instruction("frame.barrier",(nwp.InstructionOperand("u32",4),nwp.InstructionOperand("resource_ref",7))))
            frame.extend(
                [
                    nwp.Instruction(
                        "frame.barrier",
                        (
                            nwp.InstructionOperand("u32", 4),
                            nwp.InstructionOperand("resource_ref", output_id),
                        ),
                    ),
                    nwp.Instruction(
                        "frame.dispatch",
                        (
                            *(nwp.InstructionOperand("u32", group) for group in groups),
                            nwp.InstructionOperand("shader_ref", shader_id),
                        ),
                    ),
                ]
            )

    present_target: int | None = None
    for node in document.nodes.values():
        if node.operator_id != "nw.render.present":
            continue
        connection = node.inputs.get("image")
        if connection is None:
            continue
        source = node_lookup.get(connection[0])
        spec = source.node_id if source is not None else connection[0]
        present_target = resource_by_shader.get(spec)
        if present_target is None:
            present_target = resource_by_output.get((connection[0], "image"))
            if present_target is None:
                for (producer, _port), resource_id in resource_by_output.items():
                    if producer == connection[0]:
                        present_target = resource_id
                        break
    if present_target is None:
        present_target = last_dispatch_output_id
    if present_target is None:
        raise ExportError(
            "graph package has no displayable procedural output",
            dependency_path=["display", "frame.present"],
        )
    frame.extend(
        [
            nwp.Instruction(
                "frame.barrier",
                (
                    nwp.InstructionOperand("u32", 4),
                    nwp.InstructionOperand("resource_ref", present_target),
                ),
            ),
            nwp.Instruction(
                "frame.present",
                (nwp.InstructionOperand("resource_ref", present_target),),
            ),
        ]
    )

    # Production film dispatches use the exact admitted 8x8 shader groups,
    # including the one-dimensional preparation grid. Legacy graph lowering
    # still uses its existing row-oriented thread-group convention.
    shaders = shader_records if prepared_resource is not None else [
        nwp.replace(
            shader,
            thread_group_x=max(1, min(1024, width)),
            thread_group_y=1,
            thread_group_z=1,
        )
        for shader in shader_records
    ]
    derived = nwp.derive_capability_requirements(
        resources,
        initialization,
        frame,
        shaders,
        root_signatures,
    )
    capability = replace(
        compiled_package.capability,
        **derived,
        emitted_shader_targets=tuple(sorted({shader.target for shader in shaders})),
        required_init_instructions=tuple(
            sorted({instruction.opcode for instruction in initialization})
        ),
        required_frame_instructions=tuple(
            sorted({instruction.opcode for instruction in frame})
        ),
    )
    capability = replace(
        capability, profile_fingerprint=capability.computed_profile_fingerprint()
    )
    return replace(
        compiled_package,
        capability=capability,
        resources=resources,
        initialization=initialization,
        frame=frame,
        parameters=parameters,
        shaders=shaders,
        root_signatures=root_signatures,
        flags=1,
    )


def _compile_profile_package(
    optimized: optimizer.OptimizedGraph,
    destination: Path,
    *,
    profile_id: str,
    requirements_digest: str,
    generation_modes: Mapping[str, str],
    dxc_executable: str | None,
    optimization: str,
    cache_dir: str | None,
    allow_unpinned_dxc: bool,
    allow_test_payloads: bool,
    generated_shaders_override: Sequence[nw03.GeneratedShader] | None = None,
    film_reconstruction: bool = False,
) -> tuple[bytes, nwp.NwpPackage, dict[str, Any]]:
    if nw06_export.uses_nw06(optimized):
        if generated_shaders_override is not None or film_reconstruction:
            raise ExportError(
                "explicit shader override is not supported by the NW-06 specialized path",
                dependency_path=["specialized_shader", "nw06"],
            )
        document = optimized.materialize_document(
            generation_modes=generation_modes,
            apply_accepted_fusions=False,
        )
        width, height = _graph_render_dimensions(document, optimized)
        package_bytes, package, report = nw06_export.compile_profile_package(
            optimized,
            document,
            destination,
            dxc_executable=dxc_executable,
            optimization=optimization,
            allow_unpinned_dxc=allow_unpinned_dxc,
            allow_test_payloads=allow_test_payloads,
            width=width,
            height=height,
        )
        if profile_id != nwp.COMMON_PROFILE_ID:
            capability = replace(
                package.capability,
                profile_id=profile_id,
                requirements_digest=requirements_digest,
                optional_profile_id=profile_id,
                optional_requirements_digest=requirements_digest,
                optional_profile_separate_artifact=True,
            )
            capability = replace(
                capability,
                profile_fingerprint=capability.computed_profile_fingerprint(),
            )
            package = replace(package, capability=capability)
            package_bytes = nwp.encode_package(package)
            valid, diagnostics = nwp.validate_package_bytes(package_bytes)
            if not valid:
                raise ExportError(
                    f"artifact for '{profile_id}' is invalid",
                    diagnostics,
                    dependency_path=["capability_profile", profile_id],
                )
        report["image_oracle_sha256"] = ""
        report["image_oracle_status"] = "unavailable"
        return package_bytes, package, report

    # Compile the optimised, quantized document rather than re-reading the
    # authoring file. Accepted measured fusion roots use one shader; rejected,
    # unmeasured, disabled, or bounded-out fusion roots retain their graph
    # dependencies and lower to a real multi-dispatch UAV execution plan.
    has_composed_shader = any(
        node.operator_id in {"nw.shader.add", "nw.shader.mul", "nw.shader.mix"}
        for node in optimized.nodes
    )
    document = optimized.materialize_document(
        generation_modes=generation_modes,
        apply_accepted_fusions=not has_composed_shader,
    )
    import film_point_shadow_casters
    try:
        film_point_shadow_casters.export_options(document, profile_id=profile_id,
            requirements_digest=requirements_digest, reconstruction=film_reconstruction)
    except ValueError as exc:
        raise ExportError(str(exc)) from exc
    width, height = _graph_render_dimensions(document, optimized)
    film_root = next((document.nodes[node.node_id] for node in optimized.nodes
                      if node.operator_id == "nw.shader.film"), None)
    if film_root is not None:
        import nw13_film
        dispatch = nw13_film.resolve_dispatch(document, film_root, width=width, height=height)
        thread_group, dispatch_groups = dispatch.thread_group, dispatch.groups
    else:
        thread_group = (max(1, min(1024, width)), 1, 1)
        dispatch_groups = (
            (width + thread_group[0] - 1) // thread_group[0],
            (height + thread_group[1] - 1) // thread_group[1],
            1,
        )
    texture_sample_roots = {
        connection[0]
        for node in document.nodes.values()
        if node.operator_id == "nw.render.fullscreen"
        for connection in [node.inputs.get("shader")]
        if connection is not None
    }
    generated_override = (
        list(generated_shaders_override)
        if generated_shaders_override is not None
        else None
    )
    if generated_override is None and (has_composed_shader or texture_sample_roots):
        generated_override, diagnostics = nw03.lower_to_selective_hlsl(
            document,
            fused_roots={
                record.root_node for record in optimized.fusions if record.accepted
            },
            thread_group=thread_group,
            dispatch_groups=dispatch_groups,
            image_width=width,
            image_height=height,
            texture_sample_roots=texture_sample_roots,
        )
        if diagnostics:
            raise nw03.CompilerError("failed to lower selective shader graph", diagnostics)
    native_uhd = None
    if nw03._native_uhd_document(document):
        if (allow_test_payloads or allow_unpinned_dxc or film_reconstruction
                or profile_id != nwp.COMMON_PROFILE_ID or requirements_digest != nwp.COMMON_REQUIREMENTS_DIGEST):
            raise ExportError("native UHD requires the ordinary Common release assembler")
        native_uhd = nw03._compile_native_uhd_model(document,
            semantic_digest=optimized.materialized_semantic_digest(generation_modes),
            generated_shaders_override=generated_override, dxc_executable=dxc_executable,
            cache_dir=cache_dir, optimization=optimization)
        package, report = native_uhd.model, native_uhd.assembly_rows()
    else:
        report = nw03.compile_package(
            optimized.source_name, destination, document=document,
            semantic_digest_override=optimized.materialized_semantic_digest(generation_modes),
            semantic_digest_test_identity=allow_test_payloads, cache_dir=cache_dir,
            dxc_executable=dxc_executable, optimization=optimization, allow_unpinned_dxc=allow_unpinned_dxc,
            allow_test_payloads=allow_test_payloads, shader_thread_group=thread_group,
            dispatch_groups=dispatch_groups, image_width=width, image_height=height,
            generated_shaders_override=generated_override, film_reconstruction=film_reconstruction)
        package_bytes = destination.read_bytes()
        package = nwp.decode_package(package_bytes, allow_dev=not bool(package_bytes and package_bytes[16] & 1))
    if not any(shader.family == nw03.PASS_FAMILY for shader in package.shaders):
        raise ExportError(
            "graph lowering produced no executable procedural shader",
            dependency_path=["graph", "shader"],
        )
    package = _build_graph_derived_package(
        document,
        optimized,
        package,
        report,
        width=width,
        height=height,
        dispatch_groups=dispatch_groups,
    )
    package_bytes = nwp.encode_package(package)
    is_common = profile_id == nwp.COMMON_PROFILE_ID

    next_parameter_id = max(
        (parameter.parameter_id for parameter in package.parameters), default=0
    ) + 1
    quantized_parameters: list[nwp.ParameterRecord] = []
    # Field-specific quantization is also emitted as parameter content, so the
    # published artifact carries the quantized values rather than only a report
    # claim.  Full-precision source values remain recoverable from the IR.
    for decision in optimized.quantization:
        if not 1 <= len(decision.quantized) <= 4:
            continue
        parameter_type = {
            1: "float",
            2: "float2",
            3: "float3",
            4: "float4",
        }[len(decision.quantized)]
        quantized_parameters.append(
            nwp.ParameterRecord(
                parameter_id=next_parameter_id,
                name=(
                    f"nw05.quantized.{decision.node_id}."
                    f"{decision.parameter}"
                ),
                type=parameter_type,
                phase="initialization",
                component_count=len(decision.quantized),
                value=struct.pack(
                    "<" + "f" * len(decision.quantized),
                    *decision.quantized,
                ),
                timeline_start_frame=0,
                timeline_end_frame=0,
                timeline_step=0,
                timeline_interpolation="none",
            )
        )
        next_parameter_id += 1
    if quantized_parameters:
        package = replace(
            package, parameters=list(package.parameters) + quantized_parameters
        )
        package_bytes = nwp.encode_package(package)
    capability = replace(
        package.capability,
        profile_id=profile_id,
        requirements_digest=requirements_digest,
        optional_profile_id="" if is_common else profile_id,
        optional_requirements_digest="" if is_common else requirements_digest,
        optional_profile_separate_artifact=True,
    )
    capability = replace(
        capability, profile_fingerprint=capability.computed_profile_fingerprint()
    )
    package = replace(package, capability=capability)
    package_bytes = nwp.encode_package(package)
    valid, diagnostics = nwp.validate_package_bytes(package_bytes)
    if not valid:
        raise ExportError(
            f"artifact for '{profile_id}' is invalid",
            diagnostics,
            dependency_path=["capability_profile", profile_id],
        )
    if requirements_digest != KNOWN_PROFILES[profile_id]:
        raise ExportError(
            f"profile '{profile_id}' digest mismatch",
            dependency_path=["capability_profile", profile_id, "requirements_digest"],
        )
    if native_uhd is not None:
        report = native_uhd.final_report(package)
    report["image_oracle_sha256"] = _graph_image_oracle_sha256(document)
    report["image_oracle_status"] = (
        "available" if report["image_oracle_sha256"] else "unavailable"
    )
    return package_bytes, package, report


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, raw_tmp = tempfile.mkstemp(prefix=".nw05-export-", suffix=".tmp", dir=str(path.parent))
    temporary = Path(raw_tmp)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _failure_report_path(
    report_path: str | os.PathLike[str] | None,
    output_directory: Path,
) -> Path | None:
    """Never overwrite a prior complete artifact's report on failure."""
    if report_path is None:
        return None
    path = Path(report_path)
    try:
        path.resolve().relative_to(output_directory.resolve())
    except ValueError:
        return path
    suffix = path.suffix or ".json"
    return output_directory.parent / (
        output_directory.name + "-failed-report" + suffix
    )


def _publish_directory(
    staging: Path,
    destination: Path,
    after_publish: Callable[[], None] | None = None,
) -> None:
    """Publish a complete directory with rollback of any previous artifact."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    backup: Path | None = None
    published = False
    try:
        if destination.exists():
            backup = destination.parent / (
                destination.name + ".nw05-backup-" + next(tempfile._get_candidate_names())
            )
            os.replace(destination, backup)
        os.replace(staging, destination)
        published = True
        if after_publish is not None:
            after_publish()
    except Exception:
        if published and destination.exists():
            shutil.rmtree(destination, ignore_errors=True)
        if backup is not None and not destination.exists():
            os.replace(backup, destination)
        raise
    else:
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)


def _artifact_auxiliary_names(stem: str, *, common: bool) -> list[str]:
    names = [
        f"{stem}.schedule.json",
        f"{stem}.aliases.json",
        f"{stem}.player.cpp",
        f"{stem}.size.json",
    ]
    if common:
        names.extend(["link-manifest.json", "size-report.json"])
    return names


def _finalize_size_accounting(
    staging: Path,
    artifacts: Mapping[str, "ProfileArtifact"],
    settings: ExportSettings,
    *,
    common_extra_files: Sequence[str] = (),
) -> None:
    """Attribute every emitted artifact file, including reports themselves.

    Size-report bytes are self-referential.  A bounded fixed-point iteration
    rewrites the deterministic JSON until the recorded file sizes and totals
    match the actual bytes on disk.
    """
    converged = False
    for _ in range(64):
        stable = True
        for profile_id, artifact in artifacts.items():
            stem = _profile_file_stem(profile_id)
            common = profile_id == nwp.COMMON_PROFILE_ID
            files: dict[str, int] = {}
            for name in _artifact_auxiliary_names(stem, common=common):
                path = staging / name
                if path.is_file():
                    files[name] = path.stat().st_size
            if common:
                for name in common_extra_files:
                    path = staging / name
                    if path.is_file():
                        files[name] = path.stat().st_size
            manifest_path = staging / f"{stem}.manifest.json"
            executable_path = (
                staging / artifact.executable_name
                if artifact.executable_name
                else None
            )
            manifest_bytes = (
                manifest_path.stat().st_size if manifest_path.is_file() else 0
            )
            executable_bytes = (
                executable_path.stat().st_size
                if executable_path is not None and executable_path.is_file()
                else 0
            )
            distribution = artifact.size_report["distribution"]
            previous_total = distribution["total_distributed_bytes"]
            distribution["manifest_bytes"] = manifest_bytes
            distribution["executable_bytes"] = executable_bytes
            distribution["artifact_files"] = dict(sorted(files.items()))
            distribution["artifact_file_bytes"] = sum(files.values())
            total = (
                len(artifact.package_bytes)
                + manifest_bytes
                + executable_bytes
                + sum(files.values())
            )
            distribution["total_distributed_bytes"] = total
            distribution["byte_ceiling"] = settings.byte_ceiling
            distribution["within_byte_ceiling"] = (None if settings.byte_ceiling is None
                                                   else total <= settings.byte_ceiling)
            if settings.byte_ceiling is None:
                artifact.size_report["dependency_cost_total_bytes"] = (
                    total + artifact.size_report["dependency_distributed_bytes"]
                )
            payload = json.dumps(
                artifact.size_report, indent=2, sort_keys=True
            ).encode("utf-8")
            _write_bytes(staging / f"{stem}.size.json", payload)
            if common:
                _write_bytes(staging / "size-report.json", payload)
            if previous_total != total:
                stable = False
        if stable:
            converged = True
            break
    if not converged:
        raise ExportError(
            "size accounting did not converge",
            [
                nwp.package_diagnostic(
                    "export_size_accounting_nonconvergent",
                    "self-referential size report totals did not stabilize",
                )
            ],
            dependency_path=["size_report", "convergence"],
        )
    for profile_id, artifact in artifacts.items():
        distribution = artifact.size_report["distribution"]
        total = distribution["total_distributed_bytes"]
        if settings.byte_ceiling is not None and total > settings.byte_ceiling:
            raise _byte_ceiling_error(profile_id, artifact.size_report, artifact.executable_bytes,
                                      ["budget", profile_id, "byte_ceiling"], accounting_phase="stateless-finalized")
        # Memory budget remains based on the queried physical realization.
        if artifact.physical_realization.peak_bytes > settings.memory_budget:
            raise ExportError(
                f"artifact '{profile_id}' exceeds the memory budget "
                f"({artifact.physical_realization.peak_bytes} > "
                f"{settings.memory_budget})",
                [
                    nwp.package_diagnostic(
                        "export_memory_budget_exceeded",
                        "peak physical realization bytes exceed the budget",
                    )
                ],
                dependency_path=["budget", profile_id, "memory_budget"],
            )


def read_audio_song(path: str, *, film_document: nw03.GraphDocument | None = None) -> bytes:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("procedural song must be a JSON object")
    if document.get("format") == "nw13.instrument-sequence":
        if film_document is not None:
            import nw13_film

            return nw13_film.compile_film_song(document, film_document)
        import nw13_audio

        return nw13_audio.compile_to_nwas(document)
    if film_document is not None and any(
        node.operator_id == "nw.shader.film"
        and json.loads(node.params["production"][0]).get("audio_cue_bindings")
        for node in nw03._reachable_shader_roots(film_document)
    ):
        raise ValueError("authored film cue bindings require a versioned instrument sequence with named effect notes")
    return audio_song.compile_song(document)


def profile_memory_budget(document, *, default=DEFAULT_MEMORY_BUDGET, retained_ids=None):
    """Resolve an unset memory ceiling from reachable content only.

    Actual profile and raster admission remains the compiler's job; malformed
    shader descriptors must still receive its normal structured diagnostics.
    """
    if retained_ids is None:
        retained_ids, _ = optimizer.reachable_node_ports(document, optimizer.semantic_outputs(document))
    for key in retained_ids:
        node = document.nodes[key]
        if node.operator_id == "nw.shader.film":
            try:
                rendering = json.loads(node.params["production"][0])["rendering"]
                if rendering.get("work_profile") == "production-v1":
                    from film_resources import native_uhd_projection
                    if native_uhd_projection(rendering):
                        return NATIVE_UHD_MEMORY_BUDGET
                    return NATIVE_FILM_MEMORY_BUDGET
            except (ValueError,KeyError,TypeError,AttributeError,IndexError):
                pass
    return default


def export_film_composition(
    document: nw03.GraphDocument,
    output_directory: str | os.PathLike[str],
    *, settings: ExportSettings, report_path=None, dxc_executable=None, optimization="O2",
    cache_dir=None, allow_unpinned_dxc=False, allow_test_payloads=False, observe_source=None,
    render_profile=None, generic_assets=False, validate_read=None,
) -> ExportResult:
    """Export a complete editable film to its single native package."""
    from nw20_whole_film import export as export_whole_film
    supported = replace(ExportSettings(), byte_ceiling=settings.byte_ceiling,
                        requirements_digest=settings.requirements_digest)
    if (settings != supported or settings.requirements_digest not in ("", nwp.COMMON_REQUIREMENTS_DIGEST)
            or allow_test_payloads):
        raise ExportError("whole-film export supports native Common settings and an optional byte ceiling; export to a .exe on Windows for a standalone player")
    try:
        report = export_whole_film(document, output_directory, dxc=dxc_executable,
                     optimization=optimization, cache_dir=cache_dir, allow_unpinned_dxc=allow_unpinned_dxc,
                     byte_ceiling=settings.byte_ceiling, observe_source=observe_source,
                     render_profile="1080p" if render_profile is None else render_profile,
                     generic_assets=generic_assets, validate_read=validate_read)
    except (KeyError, ValueError, TypeError, OSError, nw03.CompilerError) as exc:
        raise ExportError(str(exc), getattr(exc, "diagnostics", ()), dependency_path=["composition"]) from exc
    if report_path is not None:
        _write_bytes(Path(report_path), (json.dumps(report, indent=2, sort_keys=True)+"\n").encode())
    return ExportResult(str(output_directory), settings, {}, report, report["package_sha256"])


def export_graph(
    graph_path: str | os.PathLike[str],
    output_directory: str | os.PathLike[str],
    *,
    settings: ExportSettings | None = None,
    report_path: str | os.PathLike[str] | None = None,
    dxc_executable: str | None = None,
    optimization: str = "O2",
    cache_dir: str | os.PathLike[str] | None = None,
    allow_unpinned_dxc: bool = False,
    allow_test_payloads: bool = False,
    allocation_query: Mapping[int, Any]
    | Callable[[nwp.ResourceDescriptor], Any]
    | None = None,
    adapter_identity: str = "unavailable-native-adapter",
    prepare_staging: Callable[[Path], None] | None = None,
    generated_shaders_override: Sequence[nw03.GeneratedShader] | None = None,
    audio_song_payload: bytes | None = None,
    film_optional_provenance: Mapping[str, Any] | None = None,
    composition_render_profile: str | None = None,
    composition_generic_assets: bool = False,
    _package_host_preview: bool = False,
) -> ExportResult:
    """Export one artifact per capability profile with transactional publication.

    The private package-host preview route uses the real graph compiler and
    runtime package validation but never builds a standalone player. It is
    not a production export or evidence of its PE dependency closure.
    """
    settings = settings or ExportSettings()
    if _package_host_preview:
        if film_optional_provenance or settings.film_inline_ray_payload_dir:
            raise ExportError("inline ray export requires a standalone specialized player")
        settings = replace(settings, player_template="", specialized_build_root="",
                           byte_ceiling=None)
    if bool(settings.film_inline_ray_payload_dir) != bool(film_optional_provenance):
        raise ExportError("NW-13 inline ray exports require both an offline payload and capability provenance")
    if film_optional_provenance and (
        not settings.player_template or allow_test_payloads or settings.frozen_embedded_specialization
        or settings.target_profile != nwp.COMMON_PROFILE_ID or settings.optional_profiles or settings.allow_optional_profiles
    ):
        raise ExportError("NW-13 inline ray requires a separate specialized Windows export using the common command ABI")
    graph_path = Path(graph_path)
    output_directory = Path(output_directory)
    document = nw03.load_graph(graph_path)
    import nw06_frame_color_source
    nw06_frame_color_source.refuse_consumer(document, ExportError)
    import nw20_composition
    if nw20_composition.is_composition(document):
        if any(arg is not None for arg in (allocation_query, prepare_staging, generated_shaders_override,
                                           audio_song_payload, film_optional_provenance)):
            raise ExportError("composition cannot use single-package export overrides")
        return export_film_composition(document, output_directory, settings=settings, report_path=report_path,
                    dxc_executable=dxc_executable, optimization=optimization, cache_dir=cache_dir,
                    allow_unpinned_dxc=allow_unpinned_dxc, allow_test_payloads=allow_test_payloads,
                    render_profile=composition_render_profile, generic_assets=composition_generic_assets)
    if composition_render_profile is not None or composition_generic_assets:
        raise ExportError("film export settings are supported only for a whole-film composition")
    import film_point_shadow_casters
    try:
        film_point_shadow_casters.export_options(document, profile_id=settings.target_profile,
            requirements_digest=settings.requirements_digest or nwp.COMMON_REQUIREMENTS_DIGEST,
            optional_profiles=settings.optional_profiles, allow_optional_profiles=settings.allow_optional_profiles,
            inline_ray=bool(film_optional_provenance or settings.film_inline_ray_payload_dir),
            reconstruction=settings.reconstruction_mode != "native")
    except ValueError as exc:
        raise ExportError(str(exc)) from exc
    reconstruction = None
    if settings.reconstruction_mode != "native":
        import nw17_reconstruction

        if (settings.frozen_embedded_specialization or settings.optional_profiles or settings.allow_optional_profiles
                or settings.target_profile != nwp.COMMON_PROFILE_ID or film_optional_provenance
                or generated_shaders_override is not None or settings.packaged_checkpoint_ticks
                or allow_unpinned_dxc and not allow_test_payloads):
            raise ExportError("DLSS/DLAA requires a separate non-frozen, pinned production film export")
        if not allow_test_payloads and not settings.streamline_include_dir:
            raise ExportError("DLSS/DLAA export needs pinned Streamline headers; select Native for independent Common")
        try:
            document, reconstruction = nw17_reconstruction.prepare(document, settings.reconstruction_mode)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise ExportError(str(exc), dependency_path=["reconstruction"]) from exc
    elif settings.streamline_include_dir:
        # A supplied authoring SDK path is not a request for vendor code in Common.
        settings = replace(settings, streamline_include_dir="")

    def attach_reconstruction(package):
        if reconstruction is None:
            return package, None
        try:
            package, guide = nw17_reconstruction.attach(
                package, document, reconstruction, dxc_executable=dxc_executable,
                optimization=optimization, allow_unpinned_dxc=allow_unpinned_dxc,
                allow_test_payloads=allow_test_payloads)
            return package, {**reconstruction.metadata(), "guides": guide}
        except (ValueError, KeyError, TypeError, OSError, nw03.CompilerError) as exc:
            raise ExportError(str(exc), getattr(exc, "diagnostics", ()), dependency_path=["reconstruction", "guides"]) from exc

    film_operator_ids = {"nw.shader.film", "nw.feedback.scene_image", "nw.render.film_frame"}
    active_film_operators = set()
    if any(node.operator_id in film_operator_ids for node in document.nodes.values()):
        retained_ids, _ = optimizer.reachable_node_ports(document, optimizer.semantic_outputs(document))
        active_film_operators = {document.nodes[node_id].operator_id for node_id in retained_ids} & film_operator_ids
        if "nw.shader.film" in active_film_operators:
            # Use the shared optimizer's external outputs even without an
            # explicit Present. Dead film must not change unrelated exports.
            settings = replace(settings, byte_ceiling=None)
    if settings.memory_budget is None:
        budget = (profile_memory_budget(document, retained_ids=retained_ids)
                  if "nw.shader.film" in active_film_operators else DEFAULT_MEMORY_BUDGET)
        settings = replace(settings, memory_budget=budget)
    audio_payload = b""
    presentation_cues = None
    if settings.audio_song_path or audio_song_payload is not None:
        if settings.frozen_embedded_specialization:
            raise ExportError("audio requires the full versioned package reader")
        try:
            if audio_song_payload is None:
                audio_payload = read_audio_song(settings.audio_song_path, film_document=document)
            else:
                audio_song.decode_song(audio_song_payload)
                audio_payload = audio_song_payload
            if "nw.shader.film" in active_film_operators:
                import audio_presentation_cues

                presentation_cues = audio_presentation_cues.from_film(document, audio_payload)
        except (ValueError, OSError) as exc:
            raise ExportError(f"invalid audio song: {exc}") from exc
        if not settings.player_template and not allow_test_payloads and not _package_host_preview:
            raise ExportError("audio export requires a configured Windows player template")
        if settings.player_template and allow_test_payloads:
            raise ExportError("audio executable cannot use a test player template")
    if film_optional_provenance:
        film_roots = nw03._reachable_shader_roots(document)
        if len(film_roots) != 1 or film_roots[0].operator_id != "nw.shader.film":
            raise ExportError("NW-13 inline ray payload must bind exactly one reachable film shader")
    digest_override = settings.requirements_digest or None
    if (
        settings.target_profile != nwp.COMMON_PROFILE_ID
        and digest_override == nwp.COMMON_REQUIREMENTS_DIGEST
    ):
        # A default common digest is treated as "resolve from the selected
        # profile"; an explicitly wrong digest for the common target still
        # fails in canonical_profile_identity.
        digest_override = None
    target_profile, target_digest = canonical_profile_identity(
        settings.target_profile, digest_override
    )
    if digest_override is None:
        settings = replace(settings, requirements_digest=target_digest)
    if document.profile_id != nwp.COMMON_PROFILE_ID:
        raise ExportError(
            "the common graph profile must remain the common capability profile",
            dependency_path=["graph_profile", document.profile_id],
        )
    if document.requirements_digest != nwp.COMMON_REQUIREMENTS_DIGEST:
        raise ExportError(
            "graph requirements digest does not match the common profile",
            dependency_path=["graph_profile", "requirements_digest"],
        )
    optional_profiles: list[str] = []
    if generated_shaders_override is not None and (
        settings.target_profile != nwp.COMMON_PROFILE_ID
        or settings.optional_profiles
        or settings.allow_optional_profiles
    ):
        raise ExportError(
            "explicit shader override is restricted to a single common-profile export",
            dependency_path=["specialized_shader", "capability_profile"],
        )
    if settings.target_profile != nwp.COMMON_PROFILE_ID:
        canonical_profile_identity(settings.target_profile)
        optional_profiles.append(settings.target_profile)
    for profile_id in settings.optional_profiles:
        canonical_profile_identity(profile_id)
        if profile_id == nwp.COMMON_PROFILE_ID:
            continue
        optional_profiles.append(profile_id)
    if settings.allow_optional_profiles and not optional_profiles:
        optional_profiles = [
            profile_id
            for profile_id in KNOWN_PROFILES
            if profile_id != nwp.COMMON_PROFILE_ID
        ]

    sampled_history = bool(active_film_operators & {"nw.feedback.scene_image", "nw.render.film_frame"})
    if sampled_history:
        import nw13_history
    recursive_history = any(node.operator_id not in {"nw.feedback.scene_image"} and
                            (node.history is not None or node.frequency == "history")
                            for node in document.nodes.values())
    if reconstruction is not None and recursive_history:
        raise ExportError("DLSS/DLAA supports film sampled History, not unrelated recursive History")
    if sampled_history or recursive_history:
        if optional_profiles:
            raise ExportError(
                "stateful NW-09 artifacts currently support only the common "
                "capability profile",
                dependency_path=["capability_profile", "stateful_extension"],
            )
        if settings.frozen_embedded_specialization:
            # The frozen player compiles out History execution and its package
            # decoder accepts only minor version 0, while this export emits
            # the stateful minor version 1 extension.  Producing such an
            # executable would create an artifact that cannot load its own
            # embedded package, so reject the incompatible configuration.
            raise ExportError(
                "stateful NW-09 export requires the non-frozen History-capable "
                "player configuration",
                [
                    nwp.package_diagnostic(
                        "stateful_frozen_player_incompatible",
                        "frozen_embedded_specialization cannot load a "
                        "version-minor-1 stateful package",
                    )
                ],
                dependency_path=[
                    "stateful_extension",
                    "specialized_player",
                    "frozen_embedded_specialization",
                ],
            )
        # NW-09 stateful content is an explicit additive extension of the
        # established package/exporter path.  History-free documents never
        # enter this branch and keep the frozen NW-08A byte baseline.
        import nw09_export  # local import keeps the stateless path dependency-free
        import nw09_temporal

        optimized = optimizer.optimize_graph(document)
        try:
            builder = nw13_history.build_stateful_package if sampled_history else nw09_export.build_stateful_package
            package, stateful_report = builder(
                document,
                **({"optimized": optimized, "reconstruction": reconstruction is not None} if sampled_history else {}),
                allow_test_payloads=allow_test_payloads,
                frames_in_flight=settings.frames_in_flight,
                packaged_checkpoint_ticks=settings.packaged_checkpoint_ticks,
                dxc_executable=dxc_executable,
                optimization=optimization,
                allow_unpinned_dxc=allow_unpinned_dxc,
                cache_dir=str(cache_dir) if cache_dir is not None else None,
            )
            package, reconstruction_metadata = attach_reconstruction(package)
            # The stateful extension is orthogonal to the optional audio
            # extension. Inject the compiled song before encoding so the
            # embedded package (minor 2 with HIST/CKPT/AUDI) matches the
            # manifest and the generated WASAPI playback path. Injecting
            # after this block, as the stateless profile path does, would
            # leave package.audio_song unset while the manifest advertises
            # audio, and the generated player would reject its own package.
            if audio_payload:
                package = replace(
                    package,
                    audio_song=audio_payload,
                    flags=package.flags | nwp.AUDIO_EXTENSION_FLAG,
                )
            package_bytes = nwp.encode_package(package)
            valid, diagnostics = nwp.validate_package_bytes(package_bytes)
            if not valid:
                raise nw09_export.StatefulExportError(
                    "stateful package bytes did not round-trip", diagnostics
                )
        except nw09_export.StatefulExportError as exc:
            raise ExportError(
                str(exc), exc.diagnostics, dependency_path=["stateful_extension"]
            ) from exc
        # build_stateful_package describes the stateful-only package it
        # returned.  The audio extension is injected after that call, so the
        # published report must follow the final combined package minor
        # (2 for stateful + AUDI) instead of the stateful-only value.
        stateful_report["package_version"] = {
            "major": nwp.VERSION_MAJOR,
            "minor": package.version_minor,
        }
        package_path = output_directory / "common.nwp"
        logical_schedule = schedule.build_logical_schedule(
            package, frames_in_flight=settings.frames_in_flight
        )
        if sampled_history:
            geometry = stateful_report["present_geometry"]
            render_width, render_height = geometry["width"], geometry["height"]
        else:
            stateful_geometry = nw09_export.present_geometry(document)
            render_width, render_height = stateful_geometry or (1280, 720)
        # Match the established production export contract: publishing an
        # artifact must not require an adapter to be present on the export
        # host.  Without an explicit allocation query, record a conservative
        # pending realization and let PackagePlayer perform the real adapter
        # allocation query before runtime placement.  Test payloads may still
        # use the deterministic simulated realization.
        if allocation_query is None and not allow_test_payloads:
            physical = schedule.pending_physical_realization(
                logical_schedule,
                adapter_identity="pending-native-adapter",
                player_width=render_width,
                player_height=render_height,
            )
        else:
            physical = schedule.realize_physical_aliases(
                logical_schedule,
                package,
                allocation_query=allocation_query,
                adapter_identity=adapter_identity,
                frames_in_flight=settings.frames_in_flight,
                allow_simulated_allocation=allow_test_payloads,
                player_width=render_width,
                player_height=render_height,
            )
        template_path = (
            Path(settings.player_template)
            if settings.player_template
            else None
        )
        template_bytes = (
            template_path.read_bytes()
            if template_path is not None and template_path.is_file()
            else b""
        )
        if not allow_test_payloads and not template_bytes and not _package_host_preview:
            raise ExportError(
                "production NW-09 stateful export requires a configured "
                "Windows player template so the generated specialized main "
                "can be compiled and linked",
                dependency_path=["stateful_extension", "specialized_player", "template"],
            )
        runtime_dependencies, dependency_source = _runtime_dependencies(
            package, template_bytes
        )
        # Reuse the established generated-player link manifest (including its
        # link_metadata contract) and add only the explicit stateful/temporal
        # extension fields.  generate_player_source validates link_metadata at
        # startup, so a hand-built manifest without it would make the
        # generated executable exit with NW05_LINK_METADATA_INVALID.
        shader_rows = [
            (f"{shader.entry_point}:{shader.shader_id}", shader.target, len(shader.blob))
            for shader in package.shaders
        ]
        requires_aliasing = any(
            bool(group.get("aliased"))
            or (
                bool(group.get("pending"))
                and len(group.get("resource_ids", ())) > 1
            )
            for group in physical.alias_groups
        )
        manifest = optimizer.build_link_manifest(
            optimized,
            package=package,
            shader_blobs=shader_rows,
            profile_id=nwp.COMMON_PROFILE_ID,
            requirements_digest=nwp.COMMON_REQUIREMENTS_DIGEST,
            requires_aliasing=requires_aliasing,
            runtime_dependencies=runtime_dependencies,
            memory_budget_bytes=settings.memory_budget,
        )
        manifest["format"] = "nw09-stateful-link-manifest"
        manifest["version"] = 1
        manifest["stateful_extension"] = {
            # The stateful sections are present at section version 1, while the
            # package header minor reflects the combined extensions (2 when the
            # optional audio payload is also embedded).
            "package_minor": package.version_minor,
            "sections": [nwp.SECTION_HISTORY]
            + (
                [nwp.SECTION_CHECKPOINTS]
                if package.release_checkpoints
                else []
            ),
            "history": [record.to_dict() for record in package.history],
            "checkpoints": [
                record.to_dict() for record in package.release_checkpoints
            ],
            "checkpoint_byte_cost": stateful_report[
                "packaged_checkpoint_byte_cost"
            ],
            "portable_gpu_state_replay": False,
        }
        if sampled_history:
            manifest["stateful_extension"]["sampled_scene_history"] = stateful_report["sampled_scene_history"]
            manifest["film_workload"] = stateful_report["film_workload"]
            manifest["package_sha256"] = hashlib.sha256(package_bytes).hexdigest()
        if film_optional_provenance:
            manifest["optional_artifact"] = True
            manifest["film_lowering"] = dict(film_optional_provenance)
        if reconstruction is not None:
            manifest["optional_artifact"] = True
            manifest["reconstruction"] = reconstruction_metadata
            render_width, render_height = reconstruction.output_extent
            stateful_report["reconstruction"] = reconstruction_metadata
        manifest["artifact_profile_id"] = nwp.COMMON_PROFILE_ID
        manifest["artifact_requirements_digest"] = nwp.COMMON_REQUIREMENTS_DIGEST
        manifest["artifact_identity"] = artifact_key(
            nwp.COMMON_PROFILE_ID,
            nwp.COMMON_REQUIREMENTS_DIGEST,
            emitted_requirements(package),
        )
        manifest["fixed_step"] = stateful_report["fixed_step"]
        manifest["present_geometry"] = (
            {"width": render_width, "height": render_height}
            if reconstruction is not None else stateful_report["present_geometry"]
        )
        manifest["timeline"] = {
            "ticks_per_second": 48_000,
            "frame_step_numerator": 1,
            "frame_step_denominator": 1,
            "duration_ticks": stateful_report.get("timeline_duration_ticks", 0),
            "mode": "absolute",
        }
        manifest["dependencies_source"] = dependency_source
        retained = manifest.setdefault("retained", {})
        runtime_implementations = set(
            retained.get("runtime_implementations", [])
        )
        runtime_implementations.update(
            {
                "player.nw09.fixed-step-timeline",
                "player.nw09.stateful-history",
            }
        )
        retained["runtime_implementations"] = sorted(runtime_implementations)
        retained["dependencies"] = list(runtime_dependencies)
        link_metadata = manifest.setdefault("link_metadata", {})
        link_metadata.update(
            {
                "wave_ops": bool(
                    manifest.get("feature_requirements", {}).get(
                        "wave_ops", False
                    )
                ),
                "fp16_shader_ops": bool(
                    manifest.get("feature_requirements", {}).get(
                        "fp16_shader_ops", False
                    )
                ),
                "int64_shader_ops": bool(
                    manifest.get("feature_requirements", {}).get(
                        "int64_shader_ops", False
                    )
                ),
                "memory_budget_bytes": int(settings.memory_budget),
            }
        )
        _attach_audio_manifest(manifest, audio_payload, presentation_cues)
        _refresh_manifest_sha256(manifest)
        manifest_data = optimizer.manifest_bytes(manifest)
        specialized_player_bytes: bytes | None = None
        if template_bytes and not allow_test_payloads:
            # Reuse the established specialized-player generation and import
            # accounting instead of shipping a bare package.  The generated
            # main drives the same PackagePlayer stateful schedule.
            specialized_player_bytes = _link_specialized_manifest(
                template_path, package_bytes, manifest, nwp.COMMON_PROFILE_ID,
                memory_budget_bytes=settings.memory_budget,
                width=render_width, height=render_height,
                present_sync_interval=settings.present_sync_interval,
                build_root_override=(Path(settings.specialized_build_root)
                                     if settings.specialized_build_root else None),
                frozen_embedded_specialization=settings.frozen_embedded_specialization,
                film_inline_ray_payload_dir=settings.film_inline_ray_payload_dir,
                streamline_include_dir=settings.streamline_include_dir,
            )
            manifest_data = optimizer.manifest_bytes(manifest)
            runtime_dependencies = manifest["retained"]["dependencies"]
            dependency_source = "specialized-pe-imports"
        executable_bytes: bytes | None = None
        executable_name = ""
        if template_bytes:
            player_image = (
                template_bytes
                if allow_test_payloads
                else specialized_player_bytes
            )
            if player_image is None:
                raise ExportError(
                    "specialized player image is unavailable",
                    dependency_path=["stateful_extension", "specialized_player", "output"],
                )
            embedded_manifest_payload = (
                hashlib.sha256(manifest_data).digest()
                if settings.frozen_embedded_specialization
                else manifest_data
            )
            executable_bytes = embed_package(
                player_image, package_bytes, embedded_manifest_payload
            )
            executable_name = (_profile_file_stem(nwp.COMMON_PROFILE_ID) + ".exe"
                               if sampled_history else "common.exe")
        schedule_data = json.dumps(
            logical_schedule.to_dict(), indent=2, sort_keys=True
        ).encode("utf-8")
        aliases_data = json.dumps(
            physical.to_dict(), indent=2, sort_keys=True
        ).encode("utf-8")
        player_source = generate_player_source(
            package_sha256=hashlib.sha256(package_bytes).hexdigest(),
            manifest_sha256=manifest["manifest_sha256"],
            manifest=manifest,
            memory_budget_bytes=settings.memory_budget,
            width=render_width,
            height=render_height,
            present_sync_interval=settings.present_sync_interval,
        ).encode("utf-8")
        size_report = analyze_package_size(
            package,
            package_bytes,
            manifest_bytes=len(manifest_data),
            executable_bytes=(
                len(executable_bytes) if executable_bytes else 0
            ),
            player_template_bytes=(
                len(specialized_player_bytes)
                if specialized_player_bytes is not None
                else len(template_bytes)
            ),
            byte_ceiling=settings.byte_ceiling,
            runtime_dependencies=runtime_dependencies,
            dependency_source=dependency_source,
            artifact_files={
                **({"link-manifest.json": len(manifest_data)} if settings.byte_ceiling is not None else {}),
                "common.schedule.json": len(schedule_data),
                "common.aliases.json": len(aliases_data),
                "common.player.cpp": len(player_source),
            },
        )
        if audio_payload:
            size_report["audio"] = {"song_payload_bytes": len(audio_payload),
                                    "synthesis_and_output_bytes": "pending_matched_measurement"}
        size_report["stateful"] = {
            "package_minor": package.version_minor,
            "history_bytes": sum(
                record.state_bytes for record in package.history
            ),
            "checkpoint_byte_cost": stateful_report[
                "packaged_checkpoint_byte_cost"
            ],
            "pending_retirement_bytes": stateful_report[
                "pending_retirement_bytes"
            ],
            "portable_gpu_state_replay": False,
        }
        stateful_memory_bytes = (
            int(physical.peak_bytes)
            + int(stateful_report["pending_retirement_bytes"])
            + int(stateful_report["packaged_checkpoint_byte_cost"])
        )
        size_report["stateful"]["accounted_memory_bytes"] = stateful_memory_bytes
        size_report["stateful"]["memory_budget_bytes"] = settings.memory_budget
        if stateful_memory_bytes > settings.memory_budget:
            raise ExportError(
                "stateful export exceeds the declared memory budget",
                [
                    nwp.package_diagnostic(
                        "export_memory_budget_exceeded",
                        "state/checkpoint allocation plus pending-retirement "
                        "bytes exceed the memory budget",
                    )
                ],
                dependency_path=["budget", "stateful_extension", "memory_budget"],
            )
        if size_report["distribution"]["within_byte_ceiling"] is False:
            raise _byte_ceiling_error(nwp.COMMON_PROFILE_ID, size_report, executable_bytes,
                                      ["budget", "stateful_extension", "byte_ceiling"],
                                      accounting_phase="stateful-prepublication", label="common")
        if _package_host_preview:
            stateful_report["artifact_purpose"] = "package-host-preview"
        stateful_report.update(
            {
                "success": True,
                "output_directory": str(output_directory),
                "package_path": str(package_path),
                "package_sha256": hashlib.sha256(package_bytes).hexdigest(),
                "package_bytes": len(package_bytes),
                "size_report": size_report,
                "manifest_sha256": manifest["manifest_sha256"],
                "checkpoint_byte_cost": stateful_report["packaged_checkpoint_byte_cost"],
            }
        )
        relative_report = _report_member(report_path, output_directory, (
            package_path.name, "link-manifest.json", "size-report.json", executable_name,
            *size_report["distribution"]["artifact_files"],
        ))
        export_report_payload = None
        if settings.byte_ceiling is None:
            size_report["export_file_binding"] = _export_file_binding(package_bytes, manifest_data, executable_bytes)
            size_payload, export_report_payload = _finalize_informational_stateful_size(
                size_report, stateful_report, relative_report,
            )
        else:
            size_payload = json.dumps(size_report, indent=2, sort_keys=True).encode("utf-8")
        # The byte ledger and both self-referential reports are complete
        # before writing any part of the stateful artifact.
        output_directory.mkdir(parents=True, exist_ok=True)
        _write_bytes(package_path, package_bytes)
        _write_bytes(output_directory / "link-manifest.json", manifest_data)
        _write_bytes(output_directory / "common.schedule.json", schedule_data)
        _write_bytes(output_directory / "common.aliases.json", aliases_data)
        _write_bytes(output_directory / "common.player.cpp", player_source)
        if executable_bytes is not None:
            _write_bytes(output_directory / executable_name, executable_bytes)
        _write_bytes(output_directory / "size-report.json", size_payload)
        if report_path is not None:
            _write_bytes(Path(report_path), export_report_payload if export_report_payload is not None else
                         json.dumps(stateful_report, indent=2, sort_keys=True).encode("utf-8"))
        artifact = ProfileArtifact(
            profile_id=nwp.COMMON_PROFILE_ID,
            requirements_digest=nwp.COMMON_REQUIREMENTS_DIGEST,
            emitted_requirements=emitted_requirements(package),
            artifact_key=manifest["artifact_identity"],
            package_bytes=package_bytes,
            package=package,
            manifest=manifest,
            logical_schedule=logical_schedule,
            physical_realization=physical,
            size_report=size_report,
            executable_bytes=executable_bytes,
            executable_name=executable_name,
            generation_decisions=(),
        )
        return ExportResult(
            output_directory=str(output_directory),
            settings=settings,
            artifacts={nwp.COMMON_PROFILE_ID: artifact},
            report=stateful_report,
            common_artifact_key=manifest["artifact_identity"],
        )

    try:
        optimized = optimizer.optimize_graph(
            document,
            quantization_tolerance=settings.quantization_tolerance,
            fusion_enabled=settings.fusion_enabled,
            fusion_max_nodes=settings.fusion_max_nodes,
            fusion_max_expression_bytes=settings.fusion_max_expression_bytes,
        )
    except optimizer.OptimizationError as exc:
        failure = ExportError("graph optimisation failed", exc.diagnostics)
        diagnostic_path = _failure_report_path(report_path, output_directory)
        if diagnostic_path is not None:
            _write_bytes(
                diagnostic_path,
                json.dumps(
                    {
                        "format": EXPORT_FORMAT,
                        "version": EXPORT_VERSION,
                        "success": False,
                        "error": str(failure),
                        "diagnostics": failure.diagnostics,
                        "dependency_path": failure.dependency_path,
                        "settings": settings.to_dict(),
                        "budgets": {
                            "byte_ceiling": settings.byte_ceiling,
                            "memory_budget": settings.memory_budget,
                        },
                        "preserved_previous_artifact": True,
                        "stage": "optimization",
                    },
                    indent=2,
                    sort_keys=True,
                ).encode("utf-8"),
            )
        raise failure from exc

    if settings.frozen_embedded_specialization and any(
            node.operator_id == "nw.mesh.skinned_cage" for node in optimized.nodes):
        raise ExportError("skinned raster requires the full package player",
                          dependency_path=["raster_parts_v8", "frozen_embedded_specialization"])
    if nw06_export.uses_nw06(optimized) and settings.frames_in_flight != 2:
        raise ExportError("NW-06 raster export requires exactly two frames in flight",
                          dependency_path=["settings", "frames_in_flight"])

    output_directory.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(
        tempfile.mkdtemp(prefix=".nw05-export-stage-", dir=str(output_directory.parent))
    )
    artifacts: dict[str, ProfileArtifact] = {}
    compile_reports: dict[str, dict[str, Any]] = {}
    try:
        profile_order = [
            nwp.COMMON_PROFILE_ID,
            *sorted(
                set(optional_profiles)
                - {nwp.COMMON_PROFILE_ID}
            ),
        ]
        generation_modes = _generation_mode_map(optimized, settings)
        render_width, render_height = _graph_render_dimensions(document, optimized)
        for profile_id in profile_order:
            is_common = profile_id == nwp.COMMON_PROFILE_ID
            requirements_digest = KNOWN_PROFILES[profile_id]
            package_path = staging / f"{_profile_file_stem(profile_id)}.nwp"
            try:
                package_bytes, package, compile_report = _compile_profile_package(
                    optimized,
                    package_path,
                    profile_id=profile_id,
                    requirements_digest=requirements_digest,
                    generation_modes=generation_modes,
                    dxc_executable=dxc_executable,
                    optimization=optimization,
                    cache_dir=str(cache_dir) if cache_dir is not None else None,
                    allow_unpinned_dxc=allow_unpinned_dxc,
                    allow_test_payloads=allow_test_payloads,
                    generated_shaders_override=generated_shaders_override,
                    film_reconstruction=reconstruction is not None,
                )
            except nw03.CompilerError:
                raise
            if settings.frozen_embedded_specialization and any(
                parameter.type == "film_scene_v1" for parameter in package.parameters
            ):
                raise ExportError(
                    "NFS1 film scene tables require the full package player",
                    dependency_path=["film_scene_v1", "frozen_embedded_specialization"],
                )
            package, reconstruction_metadata = attach_reconstruction(package)
            if audio_payload:
                package = replace(package, audio_song=audio_payload, flags=package.flags | nwp.AUDIO_EXTENSION_FLAG)
            if audio_payload or reconstruction is not None:
                package_bytes = nwp.encode_package(package)
                package_path.write_bytes(package_bytes)
            compile_reports[profile_id] = compile_report
            logical_schedule = schedule.build_logical_schedule(
                package, frames_in_flight=settings.frames_in_flight
            )
            if allocation_query is None and not allow_test_payloads:
                physical = schedule.pending_physical_realization(
                    logical_schedule,
                    adapter_identity="pending-native-adapter",
                    player_width=render_width,
                    player_height=render_height,
                )
            else:
                physical = schedule.realize_physical_aliases(
                    logical_schedule,
                    package,
                    allocation_query=allocation_query,
                    adapter_identity=adapter_identity,
                    frames_in_flight=settings.frames_in_flight,
                    allow_simulated_allocation=allow_test_payloads,
                    player_width=render_width,
                    player_height=render_height,
                )
            shader_rows = [
                (
                    f"{shader.entry_point}:{shader.shader_id}",
                    shader.target,
                    len(shader.blob),
                )
                for shader in package.shaders
            ]
            excluded_optional = sorted(
                other_profile
                for other_profile in KNOWN_PROFILES
                if other_profile != nwp.COMMON_PROFILE_ID
                and other_profile != profile_id
            )
            template_path = Path(settings.player_template) if settings.player_template else None
            template_bytes = (
                template_path.read_bytes()
                if template_path is not None and template_path.is_file()
                else b""
            )
            if not allow_test_payloads and not template_bytes and not _package_host_preview:
                raise ExportError(
                    "production NW-05 export requires a configured Windows player template "
                    "so the generated specialized main can be compiled and linked",
                    dependency_path=["specialized_player", "template"],
                )
            runtime_dependencies, dependency_source = _runtime_dependencies(
                package, template_bytes
            )
            requires_aliasing = any(
                bool(group.get("aliased"))
                or (
                    bool(group.get("pending"))
                    and len(group.get("resource_ids", ())) > 1
                )
                for group in physical.alias_groups
            )
            manifest = optimizer.build_link_manifest(
                optimized,
                package=package,
                shader_blobs=shader_rows,
                excluded_optional_profiles=excluded_optional,
                profile_id=profile_id,
                requirements_digest=requirements_digest,
                optional_profile_id="" if is_common else profile_id,
                requires_aliasing=requires_aliasing,
                runtime_dependencies=runtime_dependencies,
                memory_budget_bytes=settings.memory_budget,
            )
            if compile_report.get("fixture", {}).get("shaders"):
                manifest["shaders"] = [
                    {
                        "specialization_id": row["specialization_id"],
                        "target": row["target"],
                        "blob_bytes": row["blob_size"],
                        "blob_sha256": row["blob_sha256"],
                        "hlsl_sha256": row["hlsl_sha256"],
                        "root_node_ids": row.get("root_node_ids", []),
                        "execution_root": row.get(
                            "execution_root", row["specialization_id"]
                        ),
                        "execution_order": int(row.get("execution_order", 0)),
                        "output_region": int(row.get("output_region", 0)),
                        "region_count": int(row.get("region_count", 1)),
                        "unfused": bool(row.get("unfused", False)),
                    }
                    for row in compile_report["fixture"]["shaders"]
                ]
            manifest["dependencies_source"] = dependency_source
            manifest["artifact_profile_id"] = profile_id
            manifest["artifact_requirements_digest"] = requirements_digest
            manifest["materialized_semantic_digest"] = (
                optimized.materialized_semantic_digest(generation_modes)
            )
            manifest["image_oracle_sha256"] = compile_report.get(
                "image_oracle_sha256", ""
            )
            manifest["image_oracle_status"] = compile_report.get(
                "image_oracle_status", "unavailable"
            )
            if compile_report.get("timeline"):
                manifest["timeline"] = compile_report["timeline"]
            if compile_report.get("instrumentation"):
                manifest["instrumentation"] = compile_report["instrumentation"]
            manifest["artifact_identity"] = artifact_key(
                profile_id, requirements_digest, emitted_requirements(package)
            )
            manifest["optional_artifact"] = not is_common or bool(film_optional_provenance)
            if "nw.shader.film" in manifest["retained"]["code"]:
                manifest["package_sha256"] = hashlib.sha256(package_bytes).hexdigest()
                manifest["film_workload"] = compile_report["film_workload"]
                # Native film still presents its declared raster when the
                # editable graph does not opt in to sampled History.
                manifest["present_geometry"] = {"width": render_width, "height": render_height}
            if film_optional_provenance:
                manifest["film_lowering"] = dict(film_optional_provenance)
            player_width, player_height = render_width, render_height
            if reconstruction is not None:
                manifest["optional_artifact"] = True
                manifest["reconstruction"] = reconstruction_metadata
                player_width, player_height = reconstruction.output_extent
                manifest["present_geometry"] = {"width": player_width, "height": player_height}
            _attach_audio_manifest(manifest, audio_payload, presentation_cues)
            if is_common and template_bytes and not allow_test_payloads and settings.frozen_embedded_specialization:
                import nwp_raster_grouped as grouped
                stencils = grouped.stencil_fingerprints(package.parameters,package.root_signatures,package.initialization)
                slots = {shader.shader_id for shader in package.shaders if shader.entry_point == grouped.STENCIL_ENTRY}
                if slots != {record["shader"] for record in stencils}:
                    raise ExportError("frozen RPT5 CPU verification requires exact stencil ownership")
                import nwp_raster_mesh_topology as topology
                mesh_tables = topology.fingerprints(package.parameters, package.root_signatures, package.initialization)
                if {shader.shader_id for shader in package.shaders if shader.entry_point == topology.ENTRY} != {
                    row["shader"] for row in mesh_tables
                }:
                    raise ExportError("frozen RPT5 CPU verification requires exact mesh topology ownership")
                if stencils or mesh_tables:
                    manifest["rpt5_frozen_asset_verification"] = FROZEN_RPT5_ASSET_VERIFICATION
            manifest["manifest_sha256"] = "sha256:v1:" + hashlib.sha256(
                nwp.canonical_json_bytes(
                    {
                        key: value
                        for key, value in manifest.items()
                        if key != "manifest_sha256"
                    }
                )
            ).hexdigest()
            manifest_data = optimizer.manifest_bytes(manifest)
            specialized_player_bytes: bytes | None = None
            if template_bytes and not allow_test_payloads:
                specialized_player_bytes = _link_specialized_manifest(
                    template_path, package_bytes, manifest, profile_id,
                    memory_budget_bytes=settings.memory_budget,
                    width=player_width, height=player_height,
                    present_sync_interval=settings.present_sync_interval,
                    build_root_override=(Path(settings.specialized_build_root)
                                         if settings.specialized_build_root else None),
                    frozen_embedded_specialization=settings.frozen_embedded_specialization,
                    film_inline_ray_payload_dir=settings.film_inline_ray_payload_dir,
                    streamline_include_dir=settings.streamline_include_dir,
                )
                manifest_data = optimizer.manifest_bytes(manifest)
                runtime_dependencies = manifest["retained"]["dependencies"]
                dependency_source = "specialized-pe-imports"
            decisions = plan_generation_vs_bake(
                optimized,
                settings,
                shader_blob_bytes=sum(len(shader.blob) for shader in package.shaders),
            )

            executable_bytes: bytes | None = None
            executable_name = ""
            if template_bytes:
                player_image = (
                    template_bytes
                    if allow_test_payloads
                    else specialized_player_bytes
                )
                if player_image is None:
                    raise ExportError(
                        "specialized player image is unavailable",
                        dependency_path=["specialized_player", "output"],
                    )
                embedded_manifest_payload = (
                    hashlib.sha256(manifest_data).digest()
                    if settings.frozen_embedded_specialization
                    else manifest_data
                )
                executable_bytes = embed_package(
                    player_image, package_bytes, embedded_manifest_payload
                )
                executable_name = f"{_profile_file_stem(profile_id)}.exe"

            schedule_data = json.dumps(
                logical_schedule.to_dict(), indent=2, sort_keys=True
            ).encode("utf-8")
            aliases_data = json.dumps(
                physical.to_dict(), indent=2, sort_keys=True
            ).encode("utf-8")
            player_source = generate_player_source(
                package_sha256=hashlib.sha256(package_bytes).hexdigest(),
                manifest_sha256=manifest["manifest_sha256"],
                manifest=manifest,
                memory_budget_bytes=settings.memory_budget,
                width=player_width,
                height=player_height,
                present_sync_interval=settings.present_sync_interval,
            ).encode("utf-8")
            aux_files = {
                f"{_profile_file_stem(profile_id)}.schedule.json": len(schedule_data),
                f"{_profile_file_stem(profile_id)}.aliases.json": len(aliases_data),
                f"{_profile_file_stem(profile_id)}.player.cpp": len(player_source),
            }
            if is_common:
                # Conventional duplicate names are separate distributed files.
                aux_files["link-manifest.json"] = len(manifest_data)

            size_report = analyze_package_size(
                package,
                package_bytes,
                manifest_bytes=len(manifest_data),
                executable_bytes=len(executable_bytes) if executable_bytes else 0,
                player_template_bytes=(
                    len(specialized_player_bytes)
                    if specialized_player_bytes is not None
                    else len(template_bytes)
                ),
                byte_ceiling=settings.byte_ceiling,
                runtime_dependencies=runtime_dependencies,
                dependency_source=dependency_source,
                artifact_files=aux_files,
            )
            if settings.byte_ceiling is None:
                size_report["export_file_binding"] = _export_file_binding(package_bytes, manifest_data, executable_bytes)
            if audio_payload:
                size_report["audio"] = {"song_payload_bytes": len(audio_payload),
                                        "synthesis_and_output_bytes": "pending_matched_measurement"}
            size_report["content"]["reachable_node_ids"] = list(
                optimized.reachable_node_ids
            )
            size_report["content"]["shader_specializations"] = [
                row[0] for row in shader_rows
            ]
            size_report["content"]["excluded_optional_implementations"] = manifest[
                "excluded"
            ]["optional_implementations"]
            size_report["artifact_identity"] = manifest["artifact_identity"]

            # Budget validation runs again after auxiliary/size-report bytes
            # are finalized below; this early check catches obvious failures.
            if size_report["distribution"]["within_byte_ceiling"] is False:
                raise _byte_ceiling_error(profile_id, size_report, executable_bytes,
                                          ["budget", profile_id, "byte_ceiling"],
                                          accounting_phase="stateless-pre-finalization")
            if physical.peak_bytes > settings.memory_budget:
                raise ExportError(
                    f"artifact '{profile_id}' exceeds the memory budget "
                    f"({physical.peak_bytes} > {settings.memory_budget})",
                    [
                        nwp.package_diagnostic(
                            "export_memory_budget_exceeded",
                            "peak physical realization bytes exceed the budget",
                        )
                    ],
                    dependency_path=["budget", profile_id, "memory_budget"],
                )

            artifacts[profile_id] = ProfileArtifact(
                profile_id=profile_id,
                requirements_digest=requirements_digest,
                emitted_requirements=emitted_requirements(package),
                artifact_key=manifest["artifact_identity"],
                package_bytes=package_bytes,
                package=package,
                manifest=manifest,
                logical_schedule=logical_schedule,
                physical_realization=physical,
                size_report=size_report,
                executable_bytes=executable_bytes,
                executable_name=executable_name,
                generation_decisions=decisions,
            )

        if prepare_staging is not None:
            prepare_staging(staging)
        for profile_id, artifact in artifacts.items():
            stem = _profile_file_stem(profile_id)
            _write_bytes(staging / f"{stem}.nwp", artifact.package_bytes)
            _write_bytes(
                staging / f"{stem}.manifest.json",
                optimizer.manifest_bytes(artifact.manifest),
            )
            _write_bytes(
                staging / f"{stem}.size.json",
                json.dumps(artifact.size_report, indent=2, sort_keys=True).encode("utf-8"),
            )
            _write_bytes(
                staging / f"{stem}.schedule.json",
                json.dumps(
                    artifact.logical_schedule.to_dict(), indent=2, sort_keys=True
                ).encode("utf-8"),
            )
            _write_bytes(
                staging / f"{stem}.aliases.json",
                json.dumps(
                    artifact.physical_realization.to_dict(), indent=2, sort_keys=True
                ).encode("utf-8"),
            )
            if profile_id == nwp.COMMON_PROFILE_ID:
                # Conventional, unambiguous names for downstream evidence tools.
                _write_bytes(
                    staging / "link-manifest.json",
                    optimizer.manifest_bytes(artifact.manifest),
                )
                _write_bytes(
                    staging / "size-report.json",
                    json.dumps(
                        artifact.size_report, indent=2, sort_keys=True
                    ).encode("utf-8"),
                )
            present_width, present_height = (
                reconstruction.output_extent if reconstruction is not None else (render_width, render_height)
            )
            if artifact.executable_bytes is not None:
                _write_bytes(
                    staging / artifact.executable_name,
                    artifact.executable_bytes,
                )
                source = generate_player_source(
                    package_sha256=hashlib.sha256(artifact.package_bytes).hexdigest(),
                    manifest_sha256=artifact.manifest["manifest_sha256"],
                    manifest=artifact.manifest,
                    memory_budget_bytes=settings.memory_budget,
                    width=present_width,
                    height=present_height,
                    present_sync_interval=settings.present_sync_interval,
                )
                _write_bytes(staging / f"{stem}.player.cpp", source.encode("utf-8"))
            else:
                source = generate_player_source(
                    package_sha256=hashlib.sha256(artifact.package_bytes).hexdigest(),
                    manifest_sha256=artifact.manifest["manifest_sha256"],
                    manifest=artifact.manifest,
                    memory_budget_bytes=settings.memory_budget,
                    width=present_width,
                    height=present_height,
                    present_sync_interval=settings.present_sync_interval,
                )
                _write_bytes(staging / f"{stem}.player.cpp", source.encode("utf-8"))

        def _report_payload() -> dict[str, Any]:
            common_artifact = artifacts[nwp.COMMON_PROFILE_ID]
            common_bytes = common_artifact.size_report["distribution"][
                "total_distributed_bytes"
            ]
            optional_bytes = sum(
                artifact.size_report["distribution"]["total_distributed_bytes"]
                for profile_id, artifact in artifacts.items()
                if profile_id != nwp.COMMON_PROFILE_ID
            )
            payload = {
            "format": EXPORT_FORMAT,
            "version": EXPORT_VERSION,
            "settings": settings.to_dict(),
            "source_graph": {
                "path": str(graph_path),
                "sha256": optimized.source_sha256,
            },
            "provenance": {
                "toolchain": compile_reports.get(nwp.COMMON_PROFILE_ID, {}).get(
                    "toolchain", {}
                ),
                "compiler": compile_reports.get(nwp.COMMON_PROFILE_ID, {}).get(
                    "compiler", {}
                ),
                "package_sha256": hashlib.sha256(
                    common_artifact.package_bytes
                ).hexdigest(),
                "manifest_sha256": common_artifact.manifest["manifest_sha256"],
                "executable_sha256": (
                    hashlib.sha256(common_artifact.executable_bytes).hexdigest()
                    if common_artifact.executable_bytes is not None
                    else "unavailable"
                ),
                "player_template_sha256": (
                    hashlib.sha256(
                        Path(settings.player_template).read_bytes()
                    ).hexdigest()
                    if settings.player_template
                    and Path(settings.player_template).is_file()
                    else "unavailable"
                ),
            },
            "optimized_ir": optimized.to_dict(),
            "optimized_ir_text_sha256": hashlib.sha256(
                optimized.to_text().encode("utf-8")
            ).hexdigest(),
            "profiles": {
                "common": {
                    "profile_id": nwp.COMMON_PROFILE_ID,
                    "requirements_digest": nwp.COMMON_REQUIREMENTS_DIGEST,
                    "artifact_key": common_artifact.artifact_key,
                    "distributed_bytes": common_bytes,
                },
                "optional": [
                    {
                        "profile_id": profile_id,
                        "requirements_digest": artifact.requirements_digest,
                        "artifact_key": artifact.artifact_key,
                        "distributed_bytes": artifact.size_report["distribution"][
                            "total_distributed_bytes"
                        ],
                        "independent_budget": True,
                    }
                    for profile_id, artifact in sorted(artifacts.items())
                    if profile_id != nwp.COMMON_PROFILE_ID
                ],
            },
            "budgets": {
                "byte_ceiling": settings.byte_ceiling,
                "memory_budget": settings.memory_budget,
                "common_distributed_bytes": common_bytes,
                "optional_distributed_bytes": optional_bytes,
                "common_within_byte_ceiling": (None if settings.byte_ceiling is None
                                               else common_bytes <= settings.byte_ceiling),
                "optional_independent": True,
                "common_baseline_raised_by_optional": False,
            },
            "content_accounting": {
                "reachable_node_ids": list(optimized.reachable_node_ids),
                "dead_node_ids": list(optimized.dead_nodes),
                "dead_outputs": [
                    f"{node}.{port}" for node, port in optimized.dead_outputs
                ],
                "retained_shaders": [
                    {
                        "shader_id": shader.shader_id,
                        "entry_point": shader.entry_point,
                        "target": shader.target,
                        "bytes": len(shader.blob),
                    }
                    for shader in common_artifact.package.shaders
                ],
                "retained_dependencies": common_artifact.manifest["retained"][
                    "dependencies"
                ],
                "excluded_optional_implementations": common_artifact.manifest[
                    "excluded"
                ]["optional_implementations"],
                "excluded_authoring_infrastructure": common_artifact.manifest[
                    "excluded"
                ][
                    "authoring_infrastructure"
                ],
            },
            "generation_vs_bake": {
                "automatic_oracle": False,
                "default": "generate",
                "decisions": list(common_artifact.generation_decisions),
                "documentation": (
                    "Bake is never selected automatically. Explicit bake overrides "
                    "record the measured package-parameter content that is actually "
                    "emitted, introduced code/shaders, startup cost, and peak memory. "
                    "Unsupported requests fail closed; unavailable measurements are "
                    "labelled rather than estimated."
                ),
            },
            "evidence": {
                "windows_native_executable": (
                    "generated"
                    if common_artifact.executable_bytes is not None
                    else "pending_unavailable"
                ),
                "gpu_alias_validation": "pending_unverified",
                "note": (
                    "Missing Windows/Ada/Blackwell coverage remains pending; "
                    "executed failures remain failures."
                ),
            },
            "success": True,
            }
            if _package_host_preview:
                payload["artifact_purpose"] = "package-host-preview"
            instrumentation = compile_reports.get(
                nwp.COMMON_PROFILE_ID, {}
            ).get("instrumentation", {})
            if instrumentation:
                payload["instrumentation"] = instrumentation
            return payload

        def _report_with_artifacts(payload: dict[str, Any]) -> dict[str, Any]:
            artifact_payloads = {}
            for key, artifact in sorted(artifacts.items()):
                stem = _profile_file_stem(key)
                artifact_payload = artifact.to_dict()
                artifact_payload["files"] = {
                    "package": f"{stem}.nwp",
                    "link_manifest": f"{stem}.manifest.json",
                    "size_report": f"{stem}.size.json",
                    "logical_schedule": f"{stem}.schedule.json",
                    "alias_realization": f"{stem}.aliases.json",
                    "player_source": f"{stem}.player.cpp",
                    "executable": artifact.executable_name,
                }
                artifact_payloads[key] = artifact_payload
            return {**payload, "artifacts": artifact_payloads}

        # An in-directory report is part of the distributed artifact, so stage
        # and account for it before publication.  The report embeds the size
        # totals that include itself, so iterate to a deterministic fixed point.
        reserved_reports = ["size-report.json", "link-manifest.json"]
        for profile, artifact in artifacts.items():
            stem = _profile_file_stem(profile)
            reserved_reports.extend((f"{stem}.nwp", f"{stem}.manifest.json", artifact.executable_name,
                                     *_artifact_auxiliary_names(stem, common=profile == nwp.COMMON_PROFILE_ID)))
        in_directory_report = _report_member(report_path, output_directory, reserved_reports)
        if in_directory_report is not None:
            if (staging / in_directory_report).exists():
                raise ExportError("requested export report would replace an existing artifact path")
            previous: bytes | None = None
            for _iteration in range(64):
                report = _report_payload()
                payload = json.dumps(
                    _report_with_artifacts(report), indent=2, sort_keys=True
                ).encode("utf-8")
                _write_bytes(staging / in_directory_report, payload)
                _finalize_size_accounting(
                    staging,
                    artifacts,
                    settings,
                    common_extra_files=(str(in_directory_report),),
                )
                if previous == payload:
                    break
                previous = payload
            else:
                raise ExportError(
                    "in-directory report size accounting did not converge",
                    dependency_path=["size_report", "report"],
                )
            report = _report_payload()
        else:
            _finalize_size_accounting(staging, artifacts, settings)
            report = _report_payload()

        # Final publication is all-or-nothing for the directory.
        external_report_temp: Path | None = None
        if report_path is not None and in_directory_report is None:
            destination_report = Path(report_path)
            destination_report.parent.mkdir(parents=True, exist_ok=True)
            fd, raw_tmp = tempfile.mkstemp(
                prefix=".nw05-report-", suffix=".tmp",
                dir=str(destination_report.parent),
            )
            external_report_temp = Path(raw_tmp)
            with os.fdopen(fd, "wb") as stream:
                stream.write(
                    json.dumps(
                        _report_with_artifacts(report),
                        indent=2,
                        sort_keys=True,
                    ).encode("utf-8")
                )
                stream.flush()
                os.fsync(stream.fileno())

        def _publish_external_report() -> None:
            if external_report_temp is not None:
                os.replace(external_report_temp, Path(report_path))

        try:
            _publish_directory(
                staging, output_directory, after_publish=_publish_external_report
            )
        finally:
            if external_report_temp is not None:
                try:
                    external_report_temp.unlink()
                except FileNotFoundError:
                    pass
        staging = output_directory
        return ExportResult(
            output_directory=str(output_directory),
            settings=settings,
            artifacts=artifacts,
            report=report,
            common_artifact_key=artifacts[nwp.COMMON_PROFILE_ID].artifact_key,
        )
    except Exception as exc:
        if staging.exists() and staging != output_directory:
            shutil.rmtree(staging, ignore_errors=True)
        if report_path is not None:
            diagnostic_report = {
                "format": EXPORT_FORMAT,
                "version": EXPORT_VERSION,
                "success": False,
                "error": str(exc),
                "diagnostics": getattr(exc, "diagnostics", []),
                "dependency_path": getattr(exc, "dependency_path", []),
                "settings": settings.to_dict(),
                "budgets": {
                    "byte_ceiling": settings.byte_ceiling,
                    "memory_budget": settings.memory_budget,
                },
                "preserved_previous_artifact": True,
            }
            diagnostic_path = _failure_report_path(report_path, output_directory)
            assert diagnostic_path is not None
            _write_bytes(
                diagnostic_path,
                json.dumps(diagnostic_report, indent=2, sort_keys=True).encode("utf-8"),
            )
        raise


def _profile_file_stem(profile_id: str) -> str:
    return profile_id.replace(".", "_")


# ---------------------------------------------------------------------------
# inspect-size
# ---------------------------------------------------------------------------


def _sampled_film_package(package: nwp.NwpPackage) -> bool:
    return any(record.operator_id == "nw.feedback.scene_image" for record in package.history)


def _inspect_artifact_byte_ceiling(package: nwp.NwpPackage, manifest: Mapping[str, Any]) -> int | None:
    if _sampled_film_package(package) or (
        "nw.shader.film" in manifest.get("retained", {}).get("code", ())
    ):
        return None
    return DEFAULT_BYTE_CEILING


def _discover_informational_report_files(
    size_report_path: Path, package_data: bytes, artifact_files: dict[str, int], *,
    primary_paths: frozenset[str], manifest: bytes | None, executable: bytes | None,
) -> None:
    """Find shipped reports only when the ledger binds every selected primary file."""
    if manifest is None or not size_report_path.is_file():
        return
    try:
        document = json.loads(size_report_path.read_bytes())
    except (OSError, ValueError):
        return
    if not isinstance(document, dict) or document.get("export_file_binding") != _export_file_binding(
        package_data, manifest, executable,
    ):
        return
    distribution = document.get("distribution")
    files = distribution.get("artifact_files") if isinstance(distribution, dict) else None
    if not isinstance(files, dict):
        return
    directory = size_report_path.parent.resolve()
    for name in files:
        relative = Path(name)
        if (relative.is_absolute() or not relative.parts or ".." in relative.parts
                or relative.as_posix() in primary_paths):
            continue
        candidate = directory / relative
        try:
            if candidate.resolve().is_relative_to(directory) and candidate.is_file():
                artifact_files[relative.as_posix()] = candidate.stat().st_size
        except (OSError, RuntimeError):
            continue


def _read_inspection_file(path: Path) -> bytes | None:
    try:
        return path.read_bytes() if path.is_file() else None
    except OSError:
        return None


def _manifest_object(payload: bytes | None) -> dict[str, Any]:
    try:
        obj = json.loads(payload) if payload is not None else None
    except ValueError:
        return {}
    return obj if isinstance(obj, dict) else {}


def _same_embedded_manifest(external: bytes | None, embedded: bytes) -> bool:
    return external is not None and (external == embedded or (
        len(embedded) == hashlib.sha256().digest_size and hashlib.sha256(external).digest() == embedded
    ))


def _inspect_informational_film(
    target: Path, package: nwp.NwpPackage, data: bytes, raw: bytes,
    embedded: bytes | None, manifest_path: Path, executable_path: Path, canonical_sampled: bool,
) -> dict[str, Any]:
    """Count only actual same-build companions of the selected film artifact."""
    selecting_exe = embedded is not None
    stem = target.stem
    exterior = _read_inspection_file(manifest_path)
    exterior_metadata = _manifest_object(exterior)
    package_digest = hashlib.sha256(data).hexdigest()
    exterior_is_bound = exterior_metadata.get("package_sha256") == package_digest
    executable: bytes | None = raw if selecting_exe else _read_inspection_file(executable_path)
    if not selecting_exe and executable is not None:
        try:
            exe_package, exe_manifest = extract_embedded_package(executable)
        except ExportError:
            executable = None
        else:
            if exe_package != data or (exterior_is_bound and not _same_embedded_manifest(exterior, exe_manifest)):
                executable = None
            else:
                embedded = exe_manifest
    if selecting_exe:
        accept_exterior = embedded is not None and _same_embedded_manifest(exterior, embedded)
    else:
        accept_exterior = exterior_is_bound or (embedded is not None and _same_embedded_manifest(exterior, embedded))
    metadata = exterior_metadata if accept_exterior else _manifest_object(embedded)
    sibling_package_path = target.with_suffix(".nwp")
    if canonical_sampled and not sibling_package_path.is_file():
        sibling_package_path = target.parent / "common.nwp"
    artifact_files: dict[str, int] = {}
    size_name = "size-report.json" if canonical_sampled else f"{stem}.size.json"
    _discover_informational_report_files(
        target.parent / size_name, data, artifact_files,
        primary_paths=frozenset({target.name, sibling_package_path.name, executable_path.name, manifest_path.name}),
        manifest=exterior if accept_exterior else embedded, executable=executable,
    )
    exterior_size = len(exterior) if accept_exterior and exterior is not None else 0
    result = analyze_package_size(
        package, data, manifest_bytes=exterior_size, executable_bytes=len(executable or b""),
        byte_ceiling=None, runtime_dependencies=metadata.get("retained", {}).get("dependencies"),
        dependency_source=metadata.get("dependencies_source", "manifest-unavailable"),
        artifact_files=artifact_files,
    )
    distribution = result["distribution"]
    if selecting_exe:
        if _read_inspection_file(sibling_package_path) == data:
            artifact_files[sibling_package_path.name] = len(data)
        if accept_exterior:
            artifact_files[manifest_path.name] = exterior_size
        distribution["embedded_package_bytes"] = len(data)
        distribution["embedded_manifest_bytes"] = len(embedded or b"")
        distribution["embedded_content_counted_in_executable"] = True
        distribution["artifact_files"] = dict(sorted(artifact_files.items()))
        distribution["artifact_file_bytes"] = sum(artifact_files.values())
        distribution["total_distributed_bytes"] = len(raw) + distribution["artifact_file_bytes"]
    if executable is not None and embedded is not None:
        overlay = len(data) + len(embedded) + EMBED_FOOTER_SIZE
        distribution["player_template_bytes"] = len(executable) - overlay
        distribution["embedded_package_growth_bytes"] = overlay
    result["dependency_cost_total_bytes"] = (
        distribution["total_distributed_bytes"] + result["dependency_distributed_bytes"]
    )
    result["distribution_discovered"] = {
        "manifest_path": str(manifest_path) if accept_exterior else "",
        "executable_path": str(executable_path) if executable is not None else "",
        "manifest_bytes": exterior_size,
        "executable_bytes": len(executable or b""),
    }
    if metadata:
        result["manifest_sha256"] = metadata.get("manifest_sha256", "")
        result["artifact_identity"] = metadata.get("artifact_identity", "")
    result["path"] = str(target)
    result["capability"] = {
        "profile_id": package.capability.profile_id,
        "requirements_digest": package.capability.requirements_digest,
        "optional_profile_id": package.capability.optional_profile_id,
    }
    return result


def inspect_size(path: str | os.PathLike[str]) -> dict[str, Any]:
    """Attribute package and export directory bytes without GPU submission."""
    target = Path(path)
    if target.is_dir():
        artifacts: list[dict[str, Any]] = []
        total = 0
        total_distributed = 0
        for package_path in sorted(target.glob("*.nwp")):
            data = package_path.read_bytes()
            inspection = nwp.inspect_package_bytes(data)
            if not inspection.valid or inspection.package is None:
                raise ExportError(
                    f"invalid package '{package_path}'",
                    list(inspection.diagnostics),
                )
            stem = package_path.with_suffix("")
            sampled = _sampled_film_package(inspection.package)
            manifest_path = target / ("link-manifest.json" if sampled else f"{stem.name}.manifest.json")
            exe_stem = _profile_file_stem(nwp.COMMON_PROFILE_ID) if sampled else stem.name
            executable_path = target / f"{exe_stem}.exe"
            manifest_bytes = (
                len(manifest_path.read_bytes()) if manifest_path.is_file() else 0
            )
            executable_bytes = (
                len(executable_path.read_bytes()) if executable_path.is_file() else 0
            )
            manifest = (_manifest_object(_read_inspection_file(manifest_path)) if sampled else
                        json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {})
            if _inspect_artifact_byte_ceiling(inspection.package, manifest) is None:
                artifacts.append(inspect_size(package_path))
                total += len(data)
                continue
            common = (
                inspection.package.capability.profile_id
                == nwp.COMMON_PROFILE_ID
            )
            artifact_files: dict[str, int] = {}
            for name in _artifact_auxiliary_names(stem.name, common=common):
                aux_path = target / name
                if aux_path.is_file() and (not sampled or aux_path != manifest_path):
                    artifact_files[name] = aux_path.stat().st_size
            size = analyze_package_size(
                inspection.package,
                data,
                manifest_bytes=manifest_bytes,
                executable_bytes=executable_bytes,
                runtime_dependencies=manifest.get("retained", {}).get(
                    "dependencies"
                ),
                dependency_source=manifest.get(
                    "dependencies_source", "manifest-unavailable"
                ),
                artifact_files=artifact_files,
            )
            size["distribution_discovered"] = {
                "manifest_path": str(manifest_path) if manifest_path.is_file() else "",
                "executable_path": str(executable_path) if executable_path.is_file() else "",
                "manifest_bytes": manifest_bytes,
                "executable_bytes": executable_bytes,
            }
            if manifest:
                size["manifest_sha256"] = manifest.get("manifest_sha256", "")
                size["artifact_identity"] = manifest.get("artifact_identity", "")
            size["path"] = str(package_path)
            artifacts.append(size)
            total += len(data)
            total_distributed += size["distribution"]["total_distributed_bytes"]
        if not artifacts:
            raise ExportError(f"no .nwp artifacts in '{target}'")
        files = {path.name: path.stat().st_size for path in target.iterdir() if path.is_file()}
        for artifact in artifacts:
            distribution = artifact["distribution"]
            if distribution["byte_ceiling"] is None:
                files.update(distribution["artifact_files"])
        total_distributed = sum(files.values())
        return {
            "format": "nw05-inspect-size",
            "version": 1,
            "directory": str(target),
            "artifact_count": len(artifacts),
            "total_package_bytes": total,
            "total_distributed_bytes": total_distributed,
            "artifacts": artifacts,
        }
    raw = target.read_bytes()
    executable_bytes = 0
    embedded_manifest_bytes = 0
    embedded_manifest = None
    if target.suffix.lower() == ".exe":
        try:
            data, embedded_manifest = extract_embedded_package(raw)
            executable_bytes = len(raw)
            embedded_manifest_bytes = len(embedded_manifest)
        except ExportError as exc:
            raise ExportError(
                f"executable '{target}' has no valid embedded package: {exc}"
            ) from exc
    else:
        data = raw
    inspection = nwp.inspect_package_bytes(
        data, allow_dev=not bool(len(data) > 16 and data[16] & 1)
    )
    if not inspection.valid or inspection.package is None:
        raise ExportError(f"invalid package '{target}'", list(inspection.diagnostics))
    stem = target.with_suffix("")
    sampled = _sampled_film_package(inspection.package)
    canonical_exe_stem = _profile_file_stem(nwp.COMMON_PROFILE_ID)
    requested_manifest = target.with_suffix(".manifest.json")
    # A CLI single-file export renames the playable output and delivers a
    # same-stem manifest. Only a canonical directory uses the generic names.
    canonical_sampled = (sampled and not requested_manifest.is_file()
                         and target.name in {"common.nwp", f"{canonical_exe_stem}.exe"})
    manifest_path = target.parent / "link-manifest.json" if canonical_sampled else requested_manifest
    executable_path = target if target.suffix.lower() == ".exe" else target.with_suffix(".exe")
    if canonical_sampled and not executable_path.is_file():
        executable_path = target.parent / f"{canonical_exe_stem}.exe"
    manifest_bytes = (
        len(manifest_path.read_bytes()) if manifest_path.is_file() else embedded_manifest_bytes
    )
    if target.suffix.lower() != ".exe":
        executable_bytes = (
            len(executable_path.read_bytes()) if executable_path.is_file() else 0
        )
    embedded_is_film = _inspect_artifact_byte_ceiling(inspection.package, _manifest_object(embedded_manifest)) is None
    manifest: dict[str, Any] = {}
    if manifest_path.is_file() and not embedded_is_film:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if embedded_is_film or _inspect_artifact_byte_ceiling(inspection.package, manifest) is None:
        return _inspect_informational_film(
            target, inspection.package, data, raw, embedded_manifest, manifest_path, executable_path, canonical_sampled,
        )
    common = inspection.package.capability.profile_id == nwp.COMMON_PROFILE_ID and (not sampled or canonical_sampled)
    artifact_files: dict[str, int] = {}
    for name in _artifact_auxiliary_names("common" if canonical_sampled else stem.name, common=common):
        aux_path = target.parent / name
        if aux_path.is_file() and (not sampled or aux_path != manifest_path):
            artifact_files[name] = aux_path.stat().st_size
    result = analyze_package_size(
        inspection.package,
        data,
        manifest_bytes=manifest_bytes,
        executable_bytes=executable_bytes,
        runtime_dependencies=manifest.get("retained", {}).get("dependencies"),
        dependency_source=manifest.get("dependencies_source", "manifest-unavailable"),
        artifact_files=artifact_files,
    )
    if target.suffix.lower() == ".exe":
        distribution = result["distribution"]
        sibling_package = target.with_suffix(".nwp")
        if canonical_sampled and not sibling_package.is_file():
            sibling_package = target.parent / "common.nwp"
        sibling_manifest = manifest_path
        if sibling_package.is_file():
            artifact_files[sibling_package.name] = sibling_package.stat().st_size
        if sibling_manifest.is_file():
            artifact_files[sibling_manifest.name] = (
                sibling_manifest.stat().st_size
            )
        distribution["embedded_package_bytes"] = len(data)
        distribution["embedded_manifest_bytes"] = manifest_bytes
        distribution["embedded_content_counted_in_executable"] = True
        distribution["artifact_files"] = dict(sorted(artifact_files.items()))
        distribution["artifact_file_bytes"] = sum(artifact_files.values())
        distribution["total_distributed_bytes"] = (
            executable_bytes + distribution["artifact_file_bytes"]
        )
        distribution["within_byte_ceiling"] = (
            distribution["total_distributed_bytes"] <= distribution["byte_ceiling"]
        )
    result["distribution_discovered"] = {
        "manifest_path": str(manifest_path) if manifest_path.is_file() else "",
        "executable_path": str(executable_path) if executable_path.is_file() else "",
        "manifest_bytes": manifest_bytes,
        "executable_bytes": executable_bytes,
    }
    result["path"] = str(target)
    result["capability"] = {
        "profile_id": inspection.package.capability.profile_id,
        "requirements_digest": inspection.package.capability.requirements_digest,
        "optional_profile_id": inspection.package.capability.optional_profile_id,
    }
    return result


# Backwards-friendly aliases.
export = export_graph
inspect_size_report = inspect_size
build_export = export_graph

