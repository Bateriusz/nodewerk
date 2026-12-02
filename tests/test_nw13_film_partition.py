"""Finite directed partition contacts in ordinary film admission and emission."""
import base64
import json
import math
from pathlib import Path
import shutil
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))

import film_partition
import film_surfaces
import nw03_compiler as compiler
import nw13_film as film
from nw15.model import World,box,camera


ROOT_PLANE=(1.,0.,0.,0.,-1,-1)


def pack(rows=(ROOT_PLANE,),counts=(2,1,1)):
    return {"half":[.5,.5,.5],"replicas":list(counts),"plane_count":len(rows),
            "planes_le":base64.b64encode(b"".join(film_partition.RECORD.pack(*r) for r in rows)).decode()}


def shot(partition=None,*,resource=None,masked=True,half_x=1.):
    w=World("Directed compact finite partition",2)
    m=w.material("partition",(.75,.2,.1),specular=0.)
    w.add("partition",m,box(half_x,.5,.5))
    w.shots.append(camera("front",0,2,(-2,0,0),(0,0,0)))
    g,s=w.documents()
    r={"width":47,"height":27,"work_profile":"production-v1","samples":1,"max_steps":112,
       "max_distance":40,"epsilon":.002,"miss_radiance":[0.,0.,0.],"shadows":False,"reflection_bounces":0}
    if resource:
        r["resource_budget"]=resource
    production={"rendering":r,"analytic_surfaces":{
        "objects":{"partition":{"kind":"partition","masked":masked,"flat":True}},
        "partition":pack() if partition is None else partition,
        "field":{"center":[0.,0.,0.],"amplitude":.7,"radial_mode":"distance","bias":[0.,0.],
                 "visible":[.2,.45],"tint_interval":[.25,.4],"tint":[0.,0.,0.]},
        "ambient":[1.,1.,1.],"lights":[]}}
    d,issues=compiler.parse_graph_text(film.import_graph(g,s,production,source_name="partition.nwgraph"),
                                       source_name="partition.nwgraph")
    assert d and not issues
    return d,d.nodes["film"]


def test_partition_real_cpu_visible_cut_and_proxy_preserved():
    d,root=shot()
    o=film.FrameOracle(d,root)
    r=o.renderer
    assert r.trace((-2,0,0),(1,0,0)).distance==pytest.approx(1.5)
    hit=r.trace((-.4,0,0),(-1,0,0))
    assert hit.distance==pytest.approx(.1) and hit.normal==(1.,0.,0.)
    assert r.trace((-2,.55,0),(1,0,0)) is None
    r2=film.FrameOracle(*shot(masked=False)).renderer
    assert r2.trace((-2,0,0),(1,0,0)).distance==pytest.approx(1.)
    assert r2.trace((.6,0,0),(1,0,0)) is None # outgoing cube backface
    assert r2.trace((-.5,-2,0),(0,1,0)) # parallel with one cut, valid box entry
    pixels,depth,_=o.sample(0,(23,13,24,14))
    assert depth==pytest.approx([1.5]) and pixels[3]==1.
    shader=film.emit(d,root,entry_point="CSMain")
    assert "tracePartition(pose,s,i,tick" in shader and "PARTITION_COUNT 1u" in shader
    assert "if(links.y>=0)" in shader and "t>=begin && t<rayEnd" in shader

    # Exercise both box and cut events, a replica offset, and the exact
    # local normal after reflection. The callback rejects the nearer
    # face; the returned cut must retain those same world/model frames.
    part=film_partition.parse(pack(),4096)
    for reflected in (False,True):
        sign=-1. if reflected else 1.
        seen=[]
        def textured(world,local,normal):
            seen.append((world,local,normal))
            return local==(-.5*sign,.125,-.25) and normal==(-sign,0.,0.)
        answer=film_partition.intersect(
            part,(-2*sign,.125,-.25),(sign,0.,0.),
            (10.,20.,30.),(2.,0.,0.),0.,4.,textured,
            reflect_x=reflected,model_coordinates=True)
        assert answer==(1.5,(-.5*sign,.125,-.25),(-sign,0.,0.))
        assert seen==[
            ((12.,20.,30.),(-sign,.125,-.25),(-sign,0.,0.)),
            ((13.,20.,30.),(-.5*sign,.125,-.25),(-sign,0.,0.)),
        ]


