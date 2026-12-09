#!/usr/bin/env python3
"""Automated Size Ledger Reporting & Toolchain Comparison Tool for Nodewerk NW-01.

Reports and validates:
- Total distributed bytes (excluding only documented Windows 11 inbox DLLs and
  installed display-driver components; counting every other DLL, payload, model, and sidecar).
- Executable sections (.text, .rdata, .data, .pdata, .reloc), imports, offline shaders,
  decoder overhead, startup time, CPU/GPU time, and committed memory.
- Explicit identification of unavailable measurements (null + reason in unavailable_measurements,
  never 0 and never fabricated numbers).
- Toolchain byte comparison between clang-cl/lld-link and MSVC/LTCG across
  empty_player, clear_present, and compute_shader.
- Explicit non-claim on 64 KiB budget until NW-10 supplies evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

from dependency_check import (
    canonical_inbox_dll,
    collect_deployment_files,
    parse_pe64_sections_and_imports,
    verify_closure,
)
from schema_validator import validate_instance, validate_semantic_invariants


class SizeLedgerError(ValueError):
    """Raised when a size ledger violates accounting or toolchain comparison contracts."""


def resolve_fixture_executable(directory: Path, fixture_id: str, executable_name: str) -> Path | None:
    """Locate a fixture executable, preferring its isolated staging directory."""
    candidates = (
        directory / "staging" / fixture_id / executable_name,
        directory / "deploy" / executable_name,
        directory / "deploy" / fixture_id / executable_name,
        directory / executable_name,
    )
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def compute_distribution_accounting(
    candidate_files: list[dict[str, Any]],
    inventory: dict[str, Any],
) -> dict[str, Any]:
    """Classify candidate files into counted distributed components vs excluded system components.

    Excludes ONLY documented Windows 11 inbox OS DLLs and installed display-driver
    components. Counts every executable, redistributable DLL, shader payload,
    data payload, model, and sidecar.
    """
    inbox_dlls = {item["dll_name"].lower() for item in inventory.get("inbox_windows_allowlist", [])}
    driver_dlls = {
        item["dll_name"].lower() for item in inventory.get("installed_display_driver_allowlist", [])
    }

    distributed_components: list[dict[str, Any]] = []
    excluded_system_components: list[dict[str, Any]] = []
    total_distributed_bytes = 0

    for item in candidate_files:
        name = item["name"]
        lower_name = name.lower()
        size_bytes = int(item.get("size_bytes", 0))
        category = item.get("category", "sidecar")

        if canonical_inbox_dll(lower_name) in inbox_dlls:
            excluded_system_components.append(
                {
                    "name": name,
                    "exclusion_basis": "windows_11_inbox_os_component",
                    "counted_in_total_distributed_bytes": False,
                }
            )
        elif lower_name in driver_dlls:
            excluded_system_components.append(
                {
                    "name": name,
                    "exclusion_basis": "installed_display_driver_component",
                    "counted_in_total_distributed_bytes": False,
                }
            )
        else:
            if size_bytes <= 0:
                raise SizeLedgerError(f"Counted distributed component '{name}' must have size_bytes > 0")
            distributed_components.append(
                {
                    "name": name,
                    "category": category,
                    "size_bytes": size_bytes,
                    "sha256": item.get("sha256", "0" * 64),
                    "counted_in_total_distributed_bytes": True,
                }
            )
            total_distributed_bytes += size_bytes

    return {
        "total_distributed_bytes": total_distributed_bytes,
        "distributed_components": distributed_components,
        "excluded_system_components": excluded_system_components,
    }


def _classify_imported_dll(dll_name: str, inventory: dict[str, Any]) -> str:
    lower_dll = dll_name.lower()
    if canonical_inbox_dll(lower_dll) == "ucrtbase.dll":
        return "ucrt_inbox"
    inbox_dlls = {item["dll_name"].lower() for item in inventory.get("inbox_windows_allowlist", [])}
    if lower_dll in inbox_dlls:
        return "windows_inbox"
    dev_closure = inventory.get("closures", {}).get("dev", {})
    dev_dlls = {
        *(d.lower() for d in dev_closure.get("allowed_optional_dev_dlls", [])),
        "ucrtbased.dll",
        "vcruntime140d.dll",
    }
    if lower_dll in dev_dlls:
        return "dev_only_diagnostic"
    raise SizeLedgerError(f"Imported DLL '{dll_name}' has no valid schema classification in dependency inventory")


_SECTION_CHARACTERISTIC_NAMES = (
    (0x00000020, "CNT_CODE"),
    (0x00000040, "CNT_INITIALIZED_DATA"),
    (0x00000080, "CNT_UNINITIALIZED_DATA"),
    (0x00000200, "LNK_INFO"),
    (0x00000800, "LNK_REMOVE"),
    (0x00001000, "LNK_COMDAT"),
    (0x00008000, "LNK_GPREL"),
    (0x00020000, "MEM_16BIT"),
    (0x00040000, "MEM_LOCKED"),
    (0x00080000, "MEM_PRELOAD"),
    (0x02000000, "MEM_DISCARDABLE"),
    (0x04000000, "MEM_NOT_CACHED"),
    (0x08000000, "MEM_NOT_PAGED"),
    (0x10000000, "MEM_SHARED"),
    (0x20000000, "MEM_EXECUTE"),
    (0x40000000, "MEM_READ"),
    (0x80000000, "MEM_WRITE"),
)


def _format_section_characteristics(characteristics_flags: int) -> str:
    """Render the measured PE section characteristics deterministically."""
    names = [
        name
        for mask, name in _SECTION_CHARACTERISTIC_NAMES
        if characteristics_flags & mask
    ]
    known_mask = 0
    for mask, _name in _SECTION_CHARACTERISTIC_NAMES:
        known_mask |= mask
    unknown = characteristics_flags & ~known_mask
    if unknown:
        names.append(f"0x{unknown:08X}")
    return "|".join(names) if names else "0x00000000"


def _measured_import_entries(pe_info: dict[str, Any], inventory: dict[str, Any]) -> list[dict[str, Any]]:
    """Build import records exclusively from the inspected PE import and delay-import tables."""
    entries: list[dict[str, Any]] = []
    imports_by_dll = {
        str(name).lower(): list(symbols)
        for name, symbols in (pe_info.get("imports_by_dll") or {}).items()
    }
    delay_imports_by_dll = {
        str(name).lower(): list(symbols)
        for name, symbols in (pe_info.get("delay_imports_by_dll") or {}).items()
    }
    for dll_name in pe_info.get("imports", []):
        lower_dll = str(dll_name).lower()
        entries.append(
            {
                "dll_name": lower_dll,
                "classification": _classify_imported_dll(lower_dll, inventory),
                "symbols": imports_by_dll.get(lower_dll, []),
            }
        )
    for dll_name in pe_info.get("delay_imports", []):
        lower_dll = str(dll_name).lower()
        entries.append(
            {
                "dll_name": lower_dll,
                "classification": _classify_imported_dll(lower_dll, inventory),
                "delay_load": True,
                "symbols": delay_imports_by_dll.get(lower_dll, []),
            }
        )
    return entries


def record_ledger_from_pe_binary(
    binary_path: Path,
    ledger_path: Path,
    inventory: dict[str, Any],
    *,
    offline_dxil_bytes: int | None = None,
    runtime_metrics: dict[str, Any] | None = None,
    repo_root: Path | None = None,
    verified: bool = True,
    unverified_reason: str | None = None,
) -> dict[str, Any]:
    """Update a size ledger JSON file from a real measured PE32+ executable after verifying dependency closure and schema."""
    raw = binary_path.read_bytes()
    pe_info = parse_pe64_sections_and_imports(raw)
    sha256_hex = hashlib.sha256(raw).hexdigest()
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))

    if repo_root is None:
        raise SizeLedgerError("repo_root is required to resolve fixture import contracts and schemas")

    profile = ledger.get("build_profile", "release")
    fixture_id = ledger["fixture_id"]
    expected_imports: list[str] | None = None
    if profile in ("release", "compact_experiment"):
        fx_json = repo_root / "fixtures" / fixture_id / "fixture.json"
        if not fx_json.is_file():
            raise SizeLedgerError(f"Missing required fixture import contract at {fx_json}")
        fx_data = json.loads(fx_json.read_text(encoding="utf-8"))
        expected_imports = fx_data.get("expected_release_imports")
        if not isinstance(expected_imports, list) or not expected_imports:
            raise SizeLedgerError(
                f"Fixture contract {fx_json} is missing non-empty 'expected_release_imports'"
            )

    sidecars = collect_deployment_files(
        binary_path.parent,
        exclude_paths={binary_path, ledger_path},
    )

    verify_closure(
        profile=profile,
        fixture_id=fixture_id,
        imported_dlls=pe_info["imports"],
        delay_imported_dlls=pe_info.get("delay_imports", []),
        sidecar_files=sidecars,
        inventory=inventory,
        expected_fixture_release_imports=expected_imports,
    )

    candidates = [
        {
            "name": binary_path.name,
            "category": "executable",
            "size_bytes": len(raw),
            "sha256": sha256_hex,
        }
    ]
    for exc in ledger.get("excluded_system_components", []):
        candidates.append({"name": exc["name"], "category": "dll", "size_bytes": 0})

    acct = compute_distribution_accounting(candidates, inventory)
    # A verified compute ledger must include a measured offline DXIL payload; a PE-only
    # measurement is retained as unverified rather than claiming a complete shader ledger.
    effective_verified = verified and (
        offline_dxil_bytes is not None or not ledger.get("shaders")
    )
    if effective_verified:
        ledger["verification_status"] = "verified"
        ledger.pop("unverified_reason", None)
    else:
        ledger["verification_status"] = "unverified"
        ledger["unverified_reason"] = (
            unverified_reason
            or (
                "Measured PE32+ release binary retained as an unverified experiment record because "
                "the offline DXIL payload size was not measured."
                if ledger.get("shaders") and offline_dxil_bytes is None
                else "Measured PE32+ release binary retained as an unverified experiment record because "
                "toolchain verification evidence (CodeView/PDB debugging and two-clean-directory "
                "reproducibility across all fixtures) was incomplete."
            )
        )
    ledger["total_distributed_bytes"] = acct["total_distributed_bytes"]
    ledger["distributed_components"] = acct["distributed_components"]

    # Rebuild section and import records from the inspected PE. Never carry forward
    # template section names, stale measurements, or previously recorded symbols.
    ledger["imports"] = _measured_import_entries(pe_info, inventory)
    ledger["executable_sections"] = [
        {
            "name": section["name"],
            "virtual_size_bytes": section["virtual_size_bytes"],
            "raw_size_bytes": section["raw_size_bytes"],
            "characteristics": _format_section_characteristics(
                int(section.get("characteristics_flags", 0))
            ),
        }
        for section in pe_info.get("sections", [])
    ]

    if offline_dxil_bytes is not None:
        for sh in ledger.get("shaders", []):
            sh["offline_dxil_bytes"] = offline_dxil_bytes
            sh["embedded_in_executable_bytes"] = offline_dxil_bytes
    elif ledger.get("shaders"):
        # The PE binary was measured but the offline DXIL payload was not. Preserve the
        # executable measurement as an unverified experiment record instead of discarding
        # it, and never leave stale DXIL bytes from a previous run on the ledger.
        for sh in ledger.get("shaders", []):
            sh["offline_dxil_bytes"] = None
            sh["embedded_in_executable_bytes"] = None

    if runtime_metrics is not None:
        ledger["runtime_metrics"] = {
            key: runtime_metrics.get(key)
            for key in (
                "startup_time_ms",
                "cpu_time_ms",
                "gpu_time_ms",
                "committed_memory_bytes",
                "gpu_committed_memory_bytes",
            )
        }

    removed_metrics = {
        "total_distributed_bytes",
        "executable_sections",
        "imports[*].symbols",
    }
    if offline_dxil_bytes is not None:
        removed_metrics.add("shaders[0].offline_dxil_bytes")
    if runtime_metrics is not None:
        missing_runtime_metrics: list[str] = []
        for metric_key in (
            "startup_time_ms",
            "cpu_time_ms",
            "gpu_time_ms",
            "committed_memory_bytes",
            "gpu_committed_memory_bytes",
        ):
            if runtime_metrics.get(metric_key) is not None:
                removed_metrics.add(f"runtime_metrics.{metric_key}")
                removed_metrics.add(metric_key)
            else:
                missing_runtime_metrics.append(metric_key)
    else:
        missing_runtime_metrics = []
    ledger["unavailable_measurements"] = [
        m
        for m in ledger.get("unavailable_measurements", [])
        if m["metric"] not in removed_metrics
    ]
    if offline_dxil_bytes is None and ledger.get("shaders"):
        existing_metrics = {m["metric"] for m in ledger["unavailable_measurements"]}
        if "shaders[0].offline_dxil_bytes" not in existing_metrics:
            ledger["unavailable_measurements"].insert(
                0,
                {
                    "metric": "shaders[0].offline_dxil_bytes",
                    "reason": (
                        "The compute fixture PE binary was measured, but the offline DXIL "
                        "payload size was unavailable because DXC compilation was not verified."
                    ),
                },
            )

    if runtime_metrics is not None and missing_runtime_metrics:
        existing_metric_names = {m["metric"] for m in ledger["unavailable_measurements"]}
        for metric_key in missing_runtime_metrics:
            if metric_key not in existing_metric_names:
                ledger["unavailable_measurements"].append(
                    {
                        "metric": metric_key,
                        "reason": (
                            "The fixture did not emit a measured "
                            f"{metric_key}; recorded as null rather than zero."
                        ),
                    }
                )

    schema_root = repo_root or Path(__file__).resolve().parent.parent
    schema_path = schema_root / "schemas" / "size-ledger.schema.json"
    if schema_path.exists():
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        validate_instance(ledger, schema, schema, path=ledger_path.name)
        validate_semantic_invariants(ledger, schema_path.name, ledger_path)

    ledger_path.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")
    return ledger


def _reset_ledger_to_unverified(
    ledger_path: Path,
    *,
    unverified_reason: str | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Reset a size ledger to unmeasured/unverified state when its binary was not produced."""
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    ledger["verification_status"] = "unverified"
    ledger["unverified_reason"] = (
        unverified_reason
        or ledger.get("unverified_reason")
        or "Release fixture binary has not been verified with both two-clean-directory "
        "reproducibility and CodeView/PDB debugging evidence; byte size is recorded as null."
    )
    ledger["total_distributed_bytes"] = None
    for comp in ledger.get("distributed_components", []):
        comp["size_bytes"] = None
        comp["sha256"] = None
    for sec in ledger.get("executable_sections", []):
        sec["virtual_size_bytes"] = None
        sec["raw_size_bytes"] = None
    for sh in ledger.get("shaders", []):
        sh["offline_dxil_bytes"] = None
        sh["embedded_in_executable_bytes"] = None

    existing_metrics = {m["metric"] for m in ledger.get("unavailable_measurements", [])}
    prefix_unavailable: list[dict[str, str]] = []
    if "total_distributed_bytes" not in existing_metrics:
        prefix_unavailable.append(
            {
                "metric": "total_distributed_bytes",
                "reason": ledger["unverified_reason"],
            }
        )
    if "executable_sections" not in existing_metrics:
        prefix_unavailable.append(
            {
                "metric": "executable_sections",
                "reason": "PE32+ section virtual/raw sizes are unavailable because the fixture binary is unverified.",
            }
        )
    if ledger.get("shaders") and "shaders[0].offline_dxil_bytes" not in existing_metrics:
        prefix_unavailable.append(
            {
                "metric": "shaders[0].offline_dxil_bytes",
                "reason": "Offline DXIL payload size is unavailable because the compute fixture is unverified.",
            }
        )
    if prefix_unavailable:
        ledger["unavailable_measurements"] = prefix_unavailable + list(
            ledger.get("unavailable_measurements", [])
        )

    schema_root = repo_root or Path(__file__).resolve().parent.parent
    schema_path = schema_root / "schemas" / "size-ledger.schema.json"
    if schema_path.exists():
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        validate_instance(ledger, schema, schema, path=ledger_path.name)
        validate_semantic_invariants(ledger, schema_path.name, ledger_path)

    ledger_path.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")
    return ledger


