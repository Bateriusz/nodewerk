"""Finite Bunt proof controls; synthetic protocol/receipts are not GPU evidence."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import struct
import subprocess
import sys
import time

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools/ci"),str(ROOT/"tools")]
import bunt_film_native as native
import nw03_compiler as compiler
import nw20_composition as composition


def wait_lines(stage="frame_wait",target=24):
    begin=(f"NW_NATIVE_FENCE_BEGIN=stage:{stage} target:{target} timeout_ms:360000 "
           "qpc:1 qpc_known:1 qpc_frequency:1000 frequency_known:1")
    returned=(f"NW_NATIVE_FENCE=stage:{stage} target:{target} exit:0 timeout_ms:360000 "
              "pre:23 pre_known:1 post:24 post_known:1 event_called:1 event_hr:0x00000000 "
              "wait_called:1 wait:0x00000000 wait_error:0 qpc_before:1 qpc_after:2 qpc_frequency:1000 reason:0x00000000")
    return begin,returned


def session_custody(folder,receipt,owner="fhd"):
    import bunt_raster_native as small
    session=receipt["sessions"][-1]
    path=folder/"commands.jsonl"
    return {"commands":path.read_bytes() if path.exists() else b"",
            "events":native.wait_observation.event_bytes(session["events"]),
            "roles":small.observation_roles() if owner=="small" else native.OBSERVATION_ROLES,
            "package_sha256":session["package_sha256"]}


def test_offline_wait_failure_custody_matches_stage_and_preserves_bounded_begin(tmp_path):
    observer=native.wait_observation
    begin,returned=wait_lines()
    path=tmp_path/"stderr.log"
    roles={"a":(30000,40000)};package_sha="0"*64
    events=[{"event":"ready","package_sha256":package_sha,"adapter_identity_queried":True}]
    journal=observer.CommandJournal(tmp_path/"commands.jsonl","a",package_sha,roles)
    journal.submit(30000,0)
    def observe():
        return observer.outer_expiry_record(path,"fhd_session",commands=journal.path,events=events,
                                            roles=roles,package_sha256=package_sha)
    def valid(record,raw,**sizes):
        return observer.valid_outer_expiry(record,raw,commands=journal.path.read_bytes(),
            events=observer.event_bytes(events),roles=roles,package_sha256=package_sha,**sizes)
    path.write_text(begin+"\n"+wait_lines("shutdown_wait")[1]+"\n")
    record=observe()
    assert record["begin"]==begin and record["returned"] is None
    assert record["wait_result"]=="unavailable" and "result unavailable" in record["message"]
    assert valid(record,path.read_bytes())
    bad=deepcopy(record);bad["returned"]=wait_lines("shutdown_wait")[1]
    assert not valid(bad,path.read_bytes())
    bad=deepcopy(record);bad["scope"]=[]
    assert not valid(bad,path.read_bytes())
    path.write_text(begin+"\n"+returned+"\n"+wait_lines(target=25)[0]+"\n"+"x"*20000+"\n")
    record=observe()
    assert record["begin"] is None and record["returned"] is None
    assert record["diagnostics_incomplete"]
    bounded,observed=observer.bounded_stderr(path,16*1024,record)
    assert len(bounded)==16*1024<observed and wait_lines(target=25)[0].encode() in bounded.splitlines()
    assert valid(record,bounded,stderr_size=observed)
    forged=deepcopy(record);forged["begin"]=wait_lines(target=25)[0]
    assert not valid(forged,bounded,stderr_size=observed)
    path.write_text(begin+"\n"+returned+"\n")
    record=observe()
    assert record["wait_result"]=="observed" and record["returned"]==returned
    assert valid(record,path.read_bytes())
    bad=deepcopy(record);bad["active_render"]=None
    assert not valid(bad,path.read_bytes())
    bad=deepcopy(record);bad["active_render"]["stderr_start"]=-1
    assert not valid(bad,path.read_bytes())
    journal.acknowledge(30000)
    events.append({"event":"rendered","ok":True,"tick":30000,"capture":True,"stats":True,"exit_code":0})
    empty=observe()
    assert empty["active_render"] is None and empty["wait_result"]=="unavailable"
    assert valid(empty,path.read_bytes())
    journal.submit(40000,path.stat().st_size)
    empty=observe()
    assert empty["active_render"]==journal.pending and empty["wait_result"]=="unavailable"
    assert empty["begin"] is None and empty["returned"] is None and valid(empty,path.read_bytes())
    with path.open("a") as stream:stream.write(begin.replace("qpc_known:1","qpc_known:0")+"\n")
    record=observe()
    assert record["begin"] is None and record["returned"] is None and record["diagnostics_incomplete"]
    assert valid(record,path.read_bytes())


@pytest.mark.parametrize("owner",["small","fhd"])
@pytest.mark.parametrize("mode",["never","late"])
def test_offline_deadline_keeps_begin_without_promoting_late_cleanup(tmp_path,monkeypatch,owner,mode):
    """Real pipe custody with a short controlled remainder; no GPU is simulated."""
    import bunt_raster_native as small
    module=small if owner=="small" else native
    begin,returned=wait_lines()
    script=tmp_path/"blocked_reader.py"
    script.write_text('''import hashlib,json,sys,time
from pathlib import Path
assert "--observe-native-failure" in sys.argv
assert sys.argv[sys.argv.index("--offline-frame-wait-ms")+1]=="360000"
package=Path(sys.argv[sys.argv.index("--package")+1])
ready=dict(event="ready",package_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
 adapter_identity_queried=True,adapter_vendor_id=1,adapter_device_id=1,adapter_subsystem_id=0,
 adapter_luid_low=1,adapter_luid_high=0,adapter_is_software=True,driver_version="protocol-only",windows_build_number=1)
print(json.dumps(ready),flush=True)
for line in sys.stdin:
 print(line.strip(),file=sys.stderr,flush=True)
 if line.startswith("render "):
  print(BEGIN_LINE,file=sys.stderr,flush=True)
  if MODE=="never":
   while True:time.sleep(10)
 elif line.strip()=="quit":
  print(RETURN_LINE,file=sys.stderr,flush=True)
  break
'''.replace("BEGIN_LINE",repr(begin)).replace("RETURN_LINE",repr(returned)).replace('MODE==',repr(mode)+'=='))
    package=tmp_path/"unit.txt";package.write_text("Protocol-only input; no package or native image")
    clock=[0.0]
    real_queue=module.queue.Queue
    class RemainingBudgetQueue(real_queue):
        def get(self,*args,**kwargs):
            value=super().get(*args,**kwargs)
            if isinstance(value,str) and json.loads(value).get("event")=="ready":
                # Models work already consumed under the SAME 360s budget.
                clock[0]=359.85
            return value
    monkeypatch.setattr(module.time,"monotonic",lambda:clock[0])
    monkeypatch.setattr(module.queue,"Queue",RemainingBudgetQueue)
    real_popen=subprocess.Popen
    processes=[]
    def launch(argv,**kwargs):
        process=real_popen([sys.executable,*argv],**kwargs)
        processes.append(process)
        wait=process.wait
        process.wait=lambda timeout=None:wait(timeout=min(timeout,.2) if timeout is not None else None)
        return process
    monkeypatch.setattr(module.subprocess,"Popen",launch)
    prior=9 if owner=="small" and mode=="late" else 0
    receipt={"sessions":[],"frames_submitted":prior,"frames_captured":prior}
    folder=tmp_path/"session"
    with pytest.raises(native.wait_observation.OuterDeadlineExpired) as failure:
        if owner=="small":
            small.capture_session(script,package,(40000,60000),folder,receipt,360,
                validation=True,offline_frame_wait_ms=360000,observe_native_failure=True,observation_role="replace-add")
        else:
            native._capture_session(script,package,(30000,40000),folder,receipt,
                lambda *args:pytest.fail("outer expiry cannot reach capture"),offline_frame_wait_ms=360000,
                observation_role="a")
    assert receipt["frames_submitted"]==prior+1 and receipt["frames_captured"]==prior
    lines=(folder/"stderr.log").read_text().splitlines()
    assert sum(line.startswith("render ") for line in lines)==1 and begin in lines
    observation=(receipt["outer_deadline"] if owner=="small" else receipt["failure_session"]["outer_deadline"])
    assert observation["scope"]==("small_native_phase" if owner=="small" else "fhd_session")
    assert observation["begin"]==begin and observation["returned"]==(returned if mode=="late" else None)
    assert observation["wait_result"]==("observed" if mode=="late" else "unavailable")
    assert observation["status"]=="outer_deadline_expired"
    assert observation["active_render"]=={"ordinal":1,"tick":40000 if owner=="small" else 30000,"stderr_start":0}
    assert native.wait_observation.valid_outer_expiry(observation,(folder/"stderr.log").read_bytes(),
                                                     **session_custody(folder,receipt,owner))
    observed_code=(receipt["sessions"][-1]["return_code"] if owner=="small" else
                   receipt["failure_session"]["return_code"])
    assert observed_code==processes[0].returncode
    assert observed_code==0 if mode=="late" else type(observed_code) is int and observed_code!=0
    if owner=="fhd":
        files,details=native._failure_diagnostics(tmp_path,failure.value,receipt)
        ident={"source":"1"*40}
        body={**native.base_receipt(ident),"outcome":"failed","ordinary":{},"reader":None,
              "direct":{"a":{"package_sha256":native.filehash(package)}},
              "stage":"capture stock sessions","failure":"OuterDeadlineExpired","diagnostics":details,
              "progress":{"frames_submitted":1,"frames_captured":0,"adapter":receipt["adapter"],
                          "session_ms":[receipt["sessions"][0]["elapsed_ms"]]},"first_pair":{},"first_mismatch":None}
        archive=tmp_path/native.PROOF_FILE
        native._archive(archive,body,files)
        monkeypatch.setattr(native,"require_trusted_helper",lambda *args:None)
        with pytest.raises(ValueError,match="selected Bunt native collection failed"):
            native.verify(ROOT,ident,{},archive,{},b"",{},tmp_path,None)
        bad=deepcopy(body);bad["diagnostics"]["outer_deadline"]["wait_result"]="completed"
        with pytest.raises(ValueError,match="invalid outer deadline observation"):
            native.check_failure(bad,files,{})
    # Expiry before a later launch never starts another process or resets the
    # shared native budget, even though its session would have its own inner wait.
    if owner=="small":
        clock[0]=360.0
        monkeypatch.setattr(module.subprocess,"Popen",lambda *args,**kwargs:pytest.fail("expired phase cannot launch another session"))
        with pytest.raises(native.wait_observation.OuterDeadlineExpired):
            small.capture_session(script,package,(40000,),tmp_path/"later",receipt,360,
                offline_frame_wait_ms=360000,observe_native_failure=True,observation_role="replace-add")
        assert receipt["outer_deadline"]["active_render"] is None


@pytest.mark.parametrize("owner",["small","fhd"])
@pytest.mark.parametrize("stall",["second_render","shutdown"])
def test_offline_expiry_does_not_borrow_previous_frame_wait(tmp_path,monkeypatch,owner,stall):
    """Real pipes: a completed first frame cannot describe the current blockage."""
    import bunt_raster_native as small
    module=small if owner=="small" else native
    begin,returned=wait_lines()
    first_tick,second_tick,third_tick=(0,23088,30000) if owner=="small" else (30000,40000,60000)
    script=tmp_path/"two_frame_reader.py"
    script.write_text('''import hashlib,json,struct,sys
from pathlib import Path
get=lambda flag:sys.argv[sys.argv.index(flag)+1]
package_sha=hashlib.sha256(Path(get("--package")).read_bytes()).hexdigest()
folder=Path(get("--capture-dir"));stats=Path(get("--stats-json"))
width,height=int(get("--width")),int(get("--height"))
adapter=dict(adapter_identity_queried=True,adapter_vendor_id=1,adapter_device_id=1,adapter_subsystem_id=0,
 adapter_luid_low=1,adapter_luid_high=0,adapter_is_software=True,driver_version="protocol-only",windows_build_number=1)
def emit(**row):print(json.dumps(row),flush=True)
emit(event="ready",package_sha256=package_sha,**adapter)
quits=0
for command in sys.stdin:
 command=command.strip()
 print("CONTROL "+command,file=sys.stderr,flush=True)
 if command=="render FIRST_TICK":
  print(BEGIN_LINE,file=sys.stderr,flush=True);print(RETURN_LINE,file=sys.stderr,flush=True)
  stats.write_text(json.dumps(dict(**adapter,fence_retired=True,width=width,height=height,session_renders=1,
   package_sha256=package_sha,offline_frame_wait_ms=360000,post_initialization_allocation_violation=False)))
  if width==64:(folder/"tick_FIRST_TICK.rgba32f").write_bytes(struct.pack("<4f",.5,.5,.5,1.)*width*height)
  emit(event="rendered",ok=True,tick=FIRST_TICK,capture=True,stats=True,exit_code=0)
 elif command=="quit":
  quits+=1
  if STALL!="shutdown" or quits==2:break
'''.replace("BEGIN_LINE",repr(begin)).replace("RETURN_LINE",repr(returned)).replace('STALL!=',repr(stall)+'!=')
    .replace("FIRST_TICK",str(first_tick)))
    package=tmp_path/"unit.txt";package.write_text("Protocol-only input; no native image")
    clock=[0.0]
    real_queue=module.queue.Queue
    class RemainingBudgetQueue(real_queue):
        def get(self,*args,**kwargs):
            value=super().get(*args,**kwargs)
            if isinstance(value,str) and json.loads(value).get("event")=="ready":clock[0]=359.85
            return value
    monkeypatch.setattr(module.time,"monotonic",lambda:clock[0])
    monkeypatch.setattr(module.queue,"Queue",RemainingBudgetQueue)
    real_popen=subprocess.Popen
    processes=[]
    def launch(argv,**kwargs):
        process=real_popen([sys.executable,*argv],**kwargs);processes.append(process);return process
    monkeypatch.setattr(module.subprocess,"Popen",launch)
    receipt={"sessions":[],"frames_submitted":0,"frames_captured":0}
    folder=tmp_path/"session"
    ticks=(first_tick,second_tick,third_tick) if stall=="second_render" else (first_tick,)
    with pytest.raises(native.wait_observation.OuterDeadlineExpired):
        if owner=="small":
            small.capture_session(script,package,ticks,folder,receipt,360,
                validation=True,offline_frame_wait_ms=360000,observe_native_failure=True,observation_role="source")
        else:
            native._capture_session(script,package,ticks,folder,receipt,lambda *args:{"unit_only":True},
                offline_frame_wait_ms=360000,observation_role="a")
    assert receipt["frames_submitted"]==(2 if stall=="second_render" else 1)
    assert receipt["frames_captured"]==1
    raw=(folder/"stderr.log").read_bytes();lines=raw.decode().splitlines()
    assert begin in lines and returned in lines and f"CONTROL render {third_tick}" not in lines
    observation=(receipt["outer_deadline"] if owner=="small" else receipt["failure_session"]["outer_deadline"])
    assert observation["wait_result"]=="unavailable" and observation["begin"] is None and observation["returned"] is None
    if stall=="second_render":
        cursor=observation["active_render"]
        assert cursor["ordinal"]==2 and cursor["tick"]==second_tick and cursor["stderr_start"]>raw.index(returned.encode())
        assert f"CONTROL render {second_tick}".encode() in raw[cursor["stderr_start"]:]
    else:assert observation["active_render"] is None
    assert native.wait_observation.valid_outer_expiry(observation,raw,**session_custody(folder,receipt,owner))
    observed_code=(receipt["sessions"][-1]["return_code"] if owner=="small" else
                   receipt["failure_session"]["return_code"])
    assert observed_code==processes[0].returncode==0


def test_shared_capture_default_preserves_argv_and_statistics(tmp_path,monkeypatch):
    """The omitted option is Theta's existing shared-helper consumer contract."""
    script=tmp_path/"default_reader.py"
    script.write_text('''import hashlib,json,sys
from pathlib import Path
offline=(int(sys.argv[sys.argv.index("--offline-frame-wait-ms")+1])
         if "--offline-frame-wait-ms" in sys.argv else None)
assert offline is None or offline==360000
package=Path(sys.argv[sys.argv.index("--package")+1])
stats=Path(sys.argv[sys.argv.index("--stats-json")+1])
adapter=dict(adapter_identity_queried=True,adapter_vendor_id=1,adapter_device_id=1,adapter_subsystem_id=0,
 adapter_luid_low=1,adapter_luid_high=0,adapter_is_software=True,driver_version="protocol-only",windows_build_number=1)
sha=hashlib.sha256(package.read_bytes()).hexdigest()
print(json.dumps(dict(event="ready",package_sha256=sha,**adapter)),flush=True)
for line in sys.stdin:
 if line.startswith("render "):
  observed=dict(**adapter,fence_retired=True,package_sha256=sha,session_renders=1,
   width=1920,height=1080,post_initialization_allocation_violation=False)
  if offline is not None and package.read_text()!="omit-observed":observed["offline_frame_wait_ms"]=offline
  stats.write_text(json.dumps(observed))
  print(json.dumps(dict(event="rendered",ok=True,tick=int(line.split()[1]),capture=True,stats=True,exit_code=0)),flush=True)
 elif line.strip()=="quit":
  print(json.dumps(dict(event="shutdown",ok=True,fence_retired=True,session_renders=1)),flush=True)
  break
''')
    package=tmp_path/"unit.txt";package.write_text("protocol only")
    real_popen=subprocess.Popen
    monkeypatch.setattr(native.subprocess,"Popen",lambda argv,**kw:real_popen([sys.executable,*argv],**kw))
    receipt={"sessions":[],"frames_submitted":0,"frames_captured":0}
    result=native._capture_session(script,package,(30000,),tmp_path/"capture",receipt,lambda *args:{"unit_only":True})
    assert "offline_frame_wait_ms" not in result["stats"] and "outer_deadline" not in result
    assert "failure_session" not in receipt
    assert not (tmp_path/"capture/commands.jsonl").exists()
    import theta_film_native as theta
    failed=tmp_path/"theta-failure"
    stopped={"sessions":[],"frames_submitted":0,"frames_captured":0}
    def fail_frame(*args):
        raise ValueError("unit frame failure")
    with pytest.raises(ValueError,match="unit frame failure"):
        native._capture_session(script,package,(30000,),failed,stopped,fail_frame,frame_limit=10)
    session=stopped["failure_session"]
    assert "commands" not in session and not list(failed.rglob("commands.jsonl"))
    journal=failed/"commands.jsonl";journal.write_text("unexpected Bunt journal")
    session["commands"]=journal
    files,details=native._failure_diagnostics(failed,ValueError("test"),stopped,proof_role=theta.ROLE)
    assert "outer_deadline" not in details and "commands" not in details["files"]
    legacy={**native.base_receipt({},theta.ROLE),"outcome":"failed","ordinary":{},"reader":None,
            "direct":{},"stage":"capture stock sessions","failure":"ValueError","diagnostics":details,
            "progress":{"frames_submitted":1,"frames_captured":0,"adapter":None,"session_ms":[]},
            "first_pair":{},"first_mismatch":None}
    native.check_failure(legacy,files,{},proof_role=theta.ROLE,frame_limit=10,session_limit=3)
    replace_diagnostic(legacy,files,"commands",journal.read_bytes())
    with pytest.raises(ValueError,match="malformed Bunt failure diagnostics"):
        native.check_failure(legacy,files,{},proof_role=theta.ROLE,frame_limit=10,session_limit=3)
    receipt={"sessions":[],"frames_submitted":0,"frames_captured":0}
    result=native._capture_session(script,package,(30000,),tmp_path/"explicit",receipt,
        lambda *args:{"unit_only":True},offline_frame_wait_ms=360000,observation_role="a")
    assert result["stats"]["offline_frame_wait_ms"]==360000
    package.write_text("omit-observed")
    receipt={"sessions":[],"frames_submitted":0,"frames_captured":0}
    with pytest.raises(ValueError,match="readback statistics"):
        native._capture_session(script,package,(30000,40000),tmp_path/"missing-stat",receipt,
            lambda *args:pytest.fail("unchecked effective policy cannot reach comparison"),offline_frame_wait_ms=360000,
            observation_role="a")
    assert receipt["frames_submitted"]==1 and receipt["frames_captured"]==0


