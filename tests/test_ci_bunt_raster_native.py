"""Portable checks of the finite native harness; these never prove drawing."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import time
import shutil

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))
import bunt_raster_native as native


def _function(text, marker):
    start = text.index(marker)
    opening = text.index("{", start)
    depth = 1
    index = opening + 1
    while depth:
        depth += (text[index] == "{") - (text[index] == "}")
        index += 1
    return text[start:index]


def test_actual_authoring_offline_wait_cli_admission_and_fence_control_flow(tmp_path):
    """Compile the emitted call site, original wait and observer with fake OS calls.

    This checks the actual CLI/config/return path, not native GPU behavior.
    """
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "tools"))
    import nw08_authoring_runtime_overlay as overlay
    original = {name: (root / "src/player" / name).read_bytes() for name in ("package_player.h", "package_player.cpp")}
    generated = tmp_path / "overlay"
    overlay.generate(root, generated)
    assert all((root / "src/player" / name).read_bytes() == raw for name, raw in original.items())
    assert all(b"offline_frame_wait_ms" not in raw for raw in original.values())
    text = (generated / "package_player.cpp").read_text()
    host = (root / "src/studio/nw_studio_preview_host.cpp").read_text()
    cli = host[host.index("struct Options {"):host.index("void AppendJsonEscaped(")]
    admission = _function(text, "if (config_.offline_frame_wait_ms == 0u")
    trace = _function(text, "struct StudioFenceTrace") + ";\n"
    # Conditional alternatives contain two opening braces for one compiled
    # branch; use the actual following declaration boundary, not raw braces.
    wait = text[text.index("ExitCode WaitForFenceValue("):text.index(
        '\n#if NW_STUDIO_NATIVE_OBSERVATION\n#include "studio/nw_studio_native_observation.h"')]
    observer = _function((root / "src/studio/nw_studio_native_observation.h").read_text(), "ExitCode ObserveStudioFenceWait(")
    start = text.rfind("        const ExitCode wait =", 0, text.index('ObserveStudioFenceWait("frame_wait"'))
    call = text[start:text.index("        if (wait != ExitCode::Success)", start)]
    # Only the two alternatives of the final synchronous frame wait use the override.
    assert text.count("state->fence_event, config_.offline_frame_wait_ms") == 2
    assert 'constexpr DWORD kFenceTimeoutMs = 5000u;' in original["package_player.cpp"].decode()
    program = tmp_path / "offline_wait.cpp"
    program.write_text(r'''#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#define NW08_AUTHORING_RUNTIME 1
#define NW_STUDIO_NATIVE_OBSERVATION 1
#include "package_player.h"
using nw::player::ExitCode;
using nw::player::PlayerConfig;
using HANDLE=void*;
using DWORD=std::uint32_t;
using HRESULT=std::int32_t;
using BOOL=int;
constexpr HRESULT S_OK=0;
constexpr DWORD WAIT_FAILED=0xffffffffu,WAIT_TIMEOUT=0x102u,WAIT_OBJECT_0=0u;
constexpr bool FAILED(HRESULT hr){return hr<0;}
struct LARGE_INTEGER {long long QuadPart=0;};
static unsigned waits=0,removals=0;
static DWORD completion_ms=6000,forced_wait=WAIT_OBJECT_0;
static bool block=false,clock_valid=true;
static DWORD last_timeout=0;
static int QueryPerformanceFrequency(LARGE_INTEGER* out){out->QuadPart=1000;return clock_valid;}
static int QueryPerformanceCounter(LARGE_INTEGER* out){static long long qpc=0;out->QuadPart=++qpc;return clock_valid;}
static DWORD GetLastError(){return 6;}
static DWORD WaitForSingleObject(HANDLE h,DWORD ms){
    assert(h);++waits;last_timeout=ms;
    if(block){std::puts("WAIT_ENTERED");std::fflush(stdout);(void)std::getchar();}
    return forced_wait!=WAIT_OBJECT_0?forced_wait:(ms>=completion_ms?WAIT_OBJECT_0:WAIT_TIMEOUT);
}
struct ID3D12Fence {
    std::uint64_t before=23,after=24;
    unsigned reads=0,events=0;
    HRESULT event_result=S_OK;
    std::uint64_t GetCompletedValue(){return reads++?after:before;}
    HRESULT SetEventOnCompletion(std::uint64_t target,HANDLE h){assert(target==24 && h);++events;return event_result;}
};
struct ID3D12Device {HRESULT reason=S_OK; HRESULT GetDeviceRemovedReason(){return reason;}};
static void ObserveStudioRemoval(ID3D12Device*,const char*,HRESULT,bool& reported){++removals;reported=true;}
''' + trace + wait + "\n" + observer + r'''
struct State {ID3D12Fence* fence;ID3D12Device* device;HANDLE fence_event;bool device_removal_observed=false;};
static ExitCode submit(const PlayerConfig& config_,State* state,std::uint64_t fence_value){
''' + call + r'''
    return wait;
}
template<class... Args> ExitCode Fail(ExitCode code,Args&&...){return code;}
static ExitCode admit(const PlayerConfig& config_){
''' + admission + r'''
    return ExitCode::Success;
}
''' + cli + r'''
int main(int argc,char** argv){
    if(argc>1 && std::strcmp(argv[1],"parse")==0){
        Options options;
        if(!ParseArgs(argc-1,argv+1,&options))return 2;
        std::printf("%u\n",options.offline_frame_wait_ms);return 0;
    }
    PlayerConfig config;
    assert(config.offline_frame_wait_ms==5000 && admit(config)==ExitCode::Success);
    int event=1; ID3D12Fence fence;ID3D12Device device;State state{&fence,&device,&event};
    auto run=[&](ExitCode expected){
        fence.reads=0;fence.events=0;const auto before=waits;
        assert(submit(config,&state,24)==expected);
        assert(waits-before==(fence.before==UINT64_MAX || FAILED(fence.event_result)?0u:1u));
    };
    if(argc>1){
        assert(std::strcmp(argv[1],"block")==0);block=true;
        config.headless=true;config.wait_for_gpu_each_frame=true;
        config.offline_frame_wait_ms=360000;config.observe_native_failure=true;
        run(ExitCode::Success);return 0;
    }
    run(ExitCode::ExecutionFenceTimeout);assert(last_timeout==5000);
    config.offline_frame_wait_ms=360000;
    assert(admit(config)==ExitCode::InvalidArguments);
    config.headless=true;assert(admit(config)==ExitCode::InvalidArguments);
    config.wait_for_gpu_each_frame=true;assert(admit(config)==ExitCode::Success);
    run(ExitCode::Success);assert(last_timeout==360000);
    config.observe_native_failure=true;run(ExitCode::Success);
    forced_wait=WAIT_TIMEOUT;run(ExitCode::ExecutionFenceTimeout);
    forced_wait=WAIT_FAILED;run(ExitCode::GpuSubmissionFailed);
    forced_wait=WAIT_OBJECT_0;fence.event_result=static_cast<HRESULT>(0x80070057u);run(ExitCode::GpuSubmissionFailed);
    fence.event_result=S_OK;fence.before=UINT64_MAX;run(ExitCode::DeviceRemoved);
    fence.before=23;fence.after=UINT64_MAX;device.reason=static_cast<HRESULT>(0x887A0005u);
    run(ExitCode::Success);assert(removals>=2); // Original call return stays unchanged.
    fence.after=24;device.reason=S_OK;clock_valid=false;run(ExitCode::Success);
    for(auto invalid:{0u,360001u,UINT32_MAX}){config.offline_frame_wait_ms=invalid;assert(admit(config)==ExitCode::InvalidArguments);}
    return 0;
}
''')
    cxx = shutil.which("c++") or shutil.which("clang++")
    assert cxx, "compiled offline wait control-flow test requires the configured C++ compiler"
    binary = tmp_path / ("offline_wait.exe" if sys.platform == "win32" else "offline_wait")
    built = subprocess.run([cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", str(generated),
                            "-I", str(root / "src"), "-I", str(root / "src/player"), str(program), "-o", str(binary)],
                           capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stdout + built.stderr
    run = subprocess.run([str(binary)], capture_output=True, text=True, timeout=10, check=True)
    assert "NW_NATIVE_FENCE_BEGIN=" in run.stderr and "exit:50" in run.stderr and "exit:51" in run.stderr
    base = [str(binary), "parse", "--package", "unit.nwp"]
    assert subprocess.run(base, capture_output=True, text=True, check=True).stdout == "0\n"
    capture = ["--session", "--capture-dir", "unit"]
    for value in ("1", "5000", "360000"):
        assert subprocess.run([*base, *capture, "--offline-frame-wait-ms", value], capture_output=True,
                              text=True, check=True).stdout == value + "\n"
    for suffix in (["--offline-frame-wait-ms", "6000"],
                   [*capture, "--visible", "--offline-frame-wait-ms", "6000"],
                   ["--session", "--offline-frame-wait-ms", "6000"],
                   *[[*capture, "--offline-frame-wait-ms", value] for value in
                     ("0", "-1", "+1", "1x", "360001", "4294967295", "18446744073709551616", "")],
                   [*capture, "--offline-frame-wait-ms", "6000", "--offline-frame-wait-ms", "6000"]):
        assert subprocess.run([*base, *suffix], capture_output=True, timeout=5).returncode == 2
    warp = [*capture, "--stats-json", "unit.json", "--allow-software-adapter", "--validation"]
    flag = "--software-adapter-only"
    assert subprocess.run([*base, *warp, flag], capture_output=True, timeout=5).returncode == 0
    for suffix in ([flag], [*warp, flag, "--visible"], [x for x in [*warp, flag] if x != "--validation"],
                   [x for x in [*warp, flag] if x != "--allow-software-adapter"]):
        assert subprocess.run([*base, *suffix], capture_output=True, timeout=5).returncode == 2
    # A real pipe observes the actual flushed pre-wait record while the exact
    # compiled observer is still inside its mocked OS wait (no return yet).
    log = tmp_path / "blocking.log"
    with log.open("wb") as errors:
        process = subprocess.Popen([str(binary), "block"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors)
        try:
            assert process.stdout.readline().rstrip(b"\r\n") == b"WAIT_ENTERED"
            evidence = log.read_bytes()
            assert b"NW_NATIVE_FENCE_BEGIN=" in evidence and b"NW_NATIVE_FENCE=" not in evidence
            assert len(evidence) <= native.wait_observation.MAX_LINE
            process.communicate(b"\n", timeout=5)
            assert process.returncode == 0
        finally:
            if process.poll() is None:process.kill();process.wait(timeout=5)
    assert b"NW_NATIVE_FENCE=" in log.read_bytes()


def test_native_toolchain_accepts_observed_pinned_dll_banner_only(tmp_path, monkeypatch):
    # This is the complete banner from the real pinned Windows distribution,
    # not a synthetic bare compiler version. Exercise the toolchain entry point.
    repo = Path(__file__).resolve().parents[1]
    revision = "1" * 40
    sdk = "10.0.26100.0"
    names = {"CMake": "cmake.exe", "Ninja": "ninja.exe", "DXC": "dxc.exe",
             "LLVM clang-cl/lld-link": "clang-cl.exe"}
    paths = {}
    for name in (*names.values(), "lld-link.exe", "dxcompiler.dll", "dxil.dll"):
        path = tmp_path / name
        path.write_bytes(("toolchain unit fixture: " + name).encode())
        paths[name] = path
    data = {"schema_version": "1", "source_commit": revision,
            "visual_studio": {"windows_sdk_version": sdk},
            "tools": {label: {"executable": str(paths[name])} for label, name in names.items()}}
    data["tools"]["LLVM clang-cl/lld-link"]["linker_executable"] = str(paths["lld-link.exe"])
    bootstrap = tmp_path / "bootstrap.json"
    bootstrap.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(native.shutil, "which", lambda name: str(paths[name]))
    monkeypatch.setenv("WindowsSDKVersion", sdk + "\\")
    banner = "dxcompiler.dll: 1.8 - 1.8.2407.7 (416fab6b5); dxil.dll: 1.8(101.8.2407.12)"

    def observe(text):
        monkeypatch.setattr(native.subprocess, "run", lambda *a, **k:
                            subprocess.CompletedProcess(a[0], 0, text + "\n", ""))
        return native.toolchain(repo, bootstrap, paths["dxc.exe"], revision)

    result = observe(banner)
    assert result["dxc_banner"] == banner
    assert result["files"]["dxcompiler.dll"]["sha256"] == native.digest(paths["dxcompiler.dll"])
    for changed in (banner.replace("1.8.2407.7", "1.8.2407.99"),
                    banner.replace("101.8.2407.12", "101.8.2407.99"),
                    banner.replace("101.8.2407.12", "1.8.2407.12"),
                    banner + "; extra: 1.8.2407.99", "1.8.2407.7"):
        with pytest.raises(ValueError, match="unqualified actual DXC banner"):
            observe(changed)
    with pytest.raises(ValueError, match="exact checked-out revision"):
        native.toolchain(repo, bootstrap, paths["dxc.exe"], "2" * 40)


def test_native_bunt_observer_rejects_invalid_pixels_and_events(tmp_path, monkeypatch):
    path = tmp_path / "synthetic.rgba32f"
    black = struct.pack("<4f", 0, 0, 0, 1) * (64 * 48)
    path.write_bytes(black)
    assert native.scan_capture(path, source_tick=0)["nonblack_pixels"] == 0
    with pytest.raises(ValueError, match="black/interior"):
        native.scan_capture(path, source_tick=40000)
    for bad in ((float("nan"), 0, 0, 1), (0, 0, 0, 0), (1.01, 0, 0, 1)):
        path.write_bytes(struct.pack("<4f", *bad) + black[16:])
        with pytest.raises(ValueError, match="nonfinite"):
            native.scan_capture(path)
    path.write_bytes(struct.pack("<4f", 1.46525, 1.284418, 1.103586, 1) + black[16:])
    assert native.scan_capture(path, linear_rgb=True)["maximum_rgb"] > 1.46
    for bad in ((float("nan"), 0, 0, 1), (float("inf"), 0, 0, 1), (-.01, 0, 0, 1), (2, 1, 0, .5)):
        path.write_bytes(struct.pack("<4f", *bad) + black[16:])
        with pytest.raises(ValueError, match="nonfinite"):
            native.scan_capture(path, linear_rgb=True)
    for options in ({"linear_rgb": "yes"}, {"linear_rgb": True, "source_tick": 0}):
        with pytest.raises(ValueError, match="normalized raster source"):
            native.scan_capture(path, **options)
    path.write_bytes(black[:-1])
    with pytest.raises(ValueError, match="incomplete"):
        native.scan_capture(path)
    with pytest.raises(ValueError, match="exact package/adapter"):
        native.check_ready({"event": "ready", "package_sha256": "other", "adapter_identity_queried": True}, "expected")
    for event in ({"event": "render-failed", "ok": False, "tick": 0},
                  {"event": "rendered", "ok": True, "tick": 1, "capture": True, "stats": True, "exit_code": 0}):
        with pytest.raises(ValueError, match="native frame stopped"):
            native.check_rendered(event, 0)
    monkeypatch.setattr(native, "_command_deadline", time.monotonic() - 1)
    with pytest.raises(ValueError, match="cleanup reserve retained"):
        native.remaining(360)


def test_native_bunt_driver_stops_before_second_render_on_host_failure(tmp_path, monkeypatch):
    # A real pipe process implements only the documented session protocol. It
    # explicitly supplies no package, GPU or capture evidence. The production
    # preview continues after non-device errors, so queued future ticks would
    # violate the finite stop condition this unit protects.
    reader = tmp_path / "protocol_stub.py"
    reader.write_text('''import hashlib,json,sys
from pathlib import Path
package=Path(sys.argv[sys.argv.index("--package")+1])
ready=dict(event="ready",package_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
 adapter_identity_queried=True,adapter_vendor_id=1,adapter_device_id=1,adapter_subsystem_id=0,
 adapter_luid_low=1,adapter_luid_high=0,adapter_is_software=True,driver_version="unit-test-only",windows_build_number=1)
validation="--validation" in sys.argv
print("validation="+str(validation),file=sys.stderr,flush=True)
print(json.dumps(ready),flush=True)
for line in sys.stdin:
 print(line.strip(),file=sys.stderr,flush=True)
 if line.startswith("render "):
  if validation:print("UNIT-ONLY D3D12 diagnostic survives the stopped session",file=sys.stderr,flush=True)
  print(json.dumps(dict(event="render-failed",ok=False,tick=int(line.split()[1]),exit_code=50)),flush=True)
 elif line.strip()=="quit":
  break
''', encoding="utf-8")
    package = tmp_path / "not-a-package.txt"
    package.write_text("Protocol unit only; not a native package", encoding="utf-8")
    real_popen = subprocess.Popen
    monkeypatch.setattr(native.subprocess, "Popen",
                        lambda argv, **kwargs: real_popen([sys.executable, *argv], **kwargs))
    for label, source, validation, ticks in (("source", True, True, native.TICKS),
                                             ("diagnostic", False, True, (40000,)),
                                             ("default-off", True, False, native.TICKS)):
        receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
        folder = tmp_path / label
        with pytest.raises(ValueError, match="native frame stopped"):
            native.capture_session(reader, package, ticks, folder, receipt, time.monotonic() + 10,
                                   source=source, validation=validation)
        assert receipt["frames_submitted"] == 1 and receipt["frames_captured"] == 0
        session = receipt["sessions"][0]
        assert session["d3d12_debug_layer_requested"] is validation
        assert ("--validation" in session["command"]) is validation
        expected = ["validation="+str(validation), "render "+str(ticks[0])]
        if validation:
            expected.append("UNIT-ONLY D3D12 diagnostic survives the stopped session")
        assert (folder / "stderr.log").read_text().splitlines() == [*expected, "quit"]
        assert json.loads((folder / "events.json").read_bytes())[-1]["exit_code"] == 50


    # A Microsoft Basic Render-compatible adapter can report the same vendor
    # and device as WARP while its queried software flag remains false.
    template = reader.read_text(encoding="utf-8")
    reader.write_text(template.replace("adapter_vendor_id=1,adapter_device_id=1", "adapter_vendor_id=0x1414,adapter_device_id=0x008c")
                       .replace("driver_version=\"unit-test-only\"", "driver_version=\"10.0.26100.33648\"")
                       .replace("adapter_is_software=True", "adapter_is_software=False"), encoding="utf-8")
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
    folder = tmp_path / "wrong-warp"
    with pytest.raises(ValueError, match="selected adapter is not queried Windows WARP"):
        native.capture_session(reader, package, (0, 1), folder, receipt, time.monotonic() + 10,
                               validation=True, warp_only=True)
    assert receipt["frames_submitted"] == receipt["frames_captured"] == 0
    assert "--software-adapter-only" in receipt["sessions"][0]["command"]
    assert (folder / "stderr.log").read_text().splitlines() == ["validation=True", "quit"]
    assert json.loads((folder / "events.json").read_bytes())[0]["adapter_is_software"] is False


def test_theta_in_place_reload_protocol_requires_same_device_and_complete_bank(tmp_path,monkeypatch):
    # This subprocess models the stock protocol, not the native player or GPU.
    driver=tmp_path/"script.py"
    driver.write_text('''import hashlib,json,struct,sys
from pathlib import Path
arg=lambda key: Path(sys.argv[sys.argv.index(key)+1])
p=arg("--package");folder=arg("--capture-dir");stats=arg("--stats-json")
sha=lambda:hashlib.sha256(p.read_bytes()).hexdigest()
emit=lambda **row: print(json.dumps(row),flush=True)
adapter=dict(adapter_vendor_id=1,adapter_device_id=1,adapter_subsystem_id=0,
 adapter_luid_low=1,adapter_luid_high=0,adapter_is_software=True,driver_version="protocol",windows_build_number=1)
emit(event="ready",package_sha256=sha(),adapter_identity_queried=True,**adapter)
count=0
for line in sys.stdin:
 cmd=line.strip()
 print(cmd,file=sys.stderr,flush=True)
 if cmd.startswith("load "):
  p=Path(cmd[5:]);recreate=p.name=="recreate"
  emit(event="reload",ok=True,requires_device_recreation=recreate,exit_code=0,package_sha256=sha(),
   reused_resources=20,executed_init_dispatches=94 if p.name!="partial" else 89,
   skipped_init_dispatches=0 if p.name!="partial" else 5)
 elif cmd.startswith("render "):
  tick=int(cmd.split()[1]);count+=1;color=float(count==2)
  (folder/f"tick_{tick}.rgba32f").write_bytes(struct.pack("<4f",color,color,color,1))
  stats.write_text(json.dumps(dict(**adapter,package_sha256=sha(),fence_retired=True,width=1,height=1,
   session_renders=count,frames_rendered=count,post_initialization_allocation_violation=False)))
  emit(event="rendered",ok=True,tick=tick,capture=True,stats=True,exit_code=0)
 elif cmd=="quit":
  emit(event="shutdown",ok=True,fence_retired=True,session_renders=count);break
''',encoding="utf-8")
    initial=tmp_path/"original";initial.write_bytes(b"original")
    popen=subprocess.Popen
    monkeypatch.setattr(native.subprocess,"Popen",lambda argv,**kw:popen([sys.executable,*argv],**kw))
    for mode in ("edited","recreate","partial","predicate"):
        altered=tmp_path/mode;altered.write_bytes(mode.encode())
        receipt={"sessions":[],"frames_submitted":0,"frames_captured":0}
        folder=tmp_path/("capture-"+mode)
        def run():
            def reject_first(tick,path):
                assert tick==146086 and path.name=="before-edit.rgba32f"
                assert path.read_bytes()==struct.pack("<4f",0,0,0,1)
                raise ValueError("first semantic predicate failed")
            return native.capture_session(driver,initial,(146086,146086),folder,receipt,time.monotonic()+10,
                                          extent=(1,1),frame_budget=4,reload_after_first=(altered,94),
                                          on_frame=reject_first if mode=="predicate" else None)
        if mode=="edited":
            session=run()
            assert [r["event"] for r in session["events"]]==["ready","rendered","reload","rendered","shutdown"]
            assert json.loads((folder/"events.json").read_bytes())==session["events"]
            assert [r["sha256"] for r in session["captures"]]==[
                native.digest(folder/"before-edit.rgba32f"),native.digest(folder/"tick_146086.rgba32f")]
            assert session["captures"][0]["sha256"]!=session["captures"][1]["sha256"]
        elif mode=="predicate":
            with pytest.raises(ValueError,match="first semantic predicate failed"):run()
            assert receipt["frames_submitted"]==receipt["frames_captured"]==1
            assert (folder/"before-edit.rgba32f").read_bytes()==struct.pack("<4f",0,0,0,1)
            assert (folder/"stderr.log").read_text().splitlines()==["render 146086","quit"]
            assert [e["event"] for e in json.loads((folder/"events.json").read_bytes())]==["ready","rendered"]
            assert receipt["sessions"][0]["captures"][0]["sha256"]==native.digest(folder/"before-edit.rgba32f")
        else:
            with pytest.raises(ValueError,match="replay the full bank"):run()
            assert receipt["frames_submitted"]==receipt["frames_captured"]==1


def test_spatial_in_place_reload_protocol_requires_exact_unchanged_init_counts(tmp_path, monkeypatch):
    # Exercise the actual capture helper against a subprocess protocol fixture.
    # The reported counters are protocol inputs, not native-player/GPU proof.
    driver = tmp_path / "protocol.py"
    driver.write_text('''import hashlib,json,struct,sys
from pathlib import Path
arg=lambda key: Path(sys.argv[sys.argv.index(key)+1])
p=arg("--package");folder=arg("--capture-dir");stats=arg("--stats-json")
sha=lambda:hashlib.sha256(p.read_bytes()).hexdigest()
emit=lambda **row: print(json.dumps(row),flush=True)
adapter=dict(adapter_vendor_id=1,adapter_device_id=1,adapter_subsystem_id=0,
 adapter_luid_low=1,adapter_luid_high=0,adapter_is_software=True,driver_version="protocol",windows_build_number=1)
emit(event="ready",package_sha256=sha(),adapter_identity_queried=True,**adapter)
count=0
for line in sys.stdin:
 cmd=line.strip()
 print(cmd,file=sys.stderr,flush=True)
 if cmd.startswith("load "):
  p=Path(cmd[5:]);mode=p.name
  executed,skipped={"full":(8,0),"partial":(1,7),"short":(0,7),"excess":(0,9),
   "bool-executed":(False,8),"float-executed":(0.0,8),"string-executed":("0",8),
   "bool-skipped":(0,True),"float-skipped":(0,8.0),"string-skipped":(0,"8")}.get(mode,(0,8))
  row=dict(event="reload",ok=True,requires_device_recreation=mode=="recreate",exit_code=0,
   package_sha256=sha(),reused_resources=0 if mode=="no-reuse" else 12,
   executed_init_dispatches=executed,skipped_init_dispatches=skipped)
  if mode=="missing-executed":del row["executed_init_dispatches"]
  if mode=="missing-skipped":del row["skipped_init_dispatches"]
  emit(**row)
 elif cmd.startswith("render "):
  tick=int(cmd.split()[1]);count+=1;color=float(count==2)
  (folder/f"tick_{tick}.rgba32f").write_bytes(struct.pack("<4f",color,color,color,1))
  stats.write_text(json.dumps(dict(**adapter,package_sha256=sha(),fence_retired=True,width=1,height=1,
   session_renders=count,frames_rendered=count,post_initialization_allocation_violation=False)))
  emit(event="rendered",ok=True,tick=tick,capture=True,stats=True,exit_code=0)
 elif cmd=="quit":
  emit(event="shutdown",ok=True,fence_retired=True,session_renders=count);break
''', encoding="utf-8")
    original = tmp_path / "original"; original.write_bytes(b"original")
    popen = subprocess.Popen
    monkeypatch.setattr(native.subprocess, "Popen", lambda argv, **kw: popen([sys.executable, *argv], **kw))
    modes = ("edited", "full", "partial", "short", "excess", "missing-executed", "missing-skipped",
             "bool-executed", "bool-skipped", "float-executed", "float-skipped",
             "string-executed", "string-skipped", "recreate", "no-reuse")
    for mode in modes:
        edited = tmp_path / mode; edited.write_bytes(mode.encode())
        receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
        folder = tmp_path / ("capture-" + mode)
        def run():
            return native.capture_session(driver, original, (0, 0), folder, receipt, time.monotonic() + 10,
                extent=(1, 1), frame_budget=30, reload_after_first=(edited, 8), reload_expected_init_counts=(0, 8))
        if mode == "edited":
            body = run()
            assert (body["reload"]["executed_init_dispatches"], body["reload"]["skipped_init_dispatches"]) == (0, 8)
            assert receipt["frames_submitted"] == receipt["frames_captured"] == 2
            assert [event["event"] for event in body["events"]] == ["ready", "rendered", "reload", "rendered", "shutdown"]
        else:
            with pytest.raises(ValueError, match="expected reload INIT counts"):
                run()
            assert receipt["frames_submitted"] == receipt["frames_captured"] == 1
            assert (folder / "before-edit.rgba32f").read_bytes() == struct.pack("<4f", 0, 0, 0, 1)
            assert (folder / "stderr.log").read_text().splitlines() == ["render 0", "load " + str(edited.resolve()), "quit"]
            assert [event["event"] for event in json.loads((folder / "events.json").read_bytes())] == ["ready", "rendered", "reload"]
            assert receipt["sessions"][0]["captures"][0]["sha256"] == native.digest(folder / "before-edit.rgba32f")
    # Invalid expectations fail before launching any subprocess, and never
    # grant permission to skip an unspecified or differently sized INIT bank.
    monkeypatch.setattr(native.subprocess, "Popen", lambda *a, **k: pytest.fail("invalid override launched a reader"))
    invalid = ([0, 8], (), (0,), (0, 8, 0), (False, 8), (0, True), (0.0, 8), (0, 8.0),
               ("0", 8), (0, "8"), (-1, 9), (9, -1), (0, 7), (0, 9), 8, "0,8")
    for index, counts in enumerate(invalid):
        with pytest.raises(ValueError, match="invalid expected INIT counts"):
            native.capture_session(driver, original, (0, 0), tmp_path / f"invalid-{index}",
                {"sessions": [], "frames_submitted": 0, "frames_captured": 0}, time.monotonic() + 10,
                reload_after_first=(edited, 8), reload_expected_init_counts=counts)
    with pytest.raises(ValueError, match="invalid expected INIT counts"):
        native.capture_session(driver, original, (0,), tmp_path / "without-reload",
            {"sessions": [], "frames_submitted": 0, "frames_captured": 0}, time.monotonic() + 10,
            reload_expected_init_counts=(0, 8))
