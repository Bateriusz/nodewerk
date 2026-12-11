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
import retained_pso_roles as roles
from retained_pso_process import contained

# A source-tree CLI starts with tools/ci on sys.path, unlike pytest and the
# build entry. In the sealed runtime the shared modules are copied alongside
# this file; never search a parent of that standalone bundle.
_module_dir = Path(__file__).resolve().parent
if _module_dir.name == "ci" and _module_dir.parent.name == "tools":
    sys.path.insert(0, str(_module_dir.parent))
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
    "instruction":"ordinal operation phase operand0 operand1 operand2 sha256 logical_psos unique_psos roots engine_bytes upload_bytes descriptors heaps",
    "init_operand":"ordinal operation sha256",
    "context_boundary":"ordinal operation phase",
    "reuse":"ordinal id root reused",
    "resource":"ordinal id dimension width height depth_or_array mips format flags layout allocation_bytes alignment",
    "allocation_query":"ordinal id allocation_bytes alignment",
    "release":"id operation",
    "context_init":"exit",
    "context_config":"package_sha256 width height create_window visible_window borrowed_window borderless_window present_sync_interval frames_in_flight wait_for_gpu_each_frame allow_audio_package allow_software_adapter enable_validation headless profile_gpu_stages force_non_aliased_plan",
    "object":"ordinal operation id object_id reused",
    "fence":"ordinal exit",
    "context_frame":"exit presented native width height software",
    "runtime":"major minor build revision hr",
    "unsupported":"reason",
    "dispatch_input":"ordinal operation count bytes sha256",
    "dispatch_retired":"",
    "dispatch_signal":"ordinal value",
    "dispatch_fence":"ordinal value exit",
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
    measurement=json_object((root/"measurement.json").read_bytes())
    need(measurement["identity"]==m["identity"] and
         measurement["decision"]==batch.measured_gate(measurement["samples"],measurement["neutral"]) and
         measurement["decision"]["decision"]=="PROCEED" and
         measurement["staged_decision"]==batch.measured_gate(measurement["samples"],measurement["neutral"],historical_bytes=measurement["historical_bytes"]) and
         measurement["staged_decision"]["decision"]=="PROCEED","measured gate receipt differs")
    e=json_object((root/"execution.json").read_bytes())
    need(set(e["cases"])=={c.id for c in batch.CASES} and set(e["hosted"])==roles.HOSTED and not set(e["cases"])&set(e["hosted"]),"incomplete/disjoint case inventory")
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
    roles.verify_roles(root,e,json_object((root/"original-inputs.json").read_bytes()),json_object((root/"variant-roles.json").read_bytes()))
    return m,sha(mraw),e

def bounded_read(path,limit):
    if not path.exists():return b"",True
    with path.open("rb") as f:raw=f.read(limit+1)
    return raw[:limit],len(raw)<=limit

def safe_event(r):
    if type(r) is not dict or r.get("event") not in NATIVE_EVENTS:return False
    if set(r)!=set(NATIVE_EVENTS[r["event"]].split())|{"event"}:return False
    for key,value in r.items():
        if key in ("sha256","package_sha256"):
            if type(value) is not str or not HASH.fullmatch(value):return False
        elif key in ("event","operation","phase","reason"):
            if type(value) is not str or not SAFE_ATOM.fullmatch(value):return False
        elif type(value) is not int or not 0<=value<2**64:return False
    return True

def read_events(path,limit=8*1024**2):
    raw,complete=bounded_read(path,limit)
    result=[]
    for line in raw.splitlines(keepends=True):
        if not line.startswith(b"NW191 "):continue
        if not line.endswith(b"\n"):
            complete=False;continue
        try:r=json_object(line[6:])
        except (ValueError,UnicodeError):complete=False;continue
        if not safe_event(r):complete=False;continue
        result.append(r)
    return result,complete

def events(path):
    return read_events(path)[0]

def native_session(trace):
    adapters=[r for r in trace if r["event"]=="adapter"]
    runtimes=[r for r in trace if r["event"]=="runtime"]
    if len(adapters)!=1 or len(runtimes)!=1:return None
    a,r=adapters[0],runtimes[0]
    if a["hr"] or a["feature_hr"] or a["feature_level"]<0xc000 or a["shader_model"]<0x60 or not a["nodes"] or r["hr"] or not r["major"]:
        return None
    return {"adapter":a,"runtime":r}

def session_matches(observed,expected):
    if not observed or not expected:return False
    a,b=observed["adapter"],expected["adapter"]
    keys=("hr","vendor","device","subsystem","luid_high","luid_low","software","feature_hr","feature_level",
          "shader_model","nodes","driver_query_hr","driver_high","driver_low")
    return a["driver_query_hr"]==b["driver_query_hr"]==0 and all(a[k]==b[k] for k in keys) and observed["runtime"]==expected["runtime"]

def target_tier(tier):
    return tier=="desktop_blackwell_representative"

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
    out["eligible"]=bool(out["physical_host"] and target_tier(out["device_tier"]) and out["nvidia_match"] and
                         out["windows_match"] and out["driver_match"] and adapter["software"]==0
                         and adapter["hr"]==0 and adapter["driver_query_hr"]==0 and adapter["feature_hr"]==0 and adapter["feature_level"]>=0xc000 and adapter["shader_model"]>=0x60)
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
    rows,valid=read_events(out)
    a=native_session(rows)
    need(p["exit"]==0 and p["cleanup"] and not p["log_limit"] and valid and a is not None,"native identity unavailable")
    return a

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
                if "failure" in result:continue
                result["failure"]={"code":"compute_pso_failed","shader":int(value),"hr":int(o[1],16),
                                   "removed":int(o[2],16),"stage":"init.create_pipeline"}
    first=re.search(rb"NW20_GRAPHICS_FAILURE=cue:(whole_film) resource:(\d+) phase:(whole_film_initialize) tick:(\d+) exit:(\d+)\(PipelineStateCreationFailed\)",raw)
    if first:result["startup"]={"cue":"whole_film","resource":int(first[2]),"phase":"whole_film_initialize","tick":int(first[4]),"exit":int(first[5])}
    return result

MAX_READBACK=16*1024**2


def witness_bytes(path,limit=MAX_READBACK):
    # Bound the actual read, not only a preceding stat of a mutable file.
    with path.open("rb") as f:
        data=f.read(limit+1)
    if len(data)>limit:
        raise OverflowError("witness exceeds bound")
    return data


def compare_readback(row,scratch,id_):
    expected=row["expected"]
    kind=expected["kind"]
    result={"kind":kind,"disposition":"INCOMPLETE"}
    # A missing/unreadable/oversized observation is not a semantic negative.
    # Preserve bounded identities even when a later validation rejects them.
    try:
        wanted=witness_bytes(scratch/expected["bytes"])
        result.update(expected_sha256=sha(wanted),expected_bytes=len(wanted))
    except (OSError,OverflowError):
        return dict(result,reason="expected_unavailable")
    try:
        data=witness_bytes(scratch/"work"/(id_+".bin"))
        result.update(sha256=sha(data),bytes=len(data))
    except FileNotFoundError:
        return dict(result,reason="actual_missing")
    except OSError:
        return dict(result,reason="actual_unreadable")
    except OverflowError:
        return dict(result,reason="actual_over_bound")

    # The authenticated dispatch spec determines extent independently of both
    # files. A pair of equally truncated files is not a comparable witness.
    try:
        dispatches=[op for op in roles.read_spec(scratch,row) if op[0]=="D"]
        need(len(dispatches)==1,"one expected readback")
        op=dispatches[0]
        count=int(op[2])
        need(op[4]=="work/"+id_+".bin" and 0<count<=4194304,"wrong dispatch extent")
        need((kind=="geometry" and op[1]=="geometry") or
             (kind=="words" and op[1] in ("words","trivial")),"wrong dispatch kind")
    except (ValueError,OSError,KeyError,IndexError):
        return dict(result,reason="invalid_expected_spec")
    extent=count*(36 if kind=="geometry" else 4)
    if extent>MAX_READBACK or len(wanted)!=extent:
        return dict(result,reason="invalid_expected_extent")
    if len(data)!=extent:
        return dict(result,reason="invalid_actual_extent")
    try:
        if kind=="words":
            metrics=reference.check_words(data,wanted)
        else:
            mask=witness_bytes(scratch/expected["mask"])
            if len(mask)!=count:
                return dict(result,reason="invalid_expected_mask")
            metrics=reference.compare(data,wanted,mask,neutral=row["neutral"])
    except reference.InvalidWitness as exc:
        return dict(result,reason=str(exc))
    except reference.SemanticMismatch as exc:
        return dict(result,disposition="MISMATCH",reason=str(exc))
    except (ValueError,OSError,OverflowError):
        return dict(result,reason="invalid_expected_witness")
    return dict(result,disposition="MATCH",**metrics)

