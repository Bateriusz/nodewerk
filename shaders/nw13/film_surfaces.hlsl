// Visible planar surfaces in the ordinary prepared-film trace. Box recipes
// are only broad-phase envelopes. All candidate distances are world distances.
#ifdef SURFACE_PHASE_KEYS
float surfacePhase(uint tick) {
    if(tick>=surfacePhaseTicks[SURFACE_PHASE_KEYS-1])return surfacePhaseOffsets[SURFACE_PHASE_KEYS-1];
    uint lo=0,hi=SURFACE_PHASE_KEYS-1;
    [loop] while(hi-lo>1) {
        uint mid=lo+(hi-lo)/2;
        if(tick<surfacePhaseTicks[mid])hi=mid;else lo=mid;
    }
    float alpha=float(tick-surfacePhaseTicks[lo])/float(surfacePhaseTicks[hi]-surfacePhaseTicks[lo]);
    return lerp(surfacePhaseOffsets[lo],surfacePhaseOffsets[hi],alpha);
}
#endif
bool surfaceCoverage(float3 p,uint tick,out bool tinted) {
    tinted=false;
#ifdef SURFACE_MULTICENTER
    float value;
    if(!surfacePotential(p,tick,value))return false;
    value=value*SURFACE_AMP+lerp(SURFACE_BIAS.x,SURFACE_BIAS.y,saturate(float(tick)/FILM_DURATION_TICKS));
#else
    float radius=length(p-SURFACE_CENTER);
    if(radius==0)return false;
#ifdef SURFACE_RADIAL_DISTANCE
    float value=SURFACE_AMP*radius+lerp(SURFACE_BIAS.x,SURFACE_BIAS.y,saturate(float(tick)/FILM_DURATION_TICKS));
#else
    float value=SURFACE_AMP/radius+lerp(SURFACE_BIAS.x,SURFACE_BIAS.y,saturate(float(tick)/FILM_DURATION_TICKS));
#endif
#endif
#ifdef SURFACE_TEXTURE
    value+=fieldMapSample(p.xy*FIELD_UV)*lerp(FIELD_TEX_AMP.x,FIELD_TEX_AMP.y,saturate(float(tick)/FILM_DURATION_TICKS));
#endif
    if(!isfinite(value))return false;
#ifdef SURFACE_WAVE_SINE
    value=sin(6.283185307179586*value);
#else
    value=frac(value);
#endif
#ifdef SURFACE_PHASE_KEYS
    float phase=surfacePhase(tick);
    tinted=value>SURFACE_TINT_INTERVAL.x+phase && value<SURFACE_TINT_INTERVAL.y+phase;
    return value>=SURFACE_VISIBLE.x+phase && value<=SURFACE_VISIBLE.y+phase;
#else
    tinted=value>SURFACE_TINT_INTERVAL.x && value<SURFACE_TINT_INTERVAL.y;
    return value>=SURFACE_VISIBLE.x && value<=SURFACE_VISIBLE.y;
#endif
}

// @heightfield
bool traceObject(ObjectFrame pose,uint i,float3 origin,float3 ray,float begin,float rayEnd,inout Hit hit) {
    SurfaceSpec s=surfaceSpec(i);
    float3 localOrigin=mul(pose.inverse,float4(origin,1)).xyz;
    float3 localRay=mul(pose.inverse,float4(ray,0)).xyz;
    uint tick=actionAt(min(presentationTick,(uint)FILM_DURATION_TICKS));
#ifdef HEIGHT_CELLS
    if(s.kind==2)return traceHeight(pose,s,i,tick,origin,ray,localOrigin,localRay,begin,rayEnd,hit);
#endif
    bool accepted=false;
    [loop] for(uint j=0;j<s.count;++j) {
        uint axis=s.kind==0?s.axis:j/2;
        float component=localRay[axis];
        if(component==0)continue;
        float side=(j%2)==0?-1.0:1.0;
        uint layer=component>0?j:s.count-1-j;
        float coordinate=s.kind==0?(float(layer)-float(s.count-1)*0.5)*s.spacing:side*s.halfSize[axis];
        float facing=s.kind==0?-sign(component):side*float(s.facing);
        if(facing*component>=0)continue;
        precise float distance=(coordinate-localOrigin[axis])/component;
        if(!(distance>=begin && distance<rayEnd))continue;
        if(distance>hit.distance || (distance==hit.distance && i>=hit.objectId))continue;
        float3 local=localOrigin+distance*localRay;
        bool inside=true;
        [unroll] for(uint k=0;k<3;++k)if(k!=axis && abs(local[k])>s.halfSize[k])inside=false;
        if(!inside)continue;
        float3 worldHit=origin+distance*ray;
        bool tinted;
        if(s.masked && !surfaceCoverage(worldHit,tick,tinted))continue;
        float3 normal=0;normal[axis]=facing;
        hit.distance=distance;hit.position=worldHit;hit.localHit=local;
        hit.normal=normalize(mul(normal,(float3x3)pose.inverse));
        hit.objectId=i;accepted=true;
        if(s.kind==0)break; // monotonically increasing world distance
    }
    return accepted;
}