def journal_failure_envelope(tmp_path,*,current_return=False,padding=False):
    """Protocol-only raw diagnostic fixture; no executable or GPU claim."""
    observer=native.wait_observation
    previous_begin,previous_return=wait_lines(target=24)
    current_begin,current_returned=wait_lines(target=25)
    previous=(previous_begin+"\n"+previous_return+"\n").encode()
    raw=previous+b"CONTROL render 40000\n"
    if current_return:
        raw+=(current_begin+"\n").encode()
        if padding:raw+=b"unrelated diagnostic context\n"*1000
        raw+=(current_returned+"\n").encode()
    stderr=tmp_path/"stderr.log";stderr.write_bytes(raw)
    package_sha="0"*64
    events=[{"event":"ready","package_sha256":package_sha,"adapter_identity_queried":True},
            {"event":"rendered","ok":True,"tick":30000,"capture":True,"stats":True,"exit_code":0}]
    journal=observer.CommandJournal(tmp_path/"commands.jsonl","a",package_sha,native.OBSERVATION_ROLES)
    journal.submit(30000,0);journal.acknowledge(30000);journal.submit(40000,len(previous));journal.quit("cleanup")
    observation=observer.outer_expiry_record(stderr,"fhd_session",commands=journal.path,events=events,
        roles=native.OBSERVATION_ROLES,package_sha256=package_sha)
    capture={"failure_session":{"package_sha256":package_sha,"return_code":0,"events":events,
        "stderr":stderr,"stats":tmp_path/"missing-stats.json","commands":journal.path,"outer_deadline":observation}}
    files,diagnostics=native._failure_diagnostics(tmp_path,observer.OuterDeadlineExpired(),capture)
    body={**native.base_receipt({"source":"1"*40}),"outcome":"failed","ordinary":{},"reader":None,
          "direct":{"a":{"package_sha256":package_sha}},"stage":"capture stock sessions",
          "failure":"OuterDeadlineExpired","diagnostics":diagnostics,
          "progress":{"frames_submitted":2,"frames_captured":1,"adapter":None,"session_ms":[360005]},
          "first_pair":{},"first_mismatch":None}
    native.check_failure(body,files,{})
    return body,files,(previous_begin,previous_return),(current_begin,current_returned)


