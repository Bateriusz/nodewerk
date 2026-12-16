"""Finite ordinary Bunt direct/linked proof through the stock PackagePlayer.

Exactly four sessions and nineteen Full-HD presented-buffer readbacks. Source
and immutable artifact checks precede submission. The first A/30000 frame is
the included eligibility witness; no subsequent command is queued on failure.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
from typing import Callable
import queue
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import zlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import nw06_raster_contract as raster_contract
import nwp_package as nwp
import release_samples as rs
import joint_material_native as reader_contract
import native_wait_observation as wait_observation

WIDTH,HEIGHT=1920,1080
FRAME_BYTES=WIDTH*HEIGHT*16
DIRECT={"a":(30000,40000,60000,100000,140000,174541),"b":(40000,),"sdf":(0,1)}
MIXED=(30000,40000,100000,140000,174541,174542,174543,175542,206542,60000)
OBSERVATION_ROLES={**DIRECT,"mixed":MIXED}
MAPPING=(("a",30000),("a",40000),("a",100000),("a",140000),("a",174541),
         ("sdf",0),("sdf",1),("b",40000),("a",60000),("a",60000))
STILLS=(30000,40000,60000,100000,140000)
SOURCE_FILES={"a":"bunt.nwgraph","b":"bunt-edited.nwgraph","sdf":"stock.nwgraph"}
CUES=((0,174542,0),(174542,175542,0),(175542,176542,40000),(176542,216542,30000))
PROOF_FILE="candytron-bunt-native.zip"
ROLE="candytron-bunt-direct-linked-rgba.v1"
HELPER="tools/ci/bunt_film_native.py"
SESSION_SECONDS=360
OFFLINE_FRAME_WAIT_MS=SESSION_SECONDS*1000
CAPTURE_POLICY={"mode":"studio-headless-offline","frame_wait_ms":OFFLINE_FRAME_WAIT_MS,
                "session_ms":SESSION_SECONDS*1000,"cleanup_ms":30000}
MAX_RAW_BYTES=10*FRAME_BYTES
NATIVE_FRAME_COUNT=19
STAGES={"freeze ordinary ZIP","prepare direct exports","prepare stock reader","capture stock sessions","record proof"}
FAILURES=reader_contract.FAILURES|{"FrameMismatch","OuterDeadlineExpired"}
DIRECT_EXES={role:f"direct/{role}.exe" for role in DIRECT}
STILL_FILES={str(t):f"stills/bunt-{t}.png" for t in STILLS}
FAILURE_FILES={"actual":"failure/actual.rgba32f","direct":"failure/direct.rgba32f"}
DIAGNOSTIC_FILES={"events":("failure/events.json",16*1024),
                  "stats":("failure/stats.json",64*1024),
                   "stderr":("failure/stderr.log",16*1024),
                   "commands":("failure/commands.jsonl",wait_observation.COMMAND_BYTES)}
FAILURE_MESSAGE_BYTES=4096


def need(condition,message):
    if not condition:raise ValueError("Bunt direct/linked: "+message)


def sha(raw):return hashlib.sha256(raw).hexdigest()


def filehash(path):
    with path.open("rb") as stream:return hashlib.file_digest(stream,"sha256").hexdigest()


def exact(a,b):
    return json.dumps(a,sort_keys=True,separators=(",",":"),allow_nan=False)==json.dumps(
        b,sort_keys=True,separators=(",",":"),allow_nan=False)


def check_sources(film,actual,stock):
    """The finite comparison is for the actual opening and two declared edits."""
    from copy import deepcopy
    import nw03_compiler as compiler

    need(tuple((c.start,c.end,c.local_start) for c in film.clips)==CUES
         and film.end==film.score_end==216542 and not film.titles and film.credit is None,
         "wrong direct/linked source clock, titles or endpoint")
    need(film.clips[0].graph.encode()==actual and film.clips[3].graph.encode()==actual
         and film.clips[1].graph.encode()==stock and film.clips[0].sources==film.clips[3].sources,
         "opening, unchanged SDF or repeated A source differs")
    a,errors=compiler.parse_graph_text(actual.decode())
    b,changed_errors=compiler.parse_graph_text(film.clips[2].graph)
    need(not errors and not changed_errors and a is not None and b is not None,"invalid direct source")
    expected=deepcopy(a)
    expected.nodes["box"].params["scale"][0]="-.875"
    recipe=json.loads(expected.nodes["glow"].params["recipe"][0])
    recipe["layers"][0]["center"][0]=.625
    expected.nodes["glow"].params["recipe"]=[json.dumps(recipe,separators=(",",":"))]
    # Compare parsed fields, allowing ordinary decimal/JSON whitespace only.
    expected.nodes["box"].params["scale"][0]=str(float(expected.nodes["box"].params["scale"][0]))
    b.nodes["box"].params["scale"][0]=str(float(b.nodes["box"].params["scale"][0]))
    b.nodes["glow"].params["recipe"]=[json.dumps(json.loads(b.nodes["glow"].params["recipe"][0]),separators=(",",":"))]
    need(compiler.emit_semantic_graph_text(expected)==compiler.emit_semantic_graph_text(b),
         "B differs from the declared box scale and GlowRect edits")


def adapter_identity(ready,package_sha):
    need(type(ready) is dict and set(ready)=={"event","adapter_identity_queried","package_sha256",*reader_contract.ADAPTER}
         and ready["event"]=="ready" and ready["adapter_identity_queried"] is True
         and ready["package_sha256"]==package_sha,"reader did not admit the exact package/adapter")
    adapter={key:ready[key] for key in reader_contract.ADAPTER}
    need(type(adapter["adapter_is_software"]) is bool and type(adapter["driver_version"]) is str
         and 0<len(adapter["driver_version"])<=128
         and reader_contract._integer(adapter["windows_build_number"],1,2**32-1)
         and reader_contract._integer(adapter["adapter_luid_high"],-2**31,2**31-1)
         and all(reader_contract._integer(adapter[k],0,2**32-1) for k in reader_contract.ADAPTER[:4]),
         "invalid observed adapter identity")
    return adapter


def readback_stats(path,adapter,package_sha,count,*,offline_frame_wait_ms=None,extent=None):
    return readback_stats_bytes(path.read_bytes(),adapter,package_sha,count,
                                offline_frame_wait_ms=offline_frame_wait_ms,extent=extent)


def readback_stats_bytes(raw,adapter,package_sha,count,*,offline_frame_wait_ms=None,extent=None):
    extent=(WIDTH,HEIGHT) if extent is None else extent
    data=rs.load(raw)
    expected={**adapter,"adapter_identity_queried":True,"fence_retired":True,"package_sha256":package_sha,
              "session_renders":count,"width":extent[0],"height":extent[1]}
    if offline_frame_wait_ms is not None:expected["offline_frame_wait_ms"]=offline_frame_wait_ms
    need(type(data) is dict and set(expected)<=set(data)
         and exact({key:data[key] for key in expected},expected)
         and data.get("post_initialization_allocation_violation") is False,
         "readback statistics do not bind extent, adapter, package, count and retired fence")
    return expected


class FrameMismatch(ValueError):
    def __init__(self,offset):
        self.offset=offset
        super().__init__("Bunt direct/linked presented bytes differ at offset "+str(offset))


def _png_chunk(stream,kind,payload):
    stream.write(struct.pack(">I",len(payload))+kind+payload+struct.pack(">I",zlib.crc32(kind+payload)))


def derive_png(raw,destination,width=WIDTH,height=HEIGHT):
    """Derived still: clamp RGB to [0,1], round to RGB8, then lossless PNG."""
    with raw.open("rb") as source,destination.open("xb") as out:
        out.write(b"\x89PNG\r\n\x1a\n")
        _png_chunk(out,b"IHDR",struct.pack(">IIBBBBB",width,height,8,2,0,0,0))
        compressor=zlib.compressobj(9)
        for _ in range(height):
            data=source.read(width*16)
            need(len(data)==width*16,"incomplete derived still input")
            row=bytearray(b"\0")
            for rgba in struct.iter_unpack("<4f",data):
                need(rgba[3]==1 and all(math.isfinite(v) for v in rgba),"invalid derived still pixel")
                row.extend(round(max(0.,min(1.,v))*255.) for v in rgba[:3])
            compressed=compressor.compress(row)
            if compressed:_png_chunk(out,b"IDAT",compressed)
        need(not source.read(1),"oversized derived still input")
        _png_chunk(out,b"IDAT",compressor.flush())
        _png_chunk(out,b"IEND",b"")
    return {"bytes":destination.stat().st_size,"sha256":filehash(destination),
            "conversion":"RGBA32F RGB clamped to [0,1], rounded to RGB8; lossless PNG"}


def scan_frame(path,*,baseline=None,width=WIDTH,height=HEIGHT):
    """Compare all bytes while checking every pixel, with at most 2 MiB scratch."""
    from contextlib import nullcontext
    count=width*height
    need(path.is_file() and not path.is_symlink() and path.stat().st_size==count*16,"wrong raw capture extent")
    if baseline is not None:
        need(baseline.is_file() and not baseline.is_symlink() and baseline.stat().st_size==count*16,
             "wrong direct baseline extent")
    digest=hashlib.sha256();nonblack=0
    with path.open("rb") as actual,(baseline.open("rb") if baseline is not None else nullcontext(None)) as reference:
        for start in range(0,count,65536):
            block=actual.read(min(65536,count-start)*16)
            need(len(block)==min(65536,count-start)*16,"incomplete presented buffer")
            digest.update(block)
            if reference is not None:
                expected=reference.read(len(block))
                if expected!=block:
                    offset=next((i for i,(a,b) in enumerate(zip(block,expected)) if a!=b),len(expected))
                    raise FrameMismatch(start*16+offset)
            for red,green,blue,alpha in struct.iter_unpack("<4f",block):
                need(alpha==1 and all(math.isfinite(v) for v in (red,green,blue)),"nonfinite or transparent capture")
                nonblack+=bool(red or green or blue)
        need(not actual.read(1) and (reference is None or not reference.read(1)),"trailing presented-buffer bytes")
    return {"bytes":count*16,"sha256":digest.hexdigest(),"finite_opaque_pixels":count,"nonblack_pixels":nonblack}


def _capture_session(reader,package,ticks,folder,receipt,on_frame,*,frame_limit=NATIVE_FRAME_COUNT,
                     offline_frame_wait_ms=None,
                     observation_role=None,observation_roles=None,deadline=None,extent=None,
                     validation=False,warp_only=False,startup_seconds=None,frame_seconds=None,shutdown_seconds=None,
                     cleanup_seconds=None,graceful_quit_seconds=None,reload_packages=None):
    # Theta also uses this reader helper. The omitted option preserves its
    # existing command line and exact statistics; only Bunt's caller opts in.
    need(offline_frame_wait_ms is None or
         (type(offline_frame_wait_ms) is int and 1<=offline_frame_wait_ms<=360000),"invalid offline frame wait")
    extent=(WIDTH,HEIGHT) if extent is None else extent
    need(type(frame_limit) is int and frame_limit>0,"invalid native frame budget")
    need(type(extent) in (tuple,list) and len(extent)==2 and
         all(reader_contract._integer(axis,2,8192) for axis in extent),"invalid native capture extent")
    need(deadline is None or (type(deadline) in (int,float) and math.isfinite(deadline)),
         "invalid shared native deadline")
    limits=(startup_seconds,frame_seconds,shutdown_seconds,cleanup_seconds,graceful_quit_seconds)
    need(type(validation) is bool and all(value is None or
         (type(value) in (int,float) and math.isfinite(value) and 0<value<=SESSION_SECONDS)
         for value in limits),"invalid optional session operation limits")
    need(type(warp_only) is bool and (not warp_only or validation),"WARP-only sessions require validation")
    need((cleanup_seconds is None)==(graceful_quit_seconds is None) and
         (cleanup_seconds is None or graceful_quit_seconds<=cleanup_seconds),
         "cleanup limit must include its bounded graceful quit")
    roles=OBSERVATION_ROLES
    if observation_roles is not None:
        need(type(observation_roles) is dict and observation_roles and
             all(type(role) is str and 0<len(role)<=64 and role.isascii() and
                 role.replace("-","").replace("_","").isalnum() and
                 type(sequence) in (tuple,list) and sequence and
                 all(reader_contract._integer(tick,0,0xffffffff) for tick in sequence)
                 for role,sequence in observation_roles.items()) and
             sum(len(sequence) for sequence in observation_roles.values())<=frame_limit,
             "invalid finite observation role map")
        roles={role:tuple(sequence) for role,sequence in observation_roles.items()}
        need(offline_frame_wait_ms is not None and observation_role in roles and
             tuple(ticks)==roles[observation_role],"capture differs from its declared observation role")
    need((offline_frame_wait_ms is None and observation_role is None) or
         (offline_frame_wait_ms is not None and observation_role in roles),"invalid Bunt observation role")
    if reload_packages is not None:
        need(not warp_only and type(reload_packages) is tuple and len(reload_packages) == 2 and reload_packages[-1] == package
             and reload_packages[0] != package and tuple(ticks) == wait_observation.TWO_LOAD_TICKS
             and observation_role == wait_observation.TWO_LOAD_ROLE and extent == (96,96)
             and offline_frame_wait_ms == 5000 and deadline is not None and cleanup_seconds == 30
             and graceful_quit_seconds == 10, "invalid two-load actor capture selection")
        return _capture_actor_reload(reader, package, reload_packages[0], folder, receipt, on_frame,
                                     deadline, frame_limit, validation, frame_seconds)
    folder.mkdir()
    package_sha=filehash(package);reader_sha=filehash(reader)
    stats_path=folder/"stats.json"
    commands_path=folder/"commands.jsonl"
    deadline=min(deadline if deadline is not None else math.inf,time.monotonic()+SESSION_SECONDS)
    work_deadline=deadline if cleanup_seconds is None else deadline-cleanup_seconds
    operation="startup"
    operation_deadline=min(work_deadline,time.monotonic()+startup_seconds) if startup_seconds is not None else work_deadline
    started=time.monotonic_ns()
    events=[];pending=queue.Queue()
    body={"events":events,"captures":[],"package_sha256":package_sha}
    receipt["sessions"].append(body)
    # Kept only on failure, before the private directory is removed. Successful
    # proof sessions retain their existing exact schema.
    diagnostic={"package_sha256":package_sha,"return_code":None,"events":events,
                "stats":stats_path,"stderr":folder/"stderr.log"}
    if offline_frame_wait_ms is not None:diagnostic["commands"]=commands_path
    receipt["failure_session"]=diagnostic
    succeeded=False
    outer_expired=False
    journal=None
    def expiry():
        nonlocal outer_expired
        if offline_frame_wait_ms is not None:
            outer_expired=True
            diagnostic["outer_deadline"]=wait_observation.outer_expiry_record(
                diagnostic["stderr"],"fhd_session",commands=commands_path,events=events,
                roles=roles,package_sha256=package_sha)
            raise wait_observation.OuterDeadlineExpired()
        if any(value is not None for value in limits):
            diagnostic["deadline_operation"]=operation
            raise ValueError("Bunt direct/linked: "+operation+" deadline expired")
        raise ValueError("Bunt direct/linked: existing stock session deadline expired")
    def begin_operation(name,seconds):
        nonlocal operation,operation_deadline
        operation=name
        operation_deadline=min(work_deadline,time.monotonic()+seconds) if seconds is not None else work_deadline
    def time_left():
        remaining=operation_deadline-time.monotonic()
        if remaining<=0:expiry()
        return remaining
    argv=[str(reader),"--package",str(package),"--session","--allow-software-adapter",
          "--observe-native-failure","--width",str(extent[0]),"--height",str(extent[1]),
          "--stats-json",str(stats_path),"--capture-dir",str(folder)]
    if validation:argv.append("--validation")
    if warp_only:argv.append("--software-adapter-only")
    if offline_frame_wait_ms is not None:argv.extend(("--offline-frame-wait-ms",str(offline_frame_wait_ms)))
    time_left()
    if offline_frame_wait_ms is not None:
        journal=wait_observation.CommandJournal(commands_path,observation_role,package_sha,roles)
    with (folder/"stderr.log").open("w",encoding="utf-8") as errors:
        proc=subprocess.Popen(argv,
             cwd=reader.parent,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=errors,text=True,encoding="utf-8")
        def pump():
            try:
                for line in proc.stdout:pending.put(line)
            finally:pending.put(None)
        thread=threading.Thread(target=pump,daemon=True);thread.start()
        def event():
            try:line=pending.get(timeout=time_left())
            except queue.Empty:expiry()
            time_left()
            need(line is not None,"reader exited before required acknowledgement")
            row=rs.load(line)
            need(type(row) is dict,"malformed reader event")
            events.append(row);return row
        def send(command):
            proc.stdin.write(command+"\n");proc.stdin.flush()
        try:
            ready=event()
            adapter=adapter_identity(ready,package_sha)
            need(not warp_only or adapter["adapter_is_software"] is True,"reader did not select the requested software adapter")
            need(exact(receipt.setdefault("adapter",adapter),adapter),"adapter changed between direct and linked sessions")
            for count,tick in enumerate(ticks,1):
                need(receipt["frames_submitted"]<frame_limit,"native proof frame budget exceeded")
                begin_operation("render/readback/comparison",frame_seconds)
                time_left()
                if journal is not None:journal.submit(tick,os.fstat(errors.fileno()).st_size)
                send(f"render {tick}");receipt["frames_submitted"]+=1
                path=folder/f"tick_{tick}.rgba32f"
                receipt["first_pending"]=(path,None)
                rendered=event()
                need(exact(rendered,{"event":"rendered","ok":True,"tick":tick,"capture":True,"stats":True,"exit_code":0}),
                     "required native render/readback failed")
                if journal is not None:journal.acknowledge(tick)
                stats=readback_stats(stats_path,adapter,package_sha,count,
                                     offline_frame_wait_ms=offline_frame_wait_ms,extent=extent)
                # The callback scans/compares/deletes this frame before another
                # render command can enter the reader's input stream.
                measured=on_frame(tick,path,(time.monotonic_ns()-started)//1000000,stats)
                time_left()
                body["captures"].append({"tick":tick,**measured})
                receipt["frames_captured"]+=1
                receipt.pop("first_pending",None)
            begin_operation("shutdown",shutdown_seconds)
            if journal is not None:journal.quit("normal")
            send("quit")
            need(exact(event(),{"event":"shutdown","ok":True,"fence_retired":True,"session_renders":len(ticks)}),
                 "reader did not retire the final fence")
            need(proc.wait(timeout=min(10,time_left()) if shutdown_seconds is not None else 10)==0,"reader shutdown failed")
            thread.join(timeout=min(1,time_left()) if shutdown_seconds is not None else 1)
            try:finished=pending.get(timeout=min(1,time_left()) if shutdown_seconds is not None else 1)
            except queue.Empty as exc:raise ValueError("Bunt direct/linked: reader stream did not close") from exc
            need(finished is None and pending.empty(),"unexpected extra reader event")
            body["stats"]=readback_stats(stats_path,adapter,package_sha,len(ticks),
                                         offline_frame_wait_ms=offline_frame_wait_ms,extent=extent)
            reader_contract._events(events,{k:v for k,v in body["stats"].items() if k!="offline_frame_wait_ms"},
                                    ticks,package_sha,extent=extent)
            time_left()
            need(filehash(package)==package_sha and filehash(reader)==reader_sha,"reader or package changed during session")
            if any(value is not None for value in limits):time_left()
            body["elapsed_ms"]=(time.monotonic_ns()-started)//1000000
            need(body["elapsed_ms"]<=SESSION_SECONDS*1000+30000,"stock session including cleanup exceeded its bound")
            succeeded=True
            return body
        finally:
            if cleanup_seconds is None:
                if proc.poll() is None:
                    try:
                        if journal is not None:journal.quit("cleanup")
                        send("quit");proc.wait(timeout=10)
                    except (OSError,ValueError,subprocess.TimeoutExpired):proc.kill();proc.wait(timeout=10)
                proc.stdin.close();thread.join(timeout=1);proc.stdout.close()
            else:
                # The opt-in caller reserves this time before doing work.
                # Preserve the first failure if bounded retirement also fails.
                cleanup_deadline=min(deadline,time.monotonic()+cleanup_seconds)
                def cleanup_left():return max(0.,cleanup_deadline-time.monotonic())
                if proc.poll() is None:
                    try:
                        if journal is not None:journal.quit("cleanup")
                        if cleanup_left()>0:
                            send("quit");proc.wait(timeout=min(graceful_quit_seconds,cleanup_left()))
                    except (OSError,ValueError,subprocess.TimeoutExpired):pass
                    if proc.poll() is None:
                        try:
                            proc.kill();proc.wait(timeout=cleanup_left())
                        except (OSError,ValueError,subprocess.TimeoutExpired) as exc:
                            diagnostic["cleanup_failure"]=type(exc).__name__
                try:proc.stdin.close()
                except (OSError,ValueError):pass
                thread.join(timeout=min(1,cleanup_left()))
                if not thread.is_alive():
                    try:proc.stdout.close()
                    except (OSError,ValueError):pass
                else:
                    # A blocked pipe-reader lock must not turn a failed
                    # termination into unbounded cleanup.
                    diagnostic["cleanup_stream_incomplete"]=True
            diagnostic["return_code"]=proc.returncode
            if outer_expired:
                diagnostic["outer_deadline"]=wait_observation.outer_expiry_record(
                    diagnostic["stderr"],"fhd_session",commands=commands_path,events=events,
                    roles=roles,package_sha256=package_sha)
            body["elapsed_ms"]=(time.monotonic_ns()-started)//1000000
            if succeeded:receipt.pop("failure_session",None)



def _capture_actor_reload(reader, package_a, package_c, folder, receipt, on_frame,
                          deadline, frame_limit, validation, frame_seconds):
    """Collect only the reviewed binary A/C/A sequence with original pipe custody."""
    from time import monotonic_ns

    need(all(path.is_file() and not path.is_symlink() for path in (reader, package_a, package_c)),
         "nonordinary actor reader or package")
    folder.mkdir()
    a_sha, c_sha, reader_sha = (filehash(path) for path in (package_a, package_c, reader))
    end_ns = int(deadline * 1_000_000_000)
    work_ns = end_ns - 30_000_000_000
    started_ns = monotonic_ns()
    operation_end = work_ns
    commands_path, stdout_path, stderr_path = (folder / name for name in ("commands.jsonl", "stdout.log", "stderr.log"))
    stats_path = folder / "stats.json"
    tick = wait_observation.TWO_LOAD_TICKS[0]
    frame_path = folder / f"tick_{tick}.rgba32f"
    body = {"journal_version": 2, "package_sha256": a_sha, "edited_package_sha256": c_sha,
            "deadline_ns": end_ns, "captures": []}
    receipt["sessions"].append(body)
    failure = {"journal_version": 2, "commands": str(commands_path), "stdout": str(stdout_path),
               "stderr": str(stderr_path), "package_sha256": a_sha, "edited_package_sha256": c_sha}
    receipt["failure_session"] = failure
    journal = wait_observation.TwoLoadJournal(commands_path, a_sha, c_sha, end_ns)
    pending = queue.Queue()
    captured_stdout = bytearray()
    observed_stdout = consumed_stdout = 0
    snapshots = {}
    expired = succeeded = False
    current = "a"

    def pump():
        nonlocal observed_stdout
        try:
            while raw := proc.stdout.readline(wait_observation.MAX_LINE + 1):
                before = observed_stdout
                observed_stdout += len(raw)
                left = wait_observation.EVENT_BYTES - len(captured_stdout)
                captured_stdout.extend(raw[:left])
                if before < wait_observation.EVENT_BYTES:
                    pending.put(raw)
        finally:
            pending.put(None)

    def time_left():
        nonlocal expired
        now = monotonic_ns()
        if now >= operation_end:
            expired = True
            try:
                journal.deadline(now, os.fstat(errors.fileno()).st_size, consumed_stdout)
            except (OSError,ValueError) as exc:
                failure["expiry_record_error"] = str(exc)
            raise wait_observation.OuterDeadlineExpired()
        return (operation_end - now) / 1_000_000_000

    def event():
        nonlocal consumed_stdout
        try:
            line = pending.get(timeout=time_left())
        except queue.Empty:
            time_left()
            raise
        time_left()
        need(line is not None, "actor reader exited before acknowledgement")
        consumed_stdout += len(line)
        need(consumed_stdout <= wait_observation.EVENT_BYTES, "actor stdout exceeds the bounded transcript")
        return line

    def send(command):
        need("\n" not in command and "\r" not in command, "invalid actor session command")
        proc.stdin.write((command + "\n").encode("utf-8"))
        proc.stdin.flush()

    argv = [str(reader), "--package", str(package_a), "--session", "--allow-software-adapter",
            "--observe-native-failure", "--width", "96", "--height", "96", "--stats-json", str(stats_path),
            "--capture-dir", str(folder), "--offline-frame-wait-ms", "5000"]
    if validation:
        argv.append("--validation")
    with tempfile.TemporaryFile(mode="w+b") as errors:
        time_left()
        proc = subprocess.Popen(argv, cwd=reader.parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=errors, bufsize=0)
        thread = threading.Thread(target=pump, daemon=True)
        thread.start()
        try:
            adapter = wait_observation.two_load_ready(event(), a_sha)
            need(exact(receipt.setdefault("adapter", adapter), adapter), "actor adapter changed across sessions")
            for i, alias in enumerate(("a", "c", "a"), 1):
                if i > 1:
                    deadline_for_op = work_ns if frame_seconds is None else min(work_ns,monotonic_ns()+int(frame_seconds*1e9))
                    operation_end = deadline_for_op
                    journal.submit_load(alias, os.fstat(errors.fileno()).st_size, deadline_for_op)
                    time_left()
                    send(f"load {package_a if alias == 'a' else package_c}")
                    journal.acknowledge(event())
                    current = alias
                need(receipt["frames_submitted"] < frame_limit, "actor frame budget exceeded")
                deadline_for_op = work_ns if frame_seconds is None else min(work_ns,monotonic_ns()+int(frame_seconds*1e9))
                operation_end = deadline_for_op
                journal.submit_render(tick, os.fstat(errors.fileno()).st_size, deadline_for_op)
                time_left()
                send(f"render {tick}")
                receipt["frames_submitted"] += 1
                receipt["first_pending"] = (frame_path, None)
                journal.acknowledge(event())
                expected = a_sha if current == "a" else c_sha
                snap_stats = folder / f"{i}-{current}-stats.json"
                snap_frame = folder / f"{i}-{current}-frame.rgba32f"
                raw_stats = wait_observation._snapshot_bytes(stats_path, 64*1024)
                raw_frame = wait_observation._snapshot_bytes(frame_path, 96*96*16)
                need(0 < len(raw_stats) <= 64*1024 and len(raw_frame) == 96*96*16, "actor snapshot extent differs")
                stats = readback_stats_bytes(raw_stats, adapter, expected, i, offline_frame_wait_ms=5000, extent=(96,96))
                snap_stats.write_bytes(raw_stats)
                snap_frame.write_bytes(raw_frame)
                frame_path.unlink()
                receipt["first_pending"] = (snap_frame, None)
                measured = on_frame(tick, snap_frame, (monotonic_ns()-started_ns)//1_000_000, stats)
                time_left()
                row = journal.frame(snap_stats, snap_frame)
                snapshots[i] = (snap_stats, snap_frame)
                body["captures"].append({**row, **measured})
                receipt["frames_captured"] += 1
                receipt.pop("first_pending", None)
            operation_end = work_ns
            journal.quit("normal")
            send("quit")
            wait_observation.two_load_shutdown(event())
            need(proc.wait(timeout=time_left()) == 0, "actor reader did not retire")
            thread.join(timeout=time_left())
            need(not thread.is_alive() and event_end(pending), "unexpected trailing actor reader event")
            need(filehash(package_a) == a_sha and filehash(package_c) == c_sha and filehash(reader) == reader_sha,
                 "actor package or reader changed during reload")
            body["journal"] = wait_observation.validate_two_load_success(commands_path.read_bytes(), bytes(captured_stdout),
                snapshots, a_sha256=a_sha, c_sha256=c_sha, end_ns=end_ns, stderr_size=os.fstat(errors.fileno()).st_size)
            time_left()
            succeeded = True
            return body
        finally:
            cleanup_errors = []
            if proc.poll() is None:
                try:
                    if expired and "expiry_record_error" not in failure:
                        journal.quit("cleanup")
                    if time.monotonic() < deadline:
                        send("quit")
                        proc.wait(timeout=max(0.,min(10.,deadline-time.monotonic())))
                except (OSError,ValueError,subprocess.TimeoutExpired) as exc:
                    cleanup_errors.append(type(exc).__name__)
                try:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=max(0.,deadline-time.monotonic()))
                except (OSError,ValueError,subprocess.TimeoutExpired) as exc:
                    cleanup_errors.append(type(exc).__name__)
            try:
                proc.stdin.close()
            except (OSError,ValueError) as exc:
                cleanup_errors.append(type(exc).__name__)
            thread.join(timeout=max(0.,min(1.,deadline-time.monotonic())))
            stdout = bytes(captured_stdout)
            failure["return_code"] = proc.returncode
            failure["stdout_bytes_observed"] = observed_stdout
            failure["stdout_incomplete"] = thread.is_alive() or observed_stdout > len(stdout)
            try:
                if not thread.is_alive():
                    proc.stdout.close()
                stdout_path.write_bytes(stdout)
                stderr_size = os.fstat(errors.fileno()).st_size
                errors.seek(0)
                stderr = errors.read(wait_observation.STDERR_BYTES)
                stderr_path.write_bytes(stderr)
                failure["stderr_bytes_observed"] = stderr_size
                if expired and not thread.is_alive() and "expiry_record_error" not in failure:
                    failure["outer_deadline"] = wait_observation.replay_two_load_outer_expiry(
                        commands_path.read_bytes(), stdout, stderr, snapshots,
                        a_sha256=a_sha, c_sha256=c_sha, end_ns=end_ns,
                        stdout_size=observed_stdout, stderr_size=stderr_size)
            except (OSError,ValueError) as exc:
                cleanup_errors.append(str(exc))
            if cleanup_errors:
                failure["cleanup_errors"] = cleanup_errors
            body["elapsed_ms"] = (monotonic_ns() - started_ns) // 1_000_000
            if succeeded:
                need(not cleanup_errors, "actor evidence cleanup failed")
                receipt.pop("failure_session", None)


def event_end(pending):
    try:
        return pending.get_nowait() is None and pending.empty()
    except queue.Empty:
        return False


def collect(reader,packages,work,stills,receipt=None):
    need(sys.platform=="win32","actual Windows reader required")
    need(set(packages)=={*DIRECT,"mixed"},"wrong four-session package inventory")
    receipt={} if receipt is None else receipt
    need(not receipt,"capture receipt must start empty")
    receipt.update(sessions=[],frames_submitted=0,frames_captured=0,stills={},comparisons=[])
    baselines={};measurements={}
    stills.mkdir()
    for role,ticks in DIRECT.items():
        def direct(tick,path,elapsed_ms,stats):
            checked=time.monotonic_ns()
            data=scan_frame(path)
            if role=="a":
                need(data["nonblack_pixels"]==0 if tick==174541 else data["nonblack_pixels"]>0,
                     "actual A black/interior control differs")
                if tick in STILLS:
                    receipt["stills"][str(tick)]=derive_png(path,stills/f"bunt-{tick}.png")
                if tick==30000:
                    receipt["eligibility"]={"tick":tick,"package_sha256":filehash(packages[role]),
                        "reader_sha256":filehash(reader),"checked_before_next_render":True,
                        "elapsed_ms":elapsed_ms+(time.monotonic_ns()-checked)//1000000,"stats":stats,**data}
            baselines[role,tick]=path;measurements[role,tick]=data
            need(len(baselines)*FRAME_BYTES<=9*FRAME_BYTES,"direct baseline scratch budget exceeded")
            return data
        _capture_session(reader,packages[role],ticks,work/role,receipt,direct,
                         offline_frame_wait_ms=OFFLINE_FRAME_WAIT_MS,observation_role=role)
    need(measurements["a",40000]["sha256"]!=measurements["b",40000]["sha256"],"edited B did not change the rendered result")
    mapping=dict(zip(MIXED,MAPPING,strict=True))
    def linked(tick,path,elapsed_ms,stats):
        key=mapping[tick];baseline=baselines[key]
        receipt["first_pending"]=(path,baseline)
        measured=scan_frame(path,baseline=baseline)
        need(measured["sha256"]==measurements[key]["sha256"],"raw equality and independently hashed baseline disagree")
        receipt["comparisons"].append({"tick":tick,"direct":list(key),"bytes_compared":FRAME_BYTES,
                                       "equal":True,"sha256":measured["sha256"]})
        path.unlink()
        return measured
    _capture_session(reader,packages["mixed"],MIXED,work/"mixed",receipt,linked,
                     offline_frame_wait_ms=OFFLINE_FRAME_WAIT_MS,observation_role="mixed")
    need(receipt["frames_submitted"]==receipt["frames_captured"]==NATIVE_FRAME_COUNT,"incomplete native frame set")
    receipt["capture_bytes_total"]=NATIVE_FRAME_COUNT*FRAME_BYTES
    receipt["raw_scratch_bound_bytes"]=MAX_RAW_BYTES
    return receipt


def check_capture(body,package_hashes,reader_sha):
    """Independent receipt checks preserve the exact four-session mapping."""
    fields={"sessions","frames_submitted","frames_captured","stills","comparisons","adapter",
            "eligibility","capture_bytes_total","raw_scratch_bound_bytes"}
    need(type(body) is dict and set(body)==fields and set(package_hashes)=={*DIRECT,"mixed"},"wrong capture receipt fields")
    need(type(body["frames_submitted"]) is int and type(body["frames_captured"]) is int
         and body["frames_submitted"]==body["frames_captured"]==NATIVE_FRAME_COUNT
         and body["capture_bytes_total"]==19*FRAME_BYTES and body["raw_scratch_bound_bytes"]==MAX_RAW_BYTES,
         "wrong finite frame/byte budget")
    need(type(body["sessions"]) is list and len(body["sessions"])==4,"wrong four-session inventory")
    captures={}
    for (role,ticks),session in zip((*DIRECT.items(),("mixed",MIXED)),body["sessions"],strict=True):
        need(type(session) is dict and set(session)=={"events","captures","package_sha256","stats","elapsed_ms"}
             and type(session["elapsed_ms"]) is int and 0<=session["elapsed_ms"]<=SESSION_SECONDS*1000+30000
             and session["package_sha256"]==package_hashes[role],"invalid session/source binding")
        need(type(session["stats"]) is dict and
             type(session["stats"].get("offline_frame_wait_ms")) is int and
             session["stats"]["offline_frame_wait_ms"]==OFFLINE_FRAME_WAIT_MS,"wrong effective offline frame wait")
        adapter=reader_contract._events(session["events"],{k:v for k,v in session["stats"].items()
                                        if k!="offline_frame_wait_ms"},ticks,package_hashes[role])
        need(exact(adapter,body["adapter"]),"different adapter across direct/linked sessions")
        need(type(session["captures"]) is list and len(session["captures"])==len(ticks),"wrong capture count")
        for tick,row in zip(ticks,session["captures"],strict=True):
            need(type(row) is dict and set(row)=={"tick","bytes","sha256","finite_opaque_pixels","nonblack_pixels"}
                 and type(row["tick"]) is int and row["tick"]==tick
                 and type(row["bytes"]) is int and row["bytes"]==FRAME_BYTES
                 and type(row["finite_opaque_pixels"]) is int and row["finite_opaque_pixels"]==WIDTH*HEIGHT
                 and type(row["nonblack_pixels"]) is int and 0<=row["nonblack_pixels"]<=WIDTH*HEIGHT
                 and reader_contract._sha(row["sha256"]),"invalid whole-frame capture receipt")
            if role=="a":need(row["nonblack_pixels"]==0 if tick==174541 else row["nonblack_pixels"]>0,
                               "missing actual A black/interior control")
            captures[role,tick]=row
    first={k:v for k,v in captures["a",30000].items() if k!="tick"}
    eligibility=body["eligibility"]
    need(type(eligibility) is dict and reader_contract._integer(eligibility.get("elapsed_ms"),0,SESSION_SECONDS*1000),
         "invalid first-frame elapsed time")
    need(exact(eligibility,{"tick":30000,"package_sha256":package_hashes["a"],"reader_sha256":reader_sha,
         "checked_before_next_render":True,"elapsed_ms":eligibility["elapsed_ms"],
         "stats":{**body["adapter"],"adapter_identity_queried":True,"fence_retired":True,
                  "package_sha256":package_hashes["a"],"session_renders":1,"width":WIDTH,"height":HEIGHT,
                  "offline_frame_wait_ms":OFFLINE_FRAME_WAIT_MS},**first}),
         "missing included first-frame eligibility result")
    need(captures["a",40000]["sha256"]!=captures["b",40000]["sha256"],"edited B is not an independent image control")
    expected=[]
    for tick,key in zip(MIXED,MAPPING,strict=True):
        need(captures["mixed",tick]["sha256"]==captures[key]["sha256"],"direct/linked frame hashes differ")
        expected.append({"tick":tick,"direct":list(key),"bytes_compared":FRAME_BYTES,"equal":True,
                         "sha256":captures[key]["sha256"]})
    need(exact(body["comparisons"],expected),"incomplete raw-byte equality or wrong occurrence/local tick")
    need(type(body["stills"]) is dict and set(body["stills"])=={str(t) for t in STILLS},"missing actual A stills")
    for row in body["stills"].values():
        need(type(row) is dict and set(row)=={"bytes","sha256","conversion"}
             and type(row["bytes"]) is int and 0<row["bytes"]<=WIDTH*HEIGHT*3+100000
             and reader_contract._sha(row["sha256"])
             and row["conversion"]=="RGBA32F RGB clamped to [0,1], rounded to RGB8; lossless PNG",
             "invalid derived-still record")
    return {"frames":NATIVE_FRAME_COUNT,"direct_linked_comparisons":len(MIXED),"adapter":body["adapter"],
            "capture_bytes":body["capture_bytes_total"],"raw_scratch_bound_bytes":MAX_RAW_BYTES,
            "session_ms":[s["elapsed_ms"] for s in body["sessions"]]}


def check_png(raw):
    need(raw.startswith(b"\x89PNG\r\n\x1a\n"),"invalid derived PNG signature")
    pos=8;chunks=[];compressed=[]
    while pos<len(raw):
        need(pos+12<=len(raw),"truncated derived PNG")
        size,kind=struct.unpack_from(">I4s",raw,pos);end=pos+12+size
        need(end<=len(raw),"truncated derived PNG payload")
        payload=raw[pos+8:end-4]
        need(zlib.crc32(kind+payload)==struct.unpack_from(">I",raw,end-4)[0],"derived PNG CRC mismatch")
        chunks.append(kind)
        if kind==b"IHDR":need(payload==struct.pack(">IIBBBBB",WIDTH,HEIGHT,8,2,0,0,0),"wrong derived PNG extent/format")
        elif kind==b"IDAT":compressed.append(payload)
        elif kind==b"IEND":need(not payload and end==len(raw),"invalid derived PNG end")
        else:raise ValueError("Bunt direct/linked: unknown derived PNG chunk")
        pos=end
    need(len(chunks)>=3 and chunks[0]==b"IHDR" and chunks[-1]==b"IEND"
         and all(k==b"IDAT" for k in chunks[1:-1]),"invalid derived PNG structure")
    decoder=zlib.decompressobj()
    decoded=decoder.decompress(b"".join(compressed),HEIGHT*(1+WIDTH*3)+1)
    need(len(decoded)==HEIGHT*(1+WIDTH*3) and decoder.eof and not decoder.unused_data
         and all(decoded[i*(1+WIDTH*3)]==0 for i in range(HEIGHT)),"invalid derived PNG pixels")


def direct_payload(role,image):
    # The single-cue film player stores the NWP in RCDATA and has no footer
    # manifest. The source role fixes the envelope before any artifact is read.
    if role=="generation11":
        from film_pe import embedded_package
        return embedded_package(image),b""
    import nw05_export
    return nw05_export.extract_embedded_package(image)


def direct_program(source,image,*,allow_dev=False):
    """Rebuild the direct packet's source-selected records without invoking DXC."""
    import nw03_compiler as compiler

    source=Path(source)
    raw,manifest=direct_payload(source.stem,image)
    model=nwp.decode_package(raw,allow_dev=allow_dev)
    versions=rs.load((Path(__file__).resolve().parents[2]/"tools/nw01/tool-version-identities.json").read_bytes())
    version=model.capability.toolchain_dxc_version
    need(version in versions["dxc"][compiler.PINNED_DXC_VERSION]["reported_versions"]
         and model.capability.toolchain_identity=="dxc:"+version,"direct export requires genuine pinned Windows DXIL")
    if source.stem=="generation11":
        import theta_film_native
        expected,generated=theta_film_native.generation11_program(source,model,version)
    else:
        expected,generated=_standalone_program(source,model,version,allow_dev)
    need(expected==model,"direct artifact records or source/compiler identity differ from ordinary lowering")
    return {"source_sha256":sha(Path(source).read_bytes()),"exe_sha256":sha(image),"package_sha256":sha(raw),
        "manifest_sha256":sha(manifest),"package_bytes":len(raw),"exe_bytes":len(image),
        "compiler_fingerprint":model.capability.compiler_fingerprint,
        "shaders":[{"slot":i,"entry":shader.entry_point,"target":shader.target,"family":shader.family,
             "group":list(shader.thread_group),"root_id":actual.root_signature_id,"hlsl":shader.hlsl}
             for i,(shader,actual) in enumerate(zip(generated,model.shaders,strict=True),1)]}


