"""Disposable removal observation of three exact, prior ordinary packages."""
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import subprocess
from threading import Thread
import time

import nw45_relief_native as proof

native, guard, focused = proof.native, proof.guard, proof.focused
ROOT, need = proof.ROOT, proof.need
LIMIT = proof.LOG_LIMIT
ARMS = proof.DRED_ARMS
ROLE = "nw45-relief-dred-diagnostic-v1"
ORIGINAL_HEAD = "9a892ada2a08371a0be8a109ba4b84aaccdf5b09"
ORIGINAL_READER = "3ea3f934e061f503c1b24f239d07b1892791ff259b74d887e250f875995c3bc5"
PACKAGES = {
    ARMS[0]: (62730, "228506de5f8948dc7a26cdbad2b857b216adf30c468944c629b306b97c078fed", 470000),
    ARMS[1]: (71022, "7a40c1e7faa3a15a1eda0bc91d7c6538946a12315e921233f81d80ef0c6d730b", 470000),
    ARMS[2]: (119490, "aa5121c8fbb8c0b8b09b006e41e0c87a5a86d0241bd478d38e1cbe1641404b53", 0),
}
TOOL_SHA = {
    "dxc": "a0ea17e77bca8eaf8d5da7758c9821db478c066d5ebcc6cdc5ca20f838200b5a",
    "dxcompiler.dll": "1220478c87af97551d2342906c5a08d888ee9fa26f6f99b6072d674801f492d1",
    "dxil.dll": "e038a9755387fc396a9a5f393d292b9318cf6ac7e520e9283bbc3088c5f8ac93",
}
HEADERS = {
    "compute_fixture_dxil.h": "dd2020d6b7422d91f55f1d48e77b50c2ec65631b0efee3f7457634b8d663dc13",
    "display_fixture_dxil.h": "6ed54148a54c84145313c3c8fe56e903c356066d7679473d932f40bcbf6abb08",
}
DISPOSABLE = {"tests/pr_focused/nw45_relief_dred_focus.py",
              *(f"tools/ci/pr_focused/nw45_relief_{name}.py" for name in ("dred","native","observer"))}


def telemetry(raw, outcome):
    # A trailing partial record is retained in stderr but cannot identify a cause.
    lines = raw.decode("utf-8",errors="replace").split("\n")[:-1]
    lines = [line.removesuffix("\r") for line in lines]
    hresult = r"(0x[0-9A-Fa-f]{8})"

    def record(name, value):
        prefix = f"NW_NATIVE_{name}="
        return next((match for line in lines if line.startswith(prefix)
                     and (match := re.fullmatch(value,line[len(prefix):]))),None)

    def ok(match):
        return match is not None and int(match[1],16) < 0x80000000

    def unsupported(match):
        return match is not None and int(match[1],16) in (0x80004001,0x80004002,0x887A0004)

    setup = record("DRED_SETUP",f"hr:{hresult}")
    callback = record("VALIDATION",r"enabled:1 callback:([01])")
    removal = record("DEVICE_REMOVAL",f"stage:([A-Za-z_]+) reason:{hresult}")
    breadcrumbs = record("DRED_BREADCRUMBS",f"hr:{hresult} nonempty:([01])")
    fault = record("DRED_PAGE_FAULT",f"hr:{hresult} address:(0x[0-9A-Fa-f]{{16}})")
    query = record("DRED_QUERY",f"hr:{hresult}")
    supported = True if ok(setup) else False if unsupported(setup) else None
    state = "incomplete"
    if unsupported(setup) or unsupported(query):
        state="unsupported"
    elif breadcrumbs and fault:
        if unsupported(breadcrumbs) and unsupported(fault):
            state="unsupported"
        elif ((ok(breadcrumbs) and breadcrumbs[2]=="1") or
              (ok(fault) and int(fault[2],16)!=0)):
            state="available"
        elif ok(breadcrumbs) and ok(fault):
            state="empty"
    elif ok(setup) and not removal and outcome=="frame_observed":
        state="not_reported"
    first = next((line for line in lines if line.startswith((
        "NW_NATIVE_DEVICE_REMOVAL=", "NW_D3D12_MESSAGE=", "NW_D3D12_VALIDATION_ERROR="))),None)
    return dict(requested=True,supported=supported,details=state,
                setup_hresult=setup[1] if setup else None,
                callback_registered=callback[1]=="1" if callback else None,
                removal_stage=removal[1] if removal else None,
                removal_hresult=removal[2] if removal else None,
                query_hresult=query[1] if query else None,
                breadcrumbs_hresult=breadcrumbs[1] if breadcrumbs else None,
                page_fault_hresult=fault[1] if fault else None,
                first_flushed_native_record=first,process_fault_module="unavailable")


