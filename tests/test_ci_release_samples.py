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
from test_ci_product_plan import plan, legacy_plan, states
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
    for path in rs.SOURCE_ONLY_INPUTS:
        target=root/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text("source proof")
    if rs.SOURCE_ONLY_INPUTS:commit(root)
    assert rs.catalog(root)==c
    assert rs.removed_inputs(c,list(rs.SOURCE_ONLY_INPUTS),root,None)=={}
    assert not rs.owned(c).intersection(rs.SOURCE_ONLY_INPUTS)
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


def test_bunt_ordinary_enrollment_has_exact_source_closure_and_marker_endpoints(tmp_path):
    targets=rs.catalog(ROOT)
    for slug,end in (("candytron-opening",174542),(rs.BUNT_FIXTURE,216542)):
        target=targets[slug]
        assert target["end"]==end
        folder=tmp_path/slug
        delivery.stage_sources(ROOT,target,folder)
        delivery.preflight_sources(folder,slug,target)
        film=delivery.composition(folder,slug,target)
        assert film.end==film.score_end==end and not film.titles and film.credit is None
        assert delivery.declares_pattern(film)
        assert set(rs.select(targets,[target["graph"]]))=={slug}


def test_bunt_source_replay_owns_initialization_stages_and_every_return():
    from dataclasses import replace
    import nwp_package as nwp
    from test_nw20_whole_film import _bunt_program,_bunt_structural_package
    document,film,lowered=_bunt_program()
    model=_bunt_structural_package()
    rows=delivery.raster_program_rows(document,film,model,lowered)
    assert len(rows)==len(model.shaders)==60
    assert {row["target"] for row in rows}=={"cs_6_0","vs_6_0","ps_6_0"}
    seed=[row for row in rows if row["entry"]=="RasterSeedCS"]
    assert [occ[0] for occ in seed[0]["occurrences"]]==[0,3]
    assert [occ[0] for occ in seed[1]["occurrences"]]==[2]
    assert seed[0]["hlsl"]!=seed[1]["hlsl"]
    assert rows[-1]["entry"]=="FilmCompose" and rows[-1]["occurrences"]==[]
    # These are permitted wire states, but do not implement this saved source.
    init=list(model.initialization)
    at=next(i for i,op in enumerate(init) if op.opcode=="init.create_graphics_pipeline_state")
    args=list(init[at].operands);args[-1]=replace(args[-1],value=13)
    init[at]=replace(init[at],operands=tuple(args))
    changed=replace(model,initialization=init)
    nwp.decode_package(nwp.encode_package(changed),allow_dev=True)
    with pytest.raises(ValueError,match="schedule disagrees with source"):
        delivery.raster_program_rows(document,film,changed)
    # Re-entry at another valid local tick cannot inherit the original source receipt.
    frame=list(model.frame)
    at=[i for i,op in enumerate(frame) if op.opcode=="frame.select_cue"][-1]
    args=list(frame[at].operands);args[-1]=replace(args[-1],value=30001)
    frame[at]=replace(frame[at],operands=tuple(args))
    changed=replace(model,frame=frame)
    nwp.decode_package(nwp.encode_package(changed),allow_dev=True)
    with pytest.raises(ValueError,match="schedule disagrees with source"):
        delivery.raster_program_rows(document,film,changed)


def test_bunt_proof_selection_tracks_both_external_sources_and_rejects_stale_copies():
    import bunt_film_native as native
    targets=rs.catalog(ROOT)
    actual="samples/candytron-opening/bunt.nwgraph"
    stock="fixtures/release-samples/joint-material-layers/stock.nwgraph"
    assert set(rs.select(targets,[actual]))=={"candytron-opening",rs.BUNT_FIXTURE}
    assert set(rs.select(targets,[stock]))=={rs.JOINT_FIXTURE,rs.BUNT_FIXTURE}
    assert set(rs.select(targets,["fixtures/release-samples/joint-material-layers/README.md"]))=={rs.JOINT_FIXTURE}
    film=delivery.nw20_composition.read(delivery.nw03_compiler.load_graph(ROOT/targets[rs.BUNT_FIXTURE]["graph"]))
    for changed in ("a","sdf"):
        a=(ROOT/actual).read_bytes();s=(ROOT/stock).read_bytes()
        with pytest.raises(ValueError,match="unchanged"):
            native.check_sources(film,a+(b"\n" if changed=="a" else b""),s+(b"\n" if changed=="sdf" else b""))