def _standalone_program(source,model,version,allow_dev):
    import nw03_compiler as compiler
    import nw05_export as export
    import nw05_optimizer as optimizer
    import nw06_raster as raster
    import nw13_film

    document=compiler.load_graph(source)
    optimized=optimizer.optimize_graph(document)
    modes=export._generation_mode_map(optimized,export.ExportSettings(byte_ceiling=None))
    is_raster=any(n.operator_id in raster_contract.RENDER_OPERATORS for n in document.nodes.values())
    materialized=optimized.materialize_document(generation_modes=modes,apply_accepted_fusions=not is_raster)
    if is_raster:
        leaf=raster.lower_program(materialized)
        generated=[role.generated for role in leaf.shaders]
        need(len(generated)==len(model.shaders),"direct raster shader count differs from source")
        rows=[{"shader_id":role.shader_id,"entry_point":role.generated.entry_point,"target":role.generated.target,
               "family":role.generated.family,"hlsl_sha256":role.generated.hlsl_sha256,"blob":shader.blob,
               "measured_dxc_version":version} for role,shader in zip(leaf.shaders,model.shaders,strict=True)]
        expected=raster.build_package(materialized,rows,(WIDTH,HEIGHT),semantic_digest=optimized.ir_sha256(),allow_test_payloads=allow_dev and model.flags==0)
    else:
        roots=compiler._reachable_shader_roots(materialized)
        need(len(roots)==1 and roots[0].operator_id==nw13_film.OPERATOR,"direct SDF requires one ordinary film root")
        film,dispatch,_=nw13_film.admit_film(materialized,roots[0])
        need(dispatch.extent==(WIDTH,HEIGHT) and not film[-1] and not film[3].film_surfaces,
             "direct neighbor is not the unchanged simple SDF witness")
        shaders,diagnostics=compiler.lower_to_fused_hlsl(materialized)
        need(len(shaders)==1 and not diagnostics,"direct SDF must lower one primary")
        main=replace(shaders[0],execution_order=2)
        generated=[main,replace(main,specialization_id=main.specialization_id+".prepare",entry_point="FilmPrepare",execution_order=0),
                   replace(main,specialization_id=main.specialization_id+".refit",entry_point="FilmRefit",execution_order=1)]
        need(len(generated)==len(model.shaders),"direct SDF shader count differs from source")
        expected=compiler._build_package(materialized,generated,
             {s.specialization_key:{"blob":actual.blob} for s,actual in zip(generated,model.shaders,strict=True)},
             semantic_digest=optimized.materialized_semantic_digest(modes),dxc_identity="dxc:"+version,
             dxc_version=version,optimization="O2",release=True,film_dispatch=dispatch)
        # Standalone export repacks the compiler model through graph-derived
        # resource and render semantics (including the 256-byte CBV and panel).
        # Reconstruct the compiler report from source-selected shader roles;
        # artifact records supply only the already compiled shader bytecode.
        report={"fixture":{"shaders":[dict(shader_id=i,specialization_id=s.specialization_id,
            execution_root=s.execution_root or s.specialization_id,execution_order=s.execution_order,
            output_region=s.output_region,region_count=s.region_count,unfused=s.unfused,
            blob_sha256=sha(actual.blob)) for i,(s,actual) in enumerate(zip(generated,model.shaders,strict=True),1)]}}
        need(not optimized.quantization,"direct unchanged SDF witness has unexpected quantization")
        expected=export._build_graph_derived_package(materialized,optimized,expected,report,
                 width=WIDTH,height=HEIGHT,dispatch_groups=dispatch.groups)
    return expected,generated


