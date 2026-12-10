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
print(json.dumps(ready),flush=True)
for line in sys.stdin:
 print(line.strip(),file=sys.stderr,flush=True)
 if line.startswith("render "):
  print(json.dumps(dict(event="render-failed",ok=False,tick=int(line.split()[1]),exit_code=7)),flush=True)
 elif line.strip()=="quit":
  break
''', encoding="utf-8")
    package = tmp_path / "not-a-package.txt"
    package.write_text("Protocol unit only; not a native package", encoding="utf-8")
    real_popen = subprocess.Popen
    monkeypatch.setattr(native.subprocess, "Popen",
                        lambda argv, **kwargs: real_popen([sys.executable, *argv], **kwargs))
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
    folder = tmp_path / "capture"
    with pytest.raises(ValueError, match="native frame stopped"):
        native.capture_session(reader, package, native.TICKS, folder, receipt, time.monotonic() + 10, source=True)
    assert receipt["frames_submitted"] == 1 and receipt["frames_captured"] == 0
    assert (folder / "stderr.log").read_text().splitlines() == ["render 0", "quit"]
    assert json.loads((folder / "events.json").read_bytes())[-1]["event"] == "render-failed"
