// Outward binary32 intervals, with conservative FTZ at either endpoint.
float proofOut(float v,bool upper) {
    uint bits=asuint(v);
    if(!isfinite(v))return upper?ANALYTIC_INFINITY:-ANALYTIC_INFINITY;
    if((bits&0x7f800000u)==0u)return upper?asfloat(0x00800000u):-asfloat(0x00800000u);
    float limit=asfloat((v>0.0)==upper?bits+1u:bits-1u);
    if((asuint(limit)&0x7f800000u)==0u)return upper?asfloat(0x00800000u):-asfloat(0x00800000u);
    return limit;
}
float2 proofPoint(float v) { return float2(proofOut(v,false),proofOut(v,true)); }
float2 proofRange(float lo,float hi) { return float2(proofOut(lo,false),proofOut(hi,true)); }
float2 proofAdd(float2 a,float2 b) {
    precise float lo=a.x+b.x,hi=a.y+b.y;
    return proofRange(lo,hi);
}
float2 proofSub(float2 a,float2 b) {
    precise float lo=a.x-b.y,hi=a.y-b.x;
    return proofRange(lo,hi);
}
float2 proofMul(float2 a,float2 b) {
    precise float4 x=float4(a.x*b.x,a.x*b.y,a.y*b.x,a.y*b.y);
    if(!all(isfinite(x)))return float2(-ANALYTIC_INFINITY,ANALYTIC_INFINITY);
    return proofRange(min(min(x.x,x.y),min(x.z,x.w)),max(max(x.x,x.y),max(x.z,x.w)));
}
float2 proofPositiveDivide(float2 a,float2 b) {
    if(!(b.x>0.0))return float2(-ANALYTIC_INFINITY,ANALYTIC_INFINITY);
    precise float lo=1.0/b.y,hi=1.0/b.x;
    return proofMul(a,proofRange(lo,hi));
}
float2 proofAbs(float2 a) {
    return float2((a.x<=0.0 && a.y>=0.0)?0.0:min(abs(a.x),abs(a.y)),max(abs(a.x),abs(a.y)));
}
float2 proofLength(float2 x,float2 y,float2 z) {
    x=proofAbs(x);y=proofAbs(y);z=proofAbs(z);
    float2 q=proofAdd(proofAdd(proofAdd(float2(0.0,0.0),proofMul(x,x)),proofMul(y,y)),proofMul(z,z));
    precise float lo=sqrt(max(0.0,q.x)),hi=sqrt(max(0.0,q.y));
    // The binary32 square-root instruction permits one ULP.
    return proofRange(proofOut(lo,false),proofOut(hi,true));
}
float2 proofRayAxis(float o,float d,float2 t) { return proofAdd(proofPoint(o),proofMul(proofPoint(d),t)); }
float2 proofPotential(float2 px,float2 py,float2 pz,float2 cx,float2 cy,float2 cz,float core,float strength) {
    float2 d=proofLength(proofSub(px,cx),proofSub(py,cy),proofSub(pz,cz)),r=proofPoint(core);
    return proofMul(proofPoint(strength),proofPositiveDivide(r,max(r,d)));
}
float proofFade(float x) {
    precise float t=x*x*x*(x*(x*6.0-15.0)+10.0);
    return t;
}
float proofBlend(float a,float b,float t) {
    precise float v=a+(b-a)*t;
    return v;
}
float2 proofNoiseCell(float3 lo,float3 hi,float3 cell,uint seed) {
    precise float3 flo=lo-cell,fhi=hi-cell;
    float2 fx=float2(proofFade(flo.x),proofFade(fhi.x));
    float2 fy=float2(proofFade(flo.y),proofFade(fhi.y));
    float2 fz=float2(proofFade(flo.z),proofFade(fhi.z));
    float samples[8];
    [unroll] for(uint i=0;i<8;++i)
        samples[i]=cornerNoise(int3(cell)+int3(i&1u,(i>>1u)&1u,i>>2u),seed);
    float low=1.0,high=0.0;
    [unroll] for(uint j=0;j<8;++j){
        float u=fx[j&1u],v=fy[(j>>1u)&1u],w=fz[j>>2u];
        float a=proofBlend(samples[0],samples[1],u),b=proofBlend(samples[2],samples[3],u);
        float c=proofBlend(samples[4],samples[5],u),d=proofBlend(samples[6],samples[7],u);
        float value=proofBlend(proofBlend(a,b,v),proofBlend(c,d,v),w);
        low=min(value,low);high=max(value,high);
    }
    return float2(low,high);
}
float2 proofNoise(float2 x,float2 y,float2 z,float frequency,uint seed,inout uint allowance) {
    x=proofMul(x,proofPoint(frequency));
    y=proofMul(y,proofPoint(frequency));
    z=proofMul(z,proofPoint(frequency));
    precise float3 lo=float3(x.x,y.x,z.x),hi=float3(x.y,y.y,z.y);
    const float guard=6.103515625e-5; // 2^-14 bounds fraction/fade/lerp rounding here.
    if(!all(isfinite(lo)) || !all(isfinite(hi)) || any(abs(lo)>=4194304.0) || any(abs(hi)>=4194304.0))
        return float2(-ANALYTIC_INFINITY,ANALYTIC_INFINITY);
    precise float3 first=floor(lo),last=floor(hi);
    if(any(last-first>1.0))return float2(-1.0-guard,1.0+guard);
    uint3 sizes=uint3(last-first+1.0);
    uint count=sizes.x*sizes.y*sizes.z;
    if(count>allowance)return float2(-1.0-guard,1.0+guard);
    allowance-=count;
    precise float2 range=float2(1.0,0.0);
    [loop] for(uint j=0;j<8u;++j){
        float3 cell=first+float3(j&1u,(j>>1u)&1u,j>>2u);
        if(any(cell>last))continue;
        float2 sampleRange=proofNoiseCell(max(lo,cell),min(hi,cell+1.0),cell,seed);
        range=float2(min(range.x,sampleRange.x),max(range.y,sampleRange.y));
    }
    precise float retLo=2.0*range.x-1.0-guard,retHi=2.0*range.y-1.0+guard;
    return proofRange(retLo,retHi);
}
float2 proofDisplaced(float2 px,float2 py,float2 pz,float3 halfSize,float amplitude,float frequency,uint seed,inout uint allowance) {
    float2 x=proofSub(proofAbs(px),proofPoint(halfSize.x)),y=proofSub(proofAbs(py),proofPoint(halfSize.y));
    float2 z=proofSub(proofAbs(pz),proofPoint(halfSize.z));
    float2 box=proofAdd(proofLength(max(0.0,x),max(0.0,y),max(0.0,z)),min(0.0,max(max(x,y),z)));
    return proofAdd(box,proofMul(proofPoint(amplitude),proofNoise(px,py,pz,frequency,seed,allowance)));
}
