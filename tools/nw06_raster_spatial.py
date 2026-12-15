"""Finite RGB8 filtering for raster v3; no history or optional shader feature.

Sampling and stores use integer code arithmetic. Wide seed/recombine values
use two uint32 limbs; the full legal domain and eight-step quantizer were
approved in #200 DESIGN R2. No floating value decides an internal Q8 tie.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class TapPass:
    offsets_q2: tuple
    weight_code: int


@dataclass(frozen=True)
class Recipe:
    pool_extent: tuple
    input_gain_code: int
    passes: tuple[TapPass, ...]
    subtract_rgb8: tuple
    output_gain_code: int
    input_add_rgb8: tuple | None = None


SOURCE_EXTENT = (1024, 1024)
SOURCE_POOL = (256, 256)


@dataclass(frozen=True)
class SourceRecipe:
    spatial: Recipe
    tint_rgb8: tuple
    tint_alpha: int


def read_recipe(raw, label="rgb_filter", *, version=1):
    # The ordinary raster strict JSON decoder owns text, duplicate keys and
    # nonfinite tokens. This function owns the finite semantic descriptor.
    from nw06_raster import fail, integer, object_exact, vector
    from nwp_package import MAX_BUFFER_BYTES
    integer(version, 1, 2, label + ".selected version")
    fields = ("version", "pool_extent", "input_gain_code", "passes", "subtract_rgb8", "output_gain_code")
    object_exact(raw, fields + (("input_add_rgb8",) if version == 2 else ()), label)
    integer(raw["version"], version, version, label + ".version")
    addition = vector(raw["input_add_rgb8"], 3, 0, 255, label + ".input_add_rgb8", True) if version == 2 else None
    extent = vector(raw["pool_extent"], 2, 1, 8192, label + ".pool_extent", True)
    # The generic Common texture reader already enforces this per-resource
    # byte bound. Diagnose it at the authored field before emitting shaders;
    # the axis ceiling alone does not grant an 8192-square allocation.
    if 4 * extent[0] * extent[1] > MAX_BUFFER_BYTES:
        fail(label + ".pool_extent", "scratch texture exceeds the existing resource byte limit")
    input_gain = integer(raw["input_gain_code"], 0, 65535, label + ".input_gain_code")
    output_gain = integer(raw["output_gain_code"], 0, 65535, label + ".output_gain_code")
    subtract = vector(raw["subtract_rgb8"], 3, 0, 255, label + ".subtract_rgb8", True)
    rows = raw["passes"]
    if type(rows) is not list or not 1 <= len(rows) <= 4096:
        fail(label + ".passes", "expected one to 4096 ordered passes")
    passes = []
    for index, row in enumerate(rows):
        at = f"{label}.passes[{index}]"
        object_exact(row, ("offsets_q2", "weight_code"), at)
        offsets = row["offsets_q2"]
        if type(offsets) is not list or len(offsets) != 4:
            fail(at + ".offsets_q2", "expected exactly four offsets")
        offsets = tuple(vector(value, 2, -32768, 32767, at + ".offset", True)
                        for value in offsets)
        passes.append(TapPass(offsets, integer(row["weight_code"], 0, 255,
                                               at + ".weight_code")))
    return Recipe(extent, input_gain, tuple(passes), subtract, output_gain, addition)


def read_source_recipe(raw, label="rgb_filter"):
    from nw06_raster import fail, integer, object_exact, vector

    object_exact(raw, ("version", "input_gain_code", "passes", "tint_rgb8", "tint_alpha"), label)
    integer(raw["version"], 3, 3, label + ".version")
    if type(raw["passes"]) is not list or len(raw["passes"]) != 3:
        fail(label, "source target requires exactly three ordered tap passes")
    spatial = read_recipe(dict(version=1, pool_extent=list(SOURCE_POOL), passes=raw["passes"],
                               input_gain_code=raw["input_gain_code"], subtract_rgb8=[0, 0, 0],
                               output_gain_code=255), label)
    return SourceRecipe(spatial, vector(raw["tint_rgb8"], 3, 0, 255, label + ".tint_rgb8", True),
                        integer(raw["tint_alpha"], 0, 255, label + ".tint_alpha"))


# All products used below have explicit full-domain bounds. A resample's
# denominator is at most 2**28, its code numerator below 2**36, the seed
# numerator below 2**52 and its doubled value below 2**53. Coefficients are
# <=65535. There is no uint64, floating estimate, epsilon or wide division.
WIDE_HLSL = """uint2 SpatialMul32x16(uint a,uint b){
    uint p0=(a&65535u)*b,p1=(a>>16u)*b;
    uint lo=p0+(p1<<16u);
    return uint2(lo,(p1>>16u)+uint(lo<p0));
}
uint2 SpatialMulWide16(uint2 a,uint b){
    uint2 p=SpatialMul32x16(a.x,b);
    return uint2(p.x,p.y+a.y*b);
}
uint2 SpatialAdd(uint2 a,uint2 b){
    uint lo=a.x+b.x;
    return uint2(lo,a.y+b.y+uint(lo<a.x));
}
uint SpatialQ8(uint2 numerator,uint2 denominator){
    uint2 twice=uint2(numerator.x<<1u,(numerator.y<<1u)|(numerator.x>>31u));
    uint lo=0u,hi=255u;
    [unroll]for(uint i=0u;i<8u;++i){
        uint mid=(lo+hi+1u)>>1u;
        uint2 threshold=SpatialMulWide16(denominator,2u*mid-1u);
        bool upper=twice.y>threshold.y||(twice.y==threshold.y&&twice.x>=threshold.x);
        if(upper)lo=mid;else hi=mid-1u;
    }
    return lo;
}
"""

SAMPLE_HLSL = """int SpatialFloor(int n,int d){return n>=0?n/d:-((-n+d-1)/d);}
uint3 SpatialCodes(float3 value){return uint3(floor(value*255.0+0.5));}
struct SpatialNumerator{uint3 lo;uint3 hi;};
"""

# Emitted only for a nonzero v2 addition. With D<=2**28, both operands
# are <=255D and the sum is <=510D (high limb<=31). Clamping before gain
# restores the existing <2**52 product / <2**53 doubled quantizer bounds.
PRE_ADD_HLSL = """uint2 SpatialPreAdd(uint2 code,uint divisor,uint addition){
    uint2 sum=SpatialAdd(code,SpatialMul32x16(divisor,addition));
    uint2 cap=SpatialMul32x16(divisor,255u);
    bool atCap=sum.y>cap.y||(sum.y==cap.y&&sum.x>=cap.x);
    return atCap?cap:sum;
}
"""


def resample_hlsl(texture, source_extent, destination_extent, origin=(0, 0), *, name="SpatialSample", helpers=True):
    """Four explicit loads; exact center map with reduced 2*extent axes."""
    sw, sh = source_extent
    dw, dh = destination_extent
    ox, oy = origin
    return (SAMPLE_HLSL if helpers else "") + f"""SpatialNumerator {name}(uint2 pixel){{
    int nx=int((2u*pixel.x+1u)*{sw}u)-{dw};
    int ny=int((2u*pixel.y+1u)*{sh}u)-{dh};
    int ix=SpatialFloor(nx,{2*dw}),iy=SpatialFloor(ny,{2*dh});
    uint rx=uint(nx-ix*{2*dw}),ry=uint(ny-iy*{2*dh});
    int x0=clamp(ix,0,{sw-1})+{ox},x1=clamp(ix+1,0,{sw-1})+{ox};
    int y0=clamp(iy,0,{sh-1})+{oy},y1=clamp(iy+1,0,{sh-1})+{oy};
    uint3 c00=SpatialCodes({texture}.Load(int3(x0,y0,0)).rgb);
    uint3 c10=SpatialCodes({texture}.Load(int3(x1,y0,0)).rgb);
    uint3 c01=SpatialCodes({texture}.Load(int3(x0,y1,0)).rgb);
    uint3 c11=SpatialCodes({texture}.Load(int3(x1,y1,0)).rgb);
    uint3 h0=c00*({2*dw}u-rx)+c10*rx,h1=c01*({2*dw}u-rx)+c11*rx;
    SpatialNumerator result;
    [unroll]for(uint channel=0u;channel<3u;++channel){{
        uint2 value=SpatialAdd(SpatialMul32x16(h0[channel],{2*dh}u-ry),SpatialMul32x16(h1[channel],ry));
        result.lo[channel]=value.x;result.hi[channel]=value.y;
    }}
    return result;
}}
"""


def seed(scene):
    return _seed(scene.rgb_filter, scene.viewport)


def source_seed(recipe):
    return _seed(recipe.spatial, (0, 0, *SOURCE_EXTENT))


def _seed(recipe, viewport):
    pw, ph = recipe.pool_extent
    x, y, width, height = viewport
    denominator = 4 * pw * ph
    value = "uint2(sample.lo[channel],sample.hi[channel])"
    pre_add = ""
    if recipe.input_add_rgb8 is not None and any(recipe.input_add_rgb8):
        addition = "uint3(" + ",".join(f"{code}u" for code in recipe.input_add_rgb8) + ")"
        value = f"SpatialPreAdd({value},{denominator}u,{addition}[channel])"
        pre_add = PRE_ADD_HLSL
    return """// nodewerk raster v3 exact frame-local RGB8 seed.
