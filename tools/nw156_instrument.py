"""Instrument the emitted qualification HLSL, without editing shipping graph or NWP.
Every transformation is anchored to exactly one stock statement. All groups and
tile slots are recorded, separately for predecessor and current, to avoid losing
actual halo ownership or an unexpected prior q. A separate raw UAV is mandatory.
"""
def once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"NW156 shader anchor not unique: {old[:100]!r}")
    return source.replace(old, new, 1)

SAMPLE_DECL = """
RWByteAddressBuffer nw156Trace : register(u1);
static uint nw156Base;
static uint nw156Role;
static uint nw156Ray;
static bool nw156Active;
static bool nw156Bounce;
void nw156WallEnd(uint base, uint status, uint count, float t, float d, Hit h) {
    nw156Trace.Store2(base+8,uint2(status,count));
    nw156Trace.Store2(base+52,asuint(float2(t,d)));
    nw156Trace.Store2(base+68,uint2(h.objectId,asuint(h.distance)));
}
void nw156RayEnd(Hit h) {
    if(nw156Active) {
        nw156Trace.Store(nw156Ray+12,h.objectId==0xffffffffu?3u:4u);
        nw156Trace.Store4(nw156Ray+64,asuint(float4(h.position,h.distance)));
        nw156Trace.Store4(nw156Ray+80,uint4(asuint(h.normal),h.objectId));
    }
}
"""

