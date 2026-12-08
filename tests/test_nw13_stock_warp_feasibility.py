"""Portable fail-closed protocol and proof tests. No Windows/native claim."""
from copy import deepcopy
from pathlib import Path
import struct
import sys
import zipfile

import pytest

HERE=Path(__file__).resolve().parent
for folder in (HERE,HERE.parent/"tools/ci"):
    sys.path.insert(0,str(folder))
import nw144_stock_warp as f
import release_sample_delivery as delivery

A={"high":0x80000000,"low":0x102,"vendor":0x1414,"device":0x008c,
   "subsystem":0,"revision":0,"software":True}
ENUM={"schema":1,"warp":A,"matches":[A],"enumerated":3}
ID={**{k:"b"*40 for k in f.IDENT_KEYS-{"plan","run","attempt"}},
    "plan":"a"*64,"run":"26","attempt":"1"}
INPUT={"sample_zip":"c"*64,"sample_exe":"d"*64,"package":f.WIN_PACKAGE_SHA,
       "package_bytes":42522,"scene_version":1}
BUILD={"stock_inputs":"e"*64,"generated_headers":f.HEADER_PINS,
       "overlay":{"package_player.cpp":"2"*64,"package_player.h":"3"*64},
       "tools":f.BUILD_TOOLS,"compiler_metadata_schema":"generated-msvc-v1",
       "config":f.PREVIEW_CONFIG,"proof_sources":{k:"4"*64 for k in f.PROBE_PATHS}}


def positive():
    return deepcopy({"version":1,"role":f.ROLE,"identity":ID,"fixture":f.FIXTURE,
            "expected_extent":[f.WIDTH,f.HEIGHT],"budget":f.TOTAL_BYTES,
            "outcome":"observed","inputs":INPUT,"build":{
                **BUILD,"preview_bytes":88,"preview_sha":"1"*64,"enumerator_sha":"0"*64,"enumerator_bytes":42},
            "powershell":"5.1","enumeration":ENUM,
            "capture":{"requested_luid":f.luid(A),"selected_luid":f.luid(A),
             "selected":{"high":A["high"],"low":A["low"],"vendor":A["vendor"],"device":A["device"],
                        "subsystem":A["subsystem"],"software":True,"queried":True,
                        "driver":"","windows_build":26100,"package":f.WIN_PACKAGE_SHA},
             "preview_sha":"1"*64,"startup_ms":155,
             "reads":[{"tick":t,"index":i,"bytes":f.FRAME_BYTES,"finite_opaque_pixels":f.PIXELS,
                       "sha256":"9"*64,"elapsed_ms":500,"fence_retired":True}
                      for i,t in enumerate(f.TICKS,1)],"read_bytes":f.TOTAL_BYTES,
             "retirement":{"fence_retired":True,"exit":0,"frames":2,"elapsed_ms":10}}})


def log(d):
    return b"2026-12-07T23:00:00.1234000Z "+f.PREFIX.encode()+f.wire(d)+b"\r\n"


def test_exact_synthetic_qualified_receipt_and_official_log_grammar():
    sample=positive()
    assert f.verify(f.from_job_log(b"section start\r\n"+log(sample)),ID,INPUT,BUILD)=={
        "result":"stock_v1_warp_feasibility_only","preview_sha":"1"*64,
        "reads":f.TICKS,"read_bytes":66355200}


@pytest.mark.parametrize("mutate",[
    lambda d:d["identity"].update(attempt="2"),
    lambda d:d["identity"].update(source="9"*40),
    lambda d:d["inputs"].update(sample_zip="9"*64),
    lambda d:d["inputs"].update(package="9"*64),
    lambda d:d["build"]["overlay"].update({"package_player.h":"0"*64}),
    lambda d:d["build"].update(preview_sha="0"*64),
    lambda d:d.update(powershell="7.5"),
    lambda d:d["enumeration"].update(matches=[]),
    lambda d:d["enumeration"]["matches"].append(dict(A)),
    lambda d:d["enumeration"]["warp"].update(software=False),
    lambda d:d["capture"]["selected"].update(software=False),
    lambda d:d["capture"]["selected"].update(queried=False),
    lambda d:d["capture"]["selected"].update(low=0x103),
    lambda d:d["capture"].update(selected_luid="80000000:00000103"),
    lambda d:d["capture"]["reads"][0].update(tick=1200),
    lambda d:d["capture"]["reads"][0].update(bytes=12),
    lambda d:d["capture"]["reads"][0].update(finite_opaque_pixels=12),
    lambda d:d["capture"]["reads"][0].update(fence_retired=False),
    lambda d:d["capture"]["reads"][1].update(elapsed_ms=15001),
    lambda d:d["capture"]["reads"].pop(),
    lambda d:d["capture"]["reads"].append(d["capture"]["reads"][0]),
    lambda d:d["capture"]["retirement"].update(fence_retired=False),
    lambda d:d["capture"]["retirement"].update(exit=False),
    lambda d:d["capture"]["retirement"].update(frames=True),
])
def test_bad_proof_never_passes_even_with_exact_reference_package(mutate):
    d=positive()
    mutate(d)
    with pytest.raises((ValueError,f.Failure)):
        f.verify(f.from_job_log(log(d)),ID,INPUT,BUILD)


