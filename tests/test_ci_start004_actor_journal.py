"""CPU protocol controls for the opt-in v2 actor journal, using real child pipes."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ci"))
import native_wait_observation as obs


A, C = (hashlib.sha256(label).hexdigest() for label in (b"synthetic package A", b"synthetic package C"))
END_NS = 360_000_000_000
WORK_NS = END_NS - 30_000_000_000
TICK = 174541
IDENTITY = {"a_sha256": A, "c_sha256": C, "end_ns": END_NS}
ADAPTER = {"adapter_vendor_id": 0x1414, "adapter_device_id": 0x8c, "adapter_subsystem_id": 0,
           "adapter_luid_low": 1, "adapter_luid_high": 0, "adapter_is_software": True,
           "driver_version": "10.0.1.1", "windows_build_number": 26100}
READY = {"event": "ready", "adapter_identity_queried": True, "package_sha256": A, **ADAPTER}
RENDER = {"event": "rendered", "ok": True, "tick": TICK, "capture": True, "stats": True, "exit_code": 0}
RELOAD = {"event": "reload", "ok": True, "requires_device_recreation": False, "exit_code": 0,
          "reused_resources": 14, "recreated_resources": 1, "reused_root_signatures": 12,
          "recreated_root_signatures": 0, "reused_pipelines": 18, "recreated_pipelines": 4,
          "executed_init_dispatches": 18, "skipped_init_dispatches": 0}
TAILS = {"partial": b'{"event":', "malformed": b"not-json\n", "long-line": b"x" * 1025 + b"\n",
         "over-cap": b"x" * (16 * 1024 + 1) + b"\n"}


def _encoded(row):
    return (json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n").encode("ascii")


def _wire(row):
    return _encoded(row)[:-1] + b"\r\n"


def _wait(target, timeout=5000):
    return (f"NW_NATIVE_FENCE_BEGIN=stage:frame_wait target:{target} timeout_ms:{timeout} qpc:100 "
            "qpc_known:1 qpc_frequency:1000 frequency_known:1\n"
            f"NW_NATIVE_FENCE=stage:frame_wait target:{target} exit:0 timeout_ms:{timeout} pre:0 "
            f"pre_known:1 post:{target} post_known:1 event_called:1 event_hr:0 wait_called:1 wait:0 "
            "wait_error:0 qpc_before:101 qpc_after:102 qpc_frequency:1000 reason:0\n").encode("ascii").splitlines(True)


_PREVIEW = r"""
import json, os, sys
from pathlib import Path

fixture = json.loads(sys.argv[1])
wire = lambda row: (json.dumps(row, sort_keys=True, separators=(',', ':')) + '\r\n').encode('ascii')
out = lambda raw: os.write(sys.stdout.fileno(), raw)
error = lambda raw: os.write(sys.stderr.fileno(), raw)
mode = fixture['mode']
folder = Path(sys.argv[2])
package = fixture['ready']['package_sha256']
renders = 0
if mode != 'startup':
    out(wire(fixture['ready']))
for command in sys.stdin:
    command = command.strip()
    if command == 'quit':
        if mode == 'startup':
            out(wire(fixture['ready']))
        else:
            if mode == 'late-return':
                error(bytes.fromhex(fixture['later_wait'][1]))
            if fixture['tail']:
                out(bytes.fromhex(fixture['tail']))
            out(wire(dict(event='shutdown', ok=True, fence_retired=True, session_renders=renders)))
        break
    if command.startswith('load '):
        if (mode == 'load' and renders == 1) or (mode == 'restore' and renders == 2):
            for record in fixture['later_wait']:
                error(bytes.fromhex(record))
        else:
            package = fixture.get('packages', {}).get(command[5:], command.split()[1])
            out(wire(dict(fixture['reload'], package_sha256=package)))
    if command.startswith('render '):
        if renders == 1 and mode not in ('success', 'snapshot', 'shutdown', 'restore'):
            error(bytes.fromhex(fixture['later_wait'][0]))
            if mode != 'late-return':
                error(bytes.fromhex(fixture['later_wait'][1]))
        else:
            for record in fixture['earlier_wait']:
                error(bytes.fromhex(record))
            renders += 1
            data = dict(fixture['adapter'], adapter_identity_queried=True, fence_retired=True,
                        package_sha256=package, session_renders=renders, width=96, height=96,
                        offline_frame_wait_ms=5000, post_initialization_allocation_violation=False)
            (folder/'stats.json').write_bytes(json.dumps(data).encode('ascii'))
            (folder/'tick_174541.rgba32f').write_bytes(bytes.fromhex(package[:2]) * (96 * 96 * 16))
            out(wire(fixture['render']))
