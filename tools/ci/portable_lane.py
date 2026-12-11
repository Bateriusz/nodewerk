"""Portable source-bound preparation, hosted execution, and independent aggregation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "ci"))

import portable_cpu
import portable_partition as partition
import portable_tests
import product_plan
from tools.ci import portable_xdist

PREP = "portable-prep"
CONTRACT = "portable-contracts"
NEW_JOBS = (PREP, *partition.ROLES)
FORMAT = "nodewerk-portable-role-v2"
CHECKER = ROOT / "build" / "nw53-host-checker" / "nw06_capability_check"
TEST_ROOTS = []  # Preserve default repository-wide discovery, including new owned nodes.
CONTROLS = {
    "docs-plan": ("linux", ["tests/test_ci_product_plan.py"]),
    "windows-diagnostic": ("windows", ["tests/test_ci_diagnostic_command.py",
        "tests/test_ci_workflow_separation.py::test_historical_diagnostic_prefix_runs_the_original_command"]),
}

FILES = {PREP: {"partition.json"}, **{role: {"audit.json", "junit.xml", "allocation.json"}
                                       for role in partition.ROLES}}
FILES[partition.ROLES[0]].add("checker.json")


def sha(path: Path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write(path: Path, value):
    path.write_bytes(partition.canonical(value) + b"\n")


def outputs(**values):
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
        for key, val in values.items():
            print(f"{key}={val}", file=stream)


def actual_plan():
    plan = json.loads(os.environ["PLAN"])
    product_plan.check(plan)
    if product_plan.git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("tracked source differs from the verified plan")
    return plan


def run_context(plan):
    env = os.environ
    if env.get("GITHUB_ACTIONS") != "true":
        raise ValueError("portable evidence requires the actual Actions run")
    repository, run, attempt, workflow = (env[k] for k in ("GITHUB_REPOSITORY", "GITHUB_RUN_ID",
                                                          "GITHUB_RUN_ATTEMPT", "GITHUB_WORKFLOW_REF"))
    import re
    if (not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository)
            or not all(re.fullmatch(r"[1-9][0-9]{0,19}", v) for v in (run, attempt))
            or not workflow.startswith(repository + "/.github/workflows/")):
        raise ValueError("invalid portable Actions run identity")
    return {"repository": repository, "workflow": workflow, "run": run, "attempt": attempt,
            "revision": plan["revision"], "tree": plan["tree"], "base": plan["base"], "plan": plan["id"]}


def artifact_name(role, identity):
    return f"nw53-{role}-{identity['run']}-{identity['attempt']}-{identity['plan']}"


class Collection:
    def __init__(self):
        self.nodes = []
        self.errors = []

    def pytest_collectreport(self, report):
        if not report.passed:
            self.errors.append(report.nodeid)

    def pytest_collection_finish(self, session):
        self.nodes = [item.nodeid for item in session.items]


def collect(selectors=TEST_ROOTS, *, root=ROOT):
    audit = Collection()
    flags = ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTEST_DISABLE_PLUGIN_AUTOLOAD")
    old = {key: os.environ.get(key) for key in flags}
    try:
        os.environ.pop("PYTEST_ADDOPTS", None)
        os.environ.pop("PYTEST_PLUGINS", None)
        os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        status = pytest.main(["--collect-only", "-qq", "-p", "no:cacheprovider", "-o", "addopts=",
                              "--rootdir", str(root), "--", *selectors], plugins=[audit])
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    if status or audit.errors or not audit.nodes or len(set(audit.nodes)) != len(audit.nodes):
        raise ValueError(f"portable selection did not collect cleanly: {audit.errors[:8]}")
    return audit.nodes


def live_partition():
    nodes = collect()
    owners = portable_tests.check_collection(
        nodes, partition.read_json(ROOT / "ci/test-ownership.v1.json"),
        (ROOT / "ci/required-portable-nodes.txt").read_text(encoding="utf-8").splitlines())
    return partition.plan_partition(nodes, owners)


def seal(folder: Path, role: str, identity: dict, value: dict):
    record = {"schema": FORMAT, "role": role, "identity": identity,
              "partition": value["partition_sha256"],
              "files": {name: sha(folder / name) for name in sorted(FILES[role])}}
    write(folder / "manifest.json", record)
    outputs(name=artifact_name(role, identity), payload_sha=sha(folder / "manifest.json"))


def authenticate_folder(folder: Path, role: str, identity: dict, payload_sha: str) -> dict:
    allowed = FILES[role] | {"manifest.json"}
    if set(item.name for item in folder.iterdir()) != allowed or any(
            not p.is_file() or p.is_symlink() for p in folder.iterdir()):
        raise ValueError(f"{role}: portable evidence file inventory differs")
    manifest = folder / "manifest.json"
    if sha(manifest) != payload_sha:
        raise ValueError(f"{role}: portable manifest digest does not match the producer")
    record = partition.read_json(manifest)
    if (not isinstance(record, dict) or set(record) != {"schema", "role", "identity", "partition", "files"}
            or record["schema"] != FORMAT or record["role"] != role or record["identity"] != identity
            or record["files"] != {name: sha(folder / name) for name in sorted(FILES[role])}):
        raise ValueError(f"{role}: stale, foreign or corrupt portable role payload")
    return record


def checker_record(plan, identity):
    p = CHECKER
    resolved = p.resolve(strict=True)
    if p != resolved or not p.is_file() or p.is_symlink() or not os.access(p, os.X_OK):
        raise ValueError("mandatory same-job NW-06 checker is missing or not executable")
    cxx = p.parent / "CMakeCache.txt"
    compiler = None
    for line in cxx.read_text(encoding="utf-8").splitlines():
        if line.startswith("CMAKE_CXX_COMPILER:FILEPATH="):
            compiler = line.split("=", 1)[1]
            break
    if not compiler:
        raise ValueError("same-job checker lacks exact C++ toolchain identity")
    details = subprocess.check_output([compiler, "--version"], text=True).splitlines()[0]
    cmake = subprocess.check_output(["cmake", "--version"], text=True).splitlines()[0]
    return {"path": str(resolved), "sha256": sha(p), "identity": identity,
            "target": "nw06_capability_check", "configuration": "Release",
            "compiler": details, "cmake": cmake, "tested_revision": plan["revision"]}


def verify_checker(mark, identity):
    import re
    if (not isinstance(mark, dict) or set(mark) != {"path", "sha256", "identity", "target",
                                                   "configuration", "compiler", "cmake", "tested_revision"}
            or mark["target"] != "nw06_capability_check" or mark["configuration"] != "Release"
            or mark["identity"] != identity or mark["tested_revision"] != identity["revision"]
            or not isinstance(mark["path"], str)
            or not mark["path"].endswith("/build/nw53-host-checker/nw06_capability_check")
            or not re.fullmatch(r"[0-9a-f]{64}", str(mark["sha256"]))
            or not all(isinstance(mark[k], str) and mark[k] for k in ("cmake", "compiler"))):
        raise ValueError("wrong mandatory NW-06 checker provenance")


def summary(value, audits):
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as stream:
        print("| Portable lane | Allocated workers | Nodes | Pytest wall | Peak worker KiB |", file=stream)
        print("| --- | ---: | ---: | ---: | ---: |", file=stream)
        for role, facts in audits.items():
            audit = facts["audit"]
            peak = max((x["peak_kib"] or 0 for x in audit["workers"].values()), default=0)
            print(f"| {role} | {audit['expected_workers']} | {len(value['shards'][role])} | "
                  f"{audit['wall_ms']} ms | {peak or 'unobserved'} |", file=stream)
        print("\nWorker CPU is the worker process's measured CPU time, not descendant or host utilization.", file=stream)
        for role, facts in audits.items():
            audit = facts["audit"]
            rank = []
            assigned = dict.fromkeys(audit["workers"], 0)
            phases = {phase: 0 for phase in ("setup", "call", "teardown")}
            for node, test in audit["tests"].items():
                reports = [p for p in test["reports"] if not p["subtest"]]
                assigned[reports[0]["worker"]] += 1
                for phase in reports:
                    phases[phase["when"]] += phase["ms"]
                rank.append((sum(p["ms"] for p in reports), node))
            print(f"\n#### {role} phase totals and slowest nodes", file=stream)
            print(f"Phase durations summed across workers (ms): {json.dumps(phases, sort_keys=True)}", file=stream)
            for worker, fact in sorted(audit["workers"].items()):
                print(f"- {worker}: {assigned[worker]} nodes; {fact['cpu_ms']} ms CPU", file=stream)
            for ms, node in sorted(rank, key=lambda row: (-row[0], row[1]))[:5]:
                print(f"- {ms} ms: `{node}`", file=stream)


def merge_junit(paths: list[Path], target: Path):
    suites = ElementTree.Element("testsuites", {"name": "nodewerk-portable"})
    for path in paths:
        value = ElementTree.parse(path).getroot()
        if value.tag != "testsuites" or len(value) != 1 or value[0].tag != "testsuite":
            raise ValueError(f"{path}: unexpected JUnit structure")
        suite = value[0]
        suite.set("name", path.parent.name)
        suites.append(suite)
    ElementTree.ElementTree(suites).write(target, encoding="utf-8", xml_declaration=True)


def require_control_scope(role, plan):
    if role == "docs-plan":
        if not plan["docs_only"]:
            raise ValueError("docs-only worker command requires the exact docs-only plan")
        return
    manual_artifact = plan["event"] == "workflow_dispatch" and plan["delivery"] != "none"
    # Ready-for-review may select a compatible deliver:* label even when the
    # workflow input delivery is unset. Keep the original PR command check.
    if not plan["jobs"]["windows-authoring"] or not plan["groups"]["compact"] or manual_artifact:
        raise ValueError("Windows diagnostic worker command is not selected by this plan")


def controls(role, output, plan):
    platform, selectors = CONTROLS[role]
    require_control_scope(role, plan)
    identity = run_context(plan)
    portable_xdist.guard_top_level()
    allocation = portable_cpu.capacity()
    portable_cpu.validate_record(allocation, platform=platform)
    print(f"{role} allocated CPUs: {json.dumps(allocation, sort_keys=True)}", flush=True)
    nodes = sorted(collect(selectors))
    audit = portable_xdist.run(root=ROOT, selectors=selectors, owned_nodes=nodes,
                              selected=nodes, output=output, workers=allocation["workers"],
                              allowed_skips={})
    write(output / "allocation.json", allocation)
    write(output / "scope.json", {"role": role, "identity": identity, "selectors": selectors,
                                  "claim": "only selected command/schema controls, not native or physical qualification",
                                  "executed_nodes": len(audit["tests"])})


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    probe = sub.add_parser("controls")
    probe.add_argument("--role", choices=sorted(CONTROLS), required=True)
    probe.add_argument("--output", type=Path, required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--output", type=Path, required=True)
    shard = sub.add_parser("shard")
    shard.add_argument("--role", choices=partition.ROLES, required=True)
    shard.add_argument("--input", type=Path, required=True)
    shard.add_argument("--output", type=Path, required=True)
    combine = sub.add_parser("aggregate")
    combine.add_argument("--input", type=Path, required=True)
    combine.add_argument("--output", type=Path, required=True)
    args = cli.parse_args(argv)
    plan = actual_plan()
    if args.command == "controls":
        controls(args.role, args.output, plan)
        return
    identity = run_context(plan)
    if args.command == "prepare":
        data = live_partition()
        args.output.mkdir(parents=True, exist_ok=False)
        write(args.output / "partition.json", data)
        seal(args.output, PREP, identity, data)
    elif args.command == "shard":
        data = partition.read_json(args.input / "partition.json")
        artifact = json.loads(os.environ["PORTABLE_PRODUCERS"])[PREP]
        envelope = authenticate_folder(args.input, PREP, identity, artifact["payload_sha"])
        value = partition.plan_partition(data["owners"], data["owners"])
        if data != value or envelope["partition"] != data["partition_sha256"]:
            raise ValueError("portable partition has changed")
        allocation = portable_cpu.capacity()
        portable_cpu.validate_record(allocation, platform="linux")
        print(f"Portable allocated CPUs: {json.dumps(allocation, sort_keys=True)}", flush=True)
        needed = args.role == partition.ROLES[0]
        if needed:
            proof = checker_record(plan, identity)
            verify_checker(proof, identity)
            os.environ["NODEWERK_NW53_CHECKER_REQUIRED"] = "1"
            os.environ["NODEWERK_NW53_CHECKER_PATH"] = proof["path"]
            os.environ["NODEWERK_NW53_CHECKER_SHA256"] = proof["sha256"]
        try:
            audit = portable_xdist.run(root=ROOT, selectors=TEST_ROOTS, owned_nodes=list(data["owners"]),
                                      selected=data["shards"][args.role], output=args.output,
                                      workers=allocation["workers"], allowed_skips=partition.read_json(
                                          ROOT / "ci/portable-platform-skips.json"))
        finally:
            for key in ("NODEWERK_NW53_CHECKER_REQUIRED", "NODEWERK_NW53_CHECKER_PATH", "NODEWERK_NW53_CHECKER_SHA256"):
                os.environ.pop(key, None)
        if needed:
            uses = audit["tests"][partition.CHECKER_NODE]["reports"]
            if any(item["outcome"] != "passed" for item in uses):
                raise ValueError("selected native checker node did not execute and pass")
            write(args.output / "checker.json", proof)
        write(args.output / "allocation.json", allocation)
        seal(args.output, args.role, identity, data)
    else:
        producers = json.loads(os.environ["PORTABLE_PRODUCERS"])
        value = live_partition()
        if partition.read_json(args.input / PREP / "partition.json") != value:
            raise ValueError("prepared partition differs from independently collected source")
        audits = {}
        allowed_skips = partition.read_json(ROOT / "ci/portable-platform-skips.json")
        for role in NEW_JOBS:
            artifact = producers[role]
            envelope = authenticate_folder(args.input / role, role, identity, artifact["payload_sha"])
            if envelope["partition"] != value["partition_sha256"]:
                raise ValueError(f"{role}: wrong partition")
            if role == PREP:
                continue
            folder = args.input / role
            audit = partition.read_json(folder / "audit.json")
            cpu = partition.read_json(folder / "allocation.json")
            portable_cpu.validate_record(cpu, platform="linux")
            portable_xdist.validate_record(audit, value["shards"][role], allowed_skips, cpu["workers"])
            if role == partition.ROLES[0]:
                verify_checker(partition.read_json(folder / "checker.json"), identity)
            audits[role] = {"audit": audit, "allocation": cpu}
        args.output.mkdir(parents=True, exist_ok=False)
        merge_junit([args.input / role / "junit.xml" for role in partition.ROLES], args.output / "junit.xml")
        merged = {"schema": FORMAT, "identity": identity, "partition": value["partition_sha256"],
                  "producers": producers, "nodes": sum(len(v) for v in value["shards"].values()),
                  "junit_sha256": sha(args.output / "junit.xml")}
        write(args.output / "receipt.json", merged)
        summary(value, audits)
        outputs(binding=partition.digest(merged), bundle=sha(args.output / "receipt.json"))


if __name__ == "__main__":
    main()
