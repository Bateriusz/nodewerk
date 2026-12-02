// Scratch follows the ordinary prepared camera/object/BVH records.
// 12-byte view-space normal + 4-byte AO per full pixel; two half-size masks.
#define SW ((FRAME_WIDTH+1)/2)
#define SH ((FRAME_HEIGHT+1)/2)
#define FULL_PIXELS (FRAME_WIDTH*FRAME_HEIGHT)
#define HALF_PIXELS (SW*SH)
uint screenIndex(uint2 p){return p.x+FRAME_WIDTH*p.y;}
uint normalAddress(uint2 p){return preparedStride()+12*screenIndex(p);}
uint aoAddress(uint2 p){return preparedStride()+12*FULL_PIXELS+4*screenIndex(p);}
uint maskAddress(uint2 p,uint bank){return preparedStride()+16*FULL_PIXELS+4*(bank*HALF_PIXELS+p.x+SW*p.y);}
float4 screenRead(uint2 p){return asfloat(outputImage.Load4(16*screenIndex(p)));}
float3 normalRead(uint2 p){return asfloat(preparedScene.Load3(normalAddress(p)));}
float aoRead(uint2 p){return asfloat(preparedScene.Load(aoAddress(p)));}
float maskRead(int2 p,uint bank){
    p=clamp(p,int2(0,0),int2(SW-1,SH-1));
    return asfloat(preparedScene.Load(maskAddress(uint2(p),bank)));
}
float q8(float x){return floor(saturate(x)*255+.5)/255;}
float maskSample(float2 p,uint bank){
    int2 i=int2(floor(p));float2 f=frac(p);
    return lerp(lerp(maskRead(i,bank),maskRead(i+int2(1,0),bank),f.x),
                lerp(maskRead(i+int2(0,1),bank),maskRead(i+1,bank),f.x),f.y);
}
bool inFull(uint2 p){return p.x<FRAME_WIDTH && p.y<FRAME_HEIGHT;}
bool inHalf(uint2 p){return p.x<SW && p.y<SH;}

