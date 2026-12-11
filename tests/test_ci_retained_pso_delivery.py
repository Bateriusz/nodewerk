"""Portable contracts for NW-191 result/geometry and diagnostic workflow."""
from pathlib import Path
import struct
import sys
import zipfile
import json
import hashlib
import shutil
import subprocess
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools/ci"),str(ROOT/"tools")]
import retained_pso_reference as ref
import retained_pso_collect as collect
import retained_pso_process as process

def geometry():
    rows=struct.pack("<8f",1,2,3,0,1,0,.25,.5)
    return rows+struct.pack("<I",0),b"\0"

def test_retained_pso_reference_detects_numeric_and_topology_changes():
    raw,mask=geometry()
    assert ref.compare(raw,raw,mask,neutral=True)["vertices"]==1
    for change in (struct.pack("<f",float("nan"))+raw[4:],raw[:-4]+struct.pack("<I",1),
                   struct.pack("<f",8)+raw[4:],raw[:12]+struct.pack("<f",1)+raw[16:]):
        with pytest.raises(ValueError):ref.compare(change,raw,mask,neutral=True)
    with pytest.raises(ValueError):ref.compare(raw,raw,b"\1",neutral=True)
    with pytest.raises(ValueError):ref.check_words(b"\1\0\0\0",b"\0"*4)

def test_retained_pso_native_events_do_not_copy_raw_fields(tmp_path):
    p=tmp_path/"raw"
    p.write_bytes(b'local user path C:\\private\\test\nNW191 {"event":"completed"}\n'
                  b'NW191 {"event":"completed","path":"private"}\n'
                  b'NW191 {"event":"payload","ordinal":1,"operation":"compute","id":2,"root":3,"bytes":4,"sha256":"not-a-digest"}\n'
                  b'NW191 {"event":"unsupported","reason":"local user"}\n')
    assert collect.events(p)==[{"event":"completed"}]

def test_retained_pso_original_failure_sanitized():
    raw=b'NW20_GRAPHICS_ADAPTER=vendor:10DE device:2C05 driver:32.0.16.1088 build:26300\n'
    raw+=b'NW_PLAYER_DIAGNOSTICS=[{"code":"compute_pso_failed","stage":"init.create_pipeline","required_value":"112","observed_value":"HRESULT=0x8007000E device_removed=0x00000000","message":"private path"}]\n'
    result=collect.original_diagnostics(raw)
    assert result["failure"]=={"code":"compute_pso_failed","shader":112,"hr":0x8007000e,"removed":0,"stage":"init.create_pipeline"}
    assert "private" not in json.dumps(result)

def test_retained_pso_result_path_and_duplicate_json_rejection():
    for path in ("../escape","a/../b","C:/abs","a\\b","/abs","a//b"):
        with pytest.raises(ValueError):collect.path_name(path)
    with pytest.raises(ValueError):collect.json_object(b'{"x":1,"x":2}')
    assert collect.path_name("blobs/a.dxil")=="blobs/a.dxil"

def test_retained_pso_batch_workflow_keeps_explicit_branch_and_read_only_roles(tmp_path):
    text=(ROOT/".github/workflows/diagnostic-artifacts.yml").read_text()
    # pytest injects both tools directories; a real CLI subprocess does not.
    # Check the failing delivery entry and its neighboring collector/build
    # entries without inheriting PYTHONPATH, user-site or the checkout cwd.
    def check_cli(script):
        result=subprocess.run([sys.executable,"-E","-s","-B",str(script),"--help"],
                              cwd=tmp_path,capture_output=True,timeout=30)
        assert result.returncode==0, result.stderr.decode("utf-8","replace")
        assert b"usage:" in result.stdout.lower()
    for name in ("retained_pso_delivery.py","retained_pso_collect.py","retained_pso_build.py"):
        check_cli(ROOT/"tools/ci"/name)
    # Mirror the flattened runtime layout without any repository imports.
    runtime=tmp_path/"runtime";runtime.mkdir()
    for name in ("retained_pso_batch.py","retained_pso_reference.py","retained_pso_collect.py",
                 "retained_pso_process.py","retained_pso_roles.py"):
        shutil.copyfile(ROOT/"tools/ci"/name,runtime/name)
    for name in ("hardware_evidence_host.py","hardware_evidence_devices.py"):
        shutil.copyfile(ROOT/"tools"/name,runtime/name)
    check_cli(runtime/"retained_pso_collect.py")
    assert "retained-pso-batch-v1" in text
    assert "workflow_dispatch:" in text and "\n  pull_request:" not in text
    batch=text.split("  retained-pso-batch:",1)[1]
    assert batch.index("id: authorize")<batch.index("actions/checkout")<batch.index("actions/windows-build")
    assert "actions: read" in batch and "persist-credentials: false" in batch
    assert "fetch-depth: 0" in batch and "timeout-minutes: 60" in batch
    assert "powershell.exe -NoProfile" in batch
    assert "retained_pso_build.py verify" in batch
    assert "retained_pso_delivery.py readback" in batch
    assert batch.index("retained_pso_build.py measure")<batch.index("retained_pso_build.py gate")<batch.index("retained_pso_build.py build")<batch.index("retained_pso_build.py verify")
    assert "-Smoke -Preflight $preflight" in batch and "--measurement build/nw191/measure" in batch
    early=batch.split("retained_pso_build.py gate",1)[0].rsplit("    - name:",1)[1]
    smoke=batch.split("powershell.exe -NoProfile",1)[0].rsplit("    - name:",1)[1]
    assert "timeout-minutes: 2" in early and "timeout-minutes: 8" in smoke

