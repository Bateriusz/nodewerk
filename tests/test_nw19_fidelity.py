"""Portable controls for the pinned NW-19 semantic evidence, not a WZ4 runtime."""
from copy import deepcopy
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))

from nw19 import clock, fidelity, reference_eval as e


def _report():
    return json.loads(fidelity.OUTPUT.read_bytes())


def test_visual_closures_cross_match_cues_and_canonical_assets():
    report=_report()
    records=report["records"]
    project=fidelity.ROOT/"productions/nw19"
    sha=lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    cue=project/"the-cube.cues.json"
    assert report["nodewerk_inputs"]=={"cues_sha256":sha(cue),
        "scene_sha256":sha(project/"the-cube.scene.json"),
        "graph_sha256":sha(project/"the-cube.nwgraph")}
    assert report["source_revision"]=="8c8f82c2ae01133370e649bbc05916e7aceecadd"
    assert report["source_sha256"]=="f9fec3ac2cabe5864d2a195e37494a17e8cd9fc0b255d00f85b89a2811e65197"
    assert report["catalogue_sha256"]==sha(fidelity.CATALOGUE)
    assert fidelity.encode(report)==fidelity.OUTPUT.read_bytes()
    assert len(report["clips"])==15
    flags=[];reachable=set()
    for c,expected in zip(report["clips"],json.loads(cue.read_bytes())["visual"],strict=True):
        assert c["id"]==expected["id"]==c["nodewerk"]["camera"]
        assert c["clip"]==expected["reference"]==c["nodes"][0]
        assert c["nodewerk"]["state"]["in_shot_behavior"]=="unverified approximation"
        walked=set();todo=[c["clip"]]
        while todo:
            k=todo.pop()
            if k not in walked:
                walked.add(k)
                todo.extend(edge["producer"] for edge in records[k]["inputs"])
        assert walked==set(c["nodes"]) and len(walked)==len(c["nodes"])
        reachable|=walked
        clip=records[c["clip"]]["stored"]
        assert clip["enabled"]==clip["flags"]==1 and clip["render_pass"]==0 and clip["track"]==5
        a,b=expected["start_beat"],expected["end_beat"]
        assert clip["start_beat"]==a and clip["duration_beats"]==b-a
        assert e.child_time(clip,Fraction(a))==clip["child_start"]
        assert e.child_time(clip,Fraction(b)) is None
        assert (clock.at_beat(a),clock.at_beat(b))==(expected["start_tick"],expected["end_tick"])
        flags.append(c["witnesses"][0]["field"]["flags"])
        for sample in c["witnesses"]:
            assert a<sample["beat"]<b
            assert sample["child_time"]==pytest.approx(e.child_time(clip,sample["beat"]),abs=2e-12)
    assert reachable==records.keys() and len(reachable)==346
    assert sum(bool(row["word_layout"]) for row in records.values())==214
    assert flags==[6,14,6,5,14,14,53,14,30,14,14,14,6,13,39]


