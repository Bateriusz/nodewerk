"""Private offline controls; no hosted dispatch and historical != current evidence."""
from copy import deepcopy
import hashlib
from pathlib import Path
import re
import struct
import subprocess
import sys
import time
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.ci import start004_full_archive as ar
from tools.ci import start004_full_bunt as bunt
from tools.ci import start004_full_pilot as worker
from tools.ci import start004_full_replay as full

SCOPE = dict(repository=worker.REPO, repository_id=worker.REPO_ID, ref=worker.REF, pr=219,
             head="f653ed2e4ce1d8b3625e37d53ca261ee276ae9d7",
             base="a875904884f52fc455e301bd6efb0287c161e6c7",
             merge="7276733bc75d3098f389c5343d05ac121d16ade5",
             tree="add3334faa6242a177a7cf66fa220a35731547dd",
             run="123", attempt="1", actor="Bateriusz", caller_blob="a"*40, worker_blob="b"*40)
STAGES = {name: {"state": "completed", "duration_ms": 1} for name in worker.STAGES[:3]}
FIXTURE = ROOT / "tests/fixtures/ci/start004-full-pilot.yml"
FIRST = "linked/first-linked.rgba32f"


def fixtures():
    attempt = dict(id=123, run_attempt=1, event="workflow_dispatch", head_sha=SCOPE["head"],
                   head_branch=worker.REF.removeprefix("refs/heads/"), path=worker.WORKFLOW,
                   display_title=worker.expected_run_name(SCOPE), actor={"login": "Bateriusz"},
                   triggering_actor={"login": "Bateriusz"}, repository={"id": worker.REPO_ID},
                   head_repository={"id": worker.REPO_ID}, status="in_progress", conclusion=None,
                   referenced_workflows=[dict(path=f"{worker.REPO}/{worker.WORKER}@{SCOPE['head']}",
                                              ref=worker.REF, sha=SCOPE["head"])])
    job = dict(run_id=123, run_attempt=1, head_sha=SCOPE["head"])
    jobs = {"total_count": 2, "jobs": [
        dict(job, id=1, status="completed", conclusion="success", name=worker.PRODUCER_JOB),
        dict(job, id=2, status="in_progress", conclusion=None, name=worker.RECEIVER_JOB)]}
    origin = {"repo": {"id": worker.REPO_ID}}
    pr = dict(number=219, state="open", draft=True, mergeable=True, merge_commit_sha=SCOPE["merge"],
              head=dict(origin, sha=SCOPE["head"], ref=worker.REF.removeprefix("refs/heads/")),
              base=dict(origin, sha=SCOPE["base"], ref="main"))
    return attempt, jobs, pr, {"object": {"sha": SCOPE["base"]}}


def test_only_isolated_fixture_and_unchanged_reviewed_workflows():
    for path in (worker.WORKFLOW, ".github/workflows/ci.yml",
                 ".github/workflows/start004-small-preview.yml", ".github/workflows/artifact-delivery.yml"):
        before = subprocess.check_output(["git", "show", f"{SCOPE['head']}:{path}"], cwd=ROOT)
        assert before == (ROOT/path).read_bytes()
    assert not (ROOT/worker.WORKER).exists()
    fixture = FIXTURE.read_text()
    assert fixture.count("persist-credentials: false") == fixture.count("fetch-depth: 0") == 2
    assert "workflow_dispatch:" not in fixture
    assert fixture.index("getWorkflowRunAttempt") < fixture.index("actions/checkout")
    assert fixture.index("scope: ${{ steps.check.outputs.scope }}") < fixture.index("actions/checkout")
    assert fixture.index("stock full Bunt") < fixture.index("stock start004 with same-host")
    assert fixture.index("FULL_SETUP_STARTED") < fixture.index("actions/checkout")


def test_actual_cli_rejects_non_dispatch(monkeypatch):
    monkeypatch.setenv("NW_START004_FULL_SCOPE", ar.canonical(SCOPE).decode())
    proc = subprocess.run([sys.executable, "-B", "-m", "tools.ci.start004_full_pilot", "verify"],
                          cwd=ROOT, capture_output=True, timeout=15)
    assert proc.returncode == 1
    assert b"start004 full pilot refused:" in proc.stderr