[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceAO(uint3 pixel:SV_DispatchThreadID){
    uint2 p=pixel.xy;if(!inFull(p))return;
#ifdef SURFACE_AO_DISABLED
    preparedScene.Store(aoAddress(p),asuint(1.0));
#else
    Camera cam=readPreparedCamera(0);
    float z=screenRead(p).w;float3 n=normalRead(p);
    float ao=1;
    if(z<cam.lens.w && dot(n,n)>0){
        float2 tangent=tan(radians(cam.lens.x)*.5)*float2(cam.lens.y,1);
        float2 uv=(float2(p)+.5)/float2(FRAME_WIDTH,FRAME_HEIGHT);
        float3 pos=float3((uv*2-1)*tangent*float2(1,-1),1)*z;
        float radius=max(z,8)*AO_RADIUS/8;
        float3 rv=aoRandom[(p.x%4)+4*(p.y%4)];
        float sum=0;
        [unroll] for(uint j=0;j<AO_SAMPLES;++j){
            float3 d=reflect(rv,aoDirections[j]);
            if(dot(d,n)<0)d=-d;
            float3 s=pos+radius*d;
            if(s.z<=0)continue;
            float2 uv2=(s.xy/(s.z*tangent)*float2(1,-1))*.5+.5;
            float sampleZ=cam.lens.w;
            if(all(uv2>=0)&&all(uv2<1))sampleZ=screenRead(uint2(uv2*float2(FRAME_WIDTH,FRAME_HEIGHT))).w;
            float dz=s.z-sampleZ;
            if(dz>AO_MINIMUM)sum+=saturate(1/(dz*dz)-1/(AO_MAXIMUM*AO_MAXIMUM));
        }
        ao=saturate(1-AO_INTENSITY*sum/AO_SAMPLES);
    }
    preparedScene.Store(aoAddress(p),asuint(ao));
#endif
}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceAOFilter(uint3 pixel:SV_DispatchThreadID){
#ifndef SURFACE_AO_DISABLED
    uint2 p=pixel.xy;if(!inFull(p))return;
    float3 n=normalRead(p);float total=0,weight=0;
    [loop] for(int dy=-3;dy<=3;++dy)[loop] for(int dx=-3;dx<=3;++dx){
        uint2 q=uint2(clamp(int2(p)+int2(dx,dy),int2(0,0),int2(FRAME_WIDTH-1,FRAME_HEIGHT-1)));
        float k=max(0,4-length(float2(dx,dy)))*saturate((dot(n,normalRead(q))-AO_NORMAL_THRESHOLD)/(1-AO_NORMAL_THRESHOLD));
        weight+=k;total+=k*aoRead(q);
    }
    float4 color=screenRead(p);
    color.rgb=lerp(AO_COLOR,color.rgb,weight>0?total/weight:aoRead(p));
    outputImage.Store4(screenIndex(p)*16,asuint(color));
#endif
}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceMask(uint3 pixel:SV_DispatchThreadID){
    uint2 p=pixel.xy;if(!inHalf(p))return;
    float3 rgb=0;
    [unroll] for(uint y=0;y<2;++y)[unroll] for(uint x=0;x<2;++x)
        rgb+=screenRead(min(p*2+uint2(x,y),uint2(FRAME_WIDTH-1,FRAME_HEIGHT-1))).rgb*.25;
    float value=q8(dot(rgb-MASK_HIGHLIGHT,MASK_COLOR)*MASK_AMPLITUDE/3+MASK_BIAS);
    preparedScene.Store(maskAddress(p,0),asuint(value));
}
float scaledRadius(){return BLUR_RADIUS*FRAME_HEIGHT/1080.0;}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceBlurFirst(uint3 pixel:SV_DispatchThreadID){
    uint2 p=pixel.xy;if(!inHalf(p))return;
    float r=min(scaledRadius(),4),sum=0,weight=0;
    [loop] for(int dy=-3;dy<=3;++dy)[loop] for(int dx=-3;dx<=3;++dx){
        float k=max(0,r-length(float2(dx,dy)));
        sum+=k*maskRead(int2(p)+int2(dx,dy),0);weight+=k;
    }
    preparedScene.Store(maskAddress(p,1),asuint(q8(sum/weight*BLUR_AMPLITUDE)));
}
void blurLine(uint2 p,float2 step,uint inputBank,uint outputBank){
    if(!inHalf(p))return;
    if(all(step==0)){preparedScene.Store(maskAddress(p,outputBank),asuint(maskRead(int2(p),inputBank)));return;}
    float sum=0;
    [unroll] for(int i=-4;i<=4;++i)sum+=(5-abs(i))*maskSample(float2(p)+step*i,inputBank);
    preparedScene.Store(maskAddress(p,outputBank),asuint(q8(sum/25)));
}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceBlurX1(uint3 p:SV_DispatchThreadID){blurLine(p.xy,float2(clamp(scaledRadius()-4,0,8)/4,0),1,0);}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceBlurY1(uint3 p:SV_DispatchThreadID){blurLine(p.xy,float2(0,clamp(scaledRadius()-4,0,8)/4),0,1);}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceBlurX2(uint3 p:SV_DispatchThreadID){blurLine(p.xy,float2(clamp(scaledRadius()-12,0,48)/4,0),1,0);}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceBlurY2(uint3 p:SV_DispatchThreadID){blurLine(p.xy,float2(0,clamp(scaledRadius()-12,0,48)/4),0,1);}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceBlurX3(uint3 p:SV_DispatchThreadID){blurLine(p.xy,float2(max(scaledRadius()-60,0)/4,0),1,0);}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceBlurY3(uint3 p:SV_DispatchThreadID){blurLine(p.xy,float2(0,max(scaledRadius()-60,0)/4),0,1);}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmSurfaceComposite(uint3 pixel:SV_DispatchThreadID){
    uint2 p=pixel.xy;if(!inFull(p))return;
    float glow=maskSample((float2(p)+.5)*float2(SW,SH)/float2(FRAME_WIDTH,FRAME_HEIGHT)-.5,1);
    float3 a=screenRead(p).rgb*SCREEN_COLOR,b=glow*SCREEN_BLOOM_COLOR*SCREEN_BLOOM_GAIN;
#ifdef SURFACE_BLOOM_ADD
    outputImage.Store4(screenIndex(p)*16,asuint(float4(saturate(a+b),1)));
#else
    outputImage.Store4(screenIndex(p)*16,asuint(float4(saturate(a+b-a*b),1)));
#endif
}

// PRIMARY BODY
    if(!inFull(pixel.xy))return;
    float3 forward=normalize(cam.target-cam.eye),right=normalize(cross(forward,cam.up));
    float3 up=normalize(cross(right,forward));
    float2 uv=(float2(pixel.xy)+.5)/float2(FRAME_WIDTH,FRAME_HEIGHT);
    float2 q=(uv*2-1)*tan(radians(cam.lens.x)*.5)*float2(cam.lens.y,-1);
    float3 ray=normalize(forward+q.x*right+q.y*up);
    float projection=dot(ray,forward),depth=cam.lens.w;
    Hit hit;float3 color=miss(ray),normal=0;
    if(trace(FILM_OBJECT_ARG cam.eye,ray,cam.lens.z/projection,cam.lens.w/projection,0xffffffffu,stateBase,false,hit)){
        depth=hit.distance*projection;
        color=direct(FILM_OBJECT_ARG hit,ray,t,stateBase);
        normal=float3(dot(hit.normal,right),dot(hit.normal,up),dot(hit.normal,forward));
    }
    outputImage.Store4(screenIndex(pixel.xy)*16,asuint(float4(color,depth)));
    preparedScene.Store3(normalAddress(pixel.xy),asuint(normal));
}
