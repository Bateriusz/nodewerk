"""Portable controls; synthetic DXIL, native session events and pixels are explicit."""
from hashlib import blake2s
import json
from pathlib import Path, PureWindowsPath
import shutil
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/ci"), str(ROOT / "tools")]

import neutral_two_light_reload as role
from test_nw03_package_contract import make_dxil_container

READER = r"D:\Temp\spatial-reader-build\nodewerk-studio-preview.exe"
OUT = PureWindowsPath(r"D:\Temp\two-light")
ADAPTER = dict(adapter_vendor_id=0x1414, adapter_device_id=0x008C, adapter_subsystem_id=0,
               adapter_luid_low=16, adapter_luid_high=0, adapter_is_software=True,
               driver_version="31.0.0.1", windows_build_number=26100)
RENDER = dict(event="rendered", ok=True, tick=6000, capture=True, stats=True, exit_code=0)


def save(path, body):
    path.write_bytes(role.guard.encoded(body))


def sealed(folder, receipt):
    (folder / role.RECEIPT).unlink(missing_ok=True)
    receipt["files"] = role.payload.inventory(folder)
    save(folder / role.RECEIPT, receipt)
    return role.host.digest(folder / role.RECEIPT)


def adapter_event(package, **fields):
    return {**ADAPTER, "package_sha256": package, "adapter_identity_queried": True, **fields}


def mocked_dxc(monkeypatch):
    # Reuse the stock synthetic codec container. Vary only the dummy shader
    # bytes by source-selected HLSL so the two real role changes stay distinct.
    compiler = role.compiler
    real_validation = compiler.validate_dxil_container

    def validation(data, **_):
        return {**real_validation(data, allow_test_container=True), "is_test_container": False}

    def compile_fixture(shader, destination, **_):
        stage, major, minor = shader.target.split("_")
        raw = bytearray(make_dxil_container(shader_type={"cs": 5, "vs": 1, "ps": 0}[stage],
                                           major=int(major), minor=int(minor)))
        raw[-4:] = bytes.fromhex(shader.hlsl_sha256[:8])
        raw[4:20] = blake2s(b"dxc-retail-sig:" + raw[44:], digest_size=16).digest()
        Path(destination).write_bytes(raw)
        return {"blob": bytes(raw), "is_test_container": False, "hlsl_sha256": shader.hlsl_sha256,
                "validation": validation(bytes(raw)), "measured_dxc_version": "1.8.2407.7"}

    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    monkeypatch.setattr(compiler, "validate_dxil_container", validation)
    monkeypatch.setattr(compiler, "resolve_dxc", lambda *_: "synthetic-codec-test")
    monkeypatch.setattr(compiler, "query_dxc_version", lambda *_: "1.8.2407.7")
    monkeypatch.setattr(compiler, "compile_generated_shader", compile_fixture)


def controls_to_frame(spec, source):
    group, = (r for r in spec["pixel_controls"] if r["source"] == source and r["tick"] == role.TICK)
    result = bytearray(struct.pack("<4f", 0, 0, 0, 1) * (96 * 96))
    for row in [*group["pixels"], group["base_pixel"]]:
        x, y = row["pixel"]
        struct.pack_into("<4f", result, 16 * (y * 96 + x), *(v / 255 for v in row["rgba8"]))
    return result


