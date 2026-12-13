"""Neutral anchor, transport and route controls; no simulated native success."""
from copy import deepcopy
import json
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import payload
import point_shadow_native as native
import point_shadow_reference as ref
import product_plan as pp
from test_ci_product_plan import plan, states


def synthetic_frame(oracle, arm="selected"):
    raw = bytearray(struct.pack("<4f", 0, 0, 0, 1) * (ref.EXTENT[0] * ref.EXTENT[1]))
    for row in oracle["anchors"]:
        x, y = row["pixel"]
        struct.pack_into("<4f", raw, (y * ref.EXTENT[0] + x) * 16, *row[arm], 1)
    return raw


def test_frozen_neutral_controls_reject_stale_global_off_and_deleted_geometry(tmp_path):
    oracle = ref.reference()
    for arm in native.ARMS:
        assert ref.compare(bytes(synthetic_frame(oracle, arm)), arm, oracle)["checked_pixels"] == 3
    for control in oracle["rejected_controls"]:
        raw = synthetic_frame(oracle)
        row = oracle["anchors"][control["anchor"]]
        x, y = row["pixel"]
        struct.pack_into("<3f", raw, (y * ref.EXTENT[0] + x) * 16, *row[control["donor"]])
        with pytest.raises(ValueError, match="frozen source RGB"):
            ref.compare(bytes(raw), "selected", oracle)
    # The original frozen Common scene has 80 unclamped HDR pixels. Its CPU
    # frame must pass the same film-domain check as native readback, while the
    # default normalized raster reader continues to reject it.
    document, root = ref.parsed(ref.sources()["stock"])
    values, _, _ = ref.film.FrameOracle(document, root).sample(ref.TICK)
    raw = struct.pack("<" + "f" * len(values), *values)
    assert sum(any(v > 1 for v in values[i:i+3]) for i in range(0, len(values), 4)) == 80
    assert ref.compare(raw, "stock", oracle)["checked_pixels"] == 3
    path = tmp_path / "linear-film.rgba32f"
    path.write_bytes(raw)
    assert native.native.scan_capture(path, extent=ref.EXTENT, linear_rgb=True)["maximum_rgb"] > 1
    with pytest.raises(ValueError, match="out-of-range"):
        native.native.scan_capture(path, extent=ref.EXTENT)
    for bad in (float("nan"), float("inf"), -1.):
        raw = synthetic_frame(oracle)
        struct.pack_into("<f", raw, 0, bad)
        with pytest.raises(ValueError, match="nonfinite"):
            ref.compare(bytes(raw), "selected", oracle)
    raw = synthetic_frame(oracle)
    struct.pack_into("<f", raw, 12, .5)
    with pytest.raises(ValueError, match="nonopaque"):
        ref.compare(bytes(raw), "selected", oracle)
    with pytest.raises(ValueError, match="incomplete"):
        ref.compare(bytes(synthetic_frame(oracle))[:-16], "selected", oracle)


def test_frozen_oracle_is_stable_across_valid_last_bit_cpu_variations(monkeypatch):
    original = ref.reference()
    sample = ref.film.FrameOracle.sample
    def perturbed(self, tick):
        result = sample(self, tick)
        pixels = list(result[0])
        for i in range(len(pixels)):
            if i % 4 != 3:
                pixels[i] += 1e-14
        return (pixels, *result[1:])
    monkeypatch.setattr(ref.film.FrameOracle, "sample", perturbed)
    assert ref.encoded(ref.reference()) == ref.encoded(original)


def test_caster_route_requires_closed_payload_but_does_not_run_authored_source():
    for path in ("tools/film_point_shadow_casters.py", "tools/ci/point_shadow_native.py",
                 "tests/test_ci_point_shadow_native.py", "tools/nw13_scene.py", ref.FIXTURE,
                 "src/player/package_player.cpp"):
        current = plan([path])
        assert current["point_shadow_pair"] and current["jobs"][pp.NATIVE_RASTER_BASE]
        assert current["verification_policy"] == "engine-only-v1" and current["delivery"] == "none"
        successful = states(current)
        pp.verdict(current, successful)
        for member in ("point_shadow", "point_shadow_id"):
            missing = deepcopy(successful)
            del missing[pp.NATIVE_RASTER_BASE]["outputs"][member]
            with pytest.raises(ValueError, match="point_shadow"):
                pp.verdict(current, missing)
    assert not plan(["samples/nw45-stairwell/end-gallery.nwgraph"])["point_shadow_pair"]
    assert "point_shadow_pair" not in plan([], event="workflow_dispatch", profile="film-small")
    fixture_only = plan([ref.FIXTURE])
    assert not fixture_only["groups"]["core"] and not fixture_only["routing_error"]
    assert not fixture_only["targets"] and not fixture_only["release_samples"]


