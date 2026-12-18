import fnmatch
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ci"))

import changed_scope
import portable_cache_key


def mapping():
    return json.loads((ROOT / "ci" / "impact-map.v1.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("paths", "expected", "docs"),
    [
        (["tools/nw10_pe_ledger.py", "tests/test_nw10_pe_ledger.py"], {"nw10"}, False),
        (["tools/nw08_editor.py"], {"nw08", "nw08a"}, False),
        (["tools/nw08a_presentation_cases.py"], {"nw08a"}, False),
        (["tools/werkkzeug4_catalog.py", "tests/test_werkkzeug3_catalog.py"], {"nw13"}, False),
        (["tools/nw07_export.py"], {"nw07", "nw08", "nw08a", "nw10", "nw11", "nw13"}, False),
        (["tools/nw01/bootstrap-windows.ps1"], {"nw01", "nw07", "nw08", "nw08a", "nw10", "nw11", "nw13"}, False),
        (["src/player/package_player.cpp", "shaders/common.hlsl"], set(changed_scope.SCOPES), False),
        (["docs/architecture.md", "README.md"], set(), True),
        (["src-new-unknown/new.cpp"], set(changed_scope.SCOPES), False),
        ([".github/workflows/ci.yml"], set(changed_scope.SCOPES), False),
    ],
)
def test_impact_routing(paths, expected, docs):
    result = changed_scope.classify_paths(paths, mapping())
    assert set(result.scopes) == expected
    assert result.docs_only is docs


def test_dot_github_workflow_change_is_explicit_ci_infrastructure_not_unknown():
    result = changed_scope.classify_paths([".github/workflows/ci.yml"], mapping())
    assert set(result.scopes) == set(changed_scope.SCOPES)
    assert result.full_regression is True
    assert result.fail_safe is False
    assert all(reason == "CI/routing infrastructure changed" for reason in result.reasons.values())


def test_invalid_mapping_fails_safe(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text('{"version":999}', encoding="utf-8")
    result = changed_scope.classify("pull_request", ["tools/nw10_pe_ledger.py"], bad)
    assert set(result.scopes) == set(changed_scope.SCOPES)
    assert result.fail_safe is True
    assert result.full_regression is True


def test_non_pr_modes_are_full_regression():
    result = changed_scope.classify("push", [], ROOT / "ci" / "impact-map.v1.json")
    assert set(result.scopes) == set(changed_scope.SCOPES)
    assert result.full_regression is True


def test_test_ownership_is_complete_and_unambiguous():
    data = json.loads((ROOT / "ci" / "test-ownership.v1.json").read_text(encoding="utf-8"))
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel == "tests/test_ci_impact_and_ownership.py":
            continue
        matches = [
            family
            for family in data["families"]
            if any(fnmatch.fnmatchcase(rel, pattern) for pattern in family["patterns"])
        ]
        assert len(matches) == 1, f"{rel} ownership matches={[item['name'] for item in matches]}"
        assert matches[0]["broad_gate"]
        assert matches[0]["platform_gate"]


def test_new_test_namespace_would_fail_ownership():
    data = json.loads((ROOT / "ci" / "test-ownership.v1.json").read_text(encoding="utf-8"))
    rel = "tests/test_nw99_new_feature.py"
    matches = [
        family
        for family in data["families"]
        if any(fnmatch.fnmatchcase(rel, pattern) for pattern in family["patterns"])
    ]
    assert matches == []


def test_portable_cache_key_binds_manifest_versions_and_digests():
    key = portable_cache_key.build_key(
        ROOT / "benchmarks" / "toolchain-manifest.v1.json",
        ROOT / "tools" / "nw01" / "toolchain-sources.json",
        "Windows",
        "X64",
    )
    toolchain = json.loads((ROOT / "benchmarks" / "toolchain-manifest.v1.json").read_text(encoding="utf-8"))
    sources = json.loads((ROOT / "tools" / "nw01" / "toolchain-sources.json").read_text(encoding="utf-8"))
    assert "windows-x64" in key
    assert toolchain["pinned_dependencies"]["cmake_version"] in key
    for name in ("cmake", "ninja", "dxc"):
        assert sources[name]["sha256"] in key
    assert key.startswith("nw01-portable-v2-")
    assert sources["llvm"]["clang_cl_sha256"] not in key


def test_portable_cache_key_changes_when_source_identity_changes(tmp_path):
    toolchain = ROOT / "benchmarks" / "toolchain-manifest.v1.json"
    source = ROOT / "tools" / "nw01" / "toolchain-sources.json"
    copied = tmp_path / "sources.json"
    data = json.loads(source.read_text(encoding="utf-8"))
    copied.write_text(json.dumps(data), encoding="utf-8")
    first = portable_cache_key.build_key(toolchain, copied, "Windows", "X64")
    data["cmake"]["sha256"] = "0" * 64
    copied.write_text(json.dumps(data), encoding="utf-8")
    second = portable_cache_key.build_key(toolchain, copied, "Windows", "X64")
    assert first != second
    assert "0" * 64 in second


def test_nw10_windows_job_uses_msvc_only_bootstrap_profile():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    bootstrap = (ROOT / "tools" / "nw01" / "bootstrap-windows.ps1").read_text(encoding="utf-8")
    env_script = (ROOT / "tools" / "nw01" / "enter-build-env.ps1").read_text(encoding="utf-8")
    module = (ROOT / "tools" / "nw01" / "Nw01.Windows.psm1").read_text(encoding="utf-8")

    correctness = (ROOT / "tools" / "nw10" / "run-correctness-evidence.ps1").read_text(encoding="utf-8")
    assert workflow.count("-SkipLlvm") >= 4
    assert "[switch]$SkipLlvm" in correctness
    assert "Enter-NwBuildEnvironment -RepoRoot $repo -SkipLlvm:$SkipLlvm" in correctness
    assert "LLVM provisioning skipped for MSVC-only consumer" in bootstrap
    assert "[switch]$SkipLlvm" in env_script
    assert "-RequireLlvm:(-not $SkipLlvm)" in module
    assert "cmake --preset nw07-release" in workflow

    windows = workflow.split("Export canonical NW-07 proof and compact candidate", 1)[1].split("  windows-native-proofs:",1)[0]
    assert "- name: Install pytest" not in windows
    assert 'cmake --preset nw07-release -B "$PWD/build/nw10-decoder-off"' not in windows
    assert 'cmake --build "$PWD/build/nw10-decoder-off"' not in windows
    assert "build/nw07-release/staging/procedural_image_player/nw_procedural_image_player.exe" in windows
    # Historical sources still reuse the canonical template. UHD-capable
    # sources need the matched UHD-disabled control for decoder cost only.
    assert '$decoderOffTemplate = $canonicalTemplate' in windows
    assert '-DNW10_COMPACT_PACKAGE=OFF -DNW13_NATIVE_UHD_READER=OFF' in windows
    assert '"--decoder-off-template", $decoderOffTemplate,' in windows
    assert '--canonical-player-template $canonicalTemplate' in windows


def test_windows_bootstrap_cache_is_digest_verified_and_vs_install_is_minimal():
    bootstrap = (ROOT / "tools" / "nw01" / "bootstrap-windows.ps1").read_text(encoding="utf-8")
    assert "NW01_DOWNLOAD_CACHE" in bootstrap
    assert "Get-PinnedPayload" in bootstrap
    assert "Assert-NwSha256" in bootstrap
    assert "CACHE_HIT" in bootstrap
    assert "CACHE_INVALID" in bootstrap
    assert "cached-pinned-artifact" in bootstrap
    assert "Get-MissingVisualStudioComponents" not in bootstrap
    assert "Invoke-VisualStudioInstanceModify" not in bootstrap
    assert "Start-Process" not in bootstrap
    assert "Get-NwExactLlvmPair" in bootstrap
    assert "Import-NwVcVarsEnvironment" in bootstrap
    assert "preinstalled-exact" in bootstrap


def test_workflows_route_heavy_pr_jobs_and_cache_portable_payloads():
    import re
    import product_plan

    ci = (ROOT/".github/workflows/ci.yml").read_text()
    setup = (ROOT/".github/actions/windows-build/action.yml").read_text()
    jobs=ci.split("\njobs:\n",1)[1]
    starts=list(re.finditer(r"(?m)^  ([a-z][a-z0-9-]+):$",jobs))
    owners={}
    for i,start in enumerate(starts):
        limit=starts[i+1].start() if i+1<len(starts) else len(jobs)
        count=jobs[start.end():limit].count("uses: ./.github/actions/windows-build")
        if count:
            owners[start.group(1)]=count
    ordinary={k:v for k,v in owners.items() if k not in ("windows-nw23-proof", product_plan.WHOLE_FILM_JOB, product_plan.release_samples.JOB)}
    assert ordinary.pop("windows-native-raster-base") == 1
    raster_owner = ci.split("\n  windows-native-raster-base:\n", 1)[1].split("\n  windows-native-proofs:\n", 1)[0]
    assert "tools/ci/neutral_spatial_native.py" in raster_owner
    assert "verification_policy == 'engine-only-v1'" in raster_owner
    assert raster_owner.index("tools/ci/neutral_spatial_native.py") < raster_owner.index("receipt --job windows-native-raster-base")
    assert "tools/ci/bunt_raster_native.py" not in raster_owner
    assert ordinary==dict.fromkeys(("windows-production","windows-authoring","windows-film","windows-native-proofs","native-artifacts",
                                       "generated-artifacts","legacy-native-producer",
                                   "windows-authoring-compact","windows-production-native","windows-native-work-graphs",
                                   "windows-release-samples-extra"),1)
    assert owners["windows-nw23-proof"]==owners[product_plan.WHOLE_FILM_JOB]==owners[product_plan.release_samples.JOB]==1
    optional=product_plan.make("pull_request",["tools/nw23_warp_fixture.py"],"a"*40,"b"*40,"c"*40,
                               nw23_head="d"*40)
    # The bounded WARP fixture now qualifies the independent stock-film
    # opt-in too; do not drop the historical NW-23 owner.
    assert {job for job in owners if optional["jobs"].get(job)}=={
        "windows-production","windows-nw23-proof",product_plan.WHOLE_FILM_JOB}
    assert "portable_cache_key.py" in setup and "NW01_DOWNLOAD_CACHE" in setup
    assert "actions/cache/restore@v4" in setup and "actions/cache/save@v4" in setup
    # Exercise the actual folded Actions condition with a closed expression subset.
    import ast

    save = setup.split("- name: Save verified portable downloads", 1)[1].split("\n  - name:", 1)[0]
    assert "runner.temp }}\\nw01-download-cache" in save
    assert "key: ${{ steps.nw01-portable-cache-key.outputs.key }}" in save
    expression = " ".join(save.split("    if: >-\n", 1)[1].split("\n    with:", 1)[0].split())
    names = {
        "env.NW18_FILM_SETUP_REQUEST": "setup_request",
        "steps.restore.outputs.cache-hit": "cache_hit",
        "github.event_name": "event",
        "github.ref": "ref",
        "github.event.pull_request.head.repo.full_name": "head_repo",
        "github.repository": "repository",
        "github.event.pull_request.base.ref": "base_ref",
        "github.event.pull_request.number": "pr_number",
    }
    for source, target in sorted(names.items(), key=lambda item: -len(item[0])):
        expression = expression.replace(source, target)
    expression = expression.replace("&&", " and ").replace("||", " or ")
    tree = ast.parse(expression, mode="eval")

    def evaluate(node, context):
        if isinstance(node, ast.Expression):
            return evaluate(node.body, context)
        if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
            values = [evaluate(value, context) for value in node.values]
            return all(values) if isinstance(node.op, ast.And) else any(values)
        if isinstance(node, ast.Compare) and len(node.ops) == len(node.comparators) == 1:
            left = evaluate(node.left, context)
            right = evaluate(node.comparators[0], context)
            if isinstance(left, str) and isinstance(right, str):
                left, right = left.casefold(), right.casefold()
            if isinstance(node.ops[0], ast.Eq):
                return left == right
            if isinstance(node.ops[0], ast.NotEq):
                return left != right
        if isinstance(node, ast.Name) and node.id in context:
            return context[node.id]
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "format" and not node.keywords
                and len(node.args) == 2):
            return evaluate(node.args[0], context).format(evaluate(node.args[1], context))
        raise AssertionError(f"Unexpected cache condition syntax: {ast.dump(node)}")

    context = dict(setup_request="", cache_hit="", event="pull_request",
                   ref="refs/pull/169/merge", head_repo="owner/repo",
                   repository="owner/repo", base_ref="main", pr_number=169)
    cases = [
        ("same-repo PR miss", {}, True, True),
        ("default PR miss", {"setup_request": "default"}, True, True),
        ("main push miss", {"event": "push", "ref": "refs/heads/main"}, True, True),
        ("main dispatch miss", {"event": "workflow_dispatch", "ref": "refs/heads/main"}, True, True),
        ("fork", {"head_repo": "fork/repo"}, True, False),
        ("wrong base", {"base_ref": "release"}, True, False),
        ("wrong PR number", {"ref": "refs/pull/170/merge"}, True, False),
        ("PR head ref", {"ref": "refs/heads/topic"}, True, False),
        ("PR main ref", {"ref": "refs/heads/main"}, True, False),
        ("non-main push", {"event": "push", "ref": "refs/heads/topic"}, True, False),
        ("trial", {"setup_request": "msvc-only"}, True, False),
        ("exact hit", {"cache_hit": "true"}, True, False),
        ("failed bootstrap", {}, False, False),
        ("main failed bootstrap", {"event": "push", "ref": "refs/heads/main"}, False, False),
        ("main trial", {"event": "push", "ref": "refs/heads/main", "setup_request": "msvc-only"}, True, False),
        ("main exact hit", {"event": "push", "ref": "refs/heads/main", "cache_hit": "true"}, True, False),
    ]
    # No status function: Actions implicitly requires success() of preceding steps.
    assert "success(" not in expression and "always(" not in expression
    assert "failure(" not in expression and "cancelled(" not in expression
    assert setup.index("- name: Bootstrap exact NW-01 Windows toolchain") < setup.index("- name: Save verified portable downloads")
    for label, overrides, preceding_success, expected in cases:
        actual = preceding_success and evaluate(tree, {**context, **overrides})
        assert actual is expected, label
    for job in (*(job for job in owners if job != "legacy-native-producer"),"gpu-runtime","generated-runtime"):
        assert f".jobs['{job}']" in ci
    case_path=ROOT/"benchmarks/ci/product-ci.v1.json"
    cases=json.loads(case_path.read_text(encoding="utf-8"))["planned_cases"]
    assert set(cases)=={"docs","native-production","shared-core","isolated-feature","comprehensive"}
    for name,case in cases.items():
        # The recorded benchmark is for the original topology. Reproduce its
        # historical route and separately verify the current engine-only plan.
        args=(case["event"],case["paths"],"a"*40,"b"*40,
              "c"*40 if case["event"]=="pull_request" else None)
        actual=product_plan.make(*args,legacy_demo=True)
        current=product_plan.make(*args)
        assert not current["targets"]
        assert not any(current["groups"][g] for g in ("native","inspection","cpu"))
        assert not current["jobs"]["windows-production-native"]
        assert current["jobs"]["windows-native-raster-base"] == current["groups"]["core"]
        if name=="native-production":
            assert not current["jobs"]["windows-production"]
        assert actual["jobs"]["windows-native-raster-base"] == actual["groups"]["core"]
        for role, job in product_plan.NATIVE_WITNESSES.items():
            assert job not in current["jobs"] and not product_plan.native_witness_selected(current, role)
            assert job not in actual["jobs"]
            # The historical same-host route retains both native witnesses on
            # shared-core and comprehensive changes; the other pinned cases
            # do not select them. Do not change the historical selector.
            assert product_plan.native_witness_selected(actual, role) is (name in {"shared-core", "comprehensive"})
        # Compare the original benchmark inventory without the new lanes.
        provisioned=[lane for lane in ("windows-production", "windows-authoring", "windows-film", "windows-native-proofs") if actual["jobs"][lane]]
        assert provisioned==case["provisioned_windows_jobs"]
        assert len(provisioned)==case["provisioned_windows_lanes"]
        assert {g for g,enabled in actual["groups"].items() if enabled}==set(case["groups"])
        if name=="native-production":
            assert provisioned==["windows-production"]


def test_nw01_splits_build_and_runtime_by_host_capability():
    ci = (ROOT/".github/workflows/ci.yml").read_text()
    build = ci.split("  windows-native-proofs:",1)[1].split("  generated-runtime:",1)[0]
    runtime = ci.split("  generated-runtime:",1)[1].split("  gpu-runtime:",1)[0]
    assert "NW05_RUNTIME_BUNDLE_OUTPUT" in build and "NW09_REAL_PLAYER_BUILD_OUTPUT" in build
    assert "--skip-smoke-launch" in build
    assert "NW05_RUNTIME_BUNDLE_INPUT" in runtime and "NW09_REAL_PLAYER_RUNTIME_INPUT" in runtime
    assert "tools/ci/payload.py verify generated" in runtime and "--smoke-only" in runtime
    assert "Assert-NwExactToolVersion" in runtime and "windows-build" not in runtime


def test_runtime_sensitive_workflows_use_windows_2025():
    ci = (ROOT/".github/workflows/ci.yml").read_text()
    for j in ("windows-native-proofs","native-artifacts","generated-artifacts","legacy-native-producer","windows-production","generated-runtime","gpu-runtime"):
        section=ci.split("  "+j+":",1)[1].split("    steps:",1)[0]
        assert "runs-on: windows-2025" in section


def test_runtime_split_helpers_preserve_build_and_launch_phases():
    from ci import bunt_raster_native as spatial_native
    from ci import runner_budget
    from unittest.mock import patch

    for total, tasks, expected in ((1,4,(1,)),(2,4,(1,1)),(3,2,(2,1)),(4,2,(2,2)),(4,4,(1,1,1,1))):
        assert runner_budget.partition_slots(total,tasks)==expected
        assert sum(expected)==total
        for slots in expected:
            child=runner_budget.child_environment(slots)
            assert all(child[key]==str(slots) for key in
                       (runner_budget.ENV,"CMAKE_BUILD_PARALLEL_LEVEL","CTEST_PARALLEL_LEVEL"))
    gib=1024**3
    assert runner_budget.memory_limited_slots(4,16*gib,10*gib)==4
    assert runner_budget.memory_limited_slots(4,16*gib,3*gib)==1
    assert runner_budget.memory_limited_slots(4,None,None)==1
    for slots in (1, 4):
        with patch.dict("os.environ", {runner_budget.ENV: str(slots)}):
            command = spatial_native.reader_build_command("reader", runner_budget.build_slots())
        assert command == ["cmake", "--build", "reader", "--target", "nodewerk-studio-preview", "--parallel", str(slots)]
    with pytest.raises(ValueError, match="reader build CPU budget"):
        spatial_native.reader_build_command("reader", 0)
    caller = (ROOT / "tools/ci/neutral_spatial_native.py").read_text(encoding="utf-8")
    assert "slots = runner_budget.build_slots()" in caller
    assert "build_reader(repo, runtime, out, identity, build_slots=slots)" in caller
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    compact = workflow.split("\n  windows-authoring-compact:\n",1)[1].split("\n  windows-release-samples-extra:\n",1)[0]
    assert compact.index("Build release player template and clean-system fixture") < compact.index("Locate authenticated release-template")
    authoring = workflow.split("\n  windows-authoring:\n", 1)[1].split("\n  windows-authoring-compact:\n", 1)[0]
    wait = authoring.index("Locate authenticated release-template")
    assert authoring.index("Build generic and frozen package-player fixtures") < wait
    assert authoring.index("Check out pinned public Streamline headers") < authoring.index("Build optional NW-17 Windows reconstruction artifacts") < wait
    assert wait < authoring.index("Install authenticated release inputs") < authoring.index("Export and verify optional NW-17 Windows reconstruction artifacts")
    early_nw17 = authoring.split("Build optional NW-17 Windows reconstruction artifacts", 1)[1].split("Locate authenticated release-template", 1)[0]
    assert "NW08A_PLAYER_TEMPLATE" not in early_nw17 and "tools/nodewerkc.py export" not in early_nw17
    assert compact.index("Verify canonical source, configuration and binary hash") < compact.index("Export canonical NW-07 proof and compact candidate")
    nw01 = (ROOT / "tools/verify_nw01.py").read_text(encoding="utf-8")
    assert "ThreadPoolExecutor(max_workers=2)" in nw01
    assert "runner_budget.child_environment(slots)" in nw01
    assert "NW_CI_NW01_PARALLEL_CLEAN" in workflow
    assert "runner_budget.hosted_build_slots()" in nw01
    nw05 = (ROOT / "tests" / "test_nw05_real_export.py").read_text(encoding="utf-8")
    nw09 = (ROOT / "tests" / "test_nw09_review_fixes.py").read_text(encoding="utf-8")
    examples = (ROOT / "tools" / "nw09_ci_examples.py").read_text(encoding="utf-8")
    assert "NW05_RUNTIME_BUNDLE_OUTPUT" in nw05
    assert "NW05_RUNTIME_BUNDLE_INPUT" in nw05
    assert "NW09_REAL_PLAYER_BUILD_OUTPUT" in nw09
    assert "NW09_REAL_PLAYER_RUNTIME_INPUT" in nw09
    assert "--skip-smoke-launch" in examples
    assert "--smoke-only" in examples
    # Exercise the actual shared scheduler, not just worker-count arithmetic.
    from threading import Barrier, Lock
    both = Barrier(2, timeout=5)
    lock = Lock()
    active = 0
    peak = 0

    def work(slots):
        nonlocal active, peak
        with lock:
            active += slots
            peak = max(peak, active)
        both.wait()
        with lock:
            active -= slots
        return slots

    assert runner_budget.run_independent([("a", work), ("b", work)], total=4) == [2, 2]
    assert peak == 4 and active == 0
    assert runner_budget.run_independent([("a", lambda slots: slots), ("b", lambda slots: slots)],
                                         total=1) == [1, 1]
    with pytest.raises(ValueError, match="duplicate independent"):
        runner_budget.run_independent([("a", work), ("a", work)], total=4)
    def failed(slots):
        raise RuntimeError("real build failure")
    with pytest.raises(RuntimeError, match="real build failure"):
        runner_budget.run_independent([("bad", failed)], total=1)

    assert "NW01_FIXTURE_TARGETS" in nw01 and "_prepare_hosted_fixture_builds" in nw01
    assert '"--target",\n                            *NW01_FIXTURE_TARGETS' in nw01
    assert "independent_builds.py nw11" in workflow
    assert "independent_builds.py package-fixtures" in workflow
    assert "independent_builds.py runtime-smoke" in workflow
    recipes = (ROOT / "tools/ci/independent_builds.py").read_text(encoding="utf-8")
    assert "shared_digest_environment()" in recipes
    assert "publish_engine_examples(staged, examples)" in recipes
    assert "independent_builds.py runtime-template" in workflow


def test_windows_full_pytest_is_not_duplicated():
    ci = (ROOT/".github/workflows/ci.yml").read_text()
    assert ci.count("python tools/ci/portable_tests.py") == 1
    native=ci.split("  windows-production:",1)[1]
    assert "run: pytest -v" not in native and "NW_HARNESS_BEHAVIOR_TESTS" in native


def test_nw10_transfer_workflow_reuses_same_mode_build_for_second_tier():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    runner = (ROOT / "tools" / "nw10" / "run-correctness-evidence.ps1").read_text(encoding="utf-8")
    assert "ReusePreparedTransfer" in runner
    assert "reused transfer file hash" in runner
    assert workflow.count("-ReusePreparedTransfer") >= 2


def test_shared_audio_and_scene_wire_are_known_transitive_core_or_film_inputs():
    import json
    from pathlib import Path
    import fnmatch
    policy=json.loads((Path(__file__).parents[1]/"ci/impact-map.v1.json").read_text())["scopes"]
    for path,scope in [
        ("src/audio/wasapi_output.cpp","core"),("fixtures/audio/offline.cpp","core"),
        ("src/package/film_scene_wire.h","core"),("tools/nwp_package.py","core"),
        ("tools/film_scene_table.py","nw13"),("tools/geometry_dag.py","nw13"),
        ("tests/test_film_scene_scalability.py","nw13"),("tests/test_geometry_dag_scale.py","nw13")
    ]:
        assert any(fnmatch.fnmatchcase(path,pattern) for pattern in policy[scope]["patterns"]),path
