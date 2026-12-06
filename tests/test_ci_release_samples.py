"""Portable planner, closed-input, transport/readback and artifact identity regressions.

Native linking and native PowerShell processes are separately owned by Windows.
"""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools/ci"),str(ROOT/"tools")]
import product_plan as pp
import payload
import release_sample_delivery as delivery
import release_samples as rs
import nodewerkc
from test_ci_product_plan import plan, states
from test_nw20_cube_delivery import pe
from test_nw29_whole_film import portable_dxc

FIX=rs.FIXTURE
FOLDER=rs.folder(FIX)
def commit(repo):
    subprocess.run(["git","-C",str(repo),"add","-A"],check=True)
    subprocess.run(["git","-C",str(repo),"-c","user.name=Test","-c","user.email=test@invalid","commit","-qm","fixture"],check=True)
    return rs.git(repo,"rev-parse","HEAD").decode().strip()
def repo(tmp_path):
    p=tmp_path/"test";p.mkdir();subprocess.run(["git","init","-q",str(p)],check=True)
    shutil.copytree(ROOT/FOLDER,p/FOLDER);commit(p)
    return p
def modify(p,func):
    doc=json.loads(p.read_bytes());func(doc);p.write_text(json.dumps(doc))
def test_exact_fixture_preflight_and_missing_optional_projects(tmp_path):
    root=repo(tmp_path); c=rs.catalog(root);assert set(c)=={FIX}
    folder=tmp_path/"edit"; delivery.stage_sources(root,c[FIX],folder)
    delivery.preflight_sources(folder,FIX,c[FIX])
    film=delivery.composition(folder,FIX,c[FIX]);assert film.score_end==12000 and len(film.clips)==1
    assert rs.select(c,["README.md"])=={} and rs.select(c,[FOLDER+"orb.nwgraph"])==c
    assert rs.select(c,["src/player/a.cpp"])==c and rs.select(c,[],comprehensive=True,explicit=True)=={}
    edited=folder/"chromatic-transit.nwgraph";edited.write_text(edited.read_text().replace("orb.nwgraph","spare.nwgraph"))
    shutil.copyfile(folder/"orb.nwgraph",folder/"spare.nwgraph")
    with pytest.raises(ValueError,match="declared roles"):delivery.preflight_sources(folder,FIX,c[FIX])
    with pytest.raises(ValueError,match="dependency closure"):delivery.composition(folder,FIX,c[FIX])
@pytest.mark.parametrize("kind",["unknown","missing","partial","unlisted","duplicate","traversal","foreign","raw","reserved","duplicate-key"])
def test_declared_roles_fail_closed(tmp_path,kind):
    root=repo(tmp_path);folder=root/FOLDER;mf=folder/"delivery.json"
    if kind=="unknown":
        p=root/"samples"/"not-a-release";p.mkdir(parents=True);(p/"README.md").write_text("no")
    elif kind=="missing":(folder/"orb.nwgraph").unlink()
    elif kind=="partial":mf.unlink()
    elif kind=="unlisted":(folder/"forgotten.nwgraph").write_text("no")
    elif kind=="duplicate":modify(mf,lambda d:d["children"].append("orb.nwgraph"))
    elif kind=="traversal":modify(mf,lambda d:d["children"].append("../unrelated.nwgraph"))
    elif kind=="foreign":modify(mf,lambda d:d["titles"].append("step.song.json"))
    elif kind=="raw":modify(mf,lambda d:d["evidence"].append("evidence/original.mp3"))
    elif kind=="reserved":modify(mf,lambda d:d["tools"].append("aux.ps1"))
    else:mf.write_text(mf.read_text().replace('"version": 1','"version": 9, "version": 1'))
    commit(root)
    with pytest.raises(ValueError):rs.catalog(root)
def test_independent_lanes_and_mixed_union(monkeypatch):
    fixture=rs.catalog(ROOT)[FIX];c={FIX:fixture}
    for s in ("black-hole-gargantua","galloping-horse"):
        score,sha,end=rs.SCORES[s];graph=rs.folder(s)+s+".nwgraph"
        c[s]={"inputs":{graph:{"role":"graph"},score:{"role":"score"}},"graph":graph,"score":score,"score_sha256":sha,"end":end}
    monkeypatch.setattr(rs,"catalog",lambda *a,**kw:c)
    left,right=list(c)[1:];graph=c[left]["graph"]
    assert set(plan([graph])["release_samples"])=={left}
    assert set(plan([c[left]["score"],"README.md"])["release_samples"])=={left}
    assert set(plan([graph,c[right]["graph"]])["release_samples"])=={left,right}
    assert set(plan(["src/player/other.cpp"])["release_samples"])==set(c)
    assert plan(["src/nw11/capability_probe.cpp"])["release_samples"]=={}
    assert {k for k,v in plan([graph,"README.md"])["jobs"].items() if v}=={"portable-contracts",rs.JOB}
    historical="fixtures/nw14/hotel_corridor.production.json"
    old=plan([historical]);mixed=plan([historical,graph])
    assert mixed["groups"]==old["groups"] and mixed["targets"]==old["targets"] and mixed["cube_target"]==old["cube_target"]
    assert all(v==mixed["jobs"][k] for k,v in old["jobs"].items() if k!=rs.JOB)
    assert mixed["release_samples"]=={left:c[left]}
    with pytest.raises(ValueError):plan(["samples/unowned/extra.nwgraph"])
