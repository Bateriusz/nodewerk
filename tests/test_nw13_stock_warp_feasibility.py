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
SOURCES={k:"4"*64 for k in f.PROBE_PATHS}
VOL=r"\\?\Volume{12345678-9abc-4def-8abc-123456789abc}"+"\\"
VETTED=VOL+"known.exe"
def _pinned_recipe_bytes(revision, blob, size, digest):
    import hashlib
    import subprocess
    path=f.TOOLCHAIN_SOURCE
    def git(*args):
        return subprocess.check_output(["git",*args],cwd=HERE.parent)
    expected=f"100644 blob {blob}\t{path}\0".encode("ascii")
    if git("ls-tree","-z",revision,"--",path)!=expected:
        raise ValueError("wrong pinned test recipe Git entry")
    raw=git("cat-file","blob",blob)
    if (len(raw)!=size or hashlib.sha256(raw).hexdigest()!=digest or
            b"\r" in raw or b"\0" in raw or raw.startswith(b"\xef\xbb\xbf")):
        raise ValueError("wrong pinned test recipe literal bytes")
    raw.decode("utf-8")
    return raw


def recipe_bytes():
    # R6 is historical; never use HEAD or the monkeypatched delivery base.
    return _pinned_recipe_bytes(
        "c6d9020c04bb3f3d7eb95c4f8557652ae379adda",
        "415c9c97880e8ad715c62822176ae4056f521547",310,
        "943804d43707864a0a91dcab029196bfbb04664da9a83f6b5b24f8d01086a14a")


def nw51_recipe_bytes():
    # Independently pinned real NW-51 bytes: negative evidence only.
    return _pinned_recipe_bytes(
        "37b2c5807b98b9365ff9538bf2cb7f84c4acbcf8",
        "8d769ce71126b88b447548ed809f0417fbc978d6",1014,
        "248463c373c7d98524bd2658e1bea5d6926eb5d3ff2d184664b061d9475d5bdd")
REUSE={"joint_zip":"e"*64,"joint_ordinary_zip":"2"*64,"joint_receipt":"3"*64,
       "source_closure":{"files":158,"sha256":"4"*64},"reader_bytes":88,"reader_sha":"1"*64}