Texture2D<float4> SpatialInput:register(t0);
RWTexture2D<float4> SpatialOutput:register(u0);
""" + WIDE_HLSL + resample_hlsl("SpatialInput", (width, height), (pw, ph), (x, y)) + pre_add + f"""
[numthreads(8,8,1)]
void RasterSpatialSeedCS(uint3 id:SV_DispatchThreadID){{
    uint2 pixel=id.xy;if(pixel.x>={pw}u||pixel.y>={ph}u)return;
    SpatialNumerator sample=SpatialSample(pixel);
    uint2 denominator=SpatialMul32x16({denominator}u,255u);
    uint3 codes;
    [unroll]for(uint channel=0u;channel<3u;++channel)
        codes[channel]=SpatialQ8(SpatialMulWide16({value},{recipe.input_gain_code}u),denominator);
    SpatialOutput[pixel]=float4(float3(codes)/255.0,1);
}}
"""


def tap(scene, index):
    return _tap(scene.rgb_filter, index)


def source_tap(recipe, index):
    return _tap(recipe.spatial, index)


def _tap(recipe, index):
    pw, ph = recipe.pool_extent
    row = recipe.passes[index]
    samples = "\n".join(f"    uint3 t{i}=SpatialTap(pixel,int2({x},{y}));"
                        for i, (x, y) in enumerate(row.offsets_q2))
    grade = ""
    if index == len(recipe.passes) - 1:
        tint = "uint3(" + ",".join(f"{v}u" for v in recipe.subtract_rgb8) + ")"
        grade = f"    codes=min(255u,((codes-min(codes,{tint}))*{recipe.output_gain_code}u+127u)/255u);\n"
    return """// nodewerk raster v3 exact two-store quarter-texel RGB8 pass.