def drain(pipe,path,state,events=None):
    """Preserve first bytes even when a child exits or exceeds the cap."""
    pending=bytearray()
    try:
        with path.open("xb",buffering=0) as output:
            while chunk := pipe.read(4096):
                available=LIMIT-output.tell()
                output.write(chunk[:available])
                if len(chunk)>available:
                    state["truncated"]=True
                    continue
                if events is None:
                    continue
                pending.extend(chunk)
                while (split:=pending.find(b"\n"))>=0:
                    line=bytes(pending[:split])
                    del pending[:split+1]
                    events.put(line)
            state["eof"]=True
            if pending:
                state["partial_record"]=True
    except OSError as exc:
        state["fault"]=str(exc)
    finally:
        try:
            pipe.close()
        except OSError as exc:
            state["fault"]=str(exc)
        if events is not None:
            events.put(None)


def observe_process(command, folder, work_end, hard_end, exchange):
    """One child and two live log pumps, with a positive retirement gate."""
    folder.mkdir()
    events=Queue()
    stdout={}
    stderr={}
    row=dict(command=list(command),events=[],submitted=False,outcome="failed")
    faults=[]
    pumps=[]
    proc=None
    status=None
    def remaining(end):
        return max(0.,end-time.monotonic())
    def next_event():
        try:
            line=events.get(timeout=remaining(work_end))
        except Empty:
            raise TimeoutError("native reader exceeded the work deadline") from None
        need(line is not None,"native reader closed stdout before its required event")
        result=json.loads(line)
        need(type(result) is dict,"native event is not an object")
        row["events"].append(result)
        need(remaining(work_end)>0,"native reader event arrived outside the work deadline")
        return result
    def send(text):
        need(remaining(work_end)>0,"native reader work deadline elapsed before command")
        proc.stdin.write(text+b"\n")
        proc.stdin.flush()
    try:
        need(remaining(work_end)>0,"native reader work deadline elapsed before launch")
        proc=subprocess.Popen(command,cwd=Path(command[0]).parent,stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0)
        for pipe,name,state,queue in ((proc.stdout,"stdout.jsonl",stdout,events),
                                      (proc.stderr,"stderr.log",stderr,None)):
            pump=Thread(target=drain,args=(pipe,folder/name,state,queue),daemon=True)
            pump.start()
            pumps.append(pump)
        exchange(next_event,send,row)
        need(remaining(work_end)>0,"native reader evidence exceeded the work deadline")
        row["outcome"]="frame_observed"
    except Exception as exc:
        row["error"]=str(exc)
    finally:
        cleanup_end=min(hard_end,time.monotonic()+10)
        if proc is not None:
            try:
                proc.stdin.close()
            except OSError as exc:
                faults.append(f"stdin close: {exc}")
            try:
                # Reserve two seconds inside the arm for forced reaping.
                status=proc.wait(timeout=remaining(cleanup_end-2))
            except (OSError,subprocess.TimeoutExpired) as exc:
                faults.append(f"process wait: {exc}")
                try:
                    proc.kill()
                    status=proc.wait(timeout=remaining(cleanup_end))
                except (OSError,subprocess.TimeoutExpired) as kill_error:
                    faults.append(f"process kill/reap: {kill_error}")
        for pump in pumps:
            pump.join(timeout=remaining(cleanup_end))
    joined=len(pumps)==2 and not any(pump.is_alive() for pump in pumps)
    if not joined:
        faults.append("both stream pumps did not join")
    for name,state in (("stdout",stdout),("stderr",stderr)):
        if state.get("fault") or state.get("truncated") or not state.get("eof"):
            faults.append(f"{name} stream incomplete")
    row["retirement"]=dict(reaped=status is not None,return_code=status,
                           return_code_windows_hex=f"0x{status & 0xFFFFFFFF:08X}" if status is not None else None,
                           stdout_eof=stdout.get("eof",False),stderr_eof=stderr.get("eof",False),
                           stdout_truncated=stdout.get("truncated",False),stderr_truncated=stderr.get("truncated",False),
                           stdout_partial_record=stdout.get("partial_record",False),
                           pumps_joined=joined,cleanup_faults=faults)
    if row["outcome"]=="frame_observed" and status!=0:
        row.update(outcome="failed",error="reader did not exit successfully after shutdown")
    if status is not None and status & 0xFFFFFFFF == 0xC0000005:
        row["process_access_violation"]=True
        row["render_failure_event_before_exit"]=any(event.get("event")=="render-failed" for event in row["events"])
    path=folder/"stderr.log"
    try:
        with path.open("rb") as log:
            raw=log.read(LIMIT)
    except OSError as exc:
        raw=b""
        faults.append(f"bounded stderr receipt: {exc}")
    row["telemetry"]=telemetry(raw,row["outcome"])
    return row


