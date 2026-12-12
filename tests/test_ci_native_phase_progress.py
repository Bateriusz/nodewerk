"""NW-55 parent-only telemetry; no Windows/adapter/native compute claim."""

import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/ci"), str(ROOT / "tools")]
import bunt_film_native as capture
import bunt_raster_native as host
import native_phase_progress as progress


def events(lines):
    return [json.loads(line) for line in lines]


def test_nested_elapsed_known_work_and_observed_failure_without_message():
    actual = [40.0]
    rows = []
    observer = progress.Observer(rows.append, clock=lambda: actual[0], utc_clock=lambda: 0.)
    with pytest.raises(subprocess.TimeoutExpired):
        with observer.span("work"):
            observer.begin_work(40., 400., native_fence_ms=5000)
            with observer.span("package-compile", role="direct", deadline=400.):
                actual[0] += 350.
            with observer.span("frame-ack", role="direct", frame=1, tick=87270,
                               deadline=400., effective=True):
                actual[0] += 10.
                raise subprocess.TimeoutExpired(["secret-token", r"C:\private-source"], 10.)
    assert observer.finish()
    data = events(rows)
    assert [row["event"] for row in data] == ["START","START","END","START","FAIL","FAIL","TRACE"]
    outer, compilation, end, frame, failed, final, trace = data
    assert (compilation["parent"], frame["parent"]) == (outer["id"], outer["id"])
    assert end["configured_work_ms"] == 360000 and end["duration_ms"] == 350000
    assert end["configured_native_fence_ms"] == 5000
    assert end["global_work_remaining_ms"] == 10000 and end["effective_remaining_ms"] is None
    assert frame["effective_remaining_ms"] is None and frame["deadline_owner"] == "unknown"
    assert failed["failure"] == "subprocess-timeout" and failed["timeout_owner"] == "unknown"
    assert failed["first_fault"] == final["first_fault"] == frame["id"]
    assert final["elapsed_ms"] == 360000 and final["duration_ms"] == 360000
    assert compilation["utc"] == "1970-01-01T00:00:00.000+00:00"
    assert trace["status"] == "drained"
    assert not any("secret-token" in line or "private-source" in line for line in rows)


def test_closed_role_schema_does_not_log_untrusted_string_or_claim_measurement():
    rows = []
    observer = progress.Observer(rows.append)
    with observer.span("package-compile", role="private/user/env/path"):
        pass
    assert not observer.finish()
    assert events(rows) == [{"schema": progress.SCHEMA, "event": "TRACE",
                              "status": "incomplete", "attempted_records": 0}]


def test_blocked_sink_cannot_delay_proof_or_manufacture_success():
    entered, release = threading.Event(), threading.Event()
    rows = []

    def stuck(wire):
        entered.set()
        release.wait(5)
        rows.append(wire)

    observer = progress.Observer(stuck, buffer=1)
    failure = OSError("private checkout file")
    try:
        try:
            with observer.span("work"):
                assert entered.wait(1)
                for _ in range(10):
                    with observer.span("package-compile"):
                        pass
                raise failure
        except OSError as exc:
            assert exc is failure
        else:
            pytest.fail("proof error was swallowed")
        start = time.monotonic()
        assert not observer.finish()
        assert time.monotonic() - start < 1
        assert rows == []
    finally:
        release.set()
    assert not observer.finish()
    assert events(rows)[-1]["status"] == "incomplete"


def test_failed_sink_cannot_promote_or_change_proof():
    called = threading.Event()

    def failed(_):
        called.set()
        raise OSError("unprintable")

    observer = progress.Observer(failed)
    with pytest.raises(ValueError, match="unchanged"):
        with observer.span("work"):
            assert called.wait(1)
            raise ValueError("unchanged")
    assert not observer.finish()


@pytest.mark.skipif(os.name == "nt", reason="POSIX raw-pipe containment fixture, not Windows evidence")
def test_full_console_pipe_cannot_abort_interpreter(tmp_path):
    fixture = '''
import os
import sys
from pathlib import Path
import time
import native_phase_progress as p
reader, writer = os.pipe()
os.set_blocking(writer, False)
try:
    while True:
        os.write(writer, bytes(4096))
except BlockingIOError:
    pass
os.set_blocking(writer, True)
sys.stderr = os.fdopen(writer, "w")
observer = p.Observer(p.ConsoleSidecar(sys.stderr, Path(sys.argv[1])))
with observer.span("work"):
    time.sleep(.025)
assert not observer.finish()
'''
    completed = subprocess.run([sys.executable, "-c", fixture, str(tmp_path / "trace.jsonl")],
                               env={**os.environ, "PYTHONPATH": str(ROOT / "tools/ci")},
                               capture_output=True, timeout=3, check=False)
    assert completed.returncode == 0, completed.stderr
    assert (tmp_path / "trace.jsonl").read_bytes() == b""


