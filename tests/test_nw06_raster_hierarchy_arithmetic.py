"""Run the emitted RPT7 scalar arithmetic with actual unsigned 32-bit limbs."""

from pathlib import Path
import subprocess
import json

import pytest
from test_nw02_graph_semantics import _find_cxx

import nw06_raster_hierarchy_post as post


@pytest.fixture(scope="module")
def hierarchy_arithmetic(tmp_path_factory):
    cxx = _find_cxx()
    if cxx is None:
        pytest.skip("generated hierarchy arithmetic requires a C++20 compiler")
    folder = tmp_path_factory.mktemp("actual-hierarchy-arithmetic")
    source, binary = folder / "arithmetic.cpp", folder / "arithmetic"
    # This is the emitted product body. Only HLSL's unroll attribute is removed;
    # the host adapter's uint64 values transport limbs and do not implement math.
    actual = post.WIDE_HLSL[:post.WIDE_HLSL.index("struct RptColor")].replace("[unroll]", "")
    floor = next(line for line in post.WIDE_HLSL.splitlines() if line.startswith("int RptFloor("))
    wrong = actual[actual.index("uint RptQ8("):].replace("RptQ8(", "WrongQ8(")
    wrong = wrong.replace("RptSub(RptScale(denominator,candidate),half)", "RptScale(denominator,candidate)")
    assert wrong != actual[actual.index("uint RptQ8("):]
    source.write_text(r'''#include <cstdint>
#include <iostream>
using uint=std::uint32_t;
struct uint2{uint x,y;uint2(uint a,uint b):x(a),y(b){}};
''' + actual + wrong + floor + r'''
static uint2 limbs(std::uint64_t x){return uint2(uint(x),uint(x>>32u));}
static std::uint64_t joined(uint2 x){return (std::uint64_t(x.y)<<32u)|x.x;}
int main(){char mode;while(std::cin>>mode){
 if(mode=='f'){int a,b;if(!(std::cin>>a>>b))return 2;std::cout<<RptFloor(a,b)<<'\n';continue;}
 std::uint64_t a,b;if(!(std::cin>>a>>b))return 2;
 if(mode=='q')std::cout<<RptQ8(limbs(a),limbs(b))<<'\n';
 else if(mode=='w')std::cout<<WrongQ8(limbs(a),limbs(b))<<'\n';
 else if(mode=='m')std::cout<<joined(RptMul(uint(a),uint(b)))<<'\n';
 else if(mode=='s')std::cout<<joined(RptScale(limbs(a),uint(b)))<<'\n';
 else if(mode=='j'){uint m;if(!(std::cin>>m))return 2;std::cout<<joined(RptAdd(RptMul(uint(a),m-uint(b)),RptMul(uint(b),m)))<<'\n';}
 else return 2;
}return 0;}
''', encoding="ascii")
    if Path(cxx).name.lower() in {"cl", "cl.exe", "clang-cl", "clang-cl.exe"}:
        binary = binary.with_suffix(".exe")
        command = [cxx, "/nologo", "/std:c++20", "/EHs-c-", "/GR-", "/D_HAS_EXCEPTIONS=0", "/O1", str(source), f"/Fe:{binary}"]
    else:
        command = [cxx, "-std=c++20", "-O1", "-fno-exceptions", "-fno-rtti", str(source), "-o", str(binary)]
    result = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout+result.stderr
    return binary


def results(binary, mode, rows):
    value = subprocess.run([str(binary)], input="".join(mode+" "+" ".join(map(str, row))+"\n" for row in rows),
                           capture_output=True, text=True, timeout=30)
    assert value.returncode == 0, value.stdout+value.stderr
    parsed = [int(line) for line in value.stdout.splitlines()]
    assert len(parsed) == len(rows)
    return parsed


