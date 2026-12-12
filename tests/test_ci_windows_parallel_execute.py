"""R2 offline controls; no hosted resource or producer authority."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import types
from zipfile import BadZipFile, ZipFile, ZipInfo

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools/ci"))
import windows_parallel_execute as exe
import windows_parallel_recipes as recipes
from native_build_limits import validate_dimensions


def plan():
    return dict(id="c"*64,revision="a"*40,tree="b"*40,base="e"*40,event="pull_request",delivery="none",
                docs_only=False,routing_error=None,groups={"native":True},
                jobs=dict.fromkeys(("windows-production","windows-authoring","windows-release-samples",
                    "windows-native-proofs","windows-native-raster-base","windows-python-harness-a"),True),
                targets=[{"id":f"target.{i}","input":i} for i in range(7)],
                release_samples={s:{"input":s} for s in ("candytron-bunt-mixed","theta","joint-material-layers","a","b","c","d")})


def config(p,variant="trial",n=2,s=4,w=1,j=2):
    return exe.configuration(p,variant,n,s,w,j,head="f"*40)


def shared(role):
    return dict(toolchain_sha256="1"*64,dxc_sha256="2"*64,
                template=dict(payload_sha256="3"*64,executable_sha256="4"*64,signature_sha256="5"*64)
                         if role=="native" else None)


def binding(c,role,index,sha):
    return dict(site=exe.expected_site(c,role,index),check_run_id=str(100+index),
                artifact_id=str(200+index),archive_sha256=f"{300+index:064x}",payload_sha256=sha)


@pytest.fixture
def local(tmp_path,monkeypatch):
    p=plan()
    monkeypatch.setenv("GITHUB_RUN_ID","12")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT","2")
    monkeypatch.delenv("GITHUB_ACTIONS",raising=False)
    monkeypatch.setitem(sys.modules,"product_plan",types.SimpleNamespace(
        check=lambda value:None,facts=lambda:("pull_request",p["revision"],p["base"],"f"*40,"none")))
    monkeypatch.setitem(sys.modules,"release_samples",types.SimpleNamespace(
        JOINT_FIXTURE="joint-material-layers",BUNT_FIXTURE="candytron-bunt-mixed",ROLE="editable-release-samples.v1"))
    monkeypatch.setitem(sys.modules,"bunt_film_native",types.SimpleNamespace(
        proof_for=lambda slug:types.SimpleNamespace(archive=slug+"-native.zip")))
    def bind(root,plan,role):
        return dict(role=role,files={x.relative_to(root).as_posix():exe.file_hash(x) for x in root.rglob("*")
                    if x.is_file() and x.name!="ci-payload.json"})
    monkeypatch.setitem(sys.modules,"payload",types.SimpleNamespace(bind=bind))
    return p


@pytest.mark.parametrize("outer",[1,2,4,True])
@pytest.mark.parametrize("ninja",[1,2,4])
def test_dimensions_match_actual_stock_contract(outer,ninja):
    p=plan()
    try:
        validate_dimensions(outer,ninja)
    except ValueError:
        with pytest.raises(ValueError):config(p,w=outer,j=ninja)
    else:
        c=config(p,w=outer,j=ninja)
        assert exe.checked_config(p,c)==c
        assert c["admitted_native"] is None and c["observed_occupied_workers"] is None


@pytest.mark.parametrize("n,s,w,j",[(2,2,1,2),(3,4,2,2),(4,8,2,1),(8,8,1,4)])
def test_parent_plan_unchanged_and_exact_union(n,s,w,j):
    p=plan();original=exe.canonical(p);c=config(p,n=n,s=s,w=w,j=j)
    for role,field in (("native","targets"),("samples","release_samples")):
        views=[exe.shard_view(p,c,role,i) for i in range(len(c[role]))]
        assert all(v["id"]==p["id"] for v in views)
        units=[x["id"] for v in views for x in v[field]] if role=="native" else [x for v in views for x in v[field]]
        expected=[x["id"] for x in p[field]] if role=="native" else list(p[field])
        assert sorted(units)==sorted(expected)
    assert any({"candytron-bunt-mixed","theta"}<=set(shard) for shard in c["samples"])
    assert c["native_work_caps"]==[min(w,len(x)) for x in c["native"]]
    assert exe.canonical(p)==original and c["execution_authorized"] is False


@pytest.mark.parametrize("defect",["historical","nw23","old-topology","bad-plan","wrong-config","wrong-base","wrong-head"])
def test_closed_scope(local,defect):
    p=local;c=config(p)
    if defect=="historical":p["delivery"]="compact"
    if defect=="nw23":p["jobs"]["windows-nw23-proof"]=True
    if defect=="old-topology":p["jobs"].pop("windows-python-harness-a")
    if defect=="bad-plan":p["id"]="bad"
    if defect=="wrong-config":c["native"][0].append("foreign")
    if defect=="wrong-base":p["base"]="0"*40
    if defect=="wrong-head":c["head"]="0"*40
    with pytest.raises(ValueError):exe.checked_source(p,c)


@pytest.mark.parametrize("role",["native","samples"])
@pytest.mark.parametrize("defect",[None,"modified","stale-attempt","wrong-role","wrong-shard","wrong-variant",
                                   "missing-manifest","bad-manifest","wrong-toolchain","wrong-input"])
def test_exact_shard_custody(local,tmp_path,monkeypatch,role,defect):
    p=local;c=config(p);inputs=shared(role)
    root=tmp_path/"shard";root.mkdir();(root/"file.zip").write_bytes(b"fixture")
    sha=exe.seal(root,p,c,role,0,inputs)
    if defect=="modified":(root/"file.zip").write_bytes(b"different")
    if defect=="stale-attempt":monkeypatch.setenv("GITHUB_RUN_ATTEMPT","3")
    if defect=="wrong-variant":c=config(p,variant="different")
    if defect=="missing-manifest":(root/exe.MANIFEST).unlink()
    if defect=="bad-manifest":(root/exe.MANIFEST).write_text('{"scope":{},"scope":{}}')
    if defect=="wrong-toolchain":inputs["toolchain_sha256"]="6"*64
    if defect=="wrong-input":
        if role=="native":inputs["template"]["executable_sha256"]="7"*64
        else:inputs["dxc_sha256"]="7"*64
    if defect=="wrong-role":role="native" if role=="samples" else "samples";inputs=shared(role)
    index=1 if defect=="wrong-shard" else 0
    if defect is None:
        assert exe.verify_shard(root,p,c,role,index,sha,inputs)["files"]["file.zip"]==exe.file_hash(root/"file.zip")
    else:
        with pytest.raises(ValueError):exe.verify_shard(root,p,c,role,index,sha,inputs)


def sample_verifier(monkeypatch, calls):
    def verify(command,view,repo,out,*,observe=None):
        assert command=="verify"
        expected=exe.expected_samples(view)
        assert {x.name for x in out.iterdir()}<=expected|{"ci-payload.json"}
        for slug in view["release_samples"]:
            calls.append(slug)
            if not (out/(slug+"-fhd.zip")).is_file():raise ValueError("missing ordinary")
            with ZipFile(out/(slug+"-fhd.zip")) as archive:
                if archive.testzip() is not None:raise BadZipFile("invalid CRC")
            if observe:observe(slug,"ordinary")
            if slug in ("candytron-bunt-mixed","theta","joint-material-layers"):
                if not (out/(slug+"-native.zip")).is_file():raise ValueError("missing proof")
                with ZipFile(out/(slug+"-native.zip")) as archive:
                    if archive.testzip() is not None:raise BadZipFile("invalid native CRC")
                if observe:observe(slug,"native")
        assert expected<=set(x.name for x in out.iterdir())
    monkeypatch.setitem(sys.modules,"release_sample_delivery",types.SimpleNamespace(run=verify))


def sample_peers(p,c,tmp_path,defect=None):
    rows={}
    for i,units in enumerate(c["samples"]):
        root=tmp_path/f"shard-{i}";root.mkdir()
        names=exe.expected_samples(exe.shard_view(p,c,"samples",i))
        if defect=="missing-native-proof" and "theta" in units:names.remove("theta-native.zip")
        if defect=="missing-joint" and "joint-material-layers" in units:names.remove("joint-material-layers-native.zip")
        if defect=="foreign-sample" and i==0:names.add("foreign-fhd.zip")
        for name in names:
            path=root/name
            if defect=="bad-zip" and i==0 and name.endswith("-fhd.zip"):
                path.write_bytes(b"bad zip")
            else:
                with ZipFile(path,"w") as archive:
                    archive.writestr(ZipInfo("fixture"),name.encode())
                if defect=="bad-crc" and i==0 and name.endswith("-fhd.zip"):
                    data=bytearray(path.read_bytes())
                    with ZipFile(path) as archive:
                        offset=archive.getinfo("fixture").header_offset
                    data[offset+30+len("fixture")]^=1
                    path.write_bytes(data)
        sha=exe.seal(root,p,c,"samples",i,shared("samples"))
        rows[i]=dict(root=root,binding=binding(c,"samples",i,sha),result="success")
    if defect=="missing-shard":rows.pop(0)
    if defect=="duplicate-root":rows[1]["root"]=rows[0]["root"]
    if defect=="duplicate-id":rows[1]["binding"]["artifact_id"]=rows[0]["binding"]["artifact_id"]
    if defect=="failed-first":rows[0]["result"]="failure"
    if defect=="cancelled-first":rows[0]["result"]="cancelled"
    if defect=="bad-manifest":(rows[0]["root"]/exe.MANIFEST).write_text("{")
    if defect=="foreign-binding":rows[0]["binding"]["site"]="foreign"
    return rows


@pytest.mark.parametrize("defect",[None,"missing-shard","duplicate-root","duplicate-id","missing-native-proof",
    "missing-joint","foreign-sample","bad-zip","bad-crc","failed-first","cancelled-first","bad-manifest","foreign-binding","unrelated"])
def test_sample_union_retains_intact_peers(local,tmp_path,monkeypatch,defect):
    p=local;c=config(p);calls=[]
    sample_verifier(monkeypatch,calls)
    rows=sample_peers(p,c,tmp_path,defect)
    out=tmp_path/"out";summary=tmp_path/"summary.json"
    args=(p,c,"samples",rows,shared("samples"),out,tmp_path,summary)
    if defect is None:
        sha=exe.assemble(*args);assert len(sha)==64
    else:
        with pytest.raises(ValueError):
            exe.assemble(*args,other_required={"windows-authoring":"failure"} if defect=="unrelated" else {})
    r=exe.read(summary)
    assert r["qualification"] is False
    if defect in (None,"unrelated"):
        assert r["complete"] is True and out.is_dir()
        assert all(row["proof"] for row in r["peers"].values())
        assert r["status"]==("passed" if defect is None else "failed")
    else:
        assert not out.exists() and r["complete"] is False and r["status"]=="failed"
        assert any(row["proof"] for row in r["peers"].values())
        assert any(not row["proof"] for row in r["peers"].values())
    if defect in ("missing-native-proof","missing-joint"):
        slug="theta" if defect=="missing-native-proof" else "joint-material-layers"
        evidence=next(row["samples"][slug] for row in r["peers"].values() if slug in row.get("samples",{}))
        assert evidence["ordinary"] is True and evidence["native"] is False
    if defect=="unrelated":
        assert r["other_required_failures"]=={"windows-authoring":"failure"}
        # An edited summary cannot launder an unrelated failed required job:
        # the same independently anchored aggregate digest includes that outcome.
        r["other_required_failures"]={}
        r["status"]="passed"
        bindings=[rows[i]["binding"] for i in range(len(rows))]
        with pytest.raises(ValueError):
            exe.verify_aggregate(p,c,"samples",shared("samples"),bindings,out,r,r["aggregate_sha256"],tmp_path)
        with pytest.raises(ValueError):
            exe.verify_aggregate(p,c,"samples",shared("samples"),bindings,out,r,r["aggregate_sha256"],tmp_path,
                                 other_required={"windows-authoring":"failure"})


def native_verifier(monkeypatch,checked,original):
    def verify(view,root,*,build_only):
        assert build_only is True
        names=[t["id"] for t in view["targets"]]
        if set(names)!={x.name for x in (root/"targets").iterdir()}:raise ValueError("wrong target set")
        checked.append(names)
    def assemble(view,root):
        assert view==original
        names=[t["id"] for t in view["targets"]]
        (root/"production-index.json").write_text(json.dumps(names))
        for name in ("nodewerk-player.exe","build.json"):
            (root/name).write_bytes((root/"targets"/names[0]/name).read_bytes())
    monkeypatch.setitem(sys.modules,"native_production",types.SimpleNamespace(verify_set=verify,assemble=assemble))


@pytest.mark.parametrize("defect",[None,"missing-target","foreign-target","swapped-shards","duplicate-digest"])
def test_native_union_rebuilds_index_and_retains_later_peers(local,tmp_path,monkeypatch,defect):
    p=local;c=config(p,n=3);checked=[];native_verifier(monkeypatch,checked,p)
    rows={}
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
        sha=exe.seal(root,p,c,"native",i,shared("native"))
        rows[i]=dict(root=root,binding=binding(c,"native",i,sha),result="success")
    if defect=="swapped-shards":rows[0],rows[1]=rows[1],rows[0]
    if defect=="duplicate-digest":rows[1]["binding"]["payload_sha256"]=rows[0]["binding"]["payload_sha256"]
    out=tmp_path/"out";summary=tmp_path/"summary.json"
    if defect is None:
        exe.assemble(p,c,"native",rows,shared("native"),out,tmp_path,summary)
        assert checked[-1]==[t["id"] for t in p["targets"]]
        assert len(checked)==len(c["native"])+1
        assert json.loads((out/"production-index.json").read_text())==checked[-1]
    else:
        with pytest.raises(ValueError):exe.assemble(p,c,"native",rows,shared("native"),out,tmp_path,summary)
        assert not out.exists() and exe.read(summary)["peers"]["2"]["proof"]


def test_identical_stock_bytes_do_not_authorize_cross_variant_aggregate(local,tmp_path,monkeypatch):
    p=local;calls=[];sample_verifier(monkeypatch,calls)
    records=[]
    for variant in ("a","b"):
        c=config(p,variant=variant);folder=tmp_path/variant;folder.mkdir()
        rows=sample_peers(p,c,folder);out=folder/"out";summary=folder/"summary.json"
        sha=exe.assemble(p,c,"samples",rows,shared("samples"),out,folder,summary)
        bindings=[rows[i]["binding"] for i in range(len(rows))]
        r=exe.read(summary)
        exe.verify_aggregate(p,c,"samples",shared("samples"),bindings,out,r,sha,folder)
        records.append((c,bindings,out,r,sha))
    a,b=records
    assert a[3]["aggregate"]["stock_payload_sha256"]==b[3]["aggregate"]["stock_payload_sha256"]
    assert a[4]!=b[4]
    with pytest.raises(ValueError,match="foreign or altered"):
        exe.verify_aggregate(p,b[0],"samples",shared("samples"),b[1],a[2],a[3],a[4],tmp_path)
    wrong=shared("samples");wrong["dxc_sha256"]="7"*64
    with pytest.raises(ValueError,match="foreign or altered"):
        exe.verify_aggregate(p,a[0],"samples",wrong,a[1],a[2],a[3],a[4],tmp_path)


def test_all_four_runner_recipes_independently_pinned():
    raw=recipes.PATH.read_bytes()
    data=recipes.verify(raw)
    data["stock_steps"]["windows-production"][5]="    - run: echo omitted configure"
    data["roles"]["windows-production"]["template"]["steps"][0]=data["stock_steps"]["windows-production"][5]
    with pytest.raises(ValueError,match="independently pinned"):
        recipes.verify(json.dumps(data).encode())


@pytest.mark.parametrize("name",["NUL","aux.txt","COM1.json","trailing.","with space"])
def test_shard_rejects_unsafe_windows_paths(tmp_path,name):
    (tmp_path/name).write_bytes(b"fixture")
    with pytest.raises(ValueError):exe.inventory(tmp_path)


def test_hosted_launch_cannot_use_unverified_resource_fixture(local,tmp_path,monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS","true")
    with pytest.raises(ValueError,match="measurement remains HOLD"):
        exe.build_shard(local,config(local),"native",0,tmp_path,tmp_path/"out",None,shared=shared("native"))

# P2-03b: exercise the stock verifier and decoder call paths, not a mock
# that merely compares target directory names. Expensive PE/shader checks
# and trusted event/checkout authority are fixture dependencies here.
@pytest.fixture
def stock_local(monkeypatch):
    import native_production as native
    import nw13_physical_film as handoff
    import nw13_evidence as evidence
    import release_sample_delivery as delivery
    import release_samples as rs
    import product_plan as pp
    p=plan()
    monkeypatch.setenv("GITHUB_RUN_ID","12")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT","2")
    monkeypatch.delenv("GITHUB_ACTIONS",raising=False)
    monkeypatch.setattr(pp,"check",lambda value:None)
    monkeypatch.setattr(pp,"facts",lambda:("pull_request",p["revision"],p["base"],"f"*40,"none"))
    return p,native,handoff,evidence,delivery,rs


def excessive_json():
    # 2,000 levels can parse on some Python versions. Use enough levels
    # to exercise the actual stdlib decoder limit, not a fabricated error.
    return b'{"value":'+b'['*10000+b'0'+b']'*10000+b'}'


def native_fixture_role(root,target,p,native,handoff,evidence,defect=None):
    """Synthetic build-only role: real JSON sealing, source and registry hashes."""
    root.mkdir(parents=True)
    names={"production":"production.json","graph":"graph.nwgraph","song":"score.song.json"}
    source={"production":json.dumps(dict(id=target["id"],graph=names["graph"],song=names["song"],
                     fixed_ticks=[1])).encode(),"graph":b'{}',"song":b'{}'}
    source_dir=root/"source"
    source_dir.mkdir()
    target.update(manifest=names["production"],graph_authority="authored-graph-with-reference-only-scene-and-geometry",
                  inputs={names[k]:native.blob_id(v) for k,v in source.items()})
    for k,data in source.items():
        (source_dir/names[k]).write_bytes(data)
    sources={k:dict(path=names[k],sha256=handoff.digest(data)) for k,data in source.items()}
    sources["song"]["nwas_sha256"]="9"*64
    player=b"fixture executable "+target["id"].encode()
    (root/"nodewerk-player.exe").write_bytes(player)
    arms={arm:dict(manifest_sha256="1"*64,executable_sha256=handoff.digest(player),
                   package_sha256="2"*64,manifest_file_sha256="3"*64) for arm in handoff.ARMS}
    report=dict(revision=p["revision"],tree=p["tree"],image_reference=handoff.BUILD_ONLY,
                render_size=[1920,1080],measured_sources=sources,arms=arms,ticks=[1])
    if defect=="arms-array":
        report["arms"]=list(handoff.ARMS)
    elif defect=="arm-entry-array":
        arms["common"]=[]
    elif defect=="sources-array":
        report["measured_sources"]=list(sources)
    elif defect=="source-entry-array":
        sources["production"]=[]
    # Seal after the mutation: a stale seal must not accidentally mask the
    # structural defect. The shard/registry hashes are also refreshed below.
    sealed=evidence.seal_bundle(report)
    handoff.write_json(root/"build.json",sealed)
    assert handoff.json_object((root/"build.json").read_bytes())==sealed


@pytest.mark.parametrize("defect",[None,"arms-array","arm-entry-array","sources-array","source-entry-array",
                                  "roles-object","role-entry-array","deep-index"])
def test_stock_native_malformed_first_shard_retains_later_peers(stock_local,tmp_path,monkeypatch,defect):
    p,native,handoff,evidence,_,_=stock_local
    # Keep the actual verify_set and verify_role. Only replace PE/package
    # replay; all source/hash/default/inventory predicates still execute.
    checked=[]
    monkeypatch.setattr(handoff,"arm_bytes",lambda root,arm,*a,**kw:checked.append((root.name,arm)))
    c=config(p,n=3)
    roots=[]
    for i,units in enumerate(c["native"]):
        root=tmp_path/f"stock-native-{i}"
        for j,unit in enumerate(units):
            target=next(t for t in p["targets"] if t["id"]==unit)
            native_fixture_role(root/"targets"/unit,target,p,native,handoff,evidence,
                                defect if i==0 and j==0 else None)
        roots.append(root)
    # Configuration binds target identity, not a mutated parent plan.
    # Derive it once more from the finished fixture before sealing any shard.
    c=config(p,n=3)
    rows={}
    for i,root in enumerate(roots):
        view=exe.shard_view(p,c,"native",i)
        native.assemble(view,root)
        index=root/"production-index.json"
        if i==0 and defect=="deep-index":
            index.write_bytes(excessive_json())
        elif i==0 and defect in ("roles-object","role-entry-array"):
            data=handoff.json_object(index.read_bytes())
            if defect=="roles-object":data["roles"]={}
            else:data["roles"][0]=[]
            handoff.write_json(index,data)
        sha=exe.seal(root,p,c,"native",i,shared("native"))
        rows[i]=dict(root=root,binding=binding(c,"native",i,sha),result="success")
        exe.verify_shard(root,p,c,"native",i,sha,shared("native"))
    out=tmp_path/"out";summary=tmp_path/"summary.json"
    if defect is None:
        exe.assemble(p,c,"native",rows,shared("native"),out,tmp_path,summary)
        assert out.is_dir()
    else:
        with pytest.raises(ValueError,match="missing, failed or invalid selected shard"):
            exe.assemble(p,c,"native",rows,shared("native"),out,tmp_path,summary,
                         other_required={"windows-authoring":"failure"})
        assert not out.exists()
    result=exe.read(summary)
    assert result["complete"] is (defect is None)
    assert result["status"]==("passed" if defect is None else "failed")
    assert result["qualification"] is False
    assert result["peers"]["0"]["proof"] is (defect is None)
    if defect is not None:
        assert result["peers"]["0"]["stage"]=="stock-verifier"
        assert result["peers"]["0"]["error"]==("HandoffError" if defect=="deep-index" else "ValueError")
        assert result["other_required_failures"]=={"windows-authoring":"failure"}
    for i in (1,2):
        assert result["peers"][str(i)]["proof"] is True
        assert {(unit,arm) for unit in c["native"][i] for arm in handoff.ARMS}<=set(checked)


@pytest.mark.parametrize("defect",[None,"composition.json","receipt.json"])
def test_stock_sample_deep_json_retains_later_peers(stock_local,tmp_path,monkeypatch,defect):
    from contextlib import nullcontext
    import solid_surface_shader_verify as shader
    p,_,_,_,delivery,_=stock_local
    # No special native proof or real shader replay in this parser fixture.
    # Keep stock run, verify_one, ZIP inventory, load and observer intact.
    p["release_samples"]={name:dict(inputs={}) for name in ("a","b","c","d","e","f")}
    c=config(p,s=3)
    monkeypatch.setattr(delivery,"identity",lambda plan,root:dict(source=p["revision"],qualified_merge=p["revision"]))
    monkeypatch.setattr(delivery,"toolchain",lambda *a:{})
    monkeypatch.setattr(delivery,"composition",lambda *a:None)
    monkeypatch.setattr(delivery,"describe",lambda slug,target,film,image,report:report)
    monkeypatch.setattr(delivery,"receipt",lambda *a:{"ok":True})
    monkeypatch.setattr(delivery,"windows_imports",lambda *a:[])
    monkeypatch.setattr(delivery,"declares_pattern",lambda *a:False)
    monkeypatch.setattr(shader,"SolidSurfaceReplay",lambda:nullcontext(None))
    rows={}
    first=c["samples"][0][0]
    for i,units in enumerate(c["samples"]):
        root=tmp_path/f"stock-samples-{i}";root.mkdir()
        for slug in units:
            with ZipFile(root/(slug+"-fhd.zip"),"w") as archive:
                archive.writestr(slug+".exe",b"fixture")
                archive.writestr("OPEN.md",delivery.GUIDE.format(slug).encode())
                for name in ("composition.json","receipt.json"):
                    archive.writestr(name,excessive_json() if slug==first and name==defect else b'{"ok":true}')
        sha=exe.seal(root,p,c,"samples",i,shared("samples"))
        rows[i]=dict(root=root,binding=binding(c,"samples",i,sha),result="success")
        exe.verify_shard(root,p,c,"samples",i,sha,shared("samples"))
    out=tmp_path/"out";summary=tmp_path/"summary.json"
    if defect is None:
        exe.assemble(p,c,"samples",rows,shared("samples"),out,tmp_path,summary)
        assert out.is_dir()
    else:
        with pytest.raises(ValueError,match="missing, failed or invalid selected shard"):
            exe.assemble(p,c,"samples",rows,shared("samples"),out,tmp_path,summary)
        assert not out.exists()
    result=exe.read(summary)
    assert result["complete"] is (defect is None)
    assert result["status"]==("passed" if defect is None else "failed")
    first_peer=result["peers"]["0"]
    assert first_peer["proof"] is (defect is None)
    assert first_peer["samples"][first]["ordinary"] is (defect is None)
    if defect is not None:
        assert first_peer["samples"][first]["error"]=="ValueError"
        assert first_peer["stage"]=="stock-verifier"
    for slug in c["samples"][0]:
        if slug!=first:assert first_peer["samples"][slug]["proof"] is True
    for i in (1,2):
        assert result["peers"][str(i)]["proof"] is True


def test_stock_json_decoders_normalize_only_excessive_nesting(stock_local):
    _,_,handoff,_,_,rs=stock_local
    with pytest.raises(handoff.HandoffError,match="JSON nesting exceeds decoder limit"):
        handoff.json_object(excessive_json())
    with pytest.raises(ValueError,match="JSON nesting exceeds decoder limit"):
        rs.load(excessive_json())
    assert handoff.json_object(b'{"a":[1,2]}')=={"a":[1,2]}
    assert rs.load(b'[1,2]')==[1,2]
    with pytest.raises(handoff.HandoffError,match="duplicate JSON key"):
        handoff.json_object(b'{"a":1,"a":2}')
    with pytest.raises(ValueError,match="duplicate JSON field"):
        rs.load(b'{"a":1,"a":2}')


@pytest.mark.parametrize("failure",[AttributeError,RecursionError])
def test_unexpected_verifier_errors_are_not_blanket_caught(local,tmp_path,monkeypatch,failure):
    p=local;c=config(p)
    rows=sample_peers(p,c,tmp_path)
    def broken(*args,**kwargs):
        raise failure("unexpected internal verifier defect")
    monkeypatch.setitem(sys.modules,"release_sample_delivery",types.SimpleNamespace(run=broken))
    out=tmp_path/"out";summary=tmp_path/"summary.json"
    with pytest.raises(failure,match="unexpected internal verifier defect"):
        exe.assemble(p,c,"samples",rows,shared("samples"),out,tmp_path,summary)
    assert not out.exists() and exe.read(summary)["status"]=="failed"
