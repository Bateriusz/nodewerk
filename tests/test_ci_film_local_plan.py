"""Neutral dispatch, exact artifact custody and final receipt controls for film-local."""

from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from time import monotonic
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/ci"))
import candidate_receipt as receipt
import product_plan as pp
from test_ci_product_plan import states
from test_ci_workflow_separation import main_context, run_guard, workflow


REPO = "Bateriusz/nodewerk"
SOURCE = "a" * 40
TREE = "b" * 40
CALLER = f"{REPO}/{pp.FILM_LOCAL_CALLER}@refs/heads/main"
INPUTS = {"source": SOURCE, "pr": "0", "qualified_run": "", "profile": pp.FILM_LOCAL,
          "production_run": "900", "production_attempt": "3"}


def trigger(inputs=None):
    return {"repository": {"full_name": REPO}, "inputs": INPUTS.copy() if inputs is None else inputs}


def test_film_local_guard_rejects_foreign_or_contradictory_dispatch_before_checkout():
    context = main_context()
    context.update(eventName="workflow_dispatch", payload=trigger())
    env = {"EXPECTED_PR": "0", "DELIVERY_PROFILE": pp.FILM_LOCAL, "CANDIDATE_DELIVERY": "true",
           "PRODUCTION_RUN": "900", "PRODUCTION_ATTEMPT": "3", "GITHUB_WORKFLOW_REF": CALLER}
    assert run_guard("ci.yml", context=context, **env).returncode == 0
    stale = run_guard("ci.yml", context=context, main={"sha": "f" * 40}, **env)
    assert stale.returncode != 0 and "current main" in stale.stderr
    for changes in ({"pr": "112"}, {"qualified_run": "902"}, {"production_run": "0900"},
                    {"production_attempt": ""}, {"production_attempt": 3}, {"source": "c" * 40}):
        invalid = deepcopy(context)
        invalid["payload"]["inputs"].update(changes)
        bad = run_guard("ci.yml", context=invalid, **env)
        assert bad.returncode != 0 and "film-local" in bad.stderr
    newline = deepcopy(context)
    newline["payload"]["inputs"]["production_attempt"] = "3\n"
    assert run_guard("ci.yml", context=newline, **{**env, "PRODUCTION_ATTEMPT": "3\n"}).returncode != 0
    for changes in ({"GITHUB_WORKFLOW_REF": CALLER.replace("rtx-artifacts.yml", "ci.yml")},
                    {"GITHUB_WORKFLOW_REF": CALLER.replace("heads/main", "heads/topic")},
                    {"CANDIDATE_DELIVERY": "false"}, {"DELIVERY_PROFILE": "gpu"}):
        assert run_guard("ci.yml", context=context, **{**env, **changes}).returncode != 0
    mismatched = run_guard("ci.yml", context={**context, "ref": "refs/heads/topic"}, **env)
    assert mismatched.returncode != 0 and "film-local" in mismatched.stderr


def test_film_local_plan_reconstructs_attempt_and_fixed_owners_from_original_event(tmp_path, monkeypatch):
    event = tmp_path / "event.json"
    for key, value in {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_SHA": SOURCE,
                       "GITHUB_REF": "refs/heads/main", "GITHUB_WORKFLOW_REF": CALLER, "GITHUB_REPOSITORY": REPO,
                       "GITHUB_EVENT_PATH": str(event)}.items():
        monkeypatch.setenv(key, value)
    event.write_text(json.dumps(trigger()), encoding="utf-8")
    monkeypatch.setattr(pp, "git", lambda _, ref: {"HEAD": SOURCE, "HEAD^{tree}": TREE}[ref])
    plan = pp.observed(pp.facts())
    assert plan["film_local"] == {"production_run": "900", "production_attempt": "3", "targets": list(pp.FILM_LOCAL_TARGETS)}
    assert {job for job, selected in plan["jobs"].items() if selected} == {"portable-contracts", "windows-production"}
    assert {group for group, selected in plan["groups"].items() if selected} == {"portable"}
    assert not plan["targets"] and not plan["release_samples"] and not plan["release_template"]
    pp.check(plan)
    for change in ("1", "4", "03"):
        forged = deepcopy(plan)
        forged["film_local"]["production_attempt"] = change
        forged["id"] = pp.digest({key: value for key, value in forged.items() if key != "id"})
        with pytest.raises(ValueError, match="disagrees with independent event"):
            pp.check(forged)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    event.write_text(json.dumps({"action": "ready_for_review", "pull_request": {"base": {"sha": SOURCE},
        "head": {"sha": TREE}, "labels": [{"name": "deliver:film-local"}]}}), encoding="utf-8")
    with pytest.raises(ValueError, match="not a PR label"):
        pp.facts()
    assert pp.FILM_LOCAL not in pp.PROFILES