@pytest.mark.parametrize("raw",[
    b"No checkpoint.", log(positive())+log(positive()),
    b"echo "+log(positive()),
    b"NW144_STOCK_V1_PROBE={\"a\":1,\"a\":2}\n",
    b"NW144_STOCK_V1_PROBE="+b"x"*12289+b"\n",
])
def test_missing_duplicate_unbounded_and_unsourced_prefix_are_not_a_proof(raw):
    with pytest.raises(ValueError):
        f.from_job_log(raw)


def test_native_adapter_failure_remains_separate_from_successful_ordinary_job():
    d=positive()
    for k in ("inputs","build","powershell","enumeration","capture"):
        d.pop(k)
    d.update(outcome="blocked",failure={"stage":"selection","code":"not_stock_visible"})
    with pytest.raises(f.Failure,match="selection/not_stock_visible"):
        f.verify(f.from_job_log(log(d)),ID,INPUT,BUILD)


def route():
    repo={"full_name":"Bateriusz/nodewerk"}
    ident={**ID,"effective_base":delivery._NW144_BASE,"event_base":delivery._NW144_BASE}
    raw={"repository":repo,"action":"synchronize","number":145,"before":delivery._NW144_BEFORE,
         "after":ident["source"],"pull_request":{"number":145,
         "head":{"sha":ident["source"],"ref":"nw144/canonical-static-chart","repo":repo},
         "base":{"sha":delivery._NW144_BASE,"ref":"main","repo":repo}}}
    plan={"event":"pull_request","delivery":"none","routing_error":None,"revision":ident["qualified_merge"],
          "base":delivery._NW144_BASE,"paths":list(delivery._NW144_PLAN_PATHS),
          "jobs":{"windows-release-samples":True},"release_samples":{f.FIXTURE:{}}}
    return plan,ident,raw


def test_selected_only_owner_pr_single_transition_exact_scope_and_known_plan():
    sample,ident,raw=route()
    selected=delivery._nw144_stock_selected
    assert selected(sample,ident,raw)
    assert not selected(sample,ident,None)
    assert not selected(sample,ident,{**raw,"action":"opened"})
    assert not selected(sample,ident,{**raw,"before":"e"*40})
    assert not selected(sample,ident,{**raw,"after":"e"*40})
    assert not selected(sample,ident,{**raw,"before":False})
    assert not selected(sample,{**ident,"attempt":"2"},raw)
    assert not selected(sample,{**ident,"effective_base":"2"*40},raw)
    assert not selected({**sample,"paths":[*sample["paths"],"src/player/package_player.cpp"]},ident,raw)
    assert not selected({**sample,"delivery":"history"},ident,raw)
    assert not selected({**sample,"paths":[{}]*len(sample["paths"])},ident,raw)
    assert not selected({**sample,"release_samples":{}},ident,raw)
    assert not selected({**sample,"jobs":{"windows-release-samples":False}},ident,raw)
    assert not selected({**sample,"paths":sample["paths"][:-1]},ident,raw)
    for malformed in (["bad"],1,{"head":42},{"base":[0]},{"head":{"repo":[]}},{},None):
        assert not selected(sample,ident,{**raw,"pull_request":malformed})
    changed=deepcopy(raw)
    changed["pull_request"]["head"]["repo"]={"full_name":"unrelated/nodewerk"}
    assert not selected(sample,ident,changed)


@pytest.mark.parametrize("arm",["historical","foreign","mixed","malformed","wrong_before",
                                "unreadable_event","source","syntax","raise","bad_receipt","cleanup","observed"])
