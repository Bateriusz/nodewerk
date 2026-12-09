"""Portable custody tests for the real hosted BuildChecks evidence path.

These tests exercise evidence logic, using ordinary files to model the output
of a Windows build; they never launch a fixture or qualify native execution.
"""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Barrier
from types import SimpleNamespace
from zipfile import ZipFile

import pytest


ROOT = Path(__file__).resolve().parents[1]
PIN = Path("benchmarks/toolchain-manifest.v1.json")
MEASUREMENTS = (
    "closure.json", "size.json", "clang-repro.json", "msvc-repro.json",
    "shader.json", "clang-pdb.json", "msvc-pdb.json", "failure-recovery.json",
)
REQUIRED = (
    "schemas", "dependency_closures", "offline_shader", "reproducibility_build",
    "msvc_ltcg_build", "clang_debug_symbols", "msvc_debug_symbols",
    "failure_recovery", "size_ledgers.contracts_valid",
)
HOSTED_ENV = {
    "GITHUB_ACTIONS": "true",
    "GITHUB_REPOSITORY": "Bateriusz/nodewerk",
    "GITHUB_WORKFLOW_REF": "Bateriusz/nodewerk/.github/workflows/ci.yml@refs/pull/169/merge",
    "GITHUB_JOB": "windows-native-proofs",
    "GITHUB_RUN_ID": "48200000000",
    "GITHUB_RUN_ATTEMPT": "2",
}
# Run 48206508333, windows-native-proofs job 147971740833, 01:44:45Z.
STOCK_HOSTED_DXC_BANNER = "dxcompiler.dll: 1.8 - 1.8.2407.7 (416fab6b5); dxil.dll: 1.8(101.8.2407.12)"

sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "ci"))
import verify_nw01 as verifier  # noqa: E402


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-C", str(repo), *args], text=True, stderr=subprocess.STDOUT,
    ).strip()


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def digest(data):
    return sha256(data).hexdigest()


def save_json(path, value):
    path.write_bytes(canonical_json(value) + b"\n")


@pytest.fixture
def checkout(tmp_path):
    repo = tmp_path / "checkout"
    repo.mkdir()
    (repo / PIN).parent.mkdir()
    (repo / PIN).write_bytes((ROOT / PIN).read_bytes())
    identity = Path("tools/nw01/tool-version-identities.json")
    (repo / identity).parent.mkdir(parents=True)
    (repo / identity).write_bytes((ROOT / identity).read_bytes())
    # Mark historical ledgers, Full and CleanSystem records as separately
    # authoritative. Do not borrow their contents as private measurements.
    for name in (
        "benchmarks/ledgers/empty-player-msvc-ltcg-release.json",
        "benchmarks/reproducibility/msvc-ltcg-release-reproducibility.json",
        "benchmarks/hardware/rtx-4060-baseline.json",
        "benchmarks/clean-system/clean-system-validation.json",
    ):
        path = repo / name
        path.parent.mkdir(exist_ok=True)
        save_json(path, {"frozen": name})
    git(repo, "init", "-q")
    git(repo, "add", "--", "benchmarks", "tools")
    git(repo, "-c", "user.name=Evidence test", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "-qm", "Exact portable checkout")
    return repo