# Exact role, native evidence and post-verifier custody regressions from the
# independent implementation reviews. No additional GPU experiment is needed.
from copy import deepcopy
import retained_pso_roles as roles
import retained_pso_batch as batch

def probe_fixture(tmp_path,*,dispatch=False,sequence=False):
    (tmp_path/"blobs").mkdir();(tmp_path/"specs").mkdir()
    a=roles.blob(b"original root",".root");b=roles.blob(b"original red DXIL",".dxil")
    k=roles.blob(b"working but foreign control",".dxil")
    for path,raw in ((a,b"original root"),(b,b"original red DXIL"),(k,b"working but foreign control")):
        (tmp_path/path).write_bytes(raw)
    ops=[["R","200","2",a],["P","200","85","2",b]]
    if sequence:ops.append(["P","201","86","2",k])
    if dispatch:ops.append(["D","trivial","64","-","work/I03.bin"])
    row={"argv":["bin/nw191_pso_probe.exe","HW","specs/I03.txt","hold"],"kind":"probe","expected":None,"neutral":False}
    path=tmp_path/row["argv"][2];path.write_text("\n".join(" ".join(op) for op in ops)+"\n")
    return row,ops,k

def make_trace(root,ops,failed=False):
    trace=[];count=0
    for p in roles.payloads(root,ops):
        trace.append(p)
        root_op=p["operation"]=="root"
        name="CreateRootSignature" if root_op else "CreateComputePipelineState"
        hr=0x8007000e if failed and not root_op else 0
        for phase in ("begin","end"):
            trace.append({"event":"call","operation":name,"phase":phase,"ordinal":p["ordinal"],
                          "id":p["id"],"root":p["root"],"hr":0 if phase=="begin" else hr,"seq":len(trace)})
        if not root_op:
            trace.append({"event":"pso","ordinal":p["ordinal"],"id":p["id"],"root":p["root"],
                          "hr":hr,"reused":0,"retained_before":count})
            count+=1
        if hr:return trace
    trace.append({"event":"completed"})
    return trace

def test_retained_pso_exact_role_rejects_resealed_foreign_payload(tmp_path):
    row,ops,k=probe_fixture(tmp_path)
    roles.check_probe_binding(tmp_path,row,row,ops,"I03")
    changed=deepcopy(ops);changed[1][-1]=k
    (tmp_path/row["argv"][2]).write_text("\n".join(" ".join(op) for op in changed)+"\n")
    # Membership and self-consistent hashes would accept this input.
    assert (tmp_path/k).is_file()
    with pytest.raises(ValueError):roles.check_probe_binding(tmp_path,row,row,ops,"I03")
    e={"cases":{c.id:{} for c in batch.CASES},"hosted":{**{k:{} for k in roles.HOSTED},"I03":{}}}
    with pytest.raises(ValueError):roles.verify_roles(tmp_path,e,{},{})

def test_retained_pso_native_receipt_requires_exact_prefix_and_result(tmp_path):
    row,ops,k=probe_fixture(tmp_path,sequence=True)
    valid=make_trace(tmp_path,ops)
    assert roles.probe_receipt(tmp_path,row,valid,0)
    assert not roles.probe_receipt(tmp_path,row,[{"event":"adapter"},{"event":"completed"}],0)
    first_failure=make_trace(tmp_path,ops,failed=True)
    assert roles.probe_receipt(tmp_path,row,first_failure,42)
    assert not roles.probe_receipt(tmp_path,row,first_failure,0)
    assert not roles.probe_receipt(tmp_path,row,valid[:-5]+[{"event":"completed"}],0)
    for field,value in (("sha256","1"*64),("ordinal",201),("root",4)):
        changed=deepcopy(valid)
        next(p for p in changed if p.get("event")=="payload" and p["operation"]=="compute")[field]=value
        assert not roles.probe_receipt(tmp_path,row,changed,0)

def test_retained_pso_native_dispatch_is_bound_to_count_and_recipe(tmp_path):
    row,ops,_=probe_fixture(tmp_path,dispatch=True)
    valid=make_trace(tmp_path,ops)[:-1]
    valid.extend([{"event":"dispatch_input","ordinal":200,"operation":"trivial","count":64,"bytes":0,"sha256":roles.digest(b"")},
                  {"event":"dispatch_retired"},{"event":"completed"}])
    assert roles.probe_receipt(tmp_path,row,valid,0)
    changed=deepcopy(valid);changed[-3]["count"]=63
    assert not roles.probe_receipt(tmp_path,row,changed,0)
    changed=deepcopy(ops);changed[-1][2]="63"
    (tmp_path/row["argv"][2]).write_text("\n".join(" ".join(op) for op in changed)+"\n")
    with pytest.raises(ValueError):roles.check_probe_binding(tmp_path,row,row,ops,"I03")

def session_fixture():
    a={k:0 for k in collect.NATIVE_EVENTS["adapter"].split()}
    a.update(event="adapter",vendor=0x10de,device=0x2c05,subsystem=0x1234,luid_low=12,
             feature_level=0xc000,shader_model=0x60,nodes=1,driver_high=32<<16,driver_low=(16<<16)|1088,qpc_frequency=1000)
    r=dict(event="runtime",major=10,minor=0,build=26300,revision=1,hr=0)
    return {"adapter":a,"runtime":r}

