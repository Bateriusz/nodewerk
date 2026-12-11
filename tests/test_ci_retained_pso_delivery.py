"""Portable contracts for NW-191 result/geometry and diagnostic workflow."""
from pathlib import Path
import struct
import sys
import zipfile
import json
import hashlib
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

def test_retained_pso_batch_workflow_keeps_explicit_branch_and_read_only_roles():
    text=(ROOT/".github/workflows/diagnostic-artifacts.yml").read_text()
    assert "retained-pso-batch-v1" in text
    assert "workflow_dispatch:" in text and "\n  pull_request:" not in text
    batch=text.split("  retained-pso-batch:",1)[1]
    assert batch.index("id: authorize")<batch.index("actions/checkout")<batch.index("actions/windows-build")
    assert "actions: read" in batch and "persist-credentials: false" in batch
    assert "fetch-depth: 0" in batch and "timeout-minutes: 60" in batch
    assert "powershell.exe -NoProfile" in batch
    assert "retained_pso_build.py verify" in batch
    assert "retained_pso_delivery.py readback" in batch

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
    row,ops,_=probe_fixture(tmp_path)
    a,b=ops[0][-1],ops[1][-1]
    original={"profiles":{"P1/FHD":{"projection":[
        {"op":"root","ordinal":200,"root":2,"root_sha256":Path(a).stem},
        {"op":"compute","ordinal":200,"shader":85,"root":2,"root_sha256":Path(a).stem,"dxil_sha256":Path(b).stem}]}}}
    cfg={"event":"context_config","package_sha256":"a"*64}
    (tmp_path/"original-inputs.json").write_text(json.dumps(original))
    (tmp_path/"context-route.json").write_text(json.dumps({"runtime":{"P1":cfg}}))
    trace=[cfg]+make_trace(tmp_path,ops)[:-1]
    pso=trace.pop()
    trace.extend([{"event":"reuse","ordinal":200,"id":85,"root":2,"reused":0},
                  {"event":"object","operation":"compute","ordinal":200,"id":85,"object_id":1,"reused":0},
                  {"event":"context_init","exit":0},
                  {"event":"call","operation":"Present","phase":"end","hr":0},
                  {"event":"fence","ordinal":0xffffffff,"exit":0},
                  {"event":"context_frame","exit":0,"presented":1,"native":1,"width":1920,"height":1080,"software":0},
                  {"event":"completed"}])
    assert collect.context_receipt("C01",trace,0,tmp_path,{})
    for operation in ("CreateRootSignature","CreateComputePipelineState"):
        missing_ordinal=deepcopy(trace)
        next(t for t in missing_ordinal if t.get("operation")==operation and t.get("phase")=="begin").pop("ordinal")
        assert not collect.context_receipt("C01",missing_ordinal,0,tmp_path,{})
    assert not collect.context_receipt("C01",trace[1:],0,tmp_path,{})
    failure=[cfg]+make_trace(tmp_path,ops,failed=True)[:-1]
    # The failure path correlates the typed stderr PSO HRESULT and observed call.
    next(t for t in failure if t.get("operation")=="CreateComputePipelineState" and t.get("phase")=="end")["removed"]=0
    failure.extend([{"event":"reuse","ordinal":200,"id":85,"root":2,"reused":0},{"event":"context_init","exit":42}])
    observed={"failure":{"shader":85,"hr":0x8007000e,"removed":0}}
    assert collect.context_receipt("C01",failure,42,tmp_path,observed)
    assert not collect.context_receipt("C01",failure,42,tmp_path,{})
    assert not collect.context_receipt("C01",failure,42,tmp_path,{"failure":{**observed["failure"],"shader":86}})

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
