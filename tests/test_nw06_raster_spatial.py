"""Raster v3 source and real shader controls for the approved exact domain."""
from pathlib import Path
from types import SimpleNamespace
from fractions import Fraction
import itertools
import json
import subprocess
import sys

import pytest
from test_nw02_graph_semantics import _find_cxx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_raster as raster
import nw06_raster_spatial as spatial
from offline_shader_pack import validate_dxil_container


def recipe():
    return {"version": 1, "pool_extent": [17, 13], "input_gain_code": 256,
            "passes": [{"offsets_q2": [[-10, 0], [-2, 0], [6, 0], [14, 0]], "weight_code": 91},
                       {"offsets_q2": [[-3, 0], [3, 0], [0, -3], [0, 3]], "weight_code": 102}],
            "subtract_rgb8": [11, 23, 37], "output_gain_code": 192}


def test_recipe_preserves_order_and_admits_declared_endpoints():
    raw = recipe()
    raw.update(pool_extent=[1, 8192], input_gain_code=0, output_gain_code=65535,
               subtract_rgb8=[0, 255, 128])
    raw["passes"][0] = {"offsets_q2": [[-32768, 32767]] * 4, "weight_code": 255}
    raw["passes"][1]["weight_code"] = 0
    admitted = spatial.read_recipe(raw)
    assert admitted.pool_extent == (1, 8192)
    assert admitted.input_gain_code == 0 and admitted.output_gain_code == 65535
    assert admitted.subtract_rgb8 == (0, 255, 128)
    assert admitted.passes[0] == spatial.TapPass(((-32768, 32767),) * 4, 255)
    assert admitted.passes[1].weight_code == 0
    raw["passes"][0]["offsets_q2"][0][0] = 0
    assert admitted.passes[0].offsets_q2[0][0] == -32768


@pytest.mark.parametrize("pool", [(4096, 4096), (8192, 2048), (2048, 8192)])
def test_source_pool_preserves_the_existing_maximum_resource_shapes(pool):
    raw = recipe(); raw["pool_extent"] = list(pool)
    assert spatial.read_recipe(raw).pool_extent == pool


@pytest.mark.parametrize("pool", [(8192, 2049), (2049, 8192), (8192, 8192)])
def test_source_pool_rejects_overallocation_before_shader_emission(pool, monkeypatch):
    document = compiler.load_graph(ROOT / "fixtures/nw06/raster-spatial/neutral-filter-a.nwgraph")
    raw = json.loads(document.nodes["render"].params["rgb_filter"][0])
    raw["pool_extent"] = list(pool)
    document.nodes["render"].params["rgb_filter"] = [json.dumps(raw)]
    monkeypatch.setattr(spatial, "seed", lambda *_: pytest.fail("overallocated pool reached shader emission"))
    with pytest.raises(ValueError, match=r"rgb_filter\.pool_extent.*existing resource byte limit"):
        raster.lower_program(document)


@pytest.mark.parametrize("path,value", [
    (("version",), True), (("version",), 2), (("version",), 1.0),
    (("pool_extent",), [0, 1]), (("pool_extent",), [1, 8193]),
    (("pool_extent",), [True, 1]), (("pool_extent",), [1, 2, 3]),
    (("input_gain_code",), -1), (("input_gain_code",), 65536),
    (("output_gain_code",), False), (("output_gain_code",), 0.5),
    (("subtract_rgb8",), [0, 0, 256]), (("subtract_rgb8",), [0, -1, 0]),
    (("passes",), []), (("passes",), {}), (("passes",), [None]),
    (("passes", 0, "weight_code"), 256), (("passes", 0, "weight_code"), True),
    (("passes", 0, "offsets_q2"), [[0, 0]] * 3),
    (("passes", 0, "offsets_q2"), [[0, 0]] * 5),
    (("passes", 0, "offsets_q2", 0), [-32769, 0]),
    (("passes", 0, "offsets_q2", 0), [0, 32768]),
    (("passes", 0, "offsets_q2", 0), [0, 1.0]),
])
def test_recipe_rejects_outside_the_frozen_integer_domain(path, value):
    raw = recipe()
    row = raw
    for key in path[:-1]:
        row = row[key]
    row[path[-1]] = value
    with pytest.raises(ValueError, match="raster rgb_filter"):
        spatial.read_recipe(raw)


