"""Frozen R2 comparator/source/process controls; no simulated GPU evidence."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import shutil
import struct
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/ci"), str(ROOT / "tools")]
import debris_clothing_native as owner
import debris_sampled_init as sampled
from test_nw06_retained_clothing_native import protocol_reader


def pixel(raw, x, y, rgba):
    struct.pack_into("<4f", raw, 16 * (y * 512 + x), *(c / 255 for c in rgba))


@pytest.fixture(scope="module")
def frames():
    """Finite artificial frames containing the independent frozen control values."""
    frozen = sampled.controls()
    result = {}
    for role, base in (("neutral", (0, 0, 0, 255)), ("source", (88, 169, 255, 255)),
                       ("edited", (56, 169, 255, 255))):
        raw = bytearray(struct.pack("<4f", *(c / 255 for c in base)) * (512 * 512))
        if role == "neutral":
            for row in frozen["neutral_rois"]:
                left, top, right, bottom = row["xyxy"]
                for y in range(top, bottom):
                    for x in range(left, right):
                        pixel(raw, x, y, row["rgba8"])
        else:
            for row in frozen[role + "_points"]:
                pixel(raw, *row["xy"], row["rgba8"])
            row = frozen["unchanged_underlay_roi"]
            left, top, right, bottom = row["xyxy"]
            for y in range(top, bottom):
                for x in range(left, right):
                    pixel(raw, x, y, row["rgba8"])
        result[role] = bytes(raw)
    return result


def test_sampled_frozen_controls_are_exact_r2_bytes_and_reject_resealing(tmp_path):
    frozen = sampled.controls()
    assert frozen["capture_order"] == [list(row) for row in sampled.CAPTURES]
    assert frozen["raw_byte_count"] == sampled.RAW_BYTES == 16777216
    assert frozen["sessions"] == 3 and frozen["native_seconds"] == sampled.NATIVE_SECONDS == 240
    path = tmp_path / sampled.FIXTURES / sampled.CONTROL
    path.parent.mkdir(parents=True)
    path.write_bytes((ROOT / sampled.FIXTURES / sampled.CONTROL).read_bytes())
    assert sampled.controls(tmp_path) == frozen
    frozen["neutral_tolerance_rgb8"] += 1
    path.write_text(json.dumps(frozen))
    with pytest.raises(ValueError, match="frozen R2 controls"):
        sampled.controls(tmp_path)


def test_sampled_four_captures_accept_frozen_predicates_and_exact_repeat(tmp_path, frames):
    state = {}
    for role, tick in sampled.CAPTURES:
        folder = tmp_path / role
        folder.mkdir(exist_ok=True)
        path = folder / f"tick_{tick}.rgba32f"
        path.write_bytes(frames[role])
        sampled.check_frame(role, tick, path, state)
        assert path.with_suffix(".png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    rows = state["records"]
    assert tuple(rows) == sampled.CAPTURES and sum(row["measurement"]["bytes"] for row in rows.values()) == sampled.RAW_BYTES
    assert rows["neutral", 1]["measurement"]["neutral_repeat_bytes_compared"] == 4194304
    difference = rows["edited", 0]["measurement"]["source_edit_difference"]
    assert difference["changed_pixels"] >= 120000 and difference["maximum_channel_delta"] >= 50


@pytest.mark.parametrize("variant", ["mul1", "equal", "less", "always", "write-depth", "wrap"])
def test_sampled_all_six_frozen_semantic_counterexamples_reject(frames, variant):
    frozen = sampled.controls()
    negative, = [row for row in frozen["negative_reference_rejection"] if row["variant"] == variant]
    raw = bytearray(frames["neutral"])
    for failure in negative["failed_rois"]:
        roi = frozen["neutral_rois"][failure["roi_index"]]
        pixel(raw, *roi["xyxy"][:2], failure["wrong_origin_rgba8"])
    with pytest.raises(ValueError, match="neutral colour ROI"):
        sampled.measure(raw, "neutral", 0)


@pytest.mark.parametrize("mutation, reason", [("zero", "alpha"), ("nan", "nonfinite"),
    ("range", "out-of-range"), ("unorm", "UNORM8"), ("alpha", "alpha"), ("size", "extent"),
    ("stale-edit", "edited colour ROI")])
def test_sampled_pixel_failure_controls_reject(frames, mutation, reason):
    raw = bytearray(frames["source" if mutation == "stale-edit" else "neutral"])
    if mutation == "zero":
        raw[:] = bytes(len(raw))
    elif mutation in ("nan", "range", "unorm"):
        struct.pack_into("<f", raw, 0, {"nan": float("nan"), "range": 1.1, "unorm": .5}[mutation])
    elif mutation == "alpha":
        struct.pack_into("<f", raw, 12, 0.)
    elif mutation == "size":
        raw += b"\0"
    with pytest.raises(ValueError, match=reason):
        sampled.measure(raw, "edited" if mutation == "stale-edit" else "neutral", 0)


def test_sampled_exact_repeat_rejects_sub_unorm_difference(tmp_path, frames):
    first = tmp_path / "first.rgba32f"
    first.write_bytes(frames["neutral"])
    state = {"records": {("neutral", 0): {"path": first, "measurement": {"sha256": sampled.sha(first.read_bytes())}}}}
    raw = bytearray(frames["neutral"])
    struct.pack_into("<I", raw, 0, 1)
    sampled.measure(raw, "neutral", 1)
    path = tmp_path / "repeat.rgba32f"
    path.write_bytes(raw)
    with pytest.raises(ValueError, match="repeated bytes"):
        sampled.check_frame("neutral", 1, path, state)
    assert len(state["records"]) == 1 and not path.with_suffix(".png").exists()


def test_sampled_edit_requires_image_scale_difference_and_unchanged_underlay(tmp_path, frames):
    frozen = sampled.controls()
    first = tmp_path / "source.rgba32f"
    first.write_bytes(frames["source"])
    records = {key: {} for key in sampled.CAPTURES[:3]}
    records["source", 0] = dict(path=first, measurement={"sha256": sampled.sha(first.read_bytes())})
    raw = bytearray(frames["source"])
    for row in frozen["edited_points"]:
        pixel(raw, *row["xy"], row["rgba8"])
    path = tmp_path / "edited.rgba32f"
    path.write_bytes(raw)
    with pytest.raises(ValueError, match="image difference is insufficient"):
        sampled.check_frame("edited", 0, path, {"records": records})
    raw = bytearray(frames["edited"])
    pixel(raw, 64, 192, (91, 167, 255, 255))
    path.write_bytes(raw)
    with pytest.raises(ValueError, match="underlay colour ROI differs"):
        sampled.check_frame("edited", 0, path, {"records": records})


def structural_models(programs):
    """Source-program controls only: these marker blobs are never native packages."""
    result = {}
    for role, (_, optimized, document, leaf) in programs.items():
        rows = [dict(shader_id=row.shader_id, entry_point=row.generated.entry_point, target=row.generated.target,
            family=row.generated.family, hlsl_sha256=row.generated.hlsl_sha256,
            blob=b"STRUCTURAL-ONLY-NOT-DXIL:" + row.generated.hlsl_sha256.encode(), measured_dxc_version="1.8.2407.7")
            for row in leaf.shaders]
        result[role] = sampled.retained.build_package(document, rows, sampled.EXTENT,
            semantic_digest=optimized.ir_sha256(), allow_test_payloads=False)
    return result


def test_sampled_source_and_package_reconstruction_rejects_foreign_roles_and_programs():
    programs = sampled.source_programs()
    models = structural_models(programs)
    inventory = sampled.check_packages(models, programs)
    assert {role: len(rows) for role, rows in inventory.items()} == {"neutral": 106, "source": 103, "edited": 103}
    for change in ("shader", "root", "frame", "fingerprint", "flags"):
        model = models["source"]
        changed = dict(models)
        if change == "shader":
            shader = replace(model.shaders[0], entry_point="RetainedStaticCS")
            model = replace(model, shaders=[shader, *model.shaders[1:]])
        elif change == "root":
            shader = replace(model.shaders[0], root_signature_id=999)
            model = replace(model, shaders=[shader, *model.shaders[1:]])
        elif change == "frame":
            model = replace(model, frame=model.frame[:-1])
        elif change == "fingerprint":
            model = replace(model, capability=replace(model.capability, compiler_fingerprint="sha256:v1:" + "0" * 64))
        else:
            model = replace(model, flags=0)
        changed["source"] = model
        with pytest.raises(ValueError, match="role metadata|source program|release package"):
            sampled.check_packages(changed, programs)


def test_sampled_source_reconstruction_rejects_changed_frozen_graph(tmp_path):
    shutil.copytree(ROOT / sampled.FIXTURES, tmp_path / sampled.FIXTURES)
    path = tmp_path / sampled.FIXTURES / sampled.SOURCES["edited"]
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="frozen source differs"):
        sampled.source_programs(tmp_path)


@pytest.mark.parametrize("first_failure", [None, "neutral", "source", "edited"])
def test_sampled_caller_submits_exact_three_sessions_and_stops_first_failure(tmp_path, monkeypatch, first_failure):
    args = SimpleNamespace(out=tmp_path, revision="a" * 40)
    (tmp_path / "sampled-init").mkdir()
    parent = dict(sampled_init=sampled.new_receipt(), revision=args.revision, tree="b" * 40, fixtures={})
    receipt = parent["sampled_init"]
    reader = tmp_path / "protocol-reader"
    packages = {role: tmp_path / (role + ".nwp") for role in sampled.SOURCES}
    clock = [0.]
    monkeypatch.setattr(sampled.time, "monotonic", lambda: clock[0])
    def authenticate(*values):
        assert values[-2] == 20. and receipt["phase"] == "native input authentication"
        clock[0] += 1
        return reader
    monkeypatch.setattr(sampled, "authenticate", authenticate)
    monkeypatch.setattr(owner, "checkout_identity", lambda *a, **k: {key: parent[key] for key in ("revision", "tree", "fixtures")})
    seen = []
    def compare(role, tick, path, state):
        if role == first_failure:
            raise ValueError("first sampled comparison failure")
        result = dict(bytes=4194304, sha256=sampled.host.digest(path))
        state.setdefault("records", {})[role, tick] = dict(path=path, measurement=result)
        return result
    monkeypatch.setattr(sampled, "check_frame", compare)
    def capture(actual_reader, package, ticks, folder, actual_receipt, callback, **options):
        role = tuple(sampled.TICKS)[len(seen)]
        assert (actual_reader, package, tuple(ticks)) == (reader, packages[role], sampled.TICKS[role])
        assert actual_receipt is receipt and folder == tmp_path / "sampled-init" / role
        assert options == dict(frame_limit=4, deadline=240., extent=(512, 512), validation=True,
            startup_seconds=30, frame_seconds=10, shutdown_seconds=10, cleanup_seconds=15, graceful_quit_seconds=5)
        seen.append(role)
        folder.mkdir()
        body = {"events": [], "captures": []}
        receipt["sessions"].append(body)
        for count, tick in enumerate(ticks, 1):
            receipt["frames_submitted"] += 1
            path = folder / f"tick_{tick}.rgba32f"
            path.write_bytes(b"protocol inventory only")
            (folder / "stats.json").write_text(json.dumps(dict(frames_rendered=count)))
            body["captures"].append(callback(tick, path, count, {}))
            receipt["frames_captured"] += 1
            clock[0] += 1
        return body
    monkeypatch.setattr(sampled.session, "_capture_session", capture)
    if first_failure:
        with pytest.raises(ValueError, match="first sampled comparison failure"):
            sampled.observe(args, parent, packages, owner)
        assert seen == list(sampled.TICKS)[:list(sampled.TICKS).index(first_failure) + 1]
        assert receipt["frames_submitted"] == receipt["frames_captured"] + 1
    else:
        sampled.observe(args, parent, packages, owner)
        assert seen == list(sampled.TICKS) and receipt["frames_submitted"] == receipt["frames_captured"] == 4
        assert receipt["status"] == "passed" and receipt["native"]["raw_capture_bytes"] == sampled.RAW_BYTES
    assert receipt["native"]["setup_seconds"] == 1 and receipt["native"]["setup_started_before_authentication"]


def test_sampled_late_setup_stops_before_first_reader(tmp_path, monkeypatch):
    clock = [0.]
    monkeypatch.setattr(sampled.time, "monotonic", lambda: clock[0])
    parent = {"sampled_init": sampled.new_receipt()}
    def authenticate(*args):
        clock[0] = 21.
    monkeypatch.setattr(sampled, "authenticate", authenticate)
    monkeypatch.setattr(sampled.session, "_capture_session", lambda *a, **k: pytest.fail("late setup must stop before startup"))
    with pytest.raises(ValueError, match="setup deadline"):
        sampled.observe(SimpleNamespace(out=tmp_path), parent, {}, owner)
    assert parent["sampled_init"]["frames_submitted"] == 0


@pytest.mark.parametrize("operation", ["startup", "render/readback/comparison", "comparison", "shutdown"])
def test_sampled_real_pipe_deadline_controls_keep_first_bytes(tmp_path, monkeypatch, operation):
    reader, package, processes = protocol_reader(tmp_path, monkeypatch)
    clock = [0.]
    monkeypatch.setattr(sampled.session.time, "monotonic", lambda: clock[0])
    real_queue = sampled.session.queue.Queue
    class ControlledClockQueue(real_queue):
        def get(self, *args, **kwargs):
            result = super().get(*args, **kwargs)
            if isinstance(result, str):
                event = json.loads(result)["event"]
                if (operation, event) in (("startup", "ready"), ("render/readback/comparison", "rendered"), ("shutdown", "shutdown")):
                    clock[0] += 31 if event == "ready" else 11
            return result
    monkeypatch.setattr(sampled.session.queue, "Queue", ControlledClockQueue)
    receipt = sampled.new_receipt()
    def compare(*args):
        if operation == "comparison":
            clock[0] += 11
        return {"protocol_only": True}
    folder = tmp_path / "capture"
    with pytest.raises(ValueError, match="deadline expired"):
        sampled.session._capture_session(reader, package, (0, 1), folder, receipt, compare,
            frame_limit=4, extent=(512, 512), validation=True, deadline=240,
            startup_seconds=30, frame_seconds=10, shutdown_seconds=10,
            cleanup_seconds=.2, graceful_quit_seconds=.1)
    assert receipt["failure_session"]["deadline_operation"] == ("render/readback/comparison" if operation == "comparison" else operation)
    assert processes[0].returncode == 0
    if operation in ("comparison", "render/readback/comparison"):
        assert (folder / "tick_0.rgba32f").read_bytes() == b"protocol-only first bytes"
        assert "render 1" not in (folder / "stderr.log").read_text()


def test_sampled_native_error_precedes_evidence_error(tmp_path, monkeypatch):
    parent = {"sampled_init": sampled.new_receipt()}
    def observe(*args):
        raise ValueError("first sampled native failure")
    def save(*args):
        raise OSError("sampled evidence unavailable")
    monkeypatch.setattr(sampled, "observe", observe)
    monkeypatch.setattr(sampled, "save_evidence", save)
    with pytest.raises(ValueError, match="first sampled native failure"):
        sampled.run(SimpleNamespace(out=tmp_path), parent, {}, owner)
    assert parent["sampled_init"]["failure"]["message"] == "first sampled native failure"
    assert parent["sampled_init"]["evidence_save_error"]["message"] == "sampled evidence unavailable"


@pytest.mark.parametrize("failure", [None, "r3", "sampled"])
def test_combined_caller_keeps_old_gate_and_requires_new_gate(tmp_path, monkeypatch, failure):
    monkeypatch.setattr(owner.sys, "platform", "win32")
    monkeypatch.setattr(owner, "prepare", lambda *a: (None, {}, None))
    receipt = dict(sessions=[], frames_submitted=0, frames_captured=0)
    seen = []
    def prepare(*args):
        receipt["sampled_init"] = sampled.new_receipt()
        return {}
    def original(*args):
        seen.append("r3")
        receipt["native"] = {}
        if failure == "r3":
            raise ValueError("first old gate failure")
        receipt.update(sessions=[{}] * 4, frames_submitted=8, frames_captured=8)
    def added(*args):
        seen.append("sampled")
        if failure == "sampled":
            raise ValueError("first new gate failure")
        receipt["sampled_init"].update(status="passed", sessions=[{}] * 3, frames_submitted=4, frames_captured=4)
    monkeypatch.setattr(sampled, "prepare", prepare)
    monkeypatch.setattr(owner, "observe", original)
    monkeypatch.setattr(owner, "save_evidence", lambda *a: None)
    monkeypatch.setattr(sampled, "run", added)
    if failure:
        with pytest.raises(ValueError, match="first (old|new) gate failure"):
            owner.run(SimpleNamespace(out=tmp_path), receipt)
        assert seen == (["r3"] if failure == "r3" else ["r3", "sampled"])
        assert receipt["r3_status"] == ("stopped" if failure == "r3" else "passed")
    else:
        owner.run(SimpleNamespace(out=tmp_path), receipt)
        assert receipt["frames_submitted"] == receipt["frames_captured"] == 8
        assert receipt["totals"] == dict(frames_submitted=12, frames_captured=12, sessions=7, raw_capture_bytes=224231424)
