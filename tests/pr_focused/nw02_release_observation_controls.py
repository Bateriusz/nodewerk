"""Disposable R2.1 decision/containment controls, never a Windows receipt."""
from copy import deepcopy
from dataclasses import replace
from email.message import Message
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools" / "ci")]
import product_plan as entry
from pr_focused import nw02_release_observation as shadow

B, H, T = "b" * 40, "a" * 40, "c" * 40
REPO, REF, PR = "Owner/repo", "refs/heads/work/shadow-proof", 389
TOKEN = "fixture-token"


def event():
    return {"repository": {"full_name": REPO}, "ref": REF,
            "inputs": {shadow.PICK: "true", shadow.EXPECTED: json.dumps(
                {"pr": PR, "branch_ref": REF, "head_sha": H, "base_sha": B})}}


def env():
    return {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_RUN_ATTEMPT": "1", "GITHUB_RUN_ID": "97", "GITHUB_REPOSITORY": REPO,
            "GITHUB_REF": REF, "GITHUB_SHA": H,
            "GITHUB_WORKFLOW_REF": f"{REPO}/{shadow.WORKFLOW}@{REF}", "GITHUB_WORKFLOW_SHA": H}


def plan():
    return {"event": "workflow_dispatch", "delivery": "none", "revision": H, "tree": T,
            "id": "1" * 64, "hosted_render_policy": "bounded-v1", "cube_player": False,
            "release_template": True, "section_loft_contract": True, "section_loft_proof": False,
            "nw45_rounded_rect_proof": False, "groups": {"studio": True},
            "jobs": {"windows-production": True, shadow.PROOF_JOB: True}, "release_samples": {}}


def configure(monkeypatch, data=None):
    raw = event() if data is None else data
    for k, v in env().items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(shadow, "_event", lambda: raw)
    return raw


def test_separate_expected_owner_intent_not_checkout_self_comparison():
    actual = env()
    data = event()
    assert shadow.intent_from_event(data, actual) == shadow.Intent(PR, REF, H, B)
    actual["GITHUB_SHA"] = actual["GITHUB_WORKFLOW_SHA"] = "d" * 40
    with pytest.raises(ValueError, match="intent or attempt mismatch"):
        shadow.intent_from_event(data, actual)
    actual = env()
    actual["GITHUB_REF"] = "refs/heads/another"
    actual["GITHUB_WORKFLOW_REF"] = f"{REPO}/{shadow.WORKFLOW}@refs/heads/another"
    with pytest.raises(ValueError, match="intent or attempt mismatch"):
        shadow.intent_from_event(data, actual)


@pytest.mark.parametrize("val", ["0", "2", "01", " 1", "1.0", ""])
def test_dispatch_attempt_must_be_exact_first_even_with_unchanged_input(val):
    actual = env()
    actual["GITHUB_RUN_ATTEMPT"] = val
    with pytest.raises(ValueError, match="intent or attempt mismatch"):
        shadow.intent_from_event(event(), actual)


@pytest.mark.parametrize("key,value", [
    ("GITHUB_EVENT_NAME", "pull_request"),
    ("GITHUB_WORKFLOW_REF", "Owner/repo/.github/workflows/rtx-artifacts.yml@" + REF),
    ("GITHUB_WORKFLOW_SHA", B),
    ("GITHUB_REPOSITORY", "Other/repo"),
])
def test_foreign_event_or_workflow_rejected(key, value):
    actual = env()
    actual[key] = value
    with pytest.raises(ValueError, match="intent or attempt mismatch"):
        shadow.intent_from_event(event(), actual)


@pytest.mark.parametrize("replacement", [
    "", "a" * 513, '{"pr":3,"pr":389}', '{"pr":389}',
    '{"pr":true,"branch_ref":"refs/heads/topic","head_sha":"%s","base_sha":"%s"}' % (H, B),
    '{"pr":389,"branch_ref":"refs/heads/main","head_sha":"%s","base_sha":"%s"}' % (H, B),
])
def test_strict_separate_intent(replacement):
    raw = event()
    raw["inputs"][shadow.EXPECTED] = replacement
    with pytest.raises(ValueError):
        shadow.intent_from_event(raw, env())


def test_no_opt_in_with_explicit_profile_or_timing_override():
    for key, value in (("source", H), ("profile", "film-local"), ("native_build_jobs", "4")):
        raw = event()
        raw["inputs"][key] = value
        with pytest.raises(ValueError, match="default direct CI"):
            shadow.intent_from_event(raw, env())