@pytest.fixture
def evidence(tmp_path, monkeypatch):
    revision = role.host.git(ROOT, "rev-parse", "HEAD")
    tree = role.host.git(ROOT, "rev-parse", "HEAD^{tree}")
    monkeypatch.setenv("GITHUB_RUN_ID", "301")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    monkeypatch.setenv("GITHUB_REPOSITORY", "Bateriusz/nodewerk")
    plan = {"revision": revision, "tree": tree, "id": "a" * 64, "delivery": "none",
            "verification_policy": role.pp.HOSTED_VERIFICATION_POLICY,
            "jobs": {role.pp.NATIVE_RASTER_BASE: True},
            "hosted_render_policy": "bounded-v1", "neutral_two_light_reload": True}
    folder = tmp_path / "evidence"
    folder.mkdir()
    for name in role.INPUTS:
        shutil.copyfile(role.legacy.FIXTURES / name, folder / name)
    mocked_dxc(monkeypatch)
    for name in role.SOURCES:
        role.compiler.compile_package(folder / (name + ".nwgraph"), folder / (name + ".nwp"),
                                      dxc_executable="synthetic-codec-test",
                                      report_path=folder / (name + "-compile.json"))
    packages = role.package_pair(folder)
    p, q = (record["package_sha256"] for record in packages)
    spatial = folder / "spatial"
    spatial.mkdir()
    closure = {name: role.host.digest(ROOT / name) for name in
               ("src/studio/CMakeLists.txt", "src/studio/nw_studio_preview_host.cpp",
                "src/player/package_player.cpp", "src/package/nwp_format.cpp")}
    save(spatial / "source-files.json", closure)
    save(spatial / role.reader_proof.OBJECTS, role.reader_proof.source_objects(closure))
    save(spatial / "bootstrap-provenance.json", {"schema_version": "1", "source_commit": revision})
    bootstrap_sha = role.host.digest(spatial / "bootstrap-provenance.json")
    tools = {"files": {"clang-cl.exe": {"path": "C:/tool/clang-cl.exe"}}, "bootstrap_sha256": bootstrap_sha}
    save(spatial / "toolchain.json", tools)
    (spatial / "reader-CMakeCache.txt").write_text("".join(
        f"{k}:STRING={v}\n" for k, v in role.reader_proof.PROFILE.items()), encoding="utf-8")
    (spatial / "reader-CMakeCXXCompiler.cmake").write_text(
        'set(CMAKE_CXX_COMPILER "C:/tool/clang-cl.exe")\n', encoding="utf-8")
    observed = {**role.reader_proof.spatial_identity(plan), "format": "nodewerk.neutral-spatial-native",
                "role": "neutral-spatial-native.v1", "status": "passed", "phase": "complete",
                "frames_submitted": 4, "frames_captured": 4, "adapter": ADAPTER,
                "reader": {"observer": "PackagePlayer.readbackPresentedOutput",
                           "path": READER, "sha256": "b" * 64},
                "sessions": [{"package_sha256": p, "events": [adapter_event(p, event="ready")]}] * 3,
                "bootstrap_sha256": bootstrap_sha, "toolchain_sha256": role.host.digest(spatial / "toolchain.json"),
                "source_files_sha256": role.host.digest(spatial / "source-files.json")}
    save(spatial / role.RECEIPT, observed)
    binding = role.spatial_binding(spatial, observed, tools, role.identity(plan))
    receipt = {**role.identity(plan), "status": "pass", "packages": packages, "reader_binding": binding,
               "counts_at_entry": [0, 0, 0], "frames_submitted": 3, "frames_captured": 3, "adapter": ADAPTER,
               "times": dict(prepare=1, compile=1, capture=1, seal=1, total=4),
               "sessions": [], "semantic_controls": {}}
    spec = role.input_spec(folder)
    for index, arm in enumerate(role.ARM_NAMES):
        wire_dir = OUT / "run" / arm
        dest = folder / arm
        dest.mkdir()
        original_sha = p if arm == "hot" else q
        ready = adapter_event(original_sha, event="ready")
        rendered = [ready, RENDER]
        reload = dict(event="reload", ok=True, requires_device_recreation=False, exit_code=0,
                      package_sha256=q, executed_init_dispatches=25, skipped_init_dispatches=0,
                      reused_resources=40)
        paths = role.FRAME_PATHS[:2] if arm == "hot" else role.FRAME_PATHS[2:]
        if arm == "hot":
            rendered.extend([reload, RENDER])
        rendered.append(dict(event="shutdown", ok=True, fence_retired=True, session_renders=len(paths)))
        save(dest / "events.json", rendered)
        save(dest / "stats.json", adapter_event(q, width=96, height=96, fence_retired=True, frames_rendered=len(paths),
              session_renders=len(paths), post_initialization_allocation_violation=False))
        record = {"command": [READER, "--package", str(OUT / "unsealed" / (role.SOURCES[index] + ".nwp")),
                              "--session", "--allow-software-adapter", "--width", "96", "--height", "96", "--stats-json",
                              str(wire_dir / "stats.json"), "--capture-dir", str(wire_dir),
                              "--validation", "--software-adapter-only", "--observe-native-failure"],
                  "events": rendered, "return_code": 0, "package_sha256": original_sha, "captures": [],
                  "d3d12_debug_layer_requested": True, "stats_sha256": role.host.digest(dest / "stats.json")}
        if arm == "hot":
            record["reload"] = reload
        for path in paths:
            source = role.SOURCES[0 if path.endswith("before-edit.rgba32f") else 1]
            raw = controls_to_frame(spec, source)
            (folder / path).write_bytes(raw)
            scan = role.host.scan_capture(folder / path, extent=role.EXTENT)
            record["captures"].append({**scan, "file": str(wire_dir / Path(path).name), "tick": 6000})
            receipt["semantic_controls"][path] = role.legacy.check_two_light(raw, spec, source)
        receipt["sessions"].append(record)
    receipt["edited_comparison"] = role.legacy.check_reload(
        *((folder / path).read_bytes() for path in role.FRAME_PATHS), frame_bytes=96 * 96 * 16)
    return folder, plan, receipt, binding["spatial_sha256"]