def test_bunt_ordinary_coda_replays_only_shared_compositor(tmp_path):
    from dataclasses import replace
    from test_nw20_whole_film import _bunt_program,_bunt_structural_package
    import nwp_package as nwp
    import nw20_whole_film as whole
    document,_,_=_bunt_program(False)
    source=Path(document.source_name).read_text(encoding="utf-8")
    source=source.replace("node sequence nw.film.compose@",'node tail nw.film.coda@1.0.0 frequency=initialization residency=logical\n'
        '  param duration 100\n  param text "Bunt"\nnode sequence nw.film.compose@')+"  input coda tail.out\n"
    document,diagnostics=delivery.nw03_compiler.parse_graph_text(source,source_name=str(document.source_name))
    assert not diagnostics
    film=delivery.nw20_composition.read(document)
    assert film.end==174642 and film.credit is not None
    lowered=whole.lower_program(document,film,whole.overlay_atlas(film),(1920,1080))
    resources,params,init,frame,selected,generated,_=lowered
    model=replace(_bunt_structural_package(False),resources=resources,parameters=params,
                  initialization=init,frame=frame,root_signatures=whole.program_roots(selected))
    nwp.decode_package(nwp.encode_package(model),allow_dev=True)
    rows=delivery.raster_program_rows(document,film,model,lowered)
    assert len(rows)==len(generated)==29
    assert all([x[0] for x in row["occurrences"]]==[0] for row in rows[:-1])
    assert rows[-1]["entry"]=="FilmCompose" and rows[-1]["occurrences"]==[]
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
    assert set(legacy_plan([graph])["release_samples"])=={left}
    assert set(legacy_plan([c[left]["score"],"README.md"])["release_samples"])=={left}
    assert set(legacy_plan([graph,c[right]["graph"]])["release_samples"])=={left,right}
    assert set(legacy_plan(["src/player/other.cpp"])["release_samples"])==set(c)
    assert plan(["src/nw11/capability_probe.cpp"])["release_samples"]=={}
    for paths in ([graph], [c[left]["score"],"README.md"], [graph,c[right]["graph"]]):
        assert not plan(paths)["release_samples"] and not plan(paths)["jobs"][rs.JOB]
    assert set(plan(["src/player/other.cpp"])["release_samples"])=={FIX}
    assert {k for k,v in legacy_plan([graph,"README.md"])["jobs"].items() if v}=={"portable-contracts",rs.JOB}
    historical="fixtures/nw14/hotel_corridor.production.json"
    old=legacy_plan([historical]);mixed=legacy_plan([historical,graph])
    assert mixed["groups"]==old["groups"] and mixed["targets"]==old["targets"] and mixed["cube_target"]==old["cube_target"]
    assert all(v==mixed["jobs"][k] for k,v in old["jobs"].items() if k!=rs.JOB)
    assert mixed["release_samples"]=={left:c[left]}
    engine=plan([historical,graph])
    assert not engine["release_samples"] and not engine["groups"]["native"] and not engine["targets"]
    assert not engine["jobs"]["windows-production-native"]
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
        "tools/nwp_retained_v7.py", "tools/nwp_retained_v8.py",
    )
    for path in paths:
        assert (ROOT/path).is_file()
        current=plan([path]); assert current["jobs"][rs.JOB],path
        assert set(current["release_samples"])=={FIX},path
        assert set(legacy_plan([path])["release_samples"])==set(pair),path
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
        out.unlink(missing_ok=True)
        run([*planner,"plan"],{"GITHUB_SHA":rev},"authenticated PR")
        assert not out.exists()
    checkout(merge);set_event(raw)
    # Provisioning a different toolchain setup than the tested source is also
    # forbidden even when it would leave the approved soundtrack unchanged.
    path="tools/nw01/bootstrap-windows.ps1"
    (root/path).write_bytes((root/path).read_bytes()+b"\n");git("add",path)
    advanced=commit(actual,message="shared bootstrap changed on main")
    merge_setup=commit(advanced,head,message="merge would use a newer bootstrap")
    checkout(merge_setup);git("update-ref","refs/remotes/origin/main",advanced)
    env["GITHUB_SHA"]=merge_setup;out.unlink(missing_ok=True)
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
    # Exercise the actual workflow pre-verdict code, not obsolete literal syntax.
    import json, os, subprocess, sys, textwrap
    gate = verdict.split("NEEDS=\"$(python - <<'PY'\n", 1)[1].split("\n        PY", 1)[0]
    gate = textwrap.dedent(gate)
    role = "windows-release-samples"
    roles = ("windows-nw23-proof", "windows-whole-film-proof", "windows-release-samples",
             "windows-native-raster-base", "windows-python-harness-a", "windows-python-harness-b",
             "windows-authoring-compact", "windows-production-native", "windows-native-work-graphs",
             "windows-release-samples-extra")
    portable = ("portable-prep", "portable-ancillary", "portable-debris", "portable-theta", "portable-stairwell")
    planned = {"portable-contracts": False, "windows-native-proofs": False, **{r: False for r in roles if r != role}}
    needs = {r: {"result": "skipped"} for r in (*roles, *portable, "native-artifacts", "generated-artifacts", "legacy-native-producer", "windows-native-proofs")}
    def run(mode, explicit, actual):
        return subprocess.run([sys.executable, "-c", gate], capture_output=True, text=True,
                              env={**os.environ, "PLAN": json.dumps({"jobs": planned}), "NEEDS": json.dumps(actual),
                                   "PORTABLE_MODE": mode, "EXPLICIT_SOURCE": explicit})
    good = run("v1", "true", needs)
    assert good.returncode == 0 and role not in json.loads(good.stdout)
    for mode, explicit in (("v1", "false"), ("v2", "true")):
        assert run(mode, explicit, needs).returncode != 0
    for result in ("success", "failure", "cancelled"):
        assert run("v1", "true", {**needs, role: {"result": result}}).returncode != 0
    assert run("v1", "true", {r: v for r,v in needs.items() if r != role}).returncode != 0