def test_probe_call_boundary_keeps_ordinary_router_and_zip_inventory(tmp_path,monkeypatch,capsys,arm):
    from types import SimpleNamespace
    plan,ident,raw=route()
    joint=delivery.rs.JOINT_FIXTURE
    ordinary={joint:b"ordinary keeper joint",f.FIXTURE:b"ordinary keeper stock"}
    plan["release_samples"].update({joint:{}})
    import joint_material_native as stock_joint
    order=[]
    def joint_produce(root,sdk,ident,cfg,output,work,freeze,*,dxc):
        assert {p.name for p in output.iterdir()}=={n+"-fhd.zip" for n in ordinary}
        order.append("joint first")
        (output/(joint+"-native.zip")).write_bytes(b"independent joint envelope")
    monkeypatch.setattr(stock_joint,"produce",joint_produce)
    # Test the real run() control flow and ordinary verify_one invocation with
    # stand-in producers, without running any build, publishing or fake WARP.
    dxc=tmp_path/"dxc.exe"
    dxc.write_bytes(b"not executable")
    monkeypatch.setattr(delivery,"os",SimpleNamespace(name="nt"))
    monkeypatch.setattr(delivery,"identity",lambda *a:ident)
    monkeypatch.setattr(delivery,"toolchain",lambda *a:{"baseline":7})
    monkeypatch.setattr(delivery.rs,"git",lambda *a:b"")
    # Use one checkout for the harness; full path equality was tested at the gate above.
    ident["qualified_merge"]=ident["source"]
    plan["revision"]=ident["source"]
    def stock_git(root,*args):
        assert args==("rev-parse","HEAD")
        return ident["source"].encode()
    monkeypatch.setattr(delivery.rs,"git",stock_git)
    verified=[]
    def create(root,sdk,slug,target,ident,dest,work,dxc):
        (dest/(slug+"-fhd.zip")).write_bytes(ordinary[slug])
    def independent(root,slug,target,ident,archive,work,config,**opts):
        assert archive.read_bytes()==ordinary[slug]
        verified.append(slug)
    monkeypatch.setattr(delivery,"package_one",create)
    monkeypatch.setattr(delivery,"verify_one",independent)
    touched=[]
    helper_source={
        "syntax":b'def # bad import\n',
        "raise":b"def produce(*a): raise RuntimeError('private path')\n",
        "bad_receipt":b"def produce(*a): return {}\ndef wire(a): return b'invalid payload'\n",
    }.get(arm,b"def produce(*a): return {}\ndef wire(a): return b'{}'\n")
    def optional(*ctx):
        touched.append("optional source")
        order.append("stock second")
        assert verified==[]
        if arm=="source":
            raise ValueError("private log detail")
        return {delivery._NW144_HELPER:helper_source,delivery._NW144_SELECTOR:b"// exact selector\n"}
    def event():
        if arm=="unreadable_event":
            raise OSError("no snapshot")
        return raw
    monkeypatch.setattr(delivery,"_nw144_stock_source",optional)
    monkeypatch.setattr(delivery,"runner_event",event)
    if arm=="historical":
        plan["event"]="workflow_dispatch"
    if arm=="foreign":
        raw={**raw,"repository":{"full_name":"other/foreign"}}
    if arm=="mixed":
        plan["paths"].append("different_file")
    if arm=="malformed":
        raw={**raw,"pull_request":{"head":[]}}
    if arm=="wrong_before":
        raw={**raw,"before":"e"*40}
    if arm=="materialize":
        write_new=delivery.write_new
        def tamper_on_write(path,content):
            write_new(path,content)
            if path.name==Path(delivery._NW144_SELECTOR).name:
                path.write_bytes(b"// private injected source")
        monkeypatch.setattr(delivery,"write_new",tamper_on_write)
    if arm=="cleanup":
        temp=delivery.tempfile.TemporaryDirectory
        class FaultOnDiagnosticCleanup:
            def __init__(self,*a,**kw):
                self.private=str(kw.get("prefix","")).startswith("nw144-stock-")
                self.actual=temp(*a,**kw)
            def __enter__(self):
                return self.actual.__enter__()
            def __exit__(self,*ctx):
                self.actual.__exit__(*ctx)
                if self.private:
                    raise OSError("diagnostic cleanup")
        monkeypatch.setattr(delivery.tempfile,"TemporaryDirectory",FaultOnDiagnosticCleanup)
    out=tmp_path/"output"
    delivery.run("build",plan,tmp_path,out,dxc)
    result=capsys.readouterr().out
    assert set(p.name for p in out.iterdir())=={joint+"-native.zip",*(n+"-fhd.zip" for n in ordinary)}
    assert (out/(joint+"-native.zip")).read_bytes()==b"independent joint envelope"
    assert sorted(verified)==sorted(ordinary)
    chosen=arm in {"source","materialize","syntax","raise","bad_receipt","cleanup","observed"}
    assert bool(touched) is chosen
    assert order==(["joint first","stock second"] if chosen else ["joint first"])
    if not chosen:
        assert "NW144_STOCK_V1" not in result
    elif arm in {"source","materialize","syntax","raise","cleanup"}:
        assert "NW144_STOCK_V1_PROBE_COLLECTION_UNAVAILABLE" in result
        assert f.PREFIX not in result and "private" not in result
    else:
        with pytest.raises(ValueError):
            f.verify(f.from_job_log(result.encode()),ID,INPUT,BUILD)


def test_rgba_full_stream_checks_nonfinite_and_nonopaque_beyond_first_chunk(tmp_path):
    p=tmp_path/"test.rgba32f"
    n=65537
    raw=struct.pack("<4f",2.0,-0.5,0.0,1.0)*n
    p.write_bytes(raw)
    assert f.scan_frame(p,pixels=n)=={"bytes":len(raw),"finite_opaque_pixels":n,"sha256":f.sha(raw)}
    for chan,word in ((0,0x7f800000),(1,0x7fc00000),(2,0xff800000),(3,0x3f7fffff)):
        bad=bytearray(raw)
        struct.pack_into("<I",bad,(n-1)*16+chan*4,word)
        p.write_bytes(bad)
        with pytest.raises(f.Failure,match="frame/rgba"):
            f.scan_frame(p,pixels=n)
    for wrong in (raw[:-1],raw+b"x"):
        p.write_bytes(wrong)
        with pytest.raises(f.Failure,match="frame/readback"):
            f.scan_frame(p,pixels=n)