def test_film_local_verdict_requires_all_four_typed_custody_outputs():
    plan = pp.make("workflow_dispatch", [], SOURCE, TREE, None, pp.FILM_LOCAL,
                   film_local=pp.film_local_selection("900", "3"))
    successful = states(plan)
    names = {"film_local_id": "456", "film_local_archive": "0" * 64,
             "film_local_index": "1" * 64, "film_local_launcher": "2" * 64}
    successful["windows-production"]["outputs"].update(names)
    pp.verdict(plan, successful)
    for key in names:
        rejected = deepcopy(successful)
        rejected["windows-production"]["outputs"].pop(key)
        with pytest.raises(ValueError, match="film_local_.* payload receipt"):
            pp.verdict(plan, rejected)
    for key, invalid in (("film_local_id", "0456"), ("film_local_index", "G" * 64), ("film_local_launcher", 12)):
        rejected = deepcopy(successful)
        rejected["windows-production"]["outputs"][key] = invalid
        with pytest.raises(ValueError, match="film_local_.* payload receipt"):
            pp.verdict(plan, rejected)


def test_film_local_workflows_use_existing_owners_and_keep_credentials_out_of_build():
    wrapper = workflow("rtx-artifacts.yml")
    assert "inputs.qualified_run == '' || inputs.profile == 'film-local'" in wrapper
    assert "inputs.qualified_run != '' && inputs.profile != 'film-local'" in wrapper
    ci = workflow("ci.yml")
    native = ci.split("\n  windows-production:\n", 1)[1].split("\n  windows-nw23-proof:\n", 1)[0]
    assert native.splitlines().count("    permissions:") == 1
    assert native.endswith("    permissions:\n      contents: read\n      actions: read\n      pull-requests: read")
    assert "\npermissions:\n  contents: read\n  actions: read\n" in wrapper
    assert native.index("film_local_delivery.py inputs") < native.index(".github/actions/windows-build")
    assert native.index(".github/actions/windows-build") < native.index("film_local_delivery.py candidate-films") < native.index("film_local_delivery.py build")
    candidate = native.split("    - name: Build four FHD candidate films with one shared Release build", 1)[1]
    candidate, following = candidate.split("    - name: Assemble and smoke the sealed local film packet", 1)
    packaging, publishing = following.split("    - name: Publish one immutable offline local film packet", 1)
    assert "inputs.candidate_pr != '0'" in candidate and "timeout-minutes: 49" in candidate
    assert "continue-on-error" not in candidate
    for step in (packaging, publishing.split("    - name:", 1)[0]):
        assert "      if: fromJSON(needs.plan.outputs.plan).delivery == 'film-local'" in step.splitlines()
    assert native.index("Remove-Item Env:GH_TOKEN, Env:GITHUB_TOKEN") < native.index("film_local_delivery.py build")
    assert native.index("film_local_delivery.py build") < native.index("$env:FILM_LOCAL_RECHECK = '1'") < native.index("film-local-packet/")
    assert "path: build/film-local-packet/\n        include-hidden-files: true" in native
    assert "timeout-minutes: 13" in native and "timeout-minutes: 2" in native and "timeout-minutes: 3" in native
    verdict = ci.split("\n  ci-verdict:\n", 1)[1].split("\n  candidate-delivery-receipt:\n", 1)[0]
    assert verdict.index("product_plan.py verdict") < verdict.index("film_local_delivery.py receive") < verdict.index("- name: Qualified")
    final = ci.split("\n  candidate-delivery-receipt:\n", 1)[1].split("\n  windows-authoring-compact:\n", 1)[0]
    assert final.index("candidate_receipt.py") < final.index("actions/upload-artifact@v4") < final.index("cat film-local-summary.md")