def replace_diagnostic(body,files,role,raw,*,observed_bytes=None):
    files[native.DIAGNOSTIC_FILES[role][0]]=raw
    body["diagnostics"]["files"][role]={"bytes":len(raw),"sha256":native.sha(raw),
        "observed_bytes":len(raw) if observed_bytes is None else observed_bytes}


def recompute_failure_observation(body,files):
    diagnostics=body["diagnostics"]
    raw={role:files[native.DIAGNOSTIC_FILES[role][0]] for role in ("stderr","commands","events")}
    sizes={role+"_size":diagnostics["files"][role]["observed_bytes"] for role in raw}
    diagnostics["outer_deadline"]=native.wait_observation.replay_outer_expiry("fhd_session",**raw,**sizes,
        roles=native.OBSERVATION_ROLES,package_sha256=diagnostics["session"]["package_sha256"])


def test_failed_envelope_replays_journal_and_rejects_receipt_forgery(tmp_path):
    body,files,previous,current=journal_failure_envelope(tmp_path)
    outer=body["diagnostics"]["outer_deadline"]
    assert outer["active_render"]["ordinal"]==2 and outer["active_render"]["tick"]==40000
    assert outer["begin"] is None and outer["returned"] is None and outer["wait_result"]=="unavailable"
    original_stderr_sha=body["diagnostics"]["files"]["stderr"]["sha256"]
    for field,value in (("tick",30000),("ordinal",1),("stderr_start",0),("stderr_start",10**9)):
        changed=deepcopy(body);changed["diagnostics"]["outer_deadline"]["active_render"][field]=value
        with pytest.raises(ValueError,match="invalid outer deadline observation"):native.check_failure(changed,files,{})
    for changes in ({"begin":previous[0]},{"returned":previous[1]},
                    {"begin":previous[0],"returned":previous[1],"wait_result":"observed",
                     "message":"outer deadline expired; wait return observed"}):
        changed=deepcopy(body);changed["diagnostics"]["outer_deadline"].update(changes)
        assert changed["diagnostics"]["files"]["stderr"]["sha256"]==original_stderr_sha
        with pytest.raises(ValueError,match="invalid outer deadline observation"):native.check_failure(changed,files,{})
    # Mutations keep diagnostic byte hashes consistent to reach semantic replay.
    # Archive/run authenticity remains the outer custody boundary.
    baseline=[json.loads(line) for line in files["failure/commands.jsonl"].splitlines()]
    mutations={
        "skipped ordinal":lambda r:r[3].update(ordinal=3),
        "unexpected tick":lambda r:r[3].update(tick=60000),
        "out of range offset":lambda r:r[3].update(stderr_start=10**9),
        "regressing offset":lambda r:(r[1].update(stderr_start=10),r[3].update(stderr_start=0)),
        "mismatched ack":lambda r:r[2].update(tick=40000),
        "overlapping submit":lambda r:r.insert(2,deepcopy(r[3])),
        "duplicate ack":lambda r:r.insert(3,deepcopy(r[2])),
        "ack absent from stdout":lambda r:r.insert(4,{"event":"ack","ordinal":2,"tick":40000}),
        "unknown role":lambda r:r[0].update(role="unlisted"),
        "wrong role sequence":lambda r:r[0].update(role="b"),
        "wrong package":lambda r:r[0].update(package_sha256="2"*64),
        "submit after cleanup":lambda r:r.extend([{"event":"submit","ordinal":3,"tick":60000,"stderr_start":500}]),
    }
    for name,change in mutations.items():
        rows=deepcopy(baseline);change(rows)
        raw=b"".join((json.dumps(row,separators=(",",":"))+"\n").encode() for row in rows)
        changed,changed_files=deepcopy(body),dict(files);replace_diagnostic(changed,changed_files,"commands",raw)
        try:native.check_failure(changed,changed_files,{})
        except ValueError:pass
        else:pytest.fail("accepted malformed command custody: "+name)
    for alteration in ("missing ack","wrong tick","wrong package"):
        events=json.loads(files["failure/events.json"])
        if alteration=="missing ack":events.pop()
        elif alteration=="wrong tick":events[-1]["tick"]=40000
        else:events[0]["package_sha256"]="3"*64
        changed,changed_files=deepcopy(body),dict(files)
        replace_diagnostic(changed,changed_files,"events",native.wait_observation.event_bytes(events))
        with pytest.raises(ValueError,match="invalid outer deadline observation"):native.check_failure(changed,changed_files,{})
    # A genuine return from the second command is independently accepted as an
    # observation while the envelope remains failed and captures stay at one.
    later=tmp_path/"later";later.mkdir()
    genuine,genuine_files,_,current=journal_failure_envelope(later,current_return=True)
    assert genuine["diagnostics"]["outer_deadline"]["returned"]==current[1]
    assert genuine["diagnostics"]["outer_deadline"]["wait_result"]=="observed"
    assert genuine["outcome"]=="failed" and genuine["progress"]["frames_captured"]==1
    forged=deepcopy(genuine)
    forged["diagnostics"]["outer_deadline"].update(begin=previous[0],returned=previous[1])
    with pytest.raises(ValueError,match="invalid outer deadline observation"):native.check_failure(forged,genuine_files,{})