def test_visual_witnesses_preserve_affine_time_missing_inputs_and_ordered_links():
    report=_report()
    rows=report["records"]
    shots={row["id"]:row for row in report["clips"]}
    assert [row["producer"] for row in rows["p09/s026"]["inputs"]]==[
        "p09/s018","p09/s020","p09/s063","p09/s017","p09/s029"]
    assert rows["p09/s017"]["inputs"][0]["implicit_conversion"]=="Mesh to RenderMesh"
    assert rows["p09/s029"]["inputs"][0]=={"producer":"p06/s031","slot":0,"binding":"named",
        "serialized_selector":1,"declared_kind":"AnyType","resolved_store":"p06/s031"}
    assert shots["lattice_b"]["source"]["post_order"]==["p09/s065","p09/s021"]
    assert rows["p09/s065"]["operator"]=="Wz4Render.Bloom"
    assert rows["p09/s021"]["operator"]=="Wz4Render.SSAO"
    assert rows[shots["lattice_a"]["clip"]]["stored"]["child_end"]==pytest.approx(.829)
    assert shots["return"]["witnesses"][0]["child_time"]==pytest.approx(-.15)
    assert shots["fractured_return"]["witnesses"][0]["child_time"]==pytest.approx(.09625)
    for k in ("fractured_path","cavern"):
        assert all(w["camera_pose"] is None and w["unresolved_camera"]=="shot-scoped spline not evaluated"
                   for w in shots[k]["witnesses"])
    cavern=shots["cavern"]["witnesses"][1]
    assert cavern["unresolved_field"]=={"texamp":"fx"}
    cavity=shots["cavern"]["source"]["symbol_bindings"]
    fractured=shots["fractured_path"]["source"]["symbol_bindings"]
    all_edges=[edge for shot in shots.values() for edge in shot["source"]["symbol_bindings"]]
    assert all_edges==fractured+cavity
    assert [(b["consumer"],b["symbol"],b["provider"],b["consumer_string_slot"],b["binding"]) for b in all_edges]==[
        ("p11/s019","cs","p11/s030",1,"camera-spline-symbol"),
        ("p12/s029","sc","p12/s075",1,"camera-spline-symbol"),
        ("p12/s024","fx","p12/s003",0,"script-spline-call")]
    assert fractured[0]["render_paths"]==[["p11/s015","p11/s030","p11/s019"]]
    assert cavity[0]["render_paths"]==[["p12/s000","p12/s003","p12/s075","p12/s029"]]
    assert cavity[1]["affected_fields"]==["texamp"]
    for binding,nrows in zip(all_edges,(16,40,63),strict=True):
        assert binding["evaluation"]=="not-evaluated"
        provider=rows[binding["provider"]]["array"]
        assert provider["rows"]==nrows and provider["lanes_stored_per_row"]==4
        assert all(path[0]==binding["scope_clip"] and binding["provider"] in path[:-1]
                   and path[-1]==binding["consumer"] for path in binding["render_paths"])
    assert cavern["field"]["texture_amplitude"] is None and cavern["field"]["sampler"]=="p12/s005"
    with pytest.raises(e.MissingInput,match="texture amplitude"):
        e.evaluate_field(cavern["field"],(5.,6.,7.),.125)


def test_lattice_actual_graph_and_independent_center_ray_discriminate_inputs():
    w=_report()["lattice_b_comparison"]
    assert w["tick"]==1080000 and w["seconds"]==22.5
    source=w["reference"]
    assert sorted((f["axis"],len(f["centers"])) for f in source["carrier_families"])==[
        (0,2),(0,32),(1,2),(1,32),(2,2),(2,32)]
    layers=[f for f in source["carrier_families"] if len(f["centers"])==32]
    assert all(sorted(f["centers"])==[i-.5 for i in range(-15,17)] and f["half_spans"]==[16.4375]*2
               for f in layers)
    # From the independent camera geometry: target L + Euler forward*distance.
    p=source["camera_pose"]
    t=Fraction(1080000*152917,48000*65536)
    u=float((t-48)/16)
    d=30-25/(2-u)
    # Use the known script itself for X and distance; the expected forward
    # numbers below come from the pinned Euler equations, not current NW orbit.
    assert p["fov_y_degrees"]==pytest.approx(2*math.degrees(math.atan(2/3)))
    assert math.dist(p["eye"],(-2*u,0,0))==pytest.approx(d)
    assert p["forward"]==pytest.approx((-.29245572129,.436413284214,.85088959122))
    assert p["eye"][2]+p["forward"][2]*d==pytest.approx(0.,abs=2e-11)
    assert source["field"]["bias"]==pytest.approx((1-u)/2)
    assert source["field"]["coverage_window"]==pytest.approx((.08,.185))
    assert source["field"]["tint_window"]==pytest.approx((.165,.185))
    result=source["center_ray"]
    assert result["geometric_crossings"]==55 and result["coverage_accepted_crossings"]==7
    first=result["first_accepted_geometric_crossing"]
    t0=(-7.5-p["eye"][2])/p["forward"][2]
    q=tuple(a+t0*b for a,b in zip(p["eye"],p["forward"],strict=True))
    potential=15.025000572205/math.hypot(*q)+(1-u)/2
    assert (first["axis"],first["plane_center"],first["tint_enabled"])==(2,-7.5,False)
    assert first["position"]==pytest.approx(q) and first["distance"]==pytest.approx(t0)
    assert first["field_phase"]==pytest.approx(potential%1)

    actual=w["nodewerk"]
    cam=actual["camera_pose"]
    assert cam["shot_id"]=="lattice_b" and cam["fov_degrees"]==pytest.approx(p["fov_y_degrees"])
    assert cam["position"]==pytest.approx((-p["eye"][0],p["eye"][1],p["eye"][2]+192),abs=4e-4)
    mapped_forward=(-p["forward"][0],p["forward"][1],p["forward"][2])
    assert cam["forward"]==pytest.approx(mapped_forward,abs=4e-5)
    # Nodewerk display-right is cross(forward, world_up); the reflection
    # maps the original display-right, not just the center ray.
    a,b,c=cam["forward"]; lateral=math.hypot(a,c)
    assert (-c/lateral,0.,a/lateral)==pytest.approx((-p["right"][0],p["right"][1],p["right"][2]),abs=4e-5)
    assert (cam["near"],cam["far"])==tuple(p["near_far"])
    mask=actual["surface_mask"]
    assert len(mask["sources"])==1 and math.prod((mask["scale"],mask["sources"][0]["core"]))==pytest.approx(15.025)
    assert mask["window"]==pytest.approx((.08,.185))
    assert mask["tint_window"]==pytest.approx((.165,.185)) and not mask["edge_width"]
    assert mask["bias_ramp"]=={"start_tick":987431,"end_tick":1316574,"start_value":.5,"end_value":0.}
    assert len(actual["carrier_objects"])==3
    for axis,obj in zip((2,1,0),actual["carrier_objects"],strict=True):
        top=obj["geometry"]
        assert top["operator"]=="nw.geom.translate"
        assert top["parameters"]["offset"]==[.5 if i==axis else 0. for i in range(3)]
        repeat=top["children"][0]
        assert repeat["operator"]=="nw.geom.repeat"
        assert repeat["parameters"]["counts"]==[32 if i==axis else 1 for i in range(3)]
        cell=repeat["children"][0]
        assert cell["operator"]=="nw.geom.box"
        assert cell["parameters"]["half_extents"]==[.003 if i==axis else 16.4375 for i in range(3)]
    lobes=actual["diffuse_lobes"]
    assert lobes["ambient"]==pytest.approx((4/255,36/255,40/255))
    assert lobes["bindings"][0]["linear_range"]==pytest.approx(84.27499389648438)
    toward=(-1.,.690000057220459,.09000000357627869)
    assert lobes["bindings"][1]["toward"]==pytest.approx(tuple(v/math.hypot(*toward) for v in toward))
    hit=actual["center_ray"]["first_accepted_geometric_crossing"]
    assert not actual["center_ray"]["unresolved"]
    assert hit["object_id"]=="lattice_b_web_00"
    assert hit["position"]==pytest.approx((-q[0],q[1],q[2]+192),abs=.004)
    assert hit["eye_distance"]==pytest.approx(t0,abs=.005)


