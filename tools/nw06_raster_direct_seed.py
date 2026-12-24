"""Finite four-tap seed: coordinates are signed sixteenths of an INPUT texel."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DirectSeed:
    offsets_q4: tuple[tuple[int, int], ...]
    weight_code: int


def read(raw, label):
    from nw06_raster import fail, integer, object_exact, vector

    object_exact(raw, ("offsets_q4", "weight_code"), label)
    pairs = raw["offsets_q4"]
    if type(pairs) is not list or len(pairs) != 4:
        fail(label, "expected four ordered source-texel Q4 offset pairs")
    offsets = tuple(vector(pair, 2, -256, 256, f"{label}.offsets_q4[{i}]", True)
                    for i, pair in enumerate(pairs))
    return DirectSeed(offsets, integer(raw["weight_code"], 0, 255, label + ".weight_code"))


# For 2..512 power-of-two pool axes, 1024 / P is exact. A clamped RGB8
# bilinear sample over a 16-by-16 denominator has numerator <= 255*256,
# so its high limb is zero. Even the second pair plus the first stored
# result and half-denominator is < 50 million. No shader uint64 needed.
ARITHMETIC_HLSL = """
int RptSeedAxisQ4(int pixel,int stride){return (2*pixel+1)*stride*8-8;}
uint RptSeedChannel(uint a,uint b,uint c,uint d,uint w){
    const uint denominator=65280u;
    uint first=min(255u,((a+b)*w+32640u)/denominator);
    return min(255u,(first*denominator+(c+d)*w+32640u)/denominator);
}
"""


def emit(recipe, pool):
    """Body for the existing seed role/descriptor pair; never add a dispatch."""
    pw, ph = pool
    samples = "\n".join(
        f"    RptColor s{i}=RptBilinear(SpatialInput,center+int2({x},{y}),uint2(16u,16u),int2(1024,1024));"
        for i, (x, y) in enumerate(recipe.offsets_q4))
    return ARITHMETIC_HLSL + f"""
[numthreads(8,8,1)]
void RasterSpatialSeedCS(uint3 id:SV_DispatchThreadID){{
    uint2 pixel=id.xy;if(pixel.x>={pw}u||pixel.y>={ph}u)return;
    int2 center=int2(RptSeedAxisQ4(int(pixel.x),{1024//pw}),RptSeedAxisQ4(int(pixel.y),{1024//ph}));
{samples}
    uint3 code;
    [unroll]for(uint c=0u;c<3u;++c){{
        code[c]=RptSeedChannel(s0.lo[c],s1.lo[c],s2.lo[c],s3.lo[c],{recipe.weight_code}u);
    }}
    SpatialOutput[pixel]=float4(float3(code)/255.0,1.0);
}}
"""
