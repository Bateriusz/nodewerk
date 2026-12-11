"""Disabled NW-54 plans must not confuse a fixture check with CI qualification."""
from copy import deepcopy
import os
from pathlib import Path
import subprocess
import sys

import pytest

from tools.ci import windows_experiment as experiment


SOURCE = {"repository": "Bateriusz/nodewerk", "workflow": ".github/workflows/ci.yml",
          "head": "a"*40, "base": "b"*40, "revision": "c"*40, "tree": "d"*40,
          "plan": "e"*64, "stock_yaml": "f"*40}
ATTEMPT = {"run": "123", "attempt": "2"}
CONFIGS = [{"id": "p2-1x2", "kind": "production-target", "shards": 2, "outer": 1, "ninja": 2},
           {"id": "p3-2x2", "kind": "production-target", "shards": 3, "outer": 2, "ninja": 2},
           {"id": "s2-1x2", "kind": "release-sample", "shards": 2, "outer": 1, "ninja": 2}]


def plan():
    jobs = dict.fromkeys(experiment.ROLES, False)
    for job in ("portable-contracts", "windows-production", "windows-release-samples",
                "windows-native-proofs", "windows-film", "cpu-reference"):
        jobs[job] = True
    return {"id": SOURCE["plan"], "revision": SOURCE["revision"], "tree": SOURCE["tree"],
            "base": SOURCE["base"], "event": "pull_request", "delivery": "none",
            "routing_error": None, "docs_only": False, "jobs": jobs, "release_template": True,
            "groups": {"native": True, "film": True},
            "targets": [{"id": f"target-{n}", "manifest": f"manifest-{n}"} for n in range(7)],
            "release_samples": {k: {"id": k} for k in (*sorted(experiment.SPECIAL_SAMPLES),
                                                      "other-a", "other-b", "other-c")}}


def evidence(spec):
    receipts = []
    observations = []
    for variant, graph in spec["arms"].items():
        for lane, nodes in graph.items():
            fields = {"scope": {"identity": deepcopy(SOURCE), **ATTEMPT, "spec": spec["digest"],
                                "variant": variant, "lane": lane},
                      "producer": str(1+len(receipts)), "artifact": str(100+len(receipts)),
                      "archive_sha256": "6"*64, "payload_sha256": "7"*64}
            receipts.append({"schema": experiment.RECEIPT, **deepcopy(fields),
                             "outcomes": dict.fromkeys(nodes, "passed")})
            observations.append({"schema": experiment.OBSERVATION, **fields, "conclusion": "success"})
    return receipts, observations


def test_every_variant_covers_exact_stock_obligations_and_retains_special_witnesses():
    value = experiment.describe(plan(), SOURCE, CONFIGS)
    assert value["enabled"] is False
    assert value == experiment.describe(plan(), SOURCE, CONFIGS)
    for graph in value["arms"].values():
        flat = [node for nodes in graph.values() for node in nodes]
        assert len(flat) == len(set(flat)) == len(value["obligations"])
        assert set(flat) == set(value["obligations"])
    assert "witness:native-readback-1440p" in value["arms"]["p2-1x2"]["windows-production.0"]
    assert "producer:release-template" in value["arms"]["p3-2x2"]["windows-production.0"]
    dotted = plan()
    dotted["targets"][0]["id"] = "nw14.hotel_corridor.native"
    assert "production-target:nw14.hotel_corridor.native" in experiment.describe(dotted, SOURCE, CONFIGS)["obligations"]
    assert "stock:windows-native-proofs" in value["arms"]["s2-1x2"]["windows-native-proofs.0"]
    for slug in experiment.SPECIAL_SAMPLES:
        assert f"release-sample:{slug}" in value["arms"]["s2-1x2"]["windows-release-samples.0"]


def test_variant_worker_factor_requires_nonempty_saturated_shards():
    bad = dict(CONFIGS[1], shards=4)
    with pytest.raises(ValueError, match="overshoots"):
        experiment.describe(plan(), SOURCE, [bad])
    for bad in [dict(CONFIGS[1], shards=True), dict(CONFIGS[1], outer=4), dict(CONFIGS[1], ninja=4)]:
        with pytest.raises(ValueError):
            experiment.describe(plan(), SOURCE, [bad])


