#!/usr/bin/env python3
"""Measure exact NW-10 Windows PE linker-elimination and compact-decoder costs."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Mapping

import dependency_check
import nw05_export
import nw10_compact as compact
from ci.release_inputs import cache_entries


FORMAT = "nw10-windows-pe-ledger"
VERSION = 1
INVALIDATED_GRADIENT_SHA256 = "76c13bcc21da3a17b10b912f5e8ff4270f64749c74b347f174b519cbdd8c96bb"
REPO_ROOT = Path(__file__).resolve().parents[1]
DECODER_CONFIGURATION = {
    "CMAKE_GENERATOR": "Ninja", "CMAKE_BUILD_TYPE": "MinSizeRel",
    "NW_ACTIVE_TOOLCHAIN_ID": "msvc-ltcg", "NW_BUILD_PROFILE": "release",
    "NW_ENFORCE_PINNED_TOOLCHAIN": "ON", "NW_USE_INBOX_UCRT": "ON",
    "NW_ENABLE_CRT_ELIMINATION_EXPERIMENT": "OFF",
    "NW_ENABLE_UNSAFE_SECTION_MERGE_EXPERIMENT": "OFF",
    "NW07_CAPTURE_CONTROLS": "OFF", "NW13_NATIVE_UHD_READER": "OFF",
    "NW05_FROZEN_EMBEDDED_SPECIALIZATION": "OFF",
    "NW_GENERATED_PLAYER_AUDIO": "OFF", "NW_AUDIO_MEASURE_SYNTHESIS_ONLY": "OFF",
}
DECODER_TOOLS = {
    "CMAKE_COMMAND": "cmake.exe", "CMAKE_CXX_COMPILER": "cl.exe",
    "CMAKE_LINKER": "link.exe", "NW_DXC_EXECUTABLE": "dxc.exe",
    "CMAKE_MAKE_PROGRAM": "ninja.exe", "CMAKE_TOOLCHAIN_FILE": "msvc-x64.cmake",
}


def _json_digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _pinned_configuration() -> dict[str, str]:
    manifest = json.loads((REPO_ROOT / "benchmarks/toolchain-manifest.v1.json").read_text(encoding="utf-8"))
    evaluated = {row["toolchain_id"]: row for row in manifest["evaluated_toolchains"]}
    pins = manifest["pinned_dependencies"]
    return {
        "NW_PINNED_TOOLCHAIN_ID": manifest["selected_toolchain"]["toolchain_id"],
        "NW_PINNED_CLANG_VERSION": evaluated["clang-cl-lld"]["compiler_version"],
        "NW_PINNED_MSVC_VERSION": evaluated["msvc-ltcg"]["compiler_version"],
        "NW_PINNED_MSVC_LINKER_VERSION": evaluated["msvc-ltcg"]["linker_version"],
        "NW_PINNED_WINDOWS_SDK_VERSION": pins["windows_sdk_version"],
        "NW_PINNED_DXC_VERSION": pins["dxc_version"],
        "NW_PINNED_CMAKE_VERSION": pins["cmake_version"],
        "NW_PINNED_NINJA_VERSION": pins["ninja_version"],
        "NW_MIN_TESTED_WINDOWS_BUILD": manifest.get("intended_minimum_windows_build", manifest["minimum_tested_windows_build"]),
    }


def _ninja_tokens(value: str) -> list[str]:
    """Split Ninja build paths, including escaped spaces/drive colons/dollars."""
    tokens, word = [], []
    index = 0
    while index < len(value):
        char = value[index]
        if char == "$" and index + 1 < len(value) and value[index + 1] in " $:":
            word.append(value[index + 1])
            index += 2
            continue
        if char.isspace() or char in ":|":
            if word:
                tokens.append("".join(word))
                word = []
            if char in ":|":
                if char == "|" and value[index:index + 2] == "||":
                    tokens.append("||")
                    index += 2
                    continue
                tokens.append(char)
        else:
            word.append(char)
        index += 1
    if word:
        tokens.append("".join(word))
    return tokens


def _ninja_edges(text: str) -> dict[str, dict[str, Any]]:
    # CMake emits wrapped build statements with Ninja's escaped newline.
    text = re.sub(r"(?<!\$)\$\r?\n[ \t]*", "", text)
    edges = {}
    current = None
    for line in text.splitlines():
        if line.startswith("build "):
            tokens = _ninja_tokens(line[6:])
            if ":" not in tokens:
                raise ValueError("malformed generated Ninja build edge")
            separator = tokens.index(":")
            # Canonicalize only parsed path tokens. Backslashes in command
            # bindings or macro string literals are not path separators.
            outputs = [token.replace("\\", "/") for token in tokens[:separator] if token != "|"]
            rhs = tokens[separator + 1:]
            if not outputs or not rhs:
                raise ValueError("empty generated Ninja build edge")
            current = {"rule": rhs[0], "inputs": [], "implicit": [], "bindings": {}}
            kind = "inputs"
            for token in rhs[1:]:
                if token == "||":
                    break  # Scheduling dependencies do not supply linked objects.
                if token == "|":
                    kind = "implicit"
                else:
                    current[kind].append(token.replace("\\", "/"))
            for output in outputs:
                if output in edges:
                    raise ValueError("duplicate generated Ninja output")
                edges[output] = current
        elif line[:1].isspace() and current is not None:
            binding = re.fullmatch(r"\s+([A-Za-z0-9_]+) = (.*)", line)
            if binding:
                key, value = binding.groups()
                if key in current["bindings"]:
                    raise ValueError("duplicate generated Ninja edge binding")
                current["bindings"][key] = value
        elif line and not line.startswith("#"):
            current = None
    return edges


def _decoder_graph(root: Path, template: Path, enabled: bool, *, windows: bool = True) -> dict[str, Any]:
    """Bind compile/link properties to the measured PE's actual Ninja closure."""
    edges = _ninja_edges((root / "build.ninja").read_text(encoding="utf-8"))
    target = template.relative_to(root).as_posix()
    owners = ("nw_procedural_image_player", "nw_player_bootstrap", "nw_package_player")
    rule_pattern = re.compile(r"CXX_(COMPILER|STATIC_LIBRARY_LINKER|EXECUTABLE_LINKER)__(" +
                              "|".join(owners) + r")(?:_scanned|_unscanned)?_MinSizeRel")
    if target not in edges or not edges[target]["rule"].startswith("CXX_EXECUTABLE_LINKER__nw_procedural_image_player_"):
        raise ValueError("matched decoder measured template has no actual Ninja player link edge")
    graph, raw_bindings, visited = {}, {}, set()
    extra = set()
    reader = None
    macros = {}

    def normalized(value: str) -> str:
        for path, replacement in ((root.resolve(), "<BUILD>"), (REPO_ROOT.resolve(), "<SOURCE>")):
            for spelling in (str(path), path.as_posix(), str(path).replace("/", "\\")):
                value = value.replace(spelling, replacement)
        return value

    def visit(output: str):
        nonlocal reader, macros
        if output in visited:
            return
        visited.add(output)
        edge = edges.get(output)
        match = rule_pattern.fullmatch(edge["rule"]) if edge else None
        if match is None:
            raise ValueError("matched decoder closure has a missing or foreign compile/link edge")
        operation, owner = match.groups()
        bindings = dict(edge["bindings"])
        if operation == "COMPILER":
            definitions = bindings.get("DEFINES", "") + " " + bindings.get("FLAGS", "")
            if re.search(r"(?<!\S)[/-]U(?:NW13_NATIVE_UHD_READER|NW10_COMPACT_PACKAGE|NW05_FROZEN_EMBEDDED_SPECIALIZATION)(?!\S)", definitions):
                raise ValueError("matched decoder actual compile edge undefines a required scope macro")
            values = {}
            for key, value in re.findall(r"(?<!\S)[/-]D(NW[A-Za-z0-9_]+)(?:=([^\s]+))?", definitions):
                values.setdefault(key, []).append(value or "1")
            if values.get("NW13_NATIVE_UHD_READER") != ["0"]:
                raise ValueError("matched decoder actual compile edge must define NW13_NATIVE_UHD_READER=0")
            expected_compact = [str(int(enabled))] if owner != "nw_procedural_image_player" else None
            if values.get("NW10_COMPACT_PACKAGE") != expected_compact:
                raise ValueError("matched decoder actual compile edge has the wrong NW10_COMPACT_PACKAGE definition")
            if values.get("NW05_FROZEN_EMBEDDED_SPECIALIZATION", ["0"]) != ["0"]:
                raise ValueError("matched decoder actual compile edge enables frozen specialization")
            source = [normalized(item) for item in edge["inputs"]]
            if (len(source) != 1 or not source[0].startswith("<SOURCE>/") or
                    ".." in source[0].split("/") or
                    output not in {f"CMakeFiles/{owner}.dir/{source[0][len('<SOURCE>/'):]}.{extension}"
                                   for extension in ("obj", "o")}):
                raise ValueError("matched decoder compile edge has a foreign source or object owner")
            if source == ["<SOURCE>/src/package/nwp_format.cpp"] and owner == "nw_package_player":
                if reader is not None:
                    raise ValueError("matched decoder closure has duplicate package-reader compilation")
                reader, macros = output, {"NW13_NATIVE_UHD_READER": "0", "NW10_COMPACT_PACKAGE": str(int(enabled))}
            if source == ["<SOURCE>/src/package/nw_compact.cpp"]:
                if owner not in ("nw_player_bootstrap", "nw_package_player") or not enabled:
                    raise ValueError("matched decoder closure has an unexpected compact object")
                extra.add(output)
            for key in ("DEFINES", "FLAGS"):
                bindings[key] = re.sub(r"(?<!\S)[/-]DNW10_COMPACT_PACKAGE=[01](?!\S)", "", bindings.get(key, ""))
                bindings[key] = " ".join(bindings[key].split())
        if output == target:
            libraries = bindings.get("LINK_LIBRARIES", "").split()
            cabinet = [item for item in libraries if item.strip('"').casefold() == "cabinet.lib"]
            if len(cabinet) != (int(enabled) if windows else 0):
                raise ValueError("matched decoder player link has unexpected cabinet import-library selection")
            bindings["LINK_LIBRARIES"] = " ".join(item for item in libraries if item not in cabinet)
        selected = {key: normalized(bindings.get(key, "")) for key in (
            "DEFINES", "FLAGS", "INCLUDES", "LINK_FLAGS", "LANGUAGE_COMPILE_FLAGS",
            "LINK_LIBRARIES", "LINK_PATH", "LINK_PATHS", "LAUNCHER", "CODE_CHECK", "PRE_LINK", "POST_BUILD")}
        raw_bindings[output] = selected
        graph[output] = {"rule": edge["rule"], "owner": owner,
                         "inputs": [normalized(item) for item in edge["inputs"]],
                         "implicit": [normalized(item) for item in edge["implicit"]],
                         "bindings_sha256": _json_digest(selected)}
        if operation != "COMPILER":
            for dependency in edge["inputs"] + edge["implicit"]:
                if dependency in edges or dependency.lower().endswith((".obj", ".o")):
                    visit(dependency)

    visit(target)
    if reader is None or {row["owner"] for row in graph.values()} != set(owners):
        raise ValueError("matched decoder actual player closure is missing its package reader or bootstrap")
    expected_extra = {f"CMakeFiles/{owner}.dir/src/package/nw_compact.cpp" for owner in owners[1:]}
    actual_extra = {re.sub(r"\.(?:obj|o)$", "", item) for item in extra}
    if actual_extra != (expected_extra if enabled else set()):
        raise ValueError("matched decoder compact-only object closure differs from the intended two archives")
    for output in extra:
        owner = graph[output]["owner"]
        reference = reader if owner == "nw_package_player" else next((name for name, row in graph.items()
            if row["owner"] == owner and row["inputs"] == ["<SOURCE>/src/player/package_loader.cpp"]), None)
        if reference is None or raw_bindings[output] != raw_bindings[reference]:
            raise ValueError("matched decoder extra object does not use its archive's common compile settings")
    compact_edges = {key: graph[key] for key in sorted(extra)}
    shared = {key: {**row, "inputs": [item for item in row["inputs"] if item not in extra],
                   "implicit": [item for item in row["implicit"] if item not in extra]}
              for key, row in graph.items() if key not in extra}
    return {"root": target, "reader_compile_edge": reader, "reader_defines": macros,
            "shared_edges": shared, "compact_only_edges": compact_edges}


