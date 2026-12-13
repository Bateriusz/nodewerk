"""Portable controls and the explicitly selected Windows two-group proof."""

from contextlib import nullcontext
from dataclasses import replace
import json
import os
from pathlib import Path
import struct
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import channels15_groups_native as native
import payload
import product_plan as pp
from test_ci_product_plan import legacy_plan, plan, states


def test_two_group_workflow_keeps_exact_owner_and_orthogonal_loft(monkeypatch, tmp_path):
    p = plan(["tests/test_nw06_groups_wire.py"])
    assert p["retained_groups_pair"] and not p["share_common_reader"] and not p["targets"]
    assert not plan(["README.md"]).get("retained_groups_pair")
    assert not plan(["fixtures/graphs/channels15/source-two-group.nwgraph"]).get("retained_groups_pair")
    assert not legacy_plan([], "workflow_dispatch").get("retained_groups_pair")
    assert not plan([], "workflow_dispatch", "film-small").get("retained_groups_pair")
    for path in ("tools/nw08_authoring_runtime_overlay.py", "tools/nw05_schedule.py",
                 "tests/test_nw06_retained_static_group_wire.py", "tests/test_nw06_retained_groups.py"):
        assert plan([path])["retained_groups_pair"], path
    comprehensive = plan([], "workflow_dispatch")
    assert comprehensive["retained_groups_pair"] and comprehensive["share_common_reader"]
    for candidate in (p, comprehensive):
        pp.verdict(candidate, states(candidate))
        for key in ("retained_groups", "retained_groups_id"):
            bad = states(candidate)
            bad[pp.NATIVE_RASTER_BASE]["outputs"].pop(key)
            with pytest.raises(ValueError, match="retained_groups payload"):
                pp.verdict(candidate, bad)
    for name, value in {"GITHUB_RUN_ID": "42", "GITHUB_RUN_ATTEMPT": "1",
                        "GITHUB_REPOSITORY": "example/nodewerk"}.items():
        monkeypatch.setenv(name, value)
    assert native.hosted_context(p)["owner"] == pp.NATIVE_RASTER_BASE
    (tmp_path / "receipt.json").write_text("bounded synthetic receipt")
    original = payload.bind(tmp_path, p, pp.RETAINED_GROUPS_ROLE)
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    assert payload.bind(tmp_path, p, pp.RETAINED_GROUPS_ROLE) != original
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.setenv("GITHUB_REPOSITORY", "foreign/nodewerk")
    assert payload.bind(tmp_path, p, pp.RETAINED_GROUPS_ROLE) != original
    source = (ROOT / ".github/workflows/ci.yml").read_text()
    assert "steps.neutral_spatial.outcome == ''success''" in source
    assert "tests/test_nw06_groups_delivery.py::test_real_windows_two_group_studio_export_and_native_reader" in source
    assert "needs.windows-native-raster-base.outputs.retained_groups_id" in source
    assert "retained_groups: ${{ steps.retained_groups.outputs.digest }}" in source
    assert "payload.py seal neutral-retained-two-groups.v1" not in source
    assert "verify-hosted build/delivered-retained-groups" in source
    focused = (ROOT / ".github/workflows/pr-focused-tests.yml").read_text()
    windows = focused.split("Retain selected Windows collection and outcomes")[1].split(
        "Retain selected Linux collection and outcomes")[0]
    assert "timeout-minutes: ${{ contains(inputs.tests, 'tests/test_ci_start004_actor_journal.py::test_live_start004_actor_windows') && 1 || 2 }}" in windows
    assert "build/pr-focused/focused-receipt.json" in windows and "build/pr-focused/evidence/" in windows