def test_retained_pso_session_and_control_eligibility_fail_closed():
    s=session_fixture()
    assert collect.native_session(list(s.values()))==s
    assert collect.session_matches(s,s)
    for section,key,value in (("adapter","driver_low",4),("adapter","driver_query_hr",1),
                              ("adapter","feature_level",0xb000),("runtime","build",26301)):
        drift=deepcopy(s);drift[section][key]=value
        assert not collect.session_matches(drift,s)
    assert collect.native_session([s["adapter"]]) is None
    assert not collect.target_tier("desktop_ada_representative")
    assert collect.target_tier("desktop_blackwell_representative")
    earlier=[{"id":"I01","status":"FAIL","physical_eligible":True,"receipt_complete":True},
             {"id":"I02","status":"PASS","physical_eligible":True,"receipt_complete":True}]
    r=collect.annotate("I03",{"id":"I03","status":"PASS","physical_eligible":True,"receipt_complete":True},
                       collect.controls_for("I03",earlier))
    assert r["status"]=="PASS" and not r["hardware_interpretation_eligible"]
    earlier[0]["status"]="PASS"
    r=collect.annotate("R01",{"id":"R01","status":"PASS","physical_eligible":True,"receipt_complete":True},
                       collect.controls_for("R01",earlier))
    assert r["hardware_interpretation_eligible"] and not r["representation_interpretation_eligible"]

