"""Candidate sharding controls; no hosted authority."""
import json
from pathlib import Path
import sys
import types
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools/ci"))
import windows_parallel_execute as exe


def plan():
    return dict(id="c"*64,revision="a"*40,tree="b"*40,event="pull_request",delivery="none",
                docs_only=False,routing_error=None,groups={"native":True},
                jobs=dict.fromkeys(("windows-production","windows-authoring","windows-release-samples",
                    "windows-native-proofs","windows-native-raster-base","windows-python-harness-a"),True),
                targets=[{"id":f"target.{i}","input":i} for i in range(7)],
                release_samples={s:{"input":s} for s in ("candytron-bunt-mixed","theta","joint-material-layers","a","b","c","d")})


@pytest.mark.parametrize("n,s,w,j",[(2,2,1,2),(3,4,2,2),(4,8,2,1),(8,8,1,4)])
def test_parent_plan_unchanged_and_exact_union(n,s,w,j):
    p=plan()
    original=exe.canonical(p)
    c=exe.configuration(p,"trial",n,s,w,j)
    for role,field in (("native","targets"),("samples","release_samples")):
        views=[exe.shard_view(p,c,role,i) for i in range(len(c[role]))]
        assert all(v["id"]==p["id"] for v in views)
        units=[x["id"] for v in views for x in v[field]] if role=="native" else [x for v in views for x in v[field]]
        expected=[x["id"] for x in p[field]] if role=="native" else list(p[field])
        assert sorted(units)==sorted(expected)
    assert any({"candytron-bunt-mixed","theta"}<=set(shard) for shard in c["samples"])
    assert exe.canonical(p)==original
    assert c["execution_authorized"] is False


@pytest.mark.parametrize("defect",["historical","nw23","old-topology","bad-plan","wrong-config"])
def test_closed_scope(defect):
    p=plan()
    c=exe.configuration(p,"trial",2,4,1,2)
    if defect=="historical":p["delivery"]="compact"
    if defect=="nw23":p["jobs"]["windows-nw23-proof"]=True
    if defect=="old-topology":p["jobs"].pop("windows-python-harness-a")
    if defect=="bad-plan":p["id"]="bad"
    if defect=="wrong-config":c["native"][0].append("foreign")
    with pytest.raises(ValueError):
        exe.checked_config(p,c)


@pytest.mark.parametrize("defect",[None,"modified","stale-attempt","wrong-role","wrong-shard","wrong-variant","missing-manifest","bad-manifest"])
def test_exact_shard_custody(tmp_path,monkeypatch,defect):
    p=plan(); c=exe.configuration(p,"trial",2,4,1,2)
    monkeypatch.setenv("GITHUB_RUN_ID","12");monkeypatch.setenv("GITHUB_RUN_ATTEMPT","2")
    root=tmp_path/"shard";root.mkdir();(root/"file.zip").write_bytes(b"fixture")
    sha=exe.seal(root,p,c,"samples",0)
    if defect=="modified":(root/"file.zip").write_bytes(b"different")
    if defect=="stale-attempt":monkeypatch.setenv("GITHUB_RUN_ATTEMPT","3")
    if defect=="wrong-variant":c=exe.configuration(p,"different",2,4,1,2)
    if defect=="missing-manifest":(root/exe.MANIFEST).unlink()
    if defect=="bad-manifest":(root/exe.MANIFEST).write_text('{"scope":{},"scope":{}}')
    role="native" if defect=="wrong-role" else "samples"
    index=1 if defect=="wrong-shard" else 0
    if defect is None:
        assert exe.verify_shard(root,p,c,role,index,sha)["files"]["file.zip"]==exe.file_hash(root/"file.zip")
    else:
        with pytest.raises(ValueError):exe.verify_shard(root,p,c,role,index,sha)


@pytest.mark.parametrize("defect",[None,"missing-shard","duplicate-root","missing-native-proof","foreign-sample"])
def test_sample_union_invokes_full_stock_verifier(tmp_path,monkeypatch,defect):
    p=plan();c=exe.configuration(p,"trial",2,4,1,2)
    monkeypatch.setenv("GITHUB_RUN_ID","12");monkeypatch.setenv("GITHUB_RUN_ATTEMPT","2")
    checked=[]
    monkeypatch.setitem(sys.modules,"product_plan",types.SimpleNamespace(check=lambda value:checked.append(value)))
    monkeypatch.setitem(sys.modules,"release_samples",types.SimpleNamespace(JOINT_FIXTURE="joint-material-layers",BUNT_FIXTURE="candytron-bunt-mixed",ROLE="editable-release-samples.v1"))
    monkeypatch.setitem(sys.modules,"bunt_film_native",types.SimpleNamespace(proof_for=lambda slug:types.SimpleNamespace(archive=slug+"-native.zip")))
    monkeypatch.setitem(sys.modules,"payload",types.SimpleNamespace(bind=lambda root,plan,role:{"role":role,"files":sorted(x.name for x in root.iterdir())}))
    calls=[]
    def verify(command,plan,repo,out):
        assert command=="verify" and plan==p
        assert {x.name for x in out.iterdir()}==exe.expected_samples(p)|{"ci-payload.json"}
        calls.append(command)
    monkeypatch.setitem(sys.modules,"release_sample_delivery",types.SimpleNamespace(run=verify))
    roots=[];digests=[]
    for i,units in enumerate(c["samples"]):
        root=tmp_path/f"shard-{i}";root.mkdir()
        names=exe.expected_samples(exe.shard_view(p,c,"samples",i))
        if defect=="missing-native-proof" and "theta" in units:names.remove("theta-native.zip")
        if defect=="foreign-sample" and i==0:names.add("foreign-fhd.zip")
        for name in names:(root/name).write_bytes(name.encode())
        roots.append(root);digests.append(exe.seal(root,p,c,"samples",i))
    if defect=="missing-shard":roots.pop();digests.pop()
    if defect=="duplicate-root":roots[1]=roots[0]
    out=tmp_path/"out"
    if defect is None:
        assert len(exe.assemble(p,c,"samples",roots,digests,out,tmp_path))==64
        assert calls==["verify"] and checked==[p] and out.is_dir()
    else:
        with pytest.raises(ValueError):exe.assemble(p,c,"samples",roots,digests,out,tmp_path)
        assert not out.exists() and calls==[]