def _decoder_configuration(template: Path, enabled: bool) -> dict[str, Any]:
    """Inspect each actual decoder template tree, separate from ordinary shipping."""
    root = nw05_export._cmake_build_root_from_template(template)
    entries = cache_entries(root)
    expected = {**DECODER_CONFIGURATION, **_pinned_configuration(),
                "NW10_COMPACT_PACKAGE": "ON" if enabled else "OFF"}
    for key, value in expected.items():
        if entries.get(key, (None, None))[1] != value:
            raise ValueError(f"matched decoder configuration mismatch: {key}")
    home = entries.get("CMAKE_HOME_DIRECTORY", (None, ""))[1]
    if not home or Path(home).resolve() != REPO_ROOT.resolve():
        raise ValueError("matched decoder template has a foreign source directory")
    for key, (kind, value) in entries.items():
        if key.startswith("NW") and kind == "BOOL" and value not in ("ON", "OFF"):
            raise ValueError(f"matched decoder has noncanonical Boolean configuration: {key}")
        if key.startswith("NW") and kind != "BOOL" and value and any(
            marker in key for marker in ("GENERATED", "PAYLOAD", "ASSETS", "EMBEDDED")
        ):
            raise ValueError(f"matched decoder template has foreign generated/payload settings: {key}")

    effective = {key: value for key, (kind, value) in entries.items()
                 if key in expected or (key.startswith("NW") and kind == "BOOL")
                 or key.startswith("NW_PINNED_") or key == "NW_WINDOWS_SDK_VERSION"}
    cache_flags = {key: value for key, (_, value) in entries.items()
                   if key.startswith(("CMAKE_CXX_FLAGS", "CMAKE_EXE_LINKER_FLAGS", "CMAKE_STATIC_LINKER_FLAGS"))}
    if not all(key in cache_flags for key in ("CMAKE_CXX_FLAGS", "CMAKE_EXE_LINKER_FLAGS")):
        raise ValueError("matched decoder compile/link cache flags are missing")
    generated_graph = _decoder_graph(root, template, enabled)

    # Do not resolve missing cached tools from PATH: both trees must identify
    # the actual configured, pinned tools. Hash bytes without publishing paths.
    tools = {}
    paths = {**DECODER_TOOLS, "NW_TOOLCHAIN_MANIFEST_JSON": "toolchain-manifest.v1.json"}
    for key, name in paths.items():
        value = entries.get(key, (None, ""))[1]
        path = Path(value)
        if (not value or not path.is_absolute() or not path.is_file()
                or path.stat().st_size == 0 or path.name.casefold() != name):
            raise ValueError(f"matched decoder has missing or foreign configured tool: {key}")
        owned = {"CMAKE_TOOLCHAIN_FILE": REPO_ROOT / "cmake/toolchains/msvc-x64.cmake",
                 "NW_TOOLCHAIN_MANIFEST_JSON": REPO_ROOT / "benchmarks/toolchain-manifest.v1.json"}
        if key in owned and path.resolve() != owned[key].resolve():
            raise ValueError(f"matched decoder has foreign source-owned tool: {key}")
        with path.open("rb") as stream:
            tools[key] = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"effective_configuration": effective, "tools_sha256": tools,
            "cache_flags_sha256": _json_digest(cache_flags),
            "generated_flags_sha256": _json_digest(generated_graph["shared_edges"]),
            "generated_graph": generated_graph}


