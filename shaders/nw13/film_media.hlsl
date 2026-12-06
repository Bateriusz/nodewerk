// Ordinary primary-ray volume shading, sampled before the film tile bloom.
// The existing scene SRV owns immutable NFM1 records. Nothing is allocated
// by the runtime for volumes; absent opt-in this source is not emitted.
struct MediaVolume {
    float3 center, axis;
    float inner, outer, height, density, absorption;
    float3 emission;
    float frequency, strength;
    float3 advection;
    uint seed;
};

MediaVolume mediaAt(uint p) {
    MediaVolume v;
    v.center=vectorAt(p);v.axis=vectorAt(p+12);
    float4 a=asfloat(word4(p+24));
    v.inner=a.x;v.outer=a.y;v.height=a.z;v.density=a.w;
    v.absorption=asfloat(word(p+40));v.emission=vectorAt(p+44);
    v.frequency=asfloat(word(p+56));v.strength=asfloat(word(p+60));
    v.advection=vectorAt(p+64);v.seed=word(p+76);
    return v;
}

float2 mediaCylinder(float3 p,float3 d,float radius,float2 span) {
    float speed=length(d);
    if(speed==0) return length(p)<radius ? span : span.xx;
    float3 direction=d/speed;
    float along=dot(p,direction);
    float radial=length(p-along*direction);
    if(radial>=radius) return span.xx;
    float delta=sqrt((radius-radial)*(radius+radial));
    return float2(max(span.x,(-along-delta)/speed),min(span.y,(-along+delta)/speed));
}

float4 mediaIntervals(MediaVolume v,float3 origin,float3 ray,float begin,float end) {
    float emptyEnd=end;
    float3 q=origin-v.center;
    float h=dot(q,v.axis),speed=dot(ray,v.axis);
    if(speed==0) {
        if(abs(h)>=v.height) return emptyEnd.xxxx;
    } else {
        float a=(-v.height-h)/speed,b=(v.height-h)/speed;
        begin=max(begin,min(a,b));end=min(end,max(a,b));
        if(begin>=end) return emptyEnd.xxxx;
    }
    float3 p=cross(q,v.axis),d=cross(ray,v.axis);
    float2 outer=mediaCylinder(p,d,v.outer,float2(begin,end));
    if(outer.x>=outer.y) return emptyEnd.xxxx;
    if(v.inner==0) return float4(outer,emptyEnd,emptyEnd);
    float2 inner=mediaCylinder(p,d,v.inner,outer);
    return inner.x<inner.y ? float4(outer.x,inner.x,inner.y,outer.y)
                           : float4(outer,emptyEnd,emptyEnd);
}

bool mediaActiveAt(float4 span,float cursor) {
    return (cursor>=span.x && cursor<span.y) || (cursor>=span.z && cursor<span.w);
}

float mediaBoundary(float4 span,float cursor,float end) {
    if(span.x>cursor && span.x<span.y) end=min(end,span.x);
    if(span.y>cursor && span.x<span.y) end=min(end,span.y);
    if(span.z>cursor && span.z<span.w) end=min(end,span.z);
    if(span.w>cursor && span.z<span.w) end=min(end,span.w);
    return end;
}

// A rounded binary32 significand with an independent binary exponent. All
// floating multiplies below have normal-size operands; the middle of the
// transport never has to store a subnormal source or transmittance.
struct MediaWide { float m; int e; };
MediaWide mediaWideZero() { MediaWide z={0,0}; return z; }
MediaWide mediaWideFromFloat(float x) {
    uint bits=asuint(x), exponent=(bits>>23)&255u;
    if(exponent==0u) return mediaWideZero();
    MediaWide result={asfloat((bits&0x807fffffu)|0x3f800000u),int(exponent)-127};
    return result;
}
MediaWide mediaWideProduct(MediaWide a,MediaWide b) {
    precise float product=a.m*b.m;
    MediaWide w=mediaWideFromFloat(product);
    w.e+=a.e+b.e;
    return w;
}
MediaWide mediaWideAdd(MediaWide a,MediaWide b) {
    if(a.m==0) return b;
    if(b.m==0) return a;
    if(a.e<b.e) { MediaWide tmp=a; a=b; b=tmp; }
    int delta=b.e-a.e;
    // The below-side spacing at an exact power of two is half the normal
    // above-side ULP. Include the -25 alignment case for signed cancellation.
    if(delta < -25) return a;
    precise float aligned=b.m*asfloat(uint(max(-25,delta)+127)<<23);
    precise float sum=a.m+aligned;
    MediaWide w=mediaWideFromFloat(sum);
    w.e+=a.e;
    return w;
}
float mediaWideNarrow(MediaWide w) {
    uint bits=asuint(w.m);
    // At the exact halfway value the even rounded result is FLT_MIN.
    if(w.e==-127 && (bits&0x7fffffffu)==0x3fffffffu)
        return asfloat((bits&0x80000000u)|0x00800000u);
    if(w.m==0 || w.e < -126) return 0;
    // An exponent above 127 is unreachable under admitted source bounds.
    if(w.e>127) return asfloat((bits&0x80000000u)|0x7f7fffffu);
    return asfloat((bits&0x807fffffu)|(uint(clamp(w.e+127,1,254))<<23));
}
MediaWide mediaTransmission(float tau) {
    if(tau==0) { MediaWide one={1,0}; return one; }
    if(tau>=256) return mediaWideZero();
    // Speculative execution is also safe: the integer exponent is bounded.
    precise float log2Transmit=-min(tau,256)*asfloat(0x3fb8aa3bu);
    float integer=floor(log2Transmit);
    precise float fraction=log2Transmit-integer;
    MediaWide w=mediaWideFromFloat(exp2(fraction));
    w.e+=int(integer);
    return w;
}

