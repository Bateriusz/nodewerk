"""Platform-independent controls for explicit material observation sequencing."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import retained_sampling_focused as focused

ADAPTER = {"adapter_vendor_id":0x1414,"adapter_device_id":0x8c,"adapter_subsystem_id":0,
           "adapter_luid_low":3,"adapter_luid_high":0,"adapter_is_software":True,
           "driver_version":"10.0.26100.33648","windows_build_number":26100}
EXTENT = (3, 2)
POSITIVE = ((0,0,1,1),)
NEGATIVE = ((1,0,2,1),)


def pixels(value):
    frame = bytearray(struct.pack("<4f",0,0,0,1) * 6)
    struct.pack_into("<4f",frame,0,value,value,value,1)
    struct.pack_into("<4f",frame,16,96/255,96/255,96/255,1)
    return bytes(frame)


def receipt_start():
    return {"sessions":[],"frames_submitted":0,"frames_captured":0,"measurements":{},
            "session_seconds":{},"phase_seconds":{}}


@pytest.fixture
def protocol(tmp_path, monkeypatch):
    monkeypatch.setattr(focused.source, "extent", lambda *_: EXTENT)
    monkeypatch.setattr(focused.source, "boxes", lambda *_: (POSITIVE, NEGATIVE))
    monkeypatch.setattr(focused, "RAW_BYTES", 5*EXTENT[0]*EXTENT[1]*16)
    monkeypatch.setattr(focused.sampled, "verify_active", lambda *_: None)
    monkeypatch.setattr(focused.native, "_command_deadline", float("inf"))
    for arm in focused.source.ARMS:
        folder = tmp_path / "packages" / arm
        folder.mkdir(parents=True)
        (folder / "material.nwp").write_text(arm)
    tools = {"reader":{"path":str(tmp_path / "reader.exe")}}
    calls = []
    corrupt = {}

    def capture(reader, package, ticks, folder, receipt, deadline, *, validation, extent,
                frame_budget, reload_after_first, observe_native_failure, on_frame, warp_only, record_stdout):
        assert validation and warp_only and frame_budget == 5 and observe_native_failure and record_stdout
        assert reader == tmp_path/"reader.exe" and extent == EXTENT
        assert deadline <= time.monotonic() + focused.SESSIONS[folder.name][2]
        if reload_after_first is not None:
            assert reload_after_first[1] == 94
        calls.append(folder.name)
        folder.mkdir()
        (folder / "stderr.log").touch()
        receipt["adapter"] = ADAPTER
        sha = focused.native.digest(package)
        ready = {"event":"ready","package_sha256":sha,"adapter_identity_queried":True,**ADAPTER}
        row = {"return_code":0,"command":["--software-adapter-only"],"d3d12_debug_layer_requested":True,
               "package_sha256":sha,"events":[ready],"captures":[]}
        receipt["sessions"].append(row)
        for i,tick in enumerate(ticks):
            assert tick == 0
            if i:
                package = reload_after_first[0]
                sha = focused.native.digest(package)
                row["reload"] = {"event":"reload","ok":True,"requires_device_recreation":False,"exit_code":0,
                                 "package_sha256":sha,"reused_resources":3,"executed_init_dispatches":94,"skipped_init_dispatches":0}
                row["events"].append(row["reload"])
            value = corrupt.get(folder.name, 0 if package.parent.name.endswith("-black") else 96/255)
            filename = "before-edit.rgba32f" if reload_after_first is not None and not i else "tick_0.rgba32f"
            frame = folder / filename
            frame.write_bytes(pixels(value))
            stats = {"package_sha256":sha,"adapter_identity_queried":True, "width":extent[0],"height":extent[1],
                     "fence_retired":True,"session_renders":i+1,"frames_rendered":i+1,
                     "post_initialization_allocation_violation":False, **ADAPTER}
            stats_path = folder / "stats.json"
            stats_path.write_bytes(focused.guard.encoded(stats))
            row["events"].append({"event":"rendered","ok":True,"tick":0,"capture":True,"stats":True,"exit_code":0})
            row["captures"].append({"tick":0,**focused.native.scan_capture(frame,extent=extent)})
            receipt["frames_submitted"] += 1
            receipt["frames_captured"] += 1
            on_frame(tick,frame)
        row["events"].append({"event":"shutdown","ok":True,"fence_retired":True,"session_renders":len(ticks)})
        (folder / "events.json").write_bytes(focused.guard.encoded(row["events"]))
        (folder / "stdout.jsonl").write_bytes(b"".join(json.dumps(event).encode()+b"\r\n" for event in row["events"]))
        row["stats_sha256"] = focused.native.digest(stats_path)
        return row

    monkeypatch.setattr(focused.native, "capture_session", capture)
    return tools, calls, corrupt


def test_explicit_sampling_serial_capture_and_receiving_recheck(tmp_path, protocol):
    tools,calls,_ = protocol
    receipt = receipt_start()
    deadline = focused.guard.Deadline(time.monotonic()+70, "portable fixture")
    focused.observe(tmp_path,tools,receipt,deadline)
    assert calls == list(focused.SESSIONS) and receipt["frames_captured"] == 5
    assert receipt["measurements"]["receiver"]["positive"][0]["largest_rgb8_decrease"] == 96
    focused.verify_sessions(tmp_path,receipt,deadline)
    hot = tmp_path / "sessions/receiver-hot/events.json"
    transcript = hot.with_name("stdout.jsonl")
    actual_stdout = transcript.read_bytes()
    transcript.write_bytes(actual_stdout.replace(b'"event": "ready"', b'"event": "foreign"', 1))
    with pytest.raises(ValueError,match="original reader stdout differs"):
        focused.verify_sessions(tmp_path,receipt,deadline)
    transcript.write_bytes(actual_stdout)
    row = receipt["sessions"][2]
    row["reload"].update(executed_init_dispatches=93,skipped_init_dispatches=1)
    hot.write_text(json.dumps(row["events"]))
    hot.with_name("stdout.jsonl").write_bytes(b"".join(json.dumps(event).encode()+b"\r\n" for event in row["events"]))
    with pytest.raises(ValueError,match="complete 94/0 INIT"):
        focused.verify_sessions(tmp_path,receipt,deadline)


def test_explicit_sampling_stops_at_first_bad_producer_and_preserves_raw(tmp_path, protocol):
    tools,calls,corrupt = protocol
    receipt = receipt_start()
    corrupt["producer-black"] = 96/255
    deadline = focused.guard.Deadline(time.monotonic()+70, "portable fixture")
    with pytest.raises(ValueError,match="positive box .* did not darken"):
        focused.observe(tmp_path,tools,receipt,deadline)
    assert calls == ["producer","producer-black"] and receipt["current_session"] == "producer-black"
    assert (tmp_path / "sessions/producer-black/tick_0.rgba32f").is_file()
    assert not (tmp_path / "sessions/receiver-hot").exists()



def test_exact_reader_stdout_bytes_survive_first_protocol_failure(tmp_path, monkeypatch):
    package = tmp_path / "material.nwp"
    package.write_bytes(b"only a local pipe test")
    sha = focused.native.digest(package)
    ready = {"event":"ready","package_sha256":sha,"adapter_identity_queried":True,**ADAPTER}
    first = b"  " + json.dumps(ready).encode() + b"\r\n"
    failed = b'\t{"event":"render-failed","ok":false,"tick":0}\r\n'
    reader = tmp_path / "fake-reader.py"
    reader.write_text("import sys\n"
                      f"sys.stdout.buffer.write({first!r}); sys.stdout.buffer.flush()\n"
                      "assert sys.stdin.buffer.readline() == b'render 0\\n'\n"
                      f"sys.stdout.buffer.write({failed!r}); sys.stdout.buffer.flush()\n"
                      "assert sys.stdin.buffer.readline() == b'quit\\n'\n", encoding="utf-8")
    popen = subprocess.Popen
    monkeypatch.setattr(focused.native.subprocess, "Popen", lambda argv, **kw: popen([sys.executable,*argv], **kw))
    folder = tmp_path / "capture"
    receipt = receipt_start()
    with pytest.raises(ValueError,match="native frame stopped"):
        focused.native.capture_session(reader,package,(0,1),folder,receipt,time.monotonic()+10,
                                       validation=True,warp_only=True,record_stdout=True)
    assert (folder / "stdout.jsonl").read_bytes() == first + failed
    assert receipt["frames_submitted"] == 1 and receipt["frames_captured"] == 0
    assert json.loads((folder / "events.json").read_bytes()) == [ready,json.loads(failed)]


def test_focused_sampling_checks_archive_attempt_head_and_slot_inventory(tmp_path):
    from zipfile import ZipFile
    import debris_material_verify as verify

    expected = dict(source_sha="a"*40, run_id="123", run_attempt="2")
    metadata = dict(id=456, name="focused-tests-226-"+"a"*40+"-2", expired=False, size_in_bytes=1024,
                    digest="sha256:"+"b"*64, workflow_run=dict(id=123, head_sha="a"*40))
    assert verify.checked_metadata(metadata, "456", expected, "b"*64) == 1024
    for changes in (dict(id=789), dict(name=metadata["name"][:-1]+"1"), dict(expired=True),
                    dict(digest="sha256:"+"c"*64), dict(workflow_run=dict(id=123, head_sha="d"*40)),
                    dict(workflow_run=dict(id=127, head_sha="a"*40)), dict(size_in_bytes=0)):
        with pytest.raises(ValueError):
            verify.checked_metadata({**metadata, **changes}, "456", expected, "b"*64)

    deadline = verify.guard.Deadline(time.monotonic()+20, "test focused archive limits")
    archive = tmp_path / "test.zip"
    with ZipFile(archive, "w") as output:
        for ordinal in range(143):
            for suffix in ("dxil", "ll"):
                output.writestr(f"evidence/expected/role-{ordinal}.{suffix}", b"fixture")
    with pytest.raises(ValueError, match="bounded|member"):
        verify.archive.extract(archive, tmp_path / "neutral", deadline)
    verify.archive.extract(archive, tmp_path / "focused", deadline, max_files=448, max_size=256*1024**2)
    assert len(list((tmp_path / "focused/evidence/expected").iterdir())) == 286


def test_explicit_sampling_source_uses_400_seconds_without_borrowing_cleanup(tmp_path, monkeypatch):
    """Drive the real focused wrapper and timeout loop on a controlled clock."""
    from types import SimpleNamespace

    clock = SimpleNamespace(now=0)
    clock.monotonic = lambda: clock.now
    runner = focused.focused
    for module in (runner, focused.guard, focused):
        monkeypatch.setattr(module, "time", clock)
    monkeypatch.setattr(runner, "focused_context", lambda selector: {"pr_number": 226})
    monkeypatch.setattr(runner, "build_reader", lambda *args, **kwargs: ({"tools": {}}, None))
    monkeypatch.setattr(runner, "seal", lambda *args: None)
    monkeypatch.setattr(focused, "source_hashes", lambda *args: {})
    monkeypatch.setattr(focused, "observe", lambda *args: None)
    retired = []
    monkeypatch.setattr(focused.guard, "cleanup_process",
                        lambda proc, deadline, receipt, tree: retired.append(
                            (clock.now, proc.poll(), deadline.expires, tree)))

    class SourceProcess:
        def __init__(self, argv, **kwargs):
            assert argv[-2] == "--prepare"
            assert json.loads(Path(argv[-1]).read_bytes())["deadline"] == 400
            self.argv = argv
            self.code = None

        def wait(self, timeout):
            clock.now = min(clock.now + timeout, clock.finish)
            if clock.now < clock.finish:
                raise subprocess.TimeoutExpired(self.argv, timeout)
            self.code = 0
            return self.code

        def poll(self):
            return self.code

    monkeypatch.setattr(runner.subprocess, "Popen", SourceProcess)
    clock.finish = 375
    out = tmp_path / "within-source-phase"
    focused.run_focused(out)
    success = json.loads((out / "receipt.json").read_bytes())
    assert success["status"] == "passed" and success["phase_seconds"]["source"] == 375
    assert retired == [(375, 0, 420, True)]

    clock.now, clock.finish = 0, 401
    out = tmp_path / "over-source-phase"
    with pytest.raises(subprocess.TimeoutExpired):
        focused.run_focused(out)
    failure = json.loads((out / "receipt.json").read_bytes())
    assert failure["status"] == "failed" and failure["elapsed_seconds"] == 400
    assert retired[-1] == (400, None, 420, True)
    assert not (out / focused.payload.FILE).exists()


def test_sampling_prepare_children_verify_tool_custody_without_pythonpath(tmp_path, monkeypatch):
    # A fresh script process does not inherit pytest's sys.path. Exercise
    # both real compile children up to the authenticated tool boundary.
    monkeypatch.delenv("PYTHONPATH", raising=False)
    helper = tmp_path / "changed-helper"
    helper.write_bytes(b"wrong tool")
    for child in (focused, focused.sampled):
        name = Path(child.__file__).stem
        output = tmp_path / name
        output.mkdir()
        work = focused.guard.Deadline(time.monotonic() + 30, "prepare child")
        cleanup = focused.guard.Deadline(work.expires + 5, "retire child")
        request = output / "request.json"
        request.write_text(json.dumps({"deadline": work.expires, "output": str(output),
                                       "tools": {"nw02": {"path": str(helper), "sha256": "0"*64}}}))
        log = output / "compile.log"
        with pytest.raises(ValueError, match="compile exited"):
            focused.focused.setup_command(work, cleanup, [sys.executable, child.__file__, "--prepare", request],
                                          cwd=ROOT, log=log, timeout=child.SOURCE_SECONDS)
        transcript = log.read_text(encoding="utf-8")
        assert "retained geometry: nw02 changed during observation" in transcript, transcript
        assert not (output / "packages").exists()
