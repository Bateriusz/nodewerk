"""Portable planner, closed-input, transport/readback and artifact identity regressions.

Native linking and native PowerShell processes are separately owned by Windows.
"""
from copy import deepcopy
import json
import os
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
    # Bind optional operators to checked-in graph blobs, not path globs,
    # working files or comments matching an operator's spelling.
    route = ["tools/section_loft.py"]
    orb = root/FOLDER/"orb.nwgraph"
    ordinary = orb.read_text()
    orb.write_text("# nw.geom.section_loft@1.0.0 is intentionally absent\n" + ordinary)
    commit(root)
    unbound = rs.catalog(root)[FIX]
    orb.write_text(ordinary.replace("nw.geom.sphere@1.0.0", "nw.geom.section_loft@1.0.0")
        .replace("param radius 0.06833333333333333", 'param sections "[[0,0,0,0.1,0.2],[1,0,0,0.1,0.2]]"'))
    commit(root)
    bound = rs.catalog(root)[FIX]
    orb.write_text(ordinary)  # unstaged: planner must still use the enrolled blob
    projects = {"uses-loft":bound, "mentions-only":unbound}
    assert rs.select(projects,route,root=root) == {"uses-loft":bound}
    assert not rs.select(projects,["tools/section_loft_delivery.py"],root=root)
    assert not rs.select(projects,route,root=root,explicit=True)
    assert rs.select(projects,["src/player/a.cpp"],root=root) == projects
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
def test_exact_windows_setup_and_consumer_paths_select_all_enrolled_only(monkeypatch):
    first=rs.catalog(ROOT)[FIX]
    # The catalog has no enrollments for missing sample folders; this fake
    # extra real registration tests a shared input cannot select just one.
    pair={FIX:first,"galloping-horse":first}
    monkeypatch.setattr(rs,"catalog",lambda *a,**kw:pair)
    paths=(
        ".github/actions/windows-build/action.yml", "benchmarks/toolchain-manifest.v1.json",
        "tools/nw01/bootstrap-windows.ps1", "tools/nw01/enter-build-env.ps1",
        "tools/nw01/doctor.ps1", "tools/nw01/Nw01.Windows.psm1",
        "tools/nw01/toolchain-sources.json", "tools/nw01/tool-version-identities.json",
        "tools/ci/portable_cache_key.py", "tools/ci/profile_command.py", "tools/ci/profiling.py",
        "tools/nw11_pe_dependencies.py", "tools/ci/cube_delivery.py", "tools/ci/whole_film_proof.py",
    )
    for path in paths:
        assert (ROOT/path).is_file()
        current=plan([path]); assert current["jobs"][rs.JOB],path
        assert set(current["release_samples"])==set(pair),path
        historical=plan([path],event="workflow_dispatch",profile="examples")
        assert not historical["jobs"][rs.JOB] and not historical["release_samples"],path
    for path in ("tools/nw01/capture-hardware.ps1","tools/nw01/evidence-summary.ps1",
                 "src/nw11/capability_probe.cpp","tools/ci/sample_audio_audition.py"):
        assert not rs.select(pair,[path]),path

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
    rs.git(root,"update-ref","refs/remotes/origin/main",base)
    c=rs.catalog(root);p={"revision":merge,"tree":tree,"base":base,"id":"e"*64,"jobs":{rs.JOB:True},"release_samples":c}
    monkeypatch.delenv("GITHUB_ACTIONS",raising=False)
    monkeypatch.setenv("GITHUB_RUN_ID","42");monkeypatch.setenv("GITHUB_RUN_ATTEMPT","1")
    monkeypatch.setattr(delivery,"facts",lambda:("pull_request",merge,base,head,"none"))
    ident=delivery.identity(p,root);assert (ident["source"],ident["source_tree"],ident["qualified_merge"])==(head,tree,merge)
    bad=deepcopy(p);bad["release_samples"][FIX]["end"]+=1
    with pytest.raises(ValueError,match="editable inputs"):delivery.identity(bad,root)
    monkeypatch.setattr(delivery,"facts",lambda:("pull_request",merge,head,base,"none"))
    with pytest.raises(ValueError,match="authenticated PR"):delivery.identity(p,root)
