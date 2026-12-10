from __future__ import annotations

import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))
import nw12a_delivery_guard as guard
import nw12a_verdict as verdict
import wait_oracle as wait


def _plan(delivery="examples"):
    return {"id": "a"*64, "event": "pull_request", "revision": "b"*40, "tree": "c"*40,
            "delivery": delivery, "nw12a_side_proof": {"role": "nw12a_side_proof.v1", "pr": 47,
            "required": True, "delivery": delivery, "head": "d"*40}}


def _producer(plan, *, attempt=2, terminal=None):
    return {"id": 283, "name": "windows-native-proofs", "run_id": 25, "run_attempt": attempt,
            "status": "in_progress" if terminal is None else "completed", "conclusion": terminal,
            "steps": [{"name": f"Ready generated {plan['id']} 71 " + "e"*64, "conclusion": "success"},
                      {"name": "Record exact-source completion", "status": "completed", "conclusion": "success"}]}


def _run_wait(tmp_path, monkeypatch, plan, cases):
    calls = []
    output = tmp_path / "outputs"
    monkeypatch.setattr(sys, "argv", ["wait_oracle.py", "generated"])
    for k,v in {"PLAN": json.dumps(plan),"GITHUB_REPOSITORY": "Bateriusz/nodewerk",
                "GITHUB_RUN_ID": "25","GITHUB_RUN_ATTEMPT":"2","GH_TOKEN":"inert","GITHUB_OUTPUT":str(output)}.items():
        monkeypatch.setenv(k,v)
    class FakeApi:
        def __init__(self, _repo, _token, end):
            assert 2699 < end - wait.time.monotonic() <= 2700
            self.cases = iter(cases)
        def jobs(self, run, attempt):
            assert (run, attempt) == (25, 2)
            calls.append("poll")
            assert not output.exists()
            return next(self.cases)
        def get(self, path, *, allow_missing):
            assert path in {"/actions/artifacts/71", "/actions/artifacts/72"} and allow_missing
            return {"id": int(path.rsplit("/", 1)[1]), "workflow_run": {"id": 25}, "expired": False, "digest": "sha256:" + "f"*64,
                    "name": f"nw01-runtime-smoke-inputs-2-{plan['id']}-" + "e"*64}
        def pause(self, seconds):
            assert 0 < seconds <= 63
    monkeypatch.setattr(wait, "Api", FakeApi)
    return calls, output


def test_exact_explicit_side_waiter_emits_only_terminal_same_attempt_receipt(tmp_path, monkeypatch):
    plan = _plan()
    calls, output = _run_wait(tmp_path, monkeypatch, plan, [[_producer(plan)], [_producer(plan, terminal="success")]])
    wait.main()
    rows = dict(line.split("=", 1) for line in output.read_text().splitlines())
    receipt = json.loads(rows["generated_terminal"])
    assert calls == ["poll", "poll"] and rows["generated_id"] == "71"
    assert receipt == wait.validate_nw12a_terminal_receipt(receipt, plan=plan, run_id=25, attempt=2,
                                                              generated_id=71, digest="e"*64)
    for bad in (dict(receipt, attempt=1), dict(receipt, generated_id=72), dict(receipt, run=True),
                dict(receipt, plan="9"*64), dict(receipt, producer_job=True)):
        with pytest.raises(ValueError, match="stale or mismatched"):
            wait.validate_nw12a_terminal_receipt(bad, plan=plan, run_id=25, attempt=2,
                                                 generated_id=71, digest="e"*64)


def test_late_producer_failure_cancel_old_success_wrong_receipt_and_missing_authority_emit_no_positive(tmp_path, monkeypatch):
    plan = _plan()
    success = _producer(plan, terminal="success")
    swapped = {**success, "steps": [{**success["steps"][0], "name": "Ready generated foreign"}, success["steps"][1]]}
    no_completion = {**success, "steps": success["steps"][:1]}
    replacement = {**success, "steps": [{**success["steps"][0], "name":
                   success["steps"][0]["name"].replace(" 71 ", " 72 ")}, success["steps"][1]]}
    for finish in (_producer(plan, terminal="failure"), _producer(plan, terminal="cancelled"),
                   _producer(plan, terminal="success", attempt=1), swapped, no_completion, replacement):
        _, output = _run_wait(tmp_path, monkeypatch, plan, [[_producer(plan)], [finish]])
        # A terminal owner without the matching Ready becomes missing after the existing
        # readiness tolerance, not an accepted old or placeholder receipt.
        if finish is swapped:
            with pytest.raises(ValueError, match="differs"):
                wait.nw12a_terminal_receipt([finish], {"id":"71", "digest":"e"*64},
                                             plan=plan, run_id=25, attempt=2)
        else:
            message = "replace the first authenticated" if finish is replacement else None
            with pytest.raises(ValueError, match=message):
                wait.main()
        assert not output.exists()


