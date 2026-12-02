// Bounded film compute pass. Emits the ordinary PackagePlayer RGBA32F buffer.
cbuffer NwParams : register(b0) { uint presentationTick; }
RWByteAddressBuffer outputImage : register(u0);
/* FILM_SETTINGS */

#ifdef INLINE_RAY
// @film-production-only
RaytracingAccelerationStructure objectBounds : register(t1);
// @film-profile-else
RaytracingAccelerationStructure objectBounds : register(t0);
// @film-profile-end
#endif

struct Camera { float3 eye, target, up; float4 lens; };
// @film-production-only
struct ObjectFrame { float4x4 inverse; float3 low, high; float stepScale; uint fieldId; };
// @film-profile-else
struct ObjectFrame { float4x4 inverse; float3 low, high; float stepScale; };
// @film-profile-end
struct Material { float3 base, emission, response; };
struct Light { float3 position, color; float intensity, range; };
// @film-qualification-only
struct Hit { float distance; float3 position, normal; uint objectId; };
// @film-profile-else
struct Hit {
    float distance; float3 position, normal, localHit; uint objectId;
#if FILM_SURFACE_MASKS
    float incompleteFrom,rootLower,rootUpper;
#endif
};
// @film-profile-end

float sdBox(float3 p,float3 halfSize) {
    float3 q=abs(p)-halfSize;
    return length(max(q,0))+min(max(q.x,max(q.y,q.z)),0);
}
float3 rotateAxis(float3 p,uint axis,float angle) {
    float s,c;
    sincos(angle,s,c);
    if (axis==0) return float3(p.x,c*p.y-s*p.z,s*p.y+c*p.z);
    if (axis==1) return float3(c*p.x+s*p.z,p.y,-s*p.x+c*p.z);
    return float3(c*p.x-s*p.y,s*p.x+c*p.y,p.z);
}
float3 rotateFrozenField(float3 p,uint axis,float s,float c) {
    // Authored fixed rotation coefficients shared by point and interval.
    precise float3 value;
    if(axis==0u)value=float3(p.x,c*p.y-s*p.z,s*p.y+c*p.z);
    else if(axis==1u)value=float3(c*p.x+s*p.z,p.y,-s*p.x+c*p.z);
    else value=float3(c*p.x-s*p.y,s*p.x+c*p.y,p.z);
    return value;
}
float4x4 localInverse(float3 p,float3 angles,float3 scale) {
    float3 a=-radians(angles);
    float3 x=rotateAxis(rotateAxis(rotateAxis(float3(1,0,0),2,a.z),1,a.y),0,a.x)/scale;
    float3 y=rotateAxis(rotateAxis(rotateAxis(float3(0,1,0),2,a.z),1,a.y),0,a.x)/scale;
    float3 z=rotateAxis(rotateAxis(rotateAxis(float3(0,0,1),2,a.z),1,a.y),0,a.x)/scale;
    float3 offset=-(x*p.x+y*p.y+z*p.z);
    return transpose(float4x4(float4(x,0),float4(y,0),float4(z,0),float4(offset,1)));
}
float smoothMin(float a,float b,float k) {
    if (k<=0) return min(a,b);
    float h=saturate(0.5+0.5*(b-a)/k);
    return lerp(b,a,h)-k*h*(1-h);
}
uint mixBits(uint x) {
    x=(x^(x>>16))*0x7feb352du;
    x=(x^(x>>15))*0x846ca68bu;
    return x^(x>>16);
}
float cornerNoise(int3 p,uint seed) {
    uint h=(uint(p.x)*0x9e3779b9u)^(uint(p.y)*0x85ebca6bu)^(uint(p.z)*0xc2b2ae35u)^seed;
    return mixBits(h)*(1.0/4294967296.0);
}
float noise3(float3 p,uint seed) {
    int3 q=int3(floor(p));
    float3 f=frac(p);
    f=f*f*f*(f*(f*6-15)+10);
    float a=lerp(cornerNoise(q,seed),cornerNoise(q+int3(1,0,0),seed),f.x);
    float b=lerp(cornerNoise(q+int3(0,1,0),seed),cornerNoise(q+int3(1,1,0),seed),f.x);
    float c=lerp(cornerNoise(q+int3(0,0,1),seed),cornerNoise(q+int3(1,0,1),seed),f.x);
    float d=lerp(cornerNoise(q+int3(0,1,1),seed),cornerNoise(q+int3(1,1,1),seed),f.x);
    return lerp(lerp(a,b,f.y),lerp(c,d,f.y),f.z);
}

// @film-production-only
// Use the same world-distance conversion for the ray endpoint and hit key.
// A rounded world distance need not round-trip to the original local t.
float worldRayDistance(float localDistance,float scale) {
    precise float distance=localDistance/scale;
    return distance;
}