def test_neutral_reload_exact_independent_semantic_readback(evidence):
    folder, plan, receipt, spatial_sha = evidence
    digest = sealed(folder, receipt)
    role.verify(folder, plan, digest, spatial_sha)
    assert not any("bwsquare" in name for name in receipt["files"])
    with pytest.raises(ValueError, match="plan does not select"):
        role.verify(folder, {**plan, "neutral_two_light_reload": False}, digest, spatial_sha)


@pytest.mark.parametrize("defect, message", [
    ("missing", "incomplete role directory"),
    ("foreign-attempt", "foreign, unselected"),
    ("wrong-role", "foreign, unselected"),
    ("wrong-reader", "prior successful spatial observation"),
    ("wrong-adapter", "selected adapter is not queried Windows WARP"),
    ("wrong-init", "exact full INIT bank"),
    ("bad-shutdown", "retire its final fence"),
    ("wrong-light", "two-light neutral-two-point control"),
    ("not-cold-equal", "reload differs from cold"),
    ("wrong-package", "compiled role does not match the saved graph"),
])
def test_neutral_reload_rejects_resealed_evidence(evidence, defect, message):
    folder, plan, receipt, spatial_sha = evidence
    if defect == "missing":
        (folder / role.FRAME_PATHS[2]).unlink()
    elif defect == "foreign-attempt":
        receipt["attempt"] = "1"
    elif defect == "wrong-role":
        receipt["role"] = "neutral-rounded-rect-swatches.v1"
    elif defect == "wrong-reader":
        path = folder / "spatial" / role.RECEIPT
        spatial = json.loads(path.read_bytes())
        spatial["reader"]["sha256"] = "c" * 64
        save(path, spatial)
        receipt["reader_binding"]["reader_sha256"] = "c" * 64
        receipt["reader_binding"]["spatial_sha256"] = role.host.digest(path)
    elif defect == "wrong-adapter":
        receipt["sessions"][0]["events"][0]["adapter_vendor_id"] = 0x10DE
        save(folder / "hot/events.json", receipt["sessions"][0]["events"])
    elif defect == "wrong-init":
        receipt["sessions"][0]["reload"]["skipped_init_dispatches"] = 1
        save(folder / "hot/events.json", receipt["sessions"][0]["events"])
    elif defect == "bad-shutdown":
        receipt["sessions"][1]["events"][-1]["fence_retired"] = False
        save(folder / "cold/events.json", receipt["sessions"][1]["events"])
    elif defect == "wrong-package":
        for suffix in (".nwp", "-compile.json"):
            shutil.copyfile(folder / (role.SOURCES[0] + suffix), folder / (role.SOURCES[1] + suffix))
    else:
        index = 0 if defect == "wrong-light" else 2
        path = folder / role.FRAME_PATHS[index]
        raw = bytearray(path.read_bytes())
        pixel = 24 + 96 * 24 if index == 0 else 0
        struct.pack_into("<f", raw, pixel * 16, 1)
        path.write_bytes(raw)
        session = receipt["sessions"][0 if index == 0 else 1]
        record = session["captures"][0]
        record.update({**role.host.scan_capture(path, extent=role.EXTENT), "file": record["file"]})
    digest = sealed(folder, receipt)
    with pytest.raises(ValueError, match=message):
        role.verify(folder, plan, digest, spatial_sha)
