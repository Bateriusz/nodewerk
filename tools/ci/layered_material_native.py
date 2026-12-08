"""Bound the layered fixture's sampled Windows Common RGB and diagnostic depth.

The ordinary NWP is immutable. The depth twin is an explicitly derived test
input, never an editable sample or a shipping player. The independent host
does not execute a downloaded reader or infer unsampled GPU output.
"""
from contextlib import contextmanager
from dataclasses import dataclass, replace
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import tempfile
import time
import zipfile

import film_pe
from film_role_demand import authored_cues, known_material_markers, resolve
import joint_material_native as stock
import nw03_compiler as compiler
import nw13_film
import nw20_composition
import nw20_whole_film as whole
import nwp_package as nwp
import release_samples as rs

EXTENT = (1920, 1080)
END = 12000
CUES = tuple((2400*i, 2400*(i+1), 0) for i in range(5))
POINTS = ((935,490), (540,520), (1390,540), (960,130))
SEQUENCE = (800,3200,5600,10400,8000,10800)
FRESH = (10800,)
CAPTURE_BYTES = EXTENT[0]*EXTENT[1]*16
SAMPLE_BYTES = 2*(len(SEQUENCE)+len(FRESH))*len(POINTS)*16
SESSIONS = ((SEQUENCE,120), (FRESH,60))*2
CAPTURE_ARMS = ("ordinary-sequence","ordinary-fresh","twin-sequence","twin-fresh")
_NS = 1_000_000_000
_CAPTURE_CAP = 360*_NS
_OBSERVED_EXIT = 51
_OBSERVATION_LIMIT = 8192
_IDENTITY_CHUNK = 65536
OPAQUE, MISS = 0x3f800000, 0x60ad78ec
PRIMARY_RGB = ((2.35734,2.26934,2.07330), (1.76828,1.53347,1.15810),
               (1.52217,1.53347,1.15810))
STOCK_RGB = ((.0560218,.0398555,.0330496), (.035,.033,.0318), (.0419676,.0529546,.0799287))
DEPTHS = (6.6762963,6.75,6.75)
ATLAS = struct.pack("<7I",0x31414643,0,END,END,0,*EXTENT)
DXC_VERSION = "1.8.2407.7"
DXC_FLAGS = ("-T","cs_6_0","-E","CSMain","-HV","2021","-O2","-Qstrip_reflect","-Qstrip_debug")
PROOF_FILE = "layered-solid-material-depth-proof.zip"
ROLE = "layered-solid-material-common-depth.v1"
TWIN, ALPHA, SAMPLES = "depth.nwp", "alpha-control.dxil", "samples.rgba32f"
TWIN_LIMIT, ALPHA_LIMIT = 256*1024, 64*1024
RECEIPT = "receipt.json"
STAGES = ("freeze ordinary", "derive diagnostic twin", "prepare stock reader",
          "capture stock sessions", "check numeric samples")
SDK_RELEASE = "release stock reader checkout"
NON_READER_FAILURE = "NonReaderProcessError"
FAILURES = frozenset({"ValueError","RuntimeError","OSError","PermissionError","FileNotFoundError",
                      "CalledProcessError","TimeoutExpired","BadZipFile","CompilerError",
                      "PackageValidationError","ReaderBuildCheck","JSONDecodeError"})
need = rs.need
sha = rs.sha


@dataclass(frozen=True)
class Subject:
    raw: bytes
    model: nwp.NwpPackage
    compose: int
    overlay: compiler.GeneratedShader
    primary: tuple
    film: object


def trust(root, revision):
    """Check the loaded fixture tool and authority import against exact Git."""
    paths=(rs.POSTLIGHT_NATIVE_HELPER,)
    if sys.platform=="linux":
        paths+=("tools/ci/film_shader_roles.py","tools/ci/solid_surface_shader_verify.py")
    need(Path(__file__).resolve()==(root/paths[0]).resolve(),"unexpected loaded layered proof helper")
    # Python source parsed by the already trusted release checkout. Require its
    # exact bytes, not a normalization of bundled or downloaded source.
    for source in paths:
        p = root/source
        need(p.is_file() and not p.is_symlink() and p.read_bytes()==rs.git(root,"show",revision+":"+source),
             "layered proof helper or entry contract differs from shipping source")
    stock.require_trusted_helper(root,revision)