def test_two_group_neutral_sealing_and_digest_share_terminal_deadline(tmp_path, monkeypatch):
    p = plan(["tests/test_nw06_groups_wire.py"])
    for key, value in {"GITHUB_RUN_ID": "42", "GITHUB_RUN_ATTEMPT": "1",
                       "GITHUB_REPOSITORY": "example/nodewerk"}.items():
        monkeypatch.setenv(key, value)
    output = tmp_path / "workflow-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    bundle = tmp_path / "neutral"
    bundle.mkdir()
    (bundle / "receipt.json").write_text("bounded synthetic receipt")
    clock = [100.0]
    monkeypatch.setattr(native.guard.time, "monotonic", lambda: clock[0])
    native.seal_payload(bundle, {}, p, native.guard.Deadline(101, "terminal deadline"))
    sealed = json.loads((bundle / payload.FILE).read_bytes())
    assert sealed == payload.bind(bundle, p, pp.RETAINED_GROUPS_ROLE)
    assert output.read_text() == "digest=" + pp.digest(sealed) + "\n"
    original = payload.bind

    def slow_inventory(*args):
        bound = original(*args)
        clock[0] = 101.0
        return bound

    (bundle / payload.FILE).unlink()
    output.unlink()
    monkeypatch.setattr(payload, "bind", slow_inventory)
    with pytest.raises(ValueError, match="inventory neutral payload"):
        native.seal_payload(bundle, {}, p, native.guard.Deadline(101, "terminal deadline"))
    assert not (bundle / payload.FILE).exists() and not output.exists()


def test_two_group_active_tools_reject_modified_dxc_libraries(tmp_path):
    bound, toolchain = {"tools": {}}, {"files": {}}
    for name in ("dxc.exe", "dxcompiler.dll", "dxil.dll", "reader.exe", "nw02.exe"):
        path = tmp_path / name
        path.write_text(name)
        row = {"path": str(path), "sha256": native.host.digest(path)}
        if name in native.shaders.DXC_FILES:
            toolchain["files"][name] = row
        if name.endswith(".exe"):
            bound["tools"][name.removesuffix(".exe")] = row
    deadline = native.guard.Deadline(native.time.monotonic() + 10, "tool check")
    assert set(native.active_tools(bound, toolchain, deadline)) == {
        "dxc", "reader", "nw02", "dxcompiler.dll", "dxil.dll",
    }
    for name in ("dxcompiler.dll", "dxil.dll"):
        path = tmp_path / name
        path.write_text("substituted " + name)
        with pytest.raises(ValueError, match=name + " changed"):
            native.active_tools(bound, toolchain, deadline)
        path.write_text(name)


def synthetic_frame(spec, mode, tick):
    width, height = native.INPUTS[mode][2]
    raw = bytearray(struct.pack("<4f", 0, 0, 0, 1) * (width*height))
    expected = spec["groups"][f"{mode}:{tick}"]["controls"] if mode != "edited" else [
        row["after"] for row in spec["hot_edit"]["controls"]]
    for row in expected:
        x, y = row["pixel"]
        struct.pack_into("<4f", raw, 16*(x+width*y), *(value/255 for value in row["rgba8"]))
    if mode == "neutral" and tick == 6000:
        for row in spec["hot_edit"]["controls"]:
            x, y = row["before"]["pixel"]
            struct.pack_into("<4f", raw, 16*(x+width*y), *(value/255 for value in row["before"]["rgba8"]))
    return bytes(raw)


def test_two_group_replays_neutral_oracle_and_rejects_bad_hot_cold():
    _, spec = native.inputs(False)
    a = synthetic_frame(spec, "neutral", 6000)
    b = synthetic_frame(spec, "neutral", 21000)
    c = synthetic_frame(spec, "edited", 6000)
    assert len(native.check_pixels(a, spec, "neutral", 6000)) == 15
    assert len(native.check_pixels(b, spec, "neutral", 21000)) == 18
    assert len(native.check_pixels(c, spec, "edited", 6000)) == 4
    assert [row["max_rgb_delta"] for row in native.compare_edit(a, c, spec)] == [186, 174, 170, 168]
    results = {"seek": [a, b, a], "reload": [a, c]}
    native.check_sequence("seek", (6000, 21000, 6000), results["seek"], {}, spec)
    native.check_sequence("reload", (6000, 6000), results["reload"], results, spec)
    native.check_sequence("cold", (6000,), [c], results, spec)
    with pytest.raises(ValueError, match="reentry"):
        native.check_sequence("seek", (6000, 21000, 6000), [a, b, b], {}, spec)
    with pytest.raises(ValueError, match="hot C and cold C"):
        native.check_sequence("cold", (6000,), [a], results, spec)
    with pytest.raises(ValueError, match="differs"):
        native.check_pixels(a, spec, "edited", 6000)


