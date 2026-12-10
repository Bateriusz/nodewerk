"""Vendor-independent checks of the exact native adapter camera inputs."""
from __future__ import annotations

import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import film_scene_table as wire
import nw03_compiler as compiler
import nw13_film as film
import nw13_scene as scenes


@pytest.fixture(scope="module")
def native_camera(tmp_path_factory):
    build = tmp_path_factory.mktemp("dlss-camera")
    cxx = shutil.which("c++") or shutil.which("clang++") or shutil.which("cl")
    assert cxx, "NW-17 camera tests require a C++20 compiler"
    exe = build / "dlss-camera-fixture.exe"
    source = str(ROOT / "tests/nw17_dlss_camera_fixture.cpp")
    if Path(cxx).stem.lower() == "cl":
        command = [cxx, "/nologo", "/std:c++20", "/W4", "/WX", f"/I{ROOT / 'src'}", source, f"/Fe:{exe}"]
    else:
        command = [cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", "-fno-exceptions", "-fno-rtti",
                   "-I" + str(ROOT / "src"), source, "-o", str(exe)]
    subprocess.run(command, cwd=build, check=True)

    def observe(blob, current, previous, *, extra=(), valid=True):
        path = build / "scene.nfs"
        path.write_bytes(blob)
        result = subprocess.run([str(exe), str(path), str(current), str(previous), *map(str, extra)],
                                capture_output=True, text=True, check=False)
        assert result.returncode == (0 if valid else 1), result.stderr
        if not valid:
            return None
        header, *rows = result.stdout.splitlines()
        reset, duration = map(int, header.split())
        keys = ("position", "up", "right", "forward", "lens", "view_to_clip", "clip_to_view",
                "clip_to_prev", "prev_to_clip")
        return {"reset": bool(reset), "duration": duration, **dict(zip(keys, (list(map(float, s.split())) for s in rows), strict=True))}

    return observe


def _document():
    graph = compiler.load_graph(ROOT / "productions/nw15/latchkey.nwgraph")
    return graph, compiler._reachable_shader_roots(graph)[0]


def _packed(graph, node):
    (_, recipes, bounds, scene, settings, _), _, _ = film.admit_film(graph, node)
    blob = film.packed_scene(scene, recipes, bounds, settings["rendering"]["epsilon"])
    assert wire.validate(blob)
    return scene, settings, blob


def _row_product(vec, matrix):
    return [sum(vec[i] * matrix[i * 4 + j] for i in range(4)) for j in range(4)]


def _world_to_clip(world, view):
    relative = [p - o for p, o in zip(world, view["position"], strict=True)]
    space = [sum(a * b for a, b in zip(relative, view[k], strict=True)) for k in ("right", "up", "forward")]
    return _row_product([*space, 1], view["view_to_clip"])


def _identity():
    return [int(i % 5 == 0) for i in range(16)]