def context_calls(window,ordinal):
    """Return fully paired calls in their observed completion order."""
    pending=[];ends=[];seq=-1
    for t in window:
        if t["event"]!="call":continue
        need(t["ordinal"]==ordinal and t["seq"]>seq,"foreign or reordered context call")
        seq=t["seq"]
        key=(t["operation"],t["id"],t["root"])
        if t["phase"]=="begin":
            pending.append(key)
        else:
            need(t["phase"]=="end" and pending and pending.pop()==key,"unpaired context call")
            ends.append(t)
    need(not pending,"outstanding context call")
    return ends


def ordered_calls(ends,groups):
    # Match the closed required call sequence, allowing other observed calls.
    pos=0
    for choices in groups:
        while pos<len(ends) and ends[pos]["operation"] not in choices:pos+=1
        if pos==len(ends) or ends[pos]["hr"]>=0x80000000:return False
        pos+=1
    return True


def fence_receipt(window,ordinal,exit_code=0):
    fences=[(i,t) for i,t in enumerate(window) if t["event"]=="fence" and t["ordinal"]==ordinal]
    waits=[(i,t) for i,t in enumerate(window) if t["event"]=="call" and t["operation"]=="FenceRetirement" and t["phase"]=="end"]
    if not fences or len(fences)!=len(waits):return False
    return (all(wi<fi<(waits[j+1][0] if j+1<len(waits) else len(window)) and
                ((w["hr"]>=0x80000000)==(f["exit"]!=0))
                for j,((wi,w),(fi,f)) in enumerate(zip(waits,fences,strict=True))) and
            fences[-1][1]["exit"]==exit_code)


def context_setup_receipt(prefix,plan,config):
    """Match the stock Common setup, not an arbitrary pre-INIT call list.

    The native boundary follows adapter creation and precedes INIT.
    Cue packages must use the committed route. For non-cue packages the
    adapter's allocation proof can select the aliased route (one frame slot).
    Timestamp profiling allocation is optional/nonfatal, never a substitute
    for a mandatory display or upload allocation.
    """
    marker={"event":"context_boundary","ordinal":0xffffffff,"operation":"context_setup","phase":"begin"}
    if len(prefix)<4 or [t["event"] for t in prefix[:2]]!=["runtime","adapter"]:return None
    if native_session(prefix[:2]) is None:return None
    begin=[i for i,t in enumerate(prefix) if t==marker]
    if len(begin)!=1 or prefix[-1]!={**marker,"phase":"end"}:return None
    begin=begin[0];queries=prefix[2:begin]
    if any(t["event"]!="allocation_query" or t["ordinal"]!=0xffffffff for t in queries):return None
    if not plan["present"] or config["frames_in_flight"]!=2 or config["create_window"]!=1 or config["headless"]!=0:return None
    window=prefix[begin+1:-1]
    if any(t["event"] not in ("call","budget","budget_unavailable","info_queue","dred") for t in window):return None
    ends=context_calls(window,0xffffffff)
    names=[t["operation"] for t in ends]
    aliased=names[:2]==["CreateHeap","CreateAliasedResourceHeap"]
    if aliased and (plan["cue"] or config["force_non_aliased_plan"]):return None
    # Native first asks for the alias plan, then asks again for the selected
    # non-aliased plan when falling back. Bind the last, selected pass.
    ids=plan["resource_ids"]
    if not ids or len(set(ids))!=len(ids) or [t["id"] for t in queries]!=ids*(1 if aliased else 2):return None
    allocations={t["id"]:(t["allocation_bytes"],t["alignment"]) for t in queries[-len(ids):]}
    if any(not 0<size<2**64-1 or alignment<=0 or alignment&(alignment-1) or size%alignment
           for size,alignment in allocations.values()):return None
    wanted=["CreateHeap","CreateAliasedResourceHeap"] if aliased else []
    wanted+=["CreateCommandQueue","CreateSwapChainForHwnd","QuerySwapChain3",
             "CreateDescriptorHeap.swapchain_rtv","CreateDescriptorHeap.cbv_srv_uav",
             "GetSwapChainBuffer","CreateRenderTargetView","GetSwapChainBuffer","CreateRenderTargetView",
             "CreateCommittedResource.display","CreateUnorderedAccessView"]
    if plan["sampler"]:wanted.append("CreateDescriptorHeap.sampler")
    if plan["package_rtv"]:wanted.append("CreateDescriptorHeap.package_rtv")
    if plan["package_dsv"]:wanted.append("CreateDescriptorHeap.package_dsv")
    wanted+=["CreateRootSignature","CreateComputePipelineState","CreateFence","CreateFenceEvent"]
    for _ in range(1 if aliased else config["frames_in_flight"]):
        wanted+=["CreateCommandAllocator","CreateCommandList","CloseSetupCommandList"]
        if plan["upload"]:wanted.append("CreateCommittedResource.frame_upload")
    if names[:len(wanted)]!=wanted or any(t["hr"]>=0x80000000 for t in ends[:len(wanted)]):return None
    optional=ends[len(wanted):]
    if optional:
        if [t["operation"] for t in optional] not in (["CreateQueryHeap"],["CreateQueryHeap","CreateCommittedResource.timestamp"]):return None
        if len(optional)==2 and optional[0]["hr"]>=0x80000000:return None
    # Except the actual nested placed-heap helper, setup calls are
    # sequential pairs; matching only completion order would allow a
    # fabricated nested/reordered setup.
    expected_pairs=[("CreateAliasedResourceHeap","begin"),("CreateHeap","begin"),
                    ("CreateHeap","end"),("CreateAliasedResourceHeap","end")] if aliased else []
    expected_pairs += [(name,phase) for name in names[2 if aliased else 0:] for phase in ("begin","end")]
    calls=[t for t in window if t["event"]=="call"]
    if [(t["operation"],t["phase"]) for t in calls]!=expected_pairs or any(t["id"] or t["root"] for t in calls):return None
    return {"aliased":aliased,"indirect_signature":False,"allocations":allocations}


def dispatch_fence_receipt(window,ordinal,exit_code=0):
    """Require the same dispatch's own signal value and synchronous wait."""
    def indices(event,operation=None,phase=None):
        return [(i,t) for i,t in enumerate(window) if t["event"]==event and
                (operation is None or t.get("operation")==operation) and
                (phase is None or t.get("phase")==phase)]
    matches=[indices("call","ExecuteCommandLists","begin"),indices("call","ExecuteCommandLists","end"),
             indices("call","Signal","begin"),indices("call","Signal","end"),
             indices("dispatch_signal"),indices("call","DispatchFenceRetirement","begin"),
             indices("call","DispatchFenceRetirement","end"),indices("dispatch_fence")]
    if any(len(x)!=1 for x in matches):return False
    positions,rows=zip(*(x[0] for x in matches),strict=True)
    if list(positions)!=sorted(set(positions)) or any(t["ordinal"]!=ordinal for t in rows):return False
    _,submit,_,signal,value,_,wait,retired=rows
    return (submit["hr"]<0x80000000 and signal["hr"]<0x80000000 and
            value["value"]==retired["value"] and value["value"]>0 and
            retired["exit"]==exit_code and ((wait["hr"]>=0x80000000)==(exit_code!=0)))