def test_two_group_verifier_rejects_a_resealed_partial_reload(tmp_path):
    _, spec = native.inputs(False)
    a = synthetic_frame(spec, "neutral", 6000)
    b = synthetic_frame(spec, "neutral", 21000)
    c = synthetic_frame(spec, "edited", 6000)
    package_files = {}
    for mode in ("neutral", "edited"):
        directory = tmp_path / "packages" / mode
        directory.mkdir(parents=True)
        path = directory / "package.nwp"
        path.write_text(mode)
        package_files[mode] = native.host.digest(path)
    adapter = {"adapter_vendor_id": 0x1414, "adapter_device_id": 0x8c, "adapter_subsystem_id": 0,
               "adapter_luid_low": 7, "adapter_luid_high": 0, "adapter_is_software": True,
               "driver_version": "1.2.3.4", "windows_build_number": 26100}
    receipt = {"adapter": adapter, "frames_submitted": 6, "frames_captured": 6, "sessions": []}
    for (name, mode, ticks), raw_frames in zip(native.SESSIONS[:-1], ([a,b,a], [a,c], [c]), strict=True):
        directory = tmp_path / name
        directory.mkdir()
        start = package_files[mode]
        end = package_files[native.frame_mode(name, mode, len(ticks)-1)]
        ready = {"event": "ready", "package_sha256": start, "adapter_identity_queried": True, **adapter}
        body = {"package_sha256": start, "return_code": 0, "d3d12_debug_layer_requested": True,
                "captures": [], "events": [ready], "command": ["--software-adapter-only"]}
        if name == "reload":
            body["reload"] = {"event": "reload", "ok": True, "requires_device_recreation": False, "exit_code": 0,
                              "package_sha256": end, "reused_resources": 1,
                              "executed_init_dispatches": 37, "skipped_init_dispatches": 0}
        for i, (tick, raw) in enumerate(zip(ticks, raw_frames, strict=True)):
            path = directory / f"frame-{i}.rgba32f"
            path.write_bytes(raw)
            measured = native.host.scan_capture(path, extent=(96, 96))
            measured["file"] = path.relative_to(tmp_path).as_posix()
            body["captures"].append({"tick": tick, **measured})
            if name == "reload" and i == 1:
                body["events"].append(body["reload"])
            body["events"].append({"event": "rendered", "ok": True, "tick": tick,
                                  "capture": True, "stats": True, "exit_code": 0})
        body["events"].append({"event": "shutdown", "ok": True, "fence_retired": True, "session_renders": len(ticks)})
        stats = {"package_sha256": end, "adapter_identity_queried": True, **adapter, "fence_retired": True,
                 "session_renders": len(ticks), "frames_rendered": len(ticks), "width": 96, "height": 96,
                 "post_initialization_allocation_violation": False}
        stats_path = directory / "stats.json"
        stats_path.write_text(json.dumps(stats))
        body["stats_sha256"] = native.host.digest(stats_path)
        receipt["sessions"].append(body)
    native.verify_sessions(tmp_path, receipt, package_files, spec)
    first = receipt["sessions"][0]
    first["command"] = ["--allow-software-adapter"]
    with pytest.raises(ValueError, match="unsuccessful WARP"):
        native.verify_sessions(tmp_path, receipt, package_files, spec)
    first["command"].append("--software-adapter-only")
    receipt["sessions"][1]["reload"]["skipped_init_dispatches"] = 1
    with pytest.raises(ValueError, match="INIT replay"):
        native.verify_sessions(tmp_path, receipt, package_files, spec)


def test_two_group_cache_checks_a_later_repeated_slot(tmp_path, monkeypatch):
    shader = SimpleNamespace(hlsl="ordinary expected HLSL", entry_point="CSMain", target="cs_6_0",
                             family="tested-role", thread_group=(1, 1, 1))
    actual = native.shaders.nwp.ShaderRecord(1, "CSMain", "cs_6_0", b"fixed DXIL", 3, "tested-role",
                                           1, 1, 1)
    leaf = [SimpleNamespace(generated=shader)]
    package = lambda slot: (SimpleNamespace(shaders=[slot]), leaf, "identity")
    both = {"neutral": package(actual), "edited": package(actual)}
    tools = {"dxc_banner": "exact expected banner",
             "files": {p: {"sha256": "a"*64} for p in native.shaders.DXC_FILES}}
    monkeypatch.setattr(native.shaders, "dumped_program", lambda *args: b"typed dump")
    monkeypatch.setattr(native.shaders, "compare_donors", lambda *args: {})
    calls = []

    def produce(src, blob, token):
        calls.append((src.hlsl, token))
        assert blob == actual.blob
        (tmp_path / (token + ".dxil")).write_bytes(b"fixed DXIL")
        (tmp_path / (token + ".ll")).write_bytes(b"typed dump")

    checked = native.shaders.compare_roles(both, tmp_path, tools, produce=produce)
    assert checked["expected_compiles"] == checked["cache_hits"] == len(calls) == 1
    assert checked["comparisons"] == 2
    wrong = {**both, "edited": package(replace(actual, blob=b"foreign same-stage DXIL"))}
    with pytest.raises(ValueError, match="material role bytes differ"):
        native.shaders.compare_roles(wrong, tmp_path, tools)


