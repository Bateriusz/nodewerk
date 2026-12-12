"""Pure single-group observation and native build-policy tests; never host evidence."""
from copy import deepcopy
from pathlib import Path

import pytest

from tools.ci import native_build_limits
from tools.ci import windows_resource_review as resource


def query(*values):
    return {"status": "present" if values else "absent", "values": list(values)}


def sample(n=4, *, cpus=None, active=None):
    active = list(range(n)) if active is None else active
    process = active if cpus is None else cpus
    return {"schema": resource.OBSERVATION, "platform": "win32", "python": "CPython 3.12",
            "process_id": 123, "sequence": 4, "system_groups": [0], "process_groups": [0],
            "host_logical": n, "system_mask": sum(1 << i for i in active),
            "process_mask": sum(1 << i for i in process),
            "default_cpu_ids": query(), "default_group_masks": query(),
            "system_cpu_sets": query(*[
                {"id": 100+i, "group": 0, "logical": i, "allocated": False, "allocated_to_target": False}
                for i in active]),
            "job": {"membership": "outside", "immediate_query": "not-applicable", "flags": None, "value": None},
            "memory": {"physical_total": 16*resource.GIB, "physical_available": 12*resource.GIB,
                       "process_commit_available": 11*resource.GIB, "job_commit_available": None}}


def request(outer=1, ninja=1, **changes):
    return {"schema": resource.REQUEST, "kind": "native-cpu-build", "outer": outer, "ninja": ninja,
            "independent_work": 4, "allow_unresolved_ancestors": False, "reserve_bytes": 2*resource.GIB,
            "ram_per_worker": 2*resource.GIB, "commit_per_worker": 2*resource.GIB} | changes


def result(before, policy=None, *, after=None):
    return resource.review(policy or request(), before,
                           after if after is not None else deepcopy(before) | {"sequence": before["sequence"] + 1})


def job(flags=0, value=0):
    return {"membership": "inside", "immediate_query": "sampled", "flags": flags, "value": value}


@pytest.mark.parametrize(("n", "outer", "inner"), [(1, 1, 1), (2, 2, 1), (4, 2, 2), (8, 2, 2)])
def test_fixture_eligible_logical_ids_are_not_numerical_worker_defaults(n, outer, inner):
    active = list(range(0, n * 2, 2))
    observation = sample(n, active=active)
    decision = result(observation, request(outer, inner))
    assert decision["fixture_fit"] and decision["enabled"] is False
    assert decision["requested"] == decision["effective_if_fixture_fits"] == {"outer": outer, "ninja": inner}
    assert decision["observed"]["eligible_logical_ids"] == active
    assert decision["observed"]["host_logical"] == n
    assert decision["source"] == "unverified-local-fixture"
    assert "no stock or hosted" in decision["claim"]


def test_exact_masks_intersection_and_reserved_away_cpu_sets():
    observation = sample(8, cpus=[0, 1, 2, 3, 4, 5])
    observation["default_cpu_ids"] = query(102, 104, 105, 106)
    observation["default_group_masks"] = query({"group": 0, "mask": sum(1 << i for i in (2, 4, 5, 6))})
    for row in observation["system_cpu_sets"]["values"]:
        if row["logical"] in (4, 5):
            row["allocated"] = True
            row["allocated_to_target"] = row["logical"] == 4
    assert result(observation, request(2))["observed"]["eligible_logical_ids"] == [2, 4]
    denial = result(observation, request(2, 2))
    assert not denial["fixture_fit"] and denial["effective_if_fixture_fits"] is None


@pytest.mark.parametrize("key", ["default_cpu_ids", "default_group_masks", "system_cpu_sets"])
def test_successful_empty_query_is_never_the_same_as_failed_query(key):
    observation = sample(4)
    observation[key] = query()
    assert result(observation, request(2))["fixture_fit"]
    observation[key] = {"status": "error", "values": None}
    decision = result(observation)
    assert not decision["fixture_fit"] and "query failed" in decision["reason"]


def test_defaults_without_system_inventory_are_contradictory():
    observation = sample()
    observation["default_cpu_ids"] = query(100)
    observation["system_cpu_sets"] = query()
    with pytest.raises(resource.InvalidObservation, match="empty CPU set"):
        result(observation)


def test_conflicting_cpu_set_views_or_unknown_ids_are_not_silently_fallback():
    observation = sample()
    observation["default_cpu_ids"] = query(100)
    observation["default_group_masks"] = query({"group": 0, "mask": 0b0010})
    with pytest.raises(resource.InvalidObservation, match="disagree"):
        result(observation)
    observation["default_cpu_ids"] = query(999)
    with pytest.raises(resource.InvalidObservation, match="unresolved"):
        result(observation)


def test_all_reserved_elsewhere_or_unresolved_processor_groups_are_ineligible():
    observation = sample()
    for row in observation["system_cpu_sets"]["values"]:
        row["allocated"] = True
    assert "no logical" in result(observation)["reason"]
    observation["system_groups"] = [0, 1]
    assert "multi-group" in result(observation)["reason"]
    observation["process_groups"] = None
    assert "group discovery failed" in result(observation)["reason"]