@pytest.mark.parametrize("role,value", [("attempt", "2"), ("actor", "other"), ("repository_id", True),
                                        ("profile", "small"), ("ref", "refs/heads/main")])
def test_closed_scope(role, value):
    assert worker.parse_scope(ar.canonical(SCOPE)) == SCOPE
    with pytest.raises(ValueError):
        worker.parse_scope(ar.canonical(dict(SCOPE, **{role: value})))


@pytest.mark.parametrize("mutation", ["moved-base", "ready", "rerun", "missing-link", "wrong-worker",
                                      "branch-suffix", "wrong-ref", "duplicate", "too-many", "cancelled", "mixed-prior-jobs", "wrong-job-conclusion"])
def test_provider_requires_current_exact_attempt_and_two_expected_jobs(mutation):
    original = fixtures()
    assert worker.admitted_attempt(SCOPE, original, "success") == (1, 2)
    a, j, p, m = deepcopy(original)
    if mutation == "moved-base":
        m["object"]["sha"] = "9" * 40
    elif mutation == "ready":
        p["draft"] = False
    elif mutation == "rerun":
        a["run_attempt"] = 2
    elif mutation == "missing-link":
        del a["referenced_workflows"]
    elif mutation == "wrong-worker":
        a["referenced_workflows"][0]["sha"] = SCOPE["base"]
    elif mutation == "branch-suffix":
        a["referenced_workflows"][0]["path"] = f"{worker.REPO}/{worker.WORKER}@{worker.REF}"
    elif mutation == "wrong-ref":
        a["referenced_workflows"][0]["ref"] = "refs/heads/main"
    elif mutation == "duplicate":
        j["jobs"].append(j["jobs"][0])
        j["total_count"] += 1
    elif mutation == "too-many":
        j["total_count"] += 1
    elif mutation == "cancelled":
        a["status"] = "completed"
        a["conclusion"] = "cancelled"
    elif mutation == "mixed-prior-jobs":
        j["jobs"][0]["run_attempt"] = 2
    elif mutation == "wrong-job-conclusion":
        j["jobs"][0]["conclusion"] = "failure"
    with pytest.raises(ValueError):
        worker.admitted_attempt(SCOPE, (a, j, p, m), "success")


def test_archive_bounds_wrong_roles_and_duplicate_path(tmp_path):
    payload = tmp_path/"p"
    payload.mkdir()
    (payload/"metadata.json").write_text("{}")
    archive, out = tmp_path/"a.zip", tmp_path/"out"
    ar.seal(payload, archive, "bunt", scope=SCOPE, stages=STAGES, first_failure=None)
    good = ar.unpack(archive, out, "bunt", SCOPE, raw_names=set())
    assert good["members"]["metadata.json"] == dict(size=2, sha256=hashlib.sha256(b"{}").hexdigest())
    with pytest.raises(ValueError, match="raw evidence member names"):
        ar.unpack(archive, tmp_path/"missing_role", "bunt", SCOPE,
                  raw_names={"source-captures/tick_0.rgba32f"})
    malformed = tmp_path/"collision.zip"
    with ZipFile(malformed, "x", ZIP_DEFLATED) as z:
        z.writestr("a/metadata.json", "{}")
        z.writestr("A/Metadata.json", "{}")
    with pytest.raises(ValueError, match="name/type"):
        ar.unpack(malformed, tmp_path/"collision", "bunt", SCOPE, raw_names=set())


def test_detect_inflate_past_forged_decoded_size(tmp_path):
    payload = tmp_path/"p"
    payload.mkdir()
    (payload/"minor").write_bytes(b"X"*(2*ar.MIB))
    archive = tmp_path/"a.zip"
    ar.seal(payload, archive, "bunt", scope=SCOPE, stages=STAGES, first_failure=None)
    data = bytearray(archive.read_bytes())
    # Attacker's metadata for minor consistently declares one byte. Its real
    # deflate stream expands to 2 MiB. The receiving CLI must not let ZipExtFile
    # hide extra output by stopping at central declared length.
    struct.pack_into("<L", data, 22, 1)
    central = data.index(b"PK\x01\x02")
    struct.pack_into("<L", data, central+24, 1)
    # Adjust the manifest so the receiver reaches its independent inflater.
    with ZipFile(archive) as z:
        note = z.read(ar.MANIFEST)
    # Safer direct unit access to same receiver parser used by unpack.
    assert b'"size":2097152' in note
    attack = tmp_path/"attack.zip"
    attack.write_bytes(data)
    from io import BytesIO

    with ar.bounded_zip(attack, 512) as z:
        with pytest.raises(ValueError, match="actual decoded extent"):
            ar.decode_member(z, z.getinfo("minor"), BytesIO(), 1)


