// Global projected discs and factorized screen bins. A block always owns
// exactly 64 consecutive velocity IDs, with a guarded partial final block.
// The 32 bins per axis are an acceleration granularity, not a capacity:
// two uint masks per bin encode every ID in the block. X/Y intersection
// yields a conservative candidate set; exact disc and depth tests follow.
#define PARTICLE_LANES (GROUP_X*GROUP_Y)
#define PARTICLE_CHUNK FILM_PARTICLE_CHUNK
#define PARTICLE_BINS 32u
uint screenBin(float coordinate,float extent){
    precise float scaled=clamp(coordinate,0.0,extent)*(float(PARTICLE_BINS)/extent);
    return min(PARTICLE_BINS-1u,(uint)scaled);
}
uint2 screenBins(float2 coordinate){
    return uint2(screenBin(coordinate.x,FRAME_WIDTH),screenBin(coordinate.y,FRAME_HEIGHT));
}
uint projectedEmitter(uint particle){
    // NFS1 ownership is contiguous, complete and ordered for this schedule.
    uint lo=0,hi=word(60)-1u,start=word(56);
    [loop] while(lo<hi){
        uint mid=lo+(hi-lo+1u)/2u;
        if(word(start+100u*mid)<=particle)lo=mid;else hi=mid-1u;
    }
    return start+100u*lo;
}
// Each lane owns its own packed X/Y intervals. Each output mask word
// has one writer. No divergent LDS atomics or append counters.
groupshared uint2 particleIntervals[64];
uint gatherParticleMask(uint wordIndex){
    uint axis=wordIndex>>6u;
    uint bin=(wordIndex>>1u)&31u;
    uint firstLane=(wordIndex&1u)*32u;
    uint mask=0u;
    [loop] for(uint bit=0;bit<32u;++bit){
        uint2 ranges=particleIntervals[firstLane+bit];
        uint span=axis==0u?ranges.x:ranges.y;
        uint lo=span&63u,hi=span>>6u;
        if(lo<=bin && bin<=hi)mask|=1u<<bit;
    }
    return mask;
}
[numthreads(GROUP_X,GROUP_Y,1)]
void FilmParticles(uint3 group:SV_GroupID,uint lane:SV_GroupIndex){
    uint base=group.z*preparedStride();
    uint particle=group.x*PARTICLE_LANES+lane;
    uint particleCount=word(68);
    // Empty interval: lo=32, hi=0. Includes inactive and padded lanes.
    uint2 intervals=uint2(32u,32u);
    if(particle<particleCount){
        uint a=projectedEmitter(particle);
        uint t=preparedScene.Load(base+52);
        uint action=preparedScene.Load(base+56);
        float4 disc=0;
        if(inWindow(word2(a+76),t)){
            uint3 layout=word3(a);
            uint i=particle-layout.x;
            Camera cam=readPreparedCamera(base);
            float3 f=normalize(cam.target-cam.eye),right=normalize(cross(f,cam.up)),up=normalize(cross(right,f));
            float tangent=tan(radians(cam.lens.x)*0.5);
            uint step=action/400u;
            uint ageSteps=(step+i)%layout.z;float age=float(ageSteps)/120;
            uint spawn=(step>=ageSteps?step-ageSteps:0)*400u;
            float3 origin=trackAt(a+16,word2(a+28),spawn);
            float3 velocity=vectorAt(word(64)+12u*particle);
            float drag=asfloat(word(a+48));float3 gravity=vectorAt(a+36);
            float3 p=origin+velocity*age*exp(-drag*age)+.5*gravity*age*age-cam.eye;
            float z=dot(p,f);
            if(z>=cam.lens.z && z<=cam.lens.w){
                float2 center=(.5+float2(dot(p,right)/cam.lens.y,-dot(p,up))/(2*tangent*z))*float2(FRAME_WIDTH,FRAME_HEIGHT);
                float2 sizes=asfloat(word2(a+52));
                float radius=max(.6,lerp(sizes.x,sizes.y,float(ageSteps)/layout.z)*FRAME_WIDTH/z);
                precise float2 low=center-radius,high=center+radius;
                // NaN endpoints fail the original exact tile-overlap test.
                // Infinite endpoints clamp to an edge or span all bins.
                if(all(low<=high)){
                    disc=float4(center,radius,z);
                    uint2 first=screenBins(low),last=screenBins(high);
                    // An adjacent-bin guard covers rounding at boundaries
                    // across independently compiled producer/consumer shaders.
                    first-=min(first,1u);last=min(last+1u,PARTICLE_BINS-1u);
                    intervals=first|(last<<6u);
                }
            }
        }
        preparedScene.Store4(base+preparedParticleOffset()+16u*particle,asuint(disc));
    }
    particleIntervals[lane]=intervals;
    GroupMemoryBarrierWithGroupSync();
    uint binBase=base+preparedParticleBinOffset()+512u*group.x;
    // Every bin is overwritten, even for an entirely inactive block.
    preparedScene.Store(binBase+4u*lane,gatherParticleMask(lane));
    preparedScene.Store(binBase+4u*(lane+PARTICLE_LANES),gatherParticleMask(lane+PARTICLE_LANES));
}

