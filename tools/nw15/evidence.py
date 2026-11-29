#!/usr/bin/env python3
"""Build provenance-labelled preview, exact native stills and player-PCM evidence."""
from __future__ import annotations
import argparse
from array import array
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from statistics import median
import wave

from author import FILMS, ROOT, settings, tick
import nw03_compiler as compiler
import nw05_export
import nw13_artifact_measure as measure
import nw13_film as film
import nw13_physical_film as handoff
import nw13_production as production
import nwp_package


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
    archive=archive.absolute()
    if archive.resolve()!=archive or archive.is_symlink() or not archive.is_dir():
        raise ValueError("expected extracted ordinary artifact directory")
    report=handoff.json_object(handoff.member(archive,"build.json").read_bytes())
    entry=report["arms"]["common"]
    executable=handoff.member(archive,"arms/common/"+handoff.PLAYER)
    package=handoff.member(archive,"arms/common/common.nwp")
    song=report["measured_sources"]["song"]["nwas_sha256"]
    if (report["render_size"]!=[1920,1080] or report["measured_sources"]["production"]["path"]
            !=f"productions/nw15/{p['id'].split('.')[-1]}.production.json"):
        raise ValueError("not this production's native artifact")
    embedded,manifest=nw05_export.extract_embedded_package(executable.read_bytes())
    decoded_song=nwp_package.decode_package(embedded).audio_song
    if (sha(executable)!=entry["executable_sha256"] or sha(package)!=entry["package_sha256"]
            or embedded!=package.read_bytes() or hashlib.sha256(manifest).hexdigest()!=entry["manifest_file_sha256"]
            or not decoded_song or hashlib.sha256(decoded_song).hexdigest()!=song
            or sha(handoff.member(archive,"nodewerk-player.exe"))!=sha(executable)):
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


def preview(code,out,width,workers,seconds=None,*,refined=True):
    dims=(width,round(width*9/16))
    captures=seconds or [t/48000 for t in read(code)[0]["fixed_ticks"]]
    if not captures or min(captures)<0 or max(captures)>=FILMS[code][1]:
        raise ValueError("preview seconds must be in the film")
    pairs=[(code,t,dims,refined,out/f"reference-{tick(t):08}.ppm") for t in captures]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        records=list(pool.map(diagnostic_sample,pairs))
    (out/"preview.json").write_text(json.dumps({"qualification":"reference-CPU-preview-not-native",
       "extent":dims,"variant":"selected" if refined else "earlier-model-study",
       "source":source(read(code)[0]),"frames":records},indent=2)+"\n",encoding="utf-8")



def exact_native_sources(p,archive):
    archive=archive.absolute()
    manifest=handoff.json_object(handoff.member(archive,"build.json").read_bytes())
    code=p["id"].split(".")[-1]
    expected={"production":f"productions/nw15/{code}.production.json","graph":p["graph"],"song":p["song"]}
    if set(manifest["measured_sources"])!=set(expected):
        raise ValueError("native role omitted its measured source identities")
    for key,row in manifest["measured_sources"].items():
        if row["path"]!=expected[key] or sha(ROOT/row["path"])!=row["sha256"]:
            raise ValueError(f"native artifact {key} belongs to a different source")
    return archive


def capture_stills(executable,out,ticks):
    dims=(1920,1080)
    if not ticks or len(ticks)*16*dims[0]*dims[1]>16*1024**3:
        raise ValueError("capture exceeds the 16 GiB raw budget")
    out.mkdir(exist_ok=True)
    digest_before=sha(executable)
    frames=[]
    for at in ticks:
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
        frames.append({"presentation_tick":at,"source_rgba32f_sha256":sha(path),
                       "png":png.name,"png_sha256":sha(png)})
        path.unlink();fn.unlink()
    if sha(executable)!=digest_before:
        raise ValueError("artifact changed during launch")
    return frames


def native_stills(code,out,archive):
    if os.name!="nt":
        raise ValueError("the packaged player/native shader requires Windows")
    p,_graph,payload=read(code)
    executable,record=integrity(p,archive)
    exact_native_sources(p,archive)
    if record["NWAS_sha256"]!=hashlib.sha256(payload).hexdigest():
        raise ValueError("artifact uses a different procedural score")
    record.update({"production":p["id"],"render_extent":[1920,1080],"presentation_extent":None,
                   "qualification":"packaged-native-shader-headless-fixed-ticks-not-physical-playback",
                   "markers":p["native_evidence_markers"],
                   "frames":capture_stills(executable,out,p["fixed_ticks"])})
    (out/"native-stills.json").write_text(json.dumps(record,indent=2)+"\n",encoding="utf-8")


MATCHED={
    "latchkey":(5.4,13.74,21.16,26.5,38.7,55.592),
    "umbra":(5,14.5,23.9,43.78,44.73,45.7),
}


