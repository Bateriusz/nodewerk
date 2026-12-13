"""Independent arithmetic and rejection checks for grouped raster values."""

from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nw06_raster_affine as affine
import nw06_raster_noise as noise
import nw06_retained_mesh as retained_mesh


CUTS = ((0, 349083, 174542, 0x080000, 0x180000), (349083, 366810, 1858595, 0x553000, 0x560000),
        (366810, 379082, 1907685, 0x577000, 0x580000))


def transform():
    fields = ("local_begin", "local_end", "master_begin", "cut_begin_q16", "cut_end_q16")
    return {"version": 3, "clock": {"numerator": 147, "denominator": 160, "samples_per_beat": 20045},
            "windows": [dict(zip(fields, row, strict=True)) for row in CUTS],
            "stages": [{"scale": [1, .75, .5], "rotation_turns": [0, 0, 0],
                        "translation": [0, 22925 / 65536, 0],
                        "tracks": [{"channel": "transform.position", "start_q16": [-11008, 14080, 0],
                                    "end_q16": [5632, -18432, 0]},
                                   {"channel": "transform.rotation", "start_q16": [0, -3328, 0],
                                    "end_q16": [256, 5120, 0]}]}]}


def gradient():
    return {"version": 2, "width": 256, "height": 256,
            "base": {"type": "gradient_noise2d", "algorithm": "genthree_cubic_v1", "frequency": 2,
                     "octaves": 3, "fadeoff": .5, "seed": 0, "low_rgba8": [0, 0, 0, 255],
                     "high_rgba8": [244, 216, 179, 255]},
            "layers": [{"type": "glow_rect", "center": [-2, -2], "radius": [0, 0], "half_size": [0, 0],
                        "rgba8": [0, 0, 0, 0], "alpha": 0, "power": 0}]}


def test_affine_reconstructs_fractional_occurrences_and_resets_after_last_cut():
    source = transform()
    model = affine.read(source, 379082, "transform")
    for first, last, anchor, lo, hi in CUTS:
        for tick in (first, (first + last) // 2, last - 1):
            master = tick - first + anchor
            beat = ((master * 147 // 160) * 65536) // 20045
            expected_phase = int(Fraction((beat - lo) * 65536, hi - lo))
            assert model.phase(tick) == expected_phase
            row, = model.evaluate(tick)
            translation = source["stages"][0]["translation"]
            for i, (start, end) in enumerate(zip((-11008, 14080, 0), (5632, -18432, 0), strict=True)):
                expected = round(Fraction(start * 65536 + (end - start) * expected_phase, 65536))
                assert row["translation"][i] == translation[i] + expected / 65536
    assert model.phase(379082) is None
    assert model.evaluate(379082)[0]["translation"] == (0, 22925 / 65536, 0)
    assert tuple(affine.interpolate(a, b, 32768) for a, b in ((-2, -1), (-1, 0), (0, 1), (1, 2))) == (-2, 0, 0, 2)


@pytest.mark.parametrize("mutation,why", [
    (lambda raw: raw["windows"][1].__setitem__("master_begin", 1858596), "half-open"),
    (lambda raw: raw["windows"][1].__setitem__("local_begin", 349082), "disjoint"),
    (lambda raw: raw["stages"][0]["tracks"][1].__setitem__("channel", "transform.position"), "repeated"),
    (lambda raw: raw["stages"][0].__setitem__("translation", [64, 0, 0]), "tracked translation"),
], ids=["wrong-origin", "overlap", "duplicate-track", "outside-bound"])
def test_affine_rejects_unrepresentable_source(mutation, why):
    raw = transform()
    mutation(raw)
    with pytest.raises(ValueError, match=why):
        affine.read(raw, 379082, "transform")


def test_gradient_tables_and_truncation_discriminator():
    permutation, gradients = noise.tables()
    assert permutation == retained_mesh.permutation()
    assert sha256(bytes(permutation)).hexdigest() == \
        "c0fa33f2b4322516bd925f679358ac691b2bf9e8eb3abca911928502a9fd46e7"
    assert sha256(b"".join(struct.pack("<2f", *row) for row in gradients)).hexdigest() == \
        "a075f2c3a2c428bc4ba51c2165d616c59bae2eede13e8180834b80693171e0c5"
    expected_factor = 13966.9384765625
    valid, alternate = int(expected_factor), round(expected_factor)
    def channels(factor):
        return tuple((((code << 7) * factor) >> 16) >> 6 for code in (244, 216, 179))
    assert (valid, channels(valid), channels(alternate)) == (13966, (103, 92, 76), (104, 92, 76))
    assert noise.texture_recipe(gradient(), "image")["gradient_noise2d"]["high_rgba8"] == (244, 216, 179, 255)


def test_gradient_source_has_finite_square_period_and_flat_keeps_rectangular_axes():
    raw = gradient()
    raw["width"] = 128
    with pytest.raises(ValueError, match="equal power-of-two"):
        noise.texture_recipe(raw, "image")
    rectangular = deepcopy(raw)
    rectangular["base"] = {"type": "flat", "rgba8": [0, 0, 0, 255]}
    image = noise.texture_recipe(rectangular, "image")
    assert (image["width"], image["height"]) == (128, 256)
    raw = gradient()
    raw["base"]["frequency"] = 7
    with pytest.raises(ValueError, match="octaves"):
        noise.texture_recipe(raw, "image")
