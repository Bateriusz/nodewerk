"""Run one immutable diagnostic matrix and seal allowlisted physical evidence.

The PowerShell 5.1 entry uses the bundled CPython runtime. Raw child output and
host identity are private; only typed, bounded observations enter the result ZIP.
"""
from __future__ import annotations
import argparse
import csv
import io
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile

import retained_pso_batch as batch
import retained_pso_reference as reference
from retained_pso_process import contained
import hardware_evidence_host as host
import hardware_evidence_devices as devices

MAX_BUNDLE=256*1024**2
SAFE_PATH=re.compile(r"[A-Za-z0-9_.+-]+(?:/[A-Za-z0-9_.+-]+)*\Z")
SAFE_ATOM=re.compile(r"[A-Za-z0-9_.+-]{1,100}\Z")
HASH=re.compile(r"[0-9a-f]{64}\Z")
NATIVE_EVENTS={
    "adapter": "hr vendor device subsystem luid_high luid_low software feature_hr feature_level shader_model nodes driver_query_hr driver_high driver_low qpc_frequency",
    "call": "seq ordinal operation phase id root hr removed qpc elapsed_qpc process_memory_valid private_bytes working_set commit_valid commit_bytes commit_limit",
    "budget": "seq node segment hr usage budget reservation available_reservation",
    "budget_unavailable":"seq",
    "payload":"ordinal operation id root bytes sha256",
    "info_queue":"category severity id",
    "dred":"hr breadcrumbs_hr fault_hr has_breadcrumbs has_fault",
    "pso":"ordinal id root hr reused retained_before",
    "instruction":"ordinal operation phase operand0 operand1 operand2 logical_psos unique_psos roots engine_bytes upload_bytes descriptors heaps",
    "reuse":"ordinal id root reused",
    "resource":"ordinal id width height format flags allocation_bytes",
    "release":"id operation",
    "context_init":"exit",
    "context_frame":"exit presented native width height software",
    "runtime":"major minor build revision hr",
    "unsupported":"reason",
    "dispatch_retired":"",
    "completed":"",
}

def need(ok,msg):
    if not ok:raise ValueError(msg)

def sha(data):return hashlib.sha256(data).hexdigest()

def json_object(raw):
    def pairs(items):
        result={}
        for k,v in items:
            need(k not in result,"duplicate JSON key");result[k]=v
        return result
    def bad(_):raise ValueError("nonfinite JSON")
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=bad)

def path_name(name):
    need(type(name) is str and SAFE_PATH.fullmatch(name) and all(x not in (".","..") and not x.endswith(".") for x in name.split("/")),"unsafe bundle path")
    return name

def inventory(root):
    result={};fold=set();total=0
    for p in sorted(root.rglob("*")):
        need(not p.is_symlink() and not (getattr(p.stat(),"st_file_attributes",0)&0x400),"linked bundle path")
        if not p.is_file():continue
        rel=path_name(p.relative_to(root).as_posix())
        if rel=="manifest.json":continue
        need(rel.casefold() not in fold,"case alias");fold.add(rel.casefold())
        size=p.stat().st_size;total+=size
        need(total<=MAX_BUNDLE and size<=64*1024**2,"bundle exceeds bound")
        result[rel]={"sha256":sha(p.read_bytes()),"bytes":size}
    return result