def test_default_is_silent_and_does_not_authorize_receipts(monkeypatch):
    for raw in ({}, {"inputs": {shadow.PICK: "false", shadow.EXPECTED: ""}}):
        configure(monkeypatch, raw)
        assert shadow._select(plan(), "") is None
        shadow.plan_gate(plan(), "")
        assert shadow.observe_windows(plan(), "", None) is None
        shadow.receive_linux(plan(), "", present=False, claim=None)
        with pytest.raises(ValueError, match="unexpected"):
            shadow.receive_linux(plan(), "", present=True, claim=None)
    raw = event()
    raw["inputs"][shadow.PICK] = False
    with pytest.raises(ValueError, match="without a selected observation"):
        shadow.intent_from_event(raw, env())


def test_real_plan_entry_fails_with_both_roles_skipped_before_output(monkeypatch, tmp_path):
    configure(monkeypatch)
    wrong = plan()
    wrong["jobs"] = {shadow.PROOF_JOB: False, "windows-production": False}
    wrong["section_loft_contract"] = False
    monkeypatch.setenv(shadow.TOKEN, TOKEN)
    out, summary = tmp_path / "output", tmp_path / "summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(entry, "facts", lambda: ("stock",))
    def stock(facts):
        assert facts == ("stock",)
        assert shadow.TOKEN not in os.environ
        return wrong
    monkeypatch.setattr(entry, "observed", stock)
    monkeypatch.setattr(sys, "argv", [str(entry.__file__), "plan"])
    with pytest.raises(ValueError, match="does not select eligible stock plan roles"):
        entry.main()
    assert not out.exists() and not summary.exists()


def test_plan_emits_exact_stock_bytes_after_independent_gate(monkeypatch, tmp_path):
    expected = plan()
    baseline = "plan=" + json.dumps(expected, separators=(",", ":"), ensure_ascii=True) + "\n"
    monkeypatch.setattr(sys, "argv", [str(entry.__file__), "plan"])
    monkeypatch.setattr(entry, "facts", lambda: ("stock",))
    monkeypatch.setattr(entry, "observed", lambda _: deepcopy(expected))
    seen = []
    def admit(phase, p, scratch, we, he, token, request):
        assert not out.exists() and not summary.exists()
        assert p == expected and he > we and token == TOKEN and request == {}
        seen.append(phase)
    monkeypatch.setattr(shadow, "_linux", admit)
    monkeypatch.setattr(shadow, "_make_scratch", lambda: tmp_path.joinpath("scratch"))
    for picked in (False, True):
        raw = event() if picked else {}
        configure(monkeypatch, raw)
        tmp_path.joinpath("scratch").mkdir(exist_ok=True)
        if picked:
            monkeypatch.setenv(shadow.TOKEN, TOKEN)
        out, summary = tmp_path / ("out"+str(picked)), tmp_path / ("summary"+str(picked))
        monkeypatch.setenv("GITHUB_OUTPUT", str(out))
        monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
        entry.main()
        assert out.read_text() == baseline
    assert seen == ["planner"]


class Refs:
    repo = REPO
    def __init__(self):
        self.reads = []
        self.base, self.head, self.pr_base = B, H, B
    def get(self, path):
        self.reads.append(path)
        if path == f"/pulls/{PR}":
            return {"number": PR, "state": "open", "base": {
                "sha": self.pr_base, "ref": "main", "repo": {"full_name": REPO}},
                "head": {"sha": self.head, "ref": REF.removeprefix("refs/heads/"),
                         "repo": {"full_name": REPO}}}
        ref = "refs/" + path.removeprefix("/git/ref/")
        return {"ref": ref, "object": {"type": "commit", "sha": self.base if ref.endswith("/main") else self.head}}


def test_read_back_each_role_and_reject_moved_base_even_if_head_is_unchanged():
    api, intent = Refs(), shadow.Intent(PR, REF, H, B)
    shadow._refs(api, intent, require_pr=True)
    assert api.reads[-1] == f"/pulls/{PR}"
    api.base = "d" * 40
    with pytest.raises(ValueError, match="provider ref moved"):
        shadow._refs(api, intent, require_pr=False)
    api.base, api.pr_base = B, "d" * 40
    with pytest.raises(ValueError, match="PR moved"):
        shadow._refs(api, intent, require_pr=True)
    api.pr_base, api.head = B, "e" * 40
    with pytest.raises(ValueError, match="provider ref moved"):
        shadow._refs(api, intent, require_pr=True)


