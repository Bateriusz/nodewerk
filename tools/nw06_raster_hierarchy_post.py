"""Versioned finite post branch and presentation-domain logical RGB8 stores.

Source equations retain the GenThree BSD attribution in nw06_raster_mesh.py.
Wide values use two uint32 limbs; no shader uint64 capability is required.
"""

from dataclasses import dataclass
from math import gcd

import nw06_raster_direct_seed as direct
from nw06_exact_float import normal_word
from nw06_source_tcb import read_curve, curve_hlsl
from nwp_raster_hierarchy import output_domain


@dataclass(frozen=True)
class SeedBlend:
    rgb8: tuple[int, int, int]
    alpha8: int


@dataclass(frozen=True)
class Recipe:
    pool_extent: tuple
    seed_gain_code: int | None
    passes: tuple
    subtract_rgb8: tuple
    tint_gain_code: int
    merge: str
    seed_subtract_rgb8: tuple | None = None
    seed_blend: SeedBlend | None = None
    direct_seed: direct.DirectSeed | None = None


@dataclass(frozen=True)
class Layer:
    blend: str
    rect_q16: tuple
    color: object


def rectangle(raw, label):
    from nw06_raster import vector, fail
    rect = vector(raw, 4, 0, 65536, label, True)
    if rect[0] >= rect[2] or rect[1] >= rect[3]:
        fail(label, "rectangle axes must strictly increase")
    return rect


def read_recipe(raw, label="rgb_filter"):
    from nw06_raster import object_exact, integer, vector, fail
    version = raw.get("version") if type(raw) is dict else None
    v5 = type(version) is int and version == 5
    v6 = type(version) is int and version == 6
    v7 = type(version) is int and version == 7
    fields = ("version", "pool_extent", "passes", "subtract_rgb8", "tint_gain_code", "merge")
    if v7:
        fields += ("direct_seed",)
    elif v6:
        fields += ("seed_blend",)
    else:
        fields += ("seed_gain_code",)
        if v5:
            fields += ("seed_subtract_rgb8",)
    object_exact(raw, fields, label)
    integer(raw["version"], 4, 7, label + ".version")
    seed_subtract = (vector(raw["seed_subtract_rgb8"], 3, 0, 255, label + ".seed_subtract_rgb8", True)
                     if v5 else None)
    pool = vector(raw["pool_extent"], 2, 2, 512, label + ".pool_extent", True)
    if any(n & (n - 1) for n in pool):
        fail(label, "pool axes must be powers of two")
    seed_blend = None
    if v6:
        blend = raw["seed_blend"]
        at = label + ".seed_blend"
        object_exact(blend, ("rgb8", "alpha8"), at)
        seed_blend = SeedBlend(vector(blend["rgb8"], 3, 0, 255, at + ".rgb8", True),
                               integer(blend["alpha8"], 0, 255, at + ".alpha8"))
    direct_seed = direct.read(raw["direct_seed"], label + ".direct_seed") if v7 else None
    seed = None if v6 or v7 else integer(raw["seed_gain_code"], 0, 65535, label + ".seed_gain_code")
    tint = integer(raw["tint_gain_code"], 0, 65535, label + ".tint_gain_code")
    subtract = vector(raw["subtract_rgb8"], 3, 0, 255, label + ".subtract_rgb8", True)
    if raw["merge"] not in ("add", "smooth"):
        fail(label, "expected add or smooth RGB merge")
    if type(raw["passes"]) is not list or not 1 <= len(raw["passes"]) <= 8:
        fail(label, "expected one to eight ordered tap passes")
    rows = []
    for row in raw["passes"]:
        if type(row) is not dict:
            fail(label, "expected tap object")
        kind = row.get("kind")
        if kind == "quarter":
            object_exact(row, ("kind", "axis", "offsets_q2", "weight_code"), label)
            if row["axis"] not in ("x", "y"):
                fail(label, "quarter axis must be x or y")
            clean = dict(kind=kind, axis=row["axis"],
                         offsets_q2=vector(row["offsets_q2"], 4, -32768, 32767, label, True))
        elif (v5 or v7) and kind == "xy_eighth":
            object_exact(row, ("kind", "offsets_q3", "weight_code"), label)
            pairs = row["offsets_q3"]
            if type(pairs) is not list or len(pairs) != 4:
                fail(label, "expected four XY eighth offsets")
            clean = dict(kind=kind, offsets_q3=tuple(vector(pair, 2, -32768, 32767, label, True)
                                                     for pair in pairs))
        elif kind == "rects":
            object_exact(row, ("kind", "rects_q16", "weight_code"), label)
            if type(row["rects_q16"]) is not list or len(row["rects_q16"]) != 4:
                fail(label, "expected four source rectangles")
            clean = dict(kind=kind, rects_q16=tuple(rectangle(r, label) for r in row["rects_q16"]))
        else:
            fail(label, "unsupported tap kind")
        rows.append({**clean, "weight_code": integer(row["weight_code"], 0, 255, label + ".weight_code")})
    return Recipe(pool, seed, tuple(rows), subtract, tint, raw["merge"], seed_subtract, seed_blend, direct_seed)


