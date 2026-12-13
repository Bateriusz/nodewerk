"""Exercise real xdist reports; synthetic controls never qualify hosted work."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
pytest.importorskip("xdist")
from tools.ci import portable_xdist as xdist

SOURCE = """import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import pytest

@pytest.fixture
def skip_setup():
    pytest.skip("on setup")

@pytest.fixture
def isolated(tmp_path):
    probe = tmp_path / "owned.txt"
    worker = os.environ["PYTEST_XDIST_WORKER"]
    assert Path(tempfile.gettempdir()).name == f"popen-{worker}-process"
    assert os.environ["CMAKE_BUILD_PARALLEL_LEVEL"] == "1"
    assert os.environ["NW_CI_CPU_SLOTS"] == os.environ["CTEST_PARALLEL_LEVEL"] == "1"
    probe.write_text(worker, encoding="utf-8")
    return probe

def test_sibling_a(isolated):
    _rendezvous(isolated, "a", "b")
def test_sibling_b(isolated):
    _rendezvous(isolated, "b", "a")
def _rendezvous(isolated, mine, other):
    root = Path.cwd()
    shared = Path(os.environ["NW_CI_PORTABLE_SHARED_ROOT"]).resolve(strict=True)
    assert shared.is_dir()
    assert shared == Path(tempfile.gettempdir()).resolve().parent.parent / "shared-readers"
    (root / (mine + ".shared")).write_text(str(shared), encoding="utf-8")
    (root / mine).write_text(str(isolated), encoding="utf-8")
    deadline = time.monotonic() + 5
    while not (root / other).exists():
        if time.monotonic() > deadline:
            pytest.fail("two independent worker executions did not overlap")
        time.sleep(0.01)
    assert (root / other).read_text(encoding="utf-8") != str(isolated)
    assert (root / (other + ".shared")).read_text(encoding="utf-8") == str(shared)

def test_setup(skip_setup): pass
def test_call(): pytest.skip("on call")

def test_subtests(subtests):
    for i in range(2):
        with subtests.test(i=i):
            assert i >= 0
    if os.getenv("SUBSKIP"):
        with subtests.test(s=True):
            pytest.skip("unapproved subtest skip")

def test_crash():
    assert "NW56_NEUTRAL_NATIVE_QUALIFICATION" not in os.environ
    if os.getenv("CRASH"):
        os._exit(17)

def test_omitted():
    raise AssertionError("foreign selected node")
"""
NODES = ["test_cases.py::test_" + k for k in (
    "sibling_a", "sibling_b", "setup", "call", "subtests", "crash", "omitted")]
EXPECTED = [NODES[i] for i in (0, 2, 1, 3, 4, 5)]
SKIPS = dict(zip(NODES[2:4], ["on setup", "on call"]))

COMMAND = '''
import json
import os
from pathlib import Path
from tools.ci.portable_xdist import run
prior_qualification = os.environ.get("NW56_NEUTRAL_NATIVE_QUALIFICATION")
run(root=Path.cwd(), selectors=["test_cases.py"], owned_nodes=json.loads(all_nodes),
    selected=json.loads(selected), output=Path("evidence"), workers=2,
    allowed_skips=json.loads(skips))
assert os.environ.get("NW56_NEUTRAL_NATIVE_QUALIFICATION") == prior_qualification
'''


def run_actual(tmp_path, mode=None, *, nested_test=False, preload_xdist=False):
    (tmp_path / "test_cases.py").write_text(SOURCE, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTEST_ADDOPTS": "--collect-only",
           "NW56_NEUTRAL_NATIVE_QUALIFICATION": "hosted-v1"}
    # The controlled runner probe has an isolated checkout and fixed two workers,
    # not the hosted CLI. Exercise inherited denial separately below.
    for k in ("PYTEST_XDIST_WORKER", "NODEWERK_XDIST_NESTED"):
        env.pop(k, None)
    if mode:
        env[mode] = "1"
    if nested_test:
        env["NODEWERK_XDIST_NESTED"] = "1"
    definitions = {"all_nodes": NODES, "selected": EXPECTED, "skips": SKIPS}
    code = "\n".join(f"{key}={json.dumps(json.dumps(value))}" for key, value in definitions.items())
    if preload_xdist:
        # Match the real focused controller after an earlier pytest collection.
        code += "\nimport xdist.plugin"
    result = subprocess.run([sys.executable, "-B", "-c", code + "\n" + COMMAND],
                            env=env, cwd=tmp_path, capture_output=True, text=True, timeout=20)
    path = tmp_path / "evidence/audit.json"
    return result, json.loads(path.read_text()) if path.is_file() else None


@pytest.mark.parametrize("preload_xdist", [False, True])
def test_real_workers_audit_order_phases_and_private_paths(tmp_path, preload_xdist):
    result, audit = run_actual(tmp_path, preload_xdist=preload_xdist)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PytestAssertRewriteWarning" not in result.stdout + result.stderr
    assert set(audit["workers"]) == {"gw0", "gw1"}
    assert audit["tests"][NODES[0]]["reports"][0]["worker"] != audit["tests"][NODES[1]]["reports"][0]["worker"]
    assert [r["when"] for r in audit["tests"][NODES[2]]["reports"]] == ["setup", "teardown"]
    assert [r["when"] for r in audit["tests"][NODES[3]]["reports"]] == ["setup", "call", "teardown"]
    assert sum(r["subtest"] for r in audit["tests"][NODES[4]]["reports"]) == 2
    assert (tmp_path / "evidence/junit.xml").is_file()
    assert NODES[-1] not in audit["tests"]
    shared = Path((tmp_path / "a.shared").read_text(encoding="utf-8"))
    assert shared == Path((tmp_path / "b.shared").read_text(encoding="utf-8"))
    assert not shared.exists(), "controller-owned reader scratch survived cleanup"
    duplicate = copy.deepcopy(audit)
    duplicate["tests"][NODES[0]]["reports"].append(duplicate["tests"][NODES[0]]["reports"][-1])
    with pytest.raises(ValueError, match="parent phase"):
        xdist.validate_record(duplicate, EXPECTED, SKIPS, 2)
    foreign = copy.deepcopy(audit)
    foreign["tests"][NODES[0]]["reports"][0]["index"] = 1
    with pytest.raises(ValueError, match="foreign collection index"):
        xdist.validate_record(foreign, EXPECTED, SKIPS, 2)


@pytest.mark.parametrize("mode,reason", [("SUBSKIP", "unexpected skip"), ("CRASH", "nonpassing")])
def test_real_worker_crash_or_skipped_subtest_is_not_green(tmp_path, mode, reason):
    result, audit = run_actual(tmp_path, mode)
    assert result.returncode != 0 and reason in result.stderr, result.stdout + result.stderr
    assert set(audit["workers"]) == {"gw0", "gw1"}


def test_nested_hosted_launcher_fails_before_output(tmp_path):
    result, audit = run_actual(tmp_path, nested_test=True)
    assert result.returncode != 0 and audit is None
    assert "cannot start runner-sized pytest" in result.stderr


PROJECT_FIXTURE_PROBE = """import time
from pathlib import Path
from test_ci_development import test_diagnostic_bundle_contains_only_bound_general_outputs as _stage_diagnostic_fixture
import test_nw06_export as discovery


