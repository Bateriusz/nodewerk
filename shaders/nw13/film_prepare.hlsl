// Per-render-tick GPU state. No authoring payload and no raster dependence.
// Shared ABI: 64-byte camera/header, 96-byte object records, 32-byte lights,
// 32-byte refitted preorder branches, then aligned uint object-to-leaf map,
// projected float4 discs and factorized screen bin masks (64 IDs/block).
// History uses two full slices: current first, exact sampled predecessor second.
RWByteAddressBuffer preparedScene : register(u1);
uint preparedBranchOffset(){return 64u+96u*word(8)+32u*word(52);}
uint preparedMapOffset(){return preparedBranchOffset()+32u*word(20);}
uint preparedParticleOffset(){return preparedMapOffset()+((4u*word(8)+15u)&~15u);}
uint preparedParticleBinOffset(){return preparedParticleOffset()+16u*word(68);}
uint preparedStride(){return preparedParticleBinOffset()+512u*((word(68)+63u)/64u);}
Camera readPreparedCamera(uint base){
    Camera c;
    c.eye=asfloat(preparedScene.Load3(base));
    c.target=asfloat(preparedScene.Load3(base+12));
    c.up=asfloat(preparedScene.Load3(base+24));
    c.lens=asfloat(preparedScene.Load4(base+36));
    return c;
}

