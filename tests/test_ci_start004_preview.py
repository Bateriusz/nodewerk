"""Preview authority and evidence fixtures. No native process or dispatch."""
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import subprocess
import textwrap

import pytest

from tools.ci import start004_preview as preview
from test_ci_start004_small_contract import frame


ROOT = Path(__file__).resolve().parents[1]
FRONT = ROOT/".github/workflows/qualification-artifacts.yml"
WORKER = ROOT/".github/workflows/start004-small-preview.yml"
SCOPE = {"repository": preview.REPO, "ref": preview.REF, "pr": 219, "run": "42", "attempt": "3",
         "head": "a"*40, "base": "b"*40, "merge": "c"*40, "tree": "d"*40}


def inputs():
    return {"SOURCE": SCOPE["head"], "BASE": SCOPE["base"], "MERGE": SCOPE["merge"],
            "TREE": SCOPE["tree"], "PR": "219", "QUALIFIED_RUN": "", "GITHUB_RUN_ATTEMPT": "3",
            "GITHUB_WORKFLOW_REF": preview.REPO + "/.github/workflows/qualification-artifacts.yml@" + preview.REF}


def guard(change=None):
    parts = preview.REPO.split("/")
    context = {"eventName": "workflow_dispatch", "sha": SCOPE["head"], "ref": preview.REF, "runId": 42,
               "repo": {"owner": parts[0], "repo": parts[1]}, "payload": {"inputs": {"profile": "start004-small-preview"}}}
    pr = {"state": "open", "draft": True, "mergeable": True, "number": 219, "merge_commit_sha": SCOPE["merge"],
          "base": {"ref": "main", "sha": SCOPE["base"], "repo": {"full_name": preview.REPO}},
          "head": {"ref": preview.REF.removeprefix("refs/heads/"), "sha": SCOPE["head"],
                   "repo": {"full_name": preview.REPO}}}
    mock = {"context": context, "env": inputs(), "pr": pr, "main": {"object":{"type":"commit","sha":SCOPE["base"]}},
            "commits": {SCOPE["head"]: {"sha": SCOPE["head"], "tree": {"sha": SCOPE["tree"]}},
                         SCOPE["merge"]: {"sha": SCOPE["merge"], "tree": {"sha": SCOPE["tree"]},
                                          "parents":[{"sha":SCOPE["base"]},{"sha":SCOPE["head"]}]}}}
    if change:
        change(mock)
    script = re.split(r"(?m)^          const repo = ", WORKER.read_text(), maxsplit=1)[1]
    script = textwrap.dedent("          const repo = " + script.split("\n\n  capture:", 1)[0])
    harness = """
const mock=JSON.parse(process.env.MOCK); const context=mock.context;
const github={rest:{pulls:{get:async()=>({data:mock.pr})},git:{
 getRef:async()=>({data:mock.main}),getCommit:async x=>({data:mock.commits[x.commit_sha]})}}};
const core={setOutput:(k,v)=>{if(k==='scope') console.log(v)}};
try {await (async()=>{ SCRIPT })();} catch(e) {console.error(e.message);process.exitCode=1;}
""".replace("SCRIPT", script)
    return subprocess.run(["node", "--input-type=module", "-e", harness], timeout=15, text=True,
                          capture_output=True, env=os.environ | mock["env"] | {"MOCK":json.dumps(mock)})


def test_exact_draft_dispatch_and_stock_route_isolation():
    result = guard()
    assert result.returncode == 0 and json.loads(result.stdout) == SCOPE
    front = FRONT.read_text()
    candidate = front.split("  candidate:",1)[1].split("  historical-redelivery:",1)[0]
    historical = front.split("  historical-redelivery:",1)[1].split("  reject-preview-fields",1)[0]
    assert "inputs.profile != 'start004-small-preview'" in candidate and "inputs.profile != 'start004-small-preview'" in historical
    assert "(inputs.qualified_run == '' && inputs.profile != 'clean-system')" in candidate
    assert "(inputs.qualified_run != '' || inputs.profile == 'clean-system')" in historical
    for job, original in ((candidate, "ci.yml"), (historical, "artifact-delivery.yml")):
        assert f"uses: ./.github/workflows/{original}" in job
        assert all(f"inputs.preview_{k} == ''" in job for k in ("base","tree","merge"))
    worker = WORKER.read_text()
    assert worker.index("Authenticate reviewed preview ref") < worker.index("actions/checkout")
    assert worker.index("Recheck exact tree") < worker.index("./.github/actions/windows-build")
    assert worker.count("persist-credentials: false") == 2 and ": write" not in worker
    assert "start004_projection_native.py" not in worker and "bunt_raster_native.py" not in worker


