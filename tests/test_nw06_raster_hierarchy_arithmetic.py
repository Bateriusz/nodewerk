"""Run the emitted RPT7 scalar arithmetic with actual unsigned 32-bit limbs."""

from pathlib import Path
import subprocess
import json

import pytest
from test_nw02_graph_semantics import _find_cxx

import nw06_raster_direct_seed as direct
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
    source.write_text(r'''#include <algorithm>
#include <cstdint>
#include <iostream>
using uint=std::uint32_t;
using std::min;
struct uint2{uint x,y;uint2(uint a,uint b):x(a),y(b){}};
''' + actual + post.BLEND_SEED_HLSL + direct.ARITHMETIC_HLSL + wrong + floor + r'''
static uint2 limbs(std::uint64_t x){return uint2(uint(x),uint(x>>32u));}
static std::uint64_t joined(uint2 x){return (std::uint64_t(x.y)<<32u)|x.x;}
int main(){char mode;while(std::cin>>mode){
 if(mode=='x'){int p,stride;if(!(std::cin>>p>>stride))return 2;std::cout<<RptSeedAxisQ4(p,stride)<<'\n';continue;}
 if(mode=='d'){uint a,b,c,d,w;if(!(std::cin>>a>>b>>c>>d>>w))return 2;std::cout<<RptSeedChannel(a,b,c,d,w)<<'\n';continue;}
 if(mode=='f'){int a,b;if(!(std::cin>>a>>b))return 2;std::cout<<RptFloor(a,b)<<'\n';continue;}
 std::uint64_t a,b;if(!(std::cin>>a>>b))return 2;
 if(mode=='q')std::cout<<RptQ8(limbs(a),limbs(b))<<'\n';
 else if(mode=='w')std::cout<<WrongQ8(limbs(a),limbs(b))<<'\n';
 else if(mode=='m')std::cout<<joined(RptMul(uint(a),uint(b)))<<'\n';
 else if(mode=='s')std::cout<<joined(RptScale(limbs(a),uint(b)))<<'\n';
 else if(mode=='j'){uint m;if(!(std::cin>>m))return 2;std::cout<<joined(RptAdd(RptMul(uint(a),m-uint(b)),RptMul(uint(b),m)))<<'\n';}
 else if(mode=='b'||mode=='n'){
  uint color,alpha;
  if(!(std::cin>>color>>alpha))return 2;
  const uint2 num=RptBlendSeedNumerator(limbs(a),uint(b),color,alpha);
  if(mode=='b')std::cout<<RptQ8(num,RptMul(uint(b),65025u))<<'\n';
  else std::cout<<joined(num)<<'\n';
 }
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
    _check_blend_seed(hierarchy_arithmetic)
    _check_direct_seed(hierarchy_arithmetic)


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


def _check_blend_seed(binary):
    from dataclasses import replace
    from hashlib import sha256
    from test_nw06_raster_hierarchy import compiler, hierarchy_document, wire
    from nw20_composition import Clip, Composition
    import nw20_whole_film as whole

    def numerator(sample, divisor, color, alpha):
        return ((255 - alpha) * sample + alpha * color * divisor) * 4 * alpha

    rows = []
    for d in (16, 128, 32768, 262144, 1048576):
        for n in (0, 1, d // 4, 13*d // 4, 128*d, 250*d, 255*d - 1, 255*d):
            rows.extend((n, d, c, a) for c in (0, 44, 145, 255) for a in (0, 1, 64, 127, 128, 254, 255))
    products = [numerator(*row) for row in rows]
    assert max(products) == 69547327488000 and max(products) >> 32 == 16192
    assert results(binary, "n", rows) == products
    expected = [min(255, (n + 65025*d // 2) // (65025*d)) for n, (_, d, _, _) in zip(products, rows, strict=True)]
    assert results(binary, "b", rows) == expected

    # Genuine blue constants from Clip18 / real_end, plus the 13/4 texel sample.
    # Rounding the sample first or storing the blend before MODULATE4X both
    # produce 13 there; the source order requires a single store yielding 14.
    witnesses = [(0, 4, 44, 64), (0, 4, 145, 64), (13, 4, 44, 64), (12, 4, 44, 64),
                 (256, 4, 0, 64), (512, 4, 0, 64), (768, 4, 44, 64),
                 (1000, 4, 44, 64), (1020, 4, 44, 64)]
    assert results(binary, "b", witnesses) == [11, 37, 14, 13, 48, 96, 155, 199, 203]
    assert min(255, (13*256 + 127) // 255) == 13  # early stage-0 store at the same sample

    document = hierarchy_document()
    render = document.nodes["render"]
    v4 = json.loads(render.params["rgb_filter"][0])
    v5 = dict(v4, version=5, seed_subtract_rgb8=[37, 19, 255])
    for raw, digest in (
        (v4, "98036236b4666cbcb009454aac7634890b21f11f43bdd8b5de29ce16ce222f8e"),
        (v5, "9bbb7653c77677ad46b6efa3ad2e7cbeb581cf1d4948bd438b7befab3f8ee34f"),
    ):
        assert sha256(post.seed(post.read_recipe(raw)).encode()).hexdigest() == digest
    blend = dict(rgb8=[0, 0, 44], alpha8=64)
    v6 = dict(v4, version=6, seed_blend=blend)
    del v6["seed_gain_code"]
    for raw in (dict(v4, version=6), dict(v6, version=5), dict(v6, version=6.0),
                dict(v6, seed_gain_code=256), dict(v6, seed_subtract_rgb8=[0, 0, 0]),
                dict(v6, seed_blend=dict(blend, gain_code=256)),
                dict(v6, seed_blend=dict(blend, rgb8=[0, 0, 256])),
                dict(v6, seed_blend=dict(blend, rgb8=[0, 0])),
                dict(v6, seed_blend=dict(blend, rgb8=[0, False, 44])),
                dict(v6, seed_blend=dict(blend, alpha8=64.0)),
                dict(v6, seed_blend=dict(blend, alpha8=True)),
                dict(v6, seed_blend=dict(blend, alpha8=-1)),
                dict(v6, seed_blend=dict(blend, alpha8=256)),
                dict(v6, passes=[dict(kind="xy_eighth", offsets_q3=[[0, 0]]*4, weight_code=64)])):
        with pytest.raises(ValueError):
            post.read_recipe(raw)
    recipe = post.read_recipe(v6)
    assert recipe.seed_blend == post.SeedBlend((0, 0, 44), 64) and recipe.seed_gain_code is None
    hlsl = post.seed(recipe)
    assert hlsl.count(post.BLEND_SEED_HLSL) == 1
    body = hlsl[hlsl.index("void RasterSpatialSeedCS("):]
    assert body.index("RptColor sample=RptBilinear") < body.index("uint2 value=RptBlendSeedNumerator")
    assert body.index("uint2 value=RptBlendSeedNumerator") < body.index("code[c]=RptQ8(value,denominator);")
    assert body.index("code[c]=RptQ8(value,denominator);") < body.index("SpatialOutput[pixel]")
    assert body.count("SpatialOutput[pixel]") == 1

    # Compare one real selected neutral graph on the portable composition path
    # at FHD. The full before/after comparison needs both independent plans.
    extent = (1920, 1080)

    def linked(raw):
        render.params["rgb_filter"] = [json.dumps(raw)]
        graph = compiler.emit_semantic_graph_text(document)
        child, issues = compiler.parse_graph_text(graph)
        assert child is not None and not issues
        clip = Clip("clip", "Neutral", "neutral.nwgraph", 0, 4800, 0, graph, {})
        film = Composition("neutral", 48000, *extent, (clip,), (), b"", 4800, 4800, None)
        return whole.lower_program(document, film, whole.overlay_atlas(film, extent), extent)

    stock = linked(v4)
    changed = linked(v6)
    assert stock[:5] == changed[:5] and stock[6] == changed[6]
    assert len(stock[5]) == len(changed[5])
    (before, after), = ((a, b) for a, b in zip(stock[5], changed[5], strict=True) if a != b)
    assert before.entry_point == after.entry_point == "RasterSpatialSeedCS"
    assert after.target == "cs_6_0" and after.thread_group == (8, 8, 1)
    assert before.hlsl == post.seed(post.read_recipe(v4)) and after.hlsl == hlsl
    assert replace(after, hlsl=before.hlsl) == before
    table, = [wire.decode(p.value) for p in changed[1] if p.type == wire.TYPE]
    assert table.header[13:15] == extent
    assert sum(op.opcode == "frame.present" for op in changed[3]) == 1


def _check_direct_seed(binary):
    from dataclasses import replace
    from fractions import Fraction
    from test_nw06_raster_hierarchy import compiler, hierarchy_document
    from nw20_composition import Clip, Composition
    import nw20_whole_film as whole

    def stored(x):
        return min(255, int(x + Fraction(1, 2)))

    def measure(pixel, pool, offsets, pattern, weight=64):
        # Independent texel-center equation and clamped bilinear rational oracle.
        base = [Fraction((2*i+1)*1024, 2*p)-Fraction(1, 2) for i, p in zip(pixel, pool)]
        emitted = results(binary, "x", [(i, 1024//p) for i, p in zip(pixel, pool)])
        assert list(map(int, (a*16 for a in base))) == emitted
        values = []
        for off in offsets:
            u, v = (n+Fraction(q, 16) for n, q in zip(base, off))
            x, y = u//1, v//1
            def color(i, j):
                return pattern(min(1023, max(0, i)), min(1023, max(0, j)))
            values.append(sum(color(x+dx, y+dy)*wx*wy for dx, wx in enumerate((1-u+x, u-x))
                              for dy, wy in enumerate((1-v+y, v-y))))
        first = stored((values[0]+values[1])*weight/255)
        expected = stored(first + (values[2]+values[3])*weight/255)
        numerators = [v*256 for v in values]
        assert all(v.denominator == 1 for v in numerators)
        assert results(binary, "d", [[*map(int, numerators), weight]]) == [expected]
        return expected

    def diamond(r):
        return [[-r, 0], [r, 0], [0, -r], [0, r]]
    impulse = lambda x, y: 255 if (x, y) == (50, 71) else 0
    assert [measure((6, 4), (128, 64), diamond(r), impulse) for r in (8, 9, 10)] == [0, 2, 4]
    # The stock 128x64 seed reads integer-X pairs 8*i+3,8*i+4, never x=50.
    assert 50 % 8 not in (3, 4)
    for value, expected in ((1, 2), (63, 64), (255, 255)):
        assert measure((6, 4), (128, 64), diamond(9), lambda x,y: value) == expected
    assert measure((0, 0), (128, 64), [[-64, 0]]*4, lambda x,y: 255 if x == 0 else 0) == 255
    assert measure((511, 1), (512, 2), [[256, 256]]*4, lambda x,y: 255 if x == 1023 else 0) == 255
    assert measure((1, 511), (2, 512), [[-256, 256]]*4, lambda x,y: 255 if y == 1023 else 0, 0) == 0
    # Reordering across the two stores is observable; within a pair it isn't.
    taps = [[-8,-8], [24,-8], [-8,24], [40,8]]
    two = lambda x,y: int((x,y) in ((51,73),(54,72)))
    assert measure((6,4), (128,64), taps, two) == 1
    assert measure((6,4), (128,64), [taps[i] for i in (0,2,1,3)], two) == 0
    asymmetric = [[-9,0],[2,-5],[7,12],[-3,6]]
    texture = lambda x,y: (13*x*x + 7*y + 19*x*y) % 181
    right = measure((6,4), (128,64), asymmetric, texture)
    assert right != measure((6,4), (128,64), [[y,x] for x,y in asymmetric], texture)
    assert right != measure((6,4), (128,64), [[-x,-y] for x,y in asymmetric], texture)

    doc = hierarchy_document()
    render = doc.nodes["render"]
    old = json.loads(render.params["rgb_filter"][0])
    seed = dict(offsets_q4=asymmetric, weight_code=64)
    v7 = dict(old, version=7, direct_seed=seed, pool_extent=[128,64])
    del v7["seed_gain_code"]
    xy = dict(kind="xy_eighth", offsets_q3=diamond(9), weight_code=64)
    assert post.read_recipe(dict(v7, passes=[xy])).passes[0]["kind"] == "xy_eighth"
    for bad in (dict(v7, seed_gain_code=0), dict(v7, seed_blend={}), dict(v7, seed_subtract_rgb8=[0]*3),
                dict(v7, version=6), dict(old, version=7), dict(v7, version=7.0), dict(v7, version=8),
                dict(v7, pool_extent=[3,32]), dict(v7, pool_extent=[1024,64]), dict(v7, passes=[]),
                dict(v7, passes=[xy]*9), dict(v7, direct_seed=dict(seed, unknown=True)),
                *(dict(v7, direct_seed=dict(seed, offsets_q4=o)) for o in (
                    [], asymmetric[:3], asymmetric+[[1,2]], [[-257,0]]*4, [[0,257]]*4,
                    [[False,0]]*4, [[1.0,0]]*4, [[1,2,3]]*4)),
                *(dict(v7, direct_seed=dict(seed, weight_code=w)) for w in (-1,256,False,64.0))):
        with pytest.raises(ValueError):
            post.read_recipe(bad)

    def linked(raw):
        extent = (1920,1080)
        render.params["rgb_filter"] = [json.dumps(raw)]
        graph = compiler.emit_semantic_graph_text(doc)
        clip = Clip("clip","Neutral","neutral.nwgraph",0,4800,0,graph,{})
        film = Composition("neutral",48000,*extent,(clip,),(),b"",4800,4800,None)
        return whole.lower_program(doc,film,whole.overlay_atlas(film,extent),extent)

    stock = linked(dict(old, pool_extent=[128,64]))
    changed = linked(v7)
    assert stock[:5] == changed[:5] and stock[6] == changed[6]
    (before,after), = [(a,b) for a,b in zip(stock[5],changed[5],strict=True) if a != b]
    assert before.entry_point == after.entry_point == "RasterSpatialSeedCS"
    assert replace(after,hlsl=before.hlsl) == before
    hlsl = after.hlsl
    assert len(hlsl.encode()) <= 65536
    body = hlsl[hlsl.index("void RasterSpatialSeedCS("):]
    assert body.count("RptBilinear(SpatialInput,") == 4 and body.count("SpatialOutput[pixel]") == 1
    assert "RptSeedAxisQ4(int(pixel.x),8),RptSeedAxisQ4(int(pixel.y),16)" in body
    for i,(x,y) in enumerate(asymmetric):
        assert f"s{i}=RptBilinear(SpatialInput,center+int2({x},{y}),uint2(16u,16u),int2(1024,1024))" in body
    assert "RptSeedChannel(s0.lo[c],s1.lo[c],s2.lo[c],s3.lo[c],64u)" in body