#if defined(OBJECT_COUNT)
uint preparedBase(uint tick){
#if FILM_CAPTURE_DEPTH
    // At tick zero both slices have identical state.
    return tick==preparedScene.Load(52u)?0u:preparedStride();
#else
    return 0u;
#endif
}
ObjectFrame readPreparedFrame(uint base,uint index){
    uint p=base+64u+96u*index;
    ObjectFrame f;
    f.inverse=float4x4(asfloat(preparedScene.Load4(p)),
                        asfloat(preparedScene.Load4(p+16)),
                        asfloat(preparedScene.Load4(p+32)),
                        asfloat(preparedScene.Load4(p+48)));
    f.low=asfloat(preparedScene.Load3(p+64));
    f.high=asfloat(preparedScene.Load3(p+76));
    f.stepScale=asfloat(preparedScene.Load(p+88));
    f.fieldId=preparedScene.Load(p+92);
    return f;
}
Light readPreparedLight(uint base,uint index){
    uint p=base+64u+96u*OBJECT_COUNT+32u*index;
    Light l;
    l.position=asfloat(preparedScene.Load3(p));
    l.color=asfloat(preparedScene.Load3(p+12));
    l.intensity=asfloat(preparedScene.Load(p+24));
    l.range=asfloat(preparedScene.Load(p+28));
    return l;
}
SceneBranch readPreparedBranch(uint base,uint index){
    uint p=base+preparedBranchOffset()+32u*index;
    uint4 a=preparedScene.Load4(p),b=preparedScene.Load4(p+16);
    SceneBranch node;
    node.low=asfloat(a.xyz);node.next=a.w;node.high=asfloat(b.xyz);node.leaf=b.w;
    return node;
}
void storePreparedBranch(uint base,uint index,SceneBranch node){
    uint p=base+preparedBranchOffset()+32u*index;
    preparedScene.Store4(p,uint4(asuint(node.low),node.next));
    preparedScene.Store4(p+16,uint4(asuint(node.high),node.leaf));
}
uint preparedLeafIndex(uint base,uint objectIndex){
    return preparedScene.Load(base+preparedMapOffset()+4u*objectIndex);
}
uint predecessorTick(uint tick){
    uint step=tick/FILM_STEP_TICKS;
    return step?(step-1u)*FILM_STEP_TICKS:0u;
}
bool preparedResetBetween(uint past,uint tick){
    uint base=word(96),n=word(100),lo=0,hi=n;
    while(lo<hi){uint mid=lo+(hi-lo)/2;if(word(base+4*mid)<=past)lo=mid+1;else hi=mid;}
    return lo<n && word(base+4*lo)<=tick;
}
// Conservative affine enclosure of the actual float inverse used by
// traceObject. W is an approximate inverse of A, not an independently
// animated forward matrix. For any enclosed world point x:
// x = W*(local-offset) + (I-W*A)*x. Bound the residual explicitly;
// expand for floating-point ray/slab/transform arithmetic before intersecting
// the former swept leaf. Poor conditioning, nonfinite values, or disjoint
// bounds keep the old swept box. These guards never reject authored scenes.
float maxAbs3(float3 v){v=abs(v);return max(v.x,max(v.y,v.z));}
SceneBranch refitLeaf(ObjectFrame f,SceneBranch swept){
    if(REFIT_COORD_LIMIT<=0.0)return swept;
    precise float3x3 a=float3x3(f.inverse[0].xyz,f.inverse[1].xyz,f.inverse[2].xyz);
    float3 offset=float3(f.inverse[0].w,f.inverse[1].w,f.inverse[2].w);
    if(!all(isfinite(a[0])) || !all(isfinite(a[1])) || !all(isfinite(a[2])) ||
       !all(isfinite(offset)))return swept;
    float aMax=max(maxAbs3(a[0]),max(maxAbs3(a[1]),maxAbs3(a[2])));
    // Keep reciprocal, dot and length operations well inside normal FP32
    // ranges. A fallback to swept is a quality-of-bound choice, not a limit.
    if(aMax<0.00000095367431640625 || aMax>1048576.0)return swept;
    precise float3 c0=cross(a[1],a[2]),c1=cross(a[2],a[0]),c2=cross(a[0],a[1]);
    precise float det=dot(a[0],c0);
    if(!isfinite(det) || abs(det)<1e-20)return swept;
    precise float3x3 w=transpose(float3x3(c0,c1,c2))/det;
    if(!all(isfinite(w[0])) || !all(isfinite(w[1])) || !all(isfinite(w[2])))return swept;
    float wMax=max(maxAbs3(w[0]),max(maxAbs3(w[1]),maxAbs3(w[2])));
    if(wMax<0.00000095367431640625 || wMax>1048576.0 || aMax*wMax>256.0)return swept;
    const float gamma=0.000030517578125; // 256 * float32 epsilon
    precise float3 extent=(f.high-f.low)*0.5;
    precise float3 localCenter=(f.high+f.low)*0.5-offset;
    precise float3 coord=float3(REFIT_COORD_LIMIT,REFIT_COORD_LIMIT,REFIT_COORD_LIMIT);
    precise float3 localMagnitude=mul(abs(a),coord)+abs(offset)+max(abs(f.low),abs(f.high));
    precise float3 localPad=4.0*EPS+gamma*localMagnitude;
    precise float3 center=mul(w,localCenter);
    precise float3 radius=mul(abs(w),extent+localPad);
    precise float3x3 residual=float3x3(1,0,0,0,1,0,0,0,1)-mul(w,a);
    precise float3 padding=mul(abs(residual),coord)+
        gamma*(mul(abs(w),localMagnitude)+abs(center)+radius+coord);
    precise float3 low=center-radius-padding,high=center+radius+padding;
    if(!all(isfinite(low)) || !all(isfinite(high)))return swept;
    low=max(low,swept.low);high=min(high,swept.high);
    if(any(low>high))return swept;
    swept.low=low;swept.high=high;return swept;
}
// Keep the swept candidate path for numerically unusual rays. The authored
// envelope includes camera eyes, reflection travel and shadow offsets.
bool refitRayEligible(float3 origin,float3 ray){
    return REFIT_COORD_LIMIT>0.0 && all(abs(origin)<=REFIT_COORD_LIMIT*0.5) &&
        all(abs(ray)<=1.01) && dot(ray,ray)>=0.9 && dot(ray,ray)<=1.1;
}
// One lane per preorder slot/light, plus the single camera/header lane.
// Only leaf lanes evaluate transforms, exactly once per authored object.
// Each write owns a disjoint record; the package inserts a UAV barrier.
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmPrepare(uint3 group:SV_GroupID,uint lane:SV_GroupIndex){
    uint i=group.x*(GROUP_X*GROUP_Y)+lane;
    uint t=min(presentationTick,(uint)FILM_DURATION_TICKS);
    uint base=0u;
#if FILM_CAPTURE_DEPTH
    if(group.z!=0){base=preparedStride();t=predecessorTick(t);}
#endif
    uint action=actionAt(t);
    if(i==0){
        Camera c=cameraAt(t);
        preparedScene.Store3(base,asuint(c.eye));
        preparedScene.Store3(base+12,asuint(c.target));
        preparedScene.Store3(base+24,asuint(c.up));
        preparedScene.Store4(base+36,asuint(c.lens));
        preparedScene.Store2(base+52,uint2(t,action));
        uint ready=0;
#if FILM_CAPTURE_DEPTH
        if(group.z==0 && t>=FILM_STEP_TICKS && !preparedResetBetween(predecessorTick(t),t))ready=1;
#endif
        preparedScene.Store(base+60,ready);
    }
    if(i<word(20)){
        SceneBranch branch=readBranch(word(40)+32u*i);
        uint objectIndex=branch.leaf;
        if(objectIndex!=0xffffffffu){
            ObjectFrame f=frameAt(objectIndex,action);
            uint p=base+64u+96u*objectIndex;
            [unroll] for(uint row=0;row<4;++row)preparedScene.Store4(p+16u*row,asuint(f.inverse[row]));
            preparedScene.Store3(p+64,asuint(f.low));
            preparedScene.Store3(p+76,asuint(f.high));
            preparedScene.Store2(p+88,uint2(asuint(f.stepScale),f.fieldId));
            // The contracted static ancestor chain ends at NONE only for
            // a world-static object. Such a leaf already has its conservative
            // fixed box; descendants of moving parents still require refit.
            uint objectAddress=sceneObject(objectIndex);
            if(word(objectAddress+52)!=0 || word(objectAddress+60)!=0 ||
               word(objectAddress+68)!=0 || word(objectAddress+72)!=0xffffffffu)
                branch=refitLeaf(f,branch);
            storePreparedBranch(base,i,branch);
            preparedScene.Store(base+preparedMapOffset()+4u*objectIndex,i);
        }
    }
    if(i<LIGHT_COUNT){
        Light l=lightAt(i,t);
        uint p=base+64u+96u*OBJECT_COUNT+32u*i;
        preparedScene.Store3(p,asuint(l.position));
        preparedScene.Store3(p+12,asuint(l.color));
        preparedScene.Store2(p+24,asuint(float2(l.intensity,l.range)));
    }
}