Texture2D<float4> SpatialInput:register(t0);
RWTexture2D<float4> SpatialOutput:register(u0);
""" + SAMPLE_HLSL + f"""uint3 SpatialTap(uint2 pixel,int2 offset){{
    int2 numerator=4*int2(pixel)+offset;
    int ix=SpatialFloor(numerator.x,4),iy=SpatialFloor(numerator.y,4);
    uint rx=uint(numerator.x-4*ix),ry=uint(numerator.y-4*iy);
    int x0=clamp(ix,0,{pw-1}),x1=clamp(ix+1,0,{pw-1});
    int y0=clamp(iy,0,{ph-1}),y1=clamp(iy+1,0,{ph-1});
    uint3 c00=SpatialCodes(SpatialInput.Load(int3(x0,y0,0)).rgb);
    uint3 c10=SpatialCodes(SpatialInput.Load(int3(x1,y0,0)).rgb);
    uint3 c01=SpatialCodes(SpatialInput.Load(int3(x0,y1,0)).rgb);
    uint3 c11=SpatialCodes(SpatialInput.Load(int3(x1,y1,0)).rgb);
    return (c00*(4u-rx)+c10*rx)*(4u-ry)+(c01*(4u-rx)+c11*rx)*ry;
}}
[numthreads(8,8,1)]
void RasterSpatialTapCS(uint3 id:SV_DispatchThreadID){{
    uint2 pixel=id.xy;if(pixel.x>={pw}u||pixel.y>={ph}u)return;
{samples}
    uint3 first=min(255u,((t0+t1)*{row.weight_code}u+2040u)/4080u);
    uint3 codes=min(255u,(first*4080u+(t2+t3)*{row.weight_code}u+2040u)/4080u);
{grade}    SpatialOutput[pixel]=float4(float3(codes)/255.0,1);
}}
"""


def source_tint(recipe):
    from nw06_raster_shaders import u

    tint = u(recipe.tint_rgb8)
    width, height = SOURCE_POOL
    return SAMPLE_HLSL + f"""Texture2D<float4> SpatialInput:register(t0);