RETAINED_CHAIN=[{"CloseRetainedCommandList"},{"ExecuteRetainedCommandLists"},{"SignalRetained"},{"FenceRetirement"}]
FRAME_CHAIN=[{"ExecuteCommandLists"},{"Present"},{"Signal"},{"FenceRetirement"}]
CALL_EXITS={"CreateRootSignature":{41},"CreateComputePipelineState":{42},"CreateGraphicsPipelineState":{42},
            "CreateCommandSignature":{42},"CreateCommittedResource":{33},"CreatePlacedResource":{33},
            "CloseRetainedCommandList":{34},"ResetRetainedAllocator":{34},"ResetRetainedCommandList":{34},
            "SignalRetained":{52},"Signal":{52},"Present":{35,51},"FenceRetirement":{50,51,52},
            "DispatchFenceRetirement":{50,51,52}}


def scoped_failure(window,ends,exit_code,allowed,*,groups=(),diagnostics=None,payload=None):
    failures=[t for t in ends if t["hr"]>=0x80000000]
    if len(failures)!=1:return False
    f=failures[0];op=f["operation"]
    if op not in allowed or exit_code not in CALL_EXITS.get(op,set()):return False
    # The failing operation must be reached through the expected earlier
    # calls in this same scope, not merely appear somewhere in the trace.
    positions=[i for i,g in enumerate(groups) if op in g]
    before=ends[:ends.index(f)]
    if positions:
        if not any(ordered_calls(before,groups[:i]) for i in positions):return False
    elif op=="CreateCommandSignature":
        if not ordered_calls(before,groups):return False
    elif op!="FenceRetirement":return False
    if op=="FenceRetirement":
        return fence_receipt(window,f["ordinal"],exit_code)
    if op=="DispatchFenceRetirement":
        return dispatch_fence_receipt(window,f["ordinal"],exit_code)
    if op=="CreateComputePipelineState":
        x=(diagnostics or {}).get("failure",{})
        return bool(payload and x.get("shader")==payload["id"] and x.get("hr")==f["hr"] and x.get("removed")==f["removed"])
    return True


def context_instruction(row,window,live,objects,setup,exit_code,diagnostics):
    ordinal=row["ordinal"];name=row["operation"]
    ends=context_calls(window,ordinal)
    payloads=[t for t in window if t["event"]=="payload"]
    expected=row["payloads"]
    if payloads!=expected[:len(payloads)]:return False
    if any(t["event"] in ("instruction","context_boundary","context_init","context_frame","completed","release","allocation_query") for t in window):return False
    creations=[t for t in window if t["event"]=="object"]
    reuse=[t for t in window if t["event"]=="reuse"]
    res=[t for t in window if t["event"]=="resource"]
    creation_calls={"CreateRootSignature","CreateComputePipelineState","CreateGraphicsPipelineState",
                    "CreateCommandSignature","CreateCommittedResource","CreatePlacedResource","CreateSampler"}
    want_creations={
        "init.create_root_signature":{"CreateRootSignature"},
        "init.create_pipeline":{"CreateComputePipelineState"},
        "init.create_graphics_pipeline":{"CreateGraphicsPipelineState","CreateCommandSignature"},
        "init.create_graphics_pipeline_state":{"CreateGraphicsPipelineState","CreateCommandSignature"},
        "init.create_resource":{"CreateCommittedResource","CreatePlacedResource","CreateSampler"},
    }.get(name,set())
    observed_creations=[t["operation"] for t in ends if t["operation"] in creation_calls]
    if not set(observed_creations)<=want_creations or len(observed_creations)!=len(set(observed_creations)):
        return False
    if any(t["operation"]=="release" for t in creations):return False
    if name!="init.dispatch" and any(t["event"] in ("dispatch_signal","dispatch_fence") or
            t.get("operation")=="DispatchFenceRetirement" for t in window):return False
    groups=[];allowed=set()
    if row["retained_flush"]:
        groups+=RETAINED_CHAIN
        allowed.update(x for g in RETAINED_CHAIN for x in g)
    if name=="init.create_root_signature":
        groups.append({"CreateRootSignature"});allowed.add("CreateRootSignature")
    elif name=="init.create_pipeline":
        if len(payloads)!=1 or len(reuse)!=1:
            # The preceding retained-list flush can fail before reaching this
            # instruction's own creation. Do not invent a compute result.
            return bool(exit_code and row["retained_flush"] and not payloads and not reuse and not creations and
                        scoped_failure(window,ends,exit_code,allowed,groups=groups))
        p=payloads[0];u=reuse[0]
        if (u["ordinal"],u["id"],u["root"])!=(ordinal,p["id"],p["root"]) or u["reused"] not in (0,1):return False
        key=(p["root"],row["target"],p["bytes"],p["sha256"])
        prior=live.get(key)
        if bool(prior)!=bool(u["reused"]):return False
        if not prior:
            groups.append({"CreateComputePipelineState"});allowed.add("CreateComputePipelineState")
        elif any(t["operation"]=="CreateComputePipelineState" for t in ends):return False
        if exit_code:
            failing=[t for t in ends if t["hr"]>=0x80000000]
            return (not creations and len(failing)==1 and window.index(p)<window.index(failing[0]) and
                    window.index(u)<window.index(failing[0]) and
                    scoped_failure(window,ends,exit_code,allowed,groups=groups,diagnostics=diagnostics,payload=p))
        if len(creations)!=1:return False
        o=creations[0]
        if (o["ordinal"],o["operation"],o["id"],o["reused"])!=(ordinal,"compute",p["id"],u["reused"]):return False
        if not o["object_id"] or (prior is not None and prior!=o["object_id"]) or (prior is None and o["object_id"] in objects):return False
        if window.index(p)>window.index(u) or window.index(u)>window.index(o):return False
        if not prior:
            matching=[t for t in ends if t["operation"]=="CreateComputePipelineState"]
            if len(matching)!=1 or not window.index(u)<window.index(matching[0])<window.index(o):return False
        live[key]=o["object_id"];objects.add(o["object_id"])
    elif name in ("init.create_graphics_pipeline","init.create_graphics_pipeline_state"):
        groups.append({"CreateGraphicsPipelineState"});allowed.add("CreateGraphicsPipelineState")
        if not setup["indirect_signature"]:
            groups.append({"CreateCommandSignature"});allowed.add("CreateCommandSignature")
        elif "CreateCommandSignature" in observed_creations:return False
        if not exit_code:
            if len(creations)!=1 or len(payloads)!=2:return False
            o=creations[0]
            if (o["ordinal"],o["operation"],o["id"],o["reused"])!=(ordinal,"graphics",payloads[0]["id"],0) or not o["object_id"] or o["object_id"] in objects:return False
            matching=[t for t in ends if t["operation"]=="CreateGraphicsPipelineState"]
            if len(matching)!=1 or window.index(matching[0])>=window.index(o):return False
            signature=[t for t in ends if t["operation"]=="CreateCommandSignature"]
            if not setup["indirect_signature"]:
                begin=[t for t in window if t["event"]=="call" and t["operation"]=="CreateCommandSignature" and t["phase"]=="begin"]
                if len(signature)!=1 or len(begin)!=1 or signature[0]["hr"]>=0x80000000 or window.index(o)>=window.index(begin[0]):return False
                setup["indirect_signature"]=True
            objects.add(o["object_id"])
    elif name=="init.create_resource":
        resource=row["resource"]
        if resource["sampler"]:
            groups.append({"CreateSampler"})
            if res:return False
        else:
            placed=setup["aliased"] and resource["placed"] is not None
            expected_desc=resource["placed"] if placed else resource["committed"]
            groups.append({"CreatePlacedResource"} if placed else {"CreateCommittedResource"});allowed.update(groups[-1])
            if len(res)!=1 or res[0]["ordinal"]!=ordinal or res[0]["id"]!=resource["id"]:return False
            observed=res[0]
            if any(observed[k]!=v for k,v in expected_desc.items()):return False
            if (observed["allocation_bytes"],observed["alignment"])!=setup["allocations"].get(resource["id"]):return False
            # Independently decoded base-level storage is a lower bound,
            # even if a forged query and creation record agree on a size.
            # Adapter alignment/padding still comes from the actual query.
            texel_bytes={2:16,6:12,10:8,16:8,24:4,26:4,28:4,34:4,39:4,40:4,
                         41:4,42:4,45:4,54:2,61:1,87:4}
            minimum=expected_desc["width"]
            if expected_desc["dimension"]!=1:
                minimum*=expected_desc["height"]*expected_desc["depth_or_array"]*texel_bytes.get(expected_desc["format"],1)
            if observed["allocation_bytes"]<minimum:return False
    elif name in ("init.dispatch","init.upload_resource","init.upload_history_state"):
        groups.extend([{"ExecuteCommandLists"},{"Signal"}]);allowed.add("Signal")
        if name=="init.dispatch":
            groups.append({"DispatchFenceRetirement"});allowed.add("DispatchFenceRetirement")
            failing=[t for t in ends if t["hr"]>=0x80000000]
            if not exit_code or (len(failing)==1 and failing[0]["operation"]=="DispatchFenceRetirement"):
                if not dispatch_fence_receipt(window,ordinal,exit_code):return False
                if row["retained_flush"]:
                    if not fence_receipt(window,ordinal):return False
                    if max(i for i,t in enumerate(window) if t["event"]=="fence")>=next(i for i,t in enumerate(window)
                            if t["event"]=="call" and t["operation"]=="ExecuteCommandLists" and t["phase"]=="begin"):return False
            elif any(t["event"] in ("dispatch_signal","dispatch_fence") or t.get("operation")=="DispatchFenceRetirement"
                     for t in window):return False
    elif name=="init.execute_indirect":
        if not setup["indirect_signature"]:return False
    elif name=="init.set_render_targets":
        groups.extend([{"ResetRetainedAllocator"},{"ResetRetainedCommandList"}])
        allowed.update(("ResetRetainedAllocator","ResetRetainedCommandList","FenceRetirement"))
    if name!="init.create_pipeline" and reuse:return False
    if name not in ("init.create_pipeline","init.create_graphics_pipeline","init.create_graphics_pipeline_state") and creations:return False
    if name!="init.create_resource" and res:return False
    if exit_code:
        failing=[t for t in ends if t["hr"]>=0x80000000]
        if len(failing)!=1:return False
        if name in ("init.create_root_signature","init.create_graphics_pipeline","init.create_graphics_pipeline_state"):
            if failing[0]["operation"] not in {x for g in RETAINED_CHAIN for x in g}:
                if payloads!=expected or any(window.index(p)>window.index(failing[0]) for p in payloads):return False
        if res and window.index(res[0])>window.index(failing[0]):return False
        if failing[0]["operation"]=="CreateCommandSignature":
            if len(creations)!=1 or len(payloads)!=2:return False
            o=creations[0]
            graphics=[t for t in ends if t["operation"]=="CreateGraphicsPipelineState" and t["hr"]<0x80000000]
            begin=[t for t in window if t["event"]=="call" and t["operation"]=="CreateCommandSignature" and t["phase"]=="begin"]
            if ((o["ordinal"],o["operation"],o["id"],o["reused"])!=(ordinal,"graphics",payloads[0]["id"],0) or
                    not o["object_id"] or o["object_id"] in objects or len(graphics)!=1 or len(begin)!=1 or
                    not window.index(graphics[0])<window.index(o)<window.index(begin[0])):return False
        elif failing[0]["operation"]=="CreateGraphicsPipelineState" and creations:return False
        return scoped_failure(window,ends,exit_code,allowed,groups=groups)
    if payloads!=expected or any(t["hr"]>=0x80000000 for t in ends):return False
    if name=="init.create_resource":
        if len(observed_creations)!=1:return False
        if res:
            creation=next(t for t in ends if t["operation"]==observed_creations[0])
            if window.index(res[0])>=window.index(creation):return False
    if not ordered_calls(ends,groups):return False
    if row["retained_flush"] and not fence_receipt(window,ordinal):return False
    # Creation payloads must precede their API result; creation and reuse
    # receipts are never borrowed from another instruction window.
    for p in payloads:
        operation={"root":"CreateRootSignature","compute":"CreateComputePipelineState",
                   "vertex":"CreateGraphicsPipelineState","pixel":"CreateGraphicsPipelineState"}[p["operation"]]
        matching=[t for t in window if t["event"]=="call" and t["operation"]==operation and t["phase"]=="begin"]
        if matching and (len(matching)!=1 or window.index(p)>=window.index(matching[0])):return False
    return True