def matched_decoder_scope(on_template: Path, off_template: Path,
                          on_pe: Mapping[str, Any], off_pe: Mapping[str, Any]) -> dict[str, Any]:
    on = _decoder_configuration(on_template, True)
    off = _decoder_configuration(off_template, False)
    for key in ("tools_sha256", "cache_flags_sha256", "generated_flags_sha256"):
        if on[key] != off[key]:
            raise ValueError(f"unmatched decoder control: {key}")
    on_options = {key: value for key, value in on["effective_configuration"].items() if key != "NW10_COMPACT_PACKAGE"}
    off_options = {key: value for key, value in off["effective_configuration"].items() if key != "NW10_COMPACT_PACKAGE"}
    if on_options != off_options:
        raise ValueError("unmatched decoder control: effective configuration differs beyond NW10_COMPACT_PACKAGE")
    proof = {"format": "nw10-matched-decoder-scope", "version": 1, "status": "verified",
             "only_configuration_delta": "NW10_COMPACT_PACKAGE",
             "decoder_on": {"template_sha256": on_pe["sha256"], **on},
             "decoder_off": {"template_sha256": off_pe["sha256"], **off}}
    return {**proof, "sha256": _json_digest(proof)}

# IMAGE_DLLCHARACTERISTICS_* values that the release profile must retain.
MITIGATION_HIGH_ENTROPY_VA = 0x0020
MITIGATION_DYNAMIC_BASE = 0x0040
MITIGATION_NX_COMPAT = 0x0100
MITIGATION_GUARD_CF = 0x4000
MITIGATION_FORCE_INTEGRITY = 0x0080
MITIGATION_MASK = (
    MITIGATION_HIGH_ENTROPY_VA
    | MITIGATION_DYNAMIC_BASE
    | MITIGATION_NX_COMPAT
    | MITIGATION_GUARD_CF
    | MITIGATION_FORCE_INTEGRITY
)
REQUIRED_MITIGATION_BITS = (
    MITIGATION_HIGH_ENTROPY_VA
    | MITIGATION_DYNAMIC_BASE
    | MITIGATION_NX_COMPAT
    | MITIGATION_GUARD_CF
)


