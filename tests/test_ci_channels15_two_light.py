"""Source6 observer controls; synthetic comparator bytes are not native proof."""
from copy import deepcopy
from dataclasses import replace
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import channels15_native as native
import nw03_compiler as compiler
import nwp_package as wire
from test_ci_channels15_native import structural_program

SPEC = json.loads((native.FIXTURES / "two-light-spec.json").read_bytes())


def control_frame(source):
    """Place the frozen predicate values in artificial bytes, not a render."""
    group, = [row for row in SPEC["pixel_controls"] if row["source"] == source]
    raw = bytearray(struct.pack("<4f", 0., 0., 0., 1.) * (96 * 96))
    for row in group["pixels"]:
        x, y = row["pixel"]
        struct.pack_into("<4f", raw, 16 * (x + 96 * y), *(c / 255 for c in row["rgba8"]))
    return bytes(raw)


def test_two_light_frozen_controls_retained_prefix_and_exact_total_budget():
    for name, expected in native.TWO_LIGHT_HASHES.items():
        assert native.sha((native.FIXTURES / name).read_bytes()) == expected
    assert native.FRAME_BUDGET == 13 and native.CAPTURE_BYTES == 3506176
    assert native.TOTAL_FRAME_BUDGET == 16 and native.TOTAL_CAPTURE_BYTES == 3948544
    assert native.COMMAND_SECONDS == 360 and native.CLEANUP_SECONDS == 20
    for name in native.TWO_LIGHT_SOURCES:
        assert len(native.check_two_light(control_frame(name), SPEC, name)) == 12
    before, edited = (control_frame(name) for name in native.TWO_LIGHT_SOURCES)
    assert native.check_reload(before, edited, edited, frame_bytes=147456)["bytes_compared"] == 147456
    with pytest.raises(ValueError, match="missing or duplicate"):
        native.check_two_light(edited, SPEC, "bwsquare-two-point-source")


@pytest.mark.parametrize("failure", ["wrong-policy", "nonfinite", "nonunorm", "alpha", "extent", "background"])
def test_two_light_comparator_rejects_bad_output_without_refitting_controls(failure):
    raw = bytearray(control_frame(native.TWO_LIGHT_SOURCES[0]))
    if failure == "wrong-policy": raw = control_frame(native.TWO_LIGHT_SOURCES[1])
    elif failure == "nonfinite": struct.pack_into("<f", raw, 0, float("nan"))
    elif failure == "nonunorm": struct.pack_into("<f", raw, 0, .5)
    elif failure == "alpha": struct.pack_into("<f", raw, 12, 0.)
    elif failure == "extent": raw = raw[:-16]
    else: struct.pack_into("<f", raw, 16 * (2 + 96 * 2), 1 / 255)
    with pytest.raises(ValueError):
        native.check_two_light(raw, SPEC, native.TWO_LIGHT_SOURCES[0])


def test_shadow_edit_reconstruction_requires_both_ps_roles_and_full25_dispatches():
    docs = [compiler.load_graph(native.FIXTURES / (name + ".nwgraph")) for name in native.TWO_LIGHT_SOURCES]
    (before, first, report), (edited, second, _) = [structural_program(d, static=True, extent=(96, 96)) for d in docs]
    assert native.check_source_package(docs[0], before, report, static=True, extent=(96, 96)) == first
    assert native.check_two_light_edit(before, edited, first, second) == 25
    with pytest.raises(ValueError, match="both light pixel"):
        native.check_two_light_edit(before, replace(edited, shaders=before.shaders), first, second)
    changed = list(edited.shaders)
    index = next(i for i, row in enumerate(changed) if row.shader_id == 2027)
    changed[index] = before.shaders[index]
    with pytest.raises(ValueError, match="both light pixel"):
        native.check_two_light_edit(before, replace(edited, shaders=changed), first, second)
    with pytest.raises(ValueError, match="fixed program"):
        native.check_two_light_edit(before, replace(edited, initialization=edited.initialization[:-1]), first, second)
    with pytest.raises(ValueError, match="compiled role does not match"):
        native.check_source_package(docs[1], before, report, static=True, extent=(96, 96))