LOCAL="nw45-stairwell"
LOCAL_FOLDER="samples/"+LOCAL+"/"


def local_project(root,slug=LOCAL):
    """A small synthetic project, not an actual authored film or a native receipt."""
    import nw13_audio
    folder=root/rs.folder(slug)
    folder.mkdir(parents=True)
    source=ROOT/FOLDER
    shutil.copyfile(source/"orb.nwgraph",folder/"orb.nwgraph")
    shutil.copyfile(source/"README.md",folder/"README.md")
    (folder/"build.ps1").write_text("# Test fixture: normal CLI export\n",encoding="utf-8")
    song=json.loads((source/"step.song.json").read_bytes())
    # A different ordinary editable score from the v1 fixture.
    song["tracks"][0]["notes"][0]["frequency_millihz"]=330000
    digest=rs.sha(nw13_audio.compile_to_nwas(song))
    (folder/"local.song.json").write_text(json.dumps(song),encoding="utf-8")
    graph=(source/(FIX+".nwgraph")).read_text().replace("step.song.json","local.song.json")
    graph=graph.replace(rs.SCORES[FIX][1],digest)
    (folder/(slug+".nwgraph")).write_text(graph,encoding="utf-8")
    manifest=json.loads((source/"delivery.json").read_bytes())
    manifest.update(version=2,tools=["build.ps1"],score={"source":"local.song.json","sha256":digest})
    (folder/"delivery.json").write_text(json.dumps(manifest),encoding="utf-8")
    return folder