def test_carrier_witness_rejects_modified_source_or_coplanar_ray():
    rows=_report()["records"]
    changed=deepcopy(rows)
    changed["p06/s020"]["stored"]["rotation_turns"][2]=.34
    with pytest.raises(ValueError,match="family transform"):
        fidelity._lattice_panels(changed)
    changed=deepcopy(rows)
    changed["p09/s026"]["inputs"].reverse()
    with pytest.raises(ValueError,match="dependency changed"):
        fidelity._lattice_panels(changed)
    a=[{"id":"known","axis":1,"centers":[-.5,.5],"half_spans":[1.,1.]}]
    assert e.panel_intersections(a,(0.,0.,0.),(0.,1.,0.),.5,1.)==[(.5,1,.5,(0.,.5,0.),"known")]
    assert e.panel_intersections(a,(0.,0.,0.),(0.,1.,0.),0.,.5)==[]
    assert e.panel_intersections(a,(2.,0.,0.),(0.,1.,0.),0.,2.)==[]
    with pytest.raises(e.MissingInput,match="coplanar"):
        e.panel_intersections(a,(0.,.5,0.),(1.,0.,0.),0.,1.)


def test_reference_sampler_distinguishes_clip_tint_reciprocal_and_signed_phase():
    field={"sources":[{"center":(0,0,0),"strength":2.}],"flags":8|2,
           "amplitude":.25,"bias":-.125,"coverage_window":(.125,.375),
           "tint_window":(.25,.375),"sampler":None}
    test=lambda z:e.evaluate_field(field,(0,0,z))
    assert test(2)==(.125,True,False)  # inclusive lower visibility
    assert test(3)==(.25,True,False)  # strict lower tint
    assert test(3.5)==(.3125,True,True)
    assert test(4)==(.375,True,False)  # inclusive visibility, strict upper tint
    assert test(1.5)==(.0625,False,False)
    field["flags"]|=16  # inverse colour is still independent of visibility
    assert test(3)==(.25,True,True) and test(3.5)==(.3125,True,False)
    field["flags"]=2
    field["bias"]=-.625
    assert test(2)==(.625,False,False)
    assert e.remap_field(-.25,1)==-1. and e.remap_field(-.25,3)==0.
    assert e.remap_field(.25,32|1)==0.
    with pytest.raises(e.MissingInput,match="source singularity"):test(0)
    field["flags"]=8
    field["sources"].append({"center":(0,0,0),"strength":-2.})
    with pytest.raises(e.MissingInput,match="reciprocal singularity"):test(2)


