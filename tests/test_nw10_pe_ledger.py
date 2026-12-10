from __future__ import annotations

import inspect
import json
import hashlib
from copy import deepcopy
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import nw10_pe_ledger as ledger  # noqa: E402
import nw04_fixture  # noqa: E402
import nw05_export  # noqa: E402
import nw10_compact as compact  # noqa: E402
import nwp_package as nwp  # noqa: E402
from schema_validator import validate_instance  # noqa: E402


def _pe(name: str, total: int, imports: list[str]) -> dict:
    dll_characteristics = 0x0020 | 0x0040 | 0x0100 | 0x4000
    return {
        "file": name,
        "sha256": ("1" if name == "final" else "2") * 64,
        "total_bytes": total,
        "headers_bytes": 512,
        "pe_image_file_bytes": total - 128,
        "overlay_bytes": 128,
        "section_raw_bytes": total - 640,
        "sections": [
            {
                "name": ".text",
                "raw_size_bytes": total - 640,
                "virtual_size_bytes": total - 640,
                "raw_ptr": 512,
            }
        ],
        "imports": imports,
        "delay_imports": [],
        "dll_characteristics": dll_characteristics,
        "mitigations": ledger._mitigation_summary(dll_characteristics),
        "embedded": {
            "present": True,
            "payload_kind": "compact_container",
            "payload_bytes": 128,
            "payload_sha256": "b" * 64,
            "decoded_package_bytes": 96,
            "decoded_package_sha256": "a" * 64,
            "embedded_manifest_sha256": "a" * 64,
            "codec_id": "nwc.codec.mszip.v1",
            "layout_id": "nwc.layout.soa.v1",
            "decode_error": None,
        },
    }


def _ninja_fixture(build: Path, enabled: bool) -> str:
    # Actual CMake Ninja graph: player -> bootstrap/package archives -> objects.
    # ON adds nw_compact.cpp separately to both archives; cabinet belongs to
    # the final link. This fixture uses Windows .obj/.lib spellings.
    rows = []
    objects = {}
    sources = {
        "nw_player_bootstrap": ["src/player/package_loader.cpp"],
        "nw_package_player": ["src/package/nwp_format.cpp"],
        "nw_procedural_image_player": ["fixtures/nw05_procedural_image/main.cpp"],
    }
    for owner, files in sources.items():
        if enabled and owner != "nw_procedural_image_player":
            files.append("src/package/nw_compact.cpp")
        objects[owner] = []
        for source in files:
            output = f"CMakeFiles/{owner}.dir/{source}.obj"
            objects[owner].append(output)
            path = str(REPO_ROOT / source).replace("$", "$$").replace(" ", "$ ").replace(":", "$:")
            defines = "-DNDEBUG -DNW13_NATIVE_UHD_READER=0 -D_HAS_EXCEPTIONS=0"
            if owner != "nw_procedural_image_player":
                defines += f" -DNW10_COMPACT_PACKAGE={int(enabled)}"
            rows.extend([
                f"build {output}: CXX_COMPILER__{owner}_unscanned_MinSizeRel {path} || cmake_object_order_depends_target_{owner}",
                f"  DEFINES = {defines}",
                "  FLAGS = /GL /O1 /MT /guard:cf" + (" /W0" if owner == "nw_package_player" else ""),
                f'  INCLUDES = -I"{REPO_ROOT}/src" -I"{build}/shaders/generated"', "",
            ])
    for owner in ("nw_player_bootstrap", "nw_package_player"):
        rows.extend([
            f"build {owner}.lib: CXX_STATIC_LIBRARY_LINKER__{owner}_MinSizeRel " + " ".join(objects[owner]),
            "  LANGUAGE_COMPILE_FLAGS = /O1 /DNDEBUG", "  LINK_FLAGS = /machine:x64", "",
        ])
    rows.extend([
        "build staging/procedural_image_player/nw_procedural_image_player.exe: CXX_EXECUTABLE_LINKER__nw_procedural_image_player_MinSizeRel " +
        objects["nw_procedural_image_player"][0] + " | nw_player_bootstrap.lib nw_package_player.lib || nw_package_player.lib nw_player_bootstrap.lib",
        "  FLAGS = /O1 /DNDEBUG", "  LINK_FLAGS = /LTCG /OPT:REF /OPT:ICF=4",
        "  LINK_LIBRARIES = nw_player_bootstrap.lib nw_package_player.lib gdi32.lib kernel32.lib" + (" cabinet.lib" if enabled else ""),
        "", "build unrelated.exe: CXX_EXECUTABLE_LINKER__unrelated_MinSizeRel",
        "  FLAGS = /O1 /DNDEBUG", "  LINK_FLAGS = /LTCG /OPT:NOREF /OPT:NOICF", "",
    ])
    return "\n".join(rows)