def verify_bundle(root):
    mraw=(root/"manifest.json").read_bytes()
    m=json_object(mraw)
    need(m["kind"]=="retained-pso-diagnostic-not-qualification" and m["identity"]["profile"]==batch.PROFILE,
         "wrong diagnostic bundle identity")
    need(m["files"]==inventory(root),"bundle integrity mismatch")
    batch.validate_plan(json_object((root/"plan.json").read_bytes()))
    e=json_object((root/"execution.json").read_bytes())
    need(set(e["cases"])=={c.id for c in batch.CASES},"incomplete case inventory")
    for id_,row in {**e["cases"],**e["hosted"]}.items():
        need(SAFE_ATOM.fullmatch(id_),"invalid case ID")
        kind=row["kind"]
        if kind=="unavailable":
            need(id_=="H01" and row["reason"]==batch.H01_REASON,"invalid unavailable case");continue
        if kind=="byte_identity":
            a,b=row["proof"]["baseline"],row["proof"]["candidate"]
            keys=("dxil_sha256","dxil_bytes","root_sha256","root_bytes","target","entry","group","root_dword_cost","root_layout")
            need(id_ in ("E01","E02","E03","E04") and all(a[k]==b[k] for k in keys),"false extent alias")
            for h,suffix in ((a["root_sha256"],".root"),(a["dxil_sha256"],".dxil")):
                need(HASH.fullmatch(h) and m["files"]["blobs/"+h+suffix]["sha256"]==h,"alias payload missing")
            continue
        argv=row["argv"]
        need(isinstance(argv,list) and all(type(x) is str for x in argv),"invalid case arguments")
        if kind=="ordinary":
            need(id_ in ("H02","H03") and argv==[("P0" if id_=="H02" else "P1")+"/FHD/nodewerk-player.exe"],"wrong ordinary role")
        elif kind=="context":
            need(id_ in ("C01","C02") and argv==["bin/nw191_context.exe","context",("P1" if id_=="C01" else "P0")+"/FHD/film.nwp"],"wrong context role")
        else:
            need(kind=="probe" and len(argv)==4 and argv[0]=="bin/nw191_pso_probe.exe" and argv[1] in ("HW","HW+debug","WARP")
                 and argv[2]=="specs/"+id_+".txt" and argv[3] in ("hold","reuse","release"),"invalid probe command")
            if id_ in e["cases"]:
                want=next(c.backend for c in batch.CASES if c.id==id_)
                need(argv[1]==want,"case backend differs")
            rows=(root/argv[2]).read_text(encoding="ascii").splitlines()
            need(0<len(rows)<=4096,"invalid probe spec length")
            for line in rows:
                tokens=line.split()
                need(tokens and len(line)<=1024,"empty/oversized probe operation")
                if tokens[0] in ("R","P"):
                    need(len(tokens)==(4 if tokens[0]=="R" else 5) and all(x.isascii() and x.isdigit() for x in tokens[1:-1]),"invalid PSO operands")
                    p=path_name(tokens[-1]);suffix=".root" if tokens[0]=="R" else ".dxil"
                    need(p.startswith("blobs/") and p.endswith(suffix) and p in m["files"],"PSO payload outside closure")
                else:
                    need(tokens[0]=="D" and len(tokens)==5 and tokens[1] in ("geometry","words","trivial")
                         and tokens[2].isdigit() and 0<int(tokens[2])<=4194304 and tokens[4]=="work/"+id_+".bin","invalid dispatch")
                    need(tokens[3]=="-" or path_name(tokens[3]) in m["files"],"recipe outside closure")
        need(path_name(argv[0]) in m["files"],"executable outside closure")
        if row.get("expected"):
            expected=row["expected"]
            need(expected["kind"] in ("geometry","words") and path_name(expected["bytes"]) in m["files"],"expected witness outside closure")
            if expected["kind"]=="geometry":need(path_name(expected["mask"]) in m["files"],"conditioning mask outside closure")
    return m,sha(mraw),e

def events(path):
    if not path.exists():return []
    raw=path.read_bytes()
    need(len(raw)<=8*1024**2,"native trace exceeds limit")
    result=[]
    for line in raw.splitlines():
        if not line.startswith(b"NW191 "):continue
        try:r=json_object(line[6:])
        except (ValueError,UnicodeError):continue # partial trailing record is not a completed observation
        if type(r) is not dict or r.get("event") not in NATIVE_EVENTS:continue
        allowed=set(NATIVE_EVENTS[r["event"]].split())|{"event"}
        if set(r)!=allowed:continue
        valid=True
        for key,value in r.items():
            if key=="sha256":valid=valid and type(value) is str and bool(HASH.fullmatch(value))
            elif key in ("event","operation","phase","reason"):valid=valid and type(value) is str and bool(SAFE_ATOM.fullmatch(value))
            else:valid=valid and type(value) is int and 0<=value<2**64
        if valid:result.append(r)
    return result