def test_dxc_identity_checkout_preserves_exact_git_bytes_under_autocrlf(tmp_path, monkeypatch):
    import nw01_build_checks_evidence as evidence

    # Use real isolated Git config for both these commands and production tracked().
    for key in tuple(os.environ):
        if key.upper().startswith("GIT_"):
            monkeypatch.delenv(key)
    home, template = tmp_path / "home", tmp_path / "empty-template"
    home.mkdir()
    template.mkdir()
    for key in ("HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(key, str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / "absent.gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_ATTR_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")

    def local_git(repo, *args):
        return subprocess.check_output(
            ["git", "-C", str(repo), *args], stderr=subprocess.PIPE, timeout=30,
        )

    source, fresh = tmp_path / "source", tmp_path / "fresh"
    source.mkdir()
    local_git(source, "init", "-q", f"--template={template}")
    local_git(source, "config", "--local", "core.autocrlf", "false")
    names = (".gitattributes", PIN.as_posix(), evidence.DXC_IDENTITIES)
    expected = {name: (ROOT / name).read_bytes() for name in names}
    for name, raw in expected.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    local_git(source, "add", "--", *names)
    local_git(source, "-c", "user.name=Evidence test", "-c", "user.email=fixture@example.invalid",
              "commit", "-qm", "Exact source bytes")
    revision = local_git(source, "rev-parse", "HEAD").decode("ascii").strip()
    local_git(tmp_path, "clone", "-q", "--no-checkout", "--no-hardlinks",
              f"--template={template}", "-c", "core.autocrlf=true", str(source), str(fresh))
    assert local_git(fresh, "config", "--local", "--get", "core.autocrlf").strip() == b"true"
    identity = fresh / evidence.DXC_IDENTITIES
    assert not identity.exists()
    local_git(fresh, "checkout", "--detach", revision)

    for name, raw in expected.items():
        assert local_git(fresh, "show", f"{revision}:{name}") == raw
        assert (fresh / name).read_bytes() == raw
    assert local_git(fresh, "status", "--porcelain=v1") == b""
    name = evidence.DXC_IDENTITIES
    raw = expected[name]
    assert evidence.tracked(fresh, revision, name) == raw

    crlf = raw.replace(b"\n", b"\r\n")
    assert crlf != raw and json.loads(crlf) == json.loads(raw)
    identity.write_bytes(crlf)
    # Refresh the index stat cache through normal clean conversion, without changing its blob.
    local_git(fresh, "-c", "core.safecrlf=false", "add", "--", name)
    assert local_git(fresh, "show", f":{name}") == raw
    assert identity.read_bytes() == crlf and local_git(fresh, "status", "--porcelain=v1") == b""
    with pytest.raises(ValueError, match="tracked DXC identity differs"):
        evidence.tracked(fresh, revision, name)

    changed = raw.replace(b"dxc_2024_07_31.zip", b"dxc_2024_07_30.zip", 1)
    assert json.loads(changed) != json.loads(raw)
    identity.write_bytes(changed)
    assert local_git(fresh, "status", "--porcelain=v1")
    with pytest.raises(ValueError, match="tracked DXC identity differs"):
        evidence.tracked(fresh, revision, name)
    assert local_git(fresh, "show", f"{revision}:{name}") == raw


def snapshot(repo):
    return {name: (repo / name).read_bytes()
            for name in git(repo, "ls-files").splitlines()}


def synthetic_dxc(outside):
    dxc = outside / "tooling" / "dxc.exe"
    dxc.parent.mkdir(parents=True, exist_ok=True)
    if not dxc.exists():
        dxc.write_bytes(b"portable enrolled DXC; not a native executable")
        dxc.chmod(0o700)
    return dxc


def expected(repo, invocation_id, **changes):
    plan = hosted_plan(repo)
    dxc = synthetic_dxc(repo.parent)
    identity = {
        "schema": 1,
        "role": "BuildChecks",
        "source": plan["revision"],
        "tree": plan["tree"],
        "pin_sha256": digest((repo / PIN).read_bytes()),
        "repository": HOSTED_ENV["GITHUB_REPOSITORY"],
        "workflow_ref": HOSTED_ENV["GITHUB_WORKFLOW_REF"],
        "job": HOSTED_ENV["GITHUB_JOB"],
        "run": int(HOSTED_ENV["GITHUB_RUN_ID"]),
        "attempt": int(HOSTED_ENV["GITHUB_RUN_ATTEMPT"]),
        "plan_id": plan["id"],
        "invocation_id": invocation_id,
        "dxc_path": str(dxc), "dxc_sha256": digest(dxc.read_bytes()), "dxc_version": "1.8.2407.12",
    }
    return identity | changes


def hosted_plan(repo):
    plan = {
        "revision": git(repo, "rev-parse", "HEAD"),
        "tree": git(repo, "rev-parse", "HEAD^{tree}"),
        "groups": {"core": True},
        "jobs": {"windows-native-proofs": True},
    }
    return plan | {"id": digest(canonical_json(plan))}


def passed_report(**changes):
    checks = {name: {"passed": True} for name in REQUIRED[:-1]}
    checks["size_ledgers"] = {"contracts_valid": True}
    return {
        "checks": checks, "concrete_failures": [], "missing_prerequisites": [],
        "full_baseline_passed": False, "physical_fixture_execution_verified": False,
    } | changes


def passed_child_report():
    report = passed_report()
    del report["checks"]["failure_recovery"]
    return report


def fake_measurements(directory, marker):
    reports = {
        "closure.json": {"passed": True},
        "size.json": {"contracts_valid": True, "physical_fixture_execution_verified": False},
        "clang-repro.json": {"all_artifacts_match": True},
        "msvc-repro.json": {"all_artifacts_match": True},
        "shader.json": {"passed": True, "hlsl_constraints_passed": True, "dxc_version_matches_pin": True},
        "clang-pdb.json": {"verified": True},
        "msvc-pdb.json": {"verified": True},
    }
    for name, report in reports.items():
        save_json(directory / name, report | {"portable_test_measurement": marker, "kind": name})


def fixture_invocation(repo, temporary, invocation_id="1" * 32, **changes):
    private = temporary / ("invocation-" + invocation_id)
    private.mkdir(parents=True)
    context = temporary / ("expected-" + invocation_id + ".json")
    save_json(context, expected(repo, invocation_id, **changes))
    return private, context, private / "build-checks.json"


def hosted_environment(repo, temporary):
    temporary.mkdir()
    dxc = synthetic_dxc(repo.parent)
    plan = hosted_plan(repo)
    contract = json.loads((repo / PIN).read_bytes())
    deps = contract["pinned_dependencies"]
    llvm = next(row["compiler_version"] for row in contract["evaluated_toolchains"]
                if row["toolchain_id"] == "clang-cl-lld")
    msvc = next(row["compiler_version"] for row in contract["evaluated_toolchains"]
                if row["toolchain_id"] == "msvc-ltcg")
    versions = {
        "CMake": deps["cmake_version"], "Ninja": deps["ninja_version"],
        "LLVM clang-cl/lld-link": llvm, "DXC": deps["dxc_version"],
        "MSVC/Windows SDK": f"{msvc} / {deps['windows_sdk_version']}",
    }
    for flavor in ("provenance", "idempotence"):
        save_json(temporary / f"nw01-bootstrap-{flavor}.json", {
            "schema_version": "1", "source_commit": plan["revision"],
            "visual_studio": {"windows_sdk_version": deps["windows_sdk_version"],
                              "vcvars_version": "14.40", "components": ["MSVC", "SDK"]},
            "tools": {
                name: {"expected_version": version,
                       "executable": str(dxc) if name == "DXC" else "C:/Tools/fixture.exe",
                       "source": "preinstalled-exact"} for name, version in versions.items()
            },
        })
    return HOSTED_ENV | {
        "CI_REVISION": plan["revision"], "RUNNER_TEMP": str(temporary), "PATH": str(dxc.parent),
        "PLAN": canonical_json(plan).decode(),
    }


@pytest.fixture
def hosted(checkout, tmp_path, monkeypatch):
    import nw01_build_checks_evidence as evidence
    from nw01_build_observations import verify_recovery_report

    temporary = tmp_path / "hosted"
    env = hosted_environment(checkout, temporary)

    def fake_build(repo, work, measurements, context):
        assert repo == checkout and work.parent == measurements.parent
        for name in ("private-fixture.exe", "private-fixture.pdb"):
            (work / name).write_bytes(b"synthetic local evidence, never upload raw bytes")
        fake_measurements(measurements, work.parent.name)
        target = work / "clang-a/staging/empty_player/nw_empty_player.exe"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"synthetic bound release PE")
        return passed_child_report()

    def observe(repo, root, context, members):
        assert repo == checkout and root.name == "outputs"
        assert Path(context["dxc_path"]).is_file()
        assert set(members) == {"build-checks.json", *evidence.CHILD_REPORTS}
        return digest(b"synthetic bound release PE")

    def capture(arm, *, private_env, private_target_check):
        from test_ci_nw01_parent_recovery import CASES, diagnostic
        assert arm.name == "clang-a" and Path(private_env["TMPDIR"]).name == "parent-recovery"
        private_target_check()
        cases = [{"name": name, "expected_exit_code": code, "observed_exit_code": code,
                  "diagnostic_line_matched": True, "missing_blocker_fields": [], "passed": True,
                  "diagnostic": verifier._private_failure_diagnostic(diagnostic(name, category, code), code == 25)}
                 for name, category, code in CASES]
        return {"passed": True, "distinct_exit_codes": True, "observed_exit_codes": [v[2] for v in CASES],
                "cases": cases, "pe_sha256": digest(b"synthetic bound release PE")}

    monkeypatch.setattr(verifier, "_run_private_build_checks", fake_build)
    monkeypatch.setattr(verifier, "run_failure_recovery_checks", capture)
    monkeypatch.setattr(evidence, "dxc_binary_version", lambda path, env, cwd, allowed: "1.8.2407.12")
    monkeypatch.setitem(sys.modules, "nw01_build_observations", SimpleNamespace(
        verify_private_work=observe, verify_recovery_report=verify_recovery_report))
    return evidence, temporary, env


def produce(checkout, prepared):
    private = Path(prepared["invocation_root"])
    context = Path(prepared["expected_context"])
    code, record = verifier.run_build_checks_invocation(
        checkout, private, context, private / "build-checks.json", authority="current-source-v1",
    )
    assert code == 0 and record["build_checks_passed"] is False
    assert record["gate_status"] == "build_checks_ready_for_parent_recovery"
    return private, context


def verify_hosted(evidence, checkout, prepared, private, context, env, code=0):
    return evidence.verify(
        checkout, private, context, prepared["context_sha256"], code, env=env,
    )