def subject(source, raw):
    need(0<len(raw)<=TWIN_LIMIT,"unexpected ordinary layered package size")
    model = nwp.decode_package(raw,allow_dev=False,max_total_bytes=TWIN_LIMIT)
    document=compiler.load_graph(source)
    film=nw20_composition.read(document)
    need(not film.titles and film.credit is None and (film.width,film.height)==EXTENT and
         film.rate==48000 and film.score_end==film.end==END and
         tuple((c.start,c.end,c.local_start) for c in film.clips)==CUES and
         tuple(c.target for c in film.clips)==("stock.nwgraph","v2.nwgraph","stale-factor.nwgraph","stock.nwgraph","v2.nwgraph"),
         "layered proof requires the frozen untitled five-occurrence source")
    need(whole.overlay_atlas(film,EXTENT)==ATLAS,"layered proof atlas is not the empty CFA1")
    rows,params,init,frame,root,shaders,_=whole.lower_program(document,film,ATLAS,EXTENT)
    cues=tuple(authored_cues(film))
    demands=resolve(frame,shaders,cues,known_markers=known_material_markers())
    need(len(demands)==11 and all(tuple((f.name,f.version) for f in cue.features)==(("solid_surface",v),)
         for cue,v in zip(cues,(1,2,2,1,2),strict=True)),"unexpected authored material occurrence roles")
    need(model.capability.toolchain_dxc_version==DXC_VERSION and
         model.capability.toolchain_identity=="dxc:"+DXC_VERSION and
         model.capability.profile_id==nwp.COMMON_PROFILE_ID and
         model.capability.emitted_shader_targets==("cs_6_0",) and not model.history and
         (list(model.resources),list(model.parameters),list(model.initialization),list(model.frame),
          list(model.root_signatures),model.audio_song)==(rows,params,init,frame,[root],film.score),
         "layered ordinary scene, atlas, schedule, root or toolchain differs from source")
    need(len(model.shaders)==len(shaders)==16 and
         all(r==nwp.ShaderRecord(i,s.entry_point,s.target,r.blob,1,s.family,*s.thread_group)
             for i,(r,s) in enumerate(zip(model.shaders,shaders,strict=True),1)),
         "layered ordinary shader records differ from source")
    blocks=[i for i,op in enumerate(model.frame) if op.opcode=="frame.select_cue"]
    primaries=tuple((d.slot,shaders[d.slot-1]) for d in demands if d.entry=="CSMain")
    compose=set()
    for i,(start,end) in enumerate(zip(blocks,(*blocks[1:],len(frame)),strict=True)):
        block=model.frame[start:end]
        dispatch=tuple(op for op in block if op.opcode=="frame.dispatch")
        need(len(dispatch)==4 and dispatch[2].operands[3].value==primaries[i][0],
             "unexpected layered primary dispatch occurrence")
        slot=dispatch[3].operands[3].value
        compose.add(slot)
        expect=(whole.ins("frame.global_clock"),whole.root(),whole.constants(),whole.table(1,2),whole.table(2,8),
                whole.barrier(2),whole.dispatch((240,135,1),slot),whole.ins("frame.present",("resource_ref",2)))
        need(tuple(block[-len(expect):])==expect and model.shaders[slot-1].entry_point=="FilmCompose",
             "invalid layered compositor slot, bindings, clock, barrier or Present resource")
    need(len(compose)==1,"layered proof requires one shared compositor")
    compositor=next(iter(compose))
    for clip in film.clips:
        child,errors=compiler.parse_graph_text(clip.graph,source_name=clip.target)
        need(child is not None and not errors,"invalid layered proof child source")
        root_node,=compiler._reachable_shader_roots(child)
        options=nw13_film.parse_production(root_node.params["production"][0])
        need(options["rendering"]["samples"]==1 and
             options["effects"]=={"bloom":{"radius":0,"intensity":0,"threshold":1}} and
             nw13_film.history.read_feedback(child) is None,
             "layered proof requires one sample, no History/tonemap and zero bloom")
    return Subject(raw,model,compositor,shaders[compositor-1],primaries,film)


def variant(shader, before, after):
    need(shader.hlsl.count(before)==1,"layered proof substitution anchor differs")
    return replace(shader,hlsl=shader.hlsl.replace(before,after,1))


def depth_source(shader):
    return variant(shader,"#define FILM_CAPTURE_DEPTH 0\n","#define FILM_CAPTURE_DEPTH 1\n")


def alpha_source(shader):
    anchor="    if(writePixel)outputImage.Store4(pixel,asuint(float4(color,1.0)));"
    return variant(shader,anchor,anchor+"\n    if(!writePixel)outputImage.Store(pixel+12u,0x3f800000u);")


def swap_blob(model,slot,blob):
    rows=list(model.shaders)
    rows[slot-1]=replace(rows[slot-1],blob=blob)
    return replace(model,shaders=rows)


def encode_twin(origin, blobs):
    """Exactly rebuild the typed diagnostic NWP, including both fingerprints."""
    wanted=tuple(i for i,_ in origin.primary)
    need(tuple(blobs)==wanted,"incomplete or reordered layered depth slot replacements")
    model=origin.model
    changes=[]
    for i,s in origin.primary:
        before=model.shaders[i-1].blob
        after=blobs[i]
        need(type(after) is bytes and after!=before,"missing distinct layered depth program")
        changes.append((i,s.entry_point,sha(before),depth_source(s).hlsl_sha256,sha(after)))
        model=swap_blob(model,i,after)
    fingerprint={"domain":ROLE,"source_nwp_sha256":sha(origin.raw),"extent":EXTENT,
                 "dxc":DXC_VERSION,"flags":DXC_FLAGS,"operation":"FILM_CAPTURE_DEPTH=1",
                 "replacements":changes}
    cap=replace(model.capability,compiler_fingerprint="sha256:v1:"+sha(nwp.canonical_json_bytes(fingerprint)),
                profile_fingerprint="")
    result=nwp.encode_package(replace(model,capability=cap))
    need(0<len(result)<=TWIN_LIMIT,"layered depth twin exceeds bounded archive size")
    return result


def require_twin(origin, raw):
    model=nwp.decode_package(raw,allow_dev=False,max_total_bytes=TWIN_LIMIT)
    need(len(model.shaders)==len(origin.model.shaders),"layered depth shader inventory differs")
    blobs={slot:model.shaders[slot-1].blob for slot,_ in origin.primary}
    need(encode_twin(origin,blobs)==raw,"layered depth twin changed unapproved bytes or identity")
    return blobs


def check_overlay(origin, replay):
    return replay.verify_layered_compositor(hlsl=origin.overlay.hlsl,slot=origin.compose,
                                            actual_dxil=origin.model.shaders[origin.compose-1].blob)


