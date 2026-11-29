#!/usr/bin/env python3
"""Build provenance-labelled preview, exact native stills and player-PCM evidence."""
from __future__ import annotations
import argparse
from array import array
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import wave

from author import FILMS, ROOT, settings, tick
import nw03_compiler as compiler
import nw05_export
import nw13_artifact_measure as measure
import nw13_film as film
import nw13_physical_film as handoff
import nw13_production as production


def read(code):
    p=production.load_production(ROOT,f"productions/nw15/{code}.production.json")
    graph, _=production.film_graph(ROOT,p)
    payload=production.playback_song(ROOT,p,graph=graph)
    return p,graph,payload


def sha(path):
    with path.open("rb") as io:
        return hashlib.file_digest(io,"sha256").hexdigest()


def source(p):
    return {"working_git_head":subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip(),
            "tracked_or_untracked_changes":bool(subprocess.check_output(
                ["git","-C",str(ROOT),"status","--porcelain"],text=True).strip()),
            "files":{p[k]:sha(ROOT/p[k]) for k in ("geometry","graph","scene","song")}}


def integrity(p, archive):
    arm=archive/"arms/common"
    report=handoff.json_object((archive/"build.json").read_bytes())
    entry=report["arms"]["common"]
    executable=arm/handoff.PLAYER
    package=arm/"common.nwp"
    song=report["measured_sources"]["song"]["nwas_sha256"]
    if (report["render_size"]!=[1920,1080] or report["measured_sources"]["production"]["path"]
            !=f"productions/nw15/{p['id'].split('.')[-1]}.production.json"):
        raise ValueError("not this production's native artifact")
    embedded,manifest=nw05_export.extract_embedded_package(executable.read_bytes())
    if (sha(executable)!=entry["executable_sha256"] or sha(package)!=entry["package_sha256"]
            or embedded!=package.read_bytes() or hashlib.sha256(manifest).hexdigest()!=entry["manifest_file_sha256"]
            or sha(archive/"nodewerk-player.exe")!=sha(executable)):
        raise ValueError("artifact PE/package/manifest binding changed")
    return executable,{"tested_commit":report["revision"],"tested_tree":report["tree"],
                       "executable_sha256":sha(executable),"package_sha256":sha(package),"NWAS_sha256":song}


def raw_to_wav(raw,dst,seconds):
    if raw.stat().st_size!=tick(seconds)*4:
        raise ValueError("native PCM is not full-length 48 kHz stereo")
    peak=[0,0]
    clipped=0
    with wave.open(str(dst),"wb") as output,raw.open("rb") as inp:
        output.setparams((2,2,48000,0,"NONE","not compressed"))
        while block:=inp.read(48000*4):
            values=array("h");values.frombytes(block)
            if sys.byteorder!="little":
                values.byteswap()
            for channel in range(2):
                samples=values[channel::2]
                magnitude=max(-min(samples),max(samples))
                peak[channel]=max(peak[channel],magnitude)
                clipped+=samples.count(-32768)+samples.count(32767)
            output.writeframesraw(block)
    return {"peak_pcm16":peak,"full_scale_samples":clipped,"raw_pcm_sha256":sha(raw),"wav_sha256":sha(dst)}


def audio(code,out,pcm,archive=None):
    p,graph,payload=read(code)
    identity={"sample_rate":48000,"channels":2,"duration_samples":tick(FILMS[code][1]),
              "production":p["id"],"source":source(p),"NWAS_sha256":hashlib.sha256(payload).hexdigest(),
              "qualification":"shared-player-offline-PCM-not-WASAPI-or-owner-artistic-acceptance"}
    if archive:
        _,native=integrity(p,archive)
        if native["NWAS_sha256"]!=identity["NWAS_sha256"]:
            raise ValueError("the exact source NWAS differs from this Windows artifact")
        identity["windows_artifact"]=native
    nwas=out/"song.nwas";nwas.write_bytes(payload)
    identity["mixes"]={}
    for mode in ("mix","music","effect"):
        raw=out/f"{mode}.pcm"
        dst=out/f"{mode}.wav"
        subprocess.run([str(pcm.resolve()), str(nwas),str(raw),mode],check=True)
        levels=raw_to_wav(raw,dst,FILMS[code][1])
        result=subprocess.run(["ffmpeg","-hide_banner","-nostats","-i",str(dst),"-af",
                                  "loudnorm=print_format=json","-f","null","-"],
                                  check=True,text=True,capture_output=True)
        levels["ffmpeg_ebur128"]=json.loads(re.findall(r"\{[^{}]+\}",result.stderr)[-1])
        if int(levels["full_scale_samples"])!=0:
            raise ValueError(f"{code} {mode}: output hit digital full scale")
        identity["mixes"][mode]=levels
        raw.unlink()
    (out/"audio-evidence.json").write_text(json.dumps(identity,indent=2)+"\n",encoding="utf-8")
    return identity


