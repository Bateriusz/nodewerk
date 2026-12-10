"""Portable checks of the finite native harness; these never prove drawing."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))
import bunt_raster_native as native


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
    for mode in ("edited","recreate","partial"):
        altered=tmp_path/mode;altered.write_bytes(mode.encode())
        receipt={"sessions":[],"frames_submitted":0,"frames_captured":0}
        folder=tmp_path/("capture-"+mode)
        def run():
            return native.capture_session(driver,initial,(146086,146086),folder,receipt,time.monotonic()+10,
                                          extent=(1,1),frame_budget=4,reload_after_first=(altered,94))
        if mode=="edited":
            session=run()
            assert [r["event"] for r in session["events"]]==["ready","rendered","reload","rendered","shutdown"]
            assert [r["sha256"] for r in session["captures"]]==[
                native.digest(folder/"before-edit.rgba32f"),native.digest(folder/"tick_146086.rgba32f")]
            assert session["captures"][0]["sha256"]!=session["captures"][1]["sha256"]
        else:
            with pytest.raises(ValueError,match="replay the full bank"):run()
            assert receipt["frames_submitted"]==receipt["frames_captured"]==1