uint2 particleTileMask(uint base,uint chunk,uint2 first,uint2 last){
    uint a=base+preparedParticleBinOffset()+512u*chunk;
    uint2 x=0,y=0;
    [loop] for(uint b=first.x;b<=last.x;++b)x|=preparedScene.Load2(a+8u*b);
    [loop] for(uint b=first.y;b<=last.y;++b)y|=preparedScene.Load2(a+256u+8u*b);
    return x&y;
}
uint rangeMask(uint first,uint end,uint base){
    if(end<=base || first>=base+32u)return 0u;
    uint lo=max(first,base)-base,hi=min(end,base+32u)-base;
    // Mask the shift counts even if the backend speculates the guarded path.
    uint upper=0xffffffffu>>((32u-hi)&31u);
    return upper&(0xffffffffu<<(lo&31u));
}
// Raster lanes own disjoint tile slots until the unconditional post-dust
// barrier in the entry point. Identical read-only mask/disc addresses can
// be broadcast by the hardware. No data-dependent group rendezvous.
groupshared float maxCoverage[TILE_WIDTH*TILE_HEIGHT];
void applyDust(uint lane,uint2 group,int2 corner,uint t,uint stateBase,Camera cam){
    uint2 tileFirst=screenBins(float2(corner-1));
    uint2 tileLast=screenBins(float2(corner+int2(TILE_WIDTH,TILE_HEIGHT)+1));
    float3 f=normalize(cam.target-cam.eye),right=normalize(cross(f,cam.up)),up=normalize(cross(right,f));
    float tangent=tan(radians(cam.lens.x)*0.5);float2 raster=float2(FRAME_WIDTH,FRAME_HEIGHT);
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
        // Preserve the established emitter broad phase and authored order.
        // Bins only narrow the subsequent exact per-disc overlap test.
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
        uint firstParticle=layout.x,endParticle=layout.x+layout.y;
        uint firstChunk=firstParticle/PARTICLE_LANES,lastChunk=(endParticle-1u)/PARTICLE_LANES;
        [loop] for(uint slot=lane;slot<TILE_WIDTH*TILE_HEIGHT;slot+=PARTICLE_LANES)maxCoverage[slot]=0;
        [loop] for(uint chunk=firstChunk;chunk<=lastChunk;++chunk){
            uint first=chunk*PARTICLE_LANES;
            uint2 mask=particleTileMask(stateBase,chunk,tileFirst,tileLast);
            mask &= uint2(rangeMask(firstParticle,endParticle,first),rangeMask(firstParticle,endParticle,first+32u));
            // Iterate only set bits. The explicit ownership check also guards
            // the final partial block before any UAV load.
            [loop] for(uint wordIndex=0;wordIndex<2u;++wordIndex){
                uint bits=wordIndex==0u?mask.x:mask.y;
                [loop] while(bits!=0u){
                    uint i=first+32u*wordIndex+firstbitlow(bits);
                    bits&=bits-1u;
                    if(i<firstParticle || i>=endParticle || i>=word(68))continue;
                    float4 disc=asfloat(preparedScene.Load4(stateBase+preparedParticleOffset()+16u*i));
                    if(disc.z<=0 || !all(disc.xy+disc.z>=corner-1) ||
                       !all(disc.xy-disc.z<=corner+int2(TILE_WIDTH,TILE_HEIGHT)+1))continue;
                    [loop] for(uint slot=lane;slot<TILE_WIDTH*TILE_HEIGHT;slot+=PARTICLE_LANES){
                        float depth=tileDepth[slot]+depthBias;
                        if(disc.w<=depth){
                            float2 pixel=float2(corner+int2(slot%TILE_WIDTH,slot/TILE_WIDTH))+.5;
                            float2 delta=(pixel-disc.xy)/disc.z;
                            maxCoverage[slot]=max(maxCoverage[slot],.8*saturate(1-dot(delta,delta)));
                        }
                    }
                }
            }
        }
        [loop] for(uint slot=lane;slot<TILE_WIDTH*TILE_HEIGHT;slot+=PARTICLE_LANES)
            tile[slot]=lerp(tile[slot],tint,maxCoverage[slot]);
    }
}