def _mitigation_summary(bits: int) -> dict[str, Any]:
    return {
        "dll_characteristics": f"0x{bits & 0xFFFF:04X}",
        "highentropyva": bool(bits & MITIGATION_HIGH_ENTROPY_VA),
        "dynamicbase_aslr": bool(bits & MITIGATION_DYNAMIC_BASE),
        "nx_compat_dep": bool(bits & MITIGATION_NX_COMPAT),
        "guard_cf": bool(bits & MITIGATION_GUARD_CF),
        "force_integrity": bool(bits & MITIGATION_FORCE_INTEGRITY),
        "required_bits_present": (bits & REQUIRED_MITIGATION_BITS)
        == REQUIRED_MITIGATION_BITS,
    }


def _embedded_payload_summary(raw: bytes) -> dict[str, Any]:
    """Inspect the payload actually appended to the executable."""
    try:
        payload, embedded_manifest = nw05_export.extract_embedded_package(raw)
    except Exception as exc:  # noqa: BLE001 - report malformed payloads as data
        return {
            "present": False,
            "reason": str(exc),
        }
    payload_kind = (
        "compact_container"
        if compact.is_compact_container(payload)
        else "canonical_package"
    )
    decoded = payload
    decode_error = None
    codec_id = None
    layout_id = None
    if payload_kind == "compact_container":
        try:
            header = compact.parse_header(payload)
            codec_id = str(header["codec_id"])
            layout_id = str(header["layout_id"])
            decoded = compact.decode_compact(payload)
        except Exception as exc:  # noqa: BLE001 - binder fails closed below
            decoded = b""
            decode_error = str(exc)
    return {
        "present": True,
        "payload_kind": payload_kind,
        "payload_bytes": len(payload),
        "payload_sha256": hashlib.sha256(payload).hexdigest(),
        "decoded_package_bytes": len(decoded) if decoded else 0,
        "decoded_package_sha256": (
            hashlib.sha256(decoded).hexdigest() if decoded else None
        ),
        "embedded_manifest_sha256": embedded_manifest.hex(),
        "codec_id": codec_id,
        "layout_id": layout_id,
        "decode_error": decode_error,
    }


def _build_tree_ltgc_evidence(template: Path) -> dict[str, Any]:
    """Inspect the template's Ninja build flags for whole-program optimization.

    LTCG/ThinLTO is a link-time property, not a PE header bit.  It is therefore
    verified from the same build tree that produced the measured template
    instead of being hardcoded in the ledger.
    """
    try:
        build_root = nw05_export._cmake_build_root_from_template(template)
    except Exception as exc:  # noqa: BLE001 - unavailable evidence is reported
        return {
            "status": "unavailable",
            "reason": f"template build tree is not inspectable: {exc}",
            "has_gl": False,
            "has_ltcg": False,
            "has_lto": False,
            "ltgc_preserved": False,
        }
    ninja = build_root / "build.ninja"
    if not ninja.is_file():
        return {
            "status": "unavailable",
            "reason": "template build tree has no build.ninja",
            "has_gl": False,
            "has_ltcg": False,
            "has_lto": False,
            "ltgc_preserved": False,
        }
    text = ninja.read_text(encoding="utf-8", errors="replace")
    lowered = text.lower()
    has_gl = bool(re.search(r"(?<![\w-])/gl(?![-:])", lowered))
    has_ltcg = bool(re.search(r"/ltcg(?![-:])", lowered)) and (
        "/ltcg:off" not in lowered and "/ltcg-" not in lowered
    )
    has_lto = bool(re.search(r"(?<![\w-])-flto(?:=thin)?(?![\w-])", lowered))
    disabled = bool(
        re.search(r"/gl-|/ltcg:off|/ltcg-|-fno-lto", lowered)
    )
    preserved = (has_gl and has_ltcg) or (has_lto and not disabled)
    return {
        "status": "verified_build_tree_flags",
        "build_root": build_root.name,
        "has_gl": has_gl,
        "has_ltcg": has_ltcg,
        "has_lto": has_lto,
        "disabled": disabled,
        "ltgc_preserved": bool(preserved and not disabled),
    }


def normalize_artifact_digest(value: str) -> str:
    digest = str(value).strip().lower()
    if digest.startswith("sha256:"):
        digest = digest[len("sha256:"):]
    if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
        raise ValueError("artifact digest must be sha256:<64 lowercase hex>")
    return "sha256:" + digest