def test_generated_hierarchy_quantizer_preserves_odd_even_and_maximum_stores(hierarchy_arithmetic):
    denominators = (1, 2, 255, 256, 24300, 255*(1<<34), 255*(1<<24)**2, ((1<<64)-1)//255)
    rows = []
    for denominator in denominators:
        for code in range(1, 256):
            threshold = code*denominator-denominator//2
            rows.extend((threshold+offset, denominator) for offset in (-1, 0, 1))
        rows.extend(((0, denominator), (255*denominator, denominator), ((1<<64)-1, denominator)))
    expected = [min(255, (2*n+d)//(2*d)) for n, d in rows]
    assert results(hierarchy_arithmetic, "q", rows) == expected
    assert results(hierarchy_arithmetic, "w", rows) != expected
    assert results(hierarchy_arithmetic, "q", [(128, 255)]) == [1]


def test_generated_hierarchy_products_smooth_numerator_and_negative_floors(hierarchy_arithmetic):
    numbers = (0, 1, 65535, 65536, 0xfffffffe, 0xffffffff)
    pairs = [(a, b) for a in numbers for b in numbers]
    assert results(hierarchy_arithmetic, "m", pairs) == [a*b for a, b in pairs]
    scaled = [(a, b) for a in (0, 1, (1<<34)*255, 255*(1<<24)**2) for b in (0, 1, 2, 255) if a*b < 1<<64]
    assert results(hierarchy_arithmetic, "s", scaled) == [a*b for a, b in scaled]
    d = 1<<24; maximum = 255*d
    rows = [(a, b, maximum) for a in (0, 1, maximum//2, maximum) for b in (0, 1, maximum//2, maximum)]
    assert results(hierarchy_arithmetic, "j", rows) == [a*(m-b)+b*m for a, b, m in rows]
    assert maximum**2 == 18302910360610406400 < 1<<64
    floors = [(n, 131072) for n in (-1073741824, -131073, -131072, -131071, -1, 0, 1, 131071, 131072, 1140719616)]
    assert results(hierarchy_arithmetic, "f", floors) == [a//b for a, b in floors]
    _check_eighth_recipe(hierarchy_arithmetic)


def _check_eighth_recipe(binary):
    from test_nw06_raster_hierarchy import compiler, hierarchy_document, wire
    from nw20_composition import Clip, Composition
    import nw20_whole_film as whole

    first = hierarchy_document()
    render = first.nodes["render"]
    legacy = json.loads(render.params["rgb_filter"][0])
    pairs = [[-9, -18], [9, -18], [-9, 18], [9, 18]]
    stage = dict(kind="xy_eighth", offsets_q3=pairs, weight_code=67)
    raw = dict(legacy, version=5, seed_subtract_rgb8=[37, 19, 255], passes=legacy["passes"] + [stage])
    recipe = post.read_recipe(raw)
    old = post.read_recipe(legacy)
    assert post.tap(recipe, 0) == post.tap(old, 0)
    adjustment = "\n    sample.lo-=min(sample.lo,uint3(4736u,2432u,32640u));"
    seed = post.seed(recipe)
    assert seed.count(adjustment) == 1 and seed.replace(adjustment, "") == post.seed(old)
    assert seed.index("RptColor sample=") < seed.index(adjustment) < seed.index("RptColorScale(sample,")
    tap = post.tap(recipe, 1)
    for i, (x, y) in enumerate(pairs):
        assert f"s{i}=RptBilinear(SpatialInput,int2(pixel)*131072+int2({x*16384},{y*16384})" in tap
    assert "RptColorAdd(s0,s1),67u" in tap and "RptColorAdd(s2,s3),67u" in tap
    # Code-space subtraction follows bilinear filtering. Alternating 0/80
    # gives 40 before subtraction, not the mean of individually clipped taps.
    samples = [36, 37, 38, 112, 255, 40]
    assert results(binary, "q", [(max(0, v-37)*128*256, 128*255) for v in samples]) == [0, 0, 1, 75, 219, 3]
    scale = 1 << 34
    first_pair, fused = results(binary, "q", [(n*67*scale, 255*scale) for n in (2, 4)])
    assert results(binary, "q", [((first_pair*255+2*67)*scale, 255*scale)]) == [2]
    assert fused == 1
    for bad in (dict(legacy, version=5), dict(legacy, passes=[stage]), dict(raw, version=4),
                dict(raw, seed_subtract_rgb8=[0, True, 2]), dict(raw, seed_subtract_rgb8=[0, 256, 0]),
                dict(raw, passes=[dict(stage, axis="x")]), dict(raw, passes=[dict(stage, weight_code=-1)])):
        with pytest.raises(ValueError):
            post.read_recipe(bad)
    for offsets in (pairs[:3], pairs + pairs, [[0, 1, 2]]*4, [[0, -32769]]*4, [[32768, 0]]*4, [[0.0, 0]]*4):
        with pytest.raises(ValueError):
            post.read_recipe(dict(raw, passes=[dict(stage, offsets_q3=offsets)]))

    # One neutral selection exercises the actual saved graph, shader emission
    # and relocation together, without repeating a bake or compiling a score.
    render.params["rgb_filter"] = [json.dumps(raw)]
    graph = compiler.emit_semantic_graph_text(first)
    clip = Clip("clip", "Neutral", "neutral.nwgraph", 0, 4800, 0, graph, {})
    extent = (1920, 1080)
    film = Composition("neutral", 48000, *extent, (clip,), (), b"", 4800, 4800, None)
    atlas = whole.overlay_atlas(film, extent)
    _, parameters, _, frame, _, generated, _ = whole.lower_program(first, film, atlas, extent)
    shaders = [s.hlsl for s in generated]
    assert seed in shaders and tap in shaders
    table, = [wire.decode(p.value) for p in parameters if p.type == wire.TYPE]
    assert table.header[13:15] == extent
    assert sum(op.opcode == "frame.present" for op in frame) == 1