// Segment/AABB test. Avoid the 0*infinity NaN on a slab boundary.
bool boundHit(float3 origin,float3 ray,float begin,float end,float3 lo,float3 hi) {
    [unroll] for(uint axis=0;axis<3;++axis) {
        if (ray[axis]==0) {
            if(origin[axis]<lo[axis] || origin[axis]>hi[axis]) return false;
        } else {
            float a=(lo[axis]-origin[axis])/ray[axis], b=(hi[axis]-origin[axis])/ray[axis];
            begin=max(begin,min(a,b));
            end=min(end,max(a,b));
        }
    }
    return begin<=end;
}

// @film-profile-end
/* FILM_DATA */

// @film-production-only
/* FILM_PREPARATION */
#define FILM_OBJECT_PARAM
#define FILM_OBJECT_ARG
#if FILM_CACHE_FRAMES
groupshared ObjectFrame cachedFrames[OBJECT_COUNT];
#define FILM_OBJECT(i) cachedFrames[i]
#else
#define FILM_OBJECT(i) readPreparedFrame(stateBase,i)
#endif
#if FILM_CACHE_BVH
groupshared SceneBranch cachedBranches[2*OBJECT_COUNT-1];
#endif
#if FILM_CACHE_CAMERA
groupshared Camera cachedCamera;
#endif
#if FILM_CACHE_LIGHTS
groupshared Light cachedLights[LIGHT_COUNT];
#endif
// @film-profile-else
#if FILM_SHARED_OBJECTS
groupshared ObjectFrame sharedObjects[OBJECT_COUNT];
#define FILM_OBJECT_PARAM
#define FILM_OBJECT_ARG
#define FILM_OBJECT(i) sharedObjects[i]
#else
#define FILM_OBJECT_PARAM ObjectFrame objects[OBJECT_COUNT],
#define FILM_OBJECT_ARG objects,
#define FILM_OBJECT(i) objects[i]
#endif

// @film-profile-end

// @film-production-only
#if FILM_SURFACE_MASKS
// A mask can require a later real boundary. Keep this status per lane
// across primary, shadow and reflection queries for the current sample.
static bool filmSearchIncomplete=false;
#define MASK_MISS -1.0
#define MASK_INCOMPLETE -2.0
#define MASK_ANALYTIC_UNAVAILABLE -3.0
#define MASK_ANALYTIC_CONTACT -4.0
#define MASK_ANALYTIC_UNCERTAIN_SPHERE -5.0
float intersectMaskedField(ObjectFrame pose,uint material,float3 o,float3 d,
                           float3 origin,float3 ray,uint action,float begin,float scale,float rayEnd) {
    const uint intervals=analyticIntervalBound(pose.fieldId);
    if(!intervals)return MASK_ANALYTIC_UNAVAILABLE;
    precise float end=rayEnd*scale,cursor=begin;
    if(!isfinite(end) || !(end>0.0))return MASK_ANALYTIC_UNAVAILABLE;
    // The local product is only a conservative search bound; the exact
    // exclusive decision is the same rounded world conversion as SDF.
    end=asfloat(asuint(end)+1u);
    bool exclusive=false;
    [loop] for(uint interval=0;interval<intervals;++interval){
        float2 band;
        analyticNextInterval(pose.fieldId,o.x,o.y,o.z,d.x,d.y,d.z,cursor,end,exclusive,band.x,band.y);
        if(band.x>band.y){
            if(band.x==4.0)return MASK_ANALYTIC_UNCERTAIN_SPHERE;
            if(band.x==3.0)return MASK_ANALYTIC_CONTACT;
            return band.x==2.0?MASK_ANALYTIC_UNAVAILABLE:MASK_MISS;
        }
        [unroll] for(uint side=0;side<2;++side){
            float t=band[side];
            if(side && t==band.x)break;
            if(t<begin || (exclusive && t<=cursor))continue;
            float distance=worldRayDistance(t,scale);
            if(!(distance<rayEnd))return MASK_MISS;
            if(sampleFilmSurfaceMask(material,origin+ray*distance,action).w>=0)return t;
        }
        if(band.y>=end)return MASK_MISS;
        if(band.y<cursor || (exclusive && band.y==cursor))return MASK_ANALYTIC_UNAVAILABLE;
        cursor=band.y;exclusive=true;
    }
    return MASK_ANALYTIC_UNAVAILABLE;
}