def bind_artifact_source(
    report: dict[str, Any],
    *,
    artifact_name: str,
    artifact_id: int,
    artifact_digest: str,
) -> dict[str, Any]:
    if report.get("format") != FORMAT or report.get("version") != VERSION:
        raise ValueError("PE ledger report has an unexpected format or version")
    if not artifact_name.strip():
        raise ValueError("artifact name is required")
    if artifact_id <= 0:
        raise ValueError("artifact id must be positive")
    digest = normalize_artifact_digest(artifact_digest)
    target = report.get("current_attempt")
    if isinstance(target, Mapping):
        source = target.get("source")
    else:
        source = report.get("source")
    if not isinstance(source, dict):
        raise ValueError("PE ledger source object is missing")
    source["artifact_name"] = artifact_name
    source["artifact_id"] = artifact_id
    source["artifact_digest"] = digest
    source["artifact_retained"] = True
    return report


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pe_summary(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    info = dependency_check.parse_pe64_sections_and_imports(raw)
    sections = []
    last_raw_end = 0
    first_raw_ptr: int | None = None
    for sec in info["sections"]:
        raw_ptr = int(sec["raw_ptr"])
        raw_size = int(sec["raw_size_bytes"])
        last_raw_end = max(last_raw_end, raw_ptr + raw_size)
        if raw_size > 0:
            first_raw_ptr = raw_ptr if first_raw_ptr is None else min(first_raw_ptr, raw_ptr)
        sections.append(
            {
                "name": str(sec["name"]),
                "raw_size_bytes": raw_size,
                "virtual_size_bytes": int(sec["virtual_size_bytes"]),
                "raw_ptr": raw_ptr,
            }
        )
    if last_raw_end <= 0 or last_raw_end > len(raw):
        raise ValueError(f"invalid PE raw section extent for {path}")
    return {
        "file": path.name,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "total_bytes": len(raw),
        "headers_bytes": int(first_raw_ptr or 0),
        "pe_image_file_bytes": last_raw_end,
        "overlay_bytes": len(raw) - last_raw_end,
        "section_raw_bytes": sum(row["raw_size_bytes"] for row in sections),
        "sections": sections,
        "imports": sorted(str(x).lower() for x in info.get("imports", [])),
        "delay_imports": sorted(str(x).lower() for x in info.get("delay_imports", [])),
        "dll_characteristics": int(info.get("dll_characteristics", 0)),
        "mitigations": _mitigation_summary(
            int(info.get("dll_characteristics", 0))
        ),
        "embedded": _embedded_payload_summary(raw),
    }


def section_deltas(baseline: dict[str, Any], optimized: dict[str, Any]) -> list[dict[str, Any]]:
    base = {row["name"]: int(row["raw_size_bytes"]) for row in baseline["sections"]}
    opt = {row["name"]: int(row["raw_size_bytes"]) for row in optimized["sections"]}
    rows = []
    for name in sorted(set(base) | set(opt)):
        b = base.get(name, 0)
        o = opt.get(name, 0)
        rows.append(
            {
                "section": name,
                "baseline_raw_bytes": b,
                "optimized_raw_bytes": o,
                "bytes_saved": b - o,
            }
        )
    return rows


def _validate_prior_valid_ledger(
    ledger: Mapping[str, Any],
) -> tuple[Mapping[str, Any], Mapping[str, Any], Mapping[str, Any], Mapping[str, Any]]:
    if ledger.get("format") != FORMAT or ledger.get("version") != VERSION:
        raise ValueError("prior valid PE ledger has an unexpected format or version")
    if ledger.get("task") != "NW-10":
        raise ValueError("prior valid PE ledger is not NW-10")
    prior_final = ledger.get("final_artifact")
    prior_conclusion = ledger.get("conclusion")
    prior_linker = ledger.get("linker_elimination")
    prior_decoder = ledger.get("compact_decoder")
    if not all(
        isinstance(value, Mapping)
        for value in (prior_final, prior_conclusion, prior_linker, prior_decoder)
    ):
        raise ValueError("prior valid PE ledger is structurally incomplete")
    assert isinstance(prior_final, Mapping)
    assert isinstance(prior_conclusion, Mapping)
    assert isinstance(prior_linker, Mapping)
    assert isinstance(prior_decoder, Mapping)
    if prior_final.get("runtime_status") != "validated_runnable":
        raise ValueError("prior PE ledger does not contain a validated runnable artifact")
    if prior_conclusion.get("byte_ledger_complete") is not True:
        raise ValueError("prior PE ledger does not contain a complete byte ledger")
    prior_sha = str(prior_final.get("executable_sha256", "")).lower()
    if re.fullmatch(r"[0-9a-f]{64}", prior_sha) is None:
        raise ValueError("prior PE ledger executable SHA-256 is malformed")
    try:
        prior_bytes = int(prior_final.get("executable_bytes", 0))
    except (TypeError, ValueError) as exc:
        raise ValueError("prior PE ledger executable size is invalid") from exc
    if prior_bytes <= 0:
        raise ValueError("prior PE ledger executable size is invalid")
    for field in ("package_sha256", "manifest_sha256"):
        value = str(prior_final.get(field, "")).lower()
        if re.fullmatch(r"[0-9a-f]{64}", value) is None:
            raise ValueError(f"prior PE ledger {field} is malformed")
    return prior_final, prior_conclusion, prior_linker, prior_decoder


def build_report(
    *,
    final_executable: Path,
    linker_baseline_executable: Path,
    decoder_on_template: Path,
    decoder_off_template: Path,
    final_package: Path,
    linker_baseline_package: Path,
    final_manifest: Path,
    linker_baseline_manifest: Path,
    runtime_status: str = "pending_runtime_validation",
    runtime_exit_code: int | None = None,
    prior_valid_ledger: Mapping[str, Any] | None = None,
    source_head_sha: str | None = None,
    workflow_run_id: int | None = None,
) -> dict[str, Any]:
    if runtime_status not in {
        "validated_runnable",
        "pending_runtime_validation",
        "rejected_runtime_failure",
    }:
        raise ValueError(f"unsupported runtime status: {runtime_status}")
    if runtime_status == "validated_runnable" and runtime_exit_code != 0:
        raise ValueError("validated runnable runtime status requires exit code zero")
    if runtime_status == "pending_runtime_validation" and runtime_exit_code is not None:
        raise ValueError("pending runtime status requires an unobserved/null exit code")
    if runtime_status == "rejected_runtime_failure" and (
        runtime_exit_code is None or runtime_exit_code == 0
    ):
        raise ValueError("rejected runtime failure requires an observed nonzero exit code")
    final = pe_summary(final_executable)
    linker_baseline = pe_summary(linker_baseline_executable)
    decoder_on = pe_summary(decoder_on_template)
    decoder_off = pe_summary(decoder_off_template)

    if final["sha256"] == INVALIDATED_GRADIENT_SHA256:
        raise ValueError(
            "final executable regressed to the invalidated gradient artifact: "
            f"{INVALIDATED_GRADIENT_SHA256}"
        )
    final_package_sha = sha256_file(final_package)
    baseline_package_sha = sha256_file(linker_baseline_package)
    if final_package_sha != baseline_package_sha:
        raise ValueError("linker-control build changed the canonical package bytes")
    final_manifest_sha = sha256_file(final_manifest)
    baseline_manifest_sha = sha256_file(linker_baseline_manifest)

    final_manifest_data = json.loads(final_manifest.read_text(encoding="utf-8"))
    baseline_manifest_data = json.loads(linker_baseline_manifest.read_text(encoding="utf-8"))
    final_profile = str(final_manifest_data.get("profile_id") or final_manifest_data.get("target_profile") or "")
    baseline_profile = str(baseline_manifest_data.get("profile_id") or baseline_manifest_data.get("target_profile") or "")
    if final_profile != baseline_profile:
        raise ValueError("linker-control build changed the manifest profile identity")

    # Bind the sidecar package/manifest identities to the bytes actually
    # appended to each executable.  A compact payload is decoded first so the
    # sidecar canonical package identity is verified, never assumed.
    final_embedded = final.get("embedded") or {}
    baseline_embedded = linker_baseline.get("embedded") or {}
    for label, summary, package_sha, manifest_sha in (
        ("final", final_embedded, final_package_sha, final_manifest_sha),
        (
            "linker-control",
            baseline_embedded,
            baseline_package_sha,
            baseline_manifest_sha,
        ),
    ):
        if summary.get("present") is not True:
            raise ValueError(
                f"{label} executable has no inspectable embedded payload"
            )
        if summary.get("decode_error"):
            raise ValueError(
                f"{label} embedded payload failed decoding: "
                f"{summary['decode_error']}"
            )
        if summary.get("decoded_package_sha256") != package_sha:
            raise ValueError(
                f"{label} embedded payload does not decode to its sidecar package"
            )
        if summary.get("embedded_manifest_sha256") != manifest_sha:
            raise ValueError(
                f"{label} embedded manifest binding does not match its sidecar"
            )
    if final_embedded.get("payload_kind") != baseline_embedded.get("payload_kind"):
        raise ValueError(
            "linker-control build embedded a different payload kind "
            f"({baseline_embedded.get('payload_kind')!r}) than the final "
            f"artifact ({final_embedded.get('payload_kind')!r})"
        )
    if final_embedded.get("payload_bytes") != baseline_embedded.get(
        "payload_bytes"
    ):
        raise ValueError(
            "linker-control build changed the embedded payload size; "
            "payload bytes would be misattributed to linker elimination"
        )
    if final_embedded.get("payload_sha256") != baseline_embedded.get(
        "payload_sha256"
    ):
        raise ValueError(
            "linker-control build changed the embedded payload bytes; "
            "the linker comparison is not an exact artifact match"
        )
    canonical_package_identical = (
        final_embedded.get("decoded_package_sha256")
        == baseline_embedded.get("decoded_package_sha256")
        == final_package_sha
    )
    if not canonical_package_identical:
        raise ValueError(
            "linker-control and final executables do not carry the same "
            "canonical package"
        )
    final_imports = {str(item).lower() for item in final.get("imports", [])}
    final_has_cabinet = "cabinet.dll" in final_imports
    compact_payload_verified = (
        final_embedded.get("payload_kind") == "compact_container"
        and final_embedded.get("decoded_package_sha256") == final_package_sha
        and final_has_cabinet
    )
    if (
        final_embedded.get("payload_kind") == "compact_container"
        and not compact_payload_verified
    ):
        raise ValueError(
            "final executable carries compact bytes without the verified "
            "cabinet.dll decoder path"
        )

    final_bits = int(final.get("dll_characteristics", 0)) & MITIGATION_MASK
    baseline_bits = int(linker_baseline.get("dll_characteristics", 0)) & MITIGATION_MASK
    decoder_on_bits = int(decoder_on.get("dll_characteristics", 0)) & MITIGATION_MASK
    baseline_required_present = (
        baseline_bits & REQUIRED_MITIGATION_BITS
    ) == REQUIRED_MITIGATION_BITS
    decoder_on_required_present = (
        decoder_on_bits & REQUIRED_MITIGATION_BITS
    ) == REQUIRED_MITIGATION_BITS
    if not baseline_required_present or not decoder_on_required_present:
        raise ValueError(
            "linker control or decoder-on template does not contain the "
            "required /DYNAMICBASE /HIGHENTROPYVA /NXCOMPAT /guard:cf "
            "mitigation bits"
        )
    force_integrity_required = bool(
        (baseline_bits | decoder_on_bits) & MITIGATION_FORCE_INTEGRITY
    )
    force_integrity_preserved = (
        (final_bits & MITIGATION_FORCE_INTEGRITY)
        == ((baseline_bits | decoder_on_bits) & MITIGATION_FORCE_INTEGRITY)
    )
    security_mitigations_preserved = (
        (final_bits & baseline_bits) == baseline_bits
        and (final_bits & decoder_on_bits) == decoder_on_bits
        and (final_bits & REQUIRED_MITIGATION_BITS)
        == REQUIRED_MITIGATION_BITS
        and force_integrity_preserved
    )
    if not security_mitigations_preserved:
        raise ValueError(
            "optimized executable removed security mitigation bits: "
            f"final=0x{final_bits:04X} control=0x{baseline_bits:04X} "
            f"decoder_on=0x{decoder_on_bits:04X} "
            f"required=0x{REQUIRED_MITIGATION_BITS:04X}"
        )

    ltgc_on = _build_tree_ltgc_evidence(decoder_on_template)
    ltgc_off = _build_tree_ltgc_evidence(decoder_off_template)
    ltgc_preserved = bool(
        ltgc_on.get("ltgc_preserved") and ltgc_off.get("ltgc_preserved")
    )
    if not ltgc_preserved:
        raise ValueError(
            "LTCG/ThinLTO evidence is unavailable or disabled in the pinned "
            "template build tree; linker elimination cannot be verified"
        )

    decoder_scope = matched_decoder_scope(
        decoder_on_template, decoder_off_template, decoder_on, decoder_off
    )

    linker_saved = int(linker_baseline["total_bytes"]) - int(final["total_bytes"])
    linker_pe_saved = int(linker_baseline["pe_image_file_bytes"]) - int(final["pe_image_file_bytes"])
    decoder_delta = int(decoder_on["total_bytes"]) - int(decoder_off["total_bytes"])
    decoder_pe_delta = int(decoder_on["pe_image_file_bytes"]) - int(decoder_off["pe_image_file_bytes"])

    if linker_saved <= 0 or linker_pe_saved <= 0:
        raise ValueError("linker elimination must have strictly positive file and PE byte savings")
    if decoder_delta <= 0 or decoder_pe_delta <= 0:
        raise ValueError("compact decoder ON/OFF comparison must have strictly positive file and PE byte cost")

    added_imports = sorted(
        set(decoder_on["imports"]) - set(decoder_off["imports"])
    )
    if "cabinet.dll" not in added_imports:
        raise ValueError(
            "decoder-on template did not add the expected cabinet.dll import"
        )
    current_report = {
        "format": FORMAT,
        "version": VERSION,
        "task": "NW-10",
        "status": (
            "verified" if runtime_status == "validated_runnable" else "archived_superseded"
        ),
        "measurement_status": (
            "measured_current_head"
            if runtime_status == "validated_runnable"
            else "archived_superseded"
        ),
        "archived_reason": (
            None
            if runtime_status == "validated_runnable"
            else (
                "The measured artifact did not pass the required Windows x64 "
                "runtime validation; the PE measurement remains attributable "
                "but cannot certify a runnable final distribution."
            )
        ),
        "source": {
            "measurement_tool": "tools/nw10_pe_ledger.py",
            "linker_control_method": (
                "MSVC _LINK_ appended /OPT:NOREF /OPT:NOICF to the otherwise "
                "identical release link"
            ),
            "decoder_control_method": (
                "matched release templates differing only in NW10_COMPACT_PACKAGE; "
                "NW13_NATIVE_UHD_READER=OFF and NW05_FROZEN_EMBEDDED_SPECIALIZATION=OFF in both"
            ),
        },
        "final_artifact": {
            "executable_sha256": final["sha256"],
            "executable_bytes": final["total_bytes"],
            "package_sha256": final_package_sha,
            "manifest_sha256": final_manifest_sha,
            "pe_image_file_bytes": final["pe_image_file_bytes"],
            "overlay_bytes": final["overlay_bytes"],
            "embedded_payload_kind": final_embedded.get("payload_kind"),
            "embedded_payload_bytes": final_embedded.get("payload_bytes"),
            "embedded_payload_sha256": final_embedded.get("payload_sha256"),
            "decoded_package_sha256": final_embedded.get(
                "decoded_package_sha256"
            ),
            "package_binding_verified": True,
            "manifest_binding_verified": True,
            "dll_characteristics": f"0x{final_bits:04X}",
            "security_mitigations": final.get("mitigations"),
            "runtime_status": runtime_status,
            "runtime_exit_code": runtime_exit_code,
            "sections": [
                {
                    "name": row["name"],
                    "raw_size_bytes": row["raw_size_bytes"],
                }
                for row in final["sections"]
            ],
        },
        "linker_elimination": {
            "status": "verified",
            "optimized_options": ["/OPT:REF", "/OPT:ICF=4"],
            "control_options": ["/OPT:NOREF", "/OPT:NOICF"],
            "ltgc_preserved": ltgc_preserved,
            "ltgc_evidence": {
                "decoder_on_template": ltgc_on,
                "decoder_off_template": ltgc_off,
            },
            "security_mitigations_preserved": security_mitigations_preserved,
            "force_integrity_required": force_integrity_required,
            "force_integrity_preserved": force_integrity_preserved,
            "security_mitigation_bits": {
                "final": f"0x{final_bits:04X}",
                "linker_control": f"0x{baseline_bits:04X}",
                "decoder_on_template": f"0x{decoder_on_bits:04X}",
                "required": f"0x{REQUIRED_MITIGATION_BITS:04X}",
                "control_required_bits_present": baseline_required_present,
                "decoder_on_required_bits_present": (
                    decoder_on_required_present
                ),
            },
            "compact_decoder_preserved": compact_payload_verified,
            "canonical_package_identical": canonical_package_identical,
            "final_payload_kind": final_embedded.get("payload_kind"),
            "control_payload_kind": baseline_embedded.get("payload_kind"),
            "embedded_payload_size_identical": True,
            "embedded_payload_sha256_identical": (
                final_embedded.get("payload_sha256")
                == baseline_embedded.get("payload_sha256")
            ),
            "control_executable_bytes": linker_baseline["total_bytes"],
            "control_pe_image_file_bytes": linker_baseline[
                "pe_image_file_bytes"
            ],
            "complete_distribution_bytes_saved": linker_saved,
            "pe_image_bytes_saved": linker_pe_saved,
            "section_bytes_saved": [
                {
                    "section": row["section"],
                    "bytes_saved": row["bytes_saved"],
                }
                for row in section_deltas(linker_baseline, final)
            ],
        },
        "compact_decoder": {
            "status": "verified",
            "matched_scope": decoder_scope,
            "decoder_on_template_bytes": decoder_on["total_bytes"],
            "decoder_off_template_bytes": decoder_off["total_bytes"],
            "template_bytes_added": decoder_delta,
            "pe_image_bytes_added": decoder_pe_delta,
            "section_bytes_added": [
                {
                    "section": row["section"],
                    "bytes_added": -row["bytes_saved"],
                }
                for row in section_deltas(decoder_off, decoder_on)
            ],
            "runtime_import_added": "cabinet.dll",
            "runtime_imports_added": added_imports,
            "compact_payload_verified": compact_payload_verified,
            "final_imports_cabinet": final_has_cabinet,
            "final_payload_kind": final_embedded.get("payload_kind"),
            "final_payload_sha256": final_embedded.get("payload_sha256"),
            "final_decoded_package_sha256": final_embedded.get(
                "decoded_package_sha256"
            ),
        },
        "conclusion": {
            "byte_ledger_complete": runtime_status == "validated_runnable",
            "linker_elimination_measured_on_exact_windows_artifact": True,
            "decoder_cost_measured_on_pinned_windows_template": True,
            "current_head_artifact_validated": (
                runtime_status == "validated_runnable"
            ),
            "universal_64k_claim": False,
        },
        "privacy": {
            "local_paths_included": False,
            "raw_linker_map_included": False,
            "pdb_paths_included": False,
        },
    }
    if source_head_sha is not None:
        if len(source_head_sha) != 40 or any(
            ch not in "0123456789abcdef" for ch in source_head_sha.lower()
        ):
            raise ValueError("source head SHA must be 40 lowercase hex characters")
        current_report["source"]["head_sha"] = source_head_sha.lower()
    if workflow_run_id is not None:
        if workflow_run_id <= 0:
            raise ValueError("workflow run id must be positive")
        current_report["source"]["workflow_run_id"] = workflow_run_id

    if runtime_status == "validated_runnable" or prior_valid_ledger is None:
        return current_report

    prior_final, prior_conclusion, prior_linker, prior_decoder = (
        _validate_prior_valid_ledger(prior_valid_ledger)
    )

    current_linker = dict(current_report["linker_elimination"])
    current_linker["status"] = "measured_superseded"
    current_decoder = dict(current_report["compact_decoder"])
    current_decoder["status"] = "measured_superseded"
    current_attempt = {
        "measured_artifact": current_report["final_artifact"],
        "linker_elimination": current_linker,
        "compact_decoder": current_decoder,
        "runtime": {
            "status": runtime_status,
            "exit_code": runtime_exit_code,
            "counted_as_validated_runnable": False,
        },
        "source": current_report["source"],
        "archived_reason": (
            "The current measured artifact is retained as attributable PE "
            "evidence but was not validated runnable, so the last complete "
            "validated ledger remains selected."
        ),
    }

    prior_source = prior_valid_ledger.get("source")
    selected_source = (
        dict(prior_source) if isinstance(prior_source, Mapping) else {
            "measurement_tool": "tools/nw10_pe_ledger.py"
        }
    )
    result = {
        "format": FORMAT,
        "version": VERSION,
        "task": "NW-10",
        "status": "archived_superseded",
        "measurement_status": "archived_superseded",
        "archived_reason": (
            "The current artifact did not pass runtime validation. The last "
            "validated runnable artifact and its complete PE ledger are retained "
            "as the selected distribution; the current measurement is recorded "
            "separately in current_attempt."
        ),
        "source": selected_source,
        "final_artifact": dict(prior_final),
        "linker_elimination": dict(prior_linker),
        "compact_decoder": dict(prior_decoder),
        "conclusion": {
            **dict(prior_conclusion),
            "byte_ledger_complete": True,
            "current_head_artifact_validated": False,
            "selected_artifact_retained_from": str(
                selected_source.get("head_sha")
                or selected_source.get("retained_from_commit")
                or "prior_valid_ledger"
            ),
            "universal_64k_claim": False,
        },
        "current_attempt": current_attempt,
        "privacy": {
            "local_paths_included": False,
            "raw_linker_map_included": False,
            "pdb_paths_included": False,
        },
    }
    return result



def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--final-executable", type=Path)
    parser.add_argument("--linker-baseline-executable", type=Path)
    parser.add_argument("--decoder-on-template", type=Path)
    parser.add_argument("--decoder-off-template", type=Path)
    parser.add_argument("--final-package", type=Path)
    parser.add_argument("--linker-baseline-package", type=Path)
    parser.add_argument("--final-manifest", type=Path)
    parser.add_argument("--linker-baseline-manifest", type=Path)
    parser.add_argument(
        "--runtime-status",
        choices=(
            "validated_runnable",
            "pending_runtime_validation",
            "rejected_runtime_failure",
        ),
        default="pending_runtime_validation",
    )
    parser.add_argument("--runtime-exit-code", type=int, default=None)
    parser.add_argument("--prior-valid-ledger", type=Path)
    parser.add_argument("--source-head-sha")
    parser.add_argument("--workflow-run-id", type=int)
    parser.add_argument("--bind-source-report", type=Path)
    parser.add_argument("--artifact-name")
    parser.add_argument("--artifact-id", type=int)
    parser.add_argument("--artifact-digest")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.bind_source_report is not None:
        if (
            not args.artifact_name
            or args.artifact_id is None
            or not args.artifact_digest
        ):
            parser.error(
                "--bind-source-report requires --artifact-name, --artifact-id, "
                "and --artifact-digest"
            )
        report = json.loads(args.bind_source_report.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            parser.error("--bind-source-report must contain a JSON object")
        report = bind_artifact_source(
            report,
            artifact_name=args.artifact_name,
            artifact_id=args.artifact_id,
            artifact_digest=args.artifact_digest,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(
            json.dumps(
                {
                    "status": report.get("status"),
                    "artifact_id": args.artifact_id,
                    "artifact_digest": normalize_artifact_digest(
                        args.artifact_digest
                    ),
                },
                sort_keys=True,
            )
        )
        return 0

    required_paths = {
        "--final-executable": args.final_executable,
        "--linker-baseline-executable": args.linker_baseline_executable,
        "--decoder-on-template": args.decoder_on_template,
        "--decoder-off-template": args.decoder_off_template,
        "--final-package": args.final_package,
        "--linker-baseline-package": args.linker_baseline_package,
        "--final-manifest": args.final_manifest,
        "--linker-baseline-manifest": args.linker_baseline_manifest,
    }
    missing = [name for name, value in required_paths.items() if value is None]
    if missing:
        parser.error("measurement mode requires " + ", ".join(missing))

    prior_valid_ledger = (
        json.loads(args.prior_valid_ledger.read_text(encoding="utf-8"))
        if args.prior_valid_ledger is not None
        else None
    )
    report = build_report(
        final_executable=args.final_executable,
        linker_baseline_executable=args.linker_baseline_executable,
        decoder_on_template=args.decoder_on_template,
        decoder_off_template=args.decoder_off_template,
        final_package=args.final_package,
        linker_baseline_package=args.linker_baseline_package,
        final_manifest=args.final_manifest,
        linker_baseline_manifest=args.linker_baseline_manifest,
        runtime_status=args.runtime_status,
        runtime_exit_code=args.runtime_exit_code,
        prior_valid_ledger=prior_valid_ledger,
        source_head_sha=args.source_head_sha,
        workflow_run_id=args.workflow_run_id,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "final_executable_bytes": report["final_artifact"]["executable_bytes"],
        "linker_saved_bytes": report["linker_elimination"]["complete_distribution_bytes_saved"],
        "decoder_template_bytes_added": report["compact_decoder"]["template_bytes_added"],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
