"""Portable checks of the isolated NW-17 witness, not native execution evidence."""
from dataclasses import replace
import json
from pathlib import Path
import struct
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nw17_common_witness as witness


@pytest.fixture(scope="module")
def inputs():
    return witness.derive()


@pytest.fixture(scope="module")
def references(inputs):
    return tuple(witness.reference(inputs, tick) for tick in (witness.TICK, witness.FOREIGN_TICK))


def rgba32(values):
    return struct.pack(f"<{len(values)}f", *values)


def test_exact_stock_editable_route_and_source_authority(inputs):
    assert witness.digest(inputs.scene) == "158bd00bfed87d8fdc04f0816b890b7724f550f6f9b7d3b00d8121750f0597ed"
    assert inputs.scene[:4] == b"NFS1"
    assert not any(node.history for node in inputs.graph.nodes.values())
    assert witness.digest(inputs.graph_text.encode()) == inputs.graph_sha256
    assert inputs.graph.settings["nw05_output_width"] == "48"
    assert inputs.graph.settings["nw05_output_height"] == "27"
    assert b"nw05_output_width 1920" in (witness.ROOT / witness.SOURCE).read_bytes()
    assert 126 == struct.unpack_from("<I", inputs.scene, 8)[0]  # 126 physical records, not an easier tiny scene
    assert (inputs.max_abs, inputs.rmse) == (1 / 16, 1 / 80)


def test_source_recipe_rejects_foreign_dimensions_and_changed_graph(tmp_path):
    recipe_path, graph_path = (tmp_path / name for name in (witness.RECIPE, witness.SOURCE))
    recipe_path.parent.mkdir(parents=True)
    graph_path.parent.mkdir(parents=True)
    graph_path.write_bytes((witness.ROOT / witness.SOURCE).read_bytes() + b"\n")
    recipe = json.loads((witness.ROOT / witness.RECIPE).read_bytes())
    recipe_path.write_text(json.dumps(recipe), encoding="utf-8")
    with pytest.raises(witness.WitnessError, match="production-source-hash"):
        witness.derive(tmp_path)
    recipe["witness"]["extent"] = [27, 48]  # same pixels/bytes does not satisfy the graph
    recipe_path.write_text(json.dumps(recipe), encoding="utf-8")
    with pytest.raises(witness.WitnessError, match="recipe-contract"):
        witness.derive(tmp_path)


def test_reference_is_nontrivial_and_same_shape_foreign_resists_both_gates(references):
    expected, foreign = references
    assert len(set(zip(expected[::4], expected[1::4], expected[2::4]))) > 300
    assert min(expected) > 0.20 and max(expected[::4]) > 0.60
    assert (local := witness._rgb_error(foreign, expected))[0] > 0.50
    assert local[1] > 0.04


@pytest.fixture
def probe(inputs, references):
    expected, foreign = references
    instructions = tuple(opcode for opcode, _ in witness._expected_frame())
    proof = witness.PackageProof("1234" * 16, instructions)
    stats = {"package_sha256": proof.sha256, "width": 48, "height": 27, "frames_rendered": 1,
             "frames_presented": 0, "fence_retired": True, "using_aliased_plan": False,
             "frame_instructions": list(instructions), "unrelated_raw_field": "PRIVATE_MUST_NOT_ESCAPE"}
    return dict(raw=rgba32(expected), stats=stats, exit_code=0, tick=800,
                proof=proof, inputs=inputs, expected=expected, foreign=foreign)


def test_checker_numerical_unit_control_not_a_native_pass(probe):
    row = witness.verify_capture(**probe)
    assert row["extent"] == [48, 27] and row["tick"] == 800
    assert row["capture_bytes"] == 20736 and row["rgb_max_abs"] < 1e-7
    assert row["foreign_rgb_rmse"] > 0.04 and "PRIVATE_MUST_NOT_ESCAPE" not in repr(row)
    # Model a small bounded independent floating-point difference, without claiming native data.
    probe["raw"] = rgba32(tuple(v + .001 if i % 4 != 3 else v for i, v in enumerate(probe["expected"])))
    assert witness.verify_capture(**probe)["rgb_rmse"] == pytest.approx(.001, abs=1e-7)


