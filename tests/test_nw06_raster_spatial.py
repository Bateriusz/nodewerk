"""Raster v3 source and real shader controls for the approved exact domain."""
from pathlib import Path
from types import SimpleNamespace
import json
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_raster as raster
import nw06_raster_spatial as spatial
from offline_shader_pack import validate_dxil_container


def recipe():
    return {"version": 1, "pool_extent": [17, 13], "input_gain_code": 256,
            "passes": [{"offsets_q2": [[-10, 0], [-2, 0], [6, 0], [14, 0]], "weight_code": 91},
                       {"offsets_q2": [[-3, 0], [3, 0], [0, -3], [0, 3]], "weight_code": 102}],
            "subtract_rgb8": [11, 23, 37], "output_gain_code": 192}


def test_recipe_preserves_order_and_admits_declared_endpoints():
    raw = recipe()
    raw.update(pool_extent=[1, 8192], input_gain_code=0, output_gain_code=65535,
               subtract_rgb8=[0, 255, 128])
    raw["passes"][0] = {"offsets_q2": [[-32768, 32767]] * 4, "weight_code": 255}
    raw["passes"][1]["weight_code"] = 0
    admitted = spatial.read_recipe(raw)
    assert admitted.pool_extent == (1, 8192)
    assert admitted.input_gain_code == 0 and admitted.output_gain_code == 65535
    assert admitted.subtract_rgb8 == (0, 255, 128)
    assert admitted.passes[0] == spatial.TapPass(((-32768, 32767),) * 4, 255)
    assert admitted.passes[1].weight_code == 0
    raw["passes"][0]["offsets_q2"][0][0] = 0
    assert admitted.passes[0].offsets_q2[0][0] == -32768


@pytest.mark.parametrize("path,value", [
    (("version",), True), (("version",), 2), (("version",), 1.0),
    (("pool_extent",), [0, 1]), (("pool_extent",), [1, 8193]),
    (("pool_extent",), [True, 1]), (("pool_extent",), [1, 2, 3]),
    (("input_gain_code",), -1), (("input_gain_code",), 65536),
    (("output_gain_code",), False), (("output_gain_code",), 0.5),
    (("subtract_rgb8",), [0, 0, 256]), (("subtract_rgb8",), [0, -1, 0]),
    (("passes",), []), (("passes",), {}), (("passes",), [None]),
    (("passes", 0, "weight_code"), 256), (("passes", 0, "weight_code"), True),
    (("passes", 0, "offsets_q2"), [[0, 0]] * 3),
    (("passes", 0, "offsets_q2"), [[0, 0]] * 5),
    (("passes", 0, "offsets_q2", 0), [-32769, 0]),
    (("passes", 0, "offsets_q2", 0), [0, 32768]),
    (("passes", 0, "offsets_q2", 0), [0, 1.0]),
])
def test_recipe_rejects_outside_the_frozen_integer_domain(path, value):
    raw = recipe()
    row = raw
    for key in path[:-1]:
        row = row[key]
    row[path[-1]] = value
    with pytest.raises(ValueError, match="raster rgb_filter"):
        spatial.read_recipe(raw)


@pytest.mark.parametrize("mutation", ["missing", "unknown", "duplicate", "nonfinite", "too-many-passes"])
def test_strict_text_and_record_controls(mutation):
    raw = recipe()
    if mutation == "missing":
        del raw["subtract_rgb8"]
    elif mutation == "unknown":
        raw["history"] = 1
    elif mutation == "too-many-passes":
        raw["passes"] = raw["passes"][:1] * 4097
    text = json.dumps(raw)
    if mutation == "duplicate":
        text = text.replace('"version": 1', '"version": 1, "version": 1')
    elif mutation == "nonfinite":
        text = text.replace('"input_gain_code": 256', '"input_gain_code": NaN')
    with pytest.raises(ValueError, match="raster rgb_filter"):
        spatial.read_recipe(raster.strict_json(text, "rgb_filter"))


@pytest.mark.parametrize("entry", ["RasterSpatialSeedCS", "RasterSpatialTapCS", "RasterOutputCS"])
def test_real_spatial_shader_stays_on_common_cs60(tmp_path, entry):
    dxc = compiler.resolve_dxc()
    if dxc is None:
        pytest.skip("real spatial shader compilation requires DXC")
    scene = SimpleNamespace(rgb_filter=spatial.read_recipe(recipe()), width=64, height=48,
                            viewport=(8, 0, 48, 48), layers=(), duration=48000)
    source = spatial.seed(scene) if entry == "RasterSpatialSeedCS" else (
        spatial.tap(scene, 1) if entry == "RasterSpatialTapCS" else spatial.output(scene))
    hlsl, dxil = tmp_path / "spatial.hlsl", tmp_path / "spatial.dxil"
    hlsl.write_text(source)
    result = subprocess.run([str(dxc), "-T", "cs_6_0", "-E", entry, "-HV", "2021", "-O2",
                             "-Qstrip_reflect", "-Qstrip_debug", "-Fo", str(dxil), str(hlsl)],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    checked = validate_dxil_container(dxil.read_bytes(), allow_test_container=False,
                                      reject_debug_reflection=True)
    assert checked["shader_model"] == "cs_6_0" and checked["feature_flags"] == 0