def test_authentic_stale_base_runner_and_outcomes(tmp_path):
    """Run the real planner and producer/verdict entry points on Git objects."""
    root=tmp_path/"clone"
    env={**os.environ,"GIT_AUTHOR_NAME":"CI fixture","GIT_AUTHOR_EMAIL":"ci@example.invalid",
         "GIT_COMMITTER_NAME":"CI fixture","GIT_COMMITTER_EMAIL":"ci@example.invalid"}
    subprocess.run(["git","clone","-q","--no-local","--depth=1",str(ROOT),str(root)],
                   check=True,env=env)
    def git(*args):
        return subprocess.check_output(["git",*args],cwd=root,env=env,text=True).strip()
    def commit(*parents,message,tree=None):
        opts=[option for parent in parents for option in ("-p",parent)]
        return git("commit-tree",tree or git("write-tree"),*opts,"-m",message)
    def checkout(rev):
        git("-c","core.autocrlf=false","checkout","-q","--detach",rev)
    initial=git("rev-parse","HEAD")
    (root/"README.md").write_bytes((root/"README.md").read_bytes()+b"\n")
    git("add","README.md");actual=commit(initial,message="main advanced after PR creation")
    side=commit(initial,message="off-main PR branch")
    checkout(actual)
    checkout(initial)
    sample=FOLDER+"README.md"
    (root/sample).write_bytes((root/sample).read_bytes()+b"\n")
    git("add",sample);head=commit(initial,message="change one exact sample")
    checkout(head)
    (root/"README.md").write_bytes((root/"README.md").read_bytes()+b"\n")
    git("add","README.md")
    merge=commit(actual,head,message="Actions synthetic merge")
    octopus=commit(actual,head,side,message="not a two-parent Actions merge")
    wrong=commit(actual,side,message="unexpected second parent")
    off_main=commit(side,head,message="first parent is not on main")
    checkout(merge);tree=git("rev-parse","HEAD^{tree}")
    later=commit(actual,side,message="main advanced again and merged a side PR",tree=git("rev-parse",actual+"^{tree}"))
    git("update-ref","refs/remotes/origin/main",later)
    event_path=tmp_path/"event.json";out=tmp_path/"action-output.txt";summary=tmp_path/"summary.md"
    name="Bateriusz/nodewerk"
    raw={"action":"synchronize","number":92,"repository":{"full_name":name},
         "pull_request":{"number":92,"base":{"sha":initial,"ref":"main","repo":{"full_name":name}},
                     "head":{"sha":head,"ref":"sample-proof","repo":{"full_name":name}}}}
    def set_event(event):
        event_path.write_text(json.dumps(event),encoding="utf-8")
    set_event(raw)
    env.update(GITHUB_ACTIONS="true",GITHUB_REPOSITORY=name,GITHUB_EVENT_NAME="pull_request",
               GITHUB_SHA=merge,GITHUB_EVENT_PATH=str(event_path),GITHUB_OUTPUT=str(out),
               GITHUB_STEP_SUMMARY=str(summary),GITHUB_RUN_ID="777",GITHUB_RUN_ATTEMPT="2")
    planner=[sys.executable,"tools/ci/product_plan.py"]
    producer=[sys.executable,"tools/ci/release_sample_delivery.py"]
    def run(cmd, extra=None, fail=None):
        proc=subprocess.run(cmd,cwd=root,env={**env,**(extra or {})},text=True,capture_output=True)
        if fail is None:assert proc.returncode==0,proc.stdout+proc.stderr
        else:assert proc.returncode and fail in proc.stderr,proc.stdout+proc.stderr
        return proc
    run([*planner,"plan"])
    record=json.loads(out.read_text().split("=",1)[1])
    assert (record["revision"],record["tree"],record["base"],record["paths"])==(merge,tree,actual,[sample])
    assert set(record["release_samples"])=={FIX} and record["routing_error"] is None
    ctx={"PLAN":json.dumps(record)}
    run([*planner,"check"],ctx)
    run([*producer,"preflight","--out",str(tmp_path/"unused")],ctx)
    # Downstream authenticates the same effective base and must not accept a
    # successful producer with no uploaded or wrong output, even on a rerun.
    need=states(record)
    run([*planner,"verdict"],{**ctx,"NEEDS":json.dumps(need)})
    del need[rs.JOB]["outputs"]["samples_id"]
    run([*planner,"verdict"],{**ctx,"NEEDS":json.dumps(need)},"missing or malformed samples payload receipt")
    run([*producer,"verify","--out",str(tmp_path/"absent")],ctx,"wrong selected sample artifact inventory")
    for mode in ("ahead","side-advertised","fork","foreign-target","off-main","octopus","wrong-head"):
        evt=deepcopy(raw);pr=evt["pull_request"]
        rev={"off-main":off_main,"octopus":octopus,"wrong-head":wrong}.get(mode,merge)
        if mode=="ahead":pr["base"]["sha"]=later
        elif mode=="side-advertised":pr["base"]["sha"]=side
        elif mode=="fork":pr["head"]["repo"]["full_name"]="contributor/fork"
        elif mode=="foreign-target":pr["base"]["repo"]["full_name"]="contributor/fork"
        checkout(rev);set_event(evt)
        # One independent source check, without job outputs influencing Git.
        invoke=[sys.executable,"-c",
            "from pathlib import Path; import sys; sys.path[:0]=['tools/ci','tools'];"
            "from product_plan import facts,runner_event; from release_samples import authenticated_pr_base;"
            "_,merge,base,head,_=facts(); authenticated_pr_base(Path.cwd(),merge,base,head,event=runner_event())"]
        run(invoke,{"GITHUB_SHA":rev},"authenticated PR")
        if mode in ("fork","wrong-head"):
            out.unlink()
            run([*planner,"plan"],{"GITHUB_SHA":rev})
            fallback=json.loads(out.read_text().split("=",1)[1])
            assert fallback["routing_error"]==pp.DIFF_FALLBACK and fallback["jobs"][rs.JOB]
            run([*producer,"preflight","--out",str(tmp_path/"unused")],
                {"GITHUB_SHA":rev,"PLAN":json.dumps(fallback)},"authenticated PR")
    checkout(merge);set_event(raw)
    # Provisioning a different toolchain setup than the tested source is also
    # forbidden even when it would leave the approved soundtrack unchanged.
    path="tools/nw01/bootstrap-windows.ps1"
    (root/path).write_bytes((root/path).read_bytes()+b"\n");git("add",path)
    advanced=commit(actual,message="shared bootstrap changed on main")
    merge_setup=commit(advanced,head,message="merge would use a newer bootstrap")
    checkout(merge_setup);git("update-ref","refs/remotes/origin/main",advanced)
    env["GITHUB_SHA"]=merge_setup;out.unlink()
    run([*planner,"plan"])
    updated=json.loads(out.read_text().split("=",1)[1])
    run([*producer,"preflight","--out",str(tmp_path/"unused")],
        {"PLAN":json.dumps(updated)},"PR head toolchain differs")