def test_local_score_catalog_preflight_and_selection(tmp_path):
    root=repo(tmp_path);legacy=rs.catalog(root)[FIX]
    folder=local_project(root);base=commit(root)
    current=rs.catalog(root);target=current[LOCAL]
    assert set(current)=={FIX,LOCAL} and current[FIX]==legacy
    assert target["score"]==LOCAL_FOLDER+"local.song.json" and target["end"]==12000
    assert target["inputs"][target["score"]]["role"]=="score"
    assert target["score_sha256"]!=legacy["score_sha256"]
    assert rs.select(current,[target["score"]])=={LOCAL:target}
    assert rs.select(current,["tools/nw13_audio.py"])==current
    stage=tmp_path/"stage";delivery.stage_sources(root,target,stage)
    delivery.preflight_sources(stage,LOCAL,target)
    assert delivery.composition(stage,LOCAL,target).score_end==12000
    # A score-only source edit can retain the same compiled hash but is still
    # a new exact Git input and must select this production.
    score=folder/"local.song.json";score.write_bytes(score.read_bytes()+b"\n")
    head=commit(root);updated=rs.catalog(root)[LOCAL]
    assert updated["score_sha256"]==target["score_sha256"] and updated["inputs"]!=target["inputs"]
    rs.require_local_continuity(root,base,head)
    assert rs.select(rs.catalog(root),[target["score"]])=={LOCAL:updated}


@pytest.mark.parametrize("kind",["version","legacy-version","partial","bad-name","wrong-hash-type",
                                 "wrong-hash-case","rate-type","rate-missing","score-version-type",
                                 "duration-type","external-control","trajectory","duplicate-key",
                                 "undeclared-peer","role-collision","symlink","prefix-collision"])
def test_local_score_enrollment_fails_closed(tmp_path,kind):
    root=repo(tmp_path);folder=local_project(root)
    mf=folder/"delivery.json";song=folder/"local.song.json"
    if kind=="version":modify(mf,lambda d:d.update(version=1))
    elif kind=="legacy-version":modify(root/FOLDER/"delivery.json",lambda d:d.update(version=2))
    elif kind=="partial":mf.unlink()
    elif kind=="bad-name":modify(mf,lambda d:d["score"].update(source="../local.song.json"))
    elif kind=="wrong-hash-type":modify(mf,lambda d:d["score"].update(sha256=3))
    elif kind=="wrong-hash-case":modify(mf,lambda d:d["score"].update(sha256="A"*64))
    elif kind=="rate-type":modify(song,lambda d:d.update(tick_rate_hz=48000.0))
    elif kind=="rate-missing":modify(song,lambda d:d.pop("tick_rate_hz"))
    elif kind=="score-version-type":modify(song,lambda d:d.update(version=2.0))
    elif kind=="duration-type":modify(song,lambda d:d.update(duration_ticks=True))
    elif kind=="external-control":modify(song,lambda d:d.update(blocks=["outside.json"]))
    elif kind=="trajectory":modify(song,lambda d:d.update(format="nw20.procedural-trajectory-score"))
    elif kind=="duplicate-key":song.write_text(song.read_text().replace('"version": 2','"version": 1, "version": 2'))
    elif kind=="undeclared-peer":(folder/"extra.json").write_text("{}")
    elif kind=="role-collision":modify(mf,lambda d:d["titles"].append("local.song.json"))
    elif kind=="symlink":
        song.unlink()
        song.symlink_to(root/FOLDER/"step.song.json")
    elif kind=="prefix-collision":
        # These destinations differ by case on Linux but cannot be staged
        # on Windows. The source is not executed.
        evidence=folder/"evidence";evidence.mkdir()
        (evidence/"A.json").write_text("{}")
        (evidence/"a.json").mkdir();(evidence/"a.json"/"child.json").write_text("{}")
        modify(mf,lambda d:d["evidence"].extend(["evidence/A.json","evidence/a.json/child.json"]))
    commit(root)
    with pytest.raises(ValueError):rs.catalog(root)


