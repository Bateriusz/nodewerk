"""Compile the reusable note + percussion sidecar and B-derived audition arms."""
import bisect
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tools"))
import audio_trajectory as tr

ARMS=("B","tune","bass","drums","candidate")
B_SHA="edd6009fd53fa826f48143808e52626f2d1480f871bd7c46fb34a46a55b4c53d"
BASS=(("level",0,1000),("cutoff_hz",30,8000),("sweep_hz",0,10000),
      ("resonance_q100",50,1200),("decay",1,48000),("release",1,48000),("slide",1,48000))
DRUM=(("level",0,1000),("start_hz",20,4000),("end_hz",20,4000),("pitch_decay",1,48000),
      ("body_decay",1,48000),("noise_hz",50,16000),("noise_decay",1,48000),
      ("noise_mix",0,1000),("attack",1,4800))


def fields(d,names):
    if not isinstance(d,dict) or set(d)!=set(names): raise ValueError(f"expected fields: {names}")


def integer(x,lo,hi):
    return tr.integer(x,lo,hi)


def read_b():
    root=ROOT/"productions/nw20"
    m=json.loads((root/"the_cube_b.song.json").read_text())
    # Check every chunk and the canonical B bank independent of the candidate.
    def load(name,max_bytes):
        p=root/name
        if p.stat().st_size>max_bytes: raise ValueError("oversized B source")
        return json.loads(p.read_bytes())
    payload=tr.compile_authored(m,load)
    if hashlib.sha256(payload).hexdigest()!=B_SHA: raise ValueError("not accepted B")
    chunks=[load(n,tr.MAX_BLOCK_BYTES) for n in m["blocks"]]
    return dict(format=tr.FORMAT,version=1,frames=m["duration_ticks"],rate=tr.RATE,
                tone_hop=tr.TONE_HOP,noise_hop=tr.NOISE_HOP,slots=tr.SLOTS,bands=m["bands"],
                tone_keys=[r for c in chunks for r in c["tone_keys"]],
                noise_keys=[r for c in chunks for r in c["noise_keys"]])


def compile_patch(s,arm):
    if arm not in ARMS: raise ValueError("unknown arm")
    fields(s,("format","version","rate","frames","residual_gain_milli","correlation_milli","bass","drum","notes","hits"))
    if s["format"]!="nw22.articulation" or integer(s["version"],1,1)!=1 or integer(s["rate"],48000,48000)!=48000:
        raise ValueError("invalid NW22 header")
    frames=integer(s["frames"],1,tr.MAX_FRAMES)
    for k,upper in [("residual_gain_milli",2000),("correlation_milli",1000)]:
        if len(s[k])!=7: raise ValueError("expected seven residual bands")
        for a in s[k]: integer(a,0,upper)
    b,d=s["bass"],s["drum"]
    fields(b,[k for k,_,_ in BASS]+["wave","partial_reduction_milli"])
    fields(d,[k for k,_,_ in DRUM]+["residual_reduction_milli"])
    if b["wave"] not in ("saw","square"): raise ValueError("unsupported bass oscillator")
    integer(b["partial_reduction_milli"],0,1000);integer(d["residual_reduction_milli"],0,1000)
    vals=[int(b["wave"]=="square")]+[integer(b[k],a,z) for k,a,z in BASS]+[integer(d[k],a,z) for k,a,z in DRUM]
    notes=[];hits=[];prev_end=0
    if len(s["notes"])>65536 or len(s["hits"])>65536: raise ValueError("oversized event list")
    for e in s["notes"]:
        fields(e,("tick","gate","midi","velocity","legato"))
        t=integer(e["tick"],prev_end,frames-1);g=integer(e["gate"],1,frames-t)
        m=integer(e["midi"],16,102);v=integer(e["velocity"],0,1000)
        if type(e["legato"])!=bool or (e["legato"] and (not notes or prev_end!=t)):
            raise ValueError("slide requires a connected note")
        notes.append((t,g,round(440000*2**((m-69)/12)),v,int(e["legato"])))
        prev_end=t+g
    for e in s["hits"]:
        fields(e,("tick","velocity"))
        hits.append((integer(e["tick"],hits[-1][0]+1 if hits else 0,frames-1),integer(e["velocity"],0,1000)))
    if arm not in ("candidate","bass") or not b["level"]: notes=[]
    if arm not in ("candidate","drums") or not d["level"]: hits=[]
    word=lambda *x:struct.pack("<"+"I"*len(x),*x)
    return b"NX22"+word(1,frames,*vals,len(notes),len(hits))+b"".join(word(*v) for v in [*notes,*hits])


def compile_arm(base,s,arm):
    side=compile_patch(s,arm)
    if s["frames"]!=base["frames"]: raise ValueError("arrangement and base duration differ")
    b=dict(base)
    if arm!="B":
        # A true mute removes both the voice and its associated subtraction.
        notes=s["notes"] if arm in ("candidate","bass") and s["bass"]["level"] else []
        hits=s["hits"] if arm in ("candidate","drums") and s["drum"]["level"] else []
        starts=[n["tick"] for n in notes];attacks=[h["tick"] for h in hits]
        tone=[]
        for i,row in enumerate(base["tone_keys"]):
            tick=i*tr.TONE_HOP
            j=bisect.bisect_right(starts,tick)-1
            if j<0: tone.append(row);continue
            n=notes[j];dt=tick-n["tick"]
            # Subtract energy only for the replaced note's low harmonic family.
            # Bound and fade the notch; unrelated bass components keep their lane.
            env=min(1.,dt/480.,math.exp(-max(0,dt-n["gate"])/s["bass"]["release"]))
            if env<.001: tone.append(row);continue
            f0=440*2**((n["midi"]-69)/12)
            def rebalance(voice):
                slot,mhz,l,r,phase=voice;rat=mhz*.001/f0;k=round(rat)
                weight=max(0.,1-abs(rat-k)/(.04*k)) if 1<=k<=6 else 0
                keep=1-env*n["velocity"]*.001*weight*s["bass"]["partial_reduction_milli"]*.001
                return [slot,mhz,round(l*keep),round(r*keep),phase]
            tone.append([rebalance(v) for v in row])
        b["tone_keys"]=tone
        noise=[]
        band_duck=(1,.5,.15,.25,.35,.15,.05)
        for i,row in enumerate(base["noise_keys"]):
            tick=i*tr.NOISE_HOP
            j=bisect.bisect_right(attacks,tick)-1
            hit=hits[j] if j>=0 else None
            strength=0 if hit is None else hit["velocity"]*.001*math.exp(-(tick-hit["tick"])/s["drum"]["body_decay"])
            q=[]
            for band,(l,r,c) in enumerate(row):
                gain=s["residual_gain_milli"][band]*.001*(1-strength*band_duck[band]*s["drum"]["residual_reduction_milli"]*.001)
                q.append([min(65535,round(l*gain)),min(65535,round(r*gain)),round(c*s["correlation_milli"][band]/1000)])
            noise.append(q)
        b["noise_keys"]=noise
    bank=tr.HEADER.pack(b"NWAS",4,b["frames"])+tr.compile_bank(b)
    if arm=="B" and hashlib.sha256(bank).hexdigest()!=B_SHA: raise ValueError("B identity changed")
    return bank,side