@pytest.mark.parametrize("updates", [
    {"event": "workflow_dispatch"}, {"delivery": "production"}, {"routing_error": "fallback"},
    {"docs_only": True}, {"jobs": {}},
])
def test_closed_selection_refuses_other_routes(updates):
    with pytest.raises(ValueError):
        experiment.describe(plan() | updates, SOURCE, CONFIGS)


def test_closed_scope_cannot_rename_checkout_or_omit_source():
    for changes in ({"repository": "other/nodewerk"}, {"plan": "1"*64},
                    {"tree": "1"*40}, {"workflow": ".github/workflows/production.yml"}):
        with pytest.raises(ValueError, match="reviewed-source"):
            experiment.describe(plan(), SOURCE | changes, CONFIGS)


def test_complete_attempt_evidence_is_only_a_fixture_result():
    value = experiment.describe(plan(), SOURCE, CONFIGS)
    receipts, observations = evidence(value)
    report = experiment.verify(plan(), SOURCE, CONFIGS, ATTEMPT, list(reversed(receipts)), observations)
    assert report["enabled"] is False and report["evidence_rows"] == len(receipts)
    assert report["claim"] == "local protocol consistency only, not qualification"


@pytest.mark.parametrize("bad", [
    "missing", "duplicate", "stale", "cross-variant", "wrong-role", "wrong-tree", "wrong-plan",
    "wrong-job", "wrong-upload", "bad-archive", "bad-payload", "required-skipped", "extra-outcome",
    "failed", "cancelled", "duplicate-upload", "duplicate-job",
])
def test_independent_check_refuses_partial_foreign_or_failed_result(bad):
    value = experiment.describe(plan(), SOURCE, CONFIGS)
    receipts, observations = evidence(value)
    first = receipts[0]
    if bad == "missing":
        receipts.pop()
    elif bad == "duplicate":
        receipts[0] = deepcopy(receipts[1])
    elif bad == "stale":
        first["scope"]["attempt"] = "1"
    elif bad == "cross-variant":
        first["scope"]["variant"] = CONFIGS[0]["id"]
    elif bad == "wrong-role":
        first["scope"]["lane"] = "wrong.0"
    elif bad == "wrong-tree":
        first["scope"]["identity"]["tree"] = "1"*40
    elif bad == "wrong-plan":
        first["scope"]["spec"] = "1"*64
    elif bad == "wrong-job":
        first["producer"] = "99"
    elif bad == "wrong-upload":
        first["artifact"] = "999"
    elif bad in ("bad-archive", "bad-payload"):
        first["archive_sha256" if bad == "bad-archive" else "payload_sha256"] = "1"*64
    elif bad == "required-skipped":
        first["outcomes"][next(iter(first["outcomes"]))] = "skipped"
    elif bad == "extra-outcome":
        first["outcomes"]["unselected"] = "passed"
    elif bad in ("failed", "cancelled"):
        observations[0]["conclusion"] = {"failed": "failure", "cancelled": "cancelled"}[bad]
    elif bad == "duplicate-upload":
        observations[0]["artifact"] = observations[1]["artifact"]
    elif bad == "duplicate-job":
        observations[0]["producer"] = observations[1]["producer"]
    with pytest.raises(ValueError):
        experiment.verify(plan(), SOURCE, CONFIGS, ATTEMPT, receipts, observations)


def test_actions_invocation_is_disabled_before_reading_any_inputs():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, "-m", "tools.ci.windows_experiment", "describe",
                             "--variants", "does-not-exist.json"], cwd=root,
                            env={**os.environ, "GITHUB_ACTIONS": "true", "PLAN": "not a plan"},
                            capture_output=True, text=True, timeout=15)
    assert result.returncode != 0 and not result.stdout
    assert "experiment execution not enabled" in result.stderr

@pytest.mark.parametrize("forgery", ["erase-all-arms", "replace-pinned-obligation"])
def test_proof_cannot_supply_or_rewrite_the_verifiers_expected_graph(forgery):
    value = experiment.describe(plan(), SOURCE, CONFIGS)
    if forgery == "erase-all-arms":
        value["arms"].clear()
    else:
        value["arms"]["stock"]["cpu-reference.0"] = ["stock:does-not-exist"]
    receipts, observations = evidence(value)
    # The attacker's receipts reuse the authentic spec digest even though
    # they were built from a self-consistent forged graph.
    with pytest.raises(ValueError, match="wrong evidence cardinality|extra, skipped"):
        experiment.verify(plan(), SOURCE, CONFIGS, ATTEMPT, receipts, observations)