def require_trusted_helper(root,revision):
    reader_contract.require_trusted_helper(root,revision)
    need(Path(__file__).resolve()==(root/HELPER).resolve(),"unexpected loaded Bunt helper")
    need(Path(wait_observation.__file__).resolve()==(root/"tools/ci/native_wait_observation.py").resolve(),
         "unexpected loaded native wait observation helper")
    for name in (HELPER,"tools/ci/raster_shader_verify.py","tools/ci/native_wait_observation.py"):
        path=root/name
        need(path.is_file() and not path.is_symlink() and path.read_bytes()==rs.git(root,"show",revision+":"+name),
             "Bunt orchestration differs from exact shipping source")


def base_receipt(ident,role=ROLE):
    receipt={"version":1,"role":role,"job":rs.JOB,"identity":ident}
    if role==ROLE:
        receipt["capture_policy"]=dict(CAPTURE_POLICY)
    return receipt


def ordinary_identity(zip_sha,image,fields,source_hashes,*,roles=DIRECT):
    from film_pe import embedded_package
    raw=embedded_package(image)
    need(reader_contract._sha(zip_sha) and fields["executable_sha256"]==sha(image)
         and fields["package_sha256"]==sha(raw) and set(source_hashes)==set(roles)
         and all(reader_contract._sha(v) for v in source_hashes.values()),"wrong frozen ordinary Bunt input")
    return {"zip_sha256":zip_sha,"executable_sha256":sha(image),"executable_bytes":len(image),
            "package_sha256":sha(raw),"package_bytes":len(raw),"direct_source_sha256":source_hashes},raw


