"""Exact RSP1 Color, diamond-pair Blur, and smooth Merge compute roles."""
from nw06_raster_spatial import SAMPLE_HLSL, WIDE_HLSL, resample_hlsl


def _rgb24(word):
    return 'uint3(' + ','.join(f'{word >> (8 * i) & 255}u' for i in range(3)) + ')'


def _sample(texture, source, destination):
    if source == destination:
        return 1, SAMPLE_HLSL + f'''SpatialNumerator SpatialSample(uint2 pixel){{
    SpatialNumerator result;
    result.lo=SpatialCodes({texture}.Load(int3(pixel,0)).rgb);
    result.hi=0u;
    return result;
}}
'''
    return 4 * destination[0] * destination[1], resample_hlsl(texture, source, destination)


def color(bank):
    width, height = bank.storage
    denominator, sample = _sample('Scene', bank.active, bank.storage)
    code_denominator = denominator * 65025
    return '''Texture2D<float4> Scene:register(t0);
RWTexture2D<float4> Destination:register(u1);
''' + WIDE_HLSL + sample + f'''
[numthreads(8,8,1)]
void RetainedSpatialColorCS(uint3 id:SV_DispatchThreadID){{
    if(any(id.xy>=uint2({width}u,{height}u)))return;
    SpatialNumerator sample=SpatialSample(id.xy);
    const uint3 tint={_rgb24(bank.control.tint)}, gain={_rgb24(bank.control.color_gain)};
    uint3 code;
    [unroll]for(uint lane=0u;lane<3u;++lane){{
        uint2 numerator=SpatialMulWide16(uint2(sample.lo[lane],sample.hi[lane]),tint[lane]);
        numerator=SpatialMulWide16(numerator,4u*gain[lane]);
        code[lane]=SpatialQ8(numerator,uint2({code_denominator & 0xffffffff}u,{code_denominator >> 32}u));
    }}
    Destination[id.xy]=float4(float3(code)/255.0,1.0);
}}
'''


def blur(bank, index):
    width, height = bank.storage
    stage = bank.stages[index]
    denominator = 1 << stage.exponent
    base = bank.stage_fields(index)[3]
    return '''Texture2D<float4> Filtered:register(t1);
Buffer<uint> AxisBank:register(t9);
RWTexture2D<float4> Destination:register(u1);
''' + WIDE_HLSL + f'''
static const uint2 AxisDenominator=uint2({denominator & 0xffffffff}u,{denominator >> 32}u);
uint2 SpatialSubtract(uint2 a,uint2 b){{
    return uint2(a.x-b.x,a.y-b.y-uint(a.x<b.x));
}}
struct OrderedTap{{uint4 a;uint4 b;uint2 remainder;}};
OrderedTap ReadTap(uint offset,uint otherAxis,bool vertical){{
    uint lo=AxisBank[offset],hi=AxisBank[offset+1u];
    OrderedTap tap;
    uint2 a=vertical?uint2(otherAxis,lo):uint2(lo,otherAxis);
    uint2 b=vertical?uint2(otherAxis,hi):uint2(hi,otherAxis);
    tap.a=uint4(floor(255.0*Filtered.Load(int3(a,0))+0.5));
    tap.b=uint4(floor(255.0*Filtered.Load(int3(b,0))+0.5));
    tap.remainder=uint2(AxisBank[offset+2u],AxisBank[offset+3u]);
    return tap;
}}
uint2 Numerator(OrderedTap tap,uint lane){{
    uint2 low=SpatialMulWide16(SpatialSubtract(AxisDenominator,tap.remainder),tap.a[lane]);
    return SpatialAdd(low,SpatialMulWide16(tap.remainder,tap.b[lane]));
}}
uint QuantizePair(OrderedTap a,OrderedTap b,uint lane,uint2 denominator){{
    uint2 sum=SpatialAdd(Numerator(a,lane),Numerator(b,lane));
    return SpatialQ8(SpatialMulWide16(sum,{stage.weight}u),denominator);
}}
[numthreads(8,8,1)]
void RetainedSpatialBlurCS(uint3 id:SV_DispatchThreadID){{
    if(any(id.xy>=uint2({width}u,{height}u)))return;
    OrderedTap top=ReadTap({base}u+4u*id.y,id.x,true);
    OrderedTap left=ReadTap({base+4*height}u+4u*id.x,id.y,false);
    OrderedTap right=ReadTap({base+4*(height+width)}u+4u*id.x,id.y,false);
    OrderedTap bottom=ReadTap({base+4*(height+2*width)}u+4u*id.y,id.x,true);
    uint2 denominator=SpatialMulWide16(AxisDenominator,255u);
    uint4 code;
    [unroll]for(uint lane=0u;lane<4u;++lane){{
        uint first=QuantizePair(top,left,lane,denominator);
        uint second=QuantizePair(right,bottom,lane,denominator);
        code[lane]=min(255u,first+second);
    }}
    Destination[id.xy]=float4(code)/255.0;
}}
'''


def merge(bank):
    width, height = bank.active
    denominator, sample = _sample('Filtered', bank.storage, bank.active)
    code_denominator = denominator * 65025
    return '''Texture2D<float4> Scene:register(t0);
Texture2D<float4> Filtered:register(t1);
RWTexture2D<float4> Destination:register(u1);
''' + WIDE_HLSL + sample + f'''
[numthreads(8,8,1)]
void RetainedSpatialMergeCS(uint3 id:SV_DispatchThreadID){{
    if(any(id.xy>=uint2({width}u,{height}u)))return;
    uint3 direct=SpatialCodes(Scene.Load(int3(id.xy,0)).rgb);
    SpatialNumerator filtered=SpatialSample(id.xy);
    const uint3 gain={_rgb24(bank.control.merge_gain)};
    uint3 code;
    [unroll]for(uint lane=0u;lane<3u;++lane){{
        uint2 a=SpatialMul32x16({255 * denominator}u,direct[lane]);
        uint2 b=SpatialMulWide16(uint2(filtered.lo[lane],filtered.hi[lane]),255u-direct[lane]);
        uint2 numerator=SpatialMulWide16(SpatialAdd(a,b),4u*gain[lane]);
        code[lane]=SpatialQ8(numerator,uint2({code_denominator & 0xffffffff}u,{code_denominator >> 32}u));
    }}
    Destination[id.xy]=float4(float3(code)/255.0,1.0);
}}
'''