def test_token_scoped_to_api_owner_not_stock_or_retirement(monkeypatch):
    for name in shadow.NO_CHILD_CREDENTIALS:
        monkeypatch.setenv(name, "parent-secret")
    assert shadow.take_token() == "parent-secret" and shadow.TOKEN not in os.environ
    for token in ("api-token", ""):
        child = shadow._private_env(plan(), {"job": 12}, token)
        assert not (set(child) & (shadow.NO_CHILD_CREDENTIALS - {shadow.TOKEN}))
        assert child.get(shadow.TOKEN, "") == token
        assert token not in child[shadow.REQUEST] if token else "parent-secret" not in child[shadow.REQUEST]


def test_clocks_only_shorten_and_completed_consumer_is_exact_attempt():
    current, mono = time.time(), time.monotonic()
    from datetime import datetime, timezone
    iso = datetime.fromtimestamp(current - 20, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    hard = shadow._started({"started_at": iso}, current, mono)
    assert mono + 1770 < hard < mono + 1780
    with pytest.raises(ValueError):
        shadow._started({"started_at": "2021-01-01T00:00:00Z"}, current, mono)
    orig = shadow.custody.Origin(REPO, 97, 1, "1"*64, H, T, H)
    row = {"name": shadow.PROOF_JOB, "run_id": 97, "run_attempt": 1, "head_sha": H, "id": 13,
           "status": "completed", "conclusion": "success"}
    assert shadow._role([row], orig, shadow.PROOF_JOB, completed=True) is row
    with pytest.raises(ValueError, match="foreign"):
        shadow._role([{**row, "run_attempt": 2}], orig, shadow.PROOF_JOB, completed=True)
    with pytest.raises(ValueError, match="duplicate"):
        shadow._role([row, row], orig, shadow.PROOF_JOB, completed=True)


def test_receipt_requires_retirement_and_exact_independently_reobserved_provider():
    exp = {"mode": shadow.MODE, "custody": {"provider": 1001, "hash": "1"*64}}
    good = {**exp, "retired": True, "timing": {"probe_s": 1., "admit_s": 2., "retire_s": 3., "finish_s": 0.1}}
    shadow._check_complete_claim(good, exp)
    with pytest.raises(ValueError, match="retiring"):
        shadow._check_complete_claim({**good, "retired": False}, exp)
    with pytest.raises(ValueError, match="independently"):
        shadow._check_complete_claim({**good, "custody": {"provider": 3333, "hash": "1"*64}}, exp)
    with pytest.raises(ValueError, match="timings"):
        shadow._check_complete_claim({**good, "timing": {"probe_s": 1., "admit_s": 2.,
                                                     "retire_s": 3., "finish_s": float("inf")}}, exp)


class Response(io.BytesIO):
    code = 200
    headers = Message()


class Scripted:
    def __init__(self, path, *remaining):
        self.trace, self.path, self.remaining = [], path, list(remaining)
    def open(self, request, *, timeout):
        self.trace.append((request.full_url, dict(request.header_items()), timeout))
        result = self.remaining.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def redirect(location):
    headers = Message()
    headers.add_header("Location", location)
    return HTTPError("https://api.github.com/irrelevant", 302, "redirect", headers, io.BytesIO(b""))


@pytest.mark.parametrize("target", [
    "https://api.github.com/tokenless-download?signature=opaque",
    "https://productionresultssa0.blob.core.windows.net/results/bytes?signature=opaque",
])
def test_one_redirect_has_no_credential_or_cookie_even_when_same_origin(target):
    route = "/actions/artifacts/912/zip"
    transport = Scripted(route, redirect(target), Response(b"archive-data"))
    api = shadow._BoundedProvider(REPO, TOKEN, expires=time.monotonic() + 8, opener=transport)
    with api.download(route) as body:
        assert body.read() == b"archive-data"
    first, second = transport.trace
    assert first[0] == "https://api.github.com/repos/Owner/repo" + route
    assert first[1]["Authorization"] == f"Bearer {TOKEN}"
    assert second[0] == target and second[1] == {"User-agent": "nodewerk-nw02-shadow"}


def test_metadata_does_not_follow_even_same_origin_and_second_hop_is_refused():
    target = "https://api.github.com/tokenless-download"
    route = "/actions/artifacts/912"
    transport = Scripted(route, redirect(target))
    api = shadow._BoundedProvider(REPO, TOKEN, expires=time.monotonic() + 8, opener=transport)
    with pytest.raises(HTTPError, match="302"):
        api.get(route)
    assert len(transport.trace) == 1
    route += "/zip"
    transport = Scripted(route, redirect(target), redirect(target + "2"), Response(b"never fetched"))
    api = shadow._BoundedProvider(REPO, TOKEN, expires=time.monotonic() + 8, opener=transport)
    with pytest.raises(HTTPError, match="302"):
        api.download(route)
    assert len(transport.trace) == 2


@pytest.mark.parametrize("target", [
    "http://api.github.com/no", "https://user@api.github.com/no",
    "https://api.github.com:443/no", "https://api.github.com.example/no",
    "https://api.github.com/path#fragment", "/relative/path",
])
def test_foreign_or_noncanonical_storage_hop_is_refused_before_network(target):
    route = "/actions/jobs/912/steps/19/logs"
    transport = Scripted(route, redirect(target))
    api = shadow._BoundedProvider(REPO, TOKEN, expires=time.monotonic() + 8, opener=transport)
    with pytest.raises(ValueError, match="invalid NW-02 shadow storage hop"):
        api.download(route)
    assert len(transport.trace) == 1


def steps(expected):
    return [{"name": label, "number": i, "status": "completed", "conclusion": "success"}
            for i, label in enumerate(expected, 1)]


def proof_fixture():
    partial = {"mode": shadow.MODE, "custody": {"provider": 1001, "hash": "1"*64}}
    claim = {**partial, "retired": True, "timing": {"probe_s": 1., "admit_s": 2., "retire_s": 3., "finish_s": .1}}
    work, done = shadow.product_plan.digest(partial), shadow.product_plan.digest(claim)
    lines = ["RETIRED CI nw02-shadow/admit exit=0 elapsed=2.000s",
             shadow.LOG_MARK + "golden " + work,
             "RETIRED CI nw02-shadow/retire exit=0 elapsed=0.005s",
             shadow.LOG_MARK + "retired " + work, shadow.LOG_MARK + "complete " + done]
    prefix = "2026-12-20T18:24:"
    wire = "".join(f"{prefix}{i:02}.0000000Z {line}\n" for i, line in enumerate(lines))
    marker = shadow.PUBLICATION + f"{done} 456 {'2'*64} {'3'*64}"
    return partial, claim, wire, marker


def test_provider_proof_and_upload_bind_exact_receipt_and_original_artifact():
    partial, claim, wire, marker = proof_fixture()
    job = {"steps": steps([shadow.PROOF_STEP, shadow.PUBLISH_STEP, marker])}
    got = shadow._publication(job, plan(), claim)
    assert got == shadow.Publication(456, "2"*64, "3"*64, "section-loft-bounded-" + H + "-1", 1, 2, 3)
    shadow._log_evidence(wire.encode(), partial, claim)
    with pytest.raises(ValueError, match="publication marker"):
        shadow._publication({"steps": job["steps"][:2]}, plan(), claim)
    with pytest.raises(ValueError, match="publication"):
        shadow._publication(job, plan(), {**claim, "retired": False})
    with pytest.raises(ValueError, match="publication"):
        shadow._publication({"steps": steps([shadow.PROOF_STEP, marker, shadow.PUBLISH_STEP])}, plan(), claim)


@pytest.mark.parametrize("change", ["forged", "crossed", "redacted", "truncated", "timestamp",
                                   "reversed", "duplicate", "untimed"])
def test_stock_or_crossed_or_bad_authoritative_logs_cannot_admit_resealed_claim(change):
    partial, claim, wire, _ = proof_fixture()
    rows = wire.splitlines()
    if change == "forged": rows = ["2026-12-20T18:24:01.000Z PASS bounded closed sections: 6 frames"]
    if change == "crossed": rows[1] = rows[1][:-64] + "9"*64
    if change == "redacted": rows[3] = rows[3][:-64] + "***"
    if change == "truncated": rows.pop()
    if change == "timestamp": rows[3] = rows[3].replace("24:03", "24:00")
    if change == "reversed": rows[2], rows[3] = rows[3], rows[2]
    if change == "duplicate": rows.append(rows[4])
    if change == "untimed": rows[3] = rows[3].split(" ", 1)[1]
    with pytest.raises(ValueError, match="NW-02 shadow provider"):
        shadow._log_evidence(("\n".join(rows) + "\n").encode(), partial, claim)


def test_close_rechecks_role_attempt_producer_seal_and_archive(monkeypatch):
    partial, claim, _, marker_label = proof_fixture()
    origin = shadow.custody.Origin(REPO, 97, 1, "1"*64, H, T, H)
    wanted = shadow.Intent(PR, REF, H, B)
    provider = shadow.custody.Provider(origin, 12, 313, "9"*64, "8"*64, 900)
    proof = {"name": shadow.PROOF_JOB, "run_id": 97, "run_attempt": 1, "head_sha": H,
             "id": 13, "status": "completed", "conclusion": "success",
             "steps": steps([shadow.PROOF_STEP, shadow.PUBLISH_STEP, marker_label])}
    prod = {**proof, "name": shadow.custody.PRODUCER, "id": 12}
    verdict = {**proof, "name": shadow.VERIFIER_JOB, "id": 14, "status": "in_progress", "conclusion": None}
    marker = shadow._publication(proof, plan(), claim)
    api = shadow._BoundedProvider(REPO, TOKEN, expires=time.monotonic() + 60)
    records = {"verdict": verdict, "rows": [prod, proof, verdict], "provider": provider, "size": 20}
    reads = []
    monkeypatch.setattr(shadow, "_provider_origin", lambda *_: reads.append("live-run"))
    monkeypatch.setattr(shadow, "_probe_job", lambda *_:
                        (records["verdict"], records["rows"], time.monotonic() + 50))
    monkeypatch.setattr(shadow, "_provider_from_inventory", lambda *_: records["provider"])
    monkeypatch.setattr(shadow, "_artifact", lambda *_: records["size"])
    monkeypatch.setattr(shadow, "_refs", lambda *_, **kw: reads.append("live-refs"))
    monkeypatch.setattr(shadow, "_checkout", lambda *_: reads.append("tree"))
    def close():
        shadow._near_close(api, origin, wanted, plan(), verdict, (prod, proof), claim, provider,
                           marker, 20, time.monotonic() + 40)
    close()
    assert reads == ["live-run", "live-refs", "tree", "live-run"]
    for k, bad in [
        ("verdict", {**verdict, "id": 199}),
        ("rows", [{**prod, "conclusion": "failure"}, proof, verdict]),
        ("rows", [prod, {**proof, "run_attempt": 2}, verdict]),
        ("provider", shadow.custody.Provider(origin, 12, 314, "9"*64, "8"*64, 900)),
        ("size", 21),
        ("rows", [prod, {**proof, "steps": [{**step, "number": step["number"]+1}
                   for step in proof["steps"]]}, verdict]),
    ]:
        old, records[k] = records[k], bad
        with pytest.raises(ValueError):
            close()
        records[k] = old


def _original_bytes(content, origin):
    receipt = json.dumps({shadow.FIELD: content}, separators=(",", ":"), sort_keys=True).encode()
    files = {"receipt.json": receipt, "capture.json": b"{}"}
    manifest = {"version": 1, "source": origin.source, "tree": origin.tree, "plan": origin.plan,
                "configuration": shadow.product_plan.BOUNDED_LOFT_ROLE, "run": str(origin.run),
                "attempt": "1", "files": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}}
    io_zip = io.BytesIO()
    with ZipFile(io_zip, "w", compression=ZIP_DEFLATED) as z:
        for name, raw in files.items():
            z.writestr(name, raw)
        z.writestr("ci-payload.json", json.dumps(manifest))
    return io_zip.getvalue(), shadow.product_plan.digest(manifest)


