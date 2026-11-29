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
    jobs=[{"name":"ci-verdict","conclusion":"success","run_id":33,"run_attempt":2}]
    commit={"sha":sha,"tree":{"sha":tree},"parents":[{"sha":base},{"sha":head}]}
    assert qualify(repo,run,jobs,commit,sha,"film-native")==tree
    for bad in ({**run,"head_repository":{"full_name":"foreign"}},{**run,"run_attempt":1},{**run,"conclusion":"failure"}):
        with pytest.raises(ValueError):qualify(repo,bad,jobs,commit,sha,"film-native")
    with pytest.raises(ValueError):qualify(repo,run,jobs,{**commit,"parents":[{"sha":base}]},sha,"film-native")
    with pytest.raises(ValueError,match="CleanSystem"):qualify(repo,run,jobs,commit,sha,"clean-system")
    physical={**run,"path":".github/workflows/hardware-validation.yml","head_sha":sha,"head_branch":"main","event":"workflow_dispatch"}
    assert qualify(repo,physical,[{**jobs[0],"name":"Physical Windows 11 x64 GPU Evidence & CleanSystem Package"}],commit,sha,"clean-system")==tree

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
