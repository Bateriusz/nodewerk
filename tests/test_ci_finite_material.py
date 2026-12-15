"""Portable refusal controls. No test creates a package, compiler or native result."""
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path, PureWindowsPath
import json
import os
import stat
import struct
import sys
import time
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import finite_material_native as native
import finite_material_pixels as pixels
import finite_material_receipt as proof
import finite_material_source as source


def mock_pixels(arm):
    raw = bytearray(struct.pack("<4f", 0, 0, 0, 1) * (64 * 48))
    for (x, y), rgb in pixels.EXPECTED[arm].items():
        struct.pack_into("<3f", raw, 16 * (y * 64 + x), *rgb)
    return raw


def test_readback_contract():
    a, b = mock_pixels("A"), mock_pixels("B")
    points = pixels.frame("A", a)
    pixels.pair(points, pixels.frame("B", b))
    with pytest.raises(ValueError, match="out of band"):
        pixels.frame("B", a)
    with pytest.raises(ValueError, match="incomplete"):
        pixels.frame("B", b[:-4])
    for channel, value in ((0, float("nan")), (1, float("inf")), (2, 1.001), (3, .999)):
        bad = b.copy()
        struct.pack_into("<f", bad, 4*channel, value)
        with pytest.raises(ValueError, match="invalid pixel"):
            pixels.frame("B", bad)
    with pytest.raises(ValueError, match="unrelated"):
        pixels.pair(points, {**pixels.EXPECTED["B"], pixels.MISS: (.1,) * 3})
    for name, arm, point, channel in pixels.NEGATIVES:
        rows = dict(pixels.EXPECTED[arm])
        wrong = list(rows[point])
        wrong[channel] += 8 * pixels.RADIUS
        rows[point] = wrong
        with pytest.raises(ValueError, match="out of band"):
            pixels.verify_points(arm, rows)


def test_source_and_role_refusals():
    raw = source.sources()
    def options(arm):
        row, = [r for r in raw[arm].decode().splitlines() if r.startswith("  param production ")]
        return json.loads(json.loads(row.split("production ", 1)[1]))
    a, b = options("A"), options("B")
    assert a["point_shadow_casters"] == {"version": 2, "lights": ["lamp"], "exclude": []}
    a["point_shadow_casters"]["exclude"] = ["foreign"]
    assert a == b
    assert native.focused.development.selectors(json.dumps([native.SELECTOR])) == [native.SELECTOR]
    assert len(b["finite_patches"]["prototypes"]) == 2
    assert b["solid_surface"]["version"] == 3
    # Deliberately partial role tables exercise the guard before IR reception.
    def rows(arm):
        return dict(semantic=arm, schedule="same", roles=[dict(entry=entry, producer_key=arm+entry,
            specialization=arm if slot==0 else entry, hlsl_sha256=arm if slot==0 else "shared")
            for slot, entry in enumerate(source.ENTRIES)])
    records = {arm: rows(arm) for arm in raw}
    source.census(records)
    for slot, field in ((0, "producer_key"), (1, "hlsl_sha256"), (2, "specialization")):
        bad = deepcopy(records)
        bad["B"]["roles"][slot][field] = "A" + source.ENTRIES[0] if not slot else "foreign"
        with pytest.raises(ValueError):
            source.census(bad)
    wrong = [SimpleNamespace(entry_point=name, target="cs_6_0", hlsl="") for name in source.ENTRIES]
    with pytest.raises(ValueError, match="NW_POINT_SHADOW"):
        source.check_roles("A", wrong)
    with pytest.raises(ValueError, match="role order"):
        source.check_roles("A", wrong[::-1])