def test_only_prior_owned_removed_peers_route_to_surviving_film(tmp_path):
    root=repo(tmp_path);src=root/FOLDER;mf=src/"delivery.json"
    (src/"old.md").write_text("superseded proof note")
    modify(mf,lambda d:d["docs"].append("old.md"))
    base=commit(root)
    (src/"old.md").unlink()
    modify(mf,lambda d:d["docs"].remove("old.md"))
    commit(root);current=rs.catalog(root)
    assert rs.removed_inputs(current,[FOLDER+"old.md"],root,base)=={FOLDER+"old.md":FIX}
    for owner,path in ((current,FOLDER+"invented.md"),({},FOLDER+"old.md")):
        with pytest.raises(ValueError,match="unregistered"):
            rs.removed_inputs(owner,[path],root,base)

def test_missing_or_foreign_receipts_do_not_qualify(monkeypatch,tmp_path):
    p=plan([FOLDER+"orb.nwgraph"]);n=states(p);pp.verdict(p,n)
    for result in ("cancelled","failure","skipped","missing"):
        bad=deepcopy(n);bad[rs.JOB]["result"]=result
        with pytest.raises(ValueError):pp.verdict(p,bad)
    for key in ("receipt","samples","samples_id"):
        bad=deepcopy(n);bad[rs.JOB]["outputs"].pop(key)
        with pytest.raises(ValueError):pp.verdict(p,bad)
    (tmp_path/"x").write_bytes(b"fixture")
    monkeypatch.setenv("GITHUB_RUN_ID","73");monkeypatch.setenv("GITHUB_RUN_ATTEMPT","1")
    a=payload.bind(tmp_path,p,rs.ROLE)
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT","2");assert payload.bind(tmp_path,p,rs.ROLE)!=a
def test_bound_authentic_pr_head(tmp_path,monkeypatch):
    root=repo(tmp_path);base=rs.git(root,"rev-parse","HEAD").decode().strip()
    (root/"change").write_text("head");head=commit(root)
    tree=rs.git(root,"rev-parse","HEAD^{tree}").decode().strip()
    merge=subprocess.check_output(["git","-C",str(root),"-c","user.name=Test","-c","user.email=test@invalid","commit-tree",tree,"-p",base,"-p",head,"-m","integration"]).decode().strip()
    c=rs.catalog(root);p={"revision":merge,"tree":tree,"id":"e"*64,"jobs":{rs.JOB:True},"release_samples":c}
    monkeypatch.setenv("GITHUB_RUN_ID","42");monkeypatch.setenv("GITHUB_RUN_ATTEMPT","1")
    monkeypatch.setattr(delivery,"facts",lambda:("pull_request",merge,base,head,"none"))
    ident=delivery.identity(p,root);assert (ident["source"],ident["source_tree"],ident["qualified_merge"])==(head,tree,merge)
    bad=deepcopy(p);bad["release_samples"][FIX]["end"]+=1
    with pytest.raises(ValueError,match="editable inputs"):delivery.identity(bad,root)
    monkeypatch.setattr(delivery,"facts",lambda:("pull_request",merge,head,base,"none"))
    with pytest.raises(ValueError,match="authenticated PR"):delivery.identity(p,root)