def test_failed_two_archive_match_cannot_qualify_and_retains_first_fhd(tmp_path):
    b, start = tmp_path/"b", tmp_path/"s"
    b.mkdir()
    start.mkdir()
    (start/"linked").mkdir()
    first = start/FIRST
    with first.open("wb") as stream:
        stream.truncate(ar.FHD)
    latter = "linked/tick_261812.rgba32f"
    (start/latter).write_bytes(b"not the first")
    observed = {"setup": STAGES["setup"], "bunt": STAGES["bunt"],
                "start004": {"state": "stopped", "duration_ms": None}}
    failure = dict(stage="start004", kind="stock-nonzero")
    for role, src in (("bunt", b), ("start004", start)):
        ar.seal(src, tmp_path/(role+".zip"), role, scope=SCOPE, stages=observed,
                first_failure=failure, priority=(FIRST,))
    result = worker.receive(SCOPE, tmp_path, "failure")
    assert result == {"outcome": "stopped", "first_failure": failure}
    assert (tmp_path/"start004-decoded"/FIRST).stat().st_size == ar.FHD > ar.FAILURE_METADATA
    assert not (tmp_path/"start004-decoded"/latter).exists()
    (tmp_path/"bunt-decoded").rename(tmp_path/"bunt-check")
    (tmp_path/"start004-decoded").rename(tmp_path/"start004-check")
    with pytest.raises(ValueError, match="stopped"):
        worker.receive(SCOPE, tmp_path, "success")


def test_role_inventory_and_stock_limits():
    assert len(bunt.raw_inventory()) == 30
    frames = full.raw_extents()
    assert len(frames) == 23
    assert frames["linked", 0][0] == FIRST
    assert frames["linked", 6][0] == "linked/tick_261812.rgba32f"
    assert worker.STOCK.WORK_SECONDS == 360 and worker.STOCK.FENCE_MS == 5000
    assert worker.CAP["start004"] == 360+30 and worker.CAP["bunt"] == worker.STOCK.host.COMMAND_SECONDS == 1500
    assert re.search(r"^\s*timeout-minutes: 60$", FIXTURE.read_text(), re.M)


def test_freshness_provider_metadata(tmp_path):
    now = time.time()
    from datetime import datetime, timedelta, timezone

    current = datetime.fromtimestamp(now, timezone.utc)
    fmt = lambda value: value.strftime("%Y-%m-%dT%H:%M:%SZ")
    digit = "a"*64
    meta = dict(id=42, name="bunt-start004-full-pilot-123-1", expired=False, digest="sha256:"+digit,
                size_in_bytes=345, created_at=fmt(current), expires_at=fmt(current+timedelta(days=7)),
                workflow_run=dict(id=123, head_sha=SCOPE["head"], repository_id=worker.REPO_ID,
                                  head_repository_id=worker.REPO_ID))
    worker.artifact_authority(SCOPE, "bunt", meta, 42, digit, now=now)
    for k, v in (("name", "older"), ("expired", True), ("size_in_bytes", ar.ENVELOPES["bunt"].wire+1),
                 ("expires_at", fmt(current+timedelta(minutes=59)))):
        with pytest.raises(ValueError):
            worker.artifact_authority(SCOPE, "bunt", dict(meta, **{k: v}), 42, digit, now=now)