def sample(source):
    # All selected stock source already has profile-specific regions removed.
    source=once(source,"float sdBox(float3 p,float3 halfSize) {",SAMPLE_DECL+"\nfloat sdBox(float3 p,float3 halfSize) {")
    source=once(source,"    float3 localOrigin=mul(pose.inverse,float4(origin,1)).xyz;",
        """    bool nw156Wall=nw156Active && (i==1u || i==2u);
    uint nw156WB=nw156Ray+96u+(i==2u?80u:0u);
    uint nw156Steps=0; float nw156LastT=0, nw156LastD=0;
    if(nw156Wall) {
        nw156Trace.Store4(nw156WB,uint4(0x156B0001u,i,1u,0u));
        nw156Trace.Store(nw156WB+60,asuint(hit.distance));
        nw156Trace.Store(nw156WB+64,hit.objectId);
    }
    float3 localOrigin=mul(pose.inverse,float4(origin,1)).xyz;""")
    source=once(source,"    float t=begin*scale, end=hit.distance*scale;",
        """    float t=begin*scale, end=hit.distance*scale;
    if(nw156Wall) {
        nw156Trace.Store4(nw156WB+16,asuint(float4(localOrigin,scale)));
        nw156Trace.Store4(nw156WB+32,asuint(float4(dir,t)));
        nw156Trace.Store(nw156WB+48,asuint(end));
    }""")
    source=once(source,"            if (localOrigin[iAxis]<pose.low[iAxis] || localOrigin[iAxis]>pose.high[iAxis]) return false;",
        """            if (localOrigin[iAxis]<pose.low[iAxis] || localOrigin[iAxis]>pose.high[iAxis]) {
                if(nw156Wall)nw156WallEnd(nw156WB,2u,nw156Steps,t,0,hit);
                return false;
            }""")
    source=once(source,"    [loop]\n    for (uint step=0;step<TRACE_STEPS && t<end;++step) {",
        """    if(nw156Wall) {
        nw156Trace.Store(nw156WB+44,asuint(t));nw156Trace.Store(nw156WB+48,asuint(end));
    }
    [loop]
    for (uint step=0;step<TRACE_STEPS && t<end;++step) {""")
    source=once(source,"        float d=abs(objectField(i,p));",
        """        float d=abs(objectField(i,p));
        nw156Steps=step+1u; nw156LastT=t; nw156LastD=d;""")
    source=once(source,"            hit.objectId=i;\n            return true;",
        """            hit.objectId=i;
            if(nw156Wall)nw156WallEnd(nw156WB,4u,nw156Steps,nw156LastT,nw156LastD,hit);
            return true;""")
    source=once(source,"    return false;\n}\n\nbool trace(", 
        """    if(nw156Wall)nw156WallEnd(nw156WB,3u,nw156Steps,nw156LastT,nw156LastD,hit);
    return false;
}

bool trace(""")
    source=once(source,"    if (begin>=hit.distance) return false;",
        """    nw156Ray=nw156Base+160u+nw156Role*256u;
    if(nw156Active) {
        nw156Trace.Store4(nw156Ray,uint4(0x156A0001u,nw156Role,ignored,1u));
        nw156Trace.Store4(nw156Ray+16,asuint(float4(origin,begin)));
        nw156Trace.Store4(nw156Ray+32,asuint(float4(ray,hit.distance)));
    }
    if (begin>=hit.distance) {
        if(nw156Active)nw156Trace.Store(nw156Ray+12,2u);
        return false;
    }""")
    source=once(source,"    uint rayCandidates=0u;",
        "    uint rayCandidates=0u; uint nw156Raw=0u, nw156Count=0u, nw156Invalid=0u;")
    source=once(source,"        uint index=query.CandidatePrimitiveIndex();\n        if (index<OBJECT_COUNT && index!=ignored) rayCandidates|=1u << index;",
        """        uint index=query.CandidatePrimitiveIndex();
        ++nw156Count;
        if(index<32u)nw156Raw|=1u<<index;
        if(index>=OBJECT_COUNT)++nw156Invalid;
        if (index<OBJECT_COUNT && index!=ignored) rayCandidates|=1u << index;""")
    source=once(source,"    [loop]\n    for (uint mask=rayCandidates;mask;mask &= mask-1u) {",
        """    if(nw156Active)nw156Trace.Store4(nw156Ray+48,uint4(nw156Raw,rayCandidates,nw156Count,nw156Invalid));
    [loop]
    for (uint mask=rayCandidates;mask;mask &= mask-1u) {""")
    source=once(source,"    return hit.objectId!=0xffffffffu;",
        "    nw156RayEnd(hit);\n    return hit.objectId!=0xffffffffu;")
    source=once(source,"        if (SHADOWS && trace(FILM_OBJECT_ARG hit.position+toward*4*EPS,toward,0,d-2*EPS,hit.objectId,occluder)) continue;",
        """        nw156Role=(nw156Bounce?4u:1u)+i;
        if (SHADOWS && trace(FILM_OBJECT_ARG hit.position+toward*4*EPS,toward,0,d-2*EPS,hit.objectId,occluder)) continue;""")
    source=once(source,"    if (trace(FILM_OBJECT_ARG cam.eye,ray,cam.lens.z/projection,cam.lens.w/projection,0xffffffffu,hit)) {",
        """    nw156Role=0u;nw156Bounce=false;
    if (trace(FILM_OBJECT_ARG cam.eye,ray,cam.lens.z/projection,cam.lens.w/projection,0xffffffffu,hit)) {""")
    source=once(source,"        color=direct(FILM_OBJECT_ARG hit,ray,t);",
        """        color=direct(FILM_OBJECT_ARG hit,ray,t);
        if(nw156Active)nw156Trace.Store4(nw156Base+112,asuint(float4(color,hit.distance)));""")
    source=once(source,"            if (trace(FILM_OBJECT_ARG hit.position+reflected*6*EPS,reflected,0,TRACE_LIMIT,hit.objectId,bounce))",
        """            nw156Role=3u;nw156Bounce=true;
            if (trace(FILM_OBJECT_ARG hit.position+reflected*6*EPS,reflected,0,TRACE_LIMIT,hit.objectId,bounce))""")
    source=once(source,"            color=lerp(color,radiance,m.response.y*(1-m.response.x*0.5));",
        """            if(nw156Active)nw156Trace.Store4(nw156Base+128,asuint(float4(radiance,m.response.y*(1-m.response.x*0.5))));
            color=lerp(color,radiance,m.response.y*(1-m.response.x*0.5));""")
    source=once(source,"    return dust(color,uv,depth,action,cam);",
        """    if(nw156Active)nw156Trace.Store4(nw156Base+96,asuint(float4(color,depth)));
    return dust(color,uv,depth,action,cam);""")
    source=once(source,"        float3 value=0;\n        float depth=1e20;",
        """        float3 value=0;
        float depth=1e20;
        nw156Active=(t==148400u || t==148800u);
        nw156Base=(((t==148800u?24u:0u)+group.y*6u+group.x)*100u+slot)*1696u;
        if(nw156Active) {
            nw156Trace.Store4(nw156Base,uint4(0x15650001u,t,action,lane));
            nw156Trace.Store4(nw156Base+16,uint4(asuint(pixelCoord),group.xy));
            nw156Trace.Store4(nw156Base+32,uint4(slot,all(pixelCoord>=0)&&pixelCoord.x<FRAME_WIDTH&&pixelCoord.y<FRAME_HEIGHT?1u:0u,0u,0u));
        }""")
    source=once(source,"        tile[slot]=value;",
        """        if(nw156Active)nw156Trace.Store4(nw156Base+48,asuint(float4(value,depth)));
        tile[slot]=value;""")
    source=once(source,"    color+=bloom*(BLOOM_GAIN/max(neighbors,1u));",
        """    nw156Active=(t==148400u || t==148800u);
    nw156Base=(((t==148800u?24u:0u)+group.y*6u+group.x)*100u+uint(local.x+local.y*TILE_WIDTH))*1696u;
    if(nw156Active)nw156Trace.Store4(nw156Base+64,uint4(asuint(bloom),neighbors));
    color+=bloom*(BLOOM_GAIN/max(neighbors,1u));""")
    source=once(source,"    outputImage.Store4((pixel.x+FRAME_WIDTH*pixel.y)*16,asuint(float4(color,tileDepth[local.x+local.y*TILE_WIDTH])));",
        """    if(nw156Active)nw156Trace.Store4(nw156Base+80,asuint(float4(color,tileDepth[local.x+local.y*TILE_WIDTH])));
    outputImage.Store4((pixel.x+FRAME_WIDTH*pixel.y)*16,asuint(float4(color,tileDepth[local.x+local.y*TILE_WIDTH])));""")
    return source