def test_failed_envelope_cannot_promote_truncated_or_reconstructed_context(tmp_path):
    body,files,_,current=journal_failure_envelope(tmp_path,current_return=True,padding=True)
    outer=body["diagnostics"]["outer_deadline"]
    assert outer["wait_result"]=="unavailable" and outer["diagnostics_incomplete"]
    assert outer["active_render"]["tick"]==40000 and outer["begin"] is None and outer["returned"] is None
    assert current[0].encode() in files["failure/stderr.log"].splitlines()
    assert current[1].encode() in files["failure/stderr.log"].splitlines()
    assert native.wait_observation.TRUNCATED in files["failure/stderr.log"]
    for falsify_length in (False,True):
        changed=deepcopy(body)
        if falsify_length:changed["diagnostics"]["files"]["stderr"]["observed_bytes"]=len(files["failure/stderr.log"])
        changed["diagnostics"]["outer_deadline"].update(begin=current[0],returned=current[1],wait_result="observed",
            diagnostics_incomplete=False,message="outer deadline expired; wait return observed")
        with pytest.raises(ValueError,match="invalid outer deadline observation"):native.check_failure(changed,files,{})
    for role in ("commands","events"):
        changed,changed_files=deepcopy(body),dict(files)
        original=changed_files[native.DIAGNOSTIC_FILES[role][0]]
        replace_diagnostic(changed,changed_files,role,original[:17],observed_bytes=len(original))
        recompute_failure_observation(changed,changed_files)
        unknown=changed["diagnostics"]["outer_deadline"]
        assert unknown["active_render"] is None and unknown["wait_result"]=="unavailable" and unknown["diagnostics_incomplete"]
        native.check_failure(changed,changed_files,{})
        unknown["active_render"]=outer["active_render"]
        with pytest.raises(ValueError,match="invalid outer deadline observation"):native.check_failure(changed,changed_files,{})
    # A partial final line is not a complete native suffix even when its byte
    # count is honestly declared, and genuine preceding lines remain context.
    short=tmp_path/"partial";short.mkdir()
    partial,partial_files,_,_=journal_failure_envelope(short,current_return=True)
    raw=partial_files["failure/stderr.log"]+b"NW_NATIVE_FENCE_BEGIN=stage:frame_wait"
    replace_diagnostic(partial,partial_files,"stderr",raw)
    recompute_failure_observation(partial,partial_files)
    assert partial["diagnostics"]["outer_deadline"]["begin"] is None
    assert partial["diagnostics"]["outer_deadline"]["wait_result"]=="unavailable"
    native.check_failure(partial,partial_files,{})


def test_command_journal_is_bounded_and_rejects_invalid_transitions(tmp_path):
    observer=native.wait_observation
    ticks=tuple(range(2**64-10,2**64))
    journal=observer.CommandJournal(tmp_path/"commands.jsonl","maximum-width-test","0"*64,{"maximum-width-test":ticks})
    for tick in ticks:
        journal.submit(tick,2**64-1)
        with pytest.raises(ValueError,match="invalid render submission"):journal.submit(tick,2**64-1)
        journal.acknowledge(tick)
    journal.quit("normal");journal.quit("cleanup")
    raw=journal.path.read_bytes()
    assert len(raw)<observer.COMMAND_BYTES and len(raw.splitlines())==23
    assert max(map(len,raw.splitlines(keepends=True)))<=observer.COMMAND_LINE
    with pytest.raises(ValueError,match="invalid quit ordering"):journal.quit("cleanup")
    with pytest.raises(ValueError,match="invalid render submission"):journal.submit(ticks[-1],2**64-1)


def test_bunt_finite_comparison_owns_actual_sources_and_two_declared_edits():
    film=composition.read(compiler.load_graph(ROOT/"fixtures/release-samples/candytron-bunt-mixed/candytron-bunt-mixed.nwgraph"))
    actual=(ROOT/"samples/candytron-opening/bunt.nwgraph").read_bytes()
    stock=(ROOT/"fixtures/release-samples/joint-material-layers/stock.nwgraph").read_bytes()
    native.check_sources(film,actual,stock)
    clips=list(film.clips);clips[3]=replace(clips[3],local_start=0)
    with pytest.raises(ValueError,match="source clock"):
        native.check_sources(replace(film,clips=tuple(clips)),actual,stock)
    clips=list(film.clips);clips[2]=replace(clips[2],graph=clips[0].graph)
    with pytest.raises(ValueError,match="declared box scale"):
        native.check_sources(replace(film,clips=tuple(clips)),actual,stock)
    with pytest.raises(ValueError,match="unchanged SDF"):
        native.check_sources(film,actual,stock+b"\n")
    assert dict(zip(native.MIXED,native.MAPPING,strict=True))[206542]==("a",60000)
    assert native.NATIVE_FRAME_COUNT==sum(map(len,native.DIRECT.values()))+len(native.MIXED)==19


@pytest.mark.parametrize("version",["1.8.2407.7","1.8.2407.12"])
def test_bunt_direct_stock_replay_matches_ordinary_graph_derived_export(tmp_path,monkeypatch,version):
    import nw05_export as export
    import nw05_optimizer as optimizer
    import nwp_package as nwp
    from test_nw03_package_contract import make_dxil_container
    source=ROOT/"fixtures/release-samples/joint-material-layers/stock.nwgraph"
    document=compiler.load_graph(source);optimized=optimizer.optimize_graph(document)
    monkeypatch.setattr(compiler,"resolve_dxc",lambda _:Path(__file__))
    monkeypatch.setattr(compiler,"query_dxc_version",lambda _:version)
    monkeypatch.setattr(compiler,"compile_generated_shader",lambda *a,**kw:{
        "blob":make_dxil_container(),"measured_dxc_version":version})
    # Execute the ordinary standalone package route, including its post-compiler
    # graph packing. The DXIL is explicitly structural, never native evidence.
    raw,model,_=export._compile_profile_package(optimized,tmp_path/"stock.nwp",
        profile_id=nwp.COMMON_PROFILE_ID,requirements_digest=nwp.COMMON_REQUIREMENTS_DIGEST,
        generation_modes=export._generation_mode_map(optimized,export.ExportSettings(byte_ceiling=None)),
        dxc_executable=None,optimization="O2",cache_dir=None,allow_unpinned_dxc=False,allow_test_payloads=True)
    assert model.resources[0].size_bytes==256
    assert any(p.name=="nw05.panel.half_extents" for p in model.parameters)
    image=export.embed_package(b"structural PE envelope only",raw,b"{}")
    replay=native.direct_program(source,image,allow_dev=True)
    assert replay["package_sha256"]==native.sha(raw) and len(replay["shaders"])==3
    wrong=replace(model,parameters=[p for p in model.parameters if p.name!="nw05.panel.half_extents"])
    with pytest.raises(ValueError,match="ordinary lowering"):
        native.direct_program(source,export.embed_package(b"structural",nwp.encode_package(wrong),b"{}"),allow_dev=True)
    unlisted=replace(model.capability,toolchain_dxc_version="1.8.2407.99",toolchain_identity="dxc:1.8.2407.99")
    unlisted=replace(unlisted,profile_fingerprint=unlisted.computed_profile_fingerprint())
    wrong=replace(model,capability=unlisted)
    with pytest.raises(ValueError,match="genuine pinned Windows DXIL"):
        native.direct_program(source,export.embed_package(b"structural",nwp.encode_package(wrong),b"{}"),allow_dev=True)


def test_bunt_stream_compares_all_bytes_and_rejects_nonfinite_pixels(tmp_path):
    width,height=257,256
    pixel=struct.pack("<4f",.25,.5,.75,1)
    raw=pixel*(width*height)
    direct=tmp_path/"direct.rgba32f";actual=tmp_path/"actual.rgba32f"
    direct.write_bytes(raw);actual.write_bytes(raw)
    result=native.scan_frame(actual,baseline=direct,width=width,height=height)
    assert result=={"bytes":len(raw),"sha256":native.sha(raw),"finite_opaque_pixels":width*height,
                    "nonblack_pixels":width*height}
    changed=bytearray(raw);changed[65536*16+3]^=1;actual.write_bytes(changed)
    with pytest.raises(native.FrameMismatch) as failure:
        native.scan_frame(actual,baseline=direct,width=width,height=height)
    assert failure.value.offset==65536*16+3
    for offset,word in ((23*16,0x7f800000),(65536*16+4,0x7fc00000),(65537*16+12,0x3f7fffff)):
        changed=bytearray(raw);struct.pack_into("<I",changed,offset,word);actual.write_bytes(changed)
        with pytest.raises(ValueError,match="nonfinite or transparent"):
            native.scan_frame(actual,width=width,height=height)
    actual.write_bytes(raw[:-1])
    with pytest.raises(ValueError,match="extent"):
        native.scan_frame(actual,width=width,height=height)


def test_bunt_derived_still_has_declared_conversion_and_checked_png(tmp_path,monkeypatch):
    monkeypatch.setattr(native,"WIDTH",2);monkeypatch.setattr(native,"HEIGHT",1)
    raw=tmp_path/"frame.rgba32f";png=tmp_path/"frame.png"
    raw.write_bytes(struct.pack("<8f",0,.5,1,1,-1,2,.25,1))
    record=native.derive_png(raw,png,2,1)
    image=png.read_bytes();native.check_png(image)
    assert record["sha256"]==native.sha(image) and record["bytes"]==len(image)
    changed=bytearray(image);changed[-5]^=1
    with pytest.raises(ValueError,match="CRC"):
        native.check_png(changed)
    with pytest.raises(ValueError,match="end"):
        native.check_png(image+b"extra")


