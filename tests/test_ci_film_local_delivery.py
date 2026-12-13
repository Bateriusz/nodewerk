"""Portable service and original-byte custody controls for the manual handoff only."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import json
import sys
from threading import Event
import time
from types import SimpleNamespace
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"tools"),str(ROOT/"tools/ci")]
import film_local_delivery as delivery
import film_local_receive as verify
import film_local as local
from test_film_local_device import ROW, PEER, inventory

CTX = dict(source="1"*40,tree="2"*40,repository=delivery.REPOSITORY,run="100",attempt="1")
IDENTITY = ("200","2")


def service_shape():
    def run(run_id,attempt,event,path):
        return dict(id=int(run_id),run_attempt=int(attempt),event=event,path=path,
                    repository=dict(full_name=CTX["repository"]),head_repository=dict(full_name=CTX["repository"]),
                    head_sha=CTX["source"],head_branch="main",status="completed",conclusion="success",
                    run_started_at="2026-01-03T00:00:00Z",updated_at="2026-01-03T00:03:00Z")
    current = run("100","1","workflow_dispatch",delivery.WORKFLOW)
    production = run(*IDENTITY,"push",delivery.DISTRIBUTION)
    success = dict(status="completed",conclusion="success")
    names = ["plan",*("demo-sample."+s+" / verify-and-publish" for s in local.SLUGS)]
    jobs = [dict(name=name,run_id=200,run_attempt=2,head_sha=CTX["source"],**success,
            steps=[dict(name=delivery.PUBLISHED if i else delivery.PLANNED,**success)]) for i,name in enumerate(names)]
    items = ["production-plan-200-2",
             *(f"demo-{delivery.production.artifact_key('sample.'+s)}-FHD-QHD-UHD-{CTX['source']}-attempt-2"
               for s in local.SLUGS)]
    artifacts = [dict(name=name,expired=False,id=i+1,size_in_bytes=16,digest="sha256:"+"c"*64,
                 workflow_run=dict(id=200,head_sha=CTX["source"]),created_at="2026-01-03T00:02:00Z")
                 for i,name in enumerate(items)]
    repo = {"/git/ref/heads/main":dict(object=dict(sha=CTX["source"])),
            "/git/commits/"+CTX["source"]:dict(sha=CTX["source"],tree=dict(sha=CTX["tree"])),
            "/actions/runs/100":current,"/actions/runs/200":production}
    return repo,jobs,artifacts


def authenticate(repo,jobs,artifacts):
    api = SimpleNamespace(get=repo.__getitem__,all_items=lambda url,key:jobs if key=="jobs" else artifacts)
    end = time.monotonic()+2
    delivery.recheck(api,CTX,IDENTITY,end)
    return delivery.selected_production(api,CTX,IDENTITY,end)


def test_one_exact_successful_main_attempt_and_four_publications():
    repo,jobs,artifacts = service_shape()
    assert [r["id"] for r in authenticate(repo,jobs,artifacts)] == [1,2,3,4,5]
    for mutation in (lambda r,j,a:r["/git/ref/heads/main"]["object"].update(sha="3"*40),
                     lambda r,j,a:r["/actions/runs/200"].update(run_attempt=3),
                     lambda r,j,a:r["/actions/runs/200"].update(event="workflow_dispatch"),
                     lambda r,j,a:r["/actions/runs/200"].update(conclusion="cancelled"),
                     lambda r,j,a:r["/actions/runs/200"]["head_repository"].update(full_name="foreign/repo"),
                     lambda r,j,a:j[0].update(run_attempt=1),
                     lambda r,j,a:j[-1]["steps"][0].update(conclusion="skipped"),
                     lambda r,j,a:j.pop(),
                     lambda r,j,a:a[0].update(expired=True),
                     lambda r,j,a:a[2].update(created_at="2025-01-01T00:00:00Z"),
                     lambda r,j,a:a[-1]["workflow_run"].update(id=100),
                     lambda r,j,a:a.append(a[-1]),
                     lambda r,j,a:a[-1].update(name="production-input-foreign")):
        case = deepcopy((repo,jobs,artifacts))
        mutation(*case)
        with pytest.raises(ValueError):
            authenticate(*case)


def test_verified_download_checks_bytes_before_any_extraction(tmp_path):
    raw = BytesIO()
    with zipfile.ZipFile(raw,"w") as archive:
        archive.writestr("a",b"hello")
    data = raw.getvalue()
    item = dict(name="fixture",id=17,sha256=local.shared.digest(data),bytes=len(data))
    api = SimpleNamespace(open=lambda _:BytesIO(data))
    for changes in (dict(sha256="0"*64),dict(bytes=len(data)+1)):
        with pytest.raises(ValueError,match="wrong service"):
            delivery.download(api,dict(item,**changes),tmp_path,time.monotonic()+1)
        assert not (tmp_path/"17").exists()
        (tmp_path/"17.zip").unlink()
    assert (delivery.download(api,item,tmp_path,time.monotonic()+1)/"a").read_bytes()==b"hello"


def test_api_secret_does_not_reach_plan_or_build_children(monkeypatch,tmp_path):
    import product_plan as pp
    import os
    import subprocess
    plan = dict(revision=CTX["source"],tree=CTX["tree"],id="b"*64,delivery="film-local",
                film_local=dict(production_run="200",production_attempt="2",targets=["sample."+s for s in local.SLUGS]))
    def child(*args):
        subprocess.run([sys.executable,"-I","-c","import os;assert not set(os.environ)&{'GH_TOKEN','GITHUB_TOKEN'}"],
                       check=True)
        return dict(index="e"*64, launcher="f"*64)
    monkeypatch.setattr(pp,"check",child)
    monkeypatch.setattr(delivery,"build",child)
    for k,v in dict(PLAN=json.dumps(plan),GITHUB_REPOSITORY=CTX["repository"],GITHUB_RUN_ID="100",
                    GITHUB_RUN_ATTEMPT="1",GITHUB_OUTPUT=str(tmp_path/"out"),GH_TOKEN="fake",
                    GITHUB_TOKEN="fake").items():
        monkeypatch.setenv(k,v)
    delivery.dispatch("build")
    assert "fake" not in (tmp_path/"out").read_text()
    monkeypatch.setenv("GH_TOKEN","synthetic")
    monkeypatch.setenv("GITHUB_TOKEN","synthetic")
    monkeypatch.setenv("GITHUB_SHA",CTX["source"])
    def stop_after_git(plan):
        child()
        raise RuntimeError("no API requests in portable control")
    monkeypatch.setattr(pp,"check",stop_after_git)
    with pytest.raises(RuntimeError, match="no API requests"):
        delivery.service.main(["--source",CTX["source"],"--profile","film-local"])


def test_owned_film_local_deadline_and_retirement_scratch(tmp_path, monkeypatch):
    # The second clock reading is later than the calculation of the allowance.
    clock = iter((1.0, 3.0, 95.0, 96.0)).__next__
    owner = delivery.native_owner(121.0, 360, clock=clock)
    assert (owner.work_end, owner.hard_end) == (101.0, 121.0)
    windows = []

    def run(name, args, *, window, emit, emit_stderr, **_):
        windows.append(window)
        emit(b"exact stdout\r\n")
        emit_stderr(b"separate stderr\r\n")
        return delivery.runner_budget.bounded_build.Result("succeeded", 0, None, (), True, True, b"")

    # The probe itself and retirement both use their original caps.
    monkeypatch.setattr(delivery.runner_budget.bounded_build, "run_command", run)
    result = delivery.setup_probe(owner, owner.family(), "golden", [tmp_path / "helper", "field-digest"],
                                  cwd=tmp_path, timeout=30)
    assert (windows[0].work_end, windows[0].effective_hard_end) == (101.0, 121.0)
    assert (result.stdout, result.stderr) == ("exact stdout\r\n", "separate stderr\r\n")
    with pytest.raises(ValueError, match="expired"):
        delivery.native_owner(121.0, 360, clock=iter((1.0, 101.0)).__next__)

    monkeypatch.setattr(delivery.tempfile, "tempdir", str(tmp_path))
    with pytest.raises(KeyboardInterrupt):
        with delivery.handoff_scratch(True) as retained:
            (retained / "first-fault").write_text("unconfirmed descendants")
            raise KeyboardInterrupt
    assert (retained / "first-fault").is_file()
    with delivery.handoff_scratch(True) as released:
        (released / "complete").touch()
    assert not released.exists()


def test_owned_film_local_fhd_reuses_the_build_only_after_retirement(tmp_path, monkeypatch):
    import release_sample_delivery
    candidate_input = tmp_path / "inputs"
    candidate_input.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    dxc = tmp_path / "dxc.exe"
    dxc.touch()
    ctx = dict(CTX, plan_id="a" * 64)
    selection = {"pr": "228", "source_ref": "refs/heads/topic"}
    candidate = dict(selection, role=delivery.service.LOCAL_PR_ROLE)
    original = {"context": ctx, "binding": {"production": candidate}, "seconds": 1}
    delivery.save(candidate_input / "inputs.json", original)
    monkeypatch.setattr(delivery, "INPUT", candidate_input)
    monkeypatch.setattr(delivery.shutil, "which", lambda _: str(dxc))
    monkeypatch.setattr(delivery.runner_budget, "hosted_build_slots", lambda: 3)
    monkeypatch.setattr(release_sample_delivery, "toolchain", lambda *_: {})
    targets = [{"kind": "sample", "slug": slug} for slug in local.SLUGS]
    monkeypatch.setattr(delivery, "candidate_targets", lambda _: targets)
    for name in ("stage_sources", "read_film", "verify_build_facts"):
        monkeypatch.setattr(delivery.production, name, lambda *_: None)
    monkeypatch.setattr(delivery, "demo_row", lambda out, slug, target: {"slug": slug})
    monkeypatch.setattr(delivery.production, "pe_imports", lambda _: ["kernel32.dll"])
    from ci import release_inputs
    monkeypatch.setattr(release_inputs, "configuration", lambda _: {"test": "same"})
    calls = []
    end = time.monotonic() + 120

    def run(name, args, *, cwd, env, family, window):
        index = len(calls)
        slug = local.SLUGS[index]
        assert name == f"film-local/FHD/{slug}" and cwd == ROOT
        assert env["NW_CI_CPU_SLOTS"] == env["CMAKE_BUILD_PARALLEL_LEVEL"] == "3"
        assert window.work_end == end - 20 and window.effective_hard_end == end
        assert args[1:3] == [str(ROOT / "tools/nodewerkc.py"), "export"]
        assert args[args.index("--film-build-dir") + 1] == str(scratch / "shared-film-build")
        assert args[args.index("--render-profile") + 1] == "1080p"
        calls.append(name)
        if index:
            # Even zero direct exit cannot advance to the next demo when the
            # actual command owner says its descendants are still live.
            fault = family.fail(name, "descendants-after-exit", "live descendant after exit zero")
            return delivery.runner_budget.bounded_build.Result("failed", 0, fault, (), False, True, b"")
        player = Path(args[4])
        player.write_bytes(b"PE fixture")
        exported = player.with_suffix(".export")
        exported.mkdir()
        (exported / "film.nwp").write_bytes(b"package fixture")
        (exported / "composition.json").write_text("{}")
        return delivery.runner_budget.bounded_build.Result("succeeded", 0, None, (), True, True, b"")

    monkeypatch.setattr(delivery.runner_budget.bounded_build, "run_command", run)
    with pytest.raises(delivery.runner_budget.BoundedCommandFailure, match="live descendant after exit zero"):
        delivery.build_candidate_films(ctx, selection, scratch, end)
    assert len(calls) == 2
    assert delivery.read(candidate_input / "inputs.json") == original
    assert not (candidate_input / "production" / local.SLUGS[2]).exists()


def test_owned_film_local_reader_starts_after_runtime_while_probe_is_live(tmp_path, monkeypatch):
    import common_reader_transfer
    import focused_native_setup
    import release_inputs
    names = ("cmake.exe", "ninja.exe", "clang-cl.exe", "lld-link.exe", "cl.exe", *focused_native_setup.DXC_FILES)
    for name in names:
        (tmp_path / name).write_bytes(name.encode())
    monkeypatch.setattr(delivery.shutil, "which", lambda name: str(tmp_path / name))
    monkeypatch.setattr(delivery.runner_budget, "hosted_build_slots", lambda: 5)
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    sdk = "10.0.26100.0"
    monkeypatch.setenv("WindowsSDKVersion", sdk)
    bootstrap = {"schema_version": "1", "source_commit": CTX["source"], "visual_studio": {"windows_sdk_version": sdk},
                 "tools": {key: {"executable": str(tmp_path / name)} for key, name in
                           (("CMake", "cmake.exe"), ("Ninja", "ninja.exe"), ("LLVM clang-cl/lld-link", "clang-cl.exe"),
                            ("DXC", "dxc.exe"))}}
    bootstrap["tools"]["LLVM clang-cl/lld-link"]["linker_executable"] = str(tmp_path / "lld-link.exe")
    delivery.save(tmp_path / "nw01-bootstrap-provenance.json", bootstrap)
    monkeypatch.setattr(release_inputs, "configuration", lambda _: {})
    monkeypatch.setattr(delivery, "verify_native_tools", lambda *_: {key: (None, value) for key, value in
                        (("NW_BUILD_PROFILE", "release"), ("NW_CI_FAST_BUILD", "OFF"), ("NW_ENABLE_DLSS", "OFF"),
                         ("NW_ACTIVE_TOOLCHAIN_ID", "msvc-ltcg"))})
    monkeypatch.setattr(focused_native_setup, "tracked_inputs", lambda _: [])
    monkeypatch.setattr(common_reader_transfer, "source_objects", lambda _: {})
    version = delivery.read(ROOT / "tools/nw01/tool-version-identities.json")["dxc"]["1.8.2407"]["reported_banner"]
    version += " (416fab6b5); dxil.dll: 1.8(101.8.2407.12)"
    calls = []
    probe_live, reader_started, runtime_exited = Event(), Event(), Event()

    def run(name, args, *, cwd, env, family, window, emit=None, emit_stderr=None):
        calls.append(name)
        assert all(isinstance(arg, str) for arg in args)
        if name == "film-local/setup/dxc-version":
            assert args == [str(tmp_path / "dxc.exe"), "--version"]
            assert 0 < window.work_end - time.monotonic() <= 20 and window.cleanup_reserve == 20
            emit_stderr((version + "\r\n").encode())
        elif name == "film-local/setup/golden":
            assert args == [str(tmp_path / "runtime/nw_graph_cli.exe"), "field-digest"]
            assert 0 < window.work_end - time.monotonic() <= 30 and window.cleanup_reserve == 20
            emit((ROOT / "fixtures/graphs/golden-field-digests.json").read_bytes())
            emit_stderr(b"test diagnostic is not structured stdout\r\n")
        elif name == "runtime-reader/runtime/build":
            assert args[-2:] == ["--parallel", "3"]
            output = tmp_path / "runtime"
            (output / "shaders/generated").mkdir(parents=True)
            (output / "nw_graph_cli.exe").touch()
            for header in focused_native_setup.RUNTIME_HEADERS:
                (output / "shaders/generated" / header).touch()
            runtime_exited.set()
        elif name == "runtime-reader/reader/configure":
            assert runtime_exited.is_set() and probe_live.wait(3)
            assert env["NW_CI_CPU_SLOTS"] == "3"
            assert "-DNW_STUDIO_RUNTIME_BUILD_DIR=" + str(tmp_path / "runtime") in args
            reader_started.set()
        elif name == "runtime-reader/reader/build":
            output = tmp_path / "studio/generated/nw08-authoring-runtime"
            output.mkdir(parents=True)
            (tmp_path / "studio" / local.device.READER).touch()
            for filename in ("package_player.cpp", "package_player.h"):
                (output / filename).touch()
        elif name == "probe/build":
            assert args[-2:] == ["--parallel", "2"]
            (tmp_path / "probe").mkdir()
            (tmp_path / "probe" / local.PROBE).touch()
            probe_live.set()
            assert reader_started.wait(3), "reader waited for the unrelated probe to retire"
        return delivery.runner_budget.bounded_build.Result("succeeded", 0, None, (), True, True, b"")

    monkeypatch.setattr(delivery.runner_budget.bounded_build, "run_command", run)
    start = time.monotonic()
    _, _, facts = delivery.build_tools(tmp_path, CTX["source"], start + 480)
    assert facts["slots"] == 5 and facts["tools"]["dxc_banner"] == version
    assert calls[0] == "film-local/setup/dxc-version" and calls[-1] == "film-local/setup/golden"


def test_choice_only_receiver_reopens_original_inventory_and_emits_no_private_identity(tmp_path,monkeypatch):
    root = tmp_path / "packet"
    (root/"tools").mkdir(parents=True)
    (root/"tools/launch-template.ps1.in").write_bytes((local.HERE/"launch-template.ps1.in").read_bytes())
    (root/"run-local.ps1").write_bytes(b"fixture")
    def probe(root,output,deadline,*args):
        start = time.perf_counter()*1000
        output.mkdir()
        (output/"stderr.bin").write_bytes(b"")
        doc = inventory(ROW,PEER)
        local.save(output/"stdout.bin",doc)
        end = time.perf_counter()*1000
        local.save(output/"launch.json",dict(argv=[local.PROBE,*args],pid=1,elapsed_ms=end-start,start_qpc_ms=start,
                   end_qpc_ms=end,returncode=0,timed_out=False,presentmon=None,presentmon_error=None,
                   stdout_sha256=local.sha(output/"stdout.bin"),stderr_sha256=local.sha(output/"stderr.bin")))
        return doc
    monkeypatch.setattr(local,"probe_call",probe)
    anchors = dict(archive="d"*64,index="e"*64)
    doc = dict(CTX,demos=[{"presentation_end":1}]*4)
    doc["files"] = local.files(root,local.INDEX,time.monotonic()+1)
    assert local.collect(root,doc,anchors,[None,None])==3
    folder = next(p for p in tmp_path.glob("private-result-*") if p.is_dir())
    record,public = verify.replay(root,doc,anchors,folder,time.monotonic()+5)
    assert public["outcome"]=="choice-required" and public["frames"]==0 and set(public)=={
            "schema","source","tree","profile","tier","outcome","arms","frames","maximum_anchor_error","films","reason"}
    for private in (record["nonce"],ROW["adapter_luid"],ROW["adapter_name"],str(tmp_path),anchors["index"]):
        assert private not in json.dumps(public)
    launch = folder/"inventory/launch.json"
    valid = local.read(launch)
    for changes in (dict(pid=False),dict(pid=0),dict(elapsed_ms=True),dict(start_qpc_ms=False),dict(end_qpc_ms=valid["start_qpc_ms"]+60001),
                    dict(start_qpc_ms=valid["end_qpc_ms"]+1),dict(elapsed_ms=valid["elapsed_ms"]+10),dict(end_qpc_ms=0)):
        local.save(launch,dict(valid,**changes))
        altered = dict(record, files=local.files(folder,local.RECEIPT,time.monotonic()+2))
        local.save(folder/local.RECEIPT,altered)
        with pytest.raises(ValueError,match="unverified probe"):
            verify.replay(root,doc,anchors,folder,time.monotonic()+2)
    local.save(launch,valid)
    record["capture"]["frames_submitted"] = 1
    local.save(folder/local.RECEIPT,record)
    with pytest.raises(ValueError,match="preflight-only"):
        verify.replay(root,doc,anchors,folder,time.monotonic()+1)


def test_source_pins_restore_exact_helper_subset_without_ambient_python(tmp_path):
    import subprocess
    for target,source in delivery.tracked().items():
        local.shared.copy_member(tmp_path,target,(ROOT/source).read_bytes())
    subprocess.run([sys.executable,"-I","-B","-c",
                 "import sys,importlib,pathlib;sys.path.insert(0,str(pathlib.Path.cwd()/'tools'));"
                 "import film_local as f;[importlib.import_module(n[:-3]) for n in f.shared.HELPERS]"],
                 cwd=tmp_path,check=True)


def test_release_linker_metadata_without_cache_and_exact_cross_platform_rules(tmp_path):
    binaries = {"CMAKE_CXX_COMPILER":"cl.exe","CMAKE_LINKER":"link.exe","CMAKE_MAKE_PROGRAM":"ninja.exe"}
    for name in (*binaries.values(),"other.exe"):
        (tmp_path/name).write_bytes(name.encode())
    release = {"tools":{k:local.sha(tmp_path/v) for k,v in binaries.items()}}
    metadata = tmp_path/"CMakeFiles/4/CMakeCXXCompiler.cmake"
    metadata.parent.mkdir(parents=True)
    metadata.write_text(f'set(CMAKE_CXX_COMPILER "{tmp_path}/cl.exe")\nset(CMAKE_LINKER "{tmp_path}/link.exe")\n')
    cache = tmp_path/"CMakeCache.txt"
    cache.write_text(f"CMAKE_MAKE_PROGRAM:FILEPATH={tmp_path}/ninja.exe\nCMAKE_BUILD_TYPE:STRING=Release\n"
                     "CMAKE_GENERATOR:INTERNAL=Ninja\n")
    delivery.verify_native_tools(tmp_path,release)
    pristine = cache.read_text()
    cache.write_text(pristine+f"CMAKE_LINKER:FILEPATH={tmp_path}/other.exe\n")
    with pytest.raises(ValueError,match="linker"):
        delivery.verify_native_tools(tmp_path,release)
    cache.write_text(pristine)
    metadata.write_text(metadata.read_text()+f'set(CMAKE_CXX_COMPILER_LINKER "{tmp_path}/other.exe")\n')
    with pytest.raises(ValueError,match="linker"):
        delivery.verify_native_tools(tmp_path,release)
    raw = (ROOT/"tools/nw01/tool-version-identities.json").read_bytes().replace(b"\r\n",b"\n")
    assert delivery.version_rule_hashes(ROOT)=={local.shared.digest(raw),local.shared.digest(raw.replace(b"\n",b"\r\n"))}


def test_reopen_complete_synthetic_observation_and_reject_resealed_retirement_swap(tmp_path,monkeypatch):
    """Real pipes and exits with synthetic process output, never a device test."""
    import subprocess
    from test_nw11_advanced_gpu import _host_observation
    from test_film_local_device import snapshot
    root = tmp_path/"verified"
    (root/"bin").mkdir(parents=True)
    (root/"bin"/local.device.READER).write_bytes(b"fixture")
    doc = dict(CTX,demos=[dict(clips=[dict(label="first",begin=0,end=10)],presentation_end=10,score_end=10,
                                    audio_version=2,score_sha256="b"*64)]*4)
    for arm in local.pixels.ARMS:
        path = root/"pair"/arm/"scene.nwp"
        path.parent.mkdir(parents=True)
        path.write_bytes(arm.encode())
    saved = _host_observation(ROW["device_id"])
    saved["nvidia_smi_xml"] = saved["nvidia_smi_xml"].replace("<uuid>","<product_name>RTX</product_name><uuid>")
    partial = dict(raw={k:saved[k] for k in local.gpu.IDENTITY_FIELDS},
                   errors=dict.fromkeys(local.gpu.OPERATING_FIELDS,"unavailable"))
    def telemetry(*args,checkpoint,**kwargs):
        checkpoint(partial)
        return partial
    monkeypatch.setattr(local.gpu,"observe_physical_identity",telemetry)
    child = subprocess.Popen
    def launch(argv,**kwargs):
        name = Path(argv[0]).name
        if name == local.PROBE:
            reply = inventory(ROW) if argv[1]==local.device.INVENTORY_FLAG else snapshot()
            code = "print("+repr(json.dumps(reply))+")"
        else:
            assert kwargs["env"]["NODEWERK_ADAPTER_LUID"]==ROW["adapter_luid"]
            code = "import sys;print('NODEWERK_SELECTED_ADAPTER_LUID="+ROW["adapter_luid"]+"',file=sys.stderr,flush=True)\n"
            if name == local.PLAYER:
                assert len(argv)==1
                code += """print('NW20_PRESENTED_CUE=cue:0 name:"first" tick:0',flush=True)