@pytest.mark.parametrize("wrong", ["legacy", "wrong-pr", "wrong-event", "wrong-profile", "wrong-caller",
                                  "wrong-ref", "fork", "closed", "ready", "stale-head", "stale-main",
                                  "stale-merge", "reverse-parents", "wrong-tree", "head-tree"])
def test_actual_workflow_guard_rejects_wrong_context_and_tree(wrong):
    def mutate(case):
        changes = {
            "legacy": lambda: case["env"].update(QUALIFIED_RUN="42"),
            "wrong-pr": lambda: case["env"].update(PR="218"),
            "wrong-event": lambda: case["context"].update(eventName="pull_request"),
            "wrong-profile": lambda: case["context"]["payload"]["inputs"].update(profile="production"),
            "wrong-caller": lambda: case["env"].update(GITHUB_WORKFLOW_REF="another"),
            "wrong-ref": lambda: case["context"].update(ref="refs/heads/main"),
            "fork": lambda: case["pr"]["head"]["repo"].update(full_name="foreign/nodewerk"),
            "closed": lambda: case["pr"].update(state="closed"),
            "ready": lambda: case["pr"].update(draft=False),
            "stale-head": lambda: case["pr"]["head"].update(sha="f"*40),
            "stale-main": lambda: case["main"]["object"].update(sha="f"*40),
            "stale-merge": lambda: case["pr"].update(merge_commit_sha="f"*40),
            "reverse-parents": lambda: case["commits"][SCOPE["merge"]]["parents"].reverse(),
            "wrong-tree": lambda: case["commits"][SCOPE["merge"]]["tree"].update(sha="f"*40),
            "head-tree": lambda: case["commits"][SCOPE["head"]]["tree"].update(sha="f"*40),
        }
        changes[wrong]()
    result = guard(mutate)
    assert result.returncode and not result.stdout and result.stderr


