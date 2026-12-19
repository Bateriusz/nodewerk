"""Pinned xdist controller audit and opt-in worker collection filter."""
from __future__ import annotations

from collections import defaultdict
from importlib import import_module
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time

import pytest
from _pytest.subtests import SubtestReport


PYTEST = "9.2.0"
XDIST = "3.9.0"
AUDIT_SCHEMA = "nodewerk-xdist-audit-v1"
WORKER_INPUT = "nodewerk_xdist_selection"
WORKER_OUTPUT = "nodewerk_xdist_collection"
NESTED = "NODEWERK_XDIST_NESTED"
SHARED_ROOT = "NW_CI_PORTABLE_SHARED_ROOT"
PLUGIN = "tools.ci.portable_xdist"
OUTCOMES = {"passed", "failed", "skipped"}


def guard_top_level() -> None:
    if os.environ.get(NESTED) or os.environ.get("PYTEST_XDIST_WORKER"):
        raise ValueError("cannot start runner-sized pytest inside an existing worker pool")


def duration_ms(value: float) -> int:
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError("invalid pytest duration")
    return round(value * 1_000)


def skip_reason(report) -> str | None:
    if not report.skipped:
        return None
    raw = report.longrepr
    return str(raw[2] if isinstance(raw, tuple) else raw).removeprefix("Skipped: ")


def validate_record(record: dict, expected: list[str], allowed_skips: dict[str, str],
                    workers: int) -> None:
    """Recompute setup/call/teardown completeness from the normalized record."""
    fields = {"schema", "expected_workers", "workers", "tests", "unexpected", "collection_errors",
              "pytest_status", "pytest_version", "xdist_version", "wall_ms"}
    if (not isinstance(record, dict) or set(record) != fields
            or record["schema"] != AUDIT_SCHEMA or record["expected_workers"] != workers
            or record["unexpected"] != [] or record["collection_errors"] != []
            or type(record["pytest_status"]) is not int or record["pytest_status"] != 0
            or record["pytest_version"] != PYTEST or record["xdist_version"] != XDIST
            or type(record["wall_ms"]) is not int or record["wall_ms"] < 0
            or not expected or len(expected) != len(set(expected))):
        raise ValueError("nonpassing or malformed pytest audit")
    worker_facts = record["workers"]
    if not isinstance(worker_facts, dict) or set(worker_facts) != {f"gw{i}" for i in range(workers)}:
        raise ValueError("incorrect pytest worker identities")
    for name, facts in worker_facts.items():
        if (not isinstance(facts, dict)
                or set(facts) != {"collections", "shutdown", "worker_errors", "cpu_ms", "peak_kib"}
                or facts["collections"] != [expected] or facts["shutdown"] != [None]
                or facts["worker_errors"] != []
                or any(facts[key] is not None and (type(facts[key]) is not int or facts[key] < 0)
                       for key in ("cpu_ms", "peak_kib"))):
            raise ValueError(f"{name}: missing, divergent or failed worker collection/shutdown")
    observed = record["tests"]
    if not isinstance(observed, dict) or set(observed) != set(expected):
        raise ValueError("executed nodes differ from exact portable selection")
    for node, value in observed.items():
        if (not isinstance(value, dict) or set(value) != {"starts", "reports"}
                or type(value["starts"]) is not int or value["starts"] != 1
                or not isinstance(value["reports"], list) or not value["reports"]):
            raise ValueError(f"{node}: duplicate or missing parent start or reports")
        events = value["reports"]
        worker_ids = set()
        stages = []
        for event in events:
            if (not isinstance(event, dict)
                    or set(event) != {"worker", "when", "outcome", "ms", "skip", "subtest", "index"}
                    or not isinstance(event["worker"], str) or event["worker"] not in worker_facts
                    or event["when"] not in ("setup", "call", "teardown")
                    or not isinstance(event["outcome"], str) or event["outcome"] not in OUTCOMES
                    or type(event["ms"]) is not int or event["ms"] < 0
                    or type(event["index"]) is not int or event["index"] < 0
                    or type(event["subtest"]) is not bool):
                raise ValueError(f"{node}: invalid report phase")
            index = event["index"]
            if index >= len(expected) or expected[index] != node:
                raise ValueError(f"{node}: worker reported a foreign collection index")
            worker_ids.add(event["worker"])
            outcome = event["outcome"]
            if outcome == "failed":
                raise ValueError(f"{node}: failed pytest phase")
            if outcome == "skipped":
                if not isinstance(event["skip"], str) or allowed_skips.get(node) != event["skip"]:
                    raise ValueError(f"{node}: unexpected skip: {event['skip']!r}")
            elif event["skip"] is not None:
                raise ValueError(f"{node}: passing report carries a skip")
            if event["subtest"]:
                if event["when"] != "call" or stages != [("setup", "passed")]:
                    raise ValueError(f"{node}: subtest report outside parent call")
            else:
                stages.append((event["when"], outcome))
        if len(worker_ids) != 1:
            raise ValueError(f"{node}: multiple workers claim one parent execution")
        names = [when for when, _ in stages]
        if (not stages or names not in (["setup", "teardown"], ["setup", "call", "teardown"])
                or (len(stages) == 3) != (stages[0][1] == "passed")):
            raise ValueError(f"{node}: missing, duplicated or out-of-order parent phase")


