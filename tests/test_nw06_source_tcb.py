"""Neutral source TCB/absolute-noise boundaries; no demo input or native setup."""

from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nw06_exact_float as exact
import nw06_source_tcb as tcb
import nw06_raster_motion as motion
import nw06_raster_noise as noise


def curve_recipe():
    return {"version": 1, "tension_q16": -32768, "continuity_q16": 16384,
            "base_q16": [16384, 0, 0],
            "keys": [[0, [0, 0, 0]], [16384, [65536, 0, 0]], [65536, [0, 0, 0]]]}


def test_source_binary32_rounding_is_exact_and_signed():
    assert exact.normal_word(0, 1) == 0
    assert exact.normal_word(16777217, 16777216) == 0x3f800000
    assert exact.normal_word(16777219, 16777216) == 0x3f800002
    assert exact.normal_word(-16777219, 16777216) == 0xbf800002
    assert exact.normal_word(1, 255) == 0x3b808081
    for denominator in (3, 7, 127, 32767, 65535, 65536):
        for numerator in {1, denominator // 2, denominator - 1}:
            # At these <=16-bit ratios the exact rational cannot be close
            # enough to a binary32 midpoint for binary64 to double-round.
            reference = struct.unpack("<I", struct.pack("<f", numerator / denominator))[0]
            assert exact.normal_word(numerator, denominator) == reference
    for operands in ((1, 0), (1, 2**149), (2**128, 1), (2**384, 1), (True, 1)):
        with pytest.raises(ValueError):
            exact.normal_word(*operands)


def test_source_tcb_nonuniform_reflection_and_exact_knots():
    curve = tcb.read_curve(curve_recipe(), "neutral")
    first, last = curve.segments
    assert tuple(row[0] for row in first.coefficients) == (0., 1.5, -.1875, -.3125)
    assert tuple(row[0] for row in last.coefficients) == (1., -.5625, -.375, -.0625)
    assert [tcb.evaluate_q16(curve, phase)[0] for phase in (0, 8192, 16384, 65536)] == [16384, 59904, 81920, 16384]
    # Three-component base addition is outside offset quantization.
    raw = curve_recipe()
    raw["base_q16"] = [1, -2, 3]
    shifted = tcb.read_curve(raw, "shifted")
    assert tcb.evaluate_q16(shifted, 8192) == (43521, -2, 3)
    assert list(curve.subsegment_bounds())
    for phase in (1, 8191, 8192, 16383, 16385, 32767, 49152, 65535):
        point = tcb.evaluate_q16(curve, phase)
        assert all(lo <= value / 65536 <= hi for value, (lo, hi) in zip(point, curve.bounds, strict=True))


def test_source_tcb_zero_case_preserves_the_existing_specialization():
    raw = curve_recipe()
    raw.update(tension_q16=0, continuity_q16=0)
    selected = tcb.read_curve(raw, "zero")
    legacy = motion.read_source_curve(
        [[phase, [value / 65536 for value in point]] for phase, point in raw["keys"]],
        [value / 65536 for value in raw["base_q16"]], "legacy")
    assert selected.keys == legacy.keys and selected.segments == legacy.segments
    assert selected.base == legacy.base and selected.bounds == legacy.bounds
    assert tcb.curve_hlsl(selected, "Neutral") == motion.curve_hlsl(legacy, "Neutral")
    nonzero = tcb.curve_hlsl(tcb.read_curve(curve_recipe(), "tcb"), "Neutral")
    assert "float NeutralPhaseRatio(uint n,uint d)" in nonzero
    assert "if(phase==16384u)" in nonzero
    assert "precise float3 h0=" in nonzero and "precise float3 h5=h4+" in nonzero
    assert "float3(offset+int3(16384,0,0))" in nonzero
    assert "while(n<d)" in nonzero and "(twice==d&&(mantissa&1u)!=0u)" in nonzero


def test_source_tcb_closed_input_and_result_domains():
    mutations = [
        lambda raw: raw.__setitem__("version", True),
        lambda raw: raw.__setitem__("bias_q16", 0),
        lambda raw: raw.__setitem__("tension_q16", -4 * 65536 - 1),
        lambda raw: raw.__setitem__("continuity_q16", 65537),
        lambda raw: raw.__setitem__("base_q16", [0, 0]),
        lambda raw: raw.__setitem__("base_q16", [0, False, 0]),
        lambda raw: raw.__setitem__("keys", []),
        lambda raw: raw.__setitem__("keys", [[i, [0, 0, 0]] for i in range(9)]),
        lambda raw: raw["keys"][1].__setitem__(0, 0),
        lambda raw: raw["keys"][1].__setitem__(1, [64 * 65536 + 1, 0, 0]),
        lambda raw: raw.pop("base_q16"),
    ]
    for mutate in mutations:
        raw = curve_recipe()
        mutate(raw)
        with pytest.raises(ValueError):
            tcb.read_curve(raw, "bad")
    with pytest.raises(ValueError, match="finite result domain"):
        tcb.read_curve(curve_recipe(), "small-domain", result_bound=1)
    with pytest.raises(ValueError, match="identifier"):
        tcb.curve_hlsl(tcb.read_curve(curve_recipe(), "ok"), "bad;identifier")


def absolute_recipe():
    return {"version": 4, "width": 8, "height": 8,
            "base": {"type": "gradient_noise2d", "algorithm": "genthree_absolute_gamma1_v1",
                     "frequency": 0, "octaves": 2, "fadeoff_q16": 65536, "seed": 2,
                     "amplitude_q16": 464896, "low_rgba8": [0, 0, 0, 255],
                     "high_rgba8": [255, 96, 32, 255]},
            "layers": [{"type": "glow_rect", "center": [0, 0], "radius": [0, 0],
                        "half_size": [0, 0], "rgba8": [0, 0, 0, 0], "alpha": 0, "power": 0}]}


def test_absolute_noise_has_per_octave_gamma_one_signed_transfer():
    texture = noise.absolute_texture_recipe(absolute_recipe(), "neutral")
    base = texture["gradient_noise2d"]
    assert texture["signed_lanes"] and base["absolute_per_octave"]
    assert base["amplitude"] == 7.09375 and base["fadeoff"] == 1
    source = noise.hlsl(texture)
    assert "sum+=abs(Noise2D(" in source
    assert "abs(sum" not in source and "pow(" not in source and "sin(" not in source
    assert "uint fade=uint(clamp(int(factor),0,32767))*2u;" in source
    assert "return Fade64(" in source
    # The neutral two-octave sequence separates the two algorithms; the
    # one-octave production operand could not provide this reusable control.
    values = (Fraction(1, 2), Fraction(-1, 2))
    before_sum = min(32767, int(sum(map(abs, values)) * 32768)) * 2
    after_sum = min(32767, int(abs(sum(values)) * 32768)) * 2
    assert (before_sum, after_sum) == (65534, 0)
    assert (2 + 2**-12) * 8 * 64 * 32768 < 2**26


def test_absolute_noise_rejects_mixed_versions_and_out_of_bound_operands():
    for field, value in (("gamma", 1), ("fadeoff_q16", 65537), ("amplitude_q16", 64 * 65536 + 1),
                         ("amplitude_q16", False), ("octaves", 9), ("seed", 256),
                         ("algorithm", "genthree_sine_v1"), ("type", "flat")):
        raw = absolute_recipe()
        raw["base"][field] = value
        with pytest.raises(ValueError):
            noise.absolute_texture_recipe(raw, "bad")
    raw = absolute_recipe()
    raw["base"].update(frequency=7, octaves=2)
    with pytest.raises(ValueError, match="octaves"):
        noise.absolute_texture_recipe(raw, "bad")
    raw = absolute_recipe()
    raw["height"] = 4
    with pytest.raises(ValueError, match="equal power-of-two"):
        noise.absolute_texture_recipe(raw, "bad")
    legacy_base = {key: value for key, value in absolute_recipe()["base"].items()
                   if key not in ("amplitude_q16", "fadeoff_q16")}
    legacy_base.update(algorithm="genthree_cubic_v1", fadeoff=.5)
    legacy = noise.texture_recipe({**absolute_recipe(), "version": 2, "base": legacy_base}, "legacy")
    legacy_source = noise.hlsl(legacy)
    assert "(sum*0.5+0.5)*32768.0" in legacy_source
    assert "sum+=abs(" not in legacy_source