def _wait_for(path):
    deadline = time.monotonic() + 10
    while not path.exists():
        assert time.monotonic() < deadline, "two independent xdist workers did not overlap"
        time.sleep(0.01)


def test_publish_fake_diagnostic_fixture(tmp_path):
    _stage_diagnostic_fixture(tmp_path)
    artifact = tmp_path / "out/bundle/diagnostic/nw_package_player_fixture.exe"
    assert artifact.read_bytes() == b"MZfixture"
    Path("fixture-ready").write_text(str(artifact), encoding="utf-8")
    _wait_for(Path("fixture-read"))


def test_discover_only_repository_owned_package_player(monkeypatch):
    ready = Path("fixture-ready")
    _wait_for(ready)
    try:
        fake = Path(ready.read_text(encoding="utf-8"))
        assert fake.read_bytes() == b"MZfixture", "the real producer must still be alive"
        monkeypatch.delenv("NW04_FIXTURE", raising=False)
        monkeypatch.setattr(discovery, "REPO_ROOT", Path.cwd())
        assert discovery._player_fixture() is None, "repository fixture lookup admitted a peer worker product"
    finally:
        Path("fixture-read").touch()
"""
FIXTURE_PROBE_NODES = ["test_cases.py::test_publish_fake_diagnostic_fixture",
                       "test_cases.py::test_discover_only_repository_owned_package_player"]


def run_fixture_probe(tmp_path, temp_location):
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (worktree / "test_cases.py").write_text(PROJECT_FIXTURE_PROBE, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(ROOT), str(ROOT / "tests"))),
           "GITHUB_ACTIONS": "true", "RUNNER_TEMP": str(temp_location)}
    # This independent fixture probe must also work without the opt-in.
    for key in ("PYTEST_XDIST_WORKER", "NODEWERK_XDIST_NESTED", "NW56_NEUTRAL_NATIVE_QUALIFICATION"):
        env.pop(key, None)
    code = ("all_nodes = " + repr(json.dumps(FIXTURE_PROBE_NODES)) + "\n"
            "selected = all_nodes\nskips = '{}'\n" +
            COMMAND.replace('output=Path("evidence")', 'output=Path("build/nw53-shard")'))
    result = subprocess.run([sys.executable, "-B", "-c", code], env=env, cwd=worktree,
                            capture_output=True, text=True, timeout=30)
    return result, worktree


def test_hosted_workers_keep_synthetic_fixture_out_of_repository_discovery(tmp_path):
    outside = tmp_path / "runner-temp"
    outside.mkdir()
    result, worktree = run_fixture_probe(tmp_path, outside)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((worktree / "build/nw53-shard/audit.json").read_text(encoding="utf-8"))
    assert {test["reports"][0]["worker"] for test in report["tests"].values()} == {"gw0", "gw1"}
    fabricated = Path((worktree / "fixture-ready").read_text(encoding="utf-8"))
    assert fabricated.is_relative_to(outside)
    assert not fabricated.exists(), "owned worker scratch survived cleanup"
    assert (worktree / "build/nw53-shard/junit.xml").is_file()


def test_hosted_workers_reject_repository_or_relative_runner_temp(tmp_path):
    for i in range(2):
        case = tmp_path / str(i)
        case.mkdir()
        placed = case / "worktree" if i == 0 else Path("relative-scratch")
        result, worktree = run_fixture_probe(case, placed)
        assert result.returncode != 0 and "RUNNER_TEMP" in result.stderr
        assert not (worktree / "build/nw53-shard").exists()
