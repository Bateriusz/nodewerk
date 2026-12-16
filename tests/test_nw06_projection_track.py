"""Independent arithmetic and source-admission controls for reusable UV tracks."""

from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import nw03_compiler as compiler
import nw06_raster_projection as projection


def descriptor():
    return {
        "version": 2, "pass": 1, "stage": 0,
        "clock": {"numerator": 3, "denominator": 2, "samples_per_beat": 30000},
        "start_q16": -8192, "end_q16": 24576,
        "windows": [{"local_begin": 0, "local_end": 40000, "master_begin": 0,
                     "cut_begin_q16": 0, "cut_end_q16": 131072}],
    }


@pytest.mark.parametrize("field,value", [
    ("version", 1), ("version", True), ("start_q16", True), ("end_q16", 0.0),
    ("start_q16", -262145), ("end_q16", 262145), ("clock", None),
    ("windows", []), ("windows", None),
])
def test_invalid_authored_values_are_rejected(field, value):
    raw = descriptor()
    raw[field] = value
    with pytest.raises(ValueError):
        projection.read_track(raw, 40000, "test")


@pytest.mark.parametrize("field,value", [
    ("numerator", True), ("numerator", 0), ("denominator", -1),
    ("denominator", 65536), ("samples_per_beat", 0), ("samples_per_beat", 1.5),
])
def test_clock_requires_exact_bounded_integer_components(field, value):
    raw = descriptor()
    raw["clock"][field] = value
    with pytest.raises(ValueError, match="clock integers"):
        projection.read_track(raw, 40000, "test")


def test_clock_ratio_and_exact_shape_are_authoritative():
    for edit in (lambda r: r["clock"].update(numerator=6, denominator=4),
                 lambda r: r["clock"].update(event_beats=2),
                 lambda r: r.update(slope=32768)):
        raw = descriptor()
        edit(raw)
        with pytest.raises(ValueError):
            projection.read_track(raw, 40000, "test")


def test_more_than_three_disjoint_windows_and_independent_fallback():
    raw = descriptor()
    raw["windows"] = [dict(local_begin=i * 50000, local_end=i * 50000 + 40000,
                           master_begin=0, cut_begin_q16=0, cut_end_q16=131072)
                      for i in range(5)]
    track = projection.read_track(raw, 240000, "test")
    assert len(track.windows) == 5
    shader = projection.hlsl(track, "0.375")
    assert "return 0.375;" in shader
    assert "effectiveTick>=200000u&&effectiveTick<240000u" in shader


def test_source_representability_rejects_phase_product_and_master_addition_overflow():
    raw = descriptor()
    raw["clock"] = {"numerator": 1, "denominator": 1, "samples_per_beat": 1}
    raw["windows"] = [dict(local_begin=0, local_end=2, master_begin=0,
                           cut_begin_q16=0, cut_end_q16=65537)]
    # This otherwise valid two-tick source cut would multiply 65536*65536
    # before division. A zero-wrapped numerator must not enter the shader.
    with pytest.raises(ValueError, match="phase numerator"):
        projection.read_track(raw, 2, "test")
    raw["windows"][0].update(master_begin=4294967295)
    with pytest.raises(ValueError, match="master clock"):
        projection.read_track(raw, 2, "test")


def test_large_master_uses_quotient_remainder_instead_of_product_clock():
    raw = descriptor()
    raw["clock"] = {"numerator": 1, "denominator": 65535, "samples_per_beat": 65535}
    right = 65535 * 65535
    raw["windows"] = [dict(local_begin=0, local_end=right, master_begin=0,
                           cut_begin_q16=0, cut_end_q16=65536)]
    track = projection.read_track(raw, right, "test")
    shader = projection.hlsl(track, "0.0")
    assert "(master/65535u)*1u+((master%65535u)*1u)/65535u" in shader
    assert track.windows[0].local_end == 4294836225


def test_generated_scalar_is_exact_for_authored_clocks_signed_ties_and_endpoint_extrema(tmp_path):
    cxx = compiler._nw02_digest_compiler()
    if not cxx:
        pytest.skip("the scalar helper test requires a C++20 compiler")
    cases = []
    raw = descriptor()
    cases.append((deepcopy(raw), 40000, tuple(range(40000)), lambda t: (t * 3 // 2 * 65536 // 30000) // 2))
    # A one-beat clock with one phase per tick isolates the complete signed
    # affine result, including odd-start half ties and both extreme slopes.
    for a, b in ((-262144, 262144), (262144, -262144), (1, 2), (-1, -2),
                 (1, 0), (-1, 0), (-8192, 24576), (13, 13)):
        item = descriptor()
        item.update(start_q16=a, end_q16=b)
        item["clock"] = {"numerator": 1, "denominator": 1, "samples_per_beat": 65535}
        item["windows"] = [dict(local_begin=0, local_end=65535, master_begin=0,
                                cut_begin_q16=0, cut_end_q16=65536)]
        cases.append((item, 65535, tuple(range(65535)), lambda t: t * 65536 // 65535))
    pieces = ["#include <bit>\n#include <cstdint>\n#include <cstdio>\nusing uint=std::uint32_t;\n"]
    expected, calls = [], []
    for i, (item, duration, ticks, phase) in enumerate(cases):
        admitted = projection.read_track(item, duration, "test")
        pieces.append(f"namespace case{i} {{\n" + projection.hlsl(admitted, "0.375") + "}\n")
        calls.append(f"for(uint t=0;t<{len(ticks)}u;++t)std::printf(\"%d\\n\",int(case{i}::ProjectionTranslationX(t)*65536.f));")
        a, b = item["start_q16"], item["end_q16"]
        expected.extend(round(Fraction(a * 65536 + (b - a) * phase(t), 65536)) for t in ticks)
    path = tmp_path / "authored-projection.cpp"
    path.write_text("".join(pieces) + "int main(){" + "".join(calls) + "return 0;}\n", encoding="utf-8")
    exe = tmp_path / "authored-projection.exe"
    assert compiler._compile_nw02_digest_binary(cxx, [path], exe, cwd=tmp_path)
    observed = tuple(map(int, subprocess.check_output([exe], timeout=15).splitlines()))
    assert observed == tuple(expected)