def test_retained_pso_context_requires_actual_config_failure_or_present(tmp_path):
    from retained_pso_inputs import instruction_digest
    from types import SimpleNamespace as NS
    row,ops,_=probe_fixture(tmp_path)
    root_blob,dxil=ops[0][-1],ops[1][-1]
    def p(ordinal,op,id_,rid,path):
        data=(tmp_path/path).read_bytes()
        return dict(event="payload",ordinal=ordinal,operation=op,id=id_,root=rid,bytes=len(data),sha256=roles.digest(data))
    def instr(i,name,values,payloads=(),resource=None,flush=False,target=None):
        operands=[NS(type=t,value=v) for t,v in values]
        r=dict(ordinal=i,operation=name,sha256=instruction_digest(NS(operands=operands)),
               operands=([v if type(v) is int else 0 for _,v in values]+[0,0,0])[:3],
               payloads=list(payloads),resource=resource,retained_flush=flush)
        if target:r["target"]=target
        return r
    rows=[
        instr(0,"init.create_resource",[("resource_ref",100)],resource={"id":100,"sampler":False,
              "committed":dict(dimension=1,width=8192,height=1,depth_or_array=1,mips=1,format=0,flags=4,layout=1),
              "placed":dict(dimension=1,width=8192,height=1,depth_or_array=1,mips=1,format=0,flags=4,layout=1)}),
        instr(1,"init.create_root_signature",[("root_signature_ref",2)],[p(1,"root",2,2,root_blob)]),
        instr(2,"init.create_graphics_pipeline_state",[("shader_ref",10),("shader_ref",11),("root_signature_ref",2),
               ("resource_ref",100),("resource_ref",101),("u32",4)],[p(2,"vertex",10,2,dxil),p(2,"pixel",11,2,dxil)]),
        instr(3,"init.create_pipeline",[("shader_ref",85),("root_signature_ref",2)],[p(3,"compute",85,2,dxil)],target="cs_6_0"),
        instr(4,"init.create_pipeline",[("shader_ref",86),("root_signature_ref",2)],[p(4,"compute",86,2,dxil)],target="cs_6_0"),
        instr(5,"init.set_render_targets",[("resource_ref",100),("resource_ref",101)]),
        instr(6,"init.execute_indirect",[("resource_ref",102),("u32",1)]),
        instr(7,"init.dispatch",[("u32",64),("u32",1),("u32",1),("shader_ref",85)],flush=True)]
    setup_plan={"present":True,"cue":True,"sampler":True,"package_rtv":True,"package_dsv":True,"upload":True,"resource_ids":[100]}
    original={"profiles":{"P1/FHD":{"context_plan":{"instructions":rows,"tail_retained_flush":False,"setup":setup_plan}}}}
    cfg={"event":"context_config","package_sha256":"a"*64,"frames_in_flight":2,
         "create_window":1,"headless":0,"force_non_aliased_plan":0}
    (tmp_path/"original-inputs.json").write_text(json.dumps(original))
    (tmp_path/"context-route.json").write_text(json.dumps({"runtime":{"P1":cfg}}))
    def marker(r,phase):
        return dict(event="instruction",ordinal=r["ordinal"],operation=r["operation"],phase=phase,sha256=r["sha256"],
                    **dict(zip(("operand0","operand1","operand2"),r["operands"])))
    def call(i,name,hr=0):
        return [dict(event="call",operation=name,phase=phase,ordinal=i,id=0,root=0,hr=hr if phase=="end" else 0,removed=0,seq=0)
                for phase in ("begin","end")]
    def boundary(i,name,phase):
        return dict(event="context_boundary",ordinal=i,operation=name,phase=phase)
    def fence(i):
        return call(i,"FenceRetirement")+[dict(event="fence",ordinal=i,exit=0)]
    def scope(r,events):
        return [marker(r,"begin"),*events,marker(r,"end")]
    def sequences(trace):
        for i,t in enumerate(trace):
            if t["event"]=="call":t["seq"]=i+1
        return trace
    r0,r1,r2,r3,r4,r5,r6,r7=rows
    sentinel=0xffffffff
    session=session_fixture()
    setup_names=["CreateCommandQueue","CreateSwapChainForHwnd","QuerySwapChain3",
                 "CreateDescriptorHeap.swapchain_rtv","CreateDescriptorHeap.cbv_srv_uav",
                 "GetSwapChainBuffer","CreateRenderTargetView","GetSwapChainBuffer","CreateRenderTargetView",
                 "CreateCommittedResource.display","CreateUnorderedAccessView",
                 "CreateDescriptorHeap.sampler","CreateDescriptorHeap.package_rtv","CreateDescriptorHeap.package_dsv",
                 "CreateRootSignature","CreateComputePipelineState","CreateFence","CreateFenceEvent"]
    setup_names+=["CreateCommandAllocator","CreateCommandList","CloseSetupCommandList","CreateCommittedResource.frame_upload"]*2
    query=dict(event="allocation_query",ordinal=sentinel,id=100,allocation_bytes=65536,alignment=65536)
    prefix=[cfg,session["runtime"],session["adapter"],dict(query),dict(query),boundary(sentinel,"context_setup","begin")]
    for op in setup_names:prefix+=call(sentinel,op)
    # Optional query allocation may fail without invalidating the required route.
    prefix+=call(sentinel,"CreateQueryHeap",0x8007000e)+[boundary(sentinel,"context_setup","end")]
    actual_resource=dict(event="resource",ordinal=0,id=100,allocation_bytes=65536,alignment=65536,**r0["resource"]["committed"])
    common=prefix+scope(r0,[actual_resource,*call(0,"CreateCommittedResource")])
    common+=scope(r1,r1["payloads"]+call(1,"CreateRootSignature"))
    graphics=r2["payloads"]+call(2,"CreateGraphicsPipelineState")+[dict(event="object",ordinal=2,operation="graphics",id=10,object_id=1,reused=0)]
    common+=scope(r2,graphics+call(2,"CreateCommandSignature"))
    def compute(r,id_,reused,oid,hr=0):
        i=r["ordinal"];out=r["payloads"]+[dict(event="reuse",ordinal=i,id=id_,root=2,reused=reused)]
        if not reused:out+=call(i,"CreateComputePipelineState",hr)
        if not hr:out.append(dict(event="object",ordinal=i,operation="compute",id=id_,object_id=oid,reused=reused))
        return scope(r,out)
    trace=common+compute(r3,85,0,2)+compute(r4,86,1,2)
    trace+=scope(r5,call(5,"ResetRetainedAllocator")+call(5,"ResetRetainedCommandList"))+scope(r6,[])
    trace+=scope(r7,call(7,"CloseRetainedCommandList")+call(7,"ExecuteRetainedCommandLists")+call(7,"SignalRetained")+fence(7)+
                 call(7,"ExecuteCommandLists")+call(7,"Signal")+
                 [dict(event="dispatch_signal",ordinal=7,value=3)]+call(7,"DispatchFenceRetirement")+
                 [dict(event="dispatch_fence",ordinal=7,value=3,exit=0)])
    trace+=[boundary(8,"init_tail","begin"),*fence(8),boundary(8,"init_tail","end"),{"event":"context_init","exit":0},
            boundary(0xffffffff,"frame_tick0","begin"),*call(0xffffffff,"ExecuteCommandLists"),*call(0xffffffff,"Present"),
            *call(0xffffffff,"Signal"),*fence(0xffffffff),boundary(0xffffffff,"frame_tick0","end"),
            {"event":"context_frame","exit":0,"presented":1,"native":1,"width":1920,"height":1080,"software":0},{"event":"completed"}]
    sequences(trace)
    assert collect.context_receipt("C01",trace,0,tmp_path,{})
    # Missing/reordered instruction, operand, graphics/other compute reuse,
    # retained submission, and disconnected frame events cannot pass.
    for event,ordinal,field,value in (("instruction",1,"sha256","f"*64),("instruction",0,"operand0",999),
                                      ("instruction",7,"ordinal",6),("object",4,"object_id",1),
                                      ("call",1,"ordinal",2),("call",3,"ordinal",2)):
        changed=deepcopy(trace)
        next(t for t in changed if t["event"]==event and t["ordinal"]==ordinal)[field]=value
        assert not collect.context_receipt("C01",changed,0,tmp_path,{})
    for operation in ("CreateCommittedResource","CreateGraphicsPipelineState","CreateCommandSignature",
                      "SignalRetained","Present","Signal","DispatchFenceRetirement",*dict.fromkeys(setup_names)):
        changed=[t for t in deepcopy(trace) if not(t["event"]=="call" and t["operation"]==operation)]
        assert not collect.context_receipt("C01",changed,0,tmp_path,{})
    # A complete, successful prefix and an exact own-dispatch wait are
    # required even if subsequent INIT and the frame/tail are present.
    assert not collect.context_receipt("C01",[cfg]+trace[len(prefix):],0,tmp_path,{})
    for operation in ("CreateCommandQueue","CreateDescriptorHeap.cbv_srv_uav","CreateCommandSignature","DispatchFenceRetirement"):
        changed=deepcopy(trace)
        next(t for t in changed if t.get("operation")==operation and t.get("phase")=="begin")["ordinal"]=999
        assert not collect.context_receipt("C01",changed,0,tmp_path,{})
    changed=deepcopy(trace)
    next(t for t in changed if t["event"]=="dispatch_fence")["value"]=4
    assert not collect.context_receipt("C01",changed,0,tmp_path,{})
    changed=[t for t in trace if t["event"]!="dispatch_signal"]
    assert not collect.context_receipt("C01",changed,0,tmp_path,{})
    changed=deepcopy(trace)
    i=next(i for i,t in enumerate(changed) if t["event"]=="call" and t["operation"]=="CreateCommandQueue")
    j=next(i for i,t in enumerate(changed) if t["event"]=="call" and t["operation"]=="CreateSwapChainForHwnd")
    changed[i:i+2],changed[j:j+2]=changed[j:j+2],changed[i:i+2]
    assert not collect.context_receipt("C01",sequences(changed),0,tmp_path,{})
    changed=deepcopy(trace)
    i=next(i for i,t in enumerate(changed) if t["event"]=="call" and t["operation"]=="CreateCommandSignature")
    signature=changed[i:i+2];del changed[i:i+2]
    j=next(i for i,t in enumerate(changed) if t["event"]=="instruction" and t["ordinal"]==3 and t["phase"]=="begin")
    changed[j+1:j+1]=[dict(t,ordinal=3) for t in signature]
    assert not collect.context_receipt("C01",sequences(changed),0,tmp_path,{})
    # A signature beginning before the graphics object exists is not
    # equivalent to a signature completing after it.
    changed=deepcopy(trace)
    i=next(i for i,t in enumerate(changed) if t.get("operation")=="CreateCommandSignature" and t.get("phase")=="begin")
    begin=changed.pop(i)
    j=next(i for i,t in enumerate(changed) if t.get("event")=="object" and t["ordinal"]==2)
    changed.insert(j,begin)
    assert not collect.context_receipt("C01",sequences(changed),0,tmp_path,{})
    changed=deepcopy(trace)
    i=next(i for i,t in enumerate(changed) if t.get("operation")=="DispatchFenceRetirement" and t.get("phase")=="begin")
    wait=changed[i:i+3];del changed[i:i+3]
    j=next(i for i,t in enumerate(changed) if t["event"]=="dispatch_signal")
    changed[j:j]=wait
    assert not collect.context_receipt("C01",sequences(changed),0,tmp_path,{})
    # Independently decoded descriptor fields and the selected allocation
    # query, not arbitrary nonzero byte counts, bind the actual creation.
    for field,value in (("width",8193),("height",2),("dimension",3),("depth_or_array",2),
                        ("mips",2),("format",28),("flags",0),("layout",0),
                        ("allocation_bytes",131072),("alignment",32768)):
        changed=deepcopy(trace)
        next(t for t in changed if t["event"]=="resource")[field]=value
        assert not collect.context_receipt("C01",changed,0,tmp_path,{})
    changed=deepcopy(trace)
    next(t for t in changed if t.get("operation")=="CreateCommittedResource" and t["phase"]=="begin")["operation"]="CreatePlacedResource"
    next(t for t in changed if t.get("operation")=="CreateCommittedResource" and t["phase"]=="end")["operation"]="CreatePlacedResource"
    assert not collect.context_receipt("C01",changed,0,tmp_path,{})
    changed=[t for t in trace if t["event"]!="allocation_query"]
    assert not collect.context_receipt("C01",changed,0,tmp_path,{})
    changed=deepcopy(trace)
    [t for t in changed if t["event"]=="allocation_query"][-1]["allocation_bytes"]=131072
    assert not collect.context_receipt("C01",changed,0,tmp_path,{})
    # Even agreeing forged query/creation extents must accommodate the
    # independently decoded resource storage.
    changed=deepcopy(trace)
    for event in changed:
        if event["event"] in ("resource","allocation_query"):
            event["allocation_bytes"]=4096;event["alignment"]=4096
    assert not collect.context_receipt("C01",changed,0,tmp_path,{})
    # The optional diagnostic query is neither required nor allowed to
    # substitute for a missing mandatory heap/allocation.
    no_query=[t for t in trace if t.get("operation")!="CreateQueryHeap"]
    assert collect.context_receipt("C01",no_query,0,tmp_path,{})
    # Failure at the reached first indirect signature must not require
    # any subsequent instructions; it is a typed, scoped creation failure.
    sig_failure=sequences(deepcopy(prefix)+scope(r0,[dict(actual_resource),*call(0,"CreateCommittedResource")])+
                         scope(r1,r1["payloads"]+call(1,"CreateRootSignature"))+
                         scope(r2,graphics+call(2,"CreateCommandSignature",0x8007000e))+
                         [{"event":"context_init","exit":42}])
    assert collect.context_receipt("C01",sig_failure,42,tmp_path,{})
    assert not collect.context_receipt("C01",sig_failure,33,tmp_path,{})
    assert not collect.context_receipt("C01",[t for t in sig_failure if t["event"]!="object"],42,tmp_path,{})
    # The own dispatch failure is complete only with the same submitted
    # value and its typed wait outcome; the unexecuted tail is not required.
    stop=next(i for i,t in enumerate(trace) if t["event"]=="instruction" and t["ordinal"]==7 and t["phase"]=="end")
    dispatch_failure=deepcopy(trace[:stop+1])+[{"event":"context_init","exit":50}]
    next(t for t in dispatch_failure if t["event"]=="dispatch_fence")["exit"]=50
    next(t for t in dispatch_failure if t.get("operation")=="DispatchFenceRetirement" and t.get("phase")=="end")["hr"]=0x80004005
    assert collect.context_receipt("C01",dispatch_failure,50,tmp_path,{})
    next(t for t in dispatch_failure if t["event"]=="dispatch_fence")["value"]=999
    assert not collect.context_receipt("C01",dispatch_failure,50,tmp_path,{})
    changed=[t for t in trace if not(t["event"]=="instruction" and t["ordinal"]==6)]
    assert not collect.context_receipt("C01",changed,0,tmp_path,{})
    changed=deepcopy(original)
    changed["profiles"]["P1/FHD"]["context_plan"]["instructions"][4]["target"]="cs_6_1"
    (tmp_path/"original-inputs.json").write_text(json.dumps(changed))
    assert not collect.context_receipt("C01",trace,0,tmp_path,{})
    (tmp_path/"original-inputs.json").write_text(json.dumps(original))
    failed=sequences(deepcopy(common)+compute(r3,85,0,0,0x8007000e)+[{"event":"context_init","exit":42}])
    observed={"failure":{"shader":85,"hr":0x8007000e,"removed":0}}
    assert collect.context_receipt("C01",failed,42,tmp_path,observed)
    assert not collect.context_receipt("C01",failed,42,tmp_path,{})
    assert not collect.context_receipt("C01",failed,42,tmp_path,{"failure":{**observed["failure"],"shader":86}})
    assert not collect.context_receipt("C01",failed,41,tmp_path,observed)
    unrelated=deepcopy(failed)
    next(t for t in unrelated if t["event"]=="call" and t["operation"]=="CreateComputePipelineState" and t["phase"]=="end" and t["ordinal"]==3)["ordinal"]=2
    assert not collect.context_receipt("C01",unrelated,42,tmp_path,observed)
    disconnected=deepcopy(trace)
    frame_end=next(i for i,t in enumerate(disconnected) if t.get("operation")=="Present" and t.get("phase")=="end")
    disconnected[frame_end]["hr"]=0x80004005
    disconnected[-2]["exit"]=35
    disconnected[-2]["presented"]=0
    disconnected.pop()
    assert collect.context_receipt("C01",disconnected,35,tmp_path,{})
    disconnected=[t for t in disconnected if not (t.get("operation")=="ExecuteCommandLists" and t.get("ordinal")==0xffffffff)]
    assert not collect.context_receipt("C01",disconnected,35,tmp_path,{})


