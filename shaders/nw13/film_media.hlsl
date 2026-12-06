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

float mediaDensity(MediaVolume v,float3 position,float seconds) {
    float3 p=position-v.center;
    float h=dot(p,v.axis),r=length(cross(p,v.axis));
    if(r<v.inner || r>=v.outer || abs(h)>=v.height) return 0;
    float u=saturate((r-v.inner)/(v.outer-v.inner));
    float edge=v.inner>0 ? 4*u*(1-u) : 1-u*u;
    float z=h/v.height;
    float density=v.density*max(0,edge-z*z);
    if(density>0 && v.strength>0) {
        float3 q=v.frequency*(p-seconds*v.advection);
        float n=.73*noise3(q,v.seed)+.27*noise3(2*q,v.seed^0x7f4a7c15u);
        density*=1-v.strength*(1-n);
    }
    return density;
}

float3 mediaComposite(float3 origin,float3 ray,float begin,float end,uint action,float3 background) {
    if(begin>=end || word(4)!=4u) return background;
    uint tail=word(112)+4u*word(116);
    // Independently validated NFS1 data must agree with this shader's static
    // loop and storage envelope before per-record reads.
    if(word(tail)!=0x314d464eu || word(tail+4)!=MEDIA_COUNT || word(tail+20)!=MEDIA_MAX_CELLS ||
       asfloat(word(tail+12))!=TRACE_LIMIT || word(tail+16)!=FILM_DURATION_TICKS) return background;
    float step=asfloat(word(tail+8)),seconds=float(min(action,word(tail+16)))*(1.0/48000.0);
    uint base=tail+24u;
    float4 spans[MEDIA_COUNT];
    bool occupied=false;
    [loop] for(uint i=0;i<MEDIA_COUNT;++i) {
        float4 span=mediaIntervals(mediaAt(base+80u*i),origin,ray,begin,end);
        spans[i]=span;
        occupied=occupied || span.x<span.y || span.z<span.w;
    }
    if(!occupied) return background;
    float cursor=begin,transmit=1;
    float3 radiance=0;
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
        if(cells>remaining) return background;
        remaining-=cells;
        float dt=len/float(cells);
        [loop] for(uint j=0;j<cells;++j) {
            float t=cursor+(float(j)+.5)*dt;
            float3 p=origin+t*ray;
            float extinction=0;
            float3 emission=0;
            [loop] for(uint i=0;i<MEDIA_COUNT;++i) {
                if(!mediaActiveAt(spans[i],cursor)) continue;
                MediaVolume v=mediaAt(base+80u*i);
                float d=mediaDensity(v,p,seconds);
                extinction+=d*v.absorption;
                emission+=d*v.emission;
            }
            float optical=extinction*dt;
            float next=exp(-optical);
            // Analytic integration through this constant-coefficient cell.
            // Avoid subtractive cancellation at small depth, including zero.
            float weight=optical<.01 ? 1-optical*(.5-optical/6) : (1-next)/optical;
            radiance+=(transmit*(dt*weight))*emission;
            transmit*=next;
            if(transmit==0) return radiance;
        }
        cursor=edge;
    }
    return radiance+transmit*background;
}