def context_receipt(id_,trace,exit_code,scratch,diagnostics):
    """Accept only a complete ordered stock INIT prefix and same-frame receipt."""
    try:
        role="P1" if id_=="C01" else "P0"
        original=json_object((scratch/"original-inputs.json").read_bytes())["profiles"][role+"/FHD"]
        route=json_object((scratch/"context-route.json").read_bytes())
        plan=original["context_plan"];expected=plan["instructions"]
        configs=[i for i,t in enumerate(trace) if t["event"]=="context_config"]
        init=[i for i,t in enumerate(trace) if t["event"]=="context_init"]
        if len(configs)!=1 or len(init)!=1 or configs[0]>=init[0] or trace[configs[0]]!=route["runtime"][role]:return False
        terminal=trace[init[0]]["exit"]
        if terminal and terminal!=exit_code:return False
        seq=[t["seq"] for t in trace if t["event"]=="call"]
        if any(a>=b for a,b in zip(seq,seq[1:])):return False
        body=trace[configs[0]+1:init[0]]
        starts=[i for i,t in enumerate(body) if t["event"]=="instruction" and t["phase"]=="begin"]
        if not starts or len(starts)>len(expected):return False
        setup=context_setup_receipt(body[:starts[0]],plan["setup"],trace[configs[0]])
        if setup is None:return False
        # ReleasePlatform emits the already-created PSO release records after
        # an INIT failure and before context_init. They are cleanup, not
        # additional reached INIT instructions or successful creation evidence.
        if terminal:
            while body and body[-1]["event"]=="object" and body[-1]["operation"]=="release":body.pop()
        live={};objects=set();end_of_last=0
        for index,start in enumerate(starts):
            row=expected[index]
            stop=starts[index+1] if index+1<len(starts) else len(body)
            end=[i for i in range(start+1,stop) if body[i]["event"]=="instruction"]
            if len(end)!=1:return False
            finish=end[0];end_of_last=finish+1
            def matches(t,phase):
                return (t["phase"]==phase and t["ordinal"]==index==row["ordinal"] and
                        t["operation"]==row["operation"] and t["sha256"]==row["sha256"] and
                        [t["operand0"],t["operand1"],t["operand2"]]==row["operands"])
            if not matches(body[start],"begin") or not matches(body[finish],"end"):return False
            if index+1<len(starts) and finish+1!=stop:return False
            last=index+1==len(starts)
            tail=body[finish+1:] if last else []
            failed_here=terminal if last and not tail else 0
            if not context_instruction(row,body[start+1:finish],live,objects,setup,failed_here,diagnostics):return False
        tail=body[end_of_last:]
        if terminal and not tail:
            return not any(t["event"] in ("context_frame","context_boundary","completed") for t in trace[init[0]+1:])
        if len(starts)!=len(expected) or not tail:return False
        n=len(expected)
        begin={"event":"context_boundary","ordinal":n,"operation":"init_tail","phase":"begin"}
        end={**begin,"phase":"end"}
        if tail[0]!=begin:return False
        if any(t["event"] in ("dispatch_signal","dispatch_fence") or t.get("operation")=="DispatchFenceRetirement" for t in tail):return False
        if terminal:
            ends=context_calls(tail[1:],n)
            allowed={"FenceRetirement","SignalRetained","CloseRetainedCommandList"}
            groups=(RETAINED_CHAIN if plan["tail_retained_flush"] else [])+[{"FenceRetirement"}]
            return end not in tail and scoped_failure(tail[1:],ends,terminal,allowed,groups=groups) and not any(
                t["event"] in ("context_frame","completed") for t in trace[init[0]+1:])
        if tail[-1]!=end:return False
        ends=context_calls(tail[1:-1],n)
        if any(t["hr"]>=0x80000000 for t in ends):return False
        groups=(RETAINED_CHAIN if plan["tail_retained_flush"] else [])+[{"FenceRetirement"}]
        if not ordered_calls(ends,groups) or not fence_receipt(tail,n):return False
        after=trace[init[0]+1:]
        marker={"event":"context_boundary","ordinal":0xffffffff,"operation":"frame_tick0","phase":"begin"}
        if not after or after[0]!=marker:return False
        finish=[i for i,t in enumerate(after) if t=={**marker,"phase":"end"}]
        if len(finish)!=1:return False
        i=finish[0];window=after[1:i]
        frames=[t for t in after if t["event"]=="context_frame"]
        if len(frames)!=1 or i+1>=len(after) or after[i+1]!=frames[0] or frames[0]["exit"]!=exit_code:return False
        if any(t["event"] in ("instruction","context_init","context_frame","context_boundary","payload","resource","object","completed","dispatch_signal","dispatch_fence") or
               t.get("operation")=="DispatchFenceRetirement" for t in window):return False
        ends=context_calls(window,0xffffffff)
        frame=frames[0]
        if exit_code:
            presents=[t for t in ends if t["operation"]=="Present"]
            if len(presents)>1 or frame["presented"]!=sum(t["hr"]==0 for t in presents):return False
            return scoped_failure(window,ends,exit_code,{"Present","Signal","FenceRetirement"},groups=FRAME_CHAIN) and not any(t["event"]=="completed" for t in after)
        if (frame["presented"],frame["native"],frame["width"],frame["height"],frame["software"])!=(1,1,1920,1080,0):return False
        if not ordered_calls(ends,FRAME_CHAIN) or not fence_receipt(window,0xffffffff):return False
        if any(t["hr"]>=0x80000000 for t in ends):return False
        if [t["operation"] for t in ends if t["operation"] in ("ExecuteCommandLists","Present","Signal","FenceRetirement")]!=[
                "ExecuteCommandLists","Present","Signal","FenceRetirement"]:return False
        return sum(t["event"]=="completed" for t in after)==1 and after[-1]=={"event":"completed"}
    except (ValueError,KeyError,IndexError,TypeError,OSError):
        return False

