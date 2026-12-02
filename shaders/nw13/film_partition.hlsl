// A convex-cell partition stores each real cut once. No box proxy can
// become a visible surface and no rejected material can stop the ray.
void partitionConsider(ObjectFrame pose,uint objectId,uint tick,bool masked,float3 origin,float3 ray,
                       float3 localOrigin,float3 localRay,float begin,float rayEnd,
                       uint replica,uint event,float t,float3 normal,inout bool found,
                       inout uint winnerReplica,inout uint winnerEvent,inout Hit hit){
    if(!(t>=begin && t<rayEnd) || t>hit.distance) return;
    if(t==hit.distance){
        if(!found && objectId>=hit.objectId)return;
        if(found && (replica>winnerReplica || (replica==winnerReplica && event>=winnerEvent)))return;
    }
    precise float3 worldHit=origin+ray*t;
    bool tinted;
    if(masked && !surfaceCoverage(worldHit,tick,tinted))return;
    hit.distance=t;hit.objectId=objectId;hit.position=worldHit;
    hit.localHit=localOrigin+localRay*t;
    hit.normal=normalize(mul(normal,(float3x3)pose.inverse));
    found=true;winnerReplica=replica;winnerEvent=event;
}

bool tracePartition(ObjectFrame pose,SurfaceSpec spec,uint objectId,uint tick,float3 origin,float3 ray,
                    float3 localOrigin,float3 localRay,float begin,float rayEnd,inout Hit hit){
    bool found=false;uint winnerReplica=0xffffffffu,winnerEvent=0xffffffffu;
    [loop] for(uint replica=0u;replica<PARTITION_TILES;replica++){
        uint3 cell=uint3((replica/partitionRepeats.y)%partitionRepeats.x,replica%partitionRepeats.y,
                        replica/(partitionRepeats.x*partitionRepeats.y));
        float3 o=localOrigin-(2.0*float3(cell)+1.0-float3(partitionRepeats))*partitionHalf;
        float3 d=localRay;
        float entry=-asfloat(0x7f800000u),exit=asfloat(0x7f800000u);
        int face=-1;float facing=0.0;
        [unroll] for(int axis=0;axis<3;axis++){
            if(d[axis]==0.0){
                if(abs(o[axis])>partitionHalf[axis])entry=asfloat(0x7f800000u);
                continue;
            }
            float2 slab=(float2(-partitionHalf[axis],partitionHalf[axis])-o[axis])/d[axis];
            float a=min(slab.x,slab.y),b=max(slab.x,slab.y);
            if(a>entry){entry=a;face=axis;facing=-sign(d[axis]);}
            exit=min(exit,b);
        }
        float low=max(entry,begin),high=min(exit,rayEnd);
        if(!(low<=high) || low>hit.distance)continue;
        if(entry>=begin && face>=0){
            float3 n=0.0;n[face]=facing;
            partitionConsider(pose,objectId,tick,spec.masked,origin,ray,localOrigin,localRay,begin,rayEnd,
                              replica,0u,entry,n,found,winnerReplica,winnerEvent,hit);
        }
        int todo[PARTITION_STACK];float lows[PARTITION_STACK],highs[PARTITION_STACK];
        todo[0]=0;lows[0]=low;highs[0]=high;uint pending=1u;
        // A validated forward single-parent tree visits each record at
        // most once per tile. The frame budget charges that whole bound.
        [loop] for(uint work=0u;work<PARTITION_COUNT && pending>0u;work++){
            --pending;int node=todo[pending];float a=lows[pending],b=highs[pending];
            if(a>b || a>hit.distance)continue;
            float4 plane=partitionPlanes[node];
            int2 links=partitionChildren[node];
            precise float rate=dot(plane.xyz,d),value=dot(plane.xyz,o)+plane.w;
            float ca=a,cb=b;
            if(rate==0.0){
                if(value>0.0)links.x=-1;
                if(value<0.0)links.y=-1;
            }else{
                precise float t=-value/rate;
                if(rate<0.0)links=links.yx;
                if(t>b)links.y=-1;
                else if(t<a)links.x=-1;
                else{
                    ca=t;cb=t;
                    partitionConsider(pose,objectId,tick,spec.masked,origin,ray,localOrigin,localRay,begin,rayEnd,
                                      replica,1u+uint(node),t,(rate<0.0?1.0:-1.0)*plane.xyz,
                                      found,winnerReplica,winnerEvent,hit);
                }
            }
            // On a genuine directed crossing, the far interval starts
            // at ca and the near interval ends at cb. A coplanar ray has
            // no directed cut but retains both adjoining finite domains.
            if(links.y>=0){todo[pending]=links.y;lows[pending]=ca;highs[pending]=b;pending++;}
            if(links.x>=0){todo[pending]=links.x;lows[pending]=a;highs[pending]=cb;pending++;}
        }
    }
    return found;
}