def display_frame(pixels, dims, path):
    # Both the native shader and FrameOracle already produce display-referred
    # tonemapped RGB. Do not apply Reinhard/gamma again when writing a still.
    data=bytearray(f"P6\n{dims[0]} {dims[1]}\n255\n".encode("ascii"))
    for i,v in enumerate(pixels):
        if i%4!=3:
            data.append(max(0,min(255,round(v*255))))
    path.write_bytes(data)


def diagnostic_sample(args):
    code,sec,dims,refined,path=args
    p,g,s,_=settings(code,refined=refined)
    p["rendering"].update(width=dims[0],height=dims[1])
    path=Path(path)
    graph_path=path.with_suffix(".nwgraph")
    graph_path.write_text(film.import_graph(g,s,p,source_name=str(graph_path)),encoding="utf-8")
    graph=compiler.load_graph(graph_path)
    root=compiler._reachable_shader_roots(graph)[0]
    oracle=film.FrameOracle(graph,root)
    pixels=oracle.render(tick(sec))
    display_frame(pixels,dims,path)
    graph_path.unlink()
    return {"presentation_tick":tick(sec),"seconds":sec,"file":path.name,"sha256":sha(path)}


def preview(code,out,width,workers,seconds=None):
    dims=(width,round(width*9/16))
    captures=seconds or FILMS[code][2]
    if not captures or min(captures)<0 or max(captures)>=FILMS[code][1]:
        raise ValueError("preview seconds must be in the film")
    pairs=[(code,t,dims,True,out/f"reference-{tick(t):08}.ppm") for t in captures]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        records=list(pool.map(diagnostic_sample,pairs))
    (out/"preview.json").write_text(json.dumps({"qualification":"reference-CPU-preview-not-native",
       "extent":dims,"source":source(read(code)[0]),"frames":records},indent=2)+"\n",encoding="utf-8")


def native_stills(code,out,archive):
    if os.name!="nt":
        raise ValueError("the packaged player/native shader requires Windows")
    p,graph,payload=read(code)
    executable,record=integrity(p,archive)
    if record["NWAS_sha256"]!=hashlib.sha256(payload).hexdigest():
        raise ValueError("artifact uses a different procedural score")
    for key,row in handoff.json_object((archive/"build.json").read_bytes())["measured_sources"].items():
        if row["path"] not in (p["graph"],p["song"],f"productions/nw15/{code}.production.json") or sha(ROOT/row["path"])!=row["sha256"]:
            raise ValueError(f"native artifact {key} belongs to a different source")
    dims=(1920,1080)
    if len(p["fixed_ticks"])*16*dims[0]*dims[1]>16*1024**3:
        raise ValueError("capture exceeds the 16 GiB raw budget")
    record.update({"production":p["id"],"render_extent":dims,"presentation_extent":None,
                   "qualification":"packaged-native-shader-headless-fixed-ticks-not-physical-playback","frames":[]})
    for at in p["fixed_ticks"]:
        result=measure._capture(executable,out,dims,tick=at)
        if result["status"]!="pass":
            raise ValueError(f"exact native capture failed at {at}: {result}")
        path=out/result["capture"]
        # Convert one verified frame at a time. Retain the raw-frame digest, not
        # multi-gigabytes of pixels; physical A/V and clock logs are separate.
        _,pixels=measure._read_capture(path,dims)
        fn=path.with_suffix(".ppm")
        display_frame(pixels,dims,fn)
        png=fn.with_suffix(".png")
        subprocess.run(["ffmpeg","-loglevel","error","-i",str(fn),str(png)],check=True)
        record["frames"].append({"presentation_tick":at,"source_rgba32f_sha256":sha(path),
                                 "png":png.name,"png_sha256":sha(png)})
        path.unlink();fn.unlink()
    if sha(executable)!=record["executable_sha256"]:
        raise ValueError("artifact changed during launch")
    (out/"native-stills.json").write_text(json.dumps(record,indent=2)+"\n",encoding="utf-8")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("audio","preview","native-stills"))
    parser.add_argument("code",choices=tuple(FILMS))
    parser.add_argument("out",type=Path)
    parser.add_argument("--pcm",type=Path)
    parser.add_argument("--role",type=Path)
    parser.add_argument("--width",type=int,default=112)
    parser.add_argument("--workers",type=int,default=6)
    parser.add_argument("--seconds",type=float,nargs="+")
    args=parser.parse_args()
    if args.mode=="audio" and not args.pcm or args.mode=="native-stills" and not args.role:
        parser.error("audio requires --pcm; native-stills requires --role")
    if not 48<=args.width<=320 or not 1<=args.workers<=12:
        parser.error("preview width 48..320 and 1..12 workers")
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    if args.mode=="audio":
        audio(args.code,out,args.pcm,args.role)
    elif args.mode=="preview":
        preview(args.code,out,args.width,args.workers,args.seconds)
    else:
        native_stills(args.code,out,args.role.resolve())


if __name__=="__main__":
    main()
