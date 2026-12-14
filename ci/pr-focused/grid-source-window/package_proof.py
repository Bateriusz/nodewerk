"""CPU ownership and independent source/DXIL custody for all five packets."""
from hashlib import sha256
import json
from pathlib import PureWindowsPath
import re
import shutil
import struct
import subprocess

import bunt_raster_native as native
import focused_native_setup as focused
from dependency_check import parse_pe64_sections_and_imports
import nw03_compiler as compiler
import nw05_optimizer as optimizer
import nw06_export as export
import nw06_retained as retained
import nw06_retained_composition_program as composition_program
import nw06_retained_geometry_recipe as geometry_recipe
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp
from release_sample_delivery import check_raster_program, raster_role_sources
from source_inputs import ROOT

ARMS = ("grid-foreground", "grid-linked", "analytic", "analytic-linked", "finite-far")
LINKED = frozenset(("grid-linked", "analytic-linked"))
FHD = (1920, 1080)
COMPACT = (256, 144)
CENSUS = dict(zip(ARMS, ((69,105,228), (69,106,229), (9,24,36), (9,25,37), (5,18,22)), strict=True))
INSPECTOR = "nodewerkc.exe"
PIN = "1.8.2407.7"


def need(condition, reason):
    if not condition:
        raise ValueError("Grid source window: " + reason)


def release_package(raw, role):
    model = nwp.decode_package(raw, allow_dev=False)
    flags = 1 | (nwp.AUDIO_EXTENSION_FLAG if role in LINKED else 0)
    need(model.flags == flags and model.capability.toolchain_identity == "dxc:" + PIN
         and nwp.encode_package(model) == raw, "foreign or noncanonical authored package: " + role)
    return model


def inspector_command(runtime, slots):
    return ["cmake", "--build", str(runtime), "--target", "nodewerkc", "--parallel", str(slots)]


def command_log(path):
    with path.open(encoding="utf-8") as source:
        return json.loads(source.readline()), source.read()


def windows_checkout(directory, bound, context):
    runtime = PureWindowsPath(bound["tools"]["nw02"]["path"]).parent
    temporary = runtime.parent.parent
    repo = context["repository"].rsplit("/",1)[-1]
    need(runtime.is_absolute() and runtime.name == "runtime" and temporary.name == "_temp"
         and ".." not in runtime.parts and re.fullmatch(r"[A-Za-z0-9_.-]+",repo), "foreign hosted runtime root")
    # actions/checkout's default repository directory is a sibling of
    # RUNNER_TEMP inside the hosted runner work root. The producer separately
    # checks GITHUB_WORKSPACE against its real checked-out source.
    checkout = temporary.parent / repo / repo
    build = runtime.parent / "reader-evidence-reader-build"
    reader = PureWindowsPath(bound["tools"]["reader"]["path"])
    need(reader == build / "nodewerk-studio-preview.exe", "foreign stock preview build location")
    cache = (directory / "reader-CMakeCache.txt").read_text(encoding="utf-8")
    for key, path in {"NW_STUDIO_ROOT":checkout,"NW_STUDIO_RUNTIME_BUILD_DIR":runtime,
                      "CMAKE_HOME_DIRECTORY":checkout/"src/studio","CMAKE_CACHEFILE_DIR":build}.items():
        rows = re.findall(r"(?m)^"+re.escape(key)+r":[^=\r\n]+=(.+)$",cache)
        need(len(rows) == 1 and PureWindowsPath(rows[0]) == path,"CMake cache names different stock source: " + key)
    configure = ["cmake","-S",str(checkout/"src/studio"),"-B",str(build),"-G","Ninja",
                 "-DCMAKE_BUILD_TYPE=Debug","-DNW_BUILD_PROFILE=dev",
                 "-DCMAKE_TOOLCHAIN_FILE="+str(checkout/"cmake/toolchains/clang-cl-x64.cmake"),
                 "-DNW_STUDIO_ROOT="+str(checkout),"-DNW_STUDIO_RUNTIME_BUILD_DIR="+str(runtime)]
    runtime_build = ["cmake","--build",str(runtime),"--target","nw_package_player_fixture","nw_graph_cli",
                     "--parallel",str(bound["slots"])]
    commands = {"reader-configure.log":configure, "reader-build.log":native.reader_build_command(str(build),bound["slots"]),
                "runtime-configure.log":["cmake","--preset","clang-cl-dev","-B",str(runtime)], "runtime-build.log":runtime_build}
    for log, argv in commands.items():
        need(command_log(directory / log)[0] == argv,"foreign stock build command: " + log)
    return checkout


def require_inspector_pe(path):
    raw = path.read_bytes()
    try:
        image = parse_pe64_sections_and_imports(raw)
    except (ValueError,struct.error) as error:
        raise ValueError("retained inspector is not a valid Windows x64 PE image") from error
    code = [section for section in image["sections"] if section["characteristics_flags"] & 0x20000000]
    need(image["machine"] == 0x8664 and image["characteristics"] & 2 and not image["characteristics"] & 0x2000
         and bool(image["imports"]) and 1 <= len(image["sections"]) <= 96 and bool(code)
         and all(0 < part["raw_size_bytes"] <= len(raw)-part["raw_ptr"] and part["raw_ptr"] > 0 for part in code),
         "retained inspector is not a stock AMD64 executable image")