_BYTE_FIELDS = (
    ("empty_player_bytes", "empty_player"),
    ("clear_present_bytes", "clear_present"),
    ("compute_fixture_bytes", "compute_shader"),
)


def _complete_byte_total(entry: dict[str, Any]) -> int | None:
    """Return the aggregate measured bytes only when all three fixture counts are present."""
    values = [entry.get(field) for field, _ in _BYTE_FIELDS]
    if any(value is None for value in values):
        return None
    return sum(int(value) for value in values)


def _winner_from_eligible(
    toolchain_manifest: dict[str, Any],
    eligible: list[tuple[str, int]],
) -> str | None:
    """Pick the smallest aggregate eligible toolchain, keeping an eligible current selection on ties."""
    if not eligible:
        return None
    min_total = min(total for _, total in eligible)
    winners = {toolchain_id for toolchain_id, total in eligible if total == min_total}
    current_id = toolchain_manifest.get("selected_toolchain", {}).get("toolchain_id")
    if current_id in winners:
        return current_id
    for entry in toolchain_manifest.get("evaluated_toolchains", []):
        toolchain_id = entry.get("toolchain_id")
        if toolchain_id in winners:
            return toolchain_id
    return sorted(winners)[0]


def _select_measured_toolchain(toolchain_manifest: dict[str, Any]) -> str | None:
    """Select the smaller fully measured, verified toolchain from the manifest itself.

    No compiler name is preferred. Only toolchains with verified status and all three
    recorded fixture byte counts are eligible; if exactly one toolchain qualifies it is
    selected instead of leaving an unverified default in place.
    """
    eligible: list[tuple[str, int]] = []
    for entry in toolchain_manifest.get("evaluated_toolchains", []):
        if (
            entry.get("verification_status") != "verified"
            or entry.get("fixture_execution_verified") is not True
        ):
            continue
        total = _complete_byte_total(entry)
        if total is None:
            continue
        eligible.append((entry["toolchain_id"], total))
    return _winner_from_eligible(toolchain_manifest, eligible)