def atomic_json(path,value):
    raw=(json.dumps(value,sort_keys=True,allow_nan=False)+"\n").encode("utf-8")
    tmp=path.with_suffix(path.suffix+".tmp")
    with tmp.open("wb") as f:
        f.write(raw);f.flush();os.fsync(f.fileno())
    tmp.replace(path)

def valid_process(p):
    keys={"exit","timeout","log_limit","cleanup","elapsed_seconds","total_processes"}
    return (isinstance(p,dict) and set(p)==keys and all(type(p[k]) is bool for k in ("timeout","log_limit","cleanup"))
            and (p["exit"] is None or type(p["exit"]) is int and 0<=p["exit"]<2**32)
            and type(p["total_processes"]) is int and 0<=p["total_processes"]<2**32
            and type(p["elapsed_seconds"]) in (int,float) and math.isfinite(p["elapsed_seconds"]) and p["elapsed_seconds"]>=0)

def trace_edges(result,trace):
    outstanding=[]
    for r in trace:
        if r["event"]!="call":continue
        key=(r["ordinal"],r["operation"],r["id"],r["root"])
        if r["phase"]=="begin":outstanding.append((key,r))
        elif r["phase"]=="end":
            for i in range(len(outstanding)-1,-1,-1):
                if outstanding[i][0]==key:
                    outstanding.pop(i);break
            if r["hr"]>=0x80000000 and "first_failed_call" not in result:result["first_failed_call"]=r
    if outstanding:result["outstanding_call"]=outstanding[-1][1]

def partial(id_,private,reason):
    """Recover a bounded valid prefix even if the child or parsing was interrupted."""
    out=private/"logs"/(id_+".out");err=private/"logs"/(id_+".err")
    trace,valid=read_events(out)
    a,_=bounded_read(out,8*1024**2);b,_=bounded_read(err,2*1024**2)
    result={"id":id_,"status":"INTERRUPTED" if reason=="interrupted" else "FAIL","reason":reason,
            "trace":trace,"trace_complete":valid,"physical_eligible":False,"receipt_complete":False,
            "ordinary":original_diagnostics(a+b)}
    process=private/"logs"/(id_+".process.json")
    if process.is_file():
        try:
            p=json_object(process.read_bytes())
            if valid_process(p):result["process"]=p
        except (ValueError,OSError):pass
    trace_edges(result,trace)
    return result

def controls_for(id_,records):
    """Do not stop later experiments; make their interpretation conditional."""
    by={r["id"]:r for r in records}
    def ok(i,key):return by.get(i,{}).get("status")=="PASS" and bool(by[i].get(key)) and bool(by[i].get("receipt_complete"))
    hw=all(ok(i,"physical_eligible") for i in ("I01","I02"))
    neutral=all(ok(i,"physical_eligible") for i in ("N01","N02","N03"))
    return {"hardware_controls_passed":hw,"neutral_controls_passed":neutral,"warp_control_passed":ok("D03","warp_eligible")}

def classify(id_,row,scratch,private,p,session,physical,controls):
    need(valid_process(p),"invalid process receipt")
    out=private/"logs"/(id_+".out");err=private/"logs"/(id_+".err")
    result={"id":id_,"process":p,"status":"FAIL","physical_eligible":False,"receipt_complete":False}
    raw,a=bounded_read(out,8*1024**2);stderr,b=bounded_read(err,2*1024**2)
    if row["kind"]=="ordinary":
        o=original_diagnostics(raw+stderr);result["ordinary"]=o
        result["identity_strength"]="original_exe_partial_identity"
        if "adapter" in o and session:
            x=o["adapter"];adapter=session["adapter"]
            result["ordinary_identity_matches"]=bool(physical.get("eligible") and x["vendor"]==adapter["vendor"]
                and x["device"]==adapter["device"] and x["driver"]==physical.get("windows_driver") and x["build"]==physical.get("os_build"))
        shader=85 if id_=="H02" else 112
        result["receipt_complete"]=bool(a and b and p["cleanup"] and not p["log_limit"] and not p["timeout"] and p["exit"]==42
            and o.get("failure",{}).get("shader")==shader and o.get("failure",{}).get("hr",0)>=0x80000000
            and o.get("startup",{}).get("tick")==0 and o.get("startup",{}).get("exit")==42)
        if p["timeout"] and p["cleanup"] and not o.get("failure"):result["status"]="ALIVE_UNVERIFIED"
        elif p["timeout"]:result["status"]="TIMEOUT"
        return result
    trace,valid=read_events(out);result["trace"]=trace;result["trace_complete"]=valid and a and b
    trace_edges(result,trace)
    observed=native_session(trace);route_ok=False
    if observed:
        adapter=observed["adapter"]
        if row["kind"]=="probe" and row["argv"][1]=="WARP":
            route_ok=bool(adapter["software"]) and (session is None or observed["runtime"]==session["runtime"])
            result["warp_eligible"]=route_ok and bool(controls["warp_control_passed"] or id_=="D03" or id_.startswith("host-"))
        else:
            route_ok=session_matches(observed,session)
            result["physical_eligible"]=route_ok and bool(physical.get("eligible"))
    result["route_matches"]=route_ok
    # Original archived DXIL validation is independent of observed PSO outcome.
    validation_path=scratch/"archived-dxil-validation.json"
    if validation_path.is_file():
        validators=json_object(validation_path.read_bytes())
        result["archived_dxil_validation"]={t["sha256"]:validators[t["sha256"]] for t in trace if t["event"]=="payload" and t["sha256"] in validators}
    if row["kind"]=="context":result["ordinary"]=original_diagnostics(raw+stderr)
    if p["timeout"]:
        result["status"]="TIMEOUT";return result
    if not p["cleanup"] or p["log_limit"] or not result["trace_complete"]:return result
    if p["exit"]==3 and any(r["event"]=="unsupported" and r["reason"]=="debug_layer_unavailable" for r in trace) and id_ in ("D01","D02"):
        result["status"]="UNSUPPORTED";result["receipt_complete"]=True;return result
    try:
        if row["kind"]=="context":
            complete=context_receipt(id_,trace,p["exit"],scratch,result["ordinary"])
        else:
            complete=roles.probe_receipt(scratch,row,trace,p["exit"])
    except (ValueError,OSError,KeyError,IndexError):
        complete=False
    result["receipt_complete"]=complete
    if not complete or p["exit"]!=0:return result
    if row.get("expected"):
        observed=compare_readback(row,scratch,id_)
        result["readback"]=observed
        if observed["disposition"]!="MATCH":
            result["readback_error"]=observed["reason"]
            result["receipt_complete"]=observed["disposition"]=="MISMATCH"
            return result
    # Factual outcome is independent of physical interpretation.
    result["status"]="PASS"
    return result