def test_fixture_authorizer_uses_exact_mock_provider_contract():
    import json
    import shutil
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is needed to exercise actual fixture authorizer")
    source = FIXTURE.read_text().split("        script: |\n", 1)[1].split("\n\n  produce:", 1)[0]
    source = "\n".join(line[10:] for line in source.splitlines())
    script = f"""
    const scope = {json.dumps(SCOPE)};
    const script = {json.dumps(source)};
    const [attemptResult, _, pr, main] = {json.dumps(fixtures())};
    const run = async (changed) => {{
      const context = {{
        eventName: 'workflow_dispatch', actor: scope.actor, ref: scope.ref, sha: scope.head,
        runId: Number(scope.run), repo: {{owner:'Bateriusz', repo:'nodewerk'}},
        payload: {{repository: {{id: scope.repository_id, full_name: scope.repository}}, inputs: {{
          profile: '{worker.PROFILE}', pr: '219', source: scope.head, full_base: scope.base,
          full_merge: scope.merge, full_tree: scope.tree, qualified_run: '',
          preview_base: '', preview_merge: '', preview_tree: '', ...changed
        }}}}
      }};
      Object.assign(process.env, {{PR_NUMBER:'219', CANDIDATE_HEAD:scope.head, BASE_SHA:scope.base,
        MERGE_SHA:scope.merge, TREE_SHA:scope.tree, LEGACY:'', TRIGGERING_ACTOR:scope.actor,
        GITHUB_WORKFLOW_REF:scope.repository+'/{worker.WORKFLOW}@'+scope.ref,
        GITHUB_WORKFLOW_SHA:scope.head, GITHUB_RUN_ATTEMPT:'1'}});
      const result = {{}};
      const core = {{setOutput:(name,value) => result[name] = value}};
      const github = {{rest: {{
        pulls:{{get: async () => ({{data: pr}})}},
        git:{{
          getRef: async () => ({{data: {{object: {{...main.object, type:'commit'}}}}}}),
          getCommit: async (q) => ({{data: {{sha:q.commit_sha, tree:{{sha:scope.tree}},
              parents:q.commit_sha === scope.merge ? [{{sha:scope.base}}, {{sha:scope.head}}] : []}}}})
        }},
        repos:{{getContent: async (args) => ({{data:{{path:args.path, type:'file',
          sha:args.path === '{worker.WORKFLOW}' ? scope.caller_blob : scope.worker_blob}}}})}},
        actions:{{getWorkflowRunAttempt: async () => ({{data:attemptResult}})}}
      }}}};
      await new (Object.getPrototypeOf(async function () {{}}).constructor)('github','context','core',script)(github,context,core);
      return result;
    }};
    (async () => {{
      console.log(JSON.stringify(await run({{}})));
      try {{ await run({{preview_merge:scope.merge}}); process.exitCode = 2; }}
      catch (error) {{ if (!/Unapproved/.test(error.message)) throw error; }}
      attemptResult.referenced_workflows[0].path = scope.repository + '/{worker.WORKER}@' + scope.ref;
      try {{ await run({{}}); process.exitCode = 4; }}
      catch (error) {{ if (!/Unbound/.test(error.message)) throw error; }}
    }})().catch(err => {{ console.error(err); process.exitCode = 3; }});
    """
    child = subprocess.run([node, "-e", script], capture_output=True, timeout=15, check=True)
    found = json.loads(child.stdout)
    assert found["merge"] == SCOPE["merge"]
    assert worker.parse_scope(found["scope"]) == SCOPE



def test_receiving_entry_does_not_seal_if_provider_context_drifts(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "enough", lambda *args: None)
    monkeypatch.setattr(worker, "preflight", lambda *args: None)
    monkeypatch.setattr(worker, "provider_download", lambda *args: ((1, 2), {}))
    monkeypatch.setattr(worker, "receive", lambda *args: {"outcome": "verified-provider-content-only"})
    monkeypatch.setattr(worker, "provider_context", lambda *args: (1, 3))
    monkeypatch.setenv("FULL_PRODUCER_RESULT", "success")
    monkeypatch.setenv("FULL_PUBLICATION_MS", "450000")
    monkeypatch.setenv("FULL_RECEIVE_STARTED", str(int(time.time()*1000)))
    area = tmp_path / "receive"
    with pytest.raises(ValueError, match="identity or artifact freshness moved"):
        worker.verify(SCOPE, area)
    assert not (area/"verifier.json").exists()


