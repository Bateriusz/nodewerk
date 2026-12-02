"""Ordered interval semantics and original NW-19 masked ray regressions."""
from __future__ import annotations

import itertools
import math
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import film_ray_analytic as analytic
import film_surface_mask
import nw03_compiler
import nw13_film
import nw13_geometry
import nw13_render as render
import nw13_scene


def node(name, op, params, *children):
    return {"id":name,"operator":"nw.geom."+op,"parameters":params,"children":children}


def plan(root):
    recipes={}
    def add(n):
        recipes[n["id"]]=n
        for c in n["children"]: add(c)
    add(root)
    return analytic.compile_plans(recipes,{root["id"]},byte_budget=1<<20).get(root["id"])


def test_closed_geometry_events_interior_tangent_coincident_and_exclusive():
    sphere=node("sphere","sphere",{"radius":1})
    source=plan(sphere)
    cast=lambda o,d,a,b,m:analytic.intersection(source,o,d,a,b,m)
    assert cast((0,0,0),(1,0,0),0,4,bool)==1  # inside, no synthetic entry at start
    assert cast((1,0,0),(0,0,1),0,4,lambda t:True)==0   # a tangent once
    calls=[]
    assert cast((1,0,-1),(0,0,1),0,4,lambda t:calls.append(t)) is None
    assert calls==[1]
    assert cast((0,0,-3),(0,0,1),0,2,lambda t:True) is None
    box=node("box","box",{"half_extents":[1,1,1]})
    move=node("move","translate",{"offset":[0,0,2]},box)
    union=plan(node("union","union",{},box,move))
    calls=[]
    assert analytic.intersection(union,(0,0,-3),(0,0,1),0,10,
                                 lambda t:calls.append(t) or t>=4)==6
    assert calls==[2,6]  # coincident exit/entry is not a union surface
    clipped=plan(node("contact","intersection",{},box,move))
    assert analytic.intersection(clipped,(0,0,-3),(0,0,1),0,10,lambda t:True)==4
    overlap=node("overlap","repeat",{"counts":[2,1,1],"spacing":[1,1,1]},box)
    assert plan(overlap) is None