def _select_toolchain_from_ledgers(
    toolchain_manifest: dict[str, Any],
    ledgers_by_key: dict[tuple[str, str], dict[str, Any]],
    fixture_ids: list[str],
) -> str | None:
    """Select the smaller verified toolchain directly from the recorded size ledgers."""
    eligible: list[tuple[str, int]] = []
    for entry in toolchain_manifest.get("evaluated_toolchains", []):
        toolchain_id = entry.get("toolchain_id")
        if not toolchain_id:
            continue
        if entry.get("fixture_execution_verified") is not True:
            continue
        rows = [ledgers_by_key.get((fixture_id, toolchain_id)) for fixture_id in fixture_ids]
        if any(
            row is None
            or row.get("verification_status") != "verified"
            or row.get("total_distributed_bytes") is None
            for row in rows
        ):
            continue
        eligible.append(
            (toolchain_id, sum(int(row["total_distributed_bytes"]) for row in rows))
        )
    return _winner_from_eligible(toolchain_manifest, eligible)


def _sync_evaluated_toolchains_from_ledgers(
    toolchain_manifest: dict[str, Any],
    ledgers_by_key: dict[tuple[str, str], dict[str, Any]],
) -> bool:
    """Reconcile manifest byte fields and verification state with the size ledgers.

    Returns True when the manifest changed. A verified manifest entry is downgraded if any
    fixture ledger for that toolchain is unverified, so stale verified entries can never
    disagree with the measured ledgers after a failed re-verification run.
    """
    changed = False
    for entry in toolchain_manifest.get("evaluated_toolchains", []):
        toolchain_id = entry.get("toolchain_id")
        if not toolchain_id:
            continue
        statuses: list[str] = []
        for field, fixture_id in _BYTE_FIELDS:
            ledger = ledgers_by_key.get((fixture_id, toolchain_id))
            if ledger is None:
                continue
            measured = ledger.get("total_distributed_bytes")
            if entry.get(field) != measured:
                entry[field] = measured
                changed = True
            statuses.append(str(ledger.get("verification_status", "unverified")))

        if not statuses:
            continue
        if len(statuses) != len(_BYTE_FIELDS) or any(
            status != "verified" for status in statuses
        ):
            if (
                entry.get("verification_status") != "unverified"
                or entry.get("pdb_debugging_verified") is not False
                or entry.get("deterministic_repro_verified") is not False
                or entry.get("fixture_execution_verified") is not False
            ):
                entry["verification_status"] = "unverified"
                entry["pdb_debugging_verified"] = False
                entry["deterministic_repro_verified"] = False
                entry["fixture_execution_verified"] = False
                changed = True
        elif (
            entry.get("pdb_debugging_verified") is True
            and entry.get("deterministic_repro_verified") is True
            and entry.get("fixture_execution_verified") is True
        ):
            if entry.get("verification_status") != "verified":
                entry["verification_status"] = "verified"
                changed = True
        else:
            # Verified ledgers without both evidence flags cannot be promoted to verified.
            if (
                entry.get("verification_status") != "unverified"
                or entry.get("pdb_debugging_verified") is not False
                or entry.get("deterministic_repro_verified") is not False
                or entry.get("fixture_execution_verified") is not False
            ):
                entry["verification_status"] = "unverified"
                entry["pdb_debugging_verified"] = False
                entry["deterministic_repro_verified"] = False
                entry["fixture_execution_verified"] = False
                changed = True
    return changed


_TOOLCHAIN_PIN_METADATA: dict[str, dict[str, str]] = {
    "clang-cl-lld": {
        "compiler_name": "LLVM clang-cl",
        "compiler_executable": "clang-cl.exe",
        "linker_name": "LLVM lld-link",
        "linker_executable": "lld-link.exe",
        "target_triple": "x86_64-pc-windows-msvc",
    },
    "msvc-ltcg": {
        "compiler_name": "Microsoft C/C++ Optimizing Compiler (MSVC)",
        "compiler_executable": "cl.exe",
        "linker_name": "Microsoft Incremental Linker",
        "linker_executable": "link.exe",
        "target_triple": "x86_64-pc-windows-msvc",
    },
}


def _apply_selected_toolchain_pin(toolchain_manifest: dict[str, Any], winner_id: str) -> None:
    """Update selected_toolchain and evaluated_toolchains[*].status to match winner_id."""
    entries = {t["toolchain_id"]: t for t in toolchain_manifest.get("evaluated_toolchains", [])}
    winner_entry = entries.get(winner_id)
    meta = _TOOLCHAIN_PIN_METADATA.get(winner_id)
    if winner_entry is None or meta is None:
        return
    pin = toolchain_manifest.setdefault("selected_toolchain", {})
    pin["toolchain_id"] = winner_id
    pin["compiler_name"] = meta["compiler_name"]
    pin["compiler_executable"] = meta["compiler_executable"]
    pin["compiler_version"] = winner_entry["compiler_version"]
    pin["linker_name"] = meta["linker_name"]
    pin["linker_executable"] = meta["linker_executable"]
    pin["linker_version"] = winner_entry["linker_version"]
    pin["target_triple"] = meta["target_triple"]
    for t in toolchain_manifest.get("evaluated_toolchains", []):
        t["status"] = "selected" if t["toolchain_id"] == winner_id else "retained_alternative"


def _measured_byte_summary(entry: dict[str, Any]) -> str | None:
    parts = [
        f"{label}={entry[field]} B"
        for field, label in _BYTE_FIELDS
        if entry.get(field) is not None
    ]
    return "; ".join(parts) if parts else None


def _evidence_state(entry: dict[str, Any] | None) -> str:
    """Summarize measured/verification flags so evidence text never drifts from recorded state."""
    if entry is None:
        return "not evaluated"
    return (
        f"verification_status={entry.get('verification_status', 'unverified')}, "
        f"pdb_debugging_verified={entry.get('pdb_debugging_verified') is True}, "
        f"deterministic_repro_verified={entry.get('deterministic_repro_verified') is True}, "
        f"fixture_execution_verified={entry.get('fixture_execution_verified') is True}"
    )


def _set_toolchain_unverified(
    eval_entry: dict[str, Any],
    repo_root: Path | None = None,
    *,
    preserve_measured_bytes: bool = False,
    unverified_reason: str | None = None,
) -> None:
    """Mark an evaluated toolchain unverified, clearing its evidence flags and syncing its ledgers.

    When preserve_measured_bytes is True, any byte counts measured during an incomplete or failed
    verification run are retained on eval_entry and in the toolchain's size ledgers (marked
    verification_status='unverified' with unverified_reason). When preserve_measured_bytes is False,
    both eval_entry's byte fields and its size ledgers are cleared to null/unverified.
    """
    if not preserve_measured_bytes:
        for field, _ in _BYTE_FIELDS:
            eval_entry[field] = None
    eval_entry["deterministic_repro_verified"] = False
    eval_entry["pdb_debugging_verified"] = False
    eval_entry["fixture_execution_verified"] = False
    eval_entry["verification_status"] = "unverified"

    if repo_root is not None:
        tid = eval_entry.get("toolchain_id")
        suffix = {"clang-cl-lld": "clang-cl", "msvc-ltcg": "msvc-ltcg"}.get(tid or "")
        if suffix:
            ledger_dir = repo_root / "benchmarks" / "ledgers"
            reason = (
                unverified_reason
                or "Toolchain verification is incomplete (CodeView/PDB debugging and two-clean-directory "
                "reproducibility must both be verified across all three fixtures)."
            )
            for ledger_name, (field, _) in zip(
                (
                    f"empty-player-{suffix}-release.json",
                    f"clear-present-{suffix}-release.json",
                    f"compute-fixture-{suffix}-release.json",
                ),
                _BYTE_FIELDS,
            ):
                ledger_path = ledger_dir / ledger_name
                if not ledger_path.exists():
                    continue
                if not preserve_measured_bytes or eval_entry.get(field) is None:
                    _reset_ledger_to_unverified(
                        ledger_path,
                        unverified_reason=reason,
                        repo_root=repo_root,
                    )
                else:
                    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
                    # Preserve measured bytes, but never leave a ledger marked verified
                    # after its toolchain entry has been downgraded to unverified.
                    ledger["verification_status"] = "unverified"
                    ledger["unverified_reason"] = reason
                    schema_path = repo_root / "schemas" / "size-ledger.schema.json"
                    if schema_path.exists():
                        schema = json.loads(schema_path.read_text(encoding="utf-8"))
                        validate_instance(ledger, schema, schema, path=ledger_path.name)
                        validate_semantic_invariants(ledger, schema_path.name, ledger_path)
                    ledger_path.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")