def test_retained_pso_actual_loop_deadline_and_interrupted_recovery(tmp_path):
    e={"cases":{c.id:{"kind":"ordinary" if c.id in ("H02","H03") else "probe"} for c in batch.CASES}}
    collect.lifecycle_smoke(tmp_path,e)
    folder=tmp_path/"lifecycle"
    # Preserve the first failure if a trailing record was torn.
    with (folder/"journal.jsonl").open("ab") as f:f.write(b'{"type":"terminal"')
    records=collect.recover_records(folder,e,None,{})
    assert records[0]["ordinary"]["failure"]["shader"]==85 and records[0]["status"]=="INTERRUPTED"
    # A complete duplicate or malformed record is corruption, not a torn tail.
    (folder/"journal.jsonl").write_text('{"type":"start","id":"H02"}\n{"type":"start","id":"H02"}\n')
    with pytest.raises(ValueError):collect.recover_records(folder,e,None,{})
    (folder/"journal.jsonl").write_text('not json\n')
    with pytest.raises(ValueError):collect.recover_records(folder,e,None,{})
    (folder/"journal.jsonl").unlink()
    with pytest.raises(ValueError):collect.recover_records(folder,e,None,{})

def test_retained_pso_recovered_terminal_must_match_raw_evidence(tmp_path):
    (tmp_path/"logs").mkdir();(tmp_path/"scratch").mkdir();journal=tmp_path/"journal.jsonl";journal.touch()
    e={"cases":{"H02":{"kind":"ordinary"}}}
    p={"exit":42,"timeout":False,"log_limit":False,"cleanup":True,"elapsed_seconds":1.0,"total_processes":1}
    collect.atomic_json(tmp_path/"logs/H02.process.json",p)
    (tmp_path/"logs/H02.err").write_bytes(b'NW20_GRAPHICS_FAILURE=cue:whole_film resource:100 phase:whole_film_initialize tick:0 exit:42(PipelineStateCreationFailed)\n'
        b'NW_PLAYER_DIAGNOSTICS=[{"code":"compute_pso_failed","stage":"init.create_pipeline","required_value":"85","observed_value":"HRESULT=0x8007000E device_removed=0x00000000"}]\n')
    controls=collect.controls_for("H02",[])
    r=collect.annotate("H02",collect.classify("H02",e["cases"]["H02"],tmp_path/"scratch",tmp_path,p,None,{},controls),controls)
    collect.append(journal,{"type":"start","id":"H02"})
    collect.append(journal,{"type":"terminal","result":r})
    assert collect.recover_records(tmp_path,e,None,{})==[r] and r["receipt_complete"]
    # Self-consistent journal mutation alone is not authoritative.
    r["ordinary"]["failure"]["shader"]=112
    journal.write_text('{"type":"start","id":"H02"}\n'+json.dumps({"type":"terminal","result":r})+"\n")
    with pytest.raises(ValueError):collect.recover_records(tmp_path,e,None,{})