def test_default_cli_proof_shape_and_trace_opt_in(tmp_path):
    command = [sys.executable, str(ROOT / "tools/ci/start004_projection_native.py"),
               "--reader-receipt", "not-read", "--revision", "0" * 40, "--dxc", "not-read"]
    if sys.platform == "win32":
        pytest.skip("fixture checks the original non-Windows platform rejection only")
    for mode in ("stock", "opt-in"):
        out = tmp_path / mode
        result = subprocess.run(command + ["--out", str(out)]
                                + ([] if mode == "stock" else ["--native-phase-progress"]),
                                cwd=ROOT, capture_output=True, check=False, text=True, timeout=20)
        assert result.returncode == 1
        receipt = json.loads((out / "receipt.json").read_text())
        assert receipt["format"] == "nodewerk.start004-projection-native.v1"
        assert receipt["frames_submitted"] == receipt["frames_captured"] == 0
        assert receipt["work_seconds"] == 360 and receipt["offline_frame_wait_ms"] == 5000
        if mode == "stock":
            stock = (result.stdout, receipt)
            assert result.stderr == ""
            assert not (out / "native-phase-progress.jsonl").exists()
        else:
            assert stock == (result.stdout, receipt)
            wire = (out / "native-phase-progress.jsonl").read_text().splitlines()
            assert ["NW55 " + line for line in wire] == result.stderr.splitlines()
            assert [row["event"] for row in events(wire)] == ["START", "FAIL", "TRACE"]