def wmi_nvidia(adapter):
    """Reuse shared decoding, virtualization policy and canonical PCI registry."""
    raw=host.windows_virtualization_probe()
    policy=host.evaluate_physical_virtualization_probe(raw)
    out={"physical_host":bool(policy["valid"]),"host_available":bool(policy["available"]),
         "hypervisor_measured":bool(policy["hypervisor_measured"]),
         "vbs_explained":bool(policy["hypervisor_explained_by_vbs"]),
         "identity_complete":bool(policy["identity_complete"]),
         "device_tier":devices.physical_device_tier(adapter["vendor"],adapter["device"]),
         "os_build":sys.getwindowsversion().build,"nvidia_match":False,"windows_match":False,"driver_match":False}
    try:
        xml=host.run_windows_text(["nvidia-smi","-q","-x"],timeout=15,check=True)
        need(len(xml.stdout)<=4*1024**2,"NVIDIA telemetry outside bound")
        doc=ET.fromstring(xml.stdout)
        version=(doc.findtext("driver_version") or "").strip()
        need(re.fullmatch(r"\d{3,4}\.\d{2}",version),"invalid NVIDIA driver version")
        matches=[]
        for gpu in doc.findall("gpu"):
            pci=gpu.find("pci")
            if pci is None:continue
            device=host.parse_pci_hex(pci.findtext("pci_device_id"))
            subsystem=host.parse_pci_hex(pci.findtext("pci_sub_system_id"))
            if (device&65535,device>>16,subsystem)==(adapter["vendor"],adapter["device"],adapter["subsystem"]):
                matches.append(gpu)
        if len(matches)==1:
            mode=matches[0].findtext("gpu_virtualization_mode/virtualization_mode") or matches[0].findtext("virtualization_mode")
            out["nvidia_match"]=bool(mode and mode.strip().casefold()=="none")
            out["nvidia_driver"]=version
    except (ValueError,OSError,ET.ParseError,UnicodeError,TypeError,RuntimeError) as exc:
        out["nvidia_error"]=type(exc).__name__
    except Exception:
        out["nvidia_error"]="telemetry_unavailable"
    try:
        cmd="Get-CimInstance Win32_VideoController | Select-Object PNPDeviceID,DriverVersion | ConvertTo-Json -Compress"
        text=host.run_windows_text(["powershell.exe","-NoProfile","-NonInteractive","-Command",cmd],timeout=15,check=True)
        rows=json.loads(text.stdout);rows=rows if isinstance(rows,list) else [rows]
        matched=[]
        for row in rows:
            p=re.search(r"VEN_([0-9A-F]{4})&DEV_([0-9A-F]{4})&SUBSYS_([0-9A-F]{8})",str(row.get("PNPDeviceID","")),re.I)
            if p and tuple(host.parse_pci_hex(x) for x in p.groups())==(adapter["vendor"],adapter["device"],adapter["subsystem"]):
                matched.append(row)
        if len(matched)==1:
            v=str(matched[0].get("DriverVersion",""))
            need(re.fullmatch(r"\d+\.\d+\.\d+\.\d+",v),"invalid Windows driver")
            out["windows_match"]=True;out["windows_driver"]=v
            parts=v.split(".");digits=parts[2][-1:]+parts[3].zfill(4)
            mapped=str(int(digits[:-2]))+"."+digits[-2:]
            out["driver_match"]=mapped==out.get("nvidia_driver")
            if adapter["driver_query_hr"]==0:
                hi,lo=adapter["driver_high"],adapter["driver_low"]
                out["dxgi_driver_match"]=[hi>>16,hi&65535,lo>>16,lo&65535]==list(map(int,parts))
                out["driver_match"]=out["driver_match"] and out["dxgi_driver_match"]
    except Exception:
        out["windows_error"]="telemetry_unavailable"
    out["eligible"]=bool(out["physical_host"] and out["device_tier"] and out["nvidia_match"] and
                         out["windows_match"] and out["driver_match"] and adapter["software"]==0
                         and adapter["feature_hr"]==0 and adapter["feature_level"]>=0xc000 and adapter["shader_model"]>=0x60)
    # No raw host identity, serial, PNP path, XML or translated utility output.
    return out