def test_film_local_final_job_runs_with_unselected_owners_and_rejects_bad_dependencies():
    final = workflow("ci.yml").split("\n  candidate-delivery-receipt:\n", 1)[1]
    assert final.splitlines()[0] == "    needs: [plan, ci-verdict]"
    condition = next(line for line in final.splitlines() if line.startswith("    if: "))
    # GitHub injects success() when the condition has no status function.
    # Exercise the actual explicit expression with the job-status context.
    assert condition.startswith("    if: ${{ !cancelled() && ") and condition.endswith(" }}")
    expression = condition.removeprefix("    if: ${{ ").removesuffix(" }}")
    expression = expression.replace("needs.ci-verdict", "needs['ci-verdict']")
    probe = """
const eligible = (inputs, needs, cancelled) => Boolean(CONDITION);
const outcomes = [
    [true, 'success', 'success', 'skipped', false],
    [false, 'success', 'success', 'skipped', false],
    [true, 'failure', 'success', 'skipped', false],
    [true, 'skipped', 'success', 'skipped', false],
    [true, 'success', 'failure', 'skipped', false],
    [true, 'success', 'cancelled', 'skipped', false],
    [true, 'success', 'skipped', 'skipped', false],
    [true, 'success', 'success', 'skipped', true],
];
process.stdout.write(JSON.stringify(outcomes.map(([candidate_delivery, plan, verdict, unselected, stopped]) =>
    eligible({candidate_delivery}, {plan: {result: plan}, 'ci-verdict': {result: verdict},
        'windows-film': {result: unselected}}, () => stopped))));
""".replace("CONDITION", expression)
    checked = subprocess.run(["node", "-e", probe], capture_output=True, check=True, text=True)
    assert json.loads(checked.stdout) == [True, False, False, False, False, False, False, False]