@pytest.mark.parametrize("case", ["proof-only", "proof-and-cleanup", "cleanup-only", "native-expiry"])
def test_actual_session_wrapper_observes_original_failures(tmp_path, monkeypatch, case):
    cleanup_fail = case in ("proof-and-cleanup", "cleanup-only")
    reject_frame = case in ("proof-only", "proof-and-cleanup")
    native_expiry = case == "native-expiry"
    # A real child delivers protocol lines, not rendered frame bytes/GPU evidence.
    reader = tmp_path / "reader.py"
    reader.write_text('''
import hashlib, json, sys
from pathlib import Path
package = Path(sys.argv[sys.argv.index("--package")+1])
assert sys.argv[sys.argv.index("--offline-frame-wait-ms")+1] == "5000"
ready = {"event":"ready","package_sha256":hashlib.sha256(package.read_bytes()).hexdigest(),
         "adapter_identity_queried":True,"adapter_vendor_id":1,"adapter_device_id":1,
         "adapter_subsystem_id":0,"adapter_luid_low":1,"adapter_luid_high":0,
         "adapter_is_software":True,"driver_version":"fixture","windows_build_number":1}
print(json.dumps(ready), flush=True)
count = 0
for command in sys.stdin:
    if command.startswith("render "):
        count += 1
        if WITHHOLD:
            continue
        print(json.dumps({"event":"rendered","ok":True,"tick":int(command.split()[1]),
                          "capture":True,"stats":True,"exit_code":0}), flush=True)
    elif command.strip() == "quit":
        print(json.dumps({"event":"shutdown","ok":True,"fence_retired":True,
                          "session_renders":count}), flush=True)
        break
'''.replace("WITHHOLD", repr(native_expiry)))
    package = tmp_path / "unit.package"
    package.write_bytes(b"synthetic protocol")
    real_popen = subprocess.Popen
    processes = []
    calls = []

    class ErrOnClose:
        def __init__(self, stream):
            self._stream = stream

        def write(self, text):
            return self._stream.write(text)

        def flush(self):
            return self._stream.flush()

        def close(self):
            self._stream.close()
            raise OSError("stock cleanup failure")

    def launch(argv, **kwargs):
        calls.append(argv)
        proc = real_popen([sys.executable, *argv], **kwargs)
        processes.append(proc)
        if cleanup_fail:
            proc.stdin = ErrOnClose(proc.stdin)
        return proc

    monkeypatch.setattr(capture.subprocess, "Popen", launch)
    monkeypatch.setattr(capture, "readback_stats", lambda *a, **k: {})
    monkeypatch.setattr(capture.reader_contract, "_events", lambda *a, **k: None)
    rows = []
    observer = progress.Observer(rows.append)
    started = time.monotonic()
    deadline = started + (1 if native_expiry else 360)
    observer.begin_work(started, deadline)
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
    error = ValueError("stock color failure")

    def check(*_):
        if reject_frame:
            raise error
        return {}

    folder = tmp_path / "session"
    expected = (capture.wait_observation.OuterDeadlineExpired if native_expiry else
                OSError if cleanup_fail else ValueError)
    try:
        with pytest.raises(expected) as failed:
            with observer.span("capture-role", role="direct", deadline=deadline):
                capture._capture_session(reader, package, (87270, 174541), folder, receipt, check,
                                         frame_limit=23, offline_frame_wait_ms=5000,
                                         observation_role="direct", observation_roles={"direct": (87270, 174541)},
                                         deadline=deadline, extent=(64,48), observer=observer)
        if cleanup_fail and reject_frame:
            assert failed.value.__context__ is error  # legacy masking is intentionally not changed
        elif reject_frame:
            assert failed.value is error
    finally:
        for proc in processes:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
            proc.stdout.close()
    assert observer.finish()
    data = events(rows)
    observed = [(row["event"], row.get("phase")) for row in data]
    cleanup = next(row for row in data if row.get("phase") == "reader-cleanup" and row["event"] != "START")
    outer = next(row for row in data if row.get("phase") == "capture-role" and row["event"] == "FAIL")
    for row in data:
        if row.get("phase") in ("reader-launch", "frame-submit", "reader-retire"):
            assert row["effective_remaining_ms"] is None
    if native_expiry:
        assert ("START", "frame-ack") in observed and ("END", "frame-ack") not in observed
        assert ("START", "frame-accept") not in observed
        first = next(row for row in data if row.get("phase") == "frame-ack" and row["event"] == "FAIL")
        assert first["timeout_owner"] == first["deadline_owner"] == "unknown"
        assert first["failure"] == "legacy-outer-expiry" and first["id"] == first["first_fault"]
        assert outer["first_fault"] == first["id"]
        assert cleanup["event"] == "END"
    elif reject_frame:
        assert observed.index(("END", "frame-ack")) < observed.index(("FAIL", "frame-accept"))
        assert observed.index(("FAIL", "capture-failure")) < observed.index(("START", "reader-cleanup"))
        assert not ("END", "frame-accept") in observed
        assert not ("START", "reader-retire") in observed
        first = next(row for row in data if row.get("phase") == "frame-accept" and row["event"] == "FAIL")
        assert first["first_fault"] == first["id"]
        if cleanup_fail:
            assert cleanup["event"] == "FAIL" and cleanup["secondary"] and cleanup["first_fault"] == first["id"]
        else:
            assert cleanup["event"] == "END"
    else:
        assert ("END", "reader-retire") in observed
        assert cleanup["event"] == "FAIL" and not cleanup["secondary"]
        assert cleanup["id"] == cleanup["first_fault"] == outer["first_fault"]
    if native_expiry or reject_frame:
        assert receipt["frames_submitted"] == 1 and receipt["frames_captured"] == 0
        assert receipt["first_pending"][0].name == "tick_87270.rgba32f"
    else:
        assert receipt["frames_submitted"] == receipt["frames_captured"] == 2
    assert not any("stock color failure" in line or "stock cleanup failure" in line for line in rows)



def test_unmarked_legacy_expiry_does_not_infer_owner_from_a_phase():
    rows = []
    observer = progress.Observer(rows.append, clock=lambda: 40.)
    observer.begin_work(40., 400., native_fence_ms=5000)
    with pytest.raises(capture.wait_observation.OuterDeadlineExpired):
        with observer.span("frame-ack", role="direct", frame=1, tick=87270,
                           deadline=400., effective=True):
            raise capture.wait_observation.OuterDeadlineExpired()
    assert observer.finish()
    failure = events(rows)[1]
    assert failure["failure"] == "legacy-outer-expiry"
    assert failure["timeout_owner"] == failure["deadline_owner"] == "unknown"