def test_hosted_prepare_and_verify_keep_distinct_invocations_and_upload_only_verified_bytes(
    checkout, hosted,
):
    evidence, temporary, env = hosted
    before = snapshot(checkout)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(evidence.prepare, checkout, temporary, env=env) for _ in range(2)]
        preparations = [f.result(timeout=15) for f in pending]
    records = [produce(checkout, prepared) for prepared in preparations]
    assert records[0][0] != records[1][0] and records[0][1] != records[1][1]
    assert preparations[0]["context_sha256"] != preparations[1]["context_sha256"]
    for prepared, (private, context) in zip(preparations, records, strict=True):
        assert private.is_relative_to(temporary) and context.is_relative_to(temporary)
        assert not context.is_relative_to(private)
        assert digest(context.read_bytes()) == prepared["context_sha256"]
        result = verify_hosted(evidence, checkout, prepared, private, context, env)
        publication = Path(result["publication_archive"])
        assert publication.is_relative_to(temporary) and publication.name == "nw01-build-checks.zip"
        assert not publication.is_relative_to(private)
        assert digest(publication.read_bytes()) == result["inner_sha256"]
        with ZipFile(publication) as package:
            assert len(set(package.namelist())) == len(package.namelist())
            files = {name: package.read(name) for name in package.namelist()}
        initial = json.loads((private / "build-checks.json").read_bytes())
        final = json.loads(files["build-checks.json"])
        assert initial["build_checks_passed"] is False and "failure_recovery" not in initial["checks"]
        assert final["build_checks_passed"] is True and "failure_recovery" in final["checks"]
        assert not (private / "measurements" / "failure-recovery.json").exists()
        assert final["observed_member_sha256"][evidence.RECOVERY_REPORT] == digest(files[evidence.RECOVERY_REPORT])
        assert set(files) == {"receipt.json", "build-checks.json", "toolchain-manifest.v1.json",
                              *evidence.BOOTSTRAP, *evidence.REPORTS}
        receipt_bytes = files.pop("receipt.json")
        assert digest(receipt_bytes) == result["receipt_sha256"]
        receipt = json.loads(receipt_bytes)
        assert receipt["role"] == "hosted-build-checks-nonphysical"
        expected = json.loads(context.read_bytes())
        assert receipt["context"] == {name: val for name, val in expected.items() if name != "dxc_path"}
        assert expected["dxc_path"] not in json.dumps(receipt)
        assert receipt["expected_context_sha256"] == prepared["context_sha256"]
        assert receipt["members"] == {
            name: {"size": len(raw), "sha256": digest(raw)} for name, raw in files.items()
        }
        assert files["toolchain-manifest.v1.json"] == before[PIN.as_posix()]
        for name in evidence.BOOTSTRAP:
            assert files[name] == evidence.public_bootstrap((temporary / name).read_bytes())
            assert all("executable" not in row for row in json.loads(files[name])["tools"].values())
        assert all((private / "measurements" / name).read_bytes() ==
                   files["measurements/" + name] for name in MEASUREMENTS[:-1])
    assert snapshot(checkout) == before
    assert not git(checkout, "status", "--porcelain")


@pytest.mark.parametrize("change", (
    "foreign-sha", "wrong-tree", "forged-plan", "duplicate-plan-key", "noncore", "nonhosted", "wrong-job",
))
def test_issuer_refuses_unexpected_hosted_source_or_role(checkout, hosted, change):
    evidence, temporary, env = hosted
    plan = json.loads(env["PLAN"])
    if change == "foreign-sha":
        env["CI_REVISION"] = "f" * 40
    elif change == "wrong-tree":
        plan["tree"] = "f" * 40
    elif change == "noncore":
        plan["groups"]["core"] = False
    elif change == "nonhosted":
        env["GITHUB_ACTIONS"] = "false"
    elif change == "wrong-job":
        env["GITHUB_JOB"] = "windows-film"
    if change == "forged-plan":
        plan["id"] = "f" * 64
    else:
        del plan["id"]
        plan["id"] = digest(canonical_json(plan))
    env["PLAN"] = canonical_json(plan).decode()
    if change == "duplicate-plan-key":
        env["PLAN"] = env["PLAN"][:-1] + ',"tree":"' + plan["tree"] + '"}'
    before = set(temporary.iterdir())
    with pytest.raises((ValueError, OSError, RuntimeError)):
        evidence.prepare(checkout, temporary, env=env)
    assert set(temporary.iterdir()) == before


@pytest.mark.parametrize("case", (
    "foreign-attempt", "swapped-context", "swapped-summary", "context-changed",
    "measurement-changed", "measurement-missing", "measurement-extra", "bootstrap-changed",
    "full-claim", "physical-claim", "nonzero-exit", "changed-dxc",
    "child-recovery-claim", "child-recovery-shard",
))
def test_transfer_refuses_substituted_or_incomplete_same_job_evidence(checkout, hosted, case):
    evidence, temporary, env = hosted
    prepared = evidence.prepare(checkout, temporary, env=env)
    private, context = produce(checkout, prepared)
    code = 0
    if case == "foreign-attempt":
        env["GITHUB_RUN_ATTEMPT"] = str(int(env["GITHUB_RUN_ATTEMPT"]) + 1)
    elif case in ("swapped-context", "swapped-summary"):
        other = evidence.prepare(checkout, temporary, env=env)
        other_private, other_context = produce(checkout, other)
        if case == "swapped-context":
            # Even a correctly hashed context for another invocation is not
            # authority for this measurement directory.
            prepared["context_sha256"] = other["context_sha256"]
            context = other_context
        else:
            (private / "build-checks.json").write_bytes(
                (other_private / "build-checks.json").read_bytes()
            )
    elif case == "context-changed":
        context.write_bytes(context.read_bytes() + b" ")
    elif case == "measurement-changed":
        path = private / "measurements" / "closure.json"
        path.write_bytes(path.read_bytes() + b" ")
    elif case == "measurement-missing":
        (private / "measurements" / "closure.json").unlink()
    elif case == "measurement-extra":
        save_json(private / "measurements" / "fixture-gpu-capture.json", {"passed": True})
    elif case == "bootstrap-changed":
        path = temporary / "nw01-bootstrap-idempotence.json"
        path.write_bytes(path.read_bytes() + b" ")
    elif case in ("full-claim", "physical-claim"):
        path = private / "build-checks.json"
        flag = "full_baseline_passed" if case == "full-claim" else "physical_fixture_execution_verified"
        save_json(path, json.loads(path.read_bytes()) | {flag: True})
    elif case == "child-recovery-claim":
        path = private / "build-checks.json"
        summary = json.loads(path.read_bytes())
        summary["checks"]["failure_recovery"] = {"passed": True, "recorded_to": evidence.RECOVERY_REPORT}
        save_json(path, summary)
    elif case == "child-recovery-shard":
        save_json(private / evidence.RECOVERY_REPORT, {"passed": True})
    elif case == "changed-dxc":
        synthetic_dxc(checkout.parent).write_bytes(b"replacement bytes, same nominal version")
    elif case == "nonzero-exit":
        code = 2
    before = snapshot(checkout)
    with pytest.raises((ValueError, OSError, RuntimeError)):
        verify_hosted(evidence, checkout, prepared, private, context, env, code)
    assert not (private.parent / evidence.ARCHIVE).exists()
    assert not (private.parent / "parent-recovery").exists()
    assert snapshot(checkout) == before
    assert not git(checkout, "status", "--porcelain")