def test_latchkey_camera_samples_follow_authored_presentation(native_camera):
    graph, node = _document()
    scene, settings, blob = _packed(graph, node)
    timing, _ = film.film_timing(scene, settings)
    boundaries = [event["presentation_tick"] for event in timing.events
                  if event["kind"] in ("freeze", "resume", "reverse")]
    ticks = sorted({0, 800, 1200, 1600, 100000, *boundaries, scene.duration_ticks,
                    *(shot.start_tick for shot in scene.shots), *(shot.end_tick - 1 for shot in scene.shots)})
    for tick in ticks:
        data = native_camera(blob, tick, tick)
        pose = scenes.camera_state(scene, tick)
        assert data["position"] == pytest.approx(pose.position, abs=1e-5)
        assert data["forward"] == pytest.approx(pose.forward, abs=1e-5)
        right = scenes._normalize(scenes._cross(pose.forward, pose.up))
        assert data["right"] == pytest.approx(right, abs=1e-5)
        assert data["up"] == pytest.approx(scenes._cross(right, pose.forward), abs=1e-5)
        assert data["lens"] == pytest.approx((pose.near, pose.far, math.radians(pose.fov_degrees), pose.aspect))
        assert data["clip_to_prev"] == _identity() and data["prev_to_clip"] == _identity()
        near, far, *_ = data["lens"]
        for depth, expected in ((near, 0), (far, 1)):
            clip = _row_product((0, 0, depth, 1), data["view_to_clip"])
            assert clip[2] / clip[3] == pytest.approx(expected, abs=2e-7)
            assert _row_product(clip, data["clip_to_view"]) == pytest.approx((0, 0, depth, 1), abs=1e-4)

    # The output matrices are between actual observations, not the fixed
    # History predecessor 1200 for current tick 1600.
    current = native_camera(blob, 1600, 800)
    assert not current["reset"]
    previous = native_camera(blob, 800, 800)
    history = native_camera(blob, 1600, 1200)
    assert current["clip_to_prev"] != history["clip_to_prev"]
    original = _world_to_clip((0, 0, 0), current)
    as_previous = _row_product(original, current["clip_to_prev"])
    assert as_previous == pytest.approx(_world_to_clip((0, 0, 0), previous), abs=3e-5)
    assert _row_product(as_previous, current["prev_to_clip"]) == pytest.approx(original, abs=3e-5)
    cut = scene.shots[1].start_tick
    assert native_camera(blob, cut + 10, cut - 17)["reset"]
    assert not native_camera(blob, cut + 10, cut)["reset"]
    assert native_camera(blob, 0, scene.duration_ticks - 1)["reset"]
    assert native_camera(blob, 0, 0xffffffff)["reset"]
    terminal = native_camera(blob, scene.duration_ticks, scene.duration_ticks)
    overrun = native_camera(blob, scene.duration_ticks + 1000, scene.duration_ticks - 1)
    assert terminal == overrun and terminal["duration"] == scene.duration_ticks
    # Freeze and resume are not part of NFS1 authored History resets. The
    # optional SDK packet carries them independently, including missed ticks.
    for boundary in boundaries[:2]:
        assert not native_camera(blob, boundary + 11, boundary - 17)["reset"]
        assert native_camera(blob, boundary + 11, boundary - 17, extra=boundaries)["reset"]
        assert not native_camera(blob, boundary + 11, boundary, extra=boundaries)["reset"]
    for boundary in boundaries[2:]:
        assert native_camera(blob, boundary + 11, boundary - 17)["reset"]


@pytest.mark.parametrize("transition", ["linear", "smoothstep", "zero-width"])
def test_camera_blend_matches_actual_shader_basis_without_false_cut(native_camera, transition):
    graph, node = _document()
    data = json.loads(node.params["scene"][0])
    shots = data["cameras"][0]["shots"]
    boundary = shots[1]["start_tick"]
    # Keep the synthetic blend witness independent of the authored opening lens.
    shots[0].update(position=[0, 2, 8], target=[0, 1, 0],
                    projection={"fov_degrees": 45, "near": 0.05, "far": 105, "aspect": 16 / 9})
    shots[1].update(position=[4, 3, 10], target=[0, 1, 0], up=[0.1, 1, 0],
                    transition="linear" if transition == "zero-width" else transition,
                    transition_ticks=0 if transition == "zero-width" else 4000)
    # Incoming lens and up win immediately, even at zero transition weight.
    shots[1]["projection"].update(fov_degrees=61, near=0.2, far=150)
    for shot in shots[:2]:
        shot.pop("position_track", None)
        shot.pop("target_track", None)
    data["cuts"] = [cut for cut in data["cuts"] if cut != boundary]
    node.params["scene"] = [json.dumps(data)]
    scene, _, blob = _packed(graph, node)
    assert boundary not in scene.film_resets
    for tick in (boundary - 1, boundary, boundary + 1000, boundary + 3999, boundary + 4000):
        expected = scenes.camera_state(scene, tick)
        sample = native_camera(blob, tick, boundary - 20)
        assert sample["reset"] == (transition == "zero-width" and tick >= boundary)
        assert sample["position"] == pytest.approx(expected.position, abs=1e-5)
        assert sample["forward"] == pytest.approx(expected.forward, abs=1e-5)
        right = scenes._normalize(scenes._cross(expected.forward, expected.up))
        assert sample["right"] == pytest.approx(right, abs=1e-5)
        assert sample["up"] == pytest.approx(scenes._cross(right, expected.forward), abs=1e-5)
        assert sample["lens"] == pytest.approx((expected.near, expected.far,
                                               math.radians(expected.fov_degrees), expected.aspect))
        if not sample["reset"]:
            past = native_camera(blob, boundary - 20, boundary - 20)
            p = (1, 0.8, 3)
            current_clip = _world_to_clip(p, sample)
            assert _row_product(current_clip, sample["clip_to_prev"]) == pytest.approx(_world_to_clip(p, past), abs=2e-5)