def test_all_four_runner_recipes_preserve_every_stock_step():
    data=json.loads((Path(__file__).resolve().parents[1]/"ci/windows-parallel-runner-recipes.v1.json").read_bytes())
    assert data["activation"] is False
    assert set(data["roles"])=={"windows-production","windows-authoring","windows-release-samples","windows-native-proofs"}
    for owner,roles in data["roles"].items():
        stock=data["stock_steps"][owner]
        assert sorted(n for role in roles.values() for n in role["stock_step_numbers"])==list(range(1,len(stock)+1))
        assert all(role["steps"]==[stock[n-1] for n in role["stock_step_numbers"]] for role in roles.values())

@pytest.mark.parametrize("defect",[None,"missing-target","foreign-target","swapped-shards","duplicate-digest"])
def test_native_union_rebuilds_index_and_verifies_original_plan(tmp_path,monkeypatch,defect):
    p=plan(); c=exe.configuration(p,"trial",3,4,1,2)
    monkeypatch.setenv("GITHUB_RUN_ID","12");monkeypatch.setenv("GITHUB_RUN_ATTEMPT","2")
    monkeypatch.setitem(sys.modules,"product_plan",types.SimpleNamespace(check=lambda value:None))
    monkeypatch.setitem(sys.modules,"payload",types.SimpleNamespace(bind=lambda root,plan,role:{"role":role,"files":sorted(x.name for x in root.iterdir())}))
    checked=[]
    def verify(view,root,*,build_only):
        assert build_only is True
        names=[t["id"] for t in view["targets"]]
        if set(names)!={x.name for x in (root/"targets").iterdir()}:
            raise ValueError("wrong target set")
        checked.append(names)
    def assemble(view,root):
        assert view==p
        names=[t["id"] for t in view["targets"]]
        (root/"production-index.json").write_text(json.dumps(names))
        for name in ("nodewerk-player.exe","build.json"):
            (root/name).write_bytes((root/"targets"/names[0]/name).read_bytes())
    monkeypatch.setitem(sys.modules,"native_production",types.SimpleNamespace(verify_set=verify,assemble=assemble))
    roots=[];digests=[]
    for i,units in enumerate(c["native"]):
        root=tmp_path/f"native-{i}";(root/"targets").mkdir(parents=True)
        for unit in units:
            dest=root/"targets"/unit;dest.mkdir()
            for name in ("nodewerk-player.exe","build.json"):(dest/name).write_bytes(unit.encode())
        if i==0 and defect=="missing-target":
            import shutil
            shutil.rmtree(root/"targets"/units[0])
        if i==0 and defect=="foreign-target":(root/"targets"/"foreign").mkdir()
        for name in ("nodewerk-player.exe","build.json","production-index.json"):(root/name).write_bytes(b"fixture")
        roots.append(root);digests.append(exe.seal(root,p,c,"native",i))
    if defect=="swapped-shards":
        roots[0],roots[1]=roots[1],roots[0]
        digests[0],digests[1]=digests[1],digests[0]
    if defect=="duplicate-digest":digests[1]=digests[0]
    output=tmp_path/"out"
    if defect is None:
        exe.assemble(p,c,"native",roots,digests,output,tmp_path)
        assert checked[-1]==[t["id"] for t in p["targets"]]
        assert len(checked)==len(c["native"])+1
        assert json.loads((output/"production-index.json").read_text())==checked[-1]
    else:
        with pytest.raises(ValueError):exe.assemble(p,c,"native",roots,digests,output,tmp_path)
        assert not output.exists()


@pytest.mark.parametrize("name",["NUL","aux.txt","COM1.json","trailing.","with space"])
def test_shard_rejects_unsafe_windows_paths(tmp_path,name):
    (tmp_path/name).write_bytes(b"fixture")
    with pytest.raises(ValueError):exe.inventory(tmp_path)


def test_absent_template_is_not_a_valid_file():
    assert not exe.regular(None)
