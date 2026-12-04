"""Opt-in, single-dispatch AB replica-row traversal. No normal export calls this."""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
import tempfile

import nw03_compiler as compiler
import nw20_composition as composition
from nw21_partition import one
from nw21_primary_diagnostic import Delta, digest, write_header
import nw21_post_split_probe as post
import nwp_package as nwp

ROOT=Path(__file__).resolve().parents[1]
CUE=post.CUES[1]
MODES=("post-baseline","post-ab-row")
# This is intentionally not a general replacement for partition traversal. The
# exact ordinary shader/source and one reflected half-unit 2x2x2 layout bind it.
LAYOUT=("#define PARTITION_TILES 8u\n"
        "static const uint3 partitionRepeats=uint3(2,2,2);\n"
        "static const float3 partitionHalf=float3(0.5,0.5,0.5);\n")
LEAF_START="    [loop] for(uint order=0u;order<PARTITION_TILES;order++){"
LEAF_SLAB="""            float2 slab=(float2(-partitionHalf[axis],partitionHalf[axis])-o[axis])/d[axis];
            float a=min(slab.x,slab.y),b=max(slab.x,slab.y);
"""
ROW_HELPER="""float2 nw21RowSlab(float o,float d,float h){
    const float inf=asfloat(0x7f800000u);
    if(d==0.0)return float2(abs(o)>h?inf:-inf,inf);
    float2 slab=(float2(-h,h)-o)/d;
    return float2(min(slab.x,slab.y),max(slab.x,slab.y));
}

"""
ROW_START="""    const float3 d=float3(-localRay.x,localRay.yz);
    const float3 reflectedOrigin=float3(-localOrigin.x,localOrigin.yz);
    // A zero Y performs no division. Otherwise this conservative guard
    // rules out unordered/overflowing leaf-Y math in the row rejection
    // proof: |oY| <= 2^32 (+/- the exact half-unit center), |dY| >= 2^-32.
    const uint yDir=asuint(d.y)&0x7fffffffu;
    const bool boundedY=(asuint(reflectedOrigin.y)&0x7fffffffu)<=0x4f800000u
        && (yDir==0u || (yDir>=0x2f800000u && yDir<0x7f800000u));
    [loop] for(uint row=0u;row<4u;row++){
        uint2 xz=uint2(row%2u,row/2u);
        if(d.x<0)xz.x=1u-xz.x;
        if(d.z<0)xz.y=1u-xz.y;
        const float2 oXZ=reflectedOrigin.xz-(2.0*float2(xz)+1.0-float2(partitionRepeats.xz))*partitionHalf.xz;
        const float2 slabX=nw21RowSlab(oXZ.x,d.x,partitionHalf.x);
        const float2 slabZ=nw21RowSlab(oXZ.y,d.z,partitionHalf.z);
        const float rowLow=max(max(slabX.x,slabZ.x),begin);
        const float rowHigh=min(min(slabX.y,slabZ.y),rayEnd);
        // Closed domains and equal-distance hits are still live. If any
        // cached slab or clamp is NaN, do not infer a miss from its order.
        const bool ordered=all((asuint(float4(slabX,slabZ))&0x7fffffffu)<=0x7f800000u)
            && all((asuint(float3(begin,rayEnd,hit.distance))&0x7fffffffu)<=0x7f800000u);
        if(boundedY && ordered && (rowLow>rowHigh || rowLow>hit.distance))continue;
        [loop] for(uint lane=0u;lane<2u;lane++){
        const uint3 cell=uint3(xz.x,d.y<0?1u-lane:lane,xz.y);
        const uint replica=cell.y+partitionRepeats.y*(cell.x+partitionRepeats.x*cell.z);
        float3 o=float3(-localOrigin.x,localOrigin.yz)-(2.0*float3(cell)+1.0-float3(partitionRepeats))*partitionHalf;
"""
CACHED_SLAB="""            float a,b;
            if(axis==0){a=slabX.x;b=slabX.y;}
            else if(axis==2){a=slabZ.x;b=slabZ.y;}
            else{
                float2 slab=(float2(-partitionHalf[axis],partitionHalf[axis])-o[axis])/d[axis];
                a=min(slab.x,slab.y);b=max(slab.x,slab.y);
            }
"""