def _tree(template: Path) -> Path:
    return nw05_export._cmake_build_root_from_template(template)


def _edge_binding(template: Path, output: str, key: str, value: str) -> None:
    ninja = _tree(template) / "build.ninja"
    rows = ninja.read_text().splitlines()
    start = next(index for index, row in enumerate(rows) if row.startswith("build " + output + ":"))
    end = next((index for index in range(start + 1, len(rows)) if rows[index].startswith("build ")), len(rows))
    location = next((index for index in range(start + 1, end) if rows[index].startswith("  " + key + " = ")), None)
    if location is None:
        rows.insert(start + 1, f"  {key} = {value}")
    else:
        rows[location] = f"  {key} = {value}"
    ninja.write_text("\n".join(rows) + "\n", encoding="utf-8")


def _decoder_trees(tmp_path: Path) -> tuple[Path, Path]:
    tools = tmp_path / "pinned-tools"
    tools.mkdir()
    tool_paths = {}
    for key, name in ledger.DECODER_TOOLS.items():
        path = (REPO_ROOT / "cmake/toolchains/msvc-x64.cmake"
                if key == "CMAKE_TOOLCHAIN_FILE" else tools / name)
        if key != "CMAKE_TOOLCHAIN_FILE":
            path.write_bytes(("fixture-pinned-tool-" + name).encode())
        tool_paths[key] = ("FILEPATH", str(path))
    entries = {
        **{key: ("BOOL" if value in ("ON", "OFF") else "STRING", value)
           for key, value in ledger.DECODER_CONFIGURATION.items()},
        **{key: ("STRING", value) for key, value in ledger._pinned_configuration().items()},
        **tool_paths,
        "NW_TOOLCHAIN_MANIFEST_JSON": ("FILEPATH", str(REPO_ROOT / "benchmarks/toolchain-manifest.v1.json")),
        "CMAKE_HOME_DIRECTORY": ("INTERNAL", str(REPO_ROOT)),
        "NW05_GENERATED_PLAYER_SOURCE": ("FILEPATH", ""),
        "NW05_COMPILE_PROCEDURAL_TEXTURE_UPLOAD": ("BOOL", "ON"),
        "NW_GENERATED_PLAYER_AUDIO": ("BOOL", "OFF"),
        "CMAKE_CXX_FLAGS": ("STRING", "/DWIN32 /D_WINDOWS"),
        "CMAKE_CXX_FLAGS_MINSIZEREL": ("STRING", "/O1 /Ob1 /DNDEBUG"),
        "CMAKE_EXE_LINKER_FLAGS": ("STRING", "/machine:x64"),
        "CMAKE_STATIC_LINKER_FLAGS": ("STRING", ""),
    }
    templates = []
    for mode in ("on", "off"):
        build = tmp_path / ("decoder_" + mode)
        build.mkdir()
        entries["NW10_COMPACT_PACKAGE"] = ("BOOL", mode.upper())
        (build / "CMakeCache.txt").write_text("\n".join(
            f"{key}:{kind}={value}" for key, (kind, value) in entries.items()) + "\n", encoding="utf-8")
        (build / "build.ninja").write_text(_ninja_fixture(build, mode == "on"), encoding="utf-8")
        template = build / "staging/procedural_image_player/nw_procedural_image_player.exe"
        template.parent.mkdir(parents=True)
        template.write_bytes(("MZ-fixture-" + mode).encode())
        templates.append(template)
    return tuple(templates)


