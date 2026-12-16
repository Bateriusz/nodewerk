"""Independent integer-rational observer against pre-implementation Fraction vectors."""
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/ci"))
import bunt_raster_spatial_reference as reference

VECTORS = json.loads((ROOT / "fixtures/nw06/raster-prefilter/vectors.json").read_bytes())["cases"]


def rational_hash(image, late=None):
    rows = [[Fraction(value) if late is None else Fraction(value * late[channel], 65025)
             for channel, value in enumerate(rgb)] for rgb in image.pixels]
    data = [[f"{value.numerator}/{value.denominator}" for value in rgb] for rgb in rows]
    return sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def source(case):
    return reference.Image(*case["base_extent"], tuple(tuple(rgb) for rgb in case["base_rgb8"]))


@pytest.mark.parametrize("case", VECTORS, ids=[row["name"] for row in VECTORS])
def test_prefilter_integer_reference_matches_frozen_fraction_stages(case):
    result, stages = reference.render(source(case), case["recipe"])
    assert rational_hash(stages["seed"]) == case["seed_hash"]
    assert [rational_hash(image) for image in stages["passes"]] == case["pass_hashes"]
    assert rational_hash(stages["grade"]) == case["grade_hash"]
    assert rational_hash(result, case["late"]) == case["output_hash"]


def test_prefilter_neutral_vectors_reject_all_nineteen_wrong_rules():
    rejected = set()
    for case in VECTORS:
        for mutation, result in reference.mutants(source(case), case["recipe"], case["late"]).items():
            if result["pixels_outside_value_tolerance"] or result["lattice"]["failed_pixels"]:
                rejected.add(mutation)
    assert rejected == set(reference.MUTANTS + reference.PREFILTER_MUTANTS)
    assert len(rejected) == 19


def test_prefilter_zero_addition_preserves_the_complete_v1_reference():
    case = VECTORS[0]
    legacy = dict(case["recipe"], version=1)
    del legacy["input_add_rgb8"]
    selected = dict(legacy, version=2, input_add_rgb8=[0, 0, 0])
    base = source(case)
    assert reference.render(base, legacy) == reference.render(base, selected)
