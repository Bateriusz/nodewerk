#ifndef NW13_FILM_CAMERA_BANK_HLSL
#define NW13_FILM_CAMERA_BANK_HLSL

// Opt-in helper for a positively admitted, particle-free prepared Common film.
// Assumes canonical Q24 keys, strictly increasing ticks and no half-turn tie.
// The caller selects the incoming shot and its local presentation clock.
uint bankSegmentPhase(uint tick, uint firstTick, uint lastTick, uint firstPhase, uint lastPhase) {
    if (tick <= firstTick) return firstPhase;
    if (tick >= lastTick) return lastPhase;
    uint residue = (lastPhase - firstPhase) & 0x00ffffffu;
    int delta = int(residue) - (residue >= 0x00800000u ? 0x01000000 : 0);
    precise float alpha = min(1.0, float(tick - firstTick) / float(lastTick - firstTick));
    precise float step = float(delta) * alpha;
    return (firstPhase + asuint(int(round(step)))) & 0x00ffffffu;
}

float2 bankSinCos(uint phase) {
    uint quadrant = phase >> 22u;
    int local = int(phase & 0x003fffffu);
    if (local > 0x00200000) {
        local -= 0x00400000;
        quadrant = (quadrant + 1u) & 3u;
    }
    // Binary32 constants and ordered Horner steps match the nominal CPU model.
    precise float x = float(local) * asfloat(0x34c90fdbu);
    precise float z = x * x;
    precise float sinTail = asfloat(0xb9500d01u) + z * asfloat(0x3638ef1du);
    sinTail = asfloat(0x3c088889u) + z * sinTail;
    sinTail = asfloat(0xbe2aaaabu) + z * sinTail;
    precise float cosTail = asfloat(0xbab60b61u) + z * asfloat(0x37d00d01u);
    cosTail = asfloat(0x3d2aaaabu) + z * cosTail;
    cosTail = asfloat(0xbf000000u) + z * cosTail;
    precise float sine = x * (1.0 + z * sinTail);
    precise float cosine = 1.0 + z * cosTail;
    if (quadrant == 0u) return float2(sine, cosine);
    if (quadrant == 1u) return float2(cosine, -sine);
    if (quadrant == 2u) return float2(-sine, -cosine);
    return float2(-cosine, sine);
}

float3 bankCross(float3 left, float3 right) {
    precise float3 crossValue = left.yzx * right.zxy - left.zxy * right.yzx;
    return crossValue;
}

float3 bankUnit(float3 value) {
    precise float lengthSq = (value.x * value.x + value.y * value.y) + value.z * value.z;
    precise float3 unit = value * rsqrt(lengthSq);
    return unit;
}

// Every shot in an opted-in child uses this one path at every phase, including
// zero (explicit or untracked). The consumer still rebuilds its primary frame
// from the stored up vector. A positive normalization is not a quality proof.
float3 bankPreparedUp(float3 eye, float3 target, float3 referenceUp, uint phase) {
    precise float3 forward = bankUnit(target - eye);
    precise float3 right = bankUnit(bankCross(forward, referenceUp));
    precise float3 up = bankUnit(bankCross(right, forward));
    precise float2 sineCosine = bankSinCos(phase);
    precise float3 banked = sineCosine.y * up + sineCosine.x * right;
    return banked;
}

#endif
