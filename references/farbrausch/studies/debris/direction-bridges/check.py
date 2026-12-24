"""Portable verifier for the same-shot source 86 train, bridge and facade study; no GPU or playback."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from math import isfinite, pi, sin
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[4] / "tools"))

import nw03_compiler as compiler
from nw08_editor import GraphEditorSession
from nw08_studio import StudioApplication
from nw13_film import FrameOracle
import nw13_scene as scene
import nw20_composition as composition
import nw20_whole_film as whole


def main():
    path = HERE / "direction-bridges.nwgraph"
    graph = compiler.load_graph(path)
    root = graph.nodes["film"]
    run = FrameOracle(graph, root)
    doc, options = [json.loads(root.params[k][0]) for k in ("scene", "production")]
    objects = {o["id"]: o for o in doc["objects"]}
    beat = lambda b: (b * 8 * 1687 * 48000 + 44099) // 44100
    a, m, b = map(beat, (128, 144, 160))
    duration, mid = b-a, m-a
    assert (a, m, b, duration, mid) == (1880260, 2115292, 2350324, 470064, 235032)
    assert doc["duration_ticks"] == duration
    assert Counter(n.split("_")[1] for n in objects if n.startswith("bridge_")) == {"967": 24, "965": 48}
    assert sorted(n for n, o in objects.items() if o.get("tracks")) == ["car_00_33677", "cube_1196", "road_sw"]
    facade = {n:o for n,o in objects.items() if n.startswith("r15220_o61_")}
    assert Counter(o["material"] for o in facade.values()) == {"m_11956":25,"m_31501":1,"m_35365":400}
    road_ids = ["road_sw","road_se","road_nw","road_ne"]
    trim_ids = sorted(n for n,o in facade.items() if o["material"]=="m_35365")
    train_ids=sorted(n for n in objects if n.startswith(("car_","step_")))
    assert len(train_ids)==77 and objects["car_00_33677"].get("parent") is None
    assert all(objects[n]["parent"]=="car_00_33677" for n in train_ids if n!="car_00_33677")
    assert options["point_shadow_casters"] == dict(version=2, lights=["light_1037"], exclude=road_ids+trim_ids+train_ids)
    prototypes = {q["geometry"]:q for q in options["finite_patches"]["prototypes"]}
    park_wall,park_roof="park_16913_12269","park_16913_31501"
    park_ids={park_wall,park_roof}
    assert {n for n in objects if n.startswith("park_")}==park_ids
    assert all(objects[n]["parent"]=="road_sw" for n in park_ids)
    assert [len(prototypes[n]["faces"]) for n in (park_wall,park_roof)]==[5,1]
    roof=prototypes[park_roof]["faces"][0]
    assert roof["origin"][1]==31/64 and roof["u"][1]==roof["v"][1]==0
    assert all(f["origin"][1]==-31/64 for f in prototypes[park_wall]["faces"])
    assert {objects[n]["material"] for n in park_ids}=={"m_12269","m_31501"}
    hull_owners={33677:4,33744:2,33716:14,33659:21,33933:21}
    assert {int(n[5:]):len(q["faces"]) for n,q in prototypes.items() if n.startswith("hull_")}==hull_owners
    assert Counter(objects[n]["material"] for n in train_ids if n.startswith("car_"))=={
        f"train_mat_{id}":11 for id in hull_owners}
    assert all(q["corners"]==4 and q["sides"]=="front" for n,p in prototypes.items() if n.startswith("hull_") for q in p["faces"])
    def ys(face):
        y,dy,ey=map(lambda k:face[k][1],("origin","u","v"))
        a,b=face["corner2"]
        return (y,y+dy,y+ey,y+a*dy+b*ey)
    profile={round(32*y,5) for n,q in prototypes.items() if n.startswith("hull_") for f in q["faces"] for y in ys(f)}
    assert sorted(profile)==[-1.5,1.39,1.515,1.64,1.7025]
    geometries = {o["geometry"] for o in facade.values()}
    assert len(geometries)==20 and sum(len(prototypes[n]["faces"]) for n in geometries)==140
    assert all(o["parent"]=="road_sw" for o in facade.values())
    donor = compiler.load_graph(HERE.parents[4]/"samples/debris-village-study/tumble-source.nwgraph")
    donor_root = donor.nodes["film"]
    donor_source, donor_prod = [json.loads(donor_root.params[k][0]) for k in ("scene","production")]
    donor_objects = {o["id"]:o for o in donor_source["objects"] if o["id"] in facade}
    assert donor_objects.keys()==facade.keys()
    for q in donor_prod["finite_patches"]["prototypes"]:
        if q["geometry"] in geometries:
            assert prototypes[q["geometry"]]==q
    assert [l["id"] for l in doc["lights"]] == ["light_1037", "light_1064"]
    optics = options["camera_optics"]
    assert optics["content_aspect"] == [2, 1] and optics["phase"] == [0, 1, duration]
    assert optics["layers"][0] == dict(mode=35, amplitude=[.01600000075995922,.01600000075995922,0],
                                   frequency=[3.375,3.375,0])
    for n, extents in (("plate_32532", [18.75,1,4.75]), ("plate_32344", [13,1,4.75]),
                       ("cube_hull_1196", [9,9,9])):
        assert [64*float(v) for v in graph.nodes[n].params["half_extents"]] == extents
    for id in (34020,34021):
        assert max(abs(64*float(w)-q) for w,q in zip(graph.nodes[f"endstep_shape_{id}"].params["half_extents"],(.25,.4,2)))<1e-7
    for t in (0, 32641, 117516, mid, 267936, 352548, duration-1):
        phase = t / duration
        j = .004999999888241291*sin(2*pi*48*phase)
        k = .010000020265579224*sin(2*pi*31*phase)
        def original(name):
            matrix = scene.world_matrix(run.scene, name, t)
            return (-32*matrix[0][3]-j, 32*matrix[1][3]-j-k, 32*matrix[2][3]-j)
        for key, x, z in (("sw",-128,-128),("se",128,-128),("nw",-128,128),("ne",128,128)):
            assert max(abs(p-q) for p,q in zip(original("road_"+key), (x,0,z))) < .000116
        assert max(abs(p-q) for p,q in zip(original("cube_1196"),(-50+24*phase,27+2*sin(2*pi*phase),-46))) < .000267
        # 16913 bottom-origin shell: parent 16879 +.25turn/-64,0,14,
        # outer 1441 +.5turn/-83,.125,0. Both authored owners share that pose.
        for n in park_ids:
            assert max(abs(p-q) for p,q in zip(original(n),(-19,15.625,-14)))<.000116
            mp=scene.world_matrix(run.scene,n,t)
            assert abs(mp[2][0]+1)<1e-9 and abs(mp[0][2]-1)<1e-9
        # 1016's train does not share city jitter. Every component tracks
        # its separated parent, even at nonzero city-wave ticks.
        for car in range(11):
            z=-320-10.375*car+500*phase
            def world(name):
                m=scene.world_matrix(run.scene,name,t)
                assert abs(m[2][0]-1)<1e-9 and abs(m[0][2]+1)<1e-9
                return [-32*m[0][3],32*m[1][3],32*m[2][3]]
            expected=(9.5,22.75,z)
            assert all(max(abs(u-v) for u,v in zip(world(f"car_{car:02}_{id}"),expected))<1e-7 for id in hull_owners)
            for id,loc in ((34020,(9.5,21.2,z+5)),(34021,(9.5,20.825,z+5.050000190734863))):
                assert max(abs(u-v) for u,v in zip(world(f"step_{car:02}_{id}"),loc))<1e-7
        # Replacing the occurrence's outer transform, not its mesh: donor
        # 3455/3442/3427 add (-184,0,-43); the new 1442 pose adds (0,0,-88).
        # Invert the chart and common city motion to compare all 426 parts,
        # not just the building's nominal world origin.
        for name,obj in facade.items():
            kept=donor_objects[name]
            assert obj["material"]==kept["material"] and obj["geometry"]==kept["geometry"]
            assert obj["transform"]["rotation"]==kept["transform"]["rotation"]
            assert obj["transform"]["scale"]==kept["transform"]["scale"]
            q=kept["transform"]["position"]
            assert max(abs(p-c) for p,c in zip(original(name),(-32*q[0]+184,32*q[1],32*q[2]-45)))<.000116
        # The two original occurrences share the underlying mesh but have
        # different outer transforms. Undo those transforms before testing
        # the same continuous three-lane span and two widths, independently.
        spans = {(owner,lane):[] for owner in (967,965) for lane in range(3)}
        for name in objects:
            if not name.startswith("bridge_"):
                continue
            _, owner, leaf, copy, piece, lane = name.split("_")
            x, y, z = original(name)
            width = (18.75 if int(leaf)==32532 else 13)
            along, cross = (1-z,x-4) if owner=="967" else (x+55,z+47)
            local_y = y-(2.125 if owner=="967" else -12)
            c0 = (-9.375 if int(leaf)==32532 else -6.5 + 13*(int(piece)+1)) + 57.75*int(copy)
            assert abs(along-c0)<.000116 and abs(cross-5.625*(int(lane)-1))<.000116
            assert abs(local_y - 17.375) < .000116
            # The resulting deck center is 17.375 in both subtree branches.
            spans[int(owner),int(lane)].append((round(along-width/2,3),round(along+width/2,3)))
            pose=scene.world_matrix(run.scene,name,t)
            assert (abs(pose[2][0]-1)<1e-10 if owner=="967" else abs(pose[0][0]-1)<1e-10)
        for (owner,lane),parts in spans.items():
            parts.sort()
            assert len(parts)==(8 if owner==967 else 16)
            assert parts[0][0]==-18.75 and parts[-1][1]==(96.75 if owner==967 else 212.25)
            assert all(p[1]==q[0] for p,q in zip(parts,parts[1:]))
        _,_,zoom=run.scene.film_camera_optics.pose(t)
        assert abs(zoom-(1.5+.375*phase))<1e-6

    def alternative(mode, *, without_park=False):
        g=deepcopy(graph)
        r=g.nodes["film"]
        s,p=deepcopy(doc),deepcopy(options)
        if mode in ("bridge_965", "bridge_967", "cube_1196"):
            s["objects"]=[o for o in s["objects"] if not o["id"].startswith(mode)]
        elif mode=="park_identity_local":
            for obj in s["objects"]:
                if obj["id"] in park_ids:
                    obj["transform"]["rotation"]=[0,-180,0]
        elif mode in ("no_park_cast","no_deck_or_park_cast"):
            extra=park_ids if mode=="no_park_cast" else park_ids|{n for n in objects if n.startswith("bridge_")}
            p["point_shadow_casters"]["exclude"]+=sorted(extra)
        elif mode=="unchanged":
            pass
        elif mode in ("still", "no_turn"):
            cube=next(o for o in s["objects"] if o["id"]=="cube_1196")
            cube["tracks"]=[] if mode=="still" else [t for t in cube["tracks"] if t["channel"]!="transform.rotation"]
        elif mode in ("no_train","no_steps","still_train","box_hull"):
            if mode=="still_train":
                next(o for o in s["objects"] if o["id"]=="car_00_33677").pop("tracks")
            elif mode=="box_hull":
                # Invert the reshaping, keep exact topology/material slots,
                # and restore the original 3x1x7 undistorted planar grid.
                original_z=[(j/7-.5)*3 for j in range(8)]
                def raw(q):
                    return [q[0],(1.5 if q[1]>0 else -1.5)/32,min(original_z,key=lambda x:abs(x-32*q[2]))/32]
                for proto in p["finite_patches"]["prototypes"]:
                    if not proto["geometry"].startswith("hull_"):
                        continue
                    for face in proto["faces"]:
                        o,u,v=[face[k] for k in ("origin","u","v")]
                        A,B,D=map(raw,(o,[x+y for x,y in zip(o,u)],[x+y for x,y in zip(o,v)]))
                        face.update(origin=A,u=[y-x for x,y in zip(A,B)],v=[y-x for x,y in zip(A,D)],corner2=[1,1])
            else:
                removed={n for n in train_ids if mode=="no_train" or n.startswith("step_")}
                s["objects"]=[o for o in s["objects"] if o["id"] not in removed]
                used={o["geometry"] for o in s["objects"]}
                p["finite_patches"]["prototypes"]=[q for q in p["finite_patches"]["prototypes"] if q["geometry"] in used]
                p["point_shadow_casters"]["exclude"]=[n for n in p["point_shadow_casters"]["exclude"] if n not in removed]
        elif mode in ("no_house","no_trim","house_only_light"):
            if mode=="house_only_light":
                # Keep the exact visible geometry; only the deck caster role
                # is changed, not the light, surface material, or depth.
                p["point_shadow_casters"]["exclude"]+=sorted(n for n in objects if n.startswith("bridge_"))
            else:
                removed=set(facade) if mode=="no_house" else set(trim_ids)
                s["objects"]=[o for o in s["objects"] if o["id"] not in removed]
                used={o["geometry"] for o in s["objects"]}
                p["finite_patches"]["prototypes"]=[q for q in p["finite_patches"]["prototypes"] if q["geometry"] in used]
                p["point_shadow_casters"]["exclude"]=[n for n in p["point_shadow_casters"]["exclude"] if n not in removed]
        elif mode in ("skip_center","skip_center_without_house"):
            if mode=="skip_center_without_house":
                s["objects"]=[o for o in s["objects"] if o["id"] not in facade]
                p["finite_patches"]["prototypes"]=[q for q in p["finite_patches"]["prototypes"] if q["geometry"] not in geometries]
                p["point_shadow_casters"]["exclude"]=road_ids+train_ids
            # Reverse only the original local-Z -5.625 recenter. This is
            # source +X for 967 after its quarter-turn, but +Z for 965.
            for obj in s["objects"]:
                pos=obj["transform"]["position"]
                if obj["id"].startswith("bridge_967_"):
                    pos[0]-=5.625/32
                elif obj["id"].startswith("bridge_965_"):
                    pos[2]+=5.625/32
        else:
            assert mode=="no_shaker"
            p["camera_optics"]["layers"][0]["amplitude"]=[0,0,0]
        if without_park:
            s["objects"]=[o for o in s["objects"] if o["id"] not in park_ids]
            p["finite_patches"]["prototypes"]=[q for q in p["finite_patches"]["prototypes"] if q["geometry"] not in park_ids]
        r.params["scene"]=[json.dumps(s)]
        r.params["production"]=[json.dumps(p)]
        return FrameOracle(g,r)

    def pixel(w, t, x, y):
        owners = []
        shade = w.renderer.shade
        def observed(h, *args, **kwargs):
            owners.append(h.object_id)
            return shade(h, *args, **kwargs)
        with patch.object(w.renderer, "shade", observed):
            rgb, depth, _ = w.sample(t,(x,y,x+1,y+1))
        assert len(owners)==int(isfinite(depth[0]))
        return owners[0] if owners else None, rgb[:3], depth[0]

    for mode,cases in (
        ("bridge_967", ((0,345,386,"bridge_967_32344_1_2_0","road_sw"),
                        (0,961,492,"bridge_967_32532_1_0_0","road_sw"))),
        ("bridge_965", ((mid,1280,819,"bridge_965_32344_0_2_1","road_sw"),
                        (duration-1,1280,900,"bridge_965_32532_1_0_2","road_sw"))),
        ("cube_1196", ((0,1504,153,"cube_1196",None),
                        (mid,1453,153,"cube_1196",None),
                        (duration-1,1300,111,"cube_1196",None)))):
        removed=alternative(mode)
        for t,x,y,wanted,behind in cases:
            who,rgb,z=pixel(run,t,x,y)
            before,base,dist=pixel(removed,t,x,y)
            assert who==wanted and before==behind and z+.2<dist and rgb!=base
    off_center=alternative("skip_center")
    no_park=alternative("unchanged",without_park=True)
    off_center_no_park=alternative("skip_center",without_park=True)
    for x,y,correct,incorrect,margin in (
        (345,386,"bridge_967_32344_1_2_0","road_sw",5),
        (1493,526,"bridge_965_32532_0_0_0","road_sw",.8),
        (1739,554,"road_sw","bridge_965_32532_0_0_2",-1),
    ):
        # On the right these old edge witnesses are now hidden by park05.
        # Keep their diagnostic only in a controlled house-off comparison.
        before,rgb,z=pixel(run if x==345 else no_park,0,x,y)
        after,wrong,zz=pixel(off_center if x==345 else off_center_no_park,0,x,y)
        assert before==correct and after==incorrect and rgb!=wrong
        assert (z+margin<zz if margin>0 else zz+.75<z)

    no_house, no_trim, no_deck_cast=map(alternative,("no_house","no_trim","house_only_light"))
    # The earlier spurious-edge contrast remains testable in an isolated
    # bridge counterfactual, but the new closer house hides it in the scene.
    assert pixel(run,0,17,414)[0]=="r15220_o61_p18"
    assert pixel(off_center,0,17,414)[0]=="r15220_o61_p18"
    assert pixel(no_house,0,17,414)[0] is None
    assert pixel(alternative("skip_center_without_house"),0,17,414)[0]=="bridge_967_32344_1_2_2"
    for t,x,y,part,previous in ((0,175,394,18,"bridge_967_32344_1_2_2"),
                              (mid,24,441,18,"bridge_967_32344_1_2_2"),
                              (0,11,898,10,"road_se")):
        who,rgb,z=pixel(run,t,x,y)
        behind,other,zz=pixel(no_house,t,x,y)
        assert who==f"r15220_o61_p{part}" and behind==previous and z+.45<zz and rgb!=other
    for t,x,y,part,wall,back in ((0,311,670,232,14,"road_sw"),(duration-1,107,348,169,18,None),
                                (duration-1,124,900,1048,10,"road_se")):
        who,rgb,z=pixel(run,t,x,y)
        wall_id,base,dz=pixel(no_trim,t,x,y)
        previous,_,far=pixel(no_house,t,x,y)
        assert who==f"r15220_o61_p{part}" and who in trim_ids and previous==back
        assert wall_id==f"r15220_o61_p{wall}" and rgb!=base and .00025<dz-z<.002 and dz+.5<far
        if t==0:
            seen,lit,same=pixel(no_deck_cast,t,x,y)
            assert seen==who and same==z and sum(lit)>sum(rgb)+.002
    # In the composed scene either caster can independently block 1037
    # at this late masonry point. Removing only one must not brighten it.
    no_park_cast=alternative("no_park_cast")
    no_both_cast=alternative("no_deck_or_park_cast")
    t,x,y=duration-1,124,900
    who,rgb,z=pixel(run,t,x,y)
    assert pixel(no_deck_cast,t,x,y)==pixel(no_park_cast,t,x,y)==(who,rgb,z)
    seen,lit,same=pixel(no_both_cast,t,x,y)
    assert seen==who=="r15220_o61_p1048" and same==z and sum(lit)>sum(rgb)+.002
    who,rgb,z=pixel(run,0,961,492)
    seen,lit,same=pixel(no_park_cast,0,961,492)
    assert seen==who=="bridge_967_32532_1_0_0" and same==z and sum(lit)>sum(rgb)+.002
    no_train, still_train, no_steps, box=map(alternative,("no_train","still_train","no_steps","box_hull"))
    for t,x,y,body,behind in (
            (mid,293,412,"car_00_33677","bridge_967_32344_1_2_0"),
            (376051,1580,615,"car_10_33744","bridge_967_32344_0_2_0")):
        who,rgb,z=pixel(run,t,x,y)
        prev,base,dist=pixel(no_train,t,x,y)
        assert who==body and prev==behind and rgb!=base and z+.2<dist
        assert pixel(still_train,t,x,y)==(prev,base,dist)
    for t,x,y in ((mid,349,374),(376051,1832,543)):
        who,rgb,z=pixel(run,t,x,y)
        prev,base,dist=pixel(box,t,x,y)
        assert who==prev==("car_00_33659" if t==mid else "car_10_33659") and rgb!=base and z+.02<dist
    for t,x,y,step,plate in (
            (mid,366,468,"step_00_34020","bridge_967_32344_1_1_1"),
            (mid,368,479,"step_00_34021","bridge_967_32344_1_1_1"),
            (376051,1912,799,"step_10_34021","bridge_967_32344_0_1_1")):
        who,rgb,z=pixel(run,t,x,y)
        prev,base,dist=pixel(no_steps,t,x,y)
        assert who==step and prev==plate and z+.10<dist and rgb!=base
    who,rgb,z=pixel(run,mid,5,348)
    prev,base,dist=pixel(no_house,mid,5,348)
    assert who=="r15220_o61_p18" and prev=="car_02_33677" and rgb!=base and z+.8<dist

    # These older controls inspect the source cube behind the new foreground.
    # Preserve the original live camera, materials and time in both arms.
    still_cube=alternative("still",without_park=True)
    assert pixel(no_park,0,1517,255)==pixel(still_cube,0,1517,255)
    assert pixel(still_cube,duration-1,1395,251)[0] is None
    no_turn=alternative("no_turn",without_park=True)
    assert pixel(no_turn,mid,1425,414)[0]=="road_sw"
    assert pixel(alternative("no_shaker",without_park=True),mid,1425,414)[0]=="road_sw"
    who,rgb,z=pixel(no_park,267936,1406,363)
    other,base,dist=pixel(no_turn,267936,1406,363)
    assert who==other=="cube_1196" and z+.1<dist and rgb!=base

    wrong_pose=alternative("park_identity_local")
    for t,x,y,behind in ((0,1523,248,"cube_1196"),(mid,1602,259,"cube_1196"),
                         (0,1493,526,"bridge_965_32532_0_0_0"),
                         (mid,1623,603,"bridge_965_32532_0_0_1")):
        who,rgb,z=pixel(run,t,x,y)
        old,new,far=pixel(no_park,t,x,y)
        assert who==park_wall and old==behind and rgb!=new and z+.70<far
        if behind=="cube_1196":
            assert pixel(wrong_pose,t,x,y)==(old,new,far)
    def read(name, suffix):
        assert name==path.name and suffix==path.suffix
        return path.read_bytes()
    name,source,count,hashes=composition._linked_graph(read,path.name,1920,1080)
    assert count==duration and hashes=={"graph":sha256(path.read_bytes()).hexdigest()}
    clip=composition.Clip("source86","Direction bridges",name,0,duration,0,source,hashes)
    for size in ((1920,1080),(2560,1440),(3840,2160)):
        data,scratch,shaders,_=whole.scene_program(clip,0,8,100,size,portable_scene=True)
        assert [x.entry_point for x in shaders]==["CSMain","FilmPrepare","FilmRefit"] and data and scratch
        print("Linked source",size,len(data),scratch,[q.hlsl_sha256[:8] for q in shaders])
    with TemporaryDirectory() as td:
        session=GraphEditorSession.open(path)
        app=StudioApplication(session=session,pipeline=SimpleNamespace(apply_edit=lambda value:value))
        before=session.semantic_digest
        for node,value in (
            ("plate_32344",["0.20","0.015625","0.07421875"]),
            ("endstep_shape_34021",["0.008","0.00625","0.03125"]),
        ):
            assert app.set_parameter(node,"half_extents",value).valid
        newdoc=deepcopy(doc)
        for obj in newdoc["objects"]:
            if obj["id"] in park_ids:
                obj["transform"]["position"][0]+=.125
        token=json.dumps(newdoc,sort_keys=True,separators=(",",":"))
        assert app.set_parameter("film","scene",[token]).valid
        saved=session.save(Path(td)/path.name)
        assert GraphEditorSession.open(saved).semantic_digest==session.semantic_digest!=before
        assert app.undo().valid and session.semantic_digest!=before
        assert app.undo().valid and session.semantic_digest!=before
        assert app.undo().valid and session.semantic_digest==before
    print("Source 86: two bridge placements, train motion/hull/step ablations, facade and park-group occlusion, camera/clock and Studio checks pass.")


if __name__=="__main__":
    main()