def test_archive_reopened_and_decoded_outside_producer(tmp_path,portable_dxc,monkeypatch):
    # The minimal PE envelope is a portable fixture with no actual linker
    # imports. Windows owns a real import directory/inbox closure.
    monkeypatch.setattr(delivery,"windows_imports",lambda path:["KERNEL32.dll"])
    t=rs.catalog(ROOT)[FIX];source=tmp_path/"stage";delivery.stage_sources(ROOT,t,source)
    film=delivery.composition(source,FIX,t);assets=tmp_path/"export"
    assert nodewerkc.main(["export",str(source/(FIX+".nwgraph")),str(assets),"--allow-unpinned-dxc"])==0
    image=pe((assets/"film.nwp").read_bytes());report=json.loads((assets/"composition.json").read_bytes())
    report.update(executable_sha256=rs.sha(image),executable_bytes=len(image),delivery_state="whole-film-executable",native_assets_verified=True)
    fields=delivery.describe(FIX,t,film,image,report);ident={"source":"1"*40,"source_tree":"2"*40,"plan":"3"*64,"run":"75","attempt":"1"}
    cfg=delivery.toolchain(ROOT,"HEAD");e=delivery.receipt(FIX,t,ident,fields,cfg,["KERNEL32.dll"])
    # Replace the actual visual parameter buffer, preserving a valid
    # container and approval-worthy sound/timeline. A forged hash report must
    # not let this wrong visual package pass the independent reader.
    from dataclasses import replace
    import nwp_package
    raw_report=deepcopy(report);model=nwp_package.decode_package((assets/"film.nwp").read_bytes())
    at=next(i for i,v in enumerate(model.parameters) if v.type=="film_scene_v1")
    visual=source/"orb.nwgraph";original=visual.read_text()
    visual.write_text(original.replace("0.78,0.27,0.08","0.23,0.69,0.43"))
    altered_film=delivery.composition(source,FIX,t)
    altered_data,_,_,_=delivery.nw20_whole_film.scene_program(altered_film.clips[0],0,16,1,delivery.EXTENT,
         partition_stack=False,near_first=False,height_cache=False,pre_height_cache=False)
    visual.write_text(original)
    assert altered_data!=model.parameters[at].value
    model.parameters[at]=replace(model.parameters[at],value=altered_data);other=nwp_package.encode_package(model)
    raw_report.update(package_sha256=rs.sha(other),executable_sha256=rs.sha(pe(other)))
    with pytest.raises(ValueError,match="embedded scene differs"):
        delivery.describe(FIX,t,film,pe(other),raw_report)
    members={"receipt.json":json.dumps(e).encode(),"composition.json":json.dumps(report).encode(),FIX+".exe":image,
        "OPEN.md":delivery.GUIDE.format(FIX).encode(),**{"editable/"+i["name"]:rs.git(ROOT,"cat-file","blob",i["blob"]) for i in t["inputs"].values()}}
    for i,kind in enumerate(("good","wrong-score","wrong-head","wrong-controls","absent","foreign","linked","duplicate","extra")):
        archive=tmp_path/(kind+".zip");work=tmp_path/("check"+str(i));work.mkdir();current=dict(members)
        if kind=="wrong-score":
            altered=deepcopy(report);altered["score_sha256"]="0"*64;current["composition.json"]=json.dumps(altered)
        elif kind=="wrong-head":
            altered=deepcopy(e);altered["source"]="f"*40;current["receipt.json"]=json.dumps(altered)
        elif kind=="wrong-controls":current["editable/step.song.json"]=b"{}"
        elif kind=="absent":del current[FIX+".exe"]
        elif kind=="foreign":current[FIX+".exe"]=pe(b"not the package")
        elif kind=="extra":current["unexpected.wav"]=b"no"
        with zipfile.ZipFile(archive,"w") as z:
            for name,data in current.items():
                info=zipfile.ZipInfo(name)
                if kind=="linked" and name=="OPEN.md":info.external_attr=0o120777<<16
                z.writestr(info,data)
            if kind=="duplicate":
                with pytest.warns(UserWarning):z.writestr("OPEN.md",b"again")
        if kind=="good":delivery.verify_one(ROOT,FIX,t,ident,archive,work,cfg)
        else:
            with pytest.raises((ValueError,RuntimeError)):delivery.verify_one(ROOT,FIX,t,ident,archive,work,cfg)
def test_workflow_round_trip_and_one_export_per_film():
    flow=(ROOT/".github/workflows/ci.yml").read_text();before=flow.split("\n  windows-release-samples:\n")[1].split("\n  windows-whole-film-proof:\n")[0]
    assert before.count("release_sample_delivery.py build")==1 and "shell: powershell" in before
    assert before.index(" preflight ")<before.index("windows-build")<before.index(" build --out")<before.index("payload.py seal")<before.index("upload-artifact")
    verdict=flow.split("\n  ci-verdict:\n")[1]
    assert verdict.index("product_plan.py verdict")<verdict.index("needs.windows-release-samples.outputs.samples_id")<verdict.index("release_sample_delivery.py verify")
    assert 'value.pop("windows-release-samples")["result"]=="skipped"' in verdict