def _set_cache(template: Path, key: str, value: str | None, kind="BOOL") -> None:
    cache = _tree(template) / "CMakeCache.txt"
    lines = [line for line in cache.read_text().splitlines() if not line.startswith(key + ":")]
    if value is not None:
        lines.append(f"{key}:{kind}={value}")
    cache.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def measurement(tmp_path, monkeypatch):
    summaries = {
        "final": _pe("final", 240_702, ["kernel32.dll", "d3d12.dll", "cabinet.dll"]),
        "baseline": _pe("baseline", 967_230, ["kernel32.dll", "d3d12.dll", "cabinet.dll"]),
        "decoder_off": _pe("decoder_off", 506_880, ["kernel32.dll"]),
        "decoder_on": _pe("decoder_on", 510_464, ["cabinet.dll", "kernel32.dll"]),
    }
    summaries["decoder_on"]["sha256"] = "3" * 64
    summaries["decoder_off"]["sha256"] = "4" * 64
    monkeypatch.setattr(ledger, "pe_summary", lambda path: summaries[
        _tree(path).name if path.stem == "nw_procedural_image_player" else path.stem])
    monkeypatch.setattr(ledger, "sha256_file", lambda path: "a" * 64)
    on, off = _decoder_trees(tmp_path)
    for name in ("final.nwp", "baseline.nwp"):
        (tmp_path / name).write_bytes(b"fixture")
    manifest = tmp_path / "final.json"
    manifest.write_text(json.dumps({"profile_id": "nw.common.d3d12.fl12_0.sm6_0.v1"}), encoding="utf-8")
    return dict(final_executable=tmp_path / "final.exe", linker_baseline_executable=tmp_path / "baseline.exe",
                decoder_on_template=on, decoder_off_template=off,
                final_package=tmp_path / "final.nwp", linker_baseline_package=tmp_path / "baseline.nwp",
                final_manifest=manifest, linker_baseline_manifest=manifest), summaries


def test_pe_ledger_tool_emits_schema_valid_flattened_report(
    tmp_path: Path, monkeypatch
) -> None:
    final = _pe(
        "final", 240_702, ["kernel32.dll", "d3d12.dll", "cabinet.dll"]
    )
    baseline = _pe(
        "baseline", 967_230, ["kernel32.dll", "d3d12.dll", "cabinet.dll"]
    )
    decoder_off = _pe("decoder_off", 506_880, ["kernel32.dll"])
    decoder_on = _pe("decoder_on", 510_464, ["cabinet.dll", "kernel32.dll"])

    def fake_pe_summary(path: Path) -> dict:
        return {
            "final": final,
            "baseline": baseline,
            "decoder_off": decoder_off,
            "decoder_on": decoder_on,
        }[_tree(path).name if path.stem == "nw_procedural_image_player" else path.stem]

    monkeypatch.setattr(ledger, "pe_summary", fake_pe_summary)
    monkeypatch.setattr(
        ledger,
        "sha256_file",
        lambda path: "a" * 64,
    )
    for name in ("final.nwp", "baseline.nwp"):
        (tmp_path / name).write_bytes(b"fixture")
    (tmp_path / "CMakeCache.txt").write_text("", encoding="utf-8")
    (tmp_path / "build.ninja").write_text(
        "FLAGS = /GL\nLINK_FLAGS = /LTCG\n", encoding="utf-8"
    )
    (tmp_path / "final.json").write_text(
        json.dumps({"profile_id": "nw.common.d3d12.fl12_0.sm6_0.v1"}),
        encoding="utf-8",
    )
    on, off = _decoder_trees(tmp_path)
    report = ledger.build_report(
        final_executable=tmp_path / "final.exe",
        linker_baseline_executable=tmp_path / "baseline.exe",
        decoder_on_template=on,
        decoder_off_template=off,
        final_package=tmp_path / "final.nwp",
        linker_baseline_package=tmp_path / "baseline.nwp",
        final_manifest=tmp_path / "final.json",
        linker_baseline_manifest=tmp_path / "final.json",
        runtime_status="validated_runnable",
        runtime_exit_code=0,
    )
    schema = json.loads(
        (REPO_ROOT / "schemas" / "nw10-windows-pe-ledger.schema.json").read_text(
            encoding="utf-8"
        )
    )
    validate_instance(report, schema, schema)
    assert report["final_artifact"]["pe_image_file_bytes"] == 240_574
    assert report["final_artifact"]["overlay_bytes"] == 128
    assert report["linker_elimination"]["control_executable_bytes"] == 967_230
    assert report["compact_decoder"]["decoder_on_template_bytes"] == 510_464
    assert report["compact_decoder"]["decoder_off_template_bytes"] == 506_880
    assert report["compact_decoder"]["runtime_import_added"] == "cabinet.dll"
    assert report["conclusion"]["byte_ledger_complete"] is True
    assert report["final_artifact"]["package_binding_verified"] is True
    assert report["final_artifact"]["embedded_payload_kind"] == "compact_container"
    assert report["linker_elimination"]["security_mitigations_preserved"] is True
    assert report["linker_elimination"]["canonical_package_identical"] is True
    assert report["linker_elimination"]["compact_decoder_preserved"] is True