def test_shared_seal_window_includes_late_second_upload(tmp_path):
    sealed = tmp_path/"sealed"
    sealed.mkdir()
    for owner in ar.ENVELOPES:
        (sealed/(owner+".zip")).touch()
    state = {"scope": SCOPE, "stages": {}, "first_failure": None}
    worker.start_publication(state, tmp_path, 200.)
    assert worker.admit_upload(state, tmp_path, "bunt", clock=lambda: 445.) == 2
    # Setup, first upload and handoff do not renew the second upload.
    assert worker.admit_upload(state, tmp_path, "start004", clock=lambda: 570.) == 1
    with pytest.raises(ValueError, match="too little"):
        worker.admit_upload(state, tmp_path, "start004", clock=lambda: 590.)
    assert worker.finish_upload(state, ("success", "success"), clock=lambda: 649.5) == 449500
    with pytest.raises(ValueError, match="shared seal/upload deadline"):
        worker.finish_upload(state, ("success", "success"), clock=lambda: 650.001)
    with pytest.raises(ValueError, match="did not succeed"):
        worker.finish_upload(state, ("success", "failure"), clock=lambda: 645.)
    assert worker.upload_attestation("450000") == 450000
    with pytest.raises(ValueError, match="late"):
        worker.upload_attestation("450001")


def test_stopped_bunt_independent_witness_keeps_all_confined_raws(tmp_path):
    b, start = tmp_path/"bunt", tmp_path/"start004"
    b.mkdir()
    start.mkdir()
    for name in bunt.raw_inventory():
        file = b/name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(bytes(ar.SMALL))
    (b/"foreign.rgba32f").write_bytes(b"not a stock member")
    ar.write_json(b/"receipt.json", {"phase": "independent-witness", "status": "stopped",
                                   "frames_submitted": 30, "frames_captured": 30})
    observed = {"setup": STAGES["setup"], "bunt": {"state": "stopped", "duration_ms": None}}
    failure = dict(stage="bunt", kind="stock-nonzero")
    for role, src in (("bunt", b), ("start004", start)):
        ar.seal(src, tmp_path/(role+".zip"), role, scope=SCOPE, stages=observed,
                first_failure=failure, priority=worker.priority_failure(src))
    assert worker.receive(SCOPE, tmp_path, "failure")["first_failure"] == failure
    decoded = tmp_path/"bunt-decoded"
    assert {p.relative_to(decoded).as_posix() for p in decoded.rglob("*.rgba32f")} == bunt.raw_inventory()
    for role in ar.ENVELOPES:
        (tmp_path/(role+"-decoded")).rename(tmp_path/(role+"-checked"))
    with pytest.raises(ValueError, match="stopped"):
        worker.receive(SCOPE, tmp_path, "success")


