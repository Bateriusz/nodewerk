#!/usr/bin/env python3
"""Nodewerk `.nwp` version 1 container: writer, bounded reader, inspector, and validator.

The format is deliberately small and explicit.  It is a delivery/execution
container, not an authoring document: release packages contain only the
capability contract, GPU resource descriptors, primitive initialization/frame
instructions, parameters/timeline data, raw shader payloads, raw root-signature
payloads, and an integrity checksum.  Source maps, reflection tables, editor
layout, source paths, and source text live in development sidecars.

All multi-byte fields are little-endian.  Every length/count is checked before
the corresponding allocation or loop.  A package checksum detects accidental
corruption; it is not an authenticity signature.  Parsing deliberately is not a
sandbox for hostile shaders.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

try:  # The package tooling and the NW-01 shader tool live in the same directory.
    from offline_shader_pack import validate_dxil_container
except Exception:  # pragma: no cover - direct script execution edge case
    validate_dxil_container = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Stable v1 constants
# ---------------------------------------------------------------------------

MAGIC = b"NWPKG1\n\x00"
FORMAT_NAME = "nwp"
VERSION_MAJOR = 1
VERSION_MINOR = 0
# NW-09 adds an explicitly versioned, optional stateful-content extension.
# Stateless exports continue to emit exactly version 1.0 bytes.
VERSION_MINOR_STATEFUL = 1
VERSION_MINOR_AUDIO = 2
VERSION_MINOR_LINKED_FILM = 3
AUDIO_EXTENSION_FLAG = 4
LINKED_FILM_EXTENSION_FLAG = 8
SECTION_AUDIO = "AUDI"
STATEFUL_EXTENSION_FLAG = 2
SUPPORTED_PACKAGE_FLAGS = 1 | STATEFUL_EXTENSION_FLAG | AUDIO_EXTENSION_FLAG | LINKED_FILM_EXTENSION_FLAG
HEADER_SIZE = 64
SECTION_ENTRY_SIZE = 32
CHECKSUM_SIZE = 32
# CKPT section header: u16 version + u16 flags + u32 record count.
_CHECKPOINT_SECTION_HEADER_BYTES = 8
CHECKSUM_ALGORITHM_SHA256 = 1

SECTION_CAPABILITY = "CAP "
SECTION_RESOURCES = "RES "
SECTION_INITIALIZATION = "INIT"
SECTION_FRAME = "FRAM"
SECTION_PARAMETERS = "PARM"
SECTION_SHADERS = "SHDR"
SECTION_ROOT_SIGNATURES = "RSIG"
SECTION_DEV = "DEVC"
SECTION_HISTORY = "HIST"
SECTION_CHECKPOINTS = "CKPT"
# The stateful package minor remains 1.  This is the HIST *record* version:
# version 2 carries the exact packed initial-state bytes so a packaged player
# can fill the declared state resource without reinterpreting authoring text.
HISTORY_RECORD_VERSION = 2

ROOT_SIGNATURE_DXBC_MAGIC = b"DXBC"
ROOT_SIGNATURE_CHUNK = b"RTS0"
ROOT_SIGNATURE_VERSION = 1

REQUIRED_RELEASE_SECTIONS = (
    SECTION_CAPABILITY,
    SECTION_RESOURCES,
    SECTION_INITIALIZATION,
    SECTION_FRAME,
    SECTION_PARAMETERS,
    SECTION_ROOT_SIGNATURES,
    SECTION_SHADERS,
)
STATEFUL_EXTENSION_SECTIONS = (SECTION_HISTORY, SECTION_CHECKPOINTS)
KNOWN_SECTIONS = frozenset(
    REQUIRED_RELEASE_SECTIONS + (SECTION_DEV, SECTION_AUDIO) + STATEFUL_EXTENSION_SECTIONS
)

COMMON_PROFILE_ID = "nw.common.d3d12.fl12_0.sm6_0.v1"
COMMON_REQUIREMENTS_DIGEST = (
    "sha256:v1:d2c53aeaebb76024b3ec89f59814a00e84aaa5131e190a802ede0a956302e17a"
)
PINNED_DXC_VERSION = "1.8.2407"
OPTIONAL_PROFILE_WAVE_OPS = "nw.optional.d3d12.wave_ops.v1"
OPTIONAL_PROFILE_WAVE_OPS_DIGEST = (
    "sha256:v1:4a95a94d96d66eaccc3127a0b84d57b6e28d7a5f53a80b2d1ad2030e35e9d3a7"
)
KNOWN_OPTIONAL_PROFILES = {
    OPTIONAL_PROFILE_WAVE_OPS: OPTIONAL_PROFILE_WAVE_OPS_DIGEST,
}

FEATURE_LEVEL_12_0 = 0xC000
SHADER_MODEL_6_0 = 0x0060
SHADER_MODEL_TEXT_6_0 = "6_0"
RESOURCE_BINDING_TIER_2 = 2
RESOURCE_HEAP_TIER_2 = 2
MIN_WINDOWS_BUILD = 22631
MAX_CBV_SRV_UAV_DESCRIPTORS_PER_FRAME = 4096
MAX_SAMPLER_DESCRIPTORS_PER_FRAME = 64
MAX_ROOT_SIGNATURE_DWORD_COST = 16
MAX_COMPUTE_THREADS_PER_GROUP = 1024
MAX_TEXTURE_2D_DIMENSION = 8192
MAX_TEXTURE_ARRAY_SIZE = 2048
MAX_MIP_LEVELS = 15
MAX_BUFFER_BYTES = 64 * 1024 * 1024
NATIVE_UHD_EXTENT = (3840, 2160)
NATIVE_UHD_SURFACE_BYTES = 16 * 3840 * 2160
# These two GPU allocations are descriptors, not serialized payloads. The
# early reader can only check absolute ceilings; validate_package_model then
# proves each exact allocation and all cue dispatches from the CFA1/NFS data.
_CUE_EXTENTS = {(1920, 1080), (2560, 1440), (3840, 2160)}
# The stock Common observer has one untitled cue and the canonical empty CFA1.
_CUE_OBSERVER_EXTENT = (160, 90)
_MAX_CUE_OUTPUT = 16 * 3840 * 2160
_MAX_CUE_PREPARED = (MAX_BUFFER_BYTES + _MAX_CUE_OUTPUT
                     + 40 * 1920 * 1080 + 40 * 960 * 540)


def _advertises_cue_buffers(cap):
    return (cap.profile_id == COMMON_PROFILE_ID and cap.requirements_digest == COMMON_REQUIREMENTS_DIGEST
            and not cap.optional_profile_id and "frame.select_cue" in cap.required_frame_instructions)


def _advertises_native_uhd_buffers(cap):
    # Bounded preparse candidate; the complete native program is proved later.
    return (cap.profile_id == COMMON_PROFILE_ID and cap.requirements_digest == COMMON_REQUIREMENTS_DIGEST
            and not cap.optional_profile_id and not cap.optional_requirements_digest
            and cap.limit_max_buffer_bytes == NATIVE_UHD_SURFACE_BYTES
            and "frame.present" in cap.required_frame_instructions
            and "frame.dispatch" in cap.required_frame_instructions
            and not {"frame.select_cue", "frame.global_clock"}.intersection(cap.required_frame_instructions))


def _buffer_limit(resource, extended, native_uhd=False):
    if (native_uhd and resource.kind == "buffer" and resource.binding_space == 0
            and resource.pass_family == "compute.math_noise" and resource.flags == 0):
        if (resource.resource_id, resource.name, resource.format, resource.usage, resource.binding_slot) in {
                (2, "output", "DXGI_FORMAT_R32_UINT", "uav", 0),
                (3, "film_previous", "DXGI_FORMAT_R32_UINT", "srv", 2),
                (4, "film_current", "DXGI_FORMAT_R32_UINT", "srv", 1),
                (5, "output", "DXGI_FORMAT_R32G32B32A32_FLOAT", "uav", 0)}:
            return NATIVE_UHD_SURFACE_BYTES
    if (extended and resource.kind == "buffer" and resource.usage == "uav"
            and resource.format == "DXGI_FORMAT_R32_UINT" and resource.binding_space == 0
            and resource.pass_family == "compute.math_noise" and resource.flags == 0):
        if (resource.resource_id, resource.name, resource.binding_slot) == (2, "output", 0):
            return _MAX_CUE_OUTPUT
        if (resource.resource_id, resource.name, resource.binding_slot) == (7, "film_prepared", 1):
            return _MAX_CUE_PREPARED
    return MAX_BUFFER_BYTES

import nwp_raster
import nwp_frame_color_resolve as frame_color
import nwp_raster_cage
import nwp_raster_grouped
import nwp_raster_mesh_topology
import nwp_retained

_CLOSED_RASTER_FAMILIES = nwp_raster.FAMILIES | nwp_retained.FAMILIES | {frame_color.FAMILY}

SWAP_CHAIN_BUFFER_COUNT = 2

REQUIRED_DXGI_FORMATS = (
    "DXGI_FORMAT_R8G8B8A8_UNORM",
    "DXGI_FORMAT_R32G32B32A32_FLOAT",
    "DXGI_FORMAT_R32_UINT",
    "DXGI_FORMAT_D32_FLOAT",
)
KNOWN_DXGI_FORMATS = frozenset(REQUIRED_DXGI_FORMATS)
KNOWN_SHADER_TARGETS = frozenset({"cs_6_0", "vs_6_0", "ps_6_0"})
KNOWN_SHADER_TARGET_PREFIXES = frozenset({"cs", "vs", "ps"})
KNOWN_RESOURCE_KINDS = frozenset({"buffer", "texture2d", "texture3d"})
KNOWN_RESOURCE_USAGES = frozenset(
    {"uav", "srv", "cbv", "sampler", "rtv", "dsv", "readback", "uav_srv", "rtv_srv", "dsv_srv"}
)
KNOWN_PARAMETER_TYPES = frozenset(
    {"float", "float2", "float3", "float4", "uint", "int", frame_color.SELECTOR, "film_scene_v1", "film_overlay_v1", "film_glare_v1", "raster_parts_v2", "raster_parts_v3", "raster_parts_v4", "raster_parts_v5", "raster_parts_v6", "raster_parts_v7", "raster_parts_v8", nwp_raster_grouped.STENCIL_TYPE, nwp_raster_mesh_topology.TYPE, *nwp_raster_cage.TYPES, *nwp_retained.ALL_RECIPE_TYPES, nwp_retained.PROTOTYPE_TYPE, *nwp_retained.SHELL_IMAGE_TYPES, nwp_retained.spatial.TYPE, *nwp_retained.TYPES}
)
KNOWN_PARAMETER_PHASES = frozenset({"initialization", "frame", "timeline"})
KNOWN_TIMELINE_INTERPOLATIONS = frozenset({"none", "linear", "step"})

# Fixed per-pass-family binding conventions.  These are intentionally not
# discovered through runtime reflection.
PASS_FAMILY_BINDINGS: dict[str, dict[str, tuple[str, int, int]]] = {
    "compute.math_noise": {
        "params": ("cbv", 0, 0),   # b0
        "input": ("srv", 0, 0),    # t0
        "output": ("uav", 0, 0),   # u0
        "sampler": ("sampler", 0, 0),  # s0
    },
    # NW-06 GPU initialization.  One generation dispatch writes the texture,
    # vertex/index buffers, flat instance/material tables, and indirect draw
    # arguments.  It is initialization-only and never enters the frame stream.
    "compute.nw06.generate": {
        "params": ("cbv", 0, 0),
        "output": ("uav", 0, 0),
        "vertices": ("uav", 1, 0),
        "indices": ("uav", 2, 0),
        "instances": ("uav", 3, 0),
        "args": ("uav", 4, 0),
    },
    # Dense material table generation.  Separate from the scene generator so
    # the material constants use their own bounded root-constant block.
    "compute.nw06.material": {
        "params": ("cbv", 0, 0),
        "output": ("uav", 0, 0),
    },
    "compute.nw06.instances": {
        "params": ("cbv", 0, 0),
        "output": ("uav", 0, 0),
        "args": ("uav", 1, 0),
    },
    "compute.nw06.camera": {
        "params": ("cbv", 0, 0),
        "output": ("uav", 0, 0),
    },
    "compute.nw06.light": {
        "params": ("cbv", 0, 0),
        "output": ("uav", 0, 0),
    },
    # One conventional indexed instanced raster pass.  The vertex and index
    # buffers are bound through the input assembler; instance and material
    # tables are dense structured/raw SRV tables.
    "graphics.nw06.instanced": {
        "params": ("cbv", 0, 0),
        "texture": ("srv", 0, 0),
        "instances": ("srv", 1, 0),
        "materials": ("srv", 2, 0),
        "camera": ("srv", 3, 0),
        "light": ("srv", 4, 0),
        "depth": ("dsv", 0, 0),
    },
    # Half-resolution bloom and tonemapping compute post chain.
    "compute.nw06.post": {
        "params": ("cbv", 0, 0),
        "input": ("srv", 0, 0),
        "bloom": ("srv", 1, 0),
        "output": ("uav", 0, 0),
    },
}

# The generic v1 compiler historically fingerprints this complete transcript,
# even for a graph using only math_noise. Keep that identity independent of
# newer backends; their own lowering fingerprints own their additional roles.
COMPILER_V1_PASS_FAMILY_BINDINGS = {name: dict(bindings) for name, bindings in PASS_FAMILY_BINDINGS.items()}

# These literal families are contextually admitted only after the closed
# schedule proves every raster record and bank. The old NW-06 contracts stay
# unchanged, including their required parameter roots.
PASS_FAMILY_BINDINGS.update({
    nwp_raster.SKIN: {"time": ("cbv", 0, 0), "skin_recipe": ("srv", 25, 0),
                      "skin_scratch": ("uav", 1, 0), "skin_vertices": ("uav", 2, 0)},
    nwp_raster.INIT: {name: ("uav", slot, 0) for slot, (name, _, _) in enumerate(nwp_raster.STORAGE)},
    nwp_raster.SURFACE: {"time": ("cbv", 0, 0), "image0": ("srv", 0, 0),
        "image1": ("srv", 1, 0), "instance": ("srv", 2, 0),
        "color": ("rtv", 0, 0), "depth": ("dsv", 0, 0)},
    nwp_raster.OUTPUT: {"time": ("cbv", 0, 0), "color": ("srv", 0, 0), "output": ("uav", 0, 0)},
    nwp_raster.SPATIAL: {"source": ("srv", 0, 0), "destination": ("uav", 0, 0)},
    **{family: {} for family in nwp_retained.FAMILIES},
    frame_color.FAMILY: {"source_color": ("srv", 0, 0)},
})

# Bounded decode limits.  A reader rejects a package before allocating a buffer
# larger than these values.
MAX_PACKAGE_BYTES = 64 * 1024 * 1024
MAX_SECTION_BYTES = 16 * 1024 * 1024
MAX_LINKED_FILM_PARAMETER_BYTES = 24 * 1024 * 1024
MAX_SUPPORTED_SECTION_BYTES = MAX_LINKED_FILM_PARAMETER_BYTES
MAX_DECODED_BYTES = 4 * MAX_PACKAGE_BYTES
MAX_SECTION_COUNT = 64
MAX_RECORD_COUNT = 4096
MAX_FIELD_COUNT = 64
MAX_STRING_BYTES = 4096
MAX_BLOB_BYTES = 8 * 1024 * 1024
MAX_INSTRUCTION_OPERANDS = 32

CAPABILITY_FIELDS: dict[str, tuple[str, bool]] = {
    # name: (type, required)
    "profile_id": ("string", True),
    "requirements_digest": ("string", True),
    "optional_profile_id": ("string", True),
    "optional_requirements_digest": ("string", True),
    "optional_profile_separate_artifact": ("bool", True),
    "feature_level": ("u32", True),
    "shader_model": ("u32", True),
    "shader_model_text": ("string", True),
    "resource_binding_tier": ("u32", True),
    "resource_heap_tier": ("u32", True),
    "direct_queue_count": ("u32", True),
    "max_cbv_srv_uav_descriptors_per_frame": ("u32", True),
    "max_sampler_descriptors_per_frame": ("u32", True),
    "max_root_signature_dword_cost": ("u32", True),
    "min_windows_build": ("u32", True),
    "required_dxgi_formats": ("string_list", True),
    "limit_max_texture_2d_dimension": ("u32", True),
    "limit_max_compute_threads_per_group": ("u32", True),
    "limit_max_buffer_bytes": ("u64", True),
    "limit_swap_chain_buffer_count": ("u32", True),
    "emitted_shader_targets": ("string_list", True),
    "runtime_dxc_dependency": ("bool", True),
    "runtime_slang_dependency": ("bool", True),
    "agility_sdk_required": ("bool", True),
    "toolchain_dxc_version": ("string", True),
    "toolchain_identity": ("string", True),
    "compiler_fingerprint": ("string", True),
    "profile_fingerprint": ("string", True),
    "required_init_instructions": ("string_list", True),
    "required_frame_instructions": ("string_list", True),
}

TYPE_U32 = 1
TYPE_U64 = 2
TYPE_I64 = 3
TYPE_BOOL = 4
TYPE_STRING = 5
TYPE_STRING_LIST = 6
TYPE_BYTES = 7

OPERAND_U32 = 1
OPERAND_U64 = 2
OPERAND_I64 = 3
OPERAND_BOOL = 4
OPERAND_STRING = 5
OPERAND_F32 = 6
OPERAND_RESOURCE_REF = 7
OPERAND_SHADER_REF = 8
OPERAND_ROOTSIG_REF = 9

OPERAND_TYPE_NAMES = {
    OPERAND_U32: "u32",
    OPERAND_U64: "u64",
    OPERAND_I64: "i64",
    OPERAND_BOOL: "bool",
    OPERAND_STRING: "string",
    OPERAND_F32: "f32",
    OPERAND_RESOURCE_REF: "resource_ref",
    OPERAND_SHADER_REF: "shader_ref",
    OPERAND_ROOTSIG_REF: "root_signature_ref",
}

# opcode -> (phase, tuple of required operand-type names)
INSTRUCTION_CONTRACTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "init.create_resource": ("initialization", ("resource_ref",)),
    "init.create_root_signature": ("initialization", ("root_signature_ref",)),
    "init.create_pipeline": ("initialization", ("shader_ref", "root_signature_ref")),
    "init.upload_resource": ("initialization", ("resource_ref",)),
    "init.upload_history_state": ("initialization", ("resource_ref", "u32")),
    **{op: ("initialization", operands) for op, operands in nwp_retained.INIT_GRAPHICS.items()},
    "init.set_root_signature": ("initialization", ("root_signature_ref",)),
    "init.set_root_constants": ("initialization", ("u32", "resource_ref", "u32")),
    "init.set_descriptor_table": (
        "initialization",
        ("u32", "string", "resource_ref"),
    ),
    "init.dispatch": ("initialization", ("u32", "u32", "u32", "shader_ref")),
    "init.create_graphics_pipeline": (
        "initialization",
        ("shader_ref", "shader_ref", "root_signature_ref"),
    ),
    "init.create_graphics_pipeline_state": (
        "initialization",
        ("shader_ref", "shader_ref", "root_signature_ref", "resource_ref", "resource_ref", "u32"),
    ),
    "frame.set_root_signature": ("frame", ("root_signature_ref",)),
    "frame.set_root_constants": ("frame", ("u32", "resource_ref", "u32")),
    "frame.set_descriptor_table": ("frame", ("u32", "string", "resource_ref")),
    "frame.barrier": ("frame", ("u32", "resource_ref")),
    "frame.dispatch": ("frame", ("u32", "u32", "u32", "shader_ref")),
    "frame.simulation_step": (
        "frame",
        ("u32", "u32", "u32", "shader_ref", "u32"),
    ),
    "frame.draw": ("frame", ("u32", "u32")),
    "frame.copy_buffer": ("frame", ("resource_ref", "resource_ref", "u64")),
    "frame.set_timeline": ("frame", ("u32", "u64")),
    "frame.present": ("frame", ("resource_ref",)),
    "frame.select_cue": ("frame", ("u32", "u32", "u32")),
    "frame.global_clock": ("frame", ()),
    "frame.set_graphics_pipeline": ("frame", ("shader_ref",)),
    "frame.set_graphics_root_signature": ("frame", ("root_signature_ref",)),
    "frame.set_graphics_root_constants": (
        "frame",
        ("u32", "resource_ref", "u32"),
    ),
    "frame.set_graphics_descriptor_table": (
        "frame",
        ("u32", "string", "resource_ref"),
    ),
    "frame.set_render_targets": ("frame", ("resource_ref", "resource_ref")),
    "frame.execute_indirect": ("frame", ("resource_ref", "u32")),
    "frame.set_indexed_mesh": ("frame", ("resource_ref", "resource_ref")),
    "frame.set_viewport_scissor": ("frame", ("u32", "u32", "u32", "u32")),
}


def valid_raster_pipeline_state(state: int, *, grouped=False) -> bool:
    """Validate the LDR state after its owning surface convention is known."""
    return (type(state) is int and 0 <= state <= 0x3f
            and state & 3 <= (2 if grouped else 1) and (state >> 4) & 3 != 3
            and (not state & 8 or bool(state & 4)))


class PackageValidationError(ValueError):
    """Raised when a package or package description violates `.nwp` v1."""

    def __init__(
        self,
        diagnostics: Sequence[dict[str, Any]] | dict[str, Any] | str,
    ):
        if isinstance(diagnostics, str):
            diagnostics = [package_diagnostic("package_validation", diagnostics)]
        elif isinstance(diagnostics, dict):
            diagnostics = [diagnostics]
        self.diagnostics = list(diagnostics)
        message = "; ".join(str(item.get("message", item)) for item in self.diagnostics)
        super().__init__(message or "invalid .nwp package")


def package_diagnostic(
    code: str,
    message: str,
    *,
    section: str = "",
    offset: int | None = None,
    node_id: str = "",
    expression_id: str = "",
) -> dict[str, Any]:
    """Return a diagnostic in the stable package-validation category."""
    diagnostic: dict[str, Any] = {
        "category": "package_validation",
        "severity": "error",
        "code": code,
        "message": message,
    }
    if section:
        diagnostic["section"] = section
    if offset is not None:
        diagnostic["offset"] = int(offset)
    if node_id:
        diagnostic["node_id"] = node_id
        diagnostic["source"] = {"node_id": node_id, "expression_id": expression_id}
    elif expression_id:
        diagnostic["expression_id"] = expression_id
    return diagnostic


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _string_digest(value: Any) -> str:
    return "sha256:v1:" + sha256_hex(canonical_json_bytes(value))


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CapabilityRecord:
    profile_id: str = COMMON_PROFILE_ID
    requirements_digest: str = COMMON_REQUIREMENTS_DIGEST
    optional_profile_id: str = ""
    optional_requirements_digest: str = ""
    optional_profile_separate_artifact: bool = True
    feature_level: int = FEATURE_LEVEL_12_0
    shader_model: int = SHADER_MODEL_6_0
    shader_model_text: str = SHADER_MODEL_TEXT_6_0
    resource_binding_tier: int = RESOURCE_BINDING_TIER_2
    resource_heap_tier: int = RESOURCE_HEAP_TIER_2
    direct_queue_count: int = 1
    max_cbv_srv_uav_descriptors_per_frame: int = MAX_CBV_SRV_UAV_DESCRIPTORS_PER_FRAME
    max_sampler_descriptors_per_frame: int = MAX_SAMPLER_DESCRIPTORS_PER_FRAME
    max_root_signature_dword_cost: int = MAX_ROOT_SIGNATURE_DWORD_COST
    min_windows_build: int = MIN_WINDOWS_BUILD
    required_dxgi_formats: tuple[str, ...] = REQUIRED_DXGI_FORMATS
    limit_max_texture_2d_dimension: int = MAX_TEXTURE_2D_DIMENSION
    limit_max_compute_threads_per_group: int = MAX_COMPUTE_THREADS_PER_GROUP
    limit_max_buffer_bytes: int = MAX_BUFFER_BYTES
    limit_swap_chain_buffer_count: int = SWAP_CHAIN_BUFFER_COUNT
    emitted_shader_targets: tuple[str, ...] = ("cs_6_0",)
    runtime_dxc_dependency: bool = False
    runtime_slang_dependency: bool = False
    agility_sdk_required: bool = False
    toolchain_dxc_version: str = "1.8.2407"
    toolchain_identity: str = "dxc:1.8.2407"
    compiler_fingerprint: str = ""
    profile_fingerprint: str = ""
    required_init_instructions: tuple[str, ...] = (
        "init.create_pipeline",
        "init.create_resource",
        "init.create_root_signature",
    )
    required_frame_instructions: tuple[str, ...] = (
        "frame.dispatch",
        "frame.set_descriptor_table",
        "frame.set_root_signature",
    )

    def canonical_capability_dict(self) -> dict[str, Any]:
        data = self.to_dict()
        data.pop("profile_fingerprint", None)
        return data

    def computed_profile_fingerprint(self) -> str:
        return "sha256:v1:" + sha256_hex(canonical_json_bytes(self.canonical_capability_dict()))

    def to_dict(self) -> dict[str, Any]:
        result = {
            "profile_id": self.profile_id,
            "requirements_digest": self.requirements_digest,
            "optional_profile_id": self.optional_profile_id,
            "optional_requirements_digest": self.optional_requirements_digest,
            "optional_profile_separate_artifact": self.optional_profile_separate_artifact,
            "feature_level": self.feature_level,
            "shader_model": self.shader_model,
            "shader_model_text": self.shader_model_text,
            "resource_binding_tier": self.resource_binding_tier,
            "resource_heap_tier": self.resource_heap_tier,
            "direct_queue_count": self.direct_queue_count,
            "max_cbv_srv_uav_descriptors_per_frame": self.max_cbv_srv_uav_descriptors_per_frame,
            "max_sampler_descriptors_per_frame": self.max_sampler_descriptors_per_frame,
            "max_root_signature_dword_cost": self.max_root_signature_dword_cost,
            "min_windows_build": self.min_windows_build,
            "required_dxgi_formats": list(self.required_dxgi_formats),
            "limit_max_texture_2d_dimension": self.limit_max_texture_2d_dimension,
            "limit_max_compute_threads_per_group": self.limit_max_compute_threads_per_group,
            "limit_max_buffer_bytes": self.limit_max_buffer_bytes,
            "limit_swap_chain_buffer_count": self.limit_swap_chain_buffer_count,
            "emitted_shader_targets": list(self.emitted_shader_targets),
            "runtime_dxc_dependency": self.runtime_dxc_dependency,
            "runtime_slang_dependency": self.runtime_slang_dependency,
            "agility_sdk_required": self.agility_sdk_required,
            "toolchain_dxc_version": self.toolchain_dxc_version,
            "toolchain_identity": self.toolchain_identity,
            "compiler_fingerprint": self.compiler_fingerprint,
            "profile_fingerprint": self.profile_fingerprint,
            "required_init_instructions": list(self.required_init_instructions),
            "required_frame_instructions": list(self.required_frame_instructions),
        }
        return result


@dataclass(frozen=True)
class ResourceDescriptor:
    resource_id: int
    name: str
    kind: str
    format: str
    usage: str
    pass_family: str
    binding_slot: int = 0
    binding_space: int = 0
    width: int = 0
    height: int = 0
    depth: int = 0
    array_size: int = 1
    mip_levels: int = 1
    size_bytes: int = 0
    flags: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "resource_id": self.resource_id,
            "name": self.name,
            "kind": self.kind,
            "format": self.format,
            "usage": self.usage,
            "pass_family": self.pass_family,
            "binding_slot": self.binding_slot,
            "binding_space": self.binding_space,
            "width": self.width,
            "height": self.height,
            "depth": self.depth,
            "array_size": self.array_size,
            "mip_levels": self.mip_levels,
            "size_bytes": self.size_bytes,
            "flags": self.flags,
        }


@dataclass(frozen=True)
class InstructionOperand:
    type: str
    value: Any

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "value": self.value}


@dataclass(frozen=True)
class Instruction:
    opcode: str
    operands: tuple[InstructionOperand, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "opcode": self.opcode,
            "operands": [operand.to_dict() for operand in self.operands],
        }


@dataclass(frozen=True)
class ParameterRecord:
    parameter_id: int
    name: str
    type: str
    phase: str
    component_count: int
    value: bytes
    timeline_start_frame: int = 0
    timeline_end_frame: int = 0
    timeline_step: int = 0
    timeline_interpolation: str = "none"

    def to_dict(self) -> dict[str, Any]:
        result = {
            "parameter_id": self.parameter_id,
            "name": self.name,
            "type": self.type,
            "phase": self.phase,
            "component_count": self.component_count,
            "value_sha256": sha256_hex(self.value),
            "value_bytes": len(self.value),
            "timeline_start_frame": self.timeline_start_frame,
            "timeline_end_frame": self.timeline_end_frame,
            "timeline_step": self.timeline_step,
            "timeline_interpolation": self.timeline_interpolation,
        }
        return result


@dataclass(frozen=True)
class RootBinding:
    name: str
    usage: str
    slot: int
    space: int
    root_parameter: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "usage": self.usage,
            "slot": self.slot,
            "space": self.space,
            "root_parameter": self.root_parameter,
        }


@dataclass(frozen=True)
class RootSignatureRecord:
    root_signature_id: int
    family: str
    convention: str
    dword_cost: int
    blob: bytes
    bindings: tuple[RootBinding, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "root_signature_id": self.root_signature_id,
            "family": self.family,
            "convention": self.convention,
            "dword_cost": self.dword_cost,
            "blob_size": len(self.blob),
            "blob_sha256": sha256_hex(self.blob),
            "bindings": [binding.to_dict() for binding in self.bindings],
        }


@dataclass(frozen=True)
class ShaderRecord:
    shader_id: int
    entry_point: str
    target: str
    blob: bytes
    root_signature_id: int
    family: str
    thread_group_x: int = 64
    thread_group_y: int = 1
    thread_group_z: int = 1
    flags: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "shader_id": self.shader_id,
            "entry_point": self.entry_point,
            "target": self.target,
            "blob_size": len(self.blob),
            "blob_sha256": sha256_hex(self.blob),
            "root_signature_id": self.root_signature_id,
            "family": self.family,
            "thread_group": [self.thread_group_x, self.thread_group_y, self.thread_group_z],
            "flags": self.flags,
        }


@dataclass(frozen=True)
class HistoryRecord:
    """NW-09 History declaration carried by the optional ``HIST`` section.

    This is an additive v1.1 extension.  A package without History records is
    byte-for-byte the v1.0 container and links no History execution support.
    """

    state_id: int
    node_id: str
    operator_id: str
    state_type: str
    initial_value: str
    reset_policy: str
    step_rate_hz: int
    state_layout_hash: str
    values_per_element: int
    element_count: int
    current_resource_id: int
    previous_resource_id: int
    frames_in_flight: int = 2
    initial_state: bytes = b""
    flags: int = 0

    @property
    def state_bytes(self) -> int:
        return self.values_per_element * self.element_count * 4

    def to_dict(self) -> dict[str, Any]:
        return {
            "state_id": self.state_id,
            "node_id": self.node_id,
            "operator_id": self.operator_id,
            "state_type": self.state_type,
            "initial_value": self.initial_value,
            "reset_policy": self.reset_policy,
            "step_rate_hz": self.step_rate_hz,
            "timeline_ticks_per_step": (
                48_000 // self.step_rate_hz if self.step_rate_hz else 0
            ),
            "state_layout_hash": self.state_layout_hash,
            "values_per_element": self.values_per_element,
            "element_count": self.element_count,
            "state_bytes": self.state_bytes,
            "state_format": "DXGI_FORMAT_R32_UINT",
            "state_component_type": "float32",
            "state_component_bytes": 4,
            "initial_state_bytes": len(self.initial_state),
            "initial_state_sha256": sha256_hex(self.initial_state),
            "current_resource_id": self.current_resource_id,
            "previous_resource_id": self.previous_resource_id,
            "frames_in_flight": self.frames_in_flight,
            "flags": self.flags,
        }


@dataclass(frozen=True)
class ReleaseCheckpointRecord:
    """Optional packaged release checkpoint with an explicit byte cost."""

    checkpoint_id: int
    label: str
    tick: int
    simulation_tick: int
    semantic_digest: str
    state_layout_hash: str
    capability_profile_id: str
    capability_requirements_digest: str
    payload: bytes
    state_count: int
    flags: int = 0

    def to_dict(self) -> dict[str, Any]:
        # Report the cost of the *actual serialized record* rather than a
        # hand-estimated payload+label heuristic.  The CKPT record carries the
        # label and payload length prefixes plus four semantic/capability
        # digests and their length prefixes; omitting them understated export
        # accounting.  The per-record cost also names the CKPT section header
        # and directory-entry overhead explicitly so callers can reconcile it
        # with ``release_checkpoint_section_byte_cost``.
        encoded_record_bytes = (
            len(_encode_checkpoints([self])) - _CHECKPOINT_SECTION_HEADER_BYTES
        )
        section_overhead_bytes = (
            _CHECKPOINT_SECTION_HEADER_BYTES + SECTION_ENTRY_SIZE
        )
        return {
            "checkpoint_id": self.checkpoint_id,
            "label": self.label,
            "tick": self.tick,
            "simulation_tick": self.simulation_tick,
            "semantic_digest": self.semantic_digest,
            "state_layout_hash": self.state_layout_hash,
            "capability_profile_id": self.capability_profile_id,
            "capability_requirements_digest": self.capability_requirements_digest,
            "payload_sha256": sha256_hex(self.payload),
            "payload_bytes": len(self.payload),
            "state_count": self.state_count,
            "encoded_record_bytes": encoded_record_bytes,
            "checkpoint_section_overhead_bytes": section_overhead_bytes,
            "byte_cost": encoded_record_bytes + section_overhead_bytes,
            "flags": self.flags,
            "portable_gpu_state_claim": False,
        }


@dataclass
class NwpPackage:
    capability: CapabilityRecord = field(default_factory=CapabilityRecord)
    resources: list[ResourceDescriptor] = field(default_factory=list)
    initialization: list[Instruction] = field(default_factory=list)
    frame: list[Instruction] = field(default_factory=list)
    parameters: list[ParameterRecord] = field(default_factory=list)
    shaders: list[ShaderRecord] = field(default_factory=list)
    root_signatures: list[RootSignatureRecord] = field(default_factory=list)
    history: tuple[HistoryRecord, ...] = ()
    release_checkpoints: tuple[ReleaseCheckpointRecord, ...] = ()
    dev_metadata: bytes | None = None
    flags: int = 1  # bit 0: release package
    audio_song: bytes | None = None

    @property
    def version_minor(self) -> int:
        if self.flags & LINKED_FILM_EXTENSION_FLAG:
            return VERSION_MINOR_LINKED_FILM
        if self.audio_song is not None:
            return VERSION_MINOR_AUDIO
        return (
            VERSION_MINOR_STATEFUL
            if self.history or self.release_checkpoints
            else VERSION_MINOR
        )

    @property
    def stateful(self) -> bool:
        return bool(self.history or self.release_checkpoints)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "format": FORMAT_NAME,
            "version": {"major": VERSION_MAJOR, "minor": self.version_minor},
            "capability": self.capability.to_dict(),
            "resources": [item.to_dict() for item in self.resources],
            "initialization": [item.to_dict() for item in self.initialization],
            "frame": [item.to_dict() for item in self.frame],
            "parameters": [item.to_dict() for item in self.parameters],
            "shaders": [item.to_dict() for item in self.shaders],
            "root_signatures": [item.to_dict() for item in self.root_signatures],
            "flags": self.flags,
            "contains_authoring_metadata": bool(self.dev_metadata),
        }
        # A History-free package has exactly the pre-NW-09 inspection surface.
        # The stateful extension is additive and appears only when its sections
        # are actually present.
        if self.audio_song is not None:
            import audio_song
            song = audio_song.decode_song(self.audio_song)
            payload["audio_extension"] = {
                "format": "NWAS", "version": int(song["version"]),
                "clock": "wasapi_endpoint",
                "duration_ticks": song["duration_ticks"],
                "song_bytes": len(self.audio_song),
                "song_sha256": hashlib.sha256(self.audio_song).hexdigest(),
            }
        if self.stateful:
            payload["stateful_extension"] = {
                "present": self.stateful,
                "section_version": VERSION_MINOR_STATEFUL,
                "history": [item.to_dict() for item in self.history],
                "checkpoints": [
                    item.to_dict() for item in self.release_checkpoints
                ],
                "checkpoint_byte_cost": release_checkpoint_section_byte_cost(
                    self.release_checkpoints
                ),
                "portable_gpu_state_replay": False,
            }
        return payload


@dataclass(frozen=True)
class Inspection:
    valid: bool
    diagnostics: tuple[dict[str, Any], ...]
    package: NwpPackage | None
    size_bytes: int
    checksum_sha256: str
    package_sha256: str = ""

    def to_dict(self) -> dict[str, Any]:
        version_minor = (
            self.package.version_minor
            if self.package is not None
            else VERSION_MINOR
        )
        result: dict[str, Any] = {
            "valid": self.valid,
            "format": FORMAT_NAME,
            "version": {"major": VERSION_MAJOR, "minor": version_minor},
            "size_bytes": self.size_bytes,
            "checksum": {
                "algorithm": "sha256",
                "digest": self.checksum_sha256,
                "purpose": "corruption_detection_not_authenticity",
            },
            "package_sha256": self.package_sha256,
            "diagnostics": list(self.diagnostics),
        }
        if self.package is not None:
            payload = self.package.to_dict()
            capability = payload["capability"]
            capability["feature_level_text"] = "12_0"
            capability["feature_level_hex"] = "0xC000"
            capability["shader_model_text"] = "6_0"
            capability["shader_model_hex"] = "0x0060"
            capability["binding_tier"] = capability["resource_binding_tier"]
            capability["heap_tier"] = capability["resource_heap_tier"]
            capability["dxgi_formats"] = list(capability["required_dxgi_formats"])
            capability["limits"] = {
                "max_cbv_srv_uav_descriptors_per_frame": capability[
                    "max_cbv_srv_uav_descriptors_per_frame"
                ],
                "max_sampler_descriptors_per_frame": capability[
                    "max_sampler_descriptors_per_frame"
                ],
                "max_root_signature_dword_cost": capability[
                    "max_root_signature_dword_cost"
                ],
                "max_texture_2d_dimension": capability[
                    "limit_max_texture_2d_dimension"
                ],
                "max_compute_threads_per_group": capability[
                    "limit_max_compute_threads_per_group"
                ],
                "max_buffer_bytes": capability["limit_max_buffer_bytes"],
                "swap_chain_buffer_count": capability[
                    "limit_swap_chain_buffer_count"
                ],
                "min_windows_build": capability["min_windows_build"],
            }
            capability["runtime_requirements"] = {
                "direct_queue_count": capability["direct_queue_count"],
                "runtime_dxc_dependency": capability["runtime_dxc_dependency"],
                "runtime_slang_dependency": capability[
                    "runtime_slang_dependency"
                ],
                "agility_sdk_required": capability["agility_sdk_required"],
                "toolchain_dxc_version": capability["toolchain_dxc_version"],
                "toolchain_identity": capability["toolchain_identity"],
            }
            capability["optional_profile"] = {
                "profile_id": capability["optional_profile_id"],
                "requirements_digest": capability[
                    "optional_requirements_digest"
                ],
                "separate_artifact": capability[
                    "optional_profile_separate_artifact"
                ],
            }
            shader_values = payload["shaders"]
            root_values = payload["root_signatures"]
            shader_blob_hashes = {item["blob_sha256"] for item in shader_values}
            root_blob_hashes = {item["blob_sha256"] for item in root_values}
            payload["deduplication"] = {
                "shader_specialization_count": len(shader_values),
                "unique_shader_blob_count": len(shader_blob_hashes),
                "duplicate_shader_blob_reuse_bytes": _duplicate_reuse_bytes(shader_values),
                "root_signature_record_count": len(root_values),
                "unique_root_signature_blob_count": len(root_blob_hashes),
            }
            payload["release"] = {
                "contains_authoring_metadata": bool(self.package.dev_metadata),
                "contains_source_paths": False,
                "contains_source_text": False,
                "contains_reflection_tables": False,
            }
            result.update(payload)
        return result


def _duplicate_reuse_bytes(records: list[dict[str, Any]]) -> int:
    seen: set[str] = set()
    reused = 0
    for record in records:
        digest = record["blob_sha256"]
        if digest in seen:
            reused += int(record["blob_size"])
        else:
            seen.add(digest)
    return reused


def _check_decoded_blob_budget(
    groups: Sequence[tuple[Sequence[Any], str]],
    diagnostics: list[dict[str, Any]],
) -> None:
    """Match the native reader's combined deduplicated-table/reference budget."""
    total = 0
    for records, section in groups:
        unique_sizes: dict[str, int] = {}
        for record in records:
            blob = getattr(record, "blob", b"")
            digest = sha256_hex(blob)
            if digest not in unique_sizes:
                unique_sizes[digest] = len(blob)
                total += len(blob)
            total += len(blob)
            if total > MAX_DECODED_BYTES:
                diagnostics.append(
                    package_diagnostic(
                        "package_decode_limit",
                        "aggregate decoded payload exceeds the v1 memory budget",
                        section=section,
                    )
                )
                return