def append(path,record):
    with path.open("ab") as f:
        f.write((json.dumps(record,sort_keys=True,allow_nan=False)+"\n").encode("utf-8"))
        f.flush();os.fsync(f.fileno())

def setup(root,private,m):
    scratch=private/"scratch";scratch.mkdir()
    for name,expected in m["files"].items():
        if name.startswith("runtime/") or name in ("README.md","Run-Diagnostics.ps1"):continue
        p=scratch/name;p.parent.mkdir(parents=True,exist_ok=True)
        data=(root/name).read_bytes()
        need(len(data)==expected["bytes"] and sha(data)==expected["sha256"],"payload changed during staging")
        p.write_bytes(data)
    (scratch/"work").mkdir()
    (private/"logs").mkdir()
    return scratch

def native_identity(scratch,private,backend):
    out=private/"logs"/"identity.out";err=private/"logs"/"identity.err"
    p=contained([scratch/"bin/nw191_pso_probe.exe",backend,"--identity","hold"],scratch,out,err,cap=30)
    rows=events(out)
    a=[r for r in rows if r["event"]=="adapter"]
    need(p["exit"]==0 and p["cleanup"] and len(a)==1 and a[0]["hr"]==0,"native identity unavailable")
    return a[0]

def original_diagnostics(raw):
    # Extract only exact known typed fields; never publish free text.
    result={}
    a=re.search(rb"NW20_GRAPHICS_ADAPTER=vendor:([0-9A-Fa-f]+) device:([0-9A-Fa-f]+) driver:([0-9.]+) build:(\d+)",raw)
    if a:
        result["adapter"]={"vendor":int(a[1],16),"device":int(a[2],16),"driver":a[3].decode("ascii"),"build":int(a[4])}
    for line in raw.splitlines():
        if not line.startswith(b"NW_PLAYER_DIAGNOSTICS="):continue
        try:rows=json_object(line.split(b"=",1)[1])
        except (ValueError,UnicodeError):continue
        if not isinstance(rows,list):continue
        for r in rows:
            if not isinstance(r,dict) or r.get("code")!="compute_pso_failed":continue
            value=str(r.get("required_value",""));o=re.fullmatch(r"HRESULT=0x([0-9A-Fa-f]{8}) device_removed=0x([0-9A-Fa-f]{8})",str(r.get("observed_value","")))
            if value.isascii() and value.isdigit() and o and r.get("stage")=="init.create_pipeline":
                result["failure"]={"code":"compute_pso_failed","shader":int(value),"hr":int(o[1],16),
                                   "removed":int(o[2],16),"stage":"init.create_pipeline"}
    return result

def compare_readback(row,scratch,id_):
    expected=row.get("expected")
    if not expected:return None
    out=scratch/"work"/(id_+".bin")
    data=out.read_bytes();wanted=(scratch/expected["bytes"]).read_bytes()
    need(len(data)<=16*1024**2,"readback exceeds bound")
    if expected["kind"]=="words":r=reference.check_words(data,wanted)
    else:r=reference.compare(data,wanted,(scratch/expected["mask"]).read_bytes(),neutral=row["neutral"])
    return dict(r,sha256=sha(data),expected_sha256=sha(wanted))