def test_replay_checks_dxc_path_on_ordinary_shader_and_dump_commands(tmp_path):
    import json
    from pathlib import PureWindowsPath

    trusted = r"C:\Tools\DXC\dxc.exe"
    windows_output = PureWindowsPath(r"D:\staged")
    reports = {}
    folders = {"direct-role-26", "direct-role-27", "linked-role-54", "linked-role-55",
               *(f"actual-color-spatial-role-{slot}" for slot in range(28, 35)),
               *(f"actual-color-linked-spatial-role-{slot}" for slot in range(56, 63)),
               *(f"{role}-output-role-{slot}{suffix}"
                 for role, slot in (("legacy-color", 28), ("legacy-color-linked", 56))
                 for suffix in ("", "/tree-reference"))}
    for role in full.SOURCES:
        source = windows_output/"source"
        source = source/role/full.stock.MASTER if role.endswith("linked") else source/(role+".nwgraph")
        reports[f"{role}-compile.log"] = [r"C:\Python\python.exe", r"D:\repo\tools\nodewerkc.py",
                                          "compile-package", str(source), fr"D:\staged\{role}.nwp",
                                          "--dxc", trusted.lower(), "--report", fr"D:\staged\{role}-compile.json",
                                          "--cache-dir", r"D:\staged\shader-cache"]
    for folder in folders | {"negative-clock", "negative-whole-period"}:
        reports[f"{folder}/compile.log"] = [trusted, "-T"]
    for folder in folders:
        reports[f"{folder}/dump.txt"] = [trusted, "-dumpbin",
                                           str(windows_output.joinpath(*folder.split("/"), "actual.dxil"))]
    for name, args in reports.items():
        dest = tmp_path/name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(args)+"\n")
    full._bind_dxc_commands(tmp_path, trusted, str(windows_output))
    for name, index in (("direct-compile.log", 6), ("direct-role-26/compile.log", 0),
                        ("direct-role-26/dump.txt", 0)):
        args = reports[name].copy()
        args[index] = r"C:\Other\DXC\dxc.exe"  # same name, everything except the executable path unchanged
        (tmp_path/name).write_text(json.dumps(args)+"\n")
        with pytest.raises(ValueError, match="differs from independently verified Bunt toolchain"):
            full._bind_dxc_commands(tmp_path, trusted, str(windows_output))
        (tmp_path/name).write_text(json.dumps(reports[name])+"\n")

    # Uniform foreign tool substitution must also fail; agreeing on a
    # foreign dxc.exe does not become an independently verified path.
    foreign = r"C:\Other\DXC\dxc.exe"
    for name, args in reports.items():
        replaced = [foreign if item.lower() == trusted.lower() else item for item in args]
        (tmp_path/name).write_text(json.dumps(replaced)+"\n")
    with pytest.raises(ValueError, match="differs from independently verified Bunt toolchain"):
        full._bind_dxc_commands(tmp_path, trusted, str(windows_output))
    for name, args in reports.items():
        (tmp_path/name).write_text(json.dumps(args)+"\n")

    # An identical role suffix under foreign scratch cannot be accepted.
    for folder in ("direct-role-26", "legacy-color-output-role-28/tree-reference",
                   "legacy-color-linked-output-role-56/tree-reference"):
        name = f"{folder}/dump.txt"
        args = reports[name].copy()
        args[-1] = str(PureWindowsPath(r"X:\foreign").joinpath(*folder.split("/"), "actual.dxil"))
        (tmp_path/name).write_text(json.dumps(args)+"\n")
        with pytest.raises(ValueError, match="outside its authenticated exact Windows role path"):
            full._bind_dxc_commands(tmp_path, trusted, str(windows_output))
        (tmp_path/name).write_text(json.dumps(reports[name])+"\n")


def _stock_numeric_wait(stage="frame_wait", target=12, qpc=90, **mutations):
    before = dict(stage=stage, target=target, timeout_ms=5000, qpc=qpc, qpc_known=1,
                  qpc_frequency=10000000, frequency_known=1)
    waited = int(stage == "frame_wait")
    after = dict(stage=stage, target=target, exit=0, timeout_ms=5000, pre=target-waited, pre_known=1,
                 post=target, post_known=1, event_called=waited, event_hr=0, wait_called=waited,
                 wait=0, wait_error=0, qpc_before=qpc, qpc_after=qpc+20, qpc_frequency=10000000, reason=0)
    after.update(mutations)
    encode = lambda label, row: (label + " ".join(f"{k}:{v}" for k, v in row.items()) + "\n").encode()
    return encode("NW_NATIVE_FENCE_BEGIN=", before) + encode("NW_NATIVE_FENCE=", after)


def test_one_exact_successful_frame_wait_with_separate_normal_shutdown():
    setup = b"NW_NATIVE_DRED_SETUP=hr:0x00000000\n"
    first = _stock_numeric_wait(qpc=90)
    second = _stock_numeric_wait(target=13, qpc=111)
    last = _stock_numeric_wait("shutdown_wait", target=14, qpc=135)
    full._check_fence_windows(setup+first+second+last, (len(setup), len(setup+first)))


@pytest.mark.parametrize("mutations", [
    {"post": 2**64-1}, {"reason": "0x887A0005"}, {"qpc_after": 89},
    {"qpc_before": 91}, {"qpc_frequency": 10000001}, {"wait": "0x00000102"},
])
def test_replay_rejects_malformed_or_failed_stock_frame_wait(mutations):
    with pytest.raises(ValueError):
        full._check_fence_windows(_stock_numeric_wait(**mutations), (0,))


def test_later_success_cannot_replace_earlier_failed_frame_wait():
    earlier = _stock_numeric_wait(exit=2, wait="0x00000102")
    latter = _stock_numeric_wait(target=13, qpc=120)
    with pytest.raises(ValueError, match="exactly one"):
        full._check_fence_windows(earlier+latter, (0,))