@pytest.mark.parametrize("field,value,reason", [
    ("package_sha256", "0" * 64, "loaded-package"),
    ("width", 27, "native-extent-or-frame-count"),
    ("height", "27", "native-extent-or-frame-count"),
    ("frames_rendered", True, "native-extent-or-frame-count"),
    ("frames_rendered", 0, "native-extent-or-frame-count"),
    ("frames_presented", 1, "native-extent-or-frame-count"),
    ("fence_retired", False, "native-retirement"),
    ("fence_retired", 1, "native-retirement"),
    ("using_aliased_plan", True, "native-retirement"),
    ("frame_instructions", ["frame.dispatch", "frame.present"], "native-schedule"),
])
def test_metadata_negatives(probe, field, value, reason):
    probe["stats"][field] = value
    with pytest.raises(witness.WitnessError, match=reason):
        witness.verify_capture(**probe)


@pytest.mark.parametrize("case,reason", [
    ("short", "capture-size"), ("long", "capture-size"), ("alpha", "nonopaque-alpha"),
    ("nan", "nonfinite-or-invalid-pixels"), ("inf", "nonfinite-or-invalid-pixels"),
    ("foreign", "pixel-difference"), ("channel-swap", "pixel-difference"),
    ("single-pixel", "pixel-difference"), ("aggregate", "pixel-difference"),
    ("flat", "pixel-difference"), ("bad-negative", "foreign-control-not-discriminating"),
    ("clock", "capture-clock"), ("exit", "native-exit"),
])
def test_raw_and_invocation_negatives(probe, case, reason):
    image = list(probe["expected"])
    if case == "short": probe["raw"] = probe["raw"][:-4]
    elif case == "long": probe["raw"] += b"\0" * 4
    elif case == "alpha": image[3] = 0
    elif case == "nan": image[0] = float("nan")
    elif case == "inf": image[1] = float("inf")
    elif case == "foreign": image = probe["foreign"]
    elif case == "channel-swap": image[0::4], image[2::4] = image[2::4], image[0::4]
    elif case == "single-pixel": image[0] += .10
    elif case == "aggregate": image[1::4] = (v + .03 for v in image[1::4])
    elif case == "flat": image = [.3, .3, .3, 1.] * (48 * 27)
    elif case == "bad-negative": probe["foreign"] = probe["expected"]
    elif case == "clock": probe["tick"] = 96000
    elif case == "exit": probe["exit_code"] = 50
    if case not in {"short", "long"}: probe["raw"] = rgba32(image)
    with pytest.raises(witness.WitnessError, match=reason):
        witness.verify_capture(**probe)


def test_freshness_stops_before_starting_any_process(tmp_path, monkeypatch):
    (tmp_path / "capture").mkdir()
    (tmp_path / "capture" / "tick_800.rgba32f").write_bytes(b"old")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("must not launch on stale path"))
    with pytest.raises(witness.WitnessError, match="stale-capture-path"):
        witness._fresh_capture(tmp_path / "preview.exe", tmp_path / "witness.nwp", tmp_path, 30)


def test_nonzero_and_deadline_have_no_frame_or_raw_output_override(tmp_path, monkeypatch):
    def failure(argv, **kwargs):
        assert argv[3:9] == ["--tick", "800", "--width", "48", "--height", "27"]
        assert argv[9] == "--allow-software-adapter" and "--visible" not in argv and "--session" not in argv
        assert kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL and kwargs["timeout"] == 30
        return subprocess.CompletedProcess(argv, 50)
    monkeypatch.setattr(subprocess, "run", failure)
    with pytest.raises(witness.WitnessError, match="native-exit") as error:
        witness._fresh_capture(tmp_path / "preview.exe", tmp_path / "witness.nwp", tmp_path, 30)
    assert error.value.exit_code == 50
    def timeout(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"], output="PRIVATE_MUST_NOT_ESCAPE")
    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(witness.WitnessError, match="fixture-process-deadline") as error:
        witness._fresh_capture(tmp_path / "preview.exe", tmp_path / "witness.nwp", tmp_path, 30)
    assert "PRIVATE_MUST_NOT_ESCAPE" not in str(error.value)


def test_json_rejects_ambiguous_runtime_state():
    with pytest.raises(witness.WitnessError, match="duplicate-json-field"):
        witness._json(b'{"fence_retired":false,"fence_retired":true}')
    with pytest.raises(witness.WitnessError, match="nonfinite-json"):
        witness._json(b'{"runtime_gpu_ms":NaN}')


def test_native_shape_is_explicit_not_inferred_from_returned_pixels():
    seq = witness._expected_frame()
    assert [a[1] for n, a in seq if n == "frame.dispatch"] == [("u32", 1), ("u32", 1), ("u32", 1), ("u32", 4)]
    assert seq[-1] == ("frame.present", (("resource_ref", 2),))
    assert [i for i, (n, _) in enumerate(seq) if n == "frame.barrier"] == [6, 8, 10, 12]