def test_schedule_and_wire_refusals():
    rows = [SimpleNamespace(opcode="frame."+op, operands=[SimpleNamespace(value=v) for v in args])
            for op, *args in source.FRAME]
    source.instructions(rows, "frame", source.FRAME)
    for index in (6, 8, 10):
        with pytest.raises(ValueError, match="schedule"):
            source.instructions(rows[:index]+rows[index+1:], "frame", source.FRAME)
    rows[9].operands[0].value = 4
    with pytest.raises(ValueError, match="schedule"):
        source.instructions(rows, "frame", source.FRAME)
    raw = bytearray(384)
    struct.pack_into("<8sHHIIIQQIIQQ", raw, 0, b"NWPKG1\n\0", 1, 0, 64, 1, 0, 64, len(raw), 7, 32, len(raw)-32, 0)
    for i, section in enumerate((b"CAP ", b"RES ", b"INIT", b"FRAM", b"PARM", b"RSIG", b"SHDR")):
        struct.pack_into("<4sIIQQI", raw, 64+32*i, section, 0, 3, 288, 48, 0)
    struct.pack_into("<HII", raw, 288, 1, 3, proof.MIB + 1)
    with pytest.raises(ValueError, match="DXIL bound"):
        proof.package(raw)
    with pytest.raises(ValueError, match="package size"):
        proof.package(bytes(4 * proof.MIB + 1))


def owner_record():
    phases = {"runtime": dict(start=1, end=50, cutoff=91), "prepare": dict(start=51, end=200, cutoff=311),
              "capture": dict(start=201, end=270, cutoff=301)}
    commands = {}
    scratch = r"D:\scratch"
    for name in native.PHASES:
        start = phases[name if name in phases else "prepare"]["start"]
        end = start+40
        commands[name] = dict(start=start, work=end+1, hard=end+21, end=end, slots=1, status="succeeded",
            argv=[r"C:\python.exe", "-B", r"D:\src\tools\ci\finite_material_native.py",
                  "_windows", name, scratch, str(end+1)], returncode=0, primary=None, safe_to_release=True,
            tree_empty=True, output_retired=True, cleanup_faults=[])
    host = {k: dict(ordinary=4, available=10*proof.GIB, slots=4) for k in phases}
    return dict(seconds=480, elapsed=100, start=0, work=480, hard=500, seal_start=271, phases=phases,
                host=host, commands=commands, scratch=scratch, status="passed")


def test_owner_clock_and_retirement():
    assert proof.budget("1700000000000", 1700000680) == (680, 300)
    with pytest.raises(ValueError):
        proof.budget("1700000000000", 1700000681)
    with pytest.raises(ValueError):
        proof.allocate(8, 4*proof.GIB-1)
    assert proof.allocate(8, 8*proof.GIB) == 3
    ticks = iter((1, 2))
    window = proof.window(10, 100, lambda: next(ticks))
    assert window.work_end == 10 and window.hard_end == 30
    native.verify_owner(owner_record())
    for key, value in (("tree_empty", False), ("output_retired", False), ("slots", 2),
                       ("returncode", 1), ("hard", 400), ("cleanup_faults", ["pipe"])):
        bad = owner_record()
        bad["commands"]["B"][key] = value
        with pytest.raises(ValueError):
            native.verify_owner(bad)
    bad = owner_record()
    bad["phases"]["prepare"]["cutoff"] = 312
    with pytest.raises(ValueError):
        native.verify_owner(bad)