def test_two_group_compile_and_capture_directories_are_disjoint(tmp_path, monkeypatch):
    # Exercise the actual child request and exclusive capture mkdir, stopping
    # at reader admission before any native work or source rendering.
    scratch, evidence = tmp_path / "scratch", tmp_path / "evidence"
    scratch.mkdir()
    evidence.mkdir()
    child = tmp_path / "compiler.py"
    child.write_text("import sys\nfrom pathlib import Path\n"
                     "assert sys.argv[1] == '--compile-arm'\n"
                     "Path(sys.argv[2]).with_name('package.nwp').write_bytes(b'placeholder')\n")
    monkeypatch.setattr(native, "__file__", str(child))
    deadline = native.guard.Deadline(native.time.monotonic() + 30, "directory control")
    packages = {}
    for mode in native.INPUTS:
        folder = native.compile_ordinary(mode, tmp_path / mode, scratch, {}, deadline, deadline)
        assert native.hash_json(folder / "request.json")["mode"] == mode
        packages[mode] = folder / "package.nwp"
    reader = tmp_path / "missing-reader"
    sessions = native.SESSIONS
    assert tuple(packages) == ("neutral", "edited", "source")
    assert [row[0] for row in sessions] == ["seek", "reload", "cold", "source"]
    for row in sessions:
        monkeypatch.setattr(native, "SESSIONS", (row,))
        with pytest.raises(ValueError, match="missing ordinary file: .*missing-reader"):
            native.capture_sessions(reader, packages, {}, scratch, evidence, deadline, {})
        run = scratch / row[0]
        assert run.is_dir() and not list(run.iterdir())
        with pytest.raises(FileExistsError):
            native.host.capture_session(reader, packages[row[1]], row[2], run, {}, deadline.expires)


def test_two_group_focused_resolves_owned_scratch_before_build(tmp_path, monkeypatch):
    actual = tmp_path / "long-temp-directory"
    actual.mkdir()
    alias = tmp_path / "short-alias"
    alias.symlink_to(actual, target_is_directory=True)
    with native.tempfile.TemporaryDirectory(prefix="groups-focused-", dir=alias) as name:
        scratch = Path(name)
        runtime = scratch / "runtime"
        runtime.mkdir()
        helper = runtime / "nw_graph_cli.exe"
        helper.write_bytes(b"nonexecutable path-ownership control")
        monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
        with pytest.raises(native.compiler.CompilerError, match="private NW-02 digest helper is unavailable"):
            with native.compiler._verified_nw02_executable(helper, runtime):
                pytest.fail("an unresolved ownership root must not admit the helper")
        calls = []

        def reader(directory, owned, identity):
            assert owned == scratch.resolve(strict=True)
            assert helper.resolve(strict=True).is_relative_to(owned / "runtime")
            return {"directory": directory}, {"owned": owned, "identity": identity}

        monkeypatch.setattr(native, "sys", SimpleNamespace(platform="win32"))
        monkeypatch.setattr(native, "focused_identity", lambda: {"selector": native.SELECTOR})
        monkeypatch.setattr(native.tempfile, "TemporaryDirectory", lambda **kwargs: nullcontext(name))
        monkeypatch.setattr(native, "focused_reader", reader)
        monkeypatch.setattr(native, "observe", lambda *args, **kwargs: calls.append((args, kwargs)))
        out = (tmp_path / "evidence").resolve()
        native.focused_source(out)
        assert calls == [((out, scratch.resolve(), {"directory": out / "reader"},
                           {"owned": scratch.resolve(), "identity": {"selector": native.SELECTOR}},
                           {"selector": native.SELECTOR}), {"source": True})]


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true",
                    reason="explicit authenticated Windows source qualification")
def test_two_group_source_and_neutral_windows():
    native.focused_source((ROOT / "build/pr-focused/evidence/channels15-groups").resolve())