def test_matched_decoder_scope_binds_both_templates_configuration_and_actual_tools(measurement):
    args, summaries = measurement
    report = ledger.build_report(**args, runtime_status="validated_runnable", runtime_exit_code=0)
    proof = report["compact_decoder"]["matched_scope"]
    assert proof["only_configuration_delta"] == "NW10_COMPACT_PACKAGE"
    assert proof["decoder_on"]["template_sha256"] == summaries["decoder_on"]["sha256"]
    assert proof["decoder_off"]["template_sha256"] == summaries["decoder_off"]["sha256"]
    assert proof["decoder_on"]["effective_configuration"]["NW10_COMPACT_PACKAGE"] == "ON"
    assert proof["decoder_off"]["effective_configuration"]["NW10_COMPACT_PACKAGE"] == "OFF"
    for arm in ("decoder_on", "decoder_off"):
        assert proof[arm]["effective_configuration"]["NW13_NATIVE_UHD_READER"] == "OFF"
        assert proof[arm]["effective_configuration"]["NW05_FROZEN_EMBEDDED_SPECIALIZATION"] == "OFF"
    for key in ("tools_sha256", "cache_flags_sha256", "generated_flags_sha256"):
        assert proof["decoder_on"][key] == proof["decoder_off"][key]
    graph = proof["decoder_on"]["generated_graph"]
    assert graph["reader_compile_edge"] == "CMakeFiles/nw_package_player.dir/src/package/nwp_format.cpp.obj"
    assert graph["reader_defines"] == {"NW13_NATIVE_UHD_READER": "0", "NW10_COMPACT_PACKAGE": "1"}
    assert len(graph["compact_only_edges"]) == 2
    assert not proof["decoder_off"]["generated_graph"]["compact_only_edges"]
    compiler = _tree(args["decoder_on_template"]).parent / "pinned-tools/cl.exe"
    assert proof["decoder_on"]["tools_sha256"]["CMAKE_CXX_COMPILER"] == hashlib.sha256(compiler.read_bytes()).hexdigest()
    unsigned = {key: value for key, value in proof.items() if key != "sha256"}
    assert proof["sha256"] == hashlib.sha256(json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert str(compiler.parent) not in json.dumps(proof)


@pytest.mark.parametrize("key,value,kind", [
    ("NW13_NATIVE_UHD_READER", "ON", "BOOL"),
    ("NW13_NATIVE_UHD_READER", None, "BOOL"),
    ("NW05_FROZEN_EMBEDDED_SPECIALIZATION", "ON", "BOOL"),
    ("NW10_COMPACT_PACKAGE", "ON", "BOOL"),
    ("NW_ENFORCE_PINNED_TOOLCHAIN", "OFF", "BOOL"),
    ("NW_BUILD_PROFILE", "dev", "STRING"),
    ("NW_PINNED_DXC_VERSION", "foreign-pin", "STRING"),
    ("NW05_COMPILE_PROCEDURAL_TEXTURE_UPLOAD", "OFF", "BOOL"),
    ("NW_FUTURE_FOREIGN_BRANCH", "ON", "BOOL"),
    ("NW_GENERATED_PLAYER_AUDIO", "ON", "BOOL"),
    ("NW_AUDIO_MEASURE_SYNTHESIS_ONLY", "ON", "BOOL"),
    ("NW_FUTURE_FOREIGN_BRANCH", "non-boolean-path", "BOOL"),
    ("CMAKE_CXX_FLAGS", "/O2", "STRING"),
    ("CMAKE_EXE_LINKER_FLAGS", "/OPT:NOICF", "STRING"),
    ("NW05_GENERATED_PLAYER_SOURCE", "foreign.cpp", "FILEPATH"),
    ("NW13_INLINE_RAY_PAYLOAD_DIR", "foreign-payload", "PATH"),
    ("NW_CUBE_ASSETS", "foreign-cube", "PATH"),
    ("CMAKE_HOME_DIRECTORY", "foreign-source", "INTERNAL"),
])
def test_positive_delta_cannot_qualify_unmatched_decoder_configuration(measurement, key, value, kind):
    args, summaries = measurement
    assert summaries["decoder_on"]["total_bytes"] > summaries["decoder_off"]["total_bytes"]
    _set_cache(args["decoder_off_template"], key, value, kind)
    with pytest.raises(ValueError, match="matched decoder|unmatched decoder"):
        ledger.build_report(**args, runtime_status="validated_runnable", runtime_exit_code=0)


@pytest.mark.parametrize("key", [*ledger.DECODER_TOOLS, "NW_TOOLCHAIN_MANIFEST_JSON"])
def test_decoder_comparison_rejects_missing_configured_tools(measurement, key):
    args, _ = measurement
    _set_cache(args["decoder_off_template"], key, None)
    with pytest.raises(ValueError, match="missing or foreign configured tool"):
        ledger.build_report(**args)


@pytest.mark.parametrize("key", [*ledger.DECODER_TOOLS, "NW_TOOLCHAIN_MANIFEST_JSON"])
def test_decoder_comparison_rejects_foreign_tool_bytes_or_source_owned_file(measurement, tmp_path, key):
    args, _ = measurement
    names = {**ledger.DECODER_TOOLS, "NW_TOOLCHAIN_MANIFEST_JSON": "toolchain-manifest.v1.json"}
    foreign = tmp_path / "foreign" / names[key]
    foreign.parent.mkdir()
    foreign.write_bytes(b"different configured tool")
    _set_cache(args["decoder_off_template"], key, str(foreign), "FILEPATH")
    with pytest.raises(ValueError, match="foreign source-owned tool|unmatched decoder control: tools"):
        ledger.build_report(**args)


def test_decoder_comparison_rejects_different_effective_ninja_flags(measurement):
    args, _ = measurement
    _edge_binding(args["decoder_off_template"],
                  "staging/procedural_image_player/nw_procedural_image_player.exe",
                  "LINK_FLAGS", "/LTCG /OPT:REF /OPT:ICF=8")
    with pytest.raises(ValueError, match="generated_flags_sha256"):
        ledger.build_report(**args)


@pytest.mark.parametrize("definitions", [
    "-DNW13_NATIVE_UHD_READER=1 -DNW10_COMPACT_PACKAGE=0",
    "-DNW13_NATIVE_UHD_READER=0 -DNW10_COMPACT_PACKAGE=1",
    "-DNW10_COMPACT_PACKAGE=0",
    "-DNW13_NATIVE_UHD_READER=0 -DNW10_COMPACT_PACKAGE=0 -DNW05_FROZEN_EMBEDDED_SPECIALIZATION=1",
])
def test_actual_reader_compile_defines_override_a_matching_cache(measurement, definitions):
    args, _ = measurement
    _edge_binding(args["decoder_off_template"],
                  "CMakeFiles/nw_package_player.dir/src/package/nwp_format.cpp.obj", "DEFINES", definitions)
    with pytest.raises(ValueError, match="actual compile edge"):
        ledger.build_report(**args)


def test_other_actual_defines_must_match_by_compile_edge(measurement):
    args, _ = measurement
    _edge_binding(args["decoder_off_template"], "CMakeFiles/nw_package_player.dir/src/package/nwp_format.cpp.obj",
                  "DEFINES", "-DNDEBUG -DNW13_NATIVE_UHD_READER=0 -D_HAS_EXCEPTIONS=0 -DNW10_COMPACT_PACKAGE=0 -DNW_OTHER=1")
    with pytest.raises(ValueError, match="generated_flags_sha256"):
        ledger.build_report(**args)


def test_actual_scope_macro_cannot_be_undefined_after_its_definition(measurement):
    args, _ = measurement
    _edge_binding(args["decoder_off_template"], "CMakeFiles/nw_package_player.dir/src/package/nwp_format.cpp.obj",
                  "FLAGS", "/GL /O1 /MT /guard:cf /W0 /UNW13_NATIVE_UHD_READER")
    with pytest.raises(ValueError, match="undefines"):
        ledger.build_report(**args)


def test_actual_compile_object_cannot_rebind_another_source(measurement):
    args, _ = measurement
    ninja = _tree(args["decoder_off_template"]) / "build.ninja"
    text = ninja.read_text().replace(str(REPO_ROOT / "src/player/package_loader.cpp"),
                                     str(REPO_ROOT / "src/player/other.cpp"))
    ninja.write_text(text)
    with pytest.raises(ValueError, match="foreign source or object owner"):
        ledger.build_report(**args)


def test_swapping_existing_flag_sets_between_targets_does_not_preserve_scope(measurement):
    args, _ = measurement
    template = args["decoder_off_template"]
    old = (_tree(template) / "build.ninja").read_text()
    _edge_binding(template, "staging/procedural_image_player/nw_procedural_image_player.exe",
                  "LINK_FLAGS", "/LTCG /OPT:NOREF /OPT:NOICF")
    _edge_binding(template, "unrelated.exe", "LINK_FLAGS", "/LTCG /OPT:REF /OPT:ICF=4")
    new = (_tree(template) / "build.ninja").read_text()
    import re
    assert set(re.findall(r"^\s*LINK_FLAGS = (.*)$", old, re.MULTILINE)) == set(re.findall(r"^\s*LINK_FLAGS = (.*)$", new, re.MULTILINE))
    with pytest.raises(ValueError, match="generated_flags_sha256"):
        ledger.build_report(**args)


def test_actual_reader_must_be_reachable_from_measured_player(measurement):
    args, _ = measurement
    ninja = _tree(args["decoder_off_template"]) / "build.ninja"
    text = ninja.read_text().replace("| nw_player_bootstrap.lib nw_package_player.lib ||", "| nw_player_bootstrap.lib ||")
    ninja.write_text(text)
    with pytest.raises(ValueError, match="missing its package reader"):
        ledger.build_report(**args)


def test_compact_extra_object_uses_its_owner_compile_settings(measurement):
    args, _ = measurement
    _edge_binding(args["decoder_on_template"], "CMakeFiles/nw_package_player.dir/src/package/nw_compact.cpp.obj",
                  "FLAGS", "/GL /O2 /MT /guard:cf /W0")
    with pytest.raises(ValueError, match="extra object"):
        ledger.build_report(**args)


def test_actual_msvc_slash_d_definition_spelling_is_supported(measurement):
    args, _ = measurement
    for name in ("decoder_on_template", "decoder_off_template"):
        ninja = _tree(args[name]) / "build.ninja"
        ninja.write_text(ninja.read_text().replace("-DNW", "/DNW"))
    assert ledger.build_report(**args)["compact_decoder"]["matched_scope"]["status"] == "verified"


def test_ninja_paths_preserve_escaped_drive_colons_spaces_and_dollars():
    assert ledger._ninja_tokens("out.obj: rule C$:/source$ space/a$$b.cpp || order") == [
        "out.obj", ":", "rule", "C:/source space/a$b.cpp", "||", "order"]
    edges = ledger._ninja_edges(
        'build CMakeFiles\\player.dir\\a.obj: rule C$:\\source$ space\\a$$b.cpp | CMakeFiles\\header.h\n'
        '  DEFINES = /DNOTE="left\\right"\n  FLAGS = /GL /O1\n')
    edge = edges["CMakeFiles/player.dir/a.obj"]
    assert edge["inputs"] == ["C:/source space/a$b.cpp"]
    assert edge["implicit"] == ["CMakeFiles/header.h"]
    assert edge["bindings"] == {"DEFINES": '/DNOTE="left\\right"', "FLAGS": "/GL /O1"}


@pytest.mark.parametrize("tamper", [None, "reader", "link"])
def test_windows_backslash_closure_matches_and_still_rejects_tampering(measurement, tamper):
    args, _ = measurement
    if tamper == "reader":
        _edge_binding(args["decoder_off_template"],
                      "CMakeFiles/nw_package_player.dir/src/package/nwp_format.cpp.obj",
                      "DEFINES", "-DNDEBUG -DNW13_NATIVE_UHD_READER=1 -D_HAS_EXCEPTIONS=0 -DNW10_COMPACT_PACKAGE=0")
    elif tamper == "link":
        _edge_binding(args["decoder_off_template"],
                      "staging/procedural_image_player/nw_procedural_image_player.exe",
                      "LINK_FLAGS", "/LTCG /OPT:REF /OPT:ICF=8")
    for key in ("decoder_on_template", "decoder_off_template"):
        ninja = _tree(args[key]) / "build.ninja"
        rows = ninja.read_text().splitlines()
        ninja.write_text("\n".join(row.replace("/", "\\") if row.startswith("build ") else row
                                   for row in rows) + "\n")
    if tamper:
        with pytest.raises(ValueError, match="actual compile edge|generated_flags_sha256"):
            ledger.build_report(**args)
    else:
        proof = ledger.build_report(**args)["compact_decoder"]["matched_scope"]
        assert proof["decoder_on"]["generated_flags_sha256"] == proof["decoder_off"]["generated_flags_sha256"]
        graph = proof["decoder_on"]["generated_graph"]
        assert graph["reader_compile_edge"] == "CMakeFiles/nw_package_player.dir/src/package/nwp_format.cpp.obj"
        assert graph["root"] == "staging/procedural_image_player/nw_procedural_image_player.exe"


@pytest.mark.parametrize("kind,field", [
    ("baseline", "total_bytes"), ("baseline", "pe_image_file_bytes"),
    ("decoder_on", "total_bytes"), ("decoder_on", "pe_image_file_bytes"),
])
@pytest.mark.parametrize("delta", [0, -512])
def test_nonpositive_file_or_pe_delta_cannot_be_archived_as_a_qualified_measurement(measurement, kind, field, delta):
    args, summaries = measurement
    reference = "final" if kind == "baseline" else "decoder_off"
    summaries[kind][field] = summaries[reference][field] + delta
    prior = json.loads((REPO_ROOT / "benchmarks/nw10/windows-pe-ledger.v1.json").read_text())
    with pytest.raises(ValueError, match="strictly positive"):
        ledger.build_report(**args, prior_valid_ledger=prior)


def test_archived_current_attempt_keeps_matched_scope_without_rewriting_historical_selection(measurement):
    args, summaries = measurement
    prior = json.loads((REPO_ROOT / "benchmarks/nw10/windows-pe-ledger.v1.json").read_text())
    original = deepcopy(prior)
    report = ledger.build_report(**args, prior_valid_ledger=prior,
                                 runtime_status="rejected_runtime_failure", runtime_exit_code=-1073741819)
    assert prior == original
    assert report["compact_decoder"] == prior["compact_decoder"]
    current = report["current_attempt"]["compact_decoder"]
    assert current["status"] == "measured_superseded"
    assert current["matched_scope"]["decoder_on"]["template_sha256"] == summaries["decoder_on"]["sha256"]
    assert report["current_attempt"]["runtime"]["counted_as_validated_runnable"] is False
    schema = json.loads((REPO_ROOT / "schemas/nw10-windows-pe-ledger.schema.json").read_text())
    validate_instance(prior, schema, schema)
    validate_instance(report, schema, schema)
    broken = deepcopy(report)
    broken["current_attempt"]["compact_decoder"]["matched_scope"]["decoder_off"]["effective_configuration"]["NW13_NATIVE_UHD_READER"] = "ON"
    with pytest.raises(ValueError):
        validate_instance(broken, schema, schema)


def test_embedded_payload_summary_binds_canonical_and_compact_payloads() -> None:
    package = nwp.encode_package(
        nwp.make_test_package(shader_blob=nw04_fixture.make_dxil_container())
    )
    manifest_digest = b"\x11" * 32
    canonical_executable = nw05_export.embed_package(
        b"MZ" + b"\x00" * 128, package, manifest_digest
    )
    canonical = ledger._embedded_payload_summary(canonical_executable)
    assert canonical["payload_kind"] == "canonical_package"
    assert canonical["decoded_package_sha256"] == hashlib.sha256(package).hexdigest()
    assert canonical["embedded_manifest_sha256"] == manifest_digest.hex()

    encoded = compact.encode_compact(
        package,
        codec_id=compact.contract.CODEC_MSZIP_ID,
        layout_id=compact.contract.LAYOUT_SOA_ID,
    )
    compact_executable = nw05_export.embed_package(
        b"MZ" + b"\x00" * 128, encoded.bytes, manifest_digest
    )
    summary = ledger._embedded_payload_summary(compact_executable)
    assert summary["payload_kind"] == "compact_container"
    assert summary["decoded_package_sha256"] == hashlib.sha256(package).hexdigest()
    assert summary["codec_id"] == compact.contract.CODEC_MSZIP_ID
    assert summary["layout_id"] == compact.contract.LAYOUT_SOA_ID


def test_build_tree_ltgc_evidence_reads_ninja_flags(tmp_path: Path) -> None:
    build_root = tmp_path / "build"
    build_root.mkdir()
    (build_root / "CMakeCache.txt").write_text("", encoding="utf-8")
    (build_root / "build.ninja").write_text(
        "FLAGS = /GL /O1\nLINK_FLAGS = /LTCG /OPT:REF\n", encoding="utf-8"
    )
    template = build_root / "staging" / "player.exe"
    template.parent.mkdir()
    template.write_bytes(b"MZ")
    evidence = ledger._build_tree_ltgc_evidence(template)
    assert evidence["status"] == "verified_build_tree_flags"
    assert evidence["has_gl"] is True
    assert evidence["has_ltcg"] is True
    assert evidence["ltgc_preserved"] is True


def test_removed_security_mitigation_fails_closed(tmp_path: Path, monkeypatch) -> None:
    baseline = _pe("baseline", 967_230, ["kernel32.dll", "d3d12.dll", "cabinet.dll"])
    final = _pe(
        "final", 240_702, ["kernel32.dll", "d3d12.dll", "cabinet.dll"]
    )
    final["dll_characteristics"] = 0x0020 | 0x0040 | 0x0100
    decoder_off = _pe("decoder_off", 506_880, ["kernel32.dll"])
    decoder_on = _pe("decoder_on", 510_464, ["cabinet.dll", "kernel32.dll"])

    monkeypatch.setattr(
        ledger,
        "pe_summary",
        lambda path: {
            "final": final,
            "baseline": baseline,
            "decoder_off": decoder_off,
            "decoder_on": decoder_on,
        }[path.stem],
    )
    monkeypatch.setattr(ledger, "sha256_file", lambda path: "a" * 64)
    for name in ("final.nwp", "baseline.nwp"):
        (tmp_path / name).write_bytes(b"fixture")
    manifest = tmp_path / "final.json"
    manifest.write_text(
        json.dumps({"profile_id": "nw.common.d3d12.fl12_0.sm6_0.v1"}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="security mitigation"):
        ledger.build_report(
            final_executable=tmp_path / "final.exe",
            linker_baseline_executable=tmp_path / "baseline.exe",
            decoder_on_template=tmp_path / "decoder_on.exe",
            decoder_off_template=tmp_path / "decoder_off.exe",
            final_package=tmp_path / "final.nwp",
            linker_baseline_package=tmp_path / "baseline.nwp",
            final_manifest=manifest,
            linker_baseline_manifest=manifest,
        )

def test_runtime_status_and_exit_code_contract_fails_closed() -> None:
    base = dict(
        final_executable=Path("unused-final.exe"),
        linker_baseline_executable=Path("unused-baseline.exe"),
        decoder_on_template=Path("unused-on.exe"),
        decoder_off_template=Path("unused-off.exe"),
        final_package=Path("unused-final.nwp"),
        linker_baseline_package=Path("unused-baseline.nwp"),
        final_manifest=Path("unused-final.json"),
        linker_baseline_manifest=Path("unused-baseline.json"),
    )
    with pytest.raises(ValueError, match="pending runtime status"):
        ledger.build_report(
            **base,
            runtime_status="pending_runtime_validation",
            runtime_exit_code=0,
        )
    with pytest.raises(ValueError, match="validated runnable"):
        ledger.build_report(
            **base,
            runtime_status="validated_runnable",
            runtime_exit_code=None,
        )
    with pytest.raises(ValueError, match="rejected runtime failure"):
        ledger.build_report(
            **base,
            runtime_status="rejected_runtime_failure",
            runtime_exit_code=0,
        )

def test_runtime_observation_defaults_are_pending_and_null() -> None:
    signature = inspect.signature(ledger.build_report)
    assert (
        signature.parameters["runtime_status"].default
        == "pending_runtime_validation"
    )
    assert signature.parameters["runtime_exit_code"].default is None


def test_cli_omitted_runtime_observation_is_pending_and_null(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, object] = {}

    def fake_build_report(**kwargs):
        captured.update(kwargs)
        return {
            "status": "pending_runtime_validation",
            "final_artifact": {"executable_bytes": 1},
            "linker_elimination": {"complete_distribution_bytes_saved": 0},
            "compact_decoder": {"template_bytes_added": 0},
        }

    monkeypatch.setattr(ledger, "build_report", fake_build_report)
    output = tmp_path / "ledger.json"
    argv = [
        "nw10_pe_ledger.py",
        "--final-executable", "final.exe",
        "--linker-baseline-executable", "baseline.exe",
        "--decoder-on-template", "decoder-on.exe",
        "--decoder-off-template", "decoder-off.exe",
        "--final-package", "final.nwp",
        "--linker-baseline-package", "baseline.nwp",
        "--final-manifest", "final.json",
        "--linker-baseline-manifest", "baseline.json",
        "--output", str(output),
    ]
    monkeypatch.setattr(sys, "argv", argv)
    assert ledger.main() == 0
    assert captured["runtime_status"] == "pending_runtime_validation"
    assert captured["runtime_exit_code"] is None