struct MediaWideRGB { MediaWide channel[3]; };
MediaWideRGB mediaWideRGB(float3 rgb) {
    MediaWideRGB v;
    [unroll] for(uint c=0;c<3u;++c) v.channel[c]=mediaWideFromFloat(rgb[c]);
    return v;
}
MediaWideRGB mediaWideSumRGB(MediaWideRGB a,MediaWideRGB b) {
    MediaWideRGB total;
    [unroll] for(uint c=0;c<3u;++c) total.channel[c]=mediaWideAdd(a.channel[c],b.channel[c]);
    return total;
}
// Two 32-bit words, low first. This comparison does not request optional
// GPU Int64ShaderOps. Product N*(2^24+/-1) is an exact shift +/- N.
bool mediaWordsLess(uint2 a,uint2 b) {
    return a.y<b.y || (a.y==b.y && a.x<b.x);
}
uint mediaMeanClass(MediaWide w,uint count) {
    uint bits=asuint(w.m);
    if((bits&0x7fffffffu)==0u || w.e < -127) return 0u;
    int shift=w.e+127;
    if(shift>=34) return 2u;  // scaled >= 2^57, above both midpoints.
    uint m=(bits&0x007fffffu)|0x00800000u;
    // Mask shift operands even on an inactive path: never emit shift by 32.
    uint2 scaled=shift>=32 ? uint2(0,m<<(shift&31)) :
                 uint2(m<<(shift&31),shift ? m>>((32-shift)&31) : 0u);
    uint midLo=count<<24,midHi=count>>8;
    uint2 lower=uint2(midLo-count,midHi-uint(midLo<count));
    uint upperLo=midLo+count;
    uint2 upper=uint2(upperLo,midHi+uint(upperLo<midLo));
    if(mediaWordsLess(scaled,lower)) return 0u;
    return mediaWordsLess(upper,scaled) ? 2u : 1u;
}
float3 mediaMeanRGB(MediaWideRGB total,uint count) {
    float3 rgb;
    [unroll] for(uint c=0;c<3u;++c) {
        MediaWide w=total.channel[c];
        uint band=count==1u ? 2u : mediaMeanClass(w,count);
        float minimum=asfloat((asuint(w.m)&0x80000000u)|0x00800000u);
        if(count==1u) rgb[c]=mediaWideNarrow(w);
        else if(band<2u) rgb[c]=band==1u ? minimum : 0.0;
        else {
            // Precise arithmetic on a normal significand. The exact integer
            // band decides normal/zero independently of division accuracy.
            precise float quotient=w.m/float(count);
            MediaWide normalized=mediaWideFromFloat(quotient);
            normalized.e+=w.e;
            float rounded=mediaWideNarrow(normalized);
            rgb[c]=rounded==0.0 ? minimum : rounded;
        }
    }
    return rgb;
}

float mediaDensityShape(MediaVolume v,float3 position,float seconds) {
    float3 p=position-v.center;
    float h=dot(p,v.axis),r=length(cross(p,v.axis));
    if(r<v.inner || r>=v.outer || abs(h)>=v.height) return 0;
    float u=saturate((r-v.inner)/(v.outer-v.inner));
    float edge=v.inner>0 ? 4*u*(1-u) : 1-u*u;
    float z=h/v.height;
    float density=max(0,edge-z*z);
    if(density>0 && v.strength>0) {
        float3 q=v.frequency*(p-seconds*v.advection);
        float n=.73*noise3(q,v.seed)+.27*noise3(2*q,v.seed^0x7f4a7c15u);
        density*=1-v.strength*(1-n);
    }
    return saturate(density);
}