def test_film_local_exact_archive_and_safe_trusted_command(tmp_path):
    template = b"& { '<source>' '<run>' '<attempt>' '<archive_sha256>' '<index_sha256>' '<launcher_sha256>' }\n"
    candidate = dict(role=receipt.LOCAL_PR_ROLE,pr="228",source_ref="refs/heads/topic",base="b"*40)
    members = {"film-local.json": json.dumps({"production":candidate}).encode(), "run-local.ps1": b"Write-Host 'fixture only'\n",
               "tools/launch-template.ps1.in": template}
    archive = BytesIO()
    with ZipFile(archive, "w") as zipfile:
        for path, data in members.items():
            zipfile.writestr(path, data)
    raw = archive.getvalue()
    anchors = {"id": "456", "archive": sha256(raw).hexdigest(), "index": sha256(members["film-local.json"]).hexdigest(),
               "launcher": sha256(members["run-local.ps1"]).hexdigest()}
    artifact = {"id": 456, "digest": "sha256:" + anchors["archive"], "size_in_bytes": len(raw),
                "name": f"film-local-{SOURCE}-123-2", "created_at": "2026-01-03T00:01:00Z", "expired": False,
                "workflow_run": {"id": 123, "head_sha": SOURCE, "head_branch": "main"}}
    run = {"id": 123, "run_attempt": 2, "run_started_at": "2026-01-03T00:00:00Z"}
    assert receipt.select_artifacts(run, [artifact], SOURCE, pp.FILM_LOCAL) == [artifact]
    for mutation in ({"expired": True}, {"workflow_run": {**artifact["workflow_run"], "head_branch": "topic"}},
                     {"name": f"film-local-{SOURCE}-123-1"}, {"created_at": "2026-01-02T00:00:00Z"}):
        with pytest.raises(ValueError):
            receipt.select_artifacts(run, [{**artifact, **mutation}], SOURCE, pp.FILM_LOCAL)

    def open_service(path):
        assert path == "/actions/artifacts/456/zip"
        return BytesIO(raw)

    record = receipt.verify_local_archive(REPO, 123, artifact, anchors, open_service, template, monotonic() + 10)
    assert receipt.verify_local_archive(REPO,123,artifact,anchors,open_service,template,monotonic()+10,
                                        candidate=candidate)==record
    with pytest.raises(ValueError,match="different PR/base"):
        receipt.verify_local_archive(REPO,123,artifact,anchors,open_service,template,monotonic()+10,
                                     candidate=dict(candidate,base="c"*40))
    assert tuple(record[field] for field in ("id", "sha256", "index_sha256", "launcher_sha256")) == (
        456, anchors["archive"], anchors["index"], anchors["launcher"])
    for key in ("id", "archive", "index", "launcher"):
        wrong = {**anchors, key: "999" if key == "id" else "f" * 64}
        with pytest.raises(ValueError, match="differs"):
            receipt.verify_local_archive(REPO, 123, artifact, wrong, open_service, template, monotonic() + 10)
    with pytest.raises(ValueError, match="deadline expired"):
        receipt.verify_local_archive(REPO, 123, artifact, anchors, open_service, template, monotonic() - 1)
    summary = tmp_path / "summary.md"
    receipt.local_summary(summary,dict(source=SOURCE,tree=TREE,run=123,attempt=2,artifacts=[record]))
    text = summary.read_text(encoding="utf-8")
    assert "HOLD: original-package comparison pending" in text
    assert all(value in text for value in (SOURCE,TREE,record["url"],*anchors.values()))
    assert not any(term in text for term in ("& {","PowerShell","paste","run-local.ps1"))
    command = receipt.local_command(template, SOURCE, 123, 2, anchors)
    assert command.count("\n") == 0 and all(anchors[key] in command for key in ("archive", "index", "launcher"))
    with pytest.raises(ValueError, match="invalid quoting anchors"):
        receipt.local_command(template, "'; Stop-Process", 123, 2, anchors)


def test_film_local_final_rechecks_current_main_and_production_attempt():
    class API:
        def __init__(self):
            self.tip = SOURCE
            self.attempt = 3

        def get(self, path):
            if path == "/git/ref/heads/main":
                return {"object": {"sha": self.tip}}
            assert path == "/actions/runs/900"
            return {"id": 900, "run_attempt": self.attempt, "path": ".github/workflows/production.yml", "event": "push",
                    "head_sha": SOURCE, "head_branch": "main", "repository": {"full_name": REPO},
                    "head_repository": {"full_name": REPO}, "status": "completed", "conclusion": "success"}

    api = API()
    production = pp.film_local_selection("900", "3")
    receipt.verify_local_freshness(api, REPO, SOURCE, production)
    api.attempt = 4
    with pytest.raises(ValueError, match="Production attempt is stale"):
        receipt.verify_local_freshness(api, REPO, SOURCE, production)
    api.tip = "f" * 40
    with pytest.raises(ValueError, match="current main advanced"):
        receipt.verify_local_freshness(api, REPO, SOURCE, production)


def test_film_local_final_requires_independent_receiving_before_qualification():
    run = {"id": 123, "run_attempt": 2, "path": pp.FILM_LOCAL_CALLER, "event": "workflow_dispatch",
           "head_branch": "main", "head_sha": SOURCE, "repository": {"full_name": REPO},
           "head_repository": {"full_name": REPO}}
    commit = {"sha": SOURCE, "tree": {"sha": TREE}}

    def step(name, outcome="success"):
        return {"name": name, "status": "completed", "conclusion": outcome}

    receiving = step(receipt.LOCAL_RECEIVE_STEP)
    marker = step(f"Qualified {SOURCE} tree {TREE}")
    verifier = {"name": receipt.VERIFIER, "id": 4, "run_id": 123, "run_attempt": 2, "status": "completed",
                "conclusion": "success", "steps": [receiving, marker]}
    assert receipt.qualify_candidate(REPO, run, [verifier], commit, SOURCE, pp.FILM_LOCAL, 2)["tree"] == TREE
    for steps in ([marker], [marker, receiving], [receiving, receiving, marker],
                  [step(receipt.LOCAL_RECEIVE_STEP, "failure"), marker]):
        with pytest.raises(ValueError, match="independent film-local receiving"):
            receipt.qualify_candidate(REPO, run, [{**verifier, "steps": steps}], commit, SOURCE, pp.FILM_LOCAL, 2)