def rejected(action, reason):
    try:
        action()
    except ValueError as exc:
        need(reason in str(exc),"unexpected layered substitution refusal")
    else:
        raise ValueError("layered substitution unexpectedly accepted")


def replay_twin(origin, twin, alpha, replay):
    overlay=check_overlay(origin,replay)
    blobs=require_twin(origin,twin)
    changed=[replay.verify(hlsl=depth_source(s).hlsl,slot=i,entry_point="CSMain",actual_dxil=blobs[i])
             for i,s in origin.primary]
    # The control is compiled by the same real Windows compiler, not a corrupt
    # DXIL blob. Only its deliberately added alpha store differs in HLSL.
    replay.verify_layered_compositor(hlsl=alpha_source(origin.overlay).hlsl,slot=origin.compose,
                                     actual_dxil=alpha)
    m=nwp.decode_package(twin,allow_dev=False,max_total_bytes=TWIN_LIMIT)
    rejected(lambda:require_twin(origin,nwp.encode_package(swap_blob(m,origin.compose,alpha))),
             "layered depth twin changed unapproved bytes")
    bad=swap_blob(origin.model,origin.compose,alpha)
    both=replace(origin,raw=nwp.encode_package(bad),model=bad)
    require_twin(both,encode_twin(both,blobs))  # coupled mutation defeats identity-only checks
    rejected(lambda:check_overlay(both,replay),"sealed FilmCompose differs")
    return {"ordinary_compositor":overlay,"diagnostic_primaries":changed,"alpha_controls":2}


def arm(tick):
    for i,(start,end,offset) in enumerate(CUES):
        if start<=tick<end:
            return (0,1,2,0,1)[i]
    raise ValueError("layered sample outside frozen global schedule")


def _close(got, expected, tolerance, label):
    need(all(math.isfinite(g) and abs(g-e)<=tolerance
             for g,e in zip(got,expected,strict=True)),label)


def check_samples(data):
    """Independent finite IEEE-word checking using the reviewed frozen oracle."""
    need(type(data) is bytes and len(data)==SAMPLE_BYTES,"wrong layered raw sample inventory")
    records=iter(struct.iter_unpack("<4I",data))
    by_package=[]
    for depth in (False,True):
        samples=[]
        values=[]
        for tick in (*SEQUENCE,*FRESH):
            row=[]
            raw=[]
            for point in range(len(POINTS)):
                bits=next(records)
                rgba=struct.unpack("<4f",struct.pack("<4I",*bits))
                need(all(map(math.isfinite,rgba)),"nonfinite layered raw sample")
                expected=PRIMARY_RGB[arm(tick)] if point==0 else STOCK_RGB[point-1]
                _close(rgba[:3],expected,(.06,.001,.00005,.00005)[point],"layered RGB outside fixed oracle")
                if not depth or point==3:
                    need(bits[3]==(MISS if depth else OPAQUE),"wrong layered miss depth or ordinary alpha")
                else:
                    _close(rgba[3:],(DEPTHS[point],),.004,"layered finite hit depth outside fixed oracle")
                row.append(rgba)
                raw.append(bits)
            samples.append(row)
            values.append(raw)
        need(values[1]==values[3] and values[5]==values[6],
             "layered sampled repeated occurrence or same-tick fresh mismatch")
        # This source is static: after backward stock seek the next return
        # keeps the same material result, without claiming a consumed tick.
        need(values[3]==values[5],"layered sampled static seek return mismatch")
        need(samples[0][0][0]-samples[1][0][0]>=.40 and samples[1][0][0]-samples[2][0][0]>=.10,
             "layered selected and stale-wash RGB do not discriminate")
        for frame in samples[1:]:
            for i,rgba in enumerate(frame):
                if i:
                    _close(rgba[:3],samples[0][i][:3],.0001,"layered stock/miss RGB changed across arms")
                if depth and i<3:
                    _close(rgba[3:],samples[0][i][3:],.0001,"layered hit depth changed across arms")
        by_package.append(samples)
    for ordinary,depth in zip(*by_package,strict=True):
        for a,b in zip(ordinary,depth,strict=True):
            _close(a[:3],b[:3],.0001,"layered ordinary and depth RGB disagree")
    return {"sample_bytes":len(data),"sampled_pixels":len(data)//16,"capture_bytes_total":14*CAPTURE_BYTES,
            "capture_bytes_peak":6*CAPTURE_BYTES,"session_return_and_fresh_equal":True,
            "scope":"sampled static Common RGB and separate diagnostic view depth"}


def ordinary(verified):
    image,fields,digest=verified
    raw=film_pe.embedded_package(image)
    need(fields["package_sha256"]==sha(raw) and fields["executable_sha256"]==sha(image),
         "wrong layered frozen ordinary ZIP, EXE or NWP identity")
    return {"zip_sha256":digest,"exe_sha256":sha(image),"package_sha256":sha(raw)},raw


def _base(ident):
    return {"version":1,"role":ROLE,"job":rs.JOB,"identity":ident}


def _dump(body):
    return json.dumps(body,sort_keys=True,separators=(",",":"),allow_nan=False)


