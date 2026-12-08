// Standalone calibration fixture only. NOT Nodewerk's stock shader, sampler,
// packed ABI, interval certificate, or Stage 2 implementation.
cbuffer Inputs : register(b0) {
    float4 clipAndDistance; // near, far, candidate A and candidate B
    int4 localOffsets;    // two prospective hit coordinates per candidate
};
ByteAddressBuffer chart : register(t0);
RWByteAddressBuffer outputImage : register(u0);

[numthreads(8,8,1)]
void CSMain(uint3 pixel : SV_DispatchThreadID) {
    if (pixel.x >= 1920 || pixel.y >= 1080) return;
    float nearLimit = clipAndDistance.x;
    float farLimit = clipAndDistance.y;
    float da = clipAndDistance.z;
    float db = clipAndDistance.w;
    bool a = da >= nearLimit && da < farLimit;
    bool b = db >= nearLimit && db < farLimit;
    // Candidate A is the lower ID. This is a tiny model, not stock marching.
    bool chooseA = a && (!b || da <= db);
    uint id = chooseA ? 0u : (b ? 1u : 2u);
    uint lane = 0u;
    float3 color = float3(0.1, 0.2, 0.3);
    if (id < 2u) {
        int2 hit = chooseA ? localOffsets.xy : localOffsets.zw;
        uint tap = (uint(hit.x + int(pixel.x)) & 15u) + 16u * (uint(hit.y + int(pixel.y)) & 15u);
        uint word = chart.Load((tap & ~3u) ^ 4u);
        lane = (word >> ((tap & 3u) * 8u)) & 255u;
        float value = float(lane) * (1.0 / 255.0);
        float3 direct = float3(value, value * 0.7, value * 0.4);
        color = direct / (1.0 + direct);
    }
    outputImage.Store4((pixel.x+1920u*pixel.y)*16u, uint4(asuint(color), lane));
}