def verify_inspector(directory, bound, context):
    need({p.name for p in directory.iterdir()} == {INSPECTOR, "build.log", "tool.json"},
         "foreign native package inspector inventory")
    row = focused.read(directory / "tool.json")
    runtime = PureWindowsPath(bound["tools"]["nw02"]["path"]).parent
    preview = PureWindowsPath(bound["tools"]["reader"]["path"])
    command, _ = command_log(directory / "build.log")
    needed = {"identity", "path", "sha256", "retired", "build_seconds", "reader_setup_sha256"}
    need(set(row) == needed and row["identity"] == context and row["retired"] is True
         and runtime.is_absolute() and runtime.name == "runtime" and runtime.parent == preview.parent.parent
         and PureWindowsPath(row["path"]) == runtime / INSPECTOR
         and native.digest(directory / INSPECTOR) == row["sha256"]
         and row["reader_setup_sha256"] == native.digest(directory.parent / "reader/setup.json")
         and 0 < row["build_seconds"] <= focused.SETUP_SECONDS - focused.CLEANUP_SECONDS
         and command == inspector_command(runtime, bound["slots"]), "foreign native inspector build")
    require_inspector_pe(directory / INSPECTOR)
    return row


def check_native_inspection(log, raw, model, argv):
    command, result = command_log(log)
    report = json.loads(result)
    need(command == argv and report["valid"] is True and report["format"] == "nwp"
         and report["size_bytes"] == len(raw) and report["checksum"]["digest"] == raw[-32:].hex()
         and report["diagnostics"] == [] and report["leak_scan"] == {"valid": True, "findings": []}
         and report["release"] == {key: False for key in ("contains_authoring_metadata", "contains_source_paths",
                                                          "contains_source_text", "contains_reflection_tables")},
         "native inspector rejected or named different package bytes")
    fields = {
        "resources": ("resource_id", "name", "kind", "format", "usage", "pass_family", "binding_slot",
                      "binding_space", "width", "height", "depth", "size_bytes"),
        "parameters": ("parameter_id", "name", "type", "phase", "component_count", "timeline_start_frame",
                       "timeline_end_frame", "timeline_step", "timeline_interpolation"),
        "root_signatures": ("root_signature_id", "family", "convention", "dword_cost", "blob_size", "blob_sha256"),
        "shaders": ("shader_id", "entry_point", "target", "blob_size", "blob_sha256", "root_signature_id", "family"),
        "initialization": ("opcode",), "frame": ("opcode",),
    }
    for group, keys in fields.items():
        values = [entry.to_dict() for entry in getattr(model, group)]
        need(report[group] == [{k: entry[k] for k in keys} for entry in values],
             "native/Python package inventory differs for " + group)
    cap = report["capability"]
    need(all(cap[key] == getattr(model.capability, key) for key in
             ("profile_id", "requirements_digest", "compiler_fingerprint"))
         and cap["runtime_requirements"]["toolchain_identity"] == model.capability.toolchain_identity,
         "native/Python package capability identity differs")
    audio = report.get("audio_extension")
    if model.audio_song is None:
        need(audio is None, "unexpected stock package audio")
    else:
        need(audio["song_bytes"] == len(model.audio_song)
             and audio["song_sha256"] == sha256(model.audio_song).hexdigest(), "native/Python score differs")


def verify_portable_packages(packages, scratch, deadline):
    cxx = shutil.which("c++") or shutil.which("clang++")
    need(cxx is not None, "portable C++ package checker unavailable")
    reader = scratch / "public-package-reader"
    argv = [cxx, "-std=c++20", "-O1", "-Werror=shadow", "-I", str(ROOT / "src"),
            str(ROOT / "tests/nw06_raster_package_contract.cpp"), str(ROOT / "src/package/nwp_format.cpp"),
            str(ROOT / "src/player/resource_plan.cpp"), "-o", str(reader)]
    for label, command, timeout in [("compile portable package checker", argv, 120),
                                    *((role, [str(reader), str(packages / (role + ".nwp")),
                                              str(scratch / (role + "-roundtrip.nwp")), "roundtrip"], 20)
                                      for role in ARMS)]:
        result = subprocess.run(command, cwd=scratch, capture_output=True,
                                timeout=min(timeout, deadline.remaining(label)), check=False)
        need(result.returncode == 0, f"portable C++ {label} failed ({result.returncode}): {result.stderr[-2048:]!r}")
    checked = {}
    for role in ARMS:
        original, roundtrip = packages / (role + ".nwp"), scratch / (role + "-roundtrip.nwp")
        checked[role] = native.digest(original)
        need(roundtrip.read_bytes() == original.read_bytes(), "portable C++ changed the original " + role)
    return {"sha256": native.digest(reader), "roundtripped": checked}


