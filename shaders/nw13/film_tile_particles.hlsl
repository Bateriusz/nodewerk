// A group holds one resource-planned chunk and per-pixel coverage,
// not an array sized by the total particles/emitters. No overflow/drop mode.
#define PARTICLE_LANES (GROUP_X*GROUP_Y)
#define PARTICLE_CHUNK FILM_PARTICLE_CHUNK
groupshared float4 dustList[PARTICLE_CHUNK];
groupshared uint dustCount;
groupshared float maxCoverage[TILE_WIDTH*TILE_HEIGHT];
void applyDust(uint lane,uint2 group,int2 corner,uint t,uint action,Camera cam){
    float3 f=normalize(cam.target-cam.eye),right=normalize(cross(f,cam.up)),up=normalize(cross(right,f));
    float tangent=tan(radians(cam.lens.x)*0.5);float2 raster=float2(FRAME_WIDTH,FRAME_HEIGHT);
    uint step=action/400u;
    uint changes=word(108),entries=word(60),firstRef=0;
    if(changes){
        uint records=word(104),lo=0,hi=changes-1;
        [loop] while(lo<hi){uint mid=lo+(hi-lo+1)/2;if(word(records+12*mid)<=t)lo=mid;else hi=mid-1;}
        uint2 batch=word2(records+12*lo+4);firstRef=batch.x;entries=batch.y;
    }
    [loop] for(uint j=0;j<entries;++j){
        uint e=changes?word(word(112)+4*(firstRef+j)):j;
        uint a=word(56)+100*e;
        if(!changes && !inWindow(word2(a+76),t))continue;
        // Reject entire emitters against the group's screen tile before loading
        // any seed/trajectory. A bound intersecting the near plane stays live.
        float4 bound=asfloat(word4(a+84));float3 offset=bound.xyz-cam.eye;float z=dot(offset,f);
        if(z+bound.w<cam.lens.z || z-bound.w>cam.lens.w)continue;
        if(z-bound.w>cam.lens.z){
            float2 xy=float2(dot(offset,right),-dot(offset,up));
            float2 q0=(xy-bound.w)/(z-bound.w),q1=(xy-bound.w)/(z+bound.w);
            float2 q2=(xy+bound.w)/(z-bound.w),q3=(xy+bound.w)/(z+bound.w);
            float2 lo=(.5+min(q0,q1)/(2*tangent*float2(cam.lens.y,1)))*raster;
            float2 hi=(.5+max(q2,q3)/(2*tangent*float2(cam.lens.y,1)))*raster;
            float pad=max(1,max(asfloat(word(a+52)),asfloat(word(a+56)))*FRAME_WIDTH/(z-bound.w))+2;
            if(any(hi+pad<corner) || any(lo-pad>corner+int2(TILE_WIDTH,TILE_HEIGHT)))continue;
        }
        uint3 layout=word3(a);
        float depthBias=asfloat(word(a+60));
        float3 tint=vectorAt(a+64);
        float drag=asfloat(word(a+48));
        float3 gravity=vectorAt(a+36);
        float2 sizes=asfloat(word2(a+52));
        uint2 originSpan=word2(a+28);
        uint velocityBase=word(64)+12*layout.x;
        [loop] for(uint slot=lane;slot<TILE_WIDTH*TILE_HEIGHT;slot+=PARTICLE_LANES)maxCoverage[slot]=0;
        GroupMemoryBarrierWithGroupSync();
        [loop] for(uint chunk=0;chunk<layout.y;chunk+=PARTICLE_CHUNK){
            if(lane==0)dustCount=0;
            GroupMemoryBarrierWithGroupSync();
            uint end=chunk+min(layout.y-chunk,(uint)PARTICLE_CHUNK);
            [loop] for(uint i=chunk+lane;i<end;i+=PARTICLE_LANES){
                uint ageSteps=(step+i)%layout.z; float age=float(ageSteps)/120;
                uint spawn=(step>=ageSteps?step-ageSteps:0)*400u;
                float3 origin=trackAt(a+16,originSpan,spawn);
                float3 velocity=vectorAt(velocityBase+12*i);
                float3 p=origin+velocity*age*exp(-drag*age)
                         +.5*gravity*age*age-cam.eye;
                float z=dot(p,f);
                if(z>=cam.lens.z && z<=cam.lens.w){
                    float2 center=(.5+float2(dot(p,right)/cam.lens.y,-dot(p,up))/(2*tangent*z))*raster;
                    float radius=max(.6,lerp(sizes.x,sizes.y,
                                           float(ageSteps)/layout.z)*FRAME_WIDTH/z);
                    if(all(center+radius>=corner-1) && all(center-radius<=corner+int2(TILE_WIDTH,TILE_HEIGHT)+1)){
                        uint index;InterlockedAdd(dustCount,1,index);dustList[index]=float4(center,radius,z);
                    }
                }
            }
            GroupMemoryBarrierWithGroupSync();
            [loop] for(uint slot=lane;slot<TILE_WIDTH*TILE_HEIGHT;slot+=PARTICLE_LANES){
                float2 pixel=float2(corner+int2(slot%TILE_WIDTH,slot/TILE_WIDTH))+.5;
                float coverage=maxCoverage[slot],depth=tileDepth[slot]+depthBias;
                [loop] for(uint item=0;item<dustCount;++item){
                    float4 disc=dustList[item];
                    if(disc.w<=depth){float2 delta=(pixel-disc.xy)/disc.z;
                        coverage=max(coverage,.8*saturate(1-dot(delta,delta)));}
                }
                maxCoverage[slot]=coverage;
            }
            GroupMemoryBarrierWithGroupSync();
        }
        [loop] for(uint slot=lane;slot<TILE_WIDTH*TILE_HEIGHT;slot+=PARTICLE_LANES)
            tile[slot]=lerp(tile[slot],tint,maxCoverage[slot]);
        GroupMemoryBarrierWithGroupSync();
    }
}