def execute(id_,row,scratch,private,cap,adapter,physical,warp_control):
    if row["kind"]=="unavailable":return {"id":id_,"status":"NOT_AVAILABLE","reason":row["reason"]}
    if row["kind"]=="byte_identity":return {"id":id_,"status":"ALIAS_BYTE_EQUAL","proof":row["proof"]}
    out=private/"logs"/(id_+".out");err=private/"logs"/(id_+".err")
    argv=[scratch/row["argv"][0],*row["argv"][1:]]
    cwd=argv[0].parent if row["kind"]=="ordinary" else scratch
    p=contained(argv,cwd,out,err,cap=cap,log_cap=8*1024**2 if row["kind"]=="context" else 2*1024**2)
    result={"id":id_,"process":p,"status":"FAIL","physical_eligible":False}
    if row["kind"]=="ordinary":
        o=original_diagnostics(out.read_bytes()+err.read_bytes())
        result["ordinary"]=o
        if "adapter" in o and adapter:
            a=o["adapter"]
            result["physical_eligible"]=bool(physical.get("eligible") and a["vendor"]==adapter["vendor"]
                and a["device"]==adapter["device"] and a["driver"]==physical.get("windows_driver")
                and a["build"]==physical.get("os_build"))
        if p["timeout"] and p["cleanup"] and not o.get("failure"):result["status"]="ALIVE_UNVERIFIED"
        elif not p["cleanup"] or p["log_limit"]:result["status"]="FAIL"
        elif p["timeout"]:result["status"]="TIMEOUT"
        return result
    trace=events(out);result["trace"]=trace
    selected=[r for r in trace if r["event"]=="adapter"]
    route_ok=False
    if len(selected)==1:
        a=selected[0]
        if row["kind"]=="probe" and row["argv"][1]=="WARP":
            route_ok=bool(a["software"] and a["hr"]==0 and a["feature_hr"]==0 and a["shader_model"]>=0x60)
            result["warp_eligible"]=route_ok and bool(warp_control or id_=="D03" or id_.startswith("host-"))
        elif adapter:
            route_ok=all(a[k]==adapter[k] for k in ("vendor","device","subsystem","luid_high","luid_low","software"))
            result["physical_eligible"]=route_ok and bool(physical.get("eligible"))
    result["route_matches"]=route_ok
    if p["timeout"]:result["status"]="TIMEOUT";return result
    if not p["cleanup"] or p["log_limit"]:return result
    if p["exit"]==3 and any(r["event"]=="unsupported" and r["reason"]=="debug_layer_unavailable" for r in trace):
        result["status"]="UNSUPPORTED";return result
    if not route_ok:return result
    if p["exit"]!=0 or sum(r["event"]=="completed" for r in trace)!=1:return result
    if row["kind"]=="context":
        frames=[r for r in trace if r["event"]=="context_frame"]
        if len(frames)!=1 or not (frames[0]["exit"]==0 and frames[0]["presented"]==1 and frames[0]["native"]==1
                                 and frames[0]["width"]==1920 and frames[0]["height"]==1080 and frames[0]["software"]==0):return result
    if row.get("expected"):
        if not any(r["event"]=="dispatch_retired" for r in trace):return result
        try:result["readback"]=compare_readback(row,scratch,id_)
        except (ValueError,OSError,OverflowError) as exc:
            reason=str(exc)
            result["readback_error"]=reason if re.fullmatch(r"[a-zA-Z0-9 /_-]{1,150}",reason) and not isinstance(exc,OSError) else "readback_check_failed"
            return result
    result["status"]="PASS"
    return result