"""


@pytest.mark.parametrize("mode", ["success", "load", "late-return", "render"])
def test_actor_collector_reopens_real_pipe_snapshots(tmp_path, monkeypatch, mode):
    import bunt_film_native as capture

    a, c, reader = (tmp_path / name for name in ("package A.nwp", "package C.nwp", "reader.exe"))
    a.write_bytes(b"synthetic package A")
    c.write_bytes(b"synthetic package C")
    reader.write_bytes(b"synthetic preview host")
    folder = tmp_path / "session"
    fixture = dict(mode=mode, tail="", ready=READY, reload=RELOAD, render=RENDER, adapter=ADAPTER,
                   packages={str(a): A, str(c): C},
                   earlier_wait=[line.hex() for line in _wait(3)], later_wait=[line.hex() for line in _wait(7)])
    spawn = subprocess.Popen

    def fake_reader(argv, **kwargs):
        assert argv[0] == str(reader)
        assert argv[argv.index("--capture-dir") + 1] == str(folder)
        assert argv[argv.index("--offline-frame-wait-ms") + 1] == "5000"
        return spawn([sys.executable, "-B", "-u", "-c", _PREVIEW, json.dumps(fixture), str(folder)], **kwargs)

    monkeypatch.setattr(capture.subprocess, "Popen", fake_reader)
    receipt = dict(sessions=[], frames_submitted=0, frames_captured=0)

    def measure(tick, path, elapsed_ms, stats):
        assert tick == TICK and elapsed_ms >= 0
        current = stats["package_sha256"]
        assert path.read_bytes() == bytes.fromhex(current[:2]) * (96 * 96 * 16)
        return dict(path=path.name, bytes=96 * 96 * 16)

    def run():
        return capture._capture_session(reader, a, (TICK,)*3, folder, receipt, measure,
            extent=(96,96), observation_role=obs.TWO_LOAD_ROLE, observation_roles={obs.TWO_LOAD_ROLE: (TICK,)*3},
            offline_frame_wait_ms=5000, deadline=time.monotonic()+34, cleanup_seconds=30,
            graceful_quit_seconds=10, reload_packages=(c,a), frame_seconds=0.5)

    if mode == "success":
        result = run()
        assert "failure_session" not in receipt
        assert receipt["frames_submitted"] == receipt["frames_captured"] == 3
        assert result["journal"]["reloads"] == 2
        assert [row["current"] for row in result["captures"]] == ["a", "c", "a"]
        assert all((folder / row["path"]).is_file() for row in result["captures"])
        assert not (folder / f"tick_{TICK}.rgba32f").exists()
    else:
        with pytest.raises(obs.OuterDeadlineExpired):
            run()
        failure = receipt["failure_session"]["outer_deadline"]
        assert receipt["frames_captured"] == 1
        assert failure["active_operation"]["op"] == ("load" if mode == "load" else "render")
        assert failure["wait_result"] == ("observed" if mode == "render" else "unavailable")
        assert failure["cleanup_cannot_change_first_failure"]
    assert (folder / "stdout.log").read_bytes().startswith(_wire(READY))


def test_actor_evidence_seal_hashes_exact_members_under_the_deadline(tmp_path):
    import start004_actor_native as actor

    raw = tmp_path / "capture.rgba32f"
    raw.write_bytes(b"presented bytes")
    started = time.monotonic()
    actor.seal(tmp_path, started+1, started)
    manifest = json.loads((tmp_path / actor.INVENTORY).read_bytes())
    assert manifest["files"] == {"capture.rgba32f": {
        "bytes": len(raw.read_bytes()), "sha256": hashlib.sha256(raw.read_bytes()).hexdigest()}}
    assert actor.evidence_inventory(tmp_path, started+1) == manifest["files"]
    with pytest.raises(ValueError, match="absolute deadline"):
        actor.evidence_inventory(tmp_path, started)


def test_actor_compiler_identity_rechecks_both_active_dlls(tmp_path, monkeypatch):
    from copy import deepcopy
    import start004_actor_native as actor

    expected = {"dxc_banner": "pinned identity", "files": {
        name: {"path": name, "sha256": "a"*64} for name in actor.COMPILER_FILES}}
    (tmp_path / "toolchain.json").write_text(json.dumps(expected), encoding="utf-8")
    tool = tmp_path / "dxc.exe"
    receipt = tmp_path / "receipt.json"
    observed = deepcopy(expected)
    monkeypatch.setattr(actor.historical.host, "toolchain", lambda *args: observed)
    assert actor.checked_compiler(receipt, tool, "sealed-source") == {
        "banner": expected["dxc_banner"], "files": expected["files"]}
    for name in ("dxcompiler.dll", "dxil.dll"):
        observed["files"][name]["sha256"] = "b"*64
        with pytest.raises(ValueError, match="compiler executable, DLL or banner differs"):
            actor.checked_compiler(receipt, tool, "sealed-source")
        observed["files"][name]["sha256"] = "a"*64


@dataclass
class _Transcript:
    folder: Path
    journal: bytes
    stdout: bytes
    stderr: bytes
    snapshots: dict

    def replay(self, *, journal=None, stdout=None, stderr=None, stdout_size=None, stderr_size=None):
        return obs.replay_two_load_outer_expiry(
            (self.folder / "commands.jsonl").read_bytes() if journal is None else journal,
            (self.folder / "stdout.log").read_bytes() if stdout is None else stdout,
            (self.folder / "stderr.log").read_bytes() if stderr is None else stderr,
            self.snapshots, **IDENTITY, stdout_size=len(self.stdout) if stdout_size is None else stdout_size,
            stderr_size=len(self.stderr) if stderr_size is None else stderr_size)

    def success(self, *, journal=None, stdout=None):
        return obs.validate_two_load_success((self.folder / "commands.jsonl").read_bytes() if journal is None else journal,
                                             (self.folder / "stdout.log").read_bytes() if stdout is None else stdout,
                                             self.snapshots, **IDENTITY, stderr_size=len(self.stderr))


def _collect(folder, mode, tail=b""):
    journal = obs.TwoLoadJournal(folder / "commands.jsonl", A, C, END_NS)
    fixture = dict(mode=mode, tail=tail.hex(), ready=READY, reload=RELOAD, render=RENDER, adapter=ADAPTER,
                   earlier_wait=[line.hex() for line in _wait(3)], later_wait=[line.hex() for line in _wait(7)])
    proc = subprocess.Popen([sys.executable, "-B", "-u", "-c", _PREVIEW, json.dumps(fixture), str(folder)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    stdout, stderr = bytearray(), bytearray()
    out_events, err_events = queue.Queue(), queue.Queue()

    def pump(pipe, target, notification):
        for line in pipe:
            target.extend(line)
            notification.put(line)

    threads = [threading.Thread(target=pump, args=args, daemon=True) for args in
               ((proc.stdout, stdout, out_events), (proc.stderr, stderr, err_events))]
    for thread in threads:
        thread.start()
    snapshots = {}
    stdout_stop = 0

    def send(command):
        proc.stdin.write((command + "\n").encode("ascii"))
        proc.stdin.flush()

    def consumed(check):
        nonlocal stdout_stop
        line = out_events.get(timeout=5)
        result = check(line)
        stdout_stop += len(line)
        return result

    def expire():
        journal.deadline(WORK_NS, len(stderr), stdout_stop)
        journal.quit("cleanup")

    try:
        if mode == "startup":
            expire()
        else:
            assert consumed(lambda line: obs.two_load_ready(line, A)) == ADAPTER
            for ordinal, (alias, package) in enumerate((("a", A), ("c", C), ("a", A)), 1):
                if ordinal > 1:
                    journal.submit_load(alias, len(stderr), WORK_NS)
                    send("load " + package)
                    if (mode == "load" and ordinal == 2) or (mode == "restore" and ordinal == 3):
                        assert [err_events.get(timeout=5), err_events.get(timeout=5)] == _wait(7)
                        expire()
                        break
                    assert consumed(journal.acknowledge)["package_sha256"] == package
                journal.submit_render(TICK, len(stderr), WORK_NS)
                send(f"render {TICK}")
                if ordinal == 2 and mode not in ("success", "snapshot", "shutdown", "restore"):
                    assert err_events.get(timeout=5) == _wait(7)[0]
                    if mode != "late-return":
                        assert err_events.get(timeout=5) == _wait(7)[1]
                    expire()
                    break
                assert [err_events.get(timeout=5), err_events.get(timeout=5)] == _wait(3)
                consumed(journal.acknowledge)
                if mode == "snapshot" and ordinal == 2:
                    expire()
                    break
                snapshots[ordinal] = folder / f"{ordinal}-{alias}.json", folder / f"{ordinal}-{alias}.rgba32f"
                shutil.copyfile(folder / "stats.json", snapshots[ordinal][0])
                shutil.copyfile(folder / f"tick_{TICK}.rgba32f", snapshots[ordinal][1])
                journal.frame(*snapshots[ordinal])
            else:
                journal.quit("normal")
                if mode == "shutdown":
                    expire()
        send("quit")
        if mode == "success":
            consumed(obs.two_load_shutdown)
        assert proc.wait(timeout=5) == 0
        for thread in threads:
            thread.join(timeout=5)
            assert not thread.is_alive()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            pipe.close()
    (folder / "stdout.log").write_bytes(stdout[:obs.EVENT_BYTES])
    (folder / "stderr.log").write_bytes(stderr[:obs.STDERR_BYTES])
    return _Transcript(folder, journal.path.read_bytes(), bytes(stdout), bytes(stderr), snapshots)


@pytest.fixture(scope="module")
def transcript(tmp_path_factory):
    cases = {}

    def obtain(mode, tail=b""):
        key = (mode, tail)
        if key not in cases:
            cases[key] = _collect(tmp_path_factory.mktemp(f"actor-journal-{mode}"), mode, tail)
        return cases[key]

    return obtain


def test_two_load_success_reopens_sealed_snapshots(transcript):
    case = transcript("success")
    result = case.success()
    assert result["outcome"] == "success" and result["reloads"] == 2
    assert result["current_package_sha256"] == A
    assert [row["event"] for row in result["events"]] == ["ready", "rendered", "reload", "rendered",
                                                          "reload", "rendered", "shutdown"]
    assert [frame["package_sha256"] for frame in result["frames"]] == [A, C, A]
    a, c, restored = (frame["capture_sha256"] for frame in result["frames"])
    assert a == restored != c
    rows = case.journal.splitlines(keepends=True)
    assert len(rows) == 15 and len(case.journal) <= 4096 and max(map(len, rows)) <= 256
    # The host overwrites its working names; only the sealed ordinal files are authoritative.
    assert json.loads((case.snapshots[2][0].parent / "stats.json").read_bytes())["package_sha256"] == A
    assert json.loads(case.snapshots[2][0].read_bytes())["package_sha256"] == C


@pytest.mark.parametrize("mode,op,current,frame_count,wait", [
    ("load", "load", A, 1, "unavailable"), ("render", "render", C, 1, "observed"),
    ("restore", "load", C, 2, "unavailable"),
    ("late-return", "render", C, 1, "unavailable"), ("snapshot", "render", C, 1, "unavailable"),
    ("shutdown", "shutdown", A, 3, "unavailable"), ("startup", "startup", A, 0, "unavailable"),
])
def test_two_load_first_expiry_retains_phase(transcript, mode, op, current, frame_count, wait):
    result = transcript(mode).replay()
    assert result["first_failure"] == "outer_deadline_expired" and result["outcome"] == "failed"
    assert result["active_operation"]["op"] == op
    assert result["active_operation"]["current_package_sha256"] == current
    assert len(result["frames"]) == frame_count and result["wait_result"] == wait
    assert result["stdout_prefix_authenticated"] and not result["diagnostics_incomplete"]
    if mode == "load":
        assert result["active_operation"]["target_package_sha256"] == C
    if mode == "restore":
        assert result["active_operation"]["target_package_sha256"] == A
        assert result["active_operation"]["ordinal"] == 2 and result["reloads"] == 1
    if mode == "render":
        assert result["active_operation"]["ordinal"] == 2 and "target:7 " in result["returned"]
    if mode == "snapshot":
        assert result["active_operation"]["acknowledged"] is True
    if mode == "startup":
        assert transcript(mode).stdout == _wire(READY)
        assert result["stdout_consumed_bytes"] == result["reloads"] == 0


@pytest.mark.parametrize("kind", TAILS)
def test_two_load_postexpiry_stdout_is_opaque(transcript, kind):
    baseline = transcript("render").replay()
    case = transcript("render", TAILS[kind])
    assert TAILS[kind] in case.stdout[baseline["stdout_consumed_bytes"]:]
    expected = baseline
    if kind == "over-cap":
        expected = dict(baseline, diagnostics_incomplete=True, wait_result="unavailable", begin=None, returned=None)
        assert (case.snapshots[1][0].parent / "stdout.log").stat().st_size == 16 * 1024
    assert case.replay() == expected


@pytest.mark.parametrize("tail", [*TAILS.values(), _wire(READY)], ids=[*TAILS, "extra-ready"])
def test_two_load_success_rejects_all_tails(transcript, tail):
    case = transcript("success")
    with pytest.raises(ValueError):
        case.success(stdout=case.stdout + tail)


@pytest.mark.parametrize("mutation", [
    "missing restore", "duplicated load", "stale source alias", "substituted restore target",
    "wrong render owner", "wrong tick", "widened deadline", "float deadline", "regressing offset",
    "wrong acknowledgement index", "wrong reload digest", "stale INIT count", "wrong stats package",
])
def test_two_load_rejects_semantic_mutants(transcript, tmp_path, mutation):
    case = transcript("success")
    rows = [json.loads(line) for line in case.journal.splitlines()]
    lines = case.stdout.splitlines(keepends=True)
    snapshots = dict(case.snapshots)
    if mutation == "missing restore":
        del rows[9:11]
    elif mutation == "duplicated load":
        rows.insert(6, dict(rows[4]))
    elif mutation == "stale source alias":
        rows[9]["current"] = "a"
    elif mutation == "substituted restore target":
        rows[9]["target"] = "c"
    elif mutation == "wrong render owner":
        rows[6]["current"] = "a"
    elif mutation == "wrong tick":
        rows[6]["tick"] = TICK + 1
    elif mutation == "widened deadline":
        rows[4]["deadline_ns"] = WORK_NS + 1
    elif mutation == "float deadline":
        rows[4]["deadline_ns"] = float(WORK_NS)
    elif mutation == "regressing offset":
        rows[1]["stderr_start"], rows[4]["stderr_start"] = 1, 0
    elif mutation == "wrong acknowledgement index":
        rows[5]["stdout_index"] = 1
    elif mutation == "wrong stats package":
        old_stats, capture = snapshots[2]
        new_stats = tmp_path / "resealed.json"
        data = _encoded(dict(json.loads(old_stats.read_bytes()), package_sha256=A))
        new_stats.write_bytes(data)
        snapshots[2] = new_stats, capture
        rows[8]["stats_sha256"] = hashlib.sha256(data).hexdigest()
    else:
        event = json.loads(lines[2])
        if mutation == "wrong reload digest":
            event["package_sha256"] = A
        else:
            event["executed_init_dispatches"] = 17
        lines[2] = _wire(event)
        rows[5]["event_sha256"] = hashlib.sha256(lines[2]).hexdigest()
    with pytest.raises(ValueError):
        obs.validate_two_load_success(b"".join(map(_encoded, rows)), b"".join(lines), snapshots,
                                      **IDENTITY, stderr_size=len(case.stderr))


def test_two_load_rejects_resealed_consumed_line_and_validates_journal_first(transcript):
    case = transcript("render")
    report = case.replay()
    lines = case.stdout.splitlines(keepends=True)
    lines[2] = _wire(dict(json.loads(lines[2]), package_sha256=A))
    assert len(b"".join(lines)) == len(case.stdout)
    rows = [json.loads(line) for line in case.journal.splitlines()]
    rows[5]["event_sha256"] = hashlib.sha256(lines[2]).hexdigest()
    with pytest.raises(ValueError, match="acknowledgement differs"):
        case.replay(journal=b"".join(map(_encoded, rows)), stdout=b"".join(lines))
    rows[6]["deadline_ns"] = WORK_NS + 1
    with pytest.raises(ValueError, match="operation deadline"):
        case.replay(journal=b"".join(map(_encoded, rows)), stdout=b"!" * len(case.stdout))
    assert report["reloads"] == 1


def test_two_load_missing_prefix_retains_intent_without_wait(transcript):
    case = transcript("render")
    assert case.replay(stdout=case.stdout[:17]) == dict(case.replay(), diagnostics_incomplete=True,
                                                       stdout_prefix_authenticated=False, wait_result="unavailable",
                                                       begin=None, returned=None)
    result = case.replay(stderr=case.stderr[:17])
    assert result["active_operation"] == case.replay()["active_operation"]
    assert result["stdout_prefix_authenticated"] and result["diagnostics_incomplete"]
    assert result["returned"] is None
    with pytest.raises(ValueError, match="contradictory"):
        case.replay(stdout_size=len(case.stdout) - 1)


def test_two_load_requires_exact_fence_and_stderr_window(transcript):
    case = transcript("render")
    report = case.replay()
    first = report["active_operation"]["stderr_start"]
    wrong_fence = case.stderr[:first] + b"".join(_wait(7, timeout=4000))
    assert case.replay(stderr=wrong_fence)["wait_result"] == "unavailable"
    rows = [json.loads(line) for line in case.journal.splitlines()]
    rows[6]["stderr_start"] += 1
    result = case.replay(journal=b"".join(map(_encoded, rows)))
    assert result["diagnostics_incomplete"] and result["wait_result"] == "unavailable"


def test_two_load_requires_unique_expiry_and_terminal_cleanup(transcript):
    case = transcript("render")
    rows = case.journal.splitlines(keepends=True)
    assert json.loads(rows[-2])["event"] == "deadline"
    with pytest.raises(ValueError, match="invalid first two-load expiry"):
        case.replay(journal=b"".join([*rows[:-1], rows[-2], rows[-1]]))
    with pytest.raises(ValueError, match="missing bounded two-load cleanup"):
        case.replay(journal=b"".join(rows[:-1]))
    with pytest.raises(ValueError, match="duplicate JSON key"):
        case.replay(journal=b"".join([*rows[:-2], b'{"event":"deadline",' + rows[-2][1:], rows[-1]]))


def test_stock_v1_unchanged_and_rejects_reload(tmp_path):
    roles = {"stock": (TICK, TICK, TICK)}
    journal = obs.CommandJournal(tmp_path / "stock.jsonl", "stock", A, roles)
    journal.submit(TICK, 0)
    journal.acknowledge(TICK)
    journal.submit(TICK, 0)
    expected = [{"event": "launch", "version": 1, "role": "stock", "package_sha256": A},
                {"event": "submit", "ordinal": 1, "tick": TICK, "stderr_start": 0},
                {"event": "ack", "ordinal": 1, "tick": TICK},
                {"event": "submit", "ordinal": 2, "tick": TICK, "stderr_start": 0}]
    raw = journal.path.read_bytes()
    assert raw == b"".join(map(_encoded, expected))
    kwargs = dict(commands=raw, roles=roles, package_sha256=A)
    stderr = b"".join(_wait(7))
    result = obs.replay_outer_expiry("fhd_session", stderr, events=obs.event_bytes([READY, RENDER]), **kwargs)
    assert result["wait_result"] == "observed" and result["active_render"]["ordinal"] == 2
    with pytest.raises(ValueError, match="acknowledgements differ"):
        obs.replay_outer_expiry("fhd_session", stderr,
                                events=obs.event_bytes([READY, RENDER, dict(RELOAD, package_sha256=C)]), **kwargs)


@pytest.mark.skipif(sys.platform != "win32", reason="pinned Windows start004 actor observation required")
def test_live_start004_actor_windows():
    from start004_focused import run_actor

    run_actor()


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true",
                    reason="requires the explicit exact-source Windows focused runner")
def test_current_start004_cage_windows():
    import start004_cage_native

    start004_cage_native.produce()


def test_actor_focused_selection_is_one_exact_windows_node(monkeypatch, tmp_path):
    import start004_focused as focused

    selector = focused.ACTOR_SELECTOR
    monkeypatch.setattr(focused.setup, "focused_context", lambda value: {"selector": value})
    monkeypatch.setenv("FOCUSED_TESTS_JSON", json.dumps([selector]))
    assert focused.selected_context(selector) == {"selector": selector}
    monkeypatch.setenv("FOCUSED_TESTS_JSON", json.dumps([selector, focused.STUDIO_SELECTOR]))
    with pytest.raises(ValueError, match="select exactly one"):
        focused.selected_context(selector)

    studio = focused.STUDIO_SELECTOR
    git = focused.setup.development.git
    revision = git(focused.ROOT, "rev-parse", "HEAD")
    tree = git(focused.ROOT, "rev-parse", "HEAD^{tree}")
    identity = {"role": "focused-tests", "event": "workflow_dispatch", "source_sha": revision,
                "head_sha": revision, "tree": tree, "base_sha": revision, "run_id": "10", "run_attempt": "1"}
    receipt = {"schema": "nodewerk-focused-tests-v1", "exit_code": 0, "selection_failure": None,
               "requested": [studio], "collected": [studio], "results": {studio: dict.fromkeys(
                   ("setup", "call", "teardown"), "passed")}, "identity": identity}
    path = tmp_path / "focused.json"
    for fields, expected in (({}, {"run_id": "10", "run_attempt": "2"}),
                             ({"tree": "0" * 40}, {"run_id": "10", "run_attempt": "1"})):
        path.write_text(json.dumps({**receipt, "identity": {**identity, **fields}}), encoding="utf-8")
        with pytest.raises(ValueError, match="foreign focused source or attempt"):
            focused.receive_studio(tmp_path, path, expected, None)


def test_actor_focused_receiver_checks_retained_paths_and_frame_bytes(tmp_path):
    import start004_focused as focused
    from struct import pack

    folder = tmp_path / "control"
    folder.mkdir()
    frame = folder / "first.rgba32f"
    frame.write_bytes(pack("<4f", 0, 0, 0, 1) * 4)
    row = {"tick": 5, "path": "control/first.rgba32f", **focused.capture.scan_frame(frame, width=2, height=2)}
    sessions = ({"captures": [row]},)
    assert list(focused.retained_frames(tmp_path, sessions, {"control": (2, 2)}, {"control": (5,)})) == [(row, frame)]
    frame.write_bytes(pack("<4f", 1, 0, 0, 1) * 4)
    with pytest.raises(ValueError, match="changed retained frame bytes"):
        list(focused.retained_frames(tmp_path, sessions, {"control": (2, 2)}, {"control": (5,)}))
    row["path"] = "control/../control/first.rgba32f"
    with pytest.raises(ValueError, match="foreign or reused retained frame path"):
        list(focused.retained_frames(tmp_path, sessions, {"control": (2, 2)}, {"control": (5,)}))


def test_actor_focused_commands_use_each_work_deadline(tmp_path, monkeypatch):
    import start004_focused as focused

    monkeypatch.setattr(time, "monotonic", lambda: 10)
    remaining = []

    def wait(work, cleanup, _command, *, cwd, log, timeout, env):
        remaining.append((timeout, work.expires, cleanup.expires))

    monkeypatch.setattr(focused.setup, "setup_command", wait)
    for name, limit, reserve in (("historical", focused.HISTORY_SECONDS, 10),
                                 ("actor", focused.ACTOR_SECONDS, 30), ("studio", focused.STUDIO_SECONDS, 20)):
        terminal = focused.setup.guard.Deadline(10 + limit, name)
        work = focused.setup.guard.Deadline(terminal.expires - reserve, name)
        focused.run_focused_command(work, terminal, ["test-child"], log=tmp_path / f"{name}.log", env={})
    assert remaining == [(380, 390, 400), (390, 400, 430), (670, 680, 700)]


def test_actor_focused_receiver_compares_actual_program_to_source(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import raster_shader_verify as shader
    import start004_focused as focused

    generated = SimpleNamespace(hlsl="authored actor HLSL", hlsl_sha256="source-sha", entry_point="RasterSectionCS",
                                target="cs_6_0", thread_group=(64, 1, 1), family="source family")
    normalized = b"typed disassembly from the producer"
    monkeypatch.setattr(shader, "layout", lambda actual, target: ((), b"checked hash"))
    monkeypatch.setattr(shader, "program", lambda *args, **kwargs: normalized)
    (tmp_path / "raster-3.hlsl").write_text(generated.hlsl, encoding="utf-8")
    (tmp_path / "dump.txt").write_bytes(b"command\r\n" + normalized)
    calls = []

    def compare(**kwargs):
        calls.append(kwargs)
        if kwargs["actual_dxil"] != b"selected":
            raise ValueError("sealed RasterSectionCS differs from independently compiled program")
        return {"windows_dxil_sha256": focused.historical.sha(b"selected"),
                "canonical_ir_sha256": focused.historical.sha(normalized)}

    for actual in (b"selected", b"same-entry donor"):
        for filename in ("raster-3.dxil", "actual.dxil"):
            (tmp_path / filename).write_bytes(actual)
        recorded = {"hlsl_sha256": generated.hlsl_sha256, "windows_dxil_sha256": focused.historical.sha(actual),
                    "checked_ir_sha256": focused.historical.sha(normalized), "entry": generated.entry_point,
                    "target": generated.target}
        comparison = SimpleNamespace(verify=compare)
        if actual == b"selected":
            focused.verify_actor_role(comparison, 31, generated, actual, tmp_path, 3, recorded)
        else:
            with pytest.raises(ValueError, match="differs from independently compiled program"):
                focused.verify_actor_role(comparison, 31, generated, actual, tmp_path, 3, recorded)
    assert calls == [dict(hlsl=generated.hlsl, slot=31, actual_dxil=actual, entry_point=generated.entry_point,
                          target=generated.target, thread_group=generated.thread_group, family=generated.family)
                     for actual in (b"selected", b"same-entry donor")]


def test_studio_custody_requires_matching_outer_archive_and_extracted_members(tmp_path):
    from zipfile import ZipFile
    from start004_focused import studio_archive_binding
    import payload
    from production_distribution import encode, members

    out = tmp_path / "start004-studio"
    out.mkdir()
    member = out / "candidate-facts.json"
    member.write_bytes(b"fixture producer facts")
    envelope = out / payload.FILE
    envelope.write_bytes(encode({"files":payload.inventory(out)}))
    receipt = tmp_path / "focused-receipt.json"
    receipt.write_bytes(b"fixture enclosing receipt")
    archive = tmp_path / "original.zip"
    with ZipFile(archive,"w") as package:
        for path in (envelope,member):
            package.write(path,"evidence/start004-studio/"+path.name)
        package.write(receipt,receipt.name)
    identity = {"id":"1234","sha256":members.sha(archive)}
    assert studio_archive_binding(archive,receipt,out,identity) == envelope
    with pytest.raises(ValueError,match="ZIP digest differs"):
        studio_archive_binding(archive,receipt,out,{"id":"1234","sha256":"a"*64})
    with pytest.raises(ValueError,match="archive identity"):
        studio_archive_binding(archive,receipt,out,{"id":"00","sha256":identity["sha256"]})
    member.write_bytes(b"fixture changed! facts")
    with pytest.raises(ValueError,match="extracted member differs"):
        studio_archive_binding(archive,receipt,out,identity)