def check_export_retirement(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    stage = scratch / "evidence"
    stage.mkdir(parents=True)
    focused_out = tmp_path / "focused"
    out = focused_out / "evidence/finite-material"
    out.mkdir(parents=True)
    helper = tmp_path / "mock-helper.exe"
    helper.write_bytes(b"mock helper")
    tools = {"nw02": {"path": helper, "sha256": "synthetic"}, "dxc": {"path": "unused"}}
    build = native.runner_budget.bounded_build
    first = build.Fault("finite/graphics", "timeout", "synthetic first failure", time.monotonic())
    checked = []

    def compile_package(graph, package, *, report_path, **options):
        arm = graph.parent.name
        assert graph == stage / arm / "source.nwgraph"
        assert package == Path.cwd() / "scene.nwp" and report_path == Path.cwd() / "build.json"
        package.write_bytes(b"finalized")
        report_path.write_bytes(b"{}")
        if arm == "B":
            residue = package.parent / ".nw03-compile-interrupted"
            residue.mkdir()
            (residue / "partial.dxil").write_bytes(b"partial")
            raise InterruptedError("synthetic worker cancelled after compiler output")

    def check_arm(stage_path, arm, roles, record, *, exports):
        assert stage_path == stage and exports == Path.cwd()
        assert (exports / "scene.nwp").read_bytes() == b"finalized"
        assert not (stage / arm / "scene.nwp").exists()
        checked.append(arm)

    def run_command(name, argv, *, cwd, window, emit, **kwargs):
        arm = argv[-3]
        emit(("export " + arm + "\n").encode())
        work = native.focused.guard.Deadline(window.work_end, "synthetic export")
        with monkeypatch.context() as worker:
            worker.chdir(cwd)
            if arm == "B":
                with pytest.raises(InterruptedError, match="synthetic worker cancelled"):
                    native.export(stage, arm, tools, work)
                return build.Result("cancelled", None, first, (), True, True, b"")
            native.export(stage, arm, tools, work)
        return build.Result("succeeded", 0, None, (), True, True, b"")

    with monkeypatch.context() as mock:
        mock.setattr(build, "run_command", run_command)
        mock.setattr(native.compiler, "_verified_nw02_executable", lambda *a, **k: nullcontext())
        mock.setattr(native.compiler, "compile_package", compile_package)
        mock.setattr(native.source, "sources", lambda: {"A": b"canonical A", "B": b"canonical B"})
        mock.setattr(native.source, "lower", lambda arm: ([], {"semantic": "synthetic"}))
        mock.setattr(proof, "arm_files", check_arm)
        owner = native.runner_budget.OwnedBuilds(10, 10, 10, proof.CLEANUP)
        records = {}
        args = dict(cutoff=owner.work_end, scratch=scratch, owner=owner, records=records)
        native.run_phase("A", 1, owner.family(), **args)
        with pytest.raises(native.runner_budget.BoundedCommandFailure, match="synthetic first failure") as failure:
            native.run_phase("B", 1, owner.family(), **args)
    assert checked == ["A"] and failure.value.result.primary is first
    assert records["A"]["safe_to_release"] and records["B"]["safe_to_release"]
    assert records["B"]["status"] == "cancelled"
    proof.quota(scratch, retained=False)
    proof.copy_retired(stage, out, if_empty=True)
    assert (out / "A/source.nwgraph").read_bytes() == b"canonical A"
    assert (out / "A/scene.nwp").read_bytes() == b"finalized"
    assert (out / "A/build.json").read_bytes() == b"{}"
    assert (out / "B/source.nwgraph").read_bytes() == b"canonical B"
    assert (out / "B.log").read_bytes() == b"export B\n"
    assert not (out / "B/scene.nwp").exists() and not (out / "B/build.json").exists()
    residue = scratch / "worker-B/.nw03-compile-interrupted"
    assert (residue / "partial.dxil").read_bytes() == b"partial"
    native.focused.development.validate_focused_evidence(focused_out)
    (out / "B" / residue.name).mkdir()
    with pytest.raises(ValueError, match="hidden focused evidence directory"):
        native.focused.development.validate_focused_evidence(focused_out)


def test_artifact_quota_and_paths(tmp_path, monkeypatch):
    check_export_retirement(tmp_path, monkeypatch)
    stage, out = tmp_path / "source", tmp_path / "destination"
    stage.mkdir()
    out.mkdir()
    log = stage / "record.log"
    with log.open("wb") as stream:
        stream.truncate(8*proof.MIB + 1)
    with pytest.raises(ValueError, match="log quota"):
        proof.copy_retired(stage, out)
    assert not list(out.iterdir())
    log.write_bytes(b"ok")
    alias = stage / "duplicate"
    os.link(log, alias)
    with pytest.raises(ValueError, match="nonordinary"):
        proof.quota(stage)
    alias.unlink()
    if sys.platform != "win32":
        (stage / "link").symlink_to(tmp_path, target_is_directory=True)
        with pytest.raises(ValueError, match="linked"):
            proof.copy_retired(stage, out)
        (stage / "link").unlink()
    proof.copy_retired(stage, out)
    assert proof.quota(out) == (1, 2)

    # Exercise the reparse-point branch on every OS. A late refusal after
    # enumerating the flagged directory must fail this test.
    blocked = {out, stage / "A", stage / "frame-A"}
    for folder in blocked - {out}:
        folder.mkdir()
    original_info, original_walk = Path.lstat, Path.iterdir

    def flagged(path):
        item = original_info(path)
        if path in blocked:
            return SimpleNamespace(st_mode=item.st_mode, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return item

    def observe(path):
        assert path not in blocked, "descended before reparse-point validation"
        return original_walk(path)

    monkeypatch.setattr(Path, "lstat", flagged)
    monkeypatch.setattr(Path, "iterdir", observe)
    clean = tmp_path / "retired"
    clean.mkdir()
    with pytest.raises(ValueError, match="linked path"):
        proof.copy_retired(clean, out, if_empty=True)
    with pytest.raises(ValueError, match="linked path"):
        proof.arm_files(stage, "A")
    blocked.remove(stage / "A")
    with pytest.raises(ValueError, match="linked path"):
        proof.session(stage, "A", {}, {}, "reader.exe", "scratch")
    monkeypatch.setattr(native.native, "capture_session", lambda *a, **k: {"events": []})
    with pytest.raises(ValueError, match="linked path"):
        native.cold_session(stage, "A", "reader.exe", {}, 100)
    assert not (stage / "frame-A/events.json").exists()


def test_capture_identity_and_statistics(tmp_path, monkeypatch):
    adapter = dict(adapter_vendor_id=0x1414, adapter_device_id=0x8c, adapter_subsystem_id=0,
        adapter_luid_low=1, adapter_luid_high=0, adapter_is_software=True,
        driver_version="1.2.3.4", windows_build_number=26000)
    stats = dict(**adapter, adapter_identity_queried=True, package_sha256="pkg", frames_rendered=1,
        session_renders=1, frames_presented=0, width=64, height=48, engine_upload_bytes=131072,
        authoring_executed_init_dispatches=0, authoring_skipped_init_dispatches=0, fence_retired=True,
        post_initialization_allocation_violation=False, engine_descriptor_count=4, engine_resource_bytes=262144,
        peak_engine_resource_bytes=262144, engine_cumulative_resource_bytes=327680, package_plan_bytes=262144,
        engine_heap_count=1, allocation_calls=6, frame_instructions=["frame."+op[0] for op in source.FRAME])
    proof.statistics(stats, adapter, "pkg")
    for field, value in (("package_sha256", "wrong"), ("adapter_is_software", False),
                         ("engine_upload_bytes", 0), ("engine_descriptor_count", 17),
                         ("frames_presented", 1), ("engine_resource_bytes", 123),
                         ("frame_instructions", []), ("fence_retired", False)):
        with pytest.raises(ValueError):
            proof.statistics({**stats, field: value}, adapter, "pkg")
    (tmp_path / "A").mkdir()
    (tmp_path / "frame-A").mkdir()
    (tmp_path / "A/scene.nwp").write_bytes(b"fixture")
    with pytest.raises(ValueError, match="budget"):
        proof.session(tmp_path, "A", {"command": []}, adapter, "reader.exe", str(PureWindowsPath("D:/scratch")))

    failure = RuntimeError("original reader failure")

    def fail_reader(*args, **kwargs):
        raise failure

    def fail_write(*args):
        raise OSError("secondary storage failure")

    monkeypatch.setattr(native.native, "capture_session", fail_reader)
    monkeypatch.setattr(native.native, "save", fail_write)
    with pytest.raises(RuntimeError, match="original reader failure") as exc:
        native.cold_session(tmp_path, "A", "reader.exe", {}, 100)
    assert exc.value is failure and "secondary storage failure" in failure.__notes__[0]
    monkeypatch.setattr(native.native, "capture_session", lambda *a, **k: {"events": []})
    with pytest.raises(OSError, match="secondary storage failure"):
        native.cold_session(tmp_path, "A", "reader.exe", {}, 100)