def program_receipt(programs,images,*,roles=DIRECT):
    """Keep a bounded source/role identity, while replay consumes full HLSL."""
    result={}
    need(set(programs)==set(images)==set(roles),"wrong direct program inventory")
    for role,program in programs.items():
        raw,_=direct_payload(role,images[role])
        model=nwp.decode_package(raw,allow_dev=False)
        need(program["exe_sha256"]==sha(images[role]) and program["package_sha256"]==sha(raw)
             and len(program["shaders"])==len(model.shaders),"direct program does not bind literal artifact")
        result[role]={**{k:v for k,v in program.items() if k!="shaders"},"shaders":[
            {**{k:v for k,v in row.items() if k!="hlsl"},"hlsl_sha256":sha(row["hlsl"].encode()),
             "dxil_sha256":sha(shader.blob)} for row,shader in zip(program["shaders"],model.shaders,strict=True)]}
    return result


@dataclass(frozen=True)
class RasterFilmProof:
    slug: str
    role: str
    archive: str
    sources: dict
    stills: dict
    frame_limit: int
    collect: Callable
    check_capture: Callable

    @property
    def executables(self):
        return {key:f"direct/{key}.exe" for key in self.sources}


def proof_for(slug):
    if slug==rs.BUNT_FIXTURE:
        return RasterFilmProof(slug,ROLE,PROOF_FILE,SOURCE_FILES,STILL_FILES,NATIVE_FRAME_COUNT,collect,check_capture)
    if slug=="theta":
        import theta_film_native
        return theta_film_native.proof()
    raise ValueError("unknown direct/linked raster subject: "+slug)