def test_observation_epoch_never_resets_when_stock_work_begins():
    now = [40.]
    rows = []
    observer = progress.Observer(rows.append, clock=lambda: now[0])
    now[0] = 42.
    with observer.span("work"):
        now[0] = 45.
        observer.begin_work(now[0], now[0] + 360.)
        with observer.span("reader-eligibility", deadline=405.):
            now[0] = 49.
    assert observer.finish()
    observed = events(rows)[:-1]
    assert [r["elapsed_ms"] for r in observed] == [2000, 5000, 9000, 9000]
    assert [r["work_elapsed_ms"] for r in observed] == [None, 0, 4000, 4000]


def test_work_exhaustion_at_stock_remaining_before_subprocess(tmp_path, monkeypatch):
    rows = []
    observer = progress.Observer(rows.append, clock=lambda: 400.)
    observer.begin_work(40., 400.)
    monkeypatch.setattr(host, "_command_deadline", 400.)
    calls = []

    def read_budget():
        calls.append("clock")
        return 400.

    monkeypatch.setattr(host, "time", SimpleNamespace(monotonic=read_budget))
    monkeypatch.setattr(host.subprocess, "run", lambda *a, **k: pytest.fail("subprocess attempted"))
    for diagnostic in (None, observer):
        log = tmp_path / ("stock.log" if diagnostic is None else "observed.log")
        with pytest.raises(ValueError) as failed:
            with progress.span(diagnostic, "package-compile", role="direct", deadline=400.):
                host.command(["private-exe"], cwd=tmp_path, log=log,
                             **({} if diagnostic is None else {"observer": diagnostic}))
        assert str(failed.value) == "full native command work budget exhausted; cleanup reserve retained"
    assert calls == ["clock", "clock"]
    assert (tmp_path / "stock.log").read_bytes() == (tmp_path / "observed.log").read_bytes()
    with pytest.raises(ValueError):
        with observer.span("source-authority", deadline=400.):
            host.remaining(1)
    assert observer.finish()
    failures = [r for r in events(rows) if r["event"] == "FAIL"]
    assert failures[0]["failure"] == "global-work-exhausted-before-start"
    assert failures[0]["selected_timeout_cap_owner"] == failures[0]["timeout_owner"] == "global-work"
    assert failures[1]["failure"] == "verification-error"
    assert failures[1]["selected_timeout_cap_owner"] == failures[1]["timeout_owner"] == "unknown"
    assert not any("private-exe" in row for row in rows)


@pytest.mark.parametrize("now,limit,budget,deadline,owner", [
    (390., 360., 10., 400., "global-work"),
    (40., 5., 5., 400., "subprocess-local"),
    (395., 5., 5., 400., "unknown"),
    (390., 360., 9., 399., "unknown"),
])
def test_stock_subprocess_timeout_reports_the_selected_cap_not_a_cause(
        tmp_path, monkeypatch, now, limit, budget, deadline, owner):
    rows = []
    observer = progress.Observer(rows.append, clock=lambda: now)
    observer.begin_work(40., 400.)
    monkeypatch.setattr(host, "_command_deadline", deadline)
    clock_reads, child_calls = [], []

    def read_budget():
        clock_reads.append(now)
        return now

    error = subprocess.TimeoutExpired(["private-exe"], budget)

    def stock_child(args, **kw):
        child_calls.append((args, kw["timeout"], kw["stderr"], kw["check"]))
        raise error

    monkeypatch.setattr(host, "time", SimpleNamespace(monotonic=read_budget))
    monkeypatch.setattr(host.subprocess, "run", stock_child)
    for diagnostic in (None, observer):
        log = tmp_path / ("stock.log" if diagnostic is None else "observed.log")
        with pytest.raises(subprocess.TimeoutExpired) as failed:
            with progress.span(diagnostic, "package-compile", role="direct", deadline=400.):
                host.command(["private-exe"], cwd=tmp_path, log=log, timeout=limit,
                             **({} if diagnostic is None else {"observer": diagnostic}))
        assert failed.value is error
    assert clock_reads == [now, now]
    assert child_calls == [(["private-exe"], budget, subprocess.STDOUT, False)] * 2
    assert (tmp_path / "stock.log").read_bytes() == (tmp_path / "observed.log").read_bytes()
    assert observer.finish()
    failure = events(rows)[1]
    assert failure["failure"] == "subprocess-timeout" and failure["selected_timeout_cap_owner"] == owner
    assert failure["timeout_owner"] == failure["deadline_owner"] == "unknown"
    assert failure["effective_remaining_ms"] is None
    assert not any("private-exe" in row for row in rows)


