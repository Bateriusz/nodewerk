"""Required harness partition, fail-closed result audit and planner coverage."""
import json
from pathlib import Path
import sys
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/ci"))
import native_harness_partition as harness
from test_ci_product_plan import plan, states, pp


def test_native_harness_partition_preserves_all_original_nodes():
    nodes = (ROOT / "ci/native-harness-nodes.txt").read_text().splitlines()
    manifest = json.loads((ROOT / "ci/native-harness-parallel.v1.json").read_text())
    groups = harness.partition(nodes, manifest)
    assert set(groups) == {*harness.SHARDS, harness.RESIDUAL}
    assert sorted(n for group in groups.values() for n in group) == sorted(nodes)
    assert all(any(name in node for node in groups[harness.RESIDUAL]) for name in (
        "test_bootstrap_reuses_already_correct_installations",
        "test_real_dxc_presented_output_uses_the_shared_raw_uav",
        "test_actual_authoring_offline_wait_cli_admission_and_fence_control_flow"))
    extra = "tests/test_future.py::test_new"
    assert extra in harness.partition(nodes + [extra], manifest)[harness.RESIDUAL]
    manifest["shards"][harness.SHARDS[1]].append(groups[harness.SHARDS[0]][0])
    with pytest.raises(ValueError, match="duplicate or unknown"):
        harness.partition(nodes, manifest)


def test_native_harness_parallel_jobs_are_required_only_for_core():
    for event in ("pull_request", "workflow_dispatch", "schedule", "push"):
        for files in (["docs/ci-routing.md"], ["src/player/package_player.cpp"]):
            p = plan(files, event=event)
            assert all(p["jobs"][role] == p["groups"]["core"] for role in harness.SHARDS)
            pp.verdict(p, states(p))
            if p["groups"]["core"]:
                for role in harness.SHARDS:
                    needs = states(p)
                    needs[role]["result"] = "skipped"
                    with pytest.raises(ValueError, match=role):
                        pp.verdict(p, needs)


@pytest.mark.parametrize("defect", ["missing", "duplicate", "foreign", "failed", "skip"])
def test_harness_audit_rejects_nonpassing_shard(defect):
    node = "tests/test_fixture.py::test_control"
    a = harness.Audit()
    a.nodes = [node]
    a.reports[node] = [("setup", "passed"), ("call", "passed"), ("teardown", "passed")]
    a.validate([node])
    if defect == "missing":
        a.reports[node].pop()
    elif defect == "duplicate":
        a.reports[node].append(("call", "passed"))
    elif defect == "foreign":
        a.nodes.append("foreign")
    elif defect == "failed":
        a.reports[node][1] = ("call", "failed")
    else:
        a.reports[node][1] = ("call", "skipped")
    with pytest.raises(ValueError):
        a.validate([node])
    if defect == "skip":
        a.validate([node], allow_skip=True)
