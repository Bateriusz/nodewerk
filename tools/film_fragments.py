"""Build editable graphs for two short test-only NW-15 studies in a scratch directory."""
from pathlib import Path
import copy
import json
import math
import sys
import nw13_film
ROOT=Path(__file__).resolve().parents[1]
HZ=48000
END=4*HZ
SOURCE_REVISION="b2ab899ccff1d08ac3d682a5a3883012d1ce3c55"


SOURCE_SEED=Path("fixtures/film-scale/fragment-source.v1.json")


def historical_source(code):
    # Old NW-15A calibration is independent of the two active films. The
    # compact source projection retains only what this authoring step uses,
    # so portable/archived checkouts need no visit to Git history.
    seed=json.loads((ROOT/SOURCE_SEED).read_text(encoding="utf-8"))
    if seed["format"]!="nw15.fragment-source.v1" or seed["source_revision"]!=SOURCE_REVISION:
        raise ValueError("foreign historical NW-15 study source")
    return seed["films"][code]


def key(t,v):return {"tick":t,"value":v,"interpolation":"smoothstep"}
def track(ch,items):return {"channel":"transform."+ch,"value_type":"vec3","keys":[key(t,v) for t,v in items]}
def transform(p,scale=(1,1,1)):return {"position":list(p),"rotation":[0,0,0],"scale":list(scale)}
def obj(name,g,m,p,scale=(1,1,1),**extra):return {"id":name,"geometry":g,"material":m,"transform":transform(p,scale),**extra}
def note(ident,t,d,f,i,v):return {"id":ident,"tick":t,"duration":d,"frequency_millihz":f,"instrument":i,"velocity":v}


