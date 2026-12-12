"""Planning and evidence schema for disabled NW-54 Windows comparison.

This module is not a workflow launcher, admission check, or CI verdict.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re

from tools.ci import portable_partition


SCHEMA = "nodewerk-windows-experiment-plan-v1"
RECEIPT = "nodewerk-windows-experiment-receipt-v1"
OBSERVATION = "nodewerk-windows-experiment-observation-v1"
POLICIES = {(1, 1), (1, 2), (2, 1), (2, 2)}
ROLES = frozenset({
    "portable-contracts", "cpu-reference", "windows-production", "windows-authoring",
    "windows-film", "windows-native-proofs", "generated-runtime", "gpu-runtime",
    "generated-ready", "gpu-ready", "windows-nw23-proof", "windows-whole-film-proof",
    "windows-release-samples", "gpu-bundles", "verify-delivered-gpu",
})
PARTITIONABLE = ("production-target", "release-sample")
WINDOWS = {
    "windows-production", "windows-authoring", "windows-film", "windows-native-proofs",
    "windows-nw23-proof", "windows-whole-film-proof", "windows-release-samples",
    "generated-runtime", "gpu-runtime",
}
SPECIAL_SAMPLES = {"candytron-bunt-mixed", "theta", "joint-material-layers"}
SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
UNIT_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*(?:\.[a-z0-9][a-z0-9_-]*)*")
SHA = re.compile(r"[0-9a-f]{40}")
HASH = re.compile(r"[0-9a-f]{64}")
NUMBER = re.compile(r"[1-9][0-9]{0,18}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def closed(obj, keys):
    return type(obj) is dict and set(obj) == set(keys)


def matches(expression, value):
    return type(value) is str and expression.fullmatch(value) is not None


def digest(value):
    return portable_partition.digest(value)


def inventory(plan):
    """Describe stock-selected work; residual stock witnesses are indivisible."""
    jobs = plan["jobs"]
    require(closed(jobs, ROLES) and all(type(v) is bool for v in jobs.values()),
            "unknown stock job inventory")
    require(plan["event"] == "pull_request" and plan["delivery"] == "none"
            and plan["docs_only"] is False and plan["routing_error"] is None
            and jobs["portable-contracts"] and not jobs["gpu-bundles"]
            and not jobs["verify-delivered-gpu"],
            "only ordinary independently routed PR integration is modeled")
    result = {}
    for owner, selected in sorted(jobs.items()):
        if selected:
            result[f"stock:{owner}"] = {"owner": owner, "kind": "stock", "input": plan["id"]}

    def add(kind, name, owner, inputs):
        require(matches(UNIT_NAME, name) and len(name) <= 128 and f"stock:{owner}" in result,
                "partitionable obligation lacks its exact stock owner")
        key = f"{kind}:{name}"
        require(key not in result, "duplicate selected obligation")
        result[key] = {"owner": owner, "kind": kind, "input": digest(inputs)}

    production = "windows-production"
    if plan["release_template"]:
        add("producer", "release-template", production, {"tree": plan["tree"]})
    if plan["groups"]["native"]:
        for target in plan["targets"]:
            add("production-target", target["id"], production, target)
    if plan["groups"]["film"] and plan["groups"]["native"]:
        add("witness", "native-readback-1440p", production, {"tree": plan["tree"]})
    for slug, item in sorted(plan["release_samples"].items()):
        # The special native sample witnesses and shared Bunt/Theta reader
        # remain with their original residual job until transfer parity exists.
        add("release-sample", slug, "windows-release-samples", item)
    require(any(row["owner"] in WINDOWS for row in result.values()),
            "no selected Windows proof graph")
    return result


def describe(plan, identity, configurations):
    required = inventory(plan)
    require(closed(identity, ("repository", "workflow", "head", "base", "revision", "tree", "plan", "stock_yaml"))
            and identity["repository"] == "Bateriusz/nodewerk"
            and identity["workflow"] == ".github/workflows/ci.yml"
            and all(matches(SHA, identity[k]) for k in ("head", "base", "revision", "tree", "stock_yaml"))
            and identity["head"] != identity["base"] and matches(HASH, identity["plan"])
            and identity["plan"] == plan["id"]
            and all(identity[k] == plan[k] for k in ("revision", "tree", "base")),
            "invalid reviewed-source identity")
    require(type(configurations) is list and 1 <= len(configurations) <= 5,
            "invalid bounded comparison size")
    arms = {"stock": {}}
    for owner in sorted({p["owner"] for p in required.values()}):
        arms["stock"][f"{owner}.0"] = [u for u, p in required.items() if p["owner"] == owner]
    policies = {}
    seen_policies = set()
    for request in configurations:
        require(closed(request, ("id", "kind", "shards", "outer", "ninja"))
                and matches(SAFE_NAME, request["id"]) and request["id"] not in arms
                and request["kind"] in PARTITIONABLE
                and all(type(request[k]) is int for k in ("shards", "outer", "ninja")),
                "invalid or duplicate variant request")
        variant, kind, shards, outer, ninja = (request[k] for k in ("id", "kind", "shards", "outer", "ninja"))
        dimensions = (kind, shards, outer, ninja)
        require(dimensions not in seen_policies and 2 <= shards <= 4 and (outer, ninja) in POLICIES,
                "unsupported or duplicate exploratory policy")
        seen_policies.add(dimensions)
        selected = sorted(k for k, p in required.items() if p["kind"] == kind)
        if kind == "release-sample":
            selected = [k for k in selected if k.split(":", 1)[1] not in SPECIAL_SAMPLES]
        # Equal-sized placement is not a timing claim. Do not treat an empty
        # shard or an unsaturated outer worker count as that treatment.
        require(len(selected) >= shards * outer, "policy overshoots independent shard work")
        graph = {k: [u for u in v if u not in selected] for k, v in arms["stock"].items()}
        for shard in range(shards):
            owned = selected[shard::shards]
            require(len(owned) >= outer, "unsaturated planned shard")
            graph[f"{kind}.{shard}"] = owned
        union = [u for owned in graph.values() for u in owned]
        require(all(graph.values()) and len(union) == len(set(union)) and set(union) == set(required),
                "incomplete or duplicate variant obligation set")
        arms[variant] = graph
        policies[variant] = request.copy()
    value = {"schema": SCHEMA, "enabled": False, "identity": identity.copy(),
             "obligations": required, "arms": arms, "policies": policies}
    return {**value, "digest": digest(value)}


def verify(plan, identity, configurations, attempt, receipts, observations):
    """Compare disjoint complete evidence to independently obtained metadata.

    Always reconstruct from the authenticated plan and closed configuration;
    a serialized or caller-supplied specification is not verification input.
    V1 consumes a local observation fixture only; wire/API acquisition and
    payload-byte verification are not implemented or eligible to produce CI PASS.
    """
    spec = describe(plan, identity, configurations)
    require(closed(attempt, ("run", "attempt")) and all(matches(NUMBER, x) for x in attempt.values()),
            "invalid run attempt")
    require(type(receipts) is list and type(observations) is list, "wrong evidence form")
    expected = {(variant, lane): nodes for variant, graph in spec["arms"].items()
                for lane, nodes in graph.items()}
    require(len(receipts) == len(observations) == len(expected), "wrong evidence cardinality")
    authority = {}
    job_ids, artifact_ids = set(), set()
    for row in observations:
        require(closed(row, ("schema", "scope", "producer", "conclusion", "artifact",
                             "archive_sha256", "payload_sha256"))
                and row["schema"] == OBSERVATION and row["conclusion"] == "success"
                and all(matches(NUMBER, row[k]) for k in ("producer", "artifact"))
                and all(matches(HASH, row[k]) for k in ("archive_sha256", "payload_sha256")),
                "missing or unsuccessful producer and immutable upload observation")
        scope = row["scope"]
        require(closed(scope, ("identity", "run", "attempt", "spec", "variant", "lane"))
                and scope["identity"] == spec["identity"] and scope["run"] == attempt["run"]
                and scope["attempt"] == attempt["attempt"] and scope["spec"] == spec["digest"]
                and type(scope["variant"]) is str and type(scope["lane"]) is str,
                "stale or foreign producer scope")
        key = (scope["variant"], scope["lane"])
        require(key in expected and key not in authority and row["producer"] not in job_ids
                and row["artifact"] not in artifact_ids, "foreign or duplicate producer or artifact")
        job_ids.add(row["producer"])
        artifact_ids.add(row["artifact"])
        authority[key] = row
    seen = set()
    for row in receipts:
        require(closed(row, ("schema", "scope", "producer", "artifact", "archive_sha256",
                             "payload_sha256", "outcomes"))
                and row["schema"] == RECEIPT and type(row["scope"]) is dict,
                "invalid shard receipt")
        scope = row["scope"]
        require(type(scope.get("variant")) is str and type(scope.get("lane")) is str,
                "missing shard identity")
        key = (scope["variant"], scope["lane"])
        require(key in authority and key not in seen, "foreign or duplicate shard receipt")
        actual = authority[key]
        for field in ("scope", "producer", "artifact", "archive_sha256", "payload_sha256"):
            require(row[field] == actual[field], "stale, cross-variant or tampered shard receipt")
        require(type(row["outcomes"]) is dict and row["outcomes"] == dict.fromkeys(expected[key], "passed"),
                "missing, extra, skipped or failed required obligation")
        seen.add(key)
    return {"schema": "nodewerk-windows-experiment-fixture-check-v1", "enabled": False,
            "evidence_rows": len(seen), "claim": "local protocol consistency only, not qualification"}


def checkout_identity(plan):
    # Use the actual planner boundary, never a self-declared plan JSON/hash.
    import product_plan

    product_plan.check(plan)
    require(not product_plan.git("status", "--porcelain", "--untracked-files=no"),
            "tracked checkout differs from the tested merge")
    parents = product_plan.git("rev-list", "--parents", "-n", "1", plan["revision"]).split()
    require(len(parents) == 3 and parents[:2] == [plan["revision"], plan["base"]],
            "expected exact two-parent PR merge")
    return {"repository": "Bateriusz/nodewerk", "workflow": ".github/workflows/ci.yml",
            "head": parents[2], "base": plan["base"], "revision": plan["revision"],
            "tree": plan["tree"], "plan": plan["id"],
            "stock_yaml": product_plan.git("rev-parse", "HEAD:.github/workflows/ci.yml")}


def read(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 2 * 1024 * 1024,
            "missing, linked or oversized contract input")
    return portable_partition.read_json(path)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    for command in ("describe", "verify-fixtures"):
        parser = sub.add_parser(command)
        parser.add_argument("--variants", required=True, type=Path)
        if command == "verify-fixtures":
            for name in ("attempt", "receipts", "observations"):
                parser.add_argument(f"--{name}", required=True, type=Path)
    args = cli.parse_args(argv)
    # Calling under Actions must not create evidence or inadvertently activate
    # a workflow. There is intentionally no feature switch in this increment.
    require(os.environ.get("GITHUB_ACTIONS") != "true", "experiment execution not enabled")
    raw = os.environ["PLAN"]
    require(len(raw) <= 512 * 1024, "oversized stock plan")
    def unique(pairs):
        value = dict(pairs)
        require(len(value) == len(pairs), "duplicate stock plan key")
        return value
    plan = json.loads(raw, object_pairs_hook=unique)
    identity, variants = checkout_identity(plan), read(args.variants)
    payload = describe(plan, identity, variants) if args.command == "describe" else verify(
        plan, identity, variants, read(args.attempt), read(args.receipts), read(args.observations))
    print(json.dumps(payload, sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    try:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        main()
    except (ValueError, KeyError, OSError) as error:
        raise SystemExit(f"NW-54 experiment contract refused: {error}")