def comparator_sources(archive,code):
    # The reviewed production index registers the exact tracked recipe source.
    # Reuse only those same bytes for the alternate scientific comparison.
    names=("author.py","model.py","scores.py",f"{code}.py")
    return {p:sha(ROOT/p) for name in names for p in (f"tools/nw15/{name}",)
            if _require_same_recipe(archive,p)}


def _require_same_recipe(archive,path):
    if sha(ROOT/path)!=sha(handoff.member(archive,"source/"+path)):
        raise ValueError("native comparison recipe differs from qualified artifact")
    return True


def native_compare(code,out,archive,template,dxc):
    if os.name!="nt":
        raise ValueError("matched native comparison requires the Windows native toolchain")
    p,_graph,payload=read(code)
    final,identity=integrity(p,archive)
    archive=exact_native_sources(p,archive)
    recipes=comparator_sources(archive,code)
    if identity["NWAS_sha256"]!=hashlib.sha256(payload).hexdigest():
        raise ValueError("role does not use the common native score")
    draft,geometry,scene,song=settings(code,refined=False)
    for name,doc in (("geometry",geometry),("scene",scene),("production",draft),("song",song)):
        (out/f"draft.{name}.json").write_text(json.dumps(doc,indent=2)+"\n",encoding="utf-8")
    graph_path=out/"draft.nwgraph"
    graph_path.write_text(film.import_graph(geometry,scene,draft,source_name=str(graph_path)),
                          encoding="utf-8",newline="\n")
    draft_graph=compiler.load_graph(graph_path)
    if film.compile_film_song(song,draft_graph)!=payload:
        raise ValueError("comparison changes the presentation soundtrack")
    starter_hash=sha(template)
    result=measure._export(graph_path,out/"draft-export",out/"draft-build",
                           template.resolve(),dxc.resolve(),payload)
    arm=result.artifacts[nwp_package.COMMON_PROFILE_ID]
    before=out/"draft-export"/arm.executable_name
    if nwp_package.decode_package(nw05_export.extract_embedded_package(before.read_bytes())[0]).audio_song!=payload:
        raise ValueError("comparison build did not embed the same score")
    if sha(template)!=starter_hash:
        raise ValueError("pinned release template changed during comparison")
    ticks=[tick(t) for t in MATCHED[code]]
    records={"production":p["id"],"qualification":"matched-native-headless-A-B-not-physical-performance",
             "render_extent":[1920,1080],"presentation_clock":"48-kHz exact same samples; original draft geometry/lighting only",
             "author_recipe_sha256":recipes,"release_template_sha256":starter_hash,"dxc_sha256":sha(dxc),
             "draft":{"graph_sha256":sha(graph_path),"draft_documents":{f.name:sha(f) for f in out.glob("draft.*")},
                      "executable_sha256":sha(before),"package_sha256":hashlib.sha256(arm.package_bytes).hexdigest()},
             "selected":identity}
    for phase,exe in (("draft",before),("selected",final)):
        records[phase]["frames"]=capture_stills(exe,out/phase,ticks)
    (out/"native-comparison.json").write_text(json.dumps(records,indent=2)+"\n",encoding="utf-8")


MAX_VIEWING_PACKETS=120000


def viewing_coverage(packets, video_index, audio_index, expected_seconds):
    """Use bounded observed packet intervals, including MKV without stream durations."""
    if not isinstance(packets,list) or len(packets)>=MAX_VIEWING_PACKETS:
        raise ValueError("empty or oversized viewing packet evidence")
    timeline={video_index:[],audio_index:[]}
    for packet in packets:
        index=packet.get("stream_index")
        if index not in timeline:
            continue
        try:
            start=float(packet["pts_time"])
            duration=float(packet["duration_time"]) if packet.get("duration_time") not in (None,"N/A") else 0.
        except (TypeError,ValueError,KeyError):
            raise ValueError("missing or invalid viewing packet timestamp") from None
        if not math.isfinite(start) or abs(start)>100000 or not math.isfinite(duration) or not 0<=duration<=.25:
            raise ValueError("viewing packet duration or timestamp is out of bounds")
        timeline[index].append((start,duration))
    coverage={}
    for kind,index in (("video",video_index),("audio",audio_index)):
        stamps=sorted(timeline[index])
        deltas=[b[0]-a[0] for a,b in zip(stamps,stamps[1:]) if b[0]>a[0]]
        if not deltas:
            raise ValueError(f"missing continuous {kind} stream")
        nominal=median(deltas)
        if not .001<=nominal<=(1/24+.0011 if kind=="video" else .075):
            raise ValueError(f"{kind} packet cadence cannot represent a continuous viewing pass")
        # Matroska/OBS often omits frame duration. Guess only a single
        # ordinary packet duration, never the next (potentially far) timestamp.
        # Modest recorder cadence jitter/drop is not falsely a clock proof.
        limit=max(.08,3*nominal) if kind=="video" else max(.018,2*nominal)
        first=stamps[0][0]
        end=first
        largest_gap=0.
        for start,length in stamps:
            if length>3*nominal:
                raise ValueError(f"oversized {kind} viewing packet")
            largest_gap=max(largest_gap,start-end)
            if largest_gap>limit:
                raise ValueError(f"discontinuous {kind} viewing stream")
            end=max(end,start+(length or nominal))
        coverage[kind]={"first_timestamp":first,"last_timestamp":end,"packet_count":len(stamps),
                        "nominal_packet_seconds":nominal,"largest_gap_seconds":largest_gap}
    overlap=min(r["last_timestamp"] for r in coverage.values())-max(r["first_timestamp"] for r in coverage.values())
    if overlap<expected_seconds-.050:
        raise ValueError("overlapping video and audio do not cover the complete presentation")
    return coverage,overlap


