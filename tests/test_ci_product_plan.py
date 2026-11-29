from pathlib import Path
import json
import sys
import pytest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools/ci'))
import product_plan as pp
import payload

def plan(files,event="pull_request",profile="none"):
    return pp.make(event,files,'a'*40,'b'*40,'c'*40,profile)
def states(p):
    return {"plan":{"result":"success"}, **{k:{"result":"success" if v else "skipped",
        "outputs":{"receipt":pp.digest([p["id"],k,p["revision"],p["tree"]])}} for k,v in p["jobs"].items()}}
def test_owned_plans():
    d=plan(["docs/architecture/contract.md"]); assert d["docs_only"] and not any(d["jobs"].values())
    assert all(plan(["docs/inputs.py"])["groups"].values())
    f=plan(["fixtures/nw14/hotel_corridor.production.json"]);assert f["groups"]["native"] and f["groups"]["portable"] and not f["groups"]["core"]
    assert plan(["tools/nw07_export.py"])["groups"]["film"]
    assert plan(["src/studio/preview.cpp"])["groups"]["studio"]
    for event in ("push","schedule","workflow_dispatch"): assert all(plan([],event)["groups"].values())
@pytest.mark.parametrize("result",["skipped","failure","cancelled","neutral",""])
def test_selected_job_cannot_disappear(result):
    p=plan(["tools/nw07_export.py"]);n=states(p);pp.verdict(p,n)
    n["windows-production"]["result"]=result
    with pytest.raises(ValueError):pp.verdict(p,n)
def test_foreign_receipt_missing_or_unselected_execution():
    p=plan(["README.md"]); n=states(p);n["cpu-reference"]["result"]="success"
    with pytest.raises(ValueError):pp.verdict(p,n)
    del n["plan"]
    with pytest.raises(ValueError):pp.verdict(p,n)
    p=plan(["unknown"]);n=states(p);n["windows-production"]["outputs"]={}
    with pytest.raises(ValueError):pp.verdict(p,n)
def test_exact_work_group_manifest_and_revision(monkeypatch):
    p=plan(["unknown"]);monkeypatch.setattr(pp,"git",lambda *args:"b"*40 if "HEAD^{tree}" in args else "a"*40)
    pp.check(p);p["groups"]["gpu"]=False
    with pytest.raises(ValueError):pp.check(p)
    p=plan(["unknown"]);monkeypatch.setattr(pp,"git",lambda *args:"d"*40)
    with pytest.raises(ValueError):pp.check(p)
def test_payload_bytes_extras_and_configuration(tmp_path):
    p=plan(["unknown"]);f=tmp_path/"fixture.exe";f.write_bytes(b"one");a=payload.bind(tmp_path,p,"release")
    assert a!=payload.bind(tmp_path,p,"diagnostics");f.write_bytes(b"two")
    assert a!=payload.bind(tmp_path,p,"release");f.write_bytes(b"one");(tmp_path/"lib").write_bytes(b"x")
    assert a!=payload.bind(tmp_path,p,"release")
def test_delivery_is_offline_and_explicit():
    with pytest.raises(ValueError):plan(["unknown"],event="push",profile="gpu")
    assert all(plan(["unknown"],profile="gpu")["groups"].values())
    for profile in pp.PROFILES[1:]:
        p=plan([],"workflow_dispatch",profile)
        assert not any("physical" in name for name in p["jobs"]) and p["groups"]["portable"]
    ci=(ROOT/".github/workflows/ci.yml").read_text()
    delivery=(ROOT/".github/workflows/artifact-delivery.yml").read_text()
    for text in (ci,delivery):assert "self-hosted" not in text and "pull_request_target" not in text and "hardware-validation.yml" not in text
def test_duplicate_portable_owner_or_missing_namespace_fails():
    from portable_tests import check_collection
    fam={"name":"a","patterns":["tests/a.py"]}
    with pytest.raises(ValueError): check_collection(["tests/a.py::x"],{"families":[fam,fam]})
    with pytest.raises(ValueError): check_collection(["tests/b.py::x"],{"families":[fam]})

def test_missing_impact_map_never_narrows_native_fallback(tmp_path,monkeypatch):
    monkeypatch.setattr(pp.impact,"DEFAULT_MAP",tmp_path/"missing")
    p=plan(["fixtures/nw14/hotel_corridor.nwgraph"])
    assert all(p["groups"].values()) and p["routing_error"]