FAKE = r'''#!/usr/bin/env python3
import hashlib,json,os,struct,sys
from pathlib import Path
def emit(d): print(json.dumps(d),flush=True)
def arg(k): return sys.argv[sys.argv.index(k)+1]
d=hashlib.sha256(Path(arg("--package")).read_bytes()).hexdigest()
info={"adapter_luid_high":-2147483648,"adapter_luid_low":258,"adapter_vendor_id":0x1414,
      "adapter_device_id":0x008c,"adapter_subsystem_id":0,"adapter_is_software":True,
      "adapter_identity_queried":True,"package_sha256":d,"driver_version":"","windows_build_number":26100}
mode=Path("mode").read_text()
if mode=="software":
    info["adapter_is_software"]=False
luid=os.environ.get("NODEWERK_ADAPTER_LUID","missing")
print("NODEWERK_SELECTED_ADAPTER_LUID="+("80000000:00000103" if mode=="luid" else luid),
      file=sys.stderr,flush=True)
emit({"event":"ready",**info})
n=0
for row in sys.stdin:
    row=row.strip()
    if row=="quit":
        emit({"event":"shutdown","ok":True,"fence_retired":mode!="quit","session_renders":n})
        sys.exit(0)
    t=int(row.split()[1])
    n+=1
    Path(arg("--stats-json")).write_text(json.dumps({**info,"width":2,"height":1,"session_renders":n,
        "frames_rendered":n,"fence_retired":mode!="fence"}))
    p=Path(arg("--capture-dir"))/f"tick_{t}.rgba32f"
    p.write_bytes(struct.pack("<4f",.2,.3,.4,1.)*2)
    emit({"event":"rendered","ok":True,"capture":True,"stats":True,"tick":t+(mode=="tick"),
          "exit_code":0})
'''


@pytest.mark.parametrize("mode,cause",[
    ("ok",None),("software","selection/queried_identity"),("luid","selection/selected_luid"),
    ("fence","frame/fence"),("quit","retire/fence"),("tick","frame/process"),
])
def test_real_fake_subprocess_parser_and_retirement_not_windows_evidence(tmp_path,monkeypatch,mode,cause):
    exe=tmp_path/"reader"
    exe.write_text(FAKE)
    real_popen=f.sp.Popen
    monkeypatch.setattr(f.sp,"Popen",lambda argv,**kw:real_popen([sys.executable,*argv],**kw))
    (tmp_path/"mode").write_text(mode)
    pkg=tmp_path/"fake.nwp"
    pkg.write_bytes(b"fixture for parser test")
    monkeypatch.setattr(f,"WIN_PACKAGE_SHA",f.file_sha(pkg))
    monkeypatch.setattr(f,"WIDTH",2)
    monkeypatch.setattr(f,"HEIGHT",1)
    monkeypatch.setattr(f,"TOTAL_BYTES",64)
    monkeypatch.setenv("NODEWERK_ADAPTER_LUID","00000001:00000002")
    if cause:
        with pytest.raises(f.Failure,match=cause):
            f.session(exe,pkg,tmp_path,A)
    else:
        d=f.session(exe,pkg,tmp_path,A)
        assert [x["tick"] for x in d["reads"]]==list(f.TICKS)
        assert d["retirement"]["fence_retired"] is True
        assert list((tmp_path/"frames").iterdir())==[]
    assert f.os.environ["NODEWERK_ADAPTER_LUID"]=="00000001:00000002"

def windows_shape(tmp_path, monkeypatch, *, kind="runtime"):
    sdk=tmp_path/"sdk"
    home=sdk/"src/studio" if kind=="preview" else sdk
    home.mkdir(parents=True)
    b=tmp_path/kind
    b.mkdir()
    runtime=tmp_path/"runtime-root"
    if kind=="preview":
        runtime.mkdir()
    tools=tmp_path/"pinned"
    tools.mkdir()
    vals={k:tools/name for k,name in f.TOOL_EXE_NAMES.items()}
    vals["CMAKE_TOOLCHAIN_FILE"]=sdk/f.TOOLCHAIN_SOURCE
    vals["CMAKE_TOOLCHAIN_FILE"].parent.mkdir(parents=True)
    for k,path in vals.items():
        path.write_bytes(k.encode())
    pins={k:f.file_sha(p) for k,p in vals.items()}
    monkeypatch.setattr(f,"BUILD_TOOLS",pins)
    cache_file=b/"CMakeCache.txt"
    cache={**(f.ROOT_CONFIG if kind=="runtime" else f.PREVIEW_CONFIG),
        "CMAKE_COMMAND":vals["CMAKE_COMMAND"],"CMAKE_MAKE_PROGRAM":vals["CMAKE_MAKE_PROGRAM"],
        "CMAKE_TOOLCHAIN_FILE":vals["CMAKE_TOOLCHAIN_FILE"],
        "CMAKE_HOME_DIRECTORY":home,"CMAKE_CACHEFILE_DIR":b,
        "CMAKE_CACHE_MAJOR_VERSION":"3","CMAKE_CACHE_MINOR_VERSION":"30","CMAKE_CACHE_PATCH_VERSION":"2"}
    if kind=="preview":
        cache.update(NW_STUDIO_ROOT=sdk,NW_STUDIO_RUNTIME_BUILD_DIR=runtime)
    else:
        cache["NW_DXC_EXECUTABLE"]=vals["NW_DXC_EXECUTABLE"]
    cache_file.write_text("".join(f"{k}:INTERNAL={v}\n" for k,v in cache.items()))
    body=b/"CMakeFiles/3.30.2/CMakeCXXCompiler.cmake"
    body.parent.mkdir(parents=True)
    body.write_text("".join(f'set({k} "{vals[k].as_posix()}")\n'
                           for k in ("CMAKE_CXX_COMPILER","CMAKE_LINKER"))
                    + 'set(CMAKE_CXX_COMPILER_ID "MSVC")\n')
    return sdk,b,runtime,vals,cache_file,body


