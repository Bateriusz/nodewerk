"""Reproduce the native NW-22 audition without changing the production B score."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

import numpy as np

from articulation import ARMS, ROOT, compile_arm, read_b
from measure import measure, WINDOWS, RATE
sys.path.insert(0,str(ROOT/"tools/nw20"))
from reconstruct_score import decode, SHA256
from sopho_listening import meter

def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1<<20),b""):h.update(b)
    return h.hexdigest()


def excerpt(arr):
    return [np.asarray(arr[a*RATE:b*RATE],dtype=np.float64) for a,b in WINDOWS]


def master(arms,out,include_reference):
    fade=.5-.5*np.cos(np.linspace(0,np.pi,240))
    meters={}
    for arm,clips in arms.items():
        meters[arm]=[]
        for x in clips:
            x[:240]*=fade[:,None];x[-240:]*=fade[::-1,None]
            meters[arm].append(meter(x))
    target=float(np.floor(100*min([-19.]+[x["LUFS"]-x["dBTP"]-3.1 for a in meters.values() for x in a]))/100)
    files={}
    for arm,clips in arms.items():
        if arm=="reference" and not include_reference: continue
        gains=[target-x["LUFS"] for x in meters[arm]]
        x=np.concatenate([clips[0]*10**(gains[0]/20),np.zeros((28800,2)),clips[1]*10**(gains[1]/20)])
        if abs(x).max()>=1:raise ValueError("listening master clips")
        integer=np.rint(x*(2**23)).astype("<i4")<<8
        path=out/(arm+".flac")
        subprocess.run(["ffmpeg","-v","error","-nostdin","-n","-f","s32le","-ar","48000","-ac","2",
            "-i","-","-c:a","flac","-sample_fmt","s32","-compression_level","5",path],input=integer.tobytes(),check=True)
        raw=subprocess.check_output(["ffmpeg","-v","error","-i",path,"-f","s32le","-"])
        if raw!=integer.tobytes():raise ValueError("FLAC failed lossless identity")
        decoded=np.frombuffer(raw,"<i4").reshape(-1,2)/2**31
        final=[meter(decoded[:16*RATE]),meter(decoded[-16*RATE:])]
        if any(abs(a["LUFS"]-target)>.15 or a["dBTP"]> -2.95 for a in final):raise ValueError("level/headroom mismatch")
        files[arm]=dict(gain_dB=gains,measured=final,sha256=sha(path))
    return dict(target_LUFS=target,files=files)


def build(reference,out,work,score_path,include_reference):
    if out.resolve()==work.resolve() or out.resolve() in work.resolve().parents:
        raise ValueError("outputs must not include working files")
    if out.exists() and any(out.iterdir()):raise ValueError("choose a fresh output directory")
    out.mkdir(parents=True,exist_ok=True);work.mkdir(parents=True,exist_ok=True)
    if reference is None and include_reference:raise ValueError("the reference is a local-only input")
    ref=excerpt(decode(reference)) if reference is not None else None
    score=json.loads(score_path.read_text(encoding="utf-8"))
    base=read_b();exe=work/"nw22_offline"
    subprocess.run(["c++","-std=c++20","-O3","-DNDEBUG","-I",ROOT/"src",ROOT/"fixtures/audio/nw22_offline.cpp","-o",exe],check=True)
    reports={};arms={}
    cuts=json.loads((ROOT/"docs/nw20/timeline.json").read_text())["primary"]
    for arm in ARMS:
        bank,patch=compile_arm(base,score,arm)
        nk,pk,raw=(work/(arm+e) for e in (".nwas",".nx22",".s16le"))
        nk.write_bytes(bank);pk.write_bytes(patch)
        def render(dest,block):
            log=subprocess.check_output([exe,nk,pk,dest,str(block)],text=True)
            m=re.fullmatch(r"frames=(\d+) clipped=(\d+) seconds=([.\d]+)\s*",log)
            if not m or int(m[1])!=score["frames"]:raise ValueError(log)
            return int(m[2]),float(m[3])
        clipped,elapsed=render(raw,1537)
        if raw.stat().st_size!=4*score["frames"]:raise ValueError("short native render")
        # No reset/seek at a cue. Vary the call block and compare every PCM byte,
        # including every cut neighborhood and the final short block.
        again=work/"repeat.s16le"
        c2,_=render(again,2048)
        if c2!=clipped or sha(raw)!=sha(again):raise ValueError("native render not repeatable")
        again.unlink()
        pcm=np.memmap(raw,dtype="<i2",mode="r",shape=(score["frames"],2))
        clips=[x/32768. for x in excerpt(pcm)]
        reports[arm]=dict(frames=score["frames"],clipped_samples=clipped,render_seconds=elapsed,
            score_bytes=len(bank)+(len(patch) if arm!="B" else 0),bank_sha256=sha(nk),
            event_bytes=len(patch),event_sha256=sha(pk),pcm_sha256=sha(raw),metrics=measure(ref,clips,score) if ref is not None else None,
            cue_crossings=[c["startTick"] for c in cuts if 0<c["startTick"]<score["frames"]])
        arms[arm]=clips
    # Fairer cost comparison on the same host: alternate the complete B and candidate
    # renders, to the same sink, without decode/analysis/encoding in the interval.
    # This is native offline wall time including output packing, not callback timing.
    import os
    from statistics import median
    trials={key:[] for key in ("B","candidate")}
    for arm in ("B","candidate","candidate","B","B","candidate"):
        log=subprocess.check_output([exe,work/(arm+".nwas"),work/(arm+".nx22"),os.devnull,"1537"],text=True)
        trials[arm].append(float(log.strip().split("seconds=")[1]))
    for arm,times in trials.items():
        reports[arm]["matched_cost_seconds"]={"runs":times,"median":median(times)}
    # The reference is local-only by default: not embedded in or required to render any arm.
    if ref is not None: arms["reference"]=[v.copy() for v in ref]
    levels=master(arms,out,include_reference)
    report=dict(rate=RATE,source="Sopho by paniq, fr-062: the cube (Farbrausch); CC BY-SA 3.0",
        reference_license="https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube/LICENSE",
        source_sha256=SHA256,source_verified_in_this_run=ref is not None,editable_score_sha256=sha(score_path),sample_ranges=[[a*RATE,b*RATE] for a,b in WINDOWS],
        native=reports,listening=levels,owner_closest=None,owner_preference=None)
    (out/"results.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    (out/"README.txt").write_text((ROOT/"docs/nw22/listening.txt").read_text(),encoding="utf-8")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--reference",type=Path,help="local exact original Ogg; never put it in a score")
    mode.add_argument("--synth-only",action="store_true",help="render procedural arms only, no original or reference metrics")
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--score",type=Path,default=ROOT/"productions/nw22/sopho-candidate.json")
    p.add_argument("--include-reference",action="store_true",help="also export level-matched original for local listening")
    a=p.parse_args()
    if a.synth_only and a.include_reference:p.error("--include-reference requires a local --reference")
    build(a.reference.resolve() if a.reference is not None else None,
          a.out.resolve(),a.work.resolve(),a.score.resolve(),a.include_reference)