def test_canonical_changes_reach_all_consumers():
    p=plan(["tools/canonical_export_reproducibility.py"])
    assert all(p["groups"][g] for g in ("canonical","compact","gpu","geometry"))

def test_delivery_source_migration_floor():
    from authorize_source import authorize
    import subprocess
    sha="a"*40
    def old(argv,**kw):
        return subprocess.CompletedProcess(argv,0,sha+"\n" if "rev-parse" in argv else "", "")
    with pytest.raises(ValueError,match="predates"):
        authorize(sha,run=old)
    with pytest.raises(ValueError,match="full lowercase"):
        authorize("main",run=old)

def test_reviewed_node_cannot_disappear_with_surviving_family():
    from portable_tests import check_collection
    with pytest.raises(ValueError,match="missing reviewed"):
        check_collection(["tests/f.py::b"],{"families":[{"name":"f","patterns":["tests/f.py"]}]},["tests/f.py::a","tests/f.py::b"])

def test_capability_build_selects_film_consumer():
    assert plan(["src/nw11/CMakeLists.txt"])["groups"]["film"]

def test_attempt_benchmark_rejects_missing_retried_or_duplicate_jobs():
    import benchmark
    r={"id":17,"status":"completed","head_sha":"a"*40,"conclusion":"success","html_url":"run","run_attempt":2,
       "created_at":"2026-01-01T10:00:00Z","run_started_at":"2026-01-02T10:00:00Z"}
    j={"id":1,"run_id":17,"run_attempt":2,"head_sha":r["head_sha"],"name":"compile","html_url":"job","status":"completed",
       "started_at":"2026-01-02T10:00:02Z","completed_at":"2026-01-02T10:01:02Z","conclusion":"success","steps":[]}
    report=benchmark.measure(r,{"total_count":1,"jobs":[j]})
    assert (report["elapsed_seconds"],report["runner_minutes"],report["first_job_queue_seconds"])==(62,1,2)
    for n,jobs in ((2,[j]),(2,[j,j]),(1,[{**j,"run_attempt":1}]),(1,[{**j,"head_sha":"b"*40}])):
        with pytest.raises(ValueError):benchmark.measure(r,{"total_count":n,"jobs":jobs})

def test_premerge_artifact_is_qualified_by_exact_source_run_and_attempt():
    from delivery_receipt import qualify
    sha,head,base,tree=(x*40 for x in "abcd");repo="owner/nodewerk"
    run={"repository":{"full_name":repo},"head_repository":{"full_name":repo},"conclusion":"success","id":33,"run_attempt":2,
         "head_branch":"work","head_sha":head,"path":".github/workflows/ci.yml","event":"pull_request",
         "pull_requests":[{"base":{"sha":base,"ref":"main"},"head":{"sha":head}}]}
    jobs=[{"name":"ci-verdict","conclusion":"success","run_id":33,"run_attempt":2,"steps":[{"name":f"Qualified {sha} tree {tree}","conclusion":"success"}]}]
    commit={"sha":sha,"tree":{"sha":tree},"parents":[{"sha":base},{"sha":head}]}
    assert qualify(repo,run,jobs,commit,sha,"film-native")==tree
    for bad in ({**run,"head_repository":{"full_name":"foreign"}},{**run,"run_attempt":1},{**run,"conclusion":"failure"}):
        with pytest.raises(ValueError):qualify(repo,bad,jobs,commit,sha,"film-native")
    with pytest.raises(ValueError):qualify(repo,run,jobs,{**commit,"parents":[{"sha":base}]},sha,"film-native")
    with pytest.raises(ValueError,match="CleanSystem"):qualify(repo,run,jobs,commit,sha,"clean-system")
    for replacement in ({**commit,"sha":"e"*40},{**commit,"tree":{"sha":"f"*40}}):
        with pytest.raises(ValueError,match="synthetic merge"):
            qualify(repo,run,jobs,replacement,replacement["sha"],"film-native")
    physical={**run,"path":".github/workflows/hardware-validation.yml","head_sha":sha,"head_branch":"main","event":"workflow_dispatch"}
    job={**jobs[0],"name":"Physical Windows 11 x64 GPU Evidence & CleanSystem Package","steps":[{"name":name,"conclusion":"success"} for name in ("Run NW-01 Full physical-evidence validation","Upload NW-01 clean-system deployment","Enforce verified Full baseline")]}
    assert qualify(repo,physical,[job],commit,sha,"clean-system")==tree
    for event in ("push","workflow_dispatch"):
        legacy={**physical,"path":".github/workflows/ci.yml","event":event}
        assert qualify(repo,legacy,[job],commit,sha,"clean-system")==tree
        with pytest.raises(ValueError,match="CleanSystem"):
            qualify(repo,legacy,[{**job,"steps":job["steps"][:2]}],commit,sha,"clean-system")