def annotate(id_,r,controls):
    r["controls"]=controls
    r["hardware_interpretation_eligible"]=bool(r.get("receipt_complete") and r.get("physical_eligible") and
        (id_ in ("I01","I02") or controls["hardware_controls_passed"]))
    r["representation_interpretation_eligible"]=bool(r["hardware_interpretation_eligible"] and controls["neutral_controls_passed"] and id_.startswith("R"))
    return r

def execute(id_,row,scratch,private,cap,session,physical,warp_control):
    # The original signature is retained for hosted smoke; actual runs pass
    # the complete dependency state rather than a single WARP boolean.
    controls=warp_control if isinstance(warp_control,dict) else {"hardware_controls_passed":False,"neutral_controls_passed":False,"warp_control_passed":bool(warp_control)}
    if row["kind"]=="unavailable":return annotate(id_,{"id":id_,"status":"NOT_AVAILABLE","reason":row["reason"]},controls)
    if row["kind"]=="byte_identity":return annotate(id_,{"id":id_,"status":"ALIAS_BYTE_EQUAL","proof":row["proof"],"receipt_complete":True},controls)
    start=time.monotonic()
    out=private/"logs"/(id_+".out");err=private/"logs"/(id_+".err")
    argv=[scratch/row["argv"][0],*row["argv"][1:]]
    cwd=argv[0].parent if row["kind"]=="ordinary" else scratch
    # Reserve time for parsing and durable receipt within the case cap.
    p=contained(argv,cwd,out,err,cap=cap-3,log_cap=8*1024**2 if row["kind"]=="context" else 2*1024**2)
    atomic_json(private/"logs"/(id_+".process.json"),p)
    r=classify(id_,row,scratch,private,p,session,physical,controls)
    if time.monotonic()-start>cap:
        r.update(status="TIMEOUT",reason="case_collection_deadline",receipt_complete=False)
    return annotate(id_,r,controls)

def execute_matrix(e,scratch,private,session,physical,deadline,*,clock=time.monotonic,runner=execute):
    """Closed order, core first, durable first observation and explicit omissions."""
    records=[];interrupted=False;journal=private/"journal.jsonl"
    for i,c in enumerate(batch.CASES):
        row=e["cases"][c.id];controls=controls_for(c.id,records)
        left=deadline-clock()-batch.FINALIZATION
        # Reserve all remaining core caps before spending any optional time.
        core_remaining=sum(x.cap for x in batch.CASES[i+1:batch.CORE_COUNT])
        if row["kind"] not in ("unavailable","byte_identity") and (left<c.cap or (i>=batch.CORE_COUNT and left<c.cap+core_remaining)):
            r={"id":c.id,"status":"NOT_RUN","reason":"deadline"}
        else:
            print(f"NW191 [{i+1}/{len(batch.CASES)}] {c.id} {c.operation}",flush=True)
            append(journal,{"type":"start","id":c.id})
            try:
                r=runner(c.id,row,scratch,private,c.cap,session,physical,controls)
            except KeyboardInterrupt:
                r=annotate(c.id,partial(c.id,private,"interrupted"),controls);interrupted=True
            except (ValueError,OSError,KeyError,OverflowError,RuntimeError):
                r=annotate(c.id,partial(c.id,private,"execution_or_evidence_error"),controls)
        records.append(r);append(journal,{"type":"terminal","result":r})
        if interrupted:break
    return records,interrupted

def validate_recovery_header(private,header,identity,digest):
    need(type(header) is dict and set(header)=={"bundle_manifest_sha256","identity","session","physical_identity","preflight_seconds"}
         and header["bundle_manifest_sha256"]==digest and header["identity"]==identity,"recovery source differs")
    session=header["session"]
    if session is not None:
        need(type(session) is dict and set(session)=={"adapter","runtime"} and all(safe_event(x) for x in session.values())
             and native_session(list(session.values()))==session,"invalid recovered native identity")
        trace,valid=read_events(private/"logs/identity.out")
        need(valid and native_session(trace)==session,"recovered native identity differs from original trace")
    physical=header["physical_identity"]
    bools={"eligible","physical_host","host_available","hypervisor_measured","vbs_explained","identity_complete",
           "nvidia_match","windows_match","driver_match","dxgi_driver_match"}
    strings={"reason":{"preflight_incomplete","identity_unavailable","nondefault_adapter_override_present"},
             "nvidia_error":{"ValueError","OSError","ParseError","UnicodeError","TypeError","RuntimeError","telemetry_unavailable"},
             "windows_error":{"telemetry_unavailable"}}
    need(type(physical) is dict and "eligible" in physical,"invalid recovered physical identity")
    for k,v in physical.items():
        valid=(k in bools and type(v) is bool or k in strings and v in strings[k] or
            k=="device_tier" and (v is None or v in devices.PHYSICAL_DEVICE_TIERS) or
            k=="os_build" and type(v) is int and 0<v<2**32 or
            k in ("nvidia_driver","windows_driver") and type(v) is str and bool(re.fullmatch(r"\d+(?:\.\d+){1,3}",v)))
        need(valid,"invalid recovered physical field")
    if physical["eligible"]:
        need(session is not None and target_tier(physical.get("device_tier")) and all(physical.get(k) is True for k in (
            "physical_host","nvidia_match","windows_match","driver_match","dxgi_driver_match")),"recovered physical eligibility differs")
        need(devices.physical_device_tier(session["adapter"]["vendor"],session["adapter"]["device"])==physical["device_tier"],"recovered physical tier differs")
    seconds=header["preflight_seconds"]
    need(type(seconds) in (int,float) and math.isfinite(seconds) and seconds>=0,"invalid recovered preflight time")


def recover_records(private,e,session,physical):
    """Replay the durable journal, reclassifying terminal native receipts from
    the original bounded logs rather than trusting arbitrary recovered JSON."""
    journal=private/"journal.jsonl"
    need(journal.is_file(),"recovery journal missing")
    raw,valid=bounded_read(journal,128*1024**2)
    need(valid,"recovery journal exceeds bound")
    records=[];pending=None
    for line in raw.splitlines(keepends=True):
        if not line.endswith(b"\n"):break # only an incomplete trailing record
        r=json_object(line);need(type(r) is dict,"invalid journal record")
        need(len(records)<len(batch.CASES),"journal extends beyond matrix")
        id_=batch.CASES[len(records)].id
        if r.get("type")=="start":
            need(r=={"type":"start","id":id_} and pending is None,"invalid duplicate or out-of-order START")
            pending=id_;continue
        need(set(r)=={"type","result"} and r["type"]=="terminal","invalid journal record type")
        result=r["result"];need(result["id"]==id_,"journal terminal order differs")
        controls=controls_for(id_,records)
        row=e["cases"][id_]
        if result["status"]=="NOT_RUN":
            want={"id":id_,"status":"NOT_RUN","reason":"deadline"};need(pending is None,"started case marked not-run")
        else:
            need(pending==id_,"terminal missing START")
            if row["kind"]=="unavailable":want=annotate(id_,{"id":id_,"status":"NOT_AVAILABLE","reason":row["reason"]},controls)
            elif row["kind"]=="byte_identity":want=annotate(id_,{"id":id_,"status":"ALIAS_BYTE_EQUAL","proof":row["proof"],"receipt_complete":True},controls)
            elif result.get("reason") in ("interrupted","execution_or_evidence_error"):
                want=annotate(id_,partial(id_,private,result["reason"]),controls)
            else:
                p=json_object((private/"logs"/(id_+".process.json")).read_bytes())
                want=classify(id_,row,private/"scratch",private,p,session,physical,controls)
                if result.get("reason")=="case_collection_deadline":
                    want.update(status="TIMEOUT",reason="case_collection_deadline",receipt_complete=False)
                want=annotate(id_,want,controls)
        need(result==want,"journal terminal differs from independently recovered evidence")
        records.append(want);pending=None
    if pending:records.append(annotate(pending,partial(pending,private,"interrupted"),controls_for(pending,records)))
    return records