def capture_receipt():
    """Sentinel hashes model receipt relations only, never actual readbacks."""
    adapter=dict(adapter_vendor_id=0x1414,adapter_device_id=0x8c,adapter_subsystem_id=0,
                 adapter_luid_low=1,adapter_luid_high=-1,adapter_is_software=True,
                 driver_version="protocol-test-only",windows_build_number=1)
    hashes={role:native.sha(role.encode()) for role in (*native.DIRECT,"mixed")}
    reader=native.sha(b"reader-protocol-unit")
    direct={(role,tick):native.sha(f"sentinel/{role}/{tick}".encode()) for role,ticks in native.DIRECT.items() for tick in ticks}
    mapped=dict(zip(native.MIXED,native.MAPPING,strict=True))
    sessions=[];captures={}
    for role,ticks in (*native.DIRECT.items(),("mixed",native.MIXED)):
        events=[dict(event="ready",adapter_identity_queried=True,package_sha256=hashes[role],**adapter)]
        events += [dict(event="rendered",ok=True,tick=t,capture=True,stats=True,exit_code=0) for t in ticks]
        events += [dict(event="shutdown",ok=True,fence_retired=True,session_renders=len(ticks))]
        rows=[]
        for tick in ticks:
            child,local=mapped[tick] if role=="mixed" else (role,tick)
            row=dict(tick=tick,bytes=native.FRAME_BYTES,sha256=direct[child,local],
                     finite_opaque_pixels=native.WIDTH*native.HEIGHT,nonblack_pixels=0 if (child,local)==("a",174541) else 1)
            rows.append(row);captures[role,tick]=row
        stats={**adapter,"adapter_identity_queried":True,"fence_retired":True,"package_sha256":hashes[role],
               "session_renders":len(ticks),"width":native.WIDTH,"height":native.HEIGHT,
               "offline_frame_wait_ms":native.OFFLINE_FRAME_WAIT_MS}
        sessions.append(dict(events=events,captures=rows,stats=stats,package_sha256=hashes[role],elapsed_ms=100))
    eligibility={**captures["a",30000],"package_sha256":hashes["a"],"reader_sha256":reader,
                 "checked_before_next_render":True,"elapsed_ms":50,"stats":{**sessions[0]["stats"],"session_renders":1}}
    body=dict(sessions=sessions,adapter=adapter,frames_submitted=19,frames_captured=19,eligibility=eligibility,
              capture_bytes_total=19*native.FRAME_BYTES,raw_scratch_bound_bytes=native.MAX_RAW_BYTES,
              comparisons=[dict(tick=t,direct=list(mapped[t]),bytes_compared=native.FRAME_BYTES,equal=True,
                                sha256=direct[mapped[t]]) for t in native.MIXED],
              stills={str(t):dict(bytes=70,sha256=native.sha(str(t).encode()),
                                 conversion="RGBA32F RGB clamped to [0,1], rounded to RGB8; lossless PNG") for t in native.STILLS})
    return body,hashes,reader


def test_bunt_receipt_requires_complete_local_clock_controls_and_first_frame():
    body,hashes,reader=capture_receipt()
    result=native.check_capture(body,hashes,reader)
    assert result["frames"]==19 and result["direct_linked_comparisons"]==10
    mutations=(
        lambda b:b["eligibility"].update(checked_before_next_render=False),
        lambda b:b["eligibility"].update(reader_sha256="0"*64),
        lambda b:b.update(frames_captured=18),
        lambda b:b["comparisons"][-2].update(direct=["a",206542]),
        lambda b:b["sessions"][-1]["captures"][-2].update(sha256="0"*64),
        lambda b:b["sessions"][0]["events"][-1].update(fence_retired=False),
        lambda b:b["sessions"][1]["captures"][0].update(sha256=b["sessions"][0]["captures"][1]["sha256"]),
        lambda b:b["stills"].pop("60000"),
        lambda b:b["sessions"][0]["stats"].pop("offline_frame_wait_ms"),
        lambda b:b["sessions"][0]["stats"].update(offline_frame_wait_ms=5000),
        lambda b:b["eligibility"]["stats"].update(offline_frame_wait_ms=5000),
    )
    for change in mutations:
        wrong=deepcopy(body);change(wrong)
        with pytest.raises(ValueError):native.check_capture(wrong,hashes,reader)


def test_bunt_native_failure_stops_before_requesting_the_second_frame(tmp_path,monkeypatch):
    reader=tmp_path/"protocol_only.py"
    reader.write_text('''import hashlib,json,sys
from pathlib import Path
assert "--observe-native-failure" in sys.argv
package=Path(sys.argv[sys.argv.index("--package")+1])
stats=Path(sys.argv[sys.argv.index("--stats-json")+1])
print(json.dumps(dict(event="ready",package_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
 adapter_identity_queried=True,adapter_vendor_id=1,adapter_device_id=1,adapter_subsystem_id=0,
 adapter_luid_low=1,adapter_luid_high=0,adapter_is_software=True,driver_version="unit-test-only",windows_build_number=1)),flush=True)
for line in sys.stdin:
 print(line.strip(),file=sys.stderr,flush=True)
 if line.startswith("render "):
  stats.write_text(json.dumps(dict(fence_retired=False,session_renders=1,width=1920,height=1080,
   frame_instructions=["frame.draw_indexed_instanced_indirect"],runtime_cpu_submit_ms=5001.25)))
  print('NW_PLAYER_DIAGNOSTICS=[{"code":"ExecutionFenceTimeout","stage":"renderAtTick","message":"protocol simulation only"}]',file=sys.stderr,flush=True)
  print(json.dumps(dict(event="render-failed",ok=False,tick=int(line.split()[1]),exit_code=50,device_removed=False)),flush=True)
 elif line.strip()=="quit":
  print("NW_NATIVE_FENCE=stage:shutdown_wait target:1 exit:0 post:1 unit_only:1",file=sys.stderr,flush=True)
  break
''')
    package=tmp_path/"protocol_only.txt";package.write_text("Not a native package")
    real_popen=subprocess.Popen
    monkeypatch.setattr(native.subprocess,"Popen",lambda argv,**kw:real_popen([sys.executable,*argv],**kw))
    receipt={"sessions":[],"frames_submitted":0,"frames_captured":0}
    folder=tmp_path/"capture"
    with pytest.raises(ValueError,match="native render/readback failed") as failure:
        native._capture_session(reader,package,native.DIRECT["a"],folder,receipt,
                                lambda *a:pytest.fail("a failed frame cannot reach comparison"))
    assert receipt["frames_submitted"]==1 and receipt["frames_captured"]==0
    stderr=(folder/"stderr.log").read_text().splitlines()
    assert stderr[0]=="render 30000" and stderr[-2]=="quit" and len(stderr)==4
    assert stderr[-1].startswith("NW_NATIVE_FENCE=stage:shutdown_wait ")
    files,diagnostics=native._failure_diagnostics(tmp_path,failure.value,receipt)
    assert diagnostics["session"]=={"package_sha256":native.filehash(package),"return_code":0}
    assert "native render/readback failed" in diagnostics["message"]
    assert json.loads(files["failure/events.json"])[-1]=={
        "event":"render-failed","ok":False,"tick":30000,"exit_code":50,"device_removed":False}
    assert json.loads(files["failure/stats.json"])["fence_retired"] is False
    assert b'"code":"ExecutionFenceTimeout"' in files["failure/stderr.log"]
    assert b"NW_NATIVE_FENCE=stage:shutdown_wait target:1 exit:0 post:1 unit_only:1" in files["failure/stderr.log"]
    # This subprocess models the failure protocol only. Its exact observations
    # must survive archive delivery after the producer's temporary files vanish.
    body={**native.base_receipt({}),"outcome":"failed","ordinary":{},"reader":None,"direct":None,
          "stage":"capture stock sessions","failure":"ValueError","diagnostics":diagnostics,
          "progress":{"frames_submitted":1,"frames_captured":0,"adapter":receipt["adapter"],
                      "session_ms":[receipt["sessions"][0]["elapsed_ms"]]},
          "first_pair":{},"first_mismatch":None}
    archive=tmp_path/native.PROOF_FILE
    native._archive(archive,body,files)
    import shutil
    shutil.rmtree(folder)
    delivered,observations=native.read_proof(archive)
    native.check_failure(delivered,observations,{})
    assert observations==files
    changed={**observations,"failure/stats.json":b'{"fence_retired":true}'}
    with pytest.raises(ValueError,match="diagnostic bytes differ"):
        native.check_failure(delivered,changed,{})


def test_bunt_failed_envelope_remains_failed_and_rejects_stale_attempt(tmp_path,monkeypatch):
    ident={"source":"1"*40,"source_tree":"2"*40,"qualified_merge":"3"*40,"qualified_tree":"4"*40,
           "plan":"5"*64,"run":"42","attempt":"2"}
    body={**native.base_receipt(ident),"outcome":"failed","ordinary":None,"reader":None,"direct":None,
          "stage":"freeze ordinary ZIP","failure":"ValueError",
          "diagnostics":native._failure_diagnostics(tmp_path,ValueError("ordinary source failure"),{})[1],
          "progress":{"frames_submitted":0,"frames_captured":0,"adapter":None,"session_ms":[]},
          "first_pair":{},"first_mismatch":None}
    monkeypatch.setattr(native,"require_trusted_helper",lambda *args:None)
    archive=tmp_path/native.PROOF_FILE
    native._archive(archive,body,{})
    with pytest.raises(ValueError,match="selected Bunt native collection failed"):
        native.verify(ROOT,ident,{},archive,{},b"",tmp_path,tmp_path,None)
    with pytest.raises(ValueError,match="run identity differs"):
        native.verify(ROOT,{**ident,"attempt":"3"},{},archive,{},b"",tmp_path,tmp_path,None)
    with pytest.raises(ValueError,match="missing selected Bunt native proof"):
        native.read_proof(tmp_path/"missing.zip")
    # Oversized failures remain bounded, explicitly partial observations; they
    # cannot consume the receipt or raw-frame budget or become passing proof.
    errors=tmp_path/"errors.log"
    limit=native.DIAGNOSTIC_FILES["stderr"][1]
    errors.write_bytes(b"first native diagnostic\n"+b"x"*limit)
    capture={"failure_session":{"package_sha256":"a"*64,"return_code":50,"events":[],
                                "stats":tmp_path/"missing-stats.json","stderr":errors}}
    files,diagnostics=native._failure_diagnostics(tmp_path,ValueError(str(tmp_path)+"/native "+"x"*8192),capture)
    assert str(tmp_path) not in diagnostics["message"] and diagnostics["message_truncated"]
    assert len(diagnostics["message"].encode())==native.FAILURE_MESSAGE_BYTES
    assert len(files["failure/stderr.log"])==limit
    assert diagnostics["files"]["stderr"]["observed_bytes"]==errors.stat().st_size>limit
    bounded={**body,"diagnostics":diagnostics}
    native.check_failure(bounded,files,None)
    malformed=deepcopy(bounded);malformed["diagnostics"]["message"]+="x"
    with pytest.raises(ValueError,match="malformed Bunt failure diagnostics"):
        native.check_failure(malformed,files,None)


