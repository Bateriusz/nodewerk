"""Portable receipt and source-oracle controls for the hosted retained pair."""

import json
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import payload
import product_plan as pp
import retained_geometry_native as native
from retained_geometry_native import pair, ref


def test_retained_geometry_payload_rejects_foreign_or_resealed_bytes(tmp_path, monkeypatch):
    plan = pp.make("pull_request", ["tests/test_nw06_retained_geometry_recipe.py"], "a"*40, "b"*40, "c"*40)
    for key, value in {"GITHUB_REPOSITORY": "example/nodewerk", "GITHUB_RUN_ID": "42",
                       "GITHUB_RUN_ATTEMPT": "1", "PLAN": json.dumps(plan)}.items():
        monkeypatch.setenv(key, value)
    context = native.identity(plan)
    assert context["repository"] == "example/nodewerk" and not plan["share_common_reader"]
    for altered in ({**plan, "retained_geometry_pair": False}, {**plan, "hosted_render_policy": "foreign"},
                    {**plan, "delivery": "gpu"}, {**plan, "jobs": {**plan["jobs"], pp.NATIVE_RASTER_BASE: False}}):
        with pytest.raises(ValueError):
            native.identity(altered)
    role = pp.RETAINED_GEOMETRY_ROLE
    observation = tmp_path / "observation.json"
    observation.write_text("synthetic original")
    binding = payload.bind(tmp_path, plan, role)
    seal = tmp_path / payload.FILE
    seal.write_text(json.dumps(binding))
    monkeypatch.setattr(payload, "check", lambda selected: selected == plan)
    monkeypatch.setattr(sys, "argv", ["payload.py", "verify", role, str(tmp_path), "--expected", pp.digest(binding)])
    payload.main()
    for env, bad in (("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_RUN_ID", "43"),
                     ("GITHUB_REPOSITORY", "foreign/nodewerk")):
        with monkeypatch.context() as scoped:
            scoped.setenv(env, bad)
            with pytest.raises(ValueError, match="payload identity"):
                payload.main()
    with monkeypatch.context() as scoped:
        scoped.setenv("PLAN", json.dumps({**plan, "tree": "d"*40}))
        with pytest.raises(ValueError, match="payload identity"):
            payload.main()
    observation.write_text("synthetic changed")
    seal.write_text(json.dumps(payload.bind(tmp_path, plan, role)))
    with pytest.raises(ValueError, match="payload identity"):
        payload.main()
    observation.unlink()
    with pytest.raises(ValueError, match="empty artifact"):
        payload.main()


def test_retained_geometry_accepts_zero_tick_stages_and_checks_elapsed_bounds():
    stages = [
        ("setup and source admission", 30, 4.734),
        ("ready and INIT readback", 60, 0.328),
        ("frame 0 tick 0", 10, 0.031),
        ("frame 1 tick 634587", 10, 0.0),
        ("frame 2 tick 705096", 10, 0.0),
        ("frame 3 tick 0", 10, 0.016),
        ("normal shutdown", 10, 0.031),
    ]
    record = {"elapsed_before_seal_seconds": 5.2, "stages": [
        {"name": name, "limit_seconds": limit, "elapsed_seconds": elapsed} for name, limit, elapsed in stages]}
    native.verify_stages(record)
    assert not native.elapsed(0.0, 10)
    for bad in (-0.001, float("nan"), float("inf"), 10.001, 0.5):
        record["stages"][3]["elapsed_seconds"] = bad
        with pytest.raises(ValueError, match="stage deadlines"):
            native.verify_stages(record)


