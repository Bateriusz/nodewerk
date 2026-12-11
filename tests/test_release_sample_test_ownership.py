"""Portable ownership of source tests independently of Windows ZIP delivery."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ci"))
from portable_tests import check_collection

ANCHOR = "tests/test_release_sample_test_ownership.py"
SAMPLE_MODULES = (
    "samples/galloping-horse/proofs_test.py",
    "samples/black-hole-gargantua/test_gargantua_project.py",
    "samples/in-walks-barbarella/test_barbarella_project.py",
    "samples/candytron/test_candytron_start004_controls.py",
)


def config():
    return json.loads((ROOT / "ci" / "test-ownership.v1.json").read_bytes())


def modeled_collection(rules):
    # Every family has at least one node even when no optional sample exists.
    # This is deliberately separate from the full real pytest collection in CI.
    return [
        next(path for path in family["patterns"] if path.startswith("tests/")).replace("*", "example")
        + "::test_example"
        for family in rules["families"]
    ]


def test_release_sample_project_modules_have_one_owner():
    rules = config()
    selected, = [f for f in rules["families"] if f["name"] == "release-samples"]
    assert set(selected["patterns"]) == {ANCHOR, *SAMPLE_MODULES}
    assert selected["broad_gate"] == "ci.yml:portable-contracts"
    assert selected["platform_gate"] == "windows-release-samples"
    assert len({Path(s).stem.casefold() for s in SAMPLE_MODULES}) == len(SAMPLE_MODULES)
    baseline = modeled_collection(rules)
    assert check_collection(baseline, rules)[ANCHOR + "::test_example"] == "release-samples"
    full = [s + "::test_example" for s in SAMPLE_MODULES]
    owned = check_collection(baseline + full, rules)
    assert all(owned[node] == "release-samples" for node in full)


def test_release_sample_ownership_still_rejects_unknown_or_overlapping_modules():
    rules = config()
    baseline = modeled_collection(rules)
    for path in ("samples/unknown/test_project.py", "samples/in-walks-barbarella/test_project.py",
                 "tests/test_unknown_future_namespace.py"):
        with pytest.raises(ValueError, match=r"expected exactly one functional owner, found \[\]"):
            check_collection(baseline + [path + "::test_example"], rules)
    overlap = deepcopy(rules)
    overlap["families"][0]["patterns"].append(SAMPLE_MODULES[0])
    with pytest.raises(ValueError, match=r"expected exactly one functional owner, found .*general.*release-samples"):
        check_collection(baseline + [SAMPLE_MODULES[0] + "::test_example"], overlap)


def test_enrolled_release_samples_ship_their_portable_test_module():
    for path in SAMPLE_MODULES:
        module = ROOT / path
        manifest = module.with_name("delivery.json")
        if manifest.is_file():
            assert module.is_file(), f"enrolled sample is missing {path}"
            assert module.name in json.loads(manifest.read_bytes())["tools"], path
