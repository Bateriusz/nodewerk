"""N2-C2 real-pipe/full-byte controls; synthetic premises, never native proof."""
from collections import namedtuple
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw13.native_observer import collection_controller as controller
from nw13.native_observer.collection_controller import (
    ADAPTER_FIELDS, FRAME_BYTES, MAX_U64, TICKS, FixtureCopy, FixtureReadbackSeed,
    FixtureRetirement, FixtureWorkspace, Refused, collect_fixture,
)

PACKAGE = "ab" * 32
ADAPTER = dict(zip(ADAPTER_FIELDS, (1, 2, 3, 4, 5, False, True, "fixture", 6)))
SESSION, TIMELINE, QUEUE, FENCE = "fixture-arm", "fixture-timeline", "fixture-queue", "fixture-fence"
FIXTURE_PROTOCOL = "nodewerk/N2-C2/fixture/v2"
# Fixed, independent seed premises, never derived from files or response hashes.
SEEDS = tuple(bytes(range(start, start + 32)) for start in (0, 32, 64))
PREMISES = [dict(seed32=seed.hex(), list_generation=2*i, submission=2*i, copy_generation=i)
            for i, seed in enumerate(SEEDS, 1)]

# Independently transcribed canonical bytes and complete-size SHA256, verified
# with separate Python/OpenSSL derivations before the implementation was read.
KAT_CANONICAL = (
    b'{"byte_count":33177600,"challenge":"202122232425262728292a2b2c2d2e2f303132333435363738393a3b3c3d3e3f",'
    b'"copy_generation":27,"list_generation":22,"ordinal":2,'
    b'"package_sha256":"abababababababababababababababababababababababababababababababab",'
    b'"protocol":"nodewerk/N2-C2/fixture/v2","session":"kat-\\u017c\\u00f3\\u0142\\u0107",'
    b'"submission":24,"tick":1999}'
)
KAT_SHA256 = "0deee7fd6167cc3db96e7e52505d416110990de82e7fc0ab7a4ca7521826c2a5"

