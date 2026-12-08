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
    for name in ("cmake", "llvm", "dxc"):
        assert sources[name]["sha256"] in key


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
    assert '"--decoder-off-template", $canonicalTemplate,' in windows


def test_windows_bootstrap_cache_is_digest_verified_and_vs_install_is_minimal():
    bootstrap = (ROOT / "tools" / "nw01" / "bootstrap-windows.ps1").read_text(encoding="utf-8")
    assert "NW01_DOWNLOAD_CACHE" in bootstrap
    assert "Get-PinnedPayload" in bootstrap
    assert "Assert-NwSha256" in bootstrap
    assert "CACHE_HIT" in bootstrap
    assert "CACHE_INVALID" in bootstrap
    assert "cached-pinned-artifact" in bootstrap
    assert "Get-MissingVisualStudioComponents" in bootstrap
    assert '-version "[17.0,18.0)"' in bootstrap
    assert "-latest -products * -requires" not in bootstrap
    assert "Get-VisualStudioModifyTarget" in bootstrap
    assert "Invoke-VisualStudioInstanceModify" in bootstrap
    assert "VS_MODIFY_TARGET" in bootstrap
    assert '"modify"' in bootstrap
    assert '"--installPath"' in bootstrap
    assert '"--noUpdateInstaller"' in bootstrap
    modify_block = bootstrap.split("function Invoke-VisualStudioInstanceModify", 1)[1].split("function Ensure-VisualStudio", 1)[0]
    assert '"--channelId"' not in modify_block
    assert '"--nocache"' not in modify_block
    assert "VS_BOOTSTRAP_COMPONENTS" in bootstrap
    assert "$componentsToInstall = @($visualStudio.Components)" in bootstrap
    sources = json.loads((ROOT / "tools" / "nw01" / "toolchain-sources.json").read_text(encoding="utf-8"))
    assert "Microsoft.VisualStudio.Component.VC.Tools.x86.x64" in sources["visual_studio"]["components"]
    assert "--includeRecommended" not in bootstrap
    assert "Test-ExistingVisualStudio" in bootstrap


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
    assert ordinary==dict.fromkeys(("windows-production","windows-authoring","windows-film","windows-native-proofs"),1)
    assert owners["windows-nw23-proof"]==owners[product_plan.WHOLE_FILM_JOB]==owners[product_plan.release_samples.JOB]==1
    optional=product_plan.make("pull_request",["tools/nw23_warp_fixture.py"],"a"*40,"b"*40,"c"*40,
                               nw23_head="d"*40)
    # The bounded WARP fixture now qualifies the independent stock-film
    # opt-in too; do not drop the historical NW-23 owner.
    assert {job for job in owners if optional["jobs"][job]}=={
        "windows-production","windows-nw23-proof",product_plan.WHOLE_FILM_JOB}
    assert "portable_cache_key.py" in setup and "NW01_DOWNLOAD_CACHE" in setup
    assert "actions/cache/restore@v4" in setup and "actions/cache/save@v4" in setup
    for job in (*owners,"gpu-runtime","generated-runtime"):
        assert f".jobs['{job}']" in ci
    case_path=ROOT/"benchmarks/ci/product-ci.v1.json"
    cases=json.loads(case_path.read_text(encoding="utf-8"))["planned_cases"]
    assert set(cases)=={"docs","native-production","shared-core","isolated-feature","comprehensive"}
    for name,case in cases.items():
        actual=product_plan.make(case["event"],case["paths"],"a"*40,"b"*40,
                                 "c"*40 if case["event"]=="pull_request" else None)
        provisioned=[lane for lane in ordinary if actual["jobs"][lane]]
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
    for j in ("windows-native-proofs","windows-production","generated-runtime","gpu-runtime"):
        section=ci.split("  "+j+":",1)[1].split("    steps:",1)[0]
        assert "runs-on: windows-2025" in section


def test_runtime_split_helpers_preserve_build_and_launch_phases():
    nw05 = (ROOT / "tests" / "test_nw05_real_export.py").read_text(encoding="utf-8")
    nw09 = (ROOT / "tests" / "test_nw09_review_fixes.py").read_text(encoding="utf-8")
    examples = (ROOT / "tools" / "nw09_ci_examples.py").read_text(encoding="utf-8")
    assert "NW05_RUNTIME_BUNDLE_OUTPUT" in nw05
    assert "NW05_RUNTIME_BUNDLE_INPUT" in nw05
    assert "NW09_REAL_PLAYER_BUILD_OUTPUT" in nw09
    assert "NW09_REAL_PLAYER_RUNTIME_INPUT" in nw09
    assert "--skip-smoke-launch" in examples
    assert "--smoke-only" in examples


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