def test_none_and_generic_examples_preserve_early_waiter_without_side_delivery(tmp_path, monkeypatch):
    for plan in (_plan("none"), {k:v for k,v in _plan().items() if k != "nw12a_side_proof"}):
        calls, output = _run_wait(tmp_path, monkeypatch, plan, [[_producer(plan)]])
        wait.main()
        assert calls == ["poll"] and "generated_id=71" in output.read_text()
        assert "generated_terminal" not in output.read_text()
        output.unlink()
        with pytest.raises(ValueError, match="unscoped"):
            wait.validate_nw12a_terminal_receipt({}, plan=plan, run_id=25, attempt=2, generated_id=71, digest="e"*64)


def test_exact_incumbent_peer_rejects_failure_skip_missing_call_and_expected_failure(monkeypatch):
    for node in (guard.NW05, guard.NW09):
        for fault in ("fail", "skip", "missing", "xfail", None):
            def local_pytest(args, *, plugins):
                assert args[0] == node
                for phase in ("setup", "call", "teardown"):
                    if phase == "call" and fault == "missing":
                        continue
                    outcome = {"fail":"failed", "skip":"skipped"}.get(fault,"passed") if phase == "call" else "passed"
                    event = SimpleNamespace(when=phase,nodeid=node,outcome=outcome)
                    if phase == "call" and fault == "xfail":
                        event.wasxfail = "known problem"
                    plugins[0].pytest_runtest_logreport(event)
                return pytest.ExitCode.TESTS_FAILED if fault == "fail" else pytest.ExitCode.OK
            monkeypatch.setattr(pytest, "main", local_pytest)
            if fault:
                with pytest.raises(ValueError, match="did not actually pass"):
                    guard.require_native_test(node)
            else:
                guard.require_native_test(node)


def test_incumbent_peers_run_exact_transfer_and_stop_before_side_on_every_failed_command(tmp_path):
    (tmp_path / "nw05").mkdir()
    (tmp_path / "nw09").mkdir()
    (tmp_path / "nw09/stateful.exe").write_bytes(b"synthetic; not executed")
    for failed in (1, 2, 3, 0):
        commands = []
        def run(args, *, check, env=None):
            assert check
            commands.append((args,env))
            if len(commands) == failed:
                raise subprocess.CalledProcessError(1,args)
        if failed:
            with pytest.raises(subprocess.CalledProcessError):
                guard.run_peers(tmp_path, run=run)
            assert len(commands) == failed
        else:
            guard.run_peers(tmp_path, run=run)
            assert len(commands) == 3
        assert commands[0][0][-1] == guard.NW05
        assert commands[0][1]["NW05_RUNTIME_BUNDLE_INPUT"] == str(tmp_path / "nw05")
        if len(commands) > 1:
            assert commands[1][0][-1] == guard.NW09
            assert commands[1][1]["NW09_REAL_PLAYER_RUNTIME_INPUT"] == str(tmp_path / "nw09/stateful.exe")
        if len(commands) > 2:
            assert commands[2][0][-1] == "--smoke-only"


def test_independent_side_verdict_rejects_each_premature_upload_and_unpassed_peer():
    stamp = lambda n: f"2026-12-10T18:24:{n:02d}Z"
    steps = [{"number": 2, "name": "Require actual NW-05 and NW-09 peer runtime passes for NW12A side delivery",
              "conclusion":"success", "completed_at":stamp(3)},
             {"number": 3, "name": "Smoke-test exact NW12A release and chapters and capture its same-package preview",
              "conclusion":"success", "completed_at":stamp(8)}]
    steps += [{"number": 8+i, "name": verdict.UPLOADS[role], "conclusion":"success"}
              for i,role in enumerate(("release","preview"))]
    jobs = [{"name":"generated-runtime", "run_id":25, "run_attempt":2, "steps":steps}]
    producer = {"completed_at":stamp(2)}
    runtime = (80,"b"*64,stamp(8),stamp(9))
    side = {"release":(84,"c"*64,stamp(10),stamp(12)), "preview":(85,"d"*64,stamp(13),stamp(15))}
    def verify():
        verdict._side_publication_order(jobs, producer=producer, run=25, attempt=2,
                                        runtime_marker=runtime, side=side)
    verify()
    for failure in ("skipped", "failure", "cancelled"):
        steps[0]["conclusion"] = failure
        with pytest.raises(ValueError, match="real peers"):
            verify()
    steps[0]["conclusion"] = "success"
    for role in ("release","preview"):
        original = side[role]
        side[role] = (original[0], original[1], stamp(8), original[3])
        with pytest.raises(ValueError, match="preceded"):
            verify()
        side[role] = original
    producer["completed_at"] = stamp(11)
    with pytest.raises(ValueError, match="preceded"):
        verify()