@pytest.mark.parametrize("selection", ("stock-preinstalled", "stock-fallback", "shadow", "foreign-download"))
def test_issuer_keeps_exact_stock_dxc_provenance_and_rejects_shadow(
    checkout, hosted, selection,
):
    evidence, temporary, env = hosted
    provenance = temporary / evidence.BOOTSTRAP[0]
    receipt = json.loads(provenance.read_bytes())
    if selection in ("stock-fallback", "foreign-download"):
        receipt["tools"]["DXC"]["source"] = (
            "runner-preinstalled-after-transient-download-failure" if selection == "stock-fallback"
            else "downloaded-pinned-artifact"
        )
        save_json(provenance, receipt)
    if selection == "shadow":
        shadow = synthetic_dxc(checkout.parent / "other")
        env["PATH"] = str(shadow.parent)
    if selection in ("shadow", "foreign-download"):
        with pytest.raises(ValueError, match="DXC"):
            evidence.prepare(checkout, temporary, env)
    else:
        result = evidence.prepare(checkout, temporary, env)
        authority = json.loads(Path(result["expected_context"]).read_bytes())
        assert authority["dxc_path"] == str(synthetic_dxc(checkout.parent))
        assert authority["dxc_version"] == "1.8.2407.12"


def test_parent_does_not_pass_actions_channels_to_native_child(checkout, hosted, monkeypatch):
    evidence, temporary, env = hosted
    env.update(GH_TOKEN="forbidden", GITHUB_TOKEN="forbidden", ACTIONS_RUNTIME_TOKEN="forbidden",
               ACTIONS_RESULTS_URL="forbidden", GITHUB_OUTPUT="forbidden", GITHUB_ENV="forbidden",
               GITHUB_PATH="forbidden", GITHUB_STATE="forbidden", GITHUB_STEP_SUMMARY="forbidden",
               PYTHONPATH="forbidden", PYTHONSTARTUP="forbidden", OTHER_CREDENTIAL="forbidden",
               INCLUDE="stock")
    native_run = subprocess.run

    def launch(command, **kwargs):
        if command[0] != sys.executable:
            return native_run(command, **kwargs)
        assert {key for key, value in kwargs["env"].items() if value == "forbidden"} == set()
        assert kwargs["env"]["PATH"] == env["PATH"] and kwargs["env"]["INCLUDE"] == "stock"
        assert kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL
        # Exercise the actual protected entry point in-process, never a native launch.
        context = Path(command[command.index("--expected-context") + 1])
        root = Path(command[command.index("--invocation-root") + 1])
        assert command.count("--authority") == 1
        assert command[command.index("--authority") + 1] == "current-source-v1"
        code, _ = verifier.run_build_checks_invocation(checkout, root, context, root / "build-checks.json", authority="current-source-v1")
        return subprocess.CompletedProcess(command, code)

    monkeypatch.setattr(evidence.subprocess, "run", launch)
    assert Path(evidence.run(checkout, temporary, env, authority="current-source-v1")["publication_archive"]).is_file()


@pytest.mark.parametrize("entry", ["run", "standalone-verify"])
def test_shared_seal_guard_rejects_live_private_cache_with_missing_latch(
    checkout, hosted, monkeypatch, entry,
):
    from ci.nw01_build_observations import _verify_configure_binding

    evidence, temporary, env = hosted
    inspected = []

    def observe(repo, root, context, members):
        assert set(members) == {"build-checks.json", *evidence.CHILD_REPORTS}
        for role in ("clang-a", "clang-b", "msvc-a", "msvc-b", "clang-dev", "msvc-dev"):
            build = root / "work" / role
            build.mkdir(exist_ok=True)
            pin = context["pin_sha256"]
            cache = (f"NW_HOSTED_CONFIGURE_AUTHORITY:STRING=current-source-v1\n"
                     f"NW_HOSTED_CONFIGURE_PIN_SHA256:STRING={pin}\n"
                     f"NW_TOOLCHAIN_MANIFEST_JSON:FILEPATH={(repo / PIN).as_posix()}\n")
            if role != "msvc-dev":
                (build / ".nw-hosted-configure-v1").write_bytes(
                    f"current-source-v1\n{role}\n{pin}\n".encode("ascii")
                )
            inspected.append(role)
            _verify_configure_binding(build, repo, role, pin, cache)
        pytest.fail("the five valid records must not authorize sealing")

    def forbid(*args, **kwargs):
        pytest.fail("private recovery must not start after rejected configure custody")

    monkeypatch.setattr(sys.modules["nw01_build_observations"], "verify_private_work", observe)
    monkeypatch.setattr(verifier, "run_failure_recovery_checks", forbid)
    if entry == "run":
        native_run = subprocess.run

        def launch(command, **kwargs):
            if command[0] != sys.executable:
                return native_run(command, **kwargs)
            context = Path(command[command.index("--expected-context") + 1])
            root = Path(command[command.index("--invocation-root") + 1])
            code, _ = verifier.run_build_checks_invocation(
                checkout, root, context, root / "build-checks.json",
                authority=command[command.index("--authority") + 1],
            )
            return subprocess.CompletedProcess(command, code)

        monkeypatch.setattr(evidence.subprocess, "run", launch)
        with pytest.raises((ValueError, OSError)):
            evidence.run(checkout, temporary, env, authority="current-source-v1")
    else:
        prepared = evidence.prepare(checkout, temporary, env)
        private, context = produce(checkout, prepared)
        with pytest.raises((ValueError, OSError)):
            verify_hosted(evidence, checkout, prepared, private, context, env)
    assert inspected == ["clang-a", "clang-b", "msvc-a", "msvc-b", "clang-dev", "msvc-dev"]


def test_existing_core_job_uploads_one_verified_view_and_never_checkout_globs():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    core_job = re.search(r"(?ms)^  windows-native-proofs:\n(.*?)(?=^  [\w-]+:\n|\Z)", workflow)
    assert core_job is not None
    body = core_job[1]
    assert workflow.count("name: nw01-windows-build-checks") == 1
    upload = re.search(
        r"(?ms)^    - [^\n]*\n(?:(?!^    - ).)*?name: nw01-windows-build-checks\n"
        r"(?:(?!^    - ).)*?(?=^    - |\Z)", body,
    )
    assert upload is not None
    block = upload[0]
    assert "uses: actions/upload-artifact@v4" in block
    assert "path: ${{ steps.nw01_build_checks.outputs.publication_archive || " in block
    assert "if-no-files-found: ${{ steps.nw01_build_checks.outputs.missing_policy }}" in block
    assert "groups.core" in block
    assert "runner.temp" not in block and "benchmarks/" not in block and "*" not in block
    previous = body[:upload.start()]
    producer = next(step for step in previous.split("\n    - ")
                    if "id: nw01_build_checks" in step)
    assert "tools/nw01/run-build-checks.ps1" in producer and "-HostedEvidence" in producer
    assert "NW01_EXPLICIT_BUILD_CHECKS_SOURCE: ${{ inputs.source }}" in producer
    assert re.search(r"ls-tree\s+HEAD\s+--\s+tools/ci/nw01_build_checks_evidence\.py", producer)
    assert "$env:NW01_EXPLICIT_BUILD_CHECKS_SOURCE -ceq $env:CI_REVISION" in producer
    assert "$env:GITHUB_EVENT_NAME -ceq 'workflow_dispatch'" in producer
    assert "-not $historical -and -not $deliverySource" in producer
    # Historical explicit source selection may keep its original publishing
    # view. Its globs cannot be on the ordinary -HostedEvidence route.
    assert "if ($historical -and -not $custodySource)" in producer
    historical, current = producer.split("if ($historical -and -not $custodySource)", 1)[1].rsplit("} else {", 1)
    assert "-SummaryPath" in historical and "benchmarks/ledgers/*.json" in historical
    assert "-HostedEvidence" in current and "-SummaryPath" not in current
    assert "benchmarks/" not in current
    wrapper = (ROOT / "tools/nw01/run-build-checks.ps1").read_text(encoding="utf-8")
    assert all(item in wrapper for item in ("publication_archive", "receipt_sha256", "inner_sha256", "$issuer run"))
    assert "Ready nw01-build-checks" in body
    assert body.index("Upload NW-01 build-check evidence") < body.index("Ready nw01-build-checks")
    verdict = workflow[workflow.index("\n  ci-verdict:"):]
    assert verdict.index("Reject failed, cancelled") < verdict.index("nw01_build_checks_delivery.py") < verdict.index("name: Qualified")
    for key in ("NW01_ARTIFACT_ID", "NW01_OUTER_SHA256", "NW01_INNER_SHA256",
                "NW01_RECEIPT_SHA256", "NW01_PRODUCER_ATTEMPT"):
        assert key in verdict and key not in wrapper
    assert "missing_policy=error" in wrapper