def read_layers(raw, label="screen_layers"):
    from nw06_raster import object_exact, integer, fail
    object_exact(raw, ("version", "layers"), label)
    integer(raw["version"], 3, 3, label + ".version")
    if type(raw["layers"]) is not list or len(raw["layers"]) > 2:
        fail(label, "expected at most two ordered layers")
    result = []
    for row in raw["layers"]:
        object_exact(row, ("blend", "rect_q16", "color"), label)
        if row["blend"] not in ("add", "multiply"):
            fail(label, "unsupported logical Q8 layer blend")
        result.append(Layer(row["blend"], rectangle(row["rect_q16"], label), read_curve(row["color"], label, result_bound=128)))
    if len(result) == 2 and tuple(row.blend for row in result) != ("add", "multiply"):
        fail(label, "two layers must be add followed by multiply")
    return tuple(result)


def layer_edges(rect, width, height):
    def edge(q, extent):
        numerator = 2 * extent * q - 65536
        return min(extent, max(0, -((-numerator) // 131072)))
    return tuple(edge(q, extent) for q, extent in zip(rect, (width, height, width, height), strict=True))


WIDE_HLSL = """uint2 RptMul(uint a,uint b){
    uint a0=a&65535u,a1=a>>16u,b0=b&65535u,b1=b>>16u;
    uint w0=a0*b0,t=a1*b0+(w0>>16u),w1=(t&65535u)+a0*b1;
    return uint2((w1<<16u)|(w0&65535u),a1*b1+(t>>16u)+(w1>>16u));
}
uint2 RptAdd(uint2 a,uint2 b){uint lo=a.x+b.x;return uint2(lo,a.y+b.y+uint(lo<a.x));}
uint2 RptSub(uint2 a,uint2 b){return uint2(a.x-b.x,a.y-b.y-uint(a.x<b.x));}
uint2 RptScale(uint2 a,uint b){uint2 p=RptMul(a.x,b);return uint2(p.x,p.y+a.y*b);}
bool RptGE(uint2 a,uint2 b){return a.y>b.y||(a.y==b.y&&a.x>=b.x);}
uint RptQ8(uint2 numerator,uint2 denominator){
    uint2 half=uint2((denominator.x>>1u)|(denominator.y<<31u),denominator.y>>1u);
    uint code=0u;
    [unroll]for(uint step=128u;step!=0u;step>>=1u){
        uint candidate=code+step;
        uint2 threshold=RptSub(RptScale(denominator,candidate),half);
        if(RptGE(numerator,threshold))code=candidate;
    }
    return code;
}
struct RptColor{uint3 lo;uint3 hi;};
RptColor RptColorAdd(RptColor a,RptColor b){
    RptColor r;
    [unroll]for(uint c=0u;c<3u;++c){uint2 n=RptAdd(uint2(a.lo[c],a.hi[c]),uint2(b.lo[c],b.hi[c]));r.lo[c]=n.x;r.hi[c]=n.y;}
    return r;
}
RptColor RptColorScale(RptColor a,uint weight){
    RptColor r;
    [unroll]for(uint c=0u;c<3u;++c){uint2 n=RptScale(uint2(a.lo[c],a.hi[c]),weight);r.lo[c]=n.x;r.hi[c]=n.y;}
    return r;
}
uint3 RptStore(RptColor a,uint2 denominator){
    uint3 code;
    [unroll]for(uint c=0u;c<3u;++c)code[c]=RptQ8(uint2(a.lo[c],a.hi[c]),denominator);
    return code;
}
uint3 RptCodes(float3 value){return uint3(floor(value*255.0+0.5));}
int RptFloor(int n,int d){int q=n/d;return q-int(n<0&&n%d!=0);}
RptColor RptBilinear(Texture2D<float4> image,int2 numerator,uint2 denominator,int2 extent){
    int2 cell=int2(RptFloor(numerator.x,int(denominator.x)),RptFloor(numerator.y,int(denominator.y)));
    uint2 frac=uint2(numerator-cell*int2(denominator));
    int2 lower=clamp(cell,int2(0,0),extent-1),upper=clamp(cell+1,int2(0,0),extent-1);
    uint3 c00=RptCodes(image.Load(int3(lower,0)).rgb);
    uint3 c10=RptCodes(image.Load(int3(upper.x,lower.y,0)).rgb);
    uint3 c01=RptCodes(image.Load(int3(lower.x,upper.y,0)).rgb);
    uint3 c11=RptCodes(image.Load(int3(upper,0)).rgb);
    uint2 w00=RptMul(denominator.x-frac.x,denominator.y-frac.y);
    uint2 w10=RptMul(frac.x,denominator.y-frac.y);
    uint2 w01=RptMul(denominator.x-frac.x,frac.y),w11=RptMul(frac.x,frac.y);
    RptColor r;
    [unroll]for(uint c=0u;c<3u;++c){
        uint2 n=RptAdd(RptAdd(RptScale(w00,c00[c]),RptScale(w10,c10[c])),RptAdd(RptScale(w01,c01[c]),RptScale(w11,c11[c])));
        r.lo[c]=n.x;r.hi[c]=n.y;
    }
    return r;
}
"""

POST_HEADER = """Texture2D<float4> SpatialInput:register(t0);
RWTexture2D<float4> SpatialOutput:register(u0);
"""


# GenThree single-input BLENDCOL uses the same diffuse alpha in both
# BLENDDIFFUSEALPHA and MODULATE4X. With bilinear denominator D<=2**20
# and input N<=255*D, their combined numerator is at most 65025*D*1020
# (<2**46). The blended high limb is at most 15 before scaling by 4*A.
# The shared Q8 quantizer performs the only color store, after both stages.
BLEND_SEED_HLSL = """uint2 RptBlendSeedNumerator(uint2 sample,uint divisor,uint color,uint alpha){
    uint2 blend=RptAdd(RptScale(sample,255u-alpha),RptMul(color*alpha,divisor));
    return RptScale(blend,4u*alpha);
}
"""


def _blend_seed(pool_extent, blend):
    pw, ph = pool_extent
    rgb = ",".join(f"{component}u" for component in blend.rgb8)
    d = 4 * pw * ph
    return POST_HEADER + WIDE_HLSL + BLEND_SEED_HLSL + f"""
[numthreads(8,8,1)]
void RasterSpatialSeedCS(uint3 id:SV_DispatchThreadID){{
    uint2 pixel=id.xy;if(pixel.x>={pw}u||pixel.y>={ph}u)return;
    int2 n=int2((2u*pixel+1u)*1024u)-int2({pw},{ph});
    RptColor sample=RptBilinear(SpatialInput,n,uint2({2*pw}u,{2*ph}u),int2(1024,1024));
    uint3 color=uint3({rgb}),code;
    uint2 denominator=RptMul({d}u,65025u);
    [unroll]for(uint c=0u;c<3u;++c){{
        uint2 value=RptBlendSeedNumerator(uint2(sample.lo[c],sample.hi[c]),{d}u,color[c],{blend.alpha8}u);
        code[c]=RptQ8(value,denominator);
    }}
    SpatialOutput[pixel]=float4(float3(code)/255.0,1.0);
}}
"""


def seed(recipe):
    if recipe.direct_seed is not None:
        return POST_HEADER + WIDE_HLSL + direct.emit(recipe.direct_seed, recipe.pool_extent)
    if recipe.seed_blend is not None:
        return _blend_seed(recipe.pool_extent, recipe.seed_blend)
    pw, ph = recipe.pool_extent
    # The bilinear numerator is at most 255 * 4 * 512**2, entirely in the
    # low limb. Subtract after sampling and before gain, with no intermediate store.
    adjust = ""
    if recipe.seed_subtract_rgb8 is not None:
        thresholds = ",".join(f"{v * 4 * pw * ph}u" for v in recipe.seed_subtract_rgb8)
        adjust = f"\n    sample.lo-=min(sample.lo,uint3({thresholds}));"
    return POST_HEADER + WIDE_HLSL + f"""
[numthreads(8,8,1)]
void RasterSpatialSeedCS(uint3 id:SV_DispatchThreadID){{
    uint2 pixel=id.xy;if(pixel.x>={pw}u||pixel.y>={ph}u)return;
    int2 n=int2((2u*pixel+1u)*1024u)-int2({pw},{ph});
    RptColor sample=RptBilinear(SpatialInput,n,uint2({2*pw}u,{2*ph}u),int2(1024,1024));{adjust}
    uint3 code=RptStore(RptColorScale(sample,{recipe.seed_gain_code}u),RptMul({4*pw*ph}u,255u));
    SpatialOutput[pixel]=float4(float3(code)/255.0,1.0);
}}
"""


def tap(recipe, index):
    pw, ph = recipe.pool_extent
    row = recipe.passes[index]
    expressions = []
    if row["kind"] == "quarter":
        for offset in row["offsets_q2"]:
            x, y = (offset, 0) if row["axis"] == "x" else (0, offset)
            expressions.append(f"int2(pixel)*131072+int2({x*32768},{y*32768})")
    elif row["kind"] == "xy_eighth":
        # Convert signed eighths to Q17. Even 511*2**17 + 32767*2**14 fits i32.
        for x, y in row["offsets_q3"]:
            expressions.append(f"int2(pixel)*131072+int2({x*16384},{y*16384})")
    else:
        for left, top, right, bottom in row["rects_q16"]:
            expressions.append(f"int2({2*pw*left},{2*ph*top})+(2*int2(pixel)+1)*int2({right-left},{bottom-top})-65536")
    samples = "\n".join(f"    RptColor s{i}=RptBilinear(SpatialInput,{expression},uint2(131072u,131072u),int2({pw},{ph}));"
                        for i, expression in enumerate(expressions))
    return POST_HEADER + WIDE_HLSL + f"""
[numthreads(8,8,1)]
void RasterSpatialTapCS(uint3 id:SV_DispatchThreadID){{
    uint2 pixel=id.xy;if(pixel.x>={pw}u||pixel.y>={ph}u)return;
{samples}
    uint2 denominator=uint2(0u,1020u);
    uint3 first=RptStore(RptColorScale(RptColorAdd(s0,s1),{row['weight_code']}u),denominator);
    RptColor second=RptColorScale(RptColorAdd(s2,s3),{row['weight_code']}u);
    [unroll]for(uint c=0u;c<3u;++c){{
        uint2 n=RptAdd(uint2(second.lo[c],second.hi[c]),RptScale(denominator,first[c]));
        second.lo[c]=n.x;second.hi[c]=n.y;
    }}
    uint3 code=RptStore(second,denominator);
    SpatialOutput[pixel]=float4(float3(code)/255.0,1.0);
}}
"""


def tint(recipe):
    pw, ph = recipe.pool_extent
    subtract = "uint3(" + ",".join(f"{v}u" for v in recipe.subtract_rgb8) + ")"
    return POST_HEADER + f"""
[numthreads(8,8,1)]
void RasterSpatialTintCS(uint3 id:SV_DispatchThreadID){{
    uint2 pixel=id.xy;if(pixel.x>={pw}u||pixel.y>={ph}u)return;
    uint3 code=uint3(floor(SpatialInput.Load(int3(pixel,0)).rgb*255.0+0.5));
    code=min(255u,((code-min(code,{subtract}))*{recipe.tint_gain_code}u+127u)/255u);
    SpatialOutput[pixel]=float4(float3(code)/255.0,1.0);
}}
"""


def output(scene):
    from nw06_raster_affine import phase_hlsl
    from nw06_raster_shaders import array
    x, y, width, height = scene.viewport
    viewport, (dx, dy, denominator) = output_domain(scene.width, scene.height, scene.aspect, scene.post.pool_extent)
    if viewport != scene.viewport:
        raise ValueError("RPT7 output specialization differs from its authoritative domain")
    pw, ph = scene.post.pool_extent
    gx, gy = gcd(width, 1024, pw), gcd(height, 1024, ph)
    track = scene.camera["source_euler"]
    curves = phase_hlsl(track.clock, track.windows, "LayerPhase") if scene.layers else ""
    layers = []
    for i, row in enumerate(scene.layers):
        curves += curve_hlsl(row.color, f"LayerColor{i}")
        left, top, right, bottom = layer_edges(row.rect_q16, width, height)
        blend = "min(255u,code+layer)" if row.blend == "add" else "(code*layer+127u)/255u"
        layers.append(f"""        if(local.x>={left}u&&local.x<{right}u&&local.y>={top}u&&local.y<{bottom}u){{
            int3 q16=int3(round(LayerColor{i}(phase)*65536.0));
            uint3 layer=uint3(clamp(q16>>8,0,255));
            code={blend};
        }}""")
    if scene.post.merge == "smooth":
        merge = f"RptAdd(RptMul(main.lo[c],{255*denominator}u-branch.lo[c]),RptMul(branch.lo[c],{255*denominator}u))"
        divisor = f"RptScale(RptMul({denominator}u,{denominator}u),255u)"
    else:
        merge = "RptAdd(uint2(main.lo[c],main.hi[c]),uint2(branch.lo[c],branch.hi[c]))"
        divisor = f"uint2({denominator}u,0u)"
    normalized = array("uint", "RptNormalizedCode", (f"0x{normal_word(code,255):08x}u" for code in range(256)))
    phase = f"uint phase=LayerPhase(min(Tick,{scene.duration-1}u));" if scene.layers else ""
    return f"""// RPT7 revision 2: aspect {scene.aspect[0]}:{scene.aspect[1]}, viewport {x},{y},{width},{height}; D={denominator}.
cbuffer RasterTime:register(b0){{uint Tick;}};
Texture2D<float4> Color:register(t0);
Texture2D<float4> SpatialBranch:register(t1);
RWByteAddressBuffer Output:register(u0);
""" + WIDE_HLSL + normalized + curves + f"""
[numthreads(8,8,1)]
void RasterOutputCS(uint3 id:SV_DispatchThreadID){{
    uint2 pixel=id.xy;if(pixel.x>={scene.width}u||pixel.y>={scene.height}u)return;
    uint3 code=0u;
    if(pixel.x>={x}u&&pixel.x<{x+width}u&&pixel.y>={y}u&&pixel.y<{y+height}u){{
        uint2 local=pixel-uint2({x}u,{y}u);
        int2 mn=(int2((2u*local+1u)*1024u)-int2({width},{height}))/int2({gx},{gy});
        int2 bn=(int2((2u*local+1u)*uint2({pw}u,{ph}u))-int2({width},{height}))/int2({gx},{gy});
        RptColor main=RptBilinear(Color,mn,uint2({dx}u,{dy}u),int2(1024,1024));
        RptColor branch=RptBilinear(SpatialBranch,bn,uint2({dx}u,{dy}u),int2({pw},{ph}));
        uint2 denominator={divisor};
        [unroll]for(uint c=0u;c<3u;++c)code[c]=RptQ8({merge},denominator);
        {phase}
{chr(10).join(layers)}
    }}
    Output.Store4((pixel.x+{scene.width}u*pixel.y)*16u,uint4(RptNormalizedCode[code.x],RptNormalizedCode[code.y],RptNormalizedCode[code.z],0x3f800000u));
}}
"""
