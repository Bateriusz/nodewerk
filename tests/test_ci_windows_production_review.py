"""Executable local fixtures for the pinned, non-authority production review."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from tools.ci import windows_production_review as review
from test_ci_windows_experiment import CONFIGS


ROOT = Path(__file__).resolve().parents[1]
VARIANT = "p3-2x2"


@pytest.fixture
def actual(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools/ci"))
    import product_plan

    # Run the real planner's broad route, not a hand-authored product target list.
    plan = product_plan.make("pull_request", ["tools/ci/product_plan.py"], "a"*40, "b"*40, "c"*40)
    identity = {"repository": "Bateriusz/nodewerk", "workflow": review.WORKFLOW,
                "head": "d"*40, "base": plan["base"], "revision": plan["revision"],
                "tree": plan["tree"], "plan": plan["id"], "stock_yaml": review.STOCK_YAML_BLOB}
    files = review.expected_files(ROOT)
    return plan, identity, CONFIGS, VARIANT, files


def outcomes(spec):
    return [{"scope": spec["digest"], "leaf": key, "owner": step["owner"],
             "command": step["command"], "conclusion": "success"}
            for key, step in spec["leaves"].items()]


def test_real_stock_plan_records_split_leaves_and_retained_conditional_proofs(actual):
    spec = review.production_fixture_spec(*actual)
    leaves = spec["leaves"]
    assert leaves["windows-production:05"]["owner"] == "windows-production-residual"  # pinned Windows tools
    assert leaves["windows-production:07"]["owner"] == "release-template"
    assert leaves["windows-production:09"]["owner"] == "release-template"  # payload seal
    assert leaves["windows-production:22"]["owner"] == "readback-1440p"
    assert leaves["windows-production:23"]["owner"] == "readback-1440p"  # independent retained upload
    assert leaves["windows-production:45"]["owner"] == "windows-production-residual"  # ray diagnostic
    assert leaves["windows-production:63"]["owner"] == "windows-production-residual"  # completion, no alias
    assert leaves["ci-verdict:10"]["owner"] == "independent-stock-verify"
    assert "windows-production:21" not in leaves  # no double-counted stock dispatch
    assert set(spec["replaced"]["windows-production:21"]["by"]) == {
        key for key, leaf in leaves.items() if leaf["group"] in ("native-target", "native-payload")
    }
    assert len([key for key in leaves if key.startswith("target:")]) == len(actual[0]["targets"]) == 7
    assert all(f"windows-production:{index:02d}" not in leaves for index in review.PRODUCTION["delivery"])
    assert all(f"windows-production:{index:02d}" not in leaves for index in review.PRODUCTION["historic-pr70"])
    assert review.check_fixture_outcomes(*actual, outcomes(spec))["enabled"] is False


def test_both_cube_forms_and_non_gpu_probe_selected_from_original_conditions(actual):
    plan, identity, configs, variant, files = actual
    for profiles in ([], ["1080p", "1440p", "2160p"]):
        next_plan = deepcopy(plan)
        next_plan["groups"]["gpu"] = False
        next_plan["cube_player"] = True
        next_plan["cube_target"] = {"profiles": profiles}
        leaves = review.production_fixture_spec(next_plan, identity, configs, variant, files)["leaves"]
        assert "windows-production:12" in leaves  # local capability probe
        assert ("windows-production:24" in leaves) is (not profiles)
        assert ("ci-verdict:12" in leaves) is (not profiles)
        assert ("windows-production:29" in leaves) is bool(profiles)
        assert ("ci-verdict:19" in leaves) is bool(profiles)
    blocked = deepcopy(plan)
    blocked["jobs"]["windows-nw23-proof"] = True
    with pytest.raises(ValueError, match="not a supported"):
        review.production_fixture_spec(blocked, identity, configs, variant, files)


def test_same_name_changed_command_and_guarded_workflow_are_not_recognized(actual):
    *args, files = actual
    workflow = files[review.WORKFLOW]
    marker = b"    - name: Prove native 1440p headless readback against independent ray controls"
    start = workflow.index(marker)
    mutated = workflow[:start] + workflow[start:].replace(b"tools/film_readback.py", b"tools/film_stub.py", 1)
    assert mutated.count(marker) == 1
    for bad in (files | {review.WORKFLOW: mutated},
                files | {review.WORKFLOW: workflow + b"\n# extra guarded workflow content\n"},
                files | {review.WINDOWS_ACTION: files[review.WINDOWS_ACTION] + b"\n# changed action"}):
        with pytest.raises(ValueError, match="recognized stock source changed"):
            review.production_fixture_spec(*args, bad)
    assert review.production_fixture_spec(*args, {k: v.replace(b"\n", b"\r\n") for k, v in files.items()}) == (
        review.production_fixture_spec(*actual))


@pytest.mark.parametrize("case", ["duplicate-readback", "remove-residual", "wrong-owner",
                                  "unselected-command", "selected-skipped"])
def test_independent_local_outcomes_reject_duplicate_missing_and_unowned_stock_leaves(actual, case):
    spec = review.production_fixture_spec(*actual)
    rows = outcomes(spec)
    readback = next(row for row in rows if row["leaf"] == "windows-production:22")
    rest = next(row for row in rows if row["leaf"] == "windows-production:45")
    if case == "duplicate-readback":
        rows.remove(rest)
        rows.append(readback.copy())
    elif case == "remove-residual":
        rows.remove(rest)
    elif case == "wrong-owner":
        readback["owner"] = "windows-production-residual"
    elif case == "unselected-command":
        readback["leaf"] = "windows-production:30"
    else:
        rest["conclusion"] = "skipped"
    with pytest.raises(ValueError):
        review.check_fixture_outcomes(*actual, rows)


def make_shards(actual, temp):
    from tools.ci import native_production
    import payload

    spec = review.production_fixture_spec(*actual)
    rows = {}
    for leaf, step in spec["leaves"].items():
        if step["group"] != "native-target":
            continue
        name = leaf.removeprefix("target:")
        group = rows.setdefault(step["owner"], {"scope": spec["digest"], "targets": {}})
        folder = temp / step["owner"] / name
        folder.mkdir(parents=True)
        (folder / "nodewerk-player.exe").write_bytes(f"not a PE: fixture {name}".encode())
        (folder / "build.json").write_text("{}", encoding="utf-8")
        group["targets"][name] = {"path": folder, "files": payload.inventory(folder)}
    return rows, native_production


def test_real_stock_assembly_and_verify_set_use_the_exact_native_role_union(actual, tmp_path, monkeypatch):
    rows, native = make_shards(actual, tmp_path)
    expected = []
    def per_target(role, target, plan, *, build_only):
        assert build_only is True
        assert role.name == target["id"] and plan == actual[0]
        expected.append(target["id"])
    # Preserve the actual aggregate/index/download verifier. Only the
    # per-target native PE check is synthetic in this fixture.
    monkeypatch.setattr(native, "verify_role", per_target)
    out = tmp_path / "aggregate"
    review.assemble_production_fixture(*actual, rows, out)
    assert expected == [t["id"] for t in actual[0]["targets"]]
    index = json.loads((out / "production-index.json").read_bytes())
    assert [r["target"]["id"] for r in index["roles"]] == expected


@pytest.mark.parametrize("case", ["missing-shard", "partial-targets", "foreign-target", "foreign-scope", "tampered"])
def test_partial_or_foreign_target_set_does_not_reach_stock_assembly(actual, tmp_path, monkeypatch, case):
    rows, native = make_shards(actual, tmp_path)
    monkeypatch.setattr(native, "assemble", lambda *_: pytest.fail("invalid shard graph reached stock assembly"))
    lane = next(iter(rows))
    target = next(iter(rows[lane]["targets"]))
    if case == "missing-shard":
        rows.pop(lane)
    elif case == "partial-targets":
        rows[lane]["targets"].pop(target)
    elif case == "foreign-target":
        rows[lane]["targets"]["foreign-target"] = rows[lane]["targets"].pop(target)
    elif case == "foreign-scope":
        rows[lane]["scope"] = "1"*64
    else:
        (rows[lane]["targets"][target]["path"] / "build.json").write_text("tampered")
    out = tmp_path / "aggregate"
    with pytest.raises(ValueError):
        review.assemble_production_fixture(*actual, rows, out)
    assert not out.exists()