def test_bunt_missing_malformed_failed_and_stale_proof_preserve_ordinary_peers(tmp_path,monkeypatch,capsys):
    from contextlib import nullcontext
    from zipfile import BadZipFile
    import release_sample_delivery as delivery
    import solid_surface_shader_verify as strict

    rs=native.rs
    slugs=(rs.BUNT_FIXTURE,rs.JOINT_FIXTURE,rs.POSTLIGHT_FIXTURE)
    output=tmp_path/"selected";output.mkdir()
    for slug in slugs:(output/(slug+"-fhd.zip")).write_bytes(b"ordinary peer "+slug.encode())
    (output/"ci-payload.json").write_text("{}")
    before={slug:(output/(slug+"-fhd.zip")).read_bytes() for slug in slugs}
    ident={"source":"1"*40,"qualified_merge":"2"*40,"attempt":"2"}
    seen=[]
    monkeypatch.setattr(delivery,"identity",lambda *a:ident)
    monkeypatch.setattr(delivery,"toolchain",lambda *a:{})
    monkeypatch.setattr(strict,"SolidSurfaceReplay",lambda:nullcontext(None))
    monkeypatch.setattr(delivery,"verify_one",lambda _r,slug,*a,**kw:seen.append(slug) or ("image",{},"digest"))
    monkeypatch.setattr(delivery,"freeze_joint",lambda *a,**kw:({},b"raw",{}))
    monkeypatch.setattr(native.reader_contract,"verify",lambda *a:seen.append("joint verified") or {"outcome":"passed"})
    monkeypatch.setattr(delivery,"freeze_bunt",lambda *a,**kw:({},b"raw"))
    monkeypatch.setattr(native,"require_trusted_helper",lambda *a:None)
    archive=output/native.PROOF_FILE
    body={**native.base_receipt(ident),"outcome":"failed","ordinary":None,"reader":None,"direct":None,
          "stage":"freeze ordinary ZIP","failure":"ValueError",
          "diagnostics":native._failure_diagnostics(tmp_path,ValueError("ordinary source failure"),{})[1],
          "progress":{"frames_submitted":0,"frames_captured":0,"adapter":None,"session_ms":[]},
          "first_pair":{},"first_mismatch":None}
    for kind,error,reason in (("missing",ValueError,"missing selected Bunt"),
                              ("malformed",BadZipFile,"File is not a zip"),
                              ("stale",ValueError,"run identity differs"),
                              ("failed",ValueError,"selected Bunt native collection failed")):
        seen.clear();archive.unlink(missing_ok=True)
        if kind=="malformed":archive.write_bytes(b"not a ZIP")
        elif kind!="missing":
            record=deepcopy(body)
            if kind=="stale":record["identity"]["attempt"]="1"
            native._archive(archive,record,{})
        with pytest.raises(error,match=reason):
            delivery.run("verify",{"release_samples":{s:{} for s in slugs}},ROOT,output)
        assert seen==[*sorted(slugs),"joint verified"]
        assert 'Joint Windows headless RGBA: {"outcome": "passed"}' in capsys.readouterr().out
        assert {slug:(output/(slug+"-fhd.zip")).read_bytes() for slug in slugs}==before


def test_bunt_archive_freeze_binds_actual_child_hashes_and_rejects_replaced_zip(tmp_path,monkeypatch,capsys):
    import zipfile
    import release_sample_delivery as delivery
    import nodewerkc
    from test_nw03_package_contract import make_dxil_container
    from test_nw20_cube_delivery import pe

    rs=native.rs;slug=rs.BUNT_FIXTURE
    # Real source/optimizer/linker/decoders with explicitly synthetic DXIL and
    # PE envelopes. This checks archive identity, not Windows execution.
    monkeypatch.setattr(compiler,"resolve_dxc",lambda _:Path(__file__))
    monkeypatch.setattr(compiler,"query_dxc_version",lambda _:"1.8.2407.7")
    monkeypatch.setattr(compiler,"compile_generated_shader",lambda shader,*a,**kw:{
        "blob":make_dxil_container(shader_type={"cs_6_0":5,"vs_6_0":1,"ps_6_0":0}[shader.target]),
        "measured_dxc_version":"1.8.2407.7"})
    monkeypatch.setattr(delivery,"windows_imports",lambda _:["KERNEL32.dll"])
    target=rs.catalog(ROOT)[slug];source=tmp_path/"source"
    delivery.stage_sources(ROOT,target,source)
    assets=tmp_path/"export"
    assert nodewerkc.main(["export",str(source/(slug+".nwgraph")),str(assets),"--allow-unpinned-dxc"])==0
    capsys.readouterr()
    raw=(assets/"film.nwp").read_bytes();image=pe(raw)
    report=json.loads((assets/"composition.json").read_bytes())
    report.update(executable_sha256=native.sha(image),executable_bytes=len(image),
                  delivery_state="whole-film-executable",native_assets_verified=True)
    film=delivery.composition(source,slug,target)
    fields=delivery.describe(slug,target,film,image,report)
    ident={"source":rs.git(ROOT,"rev-parse","HEAD").decode().strip(),"qualified_merge":"2"*40,
           "source_tree":"3"*40,"qualified_tree":"4"*40,"run":"42","attempt":"2","plan":"5"*64}
    cfg=delivery.toolchain(ROOT,"HEAD")
    receipt=delivery.receipt(slug,target,ident,fields,cfg,["KERNEL32.dll"])
    archive=tmp_path/(slug+"-fhd.zip")
    members={slug+".exe":image,"composition.json":json.dumps(report).encode(),"receipt.json":json.dumps(receipt).encode(),
             "OPEN.md":delivery.GUIDE.format(slug).encode(),
             **{"editable/"+row["name"]:rs.git(ROOT,"cat-file","blob",row["blob"]) for row in target["inputs"].values()}}
    with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_STORED) as zipped:
        for name,value in members.items():zipped.writestr(name,value)
    frozen,unmodified=delivery.freeze_bunt(ROOT,target,ident,archive,tmp_path/"freeze",cfg)
    assert unmodified==raw and frozen["package_sha256"]==native.sha(raw)
    assert frozen["direct_source_sha256"]=={role:native.sha((source/name).read_bytes()) for role,name in native.SOURCE_FILES.items()}
    verified=(image,fields,frozen["zip_sha256"])
    archive.write_bytes(b"another ordinary artifact")
    with pytest.raises(ValueError,match="ZIP changed"):
        delivery.freeze_bunt(ROOT,target,ident,archive,tmp_path/"verify",cfg,verified=verified)


def test_theta_release_cut_sources_and_exact_overlay():
    import theta_film_native as theta
    catalog=theta.rs.catalog(ROOT)
    assert set(theta.rs.select(catalog,[theta.HELPER]))=={"theta"}
    master=ROOT/"samples/theta/theta.nwgraph"
    film=composition.read(compiler.load_graph(master))
    assert theta.check_sources(film)=={r:native.filehash(master.parent/n) for r,n in theta.SOURCE_FILES.items()}
    row=film.titles[0]
    for wrong in (replace(row,node="other"),replace(row,fade_in=.1),replace(row,end=row.end-1)):
        with pytest.raises(ValueError,match="overlay timing"):
            theta.check_sources(replace(film,titles=(wrong,*film.titles[1:])))
    cross=film.titles[1]
    with pytest.raises(ValueError,match="overlay timing"):
        theta.check_sources(replace(film,titles=(row,replace(cross,fade_out=.4),*film.titles[2:])))
    clips=tuple(replace(c,local_start=0) if c.node=="generation11_return" else c for c in film.clips)
    with pytest.raises(ValueError,match="local tick"):
        theta.check_sources(replace(film,clips=clips))