def shipping_programs(sdk,sources,images):
    """Historical Bunt replay. Theta owns its cold canonical compiler separately."""
    env={k:os.environ[k] for k in ("PATH","TMPDIR","TEMP","TMP","SystemRoot","LANG","LC_ALL") if k in os.environ}
    env["PYTHONDONTWRITEBYTECODE"]="1"
    result=subprocess.run([sys.executable,"-B",str(sdk/HELPER),"_direct-program","--sources",str(sources),
                           "--images",str(images),"--slug",rs.BUNT_FIXTURE],cwd=sdk,env=env,check=True,stdout=subprocess.PIPE,timeout=120)
    programs=rs.load(result.stdout)
    need(type(programs) is dict and set(programs)==set(SOURCE_FILES),"wrong independently lowered direct programs")
    return programs


def export_direct(source,output,template,build,dxc):
    """Ordinary exporter; no package assembler, test payload or shader override."""
    import nw05_export
    need(sys.platform=="win32" and dxc.is_file(),"pinned Windows direct exporter required")
    if source.stem=="generation11":
        import theta_film_native
        return theta_film_native.export_generation11(source,output,dxc)
    need(template is not None and template.is_file() and build is not None,"ordinary direct template and build required")
    settings=nw05_export.ExportSettings(byte_ceiling=None,player_template=str(template),specialized_build_root=str(build))
    jobs=nw05_export.CI_NATIVE_BUILD_JOBS
    if source.stem=="wormhole":
        from ci.runner_budget import build_slots
        jobs=min(jobs,build_slots())
    with nw05_export.bounded_ci_native_build(jobs):
        result=nw05_export.export_graph(source,output.with_suffix(".export"),settings=settings,dxc_executable=str(dxc))
    artifact=result.artifacts[nwp.COMMON_PROFILE_ID]
    need(type(artifact.executable_bytes) is bytes and artifact.executable_bytes,"ordinary direct executable missing")
    with output.open("xb") as stream:stream.write(artifact.executable_bytes)
    raw,_=nw05_export.extract_embedded_package(output.read_bytes())
    need(raw==artifact.package_bytes,"ordinary direct executable embeds different package bytes")


