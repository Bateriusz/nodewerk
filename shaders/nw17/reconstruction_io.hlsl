// Transfers are at native per-pass extents. Neither shader resamples: only the
// optional vendor evaluation creates pixels of the target-resolution HDR image.
#define IO_ROOT "RootConstants(num32BitConstants=5,b0),DescriptorTable(UAV(u0,numDescriptors=8))"
cbuffer Transfer : register(b0) { uint width, height, tone; float exposure, gammaValue; }
RWByteAddressBuffer composited : register(u0);
RWByteAddressBuffer guides : register(u1);
RWTexture2D<float4> hdrInput : register(u2);
RWTexture2D<float> depthInput : register(u3);
RWTexture2D<float2> motionInput : register(u4);
RWTexture2D<float4> vendorOutput : register(u5);
RWByteAddressBuffer displayImage : register(u6);
RWTexture2D<float> biasInput : register(u7);
[RootSignature(IO_ROOT)]
[numthreads(8,8,1)]
void DlssInputs(uint3 p:SV_DispatchThreadID) {
    if(p.x>=width||p.y>=height)return;
    const uint address=(p.x+p.y*width)*16;
    float4 guide=asfloat(guides.Load4(address));
    float3 color=asfloat(composited.Load3(address));
    // The pinned SDK uses FP16 HDR surfaces. Flag any value that cannot be
    // represented before texture conversion; input pass receives the output
    // receipt byte offset in the otherwise unused third constant.
    if(any(!isfinite(color))||any(abs(color)>65504.0)){
        displayImage.InterlockedOr(tone,1u);
        color=0;
    }
    hdrInput[p.xy]=float4(color,1);
    depthInput[p.xy]=guide.x;
    biasInput[p.xy]=saturate(guide.w);
    motionInput[p.xy]=guide.yz/float2(width,height); // unjittered current -> previous UV
}
[RootSignature(IO_ROOT)]
[numthreads(8,8,1)]
void DlssOutput(uint3 p:SV_DispatchThreadID) {
    if(p.x>=width||p.y>=height)return;
    // A conspicuous display failure, plus a readback-only impossible alpha.
    // Never pass a stale surface if the driver's asynchronous callback lags.
    const float sentinel=-65504.0;
    if(tone==2u){
        vendorOutput[p.xy]=float4(sentinel,sentinel,sentinel,1);
        if(p.x==0 && p.y==0)displayImage.Store2(width*height*16,uint2(0,0));
        return;
    }
    float3 c=vendorOutput[p.xy].rgb;
    const uint receipt=width*height*16;
    const uint inputFailed=displayImage.Load(receipt);
    if(inputFailed!=0u||all(c==sentinel)||any(!isfinite(c))){
        displayImage.Store4((p.x+p.y*width)*16,asuint(float4(1,0,1,-1)));
        if(inputFailed==0u)displayImage.InterlockedOr(receipt+4u,1u);
        return;
    }
    if(tone!=0){c=max(c,0)*exposure;c=pow(c/(1+c),1.0/gammaValue);}
    displayImage.Store4((p.x+p.y*width)*16,asuint(float4(c,1)));
}