def test_theta_release_compares_both_cut_sides_and_overlay_with_first_failure(tmp_path,monkeypatch):
    """Simulated protocol verifies sequencing, comparison and mutations, never GPU execution."""
    import theta_film_native as theta
    w,h=4,2
    monkeypatch.setattr(theta,"EXTENT",(w,h))
    monkeypatch.setattr(native,"FRAME_BYTES",16*w*h)
    monkeypatch.setattr(native.reader_contract,"WIDTH",w)
    monkeypatch.setattr(native.reader_contract,"HEIGHT",h)
    scan=native.scan_frame
    derive=native.derive_png
    monkeypatch.setattr(native,"scan_frame",lambda path,**kw:scan(path,width=w,height=h,**kw))
    monkeypatch.setattr(native,"derive_png",lambda path,output:derive(path,output,w,h))
    theta.uniform_hash.cache_clear()
    adapter=capture_receipt()[0]["adapter"]
    roles=(*theta.DIRECT,"mixed")
    packages={r:tmp_path/(r+".nwp") for r in roles}
    for r,p in packages.items():p.write_text(r)
    hashes={r:native.filehash(p) for r,p in packages.items()}
    observer=tmp_path/"observer";observer.write_bytes(b"protocol-test-only")
    data={("generation11",333913):.25,("generation11",960000):.5,("wormhole",0):0,
          ("wormhole",500869):.75,("wormhole",626085):.0625}
    linked={t:(1 if t in (333914,959999,960000) else data[r,l]) for t,r,l in theta.PAIRS}
    def fake(reader,package,ticks,folder,body,on_frame,*,frame_limit):
        folder.mkdir()
        role=package.stem
        assert frame_limit==10 and body.setdefault("adapter",adapter)==adapter
        ready=dict(event="ready",adapter_identity_queried=True,package_sha256=hashes[role],**adapter)
        session=dict(events=[ready],captures=[],package_sha256=hashes[role],elapsed_ms=100)
        body["sessions"].append(session)
        for i,tick in enumerate(ticks,1):
            body["frames_submitted"]+=1
            color=linked[tick] if role=="mixed" else data[role,tick]
            path=folder/f"tick_{tick}.rgba32f";path.write_bytes(struct.pack("<4f",color,color,color,1)*w*h)
            stats={**adapter,"package_sha256":hashes[role],"fence_retired":True,"adapter_identity_queried":True,
                   "width":w,"height":h,"session_renders":i}
            session["events"].append(dict(event="rendered",ok=True,tick=tick,capture=True,stats=True,exit_code=0))
            session["captures"].append(dict(tick=tick,**on_frame(tick,path,20,stats)))
            body["frames_captured"]+=1
            body.pop("first_pending",None)
        session.update(stats=stats)
        session["events"].append(dict(event="shutdown",ok=True,fence_retired=True,session_renders=len(ticks)))
    monkeypatch.setattr(native,"_capture_session",fake)
    try:
        body={}
        theta.collect(observer,packages,tmp_path,tmp_path/"stills",body)
        result=theta.check_capture(body,hashes,native.filehash(observer))
        assert result["frames"]==10 and result["direct_linked_comparisons"]==5
        for wrong in (
            lambda b:b["comparisons"][2].update(direct=["generation11",834783]),
            lambda b:b["comparisons"][3].update(overlay=None),
            lambda b:b["comparisons"][4].update(direct=["generation11",0]),
            lambda b:b["sessions"][-1]["captures"][3].update(sha256=theta.uniform_hash(0)),
            lambda b:b["comparisons"][1].update(overlay=None),
            lambda b:b["sessions"][-1]["captures"][1].update(sha256=theta.uniform_hash(0)),
            lambda b:b["eligibility"].update(checked_before_next_render=False),
            lambda b:b["sessions"][-1]["events"][-1].update(fence_retired=False),
        ):
            mutated=deepcopy(body);wrong(mutated)
            with pytest.raises(ValueError):theta.check_capture(mutated,hashes,native.filehash(observer))
        failed=tmp_path/"first-wrong-frame";failed.mkdir()
        linked[333914]=0
        stopped={}
        with pytest.raises(native.FrameMismatch):
            theta.collect(observer,packages,failed,failed/"stills",stopped)
        assert stopped["frames_submitted"]==7 and stopped["frames_captured"]==6
        assert all(p.is_file() for p in stopped["first_pending"])

    finally:
        theta.uniform_hash.cache_clear()


def _fault_checkout(repo):
    """Only simulated failures need repeat checkouts. Keep the real cold replay on HEAD."""
    import shutil
    import theta_film_native as theta
    git=native.rs.git
    repo.mkdir()
    git(repo,"init","-q")
    git(repo,"config","core.autocrlf","false")
    for name in (native.HELPER,native.reader_contract.TOOLCHAIN_FILE,
                 *("samples/theta/"+file for file in theta.SOURCE_FILES.values())):
        (repo/name).parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/name,repo/name)
    git(repo,"add","-A")
    git(repo,"-c","user.name=Test","-c","user.email=test@example.invalid","commit","-qm","fixture")
    return repo


def _theta_owned_pair(tmp_path,monkeypatch,images,repo):
    """Drive the real pair owner, then reject two unconfirmed command outcomes in produce."""
    from threading import Barrier, Event
    from tempfile import TemporaryDirectory
    import shutil
    import theta_film_native as theta
    import nw05_export as export
    from ci import runner_budget,linux_owned
    build=runner_budget.bounded_build
    ident={"source":native.rs.git(repo,"rev-parse","HEAD").decode().strip()}
    reader=native.reader_contract
    cache={"reader":(ident["source"],{"outputs":{reader.READER:{"sha256":native.sha(b"reader")}}},
                     {reader.READER:b"reader"})}
    sources=repo/"samples/theta"
    def freeze(work,shipping):
        (work/"editable").mkdir(parents=True)
        for name in theta.SOURCE_FILES.values():
            shutil.copyfile(sources/name,work/"editable"/name)
        return {},b"mixed"

    def make_template(argv,cwd,timeout):
        # The real export reads a template, its inherited cache and the SDK toolchain.
        runtime=Path(argv[2])
        template=runtime/"staging/procedural_image_player/nw_procedural_image_player.exe"
        template.parent.mkdir(parents=True)
        template.write_bytes(b"template")
        tools=dict.fromkeys(export._SPECIALIZED_TOOL_KEYS,sys.executable)
        tools.update(CMAKE_TOOLCHAIN_FILE=cwd/reader.TOOLCHAIN_FILE,NW_ENFORCE_PINNED_TOOLCHAIN="ON")
        (runtime/"CMakeCache.txt").write_text("".join(f"{k}:STRING={v}\n" for k,v in tools.items()))

    def replay(argv,cwd,env):
        assert cwd==calls["generation11"][0].parent/"sdk" and not export_fault
        stage=Path(argv[argv.index("--images")+1])
        assert stage==cwd.parent/"replay" and env["TEMP"]==str(stage)
        assert Path(argv[argv.index("--sources")+1])==cwd/"samples/theta"
        assert not {"PYTHONPATH","PYTHONHOME"} & set(env)
        for role,image in images.items():
            assert (stage/(role+".exe")).read_bytes()==image
        Path(argv[argv.index("--result")+1]).write_bytes(b"unretired invalid JSON")

    def linux_failure(owner,commands,*,workers):
        cmd,=commands
        assert workers==1 and owner.cleanup==20 and cmd.work==100
        replay(cmd.argv,cmd.cwd,cmd.env)
        raise RuntimeError(fault)

    def command(name,argv,*,cwd,env,family,window,**kwargs):
        role=name.split("/")[-1]
        assert window.cleanup_reserve==20 and window.owner_hard_end-window.work_end==pytest.approx(20)
        if role=="direct-program":
            assert window.owner_hard_end<=time.monotonic()+120
            replay(argv,cwd,env)
        else:
            output=Path(argv[argv.index("--output")+1])
            stage=output.parent
            source=Path(argv[argv.index("--source")+1])
            assert cwd==stage.parent/"sdk" and source==stage/theta.SOURCE_FILES[role]
            assert source.read_bytes()==(sources/source.name).read_bytes()
            assert {env[k] for k in ("TMP","TEMP","TMPDIR")}=={str(stage)}
            assert ("--template" in argv)==("--build" in argv)==(role=="wormhole")
            assert window.owner_hard_end<=time.monotonic()+360
            calls[role]=(stage,env["NW_CI_CPU_SLOTS"],window.owner_hard_end)
            if role=="wormhole":
                assert Path(argv[argv.index("--template")+1]).is_relative_to(stage.parent/"template")
            output.write_bytes(images[role])
            if role=="generation11":
                assets=output.with_suffix(".export")
                assets.mkdir()
                (assets/"film.nwp").write_bytes(native.direct_payload(role,images[role])[0])
            barrier.wait(timeout=5)
            if role=="wormhole":
                other.set()
            else:
                assert other.wait(5)
            if not export_fault or role=="wormhole":
                return build.Result("succeeded",0,None,(),True,True,b"")
        cause=family.fail(name,fault,fault)
        return build.Result("failed",0 if fault=="descendants-after-exit" else None,cause,(),False,True,b"")

    with monkeypatch.context() as patch:
        # No shared digest receipt belongs to the intentionally small fault repository.
        for key in ("HELPER","SHA256","SOURCE"):
            patch.delenv("NW_CI_SHARED_DIGEST_"+key,raising=False)
        patch.setattr(runner_budget,"hosted_build_slots",lambda:3)
        patch.setattr(build,"run_command",command)
        patch.setattr(native,"require_trusted_helper",lambda *a:None)
        patch.setattr(reader,"reader_sources",lambda *a,**kw:{})
        patch.setattr(reader,"configure_header_runtime",lambda *a:None)
        patch.setattr(reader,"_tool",make_template)
        patch.setattr(linux_owned.LinuxOwner,"run",linux_failure)
        patch.setattr(native,"program_receipt",lambda *a,**kw:pytest.fail("unretired pair reached receipt"))
        for index,(export_fault,separate,fault) in enumerate((
                (True,False,"descendants-after-exit"),(True,True,"work-deadline"),
                (False,False,"work-deadline"),(False,True,"descendants-after-exit"))):
            calls,barrier,other={},Barrier(2),Event()
            dest=tmp_path/str(index)
            dest.mkdir()
            with TemporaryDirectory() as outer:
                work=Path(outer).resolve()
                sdk=work/"sdk" if separate else repo
                if separate:
                    native.rs.git(repo,"-c","core.autocrlf=false","worktree","add","--detach",str(sdk),ident["source"])
                try:
                    native.produce(repo,sdk,ident,{},dest,work,freeze,dxc="dxc",slug="theta",reader_cache=cache)
                finally:
                    if separate:native.rs.git(repo,"worktree","remove","--force",str(sdk))
            body,files=native.read_proof(dest/theta.PROOF_FILE,"theta")
            native.check_failure(body,files,{},proof_role=theta.ROLE,frame_limit=theta.FRAME_COUNT,session_limit=3)
            assert body["stage"]=="prepare direct exports" and body["outcome"]=="failed"
            assert fault in body["diagnostics"]["message"] and body["direct"] is None
            assert body["progress"]["frames_submitted"]==0 and not files and not work.exists()
            first,second=calls.values()
            assert first[0]!=second[0] and first[0].parent==second[0].parent
            assert {first[1],second[1]}=={"1","2"} and first[2]==second[2]
            scratch=first[0].parent
            assert native.rs.git(scratch/"sdk","rev-parse","HEAD").decode().strip()==ident["source"]
            template=next((scratch/"template").rglob("*.exe"))
            assert template.read_bytes()==b"template"
            assert Path(export._template_build_configuration(template)["CMAKE_TOOLCHAIN_FILE"])==scratch/"sdk"/reader.TOOLCHAIN_FILE
            if not export_fault:
                assert (scratch/"replay/programs.json").read_bytes()==b"unretired invalid JSON"
            native.rs.git(repo,"worktree","remove","--force",str(scratch/"sdk"))
            shutil.rmtree(scratch)  # Simulated children only.