def test_partition_admission_validates_exact_bounds_and_work():
    d,root=shot(); _,_,work=film.admit_film(d,root)
    assert work["analytic_partition_table_bytes"]==film_partition.TABLE_HEADER.size+24
    assert work["analytic_partition_records"]==1 and work["analytic_partition_stack"]==2
    assert work["analytic_partition_work"]>0
    variants=[
        (lambda:shot(half_x=.8),"conservative box envelope"),
        (lambda:shot(pack([(2.,0.,0.,0.,-1,-1)])),"normalized cuts"),
        (lambda:shot(pack([(1.,0.,0.,0.,1,1),ROOT_PLANE])),"single-parent tree"),
        (lambda:shot(pack([(1.,0.,0.,0.,0,-1)])),"single-parent tree"),
        (lambda:shot(pack([ROOT_PLANE,ROOT_PLANE])),"unreachable records"),
        (lambda:shot(resource={"max_scene_bytes":work["scene_table_bytes"]-1}),"immutable scene table bytes"),
        (lambda:shot(resource={"max_pixel_iterations":work["work_units"]-1}),"per-pixel iteration budget"),
    ]
    for build,message in variants:
        with pytest.raises(ValueError,match=message):
            film.admit_film(*build())
    too_deep=[(1.,0.,0.,0.,i+1,-1) for i in range(film_partition.MAX_STACK)]+[ROOT_PLANE]
    with pytest.raises(ValueError,match="bounded shader traversal depth"):
        film_partition.parse(pack(too_deep),1<<20)


def test_partition_closed_intervals_cover_only_finite_cut():
    p=film_partition.parse(pack([(1.,0.,0.,0.,1,2),(0.,1.,0.,0.,-1,-1),(0.,0.,1.,0.,-1,-1)],
                                 counts=(1,1,1)),4096)
    def trace(o,r,a,b,test):
        return film_partition.intersect(p,o,r,o,r,a,b,test)
    cut=trace((-.1,.1,0),(1,0,0),0,.2,lambda _:True)
    assert cut[0]==.1 and cut[2]==(-1.,0.,0.)
    assert trace((-.1,.1,0),(1,0,0),0,.1,lambda _:True) is None
    assert trace((-.1,.1,0),(1,0,0),.1,.2,lambda _:True)==cut
    # A finite child cut on its shared boundary may be reached by either
    # side; the coplanar parent creates no spurious event.
    seam=trace((0.,-.25,-.25),(0,1,1),0,.4,lambda _:True)
    assert seam[0]==.25 and seam[2]==(0.,-1.,0.)
    assert trace((.25,-.25,-.25),(0,1,1),0,.4,lambda _:True)[2]==(0.,0.,-1.)
    assert trace((-.1,.55,0),(1,0,0),0,.2,lambda _:True) is None


def test_partition_real_common_and_inline_lowering(tmp_path):
    if not (dxc:=shutil.which("dxc")):
        return
    d,root=shot()
    generated,issues=compiler.lower_to_fused_hlsl(d,target="cs_6_0")
    assert len(generated)==1 and not issues
    result=compiler.compile_generated_shader(generated[0],tmp_path/"partition.dxil",
                    dxc_executable=dxc,allow_unpinned_dxc=True)
    assert result["validation"]["valid"] and not result["validation"]["requires_ray_tracing"]
    inline=film.compile_inline_ray_payload(d,tmp_path/"inline",Path(dxc),allow_unpinned_dxc=True)
    assert inline["bounds_count"]==1 and inline["inline_shader_bytes"]>0