def _derive_toolchain_evidence_text(toolchain_manifest: dict[str, Any]) -> None:
    """Refresh the selected toolchain and human-readable evidence from recorded state.

    Selection is measurement-driven: among toolchains whose verification is complete and whose
    three fixture byte counts are recorded, the smaller aggregate distributed footprint is
    selected (ties retain the eligible current selection). If only one toolchain is verified it
    is selected instead of leaving an unverified default in place. Rationale text is always
    derived from the recorded byte counts and evidence flags rather than from a fixed compiler
    preference.
    """
    entries = {t["toolchain_id"]: t for t in toolchain_manifest.get("evaluated_toolchains", [])}
    if not entries:
        return

    winner_id = _select_measured_toolchain(toolchain_manifest)
    if winner_id is not None:
        _apply_selected_toolchain_pin(toolchain_manifest, winner_id)
    else:
        current_selected_id = toolchain_manifest.get("selected_toolchain", {}).get("toolchain_id")
        if current_selected_id not in entries:
            _apply_selected_toolchain_pin(toolchain_manifest, next(iter(entries)))
        else:
            for t in toolchain_manifest.get("evaluated_toolchains", []):
                t["status"] = "selected" if t["toolchain_id"] == current_selected_id else "retained_alternative"

    selected_id = toolchain_manifest.get("selected_toolchain", {}).get("toolchain_id")
    selected = entries.get(selected_id)
    if selected is None:
        return
    other_id = next((tid for tid in entries if tid != selected_id), None)
    other = entries.get(other_id) if other_id else None

    selected_summary = _measured_byte_summary(selected)
    other_summary = _measured_byte_summary(other) if other else None
    selected_bytes_complete = selected_summary is not None and all(
        selected.get(field) is not None for field, _ in _BYTE_FIELDS
    )
    other_bytes_complete = bool(other) and all(other.get(field) is not None for field, _ in _BYTE_FIELDS)
    selected_verified = selected.get("verification_status") == "verified"
    other_verified = bool(other) and other.get("verification_status") == "verified"
    selected_pdb = selected.get("pdb_debugging_verified") is True
    other_pdb = bool(other) and other.get("pdb_debugging_verified") is True
    selected_repro = selected.get("deterministic_repro_verified") is True
    other_repro = bool(other) and other.get("deterministic_repro_verified") is True

    pin = toolchain_manifest.get("selected_toolchain", {})
    selected_name = f"{pin.get('compiler_name', selected_id)} {pin.get('compiler_version', '')}".strip()
    selected_linker = f"{pin.get('linker_name', '')} {pin.get('linker_version', '')}".strip()
    other_label = other_id or "comparison toolchain"

    if selected_bytes_complete and other_bytes_complete and other is not None:
        if selected_verified and other_verified:
            details = "; ".join(
                f"{label} {selected.get(field)} B vs {other.get(field)} B"
                for field, label in _BYTE_FIELDS
            )
            selected_total = sum(int(selected[field]) for field, _ in _BYTE_FIELDS)
            other_total = sum(int(other[field]) for field, _ in _BYTE_FIELDS)
            if all(int(selected[field]) < int(other[field]) for field, _ in _BYTE_FIELDS):
                ordering_clause = f"{other_label} is larger on every fixture ({selected_total} B vs {other_total} B aggregate)"
            elif selected_total < other_total:
                per_fixture_winners = ", ".join(
                    f"{label}: {selected_id if int(selected[f]) < int(other[f]) else (other_label if int(other[f]) < int(selected[f]) else 'tie')}"
                    for f, label in _BYTE_FIELDS
                )
                ordering_clause = (
                    f"{selected_id} has the smaller aggregate distributed footprint "
                    f"({selected_total} B vs {other_total} B across the three fixtures; per-fixture smaller toolchain: {per_fixture_winners})"
                )
            else:
                ordering_clause = (
                    f"{selected_id} and {other_label} tied on aggregate distributed bytes "
                    f"({selected_total} B across the three fixtures)"
                )
            pin["selection_rationale"] = (
                f"Selected {selected_name} + {selected_linker} as the primary toolchain configuration "
                f"after identical-fixture comparison against {other_label}. Measured distributed bytes: "
                f"{details}. {ordering_clause}, and both toolchains have verified "
                "CodeView/PDB debugging evidence plus bit-for-bit two-clean-directory reproducibility."
            )
        else:
            # Byte counts can be complete for both toolchains while one (or both) still lacks
            # PDB or reproducibility evidence. Derive the rationale from the actual flags so a
            # stale "bytes remain null" sentence cannot survive a partial comparison.
            pin["selection_rationale"] = (
                f"Selected {selected_name} + {selected_linker} as the primary toolchain configuration "
                f"paired against {other_label}. Measured distributed bytes for {selected_id} "
                f"({selected.get('verification_status', 'unverified')}): {selected_summary}; "
                f"for {other_label} ({other.get('verification_status', 'unverified') if other else 'unverified'}): "
                f"{other_summary}. Both toolchains have complete byte measurements, but the comparison "
                "is not verified: "
                f"{selected_id} [{_evidence_state(selected)}], "
                f"{other_label} [{_evidence_state(other)}]. No completed size winner is claimed."
            )
    elif selected_summary and other_summary:
        other_status = other.get("verification_status", "unverified") if other else "unverified"
        pin["selection_rationale"] = (
            f"Selected {selected_name} + {selected_linker} as the primary toolchain configuration "
            f"paired against {other_label}. Measured distributed bytes for {selected_id} "
            f"({selected.get('verification_status', 'unverified')}): {selected_summary}; "
            f"for {other_label} ({other_status}): {other_summary}. Full toolchain comparison "
            "verification remains incomplete until both toolchains have verified CodeView/PDB "
            "debugging and two-clean-directory reproducibility evidence."
        )
    elif selected_summary:
        pin["selection_rationale"] = (
            f"Selected {selected_name} + {selected_linker} as the primary toolchain configuration. "
            f"Measured distributed bytes for the selected toolchain "
            f"({selected.get('verification_status', 'unverified')}): {selected_summary}. "
            f"The {other_label} comparison fixtures remain unverified, so no completed size comparison "
            "is claimed in this manifest."
        )
    elif other_summary:
        other_status = other.get("verification_status", "unverified") if other else "unverified"
        pin["selection_rationale"] = (
            f"Selected {selected_name} + {selected_linker} as the primary toolchain configuration "
            f"paired against {other_label}. Measured distributed bytes for {other_label} "
            f"({other_status}): {other_summary}. Selected toolchain {selected_id} byte counts "
            "remain null (unverified), so no completed size comparison is claimed in this manifest."
        )
    else:
        pin["selection_rationale"] = (
            f"Selected {selected_name} + {selected_linker} with ThinLTO (-flto=thin, /O1 /Os /Gw /Gy /GF "
            "/OPT:REF /OPT:ICF=4) as the primary toolchain configuration paired against "
            f"{other_label} across identical empty_player, clear_present, and compute_shader fixtures. "
            "Both toolchains share identical Windows 11 inbox DLL import closures, CodeView PDB symbol "
            "support, and /Brepro deterministic linking; exact PE byte counts remain null (unverified) "
            "until compiled on a Windows 11 x64 toolchain host."
        )

    if selected_pdb and other_pdb:
        pin["debugging_evidence"] = (
            f"Verified CodeView/PDB debug symbol evidence for both {selected_id} and {other_label}: "
            "dev-profile /DEBUG:FULL builds produced PDB files with the Microsoft MSF signature and "
            "PE debug directories containing RSDS CodeView records for every fixture executable."
        )
    elif selected_pdb:
        pin["debugging_evidence"] = (
            f"Verified CodeView/PDB debug symbol evidence for {selected_id}: a dev-profile "
            "/DEBUG:FULL build produced MSF PDB files and RSDS CodeView records. "
            f"Live PDB verification for {other_label} remains pending."
        )
    elif other_pdb:
        pin["debugging_evidence"] = (
            f"Verified CodeView/PDB debug symbol evidence for {other_label}: a dev-profile "
            "/DEBUG:FULL build produced MSF PDB files and RSDS CodeView records. "
            f"Live PDB verification for {selected_id} remains pending."
        )
    else:
        pin["debugging_evidence"] = (
            "Configured with CodeView /DEBUG:FULL (dev) and /PDBALTPATH:%_PDB% (release) symbol "
            "emission for WinDbg, Visual Studio Debugger, and PIX for Windows GPU captures; "
            "live Windows debugger verification is pending Windows 11 x64 host execution."
        )

    if selected_repro and other_repro:
        pin["reproducibility_evidence"] = (
            f"Verified bit-for-bit identical release artifacts across two independent clean build "
            f"directories for both {selected_id} and {other_label} using /Brepro, "
            "-ffile-prefix-map=${CMAKE_SOURCE_DIR}=., and /PDBALTPATH:%_PDB%."
        )
    elif selected_repro:
        pin["reproducibility_evidence"] = (
            f"Verified bit-for-bit identical release artifacts across two independent clean build "
            f"directories for {selected_id}. Two-clean-directory evidence for {other_label} remains "
            "pending and is not claimed."
        )
    elif other_repro:
        pin["reproducibility_evidence"] = (
            f"Verified bit-for-bit identical release artifacts across two independent clean build "
            f"directories for {other_label}. Two-clean-directory evidence for {selected_id} remains "
            "pending and is not claimed."
        )
    else:
        pin["reproducibility_evidence"] = (
            "Configured for bit-for-bit identical PE executables across independent clean build "
            "directories using /Brepro, -ffile-prefix-map=${CMAKE_SOURCE_DIR}=., and /PDBALTPATH:%_PDB%, "
            "enforced by cmake/ToolchainManifest.cmake and tools/verify_nw01.py."
        )