def _theta_receiver_failure(monkeypatch,images,repo):
    """The actual Linux owner must retire a late descendant before any result read."""
    import os
    import shutil
    from tempfile import TemporaryDirectory
    import theta_film_native as theta
    import whole_film_proof
    from ci import linux_owned
    reader=native.reader_contract
    ident={"source":native.rs.git(repo,"rev-parse","HEAD").decode().strip()}
    case=theta.proof()
    frozen={"package_sha256":native.sha(b"mixed")}
    body={**native.base_receipt(ident,case.role),"outcome":"passed","ordinary":frozen,
          "reader":{"build_elapsed_ms":1},"direct":{},"capture":{},"observations":{}}
    files={name:b"fixture" for name in (reader.READER,*reader.DERIVED,*case.stills.values())}
    files.update({name:images[role] for role,name in case.executables.items()})
    run=linux_owned.LinuxOwner.run
    retained=[]
    def inject(owner,commands,*,workers):
        cmd,=commands
        stage=Path(cmd.env["TMPDIR"])
        retained.append(stage.parent)
        # Keep the actual owner and process group, shortening only the fault fixture.
        code=("import pathlib,subprocess,sys,time;"
              "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)']);"
              "pathlib.Path(sys.argv[1]).write_text(str(p.pid));"+("time.sleep(30)" if stall else ""))
        late=replace(cmd,argv=[sys.executable,"-c",code,str(stage/"programs.json")],work=1)
        return run(owner,[late],workers=workers)
    with monkeypatch.context() as patch:
        patch.setattr(native,"require_trusted_helper",lambda *a:None)
        patch.setattr(native,"read_proof",lambda *a:(body,files))
        patch.setattr(reader,"reader_sources",lambda *a:{})
        patch.setattr(reader,"_verify_fixed_headers",lambda *a:None)
        patch.setattr(reader,"_verify_overlay",lambda *a:None)
        patch.setattr(reader,"_reader_record",lambda *a:body["reader"])
        patch.setattr(whole_film_proof,"windows_imports",lambda *a:[])
        patch.setattr(linux_owned.LinuxOwner,"run",inject)
        for stall in (False,True):
            with TemporaryDirectory() as outer:
                work=Path(outer)
                sources=work/"editable"
                sources.mkdir()
                for name in theta.SOURCE_FILES.values():shutil.copyfile(repo/"samples/theta"/name,sources/name)
                with pytest.raises(RuntimeError,match="deadline" if stall else "descendants remain"):
                    native.verify(repo,ident,{},None,frozen,b"mixed",sources,work,None,slug="theta")
            root=retained.pop()
            assert not work.exists() and (root/"sdk"/native.HELPER).is_file()
            assert (root/"replay/generation11.exe").read_bytes()==images["generation11"]
            with pytest.raises(ProcessLookupError):os.kill(int((root/"replay/programs.json").read_text()),0)
            native.rs.git(repo,"worktree","remove","--force",str(root/"sdk"))
            shutil.rmtree(root)


def _windows_generation11_export(source):
    """Use the production command owner and the actual offline link."""
    import os
    import theta_film_native as theta
    dxc=compiler.resolve_dxc(os.environ.get("NW08A_DXC_EXE"))
    assert dxc and native.filehash(Path(dxc))==native.reader_contract.FIXED_DXC_EXE
    revision=native.rs.git(ROOT,"rev-parse","HEAD").decode().strip()
    images,records=theta.direct_proof(ROOT,revision,source.parent,dxc=dxc)
    image,record=images["generation11"],records["generation11"]
    assert record["source_sha256"]==native.filehash(source)
    assert [s["entry"] for s in record["shaders"]]==["CSMain","FilmPrepare","FilmRefit","FilmCompose"]
    assert native.program_receipt({"generation11":record},{"generation11":image},roles={"generation11"})


def test_theta_direct_programs_match_ordinary_export_for_both_real_children(tmp_path,monkeypatch):
    import nwp_package as nwp
    import nw05_export as export
    import nw05_optimizer as optimizer
    from test_nw03_package_contract import make_dxil_container
    path=ROOT/"samples/theta/generation11.nwgraph"
    if sys.platform=="win32":
        _windows_generation11_export(path)
    version="1.8.2407.7"
    monkeypatch.setattr(compiler,"resolve_dxc",lambda _:Path(__file__))
    monkeypatch.setattr(compiler,"query_dxc_version",lambda _:version)
    monkeypatch.setattr(compiler,"compile_generated_shader",lambda shader,*a,**kw:{
        "blob":make_dxil_container(shader_type={"cs_6_0":5,"vs_6_0":1,"ps_6_0":0}[shader.target]),
        "measured_dxc_version":version})
    import film_executable
    import theta_film_native as theta
    from test_nw20_cube_delivery import pe

    def standalone(path):
        optimized=optimizer.optimize_graph(compiler.load_graph(path))
        return export._compile_profile_package(optimized,tmp_path/path.with_suffix(".nwp").name,
            profile_id=nwp.COMMON_PROFILE_ID,requirements_digest=nwp.COMMON_REQUIREMENTS_DIGEST,
            generation_modes=export._generation_mode_map(optimized,export.ExportSettings(byte_ceiling=None)),
            dxc_executable=None,optimization="O2",cache_dir=None,allow_unpinned_dxc=False,allow_test_payloads=False)

    # Keep the leaf compiler boundary and use the actual composition exporter.
    # Only the Windows linker and shader bytes are structural test doubles.
    with pytest.raises(compiler.CompilerError,match="film package admission failed") as blocked:
        standalone(path)
    assert blocked.value.diagnostics[0]["message"]=="screen_layers requires the ordinary linked-film export"

    def structural_link(graph,output,assets,*,build_directory,export_options,report_path):
        film=composition.read(compiler.load_graph(graph))
        assert not film.titles and film.credit is None and film.end==film.score_end==1001740
        clip,=film.clips
        assert (clip.start,clip.end,clip.local_start)==(0,1001740,0)
        assert clip.graph.encode()==path.read_bytes() and clip.start<=960000<clip.end
        export.export_graph(graph,assets,composition_generic_assets=True,**export_options)
        output.write_bytes(pe((assets/"film.nwp").read_bytes()))

    monkeypatch.setattr(film_executable,"link",structural_link)
    exe=tmp_path/"generation11.exe"
    theta.export_generation11(path,exe,Path(__file__))
    image=exe.read_bytes()
    raw,_=native.direct_payload("generation11",image)
    model=nwp.decode_package(raw,allow_dev=False)
    record=native.direct_program(path,image)
    assert record["source_sha256"]==native.filehash(path) and record["package_sha256"]==native.sha(raw)
    assert [s["entry"] for s in record["shaders"]]==["CSMain","FilmPrepare","FilmRefit","FilmCompose"]
    assert native.program_receipt({"generation11":record},{"generation11":image},roles={"generation11"})
    with pytest.raises(ValueError,match="Windows executable"):
        native.direct_program(path,export.embed_package(b"structural PE",raw,b"{}"))
    frame=list(model.frame)
    index=next(i for i,op in enumerate(frame) if op.opcode=="frame.select_cue")
    args=list(frame[index].operands)
    args[-1]=replace(args[-1],value=1)
    frame[index]=replace(frame[index],operands=tuple(args))
    with pytest.raises(nwp.PackageValidationError,match="cue film"):
        nwp.encode_package(replace(model,frame=frame))
    cap=replace(model.capability,compiler_fingerprint="sha256:v1:"+"0"*64)
    changed=nwp.encode_package(replace(model,capability=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())))
    nwp.decode_package(changed,allow_dev=False)
    with pytest.raises(ValueError,match="ordinary lowering"):
        native.direct_program(path,pe(changed))

    path=ROOT/"samples/theta/wormhole.nwgraph"
    # As in the structural linked arm, only DXC and PE bytes are test doubles.
    raw,model,_=standalone(path)
    wormhole=export.embed_package(b"structural PE",raw,b"{}")
    record=native.direct_program(path,wormhole)
    assert len(record["shaders"])==101 and record["source_sha256"]==native.filehash(path)
    images={"generation11":image,"wormhole":wormhole}
    repo=_fault_checkout(tmp_path/"faults")
    if sys.platform=="linux":
        revision=native.rs.git(ROOT,"rev-parse","HEAD").decode().strip()
        _,programs=theta.direct_proof(ROOT,revision,path.parent,images=images)
        assert programs["wormhole"]==record
        assert programs["generation11"]==native.direct_program(path.with_name("generation11.nwgraph"),image)
        _theta_receiver_failure(monkeypatch,images,repo)
    _theta_owned_pair(tmp_path,monkeypatch,images,repo)