def independent_boxes(origin, ray, extent, spacing, counts, clip=None):
    """Exhaustive per-box slab truth, no engine helper or DDA."""
    bands=[]
    for cell in itertools.product(*(range(-(n//2),n-n//2) for n in counts)):
        values=[]
        for o,d,h,c,s in zip(origin,ray,extent,cell,spacing,strict=True):
            left,right=c*s-h,c*s+h
            if d==0:
                if not left<=o<=right:break
            else:
                values.append(sorted(((left-o)/d,(right-o)/d)))
        else:
            lo=max(x[0] for x in values);hi=min(x[1] for x in values)
            if clip:lo,hi=max(lo,clip[0]),min(hi,clip[1])
            if lo<=hi:bands.append((lo,hi))
    return sorted(bands)


def test_dense_repeats_are_ordered_and_bound_work_by_crossed_cells():
    counts=(32,32,32);extent=(.19,.18,.17);spacing=(1.,1.,1.)
    root=node("dense","repeat",{"counts":counts,"spacing":spacing},
              node("cell","box",{"half_extents":extent}))
    program=plan(root)
    assert program.intervals==94  # not 32^3 and not a prototype array capacity
    rays=(((0,0,-36),(0,0,1)), ((-36,-36,-36),(1,1,1)),
          ((.5,-36,0),(0,1,0)), ((.5,36,0),(0,-1,0)),
          ((-36,-36,-35),(1,1,1)), ((0,0,0),(0,0,-1)))
    for origin,ray in rays:
        expected=[]
        for a,b in independent_boxes(origin,ray,extent,spacing,counts):
            for t in (a,) if a==b else (a,b):
                if 0<=t<60:expected.append(t)
        observed=[]
        result=analytic.intersection(program,origin,ray,0,60,
                                     lambda t:observed.append(t) or len(observed)==31)
        assert observed==pytest.approx(expected[:31],abs=1e-12)
        assert result==pytest.approx(expected[30]) if len(expected)>=31 else result is None


def original_ray(oracle,tick,x,y,name):
    renderer=oracle.renderer
    action=oracle.timing.at(tick)["action_tick"]
    cam=nw13_scene.camera_state(oracle.scene,tick,action_tick=action)
    forward=render._normalize(cam.forward)
    right=render._normalize(render._cross(forward,cam.up))
    up=render._normalize(render._cross(right,forward))
    factor=math.tan(math.radians(cam.fov_degrees)*.5)
    horiz=(2*(x+.5)/oracle.width-1)*factor*cam.aspect
    vert=(1-2*(y+.5)/oracle.height)*factor
    ray=render._normalize(tuple(a+horiz*b+vert*c for a,b,c in zip(forward,right,up)))
    projection=render._dot(ray,forward);near=cam.near/projection
    far=min(cam.far/projection,renderer.max_distance)
    start=tuple(a+b*near for a,b in zip(cam.position,ray))
    subject=next(obj for obj in renderer._objects_at(action) if obj.object_id==name)
    o,d=renderer._local_ray(subject,start,ray)
    scale=render._length(render.transform_direction(subject.inverse,ray))
    mask=oracle.scene.materials[subject.material].surface_mask
    def covered(t):
        point=tuple(a+b*t/scale for a,b in zip(start,ray))
        return film_surface_mask.weight(mask,point,action) is not None
    return subject,o,d,(far-near)*scale,covered


def _frozen_r14_lattice_k(tmp_path):
    """Compile the two original R14 lattice objects with their exact test pose.

    The new source-derived production shot deliberately changes these.
    These values are the prior public graph's editable recipe, material and
    interpolated camera at the witness, never validation captures or results.
    """
    from nw15.model import World, ball, box, camera, repeated, scale, shape, turn
    world=World("R14 lattice K geometry control",28)
    material=world.material("carrier",(.41,.63,.048),roughness=.43,metallic=.12,specular=.30)
    offsets=((-2.5,1.6,192.7),(2.3,-1.4,190.2),(.3,2.7,194.1),(.2,-1.6,194.2))
    directions=((1.3,-.4,.8),(.7,.82,-1.2),(1.2,.45,.83),(-.78,-.31,1.44))
    strengths=(1.1,.84,-.32,1.07)
    source_specs=[{"center":list(p),"core":1.+.12*(i%3),"strength":strengths[i],
                  "motion":{"amplitude":list(directions[i]),"period_ticks":102857 if i%2==0 else 123429,
                            "phase_turns":i*.25}} for i,p in enumerate(offsets)]
    world.materials[0]["surface_mask"]={"sources":source_specs,"mode":"repeat","scale":2.42,"bias":.13,
                                       "window":[.18,.67],"edge_width":.05,"edge_tint":[.81,.98,.18]}
    for id,axis,angle in (("lattice_b_web_01","x",85),("lattice_b_web_02","y",90)):
        plates=repeated(box(4.,3.3,.028),(1,1,13),(1.,1.,.52))
        clip=scale(ball(1),3.7,2.64,3.3)
        world.add(id,material,shape("intersection",turn(plates,axis,angle),clip),(0,0,192),rotation=(3,8,2))
    pose=camera("lattice_b",0,28,(-.31230293715535223,1.788418391592752,185.36445126134183),
                (.29662451041206067,.04030440322568179,192.1780768372723),fov=44)
    pose["projection"].update(near=.04,far=50,aspect=1.777777778)
    world.shots.append(pose)
    geometry,scene=world.documents()
    scene["bounds"]={"minimum":[-26,-40,164],"maximum":[26,28,220]}
    production={"rendering":{"width":1920,"height":1080,"work_profile":"production-v1","samples":1,
          "max_steps":112,"max_distance":50,"shadows":False,"reflection_bounces":0,"epsilon":.002,
          "miss_radiance":[.0,.0,.0]}}
    path=tmp_path/"r14-lattice-k.nwgraph"
    path.write_text(nw13_film.import_graph(geometry,scene,production,source_name=str(path)),encoding="utf-8")
    graph=nw03_compiler.load_graph(path)
    return nw13_film.FrameOracle(graph,graph.nodes["film"])


def test_original_cube_K_against_independent_analytic_interval_truth(tmp_path):
    doc=nw03_compiler.load_graph(ROOT/"productions/nw19/the-cube.nwgraph")
    approach=nw13_film.FrameOracle(doc,doc.nodes["film"])
    lattice=_frozen_r14_lattice_k(tmp_path)
    # Public original witnesses, not the enlarged validation-J geometry.
    cases=((480000,748,300,"approach_web_00",9.514165025453083,9.51506131931941),
           (1080000,1084,996,"lattice_b_web_02",7.805410541584872,7.818500929548292),
           (1080000,1144,996,"lattice_b_web_01",8.03974721851308,None))
    for tick,x,y,name,sdf_hit,expected in cases:
        oracle=approach if name.startswith("approach_") else lattice
        r=oracle.renderer
        assert r.max_steps==112
        subject,o,d,limit,coverage=original_ray(oracle,tick,x,y,name)
        assert r._march_bounded(subject.node,o,d,limit,coverage=coverage)==(None,True)
        for steps in (448,8192):
            r.max_steps=steps
            assert r._march_node(subject.node,o,d,limit,coverage=coverage)[0]==pytest.approx(sdf_hit,abs=1e-12)
        r.max_steps=112
        plate_source,ellipsoid=subject.node["children"]
        if plate_source["operator"]=="nw.geom.rotate":
            deg=math.radians(plate_source["parameters"]["degrees"])
            c,s=math.cos(deg),math.sin(deg)
            # Authored inverse rotation in the source repeat coordinates.
            assert plate_source["parameters"]["axis"] in ("x","y")
            def inv(v):
                return (c*v[0]-s*v[2],v[1],s*v[0]+c*v[2]) if plate_source["parameters"]["axis"]=="y" else (v[0],c*v[1]+s*v[2],c*v[2]-s*v[1])
            po,pd=inv(o),inv(d)
            repeated=plate_source["children"][0]
        else:
            po,pd=o,d
            repeated=plate_source
        rad=ellipsoid["parameters"]["scale"]
        q=tuple(a/b for a,b in zip(o,rad));v=tuple(a/b for a,b in zip(d,rad))
        aa=sum(t*t for t in v);bb=sum(a*b for a,b in zip(q,v));cc=sum(t*t for t in q)-1
        root=math.sqrt(bb*bb-aa*cc)
        ellipsoid_clip=((-bb-root)/aa,(-bb+root)/aa)
        windows=independent_boxes(po,pd,repeated["children"][0]["parameters"]["half_extents"],
                                  repeated["parameters"]["spacing"],repeated["parameters"]["counts"],
                                  ellipsoid_clip)
        truth=next((t for interval in windows for t in interval if 0<=t<limit and coverage(t)),None)
        ray_result=r._trace_masked_object(subject.node,o,d,limit,coverage)
        if expected is None:
            # SDF accepts this nonboundary after the convex clipping solid ends.
            assert sdf_hit>ellipsoid_clip[1]
            assert nw13_geometry.evaluate_node(subject.node,tuple(a+b*sdf_hit for a,b in zip(o,d)))>0
            assert truth is ray_result is None
        else:
            assert truth==pytest.approx(expected,abs=1e-8)
            assert ray_result[0]==pytest.approx(truth,abs=1e-8)
        assert r.incomplete_ray_searches==0
        # Same-tick ROI through the public oracle, not the enlarged experiment.
        region=oracle.render_crop(tick,(x-1,y-1,x+2,y+2))
        assert len(region)==36 and all(math.isfinite(v) for v in region) and min(region[3::4])==1


def test_masked_deformed_field_reports_incomplete_without_changing_watchdog(tmp_path):
    from nw15.model import World, camera, shape
    world=World("Unsupported displacement watchdog proof",1)
    mat=world.material("visible",(.5,.2,.1),specular=0)
    world.add("deformed",mat,shape("displace",shape("sphere",radius=1.),seed=12,amplitude=.07,frequency=30))
    world.shots.append(camera("proof",0,1,(0,0,-8),(0,0,0)))
    graph,root=masked_graph(tmp_path,world,1)
    oracle=nw13_film.FrameOracle(graph,root);r=oracle.renderer
    deformed=r.geometry_index[oracle.scene.objects["deformed"].geometry]
    assert deformed["id"] not in r.analytic_plans
    assert deformed["id"] not in r.mask_envelopes
    d=(0.,0.,1.)
    assert r._march_bounded(deformed,(0,0,-8),d,50,coverage=lambda t:False)==(None,True)
    assert r._march_bounded(deformed,(8,8,8),d,50,coverage=lambda t:False)==(None,False)
    assert r._trace_masked_object(deformed,(0,0,-8),d,50,lambda t:False) is None
    assert r.incomplete_ray_searches==1
    assert r._trace_masked_object(deformed,(8,8,8),d,50,lambda t:True) is None
    assert r.incomplete_ray_searches==1 and r.max_steps==1
    hlsl=nw13_film.emit(graph,graph.nodes["film"],entry_point="Main")
    assert "filmSearchIncomplete=true" in hlsl and "float4(color,-1.0)" in hlsl
    source=(ROOT/"src/player/package_player.cpp").read_text()
    assert "film_ray_search_incomplete" in source and "ComputeVerificationFailed" in source


def test_cube_fallback_proof_witnesses_are_resolved_at_original_watchdog(tmp_path):
    import struct
    import nw13_physical_film as handoff

    graph=nw03_compiler.load_graph(ROOT/"productions/nw19/the-cube.nwgraph")
    oracle=nw13_film.FrameOracle(graph,graph.nodes["film"])
    assert oracle.renderer.max_steps==112
    # The four old Tilt coordinates guard the historical carrier below.
    # The live Tilt's wide post belongs to the full-HD production proof and
    # a focused authoring preview control, not these fallback-only crops.
    regions=[(t,(952,536,968,544)) for t in (5060582,6253728)]
    regions += [(t,(960,720,964,724)) for t in (4608010,5060582,6253728)]
    regions += [(6253728,(1084,996,1086,998))]
    regions += [(740573,(1440,540,1444,544))]  # uncertainty on the infinite line lies behind this ray
    regions += [(6253728,(800,450,801,451))]  # independent determinant decides the repeated clipping sphere
    regions += [(6253728,(x,y,x+1,y+1)) for x,y in
                ((1518,90),(1520,90),(1522,90),(1520,270),(1520,450),(1500,228),(1500,252))]
    for i,(tick,rect) in enumerate(regions):
        pixels=oracle.render_crop(tick,rect)
        output=tmp_path/f"{i}.rgba32f"
        output.write_bytes(struct.pack(f"<{len(pixels)}f",*pixels))
        assert len(handoff.read_frame(output,[rect[2]-rect[0],rect[3]-rect[1]]))==len(pixels)


def test_original_b1a_tilt_fallback_crops_keep_the_old_carrier(tmp_path):
    import json
    import struct
    import nw13_physical_film as handoff

    # These are original bent/repeated/CSG objects and their original absolute
    # tracks, not the current source-derived thin Tilt carrier. Unrelated
    # cells are omitted and the one camera covers this test's whole clock.
    raw=(ROOT/"tests/fixtures/nw19/b1a-tilt-crop.json").read_bytes()
    snapshot=json.loads(raw)
    assert snapshot["format"]=="nw19.historical-tilt-regression"
    path=tmp_path/"b1a-tilt-crop.nwgraph"
    text=nw13_film.import_graph(snapshot["geometry"],snapshot["scene"],snapshot["production"],source_name=str(path))
    path.write_text(text,encoding="utf-8",newline="\n")
    graph=nw03_compiler.load_graph(path)
    assert all(graph.nodes[key].operator_id=="nw.geom.intersection" for key in ("tilt_web_00","tilt_web_01","tilt_web_02"))
    oracle=nw13_film.FrameOracle(graph,graph.nodes["film"])
    assert oracle.renderer.max_steps==112
    for i,(tick,rect) in enumerate(((1316574,(952,536,968,544)),(1481146,(952,536,968,544)),
                                  (1645717,(1439,270,1440,271)),(1316574,(960,540,964,544)))):
        pixels=oracle.render_crop(tick,rect)
        output=tmp_path/f"previous-tilt-{i}.rgba32f"
        output.write_bytes(struct.pack(f"<{len(pixels)}f",*pixels))
        handoff.read_frame(output,[rect[2]-rect[0],rect[3]-rect[1]])


def test_certified_bends_refuse_bad_projection_and_unresolved_repetition():
    primitive=node("plate","box",{"half_extents":[4,3.3,.028]})
    repeat=node("repeat","repeat",{"counts":[1,1,13],"spacing":[1.,1.,.52]},primitive)
    bend=node("bend","bend",{"half_width":3.,"max_degrees":24.},repeat)
    rotated=node("rotated","rotate",{"axis":"x","degrees":85.},bend)
    ball=node("ball","sphere",{"radius":1.})
    good=node("ellipsoid","scale",{"scale":[3.7,2.64,3.3]},ball)
    wide=node("outside","scale",{"scale":[3.7,2.64,3.35]},ball)
    assert plan(node("clip","intersection",{},rotated,good))
    assert plan(node("noProof","intersection",{},rotated,wide)) is None
    cell=node("tiny","box",{"half_extents":[.499999999,.1,.1]})
    assert plan(node("inexact","repeat",{"counts":[32,1,1],"spacing":[1.,1.,1.]},cell)) is None


def test_convex_subtraction_retains_tangencies_and_orders_disjoint_holes():
    outer=node("outer","box",{"half_extents":[5,1,1]})
    ball=node("hole","sphere",{"radius":.5})
    holes=node("holes","repeat",{"counts":[3,1,1],"spacing":[2.,1.,1.]},ball)
    program=plan(node("shell","subtract",{},outer,holes))
    for y,expected in ((0.,[1.,3.5,4.5,5.5,6.5,7.5,8.5,11.]),
                       (.5,[1.,4.,6.,8.,11.])):
        dates=[]
        assert analytic.intersection(program,(-6,y,0),(1,0,0),0,20,lambda t:dates.append(t)) is None
        assert dates==expected
    # Origin lies within a cut cavity. The escape surface, not a synthetic
    # entry at the caller's start, is the next boundary.
    assert analytic.intersection(program,(0,0,0),(1,0,0),0,3,lambda t:True)==.5


def test_exact_touching_csg_surface_has_finite_deterministic_shading(tmp_path):
    from nw15.model import World, box, camera, move, shape
    world=World("Contact proof",1)
    mat=world.material("visible",(.5,.2,.1),specular=0)
    world.materials[0]["surface_mask"]={"sources":[{"center":[0,0,1],"core":1,"strength":0}],"mode":"linear",
        "scale":1,"bias":.5,"window":[0.,1.],"edge_width":0.,"edge_tint":[1.,0.,1.]}
    first=box(1,1,1)
    world.add("contact",mat,shape("intersection",first,move(box(1,1,1),0,0,2)))
    world.shots.append(camera("proof",0,1,(0,0,-3),(0,0,0)))
    world.lamp("light",(0,0,-2),(1,1,1),10,20)
    geo,scene=world.documents()
    prod={"rendering":{"width":47,"height":27,"work_profile":"production-v1","samples":1,"max_steps":112,
          "max_distance":20,"shadows":True,"reflection_bounces":0,"epsilon":.002,"miss_radiance":[.0,.0,.0]}}
    path=tmp_path/"contact.nwgraph"
    path.write_text(nw13_film.import_graph(geo,scene,prod,source_name=str(path)),encoding="utf-8")
    graph=nw03_compiler.load_graph(path);root=graph.nodes["film"]
    oracle=nw13_film.FrameOracle(graph,root)
    hit=oracle.renderer.trace((0.,0.,-3.),(0.,0.,1.))
    assert hit.position==(0.,0.,1.) and hit.normal==(0.,0.,0.)
    assert oracle.renderer.shade(hit,(0.,0.,1.))==pytest.approx([.045,.033,.029])
    assert oracle.render_crop(0,(23,13,24,14))==pytest.approx([.045,.033,.029,1.])
    hlsl=nw13_film.emit(graph,root,entry_point="Main")
    assert "hit.normal=float3(0,0,0)" in hlsl and "worldNorm>1e-24" in hlsl


def masked_graph(tmp_path,world,steps=112,**options):
    world.materials[0]["surface_mask"]={"sources":[{"center":[0,0,1],"core":1,"strength":0}],"mode":"linear",
        "scale":1,"bias":.5,"window":[0.,1.],"edge_width":0.,"edge_tint":[1.,0.,1.]}
    geo,scene=world.documents()
    prod={"rendering":{"width":47,"height":27,"work_profile":"production-v1","samples":1,"max_steps":steps,
          "max_distance":20,"shadows":False,"reflection_bounces":0,"epsilon":.002,
          "miss_radiance":[.0,.0,.0],**options}}
    path=tmp_path/"proof.nwgraph"
    path.write_text(nw13_film.import_graph(geo,scene,prod,source_name=str(path)),encoding="utf-8")
    graph=nw03_compiler.load_graph(path)
    return graph,graph.nodes["film"]


def test_subtraction_observes_closed_base_exit_and_open_hole_faces(tmp_path):
    from nw15.model import World, box, camera, shape
    base=node("base","translate",{"offset":[-6.,0.,0.]},node("box","box",{"half_extents":[1.,1.,1.]}))
    repeated=node("row","repeat",{"counts":[2,1,1],"spacing":[5.5,1.,1.]},
                  node("slot","box",{"half_extents":[2.,1.,1.]}))
    holes=node("holes","translate",{"offset":[-.5,0.,0.]},repeated)
    clipped=plan(node("clip","subtract",{},base,holes))
    # The ray starts on the base exit, strictly INSIDE the first hole.
    assert analytic.intersection(clipped,(-7.,0.,0.),(-1.,0.,0.),0.,9.,lambda _:True) is None
    # Near the cavity wall, t=0 remains eligible; the caller's upper end
    # still never becomes an event (even for an exact exit).
    assert analytic.intersection(clipped,(-7.,0.,0.),(1.,0.,0.),0.,1.,lambda _:True) is None
    raw=plan(node("other","subtract",{},node("outer","box",{"half_extents":[1.,1.,1.]}),
                  node("hole","box",{"half_extents":[2.,.5,.5]})))
    with pytest.raises(analytic.Indeterminate):
        analytic.intersection(raw,(-3.,.5,0.),(1.,0.,0.),0.,9.,lambda _:True)
    world=World("Coplanar subtraction proof",1)
    mat=world.material("masked",(.5,.2,.1),specular=0)
    world.add("solid",mat,shape("subtract",box(1,1,1),box(2,.5,.5)))
    world.shots.append(camera("proof",0,1,(-3,.5,0),(0,.5,0)))
    graph,root=masked_graph(tmp_path,world);r=nw13_film.FrameOracle(graph,root).renderer
    assert r.trace((-3.,.49,0.),(1.,0.,0.)) is None
    assert r.trace((-3.,.5,0.),(1.,0.,0.)).distance==pytest.approx(2.,abs=.002)
    assert r.trace((-3.,.51,0.),(1.,0.,0.)).distance==2.
    assert r.incomplete_ray_searches==0


def test_actual_admission_retains_bounded_fallback_after_plan_budget_drop(tmp_path):
    from nw15.model import World, box, camera, move, shape
    world=World("Compact-plan memory proof",1)
    mat=world.material("masked",(.5,.2,.1),specular=0)
    geom=box(.2,.2,.2)
    for _ in range(15):
        geom=move(geom,.001,0,0)
    world.add("a_chain",mat,geom)
    world.add("z_repeat",mat,shape("repeat",box(.2,.2,.2),counts=[3,1,1],spacing=[1.,1.,1.]),(0,0,3))
    world.shots.append(camera("proof",0,1,(0,0,-5),(0,0,0)))
    for budget in (3392,3500):
        graph,root=masked_graph(tmp_path,world,resource_budget={"max_scene_bytes":budget})
        (_,_,_,scene,_,_),_,report=nw13_film.admit_film(graph,root)
        assert report["scene_table_bytes"]==672
        assert ("z_repeat" in scene.film_analytic_plans)==(budget==3500)
        assert report["analytic_constant_bytes"]==(424 if budget==3500 else 392)
        renderer=nw13_film.FrameOracle(graph,root).renderer
        assert renderer.trace((0.,0.,1.),(0.,0.,1.)).object_id=="z_repeat"
        assert renderer.unresolved_rays==0


def test_unresolved_distance_uses_certified_interval_instead_of_broad_slab(tmp_path):
    import json
    from nw15.model import World, box, camera, shape, turn
    origin,ray=((-1.,0.,-5.),(0.,0.,1.))
    for z,expected in ((-1,1.),(3,-1.)):
        world=World("Certified unresolved distance proof",1)
        masked=world.material("filtered",(.5,.2,.1),specular=0)
        opaque=world.material("opaque",(.1,.4,.6),specular=0)
        world.add("filtered",masked,turn(shape("displace",box(2,1,.12),seed=12,amplitude=.07,frequency=30),"y",45))
        world.add("opaque",opaque,box(.2,.2,.2),(-1,0,z))
        world.shots.append(camera("proof",0,1,origin,(-1,0,0)))
        graph,root=masked_graph(tmp_path,world,8)
        # Keep this a true unresolved test after adding the certified root
        # path: sine is a valid point mask but not an interval certificate.
        fixture=json.loads(root.params["scene"][0])
        fixture["materials"][0]["surface_mask"].update(mode="sine",bias=.125,window=[0.,1.])
        root.params["scene"]=[json.dumps(fixture)]
        oracle=nw13_film.FrameOracle(graph,root);r=oracle.renderer
        subject=next(x for x in r._objects_at(0) if x.object_id=="filtered")
        o,d=r._local_ray(subject,origin,ray)
        hit,lower=r._masked_search(subject.node,o,d,20.,lambda _:True)
        assert hit is None and lower==pytest.approx(5.72845,abs=1e-5)
        broad=nw13_geometry.ray_interval(r.field_domains[subject.node["id"]],o,d,0.,20.)
        assert broad[0]<3.7996<lower
        assert r.trace(origin,ray).distance==pytest.approx(z+4.7996)
        assert r.unresolved_rays==(expected<0)
        assert oracle.render_crop(0,(23,13,24,14))[3]==expected


def test_noise_cell_refinement_never_claims_an_unresolved_cell_boundary():
    box=node("primitive","box",{"half_extents":[2.,1.,.12]})
    noisy=node("noise","displace",{"seed":12,"amplitude":.07,"frequency":30.},box)
    env=analytic.fallback_envelope(noisy)
    for inside in (-.99,-.01,.01,.99):
        for velocity in (-1.,1.):
            o=(inside/30,.33/30,.51/30);d=(velocity,0.,0.)
            bound=analytic.local_noise_step((env,o,d),0.,10.)
            edge=(math.floor(inside)+(.0 if velocity<0 else 1.)-inside)/30/velocity
            assert 0<bound<edge
            assert math.floor((o[0]+bound*velocity)*30)==math.floor(inside)
    assert analytic.local_noise_step((env,(0.,0.,0.),(1.,0.,0.)),0.,1.)==0.
    assert analytic.local_noise_step((env,(2**23/30,.33/30,.51/30),(1.,0.,0.)),0.,1.)==0.


def test_masked_coplanar_face_with_interior_coverage_is_not_a_clean_miss(tmp_path):
    import json
    from nw15.model import World, box, camera
    world=World("Continuous coplanar mask proof",1)
    mat=world.material("visible",(.5,.2,.1),specular=0)
    world.add("face",mat,box(.02,1,1))
    world.shots.append(camera("proof",0,1,(-.1,1,0),(0,1,0)))
    graph,root=masked_graph(tmp_path,world)
    scene=json.loads(root.params["scene"][0]);mask=scene["materials"][0]["surface_mask"]
    mask.update(sources=[{"center":[0,1,0],"core":.003,"strength":1}],bias=0,window=[.75,1.])
    root.params["scene"]=[json.dumps(scene)]
    r=nw13_film.FrameOracle(graph,root).renderer
    actual=r.scene.materials["visible"].surface_mask
    assert film_surface_mask.weight(actual,(-.02,1,0),0) is None
    assert film_surface_mask.weight(actual,(0,1,0),0)==0.
    assert r.trace((-.1,1.,0.),(1.,0.,0.)) is None  # preview can remain unresolved
    assert r.incomplete_ray_searches==1 and r.unresolved_rays==1
    hlsl=nw13_film.emit(graph,root,entry_point="Main")
    assert "MASK_ANALYTIC_CONTACT" in hlsl and "if(d==0.0){" in hlsl and "contactPending" in hlsl


def test_interval_certificate_preserves_known_covered_boundaries_and_wrap():
    import film_ray_intervals as cert
    spec={"sources":[{"center":[0,0,0],"core":.5,"strength":.9,
        "motion":{"amplitude":[.25,0,0],"period_ticks":8,"phase_turns":0}},
        {"center":[1,0,0],"core":.3,"strength":-.4}],"mode":"repeat",
        "scale":1.35,"bias":-.27,"window":[.1,.8],"edge_width":.02,"edge_tint":[1,0,0]}
    mask=film_surface_mask.parse(spec);certificates=0;possible=0
    for tick in (0,1,2,4,7):
        for k in range(-8,8):
            a,b=k/4,k/4+.22
            # Weight is the real point implementation, not interval math.
            samples=[film_surface_mask.weight(mask,(a+(b-a)*i/24,.25,.2),tick) for i in range(25)]
            proof=cert.mask_rejects_segment(mask,(0.,.25,.2),(1.,0.,0.),1.,tick,a,b)
            if proof:
                assert all(v is None for v in samples)
                certificates+=1
            if any(v is not None for v in samples):
                assert not proof
                possible+=1
    assert certificates>=10 and possible>=10
    # Across a repeat seam, both wrap ranges are possible, regardless
    # of arithmetic order or where a shaded edge falls.
    spec.update(mode="repeat",scale=1.,bias=-1.,window=[0.,.01],edge_width=0)
    spec["sources"]=[{"center":[0,0,0],"core":1.,"strength":1.}]
    seam=film_surface_mask.parse(spec)
    assert film_surface_mask.weight(seam,(1.,0.,0.),0)==0.
    assert not cert.mask_rejects_segment(seam,(0.,0.,0.),(1.,0.,0.),1.,0,.999,1.001)
    spec.update(mode="sine",window=[-.1,.1])
    assert not cert.mask_rejects_segment(film_surface_mask.parse(spec),(0.,0.,0.),(1.,0.,0.),1.,0,200.,201.)


def test_displaced_ray_certificate_has_two_sided_cell_and_finite_budget():
    import film_ray_intervals as cert
    base=node("base","box",{"half_extents":[1.,1.,.12]})
    noisy=node("body","displace",{"amplitude":.07,"frequency":4.,"seed":658},base)
    env=analytic.fallback_envelope(noisy)
    # This span straddles the authored noise lattice at x=-.25.
    o,d=(-.253,.1,.4),(1.,0.,0.)
    allowance=[cert.CELL_LIMIT]
    assert cert.displaced_box_outside(env,o,d,0.,.01,.002,allowance)
    assert allowance[0]==cert.CELL_LIMIT-2
    checked=[]
    assert cert.proves_interval_disjoint(env,o,d,0.,.01,.002,lambda a,b:checked.append((a,b)) or False)
    assert checked==[(0.,.01)]
    left,no_discard=(-.251,.1,-.24),(0.,0.,1.)
    assert not cert.proves_interval_disjoint(env,left,no_discard,0.,.5,.002,lambda a,b:False)
    assert cert.proves_interval_disjoint(env,left,no_discard,0.,.5,.002,lambda a,b:True)
    outside=cert._noise_interval(((1e9,1e9),(0.,1.),(0.,1.)),1.,0,[4])
    assert outside==(-math.inf,math.inf)


def test_true_contour_certificate_distinguishes_phantom_band_and_real_crossing(tmp_path):
    import film_ray_intervals as cert
    from nw15.model import World, box, camera, shape
    base=node("base","box",{"half_extents":[1.,.5,.5]})
    env=analytic.fallback_envelope(node("body","displace",{"amplitude":.001,"frequency":4.,"seed":658},base))
    world=World("No false true-contour rejection",1)
    mat=world.material("visible",(.5,.2,.1),specular=0)
    world.add("box",mat,shape("displace",box(1,.5,.5),amplitude=.001,frequency=4.,seed=658))
    world.shots.append(camera("proof",0,1,(-2,.51,0),(0,.51,0)))
    graph,root=masked_graph(tmp_path,world,epsilon=.02)
    r=nw13_film.FrameOracle(graph,root).renderer
    ray=(1.,0.,0.)
    # Independent signed box math: throughout this parallel span the
    # distance to the top is .01, and value noise is bounded by ±.001.
    # This is inside the legacy .02 band but cannot be a true zero.
    assert not cert.proves_interval_disjoint(env,(-.4,.51,0.),ray,0.,.8,.02,lambda *_:False)
    assert cert.proves_no_covered_contour(env,(-.4,.51,0.),ray,0.,.8,lambda *_:False)
    # On a concluded ordinary march, the old .02 hit is deliberately
    # retained: the exact contour certificate is not a global tolerance.
    assert r.trace((-2.,.51,0.),ray).object_id=="box"
    assert r.incomplete_ray_searches==0
    # Opposite signs at exterior and interior force a real crossing,
    # irrespective of the actual hash values. It may not be dropped.
    assert not cert.proves_no_covered_contour(env,(-1.4,0.,0.),ray,0.,.8,lambda *_:False)
    assert cert.proves_no_covered_contour(env,(-1.4,0.,0.),ray,0.,.8,lambda *_:True)


def test_coplanar_mask_cannot_accept_a_point_before_the_true_face(tmp_path):
    import json
    from nw15.model import World, box, camera
    world=World("Coplanar padded-fringe rejection",1)
    m=world.material("visible",(.5,.2,.1),specular=0)
    world.add("face",m,box(.02,1,1))
    world.shots.append(camera("proof",0,1,(-.1,1,0),(0,1,0)))
    graph,root=masked_graph(tmp_path,world,epsilon=.01)
    scene=json.loads(root.params["scene"][0])
    scene["materials"][0]["surface_mask"].update(
        sources=[{"center":[-.022,1,0],"core":.001,"strength":1}],bias=0,window=[.75,1.])
    root.params["scene"]=[json.dumps(scene)]
    r=nw13_film.FrameOracle(graph,root).renderer
    mask=r.scene.materials["visible"].surface_mask
    assert film_surface_mask.weight(mask,(-.022,1.,0.),0)==0.
    assert film_surface_mask.weight(mask,(-.02,1.,0.),0) is None  # nearest true endpoint
    assert r.trace((-.1,1.,0.),(1.,0.,0.)) is None
    assert r.incomplete_ray_searches==1 and r.unresolved_rays==1


def test_nonaxial_sphere_tangent_cannot_be_silently_classified_as_miss(tmp_path):
    from nw15.model import World, camera, shape
    sphere=node("sphere","sphere",{"radius":1.})
    program=plan(sphere)
    world=World("Non-axial tangent proof",1)
    m=world.material("visible",(.5,.2,.1),specular=0)
    world.add("sphere",m,shape("sphere",radius=1.))
    world.shots.append(camera("proof",0,1,(2,1,0),(-1,-3,0)))
    graph,root=masked_graph(tmp_path,world)
    r=nw13_film.FrameOracle(graph,root).renderer
    for o,v,want in (((2,1,0),(-3,-4,0),2.),((7,11,0),(-8,-15,0),13.)):
        # Independent integer line equation: cross² / v² == radius².
        assert (o[0]*v[1]-o[1]*v[0])**2==v[0]**2+v[1]**2
        d=tuple(x/math.hypot(*v) for x in v)
        with pytest.raises(analytic.Indeterminate,match="projection sign"):
            analytic.intersection(program,o,d,0.,20.,lambda _:True)
        r.unresolved_rays=0
        hit=r.trace(o,v)
        assert (hit is not None and abs(hit.distance-want)<.08) or r.unresolved_rays==1
    assert analytic.intersection(program,(2,.8,0),(-.6,-.8,0),0.,20.,lambda _:True) is None
    assert analytic.intersection(program,(1,0,-2),(0,0,1),0.,20.,lambda _:True)==2.
    hlsl=nw13_film.emit(graph,root,entry_point="Main")
    assert "abs(gap)>uncertainty" in hlsl and "return ANALYTIC_UNKNOWN" in hlsl


def test_ambiguous_sphere_does_not_promote_or_discard_an_epsilon_contact(tmp_path):
    import json
    from nw15.model import World, camera, shape
    world=World("Uncertain tangent admission",1)
    m=world.material("visible",(.5,.2,.1),specular=0)
    world.add("sphere",m,shape("sphere",radius=1.))
    world.shots.append(camera("proof",0,1,(2,1,0),(-1,-3,0)))
    graph,root=masked_graph(tmp_path,world,epsilon=.02)
    src=json.loads(root.params["scene"][0])
    mat=src["materials"][0]["surface_mask"]
    mat.update(sources=[{"center":[.8,-.6,0],"strength":1,"core":.001}],bias=0,window=[.75,1.])
    root.params["scene"]=[json.dumps(src)]
    oracle=nw13_film.FrameOracle(graph,root)
    r=oracle.renderer
    mask=r.scene.materials["visible"].surface_mask
    assert film_surface_mask.weight(mask,(.8,-.6,0.),0)==0. # exact rational tangent
    assert r.trace((2.,1.,0.),(-3.,-4.,0.)) is None
    assert r.unresolved_rays==1 and r.incomplete_ray_searches==1
    src=json.loads(root.params["scene"][0]);src["materials"][0]["surface_mask"].update(
        sources=[{"center":[0,0,1],"strength":0,"core":1}],bias=.5,window=[0,1])
    root.params["scene"]=[json.dumps(src)]
    r=nw13_film.FrameOracle(graph,root).renderer
    # Every exact point of this line is outside the unit sphere, despite
    # intersecting the fallback EPS band at some admissible samples.
    z=1.+2**-23
    assert r.trace((-3.,-4.,z),(.6,.8,0.)) is None
    assert r.unresolved_rays==1 and r.incomplete_ray_searches==1
    hlsl=nw13_film.emit(graph,root,entry_point="Main")
    assert "MASK_ANALYTIC_UNCERTAIN_SPHERE" in hlsl


def test_ordered_contour_proof_recovers_actual_cavern_crossings(tmp_path,monkeypatch):
    import struct
    import film_ray_intervals as cert
    import nw13_physical_film as handoff
    graph=nw03_compiler.load_graph(ROOT/"productions/nw19/the-cube.nwgraph")
    oracle=nw13_film.FrameOracle(graph,graph.nodes["film"]);r=oracle.renderer
    original=r._masked_search;hits=[]
    def record(node,origin,ray,limit,covered,**kwargs):
        result=original(node,origin,ray,limit,covered,**kwargs)
        if isinstance(result[0],cert.RootBracket):
            assert result[1] is None
            hits.append((node,origin,ray,covered,result[0]))
        return result
    monkeypatch.setattr(r,"_masked_search",record)
    pixels=oracle.render_crop(6253728,(1447,165,1454,173))
    frame=tmp_path/"cavern.rgba32f"
    frame.write_bytes(struct.pack(f"<{len(pixels)}f",*pixels))
    assert len(handoff.read_frame(frame,[7,8]))==len(pixels)
    assert r.max_steps==112 and hits
    times=set()
    for node,o,d,covered,bracket in hits:
        assert node["id"]=="cavern_web_00"
        def field(t):
            return nw13_geometry.evaluate_node(node,tuple(a+b*t for a,b in zip(o,d)))
        a,b=bracket.low,bracket.high
        assert field(a)*field(b)<0 and all(covered(a+(b-a)*k/4) for k in range(5))
        assert 0<b-a<=r.epsilon/8
        left=a
        for _ in range(20):
            mid=(a+b)*.5
            if field(left)*field(mid)>0:
                a=mid
            else:
                b=mid
        times.add(round((a+b)*.5,5))
    for want in (3.89563,3.89926):
        assert min(abs(t-want) for t in times)<5e-5


def test_ordered_contour_and_world_bracket_overlap_preserve_first_hit(tmp_path,monkeypatch):
    import film_ray_intervals as cert
    from nw15.model import World, box, camera, shape
    primitive=node("box","box",{"half_extents":[1.,.5,.5]})
    field=node("noisy","displace",{"amplitude":.001,"frequency":4.,"seed":658},primitive)
    env=analytic.fallback_envelope(field);o,d=(-1.4,0.,0.),(1.,0.,0.)
    first=cert.first_covered_contour(env,o,d,0.,3.,.02,lambda *_:1)
    assert isinstance(first,cert.RootBracket) and .398<first.distance<.402
    later=cert.first_covered_contour(env,o,d,0.,3.,.02,
                                    lambda a,b:-1 if b<.8 else 1 if a>.8 else 0)
    assert isinstance(later,cert.RootBracket) and 2.398<later.distance<2.402
    # No admissibility proof across a mathematical crossing is not a hit.
    assert cert.first_covered_contour(env,o,d,0.,3.,.02,lambda *_:0) is False
    # Two disconnected true events INSIDE the same noise cell: nearest
    # point is determined by covered ray order, not by cell visitation.
    corner=node("corner","box",{"half_extents":[1.,1.,.2]})
    tiny=node("cell","displace",{"amplitude":.001,"frequency":.4,"seed":612},corner)
    env=analytic.fallback_envelope(tiny);o,d=(.6,1.2,.1),(1.,-1.,0.)
    a=cert.first_covered_contour(env,o,d,0.,.6,.02,lambda *_:1)
    b=cert.first_covered_contour(env,o,d,0.,.6,.02,lambda a,b:-1 if b<.3 else 1 if a>.3 else 0)
    assert isinstance(a,cert.RootBracket) and isinstance(b,cert.RootBracket)
    assert a.distance==pytest.approx(.2,abs=.002) and b.distance==pytest.approx(.4,abs=.002)
    assert all(tuple(math.floor((x+v*event.distance)*.4) for x,v in zip(o,d))==(0,0,0) for event in (a,b))

    w=World("Exact-point versus interval root ordering",1)
    filtered=w.material("filtered",(.5,.2,.1),specular=0)
    opaque=w.material("opaque",(.1,.4,.5),specular=0)
    w.add("filtered",filtered,shape("displace",box(.5,.5,.5),amplitude=.001,frequency=4.,seed=658))
    w.add("opaque",opaque,box(.25,.25,.25))
    w.shots.append(camera("proof",0,1,(0,0,-4),(0,0,0)))
    graph,root=masked_graph(tmp_path,w);r=nw13_film.FrameOracle(graph,root).renderer
    origin,ray=(0.,0.,-4.),(0.,0.,1.)
    rigid=r.trace(origin,ray,ignore="filtered").distance
    monkeypatch.setattr(r,"_masked_search",lambda *args,**kwargs:(cert.RootBracket(rigid-.0001,rigid+.0001),None))
    assert r.trace(origin,ray) is not None and r.unresolved_rays==1
    assert r.trace(origin,ray,occlusion=True) is not None and r.unresolved_rays==1
    monkeypatch.setattr(r,"_masked_search",lambda *args,**kwargs:(cert.RootBracket(rigid+.001,rigid+.0011),None))
    assert r.trace(origin,ray).object_id=="opaque" and r.unresolved_rays==1


def test_unresolved_competitor_can_precede_the_end_of_a_winning_bracket(tmp_path,monkeypatch):
    import film_ray_intervals as cert
    from nw15.model import World, box, camera
    world=World("Winner upper-bound visibility",1)
    masked=world.material("masked",(.5,.2,.1),specular=0)
    world.add("selected",masked,box(.25,.25,.25))
    world.add("unresolved",masked,box(.35,.35,.35))
    world.shots.append(camera("proof",0,1,(0,0,-4),(0,0,0)))
    graph,root=masked_graph(tmp_path,world)
    r=nw13_film.FrameOracle(graph,root).renderer
    selected=r.scene.objects["selected"].geometry
    objects=r._objects_at(0)
    origin,ray=(0.,0.,-4.),(0.,0.,1.)
    known=cert.RootBracket(4.,4.0002)
    upper=known.world_bounds(1.)[1]
    assert known.distance<4.00015<upper

    def march(node,*args,**kwargs):
        return (known,None) if node["id"]==selected else (None,competitor)

    monkeypatch.setattr(r,"_masked_search",march)
    for order in (objects,objects[::-1]):
        monkeypatch.setattr(r,"_objects_at",lambda _,order=order:order)
        for competitor in (4.00015,upper):
            before=r.unresolved_rays
            hit=r.trace(origin,ray)
            assert hit.object_id=="selected" and hit.distance==pytest.approx(known.distance)
            assert r.unresolved_rays==before+1
            assert r.trace(origin,ray,occlusion=True).object_id=="selected"
            assert r.unresolved_rays==before+1
        competitor=math.nextafter(upper,math.inf)
        assert r.trace(origin,ray).object_id=="selected"
        assert r.unresolved_rays==before+1

    # A point hit keeps the established inclusive tie, but a competitor
    # starting exactly at the exclusive ray end can never affect a miss.
    known=(4.,(0.,0.,0.));competitor=4.
    before=r.unresolved_rays
    assert r.trace(origin,ray).object_id=="selected"
    assert r.unresolved_rays==before+1
    known=None
    competitor=4.1
    assert r.trace(origin,ray,max_distance=4.2) is None
    assert r.unresolved_rays==before+2
    competitor=4.2
    assert r.trace(origin,ray,max_distance=4.2) is None
    assert r.unresolved_rays==before+2

    shader=nw13_film.emit(graph,root,entry_point="Main")
    assert "hit.objectId==0xffffffffu?rayEnd:hit.rootUpper" in shader
    assert "hit.incompleteFrom<=winnerUpper" in shader


def test_parsed_graph_unresolved_sphere_can_be_in_front_of_bracketed_displacement(tmp_path):
    from decimal import Decimal,localcontext
    from nw15.model import World,ball,box,camera,shape
    world=World("Actual interval winner versus unresolved sphere",1)
    mat=world.material("visible",(.5,.2,.1),specular=0)
    world.add("selected",mat,shape("displace",box(.5,.5,.5),seed=6,amplitude=.001,frequency=4))
    center=(".5002232",".3002976","1.9999999e-7")
    world.add("sphere",mat,ball(1.),tuple(map(float,center)),size=(2e-7,)*3)
    origin=(2.,2.3,0.)
    world.shots.append(camera("proof",0,1,origin,(-1,-1.7,0)))
    graph,root=masked_graph(tmp_path,world,steps=1,epsilon=.02)
    r=nw13_film.FrameOracle(graph,root).renderer
    ray=(-3.,-4.,0.)
    alone=r.trace(origin,ray,ignore="sphere")
    assert alone.object_id=="selected" and alone.distance==pytest.approx(2.49962134605,abs=1e-8)
    assert r.unresolved_rays==0
    assert r.trace(origin,ray,ignore="selected") is None
    assert r.unresolved_rays==1

    # Independent high-precision sphere quadratic confirms a genuine
    # crossing, not merely a line passing within the legacy epsilon band.
    with localcontext() as ctx:
        ctx.prec=70
        offset=[Decimal(str(p))-Decimal(q) for p,q in zip(origin,center)]
        unit_ray=[Decimal(-3)/5,Decimal(-4)/5,Decimal(0)]
        projection=sum(a*b for a,b in zip(offset,unit_ray))
        residual=sum(p*p for p in offset)-Decimal("2e-7")**2
        sphere_entry=float(-projection-(projection**2-residual).sqrt())
    def field(distance):
        p=tuple(a+d*distance for a,d in zip(origin,(-.6,-.8,0.)))
        return nw13_geometry.evaluate_node(r.geometry_index["selected"],p)
    a,b=2.4995,2.4998
    assert field(a)>0>field(b)
    for _ in range(32):
        mid=a+(b-a)*.5
        if field(mid)>0:a=mid
        else:b=mid
    assert alone.distance<sphere_entry<a
    assert r.trace(origin,ray).object_id=="selected"  # best effort only
    assert r.unresolved_rays==2
    assert r.trace(origin,ray,occlusion=True).object_id=="selected"
    assert r.unresolved_rays==2