def test_private_writer_isolates_concurrent_same_checkout_invocations(
    checkout, tmp_path, monkeypatch,
):
    shared = tmp_path / "runner"
    first = fixture_invocation(checkout, shared, "1" * 32)
    second = fixture_invocation(checkout, shared, "2" * 32)
    before = snapshot(checkout)
    contexts = tuple(group[1].read_bytes() for group in (first, second))
    arrivals = Barrier(2, timeout=10)

    def fake_build(repo, work, measurements, context):
        assert repo == checkout
        assert work not in (checkout, checkout / "build")
        assert work.parent == measurements.parent in (first[0], second[0])
        assert not any(work.iterdir()), "private work starts empty"
        arrivals.wait()
        fake_measurements(measurements, work.parent.name)
        return passed_child_report()

    monkeypatch.setattr(verifier, "_run_private_build_checks", fake_build)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(verifier.run_build_checks_invocation, checkout, *row, authority="current-source-v1")
                   for row in (first, second)]
        results = [future.result(timeout=25) for future in pending]
    for row, context_bytes, (code, report) in zip((first, second), contexts, results, strict=True):
        private, context, summary = row
        assert code == 0 and report["build_checks_passed"] is False
        assert report["gate_status"] == "build_checks_ready_for_parent_recovery"
        assert report["mode"] == "BuildChecks"
        assert report["full_baseline_passed"] is False
        assert context.read_bytes() == context_bytes
        assert json.loads(summary.read_bytes()) == report
        assert report["invocation_context"] == {name: val for name, val in json.loads(context_bytes).items()
                                                  if name != "dxc_path"}
        assert report["expected_context_sha256"] == digest(context_bytes)
        measurements = private / "measurements"
        assert {p.name for p in measurements.iterdir()} == set(MEASUREMENTS[:-1])
        for name in MEASUREMENTS[:-1]:
            assert json.loads((measurements / name).read_bytes())["portable_test_measurement"] == private.name
        assert len(report["observed_member_sha256"]) == len(MEASUREMENTS) - 1
        assert set(report["observed_member_sha256"].values()) == {
            digest((measurements / name).read_bytes()) for name in MEASUREMENTS[:-1]
        }
    assert snapshot(checkout) == before
    assert not git(checkout, "status", "--porcelain")
    assert not (checkout / "build").exists()


@pytest.mark.parametrize("bad", (
    {"source": "0" * 40}, {"tree": "0" * 40}, {"pin_sha256": "0" * 64},
    {"attempt": 0}, {"attempt": True}, {"plan_id": "not-hex"},
    {"role": "Full"}, {"schema": 2},
))
def test_private_writer_refuses_wrong_authority_before_runtime(
    checkout, tmp_path, monkeypatch, bad,
):
    invocation = fixture_invocation(checkout, tmp_path / "runner", **bad)
    before = snapshot(checkout)

    def refuse_launch(*args, **kwargs):
        pytest.fail("inadmissible invocation reached the build")

    monkeypatch.setattr(verifier, "_run_private_build_checks", refuse_launch)
    with pytest.raises((ValueError, OSError)):
        verifier.run_build_checks_invocation(checkout, *invocation, authority="current-source-v1")
    assert not invocation[-1].exists()
    assert snapshot(checkout) == before


@pytest.mark.parametrize("case", ("summary-outside", "context-inside", "workspace-inside", "summary-exists", "dirty"))
def test_private_writer_cannot_alias_authority_or_overwrite(
    checkout, tmp_path, monkeypatch, case,
):
    before = snapshot(checkout)
    private, context, summary = fixture_invocation(checkout, tmp_path / "runner")
    if case == "summary-outside":
        summary = checkout / PIN
    elif case == "context-inside":
        context = private / "expected.json"
        save_json(context, expected(checkout, "1" * 32))
    elif case == "workspace-inside":
        private = checkout / "private"
        private.mkdir()
        summary = private / "build-checks.json"
    elif case == "summary-exists":
        summary.write_bytes(b"keep existing invocation bytes")
    elif case == "dirty":
        (checkout / PIN).write_bytes(b"not the indexed manifest")
        before = snapshot(checkout)

    def refuse_launch(*args, **kwargs):
        pytest.fail("inadmissible invocation reached the build")

    monkeypatch.setattr(verifier, "_run_private_build_checks", refuse_launch)
    existing = summary.read_bytes() if summary.exists() else None
    with pytest.raises((ValueError, OSError)):
        verifier.run_build_checks_invocation(checkout, private, context, summary, authority="current-source-v1")
    assert (summary.read_bytes() if summary.exists() else None) == existing
    assert snapshot(checkout) == before