PR_REF = "refs/heads/topic"
PR_NUMBER = "228"
PR_BASE = "c" * 40


def pr_inputs():
    return dict(INPUTS,pr=PR_NUMBER,production_run="",production_attempt="")


def pr_record():
    return {"number":int(PR_NUMBER),"state":"open",
            "head":{"sha":SOURCE,"ref":"topic","repo":{"full_name":REPO}},
            "base":{"sha":PR_BASE,"ref":"main","repo":{"full_name":REPO}}}


def test_film_local_pr_dispatch_requires_current_exact_pr_not_a_production_run():
    context = main_context()
    context.update(eventName="workflow_dispatch",ref=PR_REF,payload=trigger(pr_inputs()))
    env = {"EXPECTED_PR":PR_NUMBER,"DELIVERY_PROFILE":pp.FILM_LOCAL,"CANDIDATE_DELIVERY":"true",
           "PRODUCTION_RUN":"","PRODUCTION_ATTEMPT":"","GITHUB_WORKFLOW_REF":CALLER.replace("refs/heads/main",PR_REF)}
    assert run_guard("ci.yml",context=context,pr=pr_record(),**env).returncode == 0
    for changes in ({"pr":"229"},{"production_run":"900"},{"production_attempt":"1"},
                    {"qualified_run":"900"},{"source":"f"*40}):
        invalid = deepcopy(context)
        invalid["payload"]["inputs"].update(changes)
        assert run_guard("ci.yml",context=invalid,pr=pr_record(),**env).returncode != 0
    for field,value in (("state","closed"),("head",dict(pr_record()["head"],sha="f"*40)),
                        ("head",dict(pr_record()["head"],ref="other")),
                        ("head",dict(pr_record()["head"],repo={"full_name":"foreign/repo"})),
                        ("base",dict(pr_record()["base"],ref="release"))):
        assert run_guard("ci.yml",context=context,pr=dict(pr_record(),**{field:value}),**env).returncode != 0
    for changes in ({"PRODUCTION_RUN":"900","PRODUCTION_ATTEMPT":"1"},{"GITHUB_WORKFLOW_REF":CALLER}):
        assert run_guard("ci.yml",context=context,pr=pr_record(),**dict(env,**changes)).returncode != 0


def test_film_local_pr_plan_is_reconstructed_from_dispatch(tmp_path,monkeypatch):
    event = tmp_path/"event.json"
    for key,value in {"GITHUB_ACTIONS":"true","GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_SHA":SOURCE,
                      "GITHUB_REF":PR_REF,"GITHUB_WORKFLOW_REF":CALLER.replace("refs/heads/main",PR_REF),
                      "GITHUB_REPOSITORY":REPO,"GITHUB_EVENT_PATH":str(event)}.items():
        monkeypatch.setenv(key,value)
    event.write_text(json.dumps(trigger(pr_inputs())),encoding="utf-8")
    monkeypatch.setattr(pp,"git",lambda _,ref:{"HEAD":SOURCE,"HEAD^{tree}":TREE}[ref])
    plan = pp.observed(pp.facts())
    expected = {"pr":PR_NUMBER,"source_ref":PR_REF,"targets":list(pp.FILM_LOCAL_TARGETS)}
    assert plan["film_local"]==expected
    assert {job for job,selected in plan["jobs"].items() if selected}=={"portable-contracts","windows-production"}
    pp.check(plan)
    for mutation in ({"pr":"229"},{"source_ref":"refs/heads/other"},{"production_run":"900"}):
        forged = deepcopy(plan)
        forged["film_local"].update(mutation)
        forged["id"] = pp.digest({key:value for key,value in forged.items() if key!="id"})
        with pytest.raises(ValueError,match="disagrees with independent event"):
            pp.check(forged)
    for invalid in (dict(pr_inputs(),pr="0"),dict(pr_inputs(),pr="0228"),
                    dict(pr_inputs(),production_run="900"),dict(pr_inputs(),qualified_run="1")):
        event.write_text(json.dumps(trigger(invalid)),encoding="utf-8")
        with pytest.raises(ValueError,match="film-local"):
            pp.facts()


