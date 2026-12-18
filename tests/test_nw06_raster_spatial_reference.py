"""Independent frozen R2 arithmetic controls; no product-rendered expectations."""
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/ci"))
import bunt_raster_spatial_reference as reference

FIXTURES = ROOT / "fixtures/nw06/raster-spatial"
FROZEN = json.loads((FIXTURES / "r2-controls.json").read_bytes())


def image(width, height, function):
    return reference.Image(width, height, tuple(function(x, y) for y in range(height) for x in range(width)))


def stats(value):
    codes = [code for rgb in value.pixels for code in rgb]
    return {"shape": [value.height, value.width, 3], "minimum": min(codes), "maximum": max(codes),
            "rgb8_sha256": reference.code_hash(value)}


@pytest.mark.parametrize("name,codes,width,height", [
    ("astra_half_seed", (1,) * 32 + (32,) * 32, 64, 48),
    ("sol_high_gain", (1, 32), 2, 1),
    ("pair_half_up", (0, 1), 2, 1),
    ("combine_half_up", (0, 0, 1), 3, 1),
    ("sol_binary32_seed", (0, 11), 2, 1),
])
def test_all_five_frozen_exact_boundary_vectors(name, codes, width, height):
    frozen = FROZEN["boundaries"][name]
    base = image(width, height, lambda x, y: (codes[x],) * 3)
    assert stats(base) == frozen["input_codes"]
    output, trace = reference.render(base, frozen["recipe"])
    actual = {key: sorted({code for rgb in stage.pixels for code in rgb}) for key, stage in (
        ("seed", trace["seed"]), ("first", trace["first_pairs"][0]), ("pass", trace["passes"][0]),
        ("grade", trace["grade"]), ("final", output))}
    assert actual == frozen["exact_stages"]
    if name == "sol_binary32_seed":
        sampled, denominator = reference.sample(base, 11, 1)
        assert Fraction(sampled.pixels[3][0], denominator) == Fraction(3, 2)
        assert trace["seed"].pixels[3] == (2, 2, 2)


def neutral(name):
    if name == "rgb_ramp":
        return image(64, 48, lambda x, y: ((3*x+5*y) % 173, (11*x+2*y) % 191, (7*x+13*y) % 149))
    controls = {(0, 0): (255, 0, 0), (63, 47): (0, 255, 0), (32, 24): (0, 0, 255)}
    return image(64, 48, lambda x, y: controls.get((x, y), (82, 82, 82)))


@pytest.mark.parametrize("name", ["rgb_ramp", "rgb_edge_impulses"])
def test_frozen_neutral_stage_hashes_and_separate_mutants(name):
    base = neutral(name)
    recipe = json.loads((FIXTURES / "neutral-recipe.json").read_bytes())
    expected = FROZEN["cases"][name]
    codes, trace = reference.render(base, recipe)
    assert stats(base) == expected["input"]
    assert stats(trace["seed"]) == expected["seed"]
    assert [stats(stage) for stage in trace["passes"]] == expected["passes"]
    assert stats(trace["grade"]) == expected["grade"]
    assert stats(codes) == expected["expected_codes"]
    for mutation, actual in reference.mutants(base, recipe, (173, 211, 239)).items():
        frozen = expected["mutants"][mutation]
        assert actual["pixels_outside_value_tolerance"] == frozen["pixels_outside_value_tolerance"]
        assert actual["lattice"]["failed_pixels"] == frozen["lattice"]["failed_pixels"]
        assert actual["max_normalized_rgb_difference"] == frozen["max_normalized_rgb_difference"]
    # The half-code omission must remain a separate reject despite the one-code value allowance.
    quantization = expected["mutants"]["omit-combine-quantization"]
    assert quantization["pixels_outside_value_tolerance"] == 0
    assert quantization["lattice"]["failed_pixels"] > 0


@pytest.mark.parametrize("name", ["impulse_black", "impulse_gray82", "rgb_ramp"])
def test_preserved_source_recipe_neutral_controls(name):
    if name == "rgb_ramp":
        base = image(128, 64, lambda x, y: (reference.q8(x*255, 127), reference.q8(y*255, 63),
                                           reference.q8((127-x)*255, 127)))
    else:
        background = 0 if name == "impulse_black" else 82
        base = image(128, 64, lambda x, y: (255,)*3 if (x, y) == (64, 32) else (background,)*3)
    recipe = json.loads((FIXTURES / "source-recipe.json").read_bytes())
    codes, trace = reference.render(base, recipe)
    frozen = FROZEN["source_recipe_neutral_controls"][name]
    assert stats(base) == frozen["input"]
    assert stats(trace["grade"]) == frozen["grade"]
    assert stats(codes) == frozen["expected_codes"]
    assert sum(any(rgb) for rgb in trace["grade"].pixels) == frozen["surviving_pool_pixels"]
    if name == "impulse_black":
        assert codes == base and not any(any(rgb) for rgb in trace["grade"].pixels)


def test_all_byte_late_factors_accept_real_float32_store_order():
    f32 = lambda value: struct.unpack("<f", struct.pack("<f", value))[0]
    for factor in range(1, 256):
        actual = image(256, 1, lambda code, y: (f32(f32(code / 255) * f32(factor / 255)),) * 3)
        assert reference.lattice(actual, (factor,)*3)["failed_pixels"] == 0
        recovered = reference.recover(actual, (factor,)*3)
        assert recovered.pixels == tuple((code,)*3 for code in range(256))
    assert reference.lattice(image(1, 1, lambda x, y: (0.,)*3), (0,)*3)["failed_pixels"] == 0
    assert reference.lattice(image(1, 1, lambda x, y: (2**-30, 0., 0.)), (0,)*3)["failed_pixels"] == 1


def test_fixture_files_are_exact_approved_members():
    provenance = json.loads((FIXTURES / "provenance.json").read_bytes())
    assert provenance["design_sha256"] == "e7ad665c0fb43024129a196da0ec89cad78aa6a61d1ece38a0871bfdb24ada80"
    assert provenance["manifest_sha256"] == "f4a5175810b23131c5be6c8acb50a4f29461afb97f5196ce0d1d00b0f29cac6e"
    assert set(provenance["files"]) == {path.name for path in FIXTURES.iterdir() if path.name != "provenance.json"}
    for name, row in provenance["files"].items():
        assert hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest() == row["sha256"]
    # Exercise Git's actual Windows checkout filters even on Linux. Frozen
    # members and their provenance must retain their tracked bytes, including
    # JSON inputs that would otherwise acquire CRLF under core.autocrlf=true.
    for path in sorted(FIXTURES.iterdir()):
        relative = path.relative_to(ROOT).as_posix()
        tracked = subprocess.check_output(["git", "cat-file", "blob", "HEAD:" + relative], cwd=ROOT)
        windows = subprocess.check_output(
            ["git", "-c", "core.autocrlf=true", "cat-file", "--filters", "--path=" + relative,
             "HEAD:" + relative], cwd=ROOT)
        assert path.read_bytes() == tracked, relative
        assert windows == tracked, relative