@pytest.mark.parametrize("kind",["preview","runtime"])
def test_effective_generated_compiler_and_linker_need_not_be_in_cache(tmp_path,monkeypatch,kind):
    sdk,b,runtime,vals,cache,body=windows_shape(tmp_path,monkeypatch,kind=kind)
    for k in ("CMAKE_CXX_COMPILER","CMAKE_LINKER"):
        assert k not in cache.read_text()
        assert k in body.read_text()
    actual=f._bound_build(b,sdk,kind,pre=vals,runtime=runtime,dxc=vals["NW_DXC_EXECUTABLE"])
    expect={k:v for k,v in vals.items() if k!="NW_DXC_EXECUTABLE" or kind=="runtime"}
    assert actual==expect
    assert actual["CMAKE_CXX_COMPILER"].is_absolute() and actual["CMAKE_LINKER"].is_absolute()


@pytest.mark.parametrize("arm",["missing","wrong_path","path_name","cache_conflict","foreign_tree",
                                "stale_version","digest","same_bytes_alias","non_msvc","launcher",
                                "wrong_dxc","same_keys_with_different_metadata","observed_link_conflict"])
def test_generated_cache_and_tool_mismatches_fail_closed(tmp_path,monkeypatch,arm):
    sdk,b,runtime,vals,cache,body=windows_shape(tmp_path,monkeypatch)
    dxc=vals["NW_DXC_EXECUTABLE"]
    if arm=="missing":
        body.unlink()
    if arm=="wrong_path":
        body.write_text(body.read_text().replace(vals["CMAKE_CXX_COMPILER"].as_posix(), "/nowhere/cl.exe"))
    if arm=="path_name":
        body.write_text(body.read_text().replace(vals["CMAKE_CXX_COMPILER"].as_posix(),"cl.exe"))
    if arm=="cache_conflict":
        alt=tmp_path/"cl.exe"
        alt.write_bytes(vals["CMAKE_CXX_COMPILER"].read_bytes())
        cache.write_text(cache.read_text()+f"CMAKE_CXX_COMPILER:FILEPATH={alt}\n")
    if arm=="foreign_tree":
        cache.write_text(cache.read_text().replace(f"CMAKE_HOME_DIRECTORY:INTERNAL={sdk}",
                                                   "CMAKE_HOME_DIRECTORY:INTERNAL=/foreign"))
    if arm=="stale_version":
        cache.write_text(cache.read_text().replace("PATCH_VERSION:INTERNAL=2","PATCH_VERSION:INTERNAL=1"))
    if arm=="digest":
        vals["CMAKE_COMMAND"].write_bytes(b"other cmake")
    if arm=="same_bytes_alias":
        alt=tmp_path/"clang-cl.exe"
        alt.write_bytes(vals["CMAKE_CXX_COMPILER"].read_bytes())
        body.write_text(body.read_text().replace(vals["CMAKE_CXX_COMPILER"].as_posix(),alt.as_posix()))
    if arm=="non_msvc":
        body.write_text(body.read_text().replace('"MSVC"','"Clang"'))
    if arm=="launcher":
        cache.write_text(cache.read_text()+"CMAKE_CXX_COMPILER_LAUNCHER:STRING=wrapper\n")
    if arm=="wrong_dxc":
        dxc=tmp_path/"else"/"dxc.exe"
    if arm=="same_keys_with_different_metadata":
        body.write_text(body.read_text()+f'set(CMAKE_CXX_COMPILER "{vals["CMAKE_CXX_COMPILER"].as_posix()}")\n')
    if arm=="observed_link_conflict":
        alt=tmp_path/"link.exe"
        alt.write_bytes(b"alternate tool")
        body.write_text(body.read_text()+f'set(CMAKE_CXX_COMPILER_LINKER "{alt.as_posix()}")\n')
    with pytest.raises(f.Failure,match="build/(tool_mismatch|cache_binding|tool_metadata)"):
        f._bound_build(b,sdk,"runtime",pre=vals,dxc=dxc)


