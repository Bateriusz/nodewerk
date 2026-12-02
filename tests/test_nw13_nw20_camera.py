"""NW-20 camera input is exercised through the unchanged NW-18 scene compiler.

The synthetic object is only a camera-contract fixture, not a reconstruction
of the source geometry or a production artifact.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import nw13_scene  # noqa: E402
from schema_validator import validate_instance  # noqa: E402


def test_nw20_reference_camera_through_existing_scene_compiler():
    report = json.loads((ROOT / "docs/nw20/pilot-semantics.json").read_text(encoding="utf-8"))
    model = report["model"]
    original = json.loads((ROOT / "docs/nw20/pilot-camera.json").read_text(encoding="utf-8"))
    start, end = original["start_tick"], original["end_tick"]
    clock = model["clock"]
    assert start == (48 * 65536 * 48000 + clock - 1) // clock
    assert end == (64 * 65536 * 48000 + clock - 1) // clock
    # Isolate the original shot on a local timeline without re-authoring it.
    shot = copy.deepcopy(original)
    shot["start_tick"], shot["end_tick"] = 0, end - start
    for channel in ("position_track", "target_track"):
        for key in shot[channel]["keys"]:
            key["tick"] -= start
    document = {
        "format": "nw13.scene", "version": 1, "tick_rate_hz": 48000,
        "duration_ticks": end - start,
        "bounds": {"minimum": [-32, -32, -32], "maximum": [32, 32, 32]},
        "materials": [{"id": "diagnostic", "base_color": [1, 1, 1],
                       "roughness": 1, "metallic": 0, "specular": 0}],
        "lights": [],
        "objects": [{"id": "diagnostic", "geometry": "diagnostic",
                     "material": "diagnostic",
                     "transform": {"position": [0, 0, 0], "rotation": [0, 0, 0],
                                   "scale": [1, 1, 1]}}],
        "cameras": [{"id": "main", "shots": [shot]}],
        "cuts": [], "cues": [],
    }
    schema = json.loads((ROOT / "schemas/nw13-scene.v1.json").read_text(encoding="utf-8"))
    validate_instance(document, schema, schema)
    scene = nw13_scene.compile_scene(document)
    # Independent evaluation from the source clock and mathematical controls.
    # Sample off-grid ticks as well as the first and final visible sample.
    ticks = sorted(set(range(0, end - start, 137)) | {end - start - 1})
    base_y = model["camera"]["baseRotationTurns"][1]
    for tick in ticks:
        u = ((tick + start) * clock / (65536 * 48000) - 48) / 16
        pitch = math.tau * (-.1 * (1 - u))
        yaw = math.tau * (base_y + .25 * u)
        # Source forward transformed to Nodewerk coordinates by reflecting X.
        forward = (-math.sin(yaw) * math.cos(pitch),
                   -math.sin(pitch),
                   math.cos(yaw) * math.cos(pitch))
        target = (2 * u, 0, 0)
        distance = 30 - 25 / (2 - u)
        position = tuple(t - distance * f for t, f in zip(target, forward))
        camera = nw13_scene.camera_state(scene, tick)
        assert math.dist(camera.position, position) < .0001
        assert math.dist(camera.target, target) < .0001
        assert math.dist(camera.forward, forward) < .0001
        assert camera.fov_degrees == pytest.approx(math.degrees(2 * math.atan(1 / 1.5)))
        assert (camera.near, camera.far) == (.125, 1024)