def _archive(path,body,files):
    from whole_film_proof import RECEIPT_LIMIT
    raw=(json.dumps(body,sort_keys=True,indent=2,allow_nan=False)+"\n").encode()
    need(len(raw)<=RECEIPT_LIMIT,"oversized Bunt native receipt")
    with zipfile.ZipFile(path,"x",compression=zipfile.ZIP_STORED) as archive:
        archive.writestr("receipt.json",raw)
        for name,value in sorted(files.items()):
            if isinstance(value,Path):archive.write(value,name)
            else:archive.writestr(name,value)


def _first_failure(private,capture):
    """Keep only the first bounded raw pair; diagnostics are separate members."""
    files={};records={}
    pending=capture.get("first_pending",(None,None))
    for role,path in zip(FAILURE_FILES,pending,strict=True):
        if path is None or not path.is_file() or path.is_symlink() or not path.stat().st_size:continue
        observed=path.stat().st_size
        target=private/(role+"-failure.rgba32f")
        with path.open("rb") as source,target.open("xb") as output:
            remaining=FRAME_BYTES
            while remaining:
                block=source.read(min(1<<20,remaining))
                if not block:break
                output.write(block);remaining-=len(block)
        files[FAILURE_FILES[role]]=target
        records[role]={"bytes":target.stat().st_size,"sha256":filehash(target),"observed_bytes":observed}
    return files,records


def diagnostic_files(proof_role):
    if proof_role==ROLE:return DIAGNOSTIC_FILES
    return {key:DIAGNOSTIC_FILES[key] for key in ("events","stats","stderr")}


def _failure_diagnostics(private,exc,capture,*,proof_role=ROLE):
    """Preserve the actual failed session, without promoting it to proof.

    Native events, statistics and stderr are bounded independently of the
    existing receipt and raw-frame limits. A truncated file is explicitly
    identified by observed_bytes > bytes; it is never interpreted as a full
    observation. Private paths are not included in the exception message.
    """
    message=str(exc)
    # CalledProcessError formats its argv with repr(), including doubled
    # Windows backslashes; plain path replacement alone misses that form.
    for prefix in sorted({str(private),str(private).replace("\\","/"),repr(str(private))[1:-1]},key=len,reverse=True):
        message=message.replace(prefix,"<native-work>")
    message=message.encode("utf-8",errors="replace")
    details={"exception_type":type(exc).__name__,
             "message":message[:FAILURE_MESSAGE_BYTES].decode("utf-8",errors="ignore"),
             "message_truncated":len(message)>FAILURE_MESSAGE_BYTES,"session":None,"files":{}}
    if proof_role==ROLE:details["outer_deadline"]=None
    session=capture.get("failure_session")
    files={}
    if session is None:return files,details
    details["session"]={key:session[key] for key in ("package_sha256","return_code")}
    if proof_role==ROLE:details["outer_deadline"]=session.get("outer_deadline")
    for role,(name,limit) in diagnostic_files(proof_role).items():
        if role=="commands" and role not in session:continue
        if role=="events":
            raw=wait_observation.event_bytes(session[role])
            observed=len(raw);raw=raw[:limit]
        else:
            try:
                path=session[role]
                if not path.is_file() or path.is_symlink():continue
                if role=="stderr" and proof_role==ROLE:
                    raw,observed=wait_observation.bounded_stderr(path,limit,details.get("outer_deadline"))
                else:
                    observed=path.stat().st_size
                    with path.open("rb") as stream:raw=stream.read(limit)
            except OSError:continue
        if not raw:continue
        files[name]=raw
        details["files"][role]={"bytes":len(raw),"sha256":sha(raw),"observed_bytes":observed}
    return files,details