def positive():
    return deepcopy({"version":f.VERSION,"role":f.ROLE,"identity":ID,"fixture":f.FIXTURE,
            "expected_extent":[f.WIDTH,f.HEIGHT],"budget":f.TOTAL_BYTES,
            "outcome":"observed","inputs":INPUT,"reuse":REUSE,
            "selector":{"bytes":42,"sha":"0"*64,"tools":f.BUILD_TOOLS,"recipe":f.RECIPE},"proof_sources":SOURCES,
            "namespace_preflight":{"status":"passed","facts":f.NAMESPACE_FACTS},
            "job_preflight":{"status":"passed","facts":f.PREFLIGHT_FACTS,"python_sha":"8"*64},"powershell":"5.1","enumeration":ENUM,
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
    assert f.verify(f.from_job_log(b"section start\r\n"+log(sample)),ID,INPUT,REUSE,SOURCES)=={
        "result":"stock_v1_warp_feasibility_only","preview_sha":"1"*64,
        "reads":f.TICKS,"read_bytes":66355200}


@pytest.mark.parametrize("mutate",[
    lambda d:d["identity"].update(attempt="2"),
    lambda d:d["identity"].update(source="9"*40),
    lambda d:d["inputs"].update(sample_zip="9"*64),
    lambda d:d["inputs"].update(package="9"*64),
    lambda d:d["reuse"].update(joint_receipt="0"*64),
    lambda d:d["reuse"].update(reader_sha="0"*64),
    lambda d:d["job_preflight"]["facts"].update(forced_active_zero=False),
    lambda d:d.update(version=1),
    lambda d:d["proof_sources"].update({f.PROBE_PATHS[2]:"0"*64}),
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
        f.verify(f.from_job_log(log(d)),ID,INPUT,REUSE,SOURCES)


@pytest.mark.parametrize("raw",[
    b"No checkpoint.", log(positive())+log(positive()),
    b"echo "+log(positive()),
    b"NW144_STOCK_R6_PROBE={\"a\":1,\"a\":2}\n",
    b"NW144_STOCK_R6_PROBE="+b"x"*12289+b"\n", b"NW144_STOCK_V1_PROBE={}",
])
def test_missing_duplicate_unbounded_and_unsourced_prefix_are_not_a_proof(raw):
    with pytest.raises(ValueError):
        f.from_job_log(raw)


@pytest.mark.parametrize("stage,code",[
    ("selection","not_stock_visible"),
    ("startup","stock_dxgi_enumeration_failed"),
    ("startup","stock_no_fl12_device"),
    ("startup","stock_init_ambiguous"),
])
def test_native_adapter_failure_remains_separate_from_successful_ordinary_job(stage,code):
    d=positive()
    for k in ("selector","powershell","enumeration","capture"):
        d.pop(k)
    d.update(outcome="blocked",phase="after",failure={"stage":stage,"code":code})
    with pytest.raises(f.Failure,match=stage+"/"+code):
        f.verify(f.from_job_log(log(d)),ID,INPUT,REUSE,SOURCES)


def test_stock_exit21_allowlist_matches_the_unmodified_preview_overlay(tmp_path):
    import re
    from nw08_authoring_runtime_overlay import generate
    sdk=HERE.parent
    out=tmp_path/"overlay"
    generate(sdk,out)
    cpp=(out/"package_player.cpp").read_text(encoding="utf-8")
    preview=(sdk/"src/studio/nw_studio_preview_host.cpp").read_text(encoding="utf-8")
    sites=re.findall(r'Fail\(ExitCode::AdapterEnumerationFailed, "device",\s*'
                     r'"([^"]+)", "adapter", "([^"]+)",\s*"[^"]+", "adapter",\s*"([^"]+)"\);',cpp)
    assert len(sites)==2
    literal={f"{code}: {expected} ({detail})".encode() for code,expected,detail in sites}
    assert literal==set(f.STOCK_EXIT21_DIAGNOSTICS)
    assert 'std::fprintf(stderr, "%s: %s (%s)\\n", diagnostic.code.c_str(),' in preview
    assert 'std::printf("{\\"event\\":\\"init-failed\\",\\"exit_code\\":%d}\\n",' in preview
    assert 'return static_cast<int>(initialized);' in preview
    exit_codes=(sdk/"src/player/exit_codes.h").read_text(encoding="utf-8")
    assert re.search(r"AdapterEnumerationFailed\s*=\s*21\b",exit_codes)



def route():
    repo={"full_name":"Bateriusz/nodewerk"}
    ident={**ID,"effective_base":delivery._NW144_BASE,"event_base":delivery._NW144_BASE}
    raw={"repository":repo,"action":"synchronize","number":145,"before":delivery._NW144_BEFORE,
         "after":ident["source"],"pull_request":{"number":145,
         "head":{"sha":ident["source"],"ref":"nw144/canonical-static-chart","repo":repo},
         "base":{"sha":delivery._NW144_BASE,"ref":"main","repo":repo}}}
    plan={"event":"pull_request","delivery":"none","routing_error":None,"revision":ident["qualified_merge"],
          "base":delivery._NW144_BASE,"paths":list(delivery._NW144_PLAN_PATHS),
          "jobs":{"windows-release-samples":True},"release_samples":{f.FIXTURE:{},delivery.rs.JOINT_FIXTURE:{}}}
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
    assert not selected(sample,ident,{**raw,"before":delivery._NW144_R3})
    assert not selected(sample,ident,{**raw,"before":delivery._NW144_STAGE1})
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
                                "unreadable_event","source","materialize","syntax","raise","bad_receipt","cleanup","unsafe","observed"])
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
    fake=b'class Containment:\n def __init__(self,*a): self.unsafe=False\nPREFIX="NW144_STOCK_R6_PROBE="\n'
    fake+=b"def sha(raw): return '0'*64\n"
    helper_source={
        "syntax":b'def # bad import\n',
        "raise":fake+b"def produce(*a): raise RuntimeError('private path')\n",
        "bad_receipt":fake+b"def produce(*a): return {}\ndef wire(a): return b'invalid payload'\n",
        "unsafe":fake+b'def produce(*a): a[3].unsafe=True; return {"outcome":"blocked"}\ndef wire(a): return b"{}"\n',
    }.get(arm,fake+b"def produce(*a): return {}\ndef wire(a): return b'{}'\n")
    def optional(*ctx):
        touched.append("optional source")
        order.append("stock second")
        assert verified==[]
        if arm=="source":
            raise ValueError("private log detail")
        return {delivery._NW144_HELPER:helper_source,delivery._NW144_SELECTOR:b"// exact selector\n",
                delivery._NW144_CALLER:b"# exact caller\n"}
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
    import shutil,tempfile
    staging=tmp_path/"outside-mandatory"
    staging.mkdir()
    original_tmp=delivery.tempfile.mkdtemp
    def mkdir(*a,**kw):
        if str(kw.get("prefix","")).startswith("nw144-stock-r6-"):
            kw["dir"]=staging
        return original_tmp(*a,**kw)
    monkeypatch.setattr(delivery.tempfile,"mkdtemp",mkdir)
    if arm=="cleanup":
        original=shutil.rmtree
        def fail_private(path,*args,**kwargs):
            if Path(path).name.startswith("nw144-stock-r6-"):
                raise OSError("private diagnostic cleanup")
            return original(path,*args,**kwargs)
        monkeypatch.setattr(shutil,"rmtree",fail_private)
    out=tmp_path/"output"
    checkout=tmp_path/"checkout"
    checkout.mkdir()
    delivery.run("build",plan,checkout,out,dxc)
    result=capsys.readouterr().out
    assert set(p.name for p in out.iterdir())=={joint+"-native.zip",*(n+"-fhd.zip" for n in ordinary)}
    assert (out/(joint+"-native.zip")).read_bytes()==b"independent joint envelope"
    assert sorted(verified)==sorted(ordinary)
    chosen=arm in {"source","materialize","syntax","raise","bad_receipt","cleanup","unsafe","observed"}
    assert bool(touched) is chosen
    assert order==(["joint first","stock second"] if chosen else ["joint first"])
    if not chosen:
        assert "NW144_STOCK_R6" not in result
    elif arm in {"source","materialize","syntax","raise","cleanup"}:
        assert "NW144_STOCK_R6_PROBE_COLLECTION_UNAVAILABLE" in result
        assert f.PREFIX not in result and "private" not in result
    else:
        with pytest.raises(ValueError):
            f.verify(f.from_job_log(result.encode()),ID,INPUT,REUSE,SOURCES)
    if arm in {"cleanup","unsafe"}:
        assert len(list(staging.iterdir()))==1
    else:
        assert list(staging.iterdir())==[]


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
if mode.startswith("exit21"):
    exit21_rows={
        "exit21-enum":b"adapter_enumeration_failed: enumerated (DXGI adapter enumeration failed)\n",
        "exit21-fl12":b"no_d3d12_adapter: D3D_FEATURE_LEVEL_12_0 (no hardware adapter supports D3D_FEATURE_LEVEL_12_0)\r\n",
        "exit21-none":b"",
        "exit21-unknown":b"no_d3d12_adapter: secret host path or different stock detail\n",
        "exit21-truncated":b"adapter_enumeration_failed: enumerated (DXGI adapter enumeration failed)",
        "exit21-extra":b"adapter_enumeration_failed: enumerated (DXGI adapter enumeration failed)\nextra\n",
        "exit21-wrong-status":b"adapter_enumeration_failed: enumerated (DXGI adapter enumeration failed)\n",
        "exit21-wrong-transcript":b"",
    }
    sys.stderr.buffer.write(exit21_rows[mode])
    sys.stderr.buffer.flush()
    emit({"event":"init-failed","exit_code":21})
    if mode=="exit21-wrong-transcript":
        emit({"event":"ready",**info})
    sys.exit(22 if mode=="exit21-wrong-status" else 21)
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
    ("exit21-enum","startup/stock_dxgi_enumeration_failed"),
    ("exit21-fl12","startup/stock_no_fl12_device"),
    ("exit21-none","startup/stock_init_ambiguous"),
    ("exit21-unknown","startup/stock_init_ambiguous"),
    ("exit21-truncated","startup/stock_init_ambiguous"),
    ("exit21-extra","startup/stock_init_ambiguous"),
    ("exit21-wrong-status","startup/protocol"),
    ("exit21-wrong-transcript","startup/protocol"),
])
def test_real_fake_subprocess_parser_and_retirement_not_windows_evidence(tmp_path,monkeypatch,mode,cause):
    exe=tmp_path/"reader"
    exe.write_text(FAKE)
    real_popen=f.sp.Popen
    class PortableControlOnly:
        def spawn(self,argv,directory,env,*,capture,application):
            proc=real_popen([sys.executable,*argv],cwd=directory,env=env,
                            stdin=f.sp.PIPE,stdout=f.sp.PIPE,stderr=f.sp.PIPE)
            def finish(*,force,readers=()):
                for reader in readers:
                    if reader is not None:
                        reader.cancel()
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
                for pipe in (proc.stdin,proc.stdout,proc.stderr):
                    pipe.close()
            proc.finish=finish
            return proc
    custody=PortableControlOnly()
    (tmp_path/"mode").write_text(mode)
    pkg=tmp_path/"fake.nwp"
    pkg.write_bytes(b"fixture for parser test")
    monkeypatch.setattr(f,"WIN_PACKAGE_SHA",f.file_sha(pkg))
    monkeypatch.setattr(f,"WIDTH",2)
    monkeypatch.setattr(f,"HEIGHT",1)
    monkeypatch.setattr(f,"TOTAL_BYTES",64)
    monkeypatch.setenv("NODEWERK_ADAPTER_LUID","00000001:00000002")
    # The independent selector already observed exactly one stock-visible
    # matching WARP LUID; its positive visibility is not native init success.
    selected=f.enumeration(ENUM)
    if cause:
        with pytest.raises(f.Failure,match=cause) as outcome:
            f.session(exe,pkg,tmp_path,selected,custody=custody,env={},application=lambda:VETTED)
        assert outcome.value.code!="not_stock_visible"
        assert "secret host" not in str(outcome.value)
    else:
        d=f.session(exe,pkg,tmp_path,A,custody=custody,env={},application=lambda:VETTED)
        assert [x["tick"] for x in d["reads"]]==list(f.TICKS)
        assert d["retirement"]["fence_retired"] is True
        assert list((tmp_path/"frames").iterdir())==[]
    assert f.os.environ["NODEWERK_ADAPTER_LUID"]=="00000001:00000002"