PEER = r'''
import hashlib, json, os, sys, time
from pathlib import Path
root, trace, mode, size, package, adapter, session, premises = sys.argv[1:]
root, trace, size = Path(root), Path(trace), int(size)
adapter, premises = json.loads(adapter), json.loads(premises)
protocol = "nodewerk/N2-C2/fixture/v2"
expected = dict(adapter, package_sha256=package)
captures, stats_paths, tickets = [], [], []

def emit(event):
    print(json.dumps(event, separators=(",", ":")), flush=True)

def ticket(tick, ordinal, challenge):
    return dict(protocol=protocol, session=session, package_sha256=package,
                tick=tick, ordinal=ordinal, challenge=challenge)

def ack(t, ok=True, capture=True):
    return dict(t, event="rendered", ok=ok, capture=capture, stats=True, exit_code=0)

def payload(t, changed=None):
    premise = premises[t["ordinal"] - 1]
    context = dict(t, list_generation=premise["list_generation"], submission=premise["submission"],
                   copy_generation=premise["copy_generation"], byte_count=size)
    seed = bytes.fromhex(premise["seed32"])
    if changed == "seed": seed = b"X" * 32
    elif changed:
        replacements = dict(session="other", package_sha256="cd"*32, tick=2000, ordinal=3,
            challenge="00"*32, protocol="wrong", list_generation=81, submission=83,
            copy_generation=85, byte_count=size-1)
        context[changed] = replacements[changed]
    raw = json.dumps(context, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.shake_256(b"nodewerk/N2-C2/fixture-readback/v1\0" + seed + raw).digest(size)

def wait_for(path):
    limit = time.monotonic() + 10
    while not path.exists():
        if time.monotonic() >= limit: raise RuntimeError("test barrier timeout")
        time.sleep(0.001)

def stderr_barrier(boundary):
    if mode != boundary and mode != boundary + "-no-lf": return
    wait_for(trace.with_suffix(".stderr"))
    sys.stderr.write("unexpected" if mode.endswith("-no-lf") else "unexpected\n")
    sys.stderr.flush()

def mark(event):
    with trace.with_suffix(".events").open("a", encoding="ascii") as f: f.write(event + "\n")

staged = trace.with_suffix(".precreated")  # deliberately outside admitted workspace
if mode in ("static-relabeled", "old-ticket-payload", "header-patched"):
    with staged.open("xb") as f:
        if mode == "static-relabeled": f.truncate(size)
        else: f.write(payload(ticket(1999, 2, "00" * 32)))
    mark("precreated full old bytes before ready")
ready = dict(event="ready", protocol=protocol, **expected)
if mode == "legacy-ready": ready.pop("protocol")
if mode == "wrong-ready-protocol": ready["protocol"] = "legacy"
emit(ready)
stderr_barrier("stderr-before-first")
if mode == "extra-ready": emit(ready)
for command in sys.stdin:
    command = command.strip()
    with trace.open("a", encoding="ascii") as f: f.write(command + "\n")
    parts = command.split()
    if parts[0] == "fixture-quit-v2":
        if mode == "missing-shutdown": sys.exit(0)
        if mode in ("swap", "stats-swap"):
            p = captures[0] if mode == "swap" else stats_paths[0]
            q = root / "replacement"
            q.write_bytes(p.read_bytes())
            os.replace(q, p)
        if mode == "mutate":
            with captures[0].open("r+b") as f:
                first = f.read(1); f.seek(0); f.write(bytes([first[0] ^ 1]))
        if mode == "stats-mutate":
            with stats_paths[0].open("ab") as f: f.write(b" ")
        if mode == "stats-delete": stats_paths[0].unlink()
        if mode == "extra-file": (root / "unexpected").write_bytes(b"x")
        shutdown = dict(event="shutdown", protocol=protocol, session=session,
                        package_sha256=package, challenge=parts[1], ok=True,
                        fence_retired=True, session_renders=3)
        if mode == "legacy-shutdown":
            shutdown = dict(event="shutdown", ok=True, fence_retired=True, session_renders=3)
        if mode == "unchallenged-shutdown": shutdown.pop("challenge")
        if mode == "replayed-shutdown": shutdown["challenge"] = tickets[-1]["challenge"]
        if mode == "wrong-session-shutdown": shutdown["session"] = "other"
        if mode == "typed-shutdown": shutdown["session_renders"] = True
        if mode == "extra-shutdown-field": shutdown["extra"] = True
        emit(shutdown)
        if mode == "extra": emit(ack(tickets[-1]))
        if mode == "stderr": print("unexpected", file=sys.stderr, flush=True)
        sys.exit(9 if mode == "bad-exit" else 0)
    if parts[0] != "fixture-render-v2" or len(parts) != 4: raise RuntimeError("fixture-only command")
    tick, ordinal, challenge = int(parts[1]), int(parts[2]), parts[3]
    t = ticket(tick, ordinal, challenge)
    tickets.append(t)
    mark("recv fixture-render-v2 %d" % tick)
    if mode == "forced-early" and tick == 1999:
        trace.with_suffix(".delivered").touch()
        continue  # no second ACK or new output after the actual command
    capture = root / "captures" / ("tick_%d_%s.rgba32f" % (tick, challenge))
    stats = root / ("stats_%d_%s.json" % (tick, challenge))
    if mode == "no-capture" and tick == 1999: pass
    elif mode == "hardlink" and tick == 1999: os.link(captures[0], capture)
    elif mode in ("static-relabeled", "old-ticket-payload", "header-patched") and tick == 1999:
        os.replace(staged, capture)
        if mode == "header-patched":
            with capture.open("r+b") as f: f.write(challenge.encode("ascii"))
    else:
        changed = mode.removeprefix("payload-") if mode.startswith("payload-") and tick == 1999 else None
        content = payload(t, changed)
        with capture.open("xb") as f:
            f.write(content[:-1] if mode == "short" and tick == 1999 else content)
        if mode == "wrong-bytes" and tick == 1999:
            with capture.open("r+b") as f:
                first = f.read(1); f.seek(0); f.write(bytes([first[0] ^ 1]))
    captures.append(capture)
    record = dict(expected, **{k:v for k,v in t.items() if k != "package_sha256"},
                  width=1920, height=1080, fence_retired=True, session_renders=ordinal)
    if tick == 1999:
        if mode == "stale-stats": record["session_renders"] = ordinal - 1
        if mode == "wrong-ticket-stats": record["challenge"] = tickets[0]["challenge"]
        if mode == "typed-stats": record["ordinal"] = True
        if mode == "missing-stats-ticket": record.pop("challenge")
        if mode == "extra-stats-field": record["extra"] = True
    raw = json.dumps(record)
    if mode == "duplicate-stats-key" and tick == 1999: raw = raw[:-1] + ',"ordinal":2}'
    if mode == "stats-hardlink" and tick == 1999: os.link(stats_paths[0], stats)
    else: stats.write_text(raw, encoding="utf-8")
    stats_paths.append(stats)
    event = ack(t)
    if mode == "false-then-success" and tick == 1999:
        emit(ack(t, False, False)); emit(event); sys.exit(0)
    if tick == 1999:
        if mode == "wrong-tick": event["tick"] = 2000
        if mode == "wrong-ticket-ack": event["challenge"] = tickets[0]["challenge"]
        if mode == "missing-ack-ticket": event.pop("challenge")
        if mode == "legacy-ack":
            event = dict(event="rendered", ok=True, tick=tick, capture=True, stats=True, exit_code=0)
        if mode == "unknown-field": event["extra"] = True
        if mode == "typed-bool": event["exit_code"] = False
        if mode == "typed-ticket": event["ordinal"] = True
    if mode == "oversized" and tick == 1999: print("X" * 8193, flush=True)
    elif mode == "duplicate-key" and tick == 1999:
        print(json.dumps(event)[:-1] + ',"tick":1999}', flush=True)
    elif mode == "timeout" and tick == 1999: time.sleep(20)
    else: emit(event)
    if mode == "duplicate-ack" and tick == 1999: emit(event)
    if mode == "forced-early" and tick == 400:
        wait_for(trace.with_suffix(".early"))
        with (root / "captures/tick_1999.rgba32f").open("xb") as f: f.truncate(size)
        (root / "stats.json").write_text(json.dumps(dict(expected, width=1920, height=1080,
            fence_retired=True, session_renders=2)), encoding="utf-8")
        emit(dict(event="rendered", ok=True, tick=1999, capture=True, stats=True, exit_code=0))
        mark("emit old valid ACK 1999 before command")
        trace.with_suffix(".emitted").touch()
    if tick == 1999: stderr_barrier("stderr-before-2000")
    if tick == 2000: stderr_barrier("stderr-before-quit")
'''