def produce(root,sdk,ident,cfg,dest,work,freeze,*,dxc,slug=rs.BUNT_FIXTURE,reader_cache=None):
    """All ordinary ZIPs already exist; the separate proof cannot replace them."""
    from whole_film_proof import windows_imports
    case=proof_for(slug)
    archive=dest/case.archive
    stage="freeze ordinary ZIP";frozen=None;reader_record=None;direct=None;capture={}
    with tempfile.TemporaryDirectory(prefix="native-bunt-",dir=work) as directory:
        private=Path(directory)
        try:
            require_trusted_helper(root,ident["source"])
            with reader_contract.exact_reader_sdk(root,sdk,ident["source"],private) as (shipping,separate):
                frozen,mixed=freeze(private/"freeze",shipping)
                sources=private/"freeze/editable"
                stage="prepare stock reader"
                started=time.monotonic_ns()
                runtime=work/"shared-pinned-ninja"
                if separate:
                    runtime=private/"pinned-header-runtime"
                    reader_contract.configure_header_runtime(shipping,sdk,work/"shared-pinned-ninja",runtime,dxc)
                build=private/"reader"
                if reader_cache:
                    cached_revision,reader_record,files=reader_cache["reader"]
                    need(cached_revision==ident["source"],"cached reader has another source revision")
                    files=dict(files)
                    build.mkdir()
                    reader=build/reader_contract.READER
                    reader.write_bytes(files[reader_contract.READER])
                    need(filehash(reader)==reader_record["outputs"][reader_contract.READER]["sha256"],"cached reader changed")
                    built=False
                else:
                    files,closure,_=reader_contract.build_reader(root,shipping,ident["source"],runtime,build)
                    elapsed=(time.monotonic_ns()-started)//1000000
                    reader_contract._verify_fixed_headers(root,ident["source"],files)
                    reader_contract._verify_overlay(root,ident["source"],files,private/"verify-overlay")
                    reader=build/reader_contract.READER
                    reader_record=reader_contract._reader_record(files,closure,cfg,elapsed,windows_imports(reader))
                    if reader_cache is not None:
                        reader_cache["reader"]=(ident["source"],reader_record,dict(files))
                    built=True
                stage="prepare direct exports"
                reader_contract._tool(["cmake","--build",str(runtime),"--target","nw_procedural_image_player",
                                       "--parallel","2"],shipping,180)
                template=runtime/"staging/procedural_image_player/nw_procedural_image_player.exe"
                need(template.is_file() and not template.is_symlink(),"missing ordinary direct player template")
                image_folder=private/"direct";image_folder.mkdir()
                if slug=="theta":
                    import theta_film_native
                    images,programs=theta_film_native.direct_proof(root,ident["source"],sources,dxc=dxc,template=template)
                    for role,image in images.items():(image_folder/(role+".exe")).write_bytes(image)
                else:
                    # Bunt's three specialized exports reuse one mutable build tree.
                    env={k:v for k,v in os.environ.items() if k not in ("PYTHONPATH","PYTHONHOME")}
                    env["PYTHONDONTWRITEBYTECODE"]="1"
                    for role,source in case.sources.items():
                        subprocess.run([sys.executable,"-B",str(shipping/HELPER),"_export-direct","--source",str(sources/source),
                            "--output",str(image_folder/(role+".exe")),"--template",str(template),"--build",str(private/"direct-build"),
                            "--dxc",str(dxc)],cwd=shipping,env=env,check=True,timeout=360)
                    images={role:(image_folder/(role+".exe")).read_bytes() for role in case.sources}
                    programs=shipping_programs(shipping,sources,image_folder)
                direct=program_receipt(programs,images,roles=case.sources)
                need({k:v["source_sha256"] for k,v in direct.items()}==frozen["direct_source_sha256"],
                     "direct exports differ from frozen linked child sources")
                packages={}
                for role,image in images.items():
                    packages[role]=private/(role+".nwp")
                    packages[role].write_bytes(direct_payload(role,image)[0])
                packages["mixed"]=private/"mixed.nwp";packages["mixed"].write_bytes(mixed)
                need({k:filehash(v) for k,v in packages.items()}==
                     {**{k:v["package_sha256"] for k,v in direct.items()},"mixed":frozen["package_sha256"]},
                     "reader packages are not the literal ordinary embedded bytes")
                stage="capture stock sessions"
                case.collect(reader,packages,private,private/"stills",capture)
                observed=case.check_capture(capture,{role:filehash(path) for role,path in packages.items()},filehash(reader))
                need(not built or all(path.read_bytes()==files[name] for name,path in reader_contract.reader_files(runtime,build).items()),
                     "reader inputs changed after capture")
                need(all(filehash(image_folder/(role+".exe"))==direct[role]["exe_sha256"] for role in case.sources),
                     "ordinary direct executable changed after capture")
                files.update({case.executables[role]:image for role,image in images.items()})
                files.update({name:private/"stills"/Path(name).name for name in case.stills.values()})
            stage="record proof"
            need(filehash(dest/(slug+"-fhd.zip"))==frozen["zip_sha256"],"frozen mixed ZIP changed after capture")
            body={**base_receipt(ident,case.role),"outcome":"passed","ordinary":frozen,"reader":reader_record,
                  "direct":direct,"capture":capture,"observations":observed}
            _archive(private/case.archive,body,files)
        except (ValueError,RuntimeError,OSError,subprocess.CalledProcessError,subprocess.TimeoutExpired,zipfile.BadZipFile) as exc:
            reason=exc.check if isinstance(exc,reader_contract.ReaderBuildCheck) else type(exc).__name__
            reason=reason if reason in FAILURES else "ValueError"
            failure_files,pair=_first_failure(private,capture)
            diagnostic_files,diagnostics=_failure_diagnostics(private,exc,capture,proof_role=case.role)
            failure_files.update(diagnostic_files)
            progress={"frames_submitted":capture.get("frames_submitted",0),"frames_captured":capture.get("frames_captured",0),
                      "adapter":capture.get("adapter"),"session_ms":[row.get("elapsed_ms",0) for row in capture.get("sessions",[])]}
            body={**base_receipt(ident,case.role),"outcome":"failed","ordinary":frozen,"reader":reader_record,"direct":direct,
                  "stage":stage,"failure":reason,"progress":progress,"first_pair":pair,
                  "diagnostics":diagnostics,
                  "first_mismatch":exc.offset if isinstance(exc,FrameMismatch) else None}
            (private/case.archive).unlink(missing_ok=True)
            _archive(private/case.archive,body,failure_files)
            print(slug+" native collection failed:",stage,reason,diagnostics["message"],flush=True)
        need(not archive.exists() and not archive.is_symlink(),"Bunt proof destination already exists")
        with tempfile.TemporaryDirectory(prefix="bunt-publish-",dir=dest.parent) as staged:
            path=Path(staged)/case.archive
            shutil.copyfile(private/case.archive,path);path.replace(archive)


def read_proof(path,slug=rs.BUNT_FIXTURE):
    case=proof_for(slug)
    from whole_film_proof import EXE_LIMIT,PACKAGE_LIMIT,RECEIPT_LIMIT
    need(path.is_file() and not path.is_symlink(),"missing selected Bunt native proof envelope")
    limits={"receipt.json":RECEIPT_LIMIT,reader_contract.READER:EXE_LIMIT,
            **{name:PACKAGE_LIMIT for name in reader_contract.DERIVED},**{name:EXE_LIMIT for name in case.executables.values()},
            **{name:WIDTH*HEIGHT*3+100000 for name in case.stills.values()},**{name:FRAME_BYTES for name in FAILURE_FILES.values()},
            **{name:limit for name,limit in diagnostic_files(case.role).values()}}
    with zipfile.ZipFile(path) as archive:
        members=archive.infolist()
        need(len(members)==len({i.filename for i in members}) and "receipt.json" in {i.filename for i in members}
             and all(i.filename in limits and 0<i.file_size<=limits[i.filename] and i.compress_type==zipfile.ZIP_STORED
                     and not i.flag_bits&1 and not i.is_dir() and (i.external_attr>>16)&0o170000 in (0,0o100000)
                     for i in members),"invalid bounded Bunt proof inventory")
        body=rs.load(archive.read("receipt.json"));files={}
        for item in members:
            if item.filename=="receipt.json":continue
            if item.filename in FAILURE_FILES.values():
                with archive.open(item) as stream:
                    files[item.filename]={"bytes":item.file_size,"sha256":hashlib.file_digest(stream,"sha256").hexdigest()}
            else:files[item.filename]=archive.read(item)
    return body,files