def require(ok,message):
    if not ok:
        raise ValueError("post AB row: "+message)


def candidate(source):
    """Only share X/Z within each contiguous Y pair, not a rounded new AABB."""
    require(source.count(LAYOUT)==1,"expected exact half-unit 2x2x2 layout")
    start=source.index("bool tracePartition(")
    end=source.index("bool traceObject(",start)
    trace=source[start:end]
    leaf=trace[trace.index(LEAF_START):trace.index("        float entry=")]
    require("float3 d=float3(-localRay.x,localRay.yz);" in leaf and
            "if(traversalRay.y<0)cell.y=partitionRepeats.y-1u-cell.y;" in leaf and
            "replica=cell.y+partitionRepeats.y*(cell.x+partitionRepeats.x*cell.z);" in leaf,
            "exact reflected near-first baseline is required")
    trace=one(trace,leaf,ROW_START)
    trace=one(trace,LEAF_SLAB,CACHED_SLAB)
    trace=one(trace,"    }\n    return found;\n}", "        }\n    }\n    return found;\n}")
    return source[:start]+ROW_HELPER+trace+source[end:]


def prepare(assets,header,dxc,*,dev=False):
    raw=(Path(assets)/"the_cube.nwp").read_bytes()
    sha=digest(raw)
    require(dev or sha==post.ORDINARY_NWP,"wrong ordinary UHD package")
    package=nwp.decode_package(raw,allow_dev=dev)
    film=composition.read(compiler.load_graph(ROOT/composition.GRAPH))
    require(package.audio_song==film.score,"ordinary score/transport changed")
    data,scratch,shaders,frame=post.program(film,CUE)
    schedule=post.check_schedule(package,CUE,data,scratch,frame)
    main=shaders[0]
    with tempfile.TemporaryDirectory(prefix="nw21-post-ab-row-") as path:
        def compile_shader(label,source):
            return compiler.compile_generated_shader(replace(main,hlsl=source),
                Path(path)/f"{label}.dxil",dxc_executable=str(dxc),optimization="O2",
                pinned_dxc_version=compiler.load_pinned_dxc_version(ROOT),
                allow_unpinned_dxc=dev)["blob"]
        ordinary=compile_shader("ordinary",main.hlsl)
        slot,=[s for s in package.shaders if s.shader_id==CUE.primary]
        require(ordinary==slot.blob and (dev or digest(ordinary)==CUE.primary_sha),
                "ordinary AB shader did not regenerate byte-identically")
        blob=compile_shader("row",candidate(main.hlsl))
        require(blob!=ordinary,"candidate is not a distinct shader container")
        nwp.decode_package(nwp.encode_package(replace(package,shaders=[
            replace(s,blob=blob) if s.shader_id==CUE.primary else s for s in package.shaders])),
            allow_dev=dev)
    delta=Delta(MODES[1],CUE.primary,digest(ordinary),blob)
    write_header(Path(header),sha,MODES,[delta])
    return {"ordinary_head":post.ORDINARY_HEAD,"ordinary_package_sha256":sha,
            "cues":{CUE.key:dict(index=CUE.index,tick=CUE.tick,sequence=list(CUE.sequence),
                primary=schedule["primary"],dispatches=schedule["dispatches"],present=schedule["present"],
                variants={f"{delta.mode}:{delta.id}":dict(ordinary=delta.original,replacement=digest(blob))})},
            "diagnostic_only":True,"additional_dispatches":0,
            "additional_uav_barriers":0,"additional_working_buffer_bytes":0,
            "previous_ordinary":post.PREVIOUS_ORDINARY["cues"][CUE.key]}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets",type=Path,required=True)
    parser.add_argument("--header",type=Path,required=True)
    parser.add_argument("--dxc",type=Path,required=True)
    parser.add_argument("--dev",action="store_true")
    args=parser.parse_args()
    print(json.dumps(prepare(args.assets,args.header,args.dxc,dev=args.dev),indent=2))