def seal(private,manifest_hash,identity,physical,records,*,interrupted=False,output=None):
    need(len(records)==len({r["id"] for r in records}),"duplicate terminal record")
    ordered=[next((r for r in records if r["id"]==c.id),{"id":c.id,"status":"NOT_RUN","reason":"interrupted" if interrupted else "deadline"}) for c in batch.CASES]
    # Matrix completeness is separate from case outcome and evidence eligibility.
    complete=all(r["status"]=="ALIAS_BYTE_EQUAL" or
        (r["status"]=="UNSUPPORTED" and r["id"] in ("D01","D02")) or
        (r.get("process",{}).get("cleanup",False) and not r["process"].get("timeout",True)
         and not r["process"].get("log_limit",True)
         and (r.get("physical_eligible",False) or r.get("warp_eligible",False))
         and (r["status"]=="PASS" or (r["status"]=="FAIL" and
              (bool(r.get("ordinary",{}).get("failure")) or bool(r.get("readback_error")) or
               any(t["event"] in ("pso","call","context_init","context_frame") and
                   (t.get("hr",0)>=0x80000000 or t.get("exit",0)!=0) for t in r.get("trace",[]))))))
         for r in ordered[:batch.CORE_COUNT])
    data={"kind":"physical-diagnostic-results-not-qualification","identity":identity,
          "bundle_manifest_sha256":manifest_hash,"physical_identity":physical,
          "interrupted":interrupted,"required_observations_complete":complete,"cases":ordered}
    raw=(json.dumps(data,indent=2,sort_keys=True,allow_nan=False)+"\n").encode("utf-8")
    need(len(raw)<=64*1024**2,"result evidence too large")
    output=output or private.parent/("retained-pso-results-"+private.name.removeprefix("nw191-private-")+".zip")
    tmp=output.with_suffix(".tmp")
    with zipfile.ZipFile(tmp,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        z.writestr("results.json",raw)
        table=io.StringIO(newline="")
        writer=csv.writer(table);writer.writerow(("case","status","physical_eligible","warp_eligible","exit","elapsed_seconds"))
        for r in ordered:
            p=r.get("process",{})
            writer.writerow((r["id"],r["status"],r.get("physical_eligible",False),r.get("warp_eligible",False),p.get("exit"),p.get("elapsed_seconds")))
        z.writestr("results.csv",table.getvalue().encode("utf-8"))
        # Exact safe readback payloads aid later interpretation; no raw host logs.
        for r in ordered:
            p=private/"scratch/work"/(r["id"]+".bin")
            if p.is_file() and p.stat().st_size<=16*1024**2:
                z.write(p,"readbacks/"+r["id"]+".bin")
        hashes={i.filename:sha(z.read(i)) for i in z.infolist()}
        z.writestr("SHA256.json",json.dumps(hashes,sort_keys=True)+"\n")
    with zipfile.ZipFile(tmp) as z:
        need(z.testzip() is None and len(z.namelist())==len(set(z.namelist())),"result ZIP corrupted")
        hashes=json_object(z.read("SHA256.json"))
        need(set(hashes)==set(z.namelist())-{"SHA256.json"} and all(sha(z.read(k))==v for k,v in hashes.items()),"result ZIP inventory mismatch")
    tmp.replace(output)
    print("NW191 result ZIP:",output.name,flush=True)
    return complete

def smoke(root,private,scratch,e):
    # All actual matched neutral and semantic-negative arms on explicit WARP.
    for id_,row in e["hosted"].items():
        print("NW191 hosted",id_,flush=True)
        r=execute(id_,row,scratch,private,90,None,{},True)
        negative=row.get("negative")
        if negative=="readback":
            need(r["status"]=="FAIL" and r["process"]["exit"]==0 and r.get("readback_error") and r.get("warp_eligible"),"semantic negative did not execute/reject")
        elif negative=="root":
            need(r["status"]=="FAIL" and r["process"]["exit"]==41 and r.get("warp_eligible"),"root negative not observed")
        else:need(r["status"]=="PASS" and r.get("warp_eligible"),"required WARP witness failed")
    # Actual bundled interpreter/Job Object timeout with a live grandchild.
    code="import subprocess,sys,time;subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);time.sleep(60)"
    p=contained([Path(sys.executable),"-B","-c",code],scratch,private/"logs"/"timeout.out",private/"logs"/"timeout.err",cap=10)
    need(p["timeout"] and p["cleanup"] and p["total_processes"]>=2,"descendant timeout/cleanup witness failed")
    p=contained([Path(sys.executable),"-B","-c","raise SystemExit(7)"],scratch,private/"logs"/"fail.out",private/"logs"/"fail.err",cap=10)
    need(p["exit"]==7 and p["cleanup"],"failure continuation control failed")
    p=contained([Path(sys.executable),"-B","-c","import ctypes;import hardware_evidence_host;import hardware_evidence_devices"],Path(sys.executable).parent,
                private/"logs"/"pass.out",private/"logs"/"pass.err",cap=10)
    need(p["exit"]==0 and p["cleanup"],"portable runtime closure control failed")
    print("NW191 hosted WARP and process controls passed",flush=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--bundle",type=Path,required=True)
    parser.add_argument("--smoke",action="store_true")
    parser.add_argument("--recover",type=Path)
    args=parser.parse_args()
    root=args.bundle.resolve()
    start=time.monotonic()
    m,digest,e=verify_bundle(root)
    if args.recover:
        private=args.recover.resolve()
        header=json_object((private/"header.json").read_bytes())
        need(header["bundle_manifest_sha256"]==digest,"recovery source differs")
        records=[]
        for line in (private/"journal.jsonl").read_bytes().splitlines():
            try:r=json_object(line)
            except ValueError:continue
            if r.get("type")=="terminal":records.append(r["result"])
        seal(private,digest,m["identity"],header["physical_identity"],records,interrupted=True)
        return
    private=Path(tempfile.mkdtemp(prefix="nw191-private-",dir=root.parent))
    scratch=setup(root,private,m)
    if args.smoke:
        smoke(root,private,scratch,e)
        shutil.rmtree(private)
        return
    adapter=None;physical={"eligible":False,"reason":"preflight_incomplete"};records=[]
    journal=private/"journal.jsonl"
    try:
        adapter=native_identity(scratch,private,"HW")
        physical=wmi_nvidia(adapter)
        if os.environ.get("NODEWERK_ADAPTER_LUID"):
            physical["eligible"]=False;physical["reason"]="nondefault_adapter_override_present"
    except (ValueError,OSError,KeyError):
        physical={"eligible":False,"reason":"identity_unavailable"}
    (private/"header.json").write_text(json.dumps({"bundle_manifest_sha256":digest,"physical_identity":physical}),encoding="utf-8")
    deadline=start+batch.TOTAL
    warp_control=False
    interrupted=False
    try:
        for i,c in enumerate(batch.CASES):
            print(f"NW191 [{i+1}/{len(batch.CASES)}] {c.id} {c.operation}",flush=True)
            row=e["cases"][c.id]
            left=deadline-time.monotonic()-batch.FINALIZATION
            if time.monotonic()-start>batch.PREFLIGHT and i==0:
                print("NW191 preflight exceeded planned allocation; using reserved time",flush=True)
            if left<c.cap and row["kind"] not in ("unavailable","byte_identity"):
                r={"id":c.id,"status":"NOT_RUN","reason":"deadline"}
            else:
                append(journal,{"type":"start","id":c.id})
                try:r=execute(c.id,row,scratch,private,c.cap,adapter,physical,warp_control)
                except (ValueError,OSError,KeyError,OverflowError):
                    r={"id":c.id,"status":"FAIL","reason":"execution_or_evidence_error"}
            if c.id=="D03":warp_control=r["status"]=="PASS" and r.get("warp_eligible",False)
            records.append(r);append(journal,{"type":"terminal","result":r})
    except KeyboardInterrupt:
        interrupted=True
    finally:
        seal(private,digest,m["identity"],physical,records,interrupted=interrupted)
if __name__=="__main__":main()