def documents(code):
    if code not in ("latchkey","umbra"):raise ValueError("unknown fragment")
    seed=historical_source(code)
    old=seed["scene"];p=seed["production"];score=seed["song"];portrait=code=="latchkey"
    indexed={solid["id"]:solid for solid in seed["solids"]}
    ids=(["protagonist_root","protagonist_head","hair_halo_and_brow","left_sleeve_and_hand","right_sleeve_and_hand"]
         if portrait else ["silver_gannet_keel","silver_gannet_canopy","silver_gannet_radiators_and_emitter","silver_gannet_propulsion"])
    objects=[copy.deepcopy(x) for x in old["objects"] if x["id"] in ids]
    for o in objects:o.pop("tracks",None);o.pop("visible",None)
    pivot=next(x for x in objects if x["id"]==ids[0]);pivot["transform"]=transform([0,0,0])
    pivot["tracks"]=[track("rotation",[(0,[0,-23 if portrait else 18,0]),(2*HZ,[0,4,0]),(END,[0,22 if portrait else -18,0])])]
    solids=[indexed[o["geometry"]] for o in objects]+[
        {"id":"stud","operator":"nw.geom.sphere","version":"1.0.0","parameters":{"radius":1}},
        {"id":"slat","operator":"nw.geom.box","version":"1.0.0","parameters":{"half_extents":[1,1,1]}}]
    if portrait:
        # Double rows of worn jacket stitching and inset brushed brass wall tiles.
        for k in range(31):
            t=k/30
            for side in (-1,1):
                objects.append(obj(f"seam_{k}_{side}","stud","jade-trim",
                    [side*(.075+.082*t),-.08+.33*t,.13-.03*t],[.011,.006,.006],parent=ids[0]))
        for k in range(20):
            objects.append(obj(f"fluted_panel_{k}","slat","aged-bronze",[(k-9.5)*.18,.52,-.65],[.014,.74,.02]))
        target=[0,.34,0];eye=[.58,.51,1.54];near=.03;far=15;distance=18
        emitter_material="ion-teal"; instruments=["dusk-cello","balcony-bell","hotel-vent","boot-sole"]
    else:
        # Gannet's close-formation ore field, with independent oriented ore bodies
        # and glowing indicator rows on its two mirrored radiator booms.
        solids.append(indexed["field_spall"])
        for k in range(61):
            a=k*2.39996;rad=4+.65*(k%6);z=-4-(k%9)*1.13
            o=obj(f"ore_{k}","field_spall","silicate-umber" if k%3 else "fragment-magnetite",
                  [math.cos(a)*rad,math.sin(a)*rad*.52,z],[.18*(1+k%4),.22,.35])
            o["transform"]["rotation"]=[3*k,17*k,7*k];objects.append(o)
        for k in range(24):
            for side in (-1,1):objects.append(obj(f"radiator_{k}_{side}","stud","plasma-azure",
                [side*(.34+.015*k),.09,.92-.098*k],[.022,.011,.035],parent=ids[0]))
        target=[0,.03,0];eye=[2.6,1.1,3.65];near=.04;far=70;distance=70
        emitter_material="hot-debris-core";instruments=["pulse-core","radiant-key","field-ether","nickel-spall"]
    geometry={"format":"nw13.geometry","schema_version":1,"root":{"id":"fragment_library","operator":"nw.geom.union","version":"1.0.0","children":solids}}
    scene={k:copy.deepcopy(old[k]) for k in ("format","version","tick_rate_hz","bounds","materials","provenance")}
    lights=[];emitters=[];flashes=[];cues=[]
    for i in range(10):
        a=2*math.pi*i/10;d=.95 if portrait else 3.5
        pos=[d*math.cos(a),target[1]+d*.7*math.sin(a),d*.8]
        lights.append({"id":f"practical_{i}","type":"point","position":pos,"color":[1,.64,.43] if i%2==0 else [.39,.77,1],
                       "range":2*d,"intensity":1.3*d*d})
        if i<4:
            cue=f"foil_{i}";t=HZ+i*4800;cues.append({"id":cue,"kind":"flash","policy":"one-shot","tick":t})
            flashes.append({"cue":cue,"duration_ticks":20000,"light":f"practical_{i}"})
            e={"id":f"dust_{i}","seed":309+i,"count":139+i,"origin":pos,"direction":[-.2,.15,.95],
                "speed_min":.02,"speed_max":.19 if portrait else .5,"spread_degrees":54,
                "gravity":[0,-.021,0],"drag":.13,"lifetime_ticks":105600,"size_start":.0024 if portrait else .009,
                "size_end":.001,"material":emitter_material,"depth_bias":.001,
                "active_cue":{"cue":cue,"duration_ticks":41600},
                "origin_track":{"keys":[key(k*(END//24),[pos[0]*.18+.007*k,target[1]+i*.045,pos[2]*.25]) for k in range(25)]}}
            emitters.append(e)
    scene.update(duration_ticks=END,objects=objects,lights=lights,cuts=[],cues=cues,
        cameras=[{"id":"camera","shots":[{"id":"detail_track","start_tick":0,"end_tick":END,"position":eye,"target":target,"up":[0,1,0],
            "projection":{"fov_degrees":42,"aspect":16/9,"near":near,"far":far},
            "position_track":track("position",[(0,eye),(2*HZ,[eye[0]*.67,eye[1]*1.12,eye[2]*.93]),(END,[-eye[0]*.18,eye[1],eye[2]*.89])])}]}])
    music,keys,wind,foley=instruments
    events=[note(f"harmonic_{j}",j*1500,1200,int(f*1000),keys,.45 if j%4==0 else .21)
        for j,f in enumerate([146.83,220,293.66,329.63,196,246.94,293.66,220])]
    score.update(duration_ticks=END,patterns=[{"id":"filigree","length_ticks":12000,"notes":events}],
       tracks=[{"id":"harmonics","bus":"glass","clips":[{"pattern":"filigree","start_tick":0,"repeat":16}]},
               {"id":"low_anchor","bus":"music","notes":[note("anchor",0,144000,73416,music,.65)]},
               {"id":"air","bus":"room","notes":[note("room",0,160000,98000,wind,.34)]},
               {"id":"foley","bus":"effect","notes":[note(f"impact_{i}",HZ+i*4800,2200,92000+18000*i,foley,.72) for i in range(4)]}],
       automation=[{"bus":b,"keys":[{"tick":k*(END//80),"value":round(.55+.28*math.sin(k*math.pi/80),6)} for k in range(81)]}
                   for b in ("music","glass","room","effect")],budget={"max_voices":96,"max_memory_bytes":1048576})
    score['instruments']=[i for i in score['instruments'] if i['id'] in instruments]
    base=f"fixtures/film-scale/{code}"
    for k in ('flash','native_evidence_markers'):p.pop(k,None)
    p.update(id=f"scale.{code}",title="Latchkey: tailoring study" if portrait else "Umbra: radiator flyby",
        implementation_base=SOURCE_REVISION,graph=base+".nwgraph",scene=base+".scene.json",
        geometry=base+".geometry.json",song=base+".score.json",particles={"emitters":emitters},flashes=flashes,
        fixed_ticks=[0,57600,151200],transport_script={},audio_cue_bindings={f"impact_{i}":c["id"] for i,c in enumerate(cues)})
    p["rendering"].update(max_distance=distance,max_steps=64);p["effects"]["bloom"].update(radius=1)
    return p,geometry,scene,score


def write(code,out):
    p,g,s,a=documents(code)
    def emit(path,data):
        path=out/path;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(data,encoding="utf-8",newline="\n")
    for role,j in [("geometry",g),("scene",s),("score",a),("study",p)]:
        emit(f"fixtures/film-scale/{code}.{role}.json",json.dumps(j,separators=(",",":"),ensure_ascii=True,allow_nan=False)+"\n")
    emit(p["graph"],nw13_film.import_graph(g,s,p,source_name=p["graph"]))

if __name__=="__main__":
    if len(sys.argv)!=2:
        raise SystemExit("usage: python tools/film_fragments.py <scratch-output-dir>")
    out=Path(sys.argv[1]).resolve()
    if out==ROOT or ROOT in out.parents:
        raise SystemExit("study outputs belong outside the tracked checkout")
    for code in ("latchkey","umbra"):write(code,out)
