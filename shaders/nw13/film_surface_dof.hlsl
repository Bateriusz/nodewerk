// The half/quarter images and independent quarter-depth field are disjoint
// scratch banks. Every pass is separated by both prepared/output UAV barriers.
// The full original RGB copy reuses the already consumed AO normal bank.
#define DW ((FRAME_WIDTH+3)/4)
#define DH ((FRAME_HEIGHT+3)/4)
#define QUARTER_PIXELS (DW*DH)

uint dofBase(){return preparedStride()+16*FULL_PIXELS+8*HALF_PIXELS;}
uint dofHalfAddress(uint2 p,uint bank){return dofBase()+16*(bank*HALF_PIXELS+p.y*SW+p.x);}
uint dofQuarterAddress(uint2 p,uint bank){return dofBase()+32*HALF_PIXELS+16*(bank*QUARTER_PIXELS+p.y*DW+p.x);}
uint dofZAddress(uint2 p,uint bank){return dofBase()+32*HALF_PIXELS+32*QUARTER_PIXELS+4*(bank*QUARTER_PIXELS+p.y*DW+p.x);}
bool inQuarter(uint2 p){return p.x<DW && p.y<DH;}
uint2 dofClamp(int2 p,uint2 size){return uint2(clamp(p,int2(0,0),int2(size)-1));}
float2 dofPosition(uint2 p,uint2 inputSize,uint2 outputSize){
    return (float2(p)+.5)*float2(inputSize)/float2(outputSize)-.5;
}
float dofCircle(float z){
    precise float distance=abs(z-DOF_FOCAL);
    precise float outside=distance-DOF_FOCUS;
    if(outside<=0.0)return 0.0;
    if(outside>=DOF_UNFOCUS)return 1.0;
    precise float result=outside/DOF_UNFOCUS;
    return result;
}
float4 dofRead(int2 p,uint mode,uint bank){
    if(mode==0u)return float4(asfloat(preparedScene.Load3(normalAddress(dofClamp(p,uint2(FRAME_WIDTH,FRAME_HEIGHT))))),0.0);
    if(mode==1u)return asfloat(preparedScene.Load4(dofHalfAddress(dofClamp(p,uint2(SW,SH)),bank)));
    if(mode==2u)return asfloat(preparedScene.Load4(dofQuarterAddress(dofClamp(p,uint2(DW,DH)),bank)));
    return float4(asfloat(preparedScene.Load(dofZAddress(dofClamp(p,uint2(DW,DH)),bank))),0,0,0);
}
float4 dofSample(float2 p,uint mode,uint bank){
    int2 at=int2(floor(p));float2 f=p-float2(at);
    float4 a=lerp(dofRead(at,mode,bank),dofRead(at+int2(1,0),mode,bank),f.x);
    float4 b=lerp(dofRead(at+int2(0,1),mode,bank),dofRead(at+1,mode,bank),f.x);
    return lerp(a,b,f.y);
}
float4 dofColorFilter(float2 p,uint mode,bool medium){
    float3 color=0.0;float alpha=0.0,norm=0.0;
    [loop] for(uint i=0u;i<(medium?DOF_MEDIUM_TAPS:DOF_LARGE_TAPS);i++){
        float4 tap=medium?dofMedium[i]:dofLarge[i];
        float4 rgba=dofSample(p+tap.xy,mode,0u);
        float coverage=saturate(rgba.a);
        float weight=tap.z*(tap.w!=0.0?1.0:coverage);
        color+=rgba.rgb*weight;alpha+=coverage*tap.z;norm+=weight;
    }
    return float4(color/norm,alpha);
}

[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceDofSeed(uint3 pixel:SV_DispatchThreadID){
    uint2 p=pixel.xy;
    if(inFull(p))preparedScene.Store3(normalAddress(p),asuint(screenRead(p).rgb));
    if(inHalf(p)){
        uint2 at=min(uint2((float2(p)+.5)*float2(FRAME_WIDTH,FRAME_HEIGHT)/float2(SW,SH)),
                     uint2(FRAME_WIDTH-1,FRAME_HEIGHT-1));
        float4 color=screenRead(at);
        preparedScene.Store4(dofHalfAddress(p,0u),asuint(float4(color.rgb,dofCircle(color.w))));
    }
}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceDofMedium(uint3 pixel:SV_DispatchThreadID){
    uint2 p=pixel.xy;if(!inHalf(p))return;
    preparedScene.Store4(dofHalfAddress(p,1u),asuint(dofColorFilter(float2(p),1u,true)));
}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceDofQuarter(uint3 pixel:SV_DispatchThreadID){
    uint2 p=pixel.xy;if(!inQuarter(p))return;
    float2 at=dofPosition(p,uint2(SW,SH),uint2(DW,DH));
    preparedScene.Store4(dofQuarterAddress(p,0u),asuint(dofSample(at,1u,1u)));
}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceDofBlur(uint3 pixel:SV_DispatchThreadID){
    uint2 p=pixel.xy;if(!inQuarter(p))return;
    preparedScene.Store4(dofQuarterAddress(p,1u),asuint(dofColorFilter(float2(p),2u,false)));
    float depth=0.0;
    [unroll] for(uint i=0u;i<DOF_LARGE_TAPS;i++){
        float4 tap=dofLarge[i];
        depth+=tap.z*dofSample(float2(p)+tap.xy,3u,0u).x;
    }
    preparedScene.Store(dofZAddress(p,1u),asuint(depth));
}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceDofComposite(uint3 pixel:SV_DispatchThreadID){
    uint2 p=pixel.xy;if(!inFull(p))return;
    float4 source=screenRead(p);
    float2 q=dofPosition(p,uint2(DW,DH),uint2(FRAME_WIDTH,FRAME_HEIGHT));
    float2 h=dofPosition(p,uint2(SW,SH),uint2(FRAME_WIDTH,FRAME_HEIGHT));
    float4 defocused=dofSample(q,2u,1u);
    float amount=saturate(dofSample(q,3u,1u).x>source.w?dofCircle(source.w):defocused.a);
    float small=min(2.0*amount,saturate(3.0-4.0*amount));
    float medium=min(max(0.0,4.0*amount-2.0),saturate(4.0-4.0*amount));
    float large=saturate(4.0*amount-3.0);
    float sharp=1.0-saturate(small*(16.0/17.0)+medium+large);
    float2 at=float2(p);
    float3 nearColor=(dofSample(at+float2(.5,-1.5),0u,0u).rgb+
                      dofSample(at+float2(-1.5,-.5),0u,0u).rgb+
                      dofSample(at+float2(-.5,1.5),0u,0u).rgb+
                      dofSample(at+float2(1.5,.5),0u,0u).rgb)*(4.0/17.0);
    float3 result=sharp*source.rgb+small*nearColor+medium*dofSample(h,1u,1u).rgb+large*defocused.rgb;
    outputImage.Store4(screenIndex(p)*16,asuint(float4(result,source.w)));
}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceFinalize(uint3 pixel:SV_DispatchThreadID){
    uint2 p=pixel.xy;if(inFull(p))outputImage.Store(screenIndex(p)*16+12,asuint(1.0));
}
