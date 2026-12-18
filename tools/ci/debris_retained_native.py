"""Observe the approved 512-square retained-house pair through Studio output.

Both ordinary packages execute the complete house and fragment consumer.
Only the source-selected final view differs. This is a bounded native
observation, not a private-texture readback API or full-demo fidelity verdict.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import zlib

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tools"))
import nw03_compiler as compiler
import nw06_retained as retained
import nwp_package as nwp
import nwp_retained
import bunt_raster_native as native_inputs

SIZE=512
FRAME_BYTES=SIZE*SIZE*16
DEFAULT_SOURCE=ROOT/"fixtures/nw06/retained-clothing/full-red-v1.nwgraph"
ADAPTER_KEYS=("adapter_vendor_id","adapter_device_id","adapter_subsystem_id","adapter_luid_low",
              "adapter_luid_high","adapter_is_software","driver_version","windows_build_number")


def need(condition,message):
    if not condition:raise ValueError("retained observation: "+message)


def sha(data):return hashlib.sha256(data).hexdigest()


def save(path,value):
    Path(path).write_text(json.dumps(value,indent=2,sort_keys=True,allow_nan=False)+"\n",encoding="utf-8")


def png(rgba,width=SIZE,height=SIZE):
    need(len(rgba)==4*width*height,"wrong PNG pixel extent")
    def chunk(name,data):return struct.pack(">I",len(data))+name+data+struct.pack(">I",zlib.crc32(name+data)&0xffffffff)
    scan=b"".join(b"\0"+rgba[4*width*y:4*width*(y+1)] for y in range(height))
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",width,height,8,6,0,0,0))+chunk(b"IDAT",zlib.compress(scan))+chunk(b"IEND",b"")


def recovered_rgba8(raw,width=SIZE,height=SIZE):
    need(len(raw)==16*width*height,"presented-output capture has wrong extent")
    codes=bytearray()
    for (value,) in struct.iter_unpack("<f",raw):
        need(math.isfinite(value) and 0<=value<=1,"nonfinite or out-of-range channel")
        code=round(value*255)
        need(abs(value-code/255)<=2**-23,"capture is not the selected UNORM8 output")
        codes.append(code)
    return bytes(codes)


def ready_adapter(ready,package_hash):
    # The existing host's ready event has no `ok` member. Its package hash and
    # queried adapter are the successful admission acknowledgement.
    need(type(ready) is dict and ready.get("event")=="ready"
         and ready.get("package_sha256")==package_hash
         and ready.get("adapter_identity_queried") is True,"reader did not admit actual package and adapter")
    need(all(key in ready for key in ADAPTER_KEYS) and type(ready["adapter_is_software"]) is bool
         and type(ready["windows_build_number"]) is int and ready["windows_build_number"]>0,
         "reader omitted adapter identity")
    return {key:ready[key] for key in ADAPTER_KEYS}


def authenticate_reader_build(producer,reader,revision,tree,identity,folder):
    """Reuse a completed stock-reader build, independently of later Bunt draws."""
    need(producer.get("format")=="nodewerk.bunt-raster-native" and producer.get("version")==1
         and producer.get("revision")==revision and producer.get("tree")==tree,
         "reader build belongs to another source revision or tree")
    record=producer.get("reader",{})
    need(record.get("path") and Path(record["path"]).resolve()==reader.resolve()
         and record.get("sha256")==native_inputs.digest(reader),"reader build executable changed")
    path=folder/"toolchain.json"
    need(producer.get("toolchain_sha256")==native_inputs.digest(path)
         and json.loads(path.read_bytes())==identity,"reader build toolchain changed")
    # `reader` is written only after configure/build and compiler, linker and
    # Ninja checks succeed. A subsequent diagnostic failure is not a build
    # failure, and its status is never used as evidence for this observation.
    return {"producer_status":producer.get("status"),"producer_phase":producer.get("phase"),
            "reader_sha256":record["sha256"],"scope":"current stock-reader build only"}


def bind_hosted_inputs(args,receipt):
    supplied=(args.reader_receipt,args.bootstrap_provenance,args.expected_revision)
    need(all(supplied) or not any(supplied),"hosted reader binding needs all three provenance arguments")
    need(all(supplied) or os.environ.get("GITHUB_ACTIONS")!="true",
         "hosted observation requires the current reader build and bootstrap provenance")
    if not any(supplied):
        receipt["hosted_reader_binding"]="not requested; standalone observation"
        return
    revision,tree=receipt["engine_revision"],receipt["engine_tree"]
    need(re.fullmatch(r"[0-9a-f]{40}",args.expected_revision) and args.expected_revision==revision,
         "expected revision differs from the checked-out source")
    roots=("CMakeLists.txt","CMakePresets.json","src","tools","schemas","cmake","shaders",
           "fixtures/nw04_package_player","fixtures/nw06/retained-clothing","samples/debris-village-study")
    need(not native_inputs.git(ROOT,"diff","--name-only","HEAD","--",*roots),
         "tracked native or authored source changed")
    identity=native_inputs.toolchain(ROOT,args.bootstrap_provenance.resolve(),args.dxc.resolve(),revision)
    producer=json.loads(args.reader_receipt.read_bytes())
    binding=authenticate_reader_build(producer,args.reader.resolve(),revision,tree,identity,args.reader_receipt.parent)
    binding["receipt_sha256"]=native_inputs.digest(args.reader_receipt)
    receipt["hosted_reader_binding"]=binding
    save(args.output/"toolchain.json",identity)
    shutil.copyfile(args.bootstrap_provenance,args.output/"bootstrap-provenance.json")
    shutil.copyfile(args.reader_receipt,args.output/"reader-build-receipt.json")


def paired_sources(source):
    normal=compiler.load_graph(source)
    for key in ("nw06_output_width","nw06_output_height","nw07_output_width","nw07_output_height"):
        normal.settings[key]=str(SIZE)
    render=next(n for n in normal.nodes.values() if n.operator_id in retained.contract.RENDER_OPERATORS)
    render.params["output_view"]=["receiver"];render.params["observed_image"]=["0"]
    diagnostic=deepcopy(normal);diagnostic.nodes[render.node_id].params["output_view"]=["retained_level0"]
    a,b=retained.lower_program(normal),retained.lower_program(diagnostic)
    need((a.resources,a.parameters,a.roots,a.initialization,a.frame_body)==(b.resources,b.parameters,b.roots,b.initialization,b.frame_body),
         "view selection changed producer or consumer program")
    differences=[x.generated.entry_point for x,y in zip(a.shaders,b.shaders,strict=True) if x.generated.hlsl!=y.generated.hlsl]
    need(differences==["RetainedOutputCS"],"view selection changed a non-output shader")
    return {"receiver":normal,"retained_level0":diagnostic}


def capture(reader,package,ticks,folder,receipt):
    folder.mkdir();stats=folder/"stats.json";events=[];pending=queue.Queue()
    package_hash=sha(package.read_bytes());reader_hash=sha(reader.read_bytes())
    argv=[str(reader),"--package",str(package),"--session","--validation","--allow-software-adapter","--width",str(SIZE),
          "--height",str(SIZE),"--stats-json",str(stats),"--capture-dir",str(folder)]
    record={"command":argv,"package_sha256":package_hash,"reader_sha256":reader_hash,"events":events,"captures":[],
            "d3d12_debug_layer_requested":True}
    receipt.setdefault("sessions",[]).append(record)
    with (folder/"stderr.log").open("w",encoding="utf-8") as errors:
        proc=subprocess.Popen(argv,cwd=reader.parent,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=errors,text=True,encoding="utf-8")
        def pump():
            try:
                for line in proc.stdout:pending.put(line)
            finally:pending.put(None)
        thread=threading.Thread(target=pump,daemon=True);thread.start()
        def event(seconds):
            try:line=pending.get(timeout=seconds)
            except queue.Empty as exc:raise ValueError("retained observation: native request deadline exceeded") from exc
            need(line is not None,"reader exited before requested event")
            row=json.loads(line);need(type(row) is dict,"invalid reader event");events.append(row);return row
        def send(command):proc.stdin.write(command+"\n");proc.stdin.flush()
        try:
            ready=event(60)
            adapter=ready_adapter(ready,package_hash)
            need(receipt.setdefault("adapter",adapter)==adapter,"adapter changed between paired sessions")
            for occurrence,tick in enumerate(ticks):
                started=time.monotonic();send(f"render {tick}")
                rendered=event(60)
                need(rendered=={"event":"rendered","ok":True,"tick":tick,"capture":True,"stats":True,"exit_code":0},
                     "native frame failed: "+json.dumps(rendered,sort_keys=True))
                path=folder/f"tick_{tick}.rgba32f";raw=path.read_bytes();rgba=recovered_rgba8(raw)
                # Preserve repeated tick-zero occurrences before the reader
                # can overwrite its public tick-based filename.
                unique=folder/f"occurrence_{occurrence}_tick_{tick}.rgba32f";unique.write_bytes(raw)
                image=folder/f"occurrence_{occurrence}_tick_{tick}.png";image.write_bytes(png(rgba))
                record["captures"].append(dict(tick=tick,occurrence=occurrence,raw=unique.name,png=image.name,
                    raw_sha256=sha(raw),rgba8_sha256=sha(rgba),bytes=len(raw),elapsed_seconds=time.monotonic()-started,
                    nonblack_pixels=sum(any(rgba[i+k] for k in range(3)) for i in range(0,len(rgba),4)),
                    chromatic_pixels=sum(len(set(rgba[i:i+3]))>1 for i in range(0,len(rgba),4))))
                need(time.monotonic()-started<=60,"requested frame and capture exceeded sixty seconds")
            shutdown=time.monotonic()+10
            send("quit")
            need(event(max(.001,shutdown-time.monotonic()))=={"event":"shutdown","ok":True,"fence_retired":True,"session_renders":len(ticks)},"reader shutdown did not retire fences")
            need(proc.wait(timeout=max(.001,shutdown-time.monotonic()))==0 and time.monotonic()<=shutdown,"reader shutdown returned failure or exceeded ten seconds")
            thread.join(timeout=1);need(pending.get(timeout=1) is None and pending.empty(),"unexpected trailing reader event")
            observed=json.loads(stats.read_bytes())
            need(observed.get("package_sha256")==package_hash and observed.get("fence_retired") is True
                 and observed.get("session_renders")==len(ticks) and observed.get("frames_rendered")==len(ticks)
                 and (observed.get("width"),observed.get("height"))==(SIZE,SIZE)
                 and observed.get("post_initialization_allocation_violation") is False
                 and all(observed.get(key)==value for key,value in adapter.items()),"reader statistics disagree with observed session")
            need(sha(package.read_bytes())==package_hash and sha(reader.read_bytes())==reader_hash,"native input changed")
            record["stats_sha256"]=sha(stats.read_bytes());return record
        finally:
            if proc.poll() is None:
                try:send("quit");proc.wait(timeout=10)
                except (OSError,ValueError,subprocess.TimeoutExpired):proc.kill();proc.wait(timeout=10)
            proc.stdin.close();thread.join(timeout=1);proc.stdout.close();save(folder/"events.json",events)


def execute(args,receipt):
    need(sys.platform=="win32","requires real Windows D3D12 execution")
    source=args.source.resolve();reader=args.reader.resolve();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    receipt.update(source=str(source),source_sha256=sha(source.read_bytes()),reader_sha256=sha(reader.read_bytes()),
                   engine_revision=subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip(),
                   engine_tree=subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD^{tree}"],text=True).strip())
    bind_hosted_inputs(args,receipt)
    sources=paired_sources(source);packages={};models={}
    for view,document in sources.items():
        graph=out/(view+".nwgraph");graph.write_text(compiler.emit_semantic_graph_text(document),encoding="utf-8")
        package=out/(view+".nwp")
        report=compiler.compile_package(graph,package,dxc_executable=str(args.dxc),report_path=out/(view+"-build.json"))
        model=nwp.decode_package(package.read_bytes(),allow_dev=False)
        need(model.flags&1 and report["source_graph"]["semantic_digest_test_identity"] is False,"native observation requires ordinary release compilation")
        nwp_retained.parse_ownership(model);packages[view]=package;models[view]=model
        receipt.setdefault("packages",{})[view]={"source_sha256":sha(graph.read_bytes()),"package_sha256":sha(package.read_bytes())}
    a,b=models["receiver"],models["retained_level0"]
    need((a.resources,a.parameters,a.root_signatures,a.initialization,a.frame)==(b.resources,b.parameters,b.root_signatures,b.initialization,b.frame),
         "compiled view packages have different producer/consumer schedules")
    differences=[x.entry_point for x,y in zip(a.shaders,b.shaders,strict=True) if x!=y]
    need(differences==["RetainedOutputCS"],"compiled pair differs outside selected final output")
    ticks=(0,352548,0) if args.persistence else (0,)
    results={}
    # First capture is the house retained level zero. An earlier failure
    # preserves the evidence acquired so far and stops the selected step.
    for view in ("retained_level0","receiver"):
        results[view]=capture(reader,packages[view],ticks,out/view,receipt)
        need(results[view]["captures"][0]["nonblack_pixels"]>0,"actual selected image is entirely black")
    need(results["retained_level0"]["captures"][0]["chromatic_pixels"]>0,"retained producer lacks RGB color")
    if args.persistence:
        houses=results["retained_level0"]["captures"];frames=results["receiver"]["captures"]
        need(len({c["rgba8_sha256"] for c in houses})==1,"retained INIT image changed across local ticks")
        need(frames[0]["raw_sha256"]==frames[2]["raw_sha256"] and frames[0]["raw_sha256"]!=frames[1]["raw_sha256"],"receiver re-entry or changing local state failed")
    need(sha(source.read_bytes())==receipt["source_sha256"],"editable source changed during observation")
    if args.geometry_pair:
        import debris_retained_geometry as geometry
        geometry.run_pair(args,reader,out,receipt)
    else:
        receipt["status"]="pass"


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,default=DEFAULT_SOURCE)
    parser.add_argument("--reader",type=Path,required=True)
    parser.add_argument("--dxc",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--reader-receipt",type=Path,help="current Bunt stock-reader build receipt; later draw status is independent")
    parser.add_argument("--bootstrap-provenance",type=Path)
    parser.add_argument("--expected-revision")
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument("--persistence",action="store_true",help="same-session ticks 0,352548,0 for each actual view")
    modes.add_argument("--geometry-pair",action="store_true",help="authenticated hosted literal/recipe comparison after the stock views")
    args=parser.parse_args(argv)
    if args.geometry_pair and not all((args.reader_receipt,args.bootstrap_provenance,args.expected_revision)):
        parser.error("--geometry-pair requires --reader-receipt, --bootstrap-provenance and --expected-revision")
    if args.geometry_pair and args.source.resolve()!=DEFAULT_SOURCE.resolve():
        parser.error("--geometry-pair uses the frozen stock source before the neutral comparison")
    receipt={"scope":"actual retained-house 512-square observation","status":"fail",
        "natural_playback_completion":False,"full_demo_fidelity":False,"persistence_requested":args.persistence}
    output_existed=args.output.exists()
    if args.geometry_pair:
        receipt["geometry_pair_requested"]=True
    try:execute(args,receipt)
    except Exception as exc:
        receipt.setdefault("failure",str(exc))
        raise
    finally:
        if args.output.is_dir() and not args.geometry_pair:
            save(args.output/"observation.json",receipt)
        elif args.output.is_dir() and not output_existed and "geometry_pair" not in receipt:
            # Failure before pair entry. The running pair owns its own
            # deadline-guarded enclosing receipt once it starts.
            receipt["geometry_pair"]={"status":"not-started","arms_started":0}
            save(args.output/"observation.json",receipt)
    frames=6 if args.persistence else 2+receipt.get("geometry_pair",{}).get("frames_captured",0)
    print(json.dumps({"status":receipt["status"],"output":str(args.output),"native_frames":frames}))


if __name__=="__main__":main()