def test_archive_is_pinned_by_job_upload_identity_and_original_manifest(monkeypatch):
    partial, claim, _wire, _mark = proof_fixture()
    origin = shadow.custody.Origin(REPO, 97, 1, "1"*64, H, T, H)
    wanted = shadow.Intent(PR, REF, H, B)
    raw, payload = _original_bytes(claim, origin)
    archive = hashlib.sha256(raw).hexdigest()
    marker = shadow.Publication(456, archive, payload, f"section-loft-bounded-{H}-1", 1, 2, 3)
    transport = Scripted(None, redirect("https://api.github.com/immutable-proof"), Response(raw))
    api = shadow._BoundedProvider(REPO, TOKEN, expires=time.monotonic() + 8, opener=transport)
    artifact = {"id": 456, "name": marker.name, "expired": False, "digest": "sha256:"+archive,
                "size_in_bytes": len(raw), "workflow_run": {"id": origin.run,
                "head_sha": H, "head_branch": wanted.branch_ref.removeprefix("refs/heads/")}}
    monkeypatch.setattr(api, "get", lambda path: artifact if path == "/actions/artifacts/456" else {})
    assert shadow._sealed_original(api, origin, wanted, marker, claim, time.monotonic() + 8) == len(raw)
    transport.remaining = [redirect("https://api.github.com/immutable-proof"), Response(raw)]
    altered = {**claim, "custody": {**partial["custody"], "provider": 1002}}
    with pytest.raises(ValueError, match="foreign sealed"):
        shadow._sealed_original(api, origin, wanted, marker, altered, time.monotonic() + 8)
    artifact["workflow_run"]["id"] = 98
    with pytest.raises(ValueError, match="original bounded proof artifact"):
        shadow._sealed_original(api, origin, wanted, marker, claim, time.monotonic() + 8)


