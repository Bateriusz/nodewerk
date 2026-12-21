"""Portable verifier for the same-shot source 86 bridge and facade study; no GPU or playback."""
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
    assert sorted(n for n, o in objects.items() if o.get("tracks")) == ["cube_1196", "road_sw"]
    facade = {n:o for n,o in objects.items() if n.startswith("r15220_o61_")}
    assert Counter(o["material"] for o in facade.values()) == {"m_11956":25,"m_31501":1,"m_35365":400}
    road_ids = ["road_sw","road_se","road_nw","road_ne"]
    trim_ids = sorted(n for n,o in facade.items() if o["material"]=="m_35365")
    assert options["point_shadow_casters"] == dict(version=2, lights=["light_1037"], exclude=road_ids+trim_ids)
    prototypes = {q["geometry"]:q for q in options["finite_patches"]["prototypes"]}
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

    def alternative(mode):
        g=deepcopy(graph)
        r=g.nodes["film"]
        s,p=deepcopy(doc),deepcopy(options)
        if mode in ("bridge_965", "bridge_967", "cube_1196"):
            s["objects"]=[o for o in s["objects"] if not o["id"].startswith(mode)]
        elif mode in ("still", "no_turn"):
            cube=next(o for o in s["objects"] if o["id"]=="cube_1196")
            cube["tracks"]=[] if mode=="still" else [t for t in cube["tracks"] if t["channel"]!="transform.rotation"]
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
                p["point_shadow_casters"]["exclude"]=road_ids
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
                        (mid,350,412,"bridge_967_32344_1_2_0","road_sw"))),
        ("bridge_965", ((0,1493,526,"bridge_965_32532_0_0_0","road_sw"),
                        (mid,1623,603,"bridge_965_32532_0_0_1","road_sw"))),
        ("cube_1196", ((0,1517,255,"cube_1196",None),
                        (mid,1425,414,"cube_1196","road_sw"),
                        (duration-1,1395,251,"cube_1196",None)))):
        removed=alternative(mode)
        for t,x,y,wanted,behind in cases:
            who,rgb,z=pixel(run,t,x,y)
            before,base,dist=pixel(removed,t,x,y)
            assert who==wanted and before==behind and z+.2<dist and rgb!=base
    off_center=alternative("skip_center")
    for x,y,correct,incorrect,margin in (
        (345,386,"bridge_967_32344_1_2_0","road_sw",5),
        (1493,526,"bridge_965_32532_0_0_0","road_sw",.8),
        (1739,554,"road_sw","bridge_965_32532_0_0_2",-1),
    ):
        before,rgb,z=pixel(run,0,x,y)
        after,wrong,zz=pixel(off_center,0,x,y)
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
        if t==0 or x==124:
            seen,lit,same=pixel(no_deck_cast,t,x,y)
            assert seen==who and same==z and sum(lit)>sum(rgb)+.002
    assert pixel(run,0,1517,255)==pixel(alternative("still"),0,1517,255)
    assert pixel(alternative("still"),duration-1,1395,251)[0] is None
    assert pixel(alternative("no_turn"),mid,1425,414)[0]=="road_sw"
    assert pixel(alternative("no_shaker"),mid,1425,414)[0]=="road_sw"
    who,rgb,z=pixel(run,267936,1406,363)
    other,base,dist=pixel(alternative("no_turn"),267936,1406,363)
    assert who==other=="cube_1196" and z+.1<dist and rgb!=base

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
        assert app.set_parameter("plate_32344","half_extents",["0.20","0.015625","0.07421875"]).valid
        saved=session.save(Path(td)/path.name)
        assert GraphEditorSession.open(saved).semantic_digest==session.semantic_digest!=before
        assert app.undo().valid and session.semantic_digest==before
    print("Source 86: two independently visible bridge placements, original time/optics, moving cube, Rosen facade contacts and Studio checks pass.")


if __name__=="__main__":
    main()
