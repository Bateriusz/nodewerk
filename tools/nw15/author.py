#!/usr/bin/env python3
"""Regenerate the two authored productions using the public nodewerk film importer."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tools"))

import nw03_compiler
import nw13_audio
import nw13_film
import nw13_production
import nw13_scene
from model import HZ,tick
from scores import soundtrack
import latchkey
import umbra

IMPLEMENTATION_MAIN="7e8191f069b463b7fee78fb3257a2a7eb081ca58"
CI_STAGING="bcd07f8ded8b735a3d08b26cf1bca73670def2c8"

FILMS={
    "latchkey": (latchkey.compose, 74, (0.12,5.4,9.8,13.05,17.4,21.15,22.15,26.5,31.85,38.70,
                   41.0,44.8,47.5,62.0,73.6)),
    "umbra": (umbra.compose, 76, (0.12,5.0,10.0,14.5,19.0,23.9,30.15,36.4,40.2,
                   44.73,45.7,60.2,65.5,68.6,72.7)),
}

# 8 samples = 0.167 ms after the audio clock edge, inside one 60-Hz
# frame, but after step-interpolated geometry becomes visible.
VISIBLE=8
EVIDENCE_EVENTS={
    "latchkey":{
        "arc.muzzle":("arc-onset",VISIBLE),"arc.solid-contact":("arc-contact",VISIBLE),
        "disruptor.muzzle":("disruptor",VISIBLE),"disruptor.solid-contact":("disruptor-halo",VISIBLE),
        "fall.floor-contact":("floor-contact",VISIBLE),
    },
    "umbra":{
        "first-laser.muzzle":("first-laser",VISIBLE),
        "ore-shelf.muzzle":("shelf-laser",VISIBLE),"ore-shelf.solid-contact":("shelf-contact",VISIBLE),
        "basalt.muzzle":("return-laser",VISIBLE),"basalt.solid-contact":("basalt-contact",VISIBLE),
        "fracture.muzzle":("fracture-laser",VISIBLE),"fracture.intact":("major-fracture",-VISIBLE),
        "fracture.active":("major-fracture",VISIBLE),
        "fragment.muzzle":("debris-spark",VISIBLE),"fragment.solid-contact":("shard-contact",VISIBLE),
    },
}


def settings(code, refined=True):
    builder, seconds, samples=FILMS[code]
    world,actions,bindings=builder(refined)
    geometry,scene=world.documents()
    song=soundtrack(code,seconds,actions)
    base=f"productions/nw15/{code}"
    branch=code=="latchkey"
    transport={k:tick(v) for k,v in ({"freeze_at":39,"resume_at":41.3,"reverse_at":44,
                                      "forward_at":45.6} if branch else {}).items()}
    production={
        "format":"nw13.production","version":1,"id":f"nw15.{code}","title":world.name,
        "implementation_base":IMPLEMENTATION_MAIN, "graph":base+".nwgraph","scene":base+".scene.json",
        "geometry":base+".geometry.json","song":base+".song.json",
        "rendering":{"width":1920,"height":1080,"work_profile":"production-v1","samples":1,
                     "max_steps":44,"max_distance":48 if branch else 64,"epsilon":.002 if branch else .003,
                     "shadows":True,"reflection_bounces":0,
                     "miss_radiance":[.028,.036,.053] if branch else [.002,.004,.010],
                     "tolerances":{"max_abs_channel_error":.02,"rmse":.01},
                     "regions":[{"name":"center","rect":[.2,.2,.8,.8],"minimum_luma":.008,"maximum_luma":1.5}]},
        "particles":{"emitter":{"id":"ion_motes" if branch else "ore_debris","seed":7740 if branch else 8701,
                     "count":88 if branch else 116,"origin":[12,-12,30] if branch else [85,-20,34],
                     "direction":[-.52,.35,-.27] if branch else [-.38,.66,.19],
                     "speed_min":.34,"speed_max":2.50 if branch else 6.55,"spread_degrees":67,
                     "gravity":[0,-.39,0] if branch else [0,0,0],"drag":.23 if branch else .01,
                     "lifetime_ticks":tick(.75 if branch else 2),
                     "size_start":.027 if branch else .069,"size_end":.007,"depth_bias":.003,
                     "material":"ion-teal" if branch else "hot-debris-core"}},
        "effects":{"bloom":{"threshold":.85,"intensity":.12,"radius":2},
                   "tonemap":{"exposure":1.21 if branch else 1.32,"gamma":2.2,"operator":"reinhard"}},
        "fixed_ticks":[tick(t) for t in samples],
        "transport_script":transport,
        "flash":{"cue":"arc-contact" if branch else "major-fracture",
                 "light":"pulse-reflection" if branch else "rupture-white","duration_ticks":tick(.19 if branch else .25)},
        "audio_cue_bindings":bindings, "optional_requests":["dxr_inline_ray_query"],
        "presentation":{"mode":"native-client"},
        "provenance":{"clean_room":"Original editable procedural assets, score, sound design and shot composition.",
                      "farbrausch_code_copied":False,"farbrausch_assets_copied":False},
    }
    from model import track
    hidden=(12,-12,30) if branch else (85,-20,34)
    rows=([(0,hidden,"step"),(12.75,(-1.04,1.01,-2.48),"step"),(13.38,hidden,"step"),
           (27.18,world.anchors["arc"],"step"),(27.43,hidden,"step"),
           (50.09,world.anchors["disruptor"],"step"),(50.4,hidden,"step")] if branch else
          [(0,hidden,"step"),(31.38,world.anchors["shelf"],"step"),(31.55,hidden,"step"),
           (34.51,world.anchors["basalt"],"step"),(34.81,hidden,"step"),
           (44.4,world.anchors["fracture"],"step"),(45.45,hidden,"step")])
    production["particles"]["emitter"]["origin_track"]=track("position",rows)
    timeline=nw13_scene.compile_film_timeline(nw13_scene.compile_scene(scene),transport)
    markers=[]
    for id,(cue,offset) in EVIDENCE_EVENTS[code].items():
        nominal,=timeline.cue_onsets(cue)
        markers.append({"id":id,"cue":cue,"nominal_sample":nominal,
                        "presentation_tick":nominal+offset,"action_tick":timeline.at(nominal+offset)["action_tick"]})
    production["native_evidence_markers"]=markers
    production["fixed_ticks"]=sorted(set(production["fixed_ticks"])|{m["presentation_tick"] for m in markers})
    return production,geometry,scene,song


def cues(production, scene, song):
    timeline=nw13_scene.compile_film_timeline(nw13_scene.compile_scene(scene),production["transport_script"])
    rows=[]
    for track in song["tracks"]:
        for note in track["notes"]:
            cue=production["audio_cue_bindings"].get(note["id"])
            onsets=timeline.cue_onsets(cue) if cue else (note["tick"],)
            for t in onsets:
                shot=next(s for s in scene["cameras"][0]["shots"] if s["start_tick"]<=t<s["end_tick"])
                rows.append({"note":note["id"],"bus":track["bus"],"track":track["id"],"shot":shot["id"],
                             "source_tick":note["tick"],"presentation_tick":t,"sample_48khz":t,
                             "duration_samples":note["duration"],"action_cue":cue})
    return {"format":"nw15.cue-map.v1","production":production["id"],"sample_rate":HZ,
            "duration_samples":scene["duration_ticks"],"shots":scene["cameras"][0]["shots"],
            "transport_events":[e for e in timeline.events if e["kind"]!="cue"],
            "native_evidence_markers":production["native_evidence_markers"],
            "notes":sorted(rows,key=lambda row:(row["presentation_tick"],row["note"]))}


def raw(document):
    return json.dumps(document,indent=2,sort_keys=False,ensure_ascii=True,allow_nan=False)+"\n"


def authored(code):
    p,g,s,a=settings(code)
    graph=nw13_film.import_graph(g,s,p,source_name=p["graph"])
    return {p["graph"]:graph,p["scene"]:raw(s),p["geometry"]:raw(g),p["song"]:raw(a),
            f"productions/nw15/{code}.production.json":raw(p),
            f"productions/nw15/{code}.cues.json":raw(cues(p,s,a))}


def inspect(code):
    p,g,s,a=settings(code)
    graph,_=nw13_production.film_graph(ROOT,p)
    root=nw03_compiler._reachable_shader_roots(graph)[0]
    _,dispatch,work=nw13_film.admit_film(graph,root)
    payload=nw13_film.compile_film_song(a,graph)
    nwas=nw13_audio.decode_nwas(payload)
    assert (nwas["duration_ticks"],len(nwas["notes"])) == (s["duration_ticks"],len(cues(p,s,a)["notes"]))
    print(json.dumps({"id":p["id"],"extent":dispatch.extent,"shots":len(s["cameras"][0]["shots"]),
                      "objects":len(s["objects"]),"object_keys":sum(len(t["keys"]) for o in s["objects"] for t in o["tracks"]),
                      "seconds":s["duration_ticks"]/HZ,"NWAS_v2_events":len(nwas["notes"]),
                      "native_work_units":work["work_units"],"native_work_limit":work["work_limit"]}))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check",action="store_true")
    parser.add_argument("films",nargs="*",choices=tuple(FILMS))
    args=parser.parse_args()
    for code in args.films or FILMS:
        for rel,content in authored(code).items():
            target=ROOT/rel
            if args.check:
                if not target.is_file() or target.read_bytes()!=content.encode():
                    raise SystemExit(f"stale authored file: {rel}")
            else:
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_text(content,encoding="utf-8",newline="\n")
        inspect(code)


if __name__=="__main__":
    main()