@pytest.mark.parametrize("mutation", ["missing", "unknown", "duplicate", "nonfinite", "too-many-passes"])
def test_strict_text_and_record_controls(mutation):
    raw = recipe()
    if mutation == "missing":
        del raw["subtract_rgb8"]
    elif mutation == "unknown":
        raw["history"] = 1
    elif mutation == "too-many-passes":
        raw["passes"] = raw["passes"][:1] * 4097
    text = json.dumps(raw)
    if mutation == "duplicate":
        text = text.replace('"version": 1', '"version": 1, "version": 1')
    elif mutation == "nonfinite":
        text = text.replace('"input_gain_code": 256', '"input_gain_code": NaN')
    with pytest.raises(ValueError, match="raster rgb_filter"):
        spatial.read_recipe(raster.strict_json(text, "rgb_filter"))


@pytest.mark.parametrize("entry", ["RasterSpatialSeedCS", "RasterSpatialTapCS", "RasterOutputCS", "RasterSpatialSeedCS-v2"])
def test_real_spatial_shader_stays_on_common_cs60(tmp_path, entry):
    dxc = compiler.resolve_dxc()
    if dxc is None:
        pytest.skip("real spatial shader compilation requires DXC")
    pre_add = entry.endswith("-v2")
    entry = entry.removesuffix("-v2")
    raw = dict(recipe(), version=2, input_add_rgb8=[128, 17, 61], input_gain_code=127) if pre_add else recipe()
    scene = SimpleNamespace(rgb_filter=spatial.read_recipe(raw, version=2 if pre_add else 1), width=64, height=48,
                            viewport=(8, 0, 48, 48), layers=(), duration=48000)
    source = spatial.seed(scene) if entry == "RasterSpatialSeedCS" else (
        spatial.tap(scene, 1) if entry == "RasterSpatialTapCS" else spatial.output(scene))
    hlsl, dxil = tmp_path / "spatial.hlsl", tmp_path / "spatial.dxil"
    hlsl.write_text(source)
    result = subprocess.run([str(dxc), "-T", "cs_6_0", "-E", entry, "-HV", "2021", "-O2",
                             "-Qstrip_reflect", "-Qstrip_debug", "-Fo", str(dxil), str(hlsl)],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    checked = validate_dxil_container(dxil.read_bytes(), allow_test_container=False,
                                      reject_debug_reflection=True)
    assert checked["shader_model"] == "cs_6_0" and checked["feature_flags"] == 0


@pytest.fixture(scope="module")
def native_spatial_arithmetic(tmp_path_factory):
    """Execute the actual generated scalar functions with unsigned C++32 limbs.

    Only HLSL's unroll attribute is removed. uint64 is used by this host adapter
    solely to transport the two limbs; it is absent from the product shader.
    """
    cxx = _find_cxx()
    if cxx is None:
        pytest.skip("generated spatial arithmetic requires a C++20 compiler")
    folder = tmp_path_factory.mktemp("actual-spatial-arithmetic")
    source, binary = folder / "arithmetic.cpp", folder / "arithmetic"
    actual = spatial.WIDE_HLSL.replace("[unroll]", "")
    wrong = actual[actual.index("uint SpatialQ8("):].replace("SpatialQ8(", "WrongQ8(")
    assert wrong.count("2u*mid-1u") == 1
    wrong = wrong.replace("2u*mid-1u", "2u*mid")
    source.write_text(r'''#include <cstdint>
#include <iostream>
using uint = std::uint32_t;
struct uint2 { uint x,y; uint2(uint a,uint b):x(a),y(b){} };
''' + actual + spatial.PRE_ADD_HLSL + wrong + r'''
static uint2 limbs(std::uint64_t value) {
    return uint2(static_cast<uint>(value),static_cast<uint>(value>>32u));
}
int main() {
    char mode; std::uint64_t a,b;
    while(std::cin>>mode>>a>>b) {
        if(mode=='q')std::cout<<SpatialQ8(limbs(a),limbs(b))<<'\n';
        else if(mode=='w')std::cout<<WrongQ8(limbs(a),limbs(b))<<'\n';
        else if(mode=='a'||mode=='u') {
            uint addition,gain; if(!(std::cin>>addition>>gain))return 2;
            const auto code=mode=='a'?SpatialPreAdd(limbs(a),static_cast<uint>(b),addition):
                SpatialAdd(limbs(a),SpatialMul32x16(static_cast<uint>(b),addition));
            std::cout<<SpatialQ8(SpatialMulWide16(code,gain),SpatialMul32x16(static_cast<uint>(b),255u))<<'\n';
        } else if(mode=='m') {
            const auto result=SpatialMulWide16(limbs(a),static_cast<uint>(b));
            std::cout<<((std::uint64_t(result.y)<<32u)|result.x)<<'\n';
        } else return 2;
    }
    return 0;
}
''', encoding="ascii")
    if Path(cxx).name.lower() in {"cl", "cl.exe", "clang-cl", "clang-cl.exe"}:
        binary = binary.with_suffix(".exe")
        command = [cxx, "/nologo", "/std:c++20", "/EHs-c-", "/GR-", "/D_HAS_EXCEPTIONS=0",
                   "/O1", str(source), f"/Fe:{binary}"]
    else:
        command = [cxx, "-std=c++20", "-O1", "-fno-exceptions", "-fno-rtti",
                   str(source), "-o", str(binary)]
    result = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    return binary


def arithmetic_results(binary, mode, pairs):
    result = subprocess.run([str(binary)], input="".join(f"{mode} {a} {b}\n" for a, b in pairs),
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    values = [int(value) for value in result.stdout.splitlines()]
    assert len(values) == len(pairs)
    return values


def test_generated_uint32_functions_match_exact_quantization_boundaries(native_spatial_arithmetic):
    denominators = (1, 2, 4, 255, 4080, 4*17*13*255, 4*8192*8192, 4*8192*8192*255)
    pairs = []
    for denominator in denominators:
        for code in range(1, 256):
            boundary = (2*code-1)*denominator//2
            pairs.extend((max(0, boundary+offset), denominator) for offset in (-1, 0, 1))
        pairs.extend((numerator, denominator) for numerator in (0, 255*denominator, 65535*denominator))
    expected = [min(255, (2*n+d)//(2*d)) for n, d in pairs]
    assert arithmetic_results(native_spatial_arithmetic, "q", pairs) == expected
    # The same independent transition controls reject truncation instead of
    # half-up. A passing constant-output or unexercised host probe cannot pass.
    assert arithmetic_results(native_spatial_arithmetic, "w", pairs) != expected


def test_generated_uint32_multiply_preserves_split_carries(native_spatial_arithmetic):
    pairs = [(value, factor) for value in (0, 1, 65535, 65536, 0x7fffffff,
              0xffffffff, 0x100000000, 68451041280) for factor in (0, 1, 255, 509, 65535)]
    assert arithmetic_results(native_spatial_arithmetic, "m", pairs) == [a*b for a, b in pairs]


def test_generated_pre_add_clamps_before_gain_over_the_finite_domain(native_spatial_arithmetic):
    vectors = [(code, 1, addition, gain) for code, addition, gain in
               itertools.product(range(256), range(256), (127, 256))]
    for denominator, addition, gain in itertools.product(
            (1, 4, 16, 44, 4*8192*8192, 4*4096*4096, (1 << 28)-4),
            (0, 1, 11, 127, 254, 255), (0, 1, 127, 128, 254, 255, 256, 472, 65535)):
        vectors.extend((value, denominator, addition, gain) for value in sorted({
            0, 1, denominator//2, denominator, 127*denominator+denominator//2,
            254*denominator, 255*denominator-1, 255*denominator}))
    expected = []
    for numerator, denominator, addition, gain in vectors:
        value = min(Fraction(numerator, denominator)+addition, 255)*Fraction(gain, 255)
        expected.append(min(255, (2*value.numerator+value.denominator)//(2*value.denominator)))
    result = subprocess.run([str(native_spatial_arithmetic)],
                            input="".join(f"a {n} {d} {a} {g}\n" for n, d, a, g in vectors),
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert list(map(int, result.stdout.splitlines())) == expected
    # This executes the same generated multiply/quantizer with pre-clamp
    # deliberately omitted. Gain below unity exposes that wrong ordering.
    controls = [(255*4, 4, 255, 127), (200*44, 44, 128, 127)]
    result = subprocess.run([str(native_spatial_arithmetic)],
                            input="".join(f"{mode} {n} {d} {a} {g}\n" for mode in ("a", "u") for n, d, a, g in controls),
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    values = list(map(int, result.stdout.splitlines()))
    assert values[:2] == [127, 127] and all(a != b for a, b in zip(values[:2], values[2:], strict=True))