def test_build_environment_uses_known_first_bin_and_removes_compiler_override(monkeypatch,tmp_path):
    cl=tmp_path/"verified"/"cl.exe"
    link=cl.parent/"link.exe"
    monkeypatch.setenv("PATH",str(tmp_path/"foreign"))
    monkeypatch.setenv("CL","/Dpretend")
    monkeypatch.setenv("_LINK_","/DEBUG")
    assert f._clean_build_env(cl,link)["PATH"].split(f.os.pathsep)[0]==str(cl.parent)
    assert "CL" not in f._clean_build_env(cl,link) and "_LINK_" not in f._clean_build_env(cl,link)
    with pytest.raises(f.Failure,match="build/tool_mismatch"):
        f._clean_build_env(cl,tmp_path/"other"/"link.exe")


SYNTHETIC_PROOF_HELPER=b"""from pathlib import Path
def produce(sdk, ident, archive, runtime, work, selector, dxc):
    assert Path(__file__) == work / "nw144_stock_warp.py"
    assert selector == work / "nw144_stock_warp_adapter.cpp"
    assert selector.read_bytes() == b"// stock selector LF\\n"
    assert b"\\r" not in Path(__file__).read_bytes()
    assert not work.is_relative_to(sdk)
    return {}
def wire(result):
    assert result == {}
    return b'{}'
"""

