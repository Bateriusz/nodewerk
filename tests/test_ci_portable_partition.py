import copy
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ci"))

import portable_partition as pp
from portable_tests import check_collection
import demo_validation as demo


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
    assert set(pp.RETAINED_WIRE_NODES) <= set(nodes)
    assert sum(set(pp.RETAINED_WIRE_NODES) <= set(shard)
               for shard in current["shards"].values()) == 1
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


def test_demo_policy_partitions_reviewed_inventory_without_silently_dropping_engine_nodes():
    policy = demo.load()
    engine = reviewed_nodes()
    inventory = engine + policy["required_nodes"]
    deferred = demo.classify(inventory, engine, policy)
    owners = owned(inventory)
    data = pp.plan_partition(inventory, owners, deferred=deferred)
    emitted = [n for shard in data["shards"].values() for n in shard]
    assert set(deferred) == set(policy["required_nodes"])
    assert len(emitted) == len(set(emitted)) == len(engine)
    assert set(emitted) == set(engine)
    assert set(data["owners"]) == set(inventory)
    assert data["deferred"] == deferred
    assert pp.CHECKER_NODE in data["shards"][pp.ROLES[0]]
    assert "tests/test_nw20_composition.py::test_cube_composition_matches_locked_clock_and_score" in deferred
    assert "tests/test_nw06_raster_spatial_source.py::test_real_windows_neutral_spatial_studio_export_and_native_reader" in emitted
    assert "tests/test_ci_bunt_film_native.py::test_command_journal_is_bounded_and_rejects_invalid_transitions" in emitted


def test_demo_policy_keeps_new_engine_nodes_and_classifies_optional_sample_nodes(tmp_path):
    policy = demo.load()
    engine = reviewed_nodes()
    optional = "samples/candytron/test_candytron_start004_controls.py::ClockControls::test_future_reference"
    generic = "tests/test_nw06_projection_track.py::test_future_engine_operator"
    function = "tests/test_nw06_raster_spatial_source.py::test_real_dxc_current_candytron_profiles_bind_actual_source"
    future = function + "[future-case]"
    assert function in policy["functions"] and future not in policy["required_nodes"]
    inventory = engine + policy["required_nodes"] + [optional, generic, future]
    deferred = demo.classify(inventory, engine, policy)
    data = pp.plan_partition(inventory, owned(inventory), deferred=deferred)
    assert optional in deferred and generic not in deferred
    assert sum(generic in shard for shard in data["shards"].values()) == 1
    assert future not in deferred
    assert sum(future in shard for shard in data["shards"].values()) == 1
    enrolled = copy.deepcopy(policy)
    enrolled["required_nodes"] = sorted([*enrolled["required_nodes"], future])
    path = tmp_path / "reviewed-policy.json"
    path.write_text(json.dumps(enrolled), encoding="utf-8")
    reviewed = demo.classify(inventory, engine, demo.load(path))
    assert reviewed[future] == policy["functions"][function]
    reviewed_plan = pp.plan_partition(inventory, owned(inventory), deferred=reviewed)
    assert all(future not in shard for shard in reviewed_plan["shards"].values())
    assert all(optional not in shard for shard in data["shards"].values())
    retired = policy["required_nodes"][0]
    with pytest.raises(ValueError, match="missing reviewed"):
        demo.classify([n for n in inventory if n != retired], engine, policy)
    with pytest.raises(ValueError, match="overlap"):
        demo.classify(inventory, engine + [retired], policy)
    with pytest.raises(ValueError, match="placements missing"):
        pp.plan_partition(inventory, owned(inventory), deferred={**deferred, pp.CHECKER_NODE: "illegal"})


def test_demo_policy_rejects_broad_modules_and_unaccounted_selectors(tmp_path):
    policy = demo.load()
    path = tmp_path / "policy.json"
    changed = copy.deepcopy(policy)
    changed["modules"]["tests/test_nw06_projection_track.py"] = "illegal broad exclusion"
    path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="exact sample"):
        demo.load(path)
    changed = copy.deepcopy(policy)
    changed["functions"]["tests/test_nw06_projection_track.py::test_unreviewed"] = "not accounted"
    path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="unaccounted"):
        demo.load(path)