def test_caster_payload_rejects_foreign_attempt_source_and_resealed_bytes(tmp_path, monkeypatch):
    current = plan(["tools/ci/point_shadow_native.py"])
    for key, value in {"GITHUB_REPOSITORY": "example/nodewerk", "GITHUB_RUN_ID": "42",
                       "GITHUB_RUN_ATTEMPT": "1", "PLAN": json.dumps(current)}.items():
        monkeypatch.setenv(key, value)
    assert native.identity(current)["repository"] == "example/nodewerk"
    for bad in ({**current, "point_shadow_pair": False}, {**current, "delivery": "gpu"},
                {**current, "jobs": {**current["jobs"], pp.NATIVE_RASTER_BASE: False}}):
        with pytest.raises(ValueError):
            native.identity(bad)
    file = tmp_path / "observation.json"
    file.write_text("explicit synthetic custody control")
    binding = payload.bind(tmp_path, current, pp.POINT_SHADOW_ROLE)
    (tmp_path / payload.FILE).write_text(json.dumps(binding))
    monkeypatch.setattr(payload, "check", lambda _: None)
    monkeypatch.setattr(sys, "argv", ["payload.py", "verify", pp.POINT_SHADOW_ROLE, str(tmp_path),
                                     "--expected", pp.digest(binding)])
    payload.main()
    for env, bad in (("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_RUN_ID", "43"),
                     ("GITHUB_REPOSITORY", "foreign/nodewerk")):
        with monkeypatch.context() as scoped:
            scoped.setenv(env, bad)
            with pytest.raises(ValueError, match="payload identity"):
                payload.main()
    file.write_text("resealed different observation")
    (tmp_path / payload.FILE).write_text(json.dumps(payload.bind(tmp_path, current, pp.POINT_SHADOW_ROLE)))
    with pytest.raises(ValueError, match="payload identity"):
        payload.main()


def test_point_shadow_receiver_reads_strict_program_and_event_arrays(tmp_path):
    programs = [{"slot": 1, "entry": "CSMain", "hlsl_sha256": "a" * 64,
                 "windows_dxil_sha256": "b" * 64, "canonical_ir_sha256": "c" * 64}]
    events = [{"event": "ready", "adapter_is_software": True},
              {"event": "rendered", "ok": True, "tick": 0},
              {"event": "shutdown", "ok": True, "fence_retired": True, "session_renders": 1}]
    for name, rows in (("programs.json", programs), ("events.json", events)):
        path = tmp_path / name
        path.write_bytes(ref.encoded(rows))
        assert native.read_records(path) == rows
        with pytest.raises(ValueError, match="expected a JSON object"):
            native.object_json(path.read_bytes())
        for invalid, message in ((b'{"records": []}', "JSON array of records"),
                                 (b'[{"record": {}}, null]', "JSON array of records"),
                                 (b'[{"nested": {"slot": 1, "slot": 2}}]', "duplicate JSON key"),
                                 (b'[{"elapsed": NaN}]', "nonfinite JSON number"),
                                 (b'[{"elapsed": 1e309}]', "nonfinite JSON number")):
            path.write_bytes(invalid)
            with pytest.raises(ValueError, match=message):
                native.read_records(path)


def test_observed_compiler_binding_rejects_substituted_or_relocated_libraries(tmp_path, monkeypatch):
    tools = {}
    for role, name in (("dxc", "dxc.exe"), ("reader", "reader.exe"), ("nw02", "nw02.exe"),
                       ("dxcompiler.dll", "dxcompiler.dll"), ("dxil.dll", "dxil.dll")):
        path = tmp_path / name
        path.write_bytes(name.encode())
        tools[role] = dict(path=str(path), sha256=ref.digest(path.read_bytes()))
    monkeypatch.setattr(native, "retained_binding", lambda *a: {
        "tools": deepcopy({k: tools[k] for k in ("dxc", "reader", "nw02")})})
    observed = {"files": {name: tools[name] for name in native.DXC_COMPONENTS[1:]}}
    bound = native.binding(None, None, observed, {})
    native.process_budget.verify_tools(bound["tools"])
    for name in native.DXC_COMPONENTS[1:]:
        path = Path(tools[name]["path"])
        original = path.read_bytes()
        path.write_bytes(b"substituted compiler component")
        with pytest.raises(ValueError, match="changed during observation"):
            native.process_budget.verify_tools(bound["tools"])
        path.write_bytes(original)
        altered = deepcopy(observed)
        altered["files"][name]["path"] = str(tmp_path / "other" / name)
        with pytest.raises(ValueError, match="outside the observed compiler distribution"):
            native.binding(None, None, altered, {})


def test_complete_payload_hash_and_install_share_evidence_deadline(tmp_path, monkeypatch):
    current = plan(["tools/ci/point_shadow_native.py"])
    for key, value in {"GITHUB_REPOSITORY": "example/nodewerk", "GITHUB_RUN_ID": "42",
                       "GITHUB_RUN_ATTEMPT": "1"}.items():
        monkeypatch.setenv(key, value)
    (tmp_path / "observation.json").write_text("synthetic deadline control")
    clock = [0.]
    monkeypatch.setattr(native.time, "monotonic", lambda: clock[0])
    deadline = lambda: native.process_budget.Deadline(20., "evidence")
    expected = payload.bind(tmp_path, current, native.ROLE)
    assert native.seal_payload(tmp_path, current, deadline()) == pp.digest(expected)
    assert json.loads((tmp_path / payload.FILE).read_bytes()) == expected
    (tmp_path / payload.FILE).unlink()
    original_bind, original_install = payload.bind, native.process_budget.install_receipt
    def late_hash(*args):
        result = original_bind(*args)
        clock[0] = 21.
        return result
    with monkeypatch.context() as scoped:
        scoped.setattr(payload, "bind", late_hash)
        with pytest.raises(ValueError, match="deadline expired"):
            native.seal_payload(tmp_path, current, deadline())
    assert not (tmp_path / payload.FILE).exists()
    clock[0] = 0.
    def late_install(*args):
        original_install(*args)
        clock[0] = 21.
    monkeypatch.setattr(native.process_budget, "install_receipt", late_install)
    with pytest.raises(ValueError, match="deadline expired"):
        native.seal_payload(tmp_path, current, deadline())
    assert not (tmp_path / payload.FILE).exists()