MediaWideRGB mediaComposite(float3 origin,float3 ray,float begin,float end,uint action,float3 background) {
    if(begin>=end || word(4)!=4u) return mediaWideRGB(background);
    uint tail=word(112)+4u*word(116);
    // Independently validated NFS1 data must agree with this shader's static
    // loop and storage envelope before per-record reads.
    if(word(tail)!=0x314d464eu || word(tail+4)!=MEDIA_COUNT || word(tail+20)!=MEDIA_MAX_CELLS ||
       asfloat(word(tail+12))!=TRACE_LIMIT || word(tail+16)!=FILM_DURATION_TICKS) return mediaWideRGB(background);
    float step=asfloat(word(tail+8)),seconds=float(min(action,word(tail+16)))*(1.0/48000.0);
    uint base=tail+24u;
    float4 spans[MEDIA_COUNT];
    bool occupied=false;
    [loop] for(uint i=0;i<MEDIA_COUNT;++i) {
        float4 span=mediaIntervals(mediaAt(base+80u*i),origin,ray,begin,end);
        spans[i]=span;
        occupied=occupied || span.x<span.y || span.z<span.w;
    }
    if(!occupied) return mediaWideRGB(background);
    float cursor=begin;
    MediaWide depth=mediaWideZero();
    MediaWideRGB radiance=mediaWideRGB(0);
    uint remaining=MEDIA_MAX_CELLS;
    // At most four endpoints per finite annulus, plus the ray end. Empty
    // spans are skipped directly, including the annular hole: no density work.
    [loop] for(uint segment=0;segment<=4u*MEDIA_COUNT && cursor<end;++segment) {
        float edge=end;
        bool active=false;
        [loop] for(uint i=0;i<MEDIA_COUNT;++i) {
            edge=mediaBoundary(spans[i],cursor,edge);
            active=active || mediaActiveAt(spans[i],cursor);
        }
        if(!active) {cursor=edge;continue;}
        float len=edge-cursor;
        uint cells=max(1u,uint(ceil(len/step)));
        // A forged mismatch or a future unsupported numeric expansion cannot
        // cause an unbounded loop or a silently lower sample count.
        if(cells>remaining) return mediaWideRGB(background);
        remaining-=cells;
        float dt=len/float(cells);
        [loop] for(uint j=0;j<cells;++j) {
            float t=cursor+(float(j)+.5)*dt;
            float3 p=origin+t*ray;
            MediaWide extinction=mediaWideZero();
            MediaWide emission[3];
            [unroll] for(uint channel=0;channel<3u;++channel) emission[channel]=mediaWideZero();
            [loop] for(uint i=0;i<MEDIA_COUNT;++i) {
                if(!mediaActiveAt(spans[i],cursor)) continue;
                MediaVolume v=mediaAt(base+80u*i);
                MediaWide d=mediaWideProduct(mediaWideFromFloat(v.density),
                                             mediaWideFromFloat(mediaDensityShape(v,p,seconds)));
                extinction=mediaWideAdd(extinction,mediaWideProduct(d,mediaWideFromFloat(v.absorption)));
                [unroll] for(uint channel=0;channel<3u;++channel)
                    emission[channel]=mediaWideAdd(emission[channel],mediaWideProduct(d,mediaWideFromFloat(v.emission[channel])));
            }
            MediaWide length=mediaWideFromFloat(dt);
            MediaWide cellDepth=mediaWideProduct(extinction,length);
            float optical=mediaWideNarrow(cellDepth),tau=mediaWideNarrow(depth);
            // Constant coefficients integrated analytically within the cell.
            // At small depth use the stable series; otherwise its positive
            // reciprocal is still normal under the admitted optical bound.
            precise float weight=optical<.01 ? 1-optical*(.5-optical/6) : (1-exp(-optical))/max(optical,.01);
            MediaWide path=mediaWideProduct(length,mediaWideFromFloat(weight));
            // One attenuation evaluation per cell, not one per channel.
            MediaWide transport=mediaWideProduct(path,mediaTransmission(tau));
            [unroll] for(uint channel=0;channel<3u;++channel)
                radiance.channel[channel]=mediaWideAdd(radiance.channel[channel],mediaWideProduct(transport,emission[channel]));
            depth=mediaWideAdd(depth,cellDepth);
            // The unattenuated whole-ray source/background upper bound and
            // exp(-256) put the entire tail below 2^-244 linear RGB.
            if(mediaWideNarrow(depth)>=256) return radiance;
        }
        cursor=edge;
    }
    MediaWide transmission=mediaTransmission(mediaWideNarrow(depth));
    [unroll] for(uint channel=0;channel<3u;++channel)
        radiance.channel[channel]=mediaWideAdd(radiance.channel[channel],mediaWideProduct(mediaWideFromFloat(background[channel]),transmission));
    return radiance;
}