def test_local_score_preflight_rejects_mismatched_hash_and_connected_end(tmp_path):
    import nw13_audio
    root=repo(tmp_path);folder=local_project(root);commit(root)
    target=rs.catalog(root)[LOCAL];stage=tmp_path/"stage"
    delivery.stage_sources(root,target,stage)
    graph=stage/(LOCAL+".nwgraph")
    original_graph=graph.read_text()
    # A naive total-duration check accepts the shorter visual clip plus
    # silent coda; this release route must reject that actual connected graph.
    graph.write_text(original_graph.replace("param duration 12000","param duration 11999")
        .replace("node sequence nw.film.compose@",'node tail nw.film.coda@1.0.0 frequency=initialization residency=logical\n'
                 '  param duration 1\n  param text "Silent coda"\nnode sequence nw.film.compose@')
        + "  input coda tail.out\n",encoding="utf-8")
    parsed=delivery.nw03_compiler.load_graph(graph)
    assert delivery.nw20_composition.authored_duration(parsed)==target["end"]
    with pytest.raises(ValueError,match="silent coda"):
        delivery.preflight_sources(stage,LOCAL,target)
    graph.write_text(original_graph,encoding="utf-8")
    score=stage/"local.song.json"
    modify(score,lambda d:d["tracks"][0]["notes"][0].update(velocity=0.1))
    with pytest.raises(ValueError,match="score identity"):
        delivery.preflight_sources(stage,LOCAL,target)
    modify(score,lambda d:d.update(duration_ticks=12001))
    digest=rs.sha(nw13_audio.compile_to_nwas(json.loads(score.read_bytes())))
    graph=stage/(LOCAL+".nwgraph")
    graph.write_text(graph.read_text().replace(target["score_sha256"],digest))
    changed={**target,"score_sha256":digest,"end":12001}
    with pytest.raises(ValueError,match="connected visual endpoint"):
        delivery.preflight_sources(stage,LOCAL,changed)
    with pytest.raises(ValueError,match="duration"):
        delivery.composition(stage,LOCAL,changed)


def reset_local_score_fixture(root):
    """Normalize only the disposable clone, never the source checkout."""
    before=rs.catalog(root)
    enrolled=set(before)&rs.LOCAL_SCORES
    if enrolled:
        rs.git(root,"rm","-r","--",*(rs.folder(slug).rstrip("/") for slug in sorted(enrolled)))
        revision=commit(root)
    else:
        revision=rs.git(root,"rev-parse","HEAD").decode().strip()
    assert rs.catalog(root,revision)=={slug:target for slug,target in before.items() if slug not in enrolled}
    return revision


