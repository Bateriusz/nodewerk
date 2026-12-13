"""Fixed cross-runner partition of the existing required Windows harness.

Only audited independent fixture controls move to allocated-worker pools on
isolated hosted runners. Any new, unclassified or real-native node stays in
the original serial native owner; no WARP workload is fanned out.
"""
from collections import Counter, defaultdict
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
SHARDS = ("windows-python-harness-a", "windows-python-harness-b")
RESIDUAL = "windows-native-proofs"
SCHEMA = "nodewerk-native-harness-partition.v1"


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def partition(nodes, manifest):
    need(isinstance(nodes, list) and nodes and len(nodes) == len(set(nodes)) and
         all(isinstance(n, str) and n.startswith("tests/") and "::" in n for n in nodes),
         "invalid required harness inventory")
    need(isinstance(manifest, dict) and set(manifest) == {"schema", "shards"} and
         manifest["schema"] == SCHEMA and isinstance(manifest["shards"], dict) and
         set(manifest["shards"]) == set(SHARDS), "invalid harness partition")
    moved = []
    result = {}
    for role in SHARDS:
        entries = manifest["shards"][role]
        need(isinstance(entries, list) and entries and all(isinstance(n, str) for n in entries),
             "empty or malformed harness shard")
        moved.extend(entries)
        result[role] = entries
    need(len(moved) == len(set(moved)) and set(moved) <= set(nodes),
         "duplicate or unknown required harness node")
    result[RESIDUAL] = [n for n in nodes if n not in set(moved)]
    need(result[RESIDUAL] and Counter(n for group in result.values() for n in group) == Counter(nodes),
         "harness partition lost coverage or original native owner")
    return result


def selection(root=ROOT):
    nodes = (root / "ci/native-harness-nodes.txt").read_text(encoding="utf-8").splitlines()
    manifest = json.loads((root / "ci/native-harness-parallel.v1.json").read_text(encoding="utf-8"))
    return partition(nodes, manifest)


class Audit:
    def __init__(self):
        self.nodes = []
        self.reports = defaultdict(list)

    def pytest_collection_finish(self, session):
        self.nodes = [item.nodeid for item in session.items]

    def pytest_runtest_logreport(self, report):
        self.reports[report.nodeid].append((report.when, report.outcome))

    def validate(self, expected, *, allow_skip=False):
        need(Counter(self.nodes) == Counter(expected) and set(self.reports) == set(expected),
             "harness collection or execution inventory differs")
        for node in expected:
            events = self.reports[node]
            phases = [phase for phase, _ in events]
            need(len(phases) == len(set(phases)) and phases in (
                 ["setup", "call", "teardown"], ["setup", "teardown"]),
                 "duplicate or incomplete harness result: " + node)
            outcomes = dict(events)
            need(outcomes["teardown"] == "passed" and
                 all(outcome == "passed" or allow_skip and outcome == "skipped"
                     for outcome in outcomes.values()) and
                 (outcomes["setup"] == "skipped" or "call" in outcomes),
                 "unsuccessful harness result: " + node)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", choices=(*SHARDS, RESIDUAL), required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    import product_plan as pp
    import pytest
    plan = json.loads(os.environ["PLAN"])
    pp.check(plan)
    need(sys.platform == "win32" and os.environ.get("NW_HARNESS_BEHAVIOR_TESTS") == "1" and
         plan["groups"]["core"] is True and plan["jobs"].get(args.role) is True,
         "unselected or non-Windows harness invocation")
    need(all(plan["jobs"].get(role) is True for role in SHARDS),
         "required parallel harness siblings are absent from the plan")
    expected = selection()[args.role]
    args.out.mkdir(parents=True, exist_ok=False)
    if args.role in SHARDS:
        sys.path.insert(0, str(ROOT))
        from tools.ci import portable_xdist, runner_budget
        allocation = runner_budget.allocation()
        need(allocation["platform"] == "windows", "wrong Windows allocation receipt")
        workers = allocation["workers"]
        print("Windows harness allocated CPUs: " + json.dumps(allocation, sort_keys=True), flush=True)
        print(f"NW55 harness {args.role}: {workers} pytest workers; {len(expected)} exact independent nodes", flush=True)
        (args.out / "allocation.json").write_text(json.dumps(allocation, indent=2)+"\n", encoding="utf-8")
        audit = portable_xdist.run(root=ROOT, selectors=expected, owned_nodes=expected,
                                   selected=expected, output=args.out / "workers",
                                   workers=workers, allowed_skips={})
        with (args.out / "audit.json").open("x", encoding="utf-8") as out:
            json.dump({"role": args.role, "source": plan["revision"], "tree": plan["tree"],
                       "plan": plan["id"], "run": os.environ.get("GITHUB_RUN_ID"),
                       "attempt": os.environ.get("GITHUB_RUN_ATTEMPT"), "selected": expected,
                       "allocation": allocation, "actual_workers": sorted(audit["workers"]),
                       "pytest_exit": 0, "audit_error": None}, out, indent=2)
            out.write("\n")
        return 0
    audit = Audit()
    print("NW55 harness:", json.dumps({"role": args.role, "nodes": expected,
                                      "runner": os.environ.get("RUNNER_NAME"),
                                      "workers_per_runner": 1}), flush=True)
    # Residual tests may mutate shared native build inputs or use real tools;
    # retain their stock behavior until their isolation is independently proved.
    code = int(pytest.main(["-v", "--junitxml", str(args.out / "junit.xml"), *expected],
                           plugins=[audit]))
    error = None
    try:
        # Keep the original owner's existing platform skip behavior; every
        # moved fixture node was observed passing in Windows CI #1494.
        audit.validate(expected, allow_skip=args.role == RESIDUAL)
    except ValueError as exc:
        error = str(exc)
    with (args.out / "audit.json").open("x", encoding="utf-8") as out:
        json.dump({"role": args.role, "source": plan["revision"], "tree": plan["tree"],
                   "plan": plan["id"], "run": os.environ.get("GITHUB_RUN_ID"),
                   "attempt": os.environ.get("GITHUB_RUN_ATTEMPT"), "selected": expected,
                   "collected": audit.nodes, "reports": dict(audit.reports),
                   "pytest_exit": code, "audit_error": error}, out, indent=2)
        out.write("\n")
    if error:
        print(error, file=sys.stderr, flush=True)
    return code or int(error is not None)


if __name__ == "__main__":
    raise SystemExit(main())