def check_failure(body,files,frozen,*,proof_role=ROLE,frame_limit=NATIVE_FRAME_COUNT,session_limit=4):
    fields=set(base_receipt(body["identity"],proof_role))|{"outcome","ordinary","reader","direct","stage","failure","progress","first_pair","first_mismatch","diagnostics"}
    need(set(body)==fields and body["stage"] in STAGES and body["failure"] in FAILURES
         and (body["ordinary"] is None if body["stage"]=="freeze ordinary ZIP" else exact(body["ordinary"],frozen)),
         "malformed Bunt failure identity")
    progress=body["progress"]
    need(type(progress) is dict and set(progress)=={"frames_submitted","frames_captured","adapter","session_ms"}
         and reader_contract._integer(progress["frames_submitted"],0,frame_limit)
         and reader_contract._integer(progress["frames_captured"],0,progress["frames_submitted"])
         and type(progress["session_ms"]) is list and len(progress["session_ms"])<=session_limit
         and all(reader_contract._integer(v,0,2**32-1) for v in progress["session_ms"]),"malformed failed-frame budget")
    if progress["adapter"] is not None:
        adapter_identity({**progress["adapter"],"event":"ready","adapter_identity_queried":True,"package_sha256":"0"*64},"0"*64)
    diagnostics=body["diagnostics"]
    diagnostic_fields={"exception_type","message","message_truncated","session","files"}
    if proof_role==ROLE:diagnostic_fields.add("outer_deadline")
    need(type(diagnostics) is dict and set(diagnostics)==diagnostic_fields
         and type(diagnostics["exception_type"]) is str and 0<len(diagnostics["exception_type"])<=128
         and type(diagnostics["message"]) is str and len(diagnostics["message"].encode())<=FAILURE_MESSAGE_BYTES
         and type(diagnostics["message_truncated"]) is bool and type(diagnostics["files"]) is dict
         and set(diagnostics["files"])<=set(diagnostic_files(proof_role)),"malformed Bunt failure diagnostics")
    session=diagnostics["session"]
    need((session is None and not diagnostics["files"]) or
         (type(session) is dict and set(session)=={"package_sha256","return_code"}
          and type(session["package_sha256"]) is str and len(session["package_sha256"])==64
          and all(c in "0123456789abcdef" for c in session["package_sha256"])
          and (session["return_code"] is None or reader_contract._integer(session["return_code"],-2**31,2**32-1))),
         "malformed Bunt failed-session identity")
    for role,row in diagnostics["files"].items():
        name,limit=DIAGNOSTIC_FILES[role]
        raw=files.get(name)
        need(type(row) is dict and set(row)=={"bytes","sha256","observed_bytes"}
             and reader_contract._integer(row["bytes"],1,limit)
             and type(row["observed_bytes"]) is int and row["observed_bytes"]>=row["bytes"]
             and type(raw) is bytes and row["bytes"]==len(raw) and row["sha256"]==sha(raw),
             "Bunt failure diagnostic bytes differ from receipt")
    outer=diagnostics.get("outer_deadline")
    if proof_role==ROLE:
        package_sha=session["package_sha256"] if session is not None else ""
        direct=body["direct"] if type(body["direct"]) is dict else {}
        packages={role:direct.get(role,{}).get("package_sha256") for role in DIRECT
                  if type(direct.get(role,{})) is dict}
        packages["mixed"]=frozen.get("package_sha256") if type(frozen) is dict else None
        roles={role:ticks for role,ticks in OBSERVATION_ROLES.items() if packages.get(role)==package_sha}
        custody={role:files.get(DIAGNOSTIC_FILES[role][0],b"") for role in ("stderr","commands","events")}
        sizes={role+"_size":diagnostics["files"].get(role,{}).get("observed_bytes",0) for role in custody}
    need((outer is None and body["failure"]!="OuterDeadlineExpired") or
         (body["failure"]=="OuterDeadlineExpired" and proof_role==ROLE and diagnostics["exception_type"]=="OuterDeadlineExpired" and
          wait_observation.valid_outer_expiry(outer,**custody,**sizes,roles=roles,package_sha256=package_sha) and
          outer["scope"]=="fhd_session"),"invalid outer deadline observation")
    pair=body["first_pair"]
    need(type(pair) is dict and set(pair)<=set(FAILURE_FILES)
         and set(files)=={FAILURE_FILES[k] for k in pair}|{DIAGNOSTIC_FILES[k][0] for k in diagnostics["files"]},
         "unbounded first failing pair or diagnostics")
    for role,row in pair.items():
        need(type(row) is dict and set(row)=={"bytes","sha256","observed_bytes"}
             and reader_contract._integer(row["bytes"],1,FRAME_BYTES)
             and type(row["observed_bytes"]) is int and row["observed_bytes"]>=row["bytes"]
             and exact(files[FAILURE_FILES[role]],{k:v for k,v in row.items() if k!="observed_bytes"}),
             "first failure bytes differ from receipt")
    need((body["first_mismatch"] is None if body["failure"]!="FrameMismatch" else
          set(pair)==set(FAILURE_FILES) and reader_contract._integer(body["first_mismatch"],0,FRAME_BYTES-1)),
         "invalid first mismatch position")


def verify(root,ident,cfg,archive,frozen,raw,sources,work,replay,slug=rs.BUNT_FIXTURE):
    """Independent host: source replay and receipt checks, no delivered PE execution."""
    from whole_film_proof import windows_imports
    from raster_shader_verify import RasterShaderReplay
    require_trusted_helper(root,ident["source"])
    case=proof_for(slug)
    body,files=read_proof(archive,slug);expected=base_receipt(ident,case.role)
    need(type(body) is dict and all(k in body and exact(body[k],v) for k,v in expected.items()),
         "Bunt source/tree/plan/job/run identity differs")
    if body.get("outcome")=="failed":
        check_failure(body,files,frozen,proof_role=case.role,frame_limit=case.frame_limit,session_limit=len(case.sources)+1)
        subject="Bunt" if slug==rs.BUNT_FIXTURE else "Theta"
        raise ValueError(f"selected {subject} native collection failed: {body['stage']} ({body['failure']}): "
                         +body["diagnostics"]["message"])
    need(set(body)==set(expected)|{"outcome","ordinary","reader","direct","capture","observations"}
         and body["outcome"]=="passed" and exact(body["ordinary"],frozen) and sha(raw)==frozen["package_sha256"],
         "Bunt proof does not bind the exact checked ordinary artifact")
    need(set(files)=={reader_contract.READER,*reader_contract.DERIVED,*case.executables.values(),*case.stills.values()},
         "incomplete Bunt success proof inventory")
    reader_files={name:files[name] for name in (reader_contract.READER,*reader_contract.DERIVED)}
    reader_contract._verify_fixed_headers(root,ident["source"],reader_files)
    reader_contract._verify_overlay(root,ident["source"],reader_files,work/"verify-overlay")
    reader=work/reader_contract.READER;reader.write_bytes(files[reader_contract.READER])
    record=body["reader"]
    need(type(record) is dict and reader_contract._integer(record.get("build_elapsed_ms"),0,2**32-1),"invalid reader build time")
    measured=reader_contract._reader_record(reader_files,reader_contract.reader_sources(root,ident["source"]),cfg,
                                            record["build_elapsed_ms"],windows_imports(reader))
    need(exact(record,measured),"stock reader source, toolchain, headers, overlay or executable identity differs")
    images={role:files[name] for role,name in case.executables.items()}
    if slug=="theta":
        import theta_film_native
        _,programs=theta_film_native.direct_proof(root,ident["source"],sources,images=images)
    else:
        folder=work/"direct";folder.mkdir()
        for role,image in images.items():(folder/(role+".exe")).write_bytes(image)
        sdk=work/"shipping"
        rs.git(root,"-c","core.autocrlf=false","worktree","add","--detach",str(sdk),ident["source"])
        try:
            need(rs.git(sdk,"rev-parse","HEAD").decode().strip()==ident["source"],"wrong direct replay checkout")
            programs=shipping_programs(sdk,sources,folder)
        finally:rs.git(root,"worktree","remove","--force",str(sdk))
    direct=program_receipt(programs,images,roles=case.sources)
    need(exact(body["direct"],direct) and {k:v["source_sha256"] for k,v in direct.items()}==frozen["direct_source_sha256"],
         "direct exports disagree with exact linked sources or source-selected programs")
    shader_replay=RasterShaderReplay(replay)
    for role,program in programs.items():
        model=nwp.decode_package(direct_payload(role,files[case.executables[role]])[0],allow_dev=False)
        for row,shader in zip(program["shaders"],model.shaders,strict=True):
            shader_replay.verify(hlsl=row["hlsl"],slot=row["slot"],actual_dxil=shader.blob,entry_point=row["entry"],
                                  target=row["target"],thread_group=row["group"],family=row["family"])
    hashes={**{k:v["package_sha256"] for k,v in direct.items()},"mixed":frozen["package_sha256"]}
    observed=case.check_capture(body["capture"],hashes,sha(files[reader_contract.READER]))
    need(exact(body["observations"],observed),"altered Bunt native observations")
    for tick,name in case.stills.items():
        still=files[name];entry=body["capture"]["stills"][tick]
        need(len(still)==entry["bytes"] and sha(still)==entry["sha256"],"derived still differs from its capture receipt")
        check_png(still)
    return {**observed,"reader_bytes":len(files[reader_contract.READER]),"reader_ms":record["build_elapsed_ms"],
            "first_frame_ms":body["capture"]["eligibility"]["elapsed_ms"],"direct_shader_roles":sum(len(p["shaders"]) for p in programs.values())}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    probe=sub.add_parser("_direct-program")
    probe.add_argument("--sources",type=Path,required=True);probe.add_argument("--images",type=Path,required=True)
    probe.add_argument("--slug",choices=(rs.BUNT_FIXTURE,"theta"),default=rs.BUNT_FIXTURE)
    probe.add_argument("--result",type=Path)
    probe.add_argument("--generation11-only",action="store_true")
    build=sub.add_parser("_export-direct")
    for name in ("source","output","dxc"):build.add_argument("--"+name,type=Path,required=True)
    for name in ("template","build"):build.add_argument("--"+name,type=Path)
    args=parser.parse_args()
    if args.command=="_direct-program":
        need((args.result is not None)==(args.slug=="theta") and
             (not args.generation11_only or args.slug=="theta"),"wrong direct replay mode")
        sources=proof_for(args.slug).sources
        if args.generation11_only:sources={"generation11":sources["generation11"]}
        encoded=json.dumps({role:direct_program(args.sources/source,(args.images/(role+".exe")).read_bytes())
                            for role,source in sources.items()},separators=(",",":"),allow_nan=False)
        if args.result is None:print(encoded)
        else:
            with args.result.open("xb") as file:file.write(encoded.encode())
    else:export_direct(args.source,args.output,args.template,args.build,args.dxc)


if __name__=="__main__":main()