print('NW20_AUDIO_FORMAT=NWAS2 NW20_SCORE_SHA256='+'b'*64)
print('NW20_PLAYBACK=natural tick:10 visible_cues:1 coda:0 presentation_end_tick:10 closing_caption_presented:0')
print('NW20_LAST_CUE=0 AUDIO_UNDERRUNS=0 AUDIO_CLOCK_DISCONTINUITIES=0')"""
            else:
                assert name==local.device.READER
                package = Path(argv[2])
                key = dict(local.device.reader_identity(snapshot()),adapter_identity_queried=True,package_sha256=local.sha(package))
                stats = dict(key, width=160,height=90,session_renders=1,frames_rendered=1,fence_retired=True,
                             post_initialization_allocation_violation=False)
                code += f"""import json,struct,pathlib
def emit(**row): print(json.dumps(row),flush=True)
emit(event='ready',**{key!r})
assert input()=='render 540000'
out=pathlib.Path({argv[11]!r})
raw=bytearray(struct.pack('<4f',0,0,0,1)*14400)
for (x,y),rgb in zip({local.source.ANCHORS!r},{local.pixels.RGB[package.parent.name]!r}):
    struct.pack_into('<3f',raw,16*(y*160+x),*rgb)
(out/'tick_540000.rgba32f').write_bytes(raw)
(out/'stats.json').write_text(json.dumps({stats!r}))
emit(event='rendered',ok=True,tick=540000,capture=True,stats=True,exit_code=0)
assert input()=='quit'
emit(event='shutdown',ok=True,fence_retired=True,session_renders=1)"""
        kwargs["cwd"] = tmp_path
        return child([sys.executable,"-I","-c",code],**kwargs)
    monkeypatch.setattr(subprocess,"Popen",launch)
    monkeypatch.setattr(local,"verify",lambda *a:doc)
    anchors = dict(archive="d"*64,index="e"*64)
    assert local.collect(root,doc,anchors,[None,None])==0
    dest = next(path for path in tmp_path.glob("private-result-*") if path.is_dir())
    record, summary = verify.replay(root,doc,anchors,dest,time.monotonic()+5)
    assert summary["outcome"]=="complete" and summary["frames"]==2 and len(summary["films"])==4
    # A selected-arm failure can follow only a completed original stock arm.
    import shutil
    partial_dest = tmp_path/"partial"
    shutil.copytree(dest,partial_dest)
    for name in (*local.SLUGS,"final"):
        shutil.rmtree(partial_dest/name)
    incomplete = deepcopy(record)
    incomplete.update(status="incomplete",failure=dict(phase="gallery",error="fixture"),
                      phases=record["phases"][:2],films={},gallery=None)
    def reopen_partial():
        incomplete["files"] = local.files(partial_dest,local.RECEIPT,time.monotonic()+2)
        local.save(partial_dest/local.RECEIPT,incomplete)
        return verify.replay(root,doc,anchors,partial_dest,time.monotonic()+5)
    assert reopen_partial()[1]["frames"]==0
    stock = partial_dest/"stock"
    session = incomplete["capture"]["sessions"][0]
    old = session["package_sha256"]
    wrong = local.sha(root/"pair/selected/scene.nwp")
    for filename in ("events.json","stdout.jsonl","stats.json"):
        path = stock/filename
        path.write_bytes(path.read_bytes().replace(old.encode(),wrong.encode()))
    session["package_sha256"]=session["events"][0]["package_sha256"]=wrong
    session["stats_sha256"] = local.sha(stock/"stats.json")
    with pytest.raises(ValueError,match="unverified hardware events"):
        reopen_partial()
    # Same adapter, command, stdout and hashes cannot prove a fresh post-playback launch.
    def reject_probe_transplant():
        record["files"]=local.files(dest,local.RECEIPT,time.monotonic()+2)
        local.save(dest/local.RECEIPT,record)
        with pytest.raises(ValueError,match="probe outside its phase or out of sequence"):
            verify.replay(root,doc,anchors,dest,time.monotonic()+5)
    (dest/"final").rename(tmp_path/"original-final")
    shutil.copytree(dest/"luid",dest/"final")
    assert local.read(dest/"final/launch.json")["end_qpc_ms"] < record["phases"][-1]["start_qpc_ms"]
    reject_probe_transplant()
    shutil.rmtree(dest/"final")
    (tmp_path/"original-final").rename(dest/"final")
    # An index probe overlapping inventory is still inside the correct phase.
    index = dest/"index/launch.json"
    original = local.read(index)
    donor = local.read(dest/"inventory/launch.json")
    local.save(index,dict(original,**{k:donor[k] for k in ("elapsed_ms","start_qpc_ms","end_qpc_ms")}))
    reject_probe_transplant()
    local.save(index,original)
    stats = dest/"selected/stats.json"
    local.save(stats,dict(local.read(stats),fence_retired=False))
    record["capture"]["sessions"][1]["stats_sha256"] = local.sha(stats)
    record["files"]=local.files(dest,local.RECEIPT,time.monotonic()+2)
    local.save(dest/local.RECEIPT,record)
    with pytest.raises(ValueError,match="statistics"):
        verify.replay(root,doc,anchors,dest,time.monotonic()+5)



def test_candidate_fhd_receiver_binds_exact_sources_roles_and_all_four_films(tmp_path,monkeypatch):
    import release_sample_delivery
    ctx = dict(CTX,plan_id="a"*64)
    candidate = dict(role=delivery.service.LOCAL_PR_ROLE,pr="228",source_ref="refs/heads/topic",base="b"*40)
    targets = [dict(id="sample."+slug,kind="sample",shipping_role=delivery.production.FILM_ROLE,
                    variant_roles=["common"],inputs={"graph":dict(name="graph.nwgraph",blob="3"*40,role="graph")})
               for slug in local.SLUGS]
    cfg = {"fixture":"toolchain"}
    monkeypatch.setattr(delivery,"candidate_targets",lambda ctx:targets)
    monkeypatch.setattr(release_sample_delivery,"toolchain",lambda *a:cfg)
    seen = []
    def verify_sources(repo,target,folder):
        assert (folder/"source/graph.nwgraph").read_bytes()==target["id"].encode()
    def verify_facts(facts,*args):
        assert facts=={"fixture":True}
    def verify_film(target,folder,profile,row,**kwargs):
        assert profile==delivery.production.PROFILES[0] and row=={"fixture":True}
        seen.append(target["id"])
    monkeypatch.setattr(delivery.production,"verify_sources",verify_sources)
    monkeypatch.setattr(delivery.production,"verify_build_facts",verify_facts)
    monkeypatch.setattr(delivery.production,"verify_film",verify_film)
    monkeypatch.setattr(delivery,"demo_row",lambda dest,slug,target:{"target":target["id"]})
    for slug,target in zip(local.SLUGS,targets,strict=True):
        folder = tmp_path/slug
        (folder/"source").mkdir(parents=True)
        (folder/"source/graph.nwgraph").write_bytes(target["id"].encode())
        for name in delivery.ATTACHMENTS:
            if name==delivery.production.RECEIPT:
                continue
            path = folder/name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(name.encode())
        receipt = dict(delivery.candidate_receipt(ctx,candidate,target,cfg),
                       profiles={"FHD":{"fixture":True}},build_facts={"fixture":True},
                       files=delivery.production.inventory(folder))
        local.save(folder/delivery.production.RECEIPT,receipt)
    def reopen():
        seen.clear()
        return delivery.verify_candidate_films(ctx,candidate,tmp_path,time.monotonic()+10)
    assert reopen()=={"production":candidate,"demos":[{"target":t["id"]} for t in targets]}
    assert seen==[t["id"] for t in targets]
    path = tmp_path/local.SLUGS[0]/delivery.production.RECEIPT
    original = local.read(path)
    for changes in (dict(candidate=dict(candidate,base="c"*40)),dict(role=delivery.production.ROLE),
                    dict(source="f"*40),dict(profiles={"QHD":{}}),dict(attempt="2")):
        local.save(path,dict(original,**changes))
        with pytest.raises(ValueError):
            reopen()
    local.save(path,original)
    foreign = path.parent/"FHD/foreign.exe"
    foreign.write_bytes(b"foreign")
    local.save(path,dict(original,files=delivery.production.inventory(path.parent,excluded=(delivery.production.RECEIPT,))))
    with pytest.raises(ValueError,match="open or changed candidate film"):
        reopen()