def synthetic_frames(folder, oracle):
    adapter = {"adapter_vendor_id": 0x1414, "adapter_device_id": 0x8c, "adapter_subsystem_id": 0,
               "adapter_luid_low": 7, "adapter_luid_high": 0, "adapter_is_software": True,
               "driver_version": "1.2.3.4", "windows_build_number": 26100}
    stats_identity = {"package_sha256": "a"*64, "adapter_identity_queried": True, **adapter}
    events = [{"event": "ready", **stats_identity}, {"event": "retained-init", "ok": True}]
    init_roles = {}
    for name in ref.INIT_FILES:
        if name in oracle["indices"]:
            raw = b"".join(struct.pack("<I", i) for i in oracle["indices"][name])
        elif name == "attributes.bin":
            raw = b"".join(struct.pack("<8f", *row[:7], 0) for row in oracle["attributes"])
        else:
            raw = b"".join(struct.pack("<8f", *row) for row, _ in oracle["vertices"][name])
        (folder / name).write_bytes(raw)
        init_roles[name] = {"bytes": len(raw), "sha256": pair.digest(raw), "checked": True}
    captures = []
    image = struct.pack("<4f", 0.1, 0.2, 0.3, 1) * (ref.IMAGE_BYTES // 16)
    for i, frame in enumerate(oracle["frames"]):
        tick = frame["tick"]
        row = {"tick": tick, "checked": True, "adapter": adapter}
        stats = {**stats_identity, "fence_retired": True, "session_renders": i + 1, "frames_rendered": i + 1,
                 "width": ref.EXTENT[0], "height": ref.EXTENT[1], "post_initialization_allocation_violation": False}
        pose = b"".join(struct.pack("<16f", *pose) for pose in frame["rows"])
        for role, name, raw in (("pose", f"pose_{i}.bin", pose), ("image", f"frame_{i}_tick_{tick}.rgba32f", image),
                                ("stats", f"frame_{i}_stats.json", pair.encoded(stats))):
            (folder / name).write_bytes(raw)
            row.update({role: name, role+"_sha256": pair.digest(raw), role+"_bytes": len(raw)})
        captures.append(row)
        events.append({"event": "rendered", "ok": True, "tick": tick, "capture": True, "stats": True, "exit_code": 0})
    events.append({"event": "shutdown", "ok": True, "fence_retired": True, "session_renders": len(captures)})
    return {"package_sha256": stats_identity["package_sha256"], "adapter": adapter, "init_roles": init_roles,
            "captures": captures, "events": events, "event_lines": [json.dumps(row) for row in events]}


@pytest.mark.parametrize("mutation", ["wrong-init", "wrong-fence", "wrong-reentry", "wrong-warp"])
def test_retained_geometry_receiver_replays_raw_oracle_after_resealing(tmp_path, mutation):
    oracle = ref.make_reference(ref.neutral_document())
    record = synthetic_frames(tmp_path, oracle)
    assert native.verify_frames(tmp_path, record, oracle) == record["adapter"]
    last = record["captures"][-1]
    if mutation == "wrong-warp":
        record["events"][0]["adapter_luid_low"] = 0
        record["event_lines"][0] = json.dumps(record["events"][0])
    elif mutation == "wrong-init":
        path = tmp_path / "receiver_indices.bin"
        data = bytearray(path.read_bytes())
        struct.pack_into("<I", data, 0, 9)
        path.write_bytes(data)
        record["init_roles"][path.name]["sha256"] = pair.digest(data)
    else:
        role = "stats" if mutation == "wrong-fence" else "image"
        path = tmp_path / last[role]
        if role == "stats":
            stats = json.loads(path.read_bytes())
            stats["fence_retired"] = False
            data = pair.encoded(stats)
        else:
            data = struct.pack("<f", .9) + path.read_bytes()[4:]
        path.write_bytes(data)
        last[role+"_sha256"] = pair.digest(data)
    with pytest.raises(ValueError, match={
        "wrong-init": "topology/index", "wrong-fence": "did not retire",
        "wrong-reentry": "tick-zero re-entry", "wrong-warp": "not queried Windows WARP",
    }[mutation]):
        native.verify_frames(tmp_path, record, oracle)