def test_archive_reopened_and_decoded_outside_producer(tmp_path,portable_dxc,monkeypatch):
    # The minimal PE envelope is a portable fixture with no actual linker
    # imports. Windows owns a real import directory/inbox closure.
    monkeypatch.setattr(delivery,"windows_imports",lambda path:["KERNEL32.dll"])
    t=rs.catalog(ROOT)[FIX];source=tmp_path/"stage";delivery.stage_sources(ROOT,t,source)
    film=delivery.composition(source,FIX,t);assets=tmp_path/"export"
    assert nodewerkc.main(["export",str(source/(FIX+".nwgraph")),str(assets),"--allow-unpinned-dxc"])==0
    image=pe((assets/"film.nwp").read_bytes());report=json.loads((assets/"composition.json").read_bytes())
    report.update(executable_sha256=rs.sha(image),executable_bytes=len(image),delivery_state="whole-film-executable",native_assets_verified=True)
    fields=delivery.describe(FIX,t,film,image,report);ident={"source":"1"*40,"source_tree":"2"*40,"plan":"3"*64,
        "run":"75","attempt":"1","effective_base":"4"*40,"event_base":"5"*40}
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
    for i,kind in enumerate(("good","wrong-score","wrong-head","wrong-base","wrong-controls","absent","foreign","linked","duplicate","extra")):
        archive=tmp_path/(kind+".zip");work=tmp_path/("check"+str(i));work.mkdir();current=dict(members)
        if kind=="wrong-score":
            altered=deepcopy(report);altered["score_sha256"]="0"*64;current["composition.json"]=json.dumps(altered)
        elif kind in ("wrong-head","wrong-base"):
            altered=deepcopy(e);altered["source" if kind=="wrong-head" else "effective_base"]="f"*40
            current["receipt.json"]=json.dumps(altered)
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
