// Bounded modern UV color field; no historical bitmap pixel claim.
precise float unlitDot(float3 a,float3 b){return (a.x*b.x+a.y*b.y)+a.z*b.z;}
float unlitCorner(int2 coordinate,uint period,uint seed){
    uint2 p=uint2(coordinate)&(period-1u);
    return mixBits((p.x*0x9e3779b9u)^(p.y*0x85ebca6bu)^seed)*(1.0/4294967296.0);
}
float unlitNoise(float2 uv,uint period,uint seed){
    precise float2 p=frac(uv)*float(period);
    int2 cell=int2(floor(p));
    precise float2 f=p-float2(cell);
    precise float2 weight=(f*f*f)*(f*(f*6.0-15.0)+10.0);
    precise float a=unlitCorner(cell,period,seed),b=unlitCorner(cell+int2(1,0),period,seed);
    precise float c=unlitCorner(cell+int2(0,1),period,seed),d=unlitCorner(cell+int2(1,1),period,seed);
    precise float lo=a+(b-a)*weight.x,hi=c+(d-c)*weight.x;
    return lo+(hi-lo)*weight.y;
}
float3 unlitTexture(float2 uv,uint seed,uint frequency,uint octaves,float persistence,
                    float amplitude,float contrast,float3 low,float3 high){
    precise float sum=0.0,total=0.0,weight=1.0;
    [loop] for(uint j=0u;j<octaves;++j){
        sum+=unlitNoise(uv,frequency<<j,seed)*weight;
        total+=weight;weight*=persistence;
    }
    precise float amount=saturate(0.5+contrast*(sum/total-0.5));
    return saturate(amplitude*(low+(high-low)*amount));
}
float2 unlitBoxUV(float3 p,float3 halfSize,float units,bool wraparound){
    precise float3 negative=abs(p+halfSize),positive=abs(p-halfSize);
    uint face=0u;float best=negative.x;
    if(positive.x<best){best=positive.x;face=1u;}
    if(negative.y<best){best=negative.y;face=2u;}
    if(positive.y<best){best=positive.y;face=3u;}
    if(negative.z<best){best=negative.z;face=4u;}
    if(positive.z<best){face=5u;}
    precise float3 q=p*units,h=halfSize*units;
    precise float2 uv=0;
    if(face==0u)uv=float2(h.z-q.z,h.y-q.y);
    if(face==1u)uv=float2(h.z+q.z,h.y-q.y);
    if(face==2u)uv=float2(h.x+q.x,h.z+q.z);
    if(face==3u)uv=float2(h.x+q.x,h.z-q.z);
    if(face==4u)uv=float2(h.x+q.x,h.y-q.y);
    if(face==5u)uv=float2(h.x-q.x,h.y-q.y);
    if(wraparound){
        if(face==1u)uv.x+=2.0*h.z+2.0*h.x;
        if(face==4u)uv.x+=2.0*h.z;
        if(face==5u)uv.x+=4.0*h.z+2.0*h.x;
    }
    return uv;
}