def verify_result_zip(path,expected):
    with zipfile.ZipFile(path) as z:
        need(len(z.namelist())==len(set(z.namelist())) and set(z.namelist())==set(expected)|{"SHA256.json"},"result ZIP inventory mismatch")
        need(json_object(z.read("SHA256.json"))==expected,"result ZIP sealed inventory differs")
        for name,h in expected.items():need(sha(z.read(name))==h,"result ZIP member differs")

def seal(private,manifest_hash,identity,physical,records,*,interrupted=False,output=None,deadline=None,preflight_elapsed=0,clock=time.monotonic):
    started=clock()
    finish=min(started+batch.FINALIZATION,deadline) if deadline is not None else started+batch.FINALIZATION
    need(len(records)==len({r["id"] for r in records}) and all(r["id"] in {c.id for c in batch.CASES} for r in records),"invalid terminal record inventory")
    ordered=[dict(next((r for r in records if r["id"]==c.id),{"id":c.id,"status":"NOT_RUN","reason":"interrupted" if interrupted else "deadline"})) for c in batch.CASES]
    # Complete factual evidence is distinct from eligible interpretation.
    complete=all(r.get("receipt_complete",False) for r in ordered[:batch.CORE_COUNT])
    controls=controls_for("",ordered)
    qualified=complete and controls["hardware_controls_passed"] and controls["neutral_controls_passed"] and all(
        r.get("status")=="UNSUPPORTED" or r.get("ordinary_identity_matches") or r.get("hardware_interpretation_eligible") or r.get("warp_eligible")
        for r in ordered[:batch.CORE_COUNT])
    output=output or private.parent/("retained-pso-results-"+private.name.removeprefix("nw191-private-")+".zip")
    tmp=output.with_suffix(".tmp")
    # Keep a bounded, independently hashed set of actually observed readbacks.
    retained={};total=0
    for r in ordered:
        if "readback" not in r:continue
        observation=r["readback"]
        if observation["disposition"] not in ("MATCH","MISMATCH"):
            r["readback_retention"]="not_comparable";continue
        p=private/"scratch/work"/(r["id"]+".bin")
        if clock()>=finish-30 or observation["bytes"]>MAX_READBACK or total+observation["bytes"]>32*1024**2:
            r["readback_retention"]="not_retained_bound";complete=False;continue
        try:
            data=witness_bytes(p,limit=observation["bytes"])
        except (OSError,OverflowError):
            r["readback_retention"]="not_retained_missing_or_changed";complete=False;continue
        if len(data)!=observation["bytes"] or sha(data)!=observation["sha256"]:
            r["readback_retention"]="digest_mismatch";complete=False;continue
        retained["readbacks/"+r["id"]+".bin"]=data;total+=len(data)
        r["readback_retention"]="retained"
    timed_out=clock()>=finish-10
    data={"kind":"physical-diagnostic-results-not-qualification","identity":identity,
          "bundle_manifest_sha256":manifest_hash,"physical_identity":physical,
          "interrupted":interrupted,"required_observations_complete":complete and not timed_out,
          "interpretation_controls_passed":qualified and complete and not timed_out,"controls":controls,
          "timing":{"preflight_seconds":round(preflight_elapsed,3),"preflight_overrun":preflight_elapsed>batch.PREFLIGHT,
                    "finalization_before_zip_seconds":round(clock()-started,3),"finalization_deadline_reached":timed_out},
          "cases":ordered}
    raw=(json.dumps(data,sort_keys=True,allow_nan=False)+"\n").encode("utf-8")
    need(len(raw)<=128*1024**2,"result evidence too large")
    table=io.StringIO(newline="")
    writer=csv.writer(table);writer.writerow(("case","status","receipt_complete","physical_eligible","warp_eligible","exit","elapsed_seconds"))
    for r in ordered:
        p=r.get("process",{})
        writer.writerow((r["id"],r["status"],r.get("receipt_complete",False),r.get("physical_eligible",False),r.get("warp_eligible",False),p.get("exit"),p.get("elapsed_seconds")))
    payloads={"results.json":raw,"results.csv":table.getvalue().encode("utf-8"),**retained}
    hashes={name:sha(content) for name,content in payloads.items()}
    with zipfile.ZipFile(tmp,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=1) as z:
        for name,content in payloads.items():z.writestr(name,content)
        z.writestr("SHA256.json",json.dumps(hashes,sort_keys=True)+"\n")
    verify_result_zip(tmp,hashes)
    elapsed=clock()-started
    if clock()>finish:
        # The complete verified prefix is retained privately; do not present
        # an over-budget result as a completed batch. Recovery can seal it.
        atomic_json(private/"finalization.json",{"status":"deadline","seconds":round(elapsed,3)})
        print("NW191 finalization exceeded deadline; verified temporary result retained for recovery",flush=True)
        return False
    tmp.replace(output)
    atomic_json(private/"finalization.json",{"status":"sealed","seconds":round(elapsed,3)})
    print("NW191 result ZIP:",output.name,flush=True)
    # Publication succeeded even when the factual result is partial or failed.
    return True


def publish_result(private,*args,**kwargs):
    """Non-success means recovery is needed, not that cases should be rerun."""
    try:
        published=seal(private,*args,**kwargs)
    except (OSError,ValueError,RuntimeError,zipfile.BadZipFile):
        raise SystemExit("NW191 result publication/finalization failed; retain the private directory and use -Recover")
    if not published:
        raise SystemExit("NW191 result ZIP not published; retain the private directory and use -Recover")


def lifecycle_smoke(private,e):
    """Drive the actual loop/recovery/sealing with a deterministic clock,
    not another GPU experiment. Called by PS5.1 smoke and portable tests."""
    folder=private/"lifecycle";folder.mkdir()
    (folder/"logs").mkdir();(folder/"journal.jsonl").touch()
    need(recover_records(folder,e,None,{})==[],"empty recovery failed")
    append(folder/"journal.jsonl",{"type":"start","id":"H02"})
    (folder/"logs/H02.err").write_bytes(
        b'NW20_GRAPHICS_FAILURE=cue:whole_film resource:100 phase:whole_film_initialize tick:0 exit:42(PipelineStateCreationFailed)\n'
        b'NW_PLAYER_DIAGNOSTICS=[{"code":"compute_pso_failed","stage":"init.create_pipeline","required_value":"85","observed_value":"HRESULT=0x8007000E device_removed=0x00000000"}]\n')
    recovered=recover_records(folder,e,None,{})
    need(len(recovered)==1 and recovered[0]["status"]=="INTERRUPTED" and recovered[0]["ordinary"]["failure"]["shader"]==85,"interrupted first failure lost")
    result=folder/"partial.zip"
    publish_result(folder,"0"*64,{},{"eligible":False},recovered,interrupted=True,output=result)
    with zipfile.ZipFile(result) as z:
        hashes=json_object(z.read("SHA256.json"));data=json_object(z.read("results.json"))
    need(data["interrupted"] and not data["required_observations_complete"] and data["cases"][0]["ordinary"]["failure"]["shader"]==85,"recovered partial seal differs")
    verify_result_zip(result,hashes)
    bad=folder/"missing.zip"
    with zipfile.ZipFile(bad,"x") as z:z.writestr("SHA256.json",json.dumps(hashes))
    try:verify_result_zip(bad,hashes)
    except ValueError:pass
    else:raise ValueError("missing result member accepted")
    matrix=folder/"matrix";matrix.mkdir();(matrix/"journal.jsonl").touch();(matrix/"logs").mkdir()
    now=[0.0]
    def run(id_,row,scratch,private,cap,session,physical,controls):
        now[0]+=cap
        return {"id":id_,"status":"FAIL" if id_=="H02" else "PASS"}
    # Treat all roles as executable for the synthetic deadline arithmetic.
    fake={"cases":{c.id:{"kind":"probe"} for c in batch.CASES}}
    records,interrupted=execute_matrix(fake,matrix,matrix,None,{},sum(c.cap for c in batch.CASES[:batch.CORE_COUNT])+batch.FINALIZATION,
                                       clock=lambda:now[0],runner=run)
    need(not interrupted and records[0]["status"]=="FAIL" and records[1]["status"]=="PASS" and
         all(r["status"]=="NOT_RUN" for r in records[batch.CORE_COUNT:]),"deadline/continuation control failed")