# ---------------------------------------------------------------------------
# Little-endian binary helpers (shared with the C++ reader/writer contract)
# ---------------------------------------------------------------------------


class _Writer:
    def __init__(self) -> None:
        self.buffer = bytearray()

    def u8(self, value: int) -> None:
        self.buffer += struct.pack("<B", value)

    def u16(self, value: int) -> None:
        self.buffer += struct.pack("<H", value)

    def u32(self, value: int) -> None:
        self.buffer += struct.pack("<I", value)

    def u64(self, value: int) -> None:
        self.buffer += struct.pack("<Q", value)

    def i64(self, value: int) -> None:
        self.buffer += struct.pack("<q", value)

    def boolean(self, value: bool) -> None:
        self.u8(1 if value else 0)

    def string(self, value: str) -> None:
        data = value.encode("utf-8")
        if len(data) > MAX_STRING_BYTES:
            raise PackageValidationError(
                package_diagnostic(
                    "package_decode_limit",
                    f"string field exceeds {MAX_STRING_BYTES} bytes",
                )
            )
        self.u16(len(data))
        self.buffer += data

    def bytes(self, data: bytes) -> None:
        if len(data) > MAX_BLOB_BYTES:
            raise PackageValidationError(
                package_diagnostic(
                    "package_decode_limit",
                    f"blob field exceeds {MAX_BLOB_BYTES} bytes",
                )
            )
        self.u32(len(data))
        self.buffer += data

    def string_list(self, values: Iterable[str]) -> None:
        items = list(values)
        if len(items) > MAX_RECORD_COUNT:
            raise PackageValidationError(
                package_diagnostic(
                    "package_decode_limit", "string list exceeds record limit"
                )
            )
        self.u16(len(items))
        for item in items:
            self.string(item)

    def value_for_field(self, field_type: str, value: Any) -> None:
        if field_type == "u32":
            self.u32(int(value))
        elif field_type == "u64":
            self.u64(int(value))
        elif field_type == "i64":
            self.i64(int(value))
        elif field_type == "bool":
            self.boolean(bool(value))
        elif field_type == "string":
            self.string(str(value))
        elif field_type == "string_list":
            self.string_list(value)
        elif field_type == "bytes":
            self.bytes(bytes(value))
        else:  # pragma: no cover - programmer error
            raise PackageValidationError(f"unsupported field type {field_type}")


class _Reader:
    def __init__(
        self,
        data: bytes,
        diagnostics: list[dict[str, Any]],
        section: str,
        base_offset: int = 0,
    ) -> None:
        self.data = memoryview(data)
        self.position = 0
        self.diagnostics = diagnostics
        self.section = section
        self.base_offset = base_offset

    @property
    def remaining(self) -> int:
        return len(self.data) - self.position

    def _take(self, size: int) -> memoryview | None:
        if size < 0 or size > self.remaining:
            self.diagnostics.append(
                package_diagnostic(
                    "package_truncated",
                    f"section {self.section} needs {size} bytes but only {self.remaining} remain",
                    section=self.section,
                    offset=self.base_offset + self.position,
                )
            )
            return None
        start = self.position
        self.position += size
        return self.data[start : start + size]

    def u8(self) -> int | None:
        raw = self._take(1)
        return None if raw is None else int(raw[0])

    def u16(self) -> int | None:
        raw = self._take(2)
        return None if raw is None else int(struct.unpack("<H", raw)[0])

    def u32(self) -> int | None:
        raw = self._take(4)
        return None if raw is None else int(struct.unpack("<I", raw)[0])

    def u64(self) -> int | None:
        raw = self._take(8)
        return None if raw is None else int(struct.unpack("<Q", raw)[0])

    def i64(self) -> int | None:
        raw = self._take(8)
        return None if raw is None else int(struct.unpack("<q", raw)[0])

    def boolean(self) -> bool | None:
        value = self.u8()
        if value is None:
            return None
        if value not in (0, 1):
            self.diagnostics.append(
                package_diagnostic(
                    "package_malformed_value",
                    f"non-boolean byte {value} in section {self.section}",
                    section=self.section,
                )
            )
            return None
        return bool(value)

    def string(self) -> str | None:
        length = self.u16()
        if length is None:
            return None
        if length > MAX_STRING_BYTES:
            self.diagnostics.append(
                package_diagnostic(
                    "package_decode_limit",
                    f"section {self.section} string length {length} exceeds {MAX_STRING_BYTES}",
                    section=self.section,
                )
            )
            return None
        raw = self._take(length)
        if raw is None:
            return None
        try:
            return bytes(raw).decode("utf-8")
        except UnicodeDecodeError:
            self.diagnostics.append(
                package_diagnostic(
                    "package_malformed_value",
                    f"section {self.section} string is not valid UTF-8",
                    section=self.section,
                )
            )
            return None

    def bytes(self, limit: int = MAX_BLOB_BYTES) -> bytes | None:
        length = self.u32()
        if length is None:
            return None
        if length > limit:
            self.diagnostics.append(
                package_diagnostic(
                    "package_decode_limit",
                    f"section {self.section} byte length {length} exceeds {limit}",
                    section=self.section,
                )
            )
            return None
        raw = self._take(length)
        return None if raw is None else bytes(raw)

    def string_list(self) -> tuple[str, ...] | None:
        count = self.u16()
        if count is None:
            return None
        if count > MAX_RECORD_COUNT:
            self.diagnostics.append(
                package_diagnostic(
                    "package_decode_limit",
                    f"section {self.section} string count {count} exceeds {MAX_RECORD_COUNT}",
                    section=self.section,
                )
            )
            return None
        result = []
        for _ in range(count):
            item = self.string()
            if item is None:
                return None
            result.append(item)
        return tuple(result)

    def value_for_field(self, field_type: str) -> Any:
        if field_type == "u32":
            return self.u32()
        if field_type == "u64":
            return self.u64()
        if field_type == "i64":
            return self.i64()
        if field_type == "bool":
            return self.boolean()
        if field_type == "string":
            return self.string()
        if field_type == "string_list":
            return self.string_list()
        if field_type == "bytes":
            return self.bytes()
        return None

    def at_end(self) -> bool:
        return self.remaining == 0


# ---------------------------------------------------------------------------
# Section encoders
# ---------------------------------------------------------------------------


def _field_type_code(field_type: str) -> int:
    return {
        "u32": TYPE_U32,
        "u64": TYPE_U64,
        "i64": TYPE_I64,
        "bool": TYPE_BOOL,
        "string": TYPE_STRING,
        "string_list": TYPE_STRING_LIST,
        "bytes": TYPE_BYTES,
    }[field_type]


_FIELD_CODE_TYPE = {
    TYPE_U32: "u32",
    TYPE_U64: "u64",
    TYPE_I64: "i64",
    TYPE_BOOL: "bool",
    TYPE_STRING: "string",
    TYPE_STRING_LIST: "string_list",
    TYPE_BYTES: "bytes",
}


def _encode_capability(capability: CapabilityRecord) -> bytes:
    writer = _Writer()
    writer.u16(1)
    writer.u16(0)  # flags, must be zero in v1
    fields = capability.to_dict()
    ordered_names = sorted(fields)
    writer.u32(len(ordered_names))
    for name in ordered_names:
        field_type, _ = CAPABILITY_FIELDS[name]
        writer.string(name)
        writer.u8(_field_type_code(field_type))
        writer.value_for_field(field_type, fields[name])
    return bytes(writer.buffer)


def _decode_capability(
    payload: bytes, diagnostics: list[dict[str, Any]]
) -> CapabilityRecord | None:
    reader = _Reader(payload, diagnostics, SECTION_CAPABILITY)
    version = reader.u16()
    if version is None:
        return None
    if version != 1:
        diagnostics.append(
            package_diagnostic(
                "package_unknown_section_version",
                f"CAP section version {version} is not supported",
                section=SECTION_CAPABILITY,
            )
        )
        return None
    flags = reader.u16()
    if flags is None:
        return None
    if flags != 0:
        diagnostics.append(
            package_diagnostic(
                "package_capability_flags",
                f"CAP section flags 0x{flags:04x} must be zero in v1",
                section=SECTION_CAPABILITY,
            )
        )
        return None
    count = reader.u32()
    if count is None:
        return None
    if count > MAX_FIELD_COUNT:
        diagnostics.append(
            package_diagnostic(
                "package_decode_limit",
                f"CAP field count {count} exceeds {MAX_FIELD_COUNT}",
                section=SECTION_CAPABILITY,
            )
        )
        return None
    values: dict[str, Any] = {}
    for _ in range(count):
        name = reader.string()
        if name is None:
            return None
        code = reader.u8()
        if code is None:
            return None
        expected = CAPABILITY_FIELDS.get(name)
        if expected is None:
            diagnostics.append(
                package_diagnostic(
                    "package_capability_unknown_field",
                    f"unknown CAP field '{name}'",
                    section=SECTION_CAPABILITY,
                )
            )
            return None
        expected_type, _required = expected
        actual_type = _FIELD_CODE_TYPE.get(code)
        if actual_type != expected_type:
            diagnostics.append(
                package_diagnostic(
                    "package_capability_field_type",
                    f"CAP field '{name}' has type {actual_type!r}, expected {expected_type!r}",
                    section=SECTION_CAPABILITY,
                )
            )
            return None
        value = reader.value_for_field(expected_type)
        if value is None:
            return None
        if name in values:
            diagnostics.append(
                package_diagnostic(
                    "package_capability_duplicate_field",
                    f"duplicate CAP field '{name}'",
                    section=SECTION_CAPABILITY,
                )
            )
            return None
        values[name] = value
    if not reader.at_end():
        diagnostics.append(
            package_diagnostic(
                "package_trailing_data",
                f"CAP section has {reader.remaining} unexplained trailing bytes",
                section=SECTION_CAPABILITY,
            )
        )
        return None
    missing = [
        name
        for name, (_field_type, required) in CAPABILITY_FIELDS.items()
        if required and name not in values
    ]
    if missing:
        diagnostics.append(
            package_diagnostic(
                "package_capability_missing_field",
                "CAP section is missing required fields: " + ", ".join(sorted(missing)),
                section=SECTION_CAPABILITY,
            )
        )
        return None
    try:
        return CapabilityRecord(
            **{
                **values,
                "required_dxgi_formats": tuple(values["required_dxgi_formats"]),
                "emitted_shader_targets": tuple(values["emitted_shader_targets"]),
                "required_init_instructions": tuple(values["required_init_instructions"]),
                "required_frame_instructions": tuple(values["required_frame_instructions"]),
            }
        )
    except TypeError as exc:  # pragma: no cover - defensive
        diagnostics.append(
            package_diagnostic(
                "package_capability_malformed", f"CAP section cannot be decoded: {exc}"
            )
        )
        return None


def _encode_resources(resources: Sequence[ResourceDescriptor]) -> bytes:
    writer = _Writer()
    writer.u16(1)
    writer.u32(len(resources))
    for resource in resources:
        writer.u32(resource.resource_id)
        writer.string(resource.name)
        writer.string(resource.kind)
        writer.string(resource.format)
        writer.string(resource.usage)
        writer.string(resource.pass_family)
        writer.u32(resource.binding_slot)
        writer.u32(resource.binding_space)
        writer.u32(resource.width)
        writer.u32(resource.height)
        writer.u32(resource.depth)
        writer.u32(resource.array_size)
        writer.u32(resource.mip_levels)
        writer.u64(resource.size_bytes)
        writer.u32(resource.flags)
    return bytes(writer.buffer)


def _decode_resources(
    payload: bytes, diagnostics: list[dict[str, Any]]
) -> list[ResourceDescriptor] | None:
    reader = _Reader(payload, diagnostics, SECTION_RESOURCES)
    version = reader.u16()
    if version is None:
        return None
    if version != 1:
        diagnostics.append(
            package_diagnostic(
                "package_unknown_section_version",
                f"RES section version {version} is not supported",
                section=SECTION_RESOURCES,
            )
        )
        return None
    count = reader.u32()
    if count is None:
        return None
    if count > MAX_RECORD_COUNT:
        diagnostics.append(
            package_diagnostic(
                "package_decode_limit",
                f"RES record count {count} exceeds {MAX_RECORD_COUNT}",
                section=SECTION_RESOURCES,
            )
        )
        return None
    result = []
    for _ in range(count):
        resource_id = reader.u32()
        name = reader.string()
        kind = reader.string()
        fmt = reader.string()
        usage = reader.string()
        family = reader.string()
        slot = reader.u32()
        space = reader.u32()
        width = reader.u32()
        height = reader.u32()
        depth = reader.u32()
        array_size = reader.u32()
        mip_levels = reader.u32()
        size_bytes = reader.u64()
        flags = reader.u32()
        if None in (
            resource_id,
            name,
            kind,
            fmt,
            usage,
            family,
            slot,
            space,
            width,
            height,
            depth,
            array_size,
            mip_levels,
            size_bytes,
            flags,
        ):
            return None
        result.append(
            ResourceDescriptor(
                resource_id=resource_id,
                name=name,
                kind=kind,
                format=fmt,
                usage=usage,
                pass_family=family,
                binding_slot=slot,
                binding_space=space,
                width=width,
                height=height,
                depth=depth,
                array_size=array_size,
                mip_levels=mip_levels,
                size_bytes=size_bytes,
                flags=flags,
            )
        )
    if not reader.at_end():
        diagnostics.append(
            package_diagnostic(
                "package_trailing_data",
                f"RES section has {reader.remaining} unexplained trailing bytes",
                section=SECTION_RESOURCES,
            )
        )
        return None
    return result


def _encode_instructions(instructions: Sequence[Instruction]) -> bytes:
    writer = _Writer()
    writer.u16(1)
    writer.u32(len(instructions))
    for instruction in instructions:
        writer.string(instruction.opcode)
        writer.u32(len(instruction.operands))
        for operand in instruction.operands:
            code = {
                "u32": OPERAND_U32,
                "u64": OPERAND_U64,
                "i64": OPERAND_I64,
                "bool": OPERAND_BOOL,
                "string": OPERAND_STRING,
                "f32": OPERAND_F32,
                "resource_ref": OPERAND_RESOURCE_REF,
                "shader_ref": OPERAND_SHADER_REF,
                "root_signature_ref": OPERAND_ROOTSIG_REF,
            }[operand.type]
            writer.u8(code)
            if operand.type in {"resource_ref", "shader_ref", "root_signature_ref"}:
                writer.u32(int(operand.value))
            elif operand.type == "u32":
                writer.u32(int(operand.value))
            elif operand.type == "u64":
                writer.u64(int(operand.value))
            elif operand.type == "i64":
                writer.i64(int(operand.value))
            elif operand.type == "bool":
                writer.boolean(bool(operand.value))
            elif operand.type == "string":
                writer.string(str(operand.value))
            elif operand.type == "f32":
                writer.u32(struct.unpack("<I", struct.pack("<f", float(operand.value)))[0])
    return bytes(writer.buffer)


def _decode_instructions(
    payload: bytes, diagnostics: list[dict[str, Any]], section: str
) -> list[Instruction] | None:
    reader = _Reader(payload, diagnostics, section)
    version = reader.u16()
    if version is None:
        return None
    if version != 1:
        diagnostics.append(
            package_diagnostic(
                "package_unknown_section_version",
                f"{section.strip()} section version {version} is not supported",
                section=section,
            )
        )
        return None
    count = reader.u32()
    if count is None:
        return None
    if count > MAX_RECORD_COUNT:
        diagnostics.append(
            package_diagnostic(
                "package_decode_limit",
                f"{section.strip()} record count {count} exceeds {MAX_RECORD_COUNT}",
                section=section,
            )
        )
        return None
    result = []
    for _ in range(count):
        opcode = reader.string()
        operand_count = reader.u32()
        if opcode is None or operand_count is None:
            return None
        if operand_count > MAX_INSTRUCTION_OPERANDS:
            diagnostics.append(
                package_diagnostic(
                    "package_decode_limit",
                    f"instruction '{opcode}' has {operand_count} operands (limit {MAX_INSTRUCTION_OPERANDS})",
                    section=section,
                )
            )
            return None
        operands = []
        for _operand_index in range(operand_count):
            code = reader.u8()
            if code is None:
                return None
            operand_type = OPERAND_TYPE_NAMES.get(code)
            if operand_type is None:
                diagnostics.append(
                    package_diagnostic(
                        "package_instruction_operand",
                        f"instruction '{opcode}' has unknown operand type {code}",
                        section=section,
                    )
                )
                return None
            if operand_type in {"resource_ref", "shader_ref", "root_signature_ref", "u32"}:
                value = reader.u32()
            elif operand_type == "u64":
                value = reader.u64()
            elif operand_type == "i64":
                value = reader.i64()
            elif operand_type == "bool":
                value = reader.boolean()
            elif operand_type == "string":
                value = reader.string()
            elif operand_type == "f32":
                raw = reader.u32()
                value = None if raw is None else struct.unpack("<f", struct.pack("<I", raw))[0]
            else:  # pragma: no cover - defensive
                value = None
            if value is None:
                return None
            operands.append(InstructionOperand(operand_type, value))
        result.append(Instruction(opcode, tuple(operands)))
    if not reader.at_end():
        diagnostics.append(
            package_diagnostic(
                "package_trailing_data",
                f"{section.strip()} section has {reader.remaining} unexplained trailing bytes",
                section=section,
            )
        )
        return None
    return result


def _encode_parameters(parameters: Sequence[ParameterRecord]) -> bytes:
    writer = _Writer()
    writer.u16(1)
    writer.u32(len(parameters))
    for parameter in parameters:
        writer.u32(parameter.parameter_id)
        writer.string(parameter.name)
        writer.string(parameter.type)
        writer.string(parameter.phase)
        writer.u32(parameter.component_count)
        writer.bytes(parameter.value)
        writer.u64(parameter.timeline_start_frame)
        writer.u64(parameter.timeline_end_frame)
        writer.u32(parameter.timeline_step)
        writer.string(parameter.timeline_interpolation)
    return bytes(writer.buffer)



def parameter_section_bytes(parameters: Sequence[ParameterRecord]) -> int:
    """Exact PARM v1 record cost, without making another bulk payload copy."""
    return 6 + sum(40 + len(p.value) + sum(len(value.encode("utf-8")) for value in
        (p.name, p.type, p.phase, p.timeline_interpolation)) for p in parameters)


def section_byte_limit(name: str, minor: int) -> int:
    """The 1.3 extension changes PARM only; caller limits remain separate."""
    return (MAX_LINKED_FILM_PARAMETER_BYTES
            if name == SECTION_PARAMETERS and minor == VERSION_MINOR_LINKED_FILM
            else MAX_SECTION_BYTES)


def linked_film_flags(parameters, *, mixed_glare=False) -> int:
    """Select the normalized film's format candidate, before DXC.

    This does not authorize a model: both package readers independently prove
    its complete stateless Common/audio cue ownership and exact schedule.
    """
    needs_extension = mixed_glare or parameter_section_bytes(parameters) > MAX_SECTION_BYTES
    return AUDIO_EXTENSION_FLAG | (LINKED_FILM_EXTENSION_FLAG if needs_extension else 0)


def check_geometry_recipe_parameter_budget(parameters, *, linked_film=False):
    """Reject an opted-in recipe over its selected PARM bound before DXC."""
    if not any(parameter.type in (*nwp_retained.ALL_RECIPE_TYPES, nwp_retained.PROTOTYPE_TYPE, *nwp_retained.SHELL_IMAGE_TYPES, nwp_retained.spatial.TYPE) for parameter in parameters):
        return
    size = parameter_section_bytes(parameters)
    bound = MAX_LINKED_FILM_PARAMETER_BYTES if linked_film else MAX_SECTION_BYTES
    if size > bound:
        raise ValueError(f"retained geometry recipes require {size} PARM bytes, above the NWP section bound {bound}")