def test_retained_pso_independent_closure_rejects_mutation_and_wrong_attempt(tmp_path):
    import retained_pso_delivery as delivery
    root=tmp_path/"bundle";root.mkdir();(root/"payload.bin").write_bytes(b"verified")
    identity={"role":"diagnostic","profile":batch.PROFILE,"run_attempt":"1","source_sha":"a"*40}
    def dump(path,value):path.write_text(json.dumps(value,sort_keys=True),encoding="utf-8")
    manifest={"identity":identity,"files":delivery.inventory(root)}
    dump(root/"manifest.json",manifest)
    raw=(root/"manifest.json").read_bytes()
    receipt={"role":"independently-verified-diagnostic-closure","identity":identity,
             "manifest":{"sha256":roles.digest(raw),"bytes":len(raw)},"files":manifest["files"]}
    closure=tmp_path/"closure.json";dump(closure,receipt);pin=roles.digest(closure.read_bytes())
    assert delivery.verified_closure(root,closure,pin,identity)==receipt
    good=tmp_path/"good.zip"
    with zipfile.ZipFile(good,"w") as z:
        for name in ("manifest.json","payload.bin"):z.write(root/name,name)
    delivery.verify_zip(good,root,receipt["files"],receipt["manifest"])
    missing=tmp_path/"missing.zip"
    with zipfile.ZipFile(missing,"w") as z:z.write(root/"manifest.json","manifest.json")
    with pytest.raises(ValueError):delivery.verify_zip(missing,root,receipt["files"],receipt["manifest"])
    with pytest.raises(ValueError):delivery.verified_closure(root,closure,pin,{**identity,"run_attempt":"2"})
    (root/"payload.bin").write_bytes(b"substituted");manifest["files"]=delivery.inventory(root);dump(root/"manifest.json",manifest)
    with pytest.raises(ValueError):delivery.verified_closure(root,closure,pin,identity)
    bad=tmp_path/"resealed.zip"
    with zipfile.ZipFile(bad,"w") as z:
        for name in ("manifest.json","payload.bin"):z.write(root/name,name)
    with pytest.raises(ValueError):delivery.verify_zip(bad,root,receipt["files"],receipt["manifest"])
    dump(closure,{**receipt,"role":"buildability"})
    with pytest.raises(ValueError):delivery.verified_closure(root,closure,roles.digest(closure.read_bytes()),identity)