def test_ordered_reference_arithmetic_handles_comments_swizzles_and_unbound_spline():
    r=e.evaluate_script("""// amp=999.;
          phase = PHASE + width; # use base width first
          width = width + time; /* clip width changes only after phase. */
          pos.x = -Pos.z; pos = pos*(1+time);
          tmp:float = ExpEase(time,2)+sin1(time);
          x = fx(time)[0]; amp = tmp;
        """,{"phase":.1,"width":.2,"pos":[1.,2.,3.],"x":2.,"amp":4.},.5,external={"fx":None})
    assert r["writes"]==["phase","width","pos.x","pos","x","amp"]
    assert r["unresolved"]=={"x":"fx"}
    assert r["effective"]["phase"]==pytest.approx(.3)
    assert r["effective"]["width"]==pytest.approx(.7)
    assert r["effective"]["pos"]==(-4.5,3.,4.5)
    assert 0<r["effective"]["amp"]<1
    for invalid in ("amp = ignored(time);","amp = pos.__class__;","amp = [1,2,3];","amp = time"):
        with pytest.raises(ValueError):
            e.evaluate_script(invalid,{"amp":1.,"pos":[1.,2.,3.]},0.)


def test_scoped_spline_uses_nearest_ancestor_and_not_siblings():
    def node(op,children=(),name=None):
        return {"kind":"Wz4Render","operator":op,"strings":[name] if name else [],
                "array":[[0,0,0,0]] if name else [],"dependencies":[{"to":x} for x in children]}
    records={"clip":node("Clip",("outer","sibling")),
             "outer":node("Spline",("inner",),"shared"),
             "inner":node("Spline",("camera",),"shared"),
             "camera":node("Camera"),"sibling":node("Spline",(),"shared")}
    edge=fidelity._scoped_spline("clip",records,"camera","shared")
    assert edge["provider"]=="inner" and edge["render_paths"]==[("clip","outer","inner","camera")]
    records["clip"]=node("Clip",("outer","sibling","camera"))
    with pytest.raises(ValueError,match="no active provider"):
        fidelity._scoped_spline("clip",records,"camera","shared")
    records["clip"]=node("Clip",("outer","sibling"))
    records["sibling"]=node("Spline",("camera",),"shared")
    with pytest.raises(ValueError,match="no unique active provider"):
        fidelity._scoped_spline("clip",records,"camera","shared")
def test_mask_ramp_and_independent_tint_through_scene_sampler_and_proof(tmp_path):
    import film_ray_intervals
    import film_surface_mask as mask_math
    import nw03_compiler
    import nw13_film
    from nw15.model import World,box,camera

    ramp={"start_tick":4,"end_tick":12,"start_value":.125,"end_value":.625}
    edit={"sources":[{"center":[0,0,1],"core":1,"strength":0}],"mode":"repeat",
        "scale":1,"bias":.125,"window":[.125,.5],"edge_width":0.,"edge_tint":[1.,0.,1.],
        "bias_ramp":ramp,"tint_window":[.25,.375]}
    world=World("Independent time bias/tint controls",1)
    mat=world.material("used",(.5,.2,.1),specular=0)
    world.materials[0]["surface_mask"]=edit
    world.add("solid",mat,box(1,1,1))
    world.shots.append(camera("proof",0,1,(0,0,-5),(0,0,0)))
    geom,scene=world.documents()
    prod={"rendering":{"width":47,"height":27,"work_profile":"production-v1","samples":1,"max_steps":112,
          "max_distance":20,"shadows":False,"reflection_bounces":0,"epsilon":.002,"miss_radiance":[0.,0.,0.]}}
    path=tmp_path/"proof.nwgraph"
    path.write_text(nw13_film.import_graph(geom,scene,prod,source_name=str(path)),encoding="utf-8")
    graph=nw03_compiler.load_graph(path)
    root=graph.nodes["film"]
    oracle=nw13_film.FrameOracle(graph,root)
    m=oracle.scene.materials[mat].surface_mask
    assert [mask_math.bias_at(m,t) for t in (0,4,6,7,8,10,12,100)]==[.125,.125,.25,.3125,.375,.5,.625,.625]
    assert [mask_math.weight(m,(0,0,-1),t) for t in (4,6,7,8,10,12)]==[0.,0.,1.,0.,0.,None]
    p=((0,0),(0,0),(-1,-1))
    assert [film_ray_intervals._mask_disposition(m,p,t) for t in (6,7,8,12)]==[1,1,1,-1]
    renderer=oracle.renderer
    for tick in (4,7,10,12):
        renderer.action_tick=tick
        result=renderer.trace((0.,0.,-5),(0.,0.,1.))
        assert (result is not None)==(tick!=12)
    assert renderer.unresolved_rays==0
    hlsl=nw13_film.emit(graph,root,entry_point="Main")
    assert "maskBiasRamp(a,4u,12u,0.125,0.625)" in hlsl
    assert "proofPoint(maskBiasRamp(tick,4u,12u,0.125,0.625))" in hlsl
    assert "f>(0.25) && f<(0.375)" in hlsl