def check_cage_parameter_budget(parameters, *, linked_film=False):
    """Apply the opted-in geometry budget before compiling the shader program."""
    raw_bytes = sum(len(p.value) for p in parameters if p.type in nwp_raster_cage.TYPES)
    bound = MAX_LINKED_FILM_PARAMETER_BYTES if linked_film else MAX_SECTION_BYTES
    if raw_bytes and (raw_bytes > nwp_raster_cage.MAX_PAYLOAD_BYTES or len(parameters) > MAX_RECORD_COUNT
                      or parameter_section_bytes(parameters) > bound):
        raise ValueError("indexed cage payloads exceed the ordinary package parameter budget")


def check_stencil_parameter_budget(parameters, *, linked_film=False):
    if any(p.type in (nwp_raster_grouped.STENCIL_TYPE, nwp_raster_mesh_topology.TYPE) for p in parameters):
        bound = MAX_LINKED_FILM_PARAMETER_BYTES if linked_film else MAX_SECTION_BYTES
        if len(parameters) > MAX_RECORD_COUNT or parameter_section_bytes(parameters) > bound:
            raise ValueError("immutable raster tables exceed the ordinary package parameter budget")


def _decode_parameters(
    payload: bytes, diagnostics: list[dict[str, Any]]
) -> list[ParameterRecord] | None:
    reader = _Reader(payload, diagnostics, SECTION_PARAMETERS)
    version = reader.u16()
    if version is None:
        return None
    if version != 1:
        diagnostics.append(
            package_diagnostic(
                "package_unknown_section_version",
                f"PARM section version {version} is not supported",
                section=SECTION_PARAMETERS,
            )
        )
        return None
    count = reader.u32()
    if count is None:
        return None
    if count > MAX_RECORD_COUNT:
        diagnostics.append(
            package_diagnostic(
                "package_decode_limit",
                f"PARM record count {count} exceeds {MAX_RECORD_COUNT}",
                section=SECTION_PARAMETERS,
            )
        )
        return None
    result = []
    cage_bytes = 0
    for _ in range(count):
        parameter_id = reader.u32()
        name = reader.string()
        ptype = reader.string()
        phase = reader.string()
        component_count = reader.u32()
        limit = nwp_raster_cage.VALUE_LIMITS.get(ptype)
        if ptype == "raster_parts_v8":
            value = reader.bytes(6736)
        elif ptype in nwp_retained.V12_RECIPE_LIMITS:
            if ptype == nwp_retained.v12.layout.PROCEDURAL_TABLES_TYPE:
                # A curated legacy reader can still open ordinary/SKIN inputs.
                # On RGT1 only, refuse the missing optional decoder before copy.
                try:
                    nwp_retained.v12._table_module()
                except ValueError as exc:
                    diagnostics.append(package_diagnostic("package_retained_schedule", str(exc),
                                                          section=SECTION_PARAMETERS))
                    return None
            value=reader.bytes(nwp_retained.V12_RECIPE_LIMITS[ptype])
        elif ptype == nwp_retained.spatial.TYPE:
            value = reader.bytes(nwp_retained.spatial.MAX_BYTES)
        elif ptype in nwp_retained.SHELL_IMAGE_TYPES:
            value=reader.bytes(160*1024 if ptype=='retained_subdivided_shell_v1' else 64)
        elif ptype == nwp_raster_grouped.STENCIL_TYPE:
            value = reader.bytes(nwp_raster_grouped.STENCIL_MAX_BYTES)
        elif ptype == nwp_raster_mesh_topology.TYPE:
            value = reader.bytes(nwp_raster_mesh_topology.MAX_BYTES)
        elif limit is None:
            value = reader.bytes()
        else:
            value = reader.bytes(min(limit, nwp_raster_cage.MAX_PAYLOAD_BYTES - cage_bytes))
            if value is not None:
                cage_bytes += len(value)
        start = reader.u64()
        end = reader.u64()
        step = reader.u32()
        interpolation = reader.string()
        if None in (
            parameter_id,
            name,
            ptype,
            phase,
            component_count,
            value,
            start,
            end,
            step,
            interpolation,
        ):
            return None
        result.append(
            ParameterRecord(
                parameter_id=parameter_id,
                name=name,
                type=ptype,
                phase=phase,
                component_count=component_count,
                value=value,
                timeline_start_frame=start,
                timeline_end_frame=end,
                timeline_step=step,
                timeline_interpolation=interpolation,
            )
        )
    if not reader.at_end():
        diagnostics.append(
            package_diagnostic(
                "package_trailing_data",
                f"PARM section has {reader.remaining} unexplained trailing bytes",
                section=SECTION_PARAMETERS,
            )
        )
        return None
    return result


def _encode_root_signatures(
    root_signatures: Sequence[RootSignatureRecord],
) -> bytes:
    writer = _Writer()
    unique_blobs: dict[str, int] = {}
    blob_order: list[bytes] = []
    indices: list[int] = []
    for record in root_signatures:
        digest = sha256_hex(record.blob)
        if digest not in unique_blobs:
            unique_blobs[digest] = len(blob_order)
            blob_order.append(record.blob)
        indices.append(unique_blobs[digest])

    writer.u16(1)
    writer.u32(len(blob_order))
    for blob in blob_order:
        writer.bytes(blob)
    writer.u32(len(root_signatures))
    for record, blob_index in zip(root_signatures, indices):
        writer.u32(record.root_signature_id)
        writer.string(record.family)
        writer.string(record.convention)
        writer.u32(record.dword_cost)
        writer.u32(blob_index)
        writer.u32(len(record.bindings))
        for binding in record.bindings:
            writer.string(binding.name)
            writer.string(binding.usage)
            writer.u32(binding.slot)
            writer.u32(binding.space)
            writer.u32(binding.root_parameter)
    return bytes(writer.buffer)


def _scan_resolve_wire_markers(payload, section, family, convention, selector):
    """Count typed markers at v1 field boundaries without decoding any blobs.

    Malformed legacy metadata is still diagnosed by the stock reader. Preserve
    any marker seen before a broken row so a typed prefix cannot fall through.
    All skips are bounded by the section view and the stock wire limits.
    """
    reader = _Reader(payload, [], section)
    tagged = paired = 0

    def require(value):
        if value is None:
            raise ValueError
        return value

    def skip(size):
        require(reader._take(size))

    def string():
        size = require(reader.u16())
        if size > MAX_STRING_BYTES:
            raise ValueError
        return require(reader._take(size))

    def count():
        size = require(reader.u32())
        if size > MAX_RECORD_COUNT:
            raise ValueError
        return size

    def skip_blob():
        size = require(reader.u32())
        if size > MAX_BLOB_BYTES:
            raise ValueError
        skip(size)

    try:
        if reader.u16() != 1:
            return 0, 0, False
        if section != SECTION_PARAMETERS:
            for _ in range(count()):
                skip_blob()
        for _ in range(count()):
            skip(4)  # record ID
            if section == SECTION_PARAMETERS:
                string()  # name is not a type
                tagged += string() == selector
                string()  # phase
                skip(4)  # component count
                skip_blob()
                skip(20)  # start u64, end u64, step u32
                string()  # interpolation
            elif section == SECTION_ROOT_SIGNATURES:
                has_family = string() == family
                tagged += has_family
                has_convention = string() == convention
                tagged += has_convention and not has_family
                paired += has_family and has_convention
                skip(8)  # DWORD cost, blob index
                for _ in range(count()):
                    string()  # binding name
                    string()  # binding usage
                    skip(12)  # binding slot, space, root parameter
            else:
                string()  # shader entry point is not a family
                string()  # target
                skip(12)  # blob index, root ID, flags
                tagged += string() == family
                skip(12)  # three thread group dimensions
    except ValueError:
        return tagged, paired, False
    return tagged, paired, reader.at_end()


def _preflight_neutral_wire(payloads, resources) -> None:
    # RES already passed the bounded metadata-only reader (no payload blobs).
    # All other marker fields must be discovered before generic workers run.
    attachments = sum(r.pass_family == frame_color.FAMILY for r in resources)
    if attachments == 4:
        # Keep the more specific raw count/owner diagnosis for the established
        # attachment route, even if a damaged blob table obscures its markers.
        _preflight_neutral_instruction_wire(payloads[SECTION_INITIALIZATION], SECTION_INITIALIZATION, 50)
        _preflight_neutral_instruction_wire(payloads[SECTION_FRAME], SECTION_FRAME, 43)
        _preflight_neutral_blob_wires(payloads)
    family, convention, selector = (word.encode("ascii") for word in
                                   (frame_color.FAMILY, frame_color.CONVENTION, frame_color.SELECTOR))
    parm, roots, shaders = (_scan_resolve_wire_markers(payloads[section], section, family, convention, selector)
                            for section in (SECTION_PARAMETERS, SECTION_ROOT_SIGNATURES, SECTION_SHADERS))
    selectors, marked_roots, marked_shaders = parm[0], roots[0], shaders[0]
    if not any((attachments, selectors, marked_roots, marked_shaders)):
        return
    if ((attachments, selectors, marked_roots, roots[1], marked_shaders) != (4, 1, 1, 1, 4)
            or not all(row[2] for row in (parm, roots, shaders))
            or len(resources) != 17
            or struct.unpack_from("<I", payloads[SECTION_PARAMETERS], 2)[0] != 2):
        raise PackageValidationError(package_diagnostic(
            "package_frame_color_resolve_wire",
            "incomplete neutral typed metadata before record decode "
            f"(attachments={attachments}, selectors={selectors}, roots={marked_roots}, "
            f"paired_roots={roots[1]}, shaders={marked_shaders})"))


def _preflight_neutral_blob_wires(payloads) -> None:
    """Check neutral wire ownership without materializing either blob table."""
    for section, owners in ((SECTION_ROOT_SIGNATURES, 6), (SECTION_SHADERS, 13)):
        reader = _Reader(payloads[section], [], section)
        roots = section == SECTION_ROOT_SIGNATURES

        def fail(reason):
            raise PackageValidationError(package_diagnostic(
                "package_frame_color_resolve_wire", reason, section=section))

        def skip(size):
            return reader._take(size) is not None

        def skip_label():
            size = reader.u16()
            return size is not None and size <= MAX_STRING_BYTES and skip(size)

        version, slots = reader.u16(), reader.u32()
        if version != 1 or slots is None or not 1 <= slots <= owners:
            fail("neutral blob table count exceeds its owning record inventory")
        for _ in range(slots):
            size = reader.u32()
            if size is None or not 1 <= size <= MAX_BLOB_BYTES or not skip(size):
                fail("neutral blob length outside bounds before payload decode")
        count = reader.u32()
        if count != owners:
            fail("wrong neutral embedded blob-owner record count")
        ids, used = set(), set()
        for _ in range(count):
            identity = reader.u32()
            if identity is None or not skip_label() or not skip_label() or (roots and not skip(4)):
                fail("malformed neutral blob owner before payload decode")
            if not identity or identity in ids:
                fail("neutral blob owner ID is zero or repeated")
            ids.add(identity)
            slot = reader.u32()
            if slot is None or not 0 <= slot < slots:
                fail("neutral blob owner references a missing slot")
            used.add(slot)
            if roots:
                bindings = reader.u32()
                if bindings is None or not 1 <= bindings <= 3:
                    fail("neutral root binding count outside its closed contract")
                for _ in range(bindings):
                    if not skip_label() or not skip_label() or not skip(12):
                        fail("malformed neutral root binding before payload decode")
            elif not skip(8) or not skip_label() or not skip(12):
                fail("malformed neutral shader record before payload decode")
        if not reader.at_end():
            fail("trailing bytes in neutral blob table")
        if len(used) != slots:
            fail("unreferenced neutral blob slot before payload decode")


def _preflight_neutral_instruction_wire(payload, section, expected) -> None:
    reader = _Reader(payload, [], section)
    if reader.u16() != 1 or reader.u32() != expected:
        raise PackageValidationError(package_diagnostic(
            "package_frame_color_resolve_wire",
            "wrong neutral embedded instruction count before record decode", section=section))


def _decode_root_signatures(
    payload: bytes, diagnostics: list[dict[str, Any]]
) -> list[RootSignatureRecord] | None:
    reader = _Reader(payload, diagnostics, SECTION_ROOT_SIGNATURES)
    version = reader.u16()
    if version is None:
        return None
    if version != 1:
        diagnostics.append(
            package_diagnostic(
                "package_unknown_section_version",
                f"RSIG section version {version} is not supported",
                section=SECTION_ROOT_SIGNATURES,
            )
        )
        return None
    blob_count = reader.u32()
    if blob_count is None:
        return None
    if blob_count > MAX_RECORD_COUNT:
        diagnostics.append(
            package_diagnostic(
                "package_decode_limit",
                f"RSIG blob count {blob_count} exceeds {MAX_RECORD_COUNT}",
                section=SECTION_ROOT_SIGNATURES,
            )
        )
        return None
    blobs = []
    for _ in range(blob_count):
        blob = reader.bytes()
        if blob is None:
            return None
        blobs.append(blob)
    if len(set(blobs)) != len(blobs):
        diagnostics.append(
            package_diagnostic(
                "package_root_signature_not_deduplicated",
                "RSIG blob table contains duplicate complete root signature payloads",
                section=SECTION_ROOT_SIGNATURES,
            )
        )
        return None
    count = reader.u32()
    if count is None:
        return None
    if count > MAX_RECORD_COUNT:
        diagnostics.append(
            package_diagnostic(
                "package_decode_limit",
                f"RSIG record count {count} exceeds {MAX_RECORD_COUNT}",
                section=SECTION_ROOT_SIGNATURES,
            )
        )
        return None
    result = []
    for _ in range(count):
        root_signature_id = reader.u32()
        family = reader.string()
        convention = reader.string()
        dword_cost = reader.u32()
        blob_index = reader.u32()
        binding_count = reader.u32()
        if None in (
            root_signature_id,
            family,
            convention,
            dword_cost,
            blob_index,
            binding_count,
        ):
            return None
        if blob_index >= len(blobs):
            diagnostics.append(
                package_diagnostic(
                    "package_reference_out_of_range",
                    f"RSIG record {root_signature_id} references blob {blob_index} of {len(blobs)}",
                    section=SECTION_ROOT_SIGNATURES,
                )
            )
            return None
        if binding_count > MAX_RECORD_COUNT:
            diagnostics.append(
                package_diagnostic(
                    "package_decode_limit",
                    f"RSIG binding count {binding_count} exceeds {MAX_RECORD_COUNT}",
                    section=SECTION_ROOT_SIGNATURES,
                )
            )
            return None
        bindings = []
        for _binding_index in range(binding_count):
            name = reader.string()
            usage = reader.string()
            slot = reader.u32()
            space = reader.u32()
            root_parameter = reader.u32()
            if None in (name, usage, slot, space, root_parameter):
                return None
            bindings.append(RootBinding(name, usage, slot, space, root_parameter))
        result.append(
            RootSignatureRecord(
                root_signature_id=root_signature_id,
                family=family,
                convention=convention,
                dword_cost=dword_cost,
                blob=blobs[blob_index],
                bindings=tuple(bindings),
            )
        )
    if not reader.at_end():
        diagnostics.append(
            package_diagnostic(
                "package_trailing_data",
                f"RSIG section has {reader.remaining} unexplained trailing bytes",
                section=SECTION_ROOT_SIGNATURES,
            )
        )
        return None
    return result


def _encode_shaders(shaders: Sequence[ShaderRecord]) -> bytes:
    writer = _Writer()
    unique_blobs: dict[str, int] = {}
    blob_order: list[bytes] = []
    indices: list[int] = []
    for shader in shaders:
        digest = sha256_hex(shader.blob)
        if digest not in unique_blobs:
            unique_blobs[digest] = len(blob_order)
            blob_order.append(shader.blob)
        indices.append(unique_blobs[digest])

    writer.u16(1)
    writer.u32(len(blob_order))
    for blob in blob_order:
        writer.bytes(blob)
    writer.u32(len(shaders))
    for shader, blob_index in zip(shaders, indices):
        writer.u32(shader.shader_id)
        writer.string(shader.entry_point)
        writer.string(shader.target)
        writer.u32(blob_index)
        writer.u32(shader.root_signature_id)
        writer.u32(shader.flags)
        writer.string(shader.family)
        writer.u32(shader.thread_group_x)
        writer.u32(shader.thread_group_y)
        writer.u32(shader.thread_group_z)
    return bytes(writer.buffer)


def _decode_shaders(
    payload: bytes, diagnostics: list[dict[str, Any]]
) -> list[ShaderRecord] | None:
    reader = _Reader(payload, diagnostics, SECTION_SHADERS)
    version = reader.u16()
    if version is None:
        return None
    if version != 1:
        diagnostics.append(
            package_diagnostic(
                "package_unknown_section_version",
                f"SHDR section version {version} is not supported",
                section=SECTION_SHADERS,
            )
        )
        return None
    blob_count = reader.u32()
    if blob_count is None:
        return None
    if blob_count > MAX_RECORD_COUNT:
        diagnostics.append(
            package_diagnostic(
                "package_decode_limit",
                f"SHDR blob count {blob_count} exceeds {MAX_RECORD_COUNT}",
                section=SECTION_SHADERS,
            )
        )
        return None
    blobs = []
    for _ in range(blob_count):
        blob = reader.bytes()
        if blob is None:
            return None
        blobs.append(blob)
    if len(set(blobs)) != len(blobs):
        diagnostics.append(
            package_diagnostic(
                "package_shader_blob_not_deduplicated",
                "SHDR blob table contains duplicate complete shader payloads",
                section=SECTION_SHADERS,
            )
        )
        return None
    count = reader.u32()
    if count is None:
        return None
    if count > MAX_RECORD_COUNT:
        diagnostics.append(
            package_diagnostic(
                "package_decode_limit",
                f"SHDR record count {count} exceeds {MAX_RECORD_COUNT}",
                section=SECTION_SHADERS,
            )
        )
        return None
    result = []
    for _ in range(count):
        shader_id = reader.u32()
        entry_point = reader.string()
        target = reader.string()
        blob_index = reader.u32()
        root_signature_id = reader.u32()
        flags = reader.u32()
        family = reader.string()
        thread_group_x = reader.u32()
        thread_group_y = reader.u32()
        thread_group_z = reader.u32()
        if None in (
            shader_id,
            entry_point,
            target,
            blob_index,
            root_signature_id,
            flags,
            family,
            thread_group_x,
            thread_group_y,
            thread_group_z,
        ):
            return None
        if blob_index >= len(blobs):
            diagnostics.append(
                package_diagnostic(
                    "package_reference_out_of_range",
                    f"SHDR record {shader_id} references blob {blob_index} of {len(blobs)}",
                    section=SECTION_SHADERS,
                )
            )
            return None
        result.append(
            ShaderRecord(
                shader_id=shader_id,
                entry_point=entry_point,
                target=target,
                blob=blobs[blob_index],
                root_signature_id=root_signature_id,
                family=family,
                thread_group_x=thread_group_x,
                thread_group_y=thread_group_y,
                thread_group_z=thread_group_z,
                flags=flags,
            )
        )
    if not reader.at_end():
        diagnostics.append(
            package_diagnostic(
                "package_trailing_data",
                f"SHDR section has {reader.remaining} unexplained trailing bytes",
                section=SECTION_SHADERS,
            )
        )
        return None
    return result


# ---------------------------------------------------------------------------
# Semantic validation
# ---------------------------------------------------------------------------


def _validate_capability_identity(
    capability: CapabilityRecord,
    diagnostics: list[dict[str, Any]],
) -> None:
    def error(code: str, message: str) -> None:
        diagnostics.append(
            package_diagnostic(code, message, section=SECTION_CAPABILITY)
        )

    if capability.profile_id == COMMON_PROFILE_ID:
        expected_digest = COMMON_REQUIREMENTS_DIGEST
    else:
        expected_digest = KNOWN_OPTIONAL_PROFILES.get(capability.profile_id)
        if expected_digest is None:
            error(
                "package_profile_unknown",
                f"unknown capability-profile identity '{capability.profile_id}'",
            )
    if expected_digest is not None and capability.requirements_digest != expected_digest:
        error(
            "package_profile_digest_mismatch",
            "capability profile requires requirements digest "
            f"'{expected_digest}', got '{capability.requirements_digest}'",
        )
    if capability.optional_profile_id:
        known = KNOWN_OPTIONAL_PROFILES.get(capability.optional_profile_id)
        if known is None:
            error(
                "package_optional_profile_unknown",
                f"unknown optional capability-profile identity '{capability.optional_profile_id}'",
            )
        elif capability.optional_requirements_digest != known:
            error(
                "package_optional_profile_digest_mismatch",
                f"optional profile '{capability.optional_profile_id}' requires digest "
                f"'{known}', got '{capability.optional_requirements_digest}'",
            )
        if not capability.optional_profile_separate_artifact:
            error(
                "package_optional_profile_contradiction",
                "unsupported optional profiles must remain separate artifacts",
            )
    elif capability.optional_requirements_digest:
        error(
            "package_optional_profile_contradiction",
            "optional requirements digest is present without an optional profile id",
        )


def derive_capability_requirements(
    resources: Sequence[ResourceDescriptor],
    initialization: Sequence[Instruction],
    frame: Sequence[Instruction],
    shaders: Sequence[ShaderRecord],
    root_signatures: Sequence[RootSignatureRecord],
) -> dict[str, Any]:
    """Return the exact capability requirements emitted by a package."""
    root_constant_resources = {
        instruction.operands[1].value
        for instruction in (*initialization, *frame)
        if instruction.opcode
        in {
            "frame.set_root_constants",
            "frame.set_graphics_root_constants",
            "init.set_root_constants",
        }
        and len(instruction.operands) == 3
        and instruction.operands[1].type == "resource_ref"
    }
    descriptor_count = 0
    sampler_count = 0
    max_buffer_bytes = 0
    max_texture_2d_dimension = 0
    for resource in resources:
        if resource.usage == "sampler":
            sampler_count += 1
        elif resource.usage == "uav_srv":
            descriptor_count += 2
        elif resource.usage in ("rtv_srv", "dsv_srv"):
            descriptor_count += 1
        elif resource.usage in {"srv", "uav"} or (
            resource.usage == "cbv"
            and resource.resource_id not in root_constant_resources
        ):
            descriptor_count += 1
        if resource.kind == "buffer":
            max_buffer_bytes = max(max_buffer_bytes, resource.size_bytes)
        if resource.kind == "texture2d":
            max_texture_2d_dimension = max(
                max_texture_2d_dimension, resource.width, resource.height
            )
    has_present = any(
        instruction.opcode == "frame.present" for instruction in frame
    )
    return {
        "required_dxgi_formats": tuple(sorted({r.format for r in resources})),
        "max_cbv_srv_uav_descriptors_per_frame": descriptor_count,
        "max_sampler_descriptors_per_frame": sampler_count,
        "max_root_signature_dword_cost": max(
            (record.dword_cost for record in root_signatures), default=0
        ),
        "limit_max_texture_2d_dimension": max_texture_2d_dimension,
        "limit_max_compute_threads_per_group": max(
            (
                shader.thread_group_x
                * shader.thread_group_y
                * shader.thread_group_z
                for shader in shaders
            ),
            default=0,
        ),
        "limit_max_buffer_bytes": max_buffer_bytes,
        "limit_swap_chain_buffer_count": SWAP_CHAIN_BUFFER_COUNT
        if has_present
        else 0,
    }


def _validate_capability(
    capability: CapabilityRecord,
    diagnostics: list[dict[str, Any]],
    *,
    release: bool = True,
    extended_cue_buffers: bool = False,
    native_uhd_buffers: bool = False,
    resources: Sequence[ResourceDescriptor] | None = None,
    initialization: Sequence[Instruction] | None = None,
    frame: Sequence[Instruction] | None = None,
    shaders: Sequence[ShaderRecord] | None = None,
    root_signatures: Sequence[RootSignatureRecord] | None = None,
) -> None:
    def error(code: str, message: str) -> None:
        diagnostics.append(
            package_diagnostic(code, message, section=SECTION_CAPABILITY)
        )

    _validate_capability_identity(capability, diagnostics)

    checks = (
        ("feature_level", capability.feature_level, FEATURE_LEVEL_12_0),
        ("shader_model", capability.shader_model, SHADER_MODEL_6_0),
        ("resource_binding_tier", capability.resource_binding_tier, RESOURCE_BINDING_TIER_2),
        ("resource_heap_tier", capability.resource_heap_tier, RESOURCE_HEAP_TIER_2),
        ("direct_queue_count", capability.direct_queue_count, 1),
        ("min_windows_build", capability.min_windows_build, MIN_WINDOWS_BUILD),
    )
    for name, actual, expected in checks:
        if actual != expected:
            error(
                "package_capability_contradictory",
                f"CAP field '{name}' is {actual!r}, required value is {expected!r}",
            )

    if capability.shader_model_text != SHADER_MODEL_TEXT_6_0:
        error(
            "package_capability_contradictory",
            f"shader_model_text '{capability.shader_model_text}' does not match shader model 6.0",
        )
    if (
        resources is not None
        and initialization is not None
        and frame is not None
        and shaders is not None
        and root_signatures is not None
    ):
        derived = derive_capability_requirements(
            resources, initialization, frame, shaders, root_signatures
        )
        for name, expected in derived.items():
            actual = getattr(capability, name)
            if actual != expected:
                error(
                    "package_capability_contradictory",
                    f"CAP field '{name}' is {actual!r}, emitted requirement is {expected!r}",
                )
    if (
        capability.max_cbv_srv_uav_descriptors_per_frame
        > MAX_CBV_SRV_UAV_DESCRIPTORS_PER_FRAME
        or capability.max_sampler_descriptors_per_frame
        > MAX_SAMPLER_DESCRIPTORS_PER_FRAME
        or capability.max_root_signature_dword_cost
        > MAX_ROOT_SIGNATURE_DWORD_COST
        or capability.limit_max_texture_2d_dimension
        > MAX_TEXTURE_2D_DIMENSION
        or capability.limit_max_compute_threads_per_group
        > MAX_COMPUTE_THREADS_PER_GROUP
        or capability.limit_max_buffer_bytes > (_MAX_CUE_PREPARED if extended_cue_buffers else
                                                NATIVE_UHD_SURFACE_BYTES if native_uhd_buffers else MAX_BUFFER_BYTES)
        or capability.limit_swap_chain_buffer_count
        > SWAP_CHAIN_BUFFER_COUNT
    ):
        error(
            "package_capability_contradictory",
            "emitted requirement exceeds the baseline profile limit",
        )
    formats = tuple(capability.required_dxgi_formats)
    if len(set(formats)) != len(formats):
        error("package_capability_contradictory", "required DXGI formats contain duplicates")
    unknown_formats = sorted(set(formats) - set(REQUIRED_DXGI_FORMATS))
    if unknown_formats:
        error(
            "package_capability_format_set",
            "required DXGI formats contain unknown formats "
            f"{unknown_formats}",
        )
    if not capability.emitted_shader_targets:
        error("package_capability_contradictory", "emitted_shader_targets is empty")
    for target in capability.emitted_shader_targets:
        if target not in KNOWN_SHADER_TARGETS:
            error(
                "package_shader_target_unknown",
                f"unknown emitted shader target '{target}'",
            )
    if capability.runtime_dxc_dependency:
        error("package_runtime_dependency_forbidden", "runtime DXC dependency is forbidden")
    if capability.runtime_slang_dependency:
        error("package_runtime_dependency_forbidden", "runtime Slang dependency is forbidden")
    if capability.agility_sdk_required:
        error("package_capability_contradictory", "Agility SDK redistribution is not permitted")
    if not capability.toolchain_dxc_version:
        error("package_capability_contradictory", "toolchain_dxc_version is empty")
    if not capability.toolchain_identity:
        error("package_capability_contradictory", "toolchain_identity is empty")
    if release:
        if PINNED_DXC_VERSION not in capability.toolchain_dxc_version:
            error(
                "package_toolchain_identity",
                "release packages require pinned DXC version "
                f"'{PINNED_DXC_VERSION}', got "
                f"'{capability.toolchain_dxc_version}'",
            )
        expected_identity = f"dxc:{capability.toolchain_dxc_version}"
        if capability.toolchain_identity != expected_identity:
            error(
                "package_toolchain_identity",
                "toolchain_identity must match the declared DXC version "
                f"('{expected_identity}')",
            )
    if not capability.compiler_fingerprint:
        error("package_capability_contradictory", "compiler_fingerprint is empty")
    if not capability.profile_fingerprint:
        error("package_capability_contradictory", "profile_fingerprint is empty")
    else:
        expected_fingerprint = capability.computed_profile_fingerprint()
        if capability.profile_fingerprint != expected_fingerprint:
            error(
                "package_profile_fingerprint_mismatch",
                "profile_fingerprint does not match the canonical capability record",
            )
    for list_name, values in (
        ("required_init_instructions", capability.required_init_instructions),
        ("required_frame_instructions", capability.required_frame_instructions),
    ):
        if len(set(values)) != len(values):
            error(
                "package_capability_contradictory",
                f"{list_name} contains duplicate opcodes",
            )