def hosted_witness_ok(row,result):
    if not result.get("receipt_complete") or not result.get("warp_eligible"):
        return False
    exit_code=result.get("process",{}).get("exit")
    negative=row.get("negative")
    if negative=="root":
        failed=result.get("first_failed_call",{})
        return (result["status"]=="FAIL" and exit_code==41 and
                failed.get("operation")=="CreateRootSignature" and failed.get("phase")=="end" and
                failed.get("hr",0)>=0x80000000)
    if negative=="readback":
        observed=result.get("readback",{})
        kind=row["expected"]["kind"]
        reasons={"word_mismatch"} if kind=="words" else {"numeric_mismatch","topology_mismatch","nonfinite_geometry"}
        return (result["status"]=="FAIL" and exit_code==0 and observed.get("kind")==kind and
                observed.get("disposition")=="MISMATCH" and observed.get("reason") in reasons)
    return result["status"]=="PASS" and exit_code==0


def recheck_early_neutral(root,row,preflight):
    """Reclassify the already-run N01 against the final independently verified
    role, exact executable and payload bytes. Do not execute it a second time."""
    id_="host-N01";scratch=preflight/"neutral-witness";private=preflight/"neutral-private"
    measured=json_object((root/"measurement.json").read_bytes())
    record=json_object((preflight/"decision.json").read_bytes())
    need(all(measured[k]==v for k,v in record.items()),"early measurement differs from final manifest")
    need(row==json_object((preflight/"neutral-row.json").read_bytes()),"early neutral role differs")
    operands=roles.read_spec(root,row)
    paths={row["argv"][0],row["argv"][2],row["expected"]["bytes"],row["expected"]["mask"]}
    paths.update(op[-1] for op in operands if op[0] in ("R","P"))
    need(all(witness_bytes(root/path,limit=64*1024**2)==witness_bytes(scratch/path,limit=64*1024**2) for path in paths),
         "early neutral input differs from final role")
    p=json_object((private/"logs"/(id_+".process.json")).read_bytes())
    result=classify(id_,row,scratch,private,p,None,{},controls_for(id_,[]))
    need(hosted_witness_ok(row,result) and result["readback"]==record["neutral"]["readback"] and
         p==record["neutral"]["process"],"early neutral receipt differs")
    return result


def smoke(root,private,scratch,e,preflight):
    # host-N01 already executed in the same measured gate before generation.
    # Authenticate its exact receipt and execute the seven remaining arms.
    for id_,row in e["hosted"].items():
        print("NW191 hosted",id_,flush=True)
        r=recheck_early_neutral(root,row,preflight) if id_=="host-N01" else execute(id_,row,scratch,private,90,None,{},True)
        need(hosted_witness_ok(row,r),"required WARP witness did not execute or meet its checked disposition")
    # Actual bundled interpreter/Job Object timeout with a live grandchild.
    code="import subprocess,sys,time;subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);time.sleep(60)"
    p=contained([Path(sys.executable),"-B","-c",code],scratch,private/"logs"/"timeout.out",private/"logs"/"timeout.err",cap=10)
    need(p["timeout"] and p["cleanup"] and p["total_processes"]>=2,"descendant timeout/cleanup witness failed")
    p=contained([Path(sys.executable),"-B","-c","raise SystemExit(7)"],scratch,private/"logs"/"fail.out",private/"logs"/"fail.err",cap=10)
    need(p["exit"]==7 and p["cleanup"],"failure continuation control failed")
    p=contained([Path(sys.executable),"-B","-c","import ctypes;import hardware_evidence_host;import hardware_evidence_devices"],Path(sys.executable).parent,
                private/"logs"/"pass.out",private/"logs"/"pass.err",cap=10)
    need(p["exit"]==0 and p["cleanup"],"portable runtime closure control failed")
    lifecycle_smoke(private,e)
    print("NW191 hosted WARP, process, deadline and recovery controls passed",flush=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--bundle",type=Path,required=True)
    parser.add_argument("--smoke",action="store_true")
    parser.add_argument("--recover",type=Path)
    parser.add_argument("--preflight",type=Path)
    args=parser.parse_args()
    if args.smoke != (args.preflight is not None):
        parser.error("--preflight is required only for hosted smoke")
    root=args.bundle.resolve()
    start=time.monotonic();deadline=start+batch.TOTAL
    if args.recover:
        m,digest,e=verify_bundle(root)
        private=args.recover.resolve()
        header=json_object((private/"header.json").read_bytes())
        validate_recovery_header(private,header,m["identity"],digest)
        records=recover_records(private,e,header["session"],header["physical_identity"])
        # A previous interrupted seal may have left a verified private .tmp;
        # recovery never overwrites the original public archive.
        output=private.parent/("retained-pso-recovered-"+private.name.removeprefix("nw191-private-")+"-"+str(time.time_ns())+".zip")
        publish_result(private,digest,m["identity"],header["physical_identity"],records,interrupted=True,output=output,
             preflight_elapsed=header["preflight_seconds"])
        return
    if args.smoke:
        m,digest,e=verify_bundle(root)
        private=Path(tempfile.mkdtemp(prefix="nw191-private-",dir=root.parent))
        scratch=setup(root,private,m)
        smoke(root,private,scratch,e,args.preflight.resolve())
        shutil.rmtree(private)
        return
    # Authenticate the manifest before binding recovery identity, then create
    # durable state BEFORE expensive inventory verification or native launch.
    raw=(root/"manifest.json").read_bytes();initial=json_object(raw)
    digest=sha(raw);identity=initial["identity"]
    private=Path(tempfile.mkdtemp(prefix="nw191-private-",dir=root.parent))
    journal=private/"journal.jsonl"
    with journal.open("xb") as f:f.flush();os.fsync(f.fileno())
    header={"bundle_manifest_sha256":digest,"identity":identity,"session":None,
            "physical_identity":{"eligible":False,"reason":"preflight_incomplete"},"preflight_seconds":0}
    atomic_json(private/"header.json",header)
    records=[];interrupted=False;verified=False
    try:
        m,actual,e=verify_bundle(root);need(actual==digest,"manifest changed during preflight");verified=True
        scratch=setup(root,private,m)
        session=None;physical={"eligible":False,"reason":"identity_unavailable"}
        if time.monotonic()-start<batch.PREFLIGHT-75:
            try:
                session=native_identity(scratch,private,"HW")
                physical=wmi_nvidia(session["adapter"])
                if os.environ.get("NODEWERK_ADAPTER_LUID"):
                    physical["eligible"]=False;physical["reason"]="nondefault_adapter_override_present"
            except (ValueError,OSError,KeyError):
                physical={"eligible":False,"reason":"identity_unavailable"}
        header.update(session=session,physical_identity=physical,preflight_seconds=round(time.monotonic()-start,3))
        atomic_json(private/"header.json",header)
        records,interrupted=execute_matrix(e,scratch,private,session,physical,deadline)
    except KeyboardInterrupt:
        interrupted=True
        if verified:records=recover_records(private,e,header["session"],header["physical_identity"])
    except (ValueError,OSError,KeyError,RuntimeError):
        interrupted=True
        if not verified:raise
        records=recover_records(private,e,header["session"],header["physical_identity"])
    finally:
        if verified:
            header["preflight_seconds"]=header["preflight_seconds"] or round(time.monotonic()-start,3)
            atomic_json(private/"header.json",header)
            publish_result(private,digest,identity,header["physical_identity"],records,interrupted=interrupted,deadline=deadline,
                 preflight_elapsed=header["preflight_seconds"])
if __name__=="__main__":main()
