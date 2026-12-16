cbuffer Parameters : register(b0) { uint presentationTick; };
RWByteAddressBuffer outputImage : register(u0);
ByteAddressBuffer sourceGlare : register(t0);
RWByteAddressBuffer preparedScene : register(u1);

static const uint workWidth=512u,workHeight=256u;
static const uint frameBytes=4u*FRAME_WIDTH*FRAME_HEIGHT;
static const uint workBytes=4u*workWidth*workHeight;
static const uint slotA=frameBytes,slotB=frameBytes+workBytes;
static const int2 frameExtent=int2(FRAME_WIDTH,FRAME_HEIGHT);
static const int2 workExtent=int2(workWidth,workHeight);
static const int2 apertureExtent=int2(min(FRAME_WIDTH,2u*FRAME_HEIGHT),min(FRAME_HEIGHT,FRAME_WIDTH/2u));
static const int2 apertureOrigin=(frameExtent-apertureExtent)/2;
static const float downsampleWeights[3]={5.0/16.0,6.0/16.0,5.0/16.0};
static const float blurWeights[9]={0.04,0.08,0.12,0.16,0.2,0.16,0.12,0.08,0.04};

bool glareActive(){return presentationTick>=sourceGlare.Load(20u) && presentationTick<sourceGlare.Load(24u);}
float3 glareRGB(uint value){return float3(value&255u,(value>>8u)&255u,(value>>16u)&255u)/255.0;}
uint glareBytes(float3 value){
    precise float3 rounded=saturate(value)*255.0+0.5;
    uint3 color=uint3(floor(rounded));
    return color.x|(color.y<<8u)|(color.z<<16u)|0xff000000u;
}
float3 glareValue(uint base,int2 extent,int2 pixel){
    return glareRGB(preparedScene.Load(base+4u*uint(pixel.x+extent.x*pixel.y)));
}
float3 glareBilinear(uint base,int2 extent,float2 position,int2 low,int2 high){
    float2 inside=clamp(position,float2(low),float2(high));
    int2 a=int2(floor(inside)), b=min(high,a+1);
    float2 f=frac(inside);
    return lerp(lerp(glareValue(base,extent,a),glareValue(base,extent,int2(b.x,a.y)),f.x),
                lerp(glareValue(base,extent,int2(a.x,b.y)),glareValue(base,extent,b),f.x),f.y);
}

[numthreads(8,8,1)]
void FilmGlareGrab(uint3 id:SV_DispatchThreadID){
    if(!glareActive() || any(id.xy>=uint2(frameExtent)))return;
    uint i=id.x+FRAME_WIDTH*id.y;
    precise float3 color=asfloat(outputImage.Load3(16u*i));
    preparedScene.Store(4u*i,glareBytes(color));
}

[numthreads(8,8,1)]
void FilmGlareDownsample(uint3 id:SV_DispatchThreadID){
    if(!glareActive() || any(id.xy>=uint2(workExtent)))return;
    precise float2 pixel=float2(apertureOrigin)+(float2(id.xy)+0.5)*float2(apertureExtent)/float2(workExtent)-0.5;
    precise float3 result=0;
    [unroll] for(int y=0;y<3;++y) [unroll] for(int x=0;x<3;++x){
        float2 at=pixel+(float2(x,y)-1.0)*1.2;
        result+=glareBilinear(0u,frameExtent,at,apertureOrigin,apertureOrigin+apertureExtent-1)
                *(downsampleWeights[x]*downsampleWeights[y]);
    }
    preparedScene.Store(slotA+4u*(id.x+workWidth*id.y),glareBytes(result));
}

[numthreads(8,8,1)]
void FilmGlareThreshold(uint3 id:SV_DispatchThreadID){
    if(!glareActive() || any(id.xy>=uint2(workExtent)))return;
    float threshold=float(sourceGlare.Load(28u))/255.0;
    float3 color=glareValue(slotA,workExtent,int2(id.xy));
    precise float3 shifted=color-threshold;
    precise float gray=((shifted.x+shifted.y)+shifted.z)/(3.0*(1.0-threshold));
    preparedScene.Store(slotB+4u*(id.x+workWidth*id.y),glareBytes(gray));
}

void glareBlur(uint2 pixel,bool vertical,uint roundIndex){
    if(!glareActive() || any(pixel>=uint2(workExtent)))return;
    float radius=asfloat(sourceGlare.Load(40u+4u*roundIndex));
    float gain=vertical?asfloat(sourceGlare.Load(48u+4u*roundIndex)):1.0;
    float2 gap=vertical?float2(0.0,2.0*radius*workHeight):float2(radius*workWidth,0.0);
    uint readSlot=vertical?slotA:slotB, writeSlot=vertical?slotB:slotA;
    precise float3 result=0;
    [unroll] for(int i=0;i<9;++i){
        float2 at=float2(pixel)+float(i-4)*gap;
        result+=glareBilinear(readSlot,workExtent,at,int2(0,0),workExtent-1)*(blurWeights[i]*gain);
    }
    preparedScene.Store(writeSlot+4u*(pixel.x+workWidth*pixel.y),glareBytes(result));
}

[numthreads(8,8,1)]
void FilmGlareX0(uint3 id:SV_DispatchThreadID){glareBlur(id.xy,false,0u);}
[numthreads(8,8,1)]
void FilmGlareY0(uint3 id:SV_DispatchThreadID){glareBlur(id.xy,true,0u);}
[numthreads(8,8,1)]
void FilmGlareX1(uint3 id:SV_DispatchThreadID){glareBlur(id.xy,false,1u);}
[numthreads(8,8,1)]
void FilmGlareY1(uint3 id:SV_DispatchThreadID){glareBlur(id.xy,true,1u);}

[numthreads(8,8,1)]
void FilmGlareComposite(uint3 id:SV_DispatchThreadID){
    int2 local=int2(id.xy)-apertureOrigin;
    if(!glareActive() || any(local<0) || any(local>=apertureExtent))return;
    float2 at=(float2(local)+0.5)*float2(workExtent)/float2(apertureExtent)-0.5;
    precise float3 glow=glareBilinear(slotB,workExtent,at,int2(0,0),workExtent-1)*glareRGB(sourceGlare.Load(32u));
    precise float3 color=glareValue(0u,frameExtent,int2(id.xy));
    precise float smoothness=asfloat(sourceGlare.Load(56u));
    precise float3 display=(glow+color)-smoothness*(glow*color);
    outputImage.Store4(16u*(id.x+FRAME_WIDTH*id.y),asuint(float4(glareRGB(glareBytes(display)),1.0)));
}