def test_known_immediate_upper_bound_only_rejects_and_cannot_grant_allocation():
    fixture = sample(4) | {"job": job(5, 5000)}
    denied = result(fixture, request(2, 2, allow_unresolved_ancestors=True))
    assert not denied["fixture_fit"] and "immediate Job ceiling" in denied["reason"]
    assert denied["observed"]["immediate_rate_optimistic_upper"] == "2"
    default = result(fixture, request(1, 2))
    assert not default["fixture_fit"] and "unknown ancestor" in default["reason"]
    limited = result(fixture, request(1, 2, allow_unresolved_ancestors=True))
    assert limited["fixture_fit"] and limited["observed"]["job_scope"] == "ancestor-unresolved"
    assert limited["enabled"] is False
    # A fractional upper limit is not rounded up into a fictitious minimum slot.
    fixture["job"] = job(5, 2000)
    assert result(fixture, request(1, allow_unresolved_ancestors=True))["observed"][
        "immediate_rate_optimistic_upper"] == "4/5"
    assert not result(fixture, request(1, allow_unresolved_ancestors=True))["fixture_fit"]


@pytest.mark.parametrize(("flags", "value", "mode", "upper"), [
    (0, 0, "disabled", None), (3, 7, "weight-not-capacity", None),
    (1, 7500, "soft-rate-not-hard-cap", None), (17, (6500<<16) | 500, "min-max-ceiling", "13/5"),
])
def test_ambiguous_parent_balances_and_weight_modes_remain_distinct(flags, value, mode, upper):
    fixture = sample() | {"job": job(flags, value)}
    observed = result(fixture, request(1, allow_unresolved_ancestors=True))["observed"]
    assert observed["immediate_rate_mode"] == mode and observed["immediate_rate_optimistic_upper"] == upper
    assert not result(fixture, request(2, 2, allow_unresolved_ancestors=True))["fixture_fit"]


def test_unavailable_job_api_is_distinct_from_unknown_ancestor():
    fixture = sample()
    fixture["job"] = {"membership": "error", "immediate_query": "not-applicable", "flags": None, "value": None}
    assert "membership unavailable" in result(fixture, request(1, allow_unresolved_ancestors=True))["reason"]
    fixture["job"] = {"membership": "inside", "immediate_query": "error", "flags": None, "value": None}
    assert "immediate Job CPU-rate query failed" in result(fixture)["reason"]
    fixture["job"] = job(21, 10000)
    with pytest.raises(resource.InvalidObservation, match="unsupported"):
        result(fixture)


def test_latest_memory_drop_and_prior_visible_job_cap_are_never_hidden():
    before = sample()
    after = deepcopy(before) | {"sequence": 5}
    after["memory"]["physical_available"] = 5*resource.GIB
    denied = result(before, request(2, 2), after=after)
    assert "headroom" in denied["reason"] and denied["effective_if_fixture_fits"] is None
    before["job"] = deepcopy(job())
    after = deepcopy(before) | {"sequence": 5}
    before["memory"]["job_commit_available"] = resource.GIB
    denied = result(before, request(1, allow_unresolved_ancestors=True), after=after)
    assert not denied["fixture_fit"] and "headroom" in denied["reason"]


def test_missing_commit_headroom_or_stock_1x4_floor_blocks_fixture():
    fixture = sample()
    fixture["memory"]["process_commit_available"] = None
    assert "headroom unavailable" in result(fixture)["reason"]
    fixture = sample()
    fixture["memory"]["physical_available"] = 7*resource.GIB
    assert "1x4" in result(fixture, request(1, 4))["reason"]
    fixture = sample()
    fixture["memory"]["physical_total"] = 13*resource.GIB
    assert "1x4" in result(fixture, request(1, 4))["reason"]


def test_changes_or_inadequate_independent_work_do_not_downgrade_policy():
    before = sample()
    after = deepcopy(before) | {"sequence": 5, "process_mask": 7}
    assert "changed between" in result(before, after=after)["reason"]
    denied = result(before, request(2, 1, independent_work=1))
    assert denied["requested"] == {"outer": 2, "ninja": 1}
    assert denied["effective_if_fixture_fits"] is None
    with pytest.raises(resource.InvalidObservation, match="adjacent"):
        result(before, after=deepcopy(before) | {"sequence": 7})


def test_native_limits_unmodified_and_warp_is_ineligible():
    assert native_build_limits.WORKER_CHOICES == (1, 2)
    assert native_build_limits.JOB_CHOICES == (1, 2, 4) and native_build_limits.MAX_NINJA_SLOTS == 4
    assert native_build_limits.validate_dimensions(2, 2) is None
    for policy in (request(2, 4), request(4, 1), request(True), request(kind="warp-readback")):
        with pytest.raises(ValueError):
            result(sample(8), policy)
    root = Path(__file__).resolve().parents[1]
    for path in (root / ".github/workflows").glob("*.yml"):
        assert "windows_resource_review" not in path.read_text(encoding="utf-8")