def feedback(source):
    source=once(source,"RWByteAddressBuffer outputImage : register(u0);","RWByteAddressBuffer outputImage : register(u0);\nRWByteAddressBuffer nw156Trace : register(u1);")
    source=once(source,"    uint tick = min(presentationTick, DURATION);",
        """    uint tick = min(presentationTick, DURATION);
    uint traceBase=8140800u+(id.x+id.y*WIDTH)*128u;
    nw156Trace.Store4(traceBase,uint4(0x156F0001u,tick,id.xy));
    nw156Trace.Store4(traceBase+16,asuint(float4(color,depth)));
    nw156Trace.Store4(traceBase+32,uint4(0u,0xffffffffu,0xffffffffu,0u));""")
    source=once(source,"                    if (all(prior>=0) && all(prior<1)) {",
        """                    nw156Trace.Store4(traceBase+48,uint4(asuint(prior),asuint(z),1u));
                    if (all(prior>=0) && all(prior<1)) {""")
    source=once(source,"                        if (abs(asfloat(previousFrame[word+3])-z) <= DEPTH_TOLERANCE) {",
        """                        float priorDepth=asfloat(previousFrame[word+3]);
                        nw156Trace.Store4(traceBase+32,uint4(1u,q,asuint(priorDepth)));
                        if (abs(priorDepth-z) <= DEPTH_TOLERANCE) {""")
    source=once(source,"                            color = lerp(color, old, WEIGHT);",
        """                            nw156Trace.Store(traceBase+32,2u);
                            nw156Trace.Store4(traceBase+64,asuint(float4(old,WEIGHT)));
                            color = lerp(color, old, WEIGHT);""")
    source=once(source,"    outputImage.Store4(p*4, asuint(float4(color,1)));",
        """    nw156Trace.Store4(traceBase+80,asuint(float4(color,1)));
    outputImage.Store4(p*4, asuint(float4(color,1)));""")
    return source