def test_cpu_reference_rejects_semantically_wrong_or_corrupt_pixels(tmp_path,monkeypatch):
    import cpu_reference as cpu
    import hashlib
    monkeypatch.setattr(cpu.nw08_editor,"emit_graph_text",lambda g:g)
    data=cpu.doubles([0.1,0.2,0.3,1.])
    (tmp_path/"frame-7.f64le").write_bytes(data)
    row={"file":"frame-7.f64le","sha256":hashlib.sha256(data).hexdigest(),"tick":7,"size":[1,1],"graph":cpu.key("full graph",7,(1,1))[0]}
    (tmp_path/"oracle.json").write_text(json.dumps({"revision":"c"*40,"format":"graph-cpu-f64le-v1","frames":[row]}))
    assert list(cpu.load(tmp_path,"full graph",[7],[1,1],"c"*40).values())[0][1]==0.2
    with pytest.raises(ValueError,match="semantic"):cpu.load(tmp_path,"mutated graph",[7],[1,1],"c"*40)
    with pytest.raises(ValueError,match="incomplete"):cpu.load(tmp_path,"full graph",[8],[1,1],"c"*40)
    (tmp_path/"frame-7.f64le").write_bytes(data[::-1])
    with pytest.raises(ValueError,match="corrupt"):cpu.load(tmp_path,"full graph",[7],[1,1],"c"*40)

def test_reviewed_linux_skip_uses_literal_parameter_id_and_reason():
    from portable_tests import Audit
    row="tests/test_nw09_export_and_package.py::test_history_hlsl_compiles_with_real_dxc_when_available[fixture0]"
    allowed=json.loads((ROOT/"ci/portable-platform-skips.json").read_text())
    audit=Audit(allowed);audit.nodes={row:"nw09"};audit.completed={row}
    audit.skips={row:"Skipped: "+allowed[row]};audit.verify()
    audit.skips={row.replace("fixture0","future-fixture"):"Skipped: "+allowed[row]}
    with pytest.raises(ValueError,match="unexpected skip"):audit.verify()

def test_oracle_rendezvous_never_consumes_foreign_attempt_or_missing_hash():
    from wait_oracle import choose
    p="cpu-oracle-2-plan-";hash="a"*64
    a={"name":p+hash,"expired":False,"workflow_run":{"id":12}}
    assert choose([a],p,12)==(p+hash,hash)
    assert choose([a],"cpu-oracle-1-plan-",12) is None
    for artifacts in ([{**a,"name":p+"missing"}],[{**a,"workflow_run":{"id":13}}],[a,a]):
        with pytest.raises(ValueError):choose(artifacts,p,12)

def test_fresh_native_target_is_bound_to_its_own_tracked_inputs(tmp_path):
    from production_targets import select
    import subprocess
    def git(*args):
        return subprocess.check_output(["git",*args],cwd=tmp_path,text=True).strip()
    def write(name,obj):
        p=tmp_path/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(obj))
    def commit():
        git("add","-A");git("-c","user.name=Test","-c","user.email=test@example.invalid","commit","-m","fixture")
    git("init","-q")
    for n in ("old","new"):
        pre="productions/"+n
        d={"id":n,"format":"nw13.production","rendering":{"work_profile":"production-v1"},
           "graph":pre+".nwgraph","song":pre+".song.json","scene":"shared/scene.json","geometry":"shared/geo.json"}
        write(pre+".production.json",d)
        for k in ("song","scene","geometry","graph"):write(d[k],{k:"fixture"})
    registry={"version":1,"current":"old","native":{"old":{"manifest":"productions/old.production.json"}},"reference_sources":["shared/scene.json"]}
    write("ci/production-targets.v1.json",registry);commit()
    with pytest.raises(ValueError,match="register new production"):select(["productions/new.nwgraph"],tmp_path)
    registry["native"]["new"]={"manifest":"productions/new.production.json"};write("ci/production-targets.v1.json",registry);commit()
    chosen,unique=select(["productions/new.nwgraph"],tmp_path)
    assert len(chosen)==1;target=chosen[0]
    assert target["id"]=="new" and target["inputs"]["productions/new.nwgraph"]==git("rev-parse","HEAD:productions/new.nwgraph")
    assert "shared/scene.json" not in unique and "productions/new.song.json" in unique
    for event in (["productions/new.nwgraph","productions/old.nwgraph"],["shared/scene.json"],["shared/geo.json"],[]):
        assert [t["id"] for t in select(event,tmp_path)[0]]==["old","new"]
    with pytest.raises(ValueError,match="unregistered authored"):select(["productions/unknown.png"],tmp_path)