@pytest.mark.parametrize("failure", ["none", "first", "hot", "cold-bytes", "bad-prefix", "skipped-init"])
def test_two_light_append_preserves13_prefix_and_stops_at_first_new_failure(tmp_path, monkeypatch, failure):
    before, edited = (control_frame(name) for name in native.TWO_LIGHT_SOURCES)
    prefix = [{"existing_session": i} for i in range(8)]
    receipt = {"sessions": deepcopy(prefix), "frames_submitted": 13, "frames_captured": 13,
               "motion_first_a": {"sha256": "preserved"}, "semantic_controls": {"existing": "preserved"}}
    if failure == "bad-prefix": receipt["frames_captured"] = 12
    original, changed = tmp_path / "original.nwp", tmp_path / "edited.nwp"
    deadline = native.time.monotonic() + 20
    calls = []
    def capture(reader, package, ticks, folder, observed, shared_deadline, **options):
        assert observed is receipt and shared_deadline == deadline
        assert options["frame_budget"] == 16 and options["extent"] == (96, 96)
        assert options["validation"] and options["observe_native_failure"]
        assert options["reload_after_first"] == ((changed, 25) if package == original else None)
        calls.append((package, ticks)); folder.mkdir()
        receipt["sessions"].append({"synthetic_protocol_only": True})
        for i, tick in enumerate(ticks):
            assert tick == 6000
            data = before if package == original and i == 0 else edited
            if failure == "first" and package == original and i == 0: data = edited
            if failure == "hot" and package == original and i == 1: data = before
            if failure == "cold-bytes" and package == changed:
                data = bytearray(data); struct.pack_into("<f", data, 0, 1 / 255)
            path = folder / ("before-edit.rgba32f" if package == original and i == 0 else "tick_6000.rgba32f")
            path.write_bytes(data)
            receipt["frames_submitted"] += 1; receipt["frames_captured"] += 1
            options["on_frame"](tick, path)
    monkeypatch.setattr(native.host, "capture_session", capture)
    def observe():
        native.observe_two_light(tmp_path / "reader", original, changed,
                                 24 if failure == "skipped-init" else 25,
                                 tmp_path, receipt, deadline, SPEC)
    if failure == "none":
        observe()
        assert calls == [(original, (6000, 6000)), (changed, (6000,))]
        assert receipt["frames_submitted"] == receipt["frames_captured"] == 16
        assert len(receipt["sessions"]) == 10
        assert receipt["two_light_edited_comparison"]["bytes_compared"] == 147456
    else:
        with pytest.raises(ValueError): observe()
        assert len(calls) == (0 if failure in ("bad-prefix", "skipped-init") else 2 if failure == "cold-bytes" else 1)
        assert receipt["frames_submitted"] == {"first": 14, "hot": 15, "cold-bytes": 16,
                                                "bad-prefix": 13, "skipped-init": 13}[failure]
    assert receipt["sessions"][:8] == prefix
    assert receipt["motion_first_a"] == {"sha256": "preserved"}
    assert receipt["semantic_controls"]["existing"] == "preserved"


def test_two_light_preparation_compiles_only_two_neutral_packages_and_reuses_one_deadline(tmp_path, monkeypatch):
    out = tmp_path / "out"; out.mkdir()
    args = SimpleNamespace(out=out, dxc=tmp_path / "dxc")
    deadline = native.time.monotonic() + 30
    commands = []
    receipt = {"ordinary_sources": []}
    def command(argv, *, cwd, log, timeout):
        assert 0 < timeout <= 30 and cwd == ROOT
        source, package = Path(argv[3]), Path(argv[4])
        assert source.stem in native.TWO_LIGHT_SOURCES
        commands.append(source.stem)
        document = compiler.load_graph(source)
        model, _, report = structural_program(document, static=True, extent=(96, 96))
        package.write_bytes(wire.encode_package(model))
        Path(argv[-1]).write_text(json.dumps(report))
    observed = []
    def observe(reader, original, edited, dispatches, folder, same_receipt, shared_deadline, spec):
        assert dispatches == 25 and folder == out and same_receipt is receipt and shared_deadline == deadline
        observed.append((original.name, edited.name))
    monkeypatch.setattr(native.host, "command", command)
    monkeypatch.setattr(native, "observe_two_light", observe)
    native.run_two_light(args, tmp_path / "reader", receipt, deadline)
    assert commands == list(native.TWO_LIGHT_SOURCES)
    assert len(observed) == 1 and len(receipt["ordinary_sources"]) == 2
    assert all(r["source_renderer_version"] == 6 and r["retained_version"] == 5 for r in receipt["ordinary_sources"])
    assert "deferred-to-source-adoption" in receipt["two_light_source_native"]
    assert (out / "bwsquare-two-point-source.nwgraph").is_file()
    assert not (out / "bwsquare-two-point-source.nwp").exists()


