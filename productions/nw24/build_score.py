"""Lower editable NW-24 arrangement and synth instruments with normal Nodewerk authoring.

The ordinary native NWAS compiler and offline fixture perform actual synthesis.
This score builder is independent of NumPy, FFmpeg and the reference recording.
Only musical events and bounded bus curves are transported to the native mix.
"""
from pathlib import Path
import argparse
from copy import deepcopy
import hashlib
import json
import math
import sys

def cents_value(midi,cents=0):
    return round(440000 * 2**((midi-69+cents*.01)/12))

def make(seq, mix):
    inst=[]
    def i(id,wave,gain,pan,atk,dec,sus,rel,cut,seed=0):
        inst.append({"id":id,"waveform":wave,"seed":seed,"gain":gain,"pan":pan,
            "envelope":{"attack_ticks":round(atk*48),"decay_ticks":round(dec*48),
                        "sustain":sus,"release_ticks":round(rel*48)},
            "filter":{"type":"one_pole_lowpass","cutoff_hz":cut}})
    i("hook-core","triangle",.62,0,9,65,.63,52,3600)
    i("hook-bright-L","saw",.23,-.47,5,45,.28,43,3600)
    i("hook-bright-R","saw",.23,.47,7,49,.31,58,4200)
    i("harmony-pluck-L","triangle",.56,-.39,7,74,.58,72,2700)
    i("harmony-pluck-R","triangle",.48,.39,9,78,.52,75,3050)
    i("harmony-air","sine",.18,.06,8,105,.43,71,4400)
    i("lead-core","sine",.63,.02,6,56,.68,63,7600)
    i("lead-edge","saw",.32,-.25,8,57,.48,51,6200)
    i("lead-wide","sine",.29,.50,11,86,.61,58,8500)
    i("sub","sine",.78,0,11,42,.94,35,590)
    i("bass-round","triangle",.43,0,9,71,.75,45,1900)
    i("bass-hz2","sine",.21,.04,13,65,.67,43,2300)
    i("kick-top","triangle",.68,0,1.3,25,.02,9,1400)
    i("kick-thump","sine",.79,0,2,37,.02,12,1200)
    i("kick-tail","sine",.39,0,5,55,.04,16,700)
    i("kick-click","noise",.37,.01,1.4,11,.04,10,2900,6257)
    i("snare-shell","triangle",.58,0,2,46,.04,17,2900)
    i("snare-crack","noise",.78,.01,1.2,45,.05,30,11800,8171)
    i("snare-wire-L","noise",.47,-.57,2,61,.05,32,7100,661)
    i("snare-wire-R","noise",.45,.54,3,69,.06,38,8700,911)
    i("closed-top-L","noise",.64,-.42,1.3,24,.065,14,20500,7111)
    i("closed-top-R","noise",.62,.39,1.5,23,.06,14,18300,9247)
    i("open-top-L","noise",.56,-.54,2.1,69,.10,22,19500,4877)
    i("open-top-R","noise",.54,.56,2,63,.12,24,21100,1879)
    i("swell-diffuse","noise",.66,.25,27,105,.37,61,8100,44797)
    i("tail-room","sine",.53,-.42,38,240,.42,2290,9700)
    i("tail-decay","sine",.38,.50,31,280,.32,2580,6700)
    i("hook-glitter","sine",.34,.40,4,43,.37,33,16000)
    i("lead-glitter","sine",.28,-.43,5,37,.44,39,17000)
    i("room-pluck-L","triangle",.43,-.89,6,74,.24,100,5000)
    i("room-pluck-R","triangle",.48,.91,9,83,.245,110,5650)
    i("metal-top-L","square",.39,-.64,1.9,19,.14,13,17000)
    i("metal-top-R","square",.38,.67,2.1,23,.16,15,16000)
    i("metal-open-L","sine",.43,-.60,1.5,50,.19,29,17000)
    i("metal-open-R","sine",.42,.65,2.6,62,.16,31,17800)
    i("snare-spark","triangle",.36,-.31,1.2,28,.14,25,16500)
    i("ending-left","sine",.52,-.72,22,510,.72,560,13000)
    i("ending-right","sine",.48,.80,25,520,.65,515,12000)
    i("lead-presence","sine",.30,.53,5,47,.48,37,11000)
    i("room-quiet-L","triangle",.50,-.91,13,110,.78,96,5400)
    i("room-quiet-R","triangle",.48,.92,18,104,.77,99,5400)
    dials={k:float(mix.get(k,1.)) for k in ("glitter","width","room","metal","decay","intro")}
    duration=seq["duration_ticks"]
    tracks={}
    presets={r["id"]:r for r in inst}
    def shape_for(patch,length):
        preset=presets[patch]
        e=preset["envelope"]
        fields=("attack_ticks","decay_ticks","release_ticks")
        envelope_ticks=sum(max(1,e[field]) for field in fields)
        if length>=envelope_ticks or length<3:
            return patch
        # The default envelope decays before it releases. On a shorter event,
        # scale stages together using shared length bins so a boundary never
        # jumps into release (or truncates before release has started).
        bucket=max(3,length//240*240)
        key=f"{patch}:short_{bucket}"
        if key in presets:
            return key
        variant=deepcopy(preset)
        variant["id"]=key
        for field in fields:
            variant["envelope"][field]=max(1,int(e[field]*bucket/envelope_ticks))
        assert sum(variant["envelope"][field] for field in fields)<=length
        presets[key]=variant
        inst.append(variant)
        return key

    def track(role,bus,start,total,midi,cents,amp,patch,delay=0,maxlen=None):
        on=start+round(delay*48)
        length=min(total, duration-on, int(maxlen*48) if maxlen else total)
        if length<3 or amp<.001:return
        patch=shape_for(patch,length)
        v=round(min(8.,amp*mix.get(role,1.)*mix.get("master",1.)),4)
        if v<.001:return
        tracks.setdefault((role,bus),[]).append(dict(tick=on,duration=length,
            frequency_millihz=cents_value(midi,cents),velocity=v,instrument=patch))

    for role,notes in seq["events"].items():
        for n in notes:
            start,total,m,g,c,*variant=n
            add=lambda patch,gain=1.,pm=m,pc=c,delay=0,maxlen=None,bus="music":track(role,bus,start,total,pm,pc,g*gain,patch,delay,maxlen)
            if role=="hook":
                add("hook-core",.92)
                add("hook-bright-L",.60*dials["width"],pc=c-11,delay=5.1)
                add("hook-bright-R",.61*dials["width"],pc=c+10,delay=10.4)
                if start<240*48000:
                    over=min(6,max(2,round(3410/(cents_value(m)/1000))))
                    overtone=12*math.log2(over)
                    over_pitch=round(overtone)
                    add("hook-glitter",.26*dials["glitter"],pm=m+over_pitch,
                        pc=c+round((overtone-over_pitch)*100),delay=1.5,maxlen=114)
                    room=.46 if start<43.95*48000 else .19
                    if m%12 in (1,3,4,6,8,11) and total>2650:
                        add("room-pluck-L",room*dials["room"],pc=c-6,delay=150,maxlen=261)
                        add("room-pluck-R",room*.82*dials["room"],pc=c+7,delay=223,maxlen=266)
            elif role=="harmony":
                add("harmony-pluck-L",.67*dials["width"],pc=c-9)
                add("harmony-pluck-R",.70*dials["width"],pc=c+9,delay=9.9)
                add("harmony-air",.16,pm=m+12)
            elif role=="lead":
                add("lead-core",.82)
                add("lead-edge",.55*dials["width"],pc=c-9,delay=5.5)
                add("lead-wide",.52*dials["width"],pc=c+12,delay=11.0)
                add("lead-glitter",.32*dials["glitter"],pm=m+24,delay=2.2,maxlen=185)
                if m<85:
                    add("lead-presence",.29*dials["glitter"],pm=m+19,pc=c+2,delay=3.0,maxlen=174)
            elif role=="bass":
                add("sub",.92,bus="bass")
            elif role=="bass-upper":
                add("bass-round",.69,bus="bass")
                add("bass-hz2",.33,pm=m+12,bus="bass")
            elif role=="drums":
                if variant==["kick"]:
                    add("kick-top",.84,pm=49,maxlen=49,bus="effect")
                    add("kick-thump",.70,pm=35,delay=14,maxlen=126,bus="effect")
                    add("kick-tail",.59,pm=30,delay=24,maxlen=130,bus="effect")
                    add("kick-click",.48,maxlen=23,bus="effect")
                elif variant==["snare"]:
                    add("snare-shell",.51,pm=67,maxlen=87,bus="effect")
                    add("snare-crack",.74,bus="effect")
                    add("snare-wire-L",.57,delay=1.4,bus="effect")
                    add("snare-wire-R",.69*dials["width"],delay=5.2,bus="effect")
                    add("snare-spark",.42*dials["metal"],pm=105,delay=2.3,maxlen=59,bus="effect")
                else: raise ValueError(f"unknown drum variant {variant}")
            elif role=="tops":
                name={"closed":"closed-top","open":"open-top"}[variant[0]]
                add(name+"-L",.51,bus="effect")
                add(name+"-R",.52,delay=3.0,bus="effect")
                metal="metal-open" if variant[0]=="open" else "metal-top"
                add(metal+"-L",.60*dials["metal"],pm=103,pc=13,delay=1.1,bus="effect")
                add(metal+"-R",.57*dials["metal"],pm=111,pc=-19,delay=2.5,bus="effect")
                if variant[0]=="open":
                    add(metal+"-L",.48*dials["metal"],pm=115,pc=29,delay=2.5,bus="effect")
                    add(metal+"-R",.41*dials["metal"],pm=106,pc=17,delay=4.1,bus="effect")
            elif role=="ambience":
                add("room-quiet-L",.77,pc=c-8)
                add("room-quiet-R",.74,pc=c+9,delay=10)
            elif role=="release":
                if variant==["swell"]:
                    add("swell-diffuse",.72,bus="effect")
                elif variant==["tail"]:
                    add("tail-room",.64,pc=c+2,bus="tail")
                    add("tail-decay",.55,pc=c-3,delay=23,bus="tail")
                else:raise ValueError(f"unknown transition voice {variant}")
            else:raise ValueError(f"unknown arrangement role {role}")
    for ix,(pitch,amp,patch) in enumerate(((75,.35,"ending-left"),(75,.29,"ending-right"),
                                           (63,.13,"ending-right"),(74,.105,"ending-left"),
                                           (73,.07,"ending-left"))):
        start=round((241.20+.075*ix)*48000)
        track("release","tail",start,duration-start,pitch,-3+ix*3,amp*dials["decay"],patch)
    buses={bus for _,bus in tracks}
    def curve(name,rows):
        keys=[{"tick":t,"value":g} for t,g in rows]
        return {"bus":name,"keys":keys}
    support=[[0,dials["intro"]],[round(21.3*48000),dials["intro"]],[round(22.7*48000),1.],
             [round(240.5*48000),1.],[round(242.4*48000),.61],[round(243.6*48000),.43],
             [round(244.06*48000),.16],[round(244.108*48000),.09],[duration,0.]]
    automation=[curve(bus,support) for bus in sorted(buses-{"bass"})]
    bass_rows=seq["bass_gain"]
    if bass_rows[-1][0]!=duration:bass_rows=bass_rows+[[duration,0.]]
    automation.append(curve("bass",bass_rows))
    return {"format":"nw13.instrument-sequence","version":2,
        "duration_ticks":duration,"tick_rate_hz":48000,"instruments":inst,
        "tracks":[{"id":role,"bus":bus,"notes":sorted(ts,key=lambda n:(n["tick"],n["instrument"]))}
                  for (role,bus),ts in sorted(tracks.items())],
        "automation":automation,"budget":{"max_voices":64,"max_memory_bytes":16*1024*1024}}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo",type=Path,required=True)
    p.add_argument("--arrangement",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--mix",type=Path)
    opt=p.parse_args()
    sys.path.insert(0,str(opt.repo.resolve()/"tools"))
    import audio_song
    import nw13_audio
    arr=json.loads(opt.arrangement.read_bytes())
    mix=json.loads(opt.mix.read_bytes()) if opt.mix else {}
    doc=make(arr,mix)
    opt.out.mkdir(exist_ok=True,parents=True)
    src=opt.out/"galloping_horse.song.json"
    nwas=opt.out/"galloping_horse.nwas"
    src.write_text(json.dumps(doc,ensure_ascii=True,indent=2)+"\n",encoding="utf-8",newline="\n")
    raw=nw13_audio.compile_to_nwas(json.loads(src.read_bytes()))
    leg=nw13_audio.decode_nwas(raw)
    assert leg["duration_ticks"]==arr["duration_ticks"]==11717632 and leg["version"]==3
    assert len(leg["notes"])==sum(len(x["notes"]) for x in doc["tracks"])
    nwas.write_bytes(raw)
    print("NWAS",len(raw),hashlib.sha256(raw).hexdigest(),"notes",len(leg["notes"]),
          "peak_voices",audio_song.peak_voices(leg),"instrument_presets",len(doc["instruments"]))
if __name__=="__main__":
    main()
