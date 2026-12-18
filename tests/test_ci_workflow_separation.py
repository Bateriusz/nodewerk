"""Exercise the executable trigger and source/attempt authorization boundaries."""
import copy
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import textwrap

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/ci"))
import product_plan as pp


def workflow(name):
    return (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")


def script(name, index=0):
    source = workflow(name)
    if isinstance(index, str):
        source = source.split("    - name: " + index + "\n", 1)[1].split("\n    - ", 1)[0]
        index = 0
    blocks = re.findall(r"        script: \|\n((?:          .*(?:\n|$))+)", source)
    return textwrap.dedent(blocks[index])


def run_guard(name, *, index=0, context=None, pr=None, main=None, prs=None, plan=None, artifact=None, relation=None, **env):
    """Run actual inline JavaScript, stubbing only GitHub HTTP and summary APIs."""
    assert shutil.which("node"), "Node is required for executable workflow guard tests"
    sha = "a" * 40
    data = {
        "context": context or {"eventName": "workflow_dispatch", "sha": sha,
            "ref": "refs/heads/topic", "repo": {"owner": "Bateriusz", "repo": "nodewerk"}, "runId": 123},
        "pr": pr or {"state": "open", "head": {"sha": sha, "ref": "topic",
            "repo": {"full_name": "Bateriusz/nodewerk"}}, "base": {"ref": "main", "sha": "b" * 40}},
        "main": main or {"sha": sha}, "prs": prs or [], "plan": plan or {}, "artifact": artifact or {},
        "relation": relation or {"merge_base_commit": main or {"sha": sha}, "status": "ahead"},
    }
    harness = """
const data = JSON.parse(process.env.PROBE_DATA);
const context = data.context;
const output = {};
const summary = {addHeading() {return this}, addRaw() {return this}, async write() {}};
const core = {setOutput(key, value) {output[key] = value}, summary};
const github = {paginate: async () => data.prs, rest: {
  pulls: {get: async () => ({data: data.pr})},
  repos: {getCommit: async () => ({data: data.main}), listPullRequestsAssociatedWithCommit() {},
          compareCommitsWithBasehead: async () => ({data: data.relation})},
  actions: {getArtifact: async () => ({data: data.artifact})}}};
const require = (name) => {if (name !== 'fs') throw Error('unexpected dependency');
  return {readFileSync: () => JSON.stringify(data.plan)}};
try {await (async () => { SCRIPT })(); process.stdout.write(JSON.stringify(output));}
catch(error) {process.stderr.write(error.message); process.exitCode = 1;}
""".replace("SCRIPT", script(name, index))
    return subprocess.run(["node", "--input-type=module", "-e", harness], capture_output=True, text=True,
        env={**os.environ, "PROBE_DATA": json.dumps(data), "EXPECTED_SOURCE": sha, "EXPECTED_PR": "234",
             "DELIVERY_PROFILE": "gpu", "GITHUB_RUN_ATTEMPT": "2", **env})


def main_context():
    return {"eventName": "push", "sha": "a" * 40, "ref": "refs/heads/main", "runId": 123,
            "repo": {"owner": "Bateriusz", "repo": "nodewerk"},
            "payload": {"after": "a" * 40, "deleted": False}}


def test_required_integration_has_only_the_explicit_ready_pr_trigger():
    text = workflow("ci.yml")
    triggers = text.split("permissions:", 1)[0]
    pr = triggers.split("  pull_request:\n", 1)[1].split("  schedule:\n", 1)[0]
    assert pr == "    branches:\n    - main\n    types:\n    - ready_for_review\n"
    assert "\n  push:" not in triggers and "\n  pull_request_target:" not in triggers
    assert "\n  workflow_dispatch:" in triggers and "\n  workflow_call:" in triggers
    assert "\n  ci-verdict:" in text and "ci-verdict" not in workflow("pr-build.yml")
    # Unrelated labels and draft edits produce no required check at all, so a
    # condition-skipped success cannot overwrite a failed integration result.
    assert "labeled" not in triggers and "synchronize" not in triggers


def test_ready_event_reads_delivery_selection_without_reintroducing_a_label_trigger(tmp_path, monkeypatch):
    event = tmp_path / "event.json"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    def observe(labels):
        event.write_text(json.dumps({"action": "ready_for_review", "pull_request": {
            "base": {"sha": "b" * 40}, "head": {"sha": "c" * 40}, "labels": [{"name": x} for x in labels]}}))
        return pp.facts()[-1]
    assert observe(["bug", "ready"]) == "none"
    assert observe(["bug", "deliver:film-native"]) == "film-native"
    for labels in (["deliver:unknown"], ["deliver:none"], ["deliver:gpu", "deliver:compact"]):
        with pytest.raises(ValueError, match="one known delivery"):
            observe(labels)


def test_candidate_authorization_executes_before_any_checkout_or_cache():
    text = workflow("ci.yml")
    assert text.index("Authenticate explicit candidate") < text.index("uses: actions/checkout")
    assert run_guard("ci.yml").returncode == 0
    for env in ({"EXPECTED_SOURCE": "b" * 40}, {"EXPECTED_PR": "0"}, {"EXPECTED_PR": "-1"},
                {"DELIVERY_PROFILE": "unknown"}):
        assert run_guard("ci.yml", **env).returncode != 0
    closed = {"state": "closed", "head": {"sha": "a" * 40, "ref": "topic",
        "repo": {"full_name": "Bateriusz/nodewerk"}}, "base": {"ref": "main", "sha": "b" * 40}}
    for kind in ("closed", "foreign", "stale", "wrong-base"):
        pr = copy.deepcopy(closed)
        pr["state"] = "closed" if kind == "closed" else "open"
        if kind == "foreign": pr["head"]["repo"]["full_name"] = "elsewhere/nodewerk"
        if kind == "stale": pr["head"]["sha"] = "b" * 40
        if kind == "wrong-base": pr["base"]["ref"] = "release"
        assert run_guard("ci.yml", pr=pr).returncode != 0
    context = main_context()
    context["eventName"] = "workflow_dispatch"
    assert run_guard("ci.yml", context=context, EXPECTED_PR="0").returncode == 0
    assert run_guard("ci.yml", context=context, EXPECTED_PR="0", main={"sha": "b" * 40}).returncode != 0


def test_separate_delivery_routes_preserve_historical_verification_and_no_hardware_dispatch():
    for name in ("qualification-artifacts.yml", "rtx-artifacts.yml"):
        text = workflow(name)
        assert "'on':\n  workflow_dispatch:" in text and "\n  pull_request:" not in text
        assert "candidate_delivery: true" in text and "candidate_pr: ${{ inputs.pr }}" in text
        assert "uses: ./.github/workflows/artifact-delivery.yml" in text
        assert "qualified_run: ${{ inputs.qualified_run }}" in text
        assert "self-hosted" not in text and "hardware-validation.yml" not in text
        assert ": write" not in text
    integration = workflow("ci.yml")
    final = integration.split("\n  candidate-delivery-receipt:\n", 1)[1]
    assert "needs: [plan, ci-verdict]" in final
    assert "inputs.candidate_delivery && needs.ci-verdict.result == 'success'" in final
    assert final.index("candidate_receipt.py") < final.index("uses: actions/upload-artifact")
    assert "role: 'artifact-candidate-request', state: 'pending'" in integration


def test_native_uhd_qualification_reuses_integration_and_is_required_before_verdict():
    integration = workflow("ci.yml")
    film = integration.split("\n  windows-film:\n", 1)[1].split("\n  windows-native-raster-base:\n", 1)[0]
    verdict = integration.split("\n  ci-verdict:\n", 1)[1].split("\n  candidate-delivery-receipt:\n", 1)[0]
    assert "native_uhd_smoke.py build" in film and "--template build/nw07-release/staging/" in film
    assert "engine_film.py uhd-build" in film and "HOSTED_POLICY" in film
    assert film.index("Install authenticated release inputs") < film.index("native_uhd_smoke.py build")
    assert film.index("native_uhd_smoke.py build") < film.index("Locate authenticated film capability probe")
    assert film.index("native_uhd_smoke.py build") < film.index("Independently export, smoke-test and measure common/optional artifacts")
    assert "native_uhd_smoke.py verify" in verdict
    assert "engine_film.py uhd-verify" in verdict
    assert verdict.index("Require immutable native UHD") < verdict.index("Download the exact native UHD")
    assert verdict.index("native_uhd_smoke.py verify") < verdict.index("- name: Qualified ")
    assert "artifact-ids: ${{ needs.windows-film.outputs.native_uhd_id }}" in verdict
    assert "inputs.delivery == '' && fromJSON(needs.plan.outputs.plan).groups.film" in film
    assert "inputs.delivery == '' && fromJSON(needs.plan.outputs.plan || '{}').groups.film" in verdict
    assert "native_uhd_smoke" not in workflow("pr-build.yml")


@pytest.mark.skipif(not shutil.which("pwsh"), reason="actual PowerShell is required")
@pytest.mark.parametrize("capture", [False, True])
@pytest.mark.parametrize("status", [0, 17])
def test_historical_diagnostic_prefix_runs_the_original_command(tmp_path, capture, status):
    """Exercise the actual workflow prefix, including a historical helper absence."""
    integration = workflow("ci.yml")
    measure = integration.split("      id: nw10_pe_measure\n", 1)[1]
    function = "        function Get-Nw10DiagnosticPrefix" + measure.split(
        "        function Get-Nw10DiagnosticPrefix", 1)[1].split("        $outcome =", 1)[0]
    if capture:
        helper = tmp_path / "tools/ci/diagnostic_command.py"
        helper.parent.mkdir(parents=True)
        shutil.copy2(ROOT / "tools/ci/diagnostic_command.py", helper)
    (tmp_path / "child.py").write_text(
        f"import sys\nprint('child: ' + sys.argv[1])\nraise SystemExit({status})\n", encoding="utf-8")
    harness = tmp_path / "probe.ps1"
    harness.write_text(textwrap.dedent(function) + '\n' + '\n'.join([
        '$diagnosticPrefix = @(Get-Nw10DiagnosticPrefix "compatibility-probe")',
        'python @diagnosticPrefix child.py "literal & value"',
        'exit $LASTEXITCODE',
    ]), encoding="utf-8")
    result = subprocess.run([shutil.which("pwsh"), "-NoProfile", "-File", str(harness)],
                            cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == status, result.stdout + result.stderr
    assert result.stdout.strip() == "child: literal & value"
    receipt = tmp_path / "build/nw10-ci-diagnostics/compatibility-probe/diagnostic.json"
    assert receipt.exists() == capture
    if capture:
        observed = json.loads(receipt.read_text(encoding="utf-8"))
        assert observed["child_exit_code"] == status and observed["qualifying_evidence"] is False


def test_complete_production_retry_preserves_prior_immutable_peer_downloads():
    publish = workflow("production-demo.yml").split(
        "    - name: Publish one independently verified three-resolution demo\n", 1)[1]
    template = re.search(r"^        name: (.+)$", publish, re.MULTILINE).group(1)
    values = {"inputs.artifact_key": "demo-a", "inputs.source": "a" * 40}
    def name(attempt):
        context = {**values, "github.run_attempt": str(attempt)}
        return re.sub(r"\$\{\{ ([a-z_.]+) \}\}", lambda match: context[match.group(1)], template)
    first, repaired = name(1), name(2)
    assert first != repaired, "a full rerun must not collide with a successful peer from attempt 1"
    assert "FHD-QHD-UHD" in first and "a" * 40 in first
    assert "overwrite:" not in publish.split("    - name: Record download identity", 1)[0]
    assert "os.environ['GITHUB_RUN_ATTEMPT']" in publish


def test_production_requires_a_merged_pr_for_the_current_main():
    context = main_context()
    merged = {"merged_at": "2026-12-10T12:00:00Z", "merge_commit_sha": "a" * 40,
              "base": {"ref": "main", "repo": {"full_name": "Bateriusz/nodewerk"}}}
    result = run_guard("production.yml", context=context, prs=[merged])
    assert result.returncode == 0 and json.loads(result.stdout)["eligible"] == "true"
    for prs in ([], [{**merged, "merged_at": None}], [{**merged, "merge_commit_sha": "b" * 40}]):
        result = run_guard("production.yml", context=context, prs=prs)
        assert result.returncode == 0 and json.loads(result.stdout)["eligible"] == "false"
    assert run_guard("production.yml", context=context, prs=[merged], main={"sha": "b" * 40}).returncode != 0
    changed = {**context, "eventName": "pull_request"}
    assert run_guard("production.yml", context=changed, prs=[merged]).returncode != 0


def test_production_input_is_bound_to_exact_producer_and_current_attempt():
    context = main_context()
    plan = {"source": "a" * 40, "run": "123", "attempt": "2"}
    artifact = {"id": 88, "expired": False, "name": "production-input-demo-123-2", "digest": "sha256:" + "d" * 64,
                "workflow_run": {"id": 123, "head_sha": "a" * 40}}
    kwargs = {"index": "Authenticate immutable artifact, source and current attempt",
              "context": context, "plan": plan, "artifact": artifact,
              "ARTIFACT_ID": "88", "ARTIFACT_KEY": "demo", "ARCHIVE_DIGEST": "d" * 64}
    assert run_guard("production-demo.yml", **kwargs).returncode == 0
    for key, value in (("attempt", "1"), ("run", "456"), ("source", "b" * 40)):
        assert run_guard("production-demo.yml", **{**kwargs, "plan": {**plan, key: value}}).returncode != 0
    for key, value in (("expired", True), ("name", "production-input-demo-123-1"), ("digest", "sha256:" + "e" * 64)):
        assert run_guard("production-demo.yml", **{**kwargs, "artifact": {**artifact, key: value}}).returncode != 0


def test_production_freshness_is_rechecked_immediately_before_final_upload():
    context = main_context()
    assert run_guard("production-demo.yml", index="Reject a superseded main before publication",
                     context=context, PRODUCTION_SOURCE="a" * 40).returncode == 0
    assert run_guard("production-demo.yml", index="Reject a superseded main before publication",
                     context=context, PRODUCTION_SOURCE="a" * 40,
                     main={"sha": "b" * 40}).returncode != 0
    text = workflow("production-demo.yml")
    assert text.index("production_distribution.py verify") < text.index("Reject a superseded main before publication") < text.index("id: delivered")
    assert "artifact-ids: ${{ needs.build.outputs.artifact_id }}" in text
    assert "receipt_digest: ${{ steps.receipt.outputs.digest }}" in text
    assert "max-parallel: 13" in workflow("production.yml")
    assert "fail-fast: false" in workflow("production.yml")


def test_production_consumers_authenticate_one_shared_preparation_before_setup():
    production = workflow("production.yml")
    prepare = production.split("\n  prepare:\n", 1)[1].split("\n  distribute:\n", 1)[0]
    distribute = production.split("\n  distribute:\n", 1)[1]
    assert "    needs: plan\n" in prepare
    assert "    if: needs.plan.result == 'success' && needs.plan.outputs.eligible == 'true'\n" in prepare
    assert "needs.plan.outputs.plan_artifact_id" in prepare
    assert "needs.plan.outputs.plan_digest" in prepare
    assert "production_distribution.py prepare" in prepare
    assert prepare.index("Reject stale production") < prepare.index("uses: actions/checkout")
    assert prepare.index("production_distribution.py prepare") < prepare.index("Bind the shared preparation receipt")
    assert "name: production-preparation-${{ github.run_id }}-${{ github.run_attempt }}" in prepare
    assert "needs: [plan, prepare]" in distribute
    assert "shared_artifact_id: ${{ needs.prepare.outputs.artifact_id }}" in distribute
    assert "shared_digest: ${{ needs.prepare.outputs.preparation_digest }}" in distribute
    candidate = production.split("\n  candidate-prepare:\n", 1)[1].split("\n  distribute-candidate:\n", 1)[0]
    for lane in (prepare, candidate):
        assert lane.count("production_distribution.py prepare-budget") == 1
        assert lane.count("GH_TOKEN: ${{ github.token }}") == 1
        assert "timeout-minutes: 20" in lane
        metadata, build = lane.split("production_distribution.py prepare-budget", 1)
        assert metadata.index("Authenticate the plan") < metadata.index("uses: ./.github/actions/windows-build")
        assert "NW_PREPARE_HARD_END: ${{ steps.budget.outputs.hard_end }}" in build
        assert "GH_TOKEN" not in build and "GITHUB_TOKEN" not in build
        assert build.index("production_distribution.py prepare --plan") < build.index("Bind the shared preparation receipt")
    studio, verifier = production.split("\n  studio-build:\n", 1)[1].split("\n  studio-verify:\n", 1)
    assert "    needs: plan\n" in studio and "needs.plan.outputs.eligible == 'true'" in studio
    assert "    needs: [plan, studio-build]\n" in verifier
    assert "needs.prepare" not in studio + verifier and "needs.distribute" not in studio + verifier
    demo = workflow("production-demo.yml")
    build = demo.split("  verify-and-publish:\n", 1)[0]
    assert build.index("Download the immutable shared production preparation") < build.index("Verify shared preparation before Windows setup") < build.index("uses: ./.github/actions/windows-build")
    assert "--shared-preparation build/production-preparation --shared-digest $env:SHARED_PREPARATION_DIGEST" in build


def test_stale_reruns_and_delayed_shards_cannot_cancel_newer_main_work():
    production = workflow("production.yml")
    header = production.split("jobs:\n", 1)[0]
    assert "concurrency:" in header
    scope = "github.event_name == 'push' && github.ref == 'refs/heads/main'"
    assert scope in header
    assert "nodewerk-production-main-{0}" in header
    assert "nodewerk-production-candidate-run-{0}-attempt-{1}-{2}" in header
    assert "cancel-in-progress: ${{ " + scope in header
    shard = production.split("  distribute:\n", 1)[1].split("  candidate-plan:\n", 1)[0]
    assert "needs: [plan, prepare]" in shard and scope in shard
    assert "needs.plan.outputs.eligible == 'true'" in shard
    candidate = production.split("  distribute-candidate:\n", 1)[1].split("  studio-build:\n", 1)[0]
    assert "shared_artifact_id: ${{ needs.candidate-prepare.outputs.artifact_id }}" in candidate
    assert "shared_digest: ${{ needs.candidate-prepare.outputs.preparation_digest }}" in candidate
    assert "needs: [candidate-plan, candidate-prepare]" in candidate and "cancel-in-progress: false" in candidate
    assert "group: nodewerk-production-candidate-target-run-${{ github.run_id }}-attempt-${{ github.run_attempt }}-" in candidate
    assert "github.event_name == 'workflow_dispatch'" in candidate
    group = re.search(r"^      group: (.+)$", shard, re.MULTILINE).group(1)
    assert scope in group
    assert "format('nodewerk-production-{0}-{1}', github.sha, matrix.artifact_key)" in group
    fallback = "format('nodewerk-production-candidate-inert-main-caller-run-{0}-attempt-{1}-{2}-{3}', github.run_id, github.run_attempt, github.sha, matrix.artifact_key)"
    assert fallback in group, "even an unadmitted caller must not enter the main concurrency group"
    context = main_context()
    assert run_guard("production-demo.yml", context=context, PRODUCTION_SOURCE="a" * 40).returncode == 0
    assert run_guard("production-demo.yml", context=context, PRODUCTION_SOURCE="a" * 40,
                     main={"sha": "b" * 40}).returncode != 0
    build = workflow("production-demo.yml").split("  verify-and-publish:\n", 1)[0]
    assert build.index("Reject stale production") < build.index("uses: actions/checkout") < build.index("uses: ./.github/actions/windows-build")


def test_production_candidate_guard_admits_drafts_and_rejects_stale_or_foreign_sources():
    sha = "a" * 40
    repository = "Bateriusz/nodewerk"
    context = {"eventName": "workflow_dispatch", "sha": sha, "ref": "refs/heads/topic",
               "runId": 123, "repo": {"owner": "Bateriusz", "repo": "nodewerk"},
               "payload": {"inputs": {"pr": "234", "source": sha,
                           "targets": '["sample.theta"]', "profiles": '["FHD"]'}}}
    pr = {"state": "open", "draft": True, "head": {"sha": sha, "ref": "topic",
          "repo": {"full_name": repository}}, "base": {"ref": "main", "repo": {"full_name": repository}}}
    producer_boundaries = ("Require exact current candidate source and selection",
                           "Reject stale production for candidate preparation",
                           "Reject a superseded main for candidate preparation")
    for step in producer_boundaries:
        assert run_guard("production.yml", index=step, context=context, pr=pr).returncode == 0
    boundary_names = ("Reject stale production before checkout and Windows setup",
                      "Reject a superseded main before transferring inputs",
                      "Reject a superseded main before independent verification",
                      "Reject a superseded main before publication")
    for step in boundary_names:
        assert run_guard("production-demo.yml", index=step, context=context, pr=pr,
                         PRODUCTION_SOURCE=sha, PRODUCTION_PR="234").returncode == 0
    for change in ("closed", "stale", "foreign", "wrong-branch", "wrong-base"):
        bad = copy.deepcopy(pr)
        if change == "closed": bad["state"] = "closed"
        elif change == "stale": bad["head"]["sha"] = "b" * 40
        elif change == "foreign": bad["head"]["repo"]["full_name"] = "foreign/repo"
        elif change == "wrong-branch": bad["head"]["ref"] = "other"
        elif change == "wrong-base": bad["base"]["ref"] = "release"
        for step in producer_boundaries:
            assert run_guard("production.yml", index=step, context=context, pr=bad).returncode != 0
        for step in boundary_names:
            assert run_guard("production-demo.yml", index=step, context=context, pr=bad,
                             PRODUCTION_SOURCE=sha, PRODUCTION_PR="234").returncode != 0
    for key, value in (("targets", "[]"), ("profiles", '["8K"]'), ("profiles", '["FHD","FHD"]'),
                       ("source", "b" * 40), ("pr", "0")):
        bad = copy.deepcopy(context)
        bad["payload"]["inputs"][key] = value
        assert run_guard("production.yml", index="Require exact current candidate source and selection", context=bad, pr=pr).returncode != 0
    assert run_guard("production.yml", index="Require exact current candidate source and selection", context={**context, "ref": "refs/heads/main"}, pr=pr).returncode != 0


    bad_base = {"merge_base_commit": {"sha": "b" * 40}, "status": "diverged"}
    assert run_guard("production.yml", index="Require exact current candidate source and selection",
                     context=context, pr=pr, relation=bad_base).returncode != 0
    assert run_guard("production-demo.yml", index=boundary_names[-1], context=context, pr=pr,
                     relation=bad_base, PRODUCTION_SOURCE=sha, PRODUCTION_PR="234").returncode != 0


def test_candidate_and_retirement_use_distinct_authority_and_artifact_namespace():
    text = workflow("production.yml")
    header, jobs = text.split("jobs:\n", 1)
    assert ": write" not in header
    ordinary, rest = jobs.split("  candidate-plan:\n", 1)
    candidate, studio = rest.split("  studio-build:\n", 1)
    assert ": write" not in candidate and ": write" not in studio
    assert "actions: write" in ordinary and "Retire only older admitted production pushes" in ordinary
    assert "github.event_name == 'push' && github.ref == 'refs/heads/main'" in ordinary
    assert "Plan enrolled shipping demos at all three extents" in ordinary
    assert "production-plan-${{ github.run_id }}-${{ github.run_attempt }}" in ordinary
    assert "name: demo-${{ matrix.id }}" in ordinary
    assert "candidate-demo-${{ matrix.id }}" in candidate
    assert "production-candidate-plan-${{ github.run_id }}-${{ github.run_attempt }}" in candidate
    assert not any(word in text for word in ("studio-publish:", "create-github-app-token", "secrets.", "environment:"))
    demo = workflow("production-demo.yml")
    assert ": write" not in demo and "secrets." not in demo
    assert "candidate-pr-${{ inputs.pr }}-demo-" in demo
    assert "if: inputs.pr != '0'" in demo and "if: inputs.pr == '0'" in demo
    assert "Publish one independently verified three-resolution demo" in demo
    assert "PRODUCTION_INPUT_ARTIFACT_ID: ${{ needs.build.outputs.artifact_id }}" in demo
    assert "PRODUCTION_INPUT_ARCHIVE_SHA256: ${{ needs.build.outputs.archive_digest }}" in demo
    raw = demo.split("    - name: Authenticate and open only the original candidate producer ZIP", 1)[1].split("    - name:", 1)[0]
    assert "if: inputs.pr != '0'" in raw and "production_transfer.py" in raw
    assert "PRODUCTION_TRANSFER_TOKEN" in raw and demo.count("PRODUCTION_TRANSFER_TOKEN") == 1
    assert "uses: actions/download-artifact" not in raw
    # All freshness boundaries share the same source-admission implementation.
    first = script("production-demo.yml", "Reject stale production before checkout and Windows setup")
    for step in ("Reject a superseded main before transferring inputs",
                 "Reject a superseded main before independent verification",
                 "Reject a superseded main before publication"):
        assert script("production-demo.yml", step) == first


def test_studio_main_jobs_are_independent_and_never_admit_pr_dispatch():
    production = workflow("production.yml")
    build = production.split("  studio-build:\n", 1)[1].split("  studio-verify:\n", 1)[0]
    verify = production.split("  studio-verify:\n", 1)[1]
    assert "needs: plan" in build and "needs: [plan, studio-build]" in verify
    for job in (build, verify):
        assert "github.event_name == 'push'" in job
        assert "github.ref == 'refs/heads/main'" in job
        assert "github.repository == 'Bateriusz/nodewerk'" in job
        assert job.index("Require exact current merged main Studio source") < job.index("actions/checkout")
        assert "persist-credentials: false" in job
        assert "secrets." not in job and ": write" not in job
    assert "studio-publish:" not in production
    assert "studio_distribution.py build-main" in build
    assert "studio_release.py --artifact-id" in verify
    assert verify.index("studio_release.py --artifact-id") < verify.index("Recheck main immediately before final Studio upload") < verify.index("Upload independently verified Studio download")
    assert "nodewerk-studio-win-x64-${{ github.sha }}-run-${{ github.run_id }}-attempt-${{ github.run_attempt }}" in verify
    assert "retention-days: 14" in verify and "overwrite:" not in verify
    assert "steps.upload.outputs.artifact-url" in verify
    assert "studio_release.py" not in workflow("production-demo.yml")