def reader_exchange(folder, tick, digest):
    def run(event,send,row):
        row["adapter"]=guard.adapter_identity(event(),digest,"ready")
        send(f"render {tick}".encode("ascii"))
        row["submitted"]=True
        native.check_rendered(event(),tick)
        frame=folder/f"tick_{tick}.rgba32f"
        row["frame_sha256"]=capture_hash(frame)
        send(b"quit")
        need(event()==dict(event="shutdown",ok=True,fence_retired=True,session_renders=1),
             "native reader did not retire the observed fence")
        stats=focused.read(folder/"stats.json")
        need(stats.get("package_sha256")==digest and stats.get("fence_retired") is True
             and stats.get("frames_rendered")==stats.get("session_renders")==1 and
             (stats.get("width"),stats.get("height"))==(160,90) and
             guard.adapter_identity(stats,digest,None)==row["adapter"],"frame stats do not match the observed session")
    return run


def capture_hash(frame):
    need(frame.stat().st_size==160*90*16,"incomplete diagnostic capture length")
    return native.scan_capture(frame,extent=(160,90),linear_rgb=True)["sha256"]


def reader_command(reader, package, folder):
    return list(map(str,(reader,"--package",package,"--session","--allow-software-adapter",
                        "--software-adapter-only","--validation","--observe-native-failure",
                        "--width",160,"--height",90,"--stats-json",folder/"stats.json","--capture-dir",folder)))


def serial(arms, rows, deadline, observe, *, clock=time.monotonic):
    for arm in arms:
        start=clock()
        need(deadline-start>=60,"insufficient remaining time for a complete diagnostic arm")
        record=observe(arm,start+50,start+60)
        rows.append(record)
        retire=record["retirement"]
        need(all(retire.get(key) is True for key in ("reaped","stdout_eof","stderr_eof","pumps_joined")) and
             not retire["cleanup_faults"],"diagnostic stopped: prior arm retirement unconfirmed")


def produce(tmp_path):
    started=time.monotonic()
    context=focused.focused_context(proof.DRED_SELECTOR)
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"])==[proof.DRED_SELECTOR],
         "select the removal observer alone")
    need(native.git(ROOT,"rev-list","--parents","-n","1","HEAD").split()[1:]==[ORIGINAL_HEAD],
         "diagnostic must directly extend the failed attempt source")
    changed=set(native.git(ROOT,"diff","--name-only",ORIGINAL_HEAD,"HEAD").splitlines())
    need(changed==DISPOSABLE,"reader/compiler/product source differs from the failed attempt")
    out=ROOT/"build/pr-focused/evidence/nw45-relief-dred"
    out.mkdir(parents=True)
    rows=[]
    report=dict(status="stopped",identity=context,original_head=ORIGINAL_HEAD,original_reader=ORIGINAL_READER,
                requested_arms=list(ARMS),attempts=rows,role=ROLE)
    try:
        bound=proof.prepare_fixture(out,tmp_path,context,started)
        need(bound["runtime_headers"]==HEADERS and all(bound["tools"][name]["sha256"]==sha
             for name,sha in TOOL_SHA.items()),"shared header/compiler bytes changed")
        report["reader"]=bound["tools"]["reader"]["sha256"]
        programs=out/"programs"
        for arm,(size,digest,_) in PACKAGES.items():
            package=programs/arm/"scene.nwp"
            need(package.stat().st_size==size and native.digest(package)==digest,
                 f"regenerated package differs from original {arm}")
        reader=Path(bound["tools"]["reader"]["path"])
        custody=guard.Deadline(started+proof.SETUP+proof.PREPARE,"DRED input custody")
        guard.verify_tools(bound["tools"],custody)
        deadline=min(time.monotonic()+proof.CAPTURE,started+proof.TOTAL-proof.SEAL)
        def observation(arm,work_end,hard_end):
            _,digest,tick=PACKAGES[arm]
            package=programs/arm/"scene.nwp"
            folder=programs/arm/"capture"
            command=reader_command(reader,package,folder)
            focused.command_notice(f"START NW-45 DRED {arm} tick={tick}")
            result=observe_process(command,folder,work_end,hard_end,reader_exchange(folder,tick,digest))
            result.update(arm=arm,tick=tick,package_sha256=digest)
            frame=folder/f"tick_{tick}.rgba32f"
            if "frame_sha256" not in result and frame.exists():
                try:
                    result["frame_sha256"]=capture_hash(frame)
                    result["frame_unacknowledged"]=True
                except (OSError,ValueError) as exc:
                    result["frame_error"]=str(exc)
            focused.command_notice(f"END NW-45 DRED {arm} {result['outcome']} {result.get('error','')}")
            return result
        serial(ARMS,rows,deadline,observation)
        adapters=[row.get("adapter") for row in rows]
        report["same_adapter"]=all(a==adapters[0] for a in adapters) and adapters[0] is not None
        seal=guard.Deadline(min(time.monotonic()+proof.SEAL,started+proof.TOTAL),"DRED evidence sealing")
        guard.verify_tools(bound["tools"],seal)
        report["status"]="diagnostic-observed"
        guard.seal(out/"receipt.json",report,seal)
        focused.seal(out,ROLE,context,seal)
    except Exception as exc:
        report.update(status="stopped",error=str(exc))
        guard.save_failure(out/"receipt.json",report)
        raise