def test_new_material_fields_fail_closed_without_changing_legacy():
    import film_surface_mask as mask_math
    base={"sources":[{"center":[0,0,0],"core":1,"strength":.5}],"mode":"repeat",
        "scale":2,"bias":.25,"window":[0.,1.],"edge_width":.1,"edge_tint":[1.,0.,1.]}
    legacy=mask_math.parse(base)
    assert legacy.bias_ramp is legacy.tint_window is None
    assert mask_math.bias_at(legacy,372)==.25
    assert mask_math.weight(legacy,(0,0,-1),120)==0
    for alteration,text in [
        ({"tint_window":[.25,.375]},"mutually exclusive"),
        ({"edge_width":0,"tint_window":[.375,.25]},"endpoints"),
        ({"edge_width":0,"tint_window":[-.125,.5]},"endpoints"),
        ({"bias_ramp":{"start_tick":4,"end_tick":4,"start_value":0,"end_value":1}},"strictly ordered"),
        ({"bias_ramp":{"start_tick":4.0,"end_tick":8,"start_value":0,"end_value":1}},"strictly ordered"),
        ({"bias_ramp":{"start_tick":4,"end_tick":8,"start_value":0,"end_value":2**20}},"numerical envelope"),
    ]:
        with pytest.raises(ValueError,match=text):
            mask_math.parse(base|alteration)


def test_named_diffuse_lobes_use_linear_point_and_directed_back_response(tmp_path):
    import film_diffuse_lobes as lobes
    import nw03_compiler
    import nw13_film
    import nw13_scene
    from nw15.model import World,box,camera

    world=World("Named light response control",1)
    mat=world.material("used",(.5,.25,.125),specular=0)
    world.add("solid",mat,box(1,1,1))
    world.shots.append(camera("proof",0,1,(0,0,-5),(0,0,0)))
    # The ordinary photometric radius intentionally does not define the
    # separate bounded linear point dropoff of the opted-in material.
    world.lamp("point",(0,0,-3),(1.,0.,0.),1.,1.)
    world.lamp("direction",(0,0,0),(0.,0.,.75),1.,1.)
    model={"ambient":[.125,.125,.25],"bindings":[
        {"light":"point","middle":[0.,.25,0.],"back":[0.,0.,0.],"linear_range":4},
        {"light":"direction","middle":[0.,0.,0.],"back":[0.,.5,0.],"toward":[0.,0.,1.]}]}
    world.materials[0]["diffuse_lobes"]=model
    geom,scene=world.documents()
    prod={"rendering":{"width":47,"height":27,"work_profile":"production-v1","samples":1,"max_steps":112,
          "max_distance":20,"shadows":True,"reflection_bounces":0,"epsilon":.002,"miss_radiance":[0.,0.,0.]}}
    path=tmp_path/"proof.nwgraph"
    path.write_text(nw13_film.import_graph(geom,scene,prod,source_name=str(path)),encoding="utf-8")
    graph=nw03_compiler.load_graph(path);root=graph.nodes["film"];oracle=nw13_film.FrameOracle(graph,root)
    renderer=oracle.renderer
    ray=(0.,0.,1.)
    hit=renderer.trace((0.,0.,-5),ray)
    assert hit.normal==pytest.approx((0,0,-1))
    assert renderer.shade(hit,ray)==pytest.approx((.3125,.15625,.03125),abs=2e-4)
    # A source gate drives the same ordinary named intensity, including
    # directional light in the unshadowed response.
    renderer.light_gain={"direction":0.}
    assert renderer.shade(hit,ray)==pytest.approx((.3125,.03125,.03125),abs=2e-4)
    model_cpu=oracle.scene.materials[mat].diffuse_lobes
    middle=lobes.evaluate(model_cpu,oracle.scene.lights,(0,0,-1),(0,1,0),0,{"direction":0.},.002)
    assert middle==pytest.approx((.125,.25,.25))
    hlsl=nw13_film.emit(graph,root,entry_point="Main")
    assert "readPreparedLight(stateBase,0u)" in hlsl and "readPreparedLight(stateBase,1u)" in hlsl
    assert "float reach=4.0;" in hlsl and "return m.base*lobes+m.emission;" in hlsl
    assert "if (SHADOWS && trace(" in hlsl  # never globally bypasses ordinary shadowing
    invalid=deepcopy(scene)
    invalid["materials"][0]["diffuse_lobes"]["bindings"][1]["light"]="missing"
    with pytest.raises(nw13_scene.SceneError,match="light 'missing'"):
        nw13_scene.compile_scene(invalid)
    invalid=deepcopy(scene)
    invalid["materials"][0]["specular"]=.5
    with pytest.raises(nw13_scene.SceneError,match="zero specular and metallic"):
        nw13_scene.compile_scene(invalid)
    invalid=deepcopy(model)
    invalid["bindings"][0]["toward"]=[0.,0.,1.]
    with pytest.raises(ValueError,match="exactly one"):
        lobes.parse(invalid)