def _remaining(deadline):
    remaining=deadline-time.monotonic_ns()
    if remaining<=0:
        raise subprocess.TimeoutExpired("layered stock capture",_CAPTURE_CAP//_NS)
    return remaining/_NS


def _bounded_identity(path, size, digest, limit, deadline):
    """Match the known file by bounded same-handle SHA and stable file identity."""
    need(stock._integer(size,1,limit),"invalid known layered input extent")

    def snapshot(st):
        need(stat.S_ISREG(st.st_mode) and not
             getattr(st,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT and
             st.st_ino>0 and st.st_size==size,"linked, replaced or wrong-sized layered input")
        return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns

    _remaining(deadline)
    marker=snapshot(path.lstat())
    checksum=hashlib.sha256()
    with path.open("rb",buffering=0) as f:
        need(snapshot(os.fstat(f.fileno()))==marker,"layered capture input changed on open")
        for start in range(0,size,_IDENTITY_CHUNK):
            _remaining(deadline)
            expected=min(_IDENTITY_CHUNK,size-start)
            data=f.read(expected)
            need(len(data)==expected,"layered capture input shortened")
            checksum.update(data)
            _remaining(deadline)
        need(not f.read(1) and snapshot(os.fstat(f.fileno()))==marker,
             "layered capture input grew or changed")
    need(snapshot(path.lstat())==marker and checksum.hexdigest()==digest,
         "layered capture input changed")
    _remaining(deadline)
    return marker


def _blank_observation(package_sha,status):
    return {"version":1,"package_sha256":package_sha,"reader_sha256":None,"status":status,
            "phase":"unknown","ready_observed":False,"adapter":None,"attempts":[],
            "failing_tick":None,"session_renders":None}


def _driver_tuple(value):
    return (type(value) is str and re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,5}){3}",value) is not None
            and all(int(v)<=65535 for v in value.split(".")))


def _adapter_fields(adapter, *, receipt):
    return (type(adapter) is dict and set(adapter)==set(stock.ADAPTER) and
            type(adapter["adapter_is_software"]) is bool and
            stock._integer(adapter["windows_build_number"],1,0xffffffff) and
            stock._integer(adapter["adapter_luid_high"],-2**31,2**31-1) and
            all(stock._integer(adapter[k],0,0xffffffff) for k in stock.ADAPTER[:4]) and
            (_driver_tuple(adapter["driver_version"]) or adapter["driver_version"] is None if receipt
             else type(adapter["driver_version"]) is str))


def _int_as(value,wanted):
    return type(value) is int and value==wanted


def _checked_observation(value,package_sha):
    blank=_blank_observation(package_sha,"unavailable")
    need(type(value) is dict and set(value)==set(blank) and _int_as(value["version"],1) and
         value["package_sha256"]==package_sha,"invalid layered failure observation")
    status=value["status"]
    if status in ("invalid","unavailable"):
        need(_dump(value)==_dump(_blank_observation(package_sha,status)),
             "unexpected facts in empty layered failure observation")
        return value
    need(stock._sha(value["reader_sha256"]) and type(value["ready_observed"]) is bool and
         type(value["attempts"]) is list and len(value["attempts"])<=len(SEQUENCE),
         "invalid layered failure observation provenance")
    phase=value["phase"]
    adapter=value["adapter"]
    wanted_exit=[]
    for tick,row in zip(SEQUENCE,value["attempts"]):
        need(type(row) is dict and _int_as(row.get("tick"),tick),"invalid layered observed tick order")
        if row.get("event")=="rendered":
            need(set(row)=={"event","tick","capture","stats"} and
                 all(type(row[k]) is bool for k in ("capture","stats")),"invalid layered observed capture flags")
        else:
            need(row.get("event")=="render-failed" and set(row)=={"event","tick","exit_code"} and
                 stock._integer(row["exit_code"],1,2**31-1),"invalid layered observed render failure")
            if row["exit_code"]==_OBSERVED_EXIT:
                wanted_exit.append(tick)
    ready=value["ready_observed"]
    attempts=value["attempts"]
    if phase=="init":
        need(status=="complete" and not ready and adapter is None and not attempts,
             "invalid layered init observation")
    else:
        need(ready and (adapter is None or _adapter_fields(adapter,receipt=True)),
             "invalid layered observed adapter")
    if phase=="render":
        need(status=="complete" and len(wanted_exit)==1 and
             _int_as(attempts[-1]["tick"],wanted_exit[0]) and _int_as(value["failing_tick"],wanted_exit[0]),
             "invalid layered terminal render observation")
    else:
        need(not wanted_exit and value["failing_tick"] is None,"unexpected layered observed failure tick")
    if phase=="quit":
        need(status=="complete" and len(attempts)==len(SEQUENCE) and
             _int_as(value["session_renders"],len(SEQUENCE)),"invalid layered quit attempt count")
    else:
        need(phase in ("init","render","unknown") and value["session_renders"] is None and
             (phase!="unknown" or status=="incomplete"),"invalid layered failure observation phase")
    return value


