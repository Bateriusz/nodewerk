"""N2-C1 portable real-pipe/file controls, without a native player backend."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw13.native_observer.collection_controller import (
    ADAPTER_FIELDS, FRAME_BYTES, MAX_U64, TICKS, FixtureCopy, FixtureCopyBytes,
    FixtureRetirement, FixtureWorkspace, Refused, collect_fixture,
)

PACKAGE = "ab" * 32
ADAPTER = dict(zip(ADAPTER_FIELDS, (1, 2, 3, 4, 5, False, True, "fixture", 6)))
SESSION, TIMELINE, QUEUE, FENCE = "fixture-arm", "fixture-timeline", "fixture-queue", "fixture-fence"
# Independent bytes premise: never hash the output file to construct its authority.
ZERO = hashlib.sha256(bytes(FRAME_BYTES)).hexdigest()
PEER = r'''
import json, os, sys, time
from pathlib import Path
root, trace, mode, size, package, adapter = sys.argv[1:]
root, trace, size = Path(root), Path(trace), int(size)
adapter = json.loads(adapter)
expected = dict(adapter, package_sha256=package)

def emit(event):
    print(json.dumps(event, separators=(",", ":")), flush=True)

def ack(tick, ok=True, capture=True):
    return dict(event="rendered", ok=ok, tick=tick, capture=capture, stats=True, exit_code=0)

emit(dict(event="ready", **expected))
if mode == "extra-ready": emit(dict(event="ready", **expected))
for ordinal, command in enumerate(sys.stdin, 1):
    command = command.strip()
    with trace.open("a", encoding="ascii") as f:
        f.write(command + "\n")
    if command == "quit":
        if mode == "missing-shutdown":
            sys.exit(0)
        if mode == "swap":
            p = root / "captures/tick_400.rgba32f"
            q = root / "captures/replacement"
            with q.open("wb") as f: f.truncate(size)
            os.replace(q, p)
        if mode == "mutate":
            with (root / "captures/tick_400.rgba32f").open("r+b") as f: f.write(b"X")
        emit(dict(event="shutdown", ok=True, fence_retired=True, session_renders=3))
        if mode == "extra": emit(ack(2000))
        if mode == "stderr": print("unexpected", file=sys.stderr, flush=True)
        sys.exit(9 if mode == "bad-exit" else 0)
    tick = int(command.split()[1])
    capture = root / "captures" / ("tick_%d.rgba32f" % tick)
    if mode == "no-capture" and tick == 1999:
        pass
    elif mode == "hardlink" and tick == 1999:
        os.link(root / "captures/tick_400.rgba32f", capture)
    else:
        with capture.open("xb") as f:
            f.truncate(size - 1 if mode == "short" and tick == 1999 else size)
            if mode == "wrong-bytes" and tick == 1999: f.write(b"X")
    (root / "stats.json").write_text(json.dumps(dict(expected, width=1920, height=1080,
        fence_retired=True, session_renders=ordinal-1 if mode == "stale-stats" and tick == 1999 else ordinal)), encoding="utf-8")
    if mode == "false-then-success" and tick == 1999:
        emit(ack(tick, False, False))
        emit(ack(2000))
        sys.exit(0)
    if mode == "oversized" and tick == 1999:
        print("X" * 8193, flush=True)
    elif mode == "duplicate-key" and tick == 1999:
        print(json.dumps(ack(tick))[:-1] + ',"tick":1999}', flush=True)
    elif mode == "wrong-tick" and tick == 1999:
        emit(ack(2000))
    elif mode == "timeout" and tick == 1999:
        time.sleep(20)
    elif mode == "unknown-field" and tick == 1999:
        emit(dict(ack(tick), extra=True))
    elif mode == "typed-bool" and tick == 1999:
        emit(dict(ack(tick), exit_code=False))
    else:
        emit(ack(tick))
'''


def observations():
    result = []
    for ordinal, tick in enumerate(TICKS, 1):
        a, b = 2 * ordinal - 1, 2 * ordinal
        render = FixtureRetirement(TIMELINE, QUEUE, FENCE, a, a, a, a, True)
        copy = FixtureRetirement(TIMELINE, QUEUE, FENCE, b, b, b, b, True)
        returned = FixtureCopyBytes(SESSION, tick, b, b, ordinal, FRAME_BYTES, ZERO)
        result.append(FixtureCopy(SESSION, tick, ordinal, PACKAGE,
                                  tuple(ADAPTER[k] for k in ADAPTER_FIELDS),
                                  render, copy, ordinal, returned))
    return tuple(result)


class CollectionControllerTests(unittest.TestCase):
    def run_peer(self, mode="good", *, obs=None, expect=True, commands=None, budget=10):
        with tempfile.TemporaryDirectory() as parent:
            workspace = FixtureWorkspace.create(parent)
            trace = Path(parent) / "commands.txt"
            deadline = time.monotonic() + budget
            proc = subprocess.Popen([sys.executable, "-B", "-c", PEER, str(workspace.root),
                                     str(trace), mode, str(FRAME_BYTES), PACKAGE, json.dumps(ADAPTER)],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            args = dict(session=SESSION, package_sha256=PACKAGE, adapter=ADAPTER,
                        observations=obs if obs is not None else observations(), timeline=TIMELINE,
                        queue_identity=QUEUE, fence_identity=FENCE, deadline=deadline)
            try:
                if expect:
                    result = collect_fixture(proc, workspace, **args)
                    self.assertEqual(result.kind, "synthetic-controlled-peer-only")
                    self.assertEqual(result.frame_sha256, (ZERO,) * 3)
                else:
                    with self.assertRaises(Refused):
                        collect_fixture(proc, workspace, **args)
            finally:
                # This is controlled Python test-peer cleanup, never GPU retirement evidence.
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)
                for stream in (proc.stdin, proc.stdout, proc.stderr):
                    stream.close()
            actual = trace.read_text(encoding="ascii").splitlines() if trace.exists() else []
            if commands is not None:
                self.assertEqual(actual, commands)
            return actual

    def test_complete_real_pipes_and_three_full_copies(self):
        self.run_peer(commands=["render 400", "render 1999", "render 2000", "quit"])

    def test_bad_ack_and_stale_bytes_cannot_be_cleared_by_later_success(self):
        self.run_peer("false-then-success", expect=False, commands=["render 400", "render 1999"])

    def test_capture_and_stats_negatives_stop_at_1999(self):
        for mode in ("no-capture", "short", "wrong-bytes", "hardlink", "stale-stats"):
            with self.subTest(mode=mode):
                self.run_peer(mode, expect=False, commands=["render 400", "render 1999"])

    def test_malformed_wrong_or_unexpected_responses_stop_at_1999(self):
        for mode in ("duplicate-key", "wrong-tick", "unknown-field", "typed-bool", "oversized"):
            with self.subTest(mode=mode):
                self.run_peer(mode, expect=False, commands=["render 400", "render 1999"])

    def test_terminal_failures_never_qualify(self):
        for mode in ("missing-shutdown", "bad-exit", "extra", "stderr", "swap", "mutate"):
            with self.subTest(mode=mode):
                self.run_peer(mode, expect=False,
                              commands=["render 400", "render 1999", "render 2000", "quit"])

    def test_foreign_or_missing_copy_facts_never_advance(self):
        first, second, third = observations()
        for bad in (replace(second, session="other"), replace(second, copy=None),
                    replace(second, copy=replace(second.copy, on_time=False)),
                    replace(second, copy=replace(second.copy, completed=MAX_U64)),
                    replace(second, copy=replace(second.copy, fence="other")),
                    replace(second, copy=replace(second.copy, generation=first.copy.generation)),
                    replace(second, copy=second.render),
                    replace(second, copy_generation=first.copy_generation),
                    replace(second, readback=replace(second.readback, copy_generation=first.copy_generation)),
                    replace(second, readback=replace(second.readback, list_generation=first.copy.generation)),
                    replace(second, readback=replace(second.readback, sha256="ff" * 32))):
            with self.subTest(bad=bad):
                self.run_peer(obs=(first, bad, third), expect=False,
                              commands=["render 400", "render 1999"])

    def test_timeout_does_not_send_later_tick(self):
        self.run_peer("timeout", expect=False, commands=["render 400", "render 1999"], budget=5)

    def test_workspace_is_exclusive_and_separate(self):
        with tempfile.TemporaryDirectory() as parent:
            a = FixtureWorkspace.create(parent)
            b = FixtureWorkspace.create(parent)
            self.assertNotEqual(a.root, b.root)
            self.assertNotEqual(a.capture, b.capture)
            a.check()
            b.check()
            a.claim()
            with self.assertRaises(Refused):
                a.claim()
            (b.capture / "tick_400.rgba32f").touch()
            with self.assertRaises(Refused):
                b.claim()

    def test_unsolicited_ready_is_not_a_render(self):
        self.assertNotIn("render 1999", self.run_peer("extra-ready", expect=False))


if __name__ == "__main__":
    unittest.main()