def test_local_score_actual_merge_continuity_and_conservative_check(tmp_path,monkeypatch):
    # Reuse the actual tracked production registry and portable fixtures in a
    # separate Git checkout, then use real merge parents and immutable trees.
    root=tmp_path/"clone"
    subprocess.run(["git","clone","-q","--no-local","--depth=1",str(ROOT),str(root)],check=True)
    # Real downstream checkouts may already enroll any of the four roots.
    # Normalize first, and explicitly exercise both empty and populated
    # starting inventories with actual tracked, preflight-valid projects.
    initial=reset_local_score_fixture(root)
    assert reset_local_score_fixture(root)==initial
    for slug in (LOCAL,"theta"):
        local_project(root,slug)
    populated=commit(root)
    enrolled=rs.catalog(root,populated)
    assert set(enrolled)&rs.LOCAL_SCORES=={LOCAL,"theta"}
    for slug in (LOCAL,"theta"):
        delivery.preflight_sources(root/rs.folder(slug),slug,enrolled[slug])
    initial=reset_local_score_fixture(root)
    assert initial!=populated and not (set(rs.catalog(root,initial))&rs.LOCAL_SCORES)
    folder=local_project(root);base=commit(root)
    rs.git(root,"update-ref","refs/remotes/origin/main",base)
    resolve=pp.production_targets.resolve
    monkeypatch.setattr(pp.production_targets,"ROOT",root)
    monkeypatch.setattr(pp.production_targets,"resolve",lambda paths:resolve(paths,root=root))
    monkeypatch.chdir(root)
    monkeypatch.setenv("GITHUB_RUN_ID","42");monkeypatch.setenv("GITHUB_RUN_ATTEMPT","1")
    repo_name="Bateriusz/nodewerk"
    def merge(head,advertised,actual):
        tree=rs.git(root,"rev-parse",head+"^{tree}").decode().strip()
        rev=rs.git(root,"-c","user.name=Test","-c","user.email=test@invalid",
                   "commit-tree",tree,"-p",actual,"-p",head,"-m","integration").decode().strip()
        rs.git(root,"-c","core.autocrlf=false","checkout","-q","--detach",rev)
        raw={"repository":{"full_name":repo_name},"pull_request":{
             "base":{"ref":"main","sha":advertised,"repo":{"full_name":repo_name}},
             "head":{"sha":head,"ref":"local-proof","repo":{"full_name":repo_name}}}}
        context=("pull_request",rev,advertised,head,"none")
        monkeypatch.setattr(pp,"runner_event",lambda:raw)
        monkeypatch.setattr(pp,"facts",lambda:context)
        monkeypatch.setattr(delivery,"facts",lambda:context)
        monkeypatch.setattr(delivery,"runner_event",lambda:raw)
        return context
    # Legitimate addition from an absent root.
    rs.git(root,"update-ref","refs/remotes/origin/main",initial)
    ctx=merge(base,initial,initial)
    record=pp.observed(ctx);assert not record["release_samples"]
    pp.check(record)
    explicit=pp.make(ctx[0],record["paths"],record["revision"],record["tree"],record["base"],legacy_demo=True)
    assert set(explicit["release_samples"])=={LOCAL}
    assert delivery.identity(explicit,root)["source"]==base
    rs.git(root,"update-ref","refs/remotes/origin/main",base)
    # A surviving enrollment with a peer addition/removal and a score edit.
    rs.git(root,"checkout","-q","--detach",base)
    (folder/"old.md").write_text("old")
    modify(folder/"delivery.json",lambda d:d["docs"].append("old.md"))
    prior=commit(root);rs.git(root,"update-ref","refs/remotes/origin/main",prior)
    (folder/"old.md").unlink()
    modify(folder/"delivery.json",lambda d:d["docs"].remove("old.md"))
    song=folder/"local.song.json";song.write_bytes(song.read_bytes()+b"\n")
    surviving=commit(root);ctx=merge(surviving,base,prior)
    record=pp.observed(ctx);assert record["base"]==prior and not record["release_samples"]
    assert record["paths"] and LOCAL_FOLDER+"old.md" in record["paths"]
    pp.check(record)
    explicit=pp.make(ctx[0],record["paths"],record["revision"],record["tree"],record["base"],legacy_demo=True)
    assert set(explicit["release_samples"])=={LOCAL}
    assert delivery.identity(explicit,root)["source"]==surviving
    fallback=pp.observed(ctx,conservative=True);pp.check(fallback)
    assert fallback["routing_error"]==pp.DIFF_FALLBACK and LOCAL not in fallback["release_samples"]
    # Delete the last v2 root; the advertised base predates enrollment.
    rs.git(root,"checkout","-q","--detach",prior)
    shutil.rmtree(folder);removed=commit(root)
    ctx=merge(removed,initial,prior)
    for conservative in (False,True):
        with pytest.raises(ValueError,match="removed sample-local enrollment"):
            pp.observed(ctx,conservative=conservative)
    with pytest.raises(ValueError,match="removed sample-local enrollment"):
        pp.check(fallback)