def windows_shape(tmp_path,monkeypatch):
    sdk=tmp_path/"sdk"
    sdk.mkdir()
    b=tmp_path/"runtime"
    b.mkdir()
    tools=tmp_path/"pinned"
    tools.mkdir()
    vals={k:tools/f.EXE_NAMES[f.CMAKE_NAMES[k]] for k in f.BUILD_TOOLS if k!="CMAKE_TOOLCHAIN_FILE"}
    vals["CMAKE_TOOLCHAIN_FILE"]=sdk/f.TOOLCHAIN_SOURCE
    vals["CMAKE_TOOLCHAIN_FILE"].parent.mkdir(parents=True)
    for k,path in vals.items():
        path.write_bytes(recipe_bytes() if k=="CMAKE_TOOLCHAIN_FILE" else k.encode())
    pins={k:f.file_sha(p) for k,p in vals.items() if k!="CMAKE_TOOLCHAIN_FILE"}
    monkeypatch.setattr(f,"BUILD_TOOLS",pins)
    cache_file=b/"CMakeCache.txt"
    cache={**f.ROOT_CONFIG,"CMAKE_MAKE_PROGRAM":vals["CMAKE_MAKE_PROGRAM"],
           "CMAKE_TOOLCHAIN_FILE":vals["CMAKE_TOOLCHAIN_FILE"],"NW_DXC_EXECUTABLE":vals["NW_DXC_EXECUTABLE"],
           "CMAKE_HOME_DIRECTORY":sdk,"CMAKE_CACHEFILE_DIR":b,
           "CMAKE_CACHE_MAJOR_VERSION":"3","CMAKE_CACHE_MINOR_VERSION":"30","CMAKE_CACHE_PATCH_VERSION":"2"}
    cache_file.write_text("".join(f"{k}:INTERNAL={v}\n" for k,v in cache.items()))
    body=b/"CMakeFiles/3.30.2/CMakeCXXCompiler.cmake"
    body.parent.mkdir(parents=True)
    body.write_text("".join(f'set({k} "{vals[k].as_posix()}")\n'
                           for k in ("CMAKE_CXX_COMPILER","CMAKE_LINKER"))
                    + 'set(CMAKE_CXX_COMPILER_ID "MSVC")\n')
    return sdk,b,vals,cache_file,body



def local_lease(monkeypatch,work):
    # Exercise the actual CMake metadata parser; the Windows API contract
    # receives separate controls below. This stub is never a producer fallback.
    from types import SimpleNamespace
    class Lease:
        owner=SimpleNamespace(directory=work)
        api=SimpleNamespace(equivalent=lambda a,b:a==b)

        def anchor(self,raw,stage,*,basename,pin=None):
            p=self.open(raw,stage)
            f.need(p.name==basename,stage,"path")
            value=f.file_sha(p)
            f.need(pin is None or value==pin,stage,"digest")
            return (None,str(p),p.stat().st_ino,stage),value

        def open(self,raw,stage):
            f.need(bool(raw),stage,"missing")
            p=Path(raw)
            f.need(p.is_absolute(),stage,"shape")
            f.need(p.is_file(),stage,"missing")
            return p.resolve(strict=True)

        def same(self,raw,stage,anchor):
            p=self.open(raw,stage)
            f.need(str(p)==anchor[1],stage,"path")

        def recheck(self,image,digest):
            p=Path(image[1])
            f.need(p.stat().st_ino==image[2],image[3],"identity")
            f.need(f.file_sha(p)==digest,image[3],"digest")
            return VETTED

    monkeypatch.setattr(f,"_win_env",lambda *args:{})
    return Lease()

def test_effective_generated_compiler_and_linker_need_not_be_in_cache(tmp_path,monkeypatch):
    sdk,b,vals,cache,body=windows_shape(tmp_path,monkeypatch)
    for k in ("CMAKE_CXX_COMPILER","CMAKE_LINKER"):
        assert k not in cache.read_text()
        assert k in body.read_text()
    actual,_,_=f.selector_tools(b,sdk,vals["NW_DXC_EXECUTABLE"],local_lease(monkeypatch,b),recipe_bytes())
    assert actual==vals
    assert actual["CMAKE_CXX_COMPILER"].is_absolute() and actual["CMAKE_LINKER"].is_absolute()


@pytest.mark.parametrize("arm,reason",[
    ("missing","runtime-generated/file/missing"),
    ("wrong_path","image/generated-compiler/missing"),("path_name","image/generated-compiler/shape"),
    ("cache_conflict","image/cache-compiler/path"),("foreign_tree","runtime-cache/home/mismatch"),
    ("stale_version","runtime-cache/version/mismatch"),("digest","image/generated-compiler/digest"),
    ("same_bytes_alias","image/generated-compiler/path"),("non_msvc","runtime-generated/compiler-id/mismatch"),
    ("launcher","runtime-cache/override/conflict"),("wrong_dxc","runtime-cache/dxc/conflict"),
    ("same_keys_with_different_metadata","runtime-generated/compiler/duplicate"),
    ("observed_link_conflict","image/observed-linker/path"),
    ("duplicate_version","runtime-cache/version/duplicate"),
    ("missing_linker","image/generated-linker/missing"),
])
def test_generated_cache_and_tool_mismatches_fail_closed(tmp_path,monkeypatch,arm,reason):
    sdk,b,vals,cache,body=windows_shape(tmp_path,monkeypatch)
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
        vals["CMAKE_CXX_COMPILER"].write_bytes(b"other compiler")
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
        alt.write_bytes(vals["CMAKE_LINKER"].read_bytes())
        body.write_text(body.read_text()+f'set(CMAKE_CXX_COMPILER_LINKER "{alt.as_posix()}")\n')
    if arm=="duplicate_version":
        cache.write_text(cache.read_text()+"CMAKE_CACHE_PATCH_VERSION:INTERNAL=2\n")
    if arm=="missing_linker":
        body.write_text("".join(l+"\n" for l in body.read_text().splitlines() if not l.startswith("set(CMAKE_LINKER")))
    with pytest.raises(f.Failure,match="toolchain/"+reason+"$"):
        f.selector_tools(b,sdk,dxc,local_lease(monkeypatch,b),recipe_bytes())