def _validate_resources(
    resources: Sequence[ResourceDescriptor], diagnostics: list[dict[str, Any]], *, extended_cue_buffers=False,
    native_uhd_buffers=False, raster_owned=frozenset(), defer_raster_bindings=False
) -> None:
    seen_ids: set[int] = set()
    seen_bindings: set[tuple[str, str, int, int]] = set()
    seen_binding_ids: dict[tuple[str, str, int, int], set[int]] = {}
    for resource in resources:
        def error(code: str, message: str) -> None:
            diagnostics.append(
                package_diagnostic(code, message, section=SECTION_RESOURCES)
            )

        if resource.resource_id <= 0:
            error(
                "package_resource_id",
                f"resource id {resource.resource_id} must be positive",
            )
        if resource.resource_id in seen_ids:
            error(
                "package_resource_id",
                f"duplicate resource id {resource.resource_id}",
            )
        seen_ids.add(resource.resource_id)
        if not resource.name or not resource.pass_family:
            error("package_resource_malformed", "resource name and pass_family must be non-empty")
        if resource.kind not in KNOWN_RESOURCE_KINDS:
            error(
                "package_resource_kind",
                f"unknown resource kind '{resource.kind}'",
            )
        if resource.format not in KNOWN_DXGI_FORMATS:
            error(
                "package_resource_format",
                f"unknown or undeclared DXGI format '{resource.format}'",
            )
        if resource.usage not in KNOWN_RESOURCE_USAGES:
            error(
                "package_resource_usage",
                f"unknown resource usage '{resource.usage}'",
            )
        if resource.kind == "buffer":
            if resource.usage not in {
                "cbv",
                "srv",
                "uav",
                "uav_srv",
                "readback",
                "sampler",
            }:
                error(
                    "package_resource_usage",
                    f"buffer resource '{resource.name}' has incompatible usage '{resource.usage}'",
                )
            if (resource.width, resource.height, resource.depth) != (0, 0, 0):
                error(
                    "package_resource_dimensions",
                    f"buffer resource '{resource.name}' must not declare texture dimensions",
                )
            ceiling = _buffer_limit(resource, extended_cue_buffers, native_uhd_buffers)
            if not 0 < resource.size_bytes <= ceiling:
                error(
                    "package_resource_dimensions",
                    f"buffer resource '{resource.name}' size {resource.size_bytes} is outside 1..{ceiling}",
                )
            if resource.array_size != 1 or resource.mip_levels != 1:
                error(
                    "package_resource_dimensions",
                    f"buffer resource '{resource.name}' must be a single array slice/mip",
                )
        elif resource.kind == "texture2d":
            if resource.usage not in {
                "srv",
                "uav",
                "uav_srv",
                "rtv",
                "rtv_srv",
                "dsv",
                "dsv_srv",
            }:
                error(
                    "package_resource_usage",
                    f"texture2d resource '{resource.name}' has incompatible usage '{resource.usage}'",
                )
            dimensions_valid = (
                1 <= resource.width <= MAX_TEXTURE_2D_DIMENSION
                and 1 <= resource.height <= MAX_TEXTURE_2D_DIMENSION
                and resource.depth in (0, 1)
            )
            if not (1 <= resource.width <= MAX_TEXTURE_2D_DIMENSION):
                error(
                    "package_resource_dimensions",
                    f"texture2d '{resource.name}' width {resource.width} is outside 1..{MAX_TEXTURE_2D_DIMENSION}",
                )
            if not (1 <= resource.height <= MAX_TEXTURE_2D_DIMENSION):
                error(
                    "package_resource_dimensions",
                    f"texture2d '{resource.name}' height {resource.height} is outside 1..{MAX_TEXTURE_2D_DIMENSION}",
                )
            if resource.depth not in (0, 1):
                error(
                    "package_resource_dimensions",
                    f"texture2d '{resource.name}' depth must be 0 or 1",
                )
            if not (1 <= resource.array_size <= MAX_TEXTURE_ARRAY_SIZE):
                error(
                    "package_resource_dimensions",
                    f"texture2d '{resource.name}' array_size {resource.array_size} is outside 1..{MAX_TEXTURE_ARRAY_SIZE}",
                )
            max_mip_levels = (
                max(1, resource.width, resource.height).bit_length()
                if resource.width > 0 and resource.height > 0
                else 0
            )
            if not (
                1
                <= resource.mip_levels
                <= min(MAX_MIP_LEVELS, max_mip_levels)
            ):
                error(
                    "package_resource_dimensions",
                    f"texture2d '{resource.name}' mip_levels {resource.mip_levels} is invalid for its dimensions",
                )
            bytes_per_element = {
                "DXGI_FORMAT_R8G8B8A8_UNORM": 4,
                "DXGI_FORMAT_R32G32B32A32_FLOAT": 16,
                "DXGI_FORMAT_R32_UINT": 4,
                "DXGI_FORMAT_D32_FLOAT": 4,
            }.get(resource.format, 0)
            computed = 0
            if (
                bytes_per_element
                and dimensions_valid
                and 1 <= resource.array_size <= MAX_TEXTURE_ARRAY_SIZE
                and 1
                <= resource.mip_levels
                <= min(MAX_MIP_LEVELS, max_mip_levels)
            ):
                for mip in range(resource.mip_levels):
                    level_width = max(1, resource.width >> mip)
                    level_height = max(1, resource.height >> mip)
                    computed += (
                        level_width
                        * level_height
                        * bytes_per_element
                        * resource.array_size
                    )
            if dimensions_valid and (
                computed == 0
                or computed > MAX_BUFFER_BYTES
                or resource.size_bytes != computed
            ):
                error(
                    "package_resource_dimensions",
                    f"texture2d '{resource.name}' size_bytes does not match its checked allocation",
                )
        else:  # texture3d
            if resource.usage not in {"srv", "uav", "uav_srv"}:
                error(
                    "package_resource_usage",
                    f"texture3d resource '{resource.name}' has incompatible usage '{resource.usage}'",
                )
            dimensions_valid = all(
                1 <= value <= 2048
                for value in (resource.width, resource.height, resource.depth)
            )
            for label, value in (
                ("width", resource.width),
                ("height", resource.height),
                ("depth", resource.depth),
            ):
                if not (1 <= value <= 2048):
                    error(
                        "package_resource_dimensions",
                        f"texture3d '{resource.name}' {label} {value} is outside 1..2048",
                    )
            if resource.array_size != 1:
                error(
                    "package_resource_dimensions",
                    f"texture3d '{resource.name}' must be a single array slice",
                )
            max_mip_levels = (
                max(
                    resource.width, resource.height, resource.depth
                ).bit_length()
                if dimensions_valid
                else 0
            )
            if not (
                1
                <= resource.mip_levels
                <= min(MAX_MIP_LEVELS, max_mip_levels)
            ):
                error(
                    "package_resource_dimensions",
                    f"texture3d '{resource.name}' mip_levels {resource.mip_levels} is invalid for its dimensions",
                )
            bytes_per_element = {
                "DXGI_FORMAT_R8G8B8A8_UNORM": 4,
                "DXGI_FORMAT_R32G32B32A32_FLOAT": 16,
                "DXGI_FORMAT_R32_UINT": 4,
                "DXGI_FORMAT_D32_FLOAT": 4,
            }.get(resource.format, 0)
            computed = 0
            if (
                bytes_per_element
                and dimensions_valid
                and resource.array_size == 1
                and 1
                <= resource.mip_levels
                <= min(MAX_MIP_LEVELS, max_mip_levels)
            ):
                for mip in range(resource.mip_levels):
                    level_width = max(1, resource.width >> mip)
                    level_height = max(1, resource.height >> mip)
                    level_depth = max(1, resource.depth >> mip)
                    computed += (
                        level_width
                        * level_height
                        * level_depth
                        * bytes_per_element
                    )
            if dimensions_valid and resource.array_size == 1 and (
                computed == 0
                or computed > MAX_BUFFER_BYTES
                or resource.size_bytes != computed
            ):
                error(
                    "package_resource_dimensions",
                    f"texture3d '{resource.name}' size_bytes does not match its checked allocation",
                )

        binding_key = (
            resource.pass_family,
            resource.usage,
            resource.binding_slot,
            resource.binding_space,
        )
        if not (0 <= resource.binding_slot <= 4095):
            error(
                "package_resource_binding",
                f"resource '{resource.name}' binding slot {resource.binding_slot} is out of range",
            )
        if not (0 <= resource.binding_space <= 15):
            error(
                "package_resource_binding",
                f"resource '{resource.name}' binding space {resource.binding_space} is out of range",
            )
        if binding_key in seen_bindings:
            # Multiple transient UAV/SRV resources may share the single fixed
            # descriptor range as long as each dispatch binds exactly one of
            # them.  This is how graph-derived render targets reuse the
            # established compute.math_noise signature without a second pass
            # family.
            if resource.pass_family in _CLOSED_RASTER_FAMILIES:
                descriptor_shape = (
                    frame_color.descriptor_shape if resource.pass_family == frame_color.FAMILY
                    else nwp_retained.descriptor_shape if resource.pass_family in nwp_retained.FAMILIES
                    else nwp_raster.descriptor_shape
                )
                permitted = (descriptor_shape(resource) and
                    (defer_raster_bindings or ({resource.resource_id} | seen_binding_ids[binding_key]) <= raster_owned))
            else:
                permitted = resource.usage in {"uav", "srv"}
            if not permitted:
                error(
                    "package_resource_binding_collision",
                    f"duplicate binding {resource.pass_family}/{resource.usage}/"
                    f"{resource.binding_space}:{resource.binding_slot}",
                )
        seen_bindings.add(binding_key)
        seen_binding_ids.setdefault(binding_key, set()).add(resource.resource_id)
        if resource.pass_family == frame_color.FAMILY:
            if not frame_color.descriptor_shape(resource):
                error("package_resource_binding_contract", "resolve descriptor has no declared role shape")
            elif not defer_raster_bindings and resource.resource_id not in raster_owned:
                error("package_frame_color_resolve", "resolve descriptor has no verified owner")
            continue
        if resource.pass_family in nwp_retained.FAMILIES:
            if not nwp_retained.descriptor_shape(resource):
                error("package_resource_binding_contract", "retained descriptor has no declared role shape")
            continue
        if resource.usage == "dsv_srv":
            error("package_resource_binding_contract", "depth SRV view requires a closed retained shadow role")
        if resource.pass_family in nwp_raster.FAMILIES:
            if not nwp_raster.descriptor_shape(resource):
                error("package_resource_binding_contract", "new raster descriptor does not have an exact declared role shape")
            continue

        family_contract = PASS_FAMILY_BINDINGS.get(resource.pass_family)
        if family_contract is None:
            error(
                "package_pass_family_unknown",
                f"resource '{resource.name}' uses unknown pass family "
                f"'{resource.pass_family}'",
            )
            continue
        allowed = tuple(family_contract.values())
        if resource.pass_family == "compute.math_noise" and resource.name in ("film_current","film_previous"):
            allowed = (("srv", 1 if resource.name=="film_current" else 2, 0),)
        elif resource.pass_family=="compute.math_noise" and resource.name=="film_prepared":
            allowed=(("uav",1,0),)
        satisfied = False
        for usage, slot, space in allowed:
            usage_matches = resource.usage == usage or (
                resource.usage == "uav_srv" and usage in {"uav", "srv"}
            ) or (
                resource.usage == "rtv_srv" and usage in {"rtv", "srv"}
            )
            if usage_matches and resource.binding_slot == slot and resource.binding_space == space:
                satisfied = True
                break
        if not satisfied:
            error(
                "package_resource_binding_contract",
                f"resource '{resource.name}' does not obey the fixed "
                f"{resource.pass_family} binding convention",
            )

    for family, contract in PASS_FAMILY_BINDINGS.items():
        present = {
            (resource.usage, resource.binding_slot, resource.binding_space)
            for resource in resources
            if resource.pass_family == family
        }
        required = set(contract.values())
        # Input SRV and sampler bindings are only required when the emitted
        # shader family actually consumes them.  The math/noise fixture reads
        # only root constants and writes its UAV.
        if "sampler" in contract:
            required.discard(contract["sampler"])
        if "input" in contract:
            required.discard(contract["input"])
        if family.startswith("compute.nw06.") or family.startswith("graphics.nw06."):
            # NW-06 resources are shared between generation, raster, and post
            # passes; each root signature proves its own used binding subset.
            required = set()
        if not present and family == "compute.math_noise":
            # The baseline family is only required when the artifact actually
            # emits compute.math_noise resources. NW-06 graphics artifacts do
            # not add an unused compute fixture closure.
            continue
        missing = sorted(required - present)
        if missing:
            diagnostics.append(
                package_diagnostic(
                    "package_resource_binding_contract",
                    f"pass family '{family}' is missing fixed bindings {missing}",
                    section=SECTION_RESOURCES,
                )
            )


def _validate_transient_binding_reuse(
    resources: Sequence[ResourceDescriptor],
    frame: Sequence[Instruction],
    diagnostics: list[dict[str, Any]],
) -> None:
    """Allow shared UAV/SRV slots only for one-resource-per-dispatch tables.

    Graph-derived multi-root packages reuse the single fixed compute descriptor
    range: each dispatch is preceded by a descriptor table binding exactly one
    of the duplicate resources.  Duplicate bindings that are never explicitly
    bound, or that are bound simultaneously in one table, remain invalid.
    """
    ids_by_binding: dict[tuple[str, str, int, int], set[int]] = {}
    names_by_id = {resource.resource_id: resource.name for resource in resources}
    for resource in resources:
        key = (
            resource.pass_family,
            resource.usage,
            resource.binding_slot,
            resource.binding_space,
        )
        ids_by_binding.setdefault(key, set()).add(resource.resource_id)
    duplicates = {
        key: ids for key, ids in ids_by_binding.items() if len(ids) > 1
    }
    if not duplicates:
        return
    explicitly_bound: set[int] = set()
    for instruction in frame:
        if instruction.opcode != "frame.set_descriptor_table":
            continue
        bound = [
            operand.value
            for operand in instruction.operands
            if operand.type == "resource_ref"
        ]
        for key, ids in duplicates.items():
            simultaneous = [resource_id for resource_id in bound if resource_id in ids]
            if len(simultaneous) > 1:
                diagnostics.append(
                    package_diagnostic(
                        "package_resource_binding_collision",
                        "descriptor table binds multiple resources competing for "
                        f"{key[0]}/{key[1]}/{key[3]}:{key[2]}",
                        section=SECTION_FRAME,
                    )
                )
        explicitly_bound.update(bound)
    for key, ids in duplicates.items():
        if key[1] != "uav":
            # Read-only SRV allocations may be graph metadata for a compute
            # pass that does not sample them; they still may not be bound
            # simultaneously with another resource.
            continue
        unbound = sorted(ids - explicitly_bound)
        for resource_id in unbound:
            diagnostics.append(
                package_diagnostic(
                    "package_resource_binding_collision",
                    f"resource '{names_by_id.get(resource_id, resource_id)}' "
                    "shares a transient binding but is never explicitly bound",
                    section=SECTION_RESOURCES,
                )
            )


def _validate_instructions(
    initialization: Sequence[Instruction],
    frame: Sequence[Instruction],
    resources: Sequence[ResourceDescriptor],
    shaders: Sequence[ShaderRecord],
    root_signatures: Sequence[RootSignatureRecord],
    parameters: Sequence[ParameterRecord],
    diagnostics: list[dict[str, Any]],
    *, raster_ownership=None, retained_ownership=None,
) -> None:
    resource_ids = {item.resource_id for item in resources}
    shader_ids = {item.shader_id for item in shaders}
    root_ids = {item.root_signature_id for item in root_signatures}
    root_by_id = {item.root_signature_id: item for item in root_signatures}
    shader_by_id = {item.shader_id: item for item in shaders}
    parameter_ids = {item.parameter_id for item in parameters}
    root_dwords = {item.root_signature_id: item.dword_cost for item in root_signatures}
    actual_init: set[str] = set()
    actual_frame: set[str] = set()
    active_root_signature_id: int | None = None
    pipeline_roots: dict[int, int] = {}
    resource_by_id = {r.resource_id: r for r in resources}
    active_targets: tuple[int, int] | None = None

    for phase_name, section, instructions, actual in (
        ("initialization", SECTION_INITIALIZATION, initialization, actual_init),
        ("frame", SECTION_FRAME, frame, actual_frame),
    ):
        for index, instruction in enumerate(instructions):
            def error(code: str, message: str) -> None:
                diagnostics.append(
                    package_diagnostic(
                        code,
                        message,
                        section=section,
                        offset=index,
                    )
                )

            contract = INSTRUCTION_CONTRACTS.get(instruction.opcode)
            if contract is None:
                error(
                    "package_instruction_unknown",
                    f"{phase_name} instruction '{instruction.opcode}' is not supported",
                )
                continue
            expected_phase, operand_types = contract
            if expected_phase != phase_name:
                error(
                    "package_instruction_phase",
                    f"instruction '{instruction.opcode}' belongs in {expected_phase}, not {phase_name}",
                )
            actual.add(instruction.opcode)
            if instruction.opcode == "frame.select_cue":
                # A cue never inherits root bindings from a skipped block.
                active_root_signature_id = None
            if len(instruction.operands) != len(operand_types):
                error(
                    "package_instruction_operand_count",
                    f"instruction '{instruction.opcode}' has {len(instruction.operands)} "
                    f"operands, expected {len(operand_types)}",
                )
                continue
            if all(o.type == t for o, t in zip(instruction.operands, operand_types)):
                values = [o.value for o in instruction.operands]
                if instruction.opcode in nwp_retained.INIT_GRAPHICS:
                    if retained_ownership is None or index not in retained_ownership.init_indices:
                        error("package_retained_schedule", "initialization graphics requires a proved retained bank")
                elif instruction.opcode == "init.create_graphics_pipeline_state":
                    color, depth = (resource_by_id.get(values[i]) for i in (3, 4))
                    retained_state = retained_ownership is not None and index in retained_ownership.init_indices
                    grouped = raster_ownership is not None and index in raster_ownership.init_indices
                    if (not retained_state and (not valid_raster_pipeline_state(values[5], grouped=grouped) or color is None or depth is None
                            or color.kind != "texture2d" or color.usage != "rtv_srv"
                            or color.format != "DXGI_FORMAT_R8G8B8A8_UNORM"
                            or depth.kind != "texture2d" or depth.usage != "dsv"
                            or depth.format != "DXGI_FORMAT_D32_FLOAT"
                            or (color.width, color.height) != (depth.width, depth.height)
                            or color.array_size != 1 or depth.array_size != 1
                            or color.mip_levels != 1 or depth.mip_levels != 1)):
                        error("package_raster_pipeline_state", "new raster state requires a legal state and matching RGBA8/D32 attachments")
                elif instruction.opcode == "frame.set_indexed_mesh":
                    vertices, indices = (resource_by_id.get(v) for v in values)
                    if (vertices is None or indices is None or vertices.resource_id == indices.resource_id
                            or vertices.kind != "buffer" or indices.kind != "buffer"
                            or vertices.format != "DXGI_FORMAT_R32G32B32A32_FLOAT"
                            or indices.format != "DXGI_FORMAT_R32_UINT"
                            or vertices.size_bytes < 96 or vertices.size_bytes % 32
                            or indices.size_bytes < 12 or indices.size_bytes % 12):
                        error("package_indexed_mesh", "indexed mesh requires distinct 32-byte vertices and complete uint32 triangle indices")
                elif instruction.opcode == "frame.set_render_targets":
                    active_targets = tuple(values)
                elif instruction.opcode == "frame.select_cue":
                    active_targets = None
                elif instruction.opcode == "frame.set_viewport_scissor":
                    color = resource_by_id.get(active_targets[0]) if active_targets else None
                    x, y, width, height = values
                    if (color is None or not width or not height or x > color.width or y > color.height
                            or width > color.width - x or height > color.height - y):
                        error("package_viewport_scissor", "viewport/scissor must be positive and inside this block's bound color target")
            if instruction.opcode == "init.create_pipeline":
                shader_operand, root_operand = instruction.operands
                if (
                    shader_operand.type == "shader_ref"
                    and root_operand.type == "root_signature_ref"
                ):
                    pipeline_roots[shader_operand.value] = root_operand.value
                    shader = shader_by_id.get(shader_operand.value)
                    if (
                        shader is not None
                        and root_operand.value in root_ids
                        and shader.root_signature_id != root_operand.value
                    ):
                        error(
                            "package_shader_root_signature",
                            f"pipeline for shader {shader.shader_id} uses root "
                            f"signature {root_operand.value}, but the shader record "
                            f"requires {shader.root_signature_id}",
                        )
            if instruction.opcode in {"init.create_graphics_pipeline", "init.create_graphics_pipeline_state"}:
                vertex_operand, pixel_operand, root_operand = instruction.operands[:3]
                if (
                    vertex_operand.type == "shader_ref"
                    and pixel_operand.type == "shader_ref"
                    and root_operand.type == "root_signature_ref"
                ):
                    vertex_shader = shader_by_id.get(vertex_operand.value)
                    pixel_shader = shader_by_id.get(pixel_operand.value)
                    if vertex_shader is not None and vertex_shader.target != "vs_6_0":
                        error(
                            "package_graphics_pipeline_target",
                            "graphics pipeline first shader must be vs_6_0",
                        )
                    if pixel_shader is not None and pixel_shader.target != "ps_6_0":
                        error(
                            "package_graphics_pipeline_target",
                            "graphics pipeline second shader must be ps_6_0",
                        )
                    for shader in (vertex_shader, pixel_shader):
                        if shader is not None and shader.root_signature_id != root_operand.value:
                            error(
                                "package_shader_root_signature",
                                "graphics pipeline shaders and root signature disagree",
                            )
            if (
                instruction.opcode
                in {
                    "frame.set_root_signature",
                    "frame.set_graphics_root_signature",
                    "init.set_root_signature",
                }
                and instruction.operands[0].type == "root_signature_ref"
                and instruction.operands[0].value in root_ids
            ):
                active_root_signature_id = instruction.operands[0].value
            for operand_index, (operand, expected_type) in enumerate(
                zip(instruction.operands, operand_types)
            ):
                if operand.type != expected_type:
                    error(
                        "package_instruction_operand",
                        f"instruction '{instruction.opcode}' operand {operand_index} "
                        f"has type {operand.type}, expected {expected_type}",
                    )
                    continue
                if operand.type == "resource_ref" and operand.value not in resource_ids:
                    error(
                        "package_instruction_reference",
                        f"instruction '{instruction.opcode}' references missing resource {operand.value}",
                    )
                elif operand.type == "shader_ref" and operand.value not in shader_ids:
                    error(
                        "package_instruction_reference",
                        f"instruction '{instruction.opcode}' references missing shader {operand.value}",
                    )
                elif operand.type == "root_signature_ref" and operand.value not in root_ids:
                    error(
                        "package_instruction_reference",
                        f"instruction '{instruction.opcode}' references missing root signature {operand.value}",
                    )
                elif (
                    operand.type == "u32"
                    and operand_index in (0, 1, 2)
                    and instruction.opcode
                    in {"frame.dispatch", "frame.simulation_step", "init.dispatch"}
                ):
                    if operand.value == 0 or operand.value > 65535:
                        error(
                            "package_instruction_operand",
                            f"dispatch group dimension {operand.value} is outside 1..65535",
                        )
                elif operand.type == "u32" and operand_index == 0 and instruction.opcode == "frame.set_timeline":
                    if operand.value not in parameter_ids:
                        error(
                            "package_instruction_reference",
                            f"timeline instruction references missing parameter {operand.value}",
                        )
                elif (
                    operand.type == "u32"
                    and instruction.opcode
                    in {"frame.set_root_constants", "frame.set_graphics_root_constants", "init.set_root_constants"}
                    and operand_index == 2
                ):
                    if operand.value > MAX_ROOT_SIGNATURE_DWORD_COST:
                        error(
                            "package_instruction_operand",
                            f"root constants dword count {operand.value} exceeds {MAX_ROOT_SIGNATURE_DWORD_COST}",
                        )
                elif (
                    operand.type == "resource_ref"
                    and instruction.opcode
                    in {"frame.set_root_constants", "frame.set_graphics_root_constants", "init.set_root_constants"}
                ):
                    # The second operand names the root-constant resource.  It
                    # must be a CBV resource.
                    matching = next(
                        (item for item in resources if item.resource_id == operand.value),
                        None,
                    )
                    if matching is not None and matching.usage != "cbv":
                        error(
                            "package_instruction_operand",
                            f"root constants reference resource {operand.value} without cbv usage",
                        )

            # Root-parameter operands must select the binding that names the
            # referenced resource.  This catches ambiguous root parameter 0
            # usage for both root constants and descriptor tables.
            if (
                instruction.opcode
                in {
                    "frame.set_root_constants",
                    "frame.set_descriptor_table",
                    "frame.set_graphics_root_constants",
                    "frame.set_graphics_descriptor_table",
                    "init.set_root_constants",
                    "init.set_descriptor_table",
                }
                and len(instruction.operands) == len(operand_types)
                and instruction.operands[0].type == "u32"
            ):
                resource_operand = (
                    instruction.operands[1]
                    if instruction.opcode == "frame.set_root_constants"
                    else instruction.operands[2]
                )
                if resource_operand.type == "resource_ref":
                    resource = next(
                        (
                            item
                            for item in resources
                            if item.resource_id == resource_operand.value
                        ),
                        None,
                    )
                    if resource is not None:
                        root_parameter = instruction.operands[0].value
                        active_root = root_by_id.get(active_root_signature_id)
                        if active_root is None:
                            error(
                                "package_instruction_root_signature",
                                f"instruction '{instruction.opcode}' has no active "
                                "frame.set_root_signature",
                            )
                        else:
                            nw06_family = (active_root.family.startswith(
                                "compute.nw06."
                            ) or active_root.family.startswith("graphics.nw06.")) and active_root.family not in _CLOSED_RASTER_FAMILIES

                            def usage_matches(expected: str) -> bool:
                                return expected == resource.usage or (
                                    resource.usage == "uav_srv"
                                    and expected in {"uav", "srv"}
                                ) or (
                                    resource.usage == "rtv_srv"
                                    and expected in {"rtv", "srv"}
                                )

                            matched = any(
                                binding.root_parameter == root_parameter
                                and binding.name == resource.name
                                and binding.usage == resource.usage
                                and binding.slot == resource.binding_slot
                                and binding.space == resource.binding_space
                                for binding in active_root.bindings
                            )
                            if active_root.family in _CLOSED_RASTER_FAMILIES:
                                matched = raster_ownership is not None and raster_ownership.binds(
                                    active_root.root_signature_id, root_parameter, resource.resource_id)
                            if not matched and nw06_family:
                                matched = any(
                                    binding.root_parameter == root_parameter
                                    and usage_matches(binding.usage)
                                    for binding in active_root.bindings
                                )
                            if not matched:
                                error(
                                    "package_root_signature_binding",
                                    f"instruction '{instruction.opcode}' references root "
                                    f"parameter {root_parameter} that does not bind resource "
                                    f"'{resource.name}' in the active root signature",
                                )
            if phase_name == "frame" and instruction.opcode in {
                "frame.dispatch",
                "frame.simulation_step",
            }:
                shader_operand = (
                    instruction.operands[-1]
                    if instruction.opcode == "frame.dispatch"
                    else instruction.operands[3]
                )
                if shader_operand.type == "shader_ref":
                    shader = shader_by_id.get(shader_operand.value)
                    if shader is not None and shader.target != "cs_6_0":
                        error(
                            "package_dispatch_shader_target",
                            f"{instruction.opcode} requires a compute shader target, "
                            f"got '{shader.target}'",
                        )
                    pipeline_root = pipeline_roots.get(shader_operand.value)
                    if shader is not None and pipeline_root is not None:
                        if (
                            active_root_signature_id is None
                            or active_root_signature_id != pipeline_root
                            or pipeline_root != shader.root_signature_id
                        ):
                            error(
                                "package_shader_root_signature",
                                f"frame root signature {active_root_signature_id} does "
                                f"not match pipeline root signature {pipeline_root} for "
                                f"shader {shader.shader_id}",
                            )
            if instruction.opcode == "init.dispatch":
                shader_operand = instruction.operands[-1]
                if shader_operand.type == "shader_ref":
                    shader = shader_by_id.get(shader_operand.value)
                    if shader is not None and shader.target != "cs_6_0":
                        error(
                            "package_dispatch_shader_target",
                            "init.dispatch requires a compute shader target",
                        )
            if instruction.opcode == "frame.set_graphics_pipeline":
                shader_operand = instruction.operands[0]
                if shader_operand.type == "shader_ref":
                    shader = shader_by_id.get(shader_operand.value)
                    if shader is not None and shader.target != "vs_6_0":
                        error(
                            "package_graphics_pipeline_target",
                            "frame.set_graphics_pipeline requires a vertex shader",
                        )
            if instruction.opcode == "frame.execute_indirect":
                args = next(
                    (
                        item
                        for item in resources
                        if item.resource_id == instruction.operands[0].value
                    ),
                    None,
                )
                if (
                    args is None
                    or args.kind != "buffer"
                    or args.size_bytes < 20
                    or instruction.operands[1].value == 0
                ):
                    error(
                        "package_indirect_draw",
                        "frame.execute_indirect requires a buffer with at least "
                        "one DRAW_INDEXED_INSTANCED argument record",
                    )
            if instruction.opcode == "frame.set_render_targets":
                color_id = instruction.operands[0].value
                depth_id = instruction.operands[1].value
                color = next(
                    (item for item in resources if item.resource_id == color_id),
                    None,
                )
                depth = next(
                    (item for item in resources if item.resource_id == depth_id),
                    None,
                )
                if (
                    color is None
                    or color.kind != "texture2d"
                    or color.usage not in {"rtv", "rtv_srv"}
                    or depth is None
                    or depth.usage not in ("dsv", "dsv_srv")
                ):
                    error(
                        "package_render_targets",
                        "frame.set_render_targets requires an RTV texture and a "
                        "depth-stencil texture",
                    )

    for phase_name, actual, required in (
        ("initialization", actual_init, set(CapabilityRecord().required_init_instructions)),
        ("frame", actual_frame, set(CapabilityRecord().required_frame_instructions)),
    ):
        # The exact emitted list is validated against the capability record by
        # _validate_cross_references.  Here we only require non-empty phases.
        if not actual:
            diagnostics.append(
                package_diagnostic(
                    "package_instruction_missing",
                    f"package has no {phase_name} instructions",
                    section=SECTION_INITIALIZATION if phase_name == "initialization" else SECTION_FRAME,
                )
            )