@pytest.mark.parametrize("lf_attribute",[False,True])
def test_exact_transition_binds_real_git_crlf_checkout_and_private_blob_execution(tmp_path,monkeypatch,capsys,lf_attribute):
    import subprocess
    repo=tmp_path/"repo"
    repo.mkdir()
    def git(where,*args):
        return subprocess.check_output(["git","-c","user.name=Nodewerk test","-c",
                                       "user.email=nodewerk-test@users.noreply.github.com",
                                       "-C",str(where),*args],stderr=subprocess.DEVNULL).decode().strip()
    git(repo,"init","-q")
    git(repo,"config","core.autocrlf","false")
    original=repo/delivery._NW144_CALLER
    original.parent.mkdir(parents=True)
    original.write_bytes(b"baseline caller\n")
    git(repo,"add",".")
    git(repo,"commit","-qm","anonymous synthetic original base")
    old_base=git(repo,"rev-parse","HEAD")
    for name in delivery._NW144_STAGE1_PATHS:
        target=repo/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes((name+" exact Stage 1\n").encode())
    git(repo,"add",".")
    git(repo,"commit","-qm","anonymous synthetic Stage 1")
    before=git(repo,"rev-parse","HEAD")
    git(repo,"switch","--detach",old_base)
    (repo/"main-only").write_bytes(b"independent joint fixture\n")
    if lf_attribute:
        (repo/".gitattributes").write_bytes((delivery._NW144_CALLER+" text eol=lf\n").encode())
    git(repo,"add",".")
    git(repo,"commit","-qm","current synthetic main")
    base=git(repo,"rev-parse","HEAD")
    git(repo,"switch","--detach",before)
    git(repo,"merge","--no-ff","--no-commit",base)
    monkeypatch.setattr(delivery,"_NW144_BEFORE",before)
    monkeypatch.setattr(delivery,"_NW144_BASE",base)
    monkeypatch.setattr(delivery,"_NW144_STAGE1_BASE",old_base)
    data={name:(name+"\nsecond line\nthird line\n").encode() for name in delivery._NW144_TRANSITION}
    data[delivery._NW144_HELPER]=SYNTHETIC_PROOF_HELPER
    data[delivery._NW144_SELECTOR]=b"// stock selector LF\n"
    for name,payload in data.items():
        target=repo/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(payload)
    git(repo,"add",".")
    git(repo,"commit","-qm","single synthetic stock probe")
    revision=git(repo,"rev-parse","HEAD")
    git(repo,"switch","--detach",base)
    git(repo,"merge","--no-ff","-m","synthetic Actions tested merge",revision)
    merge=git(repo,"rev-parse","HEAD")
    runner=tmp_path/"windows-runner-checkout"
    git(repo,"clone","--no-checkout","-c","core.autocrlf=true",str(repo),str(runner))
    git(runner,"checkout","--detach",merge)
    shipping=tmp_path/"shipping"
    git(runner,"-c","core.autocrlf=false","worktree","add","--detach",str(shipping),revision)
    ids=dict(source=revision,source_tree=git(shipping,"rev-parse","HEAD^{tree}"),
             qualified_merge=merge,qualified_tree=git(runner,"rev-parse","HEAD^{tree}"))
    actual=runner/delivery._NW144_CALLER
    blob=data[delivery._NW144_CALLER]
    crlf=blob.replace(b"\n",b"\r\n")
    assert actual.read_bytes()==(blob if lf_attribute else crlf)
    assert (shipping/delivery._NW144_CALLER).read_bytes()==blob
    for name in (delivery._NW144_HELPER,delivery._NW144_SELECTOR):
        assert (runner/name).read_bytes()==data[name].replace(b"\n",b"\r\n")
        assert (shipping/name).read_bytes()==data[name]
    assert delivery._nw144_stock_source(runner,shipping,ids,actual)==data
    actual.write_bytes(blob)
    assert delivery._nw144_stock_source(runner,shipping,ids,actual)==data
    for tamper in (crlf.replace(b"\r\n",b"\n",1),crlf.replace(b"\r\n",b"\r\r\n",1),
                   b"\xef\xbb\xbf"+crlf,crlf.replace(b"second",b"inject",1),crlf+b" "):
        actual.write_bytes(tamper)
        with pytest.raises(ValueError,match="executed stock diagnostic caller"):
            delivery._nw144_stock_source(runner,shipping,ids,actual)
    actual.write_bytes(crlf)
    for wrong in ("source","source_tree","qualified_merge","qualified_tree"):
        with pytest.raises(ValueError,match="checkout identity"):
            delivery._nw144_stock_source(runner,shipping,{**ids,wrong:"9"*40},actual)
    with pytest.raises(ValueError,match="executed stock diagnostic caller"):
        delivery._nw144_stock_source(runner,shipping,ids,shipping/delivery._NW144_CALLER)
    # No optional working file is authority, even an injected helper or
    # selector. The selected hook loads/calls only its fresh private blobs.
    for tree in (runner,shipping):
        (tree/delivery._NW144_HELPER).write_bytes(b"raise RuntimeError('working helper ran')\n")
        (tree/delivery._NW144_SELECTOR).write_bytes(b"unexpected working selector\n")
    plan,ident,raw=route()
    ident.update(ids)
    raw["after"]=raw["pull_request"]["head"]["sha"]=revision
    plan["revision"]=merge
    work=tmp_path/"work"
    work.mkdir()
    with monkeypatch.context() as mp:
        mp.setattr(delivery,"__file__",str(actual))
        mp.setattr(delivery,"runner_event",lambda:raw)
        delivery._nw144_stock_probe(plan,ident,runner,shipping,tmp_path/"output",work,tmp_path/"dxc.exe")
    assert capsys.readouterr().out==f.PREFIX+"{}\n"
    assert list(work.iterdir())==[]

    # Make the tested merge carry a distinct optional Git blob, without
    # changing its genuine two-parent topology or the shipping commit.
    git(runner,"config","core.autocrlf","false")
    (runner/delivery._NW144_SELECTOR).write_bytes(b"// modified stored merge blob\n")
    git(runner,"add",delivery._NW144_SELECTOR)
    git(runner,"commit","--amend","--no-edit","-q")
    other={**ids,"qualified_merge":git(runner,"rev-parse","HEAD"),
           "qualified_tree":git(runner,"rev-parse","HEAD^{tree}")}
    with pytest.raises(ValueError,match="Git blob differs in tested merge"):
        delivery._nw144_stock_source(runner,shipping,other,actual)

    # Real tag/object IDs cannot repair an unapproved source transition.
    extra=repo/"other.cpp"
    extra.write_bytes(b"// unapproved\n")
    git(repo,"checkout","--detach",revision)
    git(repo,"add",extra.name)
    git(repo,"commit","--amend","--no-edit","-q")
    too_wide=git(repo,"rev-parse","HEAD")
    git(repo,"checkout","--detach",base)
    git(repo,"merge","--no-ff","-m","synthetic out-of-scope merge",too_wide)
    wide_shipping=tmp_path/"wide-shipping"
    git(repo,"worktree","add","--detach",str(wide_shipping),too_wide)
    wide={**ids,"source":too_wide,"source_tree":git(wide_shipping,"rev-parse","HEAD^{tree}"),
          "qualified_merge":git(repo,"rev-parse","HEAD"),
          "qualified_tree":git(repo,"rev-parse","HEAD^{tree}")}
    with pytest.raises(ValueError,match="unexpected stock proof changed paths"):
        delivery._nw144_stock_source(repo,wide_shipping,wide,repo/delivery._NW144_CALLER)

    git(wide_shipping,"checkout","--detach",revision)
    git(wide_shipping,"commit","--allow-empty","-qm","unexpected second revision")
    second=git(wide_shipping,"rev-parse","HEAD")
    git(repo,"checkout","--detach",base)
    git(repo,"merge","--no-ff","-m","synthetic second revision merge",second)
    outside={**wide,"source":second,"source_tree":git(wide_shipping,"rev-parse","HEAD^{tree}"),
             "qualified_merge":git(repo,"rev-parse","HEAD"),
             "qualified_tree":git(repo,"rev-parse","HEAD^{tree}")}
    with pytest.raises(ValueError,match="unexpected stock proof integration transition"):
        delivery._nw144_stock_source(repo,wide_shipping,outside,repo/delivery._NW144_CALLER)