// Continue forward after a clipped surface without accepting another
// point from that same contiguous epsilon band. Later surfaces in this
// leaf remain eligible, within the original ray and watchdog step budget.
float marchMaskedField(ObjectFrame pose,uint material,float3 localOrigin,float3 dir,
                       float3 origin,float3 ray,uint action,float t,float end,float scale,float rayEnd,
                       float nox,float noy,float noz,float ndx,float ndy,float ndz,
                       float frequency,float noise,float fieldScale,uint seed,bool coplanar) {
    bool rejectedBand=false,contactPending=false;
    [loop] for(uint step=0;step<TRACE_STEPS;++step){
        float distance=worldRayDistance(t,scale);
        if(t>end || distance>=rayEnd)return contactPending?MASK_INCOMPLETE:MASK_MISS;
        if(!isfinite(distance))return MASK_INCOMPLETE;
        float3 p=localOrigin+dir*t;
        float d=abs(objectFieldScalar(pose.fieldId,p.x,p.y,p.z));
        if(d<=EPS){
            if(coplanar){
                contactPending=true;
                // Do not authorize a near-surface sample before the face.
                if(d==0.0){
                    if(sampleFilmSurfaceMask(material,origin+ray*distance,action).w>=0)return t;
                    // A continuous face can enter the material window later
                    // without leaving the band. This remains unresolved.
                    return MASK_INCOMPLETE;
                }
            }else if(!rejectedBand && sampleFilmSurfaceMask(material,origin+ray*distance,action).w>=0)return t;
            rejectedBand=true;
        }else rejectedBand=false;
        precise float stride=d*pose.stepScale;
        if(frequency>0.0)stride=max(stride,localNoiseStep(nox,noy,noz,ndx,ndy,ndz,frequency,noise,fieldScale,seed,t,d));
        precise float next=t+(rejectedBand?max(EPS*0.25,stride):stride);
        // A quarter epsilon can be smaller than half a binary32 ULP at
        // this local distance. Skip to the immediately following sample;
        // this remains subject to the ray/leaf interval and step budget.
        if(rejectedBand && !(next>t) && t>0 && isfinite(t))
            next=asfloat(asuint(t)+1u);
        if(!(next>t))return MASK_INCOMPLETE;
        t=next;
    }
    return (!contactPending && (t>end || worldRayDistance(t,scale)>=rayEnd))?MASK_MISS:MASK_INCOMPLETE;
}
#endif
bool traceObject(ObjectFrame pose,uint i,float3 origin,float3 ray,float begin,float rayEnd,inout Hit hit
#if FILM_SURFACE_MASKS
                 ,uint action
#endif
) {
// @film-profile-else
bool traceObject(ObjectFrame pose,uint i,float3 origin,float3 ray,float begin,inout Hit hit) {
// @film-profile-end
    float3 localOrigin=mul(pose.inverse,float4(origin,1)).xyz;
    float3 raw=mul(pose.inverse,float4(ray,0)).xyz;
    float scale=length(raw);
    float3 dir=raw/scale;
// @film-production-only
    // March the same closed object interval for every visitation order.
    // The absolute (exclusive) ray end is checked in world space, rather
    // than rounding a previously found world distance back into local space.
    // Max finite float is only the initial slab-intersection accumulator.
    float t=begin*scale, end=asfloat(0x7f7fffffu);
// @film-profile-else
    float t=begin*scale, end=hit.distance*scale;
// @film-profile-end
    [unroll]
    for (uint iAxis=0;iAxis<3;++iAxis) {
        if (dir[iAxis]==0) {
            if (localOrigin[iAxis]<pose.low[iAxis] || localOrigin[iAxis]>pose.high[iAxis]) return false;
        } else {
            float a=(pose.low[iAxis]-localOrigin[iAxis])/dir[iAxis];
            float b=(pose.high[iAxis]-localOrigin[iAxis])/dir[iAxis];
            t=max(t,min(a,b));
            end=min(end,max(a,b));
        }
    }
// @film-production-only
    // The local interval starts at a nonnegative ray distance. The selected
    // geometry is invariant during the march; only the sample point changes.
#if FILM_SURFACE_MASKS
    float proofLower=0.0,proofUpper=0.0;
    uint maskMaterial=word(sceneObject(i)+8);
    if(hasFilmSurfaceMask(maskMaterial)){
        // The padded slabs constrain the numerical fallback only; they
        // are not real boundary events of the authored solid.
        float exact=intersectMaskedField(pose,maskMaterial,localOrigin,dir,origin,ray,action,begin*scale,scale,rayEnd);
        float start=t;
        if(exact==MASK_ANALYTIC_UNAVAILABLE || exact==MASK_ANALYTIC_CONTACT){
            float entry,leave,directionalStep,nox,noy,noz,ndx,ndy,ndz,frequency,noise,fieldScale;
            uint seed;
            maskedEnvelope(pose.fieldId,localOrigin.x,localOrigin.y,localOrigin.z,dir.x,dir.y,dir.z,
                           rayEnd*scale,entry,leave,directionalStep,nox,noy,noz,ndx,ndy,ndz,frequency,noise,fieldScale,seed);
            if(entry<=leave){
                t=max(t,entry);end=min(end,leave);start=t;
                if(isfinite(directionalStep))pose.stepScale=max(pose.stepScale,directionalStep);
            }else if(entry==1.0){return false;}
            t=marchMaskedField(pose,maskMaterial,localOrigin,dir,origin,ray,action,t,end,scale,rayEnd,
                               nox,noy,noz,ndx,ndy,ndz,frequency,noise,fieldScale,seed,exact==MASK_ANALYTIC_CONTACT);
            // Keep settled SDF results and their authored tolerance.
            // Use the shadow/primary ray's exclusive limit for the bracket.
            if(t==MASK_INCOMPLETE && noise>0.0){
                float disposition,low,high;
                proofMaskedContour(pose.fieldId,maskMaterial,action,origin.x,origin.y,origin.z,ray.x,ray.y,ray.z,
                                  localOrigin.x,localOrigin.y,localOrigin.z,dir.x,dir.y,dir.z,scale,start,end,
                                  disposition,low,high);
                if(disposition==1.0)t=MASK_MISS;
                if(disposition==2.0){
                    float2 world=proofPositiveDivide(proofRange(low,high),proofPoint(scale));
                    if(world.y<rayEnd){
                        precise float midpoint=low+(high-low)*.5;
                        t=midpoint;proofLower=world.x;proofUpper=world.y;
                    }else start=low;
                }
            }
        }else if(exact==MASK_ANALYTIC_UNCERTAIN_SPHERE){
            // A near-zero SDF outside the sphere does not certify a root.
            t=(start<=end && worldRayDistance(start,scale)<rayEnd)?MASK_INCOMPLETE:MASK_MISS;
        }else t=exact;
        if(t==MASK_INCOMPLETE)hit.incompleteFrom=min(hit.incompleteFrom,worldRayDistance(start,scale));
    }else
#endif
    t=marchFieldScalar(pose.fieldId,localOrigin.x,localOrigin.y,localOrigin.z,
                       dir.x,dir.y,dir.z,t,end,pose.stepScale,scale,rayEnd);
    if(t<0.0)return false;
    float candidate=worldRayDistance(t,scale);
    if(!(candidate<rayEnd))return false;
#if FILM_SURFACE_MASKS
    if(proofLower==proofUpper)proofLower=proofUpper=candidate;
    if(hit.objectId!=0xffffffffu && (proofLower!=proofUpper || hit.rootLower!=hit.rootUpper) &&
       proofLower<=hit.rootUpper && hit.rootLower<=proofUpper){
        hit.incompleteFrom=min(hit.incompleteFrom,min(proofLower,hit.rootLower));
    }
#endif
    // For exact points, the existing lexicographic (distance, ID) order.
    // For proven disjoint brackets their midpoints preserve that order;
    // competing brackets above remain unresolved rather than authorize it.
    if(candidate>hit.distance || (candidate==hit.distance && i>=hit.objectId))return false;
    hit.distance=candidate;
#if FILM_SURFACE_MASKS
    hit.rootLower=proofLower;hit.rootUpper=proofUpper;
#endif
    hit.position=origin+ray*hit.distance;
    float3 p=localOrigin+dir*t;
    hit.localHit=p;
    hit.objectId=i;
    return true;
// @film-profile-else
    [loop]
    for (uint step=0;step<TRACE_STEPS && t<end;++step) {
        float3 p=localOrigin+dir*t;
        float d=abs(objectField(i,p));
        if (d<=EPS) {
            hit.distance=t/scale;
            hit.position=origin+ray*hit.distance;
            float3 normal=0;
            [loop]
            for (uint sampleIndex=0;sampleIndex<6;++sampleIndex) {
                uint axis=sampleIndex/2;
                float direction=sampleIndex%2==0?1:-1;
                float3 q=p;
                q[axis]+=direction*2*EPS;
                normal[axis]+=direction*objectField(i,q);
            }
            hit.normal=normalize(mul(normal,(float3x3)pose.inverse));
            hit.objectId=i;
            return true;
        }
        float following=t+d*pose.stepScale;
        if (following<=t) break;
        t=following;
    }
    return false;
// @film-profile-end
}

bool trace(FILM_OBJECT_PARAM float3 origin,float3 ray,
// @film-qualification-only
           float begin,float limit,uint ignored,out Hit hit) {
// @film-profile-else
           float begin,float limit,uint ignored,uint stateBase,bool occlusion,out Hit hit) {
// @film-profile-end
    hit=(Hit)0;
    hit.distance=min(limit,TRACE_LIMIT);
    hit.objectId=0xffffffffu;
    if (begin>=hit.distance) return false;
// @film-production-only
    // Freeze candidate admission for the lifetime of the ray. Both the
    // refitted Common BVH and DXR leaf filtering use this absolute segment.
    // A shadow query may still terminate at its first valid blocker.
    float rayEnd=hit.distance;
#if FILM_SURFACE_MASKS
    hit.incompleteFrom=rayEnd;
#endif
    bool refitEligible=refitRayEligible(origin,ray);
#if FILM_SURFACE_MASKS
    uint maskAction=preparedScene.Load(stateBase+56);
#endif
// @film-profile-end
#ifdef INLINE_RAY
    RayDesc rayDesc;
    rayDesc.Origin=origin;
    rayDesc.Direction=ray;
    rayDesc.TMin=begin;
    rayDesc.TMax=hit.distance;
    RayQuery<RAY_FLAG_FORCE_NON_OPAQUE | RAY_FLAG_SKIP_TRIANGLES> query;
    query.TraceRayInline(objectBounds, RAY_FLAG_NONE, 0xff, rayDesc);
// @film-production-only
    [loop] while(query.Proceed()){
        uint i=query.CandidatePrimitiveIndex();
        if(i<OBJECT_COUNT && i!=ignored){
            if(refitEligible){
                SceneBranch leaf=readPreparedBranch(stateBase,preparedLeafIndex(stateBase,i));
                if(!boundHit(origin,ray,begin,rayEnd,leaf.low,leaf.high))continue;
            }
            if(traceObject(FILM_OBJECT(i),i,origin,ray,begin,rayEnd,hit
#if FILM_SURFACE_MASKS
                           ,maskAction
#endif
            ) && occlusion)return true;
        }
    }
#else
    uint first=word(40), total=word(20);
    [loop] for(uint node=0;node<total;){
        SceneBranch branch;
        if(refitEligible){
#if FILM_CACHE_BVH
            branch=cachedBranches[node];
#else
            branch=readPreparedBranch(stateBase,node);
#endif
        }else branch=readBranch(first+32*node);
        uint next=branch.next, leaf=branch.leaf;
        if(!boundHit(origin,ray,begin,rayEnd,branch.low,branch.high)){node=next;continue;}
        if(leaf!=0xffffffffu && leaf!=ignored &&
           traceObject(FILM_OBJECT(leaf),leaf,origin,ray,begin,rayEnd,hit
#if FILM_SURFACE_MASKS
                       ,maskAction
#endif
           ) && occlusion)return true;
        ++node;
    }
#endif
// @film-profile-else
    uint rayCandidates=0u;
    [loop]
    while (query.Proceed()) {
        uint index=query.CandidatePrimitiveIndex();
        if (index<OBJECT_COUNT && index!=ignored) rayCandidates|=1u << index;
    }
    [loop]
    for (uint mask=rayCandidates;mask;mask &= mask-1u) {
        uint index=firstbitlow(mask);
        traceObject(FILM_OBJECT(index),index,origin,ray,begin,hit);
    }
#else
    [loop]
    for (uint index=0;index<OBJECT_COUNT;++index) {
        if (index!=ignored) traceObject(FILM_OBJECT(index),index,origin,ray,begin,hit);
    }
#endif
    return hit.objectId!=0xffffffffu;
// @film-profile-end
// @film-production-only
#if FILM_SURFACE_MASKS
    // A proven shadow blocker is already decisive (early return). The
    // closest hit can be anywhere through its outward upper bound, so
    // its display midpoint cannot exclude an unresolved competitor.
    // With no hit the whole exclusive ray remains relevant.
    float winnerUpper=hit.objectId==0xffffffffu?rayEnd:hit.rootUpper;
    if(hit.incompleteFrom<rayEnd && hit.incompleteFrom<=winnerUpper)filmSearchIncomplete=true;
#endif
    if (hit.objectId==0xffffffffu) return false;
    uint i=hit.objectId;
    ObjectFrame pose=FILM_OBJECT(i);
    float3 p=hit.localHit;
    float3 normal=0;
    [loop]
    for (uint sampleIndex=0;sampleIndex<6;++sampleIndex) {
        uint axis=sampleIndex/2;
        float direction=sampleIndex%2==0?1:-1;
        float3 q=p;
        q[axis]+=direction*2*EPS;
        normal[axis]+=direction*objectFieldScalar(pose.fieldId,q.x,q.y,q.z);
    }
#if FILM_SURFACE_MASKS
    // Match the CPU normalization's two stages and zero policy. A closed
    // contact has a zero gradient; normalize(0) is undefined in HLSL.
    float localNorm=dot(normal,normal);
    hit.normal=float3(0,0,0);
    if(isfinite(localNorm) && localNorm>1e-24){
        float3 worldNormal=mul(normal*rsqrt(localNorm),(float3x3)pose.inverse);
        float worldNorm=dot(worldNormal,worldNormal);
        if(isfinite(worldNorm) && worldNorm>1e-24)hit.normal=worldNormal*rsqrt(worldNorm);
    }
#else
    hit.normal=normalize(mul(normal,(float3x3)pose.inverse));
#endif
    return true;
// @film-profile-end
}

float3 miss(float3 ray) {
    return MISS_RADIANCE+max(0,ray.y)*float3(0.10,0.14,0.22);
}
// @film-production-only
float3 direct(FILM_OBJECT_PARAM Hit hit,float3 ray,uint t,uint stateBase) {
// @film-profile-else
float3 direct(FILM_OBJECT_PARAM Hit hit,float3 ray,uint t) {
// @film-profile-end
    Material m=materialAt(hit.objectId);
#if FILM_SURFACE_MASKS
    float4 mask=sampleFilmSurfaceMask(word(sceneObject(hit.objectId)+8),hit.position,preparedScene.Load(stateBase+56));
    m.base=lerp(m.base,mask.xyz,max(0,mask.w));
#endif
    /* FILM_DIFFUSE_LOBES */
    float3 color=0.025+m.base*0.04+m.emission;
// @film-production-only
#if FILM_DIRECT_LIGHTS
    [loop] for(uint i=0;i<LIGHT_COUNT;++i){
#else
    uint lightBase=word(88), lightTotal=word(92);
    [loop] for(uint cursor=0;cursor<lightTotal;){
        SceneBranch branch=readBranch(lightBase+32*cursor);
        if(any(hit.position<branch.low) || any(hit.position>branch.high)){cursor=branch.next;continue;}
        ++cursor;uint i=branch.leaf;if(i==0xffffffffu)continue;
#endif
// @film-profile-else
    [loop] for(uint i=0;i<LIGHT_COUNT;++i){
// @film-profile-end
// @film-production-only
#if FILM_CACHE_LIGHTS
        Light light=cachedLights[i];
#else
        Light light=readPreparedLight(stateBase,i);
#endif
// @film-profile-else
        Light light=lightAt(i,t);
// @film-profile-end
        float3 delta=light.position-hit.position;
        float d=length(delta);
        if (light.intensity==0 || d>=light.range || d<EPS) continue;
        float3 toward=delta/d;
        float cosine=dot(hit.normal,toward);
        if (cosine<=0) continue;
        Hit occluder;
// @film-qualification-only
        if (SHADOWS && trace(FILM_OBJECT_ARG hit.position+toward*4*EPS,toward,0,d-2*EPS,hit.objectId,occluder)) continue;
// @film-profile-else
        if (SHADOWS && trace(FILM_OBJECT_ARG hit.position+toward*4*EPS,toward,0,d-2*EPS,hit.objectId,stateBase,true,occluder)) continue;
// @film-profile-end
        float falloff=saturate(1-d/light.range);
        float attenuation=light.intensity*falloff*falloff/(1+d*d);
        float3 halfRay=normalize(toward-ray);
        float shine=pow(saturate(dot(hit.normal,halfRay)),max(2,64*(1-m.response.x)));
        color+=(m.base*cosine+shine*m.response.z*(0.25+m.response.y))*light.color*attenuation;
    }
    return color;
}
// @film-production-only
float3 sceneSample(int2 pixel,float2 jitter,Camera cam,uint t,uint stateBase,FILM_OBJECT_PARAM out float depth) {
    float2 uv=(float2(pixel)+jitter)/float2(FRAME_WIDTH,FRAME_HEIGHT);
// @film-profile-else
float3 scenePixel(int2 pixel,Camera cam,uint t,uint action,FILM_OBJECT_PARAM out float depth) {
    float2 uv=(float2(pixel)+0.5)/float2(FRAME_WIDTH,FRAME_HEIGHT);
// @film-profile-end
    float3 forward=normalize(cam.target-cam.eye), right=normalize(cross(forward,cam.up));
    float3 up=normalize(cross(right,forward));
    float2 q=(uv*2-1)*tan(radians(cam.lens.x)*0.5)*float2(cam.lens.y,-1);
    float3 ray=normalize(forward+q.x*right+q.y*up);
    float projection=dot(ray,forward);
    Hit hit;
    float3 color=miss(ray);
    depth=1e20;
// @film-qualification-only
    if (trace(FILM_OBJECT_ARG cam.eye,ray,cam.lens.z/projection,cam.lens.w/projection,0xffffffffu,hit)) {
// @film-profile-else
    if (trace(FILM_OBJECT_ARG cam.eye,ray,cam.lens.z/projection,cam.lens.w/projection,0xffffffffu,stateBase,false,hit)) {
// @film-profile-end
// @film-production-only
        color=direct(FILM_OBJECT_ARG hit,ray,t,stateBase);
// @film-profile-else
        color=direct(FILM_OBJECT_ARG hit,ray,t);
// @film-profile-end
        depth=hit.distance*projection;
// @film-production-only
        float3 accumulated=0;
        float throughput=1;
        [loop] for(uint level=0;level<REFLECTIONS;++level){
            Material m=materialAt(hit.objectId);
            if(m.response.y<=0.2)break;
            float weight=m.response.y*(1-m.response.x*0.5);
            accumulated+=throughput*(1-weight)*color;throughput*=weight;
            ray=reflect(ray,hit.normal);
            Hit nextHit;
            if(!trace(FILM_OBJECT_ARG hit.position+ray*6*EPS,ray,0,TRACE_LIMIT,hit.objectId,stateBase,false,nextHit)){
                color=miss(ray);break;
            }
            hit=nextHit;color=direct(FILM_OBJECT_ARG hit,ray,t,stateBase);
        }
        color=accumulated+throughput*color;
// @film-profile-else
        Material m=materialAt(hit.objectId);
        if (REFLECTIONS && m.response.y>0.2) {
            float3 reflected=reflect(ray,hit.normal);
            Hit bounce;
            float3 radiance=miss(reflected);
            if (trace(FILM_OBJECT_ARG hit.position+reflected*6*EPS,reflected,0,TRACE_LIMIT,hit.objectId,bounce))
                radiance=direct(FILM_OBJECT_ARG bounce,reflected,t);
            color=lerp(color,radiance,m.response.y*(1-m.response.x*0.5));
        }
// @film-profile-end
    }
// @film-production-only
    return color;
}
float3 scenePixel(int2 pixel,Camera cam,uint t,uint stateBase,FILM_OBJECT_PARAM out float depth) {
    float3 color=0; depth=1e20;
    [loop] for(uint s=0;s<RAY_SAMPLES;++s){
        // Centred low-discrepancy points; one sample is exactly pixel centre.
        float2 jitter=RAY_SAMPLES==1 ? float2(.5,.5) :
            float2((s+.5)/RAY_SAMPLES,frac(.5+s*.61803398875));
        float d;color+=sceneSample(pixel,jitter,cam,t,stateBase,FILM_OBJECT_ARG d);depth=min(depth,d);
    }
    return color/RAY_SAMPLES;
// @film-profile-else
    return dust(color,uv,depth,action,cam);
// @film-profile-end
}

#define TILE_WIDTH (GROUP_X+2*BLOOM_RADIUS)
#define TILE_HEIGHT (GROUP_Y+2*BLOOM_RADIUS)
groupshared float3 tile[TILE_WIDTH*TILE_HEIGHT];
#if FILM_SURFACE_MASKS
groupshared uint tileRayIncomplete[TILE_WIDTH*TILE_HEIGHT];
#endif
#if FILM_CAPTURE_DEPTH || defined(RAY_SAMPLES)
groupshared float tileDepth[TILE_WIDTH*TILE_HEIGHT];
#endif

// @film-production-only
/* TILE_PARTICLES */
// @film-profile-end

[numthreads(GROUP_X,GROUP_Y,1)]
void FILM_ENTRY(uint3 pixel:SV_DispatchThreadID, uint3 group:SV_GroupID, uint lane:SV_GroupIndex) {
    uint t=min(presentationTick,(uint)FILM_DURATION_TICKS);
// @film-production-only
    uint stateBase=preparedBase(t), action=preparedScene.Load(stateBase+56);
#if FILM_CACHE_CAMERA
    if(lane==0)cachedCamera=readPreparedCamera(stateBase);
#endif
#if FILM_CACHE_FRAMES
    [loop] for(uint i=lane;i<OBJECT_COUNT;i+=GROUP_X*GROUP_Y)
        cachedFrames[i]=readPreparedFrame(stateBase,i);
#endif
#if FILM_CACHE_BVH
    uint branchCount=word(20);
    [loop] for(uint i=lane;i<branchCount;i+=GROUP_X*GROUP_Y)
        cachedBranches[i]=readPreparedBranch(stateBase,i);
#endif
#if FILM_CACHE_LIGHTS
    [loop] for(uint i=lane;i<LIGHT_COUNT;i+=GROUP_X*GROUP_Y)
        cachedLights[i]=readPreparedLight(stateBase,i);
#endif
#if FILM_CACHE_CAMERA || FILM_CACHE_FRAMES || FILM_CACHE_BVH || FILM_CACHE_LIGHTS
    GroupMemoryBarrierWithGroupSync();
#endif
#if FILM_CACHE_CAMERA
    Camera cam=cachedCamera;
#else
    Camera cam=readPreparedCamera(stateBase);
#endif
// @film-profile-else
    uint action=actionAt(t);
    Camera cam=cameraAt(t);
// @film-profile-end
// @film-qualification-only
#if FILM_SHARED_OBJECTS
    if (lane<OBJECT_COUNT) sharedObjects[lane]=frameAt(lane,action);
    GroupMemoryBarrierWithGroupSync();
#else
    ObjectFrame objects[OBJECT_COUNT];
    setupObjects(action,objects);
#endif
// @film-profile-end
    int2 corner=int2(group.xy)*int2(GROUP_X,GROUP_Y)-BLOOM_RADIUS;
    for (uint slot=lane;slot<TILE_WIDTH*TILE_HEIGHT;slot+=GROUP_X*GROUP_Y) {
        int2 pixelCoord=corner+int2(slot%TILE_WIDTH,slot/TILE_WIDTH);
        float3 value=0;
        float depth=1e20;
#if FILM_SURFACE_MASKS
        filmSearchIncomplete=false;
#endif
        if (all(pixelCoord>=0) && pixelCoord.x<FRAME_WIDTH && pixelCoord.y<FRAME_HEIGHT)
// @film-production-only
            value=scenePixel(pixelCoord,cam,t,stateBase,FILM_OBJECT_ARG depth);
// @film-profile-else
            value=scenePixel(pixelCoord,cam,t,action,FILM_OBJECT_ARG depth);
// @film-profile-end
        tile[slot]=value;
#if FILM_SURFACE_MASKS
        tileRayIncomplete[slot]=filmSearchIncomplete?1u:0u;
#endif
#if FILM_CAPTURE_DEPTH || defined(RAY_SAMPLES)
        tileDepth[slot]=depth;
#endif
    }
    GroupMemoryBarrierWithGroupSync();
// @film-production-only
    applyDust(lane,group.xy,corner,t,stateBase,cam);
    GroupMemoryBarrierWithGroupSync();
// @film-profile-end
    if (pixel.x>=FRAME_WIDTH || pixel.y>=FRAME_HEIGHT) return;
    int2 local=int2(pixel.xy)-corner;
    float3 color=tile[local.x+local.y*TILE_WIDTH];
    float3 bloom=0;
    uint neighbors=0;
#if FILM_SURFACE_MASKS
    uint incomplete=0u;
#endif
    for (int dy=-BLOOM_RADIUS;dy<=BLOOM_RADIUS;++dy) {
        for (int dx=-BLOOM_RADIUS;dx<=BLOOM_RADIUS;++dx) {
            int2 pixelCoord=int2(pixel.xy)+int2(dx,dy);
            if (any(pixelCoord<0) || pixelCoord.x>=FRAME_WIDTH || pixelCoord.y>=FRAME_HEIGHT) continue;
            float3 value=tile[local.x+dx+(local.y+dy)*TILE_WIDTH];
#if FILM_SURFACE_MASKS
            incomplete|=tileRayIncomplete[local.x+dx+(local.y+dy)*TILE_WIDTH];
#endif
            bloom+=value*max(dot(value,float3(0.2126,0.7152,0.0722))-BLOOM_THRESHOLD,0);
            ++neighbors;
        }
    }
    color+=bloom*(BLOOM_GAIN/max(neighbors,1u));
#if TONEMAP_ENABLED
    color=max(color,0)*EXPOSURE;
    color=pow(color/(1+color),1.0/GAMMA);
#endif
/* FILM_TITLE_COMPOSITE */#if FILM_SURFACE_MASKS
    // Reserved negative alpha/depth means the pixel was not established.
    // The displayed RGB remains a best-effort preview; native capture
    // detects this lane and reports a typed, non-successful readback.
    if(incomplete!=0u){
        outputImage.Store4((pixel.x+FRAME_WIDTH*pixel.y)*16,asuint(float4(color,-1.0)));
        return;
    }
#endif
#if FILM_CAPTURE_DEPTH
    outputImage.Store4((pixel.x+FRAME_WIDTH*pixel.y)*16,asuint(float4(color,tileDepth[local.x+local.y*TILE_WIDTH])));
#else
    outputImage.Store4((pixel.x+FRAME_WIDTH*pixel.y)*16,asuint(float4(color,1)));
#endif
}