def viewing_receipt(code,out,archive,recording):
    p,_graph,payload=read(code)
    _,identity=integrity(p,archive)
    if identity["NWAS_sha256"]!=hashlib.sha256(payload).hexdigest():
        raise ValueError("recording cannot be annotated against a foreign native score")
    if not recording.is_file() or recording.is_symlink() or recording.stat().st_size>4*1024**3:
        raise ValueError("expected a bounded ordinary compressed viewing recording")
    result=subprocess.run(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(recording.resolve())],
                          check=True,text=True,capture_output=True,timeout=30)
    spec=json.loads(result.stdout)
    video=[s for s in spec["streams"] if s["codec_type"]=="video"]
    sound=[s for s in spec["streams"] if s["codec_type"]=="audio"]
    duration=float(spec["format"]["duration"])
    if not (len(video)==len(sound)==1 and (video[0]["width"],video[0]["height"])==(1920,1080)
            and video[0]["codec_name"] in ("h264","hevc","av1","vp9") and int(sound[0]["sample_rate"])==48000
            and int(sound[0]["channels"])==2 and FILMS[code][1]-.05<=duration<=FILMS[code][1]+12):
        raise ValueError("viewing recording needs a complete, compressed Full HD stereo 48 kHz pass")
    result=subprocess.run(["ffprobe","-v","error","-read_intervals",f"%+#{MAX_VIEWING_PACKETS}",
                          "-show_packets","-show_entries","packet=stream_index,pts_time,duration_time",
                          "-of","json",str(recording.resolve())],check=True,text=True,capture_output=True,timeout=60)
    coverage,overlap=viewing_coverage(json.loads(result.stdout).get("packets"),int(video[0]["index"]),
                                     int(sound[0]["index"]),FILMS[code][1])
    identity.update({"production":p["id"],"recording":recording.name,"bytes":recording.stat().st_size,
                     "sha256":sha(recording),"container_duration_seconds":duration,
                     "video_codec":video[0]["codec_name"],"video_average_rate":video[0]["avg_frame_rate"],
                     "streams":coverage,"overlap_seconds":overlap,
                     "audio_codec":sound[0]["codec_name"],"source":source(p),
                     "qualification":"owner-supplied-viewing-recording-annotated-not-measured-runtime-or-latency",
                     "note":"Codec/extent/duration and bytes are checked; this cannot authenticate the actual recording session or owner artistic review."})
    (out/"viewing-receipt.json").write_text(json.dumps(identity,indent=2)+"\n",encoding="utf-8")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("audio","preview","native-stills","native-compare","viewing-receipt"))
    parser.add_argument("code",choices=tuple(FILMS))
    parser.add_argument("out",type=Path)
    parser.add_argument("--pcm",type=Path)
    parser.add_argument("--role",type=Path)
    parser.add_argument("--width",type=int,default=112)
    parser.add_argument("--workers",type=int,default=6)
    parser.add_argument("--seconds",type=float,nargs="+")
    parser.add_argument("--draft-geometry",action="store_true")
    parser.add_argument("--recording",type=Path)
    parser.add_argument("--template",type=Path)
    parser.add_argument("--dxc",type=Path)
    args=parser.parse_args()
    if args.mode=="audio" and not args.pcm:
        parser.error("audio requires --pcm")
    if args.mode in ("native-stills","native-compare","viewing-receipt") and not args.role:
        parser.error("native-stills, native-compare and viewing-receipt require --role")
    if args.mode=="native-compare" and not (args.template and args.dxc):
        parser.error("native-compare requires the configured pinned --template and --dxc")
    if args.mode=="viewing-receipt" and not args.recording:
        parser.error("viewing-receipt requires --recording")
    if not 48<=args.width<=320 or not 1<=args.workers<=12:
        parser.error("preview width 48..320 and 1..12 workers")
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    if args.mode=="audio":
        audio(args.code,out,args.pcm,args.role)
    elif args.mode=="preview":
        preview(args.code,out,args.width,args.workers,args.seconds,refined=not args.draft_geometry)
    elif args.mode=="native-stills":
        native_stills(args.code,out,args.role)
    elif args.mode=="native-compare":
        native_compare(args.code,out,args.role,args.template,args.dxc)
    else:
        viewing_receipt(args.code,out,args.role,args.recording)


if __name__=="__main__":
    main()