def write_native_trace(private,id_,trace):
    # Make the real collector's closed allowlist, not a mocked receipt, admit
    # the synthetic native events. WARP identity alone is never sufficient.
    s=session_fixture()
    s["adapter"]["software"]=1
    rows=list(s.values())+trace
    full=[]
    for event in rows:
        record={k:0 for k in collect.NATIVE_EVENTS[event["event"]].split()}
        record.update(event)
        assert collect.safe_event(record)
        full.append("NW191 "+json.dumps(record)+"\n")
    (private/"logs"/(id_+".out")).write_text("".join(full),encoding="ascii")


def classify_warp(private,id_,row,exit_code):
    p={"exit":exit_code,"timeout":False,"log_limit":False,"cleanup":True,"elapsed_seconds":1.0,"total_processes":1}
    return collect.classify(id_,row,private/"scratch",private,p,None,{},
                            {"hardware_controls_passed":False,"neutral_controls_passed":False,"warp_control_passed":True})


def test_retained_pso_semantic_negative_requires_comparable_readback(tmp_path):
    scratch=tmp_path/"scratch";scratch.mkdir()
    (tmp_path/"logs").mkdir();(scratch/"work").mkdir()
    row,ops,_=probe_fixture(scratch)
    id_="R01"
    row["argv"][1]="WARP";row["negative"]="readback"
    output=scratch/"work"/(id_+".bin")
    for kind,expected,mask,count,changes in (
        ("words",b"\0"*4,None,1,[(b"\1\0\0\0","word_mismatch")]),
        ("geometry",*geometry(),1,[(struct.pack("<f",8)+geometry()[0][4:],"numeric_mismatch"),
                                   (geometry()[0][:-4]+struct.pack("<I",1),"topology_mismatch"),
                                   (struct.pack("<f",float("nan"))+geometry()[0][4:],"nonfinite_geometry")])):
        row["neutral"]=kind=="geometry"
        row["expected"]={"kind":kind,"bytes":"expected.bin"}
        (scratch/"expected.bin").write_bytes(expected)
        if mask is not None:
            row["expected"]["mask"]="mask.bin"
            (scratch/"mask.bin").write_bytes(mask)
        dispatch=["D",kind,str(count),"-","work/"+id_+".bin"]
        (scratch/row["argv"][2]).write_text("\n".join(" ".join(op) for op in ops+[dispatch])+"\n")
        trace=make_trace(scratch,ops)[:-1]+[
            {"event":"dispatch_input","ordinal":200,"operation":kind,"count":count,"bytes":0,"sha256":roles.digest(b"")},
            {"event":"dispatch_retired"},{"event":"completed"}]
        write_native_trace(tmp_path,id_,trace)
        output.unlink(missing_ok=True)
        for actual,reason in ((None,"actual_missing"),(expected[:-1],"invalid_actual_extent")):
            if actual is not None:output.write_bytes(actual)
            result=classify_warp(tmp_path,id_,row,0)
            assert result["status"]=="FAIL" and not result["receipt_complete"]
            assert result["readback"]["disposition"]=="INCOMPLETE" and result["readback_error"]==reason
            assert not collect.hosted_witness_ok(row,result)
        # Even two equally truncated files must not satisfy the spec extent.
        (scratch/"expected.bin").write_bytes(expected[:-1])
        result=classify_warp(tmp_path,id_,row,0)
        assert not result["receipt_complete"] and result["readback_error"]=="invalid_expected_extent"
        (scratch/"expected.bin").write_bytes(expected)
        output.write_bytes(expected)
        result=classify_warp(tmp_path,id_,row,0)
        assert result["status"]=="PASS" and result["readback"]["disposition"]=="MATCH"
        assert not collect.hosted_witness_ok(row,result)
        for actual,reason in changes:
            output.write_bytes(actual)
            result=classify_warp(tmp_path,id_,row,0)
            assert result["status"]=="FAIL" and result["receipt_complete"]
            assert result["readback"]["disposition"]=="MISMATCH" and result["readback_error"]==reason
            assert result["readback"]["sha256"]==roles.digest(actual) and result["readback"]["bytes"]==len(actual)
            assert result["readback"]["expected_sha256"]==roles.digest(expected)
            assert collect.hosted_witness_ok(row,result)
        if mask is not None:
            (scratch/"mask.bin").write_bytes(b"\xff")
            result=classify_warp(tmp_path,id_,row,0)
            assert not result["receipt_complete"] and result["readback_error"]=="invalid_expected_mask"
            assert not collect.hosted_witness_ok(row,result)
            (scratch/"mask.bin").write_bytes(mask)
    # Seal the actual first mismatching observation, including its raw bounded
    # numeric bytes, not just a generic error. The result is a valid partial ZIP.
    result=classify_warp(tmp_path,id_,row,0)
    archive=tmp_path/"partial-readback.zip"
    assert collect.seal(tmp_path,"0"*64,{},{"eligible":False},[result],output=archive)
    with zipfile.ZipFile(archive) as z:
        data=json.loads(z.read("results.json"))
        observed=next(r for r in data["cases"] if r["id"]==id_)
        assert observed["readback_retention"]=="retained" and observed["readback"]["disposition"]=="MISMATCH"
        assert z.read("readbacks/R01.bin")==output.read_bytes()
        assert observed["readback"]["sha256"]==roles.digest(z.read("readbacks/R01.bin"))
        hashes=json.loads(z.read("SHA256.json"))
    collect.verify_result_zip(archive,hashes)
    # If the first observed bytes change before sealing, never retain them as
    # the original observation; preserve its digest and mark the loss.
    output.write_bytes(expected)
    archive=tmp_path/"changed-readback.zip"
    assert collect.seal(tmp_path,"0"*64,{},{"eligible":False},[result],output=archive)
    with zipfile.ZipFile(archive) as z:
        observed=next(r for r in json.loads(z.read("results.json"))["cases"] if r["id"]==id_)
        assert observed["readback_retention"]=="digest_mismatch" and "readbacks/R01.bin" not in z.namelist()