def test_real_dispatcher_propagates_private_roots_and_never_calls_full_or_gpu(
    checkout, tmp_path, monkeypatch,
):
    private, context, summary = fixture_invocation(checkout, tmp_path / "runner")
    work, observations = private / "work", private / "measurements"
    visited = []
    before = snapshot(checkout)
    monkeypatch.setattr(verifier.platform, "system", lambda: "Windows")
    monkeypatch.setattr(verifier.platform, "machine", lambda: "AMD64")
    monkeypatch.setenv("CL", "/FIambient-header.h")
    monkeypatch.setenv("_CL_", "/DBYPASS")
    monkeypatch.setenv("LINK", "/LIBPATH:not-approved")

    def forbid(*args, **kwargs):
        pytest.fail("hosted BuildChecks tried to enter legacy Full or a native fixture path")

    def repo_argument(repo):
        assert repo == checkout

    def check_env(env):
        assert {Path(env[k]) for k in ("TEMP", "TMP", "TMPDIR")} == {work / "tmp"}
        assert not {"CL", "_CL_", "LINK"} & {key.upper() for key in env}

    def repro(profile):
        def run(repo, a, b, target, *, private_env: dict, hosted_pin_sha256):
            assert hosted_pin_sha256 == digest((checkout / PIN).read_bytes())
            repo_argument(repo)
            check_env(private_env)
            assert (a, b, target) == (work / f"{profile}-a", work / f"{profile}-b",
                                      observations / f"{profile}-repro.json")
            report = {"all_artifacts_match": True, "artifacts": [
                {"fixture_id": fixture, "sha256_a": digest(fixture.encode()),
                 "sha256_b": digest(fixture.encode()), "size_bytes_a": 4096,
                 "size_bytes_b": 4096}
                for fixture in ("empty_player", "clear_present", "compute_shader")
            ]}
            save_json(target, report)
            visited.append(profile + "-repro")
            return report
        return run

    def symbols(repo, toolchain, directory, *, private_env: dict, hosted_pin_sha256):
        assert hosted_pin_sha256 == digest((checkout / PIN).read_bytes())
        repo_argument(repo)
        check_env(private_env)
        profile = {"clang-cl-lld": "clang", "msvc-ltcg": "msvc"}[toolchain]
        assert directory == work / f"{profile}-dev"
        visited.append(profile + "-pdb")
        return {"verified": True}

    def measure(repo, directory, out, report, repro_fixtures, environment, context):
        repo_argument(repo)
        check_env(environment)
        assert (directory, out) == (work, observations)
        assert repro_fixtures == {
            (root, fixture): (digest(fixture.encode()), 4096)
            for root in ("clang-a", "clang-b", "msvc-a", "msvc-b")
            for fixture in ("empty_player", "clear_present", "compute_shader")
        }
        for name, value in {
            "closure": {"passed": True},
            "size": {"contracts_valid": True, "physical_fixture_execution_verified": False},
            "shader": {"passed": True, "hlsl_constraints_passed": True, "dxc_version_matches_pin": True},
        }.items():
            save_json(out / (name + ".json"), value)
        report["checks"].update(
            dependency_closures={"passed": True}, offline_shader={"passed": True},
            size_ledgers={"contracts_valid": True},
        )
        visited.append("measurements")

    def schemas(repo):
        repo_argument(repo)
        return {"validated_count": 9}

    monkeypatch.setattr(verifier, "find_dxc_executable",
                        lambda *args, **kwargs: str(synthetic_dxc(checkout.parent)))
    monkeypatch.setattr(verifier, "run_full_mode", forbid)
    monkeypatch.setattr(verifier, "run_clean_system_mode", forbid)
    monkeypatch.setattr(verifier, "validate_all_repository_artifacts", schemas)
    monkeypatch.setattr(verifier, "read_only_size_comparison_report", repo_argument)
    monkeypatch.setattr(verifier, "build_and_compare_two_clean_directories", repro("clang"))
    monkeypatch.setattr(verifier, "build_and_compare_two_msvc_clean_directories", repro("msvc"))
    monkeypatch.setattr(verifier, "build_and_verify_debug_symbols", symbols)
    monkeypatch.setattr(verifier, "_measure_private_fixtures", measure)
    monkeypatch.setattr(verifier, "run_failure_recovery_checks", forbid)
    code, report = verifier.run_build_checks_invocation(checkout, private, context, summary, authority="current-source-v1")
    assert code == 0, report
    assert visited == ["clang-repro", "clang-pdb", "msvc-repro", "msvc-pdb", "measurements"]
    assert report["build_checks_passed"] is False and "failure_recovery" not in report["checks"]
    assert report["physical_fixture_execution_verified"] is False
    assert report["full_baseline_passed"] is False
    assert snapshot(checkout) == before


@pytest.mark.parametrize("change", ("context", "checkout", "missing", "unexpected"))
def test_private_writer_rechecks_custody_after_the_build(
    checkout, tmp_path, monkeypatch, change,
):
    private, context, summary = fixture_invocation(checkout, tmp_path / "runner")
    before = snapshot(checkout)

    def build(repo, work, measurements, issued):
        assert repo == checkout
        assert type(issued) is dict
        fake_measurements(measurements, work.parent.name)
        if change == "context":
            context.write_bytes(context.read_bytes() + b" ")
        elif change == "checkout":
            (checkout / PIN).write_bytes(before[PIN.as_posix()] + b" ")
        elif change == "missing":
            (measurements / "msvc-pdb.json").unlink()
        else:
            save_json(measurements / "full-gpu-pass.json", {"passed": True})
        return passed_child_report()

    monkeypatch.setattr(verifier, "_run_private_build_checks", build)
    with pytest.raises((ValueError, OSError)):
        verifier.run_build_checks_invocation(checkout, private, context, summary, authority="current-source-v1")
    assert not summary.exists()
    after = snapshot(checkout)
    if change == "checkout":
        # The mock deliberately changed the pinned file. Admission refuses
        # without overwriting the modified source or any other tracked record.
        assert after.pop(PIN.as_posix()) == before.pop(PIN.as_posix()) + b" "
    assert after == before


@pytest.mark.parametrize("mode,extra", (
    ("Full", ()), ("CleanSystem", ()), ("ContractsOnly", ()),
    ("BuildChecks", ("--record-benchmark", "rtx_4060_desktop")),
    ("BuildChecks", ("--gpu-model", "unapproved synthetic fixture")),
))
def test_private_cli_rejects_full_clean_system_and_physical_roles(
    checkout, tmp_path, monkeypatch, mode, extra,
):
    private, context, summary = fixture_invocation(checkout, tmp_path / "runner")

    def forbid(*args, **kwargs):
        pytest.fail("Private BuildChecks arguments reached the wrong executable role")

    for name in ("run_full_mode", "run_clean_system_mode", "run_build_checks_invocation"):
        monkeypatch.setattr(verifier, name, forbid)
    code = verifier.main([
        "--mode", mode, "--repo-root", str(checkout),
        "--invocation-root", str(private), "--expected-context", str(context),
        "--summary-json", str(summary), "--authority", "current-source-v1", *extra,
    ])
    assert code != 0
    assert not summary.exists()
    assert not git(checkout, "status", "--porcelain")


@pytest.mark.parametrize("markers", [[], ["--authority", "current-source-v1", "--authority", "current-source-v1"]])
def test_private_cli_rejects_missing_or_duplicate_authority(checkout, tmp_path, monkeypatch, markers):
    private, context, summary = fixture_invocation(checkout, tmp_path / "runner")

    def forbid(*args, **kwargs):
        pytest.fail("the private invocation ran without a single correct marker")

    monkeypatch.setattr(verifier, "run_build_checks_invocation", forbid)
    code = verifier.main([
        "--mode", "BuildChecks", "--repo-root", str(checkout),
        "--invocation-root", str(private), "--expected-context", str(context),
        "--summary-json", str(summary), *markers,
    ])
    assert code != 0
    assert not summary.exists()
    assert not any(private.iterdir())


def test_powershell_authority_is_a_fixed_hosted_only_argument():
    text = (ROOT / "tools/nw01/run-build-checks.ps1").read_text(encoding="utf-8")
    leading, hosted, rest = text.partition("    if ($HostedEvidence) {")
    hosted_body, boundary, local_body = rest.partition("    if ([string]::IsNullOrWhiteSpace($SummaryPath))")
    assert hosted and boundary
    assert "--authority" not in leading + local_body
    command = [line.strip() for line in hosted_body.splitlines() if "$issuer run" in line]
    assert command == [
        "$sealed = & $python.Source -E -s -B $issuer run --repo-root $RepoRoot "
        "--temp-root $env:RUNNER_TEMP --authority current-source-v1"
    ]


