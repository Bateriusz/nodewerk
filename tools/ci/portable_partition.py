"""Deterministic, reviewed partition for one complete portable pytest pass.

Timing data advises placement; the complete independently collected ownership
inventory and explicit reviewed demo deferrals determine coverage. No timing
input can select or drop tests.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any, Iterable, Mapping


ROOT = Path(__file__).resolve().parents[2]
TIMING = ROOT / "ci" / "portable-timing.v1.json"
ROLES = ("portable-debris", "portable-theta", "portable-stairwell")
CHECKER_NODE = "tests/test_nw06_export.py::test_exported_package_passes_native_capability_check"
# Existing role IDs are compatibility identities, not demo owners.
ANCHORS = {CHECKER_NODE: ROLES[0]}
# Co-locate cases sharing a freshly built public reader. The chosen shard is
# still dynamic; each node remains an independent xdist work item.
RETAINED_WIRE_NODES = (
    "tests/test_nw06_raster_group_values.py::test_grouped_package_readers_validate_the_complete_shared_bank",
    "tests/test_nw06_retained_wire.py::test_retained_wire_ownership_requires_complete_init_frame_and_owned_views[rdl1]",
    "tests/test_nw06_retained_wire.py::test_retained_wire_ownership_requires_complete_init_frame_and_owned_views[rdl2]",
    "tests/test_nw06_retained_wire.py::test_retained_wire_ownership_requires_complete_init_frame_and_owned_views[rdl3]",
    "tests/test_nw06_retained_wire.py::test_retained_wire_ownership_requires_complete_init_frame_and_owned_views[rdl4]",
    "tests/test_nw06_retained_geometry_recipe.py::test_receiver_primitive_swap_and_malformed_recipe_reject_in_public_readers[neutral]",
    "tests/test_nw06_groups_wire.py::test_same_resealed_bytes_through_both_readers",
    "tests/test_nw06_groups_wire.py::test_group_and_source8_banks_relocate_in_distinct_contexts",
    "tests/test_nw06_groups_wire.py::test_group_and_sampled_recipe_owners_cannot_cross_banks",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_binds_relocated_prototypes_and_reentry",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[batch-ordinal-alias]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[charged-work-overflow]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[foreign-prototype-owner]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[late-prototype-upload]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[opaque-instance-count]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[opaque-role]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[partial-prototype-span]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[prototype-descriptor-role]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[prototype-root-register-alias]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[repeated-main-clear]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[reserved-header]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[reserved-row]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[same-sized-image-donor]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[same-sized-shadow-face-donor]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[same-typed-init-owner-donor]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[shadow-outside-light-set]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[shared-arguments]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[shell-instance-limit]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[stored-count-disagrees]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_rejects_same_hostile_rdl7_bytes[wrong-prototype-role]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_round_trips_rdl7[empty-casters]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_round_trips_rdl7[no-shadows]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_round_trips_rdl7[ordinary]",
    "tests/test_nw06_ordered_surfaces_wire.py::test_public_cpp_reader_round_trips_rdl7[sparse]",
    "tests/test_nw06_retained_composition_delivery.py::test_actual_source_lowering_passes_both_readers_and_preserves_live_lifetimes",
    "tests/test_nw06_retained_composition_delivery.py::test_linker_relocates_all_directories_and_reuses_exact_return_bank",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_public_readers_keep_live_mixed_banks[empty-casters]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_public_readers_keep_live_mixed_banks[mixed]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_public_readers_keep_live_mixed_banks[no-shadows]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_public_readers_keep_live_mixed_banks[one-owner]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[deformed-entry-mismatch]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[draw-future-state]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[draw-instance-count]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[draw-legacy-state]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[draw-material-ordinal]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[duplicate-table-upload]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[geometry-resource-alias]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[missing-table-barrier]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[recipe-old-family]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[recipe-ordinal]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[recipe-owner]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[recipe-slot0]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[recipe-space1]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[root-recipe-register]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[root-table-register]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[table-combined]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[table-slot0]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[table-space1]",
    "tests/test_nw06_retained_composition_wire.py::test_rdl8_both_readers_reject_resealed_wrong_ownership[work-resource-alias]",
)
PARTITION_SCHEMA = "nodewerk-portable-partition-v1"


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def read_json(path: Path) -> Any:
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"{path.name}: duplicate JSON key {key!r}")
            result[key] = value
        return result

    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def valid_node(node: Any) -> bool:
    # Parametrized IDs are opaque and can themselves include :: or punctuation.
    return (isinstance(node, str) and "::" in node and len(node) <= 8192
            and not any(ord(ch) < 32 for ch in node)
            and re.fullmatch(r"(?:tests|samples)/[A-Za-z0-9_./-]+\.py",
                             node.split("::", 1)[0]) is not None
            and all(part not in {".", "..", ""} for part in node.split("::", 1)[0].split("/"))
            and bool(node.split("::", 1)[1]))


def read_weights(path: Path = TIMING) -> tuple[dict, str]:
    record = read_json(path)
    if (not isinstance(record, dict) or set(record) != {"schema", "baseline", "default_ms", "node_ms"}
            or record["schema"] != "nodewerk-portable-timing-input-v1"):
        raise ValueError("unrecognized portable timing input")
    baseline = record["baseline"]
    keys = {"run", "attempt", "job", "revision", "tree", "runner_image", "allocation",
            "python", "pytest", "cxx", "sample"}
    if (not isinstance(baseline, dict) or set(baseline) != keys
            or not all(isinstance(v, str) and v for v in baseline.values())
            or not all(re.fullmatch(r"[1-9][0-9]*", baseline[f]) for f in ("run", "attempt", "job"))
            or not all(re.fullmatch(r"[0-9a-f]{40}", baseline[f]) for f in ("revision", "tree"))):
        raise ValueError("invalid portable timing provenance")
    default, weights = record["default_ms"], record["node_ms"]
    if (type(default) is not int or not 1 <= default <= 3_600_000 or not isinstance(weights, dict)
            or any(not valid_node(n) or type(w) is not int or not 1 <= w <= 3_600_000
                   for n, w in weights.items())):
        raise ValueError("invalid portable timing weights")
    return record, digest(record)


def plan_partition(nodes: Iterable[str], owners: Mapping[str, str], timing: Path = TIMING, *,
                   deferred: Mapping[str, str] | None = None) -> dict:
    collected = list(nodes)
    if (not collected or not all(valid_node(node) for node in collected)
            or len(set(collected)) != len(collected)):
        raise ValueError("empty, malformed, or duplicate portable collection")
    if set(collected) != set(owners) or any(not isinstance(v, str) or not v for v in owners.values()):
        raise ValueError("portable ownership does not match collection")
    deferred = {} if deferred is None else dict(deferred)
    if (not set(deferred) <= set(collected) or
            any(not isinstance(reason, str) or not reason.strip() for reason in deferred.values())):
        raise ValueError("invalid explicit demo deferral inventory")
    active = set(collected) - set(deferred)
    if missing := set(ANCHORS) - active:
        raise ValueError(f"reviewed portable placements missing: {sorted(missing)}")

    weights, timing_sha = read_weights(timing)
    node_weights = weights["node_ms"]
    default = weights["default_ms"]
    shards: dict[str, list[str]] = {role: [] for role in ROLES}
    loads = dict.fromkeys(ROLES, 0)
    for node, role in sorted(ANCHORS.items()):
        shards[role].append(node)
        loads[role] += node_weights.get(node, default)
    remaining = active - ANCHORS.keys()
    shared_reader = tuple(sorted(remaining & set(RETAINED_WIRE_NODES)))
    batches = [(node,) for node in remaining - set(shared_reader)]
    if shared_reader:
        batches.append(shared_reader)

    def cost(batch):
        return sum(node_weights.get(node, default) for node in batch)

    for batch in sorted(batches, key=lambda b: (-cost(b), b)):
        role = min(ROLES, key=lambda r: (loads[r], r))
        shards[role].extend(batch)
        loads[role] += cost(batch)
    # Keep deterministic largest-first execution inside each shard, so a short
    # tail cannot keep its longest independent workload waiting in the queue.
    for nodes_in_role in shards.values():
        nodes_in_role.sort(key=lambda n: (-node_weights.get(n, default), n))

    emitted = [node for shard in shards.values() for node in shard]
    if len(emitted) != len(set(emitted)) or set(emitted) != active or not all(shards.values()):
        raise ValueError("engine shards must be the exact nonempty complement of explicit demo deferrals")
    value = {"schema": PARTITION_SCHEMA, "timing_sha256": timing_sha,
             "owners": dict(sorted(owners.items())), "deferred": dict(sorted(deferred.items())),
             "shards": shards, "predicted_ms": loads}
    return {**value, "partition_sha256": digest(value)}