def test_child_value_error_is_not_mislabeled_as_budget_exhaustion(tmp_path, monkeypatch):
    rows = []
    observer = progress.Observer(rows.append, clock=lambda: 390.)
    observer.begin_work(40., 400.)
    monkeypatch.setattr(host, "_command_deadline", 400.)
    monkeypatch.setattr(host, "time", SimpleNamespace(monotonic=lambda: 390.))
    child_error = ValueError("private child error")

    def unexpected_child_result(*args, **kwargs):
        raise child_error

    monkeypatch.setattr(host.subprocess, "run", unexpected_child_result)
    with pytest.raises(ValueError) as failed:
        with observer.span("package-compile", role="direct", deadline=400.):
            host.command(["private-exe"], cwd=tmp_path, log=tmp_path / "stock.log", observer=observer)
    assert failed.value is child_error
    assert observer.finish()
    failure = events(rows)[1]
    assert failure["failure"] == "verification-error"
    assert failure["selected_timeout_cap_owner"] == failure["timeout_owner"] == "unknown"
    assert not any("private" in row for row in rows)


def test_start_reaches_sink_before_blocking_operation_finishes():
    started = threading.Event()
    lines = []

    def sink(wire):
        lines.append(wire)
        if json.loads(wire)["event"] == "START":
            started.set()

    observer = progress.Observer(sink)
    with observer.span("package-compile", role="neutral"):
        assert started.wait(1)
        assert [row["event"] for row in events(lines)] == ["START"]
    assert observer.finish()
    assert [row["event"] for row in events(lines)] == ["START", "END", "TRACE"]


@pytest.mark.parametrize("near_global", [True, False])
def test_dxc_output_child_attribution(tmp_path, monkeypatch, near_global):
    """The actual output-role replay reaches the observed stock command."""
    from dataclasses import dataclass
    import film_screen_layers_hlsl as layers
    import raster_shader_verify as verify
    import start004_projection_native as witness

    @dataclass(frozen=True)
    class Shader:
        target: str = "cs_6_0"
        entry_point: str = "RasterOutputCS"
        thread_group: tuple = (8, 8, 1)
        family: str = "fixture"
        hlsl: str = "selected"

    shader = Shader()
    record = SimpleNamespace(shader_id=56, entry_point=shader.entry_point,
                             target=shader.target, blob=b"fixture")
    scene = SimpleNamespace(layers=(object(),), viewport=(0, 0, 1, 1))
    monkeypatch.setattr(layers, "shader_source",
                        lambda *a, raster_step_tables=False: "selected" if raster_step_tables else "legacy")
    monkeypatch.setattr(verify, "layout", lambda *a: (None, "digest"))
    monkeypatch.setattr(verify, "program", lambda *a, **k: b"ir")
    monkeypatch.setattr(witness, "output_ir", lambda *a: {})
    deadline = 400.
    now = [0.]
    monkeypatch.setattr(host, "_command_deadline", deadline)
    monkeypatch.setattr(host, "time", SimpleNamespace(monotonic=lambda: now[0]))
    calls = []
    error = subprocess.TimeoutExpired(["private-dxc"], .25 if near_global else 360.)

    def child(argv, **kwargs):
        normalized = [Path(arg).name if arg.endswith(".dxil") else arg for arg in argv]
        calls.append((normalized, kwargs["timeout"], kwargs["check"], kwargs["stderr"]))
        if argv[1] == "-dumpbin":
            kwargs["stdout"].write("fixture dump\n")
            if near_global:
                now[0] = 399.75
        elif argv[-1] == "tree.hlsl":
            raise error
        else:
            (Path(kwargs["cwd"]) / argv[-2]).write_bytes(record.blob)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(host.subprocess, "run", child)
    rows = []
    observer = progress.Observer(rows.append, clock=lambda: now[0])
    observer.begin_work(0., deadline)
    for diagnostic in (None, observer):
        now[0] = 0.
        folder = tmp_path / ("stock" if diagnostic is None else "observed")
        with pytest.raises(subprocess.TimeoutExpired) as failed:
            with progress.span(diagnostic, "dxc-output-role", role="legacy-color-linked", unit=56):
                witness.windows_output_role(shader, record, 56, scene, folder, "private-dxc",
                                            **({} if diagnostic is None else
                                               {"observer": diagnostic, "role": "legacy-color-linked"}))
        assert failed.value is error
    assert calls[:3] == calls[3:] and len(calls) == 6
    assert calls[2][1] == (.25 if near_global else 360.)
    assert observer.finish()
    data = events(rows)
    starts = [r for r in data if r["event"] == "START"]
    assert [r["phase"] for r in starts] == [
        "dxc-output-role", "dxc-compact-compile", "dxc-compact-dump", "dxc-tree-compile"]
    failure = next(r for r in data if r["event"] == "FAIL")
    assert failure["phase"] == "dxc-tree-compile"
    assert failure["role"] == "legacy-color-linked" and failure["unit"] == 56
    assert failure["selected_timeout_cap_owner"] == ("global-work" if near_global else "subprocess-local")
    assert failure["timeout_owner"] == "unknown"
    assert failure["first_fault"] == starts[-1]["id"]
    assert not any("private-dxc" in row or "tree.hlsl" in row for row in rows)