def _project_failure(stdout, package_sha, reader_sha):
    unavailable=_blank_observation(package_sha,"unavailable")
    invalid=_blank_observation(package_sha,"invalid")
    if type(stdout) is not bytes or len(stdout)>_OBSERVATION_LIMIT:
        return invalid
    if not stdout:
        return unavailable
    try:
        # Never pass along either raw stream. Each permitted JSON record is
        # closed below, and no free-form driver string escapes projection.
        lines=[l for l in stdout.decode("utf-8").split("\n") if l.strip()]
        need(0<len(lines)<=len(SEQUENCE)+2,"invalid layered stdout record count")
        events=[rs.load(line) for line in lines]
        need(all(type(e) is dict for e in events),"invalid layered stdout record")
        out={**unavailable,"status":"incomplete","reader_sha256":reader_sha}
        first,*tail=events
        if _dump(first)==_dump({"event":"init-failed","exit_code":_OBSERVED_EXIT}):
            need(not tail,"layered init event is not terminal")
            out.update(status="complete",phase="init")
        else:
            need(set(first)=={"event","package_sha256","adapter_identity_queried",*stock.ADAPTER} and
                 first["event"]=="ready" and first["package_sha256"]==package_sha and
                 type(first["adapter_identity_queried"]) is bool,"invalid layered ready observation")
            adapter={k:first[k] for k in stock.ADAPTER}
            need(_adapter_fields(adapter,receipt=False),"invalid layered raw adapter")
            if not _driver_tuple(adapter["driver_version"]):
                adapter["driver_version"]=None
            out.update(ready_observed=True,adapter=adapter if first["adapter_identity_queried"] else None)
            for i,event in enumerate(tail):
                label=event.get("event")
                if label=="shutdown":
                    need(i==len(tail)-1 and _dump(event)==_dump({"event":"shutdown","ok":False,
                         "fence_retired":False,"session_renders":len(SEQUENCE)}),"invalid layered stock shutdown")
                    out.update(status="complete",phase="quit",session_renders=len(SEQUENCE))
                    break
                need(i<len(SEQUENCE) and _int_as(event.get("tick"),SEQUENCE[i]),"invalid layered stdout tick")
                if label=="rendered":
                    need(set(event)=={"event","ok","tick","capture","stats","exit_code"} and
                         all(type(event[k]) is bool for k in ("ok","capture","stats")) and
                         event["ok"]==(event["capture"] and event["stats"]) and _int_as(event["exit_code"],0),
                         "invalid layered stock capture event")
                    row={k:event[k] for k in ("event","tick","capture","stats")}
                else:
                    need(label=="render-failed" and
                         set(event)=={"event","ok","tick","exit_code","device_removed"} and
                         event["ok"] is False and stock._integer(event["exit_code"],1,2**31-1) and
                         event["device_removed"] is (event["exit_code"]==_OBSERVED_EXIT),
                         "invalid layered stock render error")
                    row={k:event[k] for k in ("event","tick","exit_code")}
                    if event["exit_code"]==_OBSERVED_EXIT:
                        need(i==len(tail)-1,"layered render removal is not terminal")
                        out.update(status="complete",phase="render",failing_tick=event["tick"])
                out["attempts"].append(row)
        return _checked_observation(out,package_sha)
    except (ValueError,TypeError,RecursionError):
        return invalid


def _observe_failed_capture(stdout, reader, path, specs, markers, deadline):
    package_sha=specs[1][1]
    try:
        _remaining(deadline)
        for actual,(size,digest,limit),marker in zip((reader,path),specs,markers,strict=True):
            need(_bounded_identity(actual,size,digest,limit,deadline)==marker,"layered input identity changed")
        result=_project_failure(stdout,package_sha,specs[0][1])
        _remaining(deadline)
        return result
    except (OSError,ValueError,subprocess.TimeoutExpired):
        return _blank_observation(package_sha,"unavailable")


def _capture(reader, raw, reader_sha, directory, ticks, deadline, *, reader_size=None):
    path=directory/"input.nwp"
    stats_path=directory/"stats.json"
    path.write_bytes(raw)
    argv=[str(reader),"--package",str(path),"--session","--width",str(EXTENT[0]),
          "--height",str(EXTENT[1]),"--stats-json",str(stats_path),"--capture-dir",str(directory)]
    commands="".join(f"render {t}\n" for t in ticks)+"quit\n"
    if reader_size is not None:  # exactly the first, ordinary-sequence arm
        from whole_film_proof import EXE_LIMIT

        need(ticks==SEQUENCE,"layered transcript invoked for the wrong arm")
        specs=((reader_size,reader_sha,EXE_LIMIT),(len(raw),sha(raw),TWIN_LIMIT))
        markers=tuple(_bounded_identity(f,*spec,deadline) for f,spec in zip((reader,path),specs,strict=True))
        run=subprocess.run(argv,cwd=reader.parent,input=commands.replace("\n","\r\n").encode("ascii"),
                           stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=_remaining(deadline),check=False)
        if run.returncode:
            observation=(_observe_failed_capture(run.stdout,reader,path,specs,markers,deadline)
                         if run.returncode==_OBSERVED_EXIT else None)
            raise CaptureProcessError(CAPTURE_ARMS[0],run.returncode,observation) from None
        stdout=run.stdout.decode("utf-8")  # stock success JSON, no grammar change
    else:
        need(sha(reader.read_bytes())==reader_sha and path.read_bytes()==raw,"layered capture input changed")
        run=subprocess.run(argv,cwd=reader.parent,input=commands,text=True,capture_output=True,
                           timeout=_remaining(deadline),check=True)
        stdout=run.stdout
    _remaining(deadline)
    stats=rs.load(stats_path.read_bytes())
    keys=(*stock.ADAPTER,"adapter_identity_queried","fence_retired","package_sha256","session_renders","width","height")
    need(type(stats) is dict and set(keys)<=set(stats),"missing layered capture stats")
    events=[rs.load(line) for line in stdout.splitlines() if line.strip()]
    body={"events":events,"stats":{k:stats[k] for k in keys}}
    sample=bytearray()
    allowed={"input.nwp","stats.json",*(f"tick_{t}.rgba32f" for t in ticks)}
    need({p.name for p in directory.iterdir()}==allowed,"unexpected layered scratch inventory")
    for tick in ticks:
        p=directory/f"tick_{tick}.rgba32f"
        need(p.is_file() and not p.is_symlink() and p.stat().st_size==CAPTURE_BYTES,"incomplete layered FHD capture")
        with p.open("rb") as f:
            for x,y in POINTS:
                f.seek((EXTENT[0]*y+x)*16)
                rgba=f.read(16)
                need(len(rgba)==16,"missing layered raw sample bytes")
                sample.extend(rgba)
    need(sha(reader.read_bytes())==reader_sha and path.read_bytes()==raw,"layered reader or capture input changed")
    return body,bytes(sample)