@pytest.mark.parametrize("duration", ["...", "1.2.3", ".001", "1.00", "1.0000", "1e2.001"])
def test_elapsed_is_exact_stock_three_fractional_digits(duration):
    partial, claim, wire, _ = proof_fixture()
    changed = wire.replace("elapsed=2.000s", "elapsed=" + duration + "s")
    with pytest.raises(ValueError, match="NW-02 shadow provider marker"):
        shadow._log_evidence(changed.encode(), partial, claim)


def test_log_scope_binds_exact_provider_step_and_never_uses_whole_job():
    partial, claim, wire, publication = proof_fixture()
    step_rows = steps(["prior lifecycle sibling", shadow.PROOF_STEP, shadow.PUBLISH_STEP, publication])
    for step, number in zip(step_rows, (1, 16, 20, 21), strict=True):
        step["number"] = number
    consumer = {"id": 912, "steps": step_rows}
    marker = shadow._publication(consumer, plan(), claim)
    route = "/actions/jobs/912/steps/16/logs"
    transport = Scripted(route, redirect("https://api.github.com/signed-step-bytes"), Response(wire.encode()))
    api = shadow._BoundedProvider(REPO, TOKEN, expires=time.monotonic() + 8, opener=transport)
    for wrong in (True, 1, 15, 20, 21):
        with pytest.raises(ValueError, match="crossed its publication witness"):
            shadow._proof_logs(api, consumer, replace(marker, proof_step=wrong), partial, claim,
                               time.monotonic() + 8)
    with pytest.raises(ValueError, match="invalid NW-02 shadow binary route"):
        api.download("/actions/jobs/912/logs")
    assert transport.trace == []
    shadow._proof_logs(api, consumer, marker, partial, claim, time.monotonic() + 8)
    first, second = transport.trace
    assert first[0] == "https://api.github.com/repos/Owner/repo" + route
    assert first[1]["X-github-api-version"] == "2026-03-10"
    assert first[1]["Authorization"] == f"Bearer {TOKEN}"
    assert second[1] == {"User-agent": "nodewerk-nw02-shadow"}


def test_crossed_duplicate_provider_step_and_step_404_fail_closed():
    partial, claim, _wire, publication = proof_fixture()
    consumer = {"id": 912, "steps": steps([shadow.PROOF_STEP, shadow.PUBLISH_STEP, publication])}
    marker = shadow._publication(consumer, plan(), claim)
    collision = {**consumer, "steps": consumer["steps"] + [{"name": "other stage", "number": 1}]}
    route = "/actions/jobs/912/steps/1/logs"
    missing = HTTPError("https://api.github.com/irrelevant", 404, "missing", Message(), io.BytesIO(b""))
    transport = Scripted(route, missing)
    api = shadow._BoundedProvider(REPO, TOKEN, expires=time.monotonic() + 8, opener=transport)
    with pytest.raises(ValueError, match="duplicate NW-02 shadow provider step number"):
        shadow._proof_logs(api, collision, marker, partial, claim, time.monotonic() + 8)
    assert not transport.trace
    with pytest.raises(ValueError, match="one authorized hop"):
        shadow._proof_logs(api, consumer, marker, partial, claim, time.monotonic() + 8)
    assert len(transport.trace) == 1
    assert transport.trace[0][0].endswith(route)