def test_lattice_outward_cube_culling_covers_baked_edge_and_near_ray():
    from nw19 import source_lattice
    projection=source_lattice.projection()
    options=(projection["near"],projection["aspect"],projection["fov_degrees"])
    keys=tuple(eye for _,eye,_ in source_lattice.camera_keys(48,64,0.))
    source_lattice.prove_inside_culled_box(keys,*options)
    with pytest.raises(ValueError,match="source cube front face"):
        source_lattice.prove_inside_culled_box((*keys,(16.45,0.,0.)),*options)


def test_named_diffuse_lobes_reserve_work_outside_ordinary_light_bvh():
    import nw03_compiler
    import nw13_film
    from nw15.model import World,box,camera

    world=World("Direct lobe admission evidence",1)
    mat=world.material("used",(.5,.25,.125),specular=0)
    world.add("solid",mat,box(1,1,1))
    world.shots.append(camera("proof",0,1,(0,0,-5),(0,0,0)))
    # These retained records have no ordinary influence at the solid,
    # but directional bindings are scanned there independently of BVH.
    for i in range(8):
        world.lamp(f"l{i}",(100+i*2,0,0),(1.,0.,0.),1.,1.)
    geometry,scene=world.documents()

    def admit(count,*,cap=None,reflections=0,profile="production-v1"):
        edited=deepcopy(scene)
        if count:
            edited["materials"][0]["diffuse_lobes"]={
                "ambient":[0.,0.,0.],
                "bindings":[{"light":f"l{i}","toward":[0.,0.,-1.],
                             "middle":[0.,0.,0.],"back":[0.,0.,0.]} for i in range(count)]}
        render={"width":47,"height":27,"work_profile":profile,"samples":2 if profile=="production-v1" else 1,"max_steps":112,
                "max_distance":20,"shadows":False,"reflection_bounces":reflections,"epsilon":.002,"miss_radiance":[0.,0.,0.]}
        if cap is not None:
            render["resource_budget"]={"max_pixel_iterations":cap}
        text=nw13_film.import_graph(geometry,edited,{"rendering":render},source_name="lobe-work.nwgraph")
        graph,diagnostics=nw03_compiler.parse_graph_text(text)
        assert graph is not None,diagnostics
        return nw13_film.admit_film(graph,graph.nodes["film"])[2]

    for reflections in (0,1):
        none,one,eight=[admit(n,reflections=reflections) for n in (0,1,8)]
        assert "diffuse_lobe_hit_work" not in none
        assert [x["diffuse_lobe_bindings"] for x in (one,eight)]==[1,8]
        assert none["light_bvh_tests"]==one["light_bvh_tests"]==eight["light_bvh_tests"]
        assert none["light_lookup_iterations"]==one["light_lookup_iterations"]==eight["light_lookup_iterations"]
        assert 0<one["diffuse_lobe_hit_work"]<eight["diffuse_lobe_hit_work"]
        for report in (one,eight):
            assert report["work_units"]-none["work_units"]==2*(1+reflections)*report["diffuse_lobe_hit_work"]
        assert admit(0,cap=none["work_units"],reflections=reflections)["work_units"]==none["work_units"]
        with pytest.raises(ValueError,match="worst pixel traversal iterations"):
            admit(8,cap=none["work_units"],reflections=reflections)

    # The bounded qualification variants also use direct named light
    # access. Their admission metric is whole-frame, not per pixel.
    none,eight=(admit(n,reflections=1,profile="verification-v1") for n in (0,8))
    assert "diffuse_lobe_hit_work" not in none
    assert eight["diffuse_lobe_bindings"]==8
    whole=2*eight["scene_samples_per_pass"]*eight["max_scene_passes"]*eight["diffuse_lobe_hit_work"]
    assert eight["max_diffuse_lobe_whole_frame_work"]==whole
    assert eight["work_units"]-none["work_units"]==whole