def _validate_parameters(
    parameters: Sequence[ParameterRecord], diagnostics: list[dict[str, Any]], *, cue_film=False, raster_ownership=None, retained_ownership=None, resolve_owned=False
) -> None:
    seen: set[int] = set()
    for parameter in parameters:
        def error(code: str, message: str) -> None:
            diagnostics.append(
                package_diagnostic(code, message, section=SECTION_PARAMETERS)
            )

        if parameter.parameter_id <= 0:
            error(
                "package_parameter_id",
                f"parameter id {parameter.parameter_id} must be positive",
            )
        if parameter.parameter_id in seen:
            error(
                "package_parameter_id",
                f"duplicate parameter id {parameter.parameter_id}",
            )
        seen.add(parameter.parameter_id)
        if not parameter.name:
            error("package_parameter_malformed", "parameter name is empty")
        if parameter.type not in KNOWN_PARAMETER_TYPES:
            error(
                "package_parameter_type",
                f"unknown parameter type '{parameter.type}'",
            )
        expected_components = {
            "float": 1,
            "float2": 2,
            "float3": 3,
            "float4": 4,
            "uint": 1,
            "int": 1,
        }.get(parameter.type, 0)
        if parameter.type == frame_color.SELECTOR:
            expected_components = frame_color.SELECTOR_BYTES // 4
            if not resolve_owned:
                error("package_frame_color_resolve", "resolve selector requires its complete neutral owner")
        if parameter.type == "film_scene_v1":
            import film_scene_table as fst
            expected_components = len(parameter.value)//4
            if ((not cue_film and parameter.name != fst.PARAMETER)
                    or parameter.phase!="initialization" or not fst.validate(parameter.value)):
                error("package_film_scene_table","invalid initialization scene table")
        if parameter.type in {"raster_parts_v2", "raster_parts_v3", "raster_parts_v4", "raster_parts_v5", "raster_parts_v6", "raster_parts_v7", "raster_parts_v8", nwp_raster_grouped.STENCIL_TYPE, nwp_raster_mesh_topology.TYPE, *nwp_raster_cage.TYPES}:
            expected_components = len(parameter.value) // 4
            if raster_ownership is None:
                error("package_raster_parts", "raster part payload requires a closed multipart bank")
        if parameter.type in nwp_retained.TYPES:
            expected_components = len(parameter.value) // 4
            if retained_ownership is None:
                error("package_retained_schedule", "draw table requires a proved retained initialization and frame schedule")
        if parameter.type in (*nwp_retained.ALL_RECIPE_TYPES, nwp_retained.PROTOTYPE_TYPE, *nwp_retained.SHELL_IMAGE_TYPES, nwp_retained.spatial.TYPE):
            expected_components = len(parameter.value) // 4
            if retained_ownership is None or parameter.parameter_id not in retained_ownership.resource_ids:
                error("package_retained_schedule", "geometry recipe requires a proved retained INIT owner")
        if parameter.type == "film_overlay_v1":
            expected_components = len(parameter.value)//4
            if (not cue_film or parameter.name != "nw.buffer.init.8" or parameter.phase != "initialization"
                    or _film_overlay_clock(parameter.value) is None):
                error("package_film_overlay", "invalid initialization overlay atlas")
        if parameter.type == "film_glare_v1":
            import film_glare_wire as glare_wire
            expected_components=len(parameter.value)//4
            if (not cue_film or parameter.parameter_id!=glare_wire.RESOURCE or parameter.name!=glare_wire.PARAMETER
                    or parameter.phase!="initialization" or glare_wire.read(parameter.value) is None):
                error("package_film_glare","invalid initialization Glare controls")
        if parameter.component_count != expected_components:
            error(
                "package_parameter_dimensions",
                f"parameter '{parameter.name}' has {parameter.component_count} components, "
                f"expected {expected_components}",
            )
        if len(parameter.value) != parameter.component_count * 4:
            error(
                "package_parameter_dimensions",
                f"parameter '{parameter.name}' value is {len(parameter.value)} bytes, "
                f"expected {parameter.component_count * 4}",
            )
        if parameter.phase not in KNOWN_PARAMETER_PHASES:
            error(
                "package_parameter_phase",
                f"unknown parameter phase '{parameter.phase}'",
            )
        if parameter.timeline_interpolation not in KNOWN_TIMELINE_INTERPOLATIONS:
            error(
                "package_parameter_timeline",
                f"unknown timeline interpolation '{parameter.timeline_interpolation}'",
            )
        if parameter.timeline_start_frame > parameter.timeline_end_frame:
            error(
                "package_parameter_timeline",
                f"parameter '{parameter.name}' timeline start exceeds end",
            )
        if parameter.timeline_start_frame != parameter.timeline_end_frame:
            if parameter.timeline_step == 0:
                error(
                    "package_parameter_timeline",
                    f"parameter '{parameter.name}' timeline step must be positive",
                )


def _decode_root_signature_blob(
    blob: bytes | bytearray | memoryview,
    diagnostics: list[dict[str, Any]],
    flags_out: list[int] | None = None,
    version_out: list[int] | None = None,
) -> tuple[tuple[tuple[int, int, int, int, int], ...], tuple[tuple[int, int, int, int, int], ...]] | None:
    """Parse a serialized ``DXBC``/``RTS0`` D3D12 root signature payload.

    Returns ``(parameters, ranges)``.  Each parameter is
    ``(type, visibility, value0, value1, value2)`` and each descriptor range is
    ``(type, count, base_register, space, offset)``.  Semantic binding names
    live in the package record, not in the opaque serialized signature.
    """

    def malformed(message: str) -> None:
        diagnostics.append(
            package_diagnostic(
                "package_root_signature_malformed",
                message,
                section=SECTION_ROOT_SIGNATURES,
            )
        )

    data = bytes(blob)
    if len(data) < 44 or data[:4] != ROOT_SIGNATURE_DXBC_MAGIC:
        malformed("root signature blob is not a serialized DXBC signature")
        return None
    major, minor, total_size, chunk_count = struct.unpack_from(
        "<HHII", data, 20
    )
    if (major, minor) != (1, 0) or total_size != len(data):
        malformed("serialized root signature container is malformed")
        return None
    header_end = 32 + chunk_count * 4
    if chunk_count == 0 or chunk_count > 64 or header_end > len(data):
        malformed("serialized root signature chunk directory is invalid")
        return None
    found = False
    parameters: tuple[tuple[int, int, int, int, int], ...] = ()
    ranges: tuple[tuple[int, int, int, int, int], ...] = ()
    for index in range(chunk_count):
        offset = struct.unpack_from("<I", data, 32 + index * 4)[0]
        if offset < header_end or offset + 8 > len(data):
            malformed("serialized root signature chunk offset is out of bounds")
            return None
        chunk_size = struct.unpack_from("<I", data, offset + 4)[0]
        if offset + 8 + chunk_size > len(data):
            malformed("serialized root signature chunk size is out of bounds")
            return None
        if data[offset : offset + 4] != ROOT_SIGNATURE_CHUNK:
            continue
        if found:
            malformed("serialized root signature contains duplicate RTS0 chunks")
            return None
        found = True
        payload = data[offset + 8 : offset + 8 + chunk_size]
        if len(payload) < 24:
            malformed("serialized root signature RTS0 chunk is too small")
            return None
        (
            version,
            parameter_count,
            parameter_offset,
            static_sampler_count,
            static_sampler_offset,
            flags,
        ) = struct.unpack_from("<IIIIII", payload, 0)
        del static_sampler_offset
        # Only ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT (bit 0) is accepted.  Other
        # D3D12 root-signature flags are outside the common profile contract.
        if version not in (1, 2) or (flags & ~1) != 0 or static_sampler_count != 0:
            malformed("serialized root signature version/flags are unsupported")
            return None
        if flags_out is not None:
            flags_out.append(flags)
        if version_out is not None:
            version_out.append(version)
        if parameter_count > MAX_RECORD_COUNT:
            malformed("serialized root signature count exceeds the v1 limit")
            return None
        parameter_bytes = parameter_count * 12
        if (
            parameter_offset < 24
            or parameter_offset + parameter_bytes > len(payload)
        ):
            malformed("serialized root signature parameter range is invalid")
            return None
        parameter_rows: list[tuple[int, int, int, int, int]] = []
        range_rows: list[tuple[int, int, int, int, int]] = []
        for index in range(parameter_count):
            parameter_type, visibility, data_offset = struct.unpack_from(
                "<III", payload, parameter_offset + index * 12
            )
            if parameter_type == 1:
                if data_offset + 12 > len(payload):
                    malformed("root constants data is out of bounds")
                    return None
                slot, space, dwords = struct.unpack_from(
                    "<III", payload, data_offset
                )
                parameter_rows.append((1, visibility, slot, space, dwords))
            elif parameter_type == 0:
                if data_offset + 8 > len(payload):
                    malformed("descriptor table data is out of bounds")
                    return None
                range_count, ranges_offset = struct.unpack_from(
                    "<II", payload, data_offset
                )
                if (
                    range_count > MAX_RECORD_COUNT
                    or ranges_offset < 24
                ):
                    malformed("descriptor table range header is invalid")
                    return None
                start = len(range_rows)
                for range_index in range(range_count):
                    offset = (
                        ranges_offset
                        + range_index * 20
                    )
                    if offset + 20 > len(payload):
                        malformed("descriptor range is out of bounds")
                        return None
                    row = struct.unpack_from("<IIIII", payload, offset)
                    if row[0] > 3 or row[1] == 0:
                        malformed(
                            "serialized root signature descriptor range is invalid"
                        )
                        return None
                    range_rows.append(row)
                parameter_rows.append(
                    (0, visibility, start, range_count, 0)
                )
            else:
                malformed(
                    "serialized root signature parameter type is unsupported"
                )
                return None
        parameters = tuple(parameter_rows)
        ranges = tuple(range_rows)
    if not found:
        malformed("serialized root signature is missing the RTS0 chunk")
        return None
    return parameters, ranges


def _validate_root_signatures(
    root_signatures: Sequence[RootSignatureRecord],
    resources: Sequence[ResourceDescriptor],
    diagnostics: list[dict[str, Any]],
    *, raster_ownership=None, dormant_film_prepared=False,
) -> None:
    seen_ids: set[int] = set()
    resource_names = {(item.pass_family, item.name) for item in resources}
    for record in root_signatures:
        proved_raster = raster_ownership is not None and record.root_signature_id in raster_ownership.root_ids
        proved_versioned = proved_raster and record.convention in (
            f"{record.family}.v2", f"{record.family}.v3", f"{record.family}.v4", f"{record.family}.v5")
        proved_retained = proved_raster and record.family in nwp_retained.FAMILIES
        def error(code: str, message: str) -> None:
            diagnostics.append(
                package_diagnostic(code, message, section=SECTION_ROOT_SIGNATURES)
            )

        if record.root_signature_id <= 0:
            error(
                "package_root_signature_id",
                f"root signature id {record.root_signature_id} must be positive",
            )
        if record.root_signature_id in seen_ids:
            error(
                "package_root_signature_id",
                f"duplicate root signature id {record.root_signature_id}",
            )
        seen_ids.add(record.root_signature_id)
        if record.family not in PASS_FAMILY_BINDINGS:
            error(
                "package_pass_family_unknown",
                f"root signature {record.root_signature_id} uses unknown pass family "
                f"'{record.family}'",
            )
        elif not proved_versioned and record.convention != f"{record.family}.v1":
            error(
                "package_root_signature_convention",
                f"root signature {record.root_signature_id} convention "
                f"'{record.convention}' does not match '{record.family}.v1'",
            )
        if not record.blob:
            error("package_root_signature_malformed", "root signature blob is empty")
        elif len(record.blob) > MAX_BLOB_BYTES:
            error(
                "package_decode_limit",
                f"root signature {record.root_signature_id} blob is "
                f"{len(record.blob)} bytes, exceeding {MAX_BLOB_BYTES}",
            )
        else:
            flags_out: list[int] = []
            decoded = _decode_root_signature_blob(
                record.blob, diagnostics, flags_out
            )
            if decoded is not None:
                parameters, ranges = decoded
                expected_flags = (
                    1 if record.family.startswith("graphics.") else 0
                )
                if not flags_out or flags_out[0] != expected_flags:
                    error(
                        "package_root_signature_flags",
                        f"root signature {record.root_signature_id} serialized "
                        f"flags {flags_out[0] if flags_out else 'unavailable'} "
                        f"do not match the expected flags {expected_flags}",
                    )
                same_bindings = len(parameters) == len(record.bindings)
                used_parameters: set[int] = set()
                referenced_ranges: set[int] = set()
                for binding in record.bindings:
                    if (
                        not same_bindings
                        or binding.root_parameter >= len(parameters)
                    ):
                        same_bindings = False
                        break
                    used_parameters.add(binding.root_parameter)
                    parameter = parameters[binding.root_parameter]
                    if parameter[1] != 0:  # D3D12_SHADER_VISIBILITY_ALL
                        same_bindings = False
                        break
                    if binding.usage == "cbv":
                        if (
                            parameter[0] != 1
                            or parameter[2] != binding.slot
                            or parameter[3] != binding.space
                            or not 1 <= parameter[4] <= MAX_ROOT_SIGNATURE_DWORD_COST
                        ):
                            same_bindings = False
                            break
                    else:
                        expected_range_type = {
                            "srv": 0,
                            "uav": 1,
                            "sampler": 3,
                        }.get(binding.usage)
                        if expected_range_type is None:
                            same_bindings = False
                            break
                        if parameter[0] != 0 or parameter[3] != 1:
                            same_bindings = False
                            break
                        range_offset = parameter[2]
                        range_count = parameter[3]
                        if range_offset + range_count > len(ranges):
                            same_bindings = False
                            break
                        for range_index in range(
                            range_offset, range_offset + range_count
                        ):
                            referenced_ranges.add(range_index)
                            descriptor_range = ranges[range_index]
                            if (
                                descriptor_range[0] != expected_range_type
                                or descriptor_range[1] != 1
                                or descriptor_range[2] != binding.slot
                                or descriptor_range[3] != binding.space
                                or descriptor_range[4] != 0
                            ):
                                same_bindings = False
                                break
                        if not same_bindings:
                            break
                if (
                    used_parameters != set(range(len(parameters)))
                    or referenced_ranges != set(range(len(ranges)))
                ):
                    same_bindings = False
                if not same_bindings:
                    error(
                        "package_root_signature_blob_mismatch",
                        f"root signature {record.root_signature_id} serialized "
                        "signature does not match the record bindings",
                    )
                expected_cost = (
                    sum(
                        parameter[4]
                        for parameter in parameters
                        if parameter[0] == 1
                    )
                    + sum(1 for parameter in parameters if parameter[0] == 0)
                )
                if expected_cost != record.dword_cost:
                    error(
                        "package_root_signature_cost",
                        f"root signature {record.root_signature_id} records "
                        f"dword_cost {record.dword_cost}, serialized cost is "
                        f"{expected_cost}",
                    )
                if expected_cost > MAX_ROOT_SIGNATURE_DWORD_COST:
                    error(
                        "package_root_signature_cost",
                        f"root signature {record.root_signature_id} serialized "
                        f"cost {expected_cost} exceeds {MAX_ROOT_SIGNATURE_DWORD_COST}",
                    )
        if record.dword_cost > MAX_ROOT_SIGNATURE_DWORD_COST:
            error(
                "package_root_signature_cost",
                f"root signature dword cost {record.dword_cost} exceeds {MAX_ROOT_SIGNATURE_DWORD_COST}",
            )
        root_parameters: set[int] = set()
        binding_names: set[str] = set()
        contract = PASS_FAMILY_BINDINGS.get(record.family, {})
        for binding in record.bindings:
            if binding.name in binding_names:
                error(
                    "package_root_signature_duplicate_binding",
                    f"root signature {record.root_signature_id} contains duplicate "
                    f"binding name '{binding.name}'",
                )
            binding_names.add(binding.name)
            if binding.root_parameter in root_parameters:
                error(
                    "package_root_signature_root_parameter",
                    f"root signature {record.root_signature_id} reuses root parameter "
                    f"{binding.root_parameter} for multiple bindings",
                )
            root_parameters.add(binding.root_parameter)
            if proved_versioned:
                continue  # The schedule proof owns the versioned binding shape.
            if proved_retained:
                continue  # This closed root has already been checked against its uses.
            expected = contract.get(binding.name)
            if record.family == "compute.math_noise" and binding.name in ("film_current","film_previous"):
                expected = ("srv", 1 if binding.name=="film_current" else 2, 0)
            elif record.family=="compute.math_noise" and binding.name=="film_prepared":
                expected=("uav",1,0)
            if expected is not None:
                if (binding.usage, binding.slot, binding.space) != expected:
                    error(
                        "package_resource_binding_contract",
                        f"root signature binding '{binding.name}' does not obey the "
                        f"fixed {record.family} convention",
                    )
            elif record.family in PASS_FAMILY_BINDINGS:
                error(
                    "package_root_signature_binding",
                    f"root signature binding '{binding.name}' is not declared by the "
                    f"{record.family} pass-family contract",
                )
            if (dormant_film_prepared and record.root_signature_id == 1
                    and record.family == "compute.math_noise" and
                    (binding.name, binding.usage, binding.slot, binding.space, binding.root_parameter) ==
                    ("film_prepared", "uav", 1, 0, 3)):
                # The unchanged compositor signature retains its unused SDF
                # slot. Closed raster-only CFA1 bodies never bind or use it.
                continue
            nw06_family = (record.family.startswith(
                "compute.nw06."
            ) or record.family.startswith("graphics.nw06.")) and record.family not in _CLOSED_RASTER_FAMILIES
            if (record.family, binding.name) not in resource_names and not nw06_family and not proved_raster:
                error(
                    "package_root_signature_binding",
                    f"root signature binding '{binding.name}' has no matching resource descriptor",
                )
                continue
            matching = next(
                (
                    item
                    for item in resources
                    if item.pass_family == record.family
                    and item.name == binding.name
                ),
                None,
            )
            if matching is None and nw06_family:
                matching = next(
                    (
                        item
                        for item in resources
                        if item.name == binding.name
                        or (
                            binding.usage in {"srv", "uav"}
                            and item.usage in {"uav_srv"}
                        )
                    ),
                    None,
                )
            if matching is not None and (
                binding.usage,
                binding.slot,
                binding.space,
            ) != (
                matching.usage,
                matching.binding_slot,
                matching.binding_space,
            ) and not nw06_family and not proved_raster:
                error(
                    "package_root_signature_binding",
                    f"root signature binding '{binding.name}' does not match its "
                    "resource descriptor usage/slot/space",
                )
        if record.family in PASS_FAMILY_BINDINGS:
            bindings_by_name = {
                binding.name: binding for binding in record.bindings
            }
            required = [] if proved_raster else [("params", 0)]
            if not (
                record.family.startswith("compute.nw06.")
                or record.family.startswith("graphics.nw06.")
            ):
                required.append(("output", 1))
            for required_name, expected_root_parameter in required:
                binding = bindings_by_name.get(required_name)
                if binding is None:
                    error(
                        "package_root_signature_binding",
                        f"root signature {record.root_signature_id} is missing the "
                        f"required '{required_name}' binding",
                    )
                elif binding.root_parameter != expected_root_parameter:
                    error(
                        "package_root_signature_root_parameter",
                        f"root signature binding '{required_name}' must use root "
                        f"parameter {expected_root_parameter}, got "
                        f"{binding.root_parameter}",
                    )


def _validate_shaders(
    shaders: Sequence[ShaderRecord],
    root_signatures: Sequence[RootSignatureRecord],
    diagnostics: list[dict[str, Any]],
    *,
    require_dxil_validator: bool = False,
    neutral_chunk_ranges_verified: bool = False,
) -> None:
    if require_dxil_validator and validate_dxil_container is None:
        diagnostics.append(package_diagnostic(
            "package_dxil_validator_unavailable",
            "neutral frame color resolve requires the DXIL structure/stage validator",
            section=SECTION_SHADERS,
        ))
    seen_ids: set[int] = set()
    root_ids = {record.root_signature_id for record in root_signatures}
    root_families = {
        record.root_signature_id: record.family for record in root_signatures
    }
    for shader in shaders:
        def error(code: str, message: str) -> None:
            diagnostics.append(
                package_diagnostic(code, message, section=SECTION_SHADERS)
            )

        if shader.shader_id <= 0:
            error("package_shader_id", f"shader id {shader.shader_id} must be positive")
        if shader.shader_id in seen_ids:
            error(
                "package_shader_id",
                f"duplicate shader id {shader.shader_id}",
            )
        seen_ids.add(shader.shader_id)
        if not shader.entry_point:
            error("package_shader_malformed", f"shader {shader.shader_id} has no entry point")
        elif not all(
            (ch.isalnum() or ch == "_") for ch in shader.entry_point
        ) or shader.entry_point[0].isdigit():
            error(
                "package_shader_malformed",
                f"shader {shader.shader_id} entry point '{shader.entry_point}' is not an identifier",
            )
        if shader.target not in KNOWN_SHADER_TARGETS:
            error(
                "package_shader_target_unknown",
                f"shader {shader.shader_id} target '{shader.target}' is unknown",
            )
        if shader.root_signature_id not in root_ids:
            error(
                "package_shader_root_signature",
                f"shader {shader.shader_id} references missing root signature {shader.root_signature_id}",
            )
        if not shader.family:
            error("package_shader_malformed", f"shader {shader.shader_id} has no pass family")
        elif shader.family not in PASS_FAMILY_BINDINGS:
            error(
                "package_pass_family_unknown",
                f"shader {shader.shader_id} uses unknown pass family '{shader.family}'",
            )
        if (
            shader.root_signature_id in root_families
            and shader.family != root_families[shader.root_signature_id]
        ):
            error(
                "package_shader_root_signature",
                f"shader {shader.shader_id} pass family '{shader.family}' does not "
                f"match root signature family '{root_families[shader.root_signature_id]}'",
            )
        for label, value in (
            ("thread_group_x", shader.thread_group_x),
            ("thread_group_y", shader.thread_group_y),
            ("thread_group_z", shader.thread_group_z),
        ):
            if value <= 0 or value > MAX_COMPUTE_THREADS_PER_GROUP:
                error(
                    "package_shader_dimensions",
                    f"shader {shader.shader_id} {label} {value} is out of range",
                )
        total_threads = (
            shader.thread_group_x * shader.thread_group_y * shader.thread_group_z
        )
        if total_threads > MAX_COMPUTE_THREADS_PER_GROUP:
            error(
                "package_shader_dimensions",
                f"shader {shader.shader_id} thread group has {total_threads} threads "
                f"(limit {MAX_COMPUTE_THREADS_PER_GROUP})",
            )
        if not shader.blob:
            error("package_shader_malformed", f"shader {shader.shader_id} blob is empty")
            continue
        if len(shader.blob) > MAX_BLOB_BYTES:
            error(
                "package_decode_limit",
                f"shader {shader.shader_id} blob is {len(shader.blob)} bytes, "
                f"exceeding {MAX_BLOB_BYTES}",
            )
            continue
        if require_dxil_validator and not neutral_chunk_ranges_verified:
            # Successful neutral ownership already checked every shader. If
            # ownership failed, do not hand an unproved part stream to the
            # stock helper, which copies each listed part and joins them.
            try:
                frame_color.neutral_shader_chunk_ranges(shader.blob)
            except frame_color.ResolveError as exc:
                error("package_shader_payload_invalid",
                      f"shader {shader.shader_id} DXIL payload is invalid: {exc}")
                continue
        if validate_dxil_container is not None:
            try:
                info = validate_dxil_container(shader.blob, allow_test_container=True)
            except Exception as exc:
                error(
                    "package_shader_payload_invalid",
                    f"shader {shader.shader_id} DXIL payload is invalid: {exc}",
                )
                continue
            if info.get("shader_model") != shader.target:
                error(
                    "package_shader_target_mismatch",
                    f"shader {shader.shader_id} declares target '{shader.target}' but DXIL "
                    f"contains '{info.get('shader_model')}'",
                )


def _validate_cross_references(
    capability: CapabilityRecord,
    initialization: Sequence[Instruction],
    frame: Sequence[Instruction],
    shaders: Sequence[ShaderRecord],
    parameters: Sequence[ParameterRecord],
    diagnostics: list[dict[str, Any]],
) -> None:
    actual_init = sorted({instruction.opcode for instruction in initialization})
    actual_frame = sorted({instruction.opcode for instruction in frame})
    if tuple(capability.required_init_instructions) != tuple(actual_init):
        diagnostics.append(
            package_diagnostic(
                "package_capability_instruction_mismatch",
                "CAP required_init_instructions "
                f"{list(capability.required_init_instructions)} do not match emitted "
                f"{actual_init}",
                section=SECTION_CAPABILITY,
            )
        )
    if tuple(capability.required_frame_instructions) != tuple(actual_frame):
        diagnostics.append(
            package_diagnostic(
                "package_capability_instruction_mismatch",
                "CAP required_frame_instructions "
                f"{list(capability.required_frame_instructions)} do not match emitted "
                f"{actual_frame}",
                section=SECTION_CAPABILITY,
            )
        )
    targets = sorted({shader.target for shader in shaders})
    if tuple(capability.emitted_shader_targets) != tuple(targets):
        diagnostics.append(
            package_diagnostic(
                "package_capability_shader_target_mismatch",
                "CAP emitted_shader_targets "
                f"{list(capability.emitted_shader_targets)} do not match emitted {targets}",
                section=SECTION_CAPABILITY,
            )
        )

    pipeline_shaders = {
        instruction.operands[0].value
        for instruction in initialization
        if instruction.opcode == "init.create_pipeline"
        and instruction.operands
        and instruction.operands[0].type == "shader_ref"
    }
    for instruction in initialization:
        if (
            instruction.opcode in {"init.create_graphics_pipeline", "init.create_graphics_pipeline_state"}
            and len(instruction.operands) >= 2
        ):
            pipeline_shaders.update(
                operand.value
                for operand in instruction.operands[:2]
                if operand.type == "shader_ref"
            )
    dispatched_shaders = {
        (
            instruction.operands[-1].value
            if instruction.opcode == "frame.dispatch"
            else instruction.operands[3].value
        )
        for instruction in frame
        if instruction.opcode in {"frame.dispatch", "frame.simulation_step"}
        and instruction.operands
        and (
            instruction.operands[-1].type == "shader_ref"
            if instruction.opcode == "frame.dispatch"
            else instruction.operands[3].type == "shader_ref"
        )
    }
    init_dispatched_shaders = {
        instruction.operands[-1].value
        for instruction in initialization
        if instruction.opcode == "init.dispatch"
        and instruction.operands
        and instruction.operands[-1].type == "shader_ref"
    }
    # One optional film guide is dispatched by PackagePlayer with independent
    # vendor temporal state, never by the authored frame instruction stream.
    prefix = "nw17.reconstruction."
    reconstruction = [p for p in parameters if p.name.startswith(prefix)]
    guides = [s for s in shaders if s.entry_point == "FilmGuides"]
    guide_id = None
    if reconstruction or guides:
        fields = {"version", "mode", "width", "height", "tone_enabled", "exposure", "gamma"}
        valid = (
            len(reconstruction) == len(fields)
            and {p.name[len(prefix):] for p in reconstruction} == fields
            and all(p.type == "uint" and p.phase == "initialization"
                    and p.component_count == 1 and len(p.value) == 4 for p in reconstruction)
            and len(guides) == 1
            and any(p.type == "film_scene_v1" for p in parameters)
            and any(s.entry_point == "FilmPrepare" and s.root_signature_id == 1
                    and s.shader_id in pipeline_shaders and s.shader_id in dispatched_shaders
                    for s in shaders)
        )
        if valid:
            s = guides[0]
            if (s.target, s.family, s.root_signature_id, s.thread_group_x,
                    s.thread_group_y, s.thread_group_z, s.flags) == ("cs_6_0", "compute.math_noise", 1, 8, 8, 1, 0) and (
                    s.shader_id not in pipeline_shaders
                    and s.shader_id not in dispatched_shaders
                    and s.shader_id not in init_dispatched_shaders):
                guide_id = s.shader_id
        if guide_id is None:
            diagnostics.append(package_diagnostic(
                "package_reconstruction_guide", "invalid player-owned film reconstruction guide",
                section=SECTION_FRAME,
            ))
    for shader in shaders:
        if shader.shader_id == guide_id:
            continue
        if shader.shader_id not in pipeline_shaders:
            diagnostics.append(
                package_diagnostic(
                    "package_shader_unreferenced",
                    f"shader {shader.shader_id} has no init.create_pipeline instruction",
                    section=SECTION_INITIALIZATION,
                )
            )
        if (
            shader.target == "cs_6_0"
            and shader.shader_id not in dispatched_shaders
            and shader.shader_id not in init_dispatched_shaders
        ):
            diagnostics.append(
                package_diagnostic(
                    "package_shader_unreferenced",
                    f"shader {shader.shader_id} has no frame.dispatch instruction",
                    section=SECTION_FRAME,
                )
            )


SAMPLED_SCENE_HISTORY_TYPE = "nw.feedback.scene_image.v1"


# Whole-film composition remains an ordinary NWP with one set of resources and
# PSOs. One prepared UAV serves mutually exclusive, stateless blocks.
# As with NFS, this validates data and commands; DXIL itself is not a sandbox.
_MAX_FILM_TICK = 0xFFFFFFFE
_FILM_CUE = "frame.select_cue"
_FILM_GLOBAL_CLOCK = "frame.global_clock"
_FILM_ATLAS_HEADER = struct.Struct("<7I")
_FILM_ATLAS_ROW = struct.Struct("<7I2fI")


def _film_overlay_clock(blob):
    if not _FILM_ATLAS_HEADER.size <= len(blob) <= MAX_BLOB_BYTES or len(blob) % 4:
        return None
    magic, count, score_end, end, coda, width, height = _FILM_ATLAS_HEADER.unpack_from(blob)
    observer = ((width, height) == _CUE_OBSERVER_EXTENT and count == 0 and score_end == end
                and len(blob) == _FILM_ATLAS_HEADER.size)
    if (magic != 0x31414643 or coda != count
            or not 0 < score_end <= end <= _MAX_FILM_TICK
            or not (observer or (width, height) in _CUE_EXTENTS)):
        return None
    # The legacy coda row exists only when presentation outlasts the score.
    rows = count + (end > score_end)
    cursor = _FILM_ATLAS_HEADER.size + rows * _FILM_ATLAS_ROW.size
    if cursor > len(blob):
        return None
    unshared = cursor
    allow_alias = width > 1920 and end == score_end
    allocated = {}
    aliased = False
    for index in range(rows):
        begin, stop, x, y, w, h, word, fade_in, fade_out, reserved = _FILM_ATLAS_ROW.unpack_from(
            blob, _FILM_ATLAS_HEADER.size + index * _FILM_ATLAS_ROW.size)
        if (not 0 < w <= width or not 0 < h <= height or x > width - w or y > height - h
                or reserved or not 0 <= fade_in <= fade_out <= 1):
            return None
        if index == coda:
            if (begin, stop, fade_in, fade_out) != (score_end, end, 0, 1):
                return None
        elif not begin < stop <= score_end:
            return None
        unshared += (w * h + 3) & ~3
        offset = word * 4
        if offset != cursor:
            # Only a complete, earlier physical allocation of the same shape
            # may be shared. This never grants access to metadata or padding.
            if not allow_alias or allocated.get(offset) != (w, h):
                return None
            aliased = True
            continue
        stop_mask = cursor + w * h
        cursor = (stop_mask + 3) & ~3
        if cursor > len(blob) or any(blob[stop_mask:cursor]):
            return None
        if allow_alias:
            allocated[offset] = (w, h)
    return ((score_end, end, width, height)
            if cursor == len(blob) and (not aliased or unshared > MAX_BLOB_BYTES) else None)


