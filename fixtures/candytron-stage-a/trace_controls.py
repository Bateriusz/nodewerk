"""Raw trace controls with synthetic captures and no process launches."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "ci"))
from candytron_stage_a import CASES, E_OUTOFMEMORY, Session
from candytron_stage_a_trace import Capture, receive

SESSION = Session("1" * 64, "2" * 64, "3" * 64, "4" * 32,
                  ("5" * 32, "6" * 32, "7" * 32), 90_000)


def records(i):
    c = CASES[i]
    parent = dict(process=hex(i + 10)[2:] * 32, session=SESSION.session_id,
                  token=SESSION.tokens[i])
    rows = [
        dict(parent, event="root_begin", ms=90000 + 45000 * i, id=c.root, bytes=148,
             sha256=c.root_sha256, node=0),
        dict(parent, event="root_end", ms=90001 + 45000 * i, hr=0, object=True),
        dict(parent, event="root_post", ms=90002 + 45000 * i),
        dict(parent, event="pso_begin", ms=90003 + 45000 * i, id=c.shader, root=c.root,
             bytes=c.shader_bytes, sha256=c.shader_sha256, node=0, flags=0, cached=False),
        dict(parent, event="pso_end", ms=90004 + 45000 * i, hr=0, object=True),
        dict(parent, event="pso_post", ms=90005 + 45000 * i),
        dict(parent, event="health", ms=90006 + 45000 * i, removed=0,
             identity_sha256=SESSION.identity_sha256),
    ]
    for index in (0, 2, 3, 5):
        rows[index]["telemetry"] = {name: dict(valid=True, usage=0, limit=10)
                                   for name in ("dxgi_local", "dxgi_nonlocal", "host_commit")}
    return rows


def seal(i, rows, *, retired=True, timeout=False, raw=None):
    if raw is None:
        raw = b"".join(json.dumps(r).encode() + b"\n" for r in rows)
    result = next((41 if r["event"] == "root_end" else 42 for r in rows
                   if r["event"] in ("root_end", "pso_end") and (r["hr"] or not r["object"])), 0)
    return (Capture(records(i)[0]["process"], len(raw), hashlib.sha256(raw).hexdigest(),
                    90000 + 45000 * i, (135000 if timeout else 91000) + 45000 * i, retired, timeout, None if timeout else result),
            raw)


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b = (seal(i, records(i)) for i in range(2))
        self.red = records(2)
        self.red[4].update(hr=E_OUTOFMEMORY, object=False)

    def test_exact_red_classification_on_captured_calls(self):
        got = receive(SESSION, (self.a, self.b, seal(2, self.red)))
        self.assertEqual(got["outcomes"], ("control_pass", "control_pass", "isolated_signature_observed"))
        self.assertEqual(got["first_faults"], (None, None, {"event": "pso_end", "ms": 180004, "hr": E_OUTOFMEMORY, "object": False}))

    def test_first_psodeadline_evidence_retained_during_later_cleanup(self):
        got = receive(SESSION, (self.a, self.b, seal(2, self.red, retired=False, timeout=True)))
        self.assertEqual(got["outcomes"][-1], "timeout")
        self.assertEqual(got["first_faults"][-1]["hr"], E_OUTOFMEMORY)
        self.red[4]["hr"] = 0x80004005
        other = receive(SESSION, (self.a, self.b, seal(2, self.red, retired=False, timeout=True)))
        self.assertEqual(other["outcomes"][-1], "timeout")
        self.assertEqual(other["first_faults"][-1]["hr"], 0x80004005)

    def test_prefix_is_not_a_positive(self):
        got = receive(SESSION, (self.a, self.b, seal(2, self.red[:3])))
        self.assertEqual(got["outcomes"][-1], "incomplete_telemetry")

    def test_foreign_token_process_and_late_event(self):
        for mutation in ({"token": "5" * 32}, {"process": "0" * 32}, {"ms": 225_001}):
            self.red[-1].update(records(2)[-1] | mutation)
            with self.subTest(mutation=mutation):
                got = receive(SESSION, (self.a, self.b, seal(2, self.red)))
                self.assertEqual(got["outcomes"][-1], "invalid_trace")
                self.assertEqual(got["first_faults"][-1]["hr"], E_OUTOFMEMORY)
                control = records(0)
                control[0].update({"token": SESSION.tokens[1]} if "token" in mutation else mutation)
                with self.assertRaises(ValueError):
                    receive(SESSION, (seal(0, control),))

    def test_nonstock_call_parameters(self):
        for mutation in ({"cached": True}, {"node": 1}, {"bytes": 1}, {"flags": False}):
            self.red[3].update(records(2)[3] | mutation)
            with self.subTest(mutation=mutation), self.assertRaisesRegex(ValueError, "call parameters"):
                receive(SESSION, (self.a, self.b, seal(2, self.red)))

    def test_duplicate_and_truncated_stream(self):
        complete = json.dumps(self.red[0]).encode()
        duplicate = complete[:-1] + b', "ms": 180000}\n'
        for raw in (complete, duplicate):
            with self.subTest(raw=raw[-30:]), self.assertRaises(ValueError):
                receive(SESSION, (self.a, self.b, seal(2, (), raw=raw)))

    def test_no_later_case_after_root_failure(self):
        a = records(0)
        a[1].update(hr=E_OUTOFMEMORY, object=False)
        root_only = seal(0, [a[0], a[1], a[2], a[-1]])
        self.assertEqual(receive(SESSION, (root_only,))["first_faults"][0]["event"], "root_end")
        with self.assertRaisesRegex(ValueError, "failed control"):
            receive(SESSION, (root_only, self.b))

    def test_completed_capture_rejects_foreign_exit(self):
        pin, raw = seal(2, self.red)
        got = receive(SESSION, (self.a, self.b, (replace(pin, exit_code=0), raw)))
        self.assertEqual(got["outcomes"][-1], "invalid_trace")
        self.assertEqual(got["first_faults"][-1]["hr"], E_OUTOFMEMORY)

    def test_exact_oom_cannot_qualify_if_any_query_is_unavailable(self):
        for index in (0, 2, 3, 5):
            rows = records(2)
            rows[4].update(hr=E_OUTOFMEMORY, object=False)
            rows[index]["telemetry"]["dxgi_local"] = dict(valid=False, usage=None, limit=None)
            got = receive(SESSION, (self.a, self.b, seal(2, rows)))
            self.assertEqual(got["outcomes"][-1], "incomplete_telemetry")
            self.assertEqual(got["first_faults"][-1]["hr"], E_OUTOFMEMORY)

    def test_authenticated_fault_survives_truncated_or_malformed_tail(self):
        prefix = b"".join(json.dumps(r).encode() + b"\n" for r in self.red[:5])
        for tail in (b'{"event":', b'not-json\n'):
            got = receive(SESSION, (self.a, self.b, seal(2, self.red, raw=prefix + tail)))
            self.assertEqual(got["outcomes"][-1], "invalid_trace")
            self.assertEqual(got["first_faults"][-1],
                             {"event": "pso_end", "ms": 180004, "hr": E_OUTOFMEMORY, "object": False})

    def test_return_is_preserved_if_post_query_stalls(self):
        for index, event in ((1, "root_end"), (4, "pso_end")):
            prefix = [row.copy() for row in self.red[:index + 1]]
            prefix[-1].update(hr=E_OUTOFMEMORY, object=False)
            got = receive(SESSION, (self.a, self.b, seal(2, prefix, retired=False, timeout=True)))
            self.assertEqual(got["outcomes"][-1], "timeout")
            self.assertEqual(got["first_faults"][-1]["event"], event)
            self.assertEqual(got["first_faults"][-1]["hr"], E_OUTOFMEMORY)