// One independently reduced subtree per group. Only the immutable topology
// and leaf records produced by FilmPrepare are read; internal records are
// disjoint outputs. No inter-group dependencies, atomics or spin waits.
// The median-split lowering has logarithmic depth; total branch visits are
// O(N log N), and the root's work is shared across the full group.
groupshared float3 refitLow[GROUP_X*GROUP_Y],refitHigh[GROUP_X*GROUP_Y];
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmRefit(uint3 group:SV_GroupID,uint lane:SV_GroupIndex){
    uint total=word(20), first=word(40);
    uint index=group.x+group.y*min(total,65535u);
    if(index>=total)return;
    SceneBranch node=readBranch(first+32u*index);
    if(node.leaf!=0xffffffffu)return; // leaf already written by preparation
    uint base=group.z*preparedStride();
    // A two-leaf subtree can be reduced without LDS barriers. All lanes
    // take the same branch, and only lane zero owns the internal record.
    if(node.next==index+3u){
        if(lane==0){
            SceneBranch left=readPreparedBranch(base,index+1u);
            SceneBranch right=readPreparedBranch(base,index+2u);
            node.low=min(left.low,right.low);node.high=max(left.high,right.high);
            storePreparedBranch(base,index,node);
        }
        return;
    }
    const float largest=asfloat(0x7f7fffffu);
    float3 lo=largest, hi=-largest;
    [loop] for(uint n=index+1u+lane;n<node.next;n+=GROUP_X*GROUP_Y){
        if(word(first+32u*n+28u)!=0xffffffffu){
            SceneBranch leaf=readPreparedBranch(base,n);
            lo=min(lo,leaf.low);hi=max(hi,leaf.high);
        }
    }
    refitLow[lane]=lo;refitHigh[lane]=hi;
    GroupMemoryBarrierWithGroupSync();
    [unroll] for(uint step=(GROUP_X*GROUP_Y)/2u;step>0;step>>=1u){
        if(lane<step){
            refitLow[lane]=min(refitLow[lane],refitLow[lane+step]);
            refitHigh[lane]=max(refitHigh[lane],refitHigh[lane+step]);
        }
        GroupMemoryBarrierWithGroupSync();
    }
    if(lane==0){
        node.low=refitLow[0];node.high=refitHigh[0];
        storePreparedBranch(base,index,node);
    }
}
#endif