def observations():
    result = []
    for ordinal, tick in enumerate(TICKS, 1):
        a, b = 2 * ordinal - 1, 2 * ordinal
        render = FixtureRetirement(TIMELINE, QUEUE, FENCE, a, a, a, a, True)
        copy = FixtureRetirement(TIMELINE, QUEUE, FENCE, b, b, b, b, True)
        premise = FixtureReadbackSeed(SESSION, tick, b, b, ordinal, FRAME_BYTES, SEEDS[ordinal-1])
        result.append(FixtureCopy(SESSION, tick, ordinal, PACKAGE,
                                  tuple(ADAPTER[k] for k in ADAPTER_FIELDS), render, copy, ordinal, premise))
    return tuple(result)


def independent_digest(parts):
    tick, ordinal, challenge = int(parts[1]), int(parts[2]), parts[3]
    premise = PREMISES[ordinal-1]
    context = dict(protocol=FIXTURE_PROTOCOL, session=SESSION, package_sha256=PACKAGE,
                   tick=tick, ordinal=ordinal, challenge=challenge, byte_count=FRAME_BYTES,
                   list_generation=premise["list_generation"], submission=premise["submission"],
                   copy_generation=premise["copy_generation"])
    encoded = json.dumps(context, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    full = hashlib.shake_256(b"nodewerk/N2-C2/fixture-readback/v1\0" + SEEDS[ordinal-1] + encoded).digest(FRAME_BYTES)
    return hashlib.sha256(full).hexdigest()


class CollectionControllerTests(unittest.TestCase):
    def run_peer(self, mode="good", *, obs=None, expect=True, commands=None, budget=10,
                 stderr_before=None, reason=None, challenge_source=None):
        with tempfile.TemporaryDirectory() as parent:
            workspace = FixtureWorkspace.create(parent)
            trace = Path(parent) / "commands.txt"
            deadline = time.monotonic() + budget
            proc = subprocess.Popen([sys.executable, "-B", "-c", PEER, str(workspace.root), str(trace),
                                     mode, str(FRAME_BYTES), PACKAGE, json.dumps(ADAPTER), SESSION,
                                     json.dumps(PREMISES)], stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            raw_stdin = proc.stdin
            proc.stdin = mock.Mock(wraps=raw_stdin)
            fault_published = threading.Event()
            case = self

            def wait_for(path):
                limit = time.monotonic() + 5
                while not path.exists():
                    case.assertLess(time.monotonic(), limit, "peer barrier timeout")
                    time.sleep(0.001)

            def forward(command):
                if mode == "forced-early" and proc.stdin.write.call_count == 2:
                    # This side signal carries no command bytes or fresh ticket.
                    trace.with_suffix(".early").touch()
                    wait_for(trace.with_suffix(".emitted"))
                    written = raw_stdin.write(command)
                    raw_stdin.flush()
                    wait_for(trace.with_suffix(".delivered"))
                    return written
                return raw_stdin.write(command)

            proc.stdin.write.side_effect = forward

            class ObservedLines(controller.BoundedLines):
                def _pump(self, max_lines):
                    super()._pump(max_lines)
                    if max_lines == 0:
                        # The latch commit precedes this queue publication.
                        with self.events.mutex:
                            failed = any(isinstance(item, Refused) for item in self.events.queue)
                        if failed: fault_published.set()

                def no_buffered(self):
                    super().no_buffered()
                    self.check_count = getattr(self, "check_count", 0) + 1
                    if self.check_count == stderr_before:
                        trace.with_suffix(".stderr").touch()
                        case.assertTrue(fault_published.wait(timeout=5), "stderr fault not published")

            args = dict(session=SESSION, package_sha256=PACKAGE, adapter=ADAPTER,
                        observations=obs if obs is not None else observations(), timeline=TIMELINE,
                        queue_identity=QUEUE, fence_identity=FENCE, deadline=deadline)
            patches = [mock.patch.object(controller, "BoundedLines", ObservedLines)]
            if challenge_source is not None:
                patches.append(mock.patch.object(controller.secrets, "token_bytes", side_effect=challenge_source))
            for patch in patches: patch.start()
            try:
                if expect:
                    result = collect_fixture(proc, workspace, **args)
                    self.assertEqual(result.kind, "synthetic-controlled-peer-only")
                    renders = [call.args[0].decode("ascii").split() for call in proc.stdin.write.call_args_list
                               if call.args[0].startswith(b"fixture-render-v2 ")]
                    expected = tuple(independent_digest(parts) for parts in renders)
                    self.assertEqual(len(set(expected)), 3)
                    self.assertEqual(result.frame_sha256, expected)
                    self.assertEqual(sorted(p.stat().st_size for p in workspace.capture.iterdir()), [FRAME_BYTES]*3)
                    self.assertEqual(len(tuple(workspace.root.glob("stats_*.json"))), 3)
                else:
                    with self.assertRaisesRegex(Refused, reason or ".+"):
                        collect_fixture(proc, workspace, **args)
            finally:
                for patch in reversed(patches): patch.stop()
                # Contain only this caller-owned Python peer, never submitted GPU work.
                if proc.poll() is None: proc.kill()
                proc.wait(timeout=5)
                for stream in (proc.stdin, proc.stdout, proc.stderr): stream.close()
            received = trace.read_text(encoding="ascii").splitlines() if trace.exists() else []
            outgoing = [call.args[0].decode("ascii").rstrip("\n") for call in proc.stdin.write.call_args_list]
            # On unsolicited output, containment may kill the peer before it
            # reads an already-written command. Outbound writes are authoritative
            # for the no-later-command assertion; received commands must prefix it.
            self.assertEqual(received, outgoing[:len(received)])
            if commands is not None: self.assertEqual(outgoing, received)
            logical, challenges = [], []
            for raw in outgoing:
                parts = raw.split()
                self.assertIn(parts[0], ("fixture-render-v2", "fixture-quit-v2"))
                self.assertEqual(len(parts), 4 if parts[0] == "fixture-render-v2" else 2)
                self.assertRegex(parts[-1], r"^[0-9a-f]{64}$")
                challenges.append(parts[-1])
                logical.append("render " + parts[1] if parts[0] == "fixture-render-v2" else "quit")
            self.assertEqual(len(challenges), len(set(challenges)))
            if commands is not None: self.assertEqual(logical, commands)
            if stderr_before is not None: self.assertTrue(fault_published.is_set())
            if mode == "forced-early":
                events = trace.with_suffix(".events").read_text().splitlines()
                self.assertLess(events.index("emit old valid ACK 1999 before command"),
                                events.index("recv fixture-render-v2 1999"))
            return logical

    def test_complete_real_pipes_and_three_full_copies(self):
        self.run_peer(commands=["render 400", "render 1999", "render 2000", "quit"])

    def test_independent_full_size_known_answer_and_canonical_types(self):
        context = json.loads(KAT_CANONICAL)
        self.assertEqual(controller.canonical_context(context), KAT_CANONICAL)
        self.assertEqual(controller.synthetic_payload_sha256(bytes(range(32)), context, time.monotonic()+5), KAT_SHA256)
        for key, bad in (("ordinal", True), ("tick", "1999"), ("byte_count", FRAME_BYTES-1),
                         ("challenge", "AB"*32), ("protocol", "legacy"), ("session", ""),
                         ("list_generation", False), ("submission", MAX_U64), ("copy_generation", 0)):
            with self.subTest(key=key):
                with self.assertRaises(Refused): controller.canonical_context(dict(context, **{key:bad}))
        for bad in ({k:v for k,v in context.items() if k != "challenge"}, dict(context, extra=True)):
            with self.assertRaises(Refused): controller.canonical_context(bad)

    def test_forced_precommand_old_valid_output_never_advances(self):
        self.run_peer("forced-early", expect=False, reason="^record fields$", commands=["render 400", "render 1999"])

    def test_full_digest_rejects_relabelled_static_old_and_header_patched_payloads(self):
        for mode in ("static-relabeled", "old-ticket-payload", "header-patched"):
            with self.subTest(mode=mode):
                self.run_peer(mode, expect=False, reason="^copy digest mismatch$", commands=["render 400", "render 1999"])

    def test_fresh_ack_stats_with_wrong_seed_or_context_reach_digest_gate(self):
        for field in ("seed", "session", "package_sha256", "tick", "ordinal", "challenge", "protocol",
                      "list_generation", "submission", "copy_generation", "byte_count"):
            with self.subTest(field=field):
                self.run_peer("payload-"+field, expect=False, reason="^copy digest mismatch$",
                              commands=["render 400", "render 1999"])

    def test_bad_ack_and_stale_bytes_cannot_be_cleared_by_later_success(self):
        self.run_peer("false-then-success", expect=False, commands=["render 400", "render 1999"])

    def test_capture_and_stats_negatives_stop_at_1999(self):
        for mode in ("no-capture", "short", "wrong-bytes", "hardlink", "stale-stats", "wrong-ticket-stats",
                     "typed-stats", "missing-stats-ticket", "extra-stats-field", "duplicate-stats-key", "stats-hardlink"):
            with self.subTest(mode=mode): self.run_peer(mode, expect=False, commands=["render 400", "render 1999"])

    def test_malformed_wrong_or_unexpected_responses_stop_at_1999(self):
        for mode in ("duplicate-key", "wrong-tick", "unknown-field", "typed-bool", "oversized",
                     "wrong-ticket-ack", "missing-ack-ticket", "legacy-ack", "typed-ticket"):
            with self.subTest(mode=mode): self.run_peer(mode, expect=False, commands=["render 400", "render 1999"])

    def test_terminal_failures_never_qualify(self):
        for mode in ("missing-shutdown", "bad-exit", "extra", "stderr", "swap", "mutate", "stats-swap",
                     "stats-mutate", "stats-delete", "extra-file", "legacy-shutdown", "unchallenged-shutdown",
                     "replayed-shutdown", "wrong-session-shutdown", "typed-shutdown", "extra-shutdown-field"):
            with self.subTest(mode=mode):
                self.run_peer(mode, expect=False, commands=["render 400", "render 1999", "render 2000", "quit"])

    def test_foreign_or_missing_copy_facts_never_advance(self):
        first, second, third = observations()
        for bad in (replace(second, session="other"), replace(second, copy=None),
                    replace(second, copy=replace(second.copy, on_time=False)),
                    replace(second, copy=replace(second.copy, completed=MAX_U64)),
                    replace(second, copy=replace(second.copy, fence="other")),
                    replace(second, copy=replace(second.copy, generation=first.copy.generation)),
                    replace(second, copy=second.render), replace(second, copy_generation=first.copy_generation),
                    replace(second, readback=replace(second.readback, copy_generation=first.copy_generation)),
                    replace(second, readback=replace(second.readback, list_generation=first.copy.generation)),
                    replace(second, readback=replace(second.readback, seed32=b"X"*32))):
            with self.subTest(bad=bad):
                self.run_peer(obs=(first, bad, third), expect=False, commands=["render 400", "render 1999"])

    def test_missing_malformed_reused_and_legacy_seed_premises_are_rejected(self):
        first, second, third = observations()
        legacy = namedtuple("LegacyCopyBytes", "session tick list_generation submission copy_generation byte_count sha256")
        bad_premises = [None, legacy(SESSION, 1999, 4, 4, 2, FRAME_BYTES, "ab"*32)]
        bad_premises += [replace(second.readback, seed32=value) for value in
                         (None, b"", b"X"*31, b"X"*33, "ab"*32, bytearray(32), True, first.readback.seed32)]
        self.assertFalse(hasattr(controller, "FixtureCopyBytes"))
        for bad in bad_premises:
            with self.subTest(premise=bad):
                self.run_peer(obs=(first, replace(second, readback=bad), third), expect=False,
                              reason="synthetic readback premise", commands=["render 400", "render 1999"])

    def test_challenge_source_reuse_including_terminal_never_sends_reused_ticket(self):
        for source, commands, reason in (
            ([b"a"*32, b"a"*32], ["render 400"], "challenge reused"),
            ([b"a"*32, b"b"*32, b"c"*32, b"b"*32], ["render 400", "render 1999", "render 2000"], "challenge reused"),
            ([b"a"*31], [], "challenge source")):
            with self.subTest(commands=commands):
                self.run_peer(expect=False, reason=reason, commands=commands, challenge_source=source)

    def test_timeout_does_not_send_later_tick(self):
        self.run_peer("timeout", expect=False, commands=["render 400", "render 1999"], budget=5)

    def test_completed_fence_values_must_precede_each_new_target(self):
        first, second, third = observations()
        cases = ((replace(first, render=replace(first.render, completed=2)), ["render 400"]),
                 (replace(first, copy=replace(first.copy, completed=3)), ["render 400", "render 1999"]),
                 (replace(first, copy=replace(first.copy, completed=100)), ["render 400", "render 1999"]))
        for bad, commands in cases:
            with self.subTest(render_completed=bad.render.completed, copy_completed=bad.copy.completed):
                self.run_peer(obs=(bad, second, third), expect=False, commands=commands)

    def test_nonconsecutive_targets_and_completion_above_target_are_valid(self):
        obs = tuple(replace(item, render=replace(item.render, target=a, completed=a+2),
                            copy=replace(item.copy, target=b, completed=b+3))
                    for item, (a, b) in zip(observations(), ((10, 30), (50, 70), (90, 110))))
        self.run_peer(obs=obs, commands=["render 400", "render 1999", "render 2000", "quit"])

    def test_published_stderr_fault_blocks_admission_later_render_and_normal_quit(self):
        cases = (("stderr-before-first", 1, []),
                 ("stderr-before-2000", 3, ["render 400", "render 1999"]),
                 ("stderr-before-quit", 4, ["render 400", "render 1999", "render 2000"]),
                 ("stderr-before-2000-no-lf", 3, ["render 400", "render 1999"]))
        for mode, boundary, commands in cases:
            with self.subTest(mode=mode): self.run_peer(mode, expect=False, commands=commands, stderr_before=boundary)

    def test_workspace_is_exclusive_and_separate(self):
        with tempfile.TemporaryDirectory() as parent:
            a, b = FixtureWorkspace.create(parent), FixtureWorkspace.create(parent)
            self.assertNotEqual(a.root, b.root)
            self.assertNotEqual(a.capture, b.capture)
            a.check(); b.check(); a.claim()
            with self.assertRaises(Refused): a.claim()
            (b.capture / "tick_400.rgba32f").touch()
            with self.assertRaises(Refused): b.claim()

    def test_unsolicited_duplicate_and_legacy_events_do_not_qualify(self):
        for mode in ("extra-ready", "legacy-ready", "wrong-ready-protocol"):
            with self.subTest(mode=mode): self.assertNotIn("render 1999", self.run_peer(mode, expect=False))
        self.assertNotIn("quit", self.run_peer("duplicate-ack", expect=False))


if __name__ == "__main__":
    unittest.main()