def _checked_process_failure(fields):
    need(type(fields) is dict and set(fields)=={"arm","exit_code"} and
         type(fields["arm"]) is str and fields["arm"] in CAPTURE_ARMS and
         type(fields["exit_code"]) is int and 0<fields["exit_code"]<=0xffffffff,
         "invalid layered capture arm or Windows process exit")
    return fields


class CaptureProcessError(ValueError):
    """Fixed diagnostic only; never retain the child command or its output."""

    def __init__(self, arm, exit_code, observation=None):
        self.fields=_checked_process_failure({"arm":arm,"exit_code":exit_code})
        self.observation=observation
        super().__init__("layered stock reader exited unsuccessfully")


def _observed_process(process):
    return process=={"arm":CAPTURE_ARMS[0],"exit_code":_OBSERVED_EXIT}


def _capture_sessions(reader, raw, twin, reader_sha, private, check_reader, *, reader_size):
    started=time.monotonic_ns()
    deadline=started+_CAPTURE_CAP
    sessions,parts=[],[]
    for i,(arm_id,(ticks,timeout)) in enumerate(zip(CAPTURE_ARMS,SESSIONS,strict=True)):
        arm_start=time.monotonic_ns()
        arm_end=min(deadline,arm_start+timeout*_NS)
        _remaining(arm_end)
        chosen=raw if i<2 else twin
        child_error=None
        try:
            with tempfile.TemporaryDirectory(prefix="case-",dir=private) as case:
                try:
                    session,sample=_capture(reader,chosen,reader_sha,Path(case),ticks,arm_end,
                                            reader_size=reader_size if i==0 else None)
                except CaptureProcessError as exc:
                    child_error=exc
                    raise
                except subprocess.CalledProcessError as exc:
                    raise CaptureProcessError(arm_id,exc.returncode) from None
                _session_adapter(session["events"],session["stats"],ticks,sha(chosen))
        except (CaptureProcessError,OSError) as exc:
            # Capture scratch is retired before an observation can survive.
            # The separate SDK checkout context still owns release precedence.
            if child_error is not None and child_error.observation is not None and (
                    exc is not child_error or time.monotonic_ns()>=arm_end):
                raise CaptureProcessError(arm_id,_OBSERVED_EXIT,
                                          _blank_observation(sha(chosen),"unavailable")) from None
            raise
        # Include input work, sample extraction, session validation and
        # temporary raw-frame cleanup in the measured interval.
        finished=time.monotonic_ns()
        if not arm_start<=finished<=arm_end:
            raise subprocess.TimeoutExpired("layered stock capture",timeout)
        sessions.append({**session,"elapsed_ms":(finished-arm_start)//1_000_000})
        parts.append(sample)
    check_reader()
    samples=b"".join(parts)
    elapsed=time.monotonic_ns()-started
    if not 0<=elapsed<=_CAPTURE_CAP:
        raise subprocess.TimeoutExpired("layered stock capture",_CAPTURE_CAP//_NS)
    return sessions,samples,elapsed


def _checked_session(body,ticks,digest,timeout):
    need(type(body) is dict and set(body)=={"elapsed_ms","events","stats"} and
         type(body["elapsed_ms"]) is int and 0<=body["elapsed_ms"]<=timeout*1000,
         "wrong layered capture session schema or time")
    return _session_adapter(body["events"],body["stats"],ticks,digest)


def _session_adapter(events,stats,ticks,digest):
    adapter=stock._events(events,stats,ticks,digest)
    need(adapter["adapter_is_software"] is False,"layered proof does not authorize software adapter fallback")
    return adapter


def sessions_proof(sessions, ordinary_sha, twin_sha, capture_elapsed_ns):
    need(type(sessions) is list and len(sessions)==len(SESSIONS),"incorrect layered capture session count")
    adapters=[_checked_session(v,ticks,ordinary_sha if i<2 else twin_sha,timeout)
              for i,(v,(ticks,timeout)) in enumerate(zip(sessions,SESSIONS,strict=True))]
    need(type(capture_elapsed_ns) is int and
         sum(v["elapsed_ms"] for v in sessions)*1_000_000<=capture_elapsed_ns<=_CAPTURE_CAP,
         "wrong layered end-to-end capture time")
    need(all(_dump(a)==_dump(adapters[0]) for a in adapters),"layered capture adapter changed across sessions")
    return adapters[0]


def _limits():
    from whole_film_proof import EXE_LIMIT, PACKAGE_LIMIT, RECEIPT_LIMIT
    return {RECEIPT:RECEIPT_LIMIT,stock.READER:EXE_LIMIT,**{name:PACKAGE_LIMIT for name in stock.DERIVED},
            TWIN:TWIN_LIMIT,ALPHA:ALPHA_LIMIT,SAMPLES:SAMPLE_BYTES}


def _write(path, body, files):
    limits=_limits()
    chunks={RECEIPT:(_dump(body)+"\n").encode(),**files}
    need(set(chunks)<=set(limits) and all(0<len(b)<=limits[n] for n,b in chunks.items()),
         "oversized layered proof envelope member")
    with zipfile.ZipFile(path,"x",compression=zipfile.ZIP_STORED) as z:
        for name,data in sorted(chunks.items()):
            z.writestr(name,data)


def _read(path):
    limits=_limits()
    need(path.is_file() and not path.is_symlink(),"missing selected layered proof envelope")
    with zipfile.ZipFile(path) as z:
        members=z.infolist()
        names={i.filename for i in members}
        need(RECEIPT in names and len(names)==len(members) and
             all(i.filename in limits and 0<i.file_size<=limits[i.filename] and
                 i.compress_type==zipfile.ZIP_STORED and not i.flag_bits & 1 and not i.is_dir()
                 and (i.external_attr>>16)&0o170000 in (0,0o100000) for i in members),
             "invalid layered proof envelope inventory")
        return rs.load(z.read(RECEIPT)),{n:z.read(n) for n in names-{RECEIPT}}


def compile_controls(origin, dxc, directory):
    need(compiler.query_dxc_version(str(dxc))==DXC_VERSION,"wrong Windows DXC for layered diagnostic")
    directory.mkdir()
    def compile_one(shader,name):
        return compiler.compile_generated_shader(shader,directory/(name+".dxil"),dxc_executable=str(dxc),
                                                optimization="O2",pinned_dxc_version=DXC_VERSION)["blob"]
    # Repeated occurrences bind their precise schedule slots but needn't
    # trigger separate Windows compilations of byte-identical input.
    by_source={}
    replacements={}
    for i,shader in origin.primary:
        want=depth_source(shader)
        if want.hlsl_sha256 not in by_source:
            by_source[want.hlsl_sha256]=compile_one(want,f"depth-{i}")
        replacements[i]=by_source[want.hlsl_sha256]
    return encode_twin(origin,replacements),compile_one(alpha_source(origin.overlay),"alpha-control")


class ReaderSdkCleanupError(ValueError):
    """Fixed classification; do not retain a private Git command or its output."""


@contextmanager
def _reader_sdk(root,sdk,revision,private):
    entered=False
    body_error=None
    try:
        with stock.exact_reader_sdk(root,sdk,revision,private) as reader:
            entered=True
            try:
                yield reader
            except BaseException as exc:  # retain identity only, never suppress a body failure
                body_error=exc
                raise
    except subprocess.CalledProcessError as exc:
        # The stock context can raise a different error while unwinding the
        # body (including after a known child error). Never infer a child exit
        # from a worktree release failure.
        if entered and exc is not body_error:
            raise ReaderSdkCleanupError("layered reader checkout release failed") from None
        raise


def _failure_body(ident,stage,frozen,exc):
    failure={"outcome":"failed","stage":stage,"ordinary":frozen}
    if type(exc) is CaptureProcessError:
        need(stage==STAGES[3],"capture process failure outside stock capture")
        failure.update(failure="CalledProcessError",process=exc.fields)
        if _observed_process(exc.fields):
            failure["observation"]=_checked_observation(exc.observation,frozen["package_sha256"])
    elif type(exc) is ReaderSdkCleanupError:
        failure.update(stage=SDK_RELEASE,failure="CalledProcessError")
    elif stage==STAGES[3] and type(exc) is subprocess.CalledProcessError:
        failure["failure"]=NON_READER_FAILURE
    else:
        kind=type(exc).__name__
        failure["failure"]=kind if kind in FAILURES else "ValueError"
    return {**_base(ident),**failure}


def produce(root,sdk,ident,cfg,dest,work,archive,freeze,*,dxc):
    """Use only the existing stock reader and the existing Windows producer."""
    from whole_film_proof import windows_imports

    stage=STAGES[0]
    frozen=None
    with tempfile.TemporaryDirectory(prefix="native-layered-",dir=work) as directory:
        private=Path(directory)
        out=private/PROOF_FILE
        try:
            # The orchestrator is loaded from the checked merge; fail closed
            # unless every source/program input is also the exact head tree.
            need(ident["source_tree"]==ident["qualified_tree"],"layered proof requires exact merged/head tree")
            trust(root,ident["source"])
            need(sys.platform=="win32","layered proof requires native Windows")
            unpacked=private/"ordinary"
            frozen,raw=ordinary(freeze(unpacked))
            stage=STAGES[1]
            origin=subject(unpacked/"editable"/(rs.POSTLIGHT_FIXTURE+".nwgraph"),raw)
            twin,alpha=compile_controls(origin,dxc,private/"diagnostic")
            require_twin(origin,twin)
            stage=STAGES[2]
            with _reader_sdk(root,sdk,ident["source"],private) as (shipping,separate):
                build=private/"reader"
                ordinary_runtime=work/"shared-pinned-ninja"
                runtime=ordinary_runtime
                started=time.monotonic_ns()
                if separate:
                    runtime=private/"pinned-header-runtime"
                    stock.configure_header_runtime(shipping,sdk,ordinary_runtime,runtime,dxc)
                files,closure,_=stock.build_reader(root,shipping,ident["source"],runtime,build)
                elapsed=(time.monotonic_ns()-started)//1_000_000
                stock._verify_fixed_headers(root,ident["source"],files)
                stock._verify_overlay(root,ident["source"],files,private/"generated-check")
                reader=build/stock.READER
                record=stock._reader_record(files,closure,cfg,elapsed,windows_imports(reader))
                stage=STAGES[3]
                def check_reader():
                    need(all(path.read_bytes()==files[name] for name,path in stock.reader_files(runtime,build).items()),
                         "layered reader build output changed after capture")
                reader_record=record["outputs"][stock.READER]
                sessions,samples,capture_elapsed_ns=_capture_sessions(
                    reader,raw,twin,reader_record["sha256"],private,check_reader,reader_size=reader_record["bytes"])
            stage=STAGES[4]
            adapter=sessions_proof(sessions,sha(raw),sha(twin),capture_elapsed_ns)
            check_samples(samples)
            with archive.open("rb") as f:
                import hashlib
                need(hashlib.file_digest(f,"sha256").hexdigest()==frozen["zip_sha256"],
                     "layered ordinary ZIP changed")
            body={**_base(ident),"outcome":"passed","ordinary":frozen,"reader":record,
                  "twin_sha256":sha(twin),"sessions":sessions,"adapter":adapter,"capture_elapsed_ns":capture_elapsed_ns}
            _write(out,body,{**files,TWIN:twin,ALPHA:alpha,SAMPLES:samples})
        except (ValueError,RuntimeError,OSError,subprocess.CalledProcessError,subprocess.TimeoutExpired,
                zipfile.BadZipFile) as exc:
            out.unlink(missing_ok=True)
            _write(out,_failure_body(ident,stage,frozen,exc),{})
        # The release helper seals the immutable top-level payload. Never
        # modify the ordinary artifact or publish private capture material.
        target=dest/PROOF_FILE
        need(not target.exists() and not target.is_symlink(),"layered proof destination exists")
        import shutil
        with tempfile.TemporaryDirectory(prefix="layered-publish-",dir=dest.parent) as stage_dir:
            staged=Path(stage_dir)/PROOF_FILE
            shutil.copyfile(out,staged)
            staged.replace(target)


def verify(root,ident,cfg,archive,verified,source,work,replay):
    """Authenticate and independently evaluate a selected layered proof."""
    from whole_film_proof import windows_imports

    trust(root,ident["source"])
    frozen,raw=ordinary(verified)
    body,files=_read(archive)
    expected=_base(ident)
    need(type(body) is dict and all(k in body and _dump(body[k])==_dump(v) for k,v in expected.items()),
         "layered proof run, attempt, source, plan or tree differs")
    if body.get("outcome")=="failed":
        keys=set(expected)|{"outcome","stage","ordinary","failure"}
        stage,failure=body.get("stage"),body.get("failure")
        process_failure=(stage,failure)==(STAGES[3],"CalledProcessError")
        need(not process_failure or "process" in body,"malformed layered diagnostic failure")
        process=_checked_process_failure(body["process"]) if process_failure else None
        observes=process_failure and _observed_process(process)
        if process_failure:
            keys.add("process")
        if observes:
            keys.add("observation")
        known_failure=(type(stage) is str and type(failure) is str and
                       (stage in STAGES and failure in FAILURES or
                        (stage,failure) in ((SDK_RELEASE,"CalledProcessError"),(STAGES[3],NON_READER_FAILURE))))
        # A current source/run cannot pass a historical failed envelope whose
        # arm and exit were unknown. Other stages and error types stay closed.
        need(set(body)==keys and not files and known_failure and
             (_dump(body["ordinary"])==_dump(frozen) if body["stage"]!=STAGES[0] else body["ordinary"] is None),
             "malformed layered diagnostic failure")
        result={"outcome":"no-go","stage":body["stage"],"failure":body["failure"]}
        if process_failure:
            result["process"]=process
        if observes:
            need(ident["source_tree"]==ident["qualified_tree"],"layered observed failure requires equal trees")
            need(not nwp.decode_package(raw,allow_dev=False,max_total_bytes=TWIN_LIMIT).history,
                 "layered observed failure requires authenticated no-History ordinary input")
            result["observation"]=_checked_observation(body["observation"],sha(raw))
        return result
    need(ident["source_tree"]==ident["qualified_tree"] and
         set(body)==set(expected)|{"outcome","ordinary","twin_sha256","reader","sessions","adapter","capture_elapsed_ns"} and
         body.get("outcome")=="passed" and _dump(body["ordinary"])==_dump(frozen) and
         set(files)=={stock.READER,*stock.DERIVED,TWIN,ALPHA,SAMPLES} and sha(files[TWIN])==body["twin_sha256"],
         "layered proof is not bound to exact ordinary and diagnostic inputs")
    elapsed=body["capture_elapsed_ns"]
    adapter=sessions_proof(body["sessions"],sha(raw),sha(files[TWIN]),elapsed)
    need(_dump(adapter)==_dump(body["adapter"]),"layered adapter identity differs from sessions")
    authority=subject(source,raw)
    programs=replay_twin(authority,files[TWIN],files[ALPHA],replay)
    reader=work/stock.READER
    reader.write_bytes(files[stock.READER])
    stock._verify_fixed_headers(root,ident["source"],files)
    stock._verify_overlay(root,ident["source"],files,work/"expected-overlay")
    build_ms=body["reader"].get("build_elapsed_ms") if type(body["reader"]) is dict else None
    need(type(build_ms) is int and 0<=build_ms<=2**32-1,"invalid layered reader build receipt")
    reader_files={name:files[name] for name in (stock.READER,*stock.DERIVED)}
    receipt=stock._reader_record(reader_files,stock.reader_sources(root,ident["source"]),cfg,build_ms,windows_imports(reader))
    need(_dump(receipt)==_dump(body["reader"]),"layered reader identity or source closure differs")
    return {"outcome":"passed","ordinary":frozen,"twin_sha256":sha(files[TWIN]),"adapter":adapter,
            "capture_elapsed_ns":elapsed,**check_samples(files[SAMPLES]),**programs}
