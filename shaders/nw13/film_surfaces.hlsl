// Visible planar surfaces in the ordinary prepared-film trace. Box recipes
// are only broad-phase envelopes. All candidate distances are world distances.
bool surfaceCoverage(float3 p,uint tick,out bool tinted) {
    tinted=false;
    float radius=length(p-SURFACE_CENTER);
    if(radius==0)return false;
    float value=SURFACE_AMP/radius+lerp(SURFACE_BIAS.x,SURFACE_BIAS.y,saturate(float(tick)/FILM_DURATION_TICKS));
    if(!isfinite(value))return false;
    value=frac(value);
    tinted=value>SURFACE_TINT_INTERVAL.x && value<SURFACE_TINT_INTERVAL.y;
    return value>=SURFACE_VISIBLE.x && value<=SURFACE_VISIBLE.y;
}

bool traceObject(ObjectFrame pose,uint i,float3 origin,float3 ray,float begin,float rayEnd,inout Hit hit) {
    SurfaceSpec s=surfaceSpec(i);
    float3 localOrigin=mul(pose.inverse,float4(origin,1)).xyz;
    float3 localRay=mul(pose.inverse,float4(ray,0)).xyz;
    uint tick=actionAt(min(presentationTick,(uint)FILM_DURATION_TICKS));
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