def synthetic_capture(tmp_path, monkeypatch, *, bad_mutant=None):
    area = tmp_path/"area"
    area.mkdir()
    sources, manifest = preview.small.source_payload({"revision": SCOPE["head"], "tree": SCOPE["tree"]})
    preview.write(area/"sources.json", manifest)
    receipt = preview.initial(SCOPE)
    tools = {n: {"path": "fixture/"+n, "sha256": "1"*64} for n in
             ("cmake.exe","ninja.exe","dxc.exe","clang-cl.exe","lld-link.exe","dxcompiler.dll","dxil.dll")}
    preview.write(area/"bootstrap-provenance.json", {"schema_version":"1","source_commit": SCOPE["head"]})
    preview.write(area/"toolchain.json", {"files":tools, "dxc_banner":"fixture", "windows_sdk_version":"fixture",
                                        "bootstrap_sha256": preview.host.digest(area/"bootstrap-provenance.json")})
    (area/"preview-reader.exe").write_bytes(b"fixture, not a PE")
    for name in preview.ROOT_MEMBERS:
        if not (area/name).exists():
            (area/name).write_bytes(b"fixture, not compiled")
    preview.write(area/"reader-provenance.json", {"format":preview.READER, "scope":SCOPE,
        "observer":"PackagePlayer.readbackPresentedOutput", "reader_sha256":preview.host.digest(area/"preview-reader.exe"),
        "toolchain_sha256":preview.host.digest(area/"toolchain.json"), "fixture_sha256":"3"*64,
        "graph_cli_sha256":"4"*64, "runtime_headers":{n:preview.host.digest(area/n) for n in
            ("compute_fixture_dxil.h", "display_fixture_dxil.h")}})
    receipt.update(status="passed", phase="complete", frames_submitted=3, frames_captured=3,
                   reader_sha256=preview.host.digest(area/"preview-reader.exe"))
    adapter = dict.fromkeys(preview.capture.reader_contract.ADAPTER, 0)
    adapter.update(adapter_is_software=True, driver_version="fixture", windows_build_number=1)
    receipt["adapter"] = adapter
    for role in preview.small.ROLES:
        role_dir = area/role
        role_dir.mkdir()
        (area/(role+".nwgraph")).write_bytes(sources[role])
        (area/(role+".nwp")).write_bytes(role.encode())
        pkg = preview.host.digest(area/(role+".nwp"))
        frame_path = role_dir/f"tick_{preview.small.TICK}.rgba32f"
        frame_path.write_bytes(frame((192,0,0) if role=="neutral-edited" else (0,0,96)))
        stderr = role_dir/"stderr.log"
        stderr.write_bytes(b"")
        journal = preview.capture.wait_observation.CommandJournal(role_dir/"commands.jsonl",role,pkg,preview.ROLE_MAP)
        journal.submit(preview.small.TICK,0); journal.acknowledge(preview.small.TICK); journal.quit("normal")
        stats = dict(adapter, adapter_identity_queried=True, fence_retired=True, package_sha256=pkg,
                     session_renders=1, width=64, height=48, offline_frame_wait_ms=5000)
        preview.write(role_dir/"stats.json", stats | {"post_initialization_allocation_violation":False})
        proof = preview.compare_frame(role, frame_path, area/"neutral-edited"/frame_path.name)
        if bad_mutant is not None and role == "neutral-wrong-clock":
            frame_path.write_bytes(bad_mutant)
        receipt["sessions"].append({"events":[dict(adapter,event="ready", adapter_identity_queried=True,package_sha256=pkg),
            {"event":"rendered","ok":True,"tick":10000,"capture":True,"stats":True,"exit_code":0},
            {"event":"shutdown","ok":True,"fence_retired":True,"session_renders":1}],
            "captures":[{"tick":10000, **proof}],"package_sha256":pkg,"stats":stats,"elapsed_ms":20})
    preview.write(area/"receipt.json", receipt)
    # These four fixtures are deliberately not compiled Windows PE/NWP.
    monkeypatch.setattr(preview.stock.nwp, "decode_package", lambda raw, **kw: raw)
    monkeypatch.setattr(preview.stock, "direct_model", lambda doc, package: None)
    monkeypatch.setattr(preview.stock, "only_changed_role", lambda *args, **kwargs: None)
    return area, receipt


def test_independent_preview_verifier_uses_real_raw_comparator_and_lifecycle_contract(tmp_path, monkeypatch):
    area, _ = synthetic_capture(tmp_path, monkeypatch)
    zip_path = tmp_path/"arch.zip"
    preview.seal(SCOPE, area, zip_path)
    proof = preview.verify_capture_payload(SCOPE, zip_path.read_bytes())
    assert proof["status"] == "verified-preview-only"
    assert proof["captures"]["neutral-wrong-clock"]["negative"]["cause"] == "authored red endpoint color"
    assert "not integration" in proof["claim"]


@pytest.mark.parametrize("effect", ["red", "transparent", "black", "truncated", "missing", "no-shutdown",
                                    "wrong-source", "bad-journal", "wrong-adapter", "missing-code"])
def test_absent_malformed_or_non_color_failure_cannot_qualify_preview(tmp_path, monkeypatch, effect):
    bad = {"red": frame((192,0,0)), "transparent":frame((0,0,96), bad="transparent"),
           "black":frame((0,0,0)), "truncated":b"x"}.get(effect)
    area, receipt = synthetic_capture(tmp_path, monkeypatch, bad_mutant=bad)
    mutant = area/"neutral-wrong-clock"
    if effect == "missing":
        (mutant/"tick_10000.rgba32f").unlink()
    elif effect == "no-shutdown":
        receipt["sessions"][2]["events"].pop()
    elif effect == "wrong-source":
        (area/"neutral-wrong-clock.nwgraph").write_bytes(b"other")
    elif effect == "bad-journal":
        (mutant/"commands.jsonl").write_bytes(b"{}\n")
    elif effect == "wrong-adapter":
        receipt["sessions"][2]["events"][0]["driver_version"] = "different"
    elif effect == "missing-code":
        (area/"preview-reader.exe").unlink()
    preview.write(area/"receipt.json", receipt)
    zip_path = tmp_path/"arch.zip"
    preview.seal(SCOPE, area, zip_path)
    with pytest.raises(ValueError):
        preview.verify_capture_payload(SCOPE, zip_path.read_bytes())