def test_qualification_lobes_require_static_unflashed_named_sources():
    import nw03_compiler
    import nw13_film
    from nw15.model import World,box,camera

    world=World("Lobe qualification gate controls",1)
    mat=world.material("used",(1.,1.,1.),specular=0)
    world.add("solid",mat,box(1,1,1))
    world.shots.append(camera("proof",0,1,(0,0,-5),(0,0,0)))
    world.lamp("named",(0.,0.,-3.),(1.,0.,0.),1.,1.)
    world.lamp("unbound",(0.,2.,-3.),(0.,0.,0.),1.,1.)
    world.materials[0]["diffuse_lobes"]={"ambient":[0.,0.,0.],
        "bindings":[{"light":"named","middle":[0.,0.,0.],"back":[0.,0.,0.],"linear_range":4.}]}
    geom,base=world.documents()

    def graph_for(profile,moving=False,name=None,windows=1,plural=False):
        scene=deepcopy(base)
        prod={"rendering":{"width":47,"height":27,"work_profile":profile,"samples":1,"max_steps":112,
              "max_distance":20,"shadows":False,"reflection_bounces":0,"epsilon":.002,"miss_radiance":[0.,0.,0.]}}
        if moving:
            scene["lights"][0]["position_track"]={"channel":"transform.position","value_type":"vec3","keys":[
                {"tick":0,"value":[0.,0.,-3.],"interpolation":"linear"},
                {"tick":24000,"value":[100.,0.,-3.],"interpolation":"linear"}]}
        if name is not None:
            scene["cues"]=[{"id":f"pulse{i}","tick":i*80} for i in range(windows)]
            gates=[{"light":name,"cue":c["id"],"duration_ticks":16} for c in scene["cues"]]
            if plural:
                prod["flashes"]=gates
            else:
                prod["flash"],*prod["flashes"]=gates
        text=nw13_film.import_graph(geom,scene,prod,source_name="lobe-qualification.nwgraph")
        g,issues=nw03_compiler.parse_graph_text(text)
        assert g is not None,issues
        return g,g.nodes["film"]

    for profile in ("verification-v1","inspection-v1"):
        moving=graph_for(profile,moving=True)
        for consumer in (lambda g,r:nw13_film.admit_film(g,r),lambda g,r:nw13_film.emit(g,r,entry_point="Main")):
            with pytest.raises(ValueError,match=f"{profile} diffuse_lobes require static"):
                consumer(*moving)
            for count,plural in ((1,False),(256,False),(256,True)):
                with pytest.raises(ValueError,match=f"{profile} diffuse_lobes cannot use named light flash gates"):
                    consumer(*graph_for(profile,name="named",windows=count,plural=plural))
        g,r=graph_for(profile,name="unbound",windows=256)
        output=nw13_film.emit(g,r,entry_point="Main")
        branch=output.split("float3 lobes=",1)[1].split("return m.base*lobes",1)[0]
        assert "Light l=(Light)0" in branch and "lightAt(" not in branch and "||" not in branch
        static=nw13_film.FrameOracle(g,r)
        assert len(static.onsets)==256 and "t>=20400u" in output
        assert static.sample(24000,(23,13,24,14))[0][0]>.4

    g,r=graph_for("production-v1",moving=True)
    actual=nw13_film.FrameOracle(g,r)
    assert actual.sample(0,(23,13,24,14))[0][0]>.4
    assert actual.sample(24000,(23,13,24,14))[0][0]==0.
    g,r=graph_for("production-v1",name="named",windows=256,plural=True)
    actual=nw13_film.FrameOracle(g,r)
    assert len(actual.onsets)==256
    assert actual.sample(0,(23,13,24,14))[0][0]>.4
    assert actual.sample(40,(23,13,24,14))[0][0]==0.


