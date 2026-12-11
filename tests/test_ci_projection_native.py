"""Finite projection-witness controls; protocol fixtures never claim GPU evidence."""

import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/ci"), str(ROOT / "tools")]

import bunt_film_native as native


def protocol_reader(folder, monkeypatch):
    script = folder / "unit_protocol.py"
    script.write_text('''import hashlib,json,struct,sys
from pathlib import Path
def arg(key):return sys.argv[sys.argv.index(key)+1]
assert arg("--offline-frame-wait-ms")=="5000"
w,h=int(arg("--width")),int(arg("--height"))
assert (w,h)==(64,48)
package=Path(arg("--package"));output=Path(arg("--capture-dir"));stats=Path(arg("--stats-json"))
digest=hashlib.sha256(package.read_bytes()).hexdigest()
adapter=dict(adapter_identity_queried=True,adapter_vendor_id=1,adapter_device_id=1,adapter_subsystem_id=0,
 adapter_luid_low=1,adapter_luid_high=0,adapter_is_software=True,driver_version="unit-protocol",windows_build_number=1)
def emit(**row):print(json.dumps(row),flush=True)
emit(event="ready",package_sha256=digest,**adapter)
count=0
for line in sys.stdin:
 if line.startswith("render "):
  tick=int(line.split()[1]);count+=1
  print("UNIT render "+str(tick),file=sys.stderr,flush=True)
  (output/("tick_"+str(tick)+".rgba32f")).write_bytes(struct.pack("<4f",tick/4,0,0,1)*w*h)
  stats.write_text(json.dumps(dict(**adapter,fence_retired=True,package_sha256=digest,session_renders=count,
   width=w,height=h,post_initialization_allocation_violation=False,offline_frame_wait_ms=5000)))
  emit(event="rendered",ok=True,tick=tick,capture=True,stats=True,exit_code=0)
 elif line.strip()=="quit":
  emit(event="shutdown",ok=True,fence_retired=True,session_renders=count);break
''', encoding="utf-8")
    package = folder / "unit-package.txt"
    package.write_text("protocol only; no package or native renderer", encoding="utf-8")
    popen = subprocess.Popen
    monkeypatch.setattr(native.subprocess, "Popen", lambda argv, **kwargs: popen([sys.executable, *argv], **kwargs))
    return script, package


def test_shared_capture_accepts_finite_roles_small_extent_and_stock_fence(tmp_path, monkeypatch):
    reader, package = protocol_reader(tmp_path, monkeypatch)
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
    roles = {"neutral": (1, 2)}
    original_roles = dict(native.OBSERVATION_ROLES)
    session = native._capture_session(reader, package, (1, 2), tmp_path / "captures", receipt,
        lambda tick, path, elapsed, stats: native.scan_frame(path, width=64, height=48),
        frame_limit=2, extent=(64, 48), deadline=time.monotonic() + 10,
        offline_frame_wait_ms=5000, observation_role="neutral", observation_roles=roles)
    assert receipt["frames_submitted"] == receipt["frames_captured"] == 2
    assert session["stats"]["offline_frame_wait_ms"] == 5000
    assert (session["stats"]["width"], session["stats"]["height"]) == (64, 48)
    assert len({row["sha256"] for row in session["captures"]}) == 2
    assert native.OBSERVATION_ROLES == original_roles
    journal = [json.loads(row) for row in (tmp_path / "captures/commands.jsonl").read_text().splitlines()]
    assert journal[0]["role"] == "neutral"
    assert [row["tick"] for row in journal if row["event"] == "submit"] == [1, 2]
    assert journal[-1] == {"event": "quit", "kind": "normal"}


@pytest.mark.parametrize("roles", [{}, {"neutral": ()}, {"neutral": (True,)}, {"neutral": (-1,)},
                                    {"neutral": (1, 2, 3)}, {"neutral": (2,)}, {"bad role": (1,)}])
def test_shared_capture_rejects_unbounded_or_mismatched_caller_roles_before_launch(tmp_path, monkeypatch, roles):
    monkeypatch.setattr(native.subprocess, "Popen", lambda *a, **k: pytest.fail("invalid role map launched a reader"))
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
    with pytest.raises(ValueError, match="role"):
        native._capture_session(tmp_path / "missing", tmp_path / "missing", (1,), tmp_path / "capture", receipt,
            lambda *a: pytest.fail("invalid role map reached comparison"), frame_limit=2,
            offline_frame_wait_ms=5000, observation_role="neutral", observation_roles=roles)
    assert receipt["frames_submitted"] == 0 and not (tmp_path / "capture").exists()


def test_shared_deadline_stops_before_second_frame_and_keeps_first_operation(tmp_path, monkeypatch):
    reader, package = protocol_reader(tmp_path, monkeypatch)
    clock = [0.0]
    monkeypatch.setattr(native.time, "monotonic", lambda: clock[0])
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
    def first(tick, path, elapsed, stats):
        observed = native.scan_frame(path, width=64, height=48)
        clock[0] = 2.0
        return observed
    with pytest.raises(native.wait_observation.OuterDeadlineExpired):
        native._capture_session(reader, package, (1, 2), tmp_path / "captures", receipt, first,
            frame_limit=2, extent=(64, 48), deadline=1.0, offline_frame_wait_ms=5000,
            observation_role="neutral", observation_roles={"neutral": (1, 2)})
    assert receipt["frames_submitted"] == 1 and receipt["frames_captured"] == 0
    assert (tmp_path / "captures/tick_1.rgba32f").is_file()
    assert not (tmp_path / "captures/tick_2.rgba32f").exists()
    assert (tmp_path / "captures/stderr.log").read_text().splitlines() == ["UNIT render 1"]
    assert receipt["first_pending"][0] == tmp_path / "captures/tick_1.rgba32f"
    journal = [json.loads(row) for row in (tmp_path / "captures/commands.jsonl").read_text().splitlines()]
    assert [row["tick"] for row in journal if row["event"] == "submit"] == [1]
    assert journal[-1] == {"event": "quit", "kind": "cleanup"}
    assert receipt["failure_session"]["outer_deadline"]["wait_result"] == "unavailable"