def _check_shared_cleanup(tmp_path, monkeypatch, failure, cleanup_start, *, log_write_failure=False):
    """Real caller/comparator/receipt with deterministic process I/O; no GPU."""
    tmp_path.mkdir()
    host = native.host
    clock, waits, joins, commands, closes, annotations = [0.], [], [], [], [], []
    semantic_failure = failure != "otherwise-successful-close"
    stuck = failure in ("both-waits", "quit", "kill")
    original, edited, executable = (tmp_path / n for n in ("a.nwp", "b.nwp", "reader.exe"))
    for path in original, edited, executable:
        path.write_bytes(path.name.encode())
    adapter = dict(adapter_vendor_id=1, adapter_device_id=1, adapter_subsystem_id=0,
                   adapter_luid_low=1, adapter_luid_high=0, adapter_is_software=True,
                   driver_version="protocol-only", windows_build_number=1)
    ready = dict(event="ready", package_sha256=host.digest(original), adapter_identity_queried=True, **adapter)
    rendered = dict(event="rendered", ok=True, tick=6000, capture=True, stats=True, exit_code=0)
    shutdown = dict(event="shutdown", ok=True, fence_retired=True, session_renders=1)
    rows = [ready, rendered] + ([] if semantic_failure else [shutdown])

    class Input(io.StringIO):
        def write(self, value):
            commands.append(value.strip())
            return super().write(value)
        def flush(self):
            if commands[-1] == "quit" and semantic_failure:
                clock[0] += .25  # This consumed time must reduce the next wait.
                if failure == "quit":
                    raise BrokenPipeError("unit quit failure")
        def close(self):
            closes.append("stdin")
            if failure == "stdin-close":
                raise OSError("unit stdin close failure")
            super().close()

    class Output(io.StringIO):
        def close(self):
            closes.append("stdout")
            if failure in ("stdout-close", "otherwise-successful-close"):
                raise OSError("unit stdout close failure")
            super().close()

    class Reader:
        def __init__(self):
            self.stdin, self.stdout = Input(), Output("".join(json.dumps(r) + "\n" for r in rows))
            self.returncode = None
            self.killed = 0
        def poll(self):
            return self.returncode
        def wait(self, timeout):
            waits.append((clock[0], timeout))
            if stuck:
                clock[0] += timeout
                raise subprocess.TimeoutExpired("unit reader", timeout)
            self.returncode = 0
            return 0
        def kill(self):
            self.killed += 1
            if failure == "kill":
                raise OSError("unit kill failure")

    class Pump:
        def __init__(self, *, target, daemon):
            assert daemon
            self.target = target
        def start(self):
            self.target()
        def join(self, timeout):
            joins.append((clock[0], timeout))
            if stuck:
                clock[0] += timeout
        def is_alive(self):
            return stuck

    reader = Reader()
    raw = struct.pack("<4f", 0., 0., 0., 1.) * (96 * 96)
    def launch(argv, **kwargs):
        folder = Path(argv[argv.index("--capture-dir") + 1])
        (folder / "tick_6000.rgba32f").write_bytes(raw)
        Path(argv[argv.index("--stats-json") + 1]).write_text(json.dumps(dict(
            **adapter, package_sha256=host.digest(original), fence_retired=True,
            session_renders=1, frames_rendered=1, width=96, height=96,
            post_initialization_allocation_violation=False)))
        return reader
    observed = []
    actual_check = native.check_two_light
    def checked(*args):
        try:
            return actual_check(*args)
        except ValueError as exc:
            observed.append(str(exc))
            clock[0] = cleanup_start
            raise
    def enter(args, receipt, deadline):
        receipt.update(sessions=[{"existing_session": i} for i in range(8)],
                       frames_submitted=13, frames_captured=13)
        if semantic_failure:
            native.observe_two_light(executable, original, edited, 25, args.out, receipt, deadline, SPEC)
        else:
            receipt["phase"] = "ordinary session close"
            host.capture_session(executable, original, (6000,), args.out / "one", receipt, deadline,
                                 extent=(96, 96), frame_budget=16)
    monkeypatch.setattr(host.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(host.subprocess, "Popen", launch)
    monkeypatch.setattr(host.threading, "Thread", Pump)
    monkeypatch.setattr(native, "check_two_light", checked)
    monkeypatch.setattr(native, "run", enter)
    real_write = host.os.write
    def write(fd, raw):
        if raw.startswith(b"\nNW_HOST_CLEANUP_FAILURE "):
            annotations.append((clock[0], raw))
            assert len(raw) <= 128 and b"unit " not in raw
            clock[0] += .125  # Annotation time consumes the same reserve.
            if log_write_failure:
                raise OSError("unit annotation write failure")
        return real_write(fd, raw)
    monkeypatch.setattr(host.os, "write", write)
    output = tmp_path / "out"
    assert native.main(["--reader-receipt", str(tmp_path / "prior.json"), "--revision", "a" * 40,
                        "--dxc", str(executable), "--out", str(output)]) == 1
    receipt = json.loads((output / "receipt.json").read_bytes())
    folder = output / ("two-light-source" if semantic_failure else "one")
    event_bytes = (folder / "events.json").read_bytes()
    assert json.loads(event_bytes) == rows
    stderr = (folder / "stderr.log").read_bytes()
    assert len(annotations) <= 1
    if failure in ("stdin-close", "stdout-close", "otherwise-successful-close"):
        operation = "stdin_close" if failure == "stdin-close" else "stdout_close"
        expected = f"\nNW_HOST_CLEANUP_FAILURE operation={operation} exception=OSError\n".encode()
        assert annotations == [(cleanup_start + (.25 if semantic_failure else 0), expected)]
        assert stderr == (b"" if log_write_failure else expected)
    elif annotations:
        operation = "quit_send" if failure == "quit" else "quit_wait"
        kind = "BrokenPipeError" if failure == "quit" else "TimeoutExpired"
        assert stderr == f"\nNW_HOST_CLEANUP_FAILURE operation={operation} exception={kind}\n".encode()
    else:
        assert cleanup_start >= 355 and stderr == b""
    capture = folder / ("before-edit.rgba32f" if semantic_failure else "tick_6000.rgba32f")
    assert capture.read_bytes() == raw
    assert receipt["frames_submitted"] == receipt["frames_captured"] == 14
    assert len(receipt["sessions"]) == 9
    assert receipt["sessions"][-1]["captures"][0]["sha256"] == host.digest(capture)
    assert sum(c.startswith("render ") for c in commands) == 1
    assert not any(c.startswith("load ") for c in commands)
    if semantic_failure:
        assert len(observed) == 1 and "control 24,24 differs" in observed[0]
        assert receipt["reason"] == receipt["first_failure"]["reason"] == observed[0]
        assert receipt["first_failure"]["phase"] == "two-light source and full-bank shadow-policy reload"
        end = min(cleanup_start + 20, 360.)
        assert all(timeout <= max(0., end - start) for start, timeout in [*waits, *joins])
        assert all(start < end for start, _ in annotations)
        assert clock[0] <= max(cleanup_start, end)
        if stuck:
            assert reader.killed == 1 and closes == []
        if failure == "both-waits":
            assert len(waits) == (1 if cleanup_start >= 360 else 2)
            assert waits[-1][1] <= max(0., end - waits[-1][0])
            assert joins[-1][1] == 0
    else:
        assert not observed
        assert receipt["first_failure"]["reason"] == "unit stdout close failure"
        assert closes == ["stdin", "stdout"] and reader.killed == 0
    return receipt["first_failure"], event_bytes


@pytest.mark.parametrize("failure,cleanup_start", [
    ("both-waits", 100.), ("both-waits", 355.), ("both-waits", 361.),
    ("quit", 100.), ("kill", 100.), ("stdin-close", 100.), ("stdout-close", 100.),
    ("otherwise-successful-close", 0.),
])
def test_actual_shared_cleanup_keeps_first_observation_and_one_absolute_budget(
        tmp_path, monkeypatch, failure, cleanup_start):
    with monkeypatch.context() as patch:
        primary = _check_shared_cleanup(tmp_path / "observed", patch, failure, cleanup_start)
    if failure == "stdin-close":
        # The same close failure must preserve identical primary/event bytes
        # even when the raw annotation itself cannot be written.
        with monkeypatch.context() as patch:
            assert _check_shared_cleanup(tmp_path / "write-failure", patch, failure, cleanup_start,
                                         log_write_failure=True) == primary
