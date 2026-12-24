"""Source camera/road and ordinary three-cue linkage control; no shipping edits."""
if not __debug__:
    raise SystemExit("Debris Event 52 proof requires assertions; disable -O and PYTHONOPTIMIZE.")

from copy import deepcopy
from hashlib import sha256
import json
from math import isfinite, isinf
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[4]
sys.path.insert(0, str(REPO / "tools"))

import audio_song
import nw03_compiler as compiler
from nw08_editor import GraphEditorSession
from nw08_studio import StudioApplication
import nw13_audio
from nw13_film import FrameOracle
from nw13_scene import object_world_position
import nw20_composition as composition
import nw20_whole_film as whole

PATH = HERE / "visuals-02.nwgraph"
PREFIX = runpy.run_path(str(HERE.parent / "check-linked-prefix.py"))


def source_clock(beat):
    return (beat * 8 * 1687 * 48000 + 44100 - 1) // 44100


# Both pinned `.k` files encode these binary32 scalar keys on channel Y.
DOWNER_Y = ((0.,0.),(.44999998807907104,0.),(.5,-.375),(1.,-16.))
DOWNER2_Y = ((0.,0.),(.6499999761581421,0.),(.699999988079071,0.),(1.,16.))
CLOTHES_ANCHOR = "clothes03_r16682_o121_p0"
CLOTHES04_ANCHOR = "clothes04_16139_p5"
CLOTHES02_ANCHOR = "clothes02_16156_p10"