def _validate_cue_film(package, scene_tables, diagnostics, *, raster_ownership=None):
    import film_glare_wire as glare_wire
    from film_quad_wire import SCENE_VERSION as FRACTURE_VERSION
    from film_ribbon_wire import SCENE_VERSION as RIBBON_VERSION
    from film_scene_table import SHOT, prepared_layout_from_blob, refit_groups_from_blob, particle_groups_from_blob
    from film_surface_screen import entry_groups, known_sequence, scratch_bytes

    def fail():
        diagnostics.append(package_diagnostic("package_film_cue_schedule",
            "cue film is not an exact bounded Common scene, overlay and audio schedule",
            section=SECTION_FRAME))

    def instruction(opcode, *args):
        return Instruction(opcode, tuple(InstructionOperand(kind, value) for kind, value in args))

    def table(index, resource):
        return instruction("frame.set_descriptor_table", ("u32", index), ("string", "cbv_srv_uav"),
                           ("resource_ref", resource))

    def barrier(resource):
        return instruction("frame.barrier", ("u32", 4), ("resource_ref", resource))

    def ref(op, kind, value):
        return instruction(op, (kind, value))

    resources = {r.resource_id:r for r in package.resources
                 if raster_ownership is None or r.resource_id not in raster_ownership.resource_ids}
    shaders = {s.shader_id:s for s in package.shaders
               if raster_ownership is None or s.shader_id not in raster_ownership.shader_ids}
    cue_roots = [r for r in package.root_signatures
                 if raster_ownership is None or r.root_signature_id not in raster_ownership.root_ids]
    raster_spans = dict(raster_ownership.body_spans) if raster_ownership else {}
    cue_parameters = [p for p in package.parameters if raster_ownership is None or p.type not in {"raster_parts_v2", "raster_parts_v3", "raster_parts_v4", "raster_parts_v5", "raster_parts_v6", "raster_parts_v7", "raster_parts_v8", nwp_raster_grouped.STENCIL_TYPE, nwp_raster_mesh_topology.TYPE, *nwp_raster_cage.TYPES, *nwp_retained.ALL_RECIPE_TYPES, nwp_retained.PROTOTYPE_TYPE, *nwp_retained.SHELL_IMAGE_TYPES, nwp_retained.spatial.TYPE, *nwp_retained.TYPES}]
    params = {p.name:p for p in cue_parameters}
    if len({p.name for p in package.parameters}) != len(package.parameters):
        fail(); return

    def dimension(name, value):
        p = params.get(name)
        return (p is not None and p.type == "uint" and p.phase == "initialization"
                and p.component_count == 1 and p.value == struct.pack("<I", value))

    def resource(rid, name, usage, slot, fmt, size=None):
        r = resources.get(rid)
        return (r is not None and
                (r.name,r.kind,r.usage,r.binding_slot,r.binding_space,r.format,r.pass_family,r.flags) ==
                (name,"buffer",usage,slot,0,fmt,"compute.math_noise",0)
                and (size is None or r.size_bytes == size))

    atlas = params.get("nw.buffer.init.8")
    clock = _film_overlay_clock(atlas.value) if atlas is not None and atlas.type == "film_overlay_v1" else None
    seq = tuple(package.frame)
    starts = [i for i,op in enumerate(seq) if op.opcode == _FILM_CUE]
    time = params.get("time")
    if clock is None:
        fail(); return
    width, height = clock[2:]
    observer = (width, height) == _CUE_OBSERVER_EXTENT
    extended = width > 1920
    glare_param=params.get(glare_wire.PARAMETER)
    glare=None
    glare_roles={}
    for shader in shaders.values():
        if shader.entry_point.startswith("FilmGlare"):
            if shader.entry_point in glare_roles:
                fail(); return
            glare_roles[shader.entry_point]=shader.shader_id
    if glare_param is not None:
        glare=glare_wire.read(glare_param.value)
        if (glare is None or observer or not glare.active_in(0,clock[0])
                or (glare_param.parameter_id,glare_param.type,glare_param.phase,glare_param.component_count)
                != (glare_wire.RESOURCE,glare_wire.TYPE,"initialization",glare_wire.HEADER.size//4)
                or not resource(glare_wire.RESOURCE,"input","srv",0,"DXGI_FORMAT_R32_UINT",glare_wire.HEADER.size)
                or set(glare_roles)!=set(glare_wire.STAGES)):
            fail(); return
    elif glare_roles:
        fail(); return
    if ((extended and (clock[1] != clock[0] or not _advertises_cue_buffers(package.capability))) or len(starts) < 1 + (clock[1] > clock[0])
            or (observer and len(starts) != 1)
            or starts[0] != 0 or (not scene_tables and raster_ownership is None) or package.history or package.release_checkpoints
            or (raster_ownership is not None and ((width, height) not in _CUE_EXTENTS
                or any((bank.width, bank.height) != (width, height) for bank in raster_ownership.banks)))
            or package.capability.profile_id != COMMON_PROFILE_ID
            or len(cue_roots) != 1 or cue_roots[0].root_signature_id != 1
            or len(params) != 5 + len(scene_tables) + int(glare is not None)
            or time is None or (time.parameter_id,time.type,time.phase,time.component_count,time.value) != (1,"uint","frame",1,bytes(4))
            or not dimension("nw05.present.width",width) or not dimension("nw05.present.height",height)
            or not dimension("nw13.film.duration_ticks",clock[1])
            or package.audio_song is None or len(package.audio_song) < 16
            or struct.unpack_from("<Q",package.audio_song,8)[0] != clock[0]
            or not resource(1,"params","cbv",0,"DXGI_FORMAT_R32G32B32A32_FLOAT",64)
            or not resource(2,"output","uav",0,"DXGI_FORMAT_R32_UINT",16*width*height)
            or (bool(scene_tables) and not resource(7,"film_prepared","uav",1,"DXGI_FORMAT_R32_UINT"))
            or not resource(8,"input","srv",0,"DXGI_FORMAT_R32_UINT",len(atlas.value))):
        fail(); return

    scene_by_resource = {}
    prefix = "nw.buffer.init."
    for p in scene_tables:
        suffix = p.name.removeprefix(prefix)
        if (p.name != prefix+suffix or not suffix.isascii() or not suffix.isdecimal() or len(suffix) > 10
                or not 16 <= (rid := int(suffix)) <= 0xFFFFFFFF or str(rid) != suffix
                or rid in scene_by_resource or not resource(rid,"input","srv",0,"DXGI_FORMAT_R32_UINT",len(p.value))):
            fail(); return
        scene_by_resource[rid] = p.value
    glare_ids={glare_wire.RESOURCE} if glare is not None else set()
    if set(resources) != {1,2,8,*scene_by_resource,*((7,) if scene_tables else ()),*glare_ids}:
        fail(); return

    # All other GPU resources are one 64-byte CB plus distinct immutable
    # subspans of the bounded PARM section (one upload per resource).
    if parameter_section_bytes(package.parameters) > section_byte_limit(SECTION_PARAMETERS, package.version_minor):
        fail(); return

    created, uploaded, pipelines = set(), set(), set()
    upload_ids = {1,8,*scene_by_resource,*glare_ids}
    root = ref("frame.set_root_signature", "root_signature_ref", 1)
    end_op = ref("frame.present", "resource_ref", 2)
    root_ready = False
    for init_index, op in enumerate(package.initialization):
        if raster_ownership is not None and init_index in raster_ownership.init_indices:
            continue
        a = op.operands
        if op == ref("init.create_root_signature", "root_signature_ref", 1) and not root_ready:
            root_ready = True
        elif (len(a) == 1 and a[0].type == "resource_ref" and a[0].value in resources
              and op.opcode == "init.create_resource" and a[0].value not in created):
            created.add(a[0].value)
        elif (len(a) == 1 and a[0].type == "resource_ref" and a[0].value in created
              and op.opcode == "init.upload_resource" and a[0].value in upload_ids
              and a[0].value not in uploaded):
            uploaded.add(a[0].value)
        elif (op.opcode == "init.create_pipeline" and root_ready and len(a) == 2
              and a[0].type == "shader_ref" and a[0].value in shaders and a[0].value not in pipelines
              and (a[1].type,a[1].value) == ("root_signature_ref",1)):
            pipelines.add(a[0].value)
        else:
            fail(); return
    if not root_ready or created != set(resources) or uploaded != upload_ids or pipelines != set(shaders):
        fail(); return

    def shader_at(op, groups=None):
        if (op.opcode != "frame.dispatch" or tuple(a.type for a in op.operands) != ("u32","u32","u32","shader_ref")
                or (groups is not None and tuple(a.value for a in op.operands[:3]) != groups)):
            return None
        shader = shaders.get(op.operands[3].value)
        if (shader is None or (shader.target, shader.family, shader.root_signature_id,
                shader.thread_group_x, shader.thread_group_y, shader.thread_group_z, shader.flags) !=
                ("cs_6_0","compute.math_noise",1,8,8,1,0)):
            return None
        return shader

    timeline = instruction("frame.set_timeline", ("u32",1), ("u64",0))
    def constants(n):
        return instruction("frame.set_root_constants", ("u32",0), ("resource_ref",1), ("u32",n))

    full = ((width+7)//8,(height+7)//8,1)
    has_coda = clock[1] > clock[0]
    cursor = 0
    scratch = glare_wire.scratch_bytes(width,height) if glare is not None else 0
    if scratch>MAX_BUFFER_BYTES:
        fail(); return
    used_scenes = set()
    overlay_shader = None
    for i, (start, stop) in enumerate(zip(starts,(*starts[1:],len(seq)),strict=True)):
        block = seq[start+1:stop]
        args = seq[start].operands
        last = i + 1 == len(starts)
        if (tuple(a.type for a in args) != ("u32","u32","u32") or len(block) < 8):
            fail(); return
        begin, end, local = (a.value for a in args)
        if (begin != cursor or (observer and local != 0) or not begin < end <= _MAX_FILM_TICK
                or not 0 <= local <= _MAX_FILM_TICK - (end-begin)):
            fail(); return
        cursor = end
        glare_active=glare is not None and begin<clock[0] and glare.active_in(begin,end)
        if glare_active and start + 1 in raster_spans:
            fail(); return
        title_count=4 if glare_active else 8
        overlay = block[-title_count:]
        shader = shader_at(overlay[-2], full)
        title_start=(table(2,8),barrier(2))
        if not glare_active:
            title_start=(instruction(_FILM_GLOBAL_CLOCK),root,constants(4),table(1,2),*title_start)
        if (overlay[:-2] != title_start
                or overlay[-1] != end_op or shader is None or shader.entry_point != "FilmCompose"
                or (overlay_shader is not None and overlay_shader != shader.shader_id)):
            fail(); return
        overlay_shader = shader.shader_id
        body = block[:-title_count]
        if last and has_coda:
            if body != (timeline,) or (begin,end,local) != (*clock[:2],0):
                fail(); return
            continue
        if glare_active:
            count=glare_wire.FRAME_COMMANDS
            if len(body)<count or body[-count:-count+glare_wire.PREFIX_COMMANDS]!=(instruction(_FILM_GLOBAL_CLOCK),root,constants(4),
                    table(1,2),table(2,glare_wire.RESOURCE),table(3,7),barrier(2),barrier(7)):
                fail(); return
            stages=body[-count+glare_wire.PREFIX_COMMANDS:]
            for index,name in enumerate(glare_wire.STAGES):
                selected=shader_at(stages[2*index],glare_wire.groups(index,width,height))
                if (selected is None or selected.shader_id!=glare_roles[name]
                        or (index and stages[2*index-1]!=barrier(7))):
                    fail(); return
            body=body[:-count]
        if end > clock[0] or len(body) < 12:
            fail(); return
        if start + 1 in raster_spans:
            if raster_spans[start + 1] != stop - 8:
                fail(); return
            continue
        binding = body[4]
        rid = binding.operands[-1].value if len(binding.operands) == 3 else None
        blob = scene_by_resource.get(rid)
        first = (timeline,root,constants(4),table(1,2))
        if blob is None or body[:4] != first or body[4:7] != (table(2,rid),table(3,7),barrier(7)):
            fail(); return
        # The NFS parser independently validated these spans. Still check
        # before reading the final camera-shot endpoint from a raw package.
        if len(blob) < 120:
            fail(); return
        shot_base, shot_count = struct.unpack_from("<II",blob,80)
        if not shot_count or shot_base+shot_count*SHOT.size > len(blob):
            fail(); return
        duration, = struct.unpack_from("<I",blob,shot_base+(shot_count-1)*SHOT.size+4)
        if local + (end-begin) > duration:
            fail(); return
        used_scenes.add(rid)
        prep, refit, third = (shader_at(body[j]) for j in (7,9,11))
        if (prep is None or prep.entry_point!="FilmPrepare" or refit is None or refit.entry_point!="FilmRefit"
                or third is None or body[8]!=barrier(7) or body[10]!=barrier(7)):
            fail(); return
        particles = third.entry_point == "FilmParticles"
        try:
            needed, prepare_groups = prepared_layout_from_blob(blob,False,refit=True,particles=particles)
            refit_groups = refit_groups_from_blob(blob,False)
            particle_groups = particle_groups_from_blob(blob,False) if particles else None
        except ValueError:
            fail(); return
        # Only the screen-dependent suffix may lift the ordinary UAV ceiling.
        if needed > MAX_BUFFER_BYTES:
            fail(); return
        if shader_at(body[7],prepare_groups) is None or shader_at(body[9],refit_groups) is None:
            fail(); return
        mesh_at = 11
        if particles:
            if (particle_groups is None or shader_at(body[11],particle_groups) is None
                    or len(body) < 14 or body[12]!=barrier(7)):
                fail(); return
            mesh_at = 13
        mesh = shader_at(body[mesh_at],full)
        post = body[mesh_at+1:]
        ordered = struct.unpack_from("<I",blob,4)[0] in (FRACTURE_VERSION,RIBBON_VERSION)
        if mesh is None or mesh.entry_point != "CSMain" or len(post) % 3 or ((particles or ordered) and post):
            fail(); return
        entries = []
        for j in range(0,len(post),3):
            s = shader_at(post[j+2])
            if s is None or post[j:j+2] not in ((barrier(2),barrier(7)),(barrier(7),barrier(2))):
                fail(); return
            entries.append(s.entry_point)
        if entries:
            try:
                needed += scratch_bytes(width,height,known_sequence(tuple(entries)))
                for j, entry in enumerate(entries):
                    if shader_at(post[3*j+2],entry_groups(entry,width,height)) is None:
                        fail(); return
            except ValueError:
                fail(); return
        scratch = max(scratch,needed)
    if (cursor != clock[1] or used_scenes != set(scene_by_resource)
            or (bool(scene_tables) and resources[7].size_bytes != scratch)):
        fail(); return
    return extended


def _native_uhd_program(package: NwpPackage) -> bool:
    """Prove the two completed native NFS1 ABIs, never a shader-only intermediate."""
    if not _advertises_native_uhd_buffers(package.capability) or not package.flags & 1:
        return False
    import film_scene_table as scene
    family = "compute.math_noise"
    sampled = bool(package.history)
    if len({p.name for p in package.parameters}) != len(package.parameters):
        return False
    def parameter(name, value, *, identifier=None, phase="initialization"):
        rows = [p for p in package.parameters if p.name == name]
        return (len(rows) == 1 and rows[0] == ParameterRecord(
            rows[0].parameter_id if identifier is None else identifier, name, "uint", phase, 1,
            struct.pack("<I", value)))
    if (not parameter("time", 0, identifier=1, phase="frame")
            or not parameter("nw05.present.width", 3840) or not parameter("nw05.present.height", 2160)):
        return False
    tables = [p for p in package.parameters if p.type == "film_scene_v1"]
    if (len(tables) != 1 or tables[0].name != "nw.buffer.init.6" or tables[0].phase != "initialization"
            or tables[0].component_count * 4 != len(tables[0].value) or not scene.validate(tables[0].value)):
        return False
    raw = tables[0].value
    if len(raw) < 120:
        return False
    shot_base, shot_count = struct.unpack_from("<II", raw, 80)
    if not shot_count or shot_base + shot_count * scene.SHOT.size > len(raw):
        return False
    duration, = struct.unpack_from("<I", raw, shot_base + (shot_count-1) * scene.SHOT.size + 4)
    if not 1 <= duration <= 0xfffffffe or (sampled and not parameter("nw13.film.duration_ticks", duration)):
        return False
    particles = struct.unpack_from("<I", raw, 68)[0] > 0
    try:
        prepared_bytes, groups = scene.prepared_layout_from_blob(raw, sampled, refit=True, particles=particles)
        refit = scene.refit_groups_from_blob(raw, sampled)
        particle = scene.particle_groups_from_blob(raw, sampled) if particles else None
    except ValueError:
        return False
    if not 0 < prepared_bytes <= MAX_BUFFER_BYTES or any(not 1 <= n <= 65535 for n in (*groups, *refit, *(particle or ()))):
        return False
    def buffer(identifier, name, usage, size, slot=0, fmt="DXGI_FORMAT_R32_UINT"):
        return ResourceDescriptor(identifier, name, "buffer", fmt, usage, family,
                                  binding_slot=slot, size_bytes=size)
    resources = [buffer(1, "params", "cbv", 64 if sampled else 256, fmt="DXGI_FORMAT_R32G32B32A32_FLOAT"),
                 buffer(2, "output", "uav", NATIVE_UHD_SURFACE_BYTES)]
    if sampled:
        resources.extend((buffer(3, "film_previous", "srv", NATIVE_UHD_SURFACE_BYTES, 2),
                          buffer(4, "film_current", "srv", NATIVE_UHD_SURFACE_BYTES, 1),
                          buffer(5, "output", "uav", NATIVE_UHD_SURFACE_BYTES, fmt="DXGI_FORMAT_R32G32B32A32_FLOAT")))
    resources.extend((buffer(6, "input", "srv", len(raw)), buffer(7, "film_prepared", "uav", prepared_bytes, 1)))
    if list(package.resources) != resources:
        return False
    base = (RootBinding("params", "cbv", 0, 0, 0), RootBinding("output", "uav", 0, 0, 1),
            RootBinding("input", "srv", 0, 0, 2), RootBinding("film_prepared", "uav", 1, 0, 3))
    def root(identifier, bindings):
        return RootSignatureRecord(identifier, family, "compute.math_noise.v1", 1 + 2*len(bindings),
                                   make_root_signature_blob(family, bindings), bindings)
    # Preserve the existing compiler's versioned 7/9-DWORD ABI records.
    roots = [replace(root(1, base), dword_cost=7)]
    if sampled:
        feedback = base[:3] + (RootBinding("film_current", "srv", 1, 0, 3),
                              RootBinding("film_previous", "srv", 2, 0, 4),
                              RootBinding("film_prepared", "uav", 1, 0, 5))
        roots.append(replace(root(2, feedback), dword_cost=9))
    if list(package.root_signatures) != roots:
        return False
    entries = (["FilmSample", "FilmFeedback"] if sampled else ["CSMain"]) + ["FilmPrepare", "FilmRefit"]
    if particles:
        entries.append("FilmParticles")
    if len(package.shaders) != len(entries):
        return False
    for identifier, (shader, entry) in enumerate(zip(package.shaders, entries), 1):
        if shader != ShaderRecord(identifier, entry, "cs_6_0", shader.blob,
                                  2 if sampled and identifier == 2 else 1, family, 8, 8, 1):
            return False
    def ins(code, *args):
        return Instruction(code, tuple(InstructionOperand(k, v) for k, v in args))
    create = [ins("init.create_resource", ("resource_ref", r.resource_id)) for r in resources]
    create += [ins("init.create_root_signature", ("root_signature_ref", r.root_signature_id)) for r in roots]
    create.append(ins("init.upload_resource", ("resource_ref", 1)))
    upload_scene = ins("init.upload_resource", ("resource_ref", 6))
    if not sampled:
        create.append(upload_scene)
    create += [ins("init.create_pipeline", ("shader_ref", s.shader_id), ("root_signature_ref", s.root_signature_id))
               for s in package.shaders]
    if sampled:
        create.append(upload_scene)
    if list(package.initialization) != create:
        return False
    if sampled:
        if len(package.history) != 1 or package.release_checkpoints:
            return False
        h = package.history[0]
        if (h.state_id != 1 or not h.node_id or h.operator_id != "nw.feedback.scene_image"
                or h.state_type != SAMPLED_SCENE_HISTORY_TYPE or h.initial_value != "rebuild-previous-sample"
                or h.reset_policy != "on-seek" or h.step_rate_hz != 120 or h.frames_in_flight != 2
                or h.values_per_element != 4 or h.element_count != 3840*2160
                or h.current_resource_id != 2 or h.previous_resource_id != 3 or h.initial_state or h.flags):
            return False
        frame = sampled_scene_frame(3840, 2160, 1, 1, scene_table=True, prepared_groups=groups,
                                    refit_groups=refit, particle_groups=particle)
    else:
        if package.release_checkpoints:
            return False
        table = lambda index, resource: ins("frame.set_descriptor_table", ("u32", index),
                                           ("string", "cbv_srv_uav"), ("resource_ref", resource))
        barrier = ins("frame.barrier", ("u32", 4), ("resource_ref", 2))
        frame = (ins("frame.set_timeline", ("u32", 1), ("u64", 0)),
                 ins("frame.set_root_signature", ("root_signature_ref", 1)),
                 ins("frame.set_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 4)),
                 table(1, 2), table(2, 6),
                 *prepared_scene_commands(groups, 2, refit_groups=refit, particle_groups=particle),
                 barrier, ins("frame.dispatch", ("u32", 480), ("u32", 270), ("u32", 1), ("shader_ref", 1)),
                 barrier, ins("frame.present", ("resource_ref", 2)))
    return tuple(package.frame) == tuple(frame)



def _retained_v12_uhd_program(package, ownership):
    if (ownership is None or not _advertises_native_uhd_buffers(package.capability)
            or len(ownership.banks)!=1):
        return False
    bank=ownership.banks[0]
    return (bank.version==12 and (bank.width,bank.height)==NATIVE_UHD_EXTENT
            and package.frame[-2].opcode=="frame.dispatch"
            and all(r.size_bytes<=MAX_BUFFER_BYTES or
                    (r.resource_id==2 and r.name=="output" and r.size_bytes==NATIVE_UHD_SURFACE_BYTES)
                    for r in package.resources))

def validate_package_model(package: NwpPackage) -> list[dict[str, Any]]:
    """Validate a package model and return package-validation diagnostics."""
    diagnostics: list[dict[str, Any]] = []
    if package.flags & ~SUPPORTED_PACKAGE_FLAGS:
        diagnostics.append(package_diagnostic("package_header_flags", "unsupported package header flags", offset=16))
    if package.audio_song is not None:
        import audio_song
        try:
            audio_song.decode_song(package.audio_song)
        except ValueError as exc:
            diagnostics.append(package_diagnostic("package_audio_invalid", str(exc), section=SECTION_AUDIO))
    elif package.flags & AUDIO_EXTENSION_FLAG:
        diagnostics.append(package_diagnostic("package_audio_invalid", "audio flag without payload", section=SECTION_AUDIO))
    cue_film = any(op.opcode == "frame.select_cue" for op in package.frame)
    raster_ownership = retained_ownership = None
    resolve_owned = False
    resolve_family = frame_color.present(package)
    if resolve_family:
        try:
            raster_ownership = frame_color.parse_neutral_package(package)
            resolve_owned = True
        except (frame_color.ResolveError, IndexError, KeyError, TypeError, ValueError) as exc:
            diagnostics.append(package_diagnostic("package_frame_color_resolve", str(exc), section=SECTION_FRAME))
    else:
        if nwp_retained.present(package):
            try:
                retained_ownership = nwp_retained.parse_ownership(package)
            except (nwp_raster.RasterError, KeyError, IndexError, TypeError, ValueError) as exc:
                diagnostics.append(package_diagnostic("package_retained_schedule", str(exc), section=SECTION_FRAME))
        if nwp_raster.present(package, retained_ownership):
            try:
                raster_ownership = nwp_raster.parse_ownership(package, retained_ownership)
            except (nwp_raster.RasterError, KeyError, IndexError, TypeError, ValueError) as exc:
                diagnostics.append(package_diagnostic("package_raster_schedule", str(exc), section=SECTION_FRAME))
    _validate_parameters(package.parameters, diagnostics, cue_film=cue_film, raster_ownership=raster_ownership,
                         retained_ownership=retained_ownership, resolve_owned=resolve_owned)
    raster_ownership = nwp_raster.combine_ownership(raster_ownership, retained_ownership)
    scene_tables = [p for p in package.parameters if p.type=="film_scene_v1"]
    before_cue = len(diagnostics)
    extended = bool(cue_film and _validate_cue_film(package, scene_tables, diagnostics, raster_ownership=raster_ownership))
    cue_valid = cue_film and len(diagnostics) == before_cue
    linked_film = bool(package.flags & LINKED_FILM_EXTENSION_FLAG)
    needs_linked_film = (parameter_section_bytes(package.parameters) > MAX_SECTION_BYTES
        or (raster_ownership is not None and any(p.type == "film_glare_v1" for p in package.parameters)))
    if (linked_film and (package.flags not in (12, 13) or not cue_valid or package.stateful
                        or package.audio_song is None or not needs_linked_film)
            or cue_film and needs_linked_film and not linked_film):
        diagnostics.append(package_diagnostic("package_linked_film_extension_mismatch",
            "linked-film extension requires a complete stateless audio Common cue film and a qualifying PARM or mixed Glare feature"))
    dormant_film_prepared = (cue_film and raster_ownership is not None and not scene_tables
        and len(diagnostics) == before_cue and not any(r.resource_id == 7 for r in package.resources))
    native_uhd = not cue_film and (_native_uhd_program(package) or _retained_v12_uhd_program(package, retained_ownership))
    if _advertises_native_uhd_buffers(package.capability) and not native_uhd:
        diagnostics.append(package_diagnostic("package_native_uhd_program",
            "native UHD requires a complete bounded Common NFS1 or retained v12 program"))
    _validate_capability(
        package.capability,
        diagnostics,
        release=bool(package.flags & 1),
        extended_cue_buffers=extended,
        native_uhd_buffers=native_uhd,
        resources=package.resources,
        initialization=package.initialization,
        frame=package.frame,
        shaders=package.shaders,
        root_signatures=package.root_signatures,
    )
    _validate_resources(package.resources, diagnostics, extended_cue_buffers=extended,
                        native_uhd_buffers=native_uhd,
                        raster_owned=raster_ownership.resource_ids if raster_ownership else frozenset())
    if not cue_film:
        if any(op.opcode == "frame.global_clock" for op in package.frame):
            diagnostics.append(package_diagnostic("package_film_cue_schedule", "global clock requires a cue film", section=SECTION_FRAME))
        if scene_tables and (len(scene_tables)!=1 or not any(r.resource_id==6 and r.kind=="buffer" and
                r.usage=="srv" and r.format=="DXGI_FORMAT_R32_UINT" and
                r.size_bytes==len(scene_tables[0].value) for r in package.resources)):
            diagnostics.append(package_diagnostic("package_film_scene_table","film_scene_v1 requires resource 6 as a DXGI_FORMAT_R32_UINT SRV buffer matching its immutable payload",section=SECTION_PARAMETERS))
        _validate_prepared_scene(package,scene_tables,diagnostics)
    _validate_root_signatures(package.root_signatures, package.resources, diagnostics,
                              raster_ownership=raster_ownership, dormant_film_prepared=dormant_film_prepared)
    _validate_shaders(package.shaders, package.root_signatures, diagnostics,
                      require_dxil_validator=resolve_family, neutral_chunk_ranges_verified=resolve_owned)
    _check_decoded_blob_budget(
        (
            (package.root_signatures, SECTION_ROOT_SIGNATURES),
            (package.shaders, SECTION_SHADERS),
        ),
        diagnostics,
    )
    _validate_instructions(
        package.initialization,
        package.frame,
        package.resources,
        package.shaders,
        package.root_signatures,
        package.parameters,
        diagnostics,
        raster_ownership=raster_ownership, retained_ownership=retained_ownership,
    )
    _validate_transient_binding_reuse(
        [r for r in package.resources if raster_ownership is None or r.resource_id not in raster_ownership.resource_ids],
        package.frame, diagnostics
    )
    _validate_cross_references(
        package.capability,
        package.initialization,
        package.frame,
        package.shaders,
        package.parameters,
        diagnostics,
    )
    if package.flags & 1:
        for shader in package.shaders:
            for finding in _dxil_metadata_findings(shader.blob):
                diagnostics.append(
                    package_diagnostic(
                        "package_shader_payload_invalid",
                        f"shader {shader.shader_id} {finding}",
                        section=SECTION_SHADERS,
                    )
                )
    if package.dev_metadata is not None and (package.flags & 1):
        diagnostics.append(
            package_diagnostic(
                "package_release_authoring_metadata",
                "release packages must not contain development metadata",
                section=SECTION_DEV,
            )
        )
    diagnostics.extend(_validate_stateful_extension(package, native_uhd=native_uhd))
    return diagnostics


def prepared_scene_commands(groups, shader_id, *, refit_groups=None, particle_groups=None):
    """Explicit preparation/refit/projection passes with read/write UAV ordering."""
    if particle_groups is not None and refit_groups is None:
        raise ValueError("particle preparation requires refit")
    def ins(opcode,*operands):
        return Instruction(opcode,tuple(InstructionOperand(k,v) for k,v in operands))
    return (
        ins("frame.set_descriptor_table",("u32",3),("string","cbv_srv_uav"),("resource_ref",7)),
        ins("frame.barrier",("u32",4),("resource_ref",7)),
        ins("frame.dispatch",*(("u32",g) for g in groups),("shader_ref",shader_id)),
        ins("frame.barrier",("u32",4),("resource_ref",7)),
        *((ins("frame.dispatch",*(("u32",g) for g in refit_groups),("shader_ref",shader_id+1)),
           ins("frame.barrier",("u32",4),("resource_ref",7))) if refit_groups is not None else ()),
        *((ins("frame.dispatch",*(("u32",g) for g in particle_groups),("shader_ref",shader_id+2)),
           ins("frame.barrier",("u32",4),("resource_ref",7))) if particle_groups is not None else ()),
    )


def _validate_prepared_scene(package,scene_tables,diagnostics):
    from film_quad_wire import SCENE_VERSION as FRACTURE_VERSION
    from film_ribbon_wire import SCENE_VERSION as RIBBON_VERSION

    resources=[r for r in package.resources if r.name=="film_prepared"]
    shaders=[s for s in package.shaders if s.entry_point=="FilmPrepare"]
    refit_shaders=[s for s in package.shaders if s.entry_point=="FilmRefit"]
    particle_shaders=[s for s in package.shaders if s.entry_point=="FilmParticles"]
    post=[s for s in package.shaders if s.entry_point.startswith("FilmSurface")]
    refit=bool(refit_shaders)
    particles=bool(particle_shaders)
    ordered=any(len(p.value)>=8 and struct.unpack_from("<I",p.value,4)[0] in (FRACTURE_VERSION,RIBBON_VERSION)
                for p in scene_tables)
    if not ordered and not resources and not post and not (scene_tables and (shaders or refit_shaders or particle_shaders)):
        return # existing NWP packages and internal compile-only History stage
    def error():
        diagnostics.append(package_diagnostic("package_film_prepared_scene",
            "prepared GPU scene requires exact storage, dispatch shape and ordered UAV dependency",
            section=SECTION_FRAME))
    if (len(resources)!=1 or len(shaders)!=1 or len(scene_tables)!=1 or len(refit_shaders)>1 or
            len(particle_shaders)>1 or (particles and not refit)
            or (ordered and (not refit or post or particles or package.history))):
        error();return
    from film_scene_table import prepared_layout_from_blob,refit_groups_from_blob,particle_groups_from_blob
    try:
        blob=scene_tables[0].value
        size,groups=prepared_layout_from_blob(blob,bool(package.history),refit=refit,particles=particles)
        refit_grid=refit_groups_from_blob(blob,bool(package.history)) if refit else None
        particle_grid=particle_groups_from_blob(blob,bool(package.history)) if particles else None
    except ValueError:
        error();return
    r,s=resources[0],shaders[0]
    if post:
        from film_surface_screen import entry_groups,known_sequence,scratch_bytes
        ordered_post=sorted(post,key=lambda q:q.shader_id)
        entries=tuple(q.entry_point for q in ordered_post)
        try:
            depth=known_sequence(entries)
        except ValueError:
            error();return
        def dimension(name):
            pp=[p for p in package.parameters if p.name==name and p.type=="uint" and p.component_count==1 and len(p.value)==4]
            return struct.unpack("<I",pp[0].value)[0] if len(pp)==1 else 0
        width,height=dimension("nw05.present.width"),dimension("nw05.present.height")
        if (package.history or particles or not refit or not 1<=width<=MAX_TEXTURE_2D_DIMENSION or
            not 1<=height<=MAX_TEXTURE_2D_DIMENSION or
            [(q.shader_id,q.root_signature_id,q.thread_group_x,q.thread_group_y,q.thread_group_z)
             for q in ordered_post]!=[(4+i,1,8,8,1) for i in range(len(entries))] or
            not any(q.resource_id==2 and q.size_bytes==16*width*height for q in package.resources)):
            error();return
        size+=scratch_bytes(width,height,depth)
    if (r.resource_id!=7 or r.kind!="buffer" or r.format!="DXGI_FORMAT_R32_UINT" or
        r.pass_family!="compute.math_noise" or r.usage!="uav" or r.binding_slot!=1 or
        r.binding_space!=0 or r.size_bytes!=size or not 0<size<=MAX_BUFFER_BYTES or
        max(groups)>65535 or s.shader_id!=(3 if package.history else 2) or
        s.root_signature_id!=1 or (s.thread_group_x,s.thread_group_y,s.thread_group_z)!=(8,8,1)):
        error();return
    if refit:
        rs=refit_shaders[0]
        if (rs.shader_id!=s.shader_id+1 or rs.root_signature_id!=1 or
                (rs.thread_group_x,rs.thread_group_y,rs.thread_group_z)!=(8,8,1) or
                not all(1<=g<=65535 for g in refit_grid)):
            error();return
    if particles:
        ps=particle_shaders[0]
        if (ps.shader_id!=s.shader_id+2 or ps.root_signature_id!=1 or
                (ps.thread_group_x,ps.thread_group_y,ps.thread_group_z)!=(8,8,1) or
                particle_grid is None or not all(1<=g<=65535 for g in particle_grid)):
            error();return
    sequence=prepared_scene_commands(groups,s.shader_id,refit_groups=refit_grid,particle_groups=particle_grid)
    frame=tuple(package.frame)
    starts=[i for i in range(len(frame)) if frame[i:i+len(sequence)]==sequence]
    dispatches=[i for i,op in enumerate(frame) if op.opcode in {"frame.dispatch","frame.simulation_step"}]
    prepare_calls=[i for i in dispatches if len(frame[i].operands)>3 and
                   frame[i].operands[3].type=="shader_ref" and frame[i].operands[3].value==s.shader_id]
    if (len(starts)!=1 or not dispatches or dispatches[0]!=starts[0]+2 or
        prepare_calls!=[starts[0]+2] or len(dispatches)<2+int(refit)+int(particles)):
        error();return
    if refit:
        refit_calls=[i for i in dispatches if len(frame[i].operands)>3 and
                     frame[i].operands[3].type=="shader_ref" and frame[i].operands[3].value==rs.shader_id]
        if refit_calls!=[starts[0]+4] or dispatches[1]!=starts[0]+4:
            error();return
    if particles:
        particle_calls=[i for i in dispatches if len(frame[i].operands)>3 and
                        frame[i].operands[3].type=="shader_ref" and frame[i].operands[3].value==ps.shader_id]
        if particle_calls!=[starts[0]+6] or dispatches[2]!=starts[0]+6:
            error();return
    if post:
        expected=[2,3,1]+list(range(4,4+len(entries)))
        if len(dispatches)!=len(expected):error();return
        for i,shader_id in zip(dispatches[2:],expected[2:]):
            op=frame[i]
            grid=entry_groups(entries[shader_id-4],width,height) if shader_id>=4 else ((width+7)//8,(height+7)//8,1)
            if op.opcode!="frame.dispatch" or tuple((a.type,a.value) for a in op.operands)!=(*[("u32",j) for j in grid],("shader_ref",shader_id)):
                error();return
            if shader_id>=4:
                barriers={(op.opcode,tuple((a.type,a.value) for a in op.operands)) for op in frame[i-2:i]}
                if barriers!={("frame.barrier",(("u32",4),("resource_ref",2))),("frame.barrier",(("u32",4),("resource_ref",7)))}:
                    error();return
    root_id=0
    bound=scene_bound=constants_bound=False
    output_bound=False
    for i,op in enumerate(frame):
        after_prepare=i>prepare_calls[0]
        if op.opcode=="frame.set_root_signature" and len(op.operands)==1:
            next_root=op.operands[0].value
            if next_root!=root_id:
                bound=scene_bound=constants_bound=output_bound=False
                if after_prepare and not package.history:
                    error();return
            root_id=next_root
        if op.opcode=="frame.set_descriptor_table" and len(op.operands)==3:
            if op.operands[0].value==1:
                output_bound=tuple((a.type,a.value) for a in op.operands)==(("u32",1),("string","cbv_srv_uav"),("resource_ref",2))
            if op.operands[0].value==(5 if root_id==2 else 3):
                bound=tuple((a.type,a.value) for a in op.operands)==(("u32",5 if root_id==2 else 3),("string","cbv_srv_uav"),("resource_ref",7))
            if op.operands[0].value==2:
                scene_bound=tuple((a.type,a.value) for a in op.operands)==(("u32",2),("string","cbv_srv_uav"),("resource_ref",6))
        if op.opcode=="frame.set_root_constants":
            constants_bound=tuple((a.type,a.value) for a in op.operands)==(("u32",0),("resource_ref",1),("u32",4))
            if after_prepare and not package.history:
                error();return
        if op.opcode=="frame.set_timeline" and after_prepare and not package.history:
            error();return
        if op.opcode in {"frame.dispatch","frame.simulation_step"} and (
                not (bound and scene_bound and constants_bound) or (post and not output_bound) or
                not (root_id==1 or (package.history and root_id==2))):
            error();return


def sampled_scene_frame(width: int, height: int, timeline_parameter: int, state_id: int, *, scene_table=False,
                        prepared_groups=None, refit_groups=None, particle_groups=None) -> tuple[Instruction, ...]:
    """The v1 sampled History command ABI shared by emission and admission."""
    def ins(opcode, *operands):
        return Instruction(opcode, tuple(InstructionOperand(kind, value) for kind, value in operands))

    def table(root_index, resource):
        return ins("frame.set_descriptor_table", ("u32", root_index), ("string", "cbv_srv_uav"), ("resource_ref", resource))

    def barrier(resource):
        return ins("frame.barrier", ("u32", 4), ("resource_ref", resource))

    params, producer, previous, current, present = 1, 2, 3, 4, 5
    shape = (("u32", (width + 7)//8), ("u32", (height + 7)//8), ("u32", 1))
    constants = ins("frame.set_root_constants", ("u32", 0), ("resource_ref", params), ("u32", 4))
    return (
        ins("frame.set_timeline", ("u32", timeline_parameter), ("u64", 0)),
        ins("frame.set_root_signature", ("root_signature_ref", 1)), constants, table(1, producer),
        *((table(2,6),) if scene_table else ()),
        *(prepared_scene_commands(prepared_groups,3,refit_groups=refit_groups,particle_groups=particle_groups)
          if prepared_groups is not None else ()),
        ins("frame.simulation_step", *shape, ("shader_ref", 1), ("u32", state_id)),
        constants, ins("frame.dispatch", *shape, ("shader_ref", 1)), barrier(producer),
        ins("frame.copy_buffer", ("resource_ref", producer), ("resource_ref", current), ("u64", width*height*16)),
        ins("frame.set_root_signature", ("root_signature_ref", 2)), constants,
        table(1, present), table(2, 6 if scene_table else previous), table(3, current),
        *((table(4,previous),) if scene_table else ()),
        *((table(5,7),) if prepared_groups is not None else ()),
        ins("frame.dispatch", *shape, ("shader_ref", 2)), barrier(present),
        ins("frame.present", ("resource_ref", present)),
    )


def _validate_stateful_extension(
    package: NwpPackage,
    *, native_uhd=False,
) -> list[dict[str, Any]]:
    diagnostics: list[dict[str, Any]] = []
    if not package.stateful:
        return diagnostics
    if package.flags & 1 and package.dev_metadata is not None:
        diagnostics.append(
            package_diagnostic(
                "package_release_authoring_metadata",
                "stateful release packages must not embed authoring metadata",
                section=SECTION_DEV,
            )
        )
    resource_ids = {resource.resource_id for resource in package.resources}
    resources_by_id = {
        resource.resource_id: resource for resource in package.resources
    }
    sampled_scene_history = SAMPLED_SCENE_HISTORY_TYPE
    sampled_records = [record for record in package.history if record.state_type == sampled_scene_history]
    if sampled_records and (len(package.history) != 1 or package.release_checkpoints):
        diagnostics.append(package_diagnostic(
            "package_history_sampled_schedule", "sampled scene History cannot share recursive state or checkpoints",
            section=SECTION_HISTORY))
    table_scene=any(p.type=="film_scene_v1" for p in package.parameters)
    prepared_groups=refit_grid=particle_grid=None
    if table_scene and any(r.name=="film_prepared" for r in package.resources):
        from film_scene_table import prepared_layout_from_blob,refit_groups_from_blob,particle_groups_from_blob
        try:
            blob=next(p.value for p in package.parameters if p.type=="film_scene_v1")
            refit=any(s.entry_point=="FilmRefit" for s in package.shaders)
            particles=any(s.entry_point=="FilmParticles" for s in package.shaders)
            _,prepared_groups=prepared_layout_from_blob(blob,True,refit=refit,particles=particles)
            if refit:refit_grid=refit_groups_from_blob(blob,True)
            if particles:particle_grid=particle_groups_from_blob(blob,True)
        except ValueError:
            pass # prepared-resource validation reports the malformed header
    sampled_dimensions = {}
    if sampled_records:
        for name in ("nw05.present.width", "nw05.present.height", "nw13.film.duration_ticks"):
            matching = [param for param in package.parameters if param.name == name]
            if len(matching) == 1 and matching[0].type == "uint" and len(matching[0].value) == 4:
                sampled_dimensions[name] = struct.unpack("<I", matching[0].value)[0]
        if (not 1 <= sampled_dimensions.get("nw05.present.width", 0) <= (MAX_TEXTURE_2D_DIMENSION if table_scene else 1920)
                or not 1 <= sampled_dimensions.get("nw05.present.height", 0) <= (MAX_TEXTURE_2D_DIMENSION if table_scene else 1080)
                or not 1 <= sampled_dimensions.get("nw13.film.duration_ticks", 0) <= (0xfffffffe if table_scene else 48_000 * 3_600)
                or not package.parameters or package.parameters[0].name != "time"
                or package.parameters[0].type != "uint"):
            diagnostics.append(package_diagnostic(
                "package_history_sampled_schedule", "sampled scene History requires bounded image dimensions and an integer film clock",
                section=SECTION_HISTORY))
    state_ids: set[int] = set()
    node_ids: set[str] = set()
    for record in package.history:
        if record.state_id in state_ids:
            diagnostics.append(
                package_diagnostic(
                    "package_history_duplicate_state_id",
                    f"duplicate History state id {record.state_id}",
                    section=SECTION_HISTORY,
                )
            )
        state_ids.add(record.state_id)
        if record.node_id in node_ids:
            diagnostics.append(
                package_diagnostic(
                    "package_history_duplicate_node",
                    f"duplicate History node '{record.node_id}'",
                    section=SECTION_HISTORY,
                )
            )
        node_ids.add(record.node_id)
        if record.step_rate_hz != 120:
            diagnostics.append(
                package_diagnostic(
                    "package_history_step_rate",
                    "History step rate must be exactly 120 Hz",
                    section=SECTION_HISTORY,
                )
            )
        if record.reset_policy not in {"on-loop", "on-seek", "never", "manual"}:
            diagnostics.append(
                package_diagnostic(
                    "package_history_reset_policy",
                    f"unknown History reset policy '{record.reset_policy}'",
                    section=SECTION_HISTORY,
                )
            )
        expected_state_type = {
            "nw.particles.system": "nw.particles.v1",
            "nw.feedback.image": "nw.feedback.image.v1",
            "nw.feedback.scene_image": sampled_scene_history,
        }.get(record.operator_id)
        if expected_state_type is None:
            diagnostics.append(
                package_diagnostic(
                    "package_history_operator",
                    f"History record '{record.node_id}' uses operator "
                    f"'{record.operator_id}' with no History schema",
                    section=SECTION_HISTORY,
                )
            )
        elif record.state_type != expected_state_type:
            diagnostics.append(
                package_diagnostic(
                    "package_history_state_type",
                    f"History state type '{record.state_type}' does not belong "
                    f"to operator '{record.operator_id}' (expected "
                    f"'{expected_state_type}')",
                    section=SECTION_HISTORY,
                )
            )
        sampled = record.state_type == sampled_scene_history
        if sampled and (
            record.initial_value != "rebuild-previous-sample" or record.initial_state
            or record.reset_policy != "on-seek" or record.flags
            or record.values_per_element != 4 or not 1 <= record.element_count <= (
                NATIVE_UHD_SURFACE_BYTES//16 if native_uhd else MAX_BUFFER_BYTES//16 if table_scene else 1920*1080)
            or record.current_resource_id != 2 or record.previous_resource_id != 3
            or record.element_count != (sampled_dimensions.get("nw05.present.width", 0)
                                        * sampled_dimensions.get("nw05.present.height", 0))
            or not package.parameters
            or tuple(package.frame) != sampled_scene_frame(
                sampled_dimensions.get("nw05.present.width", 0), sampled_dimensions.get("nw05.present.height", 0),
                package.parameters[0].parameter_id, record.state_id, scene_table=table_scene,
                prepared_groups=prepared_groups,refit_groups=refit_grid,particle_groups=particle_grid)
        ):
            diagnostics.append(package_diagnostic(
                "package_history_sampled_schedule", "sampled scene History has an invalid bounded predecessor contract",
                section=SECTION_HISTORY))
        if record.values_per_element <= 0 or record.element_count <= 0:
            diagnostics.append(
                package_diagnostic(
                    "package_history_layout",
                    f"History record '{record.node_id}' declares an empty state "
                    "layout",
                    section=SECTION_HISTORY,
                )
            )
        elif not sampled and len(record.initial_state) != record.state_bytes:
            diagnostics.append(
                package_diagnostic(
                    "package_history_initial_state",
                    f"History record '{record.node_id}' carries "
                    f"{len(record.initial_state)} initial-state bytes, expected "
                    f"{record.state_bytes}",
                    section=SECTION_HISTORY,
                )
            )
        if record.current_resource_id == record.previous_resource_id:
            diagnostics.append(
                package_diagnostic(
                    "package_history_ping_pong_alias",
                    "History current/previous resources must be distinct",
                    section=SECTION_HISTORY,
                )
            )
        for resource_id in (
            record.current_resource_id,
            record.previous_resource_id,
        ):
            if resource_id and resource_id not in resource_ids:
                diagnostics.append(
                    package_diagnostic(
                        "package_history_resource",
                        f"History state references unknown resource {resource_id}",
                        section=SECTION_HISTORY,
                    )
                )
        if package.flags & 1 and record.frames_in_flight < 2:
            diagnostics.append(
                package_diagnostic(
                    "package_history_frames_in_flight",
                    "stateful release packages require at least two frames in flight",
                    section=SECTION_HISTORY,
                )
            )
        for resource_id in (
            record.current_resource_id,
            record.previous_resource_id,
        ):
            resource = resources_by_id.get(resource_id)
            if resource is None:
                continue
            if sampled and resource.usage != ("uav" if resource_id == record.current_resource_id else "srv"):
                diagnostics.append(package_diagnostic(
                    "package_history_sampled_schedule", "sampled predecessor requires a writable producer and separate read-only state",
                    section=SECTION_HISTORY))
            if resource.kind != "buffer" or resource.format != "DXGI_FORMAT_R32_UINT":
                diagnostics.append(
                    package_diagnostic(
                        "package_history_state_format",
                        f"History state resource {resource_id} must be a raw "
                        "DXGI_FORMAT_R32_UINT buffer",
                        section=SECTION_HISTORY,
                    )
                )
            if resource.size_bytes != record.state_bytes:
                diagnostics.append(
                    package_diagnostic(
                        "package_history_state_layout",
                        f"History state resource {resource_id} is "
                        f"{resource.size_bytes} bytes but the declared layout "
                        f"is {record.state_bytes} bytes",
                        section=SECTION_HISTORY,
                    )
                )
    uploads: dict[int, set[int]] = {}
    for instruction in package.initialization:
        if (
            instruction.opcode == "init.upload_history_state"
            and len(instruction.operands) == 2
            and instruction.operands[0].type == "resource_ref"
            and instruction.operands[1].type == "u32"
        ):
            uploads.setdefault(int(instruction.operands[1].value), set()).add(
                int(instruction.operands[0].value)
            )
    for record in package.history:
        required = (set() if record.state_type == sampled_scene_history
                    else {record.current_resource_id, record.previous_resource_id})
        if uploads.get(record.state_id, set()) != required:
            diagnostics.append(
                package_diagnostic(
                    "package_history_initial_upload",
                    f"History state {record.state_id} has an incorrect implicit or literal initial upload",
                    section=SECTION_HISTORY,
                )
            )
    if package.history:
        history_state_ids = {record.state_id for record in package.history}
        for instruction in package.frame:
            if (
                instruction.opcode == "frame.simulation_step"
                and len(instruction.operands) == 5
                and instruction.operands[4].type == "u32"
                and int(instruction.operands[4].value) not in history_state_ids
            ):
                diagnostics.append(
                    package_diagnostic(
                        "package_history_dispatch",
                        "frame.simulation_step references an unknown History "
                        "state id",
                        section=SECTION_FRAME,
                    )
                )
        history_dispatches = sum(
            1
            for instruction in package.frame
            if instruction.opcode in {"frame.dispatch", "frame.simulation_step"}
        )
        if history_dispatches < len(package.history):
            diagnostics.append(
                package_diagnostic(
                    "package_history_dispatch",
                    "stateful package must dispatch one simulation shader for "
                    "every History declaration",
                    section=SECTION_FRAME,
                )
            )
    checkpoint_ids: set[int] = set()
    for record in package.release_checkpoints:
        if record.checkpoint_id in checkpoint_ids:
            diagnostics.append(
                package_diagnostic(
                    "package_checkpoint_duplicate_id",
                    f"duplicate checkpoint id {record.checkpoint_id}",
                    section=SECTION_CHECKPOINTS,
                )
            )
        checkpoint_ids.add(record.checkpoint_id)
        if record.capability_profile_id != package.capability.profile_id:
            diagnostics.append(
                package_diagnostic(
                    "package_checkpoint_capability",
                    "packaged checkpoint capability profile does not match the package",
                    section=SECTION_CHECKPOINTS,
                )
            )
        if record.capability_requirements_digest != package.capability.requirements_digest:
            diagnostics.append(
                package_diagnostic(
                    "package_checkpoint_capability",
                    "packaged checkpoint requirements digest does not match the package",
                    section=SECTION_CHECKPOINTS,
                )
            )
        if len(record.payload) > MAX_BLOB_BYTES:
            diagnostics.append(
                package_diagnostic(
                    "package_checkpoint_payload",
                    "packaged checkpoint payload exceeds the bounded blob limit",
                    section=SECTION_CHECKPOINTS,
                )
            )
    return diagnostics


# ---------------------------------------------------------------------------
# Container writer / reader
# ---------------------------------------------------------------------------


def _encode_history(records: Sequence[HistoryRecord]) -> bytes:
    writer = _Writer()
    writer.u16(HISTORY_RECORD_VERSION)
    writer.u16(0)
    writer.u32(len(records))
    for record in records:
        writer.u32(record.state_id)
        writer.string(record.node_id)
        writer.string(record.operator_id)
        writer.string(record.state_type)
        writer.string(record.initial_value)
        writer.string(record.reset_policy)
        writer.u32(record.step_rate_hz)
        writer.string(record.state_layout_hash)
        writer.u32(record.values_per_element)
        writer.u64(record.element_count)
        writer.u32(record.current_resource_id)
        writer.u32(record.previous_resource_id)
        writer.u32(record.frames_in_flight)
        writer.bytes(record.initial_state)
        writer.u32(record.flags)
    return bytes(writer.buffer)


def _decode_history(
    payload: bytes, diagnostics: list[dict[str, Any]]
) -> tuple[HistoryRecord, ...] | None:
    reader = _Reader(payload, diagnostics, SECTION_HISTORY)
    version = reader.u16()
    flags = reader.u16()
    count = reader.u32()
    if version is None or flags is None or count is None:
        return None
    if version not in (1, HISTORY_RECORD_VERSION):
        diagnostics.append(
            package_diagnostic(
                "package_unknown_section_version",
                f"HIST section version {version} is not supported",
                section=SECTION_HISTORY,
            )
        )
        return None
    if flags != 0:
        diagnostics.append(
            package_diagnostic(
                "package_section_flags",
                "HIST section flags must be zero",
                section=SECTION_HISTORY,
            )
        )
    if count > MAX_RECORD_COUNT:
        diagnostics.append(
            package_diagnostic(
                "package_decode_limit",
                "HIST record count exceeds the bounded record limit",
                section=SECTION_HISTORY,
            )
        )
        return None
    records: list[HistoryRecord] = []
    for _ in range(count):
        state_id = reader.u32()
        node_id = reader.string()
        operator_id = reader.string()
        state_type = reader.string()
        initial_value = reader.string()
        reset_policy = reader.string()
        step_rate_hz = reader.u32()
        state_layout_hash = reader.string()
        values_per_element = reader.u32()
        element_count = reader.u64()
        current_resource_id = reader.u32()
        previous_resource_id = reader.u32()
        frames_in_flight = reader.u32()
        initial_state = (
            reader.bytes() if version >= HISTORY_RECORD_VERSION else b""
        )
        record_flags = reader.u32()
        if None in (
            state_id,
            node_id,
            operator_id,
            state_type,
            initial_value,
            reset_policy,
            step_rate_hz,
            state_layout_hash,
            values_per_element,
            element_count,
            current_resource_id,
            previous_resource_id,
            frames_in_flight,
            initial_state,
            record_flags,
        ):
            return None
        records.append(
            HistoryRecord(
                state_id=int(state_id),
                node_id=str(node_id),
                operator_id=str(operator_id),
                state_type=str(state_type),
                initial_value=str(initial_value),
                reset_policy=str(reset_policy),
                step_rate_hz=int(step_rate_hz),
                state_layout_hash=str(state_layout_hash),
                values_per_element=int(values_per_element),
                element_count=int(element_count),
                current_resource_id=int(current_resource_id),
                previous_resource_id=int(previous_resource_id),
                frames_in_flight=int(frames_in_flight),
                initial_state=bytes(initial_state),
                flags=int(record_flags),
            )
        )
    if reader.remaining != 0:
        diagnostics.append(
            package_diagnostic(
                "package_section_trailing_bytes",
                f"HIST section has {reader.remaining} unexplained trailing bytes",
                section=SECTION_HISTORY,
            )
        )
        return None
    return tuple(records)


def _encode_checkpoints(records: Sequence[ReleaseCheckpointRecord]) -> bytes:
    writer = _Writer()
    writer.u16(VERSION_MINOR_STATEFUL)
    writer.u16(0)
    writer.u32(len(records))
    for record in records:
        writer.u32(record.checkpoint_id)
        writer.string(record.label)
        writer.u64(record.tick)
        writer.u64(record.simulation_tick)
        writer.string(record.semantic_digest)
        writer.string(record.state_layout_hash)
        writer.string(record.capability_profile_id)
        writer.string(record.capability_requirements_digest)
        writer.u32(record.state_count)
        writer.u32(record.flags)
        writer.bytes(record.payload)
    return bytes(writer.buffer)


def release_checkpoint_section_byte_cost(
    records: Sequence[ReleaseCheckpointRecord],
) -> int:
    """Return the exact stored bytes of the optional CKPT section.

    The value is the serialized CKPT payload (header plus every record) plus
    the package section-directory entry that points at it.  An empty record
    list costs nothing because the section is omitted entirely.
    """

    if not records:
        return 0
    return len(_encode_checkpoints(records)) + SECTION_ENTRY_SIZE


def _decode_checkpoints(
    payload: bytes, diagnostics: list[dict[str, Any]]
) -> tuple[ReleaseCheckpointRecord, ...] | None:
    reader = _Reader(payload, diagnostics, SECTION_CHECKPOINTS)
    version = reader.u16()
    flags = reader.u16()
    count = reader.u32()
    if version is None or flags is None or count is None:
        return None
    if version != VERSION_MINOR_STATEFUL:
        diagnostics.append(
            package_diagnostic(
                "package_unknown_section_version",
                f"CKPT section version {version} is not supported",
                section=SECTION_CHECKPOINTS,
            )
        )
        return None
    if flags != 0:
        diagnostics.append(
            package_diagnostic(
                "package_section_flags",
                "CKPT section flags must be zero",
                section=SECTION_CHECKPOINTS,
            )
        )
    records: list[ReleaseCheckpointRecord] = []
    for _ in range(count):
        checkpoint_id = reader.u32()
        label = reader.string()
        tick = reader.u64()
        simulation_tick = reader.u64()
        semantic_digest = reader.string()
        state_layout_hash = reader.string()
        profile_id = reader.string()
        requirements_digest = reader.string()
        state_count = reader.u32()
        record_flags = reader.u32()
        blob = reader.bytes()
        if None in (
            checkpoint_id,
            label,
            tick,
            simulation_tick,
            semantic_digest,
            state_layout_hash,
            profile_id,
            requirements_digest,
            state_count,
            record_flags,
            blob,
        ):
            return None
        records.append(
            ReleaseCheckpointRecord(
                checkpoint_id=int(checkpoint_id),
                label=str(label),
                tick=int(tick),
                simulation_tick=int(simulation_tick),
                semantic_digest=str(semantic_digest),
                state_layout_hash=str(state_layout_hash),
                capability_profile_id=str(profile_id),
                capability_requirements_digest=str(requirements_digest),
                payload=bytes(blob),
                state_count=int(state_count),
                flags=int(record_flags),
            )
        )
    if reader.remaining != 0:
        diagnostics.append(
            package_diagnostic(
                "package_section_trailing_bytes",
                f"CKPT section has {reader.remaining} unexplained trailing bytes",
                section=SECTION_CHECKPOINTS,
            )
        )
        return None
    return tuple(records)


def encode_package(package: NwpPackage) -> bytes:
    """Encode a validated package.  Raises PackageValidationError on failure."""
    working = package
    if not working.capability.profile_fingerprint:
        working = replace(
            working,
            capability=replace(
                working.capability,
                profile_fingerprint=working.capability.computed_profile_fingerprint(),
            ),
        )
    diagnostics = validate_package_model(working)
    if diagnostics:
        raise PackageValidationError(diagnostics)
    package = working

    sections: dict[str, bytes] = {
        SECTION_CAPABILITY: _encode_capability(package.capability),
        SECTION_RESOURCES: _encode_resources(package.resources),
        SECTION_INITIALIZATION: _encode_instructions(package.initialization),
        SECTION_FRAME: _encode_instructions(package.frame),
        SECTION_PARAMETERS: _encode_parameters(package.parameters),
        SECTION_ROOT_SIGNATURES: _encode_root_signatures(package.root_signatures),
        SECTION_SHADERS: _encode_shaders(package.shaders),
    }
    if package.history:
        sections[SECTION_HISTORY] = _encode_history(package.history)
    if package.release_checkpoints:
        sections[SECTION_CHECKPOINTS] = _encode_checkpoints(
            package.release_checkpoints
        )
    if package.dev_metadata is not None:
        sections[SECTION_DEV] = package.dev_metadata

    if package.audio_song is not None:
        sections[SECTION_AUDIO] = package.audio_song
    section_order = sorted(sections)
    directory_end = HEADER_SIZE + SECTION_ENTRY_SIZE * len(section_order)
    offsets: list[tuple[str, int, int]] = []
    record_counts = {
        SECTION_CAPABILITY: 1,
        SECTION_RESOURCES: len(package.resources),
        SECTION_INITIALIZATION: len(package.initialization),
        SECTION_FRAME: len(package.frame),
        SECTION_PARAMETERS: len(package.parameters),
        SECTION_ROOT_SIGNATURES: len(package.root_signatures),
        SECTION_SHADERS: len(package.shaders),
    }
    if package.dev_metadata is not None:
        record_counts[SECTION_DEV] = 0
    if package.history:
        record_counts[SECTION_HISTORY] = len(package.history)
    if package.release_checkpoints:
        record_counts[SECTION_CHECKPOINTS] = len(package.release_checkpoints)
    if package.audio_song is not None:
        record_counts[SECTION_AUDIO] = 1
    for name, payload in sections.items():
        bound = section_byte_limit(name, package.version_minor)
        if len(payload) > bound:
            raise PackageValidationError(
                package_diagnostic(
                    "package_decode_limit",
                    f"section {name} is {len(payload)} bytes, exceeding {bound}",
                    section=name,
                )
            )
    for name, count in record_counts.items():
        if count > MAX_RECORD_COUNT:
            raise PackageValidationError(
                package_diagnostic(
                    "package_decode_limit",
                    f"section {name} has {count} records, exceeding {MAX_RECORD_COUNT}",
                    section=name,
                )
            )
    cursor = directory_end
    for name in section_order:
        payload = sections[name]
        offsets.append((name, cursor, len(payload)))
        cursor += len(payload)
    checksum_offset = cursor
    total_size = cursor + CHECKSUM_SIZE
    if total_size > MAX_PACKAGE_BYTES:
        raise PackageValidationError(
            package_diagnostic(
                "package_decode_limit",
                f"package size {total_size} exceeds {MAX_PACKAGE_BYTES}",
            )
        )

    stateful = bool(package.history or package.release_checkpoints)
    header_flags = int(package.flags)
    if stateful:
        header_flags |= STATEFUL_EXTENSION_FLAG
    if package.audio_song is not None:
        header_flags |= AUDIO_EXTENSION_FLAG
    header = bytearray(
        struct.pack(
            "<8sHHIIIQQIIQQ",
            MAGIC,
            VERSION_MAJOR,
            package.version_minor,
            HEADER_SIZE,
            header_flags,
            0,
            HEADER_SIZE,
            total_size,
            len(section_order),
            SECTION_ENTRY_SIZE,
            checksum_offset,
            0,
        )
    )
    body = bytearray()
    for name, offset, size in offsets:
        payload = sections[name]
        body += struct.pack(
            "<4sIIQQI",
            name.encode("ascii"),
            0,
            record_counts[name],
            offset,
            size,
            0,
        )
    for name, _offset, _size in offsets:
        body += sections[name]
    checksum = hashlib.sha256(header + body).digest()
    return bytes(header + body + checksum)


def _decode_dev_metadata(payload: bytes, diagnostics: list[dict[str, Any]]) -> bytes | None:
    if len(payload) > MAX_SECTION_BYTES:
        diagnostics.append(
            package_diagnostic(
                "package_decode_limit",
                f"DEVC section size {len(payload)} exceeds {MAX_SECTION_BYTES}",
                section=SECTION_DEV,
            )
        )
        return None
    return bytes(payload)


def decode_package(
    data: bytes,
    *,
    allow_dev: bool = False,
    max_total_bytes: int = MAX_PACKAGE_BYTES,
    max_section_bytes: int = MAX_SUPPORTED_SECTION_BYTES,
    verify_integrity: bool = True,
) -> NwpPackage:
    """Bounded `.nwp` v1 reader.  Raises PackageValidationError on any defect."""
    diagnostics: list[dict[str, Any]] = []
    if len(data) < HEADER_SIZE + CHECKSUM_SIZE:
        raise PackageValidationError(
            package_diagnostic(
                "package_truncated",
                f"package is {len(data)} bytes, smaller than the header and checksum",
                offset=0,
            )
        )
    if len(data) > max_total_bytes:
        raise PackageValidationError(
            package_diagnostic(
                "package_decode_limit",
                f"package size {len(data)} exceeds configured limit {max_total_bytes}",
                offset=0,
            )
        )
    try:
        (
            magic,
            major,
            minor,
            header_size,
            flags,
            reserved,
            directory_offset,
            total_size,
            section_count,
            entry_size,
            checksum_offset,
            reserved2,
        ) = struct.unpack_from("<8sHHIIIQQIIQQ", data, 0)
    except struct.error as exc:
        raise PackageValidationError(
            package_diagnostic("package_truncated", f"header decode failed: {exc}", offset=0)
        ) from exc
    if magic != MAGIC:
        raise PackageValidationError(
            package_diagnostic(
                "package_header_magic",
                f"bad package magic {magic!r}",
                offset=0,
            )
        )
    if major != VERSION_MAJOR:
        raise PackageValidationError(
            package_diagnostic(
                "package_version_unknown",
                f"unknown .nwp major version {major}; this reader implements {VERSION_MAJOR}",
                offset=8,
            )
        )
    if minor not in (VERSION_MINOR, VERSION_MINOR_STATEFUL, VERSION_MINOR_AUDIO, VERSION_MINOR_LINKED_FILM):
        raise PackageValidationError(
            package_diagnostic(
                "package_version_unknown",
                f"unknown .nwp minor version {minor}; this reader implements "
                f"{VERSION_MINOR} and the explicit stateful extension "
                f"{VERSION_MINOR_STATEFUL}, audio extension {VERSION_MINOR_AUDIO}, "
                f"or linked-film extension {VERSION_MINOR_LINKED_FILM}",
                offset=10,
            )
        )
    if flags & ~SUPPORTED_PACKAGE_FLAGS:
        raise PackageValidationError(
            package_diagnostic("package_header_flags", "unsupported package header flags", offset=16)
        )
    linked_film = bool(flags & LINKED_FILM_EXTENSION_FLAG)
    if linked_film != (minor == VERSION_MINOR_LINKED_FILM) or linked_film and flags not in (12, 13):
        raise PackageValidationError(package_diagnostic("package_linked_film_extension_mismatch",
            "linked-film version/flags mismatch", offset=10))
    if header_size != HEADER_SIZE:
        raise PackageValidationError(
            package_diagnostic(
                "package_header_size",
                f"header_size is {header_size}, expected {HEADER_SIZE}",
                offset=12,
            )
        )
    if reserved or reserved2:
        raise PackageValidationError(
            package_diagnostic(
                "package_header_reserved", "reserved header fields must be zero", offset=16
            )
        )
    if directory_offset != HEADER_SIZE:
        raise PackageValidationError(
            package_diagnostic(
                "package_directory_offset",
                f"section directory offset {directory_offset} is not {HEADER_SIZE}",
                offset=24,
            )
        )
    if total_size != len(data):
        raise PackageValidationError(
            package_diagnostic(
                "package_size_mismatch",
                f"header total_size {total_size} does not match actual size {len(data)}",
                offset=32,
            )
        )
    if entry_size != SECTION_ENTRY_SIZE:
        raise PackageValidationError(
            package_diagnostic(
                "package_directory_entry_size",
                f"section directory entry size {entry_size} is not {SECTION_ENTRY_SIZE}",
                offset=44,
            )
        )
    if section_count == 0 or section_count > MAX_SECTION_COUNT:
        raise PackageValidationError(
            package_diagnostic(
                "package_section_count",
                f"section count {section_count} is outside 1..{MAX_SECTION_COUNT}",
                offset=40,
            )
        )
    directory_end = HEADER_SIZE + section_count * SECTION_ENTRY_SIZE
    if directory_end > len(data) - CHECKSUM_SIZE:
        raise PackageValidationError(
            package_diagnostic(
                "package_truncated",
                "section directory exceeds package bounds",
                offset=HEADER_SIZE,
            )
        )
    if checksum_offset != len(data) - CHECKSUM_SIZE:
        raise PackageValidationError(
            package_diagnostic(
                "package_checksum_offset",
                f"checksum offset {checksum_offset} is not {len(data) - CHECKSUM_SIZE}",
                offset=48,
            )
        )
    if verify_integrity:
        expected = hashlib.sha256(data[:checksum_offset]).digest()
        actual = data[checksum_offset:]
        if expected != actual:
            raise PackageValidationError(
                package_diagnostic(
                    "package_checksum_mismatch",
                    "package integrity checksum does not match",
                    offset=checksum_offset,
                )
            )

    entries: list[tuple[str, int, int, int, int, int]] = []
    seen_names: set[str] = set()
    previous_section_name = ""
    for index in range(section_count):
        entry_offset = HEADER_SIZE + index * SECTION_ENTRY_SIZE
        fourcc, entry_flags, record_count, offset, size, entry_reserved = struct.unpack_from(
            "<4sIIQQI", data, entry_offset
        )
        name = fourcc.decode("ascii", errors="replace")
        if name not in KNOWN_SECTIONS:
            raise PackageValidationError(
                package_diagnostic(
                    "package_section_unknown",
                    f"unknown section '{name}'",
                    section=name,
                    offset=entry_offset,
                )
            )
        if name == SECTION_DEV and not allow_dev:
            raise PackageValidationError(
                package_diagnostic(
                    "package_section_forbidden",
                    "development metadata section is not allowed in a release package",
                    section=name,
                    offset=entry_offset,
                )
            )
        if name in seen_names:
            raise PackageValidationError(
                package_diagnostic(
                    "package_section_duplicate",
                    f"duplicate section '{name}'",
                    section=name,
                    offset=entry_offset,
                )
            )
        seen_names.add(name)
        if previous_section_name and name <= previous_section_name:
            raise PackageValidationError(
                package_diagnostic(
                    "package_section_order",
                    "section directory is not in canonical ascending order",
                    section=name,
                    offset=entry_offset,
                )
            )
        previous_section_name = name
        if entry_flags != 0 or entry_reserved != 0:
            raise PackageValidationError(
                package_diagnostic(
                    "package_section_flags",
                    f"section '{name}' has unsupported flags/reserved bits",
                    section=name,
                    offset=entry_offset,
                )
            )
        bound = min(max_section_bytes, section_byte_limit(name, minor))
        if size > bound:
            raise PackageValidationError(
                package_diagnostic(
                    "package_decode_limit",
                    f"section '{name}' size {size} exceeds {bound}",
                    section=name,
                    offset=entry_offset,
                )
            )
        if offset < directory_end or offset > checksum_offset:
            raise PackageValidationError(
                package_diagnostic(
                    "package_section_range",
                    f"section '{name}' offset {offset} is outside the payload region",
                    section=name,
                    offset=entry_offset,
                )
            )
        if size > checksum_offset - offset:
            raise PackageValidationError(
                package_diagnostic(
                    "package_section_range",
                    f"section '{name}' range {offset}..{offset + size} exceeds the payload region",
                    section=name,
                    offset=entry_offset,
                )
            )
        entries.append((name, index, record_count, offset, size, entry_offset))

    missing = [name for name in REQUIRED_RELEASE_SECTIONS if name not in seen_names]
    if missing:
        raise PackageValidationError(
            package_diagnostic(
                "package_section_missing",
                "missing required section(s): " + ", ".join(sorted(missing)),
            )
        )

    previous_end = directory_end
    for name, _index, _record_count, offset, size, entry_offset in entries:
        if offset < previous_end:
            raise PackageValidationError(
                package_diagnostic(
                    "package_section_overlap",
                    f"section '{name}' overlaps a previous section",
                    section=name,
                    offset=entry_offset,
                )
            )
        if offset > previous_end:
            raise PackageValidationError(
                package_diagnostic(
                    "package_section_gap",
                    f"section '{name}' is not contiguous with the previous payload",
                    section=name,
                    offset=entry_offset,
                )
            )
        previous_end = offset + size
    if previous_end != checksum_offset:
        raise PackageValidationError(
            package_diagnostic(
                "package_section_gap",
                f"section payloads end at {previous_end}, checksum begins at {checksum_offset}",
            )
        )

    bounded_data = memoryview(data)
    entry_by_name = {
        name: (offset, size)
        for name, _index, _record_count, offset, size, _entry_offset in entries
    }
    capability_offset, capability_size = entry_by_name[SECTION_CAPABILITY]
    capability = _decode_capability(
        bounded_data[capability_offset : capability_offset + capability_size],
        diagnostics,
    )
    if diagnostics:
        raise PackageValidationError(diagnostics)
    assert capability is not None
    capability_diagnostics: list[dict[str, Any]] = []
    _validate_capability(
        capability,
        capability_diagnostics,
        release=bool(flags & 1),
        extended_cue_buffers=_advertises_cue_buffers(capability),
        native_uhd_buffers=_advertises_native_uhd_buffers(capability),
    )
    if capability_diagnostics:
        raise PackageValidationError(capability_diagnostics)
    payloads = {
        name: bounded_data[offset : offset + size]
        for name, (offset, size) in entry_by_name.items()
    }
    resources = _decode_resources(payloads[SECTION_RESOURCES], diagnostics)
    if diagnostics:
        raise PackageValidationError(diagnostics)
    assert resources is not None
    _preflight_neutral_wire(payloads, resources)
    resource_diagnostics: list[dict[str, Any]] = []
    _validate_resources(resources, resource_diagnostics, extended_cue_buffers=_advertises_cue_buffers(capability),
                        native_uhd_buffers=_advertises_native_uhd_buffers(capability),
                        defer_raster_bindings=nwp_raster.advertised(capability))
    if resource_diagnostics:
        raise PackageValidationError(resource_diagnostics)
    initialization = _decode_instructions(
        payloads[SECTION_INITIALIZATION], diagnostics, SECTION_INITIALIZATION
    )
    frame_instructions = _decode_instructions(
        payloads[SECTION_FRAME], diagnostics, SECTION_FRAME
    )
    parameters = _decode_parameters(payloads[SECTION_PARAMETERS], diagnostics)
    root_signatures = _decode_root_signatures(
        payloads[SECTION_ROOT_SIGNATURES], diagnostics
    )
    shaders = _decode_shaders(payloads[SECTION_SHADERS], diagnostics)
    history = (
        _decode_history(payloads[SECTION_HISTORY], diagnostics)
        if SECTION_HISTORY in payloads
        else ()
    )
    release_checkpoints = (
        _decode_checkpoints(payloads[SECTION_CHECKPOINTS], diagnostics)
        if SECTION_CHECKPOINTS in payloads
        else ()
    )
    dev_metadata = (
        _decode_dev_metadata(payloads[SECTION_DEV], diagnostics)
        if SECTION_DEV in payloads
        else None
    )
    if diagnostics:
        raise PackageValidationError(diagnostics)
    assert capability is not None
    assert resources is not None
    assert initialization is not None
    assert frame_instructions is not None
    assert parameters is not None
    assert root_signatures is not None
    assert shaders is not None
    assert history is not None
    assert release_checkpoints is not None
    stateful_present = bool(history or release_checkpoints)
    if bool(flags & STATEFUL_EXTENSION_FLAG) != stateful_present:
        raise PackageValidationError(
            package_diagnostic(
                "package_stateful_extension_mismatch",
                "stateful extension flag does not match HIST/CKPT section presence",
            )
        )
    audio_view = payloads.get(SECTION_AUDIO)
    # The package reader uses memoryviews for bounded parsing. The model owns
    # immutable bytes, as required by the NWAS decoder and canonical encoder.
    audio_payload = bytes(audio_view) if audio_view is not None else None
    audio_present = audio_payload is not None
    if audio_present != bool(flags & AUDIO_EXTENSION_FLAG) or audio_present != (minor in (VERSION_MINOR_AUDIO, VERSION_MINOR_LINKED_FILM)):
        raise PackageValidationError(package_diagnostic(
            "package_audio_extension_mismatch", "audio flag/version/section mismatch", section=SECTION_AUDIO))
    if not audio_present and (minor == VERSION_MINOR_STATEFUL) != stateful_present:
        raise PackageValidationError(
            package_diagnostic(
                "package_stateful_extension_mismatch",
                "stateful minor version does not match HIST/CKPT section presence",
            )
        )
    package = NwpPackage(
        capability=capability,
        resources=resources,
        initialization=initialization,
        frame=frame_instructions,
        parameters=parameters,
        shaders=shaders,
        root_signatures=root_signatures,
        history=history,
        release_checkpoints=release_checkpoints,
        dev_metadata=dev_metadata,
        flags=flags,
        audio_song=audio_payload,
    )
    actual_counts = {
        SECTION_CAPABILITY: 1,
        SECTION_RESOURCES: len(resources),
        SECTION_INITIALIZATION: len(initialization),
        SECTION_FRAME: len(frame_instructions),
        SECTION_PARAMETERS: len(parameters),
        SECTION_ROOT_SIGNATURES: len(root_signatures),
        SECTION_SHADERS: len(shaders),
    }
    if dev_metadata is not None:
        actual_counts[SECTION_DEV] = 0
    if history:
        actual_counts[SECTION_HISTORY] = len(history)
    if release_checkpoints:
        actual_counts[SECTION_CHECKPOINTS] = len(release_checkpoints)
    if audio_present:
        actual_counts[SECTION_AUDIO] = 1
    for name, _index, declared_records, offset, _size, _entry_offset in entries:
        if declared_records != actual_counts[name]:
            raise PackageValidationError(
                package_diagnostic(
                    "package_section_record_count",
                    f"section '{name}' directory count {declared_records} does not "
                    f"match decoded count {actual_counts[name]}",
                    section=name,
                    offset=offset,
                )
            )
    diagnostics = validate_package_model(package)
    if diagnostics:
        raise PackageValidationError(diagnostics)
    return package


def validate_package_bytes(
    data: bytes,
    *,
    allow_dev: bool = False,
    require_integrity: bool = True,
    max_total_bytes: int = MAX_PACKAGE_BYTES,
    max_section_bytes: int = MAX_SUPPORTED_SECTION_BYTES,
) -> tuple[bool, list[dict[str, Any]]]:
    """Validate raw package bytes without raising.  Returns (valid, diagnostics)."""
    try:
        decode_package(
            data,
            allow_dev=allow_dev,
            max_total_bytes=max_total_bytes,
            max_section_bytes=max_section_bytes,
            verify_integrity=require_integrity,
        )
    except PackageValidationError as exc:
        return False, list(exc.diagnostics)
    except (MemoryError, OverflowError) as exc:  # bounded reader must never get here
        return False, [
            package_diagnostic(
                "package_decode_limit", f"bounded package decode failed safely: {exc}"
            )
        ]
    return True, []


def inspect_package_bytes(
    data: bytes,
    *,
    allow_dev: bool = False,
    require_integrity: bool = True,
) -> Inspection:
    """Return a structured inspection result, including diagnostics on failure."""
    checksum = data[-CHECKSUM_SIZE:].hex() if len(data) >= CHECKSUM_SIZE else ""
    try:
        package = decode_package(
            data,
            allow_dev=allow_dev,
            verify_integrity=require_integrity,
        )
    except PackageValidationError as exc:
        return Inspection(
            False,
            tuple(exc.diagnostics),
            None,
            len(data),
            checksum,
            sha256_hex(data),
        )
    return Inspection(True, (), package, len(data), checksum, sha256_hex(data))


# ---------------------------------------------------------------------------
# Atomic publication and release leakage checks
# ---------------------------------------------------------------------------


def write_package_atomic(
    package: NwpPackage,
    destination: str | os.PathLike[str],
) -> bytes:
    """Validate, encode, and atomically replace *destination* with a package.

    If validation or writing fails, the previous destination is left untouched
    and no partially written package is published.
    """
    data = encode_package(package)
    valid, diagnostics = validate_package_bytes(data, allow_dev=package.dev_metadata is not None)
    if not valid:
        raise PackageValidationError(diagnostics)
    destination_path = Path(destination)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        fd, raw_tmp = tempfile.mkstemp(
            prefix=".nwp-", suffix=".tmp", dir=str(destination_path.parent)
        )
        temporary_path = Path(raw_tmp)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, destination_path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except OSError:
                pass
    return data


RELEASE_FORBIDDEN_STRINGS = (
    b"nodewerk-studio",
    b"fixtures/",
    b"fixtures\\",
    b"src/graph",
    b"src\\graph",
    b"nwgraph",
    b"editor_layout",
    b"source_map",
    b"reflection",
    b"DXIL debug",
    b"#line",
    b"expression:",
    b"authoring",
)

DXIL_FORBIDDEN_METADATA_CHUNKS = frozenset(
    {b"ILDB", b"ILDN", b"STAT", b"RDEF", b"RDAT", b"SPDB", b"SPDN"}
)


def _dxil_metadata_findings(blob: bytes) -> list[str]:
    """Return findings for debug/reflection chunks in a DXBC container."""
    if len(blob) < 44 or blob[:4] != b"DXBC":
        return []
    try:
        chunk_count = struct.unpack_from("<I", blob, 28)[0]
    except struct.error:
        return []
    if chunk_count == 0 or chunk_count > 64:
        return []
    header_end = 32 + chunk_count * 4
    if header_end > len(blob):
        return []
    findings: list[str] = []
    for index in range(chunk_count):
        offset = struct.unpack_from("<I", blob, 32 + index * 4)[0]
        if offset < header_end or offset + 8 > len(blob):
            continue
        chunk_size = struct.unpack_from("<I", blob, offset + 4)[0]
        if offset + 8 + chunk_size > len(blob):
            continue
        fourcc = blob[offset : offset + 4]
        if fourcc in DXIL_FORBIDDEN_METADATA_CHUNKS:
            findings.append(
                f"shader payload contains forbidden {fourcc.decode('ascii', 'replace')} "
                "debug/reflection chunk"
            )
    return findings


def check_release_leakage(
    data: bytes,
    *,
    extra_forbidden: Iterable[bytes] = (),
) -> list[str]:
    """Return human-readable leakage findings for release package bytes."""
    findings: list[str] = []
    for needle in tuple(RELEASE_FORBIDDEN_STRINGS) + tuple(extra_forbidden):
        if needle and needle in data:
            findings.append(f"forbidden release string present: {needle!r}")
    try:
        inspection = inspect_package_bytes(data, allow_dev=False)
    except Exception as exc:  # pragma: no cover - defensive
        return findings + [f"package could not be inspected: {exc}"]
    if not inspection.valid:
        findings.append("package is not valid")
        return findings
    assert inspection.package is not None
    if inspection.package.dev_metadata:
        findings.append("release package contains DEVC metadata")
    if not (inspection.package.flags & 1):
        findings.append("package is not marked as a release package")
    for shader in inspection.package.shaders:
        findings.extend(
            f"shader {shader.shader_id}: {finding}"
            for finding in _dxil_metadata_findings(shader.blob)
        )
    return findings


def leak_scan_report(data: bytes) -> dict[str, Any]:
    findings = check_release_leakage(data)
    return {
        "valid": not findings,
        "findings": findings,
        "checks": {
            "no_editor_names": not any("nodewerk-studio" in item for item in findings),
            "no_source_paths": not any("fixtures/" in item or "src/graph" in item for item in findings),
            "no_source_text": not any("nwgraph" in item or "expression:" in item for item in findings),
            "no_debug_data": not any(
                "DXIL debug" in item
                or "#line" in item
                or "ILDB" in item
                or "ILDN" in item
                or "STAT" in item
                or "SPDB" in item
                or "SPDN" in item
                for item in findings
            ),
            "no_reflection_tables": not any(
                "reflection" in item
                or "RDEF" in item
                or "RDAT" in item
                for item in findings
            ),
            "retains_dxil_execution_metadata": True,
        },
    }


# Convenience aliases for consumers that use the obvious verb names.
write_package = write_package_atomic
read_package = decode_package
inspect_package = inspect_package_bytes
validate_package = validate_package_bytes


# ---------------------------------------------------------------------------
# Convenience builders used by the compiler and tests
# ---------------------------------------------------------------------------


def make_root_signature_blob(
    family: str,
    bindings: Sequence[RootBinding],
    constant_dwords: Mapping[str, int] | None = None,
    *,
    flags: int = 0,
) -> bytes:
    """Return a deterministic, reflection-free serialized D3D12 signature.

    The payload is a DXBC container with one ``RTS0`` chunk.  Parameter and
    descriptor-range records use the D3D12 enum ordering, so
    ``ID3D12Device::CreateRootSignature`` receives serialized signature bytes
    rather than a private binding list.  Static samplers are not part of the
    baseline pass-family contract.
    """
    del family
    # D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT is the only
    # flag this v1 serializer emits.  A graphics pipeline with a vertex input
    # layout requires it; compute signatures remain flag-free.
    if flags & ~1:
        raise PackageValidationError(
            package_diagnostic(
                "package_root_signature_flags",
                f"serialized root signature flags 0x{flags:x} are unsupported",
                section=SECTION_ROOT_SIGNATURES,
            )
        )
    constant_dwords = dict(constant_dwords or {})
    ordered = sorted(bindings, key=lambda binding: binding.root_parameter)
    range_type_for_usage = {"srv": 0, "uav": 1, "sampler": 3}
    header_size = 24
    parameter_size = 12
    parameter_rows: list[tuple[int, int, int]] = []
    data = bytearray()
    data_start = header_size + parameter_size * len(ordered)
    for binding in ordered:
        data_offset = data_start + len(data)
        if binding.usage == "cbv":
            parameter_rows.append((1, 0, data_offset))
            dwords = int(constant_dwords.get(binding.name, 4))
            if not 1 <= dwords <= MAX_ROOT_SIGNATURE_DWORD_COST:
                raise PackageValidationError(
                    package_diagnostic(
                        "package_root_signature_cost",
                        f"root-constant binding '{binding.name}' declares "
                        f"{dwords} dwords outside 1..{MAX_ROOT_SIGNATURE_DWORD_COST}",
                        section=SECTION_ROOT_SIGNATURES,
                    )
                )
            data += struct.pack("<III", binding.slot, binding.space, dwords)
            continue
        range_type = range_type_for_usage.get(binding.usage)
        if range_type is None:
            raise PackageValidationError(
                package_diagnostic(
                    "package_root_signature_binding",
                    f"cannot serialize root binding usage '{binding.usage}'",
                    section=SECTION_ROOT_SIGNATURES,
                )
            )
        parameter_rows.append((0, 0, data_offset))
        # Descriptor-table data: range count and an absolute RTS0-payload
        # offset to the ranges, followed by the ranges themselves.
        data += struct.pack("<II", 1, data_offset + 8)
        data += struct.pack(
            "<IIIII", range_type, 1, binding.slot, binding.space, 0
        )
    header = struct.pack(
        "<IIIIII",
        1,
        len(parameter_rows),
        header_size,
        0,
        data_start + len(data),
        int(flags) & 1,
    )
    payload = bytearray(header)
    for parameter in parameter_rows:
        payload += struct.pack("<III", *parameter)
    payload += data
    digest = hashlib.sha256(payload).digest()[:16]
    total_size = 32 + 4 + 8 + len(payload)
    header = (
        ROOT_SIGNATURE_DXBC_MAGIC
        + digest
        + struct.pack("<HHII", 1, 0, total_size, 1)
        + struct.pack("<I", 36)
    )
    return (
        header
        + ROOT_SIGNATURE_CHUNK
        + struct.pack("<I", len(payload))
        + bytes(payload)
    )


def make_test_package(
    *,
    shader_blob: bytes,
    specialization_count: int = 1,
    duplicate_blob: bool = False,
    root_signature_blob: bytes | None = None,
    capability: CapabilityRecord | None = None,
) -> NwpPackage:
    """Build a small valid package for tests/tools.

    ``shader_blob`` still must be a structurally valid cs_6_0 DXIL container;
    callers commonly use the NW-01 test container helper.
    """
    capability = capability or CapabilityRecord(
        compiler_fingerprint="sha256:v1:" + "0" * 64,
    )
    bindings = (
        RootBinding("params", "cbv", 0, 0, 0),
        RootBinding("output", "uav", 0, 0, 1),
    )
    root_blob = root_signature_blob or make_root_signature_blob(
        "compute.math_noise", bindings
    )
    root = RootSignatureRecord(
        root_signature_id=1,
        family="compute.math_noise",
        convention="compute.math_noise.v1",
        dword_cost=5,
        blob=root_blob,
        bindings=bindings,
    )
    resources = [
        ResourceDescriptor(
            resource_id=1,
            name="params",
            kind="buffer",
            format="DXGI_FORMAT_R32G32B32A32_FLOAT",
            usage="cbv",
            pass_family="compute.math_noise",
            binding_slot=0,
            size_bytes=64,
        ),
        ResourceDescriptor(
            resource_id=2,
            name="output",
            kind="buffer",
            format="DXGI_FORMAT_R32_UINT",
            usage="uav",
            pass_family="compute.math_noise",
            binding_slot=0,
            size_bytes=256 * 16,
        ),
    ]
    parameters = [
        ParameterRecord(
            parameter_id=1,
            name="time",
            type="float",
            phase="frame",
            component_count=1,
            value=struct.pack("<f", 0.0),
        )
    ]
    shaders = []
    for index in range(specialization_count):
        shaders.append(
            ShaderRecord(
                shader_id=index + 1,
                entry_point="CSMain",
                target="cs_6_0",
                blob=shader_blob,
                root_signature_id=1,
                family="compute.math_noise",
                flags=1 if duplicate_blob and index > 0 else 0,
            )
        )
    initialization = [
        Instruction("init.create_resource", (InstructionOperand("resource_ref", 1),)),
        Instruction("init.create_resource", (InstructionOperand("resource_ref", 2),)),
        Instruction(
            "init.create_root_signature",
            (InstructionOperand("root_signature_ref", 1),),
        ),
    ]
    frame = [
        Instruction(
            "frame.set_root_signature",
            (InstructionOperand("root_signature_ref", 1),),
        ),
        Instruction(
            "frame.set_root_constants",
            (
                InstructionOperand("u32", 0),
                InstructionOperand("resource_ref", 1),
                InstructionOperand("u32", 4),
            ),
        ),
        Instruction(
            "frame.set_descriptor_table",
            (
                InstructionOperand("u32", 1),
                InstructionOperand("string", "cbv_srv_uav"),
                InstructionOperand("resource_ref", 2),
            ),
        ),
    ]
    for shader in shaders:
        initialization.append(
            Instruction(
                "init.create_pipeline",
                (
                    InstructionOperand("shader_ref", shader.shader_id),
                    InstructionOperand("root_signature_ref", 1),
                ),
            )
        )
        frame.append(
            Instruction(
                "frame.dispatch",
                (
                    InstructionOperand("u32", 4),
                    InstructionOperand("u32", 1),
                    InstructionOperand("u32", 1),
                    InstructionOperand("shader_ref", shader.shader_id),
                ),
            )
        )
    derived = derive_capability_requirements(
        resources, initialization, frame, shaders, [root]
    )
    capability = replace(capability, **derived)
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
        capability,
        profile_fingerprint=capability.computed_profile_fingerprint(),
    )
    return NwpPackage(
        capability=capability,
        resources=resources,
        initialization=initialization,
        frame=frame,
        parameters=parameters,
        shaders=shaders,
        root_signatures=[root],
        flags=1,
    )