def test_tilt_source_transform_panel_and_material_fog_witness():
    report=_report()
    rows=report["records"]
    audit=report["tilt_source_audit"]
    transform=rows[audit["animated_carrier"]]["stored"]
    assert transform["rotation_turns"][0]==pytest.approx(.17)
    assert transform["translation"][0]==pytest.approx(-.35)
    assert audit["ordered_render"]=="p09/s042" and audit["regular_carrier"]=="p06/s018"
    assert audit["carrier_panels_two_sided"] and audit["outer_carrier_cube_culled_at_center_ray_origins"]
    assert audit["fog_materials"]==["p09/s041","p06/s027"]
    assert audit["post_source_outer_to_inner"]==["p09/s010","p09/s037"]
    assert audit["bloom_screen_only"] and audit["omitted_original_ao"]=="p09/s037"
    bloom=rows["p09/s010"]["stored"]
    assert bloom["highlight"]["rgba8"]==[167,167,167,0]
    assert bloom["bloom_color"]["rgba8"]==[0,255,255,255]
    assert (bloom["blur_radius"],bloom["blur_amplitude"],bloom["bloom_amplitude"])==pytest.approx((50.,2.,5.3280000687))
    ao=rows["p09/s037"]["stored"]
    assert (ao["minimum"],ao["maximum"],ao["sample_radius"],ao["quality"])==pytest.approx((.116,1.,.213,2))
    fog_id=audit["radial_fog"]; fog=rows[fog_id]["stored"]
    assert [edge["producer"] for edge in rows[audit["ordered_render"]]["inputs"]]==[
        "p09/s034",fog_id,"p09/s043","p09/s033","p09/s031"]
    assert (fog["environment"],fog["features"])==(0,1)
    assert all(rows[key]["stored"]["features"]&1 for key in audit["fog_materials"])
    assert fog["fog_color"]["rgba8"][:3]==[180,255,255]
    near,span,density=(fog[f"fog_{x}"] for x in ("near","span","density"))
    assert (near,span,density)==pytest.approx((3.985,26.25,.938))
    for distance,expected in [(0.,0.),(near,0.),(near+span/2,.75*density),
                              (near+span,density),(2*(near+span),density)]:
        assert e.radial_fog_gain(distance,fog)==pytest.approx(expected)
    assert audit["sky_saturated_fog_gain"]==pytest.approx(density)
    assert [w["child_time"] for w in audit["witnesses"]]==[.25,.5,.75]
    for part in audit["witnesses"]:
        u=part["child_time"]
        assert part["transform"]["rot"]==part["transform"]["trans"]==[u,0.,0.]
        assert part["transform"]["scale"]==pytest.approx([.36]*3)
    assert [w["center_ray"]["panel_crossings"] for w in audit["witnesses"]]==[48,41,30]
    assert [w["center_ray"]["covered_crossings"] for w in audit["witnesses"]]==[21,13,6]
    c=next(c for c in report["clips"] if c["id"]=="tilt")
    p=c["witnesses"][0]["camera_pose"]
    event=audit["witnesses"][0]["center_ray"]["first"]
    # Rot.x=1/4 maps local Y to world Z at the first event; Trans.x cannot
    # affect that exact world Z plane. Derive the ray distance without the
    # audit implementation and recompute the potential at that point.
    d=(5.5*transform["scale"][0]-p["eye"][2])/p["forward"][2]
    q=tuple(x+dx*d for x,dx in zip(p["eye"],p["forward"],strict=True))
    potential=sum(x["strength"]/math.dist(q,x["center"]) for x in c["witnesses"][0]["field"]["sources"])*.30000001192092896
    assert (event["family"],event["axis"],event["local_center"])==("p06/s023",1,5.5)
    assert event["world_point"]==pytest.approx(q) and event["eye_distance"]==pytest.approx(d)
    assert event["phase"]==pytest.approx(math.sin(math.tau*potential)) and not event["tint_enabled"]
    assert event["radial_fog_gain"]==pytest.approx(e.radial_fog_gain(d,fog))
    assert audit["witnesses"][-1]["center_ray"]["first"]["radial_fog_gain"]==0.