def direct_model(document, actual):
    """Rebuild the complete ordinary retained package around its original DXIL."""
    optimized = optimizer.optimize_graph(document)
    materialized = optimized.materialize_document(apply_accepted_fusions=False)
    backend = export.raster_backend(materialized)
    need(backend is retained, "direct source selected a different ordinary renderer")
    scene = backend.read(materialized)
    extent = (scene.width, scene.height)
    leaf = backend.lower_program(materialized, extent)
    need(len(actual.shaders) == len(leaf.shaders), "direct source role count differs")
    rows = [dict(shader_id=role.shader_id, entry_point=role.generated.entry_point,
                 target=role.generated.target, family=role.generated.family,
                 hlsl_sha256=role.generated.hlsl_sha256, blob=record.blob,
                 measured_dxc_version=actual.capability.toolchain_dxc_version)
            for role, record in zip(leaf.shaders, actual.shaders, strict=True)]
    expected = backend.build_package(materialized, rows, extent,
                                     semantic_digest=optimized.ir_sha256(), allow_test_payloads=False)
    need(expected == actual, "ordinary direct package differs from canonical retained source program")
    return leaf


def bind_source(arm, source, model):
    document = compiler.load_graph(source)
    if arm in LINKED:
        film = composition.read(document)
        need([(c.start, c.end, c.local_start) for c in film.clips] == [(0,146089,41738)]
             and film.end == film.score_end == 146089 and film.credit is None, "foreign authored linked span")
        atlas = whole.overlay_atlas(film,FHD)
        lowered = whole.lower_program(document,film,atlas,FHD)
        generated = check_raster_program(document,film,model,lowered)
        fingerprint = dict(graph=document.semantic_identity().digest,dxil=model.capability.toolchain_dxc_version,
                           optimization="O2",scenes=[c.sources for c in film.clips],
                           shaders=[(role.hlsl_sha256,role.entry_point,role.target) for role in generated],
                           overlay_sha256=sha256(atlas).hexdigest(),score_sha256=sha256(film.score).hexdigest())
        recipes = geometry_recipe.fingerprint_entries(lowered[1],whole.program_roots(lowered[4]),lowered[2])
        if recipes:
            fingerprint[geometry_recipe.FINGERPRINT_KEY] = recipes
        fingerprint[composition_program.FINGERPRINT_KEY] = composition_program.fingerprint_entries(lowered[1])
        need(model.capability.compiler_fingerprint == "sha256:v1:" + sha256(nwp.canonical_json_bytes(fingerprint)).hexdigest(),
             "linked compiler settings or source fingerprint differs")
        origins = raster_role_sources(film,model)
        _, = [slot for slot, owner in origins.items() if not owner]
        linked_child, = whole.raster_inputs(film).values()
        scene = retained.read(linked_child)
        child = source.with_name(("grid" if arm == "grid-linked" else "analytic") + "-child.nwgraph")
        need(film.clips[0].graph.encode("utf-8") == child.read_bytes(), "foreign authored child bytes")
    else:
        leaf = direct_model(document, model)
        generated = tuple(role.generated for role in leaf.shaders)
        scene = retained.read(document)
    count, resources, shaders = CENSUS[arm]
    need(len(model.resources) == resources and len(generated) == shaders and scene.plan.header[4] == count
         and scene.duration == 333913, "component census or local endpoint differs: " + arm)
    expect_version = 8 if arm == "finite-far" else 9
    extent = FHD if arm in LINKED else COMPACT
    view = extent if expect_version == 8 else (1024,512)
    if expect_version == 9:
        need(scene.aperture.storage == view and scene.viewport == (0,0,*(view if arm in LINKED else (256,128))),
             "source storage and active aperture differ")
    else:
        need(scene.aperture is None and scene.viewport == (0,8,256,128), "finite comparator changed aperture")
    expected_triangles = (6620,152260) if arm.startswith("grid-") else (60,168) if arm == "finite-far" else (84,216)
    need((scene.width,scene.height) == extent and scene.version == expect_version
         and tuple(scene.plan.header[16:18]) == expected_triangles, "source dialect or triangle census differs")
    return generated


def role_roster(generated):
    return [{"slot": i, "entry": role.entry_point, "target": role.target, "family": role.family,
             "group": list(role.thread_group), "hlsl_sha256": role.hlsl_sha256}
            for i,role in enumerate(generated,1)]


def replay_arms(models, expected, replay):
    proofs = {}
    for arm in ARMS:
        proofs[arm] = [replay.verify(hlsl=want.hlsl, slot=index, actual_dxil=record.blob,
                                    entry_point=want.entry_point, target=want.target,
                                    thread_group=want.thread_group, family=want.family)
                       for index,(record,want) in enumerate(zip(models[arm].shaders, expected[arm],strict=True),1)]
    need(len(replay.compiled) == 194 and sum(map(len,proofs.values())) == 552,
         "replay lost a repeated or distinct source program")
    return proofs