@pytest.mark.parametrize("variant", ("valid", "foreign-source", "relative-tool", "conflicting-linker"))
def test_private_configure_observation_rejects_foreign_or_ambiguous_paths(
    checkout, tmp_path, variant,
):
    build = tmp_path / "private-build"
    version = json.loads((checkout / PIN).read_bytes())["pinned_dependencies"]["cmake_version"]
    platform = build / "CMakeFiles" / version / "CMakeCXXCompiler.cmake"
    platform.parent.mkdir(parents=True)
    tools = tmp_path / "tool-fixture"
    tools.mkdir()
    fixtures = {}
    for name in ("cl.exe", "link.exe", "ninja.exe", "cmake.exe", "dxc.exe"):
        path = tools / name
        path.write_bytes(("not an executable:" + name).encode())
        fixtures[name] = path
    home = checkout if variant != "foreign-source" else tmp_path
    cache = {
        "CMAKE_HOME_DIRECTORY": home.as_posix(), "CMAKE_CACHEFILE_DIR": build.as_posix(),
        "NW_ACTIVE_TOOLCHAIN_ID": "msvc-ltcg", "NW_BUILD_PROFILE": "release",
        "NW_ENFORCE_PINNED_TOOLCHAIN": "ON", "CMAKE_GENERATOR": "Ninja",
        "CMAKE_COMMAND": fixtures["cmake.exe"].as_posix(),
        "CMAKE_MAKE_PROGRAM": fixtures["ninja.exe"].as_posix(),
        "NW_DXC_EXECUTABLE": fixtures["dxc.exe"].as_posix(),
        **dict(zip(
            ("CMAKE_CACHE_MAJOR_VERSION", "CMAKE_CACHE_MINOR_VERSION", "CMAKE_CACHE_PATCH_VERSION"),
            version.split("."), strict=True,
        )),
    }
    if variant == "conflicting-linker":
        other = tmp_path / "link.exe"
        other.write_bytes(b"foreign exact-name linker bytes")
        cache["CMAKE_LINKER"] = other.as_posix()
    (build / "CMakeCache.txt").write_text(
        "".join(f"{key}:STRING={value}\n" for key, value in cache.items()), encoding="utf-8",
    )
    compiler = fixtures["cl.exe"].as_posix() if variant != "relative-tool" else "cl.exe"
    platform.write_text(
        f'set(CMAKE_CXX_COMPILER "{compiler}")\n'
        f'set(CMAKE_LINKER "{fixtures["link.exe"].as_posix()}")\n',
        encoding="utf-8",
    )
    if variant != "valid":
        with pytest.raises(ValueError):
            verifier._build_cache_observations(checkout, build, "msvc-ltcg", "release", version)
        return
    observed, dxc = verifier._build_cache_observations(checkout, build, "msvc-ltcg", "release", version)
    assert Path(dxc) == fixtures["dxc.exe"]
    assert observed["compiler_metadata_sha256"] == digest(platform.read_bytes())
    assert observed["tools"]["CMAKE_LINKER"]["sha256"] == digest(fixtures["link.exe"].read_bytes())


@pytest.mark.parametrize("stdout,stderr,identity", (
    ("dxcompiler.dll: 1.8 - 1.8.2407.7", "", "1.8.2407.7"),
    ("dxcompiler.dll: 1.8 - 1.8.2407.12", "", "1.8.2407.12"),
    ("dxcompiler.dll: 1.8 - 1.8.2407.12; dxil.dll: 1.8(101.8.2407.7)\r\n", "", "1.8.2407.12"),
    (STOCK_HOSTED_DXC_BANNER, "", "1.8.2407.7"),
    (f"dxcompiler.dll: 1.8 - 1.8.2407.12 ({'aF' * 20})", "", "1.8.2407.12"),
    ("dxcompiler.dll: 1.8 - 1.8.2407", "", None),
    ("dxcompiler.dll: 1.8 - 1.8.2407 (416fab6b5)", "", None),
    ("dxcompiler.dll: 1.8 - 1.8.2407.8", "", None),
    ("dxcompiler.dll: 1.8 - 1.8.2407.12.1", "", None),
    ("dxcompiler.dll: 1.8 - 11.8.2407.12", "", None),
    ("dxcompiler.dll: 1.8 - 1.8.2407.120", "", None),
    ("dxcompiler.dll: 1.8 - 1.8.2407.8; dxil.dll: 1.8(1.8.2407.12)", "", None),
    ("dxil.dll: 1.8 - 1.8.2407.12", "", None),
    ("unrelated", "dxcompiler.dll: 1.8 - 1.8.2407.12", None),
    ("dxcompiler.dll: 1.8 - 1.8.2407.12", "dxcompiler.dll: 1.8 - 1.8.2407.7", None),
    ("dxcompiler.dll: 1.8 - 1.8.2407.12; dxcompiler.dll: 1.8 - 1.8.2407.12", "", None),
    ("dxcompiler.dll: 1.8 - 1.8.2407.7 (416fab)", "", None),
    ("dxcompiler.dll: 1.8 - 1.8.2407.7 (416fab6g5)", "", None),
    ("dxcompiler.dll: 1.8 - 1.8.2407.7 (416fab6b5", "", None),
    (f"dxcompiler.dll: 1.8 - 1.8.2407.7 ({'a' * 41})", "", None),
    ("dxcompiler.dll: 1.8 - 1.8.2407.7 (416fab6b5) (abcdef0)", "", None),
    (STOCK_HOSTED_DXC_BANNER + "; dxcompiler.dll: 1.8 - 1.8.2407.12 (abcdef0)", "", None),
))
def test_private_dxc_banner_uses_only_the_named_compiler_identity(stdout, stderr, identity, tmp_path, monkeypatch):
    import nw01_build_checks_evidence as evidence
    from size_ledger import load_dxc_reported_versions

    approved = load_dxc_reported_versions(ROOT, "1.8.2407")
    dxc = tmp_path / "dxc.exe"

    def fake_run(command, **kwargs):
        assert command == [str(dxc), "--version"] and kwargs["cwd"] == tmp_path
        return subprocess.CompletedProcess(command, 0, stdout, stderr)

    monkeypatch.setattr(evidence.subprocess, "run", fake_run)
    for read in (
        lambda: evidence.dxc_binary_version(dxc, {}, tmp_path, approved),
        lambda: verifier._parse_dxc_binary_identity(stdout, stderr, approved),
    ):
        if identity is None:
            with pytest.raises(ValueError, match=r"dxcompiler\.dll"):
                read()
        else:
            assert read() == identity


