// Opt-in media postprocess. Classify the actual binary32 bits after each
// precise scalar operation. A permitted hardware FTZ and a device preserving
// denormals both produce canonical positive zero for below-normal values.
float mediaOpticalValue(float value) {
    return (asuint(value)&0x7f800000u) ? value : 0.0;
}
float3 mediaOpticalValue3(float3 v) {
    return float3(mediaOpticalValue(v.r),mediaOpticalValue(v.g),mediaOpticalValue(v.b));
}

#if MEDIA_OPTICAL_BLOOM
precise float3 mediaAddBloom(float3 sum,float3 value) {
    value=mediaOpticalValue3(value);
    precise float r=mediaOpticalValue(value.r*MEDIA_LUMA_R);
    precise float g=mediaOpticalValue(value.g*MEDIA_LUMA_G);
    precise float b=mediaOpticalValue(value.b*MEDIA_LUMA_B);
    precise float rg=mediaOpticalValue(r+g);
    precise float luma=mediaOpticalValue(rg+b);
    // Clamp first: a large positive threshold cannot create a negative overflow.
    precise float weight=mediaOpticalValue(max(luma,BLOOM_THRESHOLD)-BLOOM_THRESHOLD);
    precise float3 tap=mediaOpticalValue3(value*weight);
    return mediaOpticalValue3(sum+tap);
}
precise float mediaBloomCorrection(float sum,uint count,float gain) {
    const float cutoff=float(count)*asfloat(0x00800000u);
    if(abs(gain)<=1.0 || abs(sum)<cutoff) {
        // For a large gain this clamp keeps the product below ~4*count,
        // even speculatively. For a small gain the original sum is safe.
        precise float input=abs(gain)<=1.0 ? sum : clamp(sum,-cutoff,cutoff);
        precise float product=mediaOpticalValue(input*gain);
        return mediaWideMean(mediaWideFromFloat(product),count);
    }
    precise float mean=mediaWideMean(mediaWideFromFloat(sum),count);
    return mediaOpticalValue(mean*gain);
}
precise float mediaBloomCombine(float base,float sum,uint count) {
    precise float correction=mediaBloomCorrection(sum,count,BLOOM_GAIN);
    return mediaOpticalValue(mediaOpticalValue(base)+correction);
}
#endif

#if TONEMAP_ENABLED
precise float mediaOpticalTone(float linearColor) {
    precise float positive=max(0.0,mediaOpticalValue(linearColor));
    precise float exposed=mediaOpticalValue(positive*EXPOSURE);
    precise float denominator=mediaOpticalValue(1.0+exposed);
    precise float mapped=mediaOpticalValue(exposed/denominator);
    precise float inverseGamma=mediaOpticalValue(1.0/GAMMA);
    // Keep even speculative log2 finite; a canonical zero is returned directly.
    precise float logarithm=mediaOpticalValue(log2(max(mapped,asfloat(0x00800000u))));
    precise float power=mediaOpticalValue(logarithm*inverseGamma);
    precise float encoded=mediaOpticalValue(exp2(power));
    return mapped==0.0 ? 0.0 : encoded;
}
#endif