RWTexture2D<float4> SpatialOutput:register(u0);
[numthreads(8,8,1)]
void RasterSpatialTintCS(uint3 id:SV_DispatchThreadID){{
    if(id.x>={width}u||id.y>={height}u)return;
    uint3 code=SpatialCodes(SpatialInput.Load(int3(id.xy,0)).rgb);
    uint3 tinted=min(255u,(code*{tint}*{4*recipe.tint_alpha}u+32512u)/65025u);
    SpatialOutput[id.xy]=float4(float3(tinted)/255.0,1.0);
}}
"""


def source_output(scene):
    import film_screen_layers_hlsl

    x, y, width, height = scene.viewport
    late = film_screen_layers_hlsl.shader_source(scene.layers, width, height, raster_step_tables=True)
    apply = f"color=nwSLApply(color,pixel-uint2({x}u,{y}u),min(Tick,{scene.duration}u));" if scene.layers else ""
    denominator = 4 * width * height
    samplers = resample_hlsl("Color", SOURCE_EXTENT, (width, height), name="SampleScene")
    samplers += resample_hlsl("SpatialBranch", SOURCE_POOL, (width, height), name="SampleTint", helpers=False)
    return """cbuffer RasterTime:register(b0){uint Tick;};
Texture2D<float4> Color:register(t0);
Texture2D<float4> SpatialBranch:register(t1);
RWByteAddressBuffer Output:register(u0);
""" + WIDE_HLSL + samplers + late + f"""
[numthreads(8,8,1)]
void RasterOutputCS(uint3 id:SV_DispatchThreadID){{
    uint2 pixel=id.xy;if(pixel.x>={scene.width}u||pixel.y>={scene.height}u)return;
    float3 color=0.0;
    if(pixel.x>={x}u&&pixel.x<{x+width}u&&pixel.y>={y}u&&pixel.y<{y+height}u){{
        uint2 site=pixel-uint2({x}u,{y}u);
        SpatialNumerator base=SampleScene(site), branch=SampleTint(site);
        uint3 code;
        [unroll]for(uint channel=0u;channel<3u;++channel){{
            uint2 sum=SpatialAdd(uint2(base.lo[channel],base.hi[channel]),uint2(branch.lo[channel],branch.hi[channel]));
            code[channel]=SpatialQ8(sum,uint2({denominator}u,0u));
        }}
        color=float3(code)/255.0;
        {apply}
    }}
    Output.Store4(16u*(pixel.x+{scene.width}u*pixel.y),asuint(float4(color,1.0)));
}}
"""


def output(scene):
    import film_screen_layers_hlsl
    x, y, width, height = scene.viewport
    late = film_screen_layers_hlsl.shader_source(scene.layers, width, height, raster_step_tables=True)
    apply = f"color=nwSLApply(color,pixel-uint2({x}u,{y}u),min(Tick,{scene.duration}u));" if scene.layers else ""
    denominator = 4 * width * height
    return """// nodewerk raster v3 exact RGB8 recombination before existing late layers.
cbuffer RasterTime:register(b0){uint Tick;};
Texture2D<float4> Color:register(t0);
Texture2D<float4> SpatialBranch:register(t1);
RWByteAddressBuffer Output:register(u0);
""" + WIDE_HLSL + resample_hlsl("SpatialBranch", scene.rgb_filter.pool_extent, (width, height)) + late + f"""
[numthreads(8,8,1)]
void RasterOutputCS(uint3 id:SV_DispatchThreadID){{
    uint2 pixel=id.xy;if(pixel.x>={scene.width}u||pixel.y>={scene.height}u)return;
    float3 color=Color.Load(int3(pixel,0)).rgb;
    if(pixel.x>={x}u&&pixel.x<{x+width}u&&pixel.y>={y}u&&pixel.y<{y+height}u){{
        uint3 base=SpatialCodes(color),codes;
        SpatialNumerator branch=SpatialSample(pixel-uint2({x}u,{y}u));
        [unroll]for(uint channel=0u;channel<3u;++channel){{
            uint2 numerator=SpatialAdd(uint2(branch.lo[channel],branch.hi[channel]),SpatialMul32x16({denominator}u,base[channel]));
            codes[channel]=SpatialQ8(numerator,uint2({denominator}u,0u));
        }}
        color=float3(codes)/255.0;
        {apply}
    }}
    Output.Store4((pixel.x+{scene.width}u*pixel.y)*16u,asuint(float4(color,1)));
}}
"""
