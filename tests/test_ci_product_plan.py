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
    with pytest.raises(ValueError):plan(["unknown"],profile="gpu")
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