class ControllerAudit:
    def __init__(self, *, all_nodes: list[str], selected: list[str], workers: int):
        self.all_nodes = all_nodes
        self.selected = selected
        self.n = workers
        self.worker = {}
        self.tests = defaultdict(lambda: {"starts": 0, "reports": []})
        self.unexpected = []
        self.collection_errors = []
        self.start = time.monotonic()

    def pytest_configure_node(self, node):
        name = node.gateway.id
        if name in self.worker:
            self.unexpected.append(f"duplicate worker launch {name}")
        else:
            self.worker[name] = {"collections": [], "shutdown": [], "worker_errors": [],
                                 "cpu_ms": None, "peak_kib": None}
        node.workerinput[WORKER_INPUT] = {"all": self.all_nodes, "selected": self.selected}

    def pytest_xdist_node_collection_finished(self, node, ids):
        self.worker[node.gateway.id]["collections"].append(list(ids))

    def pytest_testnodedown(self, node, error):
        details = self.worker[node.gateway.id]
        details["shutdown"].append(None if error is None else str(error))
        report = getattr(node, "workeroutput", {}).get(WORKER_OUTPUT)
        if not isinstance(report, dict) or set(report) != {"worker_errors", "cpu_ms", "peak_kib"}:
            details["worker_errors"].append("worker receipt is absent")
        else:
            details["worker_errors"] = report["worker_errors"]
            details["cpu_ms"] = report["cpu_ms"]
            details["peak_kib"] = report["peak_kib"]

    def pytest_collectreport(self, report):
        if not report.passed:
            self.collection_errors.append(str(report.nodeid))

    def pytest_runtest_logstart(self, nodeid, location):
        self.tests[nodeid]["starts"] += 1

    def pytest_runtest_logreport(self, report):
        try:
            normalized = {"worker": getattr(report, "worker_id", None),
                          "index": getattr(report, "item_index", None), "when": report.when,
                          "outcome": report.outcome, "ms": duration_ms(report.duration),
                          "subtest": isinstance(report, SubtestReport), "skip": skip_reason(report)}
        except (ValueError, AttributeError) as err:
            self.unexpected.append(f"{report.nodeid}: {err}")
        else:
            self.tests[report.nodeid]["reports"].append(normalized)

    def record(self, rc):
        return {"schema": AUDIT_SCHEMA, "expected_workers": self.n, "workers": self.worker,
                "tests": dict(self.tests), "unexpected": self.unexpected,
                "collection_errors": self.collection_errors, "pytest_status": int(rc),
                "pytest_version": pytest.__version__, "xdist_version": version("pytest-xdist"),
                "wall_ms": duration_ms(time.monotonic() - self.start)}


class WorkerSelection:
    def __init__(self, data):
        self.all = data["all"]
        self.selected = data["selected"]
        self.errors = []

    def pytest_collectreport(self, report):
        if not report.passed:
            self.errors.append(f"nonpassing collection item {report.nodeid}: {report.outcome}")

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        ids = [item.nodeid for item in items]
        if len(ids) != len(set(ids)) or set(ids) != set(self.all):
            raise pytest.UsageError("worker's actual full collection differs from the independent inventory")
        lookup = {item.nodeid: item for item in items}
        selected_set = set(self.selected)
        dropped = [item for item in items if item.nodeid not in selected_set]
        items[:] = [lookup[node] for node in self.selected]
        if dropped:
            config.hook.pytest_deselected(items=dropped)

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionfinish(self, session):
        peak = None
        if sys.platform == "linux":
            import resource
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        session.config.workeroutput[WORKER_OUTPUT] = {
            "worker_errors": self.errors, "cpu_ms": duration_ms(time.process_time()), "peak_kib": peak,
        }


def pytest_configure(config):
    if hasattr(config, "workerinput"):
        data = config.workerinput.get(WORKER_INPUT)
        if not isinstance(data, dict) or set(data) != {"all", "selected"}:
            raise pytest.UsageError("missing authenticated portable worker selection")
        os.environ[NESTED] = "1"
        # The xdist basetemp is per worker; use a sibling so pytest's tmp_path
        # initialization cannot delete a subprocess's temporary working files.
        base = Path(config.option.basetemp)
        private = base.with_name(base.name + "-process").resolve()
        private.mkdir(parents=True, exist_ok=False)
        for key in ("TMPDIR", "TMP", "TEMP"):
            os.environ[key] = str(private)
        tempfile.tempdir = None
        # These defaults only govern eligible portable/focused worker children.
        # Explicit native CI proof commands are not driven by this launcher.
        os.environ["NW_CI_CPU_SLOTS"] = "1"
        os.environ["CTEST_PARALLEL_LEVEL"] = "1"
        os.environ["CMAKE_BUILD_PARALLEL_LEVEL"] = "1"
        os.environ["OMP_NUM_THREADS"] = "1"
        config.pluginmanager.register(WorkerSelection(data))