def test_retained_pso_hosted_invalid_root_requires_exact_failure(tmp_path):
    scratch=tmp_path/"scratch";scratch.mkdir();(tmp_path/"logs").mkdir()
    row,ops,_=probe_fixture(scratch)
    row["argv"][1]="WARP";row["negative"]="root"
    id_="host-bad-root"
    valid=make_trace(scratch,ops)[:3]
    valid[-1]["hr"]=0x80070057
    wrong=deepcopy(valid);wrong[0]["sha256"]="1"*64
    for trace,ok in (([],False),(wrong,False),(valid,True)):
        write_native_trace(tmp_path,id_,trace)
        result=classify_warp(tmp_path,id_,row,41)
        assert result["warp_eligible"] and result["status"]=="FAIL"
        assert result["receipt_complete"]==ok
        assert collect.hosted_witness_ok(row,result)==ok


def test_retained_pso_unpublished_finalization_is_recoverable_non_success(tmp_path,monkeypatch):
    (tmp_path/"logs").mkdir()
    clock=[0.]
    original=collect.verify_result_zip
    def overrun(path,expected):
        original(path,expected)
        clock[0]=batch.FINALIZATION+1
    monkeypatch.setattr(collect,"verify_result_zip",overrun)
    output=tmp_path/"unpublished.zip"
    with pytest.raises(SystemExit,match="not published"):
        collect.publish_result(tmp_path,"0"*64,{},{"eligible":False},[],output=output,clock=lambda:clock[0])
    assert not output.exists() and output.with_suffix(".tmp").is_file()
    assert json.loads((tmp_path/"finalization.json").read_bytes())["status"]=="deadline"
    # Both CLI branches use the same checked publication boundary; the result
    # remains recoverable without starting a second diagnostic experiment.
    assert collect.main.__code__.co_names.count("publish_result")==1

def test_retained_pso_early_neutral_is_bound_to_final_inputs(tmp_path):
    root=tmp_path/"bundle";root.mkdir()
    early=tmp_path/"measure";early.mkdir()
    scratch=early/"neutral-witness";scratch.mkdir()
    private=early/"neutral-private";(private/"logs").mkdir(parents=True)
    (scratch/"work").mkdir()
    row,ops,_=probe_fixture(scratch)
    row["argv"]=["bin/nw191_pso_probe.exe","WARP","specs/I03.txt","hold"]
    row["expected"]={"kind":"geometry","bytes":"expected.bin","mask":"mask.bin"}
    row["neutral"]=True
    (scratch/"bin").mkdir();(scratch/row["argv"][0]).write_bytes(b"native probe")
    expected,mask=geometry()
    (scratch/"expected.bin").write_bytes(expected);(scratch/"mask.bin").write_bytes(mask)
    (scratch/"work/host-N01.bin").write_bytes(expected)
    dispatch=["D","geometry","1","-","work/host-N01.bin"]
    (scratch/row["argv"][2]).write_text("\n".join(" ".join(op) for op in ops+[dispatch])+"\n")
    trace=make_trace(scratch,ops)[:-1]+[
        {"event":"dispatch_input","ordinal":200,"operation":"geometry","count":1,"bytes":0,"sha256":roles.digest(b"")},
        {"event":"dispatch_retired"},{"event":"completed"}]
    write_native_trace(private,"host-N01",trace)
    p={"exit":0,"timeout":False,"log_limit":False,"cleanup":True,"elapsed_seconds":1.0,"total_processes":1}
    collect.atomic_json(private/"logs/host-N01.process.json",p)
    result=collect.classify("host-N01",row,scratch,private,p,None,{},collect.controls_for("host-N01",[]))
    assert collect.hosted_witness_ok(row,result)
    record={"neutral":{"readback":result["readback"],"process":p}}
    collect.atomic_json(early/"decision.json",record)
    collect.atomic_json(early/"neutral-row.json",row)
    import shutil
    shutil.copytree(scratch,root,dirs_exist_ok=True)
    collect.atomic_json(root/"measurement.json",record)
    assert collect.hosted_witness_ok(row,collect.recheck_early_neutral(root,row,early))
    (root/row["argv"][0]).write_bytes(b"foreign probe")
    with pytest.raises(ValueError,match="early neutral input"):
        collect.recheck_early_neutral(root,row,early)