@pytest.mark.parametrize("arm",["working_selector","working_helper","mutated_selector","mutated_helper"])
def test_probe_build_rejects_nonmaterialized_or_changed_exact_sources(tmp_path,monkeypatch,arm):
    private=tmp_path/"locked-temp"
    private.mkdir()
    helper=private/Path(f.PROBE_PATHS[1]).name
    cpp=private/Path(f.PROBE_PATHS[2]).name
    helper.write_bytes(b"helper")
    cpp.write_bytes(b"selector")
    bindings={f.PROBE_PATHS[1]:f.file_sha(helper),f.PROBE_PATHS[2]:f.file_sha(cpp)}
    monkeypatch.setattr(f,"__file__",str(helper))
    f._bound_probe_material(private,cpp,bindings)
    if arm=="working_helper":
        alt=tmp_path/helper.name
        alt.write_bytes(helper.read_bytes())
        monkeypatch.setattr(f,"__file__",str(alt))
    if arm=="working_selector":
        alt=tmp_path/cpp.name
        alt.write_bytes(cpp.read_bytes())
        cpp=alt
    if arm=="mutated_helper":
        helper.write_bytes(b"injected helper")
    if arm=="mutated_selector":
        cpp.write_bytes(b"injected selector")
    with pytest.raises(f.Failure,match="build/stock_inputs"):
        f._bound_probe_material(private,cpp,bindings)


def test_stock_build_uses_absolute_bound_commands_and_split_selector_link(tmp_path,monkeypatch):
    sdk,runtime,_,tools,cache,body=windows_shape(tmp_path,monkeypatch)
    work=tmp_path/"probe-build"
    work.mkdir()
    enum=work/Path(f.PROBE_PATHS[2]).name
    enum.write_bytes(b"same trusted source")
    private_helper=work/Path(f.PROBE_PATHS[1]).name
    private_helper.write_bytes(Path(f.__file__).read_bytes())
    monkeypatch.setattr(f,"__file__",str(private_helper))
    shader=runtime/"shaders/generated"
    shader.mkdir(parents=True)
    headers={k:k.encode() for k in f.HEADER_PINS}
    for k,data in headers.items():
        (shader/k).write_bytes(data)
    monkeypatch.setattr(f,"HEADER_PINS",{k:f.sha(data) for k,data in headers.items()})
    monkeypatch.setattr(f,"source_inputs",lambda *a,**kw:"a"*64)
    monkeypatch.setattr(f,"overlay_expected",lambda *a,**kw:{"package_player.h":f.sha(b"stock")})
    monkeypatch.setattr(f,"probe_sources",lambda *a,**kw:{
        f.PROBE_PATHS[0]:"d"*64,f.PROBE_PATHS[1]:f.file_sha(Path(f.__file__)),
        f.PROBE_PATHS[2]:f.file_sha(enum)})
    calls=[]
    def command(args,cwd,stage,reason,limit,**kw):
        assert isinstance(args[0],Path) and args[0].is_absolute()
        assert kw["env"]["PATH"].split(f.os.pathsep)[0]==str(tools["CMAKE_CXX_COMPILER"].parent)
        calls.append((args,reason))
        if reason=="preview_config":
            cm=work/"preview"
            cm.mkdir()
            rows={**f.PREVIEW_CONFIG,"CMAKE_COMMAND":tools["CMAKE_COMMAND"],
                  "CMAKE_MAKE_PROGRAM":tools["CMAKE_MAKE_PROGRAM"],
                  "CMAKE_TOOLCHAIN_FILE":tools["CMAKE_TOOLCHAIN_FILE"],
                  "CMAKE_HOME_DIRECTORY":sdk/"src/studio","CMAKE_CACHEFILE_DIR":cm,
                  "NW_STUDIO_ROOT":sdk,"NW_STUDIO_RUNTIME_BUILD_DIR":runtime,
                  "CMAKE_CACHE_MAJOR_VERSION":"3","CMAKE_CACHE_MINOR_VERSION":"30",
                  "CMAKE_CACHE_PATCH_VERSION":"2"}
            (cm/"CMakeCache.txt").write_text("".join(f"{k}:INTERNAL={v}\n" for k,v in rows.items()))
            meta=cm/"CMakeFiles/3.30.2/CMakeCXXCompiler.cmake"
            meta.parent.mkdir(parents=True)
            meta.write_bytes(body.read_bytes())
            derived=cm/"generated/nw08-authoring-runtime"
            derived.mkdir(parents=True)
            (derived/"package_player.h").write_bytes(b"stock")
        if reason=="preview_build":
            (work/"preview/nodewerk-studio-preview.exe").write_bytes(b"stock-preview-fixture")
        if reason=="enumerator_build" and args[0]==tools["CMAKE_LINKER"]:
            (work/"warp-enumerator.exe").write_bytes(b"stock-enumerator-fixture")
    monkeypatch.setattr(f,"_run",command)
    _,_,facts=f.build_stock(sdk,"a"*40,work,runtime,enum,tools["NW_DXC_EXECUTABLE"])
    assert [a[0][0] for a in calls]==[tools["CMAKE_COMMAND"]]*3+[
        tools["CMAKE_CXX_COMPILER"],tools["CMAKE_LINKER"]]
    assert "/c" in calls[-2][0] and "/link" not in calls[-2][0]
    assert calls[-1][0][-1]=="dxgi.lib"
    assert facts["proof_sources"][f.PROBE_PATHS[2]]==f.file_sha(enum)
    assert facts["compiler_metadata_schema"]=="generated-msvc-v1"