def downer_reference(tick, keys=DOWNER_Y):
    start = source_clock(64)
    audio_sample = (start + tick) * 44100 // 48000
    beat = (audio_sample * 65536 // 1687) // 8
    phase = max(0.,min(1.,(beat - 64*65536)/(32*65536)))
    if phase == 1:
        return keys[-1][1] / 32
    i = next(i for i in range(len(keys)-1) if phase < keys[i+1][0])
    a,b = keys[i:i+2]
    h = b[0]-a[0]
    u = (phase-a[0])/h
    previous,next_ = keys[max(0,i-1)],keys[min(len(keys)-1,i+2)]
    ma = (b[1]-previous[1])/(b[0]-previous[0])
    mb = (next_[1]-a[1])/(next_[0]-a[0])
    s2,s3 = u*u,u*u*u
    return ((2*s3-3*s2+1)*a[1]+(-2*s3+3*s2)*b[1]
            +(s3-2*s2+u)*h*ma+(s3-s2)*h*mb)/32


def visible_scene():
    graph = compiler.load_graph(PATH)
    root = graph.nodes["film"]
    oracle = FrameOracle(graph, root)
    wrong = deepcopy(graph)
    wrong_root = wrong.nodes["film"]
    scene = json.loads(wrong_root.params["scene"][0])
    donor_graph = compiler.load_graph(HERE.parent / "credits-street" / "credits-street.nwgraph")
    donor_scene = json.loads(donor_graph.nodes["film"].params["scene"][0])
    road_objects = [o for o in scene["objects"] if o["id"].startswith("street_13497_")]
    house_objects = [o for o in scene["objects"] if o["id"].startswith("ms02_south_")]
    donor_house = [o for o in donor_scene["objects"] if o["id"].startswith("ms02_south_")]
    assert len(house_objects) == 11 and house_objects == donor_house
    assert len(scene["objects"]) == 618 and len(road_objects) == 4 and len(scene["lights"]) == 1
    assert {o["transform"]["position"][1] for o in road_objects} == {-0.1015625}
    assert scene["lights"][0]["position"] == [-1.3125, 1.65625, -0.5625]
    for obj in house_objects:
        section = obj["geometry"]
        assert graph.nodes[section].operator_key == donor_graph.nodes[section].operator_key
        assert graph.nodes[section].params == donor_graph.nodes[section].params
    owners = {"owner_12256", "owner_31512"}
    assert {o["material"] for o in house_objects} == owners
    # Do not transfer the credits scene's different ambient owner 994.
    for m in scene["materials"]:
        assert all(abs(e - c*v/255) < 1e-14 for e,c,v in
                   zip(m["emission"], m["base_color"][:3], (40,56,64), strict=True))
    for m in (m for m in scene["materials"] if m["id"] in owners):
        d = next(m0 for m0 in donor_scene["materials"] if m0["id"] == m["id"])
        assert m == {**d, "emission": m["emission"]} and m["emission"] != d["emission"]

    # Compare against the independently placed Tumble occurrence, not the
    # direction graph used when authoring this placement. Invert its original
    # half-turn and outer translations before applying the Event 52 parents.
    tumble = compiler.load_graph(REPO / "samples/debris-village-study/tumble-source.nwgraph")
    donor = tumble.nodes["film"]
    sources = {o["id"]:o for o in json.loads(donor.params["scene"][0])["objects"]}
    rosen = [o for o in scene["objects"] if o["id"].startswith("rosen_1521_")]
    assert len(rosen)==426 and sum(o["material"]=="m_11956" for o in rosen)==25
    assert sum(o["material"]=="m_31501" for o in rosen)==1
    factory = [o for o in scene["objects"] if o["id"].startswith("factory_1522_")]
    assert len(factory)==15 and sum(o["material"]=="m_12269" for o in factory)==13
    assert sum(o["material"]=="m_31501" for o in factory)==2
    for o in rosen+factory:
        ref = sources[o["id"].replace("rosen_1521_", "r15220_o61_")
                      .replace("factory_1522_", "r15474_o110_")]
        assert (o["geometry"],o["material"]) == (ref["geometry"],ref["material"])
        assert o["transform"]["rotation"] == [0,0,0] and "parent" not in o
        assert o["transform"]["scale"] == ref["transform"]["scale"] == [1,1,1]
        x,y,z = ref["transform"]["position"]
        expected = (-179/32-x,y-3/32,-139/32-z)
        assert max(abs(a-b) for a,b in zip(o["transform"]["position"], expected, strict=True)) < 1e-12
    clothing = [o for o in scene["objects"] if o["id"].startswith("clothes03_")]
    assert len(clothing)==17 and {mat:sum(o["material"]==mat for o in clothing)
        for mat in ("m_12269","m_31501","m_31212")} == {"m_12269":8,"m_31501":1,"m_31212":8}
    anchor, = (o for o in clothing if o["id"]==CLOTHES_ANCHOR)
    assert "parent" not in anchor and anchor["transform"]["scale"]==[1,1,1]
    assert {o["id"] for o in scene["objects"] if "tracks" in o} == {CLOTHES_ANCHOR,CLOTHES04_ANCHOR,CLOTHES02_ANCHOR}
    curve = oracle.scene.objects[CLOTHES_ANCHOR].tracks["transform.position"]
    assert len(curve.keys)==158 and (curve.keys[0].tick,curve.keys[-1].tick)==(0,470065)
    assert all(k.interpolation=="linear" for k in curve.keys)
    base_x,base_y,base_z = anchor["transform"]["position"]
    assert all((k.value[0],k.value[2])==(base_x,base_z) for k in curve.keys)
    error,where = max((abs(curve.value_at(t)[1]-base_y-downer_reference(t)),t) for t in range(470065))
    assert error<1.6e-5 and curve.value_at(160000)[1]>base_y and curve.value_at(470065)[1]==base_y-.5
    assert abs(curve.value_at(235032)[1]-base_y+0.01171875)<1.6e-5
    print(json.dumps({"track_keys":len(curve.keys),"active_ticks":470065,"max_source_residual":error,"worst_tick":where}))
    for o in clothing:
        same = sources[o["id"].removeprefix("clothes03_")]
        assert (o["geometry"],o["material"])==(same["geometry"],same["material"])
        assert o["transform"]["scale"]==same["transform"]["scale"]
        assert o["transform"]["rotation"]==[0,0,0]
        if o is not anchor:
            assert o["parent"]==CLOTHES_ANCHOR
        x,y,z = same["transform"]["position"]
        expected = (95/32-x,y-3/32,-139/32-z)
        for t in (0,160000,235032,352549,470064):
            wx,wy,wz=object_world_position(oracle.scene,o["id"],t)
            assert abs(wx-expected[0])<1e-12 and abs(wz-expected[2])<1e-12
            assert abs(wy-expected[1]-downer_reference(t))<1.6e-5
    brown = [o for o in scene["objects"] if o["id"].startswith("monkeybrown_1523_")]
    brown_materials = {"m_11956", "m_31212"}
    selected = {name:o for name,o in sources.items() if name.startswith("r25160_o93_")
                and o["material"] in brown_materials}
    assert len(brown)==len(selected)==117 and sum(o["material"]=="m_11956" for o in brown)==113
    assert {o["id"].replace("monkeybrown_1523_","r25160_o93_") for o in brown} == set(selected)
    donor_exclusion = set(json.loads(donor.params["production"][0])["point_shadow_casters"]["exclude"])
    assert set(selected).isdisjoint(donor_exclusion)
    # Undo the separately authored Tumble occurrence from its source route;
    # then apply the two Event52 city transforms and this original house pose.
    source_map = json.loads((REPO / "samples/debris-village-study/tumble-hund-source-map.json").read_text())
    occurrence, = (r for r in source_map["cuts"]["tumble"]["mesh_occurrences"] if r["job"]==93)
    assert occurrence["identity"]["source"]==25160
    poses=[row["source_srt"] for row in occurrence["poses"]]
    assert [row["id"] for row in occurrence["poses"]]==[3455,3442,3427,3415,14387]
    assert [p[4] for p in poses]==[0,0,0,.5,0]
    donor_origin=tuple(sum(p[i] for p in poses[:-1])+sign*poses[-1][i]
                       for i,sign in zip((6,7,8),(-1,1,-1),strict=True))
    assert donor_origin==(-62.5,.125,-30.25)
    event52_origin=(116-48.5,.125,-48-18.75)
    for o in brown:
        ref = selected[o["id"].replace("monkeybrown_1523_","r25160_o93_")]
        assert (o["geometry"],o["material"]) == (ref["geometry"],ref["material"])
        assert o["transform"]["rotation"]==[0,0,0] and "parent" not in o
        assert o["transform"]["scale"]==ref["transform"]["scale"]==[1,1,1]
        x,y,z = ref["transform"]["position"]
        qx,qy,qz = (donor_origin[0]+32*x,32*y-donor_origin[1],donor_origin[2]-32*z)
        expected = (-(event52_origin[0]+qx+174)/32,(event52_origin[1]+qy-3)/32,(event52_origin[2]+qz-42)/32)
        assert max(abs(a-b) for a,b in zip(o["transform"]["position"],expected,strict=True)) < 1e-12

    clothes04 = [o for o in scene["objects"] if o["id"].startswith("clothes04_16139_")]
    roster = {"m_12256":8,"m_31212":4,"m_31580":1}
    selected = {name:o for name,o in sources.items() if name.startswith("r16139_o132_")
                and o["material"] in roster}
    assert len(clothes04)==len(selected)==13
    assert {m:sum(o["material"]==m for o in clothes04) for m in roster} == roster
    assert set(selected).isdisjoint(donor_exclusion)
    assert {o["id"].replace("clothes04_16139_","r16139_o132_") for o in clothes04} == set(selected)
    source04, = (r for r in source_map["cuts"]["tumble"]["mesh_occurrences"] if r["job"]==132)
    assert source04["identity"]["source"]==16139 and source04["identity"]["request"]==15794
    assert [row["id"] for row in source04["poses"]]==[3455,3442,3427,3414,15852,15805]
    op = [row["source_srt"] for row in source04["poses"]]
    assert [v[4] for v in op]==[0,0,0,1.5,0,0]   # the effective half-turn follows Tumble only
    donor04 = tuple(sum(v[i] for v in op[:4])+sign*sum(v[i] for v in op[4:])
                    for i,sign in zip((6,7,8),(-1,1,-1),strict=True))
    assert donor04==(-213,.125,-66.5)
    origin04 = (-24+op[-1][6],op[-2][7],-48+op[-1][8])
    assert origin04==(-56,.125,-30.5)
    fixed, = (o for o in clothes04 if o["id"]==CLOTHES04_ANCHOR)
    assert "parent" not in fixed and fixed["transform"]["scale"]==[1,1,1]
    curve04 = oracle.scene.objects[CLOTHES04_ANCHOR].tracks["transform.position"]
    assert len(curve04.keys)==159 and (curve04.keys[0].tick,curve04.keys[-1].tick)==(0,470065)
    px,py,pz = fixed["transform"]["position"]
    assert all(k.interpolation=="linear" and (k.value[0],k.value[2])==(px,pz) for k in curve04.keys)
    assert curve04.value_at(0)[1]==py and py-.011<curve04.value_at(321211)[1]<py-.010
    assert py+.284<curve04.value_at(411307)[1]<py+.285
    assert py+.49999<curve04.value_at(470064)[1]<curve04.value_at(470065)[1]==py+.5
    error,where = max((abs(curve04.value_at(t)[1]-py-downer_reference(t,DOWNER2_Y)),t)
                      for t in range(470065))
    assert error<5e-5
    print(json.dumps({"track":"downer2","keys":len(curve04.keys),"active_ticks":470065,
                      "max_source_residual":error,"worst_tick":where}))
    for o in clothes04:
        ref = selected[o["id"].replace("clothes04_16139_","r16139_o132_")]
        assert (o["geometry"],o["material"]) == (ref["geometry"],ref["material"])
        assert o["transform"]["rotation"]==[0,0,0] and o["transform"]["scale"]==ref["transform"]["scale"]==[1,1,1]
        assert o.get("parent") == (None if o is fixed else CLOTHES04_ANCHOR)
        x,y,z = ref["transform"]["position"]
        qx,qy,qz = (donor04[0]+32*x,32*y-donor04[1],donor04[2]-32*z)
        expected = (-(origin04[0]+qx+174)/32,(origin04[1]+qy-3)/32,(origin04[2]+qz-42)/32)
        for t in (0,321211,411307,470064):
            wx,wy,wz = object_world_position(oracle.scene,o["id"],t)
            assert abs(wx-expected[0])<1e-12 and abs(wz-expected[2])<1e-12
            assert abs(wy-expected[1]-downer_reference(t,DOWNER2_Y))<5e-5

    assert len({o["geometry"] for o in clothes04})==9
    clothes02 = [o for o in scene["objects"] if o["id"].startswith("clothes02_16156_")]
    roster02 = {"m_12262":4,"m_12269":3,"m_12260":3,"m_31613":1,"m_31212":4}
    known02 = {name:o for name,o in sources.items() if name.startswith("r16156_o120_")
               and o["material"] in roster02}
    assert len(clothes02)==len(known02)==15
    assert {m:sum(o["material"]==m for o in clothes02) for m in roster02}==roster02
    assert {o["id"].replace("clothes02_16156_","r16156_o120_") for o in clothes02}==set(known02)
    assert set(known02).isdisjoint(donor_exclusion)
    donor_materials = {m["id"]:m for m in json.loads(donor.params["scene"][0])["materials"]}
    for m in (m for m in scene["materials"] if m["id"] in {"m_12262","m_12260","m_31613"}):
        assert m=={**donor_materials[m["id"]],"emission":m["emission"]}
    source02, = (r for r in source_map["cuts"]["tumble"]["mesh_occurrences"] if r["job"]==120)
    assert source02["identity"]["source"]==16156 and source02["identity"]["request"]==15766
    assert source02["identity"]["ancestry"][-5:]==[15817,15801,15793,15781,15773]
    assert [row["id"] for row in source02["poses"]]==[3455,3442,3427,3414,15852,15817,15781]
    v02=[row["source_srt"] for row in source02["poses"]]
    assert [v[4] for v in v02]==[0,0,0,1.5,0,0,0]
    donor02 = tuple(sum(v[i] for v in v02[:4])+sign*sum(v[i] for v in v02[4:])
                    for i,sign in zip((6,7,8),(-1,1,-1),strict=True))
    assert donor02==(-272,.125,-39)
    origin02 = (-24+v02[-1][6],v02[-3][7],-48+v02[-1][8])
    assert origin02==(3,.125,-58)
    house02, = (o for o in clothes02 if o["id"]==CLOTHES02_ANCHOR)
    ax,ay,az = house02["transform"]["position"]
    curve02 = oracle.scene.objects[CLOTHES02_ANCHOR].tracks["transform.position"]
    # Matching knot offsets and interpolation imply the same previously
    # checked phase/error bound between knots; no second all-tick replay.
    for this,other in zip(curve02.keys,curve04.keys,strict=True):
        assert (this.tick,this.interpolation)==(other.tick,"linear")
        assert (this.value[0],this.value[2])==(ax,az)
        assert abs((this.value[1]-ay)-(other.value[1]-py))<1e-14
    for o in clothes02:
        ref = known02[o["id"].replace("clothes02_16156_","r16156_o120_")]
        assert (o["geometry"],o["material"])==(ref["geometry"],ref["material"])
        assert o["transform"]["rotation"]==[0,0,0] and o["transform"]["scale"]==ref["transform"]["scale"]==[1,1,1]
        assert o.get("parent") == (None if o is house02 else CLOTHES02_ANCHOR)
        x,y,z = ref["transform"]["position"]
        qx,qy,qz = (donor02[0]+32*x,32*y-donor02[1],donor02[2]-32*z)
        expected = (-(origin02[0]+qx+174)/32,(origin02[1]+qy-3)/32,(origin02[2]+qz-42)/32)
        for t in (0,321211,411307,470064):
            wx,wy,wz = object_world_position(oracle.scene,o["id"],t)
            assert abs(wx-expected[0])<1e-12 and abs(wz-expected[2])<1e-12
            assert abs(wy-expected[1]-downer_reference(t,DOWNER2_Y))<5e-5

    geometry02 = {o["geometry"] for o in clothes02}
    inherited_fields = {o["geometry"] for o in rosen+factory+clothing+brown+clothes04}
    assert len(geometry02-inherited_fields)==11 and geometry02&inherited_fields=={"patch_0214","patch_1478"}
    fields = {o["geometry"] for o in rosen+factory+clothing+brown+clothes04+clothes02}
    def prototypes(node):
        return json.loads(node.params["production"][0])["finite_patches"]["prototypes"]
    assert {q["geometry"]:q for q in prototypes(root)} == {
        q["geometry"]:q for q in prototypes(donor) if q["geometry"] in fields}
    trim = [o for o in rosen if o["material"]=="m_35365"]
    assert len(trim)==400 and len(fields)==72
    assert set(json.loads(root.params["production"][0])["point_shadow_casters"]["exclude"]) == {
        o["id"] for o in road_objects+trim}

    def subset(document, omit):
        # Drop only the named objects and recipes exclusive to their geometry;
        # never let a missing patch silently fall back to its carrier box.
        candidate = deepcopy(document)
        node = candidate.nodes["film"]
        sc, pr = [json.loads(node.params[k][0]) for k in ("scene","production")]
        sc["objects"] = [o for o in sc["objects"] if not omit(o)]
        used, names = {o["geometry"] for o in sc["objects"]}, {o["id"] for o in sc["objects"]}
        profiles = pr["finite_patches"]["prototypes"]
        profiles[:] = [q for q in profiles if q["geometry"] in used]
        if not profiles:
            del pr["finite_patches"]
        pr["point_shadow_casters"]["exclude"] = [s for s in pr["point_shadow_casters"]["exclude"] if s in names]
        node.params["scene"],node.params["production"] = [json.dumps(sc)],[json.dumps(pr)]
        return candidate

    def frame(document):
        return FrameOracle(document,document.nodes["film"])

    old_road = frame(subset(graph,lambda o: not o["id"].startswith("street_13497_")))
    isolated = subset(graph,lambda o: o["id"].startswith("factory_1522_"))
    behind_factory = frame(isolated)
    no_rosen = frame(subset(isolated,lambda o: o["id"].startswith("rosen_1521_")))
    outside_parent = deepcopy(isolated)
    wr = outside_parent.nodes["film"]
    misplaced = json.loads(wr.params["scene"][0])
    for ob in misplaced["objects"]:
        if ob["id"].startswith("rosen_1521_"):
            ob["transform"]["position"][2] += 48/32  # omit source 1409
    wr.params["scene"] = [json.dumps(misplaced)]
    wrong_rosen = frame(outside_parent)
    for obj in road_objects:
        obj["transform"]["position"][1] += .25/32  # the Event 55 parent, not Event 52
    wrong_root.params["scene"] = [json.dumps(scene)]
    omission = FrameOracle(wrong, wrong_root)

    def primary(film, t, x, y):
        names = []
        actual = film.renderer.shade
        def observe(hit, *args, **kwargs):
            names.append(hit.object_id)
            return actual(hit, *args, **kwargs)
        with patch.object(film.renderer, "shade", observe):
            rgb, depth, camera = film.sample(t, (x, y, x+1, y+1))
        assert len(names) == int(isfinite(depth[0]))
        return names[0] if names else None, tuple(rgb[:3]), depth[0], camera

    # Remove just the independently noncasting masonry, retain the same 26
    # shell sections, camera, receiver, light, tint and timing.
    no_trim = frame(subset(isolated,lambda o: o["material"]=="m_35365"))
    for t,x,y,piece,back in ((0,915,389,547,11), (235032,900,311,412,19), (470064,882,329,466,15)):
        owner,rgb,depth,_=primary(behind_factory,t,x,y)
        behind,old,far,_=primary(no_trim,t,x,y)
        assert owner==f"rosen_1521_p{piece}" and behind==f"rosen_1521_p{back}"
        assert .0004 < far-depth < .004 and rgb != old
        print(json.dumps({"scope":"factory omitted","masonry_tick":t,"pixel":[x,y],"piece":piece,"without_trim":back,
                          "depth_change":far-depth}))

    for t,x,y in ((0,900,308), (235032,892,292), (470064,892,276)):
        name, rgb, depth, _ = primary(behind_factory, t, x, y)
        assert name == "rosen_1521_p19" and 8 < depth < 9
        prior = primary(no_rosen,t,x,y)
        missing_parent = primary(wrong_rosen,t,x,y)
        assert depth < prior[2] and prior[1] != rgb
        assert missing_parent[0] != name and missing_parent[1] != rgb
        print(json.dumps({"scope":"factory omitted","rosen_tick":t,"pixel":[x,y],"primary":name,"depth":depth,
                          "without":prior[0],"without_parent":missing_parent[0]}))

    # In the complete edited graph the factory replaces the formerly visible
    # Rosen brick/masonry at these locations. Both buildings are real.
    for t,x,y,front,back in ((0,915,389,13,547), (235032,900,311,14,412),
                              (470064,882,329,8,466)):
        f,color,z,_=primary(oracle,t,x,y)
        b,prior,far,_=primary(behind_factory,t,x,y)
        assert f==f"factory_1522_p{front}" and b==f"rosen_1521_p{back}"
        assert z+3 < far and color!=prior
        print(json.dumps({"scope":"full study","tick":t,"pixel":[x,y],"factory":f,"depth":z,
                          "without_factory":b,"previous_depth":far}))
    for t,x,y in ((0,938,286), (235032,922,270), (470064,906,254)):
        f,color,z,_=primary(oracle,t,x,y)
        b,prior,far,_=primary(behind_factory,t,x,y)
        assert f=="factory_1522_p24" and b=="rosen_1521_p24" and z+2.5<far and color!=prior
    for t,x,y,part in ((0,935,237,49),(235032,931,229,49),(470064,883,225,23)):
        assert primary(oracle,t,x,y)[0]==f"rosen_1521_p{part}"

    only_new_clothes = frame(subset(graph,lambda o: o["id"].startswith("clothes03_")))
    without_clothes = frame(subset(graph,lambda o: o["id"].startswith(("clothes03_","clothes02_"))))
    frozen_graph = deepcopy(graph)
    frozen_node = frozen_graph.nodes["film"]
    frozen_scene = json.loads(frozen_node.params["scene"][0])
    frozen_anchor, = (o for o in frozen_scene["objects"] if o["id"]==CLOTHES_ANCHOR)
    del frozen_anchor["tracks"]  # keep every renderer, actor, parent and camera unchanged
    frozen_node.params["scene"] = [json.dumps(frozen_scene)]
    frozen = frame(frozen_graph)
    no_clothes04 = lambda o: o["id"].startswith("clothes04_")
    without04 = frame(subset(graph,no_clothes04))
    frozen_without04 = frame(subset(frozen_graph,no_clothes04))
    for t,wall,upper,ledge in ((0,(1364,368),(1308,102),(1406,144)),
                               (235032,(1252,368),(1322,88),(1252,130)),
                               (470064,(1294,354),(1350,74),(1294,102))):
        for xy,obj in ((wall,"r16682_o121_p0"),(upper,"r16688_o122_p0"),(ledge,"r16675_o128_p0")):
            name,rgb,z,_=primary(frozen,t,*xy)
            if t==0:
                assert primary(oracle,t,*xy)[:3]==(name,rgb,z)
            old,base,far,_=primary(without_clothes,t,*xy)
            assert name=="clothes03_"+obj and 2.5<z<3.5 and z<far and rgb!=base
            if xy==wall:
                assert old=="street_13497_1_0" and z+6<far
                # With Clothing03 alone omitted, the new mid-distance
                # wall should hide the road, but never the near facade.
                mid,_,mid_depth,_ = primary(only_new_clothes,t,*xy)
                expected = "p20" if t==470064 else "p2"
                assert mid=="clothes02_16156_"+expected and z+.8<mid_depth<far-5.9
            else:
                assert old is None and isinf(far)

    # Same input, camera and piece IDs. Removing only the source position
    # track must restore the frozen facade or a different surface.
    for t,xy,piece,prior in (
        (160000,(1394,124),"r16675_o128_p0","r16688_o122_p0"),
        (235032,(1252,130),"r16688_o122_p0","r16675_o128_p0"),
        (352549,(1352,108),"r16688_o122_p0","r16675_o128_p0"),
        (470064,(1394,92),"r16661_o129_p0","r16675_o128_p0"),
    ):
        current,color,z,_=primary(oracle,t,*xy)
        previous,old,depth,_=primary(frozen,t,*xy)
        assert current=="clothes03_"+piece and previous=="clothes03_"+prior
        assert abs(z-depth)>.0005
        if t==470064:
            # The new near-right source casters shade this pre-existing ledge
            # pair. They do not change either first hit or its depth.
            old_live = primary(without04,t,*xy)
            old_fixed = primary(frozen_without04,t,*xy)
            assert (old_live[0],old_live[2])==(current,z) and (old_fixed[0],old_fixed[2])==(previous,depth)
            assert old_live[1]!=old_fixed[1] and color==old and old_live[1]!=color
        else:
            assert color!=old
        print(json.dumps({"tick":t,"pixel":xy,"moving":current,"without_downer":previous,"depth":z,"previous_depth":depth}))
    current,sky,z,_=primary(oracle,470064,1350,74)
    held,old,depth,_=primary(frozen,470064,1350,74)
    assert current is None and isinf(z) and sky!=old
    assert held=="clothes03_r16688_o122_p0" and 2.9<depth<3.1

    # These are actual visible structural sections, not unused scenario data.
    without_brown = frame(subset(graph,lambda o: o["id"].startswith("monkeybrown_1523_")))
    incorrect = deepcopy(graph)
    br = incorrect.nodes["film"]
    scene_bad = json.loads(br.params["scene"][0])
    for o in scene_bad["objects"]:
        if o["id"].startswith("monkeybrown_1523_"):
            o["transform"]["position"][2] += 48/32  # inverse of original 1409 parent
    br.params["scene"] = [json.dumps(scene_bad)]
    wrong_brown_parent = frame(incorrect)
    for t,wall,roof in ((0,(1068,385),(1145,272)),
                        (235032,(1069,375),(1149,255)),
                        (470064,(1069,365),(1153,237))):
        for xy,obj in ((wall,"p344"),(roof,"p2055")):
            visible,color,z,_ = primary(oracle,t,*xy)
            before,prior,far,_ = primary(without_brown,t,*xy)
            misplaced = primary(wrong_brown_parent,t,*xy)
            assert visible=="monkeybrown_1523_"+obj and 5.7<z<6.7 and z<far and color!=prior
            assert misplaced[:3] != (visible,color,z) and (misplaced[0]!=visible or abs(misplaced[2]-z)>.25)
            if xy==wall:
                assert before=="street_13497_1_0" and far-z>4
            else:
                assert before is None and isinf(far)
            print(json.dumps({"scope":"full study","tick":t,"pixel":xy,"monkeybrown":visible,
                              "depth":z,"without_house":before,"wrong_parent":misplaced[0]}))

    def wrong_house_motion(anchor,mode):
        document = deepcopy(graph)
        node = document.nodes["film"]
        altered = json.loads(node.params["scene"][0])
        owner, = (o for o in altered["objects"] if o["id"]==anchor)
        if mode=="frozen":
            del owner["tracks"]
        else:
            assert mode=="skip city parent"
            owner["transform"]["position"][2] += 48/32
            for key in owner["tracks"][0]["keys"]:
                key["value"][2] += 48/32
        node.params["scene"] = [json.dumps(altered)]
        return frame(document)

    frozen04 = wrong_house_motion(CLOTHES04_ANCHOR,"frozen")
    misplaced04 = wrong_house_motion(CLOTHES04_ANCHOR,"skip city parent")
    for t,xy,piece,back in ((0,(1761,503),13,"street_13497_0_0"),
                            (0,(1682,220),1,None),
                            (411307,(1703,420),13,"street_13497_1_0"),
                            (470064,(1694,497),5,"street_13497_0_0"),
                            (470064,(1778,109),13,None)):
        name,rgb,z,_ = primary(oracle,t,*xy)
        absent,prior,far,_ = primary(without04,t,*xy)
        bad,_,wrong_z,_ = primary(misplaced04,t,*xy)
        assert name==f"clothes04_16139_p{piece}" and 2<z<2.5
        assert absent==back and far>z+3 and rgb!=prior
        assert bad!=name or abs(wrong_z-z)>.25
        if t==0:
            assert primary(frozen04,t,*xy)[:3]==(name,rgb,z)
        print(json.dumps({"layer":"clothing04","tick":t,"pixel":xy,"piece":name,
                          "depth":z,"without_house":absent,"wrong_parent_depth":wrong_z}))
    t,x,y = 470064,1694,497
    current,rgb,z,_ = primary(oracle,t,x,y)
    prior,old,prior_z,_ = primary(frozen04,t,x,y)
    # Two different opaque wall rows cross the same screen point. A
    # separate silhouette control below proves that motion changes RGB.
    assert (current,prior)==("clothes04_16139_p5","clothes04_16139_p13")
    assert rgb==old and abs(z-prior_z)<.001
    name,color,depth,_=primary(oracle,t,1778,109)
    old_id,sky,old_depth,_=primary(frozen04,t,1778,109)
    assert name=="clothes04_16139_p13" and isfinite(depth)
    assert old_id is None and isinf(old_depth) and color!=sky

    without02 = frame(subset(graph,lambda o: o["id"].startswith("clothes02_")))
    frozen02 = wrong_house_motion(CLOTHES02_ANCHOR,"frozen")
    misplaced02 = wrong_house_motion(CLOTHES02_ANCHOR,"skip city parent")
    for t,xy,piece,back,still in (
        (0,(1198,371),"p2","street_13497_1_0","p2"),
        (321211,(1184,463),"p20","street_13497_1_0","p20"),
        (411307,(1225,214),"p2",None,None),
        (470064,(1226,232),"p2",None,None),
        (470064,(1195,352),"p20","street_13497_1_0","p2"),
    ):
        oid = "clothes02_16156_"
        name,rgb,z,_ = primary(oracle,t,*xy)
        absent,prior,far,_ = primary(without02,t,*xy)
        held,old,held_z,_ = primary(frozen02,t,*xy)
        wrong,_,bad_z,_ = primary(misplaced02,t,*xy)
        assert name==oid+piece and 4.4<z<5.0
        assert absent==back and far>z+1.4 and rgb!=prior
        assert held==(oid+still if still else None)
        assert wrong!=name and bad_z+1.5<z
        if still is None:
            assert isinf(held_z) and rgb!=old
        if t==0:
            assert (name,rgb,z)==(held,old,held_z)
        print(json.dumps({"layer":"clothing02","tick":t,"pixel":xy,"piece":name,
                          "depth":z,"without_house":absent,"without_motion":held}))
    roof_depths = []
    for t, tangent in ((0, .5), (235032, 8/17), (470064, 4/9)):
        owner, rgb, depth, camera = primary(oracle, t, 960, 540)
        prior = primary(old_road, t, 960, 540)
        wrong_depth = primary(omission, t, 960, 540)[2]
        assert owner == "street_13497_1_0" and (owner, rgb, depth) == prior[:3]
        assert isfinite(wrong_depth) and depth - wrong_depth > .01
        assert min(rgb) > 0 and abs(camera.vertical_tangent - tangent) < 2**-20
        for (x,y), expected in (
                ((960,900), "ms02_south_18823_8"),
                ((1320,800), "ms02_south_18821_1"),
                ((1680,1010), "ms02_south_18857_10")):
            hit = primary(oracle, t, x, y)
            without = primary(old_road, t, x, y)
            assert hit[0] == expected and without[0].startswith("street_13497_")
            assert isfinite(hit[2]) and isfinite(without[2]) and without[2] - hit[2] > 1
            assert hit[1] != without[1]
            if x == 960:
                roof_depths.append(hit[2])
        assert isfinite(primary(oracle, t, 960, 1019)[2])
        outside = primary(oracle, t, 960, 1020)
        assert outside[:3] == (None, (0.,0.,0.), float("inf"))
    assert roof_depths[0] < roof_depths[1] < roof_depths[2], roof_depths
    print(json.dumps({"roof_depths": roof_depths, "shot_ticks": [0,235032,470064]}))


def link_check(folder):
    master, text, join, credits_end, event55_start, clock_sha = PREFIX["make_prefix"](folder)
    assert (join, credits_end, event55_start) == (705098, 940130, 235033)
    end = source_clock(96)
    assert end == 1410195
    (folder / PATH.name).write_bytes(PATH.read_bytes())
    clock_path = folder / "test-clock.song.json"
    clock = json.loads(clock_path.read_bytes())
    clock["duration_ticks"] = end
    clock_path.write_text(json.dumps(clock, sort_keys=True), encoding="utf-8")
    nwas = nw13_audio.compile_to_nwas(clock)
    assert audio_song.decode_song(nwas)["duration_ticks"] == end
    assert text.count(clock_sha) == 1 and text.count("input clips event55.out") == 1
    text = text.replace(clock_sha, sha256(nwas).hexdigest()).replace("input clips event55.out", "input clips event52.out")
    text += f'''node event52 nw.film.clip@1.0.0 frequency=initialization residency=logical
  param duration {end - credits_end}
  param local_start 0
  param label "Source visuals beats 64-96"
  param production {PATH.name}
  input previous event55.out
'''
    master.write_text(text, encoding="utf-8")
    code, cli = PREFIX["validate_cli"](master)
    assert not code and cli["composition"] == {"clips":3,"titles":0,"score_end":end,"presentation_end":end}, cli
    graph = compiler.load_graph(master)
    film = composition.read(graph)
    expected = ((0, join, 0), (join, credits_end, event55_start), (credits_end, end, 0))
    assert tuple((c.start,c.end,c.local_start) for c in film.clips) == expected
    assert film.clips[-1].sources == {"graph":sha256(PATH.read_bytes()).hexdigest()}
    def active(t):
        return [(ordinal, t-c.start+c.local_start) for ordinal,c in enumerate(film.clips) if c.start<=t<c.end]
    assert active(940129)==[(1,470064)] and active(940130)==[(2,0)]
    assert active(1410194)==[(2,470064)] and active(1410195)==[]
    for extent in PREFIX["PROFILES"]:
        atlas = whole.overlay_atlas(film, extent)
        _, params, _, frame, _, shaders, scratch = whole.lower_program(graph, film, atlas, extent)
        blocks = PREFIX["cue_blocks"](frame)
        assert tuple(PREFIX["operands"](b[0]) for b in blocks) == expected
        assert len(shaders) == 10 and scratch
        for ordinal, block in enumerate(blocks):
            PREFIX["verify_dispatches"](block, shaders, ordinal, 16+ordinal)
        table, = (p for p in params if p.parameter_id == 18 and p.type == "film_scene_v1")
        print(json.dumps({"extent": extent,"ranges":expected,"roles":len(shaders),
                          "event52_table_sha256":sha256(table.value).hexdigest()}))
    # Owner A starts exactly after B's half-open end; any tail clipping or
    # whole-film scope change is outside this disposable composition.


def studio_round_trip(folder):
    session = GraphEditorSession.open(PATH)
    app = StudioApplication(session=session,pipeline=SimpleNamespace(apply_edit=lambda value:value))
    original = session.parameter("film","scene")[0]
    digest = session.semantic_digest
    scene = json.loads(original)
    scene["lights"][0]["intensity"] = 1.75
    assert app.set_parameter("film","scene",[json.dumps(scene)]).valid
    saved = session.save(folder/"studio-visuals-02.nwgraph")
    assert GraphEditorSession.open(saved).semantic_digest == session.semantic_digest != digest
    assert app.undo().valid and session.semantic_digest == digest
    assert session.parameter("film","scene")[0] == original


def main():
    code, result = PREFIX["validate_cli"](PATH)
    assert not code and result["valid"], result
    visible_scene()
    with TemporaryDirectory(prefix="debris-event52-") as tmp:
        folder = Path(tmp)
        link_check(folder)
        studio_round_trip(folder)
    print("PASS: stock CLI and three-link source lowering at FHD/QHD/UHD; Event 52 facade occlusion, road, camera and Studio controls.")


if __name__ == "__main__":
    main()
