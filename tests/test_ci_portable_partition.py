import copy
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ci"))

import portable_partition as pp
from portable_tests import check_collection


def reviewed_nodes():
    return (ROOT / "ci" / "required-portable-nodes.txt").read_text(encoding="utf-8").splitlines()


def owned(nodes):
    rules = pp.read_json(ROOT / "ci" / "test-ownership.v1.json")
    return check_collection(nodes, rules, reviewed_nodes())


def test_reviewed_partition_is_exact_complete_and_order_invariant():
    nodes = reviewed_nodes()
    current = pp.plan_partition(nodes, owned(nodes))
    assert pp.plan_partition(reversed(nodes), owned(nodes)) == current
    assert set(current["shards"]) == set(pp.ROLES)
    emitted = [node for shard in current["shards"].values() for node in shard]
    assert len(emitted) == len(set(emitted)) == len(nodes)
    assert set(emitted) == set(nodes)
    assert all(node in current["shards"][role] for node, role in pp.ANCHORS.items())
    assert current["partition_sha256"] == pp.digest(
        {k: v for k, v in current.items() if k != "partition_sha256"})
    assert max(current["predicted_ms"].values()) - min(current["predicted_ms"].values()) <= 500


def test_timing_data_does_not_select_old_or_filter_new_nodes(tmp_path):
    nodes = reviewed_nodes()
    extra = "tests/test_ci_portable_partition.py::test_new_node[opaque::ID]"
    foreign = "tests/test_ci_portable_partition.py::test_old_node"
    data = pp.read_json(pp.TIMING)
    data["node_ms"][foreign] = 100
    timing = tmp_path / "timing.json"
    timing.write_text(json.dumps(data), encoding="utf-8")
    result = pp.plan_partition(nodes + [extra], owned(nodes + [extra]), timing)
    emitted = [node for shard in result["shards"].values() for node in shard]
    assert emitted.count(extra) == 1
    assert foreign not in emitted


def test_partition_fails_without_ownership_or_mandatory_placement():
    nodes = reviewed_nodes()
    owners = owned(nodes)
    with pytest.raises(ValueError, match="duplicate"):
        pp.plan_partition(nodes + [nodes[0]], owners)
    with pytest.raises(ValueError, match="ownership"):
        pp.plan_partition(nodes, {k: v for k, v in owners.items() if k != nodes[0]})
    with pytest.raises(ValueError, match="placements missing"):
        pp.plan_partition((n for n in nodes if n != pp.CHECKER_NODE),
                          {k: v for k, v in owners.items() if k != pp.CHECKER_NODE})


def test_timing_rejects_bad_provenance_weights_and_duplicate_keys(tmp_path):
    timing = tmp_path / "weights.json"
    data = pp.read_json(pp.TIMING)
    for key, bad in [("default_ms", True), ("node_ms", {"../foreign::node": 500}),
                     ("baseline", {**data["baseline"], "revision": "main"})]:
        malformed = copy.copy(data)
        malformed[key] = bad
        timing.write_text(json.dumps(malformed), encoding="utf-8")
        with pytest.raises(ValueError, match="invalid portable timing"):
            pp.read_weights(timing)
    timing.write_text('{"portable": 1, "portable": 2}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate JSON key"):
        pp.read_weights(timing)
