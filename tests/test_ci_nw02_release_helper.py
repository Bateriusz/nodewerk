"""NW-02 custody regression controls; no real release binary or network."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import time
from types import SimpleNamespace
import zipfile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from ci import nw02_release_helper as custody
from ci import runner_budget


@pytest.fixture
def inputs():
    origin = custody.Origin("Bateriusz/nodewerk", 20, 2, "c"*64, "a"*40, "b"*40, "d"*40)
    signature = dict(effective=dict(custody.release_inputs.EXPECTED),
                     tools={k: f"{i}" * 64 for i, k in enumerate(custody.TOOLS, 1)})
    binary = bytearray(128)  # PE header-shaped inert bytes; never launched.
    binary[:2] = b"MZ"
    struct.pack_into("<I", binary, 60, 64)
    binary[64:70] = b"PE\0\0\x64\x86"
    binary[88:90] = b"\x0b\x02"
    return origin, signature, bytes(binary)


def bundle(inputs, *, signature=None, variants=None, extra=(), link=False):
    origin, stock, helper = inputs
    signature = stock if signature is None else signature
    files = {path: b"unrelated fixture" for path in custody.release_inputs.MEMBERS}
    files.update({custody.MEMBER: helper, custody.SIGNATURE: json.dumps(signature).encode()})
    files.update(variants or {})
    record = dict(version=1, source=origin.source, tree=origin.tree, plan=origin.plan,
                  configuration=custody.ROLE, files={name: custody._hash(data) for name, data in files.items()})
    files[custody.payload.FILE] = json.dumps(record).encode()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            if link and name == custody.MEMBER:
                info = zipfile.ZipInfo(name)
                info.create_system = 3
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
                z.writestr(info, data)
            else:
                z.writestr(name, data)
        for name, data in extra:
            z.writestr(name, data)
    raw = archive.getvalue()
    provider = custody.Provider(origin, 31, 32, custody._hash(raw),
                                custody.product_plan.digest(record), len(raw))
    return raw, provider


def plan():
    return dict(hosted_render_policy="bounded-v1", section_loft_contract=True,
                groups={"film": True}, jobs={"windows-whole-film-proof": True, custody.PRODUCER: True},
                release_template=True, cube_player=False, delivery="none")


def test_only_selected_current_routes_attempt_admission_and_do_not_fall_back(monkeypatch):
    def fail(*_args, **_kwargs):
        raise ValueError("provider disappeared")

    monkeypatch.setattr(custody, "_owned", fail)
    kw = dict(owner=None, job_end=None, scratch=None)
    with pytest.raises(ValueError, match="disappeared"):
        custody.admit(plan(), current=True, **kw)
    assert custody.admit(plan(), current=False, **kw) is None
    assert custody.admit({**plan(), "jobs": {}}, current=True, **kw) is None
    assert custody.admit({**plan(), "delivery": "film-local"}, current=True, **kw) is None
    assert custody.admit({**plan(), "groups": {"canonical": True}}, current=True, **kw) is None
    assert custody.verify(plan(), None, current=False, **kw) is None
    with pytest.raises(ValueError, match="stock route"):
        custody.verify(plan(), {}, current=False, **kw)
    with pytest.raises(ValueError, match="no consumer receipt"):
        custody.verify(plan(), None, current=True, **kw)


def test_sealed_member_and_profile_do_not_install_or_compare_signal_cache(inputs):
    _, signature, helper = inputs
    signature["effective"]["NW_SIGNAL_LOCAL_UNRELATED"] = "ON"
    raw, provider = bundle(inputs)
    accepted, tools, sha = custody._admitted_bytes(raw, provider, "1"*64)
    assert accepted == helper and sha == custody._hash(helper)
    assert tools == signature["tools"]
    with pytest.raises(ValueError, match="toolchain"):
        custody._admitted_bytes(raw, provider, "6"*64)


@pytest.mark.parametrize("change", ["fast", "capture", "build", "tool", "member", "payload"])
def test_well_formed_archive_cannot_change_sealed_profile_or_selected_member(inputs, change):
    _, original, _ = inputs
    signature = deepcopy(original)
    if change == "fast":
        signature["effective"]["NW_CI_FAST_BUILD"] = "ON"
    elif change == "capture":
        signature["effective"]["NW07_CAPTURE_CONTROLS"] = "ON"
    elif change == "build":
        signature["effective"]["CMAKE_BUILD_TYPE"] = "Debug"
    elif change == "tool":
        signature["tools"]["CMAKE_LINKER"] = "foreign"
    raw, provider = bundle(inputs, signature=signature, variants=(
        {custody.MEMBER: b"not a PE"} if change == "member" else None))
    if change == "payload":
        provider = replace(provider, payload_sha256="7"*64)
    with pytest.raises(ValueError):
        custody._admitted_bytes(raw, provider, "1"*64)


@pytest.mark.parametrize("name", ["../nw_graph_cli.exe", "nw_graph_cli.exe", "extra/other.exe"])
def test_rejects_foreign_or_duplicate_archive_members(inputs, name):
    with pytest.warns(UserWarning, match="Duplicate") if name == custody.MEMBER else _no_warning():
        raw, provider = bundle(inputs, extra=[(name, b"wrong")])
    with pytest.raises(ValueError, match="duplicate"):
        custody._admitted_bytes(raw, provider, "1"*64)


@contextmanager
def _no_warning():
    yield


def test_rejects_link_and_archive_size_tricks(inputs):
    raw, provider = bundle(inputs, link=True)
    with pytest.raises(ValueError, match="unsafe"):
        custody._admitted_bytes(raw, provider, "1"*64)
    with pytest.raises(ValueError, match="provider bytes"):
        custody._read_archive(io.BytesIO(raw[:-1]), provider, end=time.monotonic()+1)
    with pytest.raises(ValueError, match="immutable size"):
        custody._read_archive(io.BytesIO(raw+b"x"), provider, end=time.monotonic()+1)
    modified = bytes([raw[0] ^ 1])+raw[1:]
    with pytest.raises(ValueError, match="provider bytes"):
        custody._read_archive(io.BytesIO(modified), provider, end=time.monotonic()+1)


@pytest.fixture
def api(inputs):
    _, provider = bundle(inputs)
    origin = provider.origin
    job = dict(id=provider.job, run_id=origin.run, run_attempt=origin.attempt, name=custody.PRODUCER,
               head_sha=origin.provider_head, status="completed", conclusion="success",
               steps=[dict(name=f"Ready release-template {origin.plan} {provider.artifact} {provider.payload_sha256}",
                           conclusion="success")])
    artifact = dict(id=provider.artifact, expired=False, digest=f"sha256:{provider.archive_sha256}",
                    name=f"release-template-{origin.attempt}-{origin.plan}-{provider.payload_sha256}",
                    workflow_run=dict(id=origin.run, head_sha=origin.provider_head),
                    size_in_bytes=provider.archive_size)
    now = [0.]
    calls = []

    def jobs(run, attempt):
        calls.append(("jobs", run, attempt))
        return [job]

    def get(path, *, allow_missing):
        calls.append(("artifact", path, allow_missing))
        return artifact

    api = SimpleNamespace(end=30, jobs=jobs, get=get)
    return api, provider, job, artifact, now, calls


def test_uses_exact_owner_marker_and_immutable_artifact_id(api):
    client, provider, _job, _artifact, now, calls = api
    assert custody._provider(client, provider.origin, wait=False, clock=lambda: now[0]) == provider
    assert calls == [("jobs", 20, 2), ("artifact", "/actions/artifacts/32", True)]


@pytest.mark.parametrize("change", ["attempt", "run", "job-sha", "head-sha", "expired",
                                    "artifact-id", "artifact-size", "marker", "failed", "none"])
def test_foreign_stale_failed_or_missing_provider_never_admits(api, change):
    client, provider, job, artifact, now, calls = api
    if change == "attempt":
        job["run_attempt"] -= 1
    elif change == "run":
        job["run_id"] += 1
    elif change == "job-sha":
        job["head_sha"] = "e"*40
    elif change == "head-sha":
        artifact["workflow_run"]["head_sha"] = "e"*40
    elif change == "expired":
        artifact["expired"] = True
    elif change == "artifact-id":
        artifact["id"] += 1
    elif change == "artifact-size":
        artifact["size_in_bytes"] = custody.MAX_ZIP + 1
    elif change == "marker":
        job["steps"] = []
    elif change == "failed":
        job.update(status="completed", conclusion="failure")
    else:
        client.jobs = lambda *_: []
    with pytest.raises(ValueError):
        custody._provider(client, provider.origin, wait=False, clock=lambda: now[0])
    assert len(calls) <= 2


def test_provider_may_publish_early_but_final_verifier_requires_success(api):
    client, provider, job, _, now, _ = api
    job.update(status="in_progress", conclusion=None)
    with pytest.raises(ValueError, match="not ready"):
        custody._provider(client, provider.origin, wait=False, clock=lambda: now[0])
    assert custody._provider(client, provider.origin, wait=True, clock=lambda: now[0]) == provider


def test_late_marker_and_slow_trickle_cannot_reset_absolute_clock(api, inputs):
    client, provider, job, _, now, calls = api
    get = client.get

    def late(*args, **kwargs):
        now[0] = client.end
        return get(*args, **kwargs)

    client.get = late
    with pytest.raises(ValueError, match="late"):
        custody._provider(client, provider.origin, wait=True, clock=lambda: now[0])
    raw, provider = bundle(inputs)
    stream = io.BytesIO(raw)
    now[0] = 0

    class Trickling:
        def read(self, _size):
            now[0] += 1
            return stream.read(1)

    with pytest.raises(ValueError, match="deadline"):
        custody._read_archive(Trickling(), provider, end=3, clock=lambda: now[0])
    assert now[0] == 3


def test_new_independent_provider_receipt_rejects_even_coherent_wrong_helper(inputs):
    raw, provider = bundle(inputs)
    _, _, digest = custody._admitted_bytes(raw, provider, "1"*64)
    expected = custody._claim(provider, digest)
    custody._verify_claim(expected, deepcopy(expected))
    wrong = custody._claim(provider, "8"*64)
    assert custody.product_plan.digest(wrong) != custody.product_plan.digest(expected)
    with pytest.raises(ValueError, match="independently verified provider"):
        custody._verify_claim(expected, wrong)
    with pytest.raises(ValueError, match="independently verified provider"):
        custody._verify_claim(expected, {**expected, "provider": "self-resealed"})


@pytest.mark.parametrize("change", ["sdk", "banner", "cl", "link", "ambient"])
def test_receiver_matches_pinned_tools_without_configuring_a_tree(tmp_path, monkeypatch, change):
    cl, link = (tmp_path / name for name in ("cl.exe", "link.exe"))
    cl.write_bytes(b"cl")
    link.write_bytes(b"link")
    tools = {key: custody._hash(p.read_bytes()) for key, p in zip(custody.TOOLS[1:3], (cl, link))}
    compiler = SimpleNamespace(_active_windows_digest_tools=lambda: None if change == "sdk" else (cl, link),
                               _probe_windows_nw02_banners=lambda *_a, **_kw: change != "banner")
    if change == "cl":
        cl.write_bytes(b"changed")
    if change == "link":
        link.write_bytes(b"changed")
    if change == "ambient":
        monkeypatch.setenv("_CL_", "override")
    with pytest.raises(ValueError):
        custody._active_tools(tools, None, compiler=compiler)


def test_checkout_and_golden_guard_apply_to_exact_private_copy(inputs, tmp_path):
    origin, _, helper = inputs

    def clean(phase, _argv, **_kw):
        return SimpleNamespace(stdout=f"{origin.source}\n{origin.tree}\n", returncode=0)

    custody._checkout(origin, clean)
    with pytest.raises(ValueError, match="dirty"):
        custody._checkout(origin, lambda phase, *a, **kw:
                          clean(phase, *a, **kw) if phase == "checkout" else SimpleNamespace(returncode=1))

    @contextmanager
    def golden(path, root, *, expected_hash, command):
        assert path.parent == root and path.read_bytes() == helper
        assert expected_hash == custody._hash(helper) and command is clean
        yield
        path.write_bytes(b"post-golden mutation")

    compiler = SimpleNamespace(_verified_nw02_executable=golden)
    with pytest.raises(ValueError, match="changed NW-02 private helper"):
        custody._stage(helper, custody._hash(helper), tmp_path / "owned", clean, compiler=compiler)


def _retire_worker(scratch, helper):
    # Invoke the actual worker entry point with inert bytes. Production Windows
    # Job-Object ownership is deliberately not substituted here.
    env = {**os.environ, "NW02_CUSTODY_REQUEST": json.dumps({"helper_sha256": custody._hash(helper)})}
    return subprocess.run([sys.executable, "-I", custody.__file__, "retire", str(scratch),
                           repr(time.monotonic()+8)], env=env, timeout=9, capture_output=True, text=True)


def test_real_worker_retirement_and_expired_owner(inputs, tmp_path):
    _, _, helper = inputs
    scratch = tmp_path.resolve()
    folder = scratch / custody.PRIVATE
    folder.mkdir()
    member = folder / custody.MEMBER
    member.write_bytes(helper)
    work = runner_budget.OwnedBuilds(8, 3, 5, 1)
    with pytest.raises(ValueError):
        custody.retire({"helper_sha256": custody._hash(helper)}, owner=work,
                       job_end=time.monotonic()-1, scratch=scratch)
    assert member.exists()
    result = _retire_worker(scratch, helper)
    assert result.returncode == 0, result.stderr
    assert not folder.exists()


def test_real_worker_refuses_drift_and_preserves_failed_scratch(inputs, tmp_path):
    _, _, helper = inputs
    folder = tmp_path / custody.PRIVATE
    folder.mkdir()
    member = folder / custody.MEMBER
    member.write_bytes(b"not the admitted private helper")
    result = _retire_worker(tmp_path.resolve(), helper)
    assert result.returncode != 0 and "changed NW-02 private helper" in result.stderr
    assert member.exists()


def test_stalled_local_probe_cannot_return_a_result_past_end(tmp_path):
    with pytest.raises(subprocess.TimeoutExpired):
        custody._command(time.monotonic()+0.2)(
            "golden", [sys.executable, "-c", "import time; time.sleep(10)"],
            cwd=tmp_path, timeout=30)


def test_verifier_worker_reobserves_original_and_never_uses_private_helper(inputs, tmp_path, monkeypatch):
    raw, provider = bundle(inputs)
    helper, tools, digest = custody._admitted_bytes(raw, provider, "1"*64)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_JOB", "ci-verdict")
    monkeypatch.setenv("PLAN", json.dumps(plan()))
    monkeypatch.setattr(custody.product_plan, "check", lambda p: None)
    monkeypatch.setattr(custody.Origin, "from_env", lambda p: provider.origin)
    monkeypatch.setattr(custody, "_checkout", lambda *_: None)
    observed = []

    def receive(origin, token, end, *, wait):
        observed.append((origin, wait))
        assert time.monotonic() < end and token == "inert-fixture-token"
        return (helper, tools, digest), provider

    monkeypatch.setattr(custody, "_receive", receive)
    original = custody._claim(provider, digest)
    wrong = {**original, "helper_sha256": "0"*64}
    for claimed, correct in ((original, True), (wrong, False)):
        monkeypatch.setenv("GH_TOKEN", "inert-fixture-token")
        if correct:
            assert custody._worker("verify", tmp_path.resolve(), time.monotonic()+2, claimed) is None
        else:
            with pytest.raises(ValueError, match="independently verified provider"):
                custody._worker("verify", tmp_path.resolve(), time.monotonic()+2, claimed)
    assert observed == [(provider.origin, False)] * 2
    assert not (tmp_path / custody.PRIVATE).exists()


@pytest.mark.parametrize("route,work,expected", [("admit", 150, 124.), ("retire", 150, 124.)])
def test_windows_owned_frame_clamps_job_and_proof_before_start(route, work, expected, monkeypatch, tmp_path):
    owner = runner_budget.OwnedBuilds(50, 20, 40, 20, clock=lambda: 100.)
    seen = []

    def call(self, name, family, args, *, emit, **kwargs):
        seen.append((name, float(args[-1]), self.hard_end))
        if route == "admit":
            emit(b'{"reply":true}')

    monkeypatch.setattr(runner_budget.OwnedBuilds, "call", call)
    if route == "admit":
        assert custody._owned(route, owner, 144., tmp_path, {}, work=work) == {"reply": True}
    else:
        custody._owned(route, owner, 144., tmp_path, {}, work=work)
    assert seen == [(f"nw02-release-helper/{route}", expected, expected+20.)]


@pytest.fixture
def runner_identity(tmp_path, monkeypatch):
    file = tmp_path / "event.json"
    # Observed from the same reference run: synthetic checkout vs job and
    # workflow_run artifact metadata; they are not interchangeable.
    merge = "6c6c43ddaa7430c174562ecfae87f8c89a018708"
    head = "199ac2ff932cdc5cd6d1444911588f5178f32ad6"
    for key, value in {
        "GITHUB_ACTIONS": "true", "GITHUB_EVENT_PATH": str(file),
        "GITHUB_REPOSITORY": "Bateriusz/nodewerk", "GITHUB_RUN_ID": "50380792562",
        "GITHUB_RUN_ATTEMPT": "1", "GITHUB_SHA": merge,
    }.items():
        monkeypatch.setenv(key, value)

    def bind(event, raw, *, planned_source=merge, plan_event=None):
        file.write_text(json.dumps(raw), encoding="utf-8")
        monkeypatch.setenv("GITHUB_EVENT_NAME", event)
        return custody.Origin.from_env({"id": "c"*64, "tree": "b"*40,
                                       "revision": planned_source, "event": plan_event or event})

    return bind, merge, head


def test_pr_metadata_and_sealed_checkout_keep_distinct_authenticated_axes(runner_identity, inputs):
    bind, merge, head = runner_identity
    event = {"action": "ready_for_review", "pull_request": {
        "base": {"sha": "a"*40}, "head": {"sha": head},
    }}
    origin = bind("pull_request", event)
    assert (origin.source, origin.provider_head, origin.tree) == (merge, head, "b"*40)
    _, signature, helper = inputs
    raw, provider = bundle((origin, signature, helper))
    assert custody._admitted_bytes(raw, provider, "1"*64)[0] == helper
    with pytest.raises(ValueError, match="payload identity"):
        custody._admitted_bytes(raw, replace(provider, origin=replace(origin, source=head)), "1"*64)
    with pytest.raises(ValueError, match="foreign event"):
        bind("pull_request", event, planned_source=head)
    event["pull_request"]["head"]["sha"] = merge
    with pytest.raises(ValueError, match="PR head"):
        bind("pull_request", event)


@pytest.mark.parametrize("event", ["push", "schedule", "workflow_dispatch"])
def test_non_pr_provider_and_current_checkout_use_trigger_sha(runner_identity, event):
    bind, merge, pr_head = runner_identity
    origin = bind(event, {"inputs": {}, "pull_request": {"head": {"sha": pr_head}}})
    assert origin.provider_head == origin.source == merge
    with pytest.raises(ValueError, match="foreign event"):
        bind(event, {}, plan_event="pull_request")


def test_explicit_historical_source_is_not_the_current_provider(runner_identity):
    bind, _merge, head = runner_identity
    with pytest.raises(ValueError, match="historical"):
        bind("workflow_dispatch", {"inputs": {"source": head}}, planned_source=head)


@pytest.mark.parametrize("crossed", ["job", "archive"])
def test_pr_provider_metadata_cannot_substitute_synthetic_checkout(api, crossed):
    client, provider, job, artifact, now, _ = api
    # The fixture already carries a distinct source and provider head.
    if crossed == "job":
        job["head_sha"] = provider.origin.source
    else:
        artifact["workflow_run"]["head_sha"] = provider.origin.source
    with pytest.raises(ValueError, match="foreign"):
        custody._provider(client, provider.origin, wait=False, clock=lambda: now[0])