def test_nfs1_camera_adapter_rejects_malformed_local_bounds_and_effective_basis(native_camera):
    _, _, raw = _packed(*_document())
    for data in (raw[:119], raw[:120], raw[:-1]):
        native_camera(data, 0, 0, valid=False)
    malformed = bytearray(raw)
    struct.pack_into("<I", malformed, 84, 0xffffffff)
    native_camera(malformed, 0, 0, valid=False)
    shot = struct.unpack_from("<I", raw, 80)[0]
    malformed = bytearray(raw)
    struct.pack_into("<I", malformed, shot + 68, 0xffffffff)
    native_camera(malformed, 0, 0, valid=False)
    malformed = bytearray(raw)
    struct.pack_into("<4I", malformed, shot + 68, 0, 0, 0, 0)
    struct.pack_into("<6f", malformed, shot + 16, 5, 6, 7, 5, 6, 7)
    native_camera(malformed, 0, 0, valid=False)


def test_step_tracks_and_relative_clip_do_not_lose_small_motion_far_from_origin(native_camera):
    graph, node = _document()
    document = json.loads(node.params["scene"][0])
    shot = document["cameras"][0]["shots"][0]
    origin = 4_194_304
    document["bounds"]["maximum"][0] = origin + 2
    shot.update(position=[origin, 0, 5], target=[origin, 0, 0], position_track={
        "channel": "transform.position", "value_type": "vec3", "keys": [
            {"tick": 0, "value": [origin, 0, 5], "interpolation": "step"},
            {"tick": 800, "value": [origin + 0.5, 0, 5], "interpolation": "step"},
            {"tick": 1600, "value": [origin + 1, 0, 4], "interpolation": "linear"},
        ],
    })
    node.params["scene"] = [json.dumps(document)]
    scene, _, blob = _packed(graph, node)
    observed = [native_camera(blob, tick, 0) for tick in (799, 800, 801, 1600)]
    for tick, sample in zip((799, 800, 801, 1600), observed, strict=True):
        expected = scenes.camera_state(scene, tick)
        assert sample["position"][0] == pytest.approx(expected.position[0], abs=0.25, rel=0)
        assert sample["position"][2] == pytest.approx(expected.position[2], abs=1e-6)
        # Match the FP32 view subtraction rather than the unrounded Python
        # pose near the representable 0.5-unit ULP at this world coordinate.
        def f32(v):
            return struct.unpack("<f", struct.pack("<f", v))[0]

        direction = tuple(f32(f32(t) - f32(p)) for p, t in zip(expected.position, expected.target, strict=True))
        assert sample["forward"] == pytest.approx(scenes._normalize(direction), abs=1e-6)
    assert observed[1]["position"][0] == origin
    assert observed[2]["position"][0] == origin + 0.5
    current = observed[-1]
    previous = native_camera(blob, 0, 0)
    p = (origin + 0.125, 0.25, 2)
    current_clip = _world_to_clip(p, current)
    previous_clip = _row_product(current_clip, current["clip_to_prev"])
    assert previous_clip == pytest.approx(_world_to_clip(p, previous), abs=2e-5)
    assert _row_product(previous_clip, current["prev_to_clip"]) == pytest.approx(current_clip, abs=2e-5)