SYNTHETIC_PROOF_HELPER=b"""from pathlib import Path
PREFIX="NW144_STOCK_R6_PROBE="
class Containment:
    def __init__(self, path): self.unsafe=False
def sha(raw):
    return "a"*64
def produce(ident, work, selector, custody, prepare, tools_for, hashes):
    assert Path(__file__) == work / "nw144_stock_warp.py"
    assert selector == work / "nw144_stock_warp_adapter.cpp"
    assert selector.read_bytes() == b"// stock selector LF\\n"
    assert b"\\r" not in Path(__file__).read_bytes()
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
    stage1=git(repo,"rev-parse","HEAD")
    git(repo,"switch","--detach",old_base)
    (repo/"main-only").write_bytes(b"independent joint fixture\n")
    if lf_attribute:
        (repo/".gitattributes").write_bytes((delivery._NW144_CALLER+" text eol=lf\n").encode())
    git(repo,"add",".")
    git(repo,"commit","-qm","current synthetic main")
    base=git(repo,"rev-parse","HEAD")
    git(repo,"switch","--detach",stage1)
    git(repo,"merge","--no-ff","--no-commit",base)
    monkeypatch.setattr(delivery,"_NW144_STAGE1",stage1)
    monkeypatch.setattr(delivery,"_NW144_BASE",base)
    monkeypatch.setattr(delivery,"_NW144_STAGE1_BASE",old_base)
    data={name:(name+"\nsecond line\nthird line\n").encode() for name in delivery._NW144_TRANSITION}
    data[delivery._NW144_HELPER]=SYNTHETIC_PROOF_HELPER
    data[delivery._NW144_SELECTOR]=b"// stock selector LF\n"
    for name,payload in data.items():
        target=repo/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(payload if name==delivery._NW144_SELECTOR else payload+b"# old\n")
    git(repo,"add",".")
    git(repo,"commit","-qm","synthetic initial stock probe with exact base merge")
    monkeypatch.setattr(delivery,"_NW144_R3",git(repo,"rev-parse","HEAD"))
    for name in delivery._NW144_SUCCESSOR_PATHS:
        (repo/name).write_bytes(data[name]+b"# R4\n")
    git(repo,"commit","-qam","single synthetic R4 successor")
    monkeypatch.setattr(delivery,"_NW144_R4",git(repo,"rev-parse","HEAD"))
    for name in delivery._NW144_SUCCESSOR_PATHS:
        (repo/name).write_bytes(data[name]+b"# R5\n")
    git(repo,"commit","-qam","single synthetic R5 successor")
    monkeypatch.setattr(delivery,"_NW144_BEFORE",git(repo,"rev-parse","HEAD"))
    for name in delivery._NW144_SUCCESSOR_PATHS:
        (repo/name).write_bytes(data[name])
    git(repo,"commit","-qam","single synthetic R6 successor")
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
        delivery._nw144_stock_probe(plan,ident,runner,shipping,tmp_path/"output",work,tmp_path/"dxc.exe",{}, {})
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
    with pytest.raises(ValueError,match="unexpected stock proof successor changed paths"):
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


@pytest.mark.parametrize("arm",["good","wrong_selector_path","wrong_helper_path",
                                      "modified_selector","modified_helper","between_compile_link"])
def test_split_selector_is_absolute_private_and_binds_exact_files(tmp_path,monkeypatch,arm):
    _,_,tools,_,_=windows_shape(tmp_path,monkeypatch)
    work=tmp_path/"probe-build"
    work.mkdir()
    enum=work/Path(f.PROBE_PATHS[2]).name
    helper=work/Path(f.PROBE_PATHS[1]).name
    enum.write_bytes(b"exact selector")
    helper.write_bytes(b"exact Python")
    hashes={f.PROBE_PATHS[1]:f.file_sha(helper),f.PROBE_PATHS[2]:f.file_sha(enum)}
    calls=[]
    lease=local_lease(monkeypatch,work)
    images={k:lease.anchor(str(tools[k]),"toolchain/image/"+origin,basename=tools[k].name)[0]
            for k,origin in (("CMAKE_CXX_COMPILER","generated-compiler"),("CMAKE_LINKER","linker-anchor"))}
    if arm=="wrong_selector_path":
        enum=tmp_path/enum.name
        enum.write_bytes(b"exact selector")
    if arm=="wrong_helper_path":
        helper=tmp_path/helper.name
        helper.write_bytes(b"exact Python")
    if arm=="modified_selector":
        enum.write_bytes(b"wrong selector")
    if arm=="modified_helper":
        helper.write_bytes(b"wrong helper")
    monkeypatch.setattr(f,"__file__",str(helper))
    def command(custody,args,directory,env,stage,reason,limit,*,application):
        assert application()==VETTED
        assert directory==work and args[0].is_absolute()
        assert stage=="selector"
        calls.append((args,reason))
        if reason=="compile" and arm=="between_compile_link":
            enum.write_bytes(b"changed mid-build")
        if reason=="link":
            (work/"warp-enumerator.exe").write_bytes(b"expected fixed selector PE")
    monkeypatch.setattr(f,"run_tool",command)
    if arm!="good":
        with pytest.raises(f.Failure,match="reader/source_closure"):
            f._selector(None,work,enum,tools,{},hashes,lease,images)
        assert len(calls)==int(arm=="between_compile_link")
    else:
        assert f._selector(None,work,enum,tools,{},hashes,lease,images).read_bytes()==b"expected fixed selector PE"
        assert [x[0][0] for x in calls]==[tools["CMAKE_CXX_COMPILER"],tools["CMAKE_LINKER"]]
        assert "/c" in calls[0][0] and "/link" not in calls[0][0] and calls[1][0][-1]=="dxgi.lib"


@pytest.mark.parametrize("arm",["exact","missing","wrong-source","wrong-digest"])
def test_optional_verification_uses_bound_graph_without_portable_compiler_or_global_cache(tmp_path,monkeypatch,arm):
    slug=f.FIXTURE
    package=tmp_path/"stock.zip"
    graph=b"exact Git parent graph"
    target={"inputs":{"sample/"+slug+".nwgraph":{"blob":"2"*40,"name":slug+".nwgraph","role":"graph"}}}
    digest="sha256:v1:"+"5"*64
    film=delivery.nw20_composition.Composition(digest,48000,1920,1080,(),(),b"x",12000,12000,None)
    key=delivery._stock_graph_key(slug,target)
    bindings={
        "exact":(key,digest,film),"missing":None,"wrong-source":(("different",()),digest,film),
        "wrong-digest":(key,"sha256:v1:"+"7"*64,film),
    }
    def no_ambient(*a,**kw):
        pytest.fail("optional path fell through to graph/compiler resolution or ambient spawn")
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST",raising=False)
    monkeypatch.setattr(delivery,"composition",no_ambient)
    monkeypatch.setattr(delivery.nw03_compiler,"_native_nw02_digest",no_ambient)
    monkeypatch.setattr(delivery.subprocess,"Popen",no_ambient)
    monkeypatch.setattr(delivery,"gitbytes",lambda *a:graph)
    monkeypatch.setattr(delivery,"windows_imports",lambda *a:[])
    monkeypatch.setattr(delivery,"receipt",lambda *a:{})
    def describe(_,__,actual,image,report):
        assert actual is film and actual.digest==digest and image==b"EXE"
        return {}
    monkeypatch.setattr(delivery,"describe",describe)
    with zipfile.ZipFile(package,"w") as z:
        z.writestr(slug+".exe",b"EXE")
        z.writestr("OPEN.md",delivery.GUIDE.format(slug))
        z.writestr("composition.json",b"{}")
        z.writestr("receipt.json",b"{}")
        z.writestr("editable/"+slug+".nwgraph",graph)
    work=tmp_path/"validation"
    work.mkdir()
    if arm=="exact":
        assert delivery.verify_one(None,slug,target,{},package,work,{},bound_graph=bindings[arm])==(b"EXE",{},None)
    else:
        with pytest.raises(ValueError,match="ordinary graph identity"):
            delivery.verify_one(None,slug,target,{},package,work,{},bound_graph=bindings[arm])
        assert not (work/(slug+".exe")).exists()


@pytest.mark.parametrize("arm",["zero","lingering","forced","terminate_error","unreaped"])
def test_job_root_exit_never_substitutes_for_descendant_retirement(monkeypatch,arm):
    from types import SimpleNamespace
    actions=[]
    active=[0 if arm=="zero" else 2]
    class Api:
        def active(self,job):
            assert job==44
            actions.append(("query",active[0]))
            return active[0]
        def TerminateJobObject(self,job,code):
            assert (job,code)==(44,125)
            actions.append(("terminate",job))
            if arm!="unreaped":
                active[0]=0
            return arm!="terminate_error"
    api=Api()
    api.win=SimpleNamespace(WAIT_OBJECT_0=0,WAIT_TIMEOUT=258,WaitForSingleObject=lambda *a:0,
                           GetExitCodeProcess=lambda *a:0,CloseHandle=lambda h:actions.append(("close",h)))
    owner=SimpleNamespace(api=api,unsafe=False)
    monkeypatch.setattr(f,"DRAIN_SECONDS",0)
    proc=f.JobProcess(owner,33,44,(None,None,None))
    assert proc.wait(timeout=0)==0
    if arm in {"forced","zero"}:
        proc.finish(force=arm=="forced")
        assert not owner.unsafe
    else:
        with pytest.raises(f.Failure,match="containment/"+("terminate" if arm=="terminate_error" else "retire")):
            proc.finish()
        assert owner.unsafe==(arm in {"unreaped","terminate_error"})
    assert actions[-2:]==[("close",44),("close",33)]
    assert (("terminate",44) in actions)==(arm!="zero")
    if arm=="forced":
        assert ("query",0) in actions


@pytest.mark.parametrize("allow", [False,True])
def test_suspended_assignment_must_precede_resume_and_only_child_pipes_are_inherited(tmp_path,monkeypatch,allow):
    import os
    from types import SimpleNamespace
    actions=[]
    class Mock:
        msvcrt=SimpleNamespace(get_osfhandle=lambda fd:fd)
        win=SimpleNamespace(WaitForSingleObject=lambda *a:0,WAIT_OBJECT_0=0,WAIT_TIMEOUT=258,
                            GetExitCodeProcess=lambda *a:0,
                            TerminateProcess=lambda *a:actions.append("kill-suspended"),
                            CloseHandle=lambda h:actions.append(("close",h)))
        def new_job(self): return 44
        def suspended(self,argv,directory,env,inherit):
            assert len(set(inherit))==3 and all(os.get_inheritable(x) for x in inherit)
            assert argv[0]==VETTED and directory==tmp_path
            actions.append("suspended")
            return 33,55
        def assign(self,process,job):
            assert (process,job)==(33,44)
            actions.append("assign-and-check")
            return allow
        def ResumeThread(self,handle):
            assert handle==55
            actions.append("resume")
            return 1
        def active(self,job): return 0
    custody=f.Containment(tmp_path)
    monkeypatch.setattr(f,"WinApi",lambda:Mock())
    env={"TEMP":str(tmp_path),"TMP":str(tmp_path)}
    if allow:
        proc=custody.spawn([tmp_path/"literal.exe"],tmp_path,env,capture=True,application=lambda:VETTED)
        assert not any(os.get_inheritable(x.fileno()) for x in (proc.stdin,proc.stdout,proc.stderr))
        proc.finish()
        assert actions[:3]==["suspended","assign-and-check","resume"]
    else:
        with pytest.raises(f.Failure,match="containment/assignment"):
            custody.spawn([tmp_path/"literal.exe"],tmp_path,env,capture=True,application=lambda:VETTED)
        assert actions[:3]==["suspended","assign-and-check","kill-suspended"]
        assert "resume" not in actions
        assert not custody.unsafe


def test_unqualified_preflight_stops_before_selector_or_preview(tmp_path,monkeypatch):
    selector=tmp_path/"nw144_stock_warp_adapter.cpp"
    selector.write_bytes(b"selector source")
    raw=b"stock package"
    reader=b"previously verified reader"
    class NoWindowsClaim:
        unsafe=False
        def preflight(self,env,lease,namespace_ready):
            raise f.Failure("containment","assignment")
        def spawn(self,*a,**b):
            pytest.fail("executed native tool without verified Windows preflight")
    monkeypatch.setattr(f,"_win_env",lambda *a:{})
    monkeypatch.setattr(f,"namespace_share_control",lambda *a:None)
    from contextlib import nullcontext
    monkeypatch.setattr(f,"WIN_PACKAGE_SHA",f.sha(raw))
    monkeypatch.setattr(f,"ImageLease",lambda *a:nullcontext())
    def prepared():
        return raw,{"package":f.sha(raw)},reader,{"reader_sha":f.sha(reader),"reader_bytes":len(reader)}
    result=f.produce(ID,tmp_path,selector,NoWindowsClaim(),prepared,
                     lambda _:pytest.fail("looked up linker before containment"),SOURCES)
    assert result["outcome"]=="blocked"
    assert result["failure"]=={"stage":"containment","code":"assignment"}
    assert "capture" not in result and "selector" not in result


@pytest.mark.parametrize("drain",["term_fails","still_active","no_descendants"])
@pytest.mark.parametrize("stream_close",["raises","blocks"])
def test_failed_or_blocked_stream_cannot_skip_native_job_and_process_handles(tmp_path,monkeypatch,drain,stream_close):
    from types import SimpleNamespace
    import threading,time

    actions=[]
    released=threading.Event()
    entered=threading.Event()
    sibling=threading.Event()
    work=tmp_path/"protected-optional"
    work.mkdir()
    held=work/"held-sentinel"
    held.write_bytes(b"untouched")

    class Problem:
        def close(self):
            assert actions[-2:]==[("close",44),("close",33)]
            entered.set()
            if stream_close=="raises":
                raise OSError("private path must not enter the receipt")
            released.wait()

    class Sibling:
        def close(self):
            assert actions[-2:]==[("close",44),("close",33)]
            sibling.set()

    class Api:
        def active(self,job):
            return 0 if drain=="no_descendants" else 2
        def TerminateJobObject(self,job,code):
            actions.append(("terminate",job))
            return drain!="term_fails"
    api=Api()
    api.win=SimpleNamespace(WAIT_OBJECT_0=0,WAIT_TIMEOUT=258,WaitForSingleObject=lambda *a:0,
                           GetExitCodeProcess=lambda *a:0,CloseHandle=lambda h:actions.append(("close",h)))
    owner=SimpleNamespace(api=api,unsafe=False)
    monkeypatch.setattr(f,"DRAIN_SECONDS",0)
    monkeypatch.setattr(f,"STREAM_CLOSE_SECONDS",.1)
    proc=f.JobProcess(owner,33,44,(Problem(),Sibling(),None))
    expected={"term_fails":"terminate","still_active":"retire","no_descendants":"cleanup"}[drain]
    start=time.monotonic()
    try:
        with pytest.raises(f.Failure,match="^containment/"+expected+"$"):
            proc.finish(force=True)
        assert time.monotonic()-start<2.
        assert entered.wait(.2) and sibling.wait(.2)
        assert owner.unsafe
        assert held.read_bytes()==b"untouched"
        assert proc.job is None and proc.handle is None
        before=actions.copy()
        proc.finish(force=True)
        assert actions==before
    finally:
        released.set()


def test_job_close_error_cannot_skip_process_handle_or_admit_cleanup(monkeypatch):
    from types import SimpleNamespace
    calls=[]
    def close(handle):
        calls.append(handle)
        if handle==44:
            raise OSError("private native close error")
    api=SimpleNamespace(active=lambda job:0,
        win=SimpleNamespace(WAIT_OBJECT_0=0,WAIT_TIMEOUT=258,WaitForSingleObject=lambda *a:0,
                            GetExitCodeProcess=lambda *a:0,CloseHandle=close))
    owner=SimpleNamespace(api=api,unsafe=False)
    with pytest.raises(f.Failure,match="^containment/cleanup$"):
        f.JobProcess(owner,33,44,(None,None,None)).finish()
    assert calls==[44,33] and owner.unsafe


def test_cancellation_releases_saturated_reader_queue_without_unbounded_put():
    import time
    class Saturating:
        def readline(self,limit):
            return b"stock line\n"
    pipe=f.PipeReader(Saturating(),1024)
    until=time.monotonic()+1.
    while not pipe.q.full() and time.monotonic()<until:
        time.sleep(.005)
    try:
        assert pipe.q.full()
        pipe.cancel()
        pipe.worker.join(timeout=.5)
        assert not pipe.worker.is_alive()
    finally:
        pipe.cancel()


@pytest.mark.parametrize("arm,reason",[
    ("alias",None),("foreign-same-bytes","path"),("foreign-hardlink","path"),
    ("case-sensitive-hardlink","path"),("different-id","identity"),("other-volume","volume"),
    ("ancestor-reparse","reparse"),("file-reparse","reparse"),
    ("missing","missing"),("cache-empty","missing"),("relative","shape"),
    ("unc","shape"),("alternate-data","shape"),("non-regular","not_regular"),
    ("object-change","identity"),("changed-bytes","digest"),("close-exception","close"),
])
def test_opened_windows_linker_equivalence_and_custody_is_not_path_or_digest_alone(arm,reason):
    import ntpath
    from types import SimpleNamespace
    owner=SimpleNamespace(unsafe=False)
    canonical=r"C:\MSVC Tooling\bin\link.exe"
    alias=r"c:\MSVCTO~1\BIN\LINK.EXE"  # Model OS result; not historical or real Windows evidence.
    foreign=r"C:\Foreign\link.exe"
    pinned="1"*64
    paths=[]
    handles={}
    closed=[]
    class OpenKernel:
        equivalent=f.ImageApi.equivalent
        def local(self,root): return root.lower()=="c:\\"
        def verify_ntfs(self,h,stage): return None
        def open(self,path,directory,stage):
            paths.append(path)
            if path.endswith("LINK.EXE") and arm=="missing":
                raise f.Failure(stage,"missing")
            h=len(paths)
            handles[h]=(path,directory)
            return h
        def close(self,h):
            closed.append(h)
            if arm=="close-exception" and h==2:
                raise OSError("private close data")
            return True
        def attributes(self,h,stage):
            path,directory=handles[h]
            if ((arm=="ancestor-reparse" and path.lower().endswith("msvcto~1"))
                    or (arm=="file-reparse" and path.endswith("LINK.EXE"))):
                return 0x400 | (0x10 if directory else 0)
            if arm=="non-regular" and path.endswith("LINK.EXE"):
                return 0x10
            return 0x10 if directory else 0

        def final(self,h,stage,*,volume=False):
            original=handles[h][0]
            suffix=original[len(VOL):] if original.startswith(VOL) else ""
            suffix=suffix.replace("MSVCTO~1","MSVC Tooling").replace("BIN","bin")
            if arm!="case-sensitive-hardlink":
                suffix=suffix.replace("LINK.EXE","link.exe")
            return (VOL if volume else "C:\\")+suffix
        def identity(self,h,stage):
            raw=handles[h][0]
            if (arm=="different-id" and raw.endswith("LINK.EXE")) or (arm=="object-change" and ran):
                return (3,b"y"*16)
            if arm=="other-volume" and raw.endswith("LINK.EXE"):
                return (4,b"x"*16)
            return (3,b"x"*16)
        def digest(self,h,stage):
            assert handles[h][0]==VOL+canonical[3:]
            return ("2"*64) if arm=="changed-bytes" and ran else pinned
    ran=[]
    raw={"foreign-same-bytes":foreign,"foreign-hardlink":foreign,"cache-empty":"",
         "relative":"link.exe","unc":r"\\server\tools\link.exe",
         "alternate-data":canonical+":different"}.get(arm,alias)
    def trial():
        with f.ImageLease(owner,OpenKernel()) as lease:
            trusted,_=lease.anchor(canonical,"toolchain/image/linker-anchor",basename="link.exe",pin=pinned)
            lease.same(raw,"toolchain/image/cache-linker" if arm=="cache-empty" else
                       "toolchain/image/generated-linker",trusted)
            lease.recheck(trusted,pinned)
            # Fake the CreateProcess edge: all validated image AND ancestor
            # handles are still open, and no raw alias is executable authority.
            assert len(paths)>=12 and closed==[]
            assert trusted[1]==canonical and ntpath.basename(trusted[1])=="link.exe"
            assert trusted[5]==VOL+canonical[3:] and lease.recheck(trusted,pinned)==trusted[5]
            ran.append(trusted[1])
            lease.recheck(trusted,pinned)
    if reason is None:
        trial()
    else:
        with pytest.raises(f.Failure,match="/"+reason+"$"):
            trial()
    assert sorted(closed)==sorted(handles)
    assert bool(ran)==(arm in {"alias","object-change","changed-bytes","close-exception"})
    assert owner.unsafe==(arm=="close-exception")


@pytest.mark.parametrize("arm,stage,reason",[
    ("required_missing","generated-linker","missing"),("required_foreign","generated-linker","path"),
    ("cache_empty","cache-linker","missing"),("cache_foreign","cache-linker","path"),
    ("observed_foreign","observed-linker","path"),("observed_empty",None,None),
    ("optional_absent",None,None),
])
def test_each_cmake_linker_row_is_checked_in_its_own_scope(tmp_path,monkeypatch,arm,stage,reason):
    sdk,b,vals,cache,body=windows_shape(tmp_path,monkeypatch)
    alt=tmp_path/"link.exe"
    alt.write_bytes(vals["CMAKE_LINKER"].read_bytes())
    literal=vals["CMAKE_LINKER"].as_posix()
    if arm.startswith("required"):
        body.write_text(body.read_text().replace(literal, "" if arm.endswith("missing") else alt.as_posix()))
    if arm.startswith("cache"):
        cache.write_text(cache.read_text()+"CMAKE_LINKER:FILEPATH="+("" if arm.endswith("empty") else alt.as_posix())+"\n")
    if arm.startswith("observed"):
        body.write_text(body.read_text()+'set(CMAKE_CXX_COMPILER_LINKER "'+
                        ("" if arm.endswith("empty") else alt.as_posix())+'")\n')
    def tools():
        return f.selector_tools(b,sdk,vals["NW_DXC_EXECUTABLE"],local_lease(monkeypatch,b),recipe_bytes())
    if reason:
        with pytest.raises(f.Failure,match="toolchain/image/"+stage+"/"+reason+"$"):
            tools()
    else:
        result,_,_=tools()
        assert result==vals


@pytest.mark.parametrize("arm",["invalid-input","input-error","namespace-error","preflight-error",
                                "descendant-error","linker-error"])
def test_probe_reads_and_binds_prior_evidence_then_keeps_preflight_if_linker_blocks(tmp_path,monkeypatch,arm):
    from contextlib import nullcontext
    raw,image=b"known package",b"known immutable reader"
    inputs={**INPUT,"package":f.sha(raw)}
    reuse={**REUSE,"reader_sha":f.sha(image),"reader_bytes":len(image)}
    monkeypatch.setattr(f,"WIN_PACKAGE_SHA",f.sha(raw))
    log_order=[]
    def snapshot():
        log_order.append("ordinary")
        if arm=="input-error":
            raise f.Failure("reader","ordinary_binding")
        return (b"foreign" if arm=="invalid-input" else raw),inputs,image,reuse
    preflight={"facts":f.PREFLIGHT_FACTS,"python_sha":"f"*64}
    class Owner:
        unsafe=False
        def preflight(self,env,lease,namespace_ready):
            log_order.append("job")
            assert env == {"SystemRoot":str(tmp_path)}
            assert (tmp_path/"stock-v1.nwp").read_bytes()==raw
            assert (tmp_path/"nodewerk-studio-preview.exe").read_bytes()==image
            if arm=="preflight-error":
                raise f.Failure("containment","assignment")
            namespace_ready()
            if arm=="descendant-error":
                raise f.Failure("containment","retire")
            return preflight
    def shell(custody,argv,work,env,stage,code,limit,*,application,output=False):
        assert stage=="environment" and code=="powershell_51_required" and output
        assert application()==VETTED
        log_order.append("ps51")
        return b"5.1\r\n"
    def tools(lease):
        log_order.append("linker")
        raise f.Failure("toolchain/image/cache-linker","path")
    monkeypatch.setattr(f,"_win_env",lambda *a:{"SystemRoot":str(tmp_path)})
    from types import SimpleNamespace
    mocked=SimpleNamespace(api=SimpleNamespace(system_directory=lambda:tmp_path/"System32"),
                           anchor=lambda *a,**k:("held", "pin"),
                           recheck=lambda *a:VETTED)
    monkeypatch.setattr(f,"ImageLease",lambda *a:nullcontext(mocked))
    def namespace(owner):
        log_order.append("directory")
        if arm=="namespace-error":
            raise f.Failure("namespace","delete_share")
    monkeypatch.setattr(f,"namespace_share_control",namespace)
    monkeypatch.setattr(f,"run_tool",shell)
    result=f.produce(ID,tmp_path,tmp_path/"unused.cpp",Owner(),snapshot,tools,SOURCES)
    expected={
        "invalid-input":(["ordinary"],"input","not_run"),
        "input-error":(["ordinary"],"input","not_run"),
        "namespace-error":(["ordinary","directory"],"namespace","not_run"),
        "preflight-error":(["ordinary","directory","job"],"preflight","blocked"),
        "descendant-error":(["ordinary","directory","job"],"preflight","blocked"),
        "linker-error":(["ordinary","directory","job","ps51","linker"],"after","passed"),
    }
    order,phase,status=expected[arm]
    assert log_order==order and result["phase"]==phase
    assert result["job_preflight"]["status"]==status
    with pytest.raises(f.Failure) as raised:
        f.verify(f.from_job_log(log(result)),ID,inputs,reuse,SOURCES)
    assert raised.value.job_preflight==result["job_preflight"]
    assert raised.value.namespace_preflight==result["namespace_preflight"]
    if arm in {"descendant-error","linker-error"}:
        assert result["namespace_preflight"]=={"status":"passed","facts":f.NAMESPACE_FACTS}
    if arm in {"namespace-error","preflight-error"}:
        assert result["namespace_preflight"]=={"status":"blocked","directory":arm=="preflight-error"}
    if status=="passed":
        assert result["job_preflight"]=={"status":"passed",**preflight}


@pytest.mark.parametrize("mutate",[
    lambda doc:doc.update(phase="input"),
    lambda doc:doc.update(phase="preflight"),
    lambda doc:doc.update(job_preflight={"status":"not_run"}),
    lambda doc:doc.update(job_preflight={"status":"blocked"}),
    lambda doc:doc["job_preflight"].pop("python_sha"),
    lambda doc:doc["job_preflight"].update(python_sha="foreign Python"),
    lambda doc:doc["job_preflight"]["facts"].update(active_zero=False),
    lambda doc:doc["failure"].update(stage="preflight/image/loaded-python"),
    lambda doc:doc["failure"].update(code="C:/host/private/link.exe"),
    lambda doc:doc["proof_sources"].update({f.PROBE_PATHS[0]:"e"*64}),
    lambda doc:doc["identity"].update(plan="e"*64),
    lambda doc:doc["identity"].update(attempt="2"),
    lambda doc:doc["identity"].update(run="89"),
    lambda doc:doc["reuse"].update(joint_zip="e"*63+"0"),
])
def test_later_block_cannot_fabricate_or_detach_earlier_preflight(mutate):
    d=positive()
    for k in ("selector","powershell","enumeration","capture"):
        d.pop(k)
    d.update(outcome="blocked",phase="after",failure={"stage":"toolchain/image/cache-linker","code":"path"})
    mutate(d)
    with pytest.raises(ValueError):
        f.verify(f.from_job_log(log(d)),ID,INPUT,REUSE,SOURCES)


@pytest.mark.parametrize("arm",["partial-fdopen","resume","wrong-assignment","creation"])
@pytest.mark.parametrize("close",["raises","blocks"])
def test_partial_spawn_keeps_kernel_backstop_independent_of_stream_closers(tmp_path,monkeypatch,arm,close):
    import os
    from threading import Event
    from types import SimpleNamespace
    actions=[]
    unblock=Event()
    done=Event()
    active=[1]
    original_fdopen=os.fdopen
    original_close=os.close
    failed_closer=[]
    class HeldStream:
        def __init__(self,wrapped): self.wrapped=wrapped
        def close(self):
            try:
                assert ("close",44) in actions
                assert arm=="creation" or ("close",33) in actions
                if close=="blocks":
                    unblock.wait(3)
                else:
                    raise OSError("private close data")
            finally:
                self.wrapped.close()
                done.set()
    acquired=[]
    def fdopen(fd,*a,**kw):
        if arm=="partial-fdopen" and acquired:
            raise OSError("private fdopen")
        result=original_fdopen(fd,*a,**kw)
        acquired.append(fd)
        return HeldStream(result) if len(acquired)==1 else result
    def close_unused(fd):
        # If no stream was transferred, simulate one leftover raw CRT owner.
        if arm in {"wrong-assignment","creation"} and ("close",44) in actions and not failed_closer:
            failed_closer.append(fd)
            try:
                assert arm=="creation" or ("close",33) in actions
                if close=="blocks":
                    unblock.wait(3)
                else:
                    raise OSError("private CRT close")
            finally:
                original_close(fd)
                done.set()
        else:
            original_close(fd)
    class Mock:
        msvcrt=SimpleNamespace(get_osfhandle=lambda fd:fd)
        win=SimpleNamespace(WAIT_OBJECT_0=0, WAIT_TIMEOUT=258,WaitForSingleObject=lambda *a:0,
                           GetExitCodeProcess=lambda *a:0,
                           TerminateProcess=lambda *a:actions.append("direct-kill"),
                           CloseHandle=lambda h:actions.append(("close",h)))
        def new_job(self): return 44
        def suspended(self,*a):
            if arm=="creation":
                raise OSError("never started")
            return 33,55
        def assign(self,*a): return arm!="wrong-assignment"
        def ResumeThread(self,*a):
            actions.append("resume")
            return 0
        def active(self,job):
            assert job==44
            return active[0]
        def TerminateJobObject(self,*a):
            actions.append("job-kill")
            active[0]=0
            return True
    monkeypatch.setattr(f,"WinApi",Mock)
    monkeypatch.setattr(f.os,"fdopen",fdopen)
    monkeypatch.setattr(f.os,"close",close_unused)
    monkeypatch.setattr(f,"STREAM_CLOSE_SECONDS",.025)
    owner=f.Containment(tmp_path)
    env={"TEMP":str(tmp_path),"TMP":str(tmp_path)}
    try:
        with pytest.raises(f.Failure,match="containment/cleanup"):
            owner.spawn([tmp_path/"host.exe"],tmp_path,env,capture=True,application=lambda:VETTED)
        assert owner.unsafe and actions.count(("close",44))==1
        if arm!="creation":
            assert actions.index(("close",44))<actions.index(("close",33))
            assert actions.count(("close",55))==1
        assert ("resume" in actions)==(arm=="resume")
        if close=="blocks":
            assert not done.is_set()
        with pytest.raises(f.Failure,match="containment/setup"):
            owner.spawn([tmp_path/"host.exe"],tmp_path,env,application=lambda:VETTED)
    finally:
        unblock.set()
        assert done.wait(timeout=1)


def test_shipping_recipe_separates_exact_raw_git_from_legitimate_template_crlf(tmp_path):
    import subprocess
    repo=tmp_path/"repo"
    repo.mkdir()
    def git(*args):
        return subprocess.check_output(["git","-C",str(repo),"-c","user.name=Nodewerk test",
          "-c","user.email=nodewerk-test@users.noreply.github.com",*args],stderr=subprocess.DEVNULL).decode().strip()
    git("init","-q")
    git("config","core.autocrlf","false")
    source=repo/f.TOOLCHAIN_SOURCE
    source.parent.mkdir(parents=True)
    raw=recipe_bytes()
    source.write_bytes(raw)
    git("add",f.TOOLCHAIN_SOURCE)
    git("commit","-qm","shipping recipe")
    shipping=git("rev-parse","HEAD")
    assert git("rev-parse","HEAD:"+f.TOOLCHAIN_SOURCE)==f.RECIPE["blob"]
    checkout=tmp_path/"template"
    git("clone","--no-checkout","-c","core.autocrlf=true",str(repo),str(checkout))
    subprocess.check_call(["git","-C",str(checkout),"checkout","--detach",shipping],stderr=subprocess.DEVNULL)
    template=(checkout/f.TOOLCHAIN_SOURCE).read_bytes()
    assert len(template)==317 and f.sha(template)=="7235f0713638d0e919c1a3e45a2023e46ab744d41c27bb0d5d4a7962c3b81b98"
    assert f.shipping_recipe(str(source),repo,raw)==source
    with pytest.raises(f.Failure,match="toolchain/recipe/path"):
        f.shipping_recipe(str(checkout/f.TOOLCHAIN_SOURCE),repo,raw)
    current=nw51_recipe_bytes()
    for wrong in (template,raw.replace(b"\n",b"\r\n",1),b"\xef\xbb\xbf"+raw,
                  raw[:-1]+b"!",raw+b" ",current):
        source.write_bytes(wrong)
        with pytest.raises(f.Failure,match="toolchain/recipe/literal"):
            f.shipping_recipe(str(source),repo,raw)
    with pytest.raises(f.Failure,match="toolchain/recipe/source"):
        f.shipping_recipe(str(source),repo,template)
    with pytest.raises(f.Failure,match="toolchain/recipe/source"):
        f.shipping_recipe(str(source),repo,current)


@pytest.mark.parametrize("arm",["actual","foreign-git","wrong-mode","absent"])
def test_recipe_git_gate_checks_all_three_exact_trees(tmp_path,monkeypatch,arm):
    import subprocess
    root=tmp_path/"repo"
    root.mkdir()
    def git(*args):
        return subprocess.check_output(["git","-C",str(root),"-c","user.name=Nodewerk test",
          "-c","user.email=nodewerk-test@users.noreply.github.com",*args],stderr=subprocess.DEVNULL).decode().strip()
    git("init","-q")
    git("config","core.autocrlf","false")
    p=root/f.TOOLCHAIN_SOURCE
    p.parent.mkdir(parents=True)
    raw=recipe_bytes()
    p.write_bytes(raw)
    git("add",".")
    git("commit","-qm","approved actual recipe")
    base=git("rev-parse","HEAD")
    monkeypatch.setattr(delivery,"_NW144_BASE",base)
    if arm=="foreign-git":
        p.write_bytes(raw.replace(b"msvc-ltcg",b"msvc-evil"))
        git("add",f.TOOLCHAIN_SOURCE)
    elif arm=="wrong-mode":
        git("update-index","--chmod=+x",f.TOOLCHAIN_SOURCE)
    elif arm=="absent":
        git("rm",f.TOOLCHAIN_SOURCE)
    git("commit","--allow-empty","-qm","tested checkout")
    tested=git("rev-parse","HEAD")
    args=(root,root,{"source":base,"qualified_merge":tested},f)
    if arm=="actual":
        assert delivery._nw144_shipping_recipe(*args)==raw
    else:
        with pytest.raises(f.Failure,match="toolchain/recipe/source"):
            delivery._nw144_shipping_recipe(*args)


def test_native_open_api_uses_share_participating_read_for_every_directory():
    api=object.__new__(f.ImageApi)
    seen=[]
    def opened(path,access,share,directory):
        seen.append((path,access,share,directory))
        return 42,0
    api._open=opened
    assert api.open(VOL+"directory",True,"preflight/image/loaded-python")==42
    assert api.open(VETTED,False,"preflight/image/loaded-python")==42
    assert api.competing_directory_open(VOL+"directory",0x10080)==(42,0)
    assert seen==[(VOL+"directory",0x81,1,True),(VETTED,0x80000000,1,False),
                  (VOL+"directory",0x10080,7,True)]


@pytest.mark.parametrize("arm,reason",[
    ("genuine",None),("acl-only","delete_share"),("delete-permitted","delete_share"),
    ("write-permitted","write_share"),("still-rejected-after","release"),("wrong-identity-after","release"),
])
def test_namespace_control_distinguishes_sharing_from_permissions_and_does_not_mutate_names(
        tmp_path,monkeypatch,arm,reason):
    from types import SimpleNamespace
    owner=SimpleNamespace(directory=tmp_path,unsafe=False)
    held=[False]
    calls=[]
    closed=[]
    access_mask=[0x10080,0x82]
    def competing(p,access):
        assert p==VOL+"private"
        calls.append((held[0],access))
        if held[0]:
            if arm=="acl-only":
                return None,5
            if (arm=="delete-permitted" and access==access_mask[0]
                    or arm=="write-permitted" and access==access_mask[1]):
                return 42,0
            return None,32
        if arm=="still-rejected-after":
            return None,32
        return 43+int(access==access_mask[1]),0
    class Lease:
        api=SimpleNamespace(competing_directory_open=competing,
              identity=lambda h,stage:99 if arm=="wrong-identity-after" else 7,
              attributes=lambda *a:0x10)
        def __enter__(self):
            held[0]=True
            return self
        def __exit__(self,*args):
            held[0]=False
        def _chain(self,path,stage,*,directory=False):
            assert held[0] and directory and Path(path)==tmp_path/"namespace-control"
            assert (Path(path)/"ordinary-marker").read_bytes()==b"owned nonempty control"
            return None,None,7,None,None,VOL+"private"
        def _check_chain(self,image):
            assert held[0] and len(calls)==2
        def _close(self,h,stage):
            closed.append(h)
    monkeypatch.setattr(f,"ImageLease",lambda *a:Lease())
    if reason:
        with pytest.raises(f.Failure,match="namespace/"+reason):
            f.namespace_share_control(owner)
    else:
        f.namespace_share_control(owner)
        assert calls==[(True,access_mask[0]),(True,access_mask[1]),
                       (False,access_mask[0]),(False,access_mask[1])]
        assert closed==[43,44]
    assert not held[0]
    assert list((tmp_path/"namespace-control").iterdir())==[tmp_path/"namespace-control/ordinary-marker"]


@pytest.mark.parametrize("app,reason",[
    (r"C:\Ordinary\stock.exe","volume"), (r"\\server\ordinary.exe","volume"),
    (VOL+"../stock.exe","shape"),(VOL+"stock.exe:other","shape"),
])
def test_no_unvetted_application_spelling_is_passed_to_kernel(tmp_path,monkeypatch,app,reason):
    from types import SimpleNamespace
    actions=[]
    class Mock:
        msvcrt=SimpleNamespace(get_osfhandle=lambda fd:fd)
        win=SimpleNamespace(CloseHandle=lambda h:actions.append(("close",h)))
        def new_job(self): return 44
        def suspended(self,*a):
            pytest.fail("unqualified application spelling reached CreateProcess")
    owner=f.Containment(tmp_path)
    monkeypatch.setattr(f,"WinApi",Mock)
    with pytest.raises(f.Failure,match="/"+reason+"$"):
        owner.spawn([tmp_path/"ordinary.exe"],tmp_path,{"TEMP":str(tmp_path),"TMP":str(tmp_path)},
                    application=lambda:app)
    assert actions==[("close",44)] and not owner.unsafe


@pytest.mark.parametrize("change",[
    lambda doc:doc.pop("namespace_preflight"),
    lambda doc:doc.update(namespace_preflight={"status":"not_run"}),
    lambda doc:doc["namespace_preflight"]["facts"].update(known_suspended_application_retired=False),
    lambda doc:doc["selector"]["recipe"].update(sha256="7235f0713638d0e919c1a3e45a2023e46ab744d41c27bb0d5d4a7962c3b81b98"),
])
def test_namespace_pass_and_literal_recipe_are_independently_required(change):
    d=positive()
    change(d)
    with pytest.raises(ValueError):
        f.verify(f.from_job_log(log(d)),ID,INPUT,REUSE,SOURCES)