def test_stopped_preview_retains_first_raw_failure_even_if_extra_evidence_is_over_limit(tmp_path, monkeypatch):
    area = tmp_path/"area"
    area.mkdir()
    mutant = area/"neutral-wrong-clock"
    mutant.mkdir()
    (mutant/"tick_10000.rgba32f").write_bytes(frame((0,0,96)))
    receipt = preview.initial(SCOPE) | {"reason":"first native failure"}
    preview.write(area/"receipt.json", receipt)
    (area/"preview-reader.exe").write_bytes(b"x"*60000)
    monkeypatch.setattr(preview, "FILE_LIMIT", 50000)
    zip_path = tmp_path/"arch.zip"
    preview.seal(SCOPE, area, zip_path)
    captured = preview.zip_data(zip_path.read_bytes(), cap=preview.BYTE_LIMIT, allow=lambda _:True)
    assert captured["neutral-wrong-clock/tick_10000.rgba32f"] == frame((0,0,96))
    assert preview.strict_json(captured["receipt.json"])["reason"] == "first native failure"
    assert preview.strict_json(captured["manifest.json"])["omitted"][0]["name"] == "preview-reader.exe"
    with pytest.raises(ValueError):
        preview.verify_capture_payload(SCOPE, zip_path.read_bytes())


@pytest.mark.parametrize("field", ["id","name","digest","expired","size_in_bytes","workflow_run"])
def test_upload_metadata_requires_immutable_role_head_and_attempt(field):
    base = {"id":99,"name":f"start004-preview-{SCOPE['head']}-{SCOPE['run']}-{SCOPE['attempt']}",
            "digest":"sha256:" + "e"*64, "expired":False, "size_in_bytes": 99,
            "workflow_run":{"id":42,"head_sha":SCOPE["head"],"repository_id":1451966100,"head_repository_id":1451966100}}
    preview.artifact_metadata(SCOPE, "99", "e"*64, base)
    bad = {"id":True,"name":base["name"][:-1]+"2", "digest":"sha256:"+"a"*64,
           "expired":True, "size_in_bytes":False,"workflow_run":{"id":42,"head_sha":"bad"}}
    with pytest.raises(ValueError):
        preview.artifact_metadata(SCOPE, "99", "e"*64, base | {field:bad[field]})



def test_capture_closes_three_sessions_and_exact_native_flags(tmp_path, monkeypatch):
    role_calls = []
    packages = {role: tmp_path/(role+".nwp") for role in preview.small.ROLES}
    for path in packages.values():
        path.write_bytes(b"offline package fixture")
    area = tmp_path/"scratch"
    area.mkdir()
    receipt = preview.initial(SCOPE)

    def one(reader, package, ticks, folder, state, callback, **options):
        role = options["observation_role"]
        role_calls.append(role)
        assert package == packages[role] and ticks == (10000,)
        assert options["extent"] == (64,48) and options["validation"] is True
        assert options["frame_limit"] == 3 and options["offline_frame_wait_ms"] == 5000
        assert options["observation_roles"] == preview.ROLE_MAP and options["cleanup_seconds"] == 25
        folder.mkdir()
        file = folder/"tick_10000.rgba32f"
        file.write_bytes(frame((192,0,0) if role == "neutral-edited" else (0,0,96)))
        callback(10000, file, 1, {})
        state["frames_submitted"] += 1
        state["frames_captured"] += 1

    monkeypatch.setattr(preview.capture, "_capture_session", one)
    target = tmp_path/"reader.exe"
    work, hard = preview.deadline()
    preview.observe(target, packages, area, receipt, work, hard)
    assert role_calls == list(preview.small.ROLES)