def scratch_parent(root: Path) -> Path:
    hosted = os.environ.get("GITHUB_ACTIONS") == "true"
    key = "RUNNER_TEMP" if hosted else "local temporary directory"
    raw = os.environ.get("RUNNER_TEMP") if hosted else tempfile.gettempdir()
    if not raw or not Path(raw).is_absolute():
        raise ValueError(f"{key} must be an absolute directory")
    try:
        parent = Path(raw).resolve(strict=True)
    except OSError as err:
        raise ValueError(f"{key} cannot be resolved") from err
    if not parent.is_dir():
        raise ValueError(f"{key} is not a directory")
    # Pytest creates byte fixtures with real executable names. Keeping any
    # ancestor of their paths inside the checkout lets repository build/**
    # discovery promote another test's synthetic files as native proof inputs.
    if parent.is_relative_to(root):
        raise ValueError(f"{key} must be outside the repository checkout")
    return parent


def run(*, root: Path, selectors: list[str], owned_nodes: list[str], selected: list[str],
        output: Path, workers: int, allowed_skips: dict[str, str]) -> dict:
    guard_top_level()
    if type(workers) is not int or workers < 1:
        raise ValueError("invalid detected pytest worker count")
    if pytest.__version__ != PYTEST or version("pytest-xdist") != XDIST:
        raise ValueError("pytest/xdist versions differ from the reviewed hosted pins")
    if (len(owned_nodes) != len(set(owned_nodes)) or len(selected) != len(set(selected))
            or not selected or not set(selected) <= set(owned_nodes)):
        raise ValueError("invalid selection for runner")
    repository = root.resolve(strict=True)
    scratch_base = scratch_parent(repository)
    output.mkdir(parents=True, exist_ok=False)
    scratch = tempfile.TemporaryDirectory(prefix="nw53-pytest-", dir=scratch_base)
    audit = ControllerAudit(all_nodes=owned_nodes, selected=selected, workers=workers)
    env_flags = ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTEST_DISABLE_PLUGIN_AUTOLOAD", NESTED, SHARED_ROOT,
                 "NW56_NEUTRAL_NATIVE_QUALIFICATION")
    prior = {name: os.environ.get(name) for name in env_flags}
    try:
        # Fresh controller-owned sibling of worker basetemp trees. Reviewed
        # immutable readers only; never a persistent or previous-run cache.
        shared = Path(scratch.name) / "shared-readers"
        shared.mkdir(exist_ok=False)
        os.environ[SHARED_ROOT] = str(shared.resolve())
        os.environ.pop("PYTEST_ADDOPTS", None)
        os.environ.pop("PYTEST_PLUGINS", None)
        # The outer hosted planner has already validated its qualification.
        # Synthetic planner tests must not inherit that event-specific opt-in.
        if os.environ.get("NW56_NEUTRAL_NATIVE_QUALIFICATION") == "hosted-v1":
            os.environ.pop("NW56_NEUTRAL_NATIVE_QUALIFICATION")
        os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        os.environ[NESTED] = "1"
        # The preceding collection can import both the local filter and
        # xdist.plugin (e.g. tests importing xdist). Register already-loaded
        # plugins before pytest handles -p, rather than asking it to rewrite
        # modules that are already imported. Keep -p for fresh worker
        # processes and let pytest import xdist itself if still unloaded.
        plugin = import_module(PLUGIN)
        plugins = [plugin]
        if "xdist.plugin" in sys.modules:
            plugins.append(sys.modules["xdist.plugin"])
        plugins.append(audit)
        rc = pytest.main(["-q", "-p", "xdist.plugin", "-p", PLUGIN, "-p", "no:cacheprovider",
                          "-o", "addopts=", "--rootdir", str(repository), "-n", str(workers),
                          "--max-worker-restart=0", "--dist=load", "--durations=25", "-rs",
                          "--junitxml", str((output / "junit.xml").resolve()), "--basetemp",
                          str(Path(scratch.name) / "fixtures"), "--", *selectors], plugins=plugins)
    finally:
        for name, old in prior.items():
            if old is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = old
        try:
            scratch.cleanup()
        except OSError as err:
            audit.unexpected.append(f"owned worker scratch cleanup failed: {err}")
    record = audit.record(rc)
    (output / "audit.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n",
                                       encoding="utf-8")
    validate_record(record, selected, allowed_skips, workers)
    return record