def test_dxc_replay_callbacks_off_and_on():
    import start004_projection_native as witness

    assert witness.dxc_kwargs(None, "dxc-tree-compile", role="direct", unit=1) == {}
    assert witness.dxc_replay_kwargs(None, "dxc-material-compile", "dxc-material-dump",
                                     role="direct", unit=1) == {}
    rows = []
    observer = progress.Observer(rows.append)
    callbacks = witness.dxc_replay_kwargs(observer, "dxc-spatial-compile", "dxc-spatial-dump",
                                          role="actual-color", unit=1)
    assert set(callbacks) == {"run", "dump_run"}
    assert observer.finish()


def test_offline_deadline_model_regressions():
    import native_deadline_spike
    native_deadline_spike.self_test()


@pytest.mark.parametrize("now,prelaunch", [(339.75, False), (340., True)])
def test_channels15_observes_global_cap_without_changing_stock_command(tmp_path, monkeypatch, now, prelaunch):
    import channels15_native as witness

    deadline = 340.
    rows, calls = [], []
    observer = progress.Observer(rows.append, clock=lambda: now)
    observer.begin_work(0., deadline)
    monkeypatch.setattr(witness, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(host, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(host, "_command_deadline", deadline)
    error = subprocess.TimeoutExpired(["private-dxc"], .25)

    def child(argv, **kwargs):
        calls.append((argv, kwargs["timeout"], kwargs["check"], kwargs["stderr"]))
        raise error

    monkeypatch.setattr(host.subprocess, "run", child)
    for diagnostic in (None, observer):
        log = tmp_path / ("stock.log" if diagnostic is None else "observed.log")
        with pytest.raises(ValueError if prelaunch else subprocess.TimeoutExpired) as failed:
            witness.observed_command(["private-dxc"], cwd=tmp_path, log=log, deadline=deadline,
                                     observer=diagnostic, role="neutral-two-point-edited")
        if not prelaunch:
            assert failed.value is error
    assert calls == ([] if prelaunch else [(["private-dxc"], .25, False, subprocess.STDOUT)] * 2)
    if not prelaunch:
        assert (tmp_path / "stock.log").read_bytes() == (tmp_path / "observed.log").read_bytes()
    assert observer.finish()
    data = events(rows)
    assert [r["event"] for r in data] == ["START", "FAIL", "TRACE"]
    failure = data[1]
    assert failure["role"] == "neutral-two-point-edited" and failure["configured_work_ms"] == 340000
    assert failure["selected_timeout_cap_owner"] == "global-work"
    assert failure["timeout_owner"] == ("global-work" if prelaunch else "unknown")
    assert not any("private-dxc" in row for row in rows)


@pytest.mark.parametrize("reject,cleanup_fail", [(False, False), (True, False), (False, True), (True, True)])
def test_channels15_capture_trace_keeps_stock_session_and_first_fault(tmp_path, monkeypatch, reject, cleanup_fail):
    import io
    import channels15_native as witness

    reader = tmp_path / "reader.exe"
    package = tmp_path / "package.nwp"
    reader.write_bytes(b"reader")
    package.write_bytes(b"package")
    adapter = dict.fromkeys(host.ADAPTER_KEYS, 1)
    commands = []
    error = ValueError("private semantic rejection")
    cleanup_error = OSError("private cleanup rejection")

    class Input:
        def __init__(self, folder):
            self.folder = folder
        def write(self, text):
            commands.append(text.strip())
            if text.startswith("render "):
                (self.folder / "tick_0.rgba32f").write_bytes(b"fixture")
        def flush(self):
            pass
        def close(self):
            if cleanup_fail:
                raise cleanup_error

    class Process:
        def __init__(self, argv):
            folder = Path(argv[argv.index("--capture-dir") + 1])
            self.stdin = Input(folder)
            self.stdout = io.StringIO("\n".join(json.dumps(row) for row in (
                {"event": "ready"}, {"event": "rendered"},
                {"event": "shutdown", "ok": True, "fence_retired": True, "session_renders": 1})) + "\n")
            self.returncode = None
            stats = dict(adapter, package_sha256=host.digest(package), fence_retired=True,
                         session_renders=1, frames_rendered=1, width=64, height=64,
                         post_initialization_allocation_violation=False)
            (folder / "stats.json").write_text(json.dumps(stats))
        def wait(self, timeout):
            self.returncode = 0
            return 0
        def poll(self):
            return self.returncode
        def kill(self):
            self.returncode = 1

    monkeypatch.setattr(host.subprocess, "Popen", lambda argv, **kwargs: Process(argv))
    monkeypatch.setattr(host, "check_ready", lambda row, digest: adapter)
    monkeypatch.setattr(host, "check_rendered", lambda row, tick: None)
    monkeypatch.setattr(host, "scan_capture", lambda *args, **kwargs: {"sha256": "fixture"})

    def semantic(tick, path):
        if reject:
            raise error

    rows = []
    observer = progress.Observer(rows.append)
    started = time.monotonic()
    deadline = started + 30
    observer.begin_work(started, deadline)
    results = []
    for diagnostic in (None, observer):
        receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
        folder = tmp_path / ("stock" if diagnostic is None else "observed")
        def run():
            return witness.observed_capture(reader, package, (0,), folder, receipt, deadline,
                                            role="source", observer=diagnostic, extent=(64, 64), on_frame=semantic)
        if reject:
            with pytest.raises(ValueError) as failed:
                run()
            assert failed.value is error
        elif cleanup_fail:
            with pytest.raises(OSError) as failed:
                run()
            assert failed.value is cleanup_error
        else:
            assert run()["return_code"] == 0
        results.append((receipt["frames_submitted"], receipt["frames_captured"],
                        receipt["sessions"][0]["captures"], receipt["sessions"][0]["return_code"]))
    assert results[0] == results[1]
    assert commands == ["render 0", "quit"] * 2
    assert observer.finish()
    data = events(rows)
    pairs = [(r["event"], r.get("phase")) for r in data]
    assert pairs.index(("END", "frame-ack")) < pairs.index(("START", "frame-accept"))
    assert (("FAIL" if cleanup_fail and not reject else "END"), "reader-cleanup") in pairs
    if cleanup_fail:
        cleanup = next(r for r in data if r.get("phase") == "cleanup-failure")
        assert cleanup["event"] == "FAIL" and cleanup["secondary"] is reject
        if not reject:
            assert cleanup["id"] == cleanup["first_fault"]
        else:
            assert cleanup["id"] != cleanup["first_fault"]
    if reject:
        first = next(r for r in data if r["event"] == "FAIL")
        assert first["phase"] == "frame-accept" and first["first_fault"] == first["id"]
        assert ("END", "frame-accept") not in pairs and ("START", "reader-retire") not in pairs
    else:
        assert ("END", "frame-accept") in pairs and ("END", "reader-retire") in pairs
    assert not any("private semantic rejection" in row or "private cleanup rejection" in row for row in rows)

@pytest.mark.parametrize("role", ["start004", "channels15"])
@pytest.mark.parametrize("admitted,delay,local,owner,prelaunch", [
    (0., 0., 5., "subprocess-local", False),
    (0., 350., 360., "phase-work", False),
    (0., 360., 360., "phase-work", True),
    (720., 350., 360., "global-work", False),
    (900., 180., 360., "global-work", True),
])
def test_parallel_command_limit_provenance(tmp_path, monkeypatch, role, admitted, delay, local, owner, prelaunch):
    from nw55_phase_budget import PhaseBudget, CumulativePhaseBudget, PHASES, window, BudgetExpired
    import channels15_native as channels
    now = [admitted]
    rows, calls = [], []
    budget = (PhaseBudget if role == "start004" else CumulativePhaseBudget)(0., 360., clock=lambda: now[0])
    observer = progress.Observer(rows.append, clock=lambda: now[0])
    observer.begin_work(0., budget.deadline)
    monkeypatch.setattr(host, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(channels, "time", SimpleNamespace(monotonic=lambda: now[0]))
    error = subprocess.TimeoutExpired(["private-dxc"], 1.)
    def child(argv, **kwargs):
        calls.append(kwargs["timeout"])
        raise error
    monkeypatch.setattr(host.subprocess, "run", child)
    # channels15's actual command limit is COMMAND_SECONDS; exercise a small
    # local cap by temporarily reducing that caller's test default via host
    # directly, and use the real two-check path for the phase/global cases.
    with pytest.raises(BudgetExpired if prelaunch else subprocess.TimeoutExpired):
        with window(budget, PHASES[0], budget.deadline, observer, host, progress) as deadline:
            now[0] += delay
            if role == "channels15" and local == 360.:
                channels.observed_command(["private-dxc"], cwd=tmp_path, log=tmp_path/"compile.log",
                                          deadline=deadline, observer=observer, role="neutral-two-point-edited")
            else:
                with observer.span("package-compile", role="direct"):
                    host.command(["private-dxc"], cwd=tmp_path, log=tmp_path/"compile.log",
                                 timeout=local, observer=observer)
    assert observer.finish()
    failures = [r for r in events(rows) if r["event"] == "FAIL" and r["phase"] == "package-compile"]
    assert len(failures) == 1
    record = failures[0]
    expected = max(0., min(local, min(admitted+360.,1080.)-now[0]))
    assert calls == ([] if prelaunch else [expected])
    assert record["selected_timeout_cap_owner"] == owner
    assert record["timeout_owner"] == (owner if prelaunch else "unknown")
    assert record["selected_timeout_ms"] == round(expected*1000)
    assert record["selected_phase"] == PHASES[0]
    assert record["phase_remaining_at_selection_ms"] == round(max(0., admitted+360.-now[0])*1000)
    assert not any("private-dxc" in row for row in rows)

@pytest.mark.parametrize("admitted,first_delay,second_delay,expected_owner,expected_seconds", [
    (0., 0., 0., "subprocess-local", 360.),
    (0., 180., 0., "phase-work", 360.),
    (0., 517.844, .001, "phase-work", 22.155),
    (720., 0., 0., "global-work", 360.),
    (900., 0., .001, "global-work", 179.999),
])
def test_channels15_actual_allocations_and_inner_admission(tmp_path, monkeypatch, admitted, first_delay,
                                                          second_delay, expected_owner, expected_seconds):
    from nw55_phase_budget import CumulativePhaseBudget, CHANNELS15_PHASE_SECONDS, PHASES, window
    import channels15_native as channels
    now = [admitted]
    rows, calls = [], []
    budget = CumulativePhaseBudget(0., 360., clock=lambda: now[0], allocations=CHANNELS15_PHASE_SECONDS)
    observer = progress.Observer(rows.append, clock=lambda: now[0])
    observer.begin_work(0., budget.deadline)
    monkeypatch.setattr(channels, "time", SimpleNamespace(monotonic=lambda: now[0]))
    def inner_clock():
        now[0] += second_delay
        return now[0]
    monkeypatch.setattr(host, "time", SimpleNamespace(monotonic=inner_clock))
    error = subprocess.TimeoutExpired(["private-dxc"], expected_seconds)
    def child(argv, **kwargs):
        calls.append(kwargs["timeout"])
        raise error
    monkeypatch.setattr(host.subprocess, "run", child)
    with pytest.raises(subprocess.TimeoutExpired):
        with window(budget, PHASES[0], budget.deadline, observer, host, progress) as deadline:
            now[0] += first_delay
            channels.observed_command(["private-dxc"], cwd=tmp_path, log=tmp_path/"compile.log",
                                      deadline=deadline, observer=observer, role="neutral-two-point-edited")
    assert observer.finish()
    failure = next(row for row in events(rows) if row["event"] == "FAIL" and row["phase"] == "package-compile")
    assert calls == pytest.approx([expected_seconds])
    assert failure["selected_timeout_cap_owner"] == expected_owner
    assert failure["timeout_owner"] == "unknown"
    assert failure["selected_timeout_ms"] == round(expected_seconds*1000)
