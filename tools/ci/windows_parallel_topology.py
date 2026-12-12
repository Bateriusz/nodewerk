"""Offline NW-54 topology review on the exact NW-55 workflow snapshot.

No Actions launcher, executable workflow, qualification, or admission authority.
This is the narrow design spike: full original step ownership, dependency map,
and deterministic non-overlapping candidate partitions. Historical routes are
explicitly retained outside the comparison rather than silently dropped.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "ci/windows-parallel-topology-fixture.v1.json"
STOCK_BLOB = "2113199089bc6eb8ec44f3d73d9b297fa30104c2"
ACTION_BLOB = "cfa9c7c32898a539d730d81d64154ebf0f33d5e4"
FIXTURE_BLOB = "e17b9b785ec0cbaa704c3b168a737eb6bcae88b4"
OWNER_COUNTS = {"windows-production": 63, "windows-authoring": 55,
                "windows-release-samples": 8, "windows-native-proofs": 63}
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,127}")
AFFINITY = (("candytron-bunt-mixed", "theta"),)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git_blob(data):
    require(type(data) is bytes, "bytes required")
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\x00" + data).hexdigest()


def read_fixture(path=FIXTURE):
    raw = path.read_bytes()
    require(git_blob(raw) == FIXTURE_BLOB, "review fixture changed")
    data = json.loads(raw)
    require(data["schema"] == "nodewerk-windows-parallel-topology-review-v1",
            "unknown fixture")
    require(data["baseline"]["workflow_blob"] == STOCK_BLOB and
            data["baseline"]["action_blob"] == ACTION_BLOB, "wrong fixture baseline")
    require(set(data["jobs"]) == set(OWNER_COUNTS) == set(data["step_inventory"]),
            "stock owners differ")
    for owner, count in OWNER_COUNTS.items():
        roles = data["jobs"][owner]
        numbers = [n for values in roles.values() for n in values]
        require(all(type(n) is int for n in numbers) and sorted(numbers) == list(range(1, count+1))
                and len(data["step_inventory"][owner]) == count, "step coverage differs: "+owner)
    return data


def verify_stock(workflow, action, fixture):
    """Recognize only byte-pinned exact source, not a generic YAML parser."""
    require(git_blob(workflow) == STOCK_BLOB and git_blob(action) == ACTION_BLOB,
            "stock bytes changed: require new independent review")
    text = workflow.decode("utf-8")
    for owner, expected in fixture["step_inventory"].items():
        marker = "\n  "+owner+":\n"
        require(text.count(marker) == 1, "stock owner missing or duplicate")
        block = re.split(r"\n  [a-z][a-z0-9-]*:\n", text.split(marker,1)[1], maxsplit=1)[0]
        body = block.split("\n    steps:\n",1)[1]
        headers = [x.strip() for x in body.splitlines() if x.startswith("    - ")]
        require(headers == expected, "stock steps differ: "+owner)


def partition(names, requested, affinity=(), weights=None):
    """Place indivisible compatible units, never manufacture workers or work."""
    require(type(requested) is int and 1 <= requested <= 8, "invalid shard count")
    require(type(names) is list and names and all(type(n) is str and NAME.fullmatch(n) for n in names)
            and len(names) == len(set(names)), "missing, unsafe, or duplicate unit")
    require(weights is None or (type(weights) is dict and set(weights) == set(names) and
            all(type(v) in (float,int) and math.isfinite(v) and v > 0 for v in weights.values())),
            "weights must cover the exact units")
    costs = dict.fromkeys(names, 1) if weights is None else weights
    left = set(names)
    items = []
    grouped = set()
    for group in affinity:
        require(len(group) == len(set(group)) and not grouped.intersection(group),
                "overlapping affinity")
        grouped.update(group)
        selected = sorted(left.intersection(group))
        if selected:
            items.append(selected)
            left.difference_update(selected)
    items.extend([name] for name in sorted(left))
    count = min(requested, len(items))
    bins = [[] for _ in range(count)]
    load = [0 for _ in bins]
    # Measured costs can seed balance, never establish hosted timing.
    for group in sorted(items, key=lambda g: (-sum(costs[n] for n in g), g)):
        index = min(range(count), key=lambda i: (load[i], i))
        bins[index].extend(group)
        load[index] += sum(costs[n] for n in group)
    require(all(bins) and sorted(n for b in bins for n in b) == sorted(names),
            "partition lost or duplicated work")
    return {"requested":requested, "effective":count, "shards":bins,
            "weights":"unit-count" if weights is None else "caller-supplied-observations",
            "relative_load":load}


def layout(fixture, production_shards=3, sample_shards=4, *, production_weights=None, sample_weights=None):
    """Exact comprehensive #1495 workload only; no source or run authority."""
    scope = fixture["scope"]
    require(scope["historical_delivery"] is False and scope["nw23"] is False,
            "historical and NW23 routes require separately reviewed mapping")
    production = partition(scope["targets"], production_shards, weights=production_weights)
    samples = partition(scope["samples"], sample_shards, AFFINITY, sample_weights)
    deps = {
        "production-template": ["plan"],
        "production-canonical": ["production-template"],
        "production-readback": ["production-template"],
        "production-cube": ["plan"],
        "production-inspection": ["production-template"],
        "authoring-raster": ["production-template"],
        "authoring-studio": ["production-template"],
        "authoring-reconstruction": ["production-template"],
        "authoring-geometry": ["production-template"],
        "authoring-compact": ["production-template", "production-canonical"],
        "native-gpu": ["plan"],
        "native-generated": ["plan"],
        "native-buildchecks": ["plan"],
        "native-work-graphs": ["plan"],
        "native-isolated-wall": ["plan"],
        "generated-ready": ["native-generated"],
        "generated-runtime": ["generated-ready"],
        "gpu-ready": ["native-gpu", "production-canonical"],
        "gpu-runtime": ["gpu-ready"],
        "windows-film": ["production-template", "native-gpu", "cpu-reference"],
    }
    prod_nodes = [f"production-native-{i+1}" for i in range(production["effective"])]
    sample_nodes = [f"release-samples-{i+1}" for i in range(samples["effective"])]
    deps.update({n:["production-template"] for n in prod_nodes})
    deps.update({n:["plan"] for n in sample_nodes})
    deps["production-native-aggregate"] = prod_nodes
    deps["release-samples-aggregate"] = sample_nodes
    # Keep every selected existing peer, including portable and raster proof owners.
    # This model represents logical artifact availability; it does not demand
    # a full producer-job dependency when an existing early authenticated marker works.
    deps["ci-verdict"] = [*sorted(set(deps) - set(prod_nodes) - set(sample_nodes)),
        "plan", "cpu-reference", "portable-prep", "portable-debris", "portable-theta",
        "portable-stairwell", "portable-contracts", "portable-ancillary", "windows-whole-film-proof",
        "windows-native-raster-base", "windows-native-start004", "windows-native-channels15",
        "windows-python-harness-a", "windows-python-harness-b"]
    for owner, requirements in deps.items():
        require(owner not in requirements and len(requirements)==len(set(requirements)),
                "invalid dependency graph")
    return {"schema":"nodewerk-windows-parallel-layout-review-v1",
            "scope":scope, "baseline":fixture["baseline"], "execution_authorized":False,
            "production":production,"samples":samples,"dependencies":deps,
            "step_ownership":fixture["jobs"],
            "conditional_pr_only_roles":["production-ray-diagnostic"],
            "retained_stock_routes":["historical-delivery","historical-pr70","nw23",
                                      "historical-audio","historical-raster"],
            "shared_inputs":["release-template (existing hash-bound payload)",
                             "GPU capability probe (existing mutual exclusion)",
                             "Bunt/Theta reader within one sample shard"],
            "unverified_reuse":["graph digest CLI across ABI/configurations",
                                "DXC version probe and shader cache across graph semantics"],
            "required_next":"independent design review, real producer/consumer custody, measured capacity and full verification"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow", type=Path, required=True)
    parser.add_argument("--windows-action", type=Path, required=True)
    parser.add_argument("--production-shards", type=int, default=3)
    parser.add_argument("--sample-shards", type=int, default=4)
    args = parser.parse_args()
    fixture = read_fixture()
    verify_stock(args.workflow.read_bytes(), args.windows_action.read_bytes(), fixture)
    print(json.dumps(layout(fixture, args.production_shards, args.sample_shards),
                     indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
