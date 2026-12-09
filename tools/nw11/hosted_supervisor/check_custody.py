"""Run: python tools/nw11/hosted_supervisor/check_custody.py -v

Inert observations only. This does not start Windows processes, query a device,
arm a real timer or attest to process containment.
"""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

TOOLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS.parent / "tests"))

import custody as c
import test_nw11_stock_child_receipt as fixtures


class CustodyTests(unittest.TestCase):
    def setUp(self):
        f = fixtures.E1Tests()
        f.setUp()
        self.plan = p = f.plan
        self.s = s = c.Session(p.scope, object(), object(), object(), 1000)
        self.events = []
        self.keys = {}
        m, w = s.monitor, s.worker
        first, second = object(), object()

        def add(key, phase, channel, tick, record):
            self.keys[key] = len(self.events)
            self.events.append(c.Event(s, channel, phase, tick, record))

        def acc(key, phase, tick, issued, *active):
            add(key, phase, m, tick, c.Accounting(s.job, issued, len(active), active, True))

        def launch(role, phase, owner, creator, tick, pid, birth, grant, image):
            pair, permit = c.Pair(object(), object(), pid, birth), object()
            add(role + "-spawn", phase, owner, tick,
                c.Spawn(role, creator, pair, grant, image, True, True, True))
            add(role + "-membership", phase, m, tick,
                c.Membership(pair.process, pid, birth, s.job, True, True, True, permit))
            add(role + "-release", phase, owner, tick, c.Release(pair, permit, 1, tick))
            return pair

        add("arm-scout", "scout", m, 0, c.Grant(first))
        add("fresh", "scout", m, 0, c.FreshJob(s.job, True, True, True))
        acc("empty", "scout", 1, 0)
        worker = launch("worker", "scout", m, m, 2, 1, 2, first, "")
        acc("ready", "scout", 2, 1, worker.pid)
        scout = launch("scout", "scout", w, worker.process, 6, 8, 10, first, p.scout_origin.scout_pe_sha256)
        # A fast scout retires in the same tick as its successful resume.
        add("scout-exit", "scout", w, 6, c.Exit(scout.process, 0, 6))
        add("scout-outputs", "scout", w, 7,
            c.ScoutOutput(scout.process, f.scout, fixtures.encode(f.e0), True, True))
        acc("after-scout", "scout", 10, 2, worker.pid)
        add("arm-stock", "stock", m, 999, c.Grant(second))
        add("start", "stock", w, 1000, c.StockStart(second, 1000))
        # Numerical PID reuse with a different process birth and object is legal.
        player = launch("stock", "stock", w, worker.process, 1001, f.child.pid,
                        f.child.created_filetime, second, p.arm.pe_sha256)
        add("stock-exit", "stock", w, 2201, c.Exit(player.process, 0, 2200))
        add("stock-outputs", "stock", w, 2203,
            c.StockOutput(player.process, f.child, f.stdout, f.stderr, fixtures.encode(f.raw), True, True))
        add("worker-exit", "stock", m, 2204, c.Exit(worker.process, 0, 2204))
        acc("empty-final", "stock", 2205, 3)
        add("seal", "stock", m, 2206, c.Seal())

    def changed(self, key, *, event=None, **record):
        events = list(self.events)
        i = self.keys[key]
        old = events[i]
        events[i] = replace(old, **event) if event else replace(old, record=replace(old.record, **record))
        return events

    def rejected(self, events, reason="", cleanup=None):
        answer = c.evaluate(self.plan, self.s, tuple(events))
        self.assertEqual(answer.outcome, "REJECTED")
        self.assertIn(reason, answer.stage)
        if cleanup:
            self.assertEqual(answer.cleanup, cleanup)

    def test_scoped_mesh_track_immediate_scout_and_delayed_stock_notification(self):
        self.assertEqual(c.evaluate(self.plan, self.s, tuple(self.events)),
                         c.Result("PORTABLE_N2_CONSISTENT", "sealed", "verified"))

    def test_release_before_membership_and_post_exit_proofs_are_not_retroactive(self):
        for role in ("worker", "scout", "stock"):
            i, j = self.keys[role + "-membership"], self.keys[role + "-release"]
            for after in (j, self.keys[role + "-exit"]):
                with self.subTest(role=role, after=after):
                    row = self.events.copy()
                    member = row.pop(i)
                    row.insert(after, member)
                    self.rejected(row, "Membership")
            for changes in (dict(unsignaled=False), dict(query_succeeded=False),
                            dict(member=False), dict(duplicate_of=object()),
                            dict(job=object()), dict(created=12_345)):
                self.rejected(self.changed(role + "-membership", **changes), "membership")

    def test_resume_permit_and_pair_are_one_use(self):
        for role in ("worker", "scout", "stock"):
            k = role + "-release"
            r = self.events[self.keys[k]].record
            for changes in (dict(permit=object()), dict(pair=replace(r.pair)),
                            dict(previous_suspend_count=0), dict(previous_suspend_count=2),
                            dict(previous_suspend_count=True), dict(call_qpc=r.call_qpc - 1)):
                self.rejected(self.changed(k, **changes), "resume")
            self.rejected(self.events[:self.keys[k]] + [self.events[self.keys[k]]] + self.events[self.keys[k]:])
        previous = self.events[self.keys["scout-membership"]].record.permit
        self.rejected(self.changed("stock-membership", permit=previous), "reused")

    def test_grants_scope_time_and_owner(self):
        self.rejected(self.changed("arm-stock", event={"qpc":60000}), "deadline")
        for key in ("fresh", "scout-spawn", "scout-outputs", "stock-spawn",
                    "stock-outputs", "worker-exit", "empty-final", "seal"):
            with self.subTest(key=key):
                self.rejected(self.changed(key, event={"qpc":65000}), "deadline", "unverified")
                self.rejected(self.changed(key, event={"record":c.Timeout(), "channel":self.s.monitor}),
                              "watchdog", "unverified")
        self.rejected(self.changed("stock-membership", event={"channel":self.s.worker}), "channel")
        self.rejected(self.changed("stock-outputs", event={"session":replace(self.s)}), "foreign")
        self.rejected(self.changed("start", event={"phase":"scout"}), "foreign")
        self.rejected(self.changed("start", dispatch_qpc=900), "bracket")
        self.rejected(self.changed("stock-outputs", event={"qpc":1800}), "clock")
        self.rejected(self.events[:-1], "missing")
        self.rejected(self.events + self.events[-1:], "after final seal")

    def test_quiescent_cumulative_and_current_job_are_distinct(self):
        for key, fields in (("after-scout", dict(total=3)), ("empty-final", dict(total=4)),
                            ("empty-final", dict(active=1, pids=(17,))),
                            ("after-scout", dict(pids=(17,))), ("ready", dict(complete=False)),
                            ("empty", dict(job=object())), ("fresh", dict(nonbreakaway=False))):
            self.rejected(self.changed(key, **fields))
        i = self.keys["empty"]
        self.rejected(self.events[:i] + self.events[i+1:], "Accounting")

    def test_witnesses_belong_to_direct_process_and_original_image(self):
        for key, change in (
                ("stock-spawn", dict(image_digest="0"*64)), ("scout-spawn", dict(creator=object())),
                ("stock-spawn", dict(stdio_only=False)), ("scout-spawn", dict(suspended=False)),
                ("worker-spawn", dict(created_in_job=False)), ("stock-exit", dict(code=3)),
                ("stock-exit", dict(process=object())), ("scout-exit", dict(observed_qpc=0)),
                ("scout-outputs", dict(stderr_eof=False)), ("stock-outputs", dict(stdout_eof=False)),
                ("stock-outputs", dict(process=object())), ("scout-outputs", dict(receipt=b"{}"))):
            self.rejected(self.changed(key, **change))
        s = self.events[self.keys["scout-outputs"]].record
        raw = json.loads(s.receipt)
        raw["queries"]["mesh_tier"]["value"] = 0
        raw["outcomes"]["mesh"] = fixtures.ABSENT
        data = fixtures.encode(raw)
        self.rejected(self.changed("scout-outputs", receipt=data, capture=replace(
            s.capture, digest=sha256(data).hexdigest())), "did not qualify")
        other = self.events[self.keys["stock-outputs"]].record.observed
        self.rejected(self.changed("stock-outputs", observed=replace(other, created_filetime=999)), "custody")
        self.rejected(self.changed("stock-outputs", observed=replace(other, finished_qpc_ms=2201)), "bracket")
        self.rejected(self.changed("worker-exit", observed_qpc=1100), "worker retired")

    def test_real_e1_join_cannot_be_substituted_by_digest_only_or_immediate_stock_exit(self):
        self.rejected(self.changed("stock-outputs", report=b"unbound"), "stock/E1.2", "verified")
        o = self.events[self.keys["stock-outputs"]].record
        report = json.loads(o.report)
        report["measurement"]["cpu_submit_samples"] = []
        data = fixtures.encode(report)
        self.rejected(self.changed("stock-outputs", report=data,
                                   observed=replace(o.observed, report_sha256=sha256(data).hexdigest())),
                      "paired samples", "verified")
        # Normal exit and custody still cannot stand in for one measured second.
        events = self.changed("stock-exit", observed_qpc=1001)
        ix = self.keys["stock-outputs"]
        events[ix] = replace(events[ix], record=replace(o, observed=replace(o.observed, finished_qpc_ms=1001)))
        self.rejected(events, "stock/E1.2", "verified")
        # A player suspended for a long time cannot claim measurements from
        # before release merely because they lie inside its overall lifetime.
        events = self.events.copy()
        for key in ("stock-spawn", "stock-membership", "stock-release"):
            ix = self.keys[key]
            events[ix] = replace(events[ix], qpc=1800)
        ix = self.keys["stock-release"]
        events[ix] = replace(events[ix], record=replace(events[ix].record, call_qpc=1800))
        self.rejected(events, "before actual release", "verified")


if __name__ == "__main__":
    unittest.main()