def _refresh_toolchain_unavailable_measurements(toolchain_manifest: dict[str, Any]) -> None:
    unavailable = [
        m
        for m in toolchain_manifest.get("unavailable_measurements", [])
        if not m["metric"].startswith("evaluated_toolchains")
    ]
    for field, _ in _BYTE_FIELDS:
        missing = [
            t["toolchain_id"]
            for t in toolchain_manifest.get("evaluated_toolchains", [])
            if t.get(field) is None
        ]
        if missing:
            unavailable.append(
                {
                    "metric": f"evaluated_toolchains[{','.join(missing)}].{field}",
                    "reason": (
                        "This toolchain fixture has not been built and measured on the pinned "
                        "Windows 11 x64 host; recorded as null rather than interpolated."
                    ),
                }
            )
    toolchain_manifest["unavailable_measurements"] = unavailable


def record_release_ledgers(
    repo_root: Path,
    binary_dir: Path,
    toolchain_id: str = "clang-cl-lld",
    *,
    deterministic_repro_verified: bool | None = None,
    pdb_debugging_verified: bool | None = None,
    fixture_execution_verified: bool | None = None,
    runtime_metrics_by_fixture: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Record measured release artifacts into the toolchain-specific size ledgers.

    Updates the specified toolchain's ledgers and byte fields. Unmeasured comparison
    toolchains remain explicitly unverified rather than being copied or interpolated.

    A toolchain is only marked verified when all three fixtures were measured AND the
    two-clean-directory reproducibility result, the CodeView/PDB debugging result, and
    successful execution of the identical release fixtures are explicitly True. When
    verification is incomplete, measured PE binaries are still preserved in the size ledgers
    and toolchain manifest with verification_status='unverified' and false evidence flags
    rather than discarding the measurements or leaving stale verified ledgers.
    """
    inventory_path = repo_root / "benchmarks" / "dependency-inventory.v1.json"
    toolchain_path = repo_root / "benchmarks" / "toolchain-manifest.v1.json"
    shader_manifest_path = repo_root / "shaders" / "manifest.json"
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    toolchain_manifest = json.loads(toolchain_path.read_text(encoding="utf-8"))
    shader_manifest = json.loads(shader_manifest_path.read_text(encoding="utf-8"))
    shader_bytes = (shader_manifest.get("shaders") or [{}])[0].get("offline_dxil_bytes")

    suffix = {
        "clang-cl-lld": "clang-cl",
        "msvc-ltcg": "msvc-ltcg",
    }.get(toolchain_id)
    if suffix is None:
        raise SizeLedgerError(f"Unknown toolchain_id '{toolchain_id}'")

    specs = [
        ("empty_player", "nw_empty_player.exe", f"empty-player-{suffix}-release.json",
         "empty_player_bytes", None),
        ("clear_present", "nw_clear_present_fixture.exe", f"clear-present-{suffix}-release.json",
         "clear_present_bytes", None),
        ("compute_shader", "nw_compute_shader_fixture.exe", f"compute-fixture-{suffix}-release.json",
         "compute_fixture_bytes", shader_bytes),
    ]

    recorded: dict[str, Any] = {}
    eval_entry = next(
        (t for t in toolchain_manifest.get("evaluated_toolchains", []) if t["toolchain_id"] == toolchain_id),
        None,
    )
    if eval_entry is None:
        raise SizeLedgerError(f"Toolchain manifest has no evaluated entry for '{toolchain_id}'")

    verification_complete = (
        deterministic_repro_verified is True
        and pdb_debugging_verified is True
        and fixture_execution_verified is True
    )
    ready_by_fixture: dict[str, tuple[Path, Path, str, str, int | None]] = {}
    missing_fixtures: list[str] = []
    for fixture_id, exe_name, ledger_name, manifest_field, dxil_bytes in specs:
        exe_path = resolve_fixture_executable(binary_dir, fixture_id, exe_name)
        ledger_path = repo_root / "benchmarks" / "ledgers" / ledger_name
        if exe_path is not None and ledger_path.exists():
            ready_by_fixture[fixture_id] = (
                exe_path,
                ledger_path,
                ledger_name,
                manifest_field,
                dxil_bytes,
            )
        else:
            missing_fixtures.append(exe_name)

    all_three_binaries_ready = len(ready_by_fixture) == len(specs)
    offline_dxil_ready = shader_bytes is not None
    all_measurements_complete = all_three_binaries_ready and offline_dxil_ready
    toolchain_verified = verification_complete and all_measurements_complete
    unverified_reason = None
    if not toolchain_verified:
        if not verification_complete:
            unverified_reason = (
                "Refusing to mark ledgers verified: two-clean-directory reproducibility and "
                "CodeView/PDB debugging evidence and successful execution of the identical "
                "release fixtures must all be explicitly verified; preserving "
                "measured binary sizes in an unverified record."
            )
        elif not all_three_binaries_ready:
            unverified_reason = (
                "Refusing to mark ledgers verified: missing release fixture executables "
                f"({', '.join(missing_fixtures)}); preserving every available measured binary "
                "in an unverified experiment record rather than reporting a completed toolchain."
            )
        else:
            unverified_reason = (
                "Refusing to mark ledgers verified: the offline DXIL payload size was not "
                "measured (DXC compilation unverified); the measured compute fixture PE bytes "
                "and every other measured binary are preserved in an unverified record."
            )

    for fixture_id, _exe_name, ledger_name, manifest_field, _dxil_bytes in specs:
        ledger_path = repo_root / "benchmarks" / "ledgers" / ledger_name
        if fixture_id in ready_by_fixture:
            exe_path, ledger_path, ledger_name, manifest_field, dxil_bytes = ready_by_fixture[fixture_id]
            ledger = record_ledger_from_pe_binary(
                exe_path,
                ledger_path,
                inventory,
                offline_dxil_bytes=dxil_bytes,
                runtime_metrics=(runtime_metrics_by_fixture or {}).get(fixture_id),
                repo_root=repo_root,
                verified=toolchain_verified,
                unverified_reason=unverified_reason,
            )
            eval_entry[manifest_field] = ledger["total_distributed_bytes"]
            recorded[fixture_id] = {
                "ledger": ledger_name,
                "verification_status": ledger["verification_status"],
                "total_distributed_bytes": ledger["total_distributed_bytes"],
                "sha256": ledger["distributed_components"][0]["sha256"],
            }
        else:
            eval_entry[manifest_field] = None
            if ledger_path.exists():
                _reset_ledger_to_unverified(
                    ledger_path,
                    unverified_reason=unverified_reason,
                    repo_root=repo_root,
                )

    if toolchain_verified:
        eval_entry["deterministic_repro_verified"] = True
        eval_entry["pdb_debugging_verified"] = True
        eval_entry["fixture_execution_verified"] = True
        eval_entry["verification_status"] = "verified"
    else:
        eval_entry["fixture_execution_verified"] = bool(fixture_execution_verified is True)
        _set_toolchain_unverified(
            eval_entry,
            repo_root,
            preserve_measured_bytes=True,
            unverified_reason=unverified_reason,
        )

    _refresh_toolchain_unavailable_measurements(toolchain_manifest)
    _derive_toolchain_evidence_text(toolchain_manifest)
    toolchain_schema_path = (repo_root or Path(__file__).resolve().parent.parent) / "schemas" / "toolchain-manifest.schema.json"
    if toolchain_schema_path.exists():
        toolchain_schema = json.loads(toolchain_schema_path.read_text(encoding="utf-8"))
        validate_instance(toolchain_manifest, toolchain_schema, toolchain_schema, path=toolchain_path.name)
        validate_semantic_invariants(toolchain_manifest, toolchain_schema_path.name, toolchain_path)
    toolchain_path.write_text(json.dumps(toolchain_manifest, indent=2) + "\n", encoding="utf-8")

    other_toolchains_unverified = any(
        t.get("verification_status") != "verified"
        for t in toolchain_manifest.get("evaluated_toolchains", [])
        if t["toolchain_id"] != toolchain_id
    )
    result: dict[str, Any] = {
        "toolchain_id": toolchain_id,
        "selected_toolchain": toolchain_manifest["selected_toolchain"]["toolchain_id"],
        "verification_status": eval_entry["verification_status"],
        "recorded_fixtures": recorded,
        "deterministic_repro_verified": eval_entry["deterministic_repro_verified"],
        "pdb_debugging_verified": eval_entry["pdb_debugging_verified"],
        "fixture_execution_verified": eval_entry.get("fixture_execution_verified", False),
        "comparison_toolchain_bytes_remain_unverified": other_toolchains_unverified,
    }
    if unverified_reason is not None:
        result["reason"] = unverified_reason
    return result


def read_only_size_comparison_report(repo_root: Path) -> dict[str, Any]:
    """Compare existing repository evidence without changing it."""
    return _compare_size_evidence(repo_root, reconcile=False)


def reconcile_legacy_size_comparison_report(repo_root: Path) -> dict[str, Any]:
    """Preserve the authored/Full v1 capture path, including manifest updates."""
    return _compare_size_evidence(repo_root, reconcile=True)


def generate_size_comparison_report(repo_root: Path) -> dict[str, Any]:
    """Generate an ordinary, read-only report of committed evidence."""
    return read_only_size_comparison_report(repo_root)


def measure_nw01_build_size(
    closure: dict[str, Any], pe: dict[str, Any], inventory: dict[str, Any], *,
    dxil_sha256: str | None, dxil_bytes: int | None,
) -> dict[str, Any]:
    """Construct fresh accounting from the measured PE; no historical ledger fields."""
    accounting = compute_distribution_accounting([{
        "name": closure["executable"], "category": "executable",
        "size_bytes": closure["size_bytes"], "sha256": closure["sha256"],
    }], inventory)
    if accounting["total_distributed_bytes"] != closure["size_bytes"]:
        raise SizeLedgerError("Fresh release PE is not fully counted")
    return {
        "fixture_id": closure["fixture_id"], "build_profile": "release",
        "measurement_status": "measured_not_physically_verified",
        **accounting,
        "executable_sections": pe["sections"],
        "embedded_dxil_sha256": dxil_sha256,
        "embedded_dxil_bytes": dxil_bytes,
        "fixture_execution_verified": False,
        "claims_64kib_achievable": False,
        "defer_minimum_size_claim_until_task": "NW-10",
    }


def _read_comparison_json(text: str, *, reconcile: bool) -> Any:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise SizeLedgerError("Duplicate JSON key in size comparison evidence")
            result[key] = value
        return result

    return json.loads(text, object_pairs_hook=None if reconcile else unique)


_COMPARISON_FIXTURES = {
    "empty_player": ("empty-player", "nw_empty_player.exe"),
    "clear_present": ("clear-present", "nw_clear_present_fixture.exe"),
    "compute_shader": ("compute-fixture", "nw_compute_shader_fixture.exe"),
}
_COMPARISON_EVIDENCE_FLAGS = (
    "fixture_execution_verified", "pdb_debugging_verified", "deterministic_repro_verified",
)


def _validate_comparison_identity(
    manifest: dict[str, Any], rows: list[tuple[Path, dict[str, Any]]]
) -> None:
    """Join each declared release ledger to its exact profile and pinned tuple."""
    entries = manifest["evaluated_toolchains"]
    evaluated = {row["toolchain_id"]: row for row in entries}
    if len(evaluated) != len(entries) or set(evaluated) != set(_TOOLCHAIN_PIN_METADATA):
        raise SizeLedgerError("Missing, duplicate or unknown evaluated toolchain ID")

    selected = manifest["selected_toolchain"]
    selected_id = selected.get("toolchain_id")
    if selected_id not in evaluated:
        raise SizeLedgerError("Selected toolchain is not an evaluated toolchain")
    versions = ("compiler_version", "linker_version")
    for tid, entry in evaluated.items():
        if any(type(entry.get(key)) is not str or not entry[key] for key in versions):
            raise SizeLedgerError(f"Missing exact compiler/linker tuple for {tid}")
        expected_status = "selected" if tid == selected_id else "retained_alternative"
        if entry.get("status") != expected_status:
            raise SizeLedgerError(f"Selected/evaluated toolchain status mismatch for {tid}")
    selected_pin = {**_TOOLCHAIN_PIN_METADATA[selected_id],
                    **{key: evaluated[selected_id][key] for key in versions}}
    if any(selected.get(key) != value for key, value in selected_pin.items()):
        raise SizeLedgerError("Selected/evaluated toolchain pin mismatch")

    suffixes = {"clang-cl-lld": "clang-cl", "msvc-ltcg": "msvc-ltcg"}
    declared = {(fx, tid): f"{stem}-{suffix}-release"
                for fx, (stem, _) in _COMPARISON_FIXTURES.items()
                for tid, suffix in suffixes.items()}
    seen = set()
    for path, row in rows:
        key = (row["fixture_id"], row["toolchain_id"])
        if key in seen:
            raise SizeLedgerError(f"Duplicate release ledger identity {key}")
        seen.add(key)
        stem = declared.get(key)
        if (stem is None or path.stem != stem or row.get("ledger_id") != f"{stem}-v1"
                or row.get("build_profile") != "release"):
            raise SizeLedgerError(f"{path.name}: wrong fixture or release profile identity")
        for version in versions:
            if row.get(version) != evaluated[key[1]][version]:
                raise SizeLedgerError(f"{path.name}: {version} differs from the exact evaluated pin")
    if seen != set(declared):
        raise SizeLedgerError(f"Missing declared release ledgers: {sorted(set(declared) - seen)}")


def _comparison_schema(repo_root: Path, name: str) -> dict[str, Any]:
    path = repo_root / "schemas" / name
    return _read_comparison_json(path.read_text(encoding="utf-8"), reconcile=False)


def _validate_read_only_rows(
    repo_root: Path, inventory: dict[str, Any], rows: list[tuple[Path, dict[str, Any]]],
) -> None:
    ledger_schema_name = "size-ledger.schema.json"
    ledger_schema = _comparison_schema(repo_root, ledger_schema_name)
    fixture_imports = {}
    for fixture_id, (_, exe_name) in _COMPARISON_FIXTURES.items():
        path = repo_root / "fixtures" / fixture_id / "fixture.json"
        fixture = _read_comparison_json(path.read_text(encoding="utf-8"), reconcile=False)
        imports = fixture.get("expected_release_imports")
        if (fixture.get("fixture_id") != fixture_id or fixture.get("executable_name") != exe_name
                or not isinstance(imports, list) or not imports
                or any(not isinstance(imp, str) or not imp for imp in imports)):
            raise SizeLedgerError(f"{path}: invalid exact release deployment contract")
        fixture_imports[fixture_id] = imports

    for path, row in rows:
        validate_instance(row, ledger_schema, ledger_schema, path=path.name)
        validate_semantic_invariants(row, ledger_schema_name, path)
        fixture_id = row["fixture_id"]
        components = row["distributed_components"]
        executable_names = [c["name"] for c in components if c["category"] == "executable"]
        if (row["verification_status"] == "verified"
                and executable_names != [_COMPARISON_FIXTURES[fixture_id][1]]):
            raise SizeLedgerError(f"{path.name}: expected exactly one canonical fixture executable")
        verify_closure(
            profile=row["build_profile"], fixture_id=fixture_id,
            imported_dlls=[imp["dll_name"] for imp in row["imports"] if not imp.get("delay_load")],
            delay_imported_dlls=[imp["dll_name"] for imp in row["imports"] if imp.get("delay_load")],
            sidecar_files=[c["name"] for c in components if c["category"] != "executable"],
            inventory=inventory, expected_fixture_release_imports=fixture_imports[fixture_id],
        )


def load_dxc_reported_versions(repo_root: Path, dxc_pin: str) -> frozenset[str]:
    """Read the exact reported identities for the selected repository DXC pin."""
    path = repo_root / "tools/nw01/tool-version-identities.json"
    mapping = _read_comparison_json(path.read_text(encoding="utf-8"), reconcile=False)
    if not isinstance(mapping, dict) or mapping.get("schema_version") != "1":
        raise SizeLedgerError("Invalid NW-01 DXC identity map schema")
    dxc = mapping.get("dxc")
    entry = dxc.get(dxc_pin) if isinstance(dxc, dict) else None
    if not isinstance(entry, dict) or re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", dxc_pin) is None:
        raise SizeLedgerError("NW-01 DXC identity map lacks the exact semantic pin")
    versions, banner, distribution = (entry.get(key) for key in (
        "reported_versions", "reported_banner", "distribution",
    ))
    identity = re.escape(dxc_pin) + r"\.(?:0|[1-9][0-9]*)"
    if (not isinstance(versions, list) or not versions
            or any(not isinstance(version, str) or re.fullmatch(identity, version) is None
                   for version in versions)
            or len(set(versions)) != len(versions)
            or not isinstance(distribution, str) or not distribution.strip()
            or not isinstance(banner, str)):
        raise SizeLedgerError("Malformed or ambiguous NW-01 DXC identity map")
    banner_tokens = re.findall(r"(?<![0-9.])[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+(?![0-9.])", banner)
    if len(banner_tokens) != 1 or banner_tokens[0] not in versions:
        raise SizeLedgerError("Contradictory reported banner in NW-01 DXC identity map")
    return frozenset(versions)


def _validate_verified_compute_accounting(
    repo_root: Path, manifest: dict[str, Any], dxc_pin: str,
    rows: list[tuple[Path, dict[str, Any]]],
) -> None:
    verified = [(path, row) for path, row in rows
                if row["fixture_id"] == "compute_shader" and row["verification_status"] == "verified"]
    if not verified:
        return
    source_path = "shaders/compute_fixture.hlsl"
    identity = {
        "shader_id": "compute_fixture_cs", "entry_point": "CSMain", "target_profile": "cs_6_0",
        "runtime_compilation_used": False, "agility_sdk_required": False,
    }
    manifest_shaders = manifest.get("shaders", [])
    if manifest.get("verification_status") != "verified" or len(manifest_shaders) != 1:
        raise SizeLedgerError("Verified compute ledger requires one verified offline shader manifest entry")
    entry = manifest_shaders[0]
    measured_version = entry.get("measured_dxc_version")
    reported_versions = load_dxc_reported_versions(repo_root, dxc_pin)
    if (entry.get("compiled_offline_with_dxc") is not True
            or entry.get("source_path") != source_path
            or entry.get("pinned_dxc_version") != dxc_pin
            or not isinstance(measured_version, str)
            or measured_version not in reported_versions
            or entry.get("dxc_flags") != [
                "-T", "cs_6_0", "-E", "CSMain", "-HV", "2021", "-O3",
                "-Qstrip_reflect", "-Qstrip_debug",
            ]
            or any(entry.get(key) is not False for key in (
                "requires_sm_6_6_heap_indexing", "requires_enhanced_barriers",
                "requires_mesh_shaders", "requires_ray_tracing",
            ))
            or any(entry.get(key) != value or type(entry.get(key)) is not type(value)
                   for key, value in identity.items())):
        raise SizeLedgerError("Verified compute ledger requires the canonical offline DXC shader contract")
    payload_size = entry.get("offline_dxil_bytes")
    payload_sha = entry.get("offline_dxil_sha256")
    if (type(payload_size) is not int or payload_size <= 0 or not isinstance(payload_sha, str)
            or re.fullmatch(r"[0-9a-f]{64}", payload_sha) is None):
        raise SizeLedgerError("Verified compute ledger requires measured offline DXIL bytes and digest")
    source = (repo_root / source_path).read_bytes()
    if (not source or type(entry.get("hlsl_source_bytes")) is not int
            or entry["hlsl_source_bytes"] != len(source)
            or entry.get("hlsl_sha256") != hashlib.sha256(source).hexdigest()):
        raise SizeLedgerError("Verified compute ledger requires exact canonical HLSL source evidence")
    for path, row in verified:
        shaders = row["shaders"]
        if len(shaders) != 1 or any(shaders[0].get(key) != value for key, value in identity.items()):
            raise SizeLedgerError(f"{path.name}: expected exactly one canonical offline compute shader")
        shader = shaders[0]
        if shader["hlsl_source_bytes"] != len(source):
            raise SizeLedgerError(f"{path.name}: compute ledger HLSL source size differs from the verified source")
        if (shader["offline_dxil_bytes"] != payload_size
                or shader["embedded_in_executable_bytes"] != payload_size):
            raise SizeLedgerError(f"{path.name}: measured and embedded DXIL bytes must match the verified manifest")


def _compare_size_evidence(repo_root: Path, *, reconcile: bool) -> dict[str, Any]:
    inventory_path = repo_root / "benchmarks" / "dependency-inventory.v1.json"
    toolchain_path = repo_root / "benchmarks" / "toolchain-manifest.v1.json"
    shader_manifest_path = repo_root / "shaders" / "manifest.json"

    inventory = _read_comparison_json(inventory_path.read_text(encoding="utf-8"), reconcile=reconcile)
    original_manifest_text = toolchain_path.read_text(encoding="utf-8")
    toolchain_manifest = _read_comparison_json(original_manifest_text, reconcile=reconcile)
    shader_manifest = _read_comparison_json(shader_manifest_path.read_text(encoding="utf-8"), reconcile=reconcile)
    shader_by_id = {s["shader_id"]: s for s in shader_manifest.get("shaders", [])}

    inbox_dlls = {item["dll_name"].lower() for item in inventory.get("inbox_windows_allowlist", [])}
    driver_dlls = {
        item["dll_name"].lower() for item in inventory.get("installed_display_driver_allowlist", [])
    }

    ledger_dir = repo_root / "benchmarks" / "ledgers"
    ledgers_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    rows = [(path, _read_comparison_json(path.read_text(encoding="utf-8"), reconcile=reconcile))
            for path in sorted(ledger_dir.glob("*.json"))]
    if not reconcile:
        _validate_comparison_identity(toolchain_manifest, rows)
        inventory_schema_name = "dependency-inventory.schema.json"
        inventory_schema = _comparison_schema(repo_root, inventory_schema_name)
        validate_instance(inventory, inventory_schema, inventory_schema, path=inventory_path.name)
        validate_semantic_invariants(inventory, inventory_schema_name, inventory_path)
        manifest_schema_name = "toolchain-manifest.schema.json"
        manifest_schema = _comparison_schema(repo_root, manifest_schema_name)
        validate_instance(toolchain_manifest, manifest_schema, manifest_schema, path=toolchain_path.name)
        _validate_read_only_rows(repo_root, inventory, rows)
        _validate_verified_compute_accounting(
            repo_root, shader_manifest, toolchain_manifest["pinned_dependencies"]["dxc_version"], rows,
        )

    for ledger_path, ledger in rows:
        key = (ledger["fixture_id"], ledger["toolchain_id"])
        ledgers_by_key[key] = ledger
        status = ledger.get("verification_status")

        # Verify budget claim policy
        policy = ledger.get("budget_claim_policy", {})
        if policy.get("claims_64kib_achievable") is not False:
            raise SizeLedgerError(f"{ledger_path.name}: must not claim 64 KiB is achievable before NW-10")
        if policy.get("defer_minimum_size_claim_until_task") != "NW-10":
            raise SizeLedgerError(f"{ledger_path.name}: must defer minimum size claim until NW-10")

        # Verify excluded components are strictly in allowlists
        for exc in ledger.get("excluded_system_components", []):
            exc_name = exc["name"].lower()
            basis = exc["exclusion_basis"]
            if basis == "windows_11_inbox_os_component" and exc_name not in inbox_dlls:
                raise SizeLedgerError(f"{ledger_path.name}: '{exc_name}' is not a documented Windows inbox DLL")
            if basis == "installed_display_driver_component" and exc_name not in driver_dlls:
                raise SizeLedgerError(f"{ledger_path.name}: '{exc_name}' is not a documented display driver DLL")

        unavailable_metrics = {m["metric"] for m in ledger.get("unavailable_measurements", [])}

        if status == "verified":
            if ledger.get("total_distributed_bytes") is None:
                raise SizeLedgerError(f"{ledger_path.name}: verified ledger must have non-null total_distributed_bytes")
            counted_sum = sum(
                c["size_bytes"]
                for c in ledger.get("distributed_components", [])
                if c.get("counted_in_total_distributed_bytes")
            )
            if counted_sum != ledger["total_distributed_bytes"]:
                raise SizeLedgerError(
                    f"{ledger_path.name}: total_distributed_bytes ({ledger['total_distributed_bytes']}) "
                    f"!= sum of distributed_components ({counted_sum})"
                )
        elif status == "unverified":
            if ledger.get("total_distributed_bytes") is None:
                if "total_distributed_bytes" not in unavailable_metrics:
                    raise SizeLedgerError(
                        f"{ledger_path.name}: unverified ledger must list 'total_distributed_bytes' in unavailable_measurements"
                    )
            else:
                if not ledger.get("unverified_reason"):
                    raise SizeLedgerError(
                        f"{ledger_path.name}: unverified ledger with preserved byte measurements must record unverified_reason"
                    )
                counted_sum = sum(
                    c["size_bytes"]
                    for c in ledger.get("distributed_components", [])
                    if c.get("counted_in_total_distributed_bytes")
                )
                if counted_sum != ledger["total_distributed_bytes"]:
                    raise SizeLedgerError(
                        f"{ledger_path.name}: total_distributed_bytes ({ledger['total_distributed_bytes']}) "
                        f"!= sum of distributed_components ({counted_sum})"
                    )
        else:
            raise SizeLedgerError(f"{ledger_path.name}: unexpected verification_status '{status}'")

        # Verify shader accounting matches shaders/manifest.json
        if ledger["fixture_id"] == "compute_shader":
            shaders = ledger.get("shaders", [])
            if not shaders:
                raise SizeLedgerError(f"{ledger_path.name}: compute_shader ledger must record offline shader")
            for sh in shaders:
                ref_sh = shader_by_id.get(sh["shader_id"])
                if not ref_sh:
                    raise SizeLedgerError(f"{ledger_path.name}: unknown shader_id '{sh['shader_id']}'")
                if status == "verified" and ref_sh["offline_dxil_bytes"] is None:
                    raise SizeLedgerError(
                        f"{ledger_path.name}: verified compute ledger requires measured "
                        "shaders/manifest.json offline_dxil_bytes"
                    )
                if (
                    sh["offline_dxil_bytes"] is not None
                    and ref_sh["offline_dxil_bytes"] is not None
                    and sh["offline_dxil_bytes"] != ref_sh["offline_dxil_bytes"]
                ):
                    raise SizeLedgerError(
                        f"{ledger_path.name}: shader byte mismatch ({sh['offline_dxil_bytes']} != {ref_sh['offline_dxil_bytes']})"
                    )
                if sh["runtime_compilation_used"] or sh["agility_sdk_required"]:
                    raise SizeLedgerError(f"{ledger_path.name}: offline shader must not use runtime DXC or Agility SDK")

    eval_by_id = {
        t["toolchain_id"]: t for t in toolchain_manifest.get("evaluated_toolchains", [])
    }
    fixtures = ["empty_player", "clear_present", "compute_shader"]
    comparisons: list[dict[str, Any]] = []
    for fixture_id in fixtures:
        clang_ledger = ledgers_by_key.get((fixture_id, "clang-cl-lld"))
        msvc_ledger = ledgers_by_key.get((fixture_id, "msvc-ltcg"))
        if not clang_ledger or not msvc_ledger:
            raise SizeLedgerError(f"Missing clang-cl-lld or msvc-ltcg ledger for fixture '{fixture_id}'")

        clang_bytes = clang_ledger["total_distributed_bytes"]
        msvc_bytes = msvc_ledger["total_distributed_bytes"]
        both_measured = (clang_bytes is not None) and (msvc_bytes is not None)
        pair_verified = (
            clang_ledger["verification_status"] == "verified"
            and msvc_ledger["verification_status"] == "verified"
            and eval_by_id["clang-cl-lld"].get("fixture_execution_verified") is True
            and eval_by_id["msvc-ltcg"].get("fixture_execution_verified") is True
        )
        smaller_on_fixture: str | None = None
        if both_measured and (reconcile or pair_verified):
            if clang_bytes < msvc_bytes:
                smaller_on_fixture = "clang-cl-lld"
            elif msvc_bytes < clang_bytes:
                smaller_on_fixture = "msvc-ltcg"
            else:
                smaller_on_fixture = "tie"

        clang_imports = sorted(
            {canonical_inbox_dll(imp["dll_name"]) for imp in clang_ledger["imports"]}
        )
        msvc_imports = sorted(
            {canonical_inbox_dll(imp["dll_name"]) for imp in msvc_ledger["imports"]}
        )
        if clang_imports != msvc_imports:
            raise SizeLedgerError(
                f"Import closure mismatch between clang-cl-lld ({clang_imports}) and msvc-ltcg ({msvc_imports}) on {fixture_id}"
            )

        clang_text = next(
            (s["raw_size_bytes"] for s in clang_ledger["executable_sections"] if s["name"] == ".text"),
            None,
        )
        msvc_text = next(
            (s["raw_size_bytes"] for s in msvc_ledger["executable_sections"] if s["name"] == ".text"),
            None,
        )

        comparisons.append(
            {
                "fixture_id": fixture_id,
                "verification_status": "verified" if pair_verified else "unverified",
                "clang_cl_lld_bytes": clang_bytes,
                "msvc_ltcg_bytes": msvc_bytes,
                "delta_msvc_minus_clang_bytes": (msvc_bytes - clang_bytes) if both_measured else None,
                "smaller_toolchain": smaller_on_fixture,
                "clang_cl_text_raw_bytes": clang_text,
                "msvc_ltcg_text_raw_bytes": msvc_text,
                "identical_import_closure": True,
                "imports": clang_imports,
            }
        )

    selection_reconciled = False
    if reconcile:
        # Reconcile the manifest with the actually recorded ledger measurements before
        # cross-checking. A stale manifest must never force a fixed compiler choice or make a
        # valid MSVC/LTCG-win comparison fail merely because the manifest still named clang-cl.
        manifest_changed = _sync_evaluated_toolchains_from_ledgers(
            toolchain_manifest, ledgers_by_key
        )
        measured_selection = _select_toolchain_from_ledgers(
            toolchain_manifest, ledgers_by_key, fixtures
        )
        if measured_selection is not None:
            previous_selection = toolchain_manifest.get("selected_toolchain", {}).get(
                "toolchain_id"
            )
            _apply_selected_toolchain_pin(toolchain_manifest, measured_selection)
            selection_reconciled = previous_selection != measured_selection
        if measured_selection is not None or manifest_changed:
            _derive_toolchain_evidence_text(toolchain_manifest)
            updated_manifest_text = json.dumps(toolchain_manifest, indent=2) + "\n"
            if updated_manifest_text != original_manifest_text:
                toolchain_schema = repo_root / "schemas" / "toolchain-manifest.schema.json"
                if toolchain_schema.exists():
                    schema = json.loads(toolchain_schema.read_text(encoding="utf-8"))
                    validate_instance(
                        toolchain_manifest, schema, schema, path=toolchain_path.name
                    )
                    validate_semantic_invariants(
                        toolchain_manifest, toolchain_schema.name, toolchain_path
                    )
                toolchain_path.write_text(updated_manifest_text, encoding="utf-8")

    # Cross-check against toolchain-manifest.v1.json evaluated_toolchains
    toolchain_ids = [t["toolchain_id"] for t in toolchain_manifest.get("evaluated_toolchains", [])]
    eligible_ids = []
    for tid in toolchain_ids:
        all_tid_ledgers_verified = all(
            ledgers_by_key[(fx, tid)]["verification_status"] == "verified"
            for fx in fixtures
        )
        if not reconcile:
            complete = all(eval_by_id[tid].get(flag) is True for flag in _COMPARISON_EVIDENCE_FLAGS)
            if all_tid_ledgers_verified != complete:
                raise SizeLedgerError(f"Verified ledgers and required evidence disagree for {tid}")
            if all_tid_ledgers_verified and complete and eval_by_id[tid]["deployment_closure_identical"] is True:
                eligible_ids.append(tid)
        expected_tid_status = (
            "verified"
            if all_tid_ledgers_verified
            and eval_by_id[tid].get("fixture_execution_verified") is True
            else "unverified"
        )
        if eval_by_id[tid].get("verification_status") != expected_tid_status:
            raise SizeLedgerError(
                f"Toolchain manifest verification_status mismatch for {tid}: "
                f"expected '{expected_tid_status}', got '{eval_by_id[tid].get('verification_status')}'"
            )
    comparison_byte_key = {
        "clang-cl-lld": "clang_cl_lld_bytes",
        "msvc-ltcg": "msvc_ltcg_bytes",
    }
    for comp in comparisons:
        fx = comp["fixture_id"]
        field = "compute_fixture_bytes" if fx == "compute_shader" else f"{fx}_bytes"
        for tid, comparison_key in comparison_byte_key.items():
            if eval_by_id[tid][field] != comp[comparison_key]:
                raise SizeLedgerError(f"Toolchain manifest mismatch for {tid}.{field}")

    selected_id = toolchain_manifest["selected_toolchain"]["toolchain_id"]
    complete_comparison = all(c["verification_status"] == "verified" for c in comparisons)
    if reconcile:
        eligible_ids = toolchain_ids if complete_comparison else []
    else:
        complete_comparison = len(eligible_ids) == len(toolchain_ids)
    eligible = [
        (tid, sum(int(ledgers_by_key[(fx, tid)]["total_distributed_bytes"]) for fx in fixtures))
        for tid in eligible_ids
    ]
    eligible_winner = _winner_from_eligible(toolchain_manifest, eligible)
    if eligible_winner is not None and selected_id != eligible_winner:
        action = ("after measurement reconciliation" if reconcile else
                  "without rewriting evidence; review the authored selection")
        reason = "smaller verified" if complete_comparison else "only eligible"
        raise SizeLedgerError(
            f"Toolchain manifest selected_toolchain is '{selected_id}', but measured "
            f"comparison shows '{eligible_winner}' is the {reason} configuration {action}"
        )
    if complete_comparison:
        rationale = toolchain_manifest["selected_toolchain"].get("selection_rationale", "")
        other_id = next((tid for tid in toolchain_ids if tid != selected_id), None)
        if other_id and f"{other_id} is larger on every fixture" in rationale:
            selected_key = comparison_byte_key[selected_id]
            other_key = comparison_byte_key[other_id]
            if not all(int(c[selected_key]) < int(c[other_key]) for c in comparisons):
                raise SizeLedgerError(
                    f"Toolchain manifest selection_rationale claims '{other_id} is larger on every fixture', "
                    "which contradicts the recorded fixture byte measurements"
                )

    report = {
        "selected_toolchain": selected_id,
        "smaller_verified_toolchain": eligible_winner if complete_comparison else None,
        "selection_reconciled": selection_reconciled,
        "selection_basis": (
            "smallest verified aggregate distributed bytes across empty_player, "
            "clear_present, and compute_shader"
        ),
        "claims_64kib_achievable": False,
        "defer_minimum_size_claim_until_task": "NW-10",
        "fixture_comparisons": comparisons,
    }
    if not reconcile:
        validate_semantic_invariants(toolchain_manifest, manifest_schema_name, toolchain_path)
        report.update(
            comparison_status="verified" if complete_comparison else "incomplete",
            eligible_toolchains=eligible_ids,
            ledgers_verified=sum(row["verification_status"] == "verified" for _, row in rows),
        )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate and verify NW-01 size ledgers and toolchain comparison.")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument(
        "--record-release-build",
        type=Path,
        default=None,
        help="Directory of built release executables to record into measured size ledgers",
    )
    parser.add_argument(
        "--toolchain-id",
        choices=["clang-cl-lld", "msvc-ltcg"],
        default="clang-cl-lld",
    )
    parser.add_argument(
        "--deterministic-repro-verified",
        action="store_true",
        default=None,
        help="Assert that two independent clean-directory builds produced identical hashes",
    )
    parser.add_argument(
        "--pdb-debugging-verified",
        action="store_true",
        default=None,
        help="Assert that dev /DEBUG:FULL CodeView/PDB evidence was verified for this toolchain",
    )
    parser.add_argument(
        "--fixture-execution-verified",
        action="store_true",
        default=None,
        help="Assert that the identical release fixtures executed successfully for this toolchain",
    )
    args = parser.parse_args(argv)

    try:
        if args.record_release_build is not None:
            recorded = record_release_ledgers(
                args.repo_root,
                args.record_release_build,
                args.toolchain_id,
                deterministic_repro_verified=args.deterministic_repro_verified,
                pdb_debugging_verified=args.pdb_debugging_verified,
                fixture_execution_verified=args.fixture_execution_verified,
            )
            report = {"recorded": recorded,
                      "comparison": reconcile_legacy_size_comparison_report(args.repo_root)}
        else:
            report = read_only_size_comparison_report(args.repo_root)
        print(json.dumps(report, indent=2))
        return 0
    except Exception as exc:
        print(f"[NW-LEDGER-ERR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
