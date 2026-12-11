"""NW-55 parent-only telemetry; no Windows/adapter/native compute claim."""

import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/ci"), str(ROOT / "tools")]
import bunt_film_native as capture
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
    assert frame["effective_remaining_ms"] == 10000 and frame["deadline_owner"] == "global-work"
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


@pytest.mark.parametrize("cleanup_fail", [False, True])
def test_actual_session_wrapper_orders_ack_before_rejected_capture_and_original_cleanup(
        tmp_path, monkeypatch, cleanup_fail):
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
for command in sys.stdin:
    if command.startswith("render "):
        print(json.dumps({"event":"rendered","ok":True,"tick":int(command.split()[1]),
                          "capture":True,"stats":True,"exit_code":0}), flush=True)
    elif command.strip() == "quit":
        break
''')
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
    rows = []
    observer = progress.Observer(rows.append)
    started = time.monotonic()
    observer.begin_work(started, started + 360)
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
    error = ValueError("stock color failure")

    def reject(*_):
        raise error

    folder = tmp_path / "session"
    try:
        with pytest.raises(OSError if cleanup_fail else ValueError) as failed:
            capture._capture_session(reader, package, (87270, 174541), folder, receipt, reject,
                                     frame_limit=23, offline_frame_wait_ms=5000,
                                     observation_role="direct", observation_roles={"direct": (87270, 174541)},
                                     deadline=started + 360, extent=(64,48), observer=observer)
        if cleanup_fail:
            assert failed.value.__context__ is error  # legacy masking is intentionally not changed
        else:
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
    assert observed.index(("END", "frame-ack")) < observed.index(("FAIL", "frame-accept"))
    assert observed.index(("FAIL", "capture-failure")) < observed.index(("START", "reader-cleanup"))
    assert not ("END", "frame-accept") in observed
    assert not ("START", "reader-retire") in observed
    first = next(row for row in data if row.get("phase") == "frame-accept" and row["event"] == "FAIL")
    cleanup = next(row for row in data if row.get("phase") == "reader-cleanup" and row["event"] != "START")
    assert first["first_fault"] == first["id"]
    if cleanup_fail:
        assert cleanup["event"] == "FAIL" and cleanup["secondary"] and cleanup["first_fault"] == first["id"]
    else:
        assert cleanup["event"] == "END"
    assert receipt["frames_submitted"] == 1 and receipt["frames_captured"] == 0
    assert receipt["first_pending"][0].name == "tick_87270.rgba32f"
    assert not any("stock color failure" in line or "stock cleanup failure" in line for line in rows)



@pytest.mark.parametrize("effective,owner", [(400., "global-work"), (396., "unknown")])
def test_stock_expiry_observation_reports_known_or_unknown_owner(effective, owner):
    actual = [40.]
    rows = []
    observer = progress.Observer(rows.append, clock=lambda: actual[0])
    observer.begin_work(40., 400., native_fence_ms=5000)
    with pytest.raises(capture.wait_observation.OuterDeadlineExpired):
        with observer.span("frame-ack", role="direct", frame=1, tick=87270,
                           deadline=effective, effective=True):
            actual[0] = effective
            raise capture.wait_observation.OuterDeadlineExpired()
    assert observer.finish()
    failure = events(rows)[1]
    assert failure["failure"] == "legacy-outer-expiry"
    assert failure["timeout_owner"] == owner
    assert failure["effective_remaining_ms"] == 0
    assert failure["configured_native_fence_ms"] == 5000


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