def test_benchmark_binds_executed_verdict_checkout_not_pull_request_head():
    import benchmark
    h,s,t=(c*40 for c in "abc")
    r={"id":41,"status":"completed","head_sha":h,"conclusion":"success","html_url":"run","run_attempt":1,"name":"Continuous Integration","path":".github/workflows/ci.yml",
       "created_at":"2026-01-01T10:00:00Z","run_started_at":"2026-01-01T10:00:00Z"}
    j={"id":1,"run_id":41,"run_attempt":1,"head_sha":h,"name":"ci-verdict","html_url":"job","status":"completed",
       "started_at":"2026-01-01T10:00:02Z","completed_at":"2026-01-01T10:01:02Z","conclusion":"success","steps":[]}
    with pytest.raises(ValueError,match="verified tested"):benchmark.measure(r,{"total_count":1,"jobs":[j]})
    j["steps"]=[{"name":f"Qualified {s} tree {t}","started_at":j["started_at"],"completed_at":j["completed_at"],"conclusion":"success"}]
    report=benchmark.measure(r,{"total_count":1,"jobs":[j]});assert (report["tested_source"],report["tested_tree"])==(s,t)

def test_partial_rerun_without_current_producer_fails_fast():
    from wait_oracle import can_wait
    j={"name":"deliver / cpu-reference","run_attempt":2,"status":"in_progress"}
    can_wait([j],2,"cpu-reference")
    for jobs in ([],[{**j,"run_attempt":1}],[{**j,"status":"completed"}],[{**j,"name":"other"}]):
        with pytest.raises(ValueError,match="Re-run all jobs"):can_wait(jobs,2,"cpu-reference")

def test_only_native_delivery_does_not_compute_small_film_controls():
    for profile in ("production","film-native"):
        p=plan([],"workflow_dispatch",profile)
        assert p["groups"]["native"] and not p["groups"]["cpu"] and not p["groups"]["film"]

def test_all_selected_native_roles_checked_at_download(tmp_path,monkeypatch):
    import native_production as production
    targets=[{"id":n,"manifest":"fixtures/"+n+".json","inputs":{}} for n in ("second","first")]
    p={"revision":"a"*40,"tree":"b"*40,"targets":targets}
    for t in targets:
        role=tmp_path/"targets"/t["id"];role.mkdir(parents=True)
        (role/"nodewerk-player.exe").write_bytes(t["id"].encode());(role/"build.json").write_text("{}")
    visited=[]
    monkeypatch.setattr(production,"verify_role",lambda r,t,p:visited.append(t["id"]))
    production.assemble(p,tmp_path);production.verify_set(p,tmp_path)
    assert visited==["second","first"]
    assert (tmp_path/"nodewerk-player.exe").read_bytes()==b"second"
    with pytest.raises(ValueError,match="role set"):production.verify_set({**p,"targets":targets[:1]},tmp_path)
    (tmp_path/"targets/first/nodewerk-player.exe").write_bytes(b"another-role")
    with pytest.raises(ValueError,match="file hash"):production.verify_set(p,tmp_path)

def test_probe_transfer_uses_reproducibility_lane_when_gpu_and_film_selected():
    ci=(ROOT/".github/workflows/ci.yml").read_text()
    assert ci.count("cmake --build build/nw13-probe --target nw11_capability_probe")==1
    assert "groups.gpu == false && (" in ci and "wait_oracle.py capability-probe" in ci
    assert "Verify film capability probe source, configuration and binary hash" in ci