def test_film_local_pr_freshness_pins_base_branch_repository_and_head():
    from types import SimpleNamespace
    plan = pp.film_local_selection("","",pr=PR_NUMBER,source_ref=PR_REF)
    records = {"/git/ref/heads/main":{"object":{"sha":PR_BASE}},"/pulls/228":pr_record()}
    binding = {"role":receipt.LOCAL_PR_ROLE,"pr":PR_NUMBER,"source_ref":PR_REF,"base":PR_BASE}
    assert receipt.verify_local_freshness(SimpleNamespace(get=records.__getitem__),REPO,SOURCE,plan)==binding
    for change in (lambda r:r["/pulls/228"].update(state="closed"),
                   lambda r:r["/pulls/228"]["head"].update(sha="f"*40),
                   lambda r:r["/pulls/228"]["head"].update(ref="elsewhere"),
                   lambda r:r["/pulls/228"]["head"]["repo"].update(full_name="foreign/repo"),
                   lambda r:r["/pulls/228"]["base"]["repo"].update(full_name="foreign/repo"),
                   lambda r:r["/pulls/228"]["base"].update(ref="release"),
                   lambda r:r["/git/ref/heads/main"]["object"].update(sha="f"*40)):
        bad = deepcopy(records)
        change(bad)
        with pytest.raises(ValueError,match="stale, foreign or mismatched"):
            receipt.verify_local_freshness(SimpleNamespace(get=bad.__getitem__),REPO,SOURCE,plan)
    records["/git/ref/heads/main"]["object"]["sha"]="f"*40
    records["/pulls/228"]["base"]["sha"]="f"*40
    assert receipt.verify_local_freshness(SimpleNamespace(get=records.__getitem__),REPO,SOURCE,plan)!=binding


def test_film_local_pr_receipt_requires_the_selected_branch_and_independent_verifier():
    run = {"id":123,"run_attempt":2,"path":pp.FILM_LOCAL_CALLER,"event":"workflow_dispatch",
           "head_branch":"topic","head_sha":SOURCE,"repository":{"full_name":REPO},
           "head_repository":{"full_name":REPO},"run_started_at":"2026-01-03T00:00:00Z"}
    commit = {"sha":SOURCE,"tree":{"sha":TREE}}
    def step(name):
        return {"name":name,"status":"completed","conclusion":"success"}
    verifier = {"name":receipt.VERIFIER,"id":4,"run_id":123,"run_attempt":2,"status":"completed",
                "conclusion":"success","steps":[step(receipt.LOCAL_RECEIVE_STEP),step(f"Qualified {SOURCE} tree {TREE}")]}
    assert receipt.qualify_candidate(REPO,run,[verifier],commit,SOURCE,pp.FILM_LOCAL,2,local_branch="topic")["tree"]==TREE
    with pytest.raises(ValueError,match="exact branch"):
        receipt.qualify_candidate(REPO,run,[verifier],commit,SOURCE,pp.FILM_LOCAL,2,local_branch="other")
    artifact = {"id":456,"name":f"film-local-{SOURCE}-123-2","digest":"sha256:"+"d"*64,
                "expired":False,"created_at":"2026-01-03T00:01:00Z",
                "workflow_run":{"id":123,"head_sha":SOURCE,"head_branch":"topic"}}
    assert receipt.select_artifacts(run,[artifact],SOURCE,pp.FILM_LOCAL)==[artifact]
    with pytest.raises(ValueError,match="selected branch"):
        receipt.select_artifacts(run,[dict(artifact,workflow_run=dict(artifact["workflow_run"],head_branch="main"))],
                                 SOURCE,pp.FILM_LOCAL)