def test_local_score_archive_independent_source_and_embedded_audio(tmp_path,portable_dxc,monkeypatch):
    import nw13_audio
    import nwp_package
    monkeypatch.setattr(delivery,"windows_imports",lambda path:["KERNEL32.dll"])
    root=repo(tmp_path);local_project(root);revision=commit(root)
    target=rs.catalog(root)[LOCAL];source=tmp_path/"stage"
    delivery.stage_sources(root,target,source);delivery.preflight_sources(source,LOCAL,target)
    film=delivery.composition(source,LOCAL,target);assets=tmp_path/"export"
    assert nodewerkc.main(["export",str(source/(LOCAL+".nwgraph")),str(assets),"--allow-unpinned-dxc"])==0
    raw=(assets/"film.nwp").read_bytes();image=pe(raw)
    report=json.loads((assets/"composition.json").read_bytes())
    report.update(executable_sha256=rs.sha(image),executable_bytes=len(image),
                  delivery_state="whole-film-executable",native_assets_verified=True)
    fields=delivery.describe(LOCAL,target,film,image,report)
    ident={"source":revision,"source_tree":rs.git(root,"rev-parse",revision+"^{tree}").decode().strip(),
           "plan":"3"*64,"run":"75","attempt":"1","effective_base":"4"*40,"event_base":"5"*40}
    cfg=delivery.toolchain(ROOT,"HEAD")
    receipt=delivery.receipt(LOCAL,target,ident,fields,cfg,["KERNEL32.dll"])
    members={"receipt.json":json.dumps(receipt).encode(),"composition.json":json.dumps(report).encode(),
        LOCAL+".exe":image,"OPEN.md":delivery.GUIDE.format(LOCAL).encode(),
        **{"editable/"+i["name"]:rs.git(root,"cat-file","blob",i["blob"]) for i in target["inputs"].values()}}
    for kind in ("good","wrong-score-source","wrong-embedded-score"):
        current=dict(members)
        if kind=="wrong-score-source":current["editable/local.song.json"]+=b"\n"
        if kind=="wrong-embedded-score":
            model=nwp_package.decode_package(raw)
            other=json.loads((source/"local.song.json").read_bytes())
            other["tracks"][0]["notes"][0]["frequency_millihz"]=440000
            model.audio_song=nw13_audio.compile_to_nwas(other)
            changed=nwp_package.encode_package(model);forged_image=pe(changed)
            current[LOCAL+".exe"]=forged_image
            forged={**report,"package_sha256":rs.sha(changed),"package_bytes":len(changed),
                    "executable_sha256":rs.sha(forged_image),"executable_bytes":len(forged_image),
                    "score_sha256":rs.sha(model.audio_song)}
            current["composition.json"]=json.dumps(forged).encode()
            forged_fields={**fields,**{k:forged[k] for k in ("package_sha256","package_bytes",
                           "executable_sha256","executable_bytes","score_sha256")}}
            current["receipt.json"]=json.dumps(delivery.receipt(LOCAL,target,ident,forged_fields,cfg,
                                                                 ["KERNEL32.dll"])).encode()
        archive=tmp_path/(kind+".zip");work=tmp_path/("check-"+kind);work.mkdir()
        with zipfile.ZipFile(archive,"w") as z:
            for name,data in current.items():z.writestr(name,data)
        if kind=="good":delivery.verify_one(root,LOCAL,target,ident,archive,work,cfg)
        else:
            with pytest.raises(ValueError,match="archive source mismatch|embedded native score disagrees"):
                delivery.verify_one(root,LOCAL,target,ident,archive,work,cfg)