@pytest.mark.parametrize("variant", ("consistent", "stock-hosted", "mixed-versions", "different-path", "changed-bytes"))
def test_private_shader_shard_requires_one_bound_dxc_identity_for_all_release_arms(tmp_path, monkeypatch, variant):
    work, measurements = tmp_path / "work", tmp_path / "measurements"
    work.mkdir()
    measurements.mkdir()
    env = verifier._private_build_environment(work)
    dxc = tmp_path / "dxc.exe"
    dxc.write_bytes(b"fixture bytes; never launched")
    other = tmp_path / "different" / "dxc.exe"
    other.parent.mkdir()
    other.write_bytes(dxc.read_bytes())
    dxc_sha = digest(dxc.read_bytes())
    release_arms = ("clang-a", "clang-b", "msvc-a", "msvc-b")
    dxil = b"synthetic DXIL for path and custody test"
    repro = {}
    for arm in release_arms:
        (work / arm / "shaders").mkdir(parents=True)
        (work / arm / "shaders" / "compute_fixture.dxil").write_bytes(dxil)
        for exe_name, fixture in verifier.DEBUG_FIXTURE_IDS.items():
            path = work / arm / "staging" / fixture / exe_name
            path.parent.mkdir(parents=True)
            path.write_bytes(exe_name.encode() + dxil)
            binary = path.read_bytes()
            repro[(arm, fixture)] = (digest(binary), len(binary))
    queried = []

    def cache(repo, build, toolchain, profile, cmake_version):
        exec_path = other if variant == "different-path" and build.name == "msvc-b" else dxc
        return {"tools": {"NW_DXC_EXECUTABLE": {"sha256": dxc_sha, "executable": "dxc.exe"}}}, str(exec_path)

    def run(command, *, cwd, env, **kwargs):
        assert command == [str(dxc), "--version"]
        arm = Path(cwd).name
        assert Path(cwd) == work / "tmp" / arm and cwd == env["TEMP"]
        queried.append(arm)
        if variant == "changed-bytes" and arm == "msvc-b":
            dxc.write_bytes(b"changed after the configured executable was hashed")
        observed = "1.8.2407.7" if variant == "mixed-versions" and arm == "msvc-b" else "1.8.2407.12"
        banner = STOCK_HOSTED_DXC_BANNER if variant == "stock-hosted" else f"dxcompiler.dll: 1.8 - {observed}"
        return subprocess.CompletedProcess(command, 0, banner, "")

    monkeypatch.setattr(verifier, "_build_cache_observations", cache)
    monkeypatch.setattr(verifier.subprocess, "run", run)
    monkeypatch.setattr(verifier, "validate_dxil_container",
                        lambda blob, **unused: {"sha256": digest(blob), "size_bytes": len(blob)})
    monkeypatch.setattr(verifier, "parse_pe64_sections_and_imports", lambda raw: {})
    monkeypatch.setattr(verifier, "measure_nw01_release_closure",
                        lambda repo, path, fixture, raw, pe, inventory:
                        {"sha256": digest(raw), "size_bytes": len(raw)})
    monkeypatch.setattr(verifier, "measure_nw01_build_size", lambda *args, **kwargs: {})
    report = {"checks": {}}
    expected_error = {
        "mixed-versions": "Reported DXC binary identity differs",
        "different-path": "Configured DXC differs",
        "changed-bytes": "Enrolled DXC executable bytes changed",
    }.get(variant)
    version = "1.8.2407.7" if variant == "stock-hosted" else "1.8.2407.12"
    context = {"dxc_path": str(dxc), "dxc_sha256": dxc_sha, "dxc_version": version}
    if expected_error is not None:
        with pytest.raises(ValueError, match=expected_error):
            verifier._measure_private_fixtures(ROOT, work, measurements, report, repro, env, context)
        assert not any(measurements.iterdir())
    else:
        verifier._measure_private_fixtures(ROOT, work, measurements, report, repro, env, context)
        shader = json.loads((measurements / "shader.json").read_bytes())
        assert shader["pinned_dxc_version"] == "1.8.2407"
        assert set(shader["observations"]) == set(release_arms)
        assert {item["measured_dxc_version"] for item in shader["observations"].values()} == {version}
        assert str(dxc) not in json.dumps(shader)
    assert queried == list(release_arms[:-1] if variant == "different-path" else release_arms)


@pytest.mark.parametrize("failed", (None, *REQUIRED, "concrete_failures"))
def test_legacy_buildchecks_keeps_original_nonphysical_gate(checkout, monkeypatch, failed):
    def legacy_full(repo, **kwargs):
        assert repo == checkout
        assert kwargs == {"gpu_fixtures_available": False}
        report = passed_report(full_baseline_passed=True)
        if failed == "concrete_failures":
            report[failed] = ["concrete failure from legacy Full implementation"]
        elif failed == REQUIRED[-1]:
            report["checks"]["size_ledgers"]["contracts_valid"] = False
        elif failed is not None:
            report["checks"][failed]["passed"] = 1  # equality to True is not enough
        return 2, report

    monkeypatch.setattr(verifier, "run_full_mode", legacy_full)
    code, report = verifier.run_build_checks_mode(checkout)
    assert code == (0 if failed is None else 1)
    assert report["mode"] == "BuildChecks"
    assert report["required_check_names"] == list(REQUIRED[:-1])
    assert report["missing_required_checks"] == (
        [] if failed in (None, "concrete_failures") else [failed]
    )
    assert report["full_baseline_passed"] is False
    assert report["build_checks_passed"] is (failed is None)


def test_forward_spelled_unc_cannot_leak_into_publication():
    import nw01_build_checks_evidence as custody
    payload = json.dumps({"diagnostic": "log //server/share"}).encode("utf-8")
    with pytest.raises(ValueError, match="private path"):
        custody.reject_private_paths(payload, ())


@pytest.mark.parametrize("case,expected", (
    ("observation path", "BuildChecks evidence: member path check failed"),
    ("observation handle", "BuildChecks evidence: member handle check failed"),
    ("issuer identity", "BuildChecks evidence: member identity/metadata check failed"),
    ("issuer length", "BuildChecks evidence: member length check failed"),
    ("trusted issuer", "BuildChecks evidence: tracked pin bytes differ"),
    ("nonfinite JSON", "BuildChecks evidence: nonfinite JSON scalar"),
    ("prefixed secret", "ValueError"),
    ("prefixed spoof", "ValueError"),
    ("unknown typed reason", "BuildChecks evidence: operation failed"),
    ("malformed stage", "BuildChecks evidence: operation failed"),
))
def test_cli_exposes_only_closed_issuer_or_custody_diagnostics(case, expected, tmp_path, monkeypatch, capsys):
    import nw01_build_checks_evidence as evidence
    import nw01_build_observations as observations

    stages = evidence.custody.Stage
    private = str(tmp_path / "private-token")
    member = tmp_path / "snapshot"
    member.write_bytes(b"ABC")

    def fail(**_):
        if case == "observation path":
            observations._read(tmp_path / "missing", 3)
        if case == "observation handle":
            def unavailable(*_args):
                raise OSError(private)
            monkeypatch.setattr(observations.os, "open", unavailable)
            observations._read(member, 3)
        if case == "issuer identity":
            error = evidence.custody.CustodyError(stages.IDENTITY)
            error.args = (private,)
            raise error
        if case == "issuer length":
            evidence.snapshot(member, 2)
        if case == "malformed stage":
            error = evidence.custody.CustodyError(stages.PATH)
            error.stage = private
            raise error
        if case == "trusted issuer":
            evidence.need(False, "tracked pin bytes differ")
        if case == "nonfinite JSON":
            evidence.document(b'{"scalar": NaN}')
        if case == "prefixed spoof":
            raise ValueError("BuildChecks evidence: tracked pin bytes differ")
        if case == "unknown typed reason":
            error = evidence._IssuerCheckError(private)
            error.args = (f"BuildChecks evidence: {private}",)
            raise error
        raise ValueError(f"BuildChecks evidence: {private}")

    monkeypatch.setattr(evidence, "prepare", fail)
    monkeypatch.setattr(sys, "argv", ["nw01_build_checks_evidence.py", "prepare",
                                      "--repo-root", ".", "--temp-root", "."])
    with pytest.raises(SystemExit) as caught:
        evidence.main()
    result = capsys.readouterr()
    assert caught.value.code == 1
    assert not result.out and result.err == expected + "\n" and private not in result.err
