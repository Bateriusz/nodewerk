from __future__ import annotations

import json
import math
import sys
from dataclasses import replace
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import nw13_geometry as geometry  # noqa: E402
import nw13_film as film  # noqa: E402
import nw13_production as production  # noqa: E402
import nw13_render as render  # noqa: E402
import nw13_scene as scene_module  # noqa: E402


PRODUCTION = REPO_ROOT / "fixtures" / "nw13" / "hotel_corridor.production.json"


def _geometry_document(children: list[dict]) -> dict:
    return {
        "format": "nw13.geometry",
        "schema_version": 1,
        "budget": {
            "max_nodes": 32,
            "max_depth": 8,
            "max_repetition_instances": 16,
            "max_generated_primitives": 16,
            "max_evaluation_steps": 65536,
            "max_memory_bytes": 1048576,
        },
        "root": {"id": "root", "operator": "nw.geom.union", "version": "1.0.0", "children": children},
    }


def _scene_document(objects: list[dict], materials: list[dict], lights: list[dict], shot: dict) -> dict:
    return {
        "format": "nw13.scene",
        "version": 1,
        "tick_rate_hz": 48000,
        "duration_ticks": 192000,
        "bounds": {"minimum": [-20, -10, -20], "maximum": [20, 10, 20]},
        "materials": materials,
        "lights": lights,
        "objects": objects,
        "cameras": [{"id": "main", "shots": [shot]}],
        "cuts": [],
        "cues": [],
    }


def test_production_validation_and_evidence_manifest(tmp_path: Path) -> None:
    document = production.load_production(REPO_ROOT, PRODUCTION)
    validation = production.validate_production(REPO_ROOT, document)
    assert validation["ok"], validation["diagnostics"]
    assert validation["sources"]["scene"]["objects"] == 17
    assert validation["sources"]["song"]["notes"] == 30
    assert validation["sources"]["geometry"]["stats"]["evaluation_steps"] > 0
    assert validation["sources"]["geometry"]["stats"]["memory_bytes"] > 0
    assert all(mapping["license"] for mapping in document["mappings"])
    assert all(mapping["reachable_dependencies"] for mapping in document["mappings"])

    manifest = production.render_evidence(
        REPO_ROOT,
        document,
        output_dir=tmp_path / "evidence",
        ticks=[0, 96000, 148800, 192000, 288000],
    )
    assert len(manifest["frames"]) == 5
    assert manifest["contact_sheet"]["file"].endswith(".ppm")
    assert manifest["tolerances"]["max_abs_channel_error"] == 0.02
    assert manifest["region_checks_passed"] is True
    assert len(manifest["region_checks"]) == len(manifest["frames"]) * 3
    assert manifest["render_cost"]["estimated_evaluation_steps"] > 0
    assert manifest["render_cost"]["estimated_memory_bytes"] > 0
    assert manifest["render_cost"]["startup_ms"] is None
    for frame in manifest["frames"]:
        path = tmp_path / "evidence" / frame["file"]
        assert path.exists()
        assert frame["sha256"] == "sha256:" + __import__("hashlib").sha256(path.read_bytes()).hexdigest()
        assert frame["regions"]["center"] >= 0.0
    assert (tmp_path / "evidence" / "frames.v1.json").exists()
    assert (tmp_path / "evidence" / "contact_sheet.ppm").exists()


def test_committed_fixed_tick_frames_and_contact_sheet_are_retained() -> None:
    evidence_dir = REPO_ROOT / "fixtures" / "nw13" / "evidence"
    manifest_path = evidence_dir / "frames.v1.json"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(manifest["frames"]) >= 6
    assert (evidence_dir / manifest["contact_sheet"]["file"]).exists()
    for frame in manifest["frames"]:
        path = evidence_dir / frame["file"]
        assert path.exists()
        assert path.read_bytes().startswith(b"P6\n")
    assert {frame["shot_id"] for frame in manifest["frames"]} == {"corridor_approach", "room_turn"}
    assert any(frame["tick"] == 192000 for frame in manifest["frames"])
    assert manifest["region_checks_passed"] is True
    import hashlib
    sources = manifest["sources"]
    assert sources["geometry"]["source"] == sources["scene"]["source"] == "graph"
    for source in (sources["graph"], sources["song"], *sources["import_inputs"].values()):
        path = REPO_ROOT / source["path"]
        assert source["sha256"] == "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    for frame in manifest["frames"]:
        assert frame["sha256"] == "sha256:" + hashlib.sha256((evidence_dir / frame["file"]).read_bytes()).hexdigest()
    for name in ("frames.v1.json", "transport.v1.json"):
        sidecar = evidence_dir / f"{name}.sha256"
        assert sidecar.exists()
        assert sidecar.read_text(encoding="utf-8").strip() == hashlib.sha256((evidence_dir / name).read_bytes()).hexdigest()


def test_reference_renderer_does_not_claim_optional_execution() -> None:
    document = json.loads((REPO_ROOT / "fixtures/nw13/geometry_room.json").read_text())
    scene = scene_module.compile_scene(json.loads((REPO_ROOT / "fixtures/nw13/hotel_corridor.scene.json").read_text()))
    with pytest.raises(render.RenderError, match="native"):
        render.render_backend(scene, document, "dxr", width=24, height=14)


def test_authored_steady_lamp_lights_both_shots_and_leaves_real_shadows(monkeypatch) -> None:
    document = production.load_production(REPO_ROOT, PRODUCTION)
    graph, (prepared, *_rest) = production.film_graph(REPO_ROOT, document)
    oracle = film.FrameOracle(graph, graph.nodes["film"])
    renderer = oracle.renderer
    assert renderer.shadows

    def draw(tick, *, lamp=1.0, target=renderer):
        return target.render(
            tick, action_tick=oracle.timing.at(tick)["action_tick"],
            light_gain={"lamp_light": lamp, "flash_light": 0.0},
        )[0]

    def brightness(image, region):
        return render.luma(image, oracle.width, oracle.height, *region)

    # Measure direct light on visible nonemissive surfaces rather than the
    # glowing globe, flash, reflected radiance, or exposure/history.
    renderer.reflection_bounces = 0
    lamp = oracle.scene.lights["lamp_light"]
    globe = renderer.geometry_index[oracle.scene.objects["lamp"].geometry]
    blocked_lamp = replace(lamp, position=tuple(globe["parameters"]["offset"]))
    for tick, region, minimum in (
        (0, (19, 18, 25, 21), 0.12),         # corridor floor
        (240000, (4, 2, 9, 6), 0.15),       # room surface
        (288000, (1, 0, 5, 6), 0.15),       # later in the room shot
    ):
        lit, off = draw(tick), draw(tick, lamp=0.0)
        assert brightness(lit, region) - brightness(off, region) > minimum
        if tick == 0:
            x0, y0, x1, y1 = region
            crop, _ = renderer.render_region(tick, region, light_gain={"flash_light": 0.0})
            assert crop == [
                c for y in range(y0, y1) for c in lit[(y * oracle.width + x0) * 4:(y * oracle.width + x1) * 4]
            ]
        with monkeypatch.context() as patches:
            patches.setitem(oracle.scene.lights, "lamp_light", blocked_lamp)
            assert brightness(draw(tick), region) == pytest.approx(brightness(off, region), abs=1e-6)

    # A different authored object must still intercept the lamp on the arch.
    # Remove just that blocker, not the shadow system or the receiver.
    unblocked = replace(oracle.scene, objects={
        key: obj for key, obj in oracle.scene.objects.items() if key != "occluder"
    })
    settings = oracle.settings["rendering"]
    alternate = render.Renderer(
        unblocked, prepared.document, width=oracle.width, height=oracle.height,
        max_steps=settings["max_steps"], samples=settings["samples"], epsilon=settings["epsilon"],
        max_distance=settings["max_distance"], shadows=settings["shadows"],
        reflection_bounces=0, miss_radiance=settings["miss_radiance"],
    )
    arch = (4, 3, 5, 7)
    shaded = brightness(draw(0), arch)
    assert shaded == pytest.approx(brightness(draw(0, lamp=0.0), arch), abs=1e-6)
    assert brightness(draw(0, target=alternate), arch) - shaded > 0.02

    # The authored mirror retains a separate one-bounce signal with flash off.
    mirror = (34, 10, 36, 14)
    without_reflection = draw(96000)
    renderer.reflection_bounces = 1
    assert brightness(draw(96000), mirror) - brightness(without_reflection, mirror) > 0.04


def test_authored_flash_is_independent_and_uses_exact_window(monkeypatch) -> None:
    document = production.load_production(REPO_ROOT, PRODUCTION)
    graph, _ = production.film_graph(REPO_ROOT, document)
    oracle = film.FrameOracle(graph, graph.nodes["film"])
    flash = oracle.scene.lights["flash_light"]
    for tick, active in ((148799, False), (148800, True), (150399, True), (150400, False)):
        # Sample the actual timeline at the same tick with only this source
        # disabled. Exclude history so afterglow is not mistaken for a live cue.
        observed, _, _ = oracle.sample(tick)
        with monkeypatch.context() as patches:
            patches.setitem(oracle.scene.lights, "flash_light", replace(flash, intensity=0.0))
            no_flash, _, _ = oracle.sample(tick)
        if active:
            assert render.image_difference(observed, no_flash)["rmse"] > 0.08
        else:
            assert observed == no_flash


def test_inspection_raster_resolves_steady_receiver_and_flash_without_full_frames(monkeypatch):
    document = production.load_production(
        REPO_ROOT, REPO_ROOT / "fixtures/nw13/hotel_corridor.inspection.production.json",
    )
    graph, _ = production.film_graph(REPO_ROOT, document)
    oracle = film.FrameOracle(graph, graph.nodes["film"])
    renderer = oracle.renderer
    assert (oracle.width, oracle.height) == (320, 180)
    assert renderer.shadows
    renderer.reflection_bounces = 0
    lamp = oracle.scene.lights["lamp_light"]
    globe = renderer.geometry_index[oracle.scene.objects["lamp"].geometry]

    def crop(tick, region, **gains):
        return renderer.render_region(
            tick, region, action_tick=oracle.timing.at(tick)["action_tick"],
            light_gain={**oracle.light_gains(tick), **gains},
        )[0]

    for tick, region in (
        (0, (128, 122, 160, 138)),          # corridor floor
        (240000, (29, 16, 56, 36)),        # room wall/door frame
        (288000, (9, 3, 30, 37)),          # same lamp later in the room shot
    ):
        lit, off = crop(tick, region), crop(tick, region, lamp_light=0.0)
        # In these regions the unlit receiver must not be part of the glowing
        # fixture; otherwise a lamp response would not prove surface light.
        assert max(channel for i, channel in enumerate(off) if i % 4 != 3) < 0.08
        w, h = region[2] - region[0], region[3] - region[1]
        assert render.luma(lit, w, h, 0, 0, w, h) - render.luma(off, w, h, 0, 0, w, h) > 0.12
        center = scene_module.transform_point(
            scene_module.world_matrix(oracle.scene, "lamp", oracle.timing.at(tick)["action_tick"]),
            tuple(globe["parameters"]["offset"]),
        )
        with monkeypatch.context() as patches:
            patches.setitem(oracle.scene.lights, "lamp_light", replace(lamp, position=center))
            assert crop(tick, region) == pytest.approx(off, abs=1e-6)

    # Same raw receiver, camera and lights apart from the flash gain. This
    # checks the shared timeline against the actual inspection pixel centers.
    flash_receiver = (136, 84, 152, 100)
    for tick, active in ((148799, False), (148800, True), (150399, True), (150400, False)):
        on, off = crop(tick, flash_receiver), crop(tick, flash_receiver, flash_light=0.0)
        if active:
            assert render.image_difference(on, off)["rmse"] > 0.05
        else:
            assert on == off


def test_moving_occluder_changes_the_expected_shadow_region() -> None:
    document = _geometry_document(
        [
            {"id": "receiver", "operator": "nw.geom.box", "version": "1.0.0", "parameters": {"half_extents": [4, 0.1, 4]}},
            {"id": "occluder", "operator": "nw.geom.box", "version": "1.0.0", "parameters": {"half_extents": [0.4, 0.1, 0.4]}},
        ]
    )
    materials = [
        {"id": "white", "base_color": [1, 1, 1, 1], "roughness": 0.9, "metallic": 0.0, "specular": 0.1, "emission": [0, 0, 0]},
        {"id": "black", "base_color": [0.02, 0.02, 0.02, 1], "roughness": 0.9, "metallic": 0.0, "specular": 0.0, "emission": [0, 0, 0]},
    ]
    lights = [{"id": "l", "type": "point", "position": [0, 4, 0], "color": [1, 1, 1], "intensity": 50.0, "range": 20.0}]
    objects = [
        {"id": "receiver", "geometry": "receiver", "material": "white", "parent": None, "transform": {"position": [0, 0, 0], "rotation": [0, 0, 0], "scale": [1, 1, 1]}},
        {
            "id": "occluder",
            "geometry": "occluder",
            "material": "black",
            "parent": None,
            "transform": {"position": [-1.5, 1.5, 0], "rotation": [0, 0, 0], "scale": [1, 1, 1]},
            "tracks": [
                {
                    "channel": "transform.position",
                    "value_type": "vec3",
                    "keys": [
                        {"tick": 0, "value": [-1.5, 1.5, 0], "interpolation": "linear"},
                        {"tick": 96000, "value": [1.5, 1.5, 0], "interpolation": "linear"},
                    ],
                }
            ],
        },
    ]
    shot = {"id": "top", "start_tick": 0, "end_tick": 192000, "position": [0, 5, 0.01], "target": [0, 0, 0], "up": [0, 0, -1], "projection": {"fov_degrees": 60, "near": 0.01, "far": 50, "aspect": 1.0}}
    scene = scene_module.compile_scene(_scene_document(objects, materials, lights, shot))
    renderer = render.Renderer(scene, document, width=48, height=48, max_steps=96, shadows=True, reflection_bounces=0)
    left_occluder, _ = renderer.render(0)
    right_occluder, _ = renderer.render(96000)
    assert render.luma(left_occluder, 48, 48, 0, 0, 24, 48) < render.luma(left_occluder, 48, 48, 24, 0, 48, 48)
    assert render.luma(right_occluder, 48, 48, 0, 0, 24, 48) > render.luma(right_occluder, 48, 48, 24, 0, 48, 48)
    assert render.image_difference(left_occluder, right_occluder)["max_abs_channel_error"] > 0.1


def test_off_camera_reflected_object_material_changes_nearest_hit_response() -> None:
    document = _geometry_document(
        [
            {"id": "mirror", "operator": "nw.geom.box", "version": "1.0.0", "parameters": {"half_extents": [3, 2, 0.05]}},
            {"id": "reflected", "operator": "nw.geom.box", "version": "1.0.0", "parameters": {"half_extents": [0.5, 0.5, 0.5]}},
        ]
    )
    materials = [
        {"id": "mirror", "base_color": [0.85, 0.85, 0.9, 1], "roughness": 0.02, "metallic": 0.95, "specular": 0.9, "emission": [0, 0, 0]},
        {"id": "red", "base_color": [0.95, 0.05, 0.05, 1], "roughness": 0.7, "metallic": 0.0, "specular": 0.1, "emission": [0, 0, 0]},
        {"id": "green", "base_color": [0.05, 0.95, 0.05, 1], "roughness": 0.7, "metallic": 0.0, "specular": 0.1, "emission": [0, 0, 0]},
    ]
    lights = [{"id": "l", "type": "point", "position": [0, 3, 3], "color": [1, 1, 1], "intensity": 20.0, "range": 30.0}]
    object_document = [
        {"id": "mirror", "geometry": "mirror", "material": "mirror", "parent": None, "transform": {"position": [0, 0, 0], "rotation": [0, 0, 0], "scale": [1, 1, 1]}},
        {"id": "reflected_object", "geometry": "reflected", "material": "red", "parent": None, "transform": {"position": [1, 0.5, 6], "rotation": [0, 0, 0], "scale": [1.5, 0.8, 1]}},
    ]
    shot = {"id": "front", "start_tick": 0, "end_tick": 192000, "position": [0, 1, 4], "target": [0, 0, 0], "up": [0, 1, 0], "projection": {"fov_degrees": 70, "near": 0.01, "far": 50, "aspect": 1.0}}
    red_scene = scene_module.compile_scene(_scene_document(object_document, materials, lights, shot))
    green_objects = [object_document[0], {**object_document[1], "material": "green"}]
    green_scene = scene_module.compile_scene(_scene_document(green_objects, materials, lights, shot))
    red_renderer = render.Renderer(red_scene, document, width=48, height=48, max_steps=96, reflection_bounces=1)
    green_renderer = render.Renderer(green_scene, document, width=48, height=48, max_steps=96, reflection_bounces=1)
    red_image, _ = red_renderer.render(0)
    green_image, _ = green_renderer.render(0)
    difference = render.image_difference(red_image, green_image)
    assert difference["max_abs_channel_error"] > 0.05
    # The reflected object is behind the camera, so its change can only be
    # observed through the mirror's one-bounce reflection.
    forward = (0.0, -1.0, -4.0)
    direct = red_renderer.trace((0.0, 1.0, 4.0), forward)
    assert direct is not None and direct.object_id == "mirror"


def test_renderer_bound_validation() -> None:
    document = json.loads((REPO_ROOT / "fixtures" / "nw13" / "geometry_room.json").read_text(encoding="utf-8"))
    scene = scene_module.compile_scene(json.loads((REPO_ROOT / "fixtures" / "nw13" / "hotel_corridor.scene.json").read_text(encoding="utf-8")))
    with pytest.raises(render.RenderError):
        render.Renderer(scene, document, max_steps=1024)
    with pytest.raises(render.RenderError):
        render.Renderer(scene, document, reflection_bounces=2)
    with pytest.raises(render.RenderError):
        render.Renderer(scene, document, samples=16)


def test_production_transport_trace_reports_cut_and_one_shot_cues() -> None:
    document = production.load_production(REPO_ROOT, PRODUCTION)
    trace = production.transport_trace(document, REPO_ROOT, ticks=[0, 96000, 148800, 192000, 288000])
    assert [entry["tick"] for entry in trace] == [0, 96000, 148800, 192000, 288000]
    assert any(event.get("cue_id") == "door_hinge" for event in trace[1]["events"])
    assert any(event.get("cue_id") == "flash" for event in trace[2]["events"])
    assert any(event.get("kind") == "cut" and event.get("cut_tick") == 192000 for event in trace[3]["events"])
    assert sum(1 for entry in trace for event in entry["events"] if event.get("cue_id") == "door_hinge") == 1

    declared = production.transport_trace(document, REPO_ROOT)
    states = {entry["tick"]: entry for entry in declared}
    assert states[120000]["action_tick"] == states[123200]["action_tick"] == 120000
    assert states[252000]["action_tick"] < states[240000]["action_tick"]
    assert states[288000]["action_tick"] > states[264000]["action_tick"]
    assert states[148800]["flash_active"]
    assert not states[144000]["flash_active"]
    reverse_entry = next(entry for entry in declared if entry["direction"] == -1)
    assert reverse_entry["tick"] == 240000
    assert any(event.get("kind") == "reverse" and event.get("direction") == -1 for event in reverse_entry["events"])
    assert any(event.get("kind") == "reverse" and event.get("direction") == 1 for entry in declared for event in entry["events"])
    assert any(event.get("kind") == "freeze" for entry in declared for event in entry["events"])
    assert any(event.get("kind") == "resume" for entry in declared for event in entry["events"])

    retained = json.loads((REPO_ROOT / "fixtures" / "nw13" / "evidence" / "transport.v1.json").read_text(encoding="utf-8"))
    retained_events = [event["kind"] for entry in retained["trace"] for event in entry["events"]]
    assert "freeze" in retained_events
    assert "resume" in retained_events
    assert "cut" in retained_events
    assert "reverse" in retained_events
    assert any(entry["direction"] == -1 for entry in retained["trace"])



def test_scaled_nearest_hit_and_shadow_limit_are_world_distances() -> None:
    sphere = {"id": "ball", "version": "1.0.0", "operator": "nw.geom.sphere", "parameters": {"radius": 1}}
    made = {"schema_version": 1, "root": sphere}
    material = {"id": "white", "base_color": [1, 1, 1, 1], "roughness": 1,
                "metallic": 0, "specular": 0, "emission": [0, 0, 0]}
    shot = {"id": "front", "start_tick": 0, "end_tick": 192000, "position": [0, 0, 5],
            "target": [0, 0, 0], "up": [0, 1, 0],
            "projection": {"fov_degrees": 90, "near": 0.05, "far": 30, "aspect": 1}}
    objects = [
        {"id": "large", "geometry": "ball", "material": "white",
         "transform": {"position": [0, 0, 0], "scale": [2, 1, 2]}},
        {"id": "farther", "geometry": "ball", "material": "white",
         "transform": {"position": [0, 0, -3], "scale": [0.5, 0.5, 0.5]}},
    ]
    scene = scene_module.compile_scene(_scene_document(objects, [material], [], shot))
    renderer = render.Renderer(scene, made, epsilon=1e-4)
    hit = renderer.trace((0, 0, 5), (0, 0, -1))
    assert hit is not None and hit.object_id == "large"
    assert hit.distance == pytest.approx(3, abs=0.0003)
    assert hit.position == pytest.approx((0, 0, 2), abs=0.0003)
    assert renderer.trace((0, 0, 5), (0, 0, -1), max_distance=2.9) is None
    assert renderer._shadowed((0, 0, 5), (0, 0, 1), "")
    assert not renderer._shadowed((0, 0, 5), (0, 0, 2.2), "")


def test_off_axis_particle_uses_the_scene_view_depth() -> None:
    wall = {"id": "wall", "version": "1.0.0", "operator": "nw.geom.box",
            "parameters": {"half_extents": [4, 4, 0.1]}}
    material = {"id": "surface", "base_color": [1, 1, 1, 1], "roughness": 1,
                "metallic": 0, "specular": 0, "emission": [0, 0, 0]}
    obj = {"id": "wall", "geometry": "wall", "material": "surface",
           "transform": {"position": [0, 0, -2.1]}}
    shot = {"id": "view", "start_tick": 0, "end_tick": 192000, "position": [0, 0, 0],
            "target": [0, 0, -1], "up": [0, 1, 0],
            "projection": {"fov_degrees": 90, "near": 0.05, "far": 30, "aspect": 1}}
    scene = scene_module.compile_scene(_scene_document([obj], [material], [], shot))
    renderer = render.Renderer(scene, {"schema_version": 1, "root": wall}, width=4, height=4)
    image, depth = renderer.render(0)
    assert depth[2 * 4 + 3] == pytest.approx(2, abs=0.005)
    emitter = {"id": "dust", "seed": 1, "count": 1, "origin": [1.65, -0.55, -2.2],
               "size_start": 0.16, "speed_min": 0, "speed_max": 0}
    assert renderer.render_particles(image, depth, emitter, 0) == image
    emitter["origin"] = [1.35, -0.45, -1.8]
    assert renderer.render_particles(image, depth, emitter, 0) != image


def test_film_import_and_typed_studio_edit_reach_preview_and_offline_lowering(tmp_path) -> None:
    import nw03_compiler as compiler
    import nw08_editor
    import nw08_preview

    document = production.load_production(REPO_ROOT, PRODUCTION)
    graph = tmp_path / "film.nwgraph"
    production.import_graph(REPO_ROOT, document, graph)
    assert graph.read_bytes() == (REPO_ROOT / document["graph"]).read_bytes()
    author = nw08_editor.GraphEditorSession(compiler.load_graph(graph))
    viewer = nw08_preview.ReferencePreviewBackend()

    def preview():
        return viewer.render(author.document, 0, width=32, height=18)

    def lower():
        shaders, diagnostics = compiler.lower_to_fused_hlsl(author.document, image_width=48, image_height=27)
        assert not diagnostics
        assert len(shaders) == 1 and "mirror_panel" in shaders[0].root_node_ids
        return shaders[0]

    initial, first_shader = preview(), lower()
    result = author.set_parameter("mirror_panel", "half_extents", [0.15, 0.15, 0.04])
    assert result.valid
    edited, edited_shader = preview(), lower()
    assert initial.has_image and edited.image_data != initial.image_data
    assert first_shader.specialization_key != edited_shader.specialization_key
    assert "localInverse" in edited_shader.hlsl


def test_transport_flash_drives_reference_light_and_exported_transient() -> None:
    import nw13_audio

    document = production.load_production(REPO_ROOT, PRODUCTION)
    trace = production.transport_trace(document, REPO_ROOT, ticks=[148800, 149600])
    assert trace[0]["action_tick"] == 144000
    assert sum(event.get("cue_id") == "flash" for frame in trace for event in frame["events"]) == 1
    decoded = nw13_audio.decode_nwas(production.playback_song(REPO_ROOT, document))
    flash = next(note for note in decoded["notes"] if note["frequency_millihz"] == 1760000)
    assert flash["tick"] == 148800

    geometry_doc = json.loads((REPO_ROOT / document["geometry"]).read_text())
    scene = scene_module.compile_scene(json.loads((REPO_ROOT / document["scene"]).read_text()))
    renderer = render.Renderer(scene, geometry_doc, width=24, height=14)
    lit, _ = renderer.render(148800, action_tick=144000)
    dark, _ = renderer.render(148800, action_tick=144000, light_gain={"flash_light": 0})
    assert render.image_difference(lit, dark)["max_abs_channel_error"] > 0.02



def test_studio_song_uses_the_edited_film_cue_schedule(tmp_path):
    import nw03_compiler as compiler
    import nw05_export
    import nw08_editor
    import nw08_preview
    import nw13_audio

    document = production.load_production(REPO_ROOT, PRODUCTION)
    graph = compiler.load_graph(REPO_ROOT / document["graph"])
    song = REPO_ROOT / document["song"]
    exporter = nw08_preview.RuntimePackageExporter(
        settings=nw05_export.ExportSettings(audio_song_path=str(song))
    )
    def flash_at(payload):
        data = nw13_audio.decode_nwas(payload)
        return next(note["tick"] for note in data["notes"] if note["frequency_millihz"] == 1760000)

    assert flash_at(nw05_export.read_audio_song(str(song))) == 144000  # raw authored action time
    assert exporter.selected_audio_payload(graph) == production.playback_song(REPO_ROOT, document)
    assert flash_at(exporter.selected_audio_payload(graph)) == 148800

    root = graph.nodes["film"]
    scene = json.loads(root.params["scene"][0])
    next(cue for cue in scene["cues"] if cue["id"] == "flash")["tick"] = 0
    author = nw08_editor.GraphEditorSession(graph)
    assert author.set_parameter("film", "scene", [json.dumps(scene)]).valid
    authored = tmp_path / "edited.nwgraph"
    authored.write_text(nw08_editor.emit_graph_text(author.document), encoding="utf-8")
    assert flash_at(exporter.selected_audio_payload(author.document)) == 0
    modified = {**document, "graph": str(authored)}
    trace = production.transport_trace(modified, REPO_ROOT, ticks=[0, 1, 148800])
    assert trace[0]["flash_active"] and not trace[-1]["flash_active"]
    assert [event["presentation_tick"] for row in trace for event in row["events"]
            if event.get("cue_id") == "flash"] == [0]
    assert production.playback_song(REPO_ROOT, modified) == exporter.selected_audio_payload(author.document)


def test_generated_film_has_exact_tick_and_camera_transition_contract():
    import nw03_compiler as compiler
    import nw13_film

    document = production.load_production(REPO_ROOT, PRODUCTION)
    graph = compiler.load_graph(REPO_ROOT / document["graph"])
    root = graph.nodes["film"]
    source = json.loads(root.params["scene"][0])
    first, second = source["cameras"][0]["shots"]
    first["projection"]["fov_degrees"] = 40
    second["projection"]["fov_degrees"] = 70
    second["transition"], second["transition_ticks"] = "smoothstep", 24000
    root.params["scene"] = [json.dumps(source)]
    assert scene_module.camera_state(scene_module.compile_scene(source), second["start_tick"]).fov_degrees == 70
    shader = nw13_film.emit(graph, root, entry_point="Main", thread_group=(8, 8, 1), width=48, height=27)
    assert "uint presentationTick" in shader and "uint actionAt(uint t)" in shader
    assert "Camera prev=shot0(t)" in shader and "c.lens=lerp" not in shader
    assert "float4(70.0" in shader


def test_native_capture_rejects_truncated_or_nonfinite_readback(tmp_path):
    import struct
    import nw13_artifact_measure as measure
    import nw13_evidence

    path = tmp_path / "frame.rgba32f"
    path.write_bytes(struct.pack("<4f", 0.0, 0.2, 0.3, 1.0))
    with pytest.raises(nw13_evidence.EvidenceError, match="2x1"):
        measure._read_capture(path, (2, 1))
    path.write_bytes(struct.pack("<4f", 0.0, 0.2, float("nan"), 1.0))
    with pytest.raises(nw13_evidence.EvidenceError, match="nonfinite"):
        measure._read_capture(path, (1, 1))
    path.write_bytes(struct.pack("<4f", 0.0, 0.2, 0.3, 0.0))
    with pytest.raises(nw13_evidence.EvidenceError, match="alpha"):
        measure._read_capture(path, (1, 1))


def _check_projected_material_programs(tmp_path, dxc):
    """Native codegen regression, not projection admission or package parity."""
    import os
    import subprocess
    import film_projected_surface as projected
    import film_projected_surface_hlsl as emitter
    import nw03_compiler as compiler

    graph = compiler.load_graph(REPO_ROOT / "fixtures/release-samples/solid-surface/tread.nwgraph")
    root = graph.nodes["film"]
    options = json.loads(root.params["production"][0])
    del options["solid_surface"]
    root.params["production"] = [json.dumps(options)]
    scene = film.FrameOracle(graph, root).scene
    programs, errors = compiler.lower_to_fused_hlsl(graph, portable_scene=True)
    assert not errors and len(programs) == 1
    stock = programs[0]
    normal = {"coordinates": "camera_normal", "axes": [[1, 0, 0], [0, 1, 0]],
              "phase": [.5, .5], "pattern": "pulse_rect", "color": [1, 0, 0], "opacity": 1}
    def variant(end):
        position = dict(normal, coordinates="camera_position", color=[0, 1, 0])
        del position["phase"]
        position["phase_track"] = {"interpolation": "linear", "keys": [
            {"tick": 0, "value": [-.5, 0]}, {"tick": 1200, "value": [end, 0]}]}
        rows = projected.parse({"version": 1, "materials": {"plaster": {"layers": [normal, position]}}},
                               scene.duration_ticks, scene.materials)
        return emitter.specialize(stock.hlsl, rows, scene.materials)

    def sealed(entry, source):
        # A constant source basename avoids introducing path/slot differences.
        path = tmp_path / "neutral" / "shader.dxil"
        actual = compiler.compile_generated_shader(
            replace(stock, hlsl=source, entry_point=entry), path, dxc_executable=dxc,
            allow_unpinned_dxc=os.name != "nt")["blob"]
        dump = subprocess.check_output([dxc, "-dumpbin", str(path)]).splitlines()
        assert dump.count(b"define void @" + entry.encode("ascii") + b"() {") == 1
        assert dump.count(b"; NumThreads=(8,8,1)") == 1
        assert actual == path.read_bytes()
        return actual

    current = variant(.75)
    assert len({sealed("CSMain", source) for source in (stock.hlsl, current, variant(.5))}) == 3
    for entry in ("FilmPrepare", "FilmRefit"):
        assert sealed(entry, current) == sealed(entry, stock.hlsl)


@pytest.mark.parametrize("profile", ["nw13/hotel_corridor", "nw13/hotel_corridor.inspection",
                                     "nw14/hotel_corridor", "neutral/projected-material",
                                     "neutral/joint-material-layers"])
def test_release_film_shaders_validate_and_report_actual_bytes(tmp_path, profile):
    import os
    import shutil
    import nw03_compiler as compiler
    import nw13_film
    import nw13_history
    import offline_shader_pack
    from dataclasses import replace

    dxc = shutil.which("dxc")
    if dxc is None:
        pytest.skip("real DXC is unavailable")
    if profile == "neutral/joint-material-layers":
        from test_nw13_joint_material_layers import check_studio_edits_restore_ordinary_joint_export
        check_studio_edits_restore_ordinary_joint_export(tmp_path, dxc)
        return
    if profile == "neutral/projected-material":
        _check_projected_material_programs(tmp_path, dxc)
        return
    document = production.load_production(REPO_ROOT, REPO_ROOT / f"fixtures/{profile}.production.json")
    graph = compiler.load_graph(REPO_ROOT / document["graph"])
    spec = nw13_film.resolve_dispatch(graph, graph.nodes["film"])
    shaders, diagnostics = compiler.lower_to_fused_hlsl(graph)
    assert not diagnostics and len(shaders) == 1
    common = tmp_path / "common" / "shader.dxil"
    # The upstream Linux tarball reports its dev/commit identifier rather
    # than the release tag; Windows export still requires the exact pin.
    result = compiler.compile_generated_shader(shaders[0], common, dxc_executable=dxc,
                                                allow_unpinned_dxc=os.name != "nt")
    _, (_, _, _, scene, settings, _) = production.film_graph(REPO_ROOT, document)
    timing, _ = nw13_film.film_timing(scene, settings)
    feedback = nw13_history.read_feedback(graph)
    post = tmp_path / "post" / "shader.dxil"
    shader = replace(shaders[0], entry_point="FilmFeedback",
                     hlsl=nw13_history.emit_composite(feedback, scene, timing, *spec.extent))
    compiler.compile_generated_shader(shader, post, dxc_executable=dxc, allow_unpinned_dxc=os.name != "nt")
    metadata = nw13_film.compile_inline_ray_payload(graph, tmp_path / "ray", dxc,
                                                   allow_unpinned_dxc=os.name != "nt")
    ray = tmp_path / "ray" / "film_inline_ray.dxil"
    assert result["blob"] == common.read_bytes()
    assert metadata["inline_shader_bytes"] == ray.stat().st_size
    assert metadata["bounds_count"] == 17
    assert metadata["film_workload"]["raster"] == list(spec.extent)
    with pytest.raises(ValueError, match="baseline requires"):
        offline_shader_pack.validate_dxil_container(ray.read_bytes())
    assert all(path.stat().st_size > 0 for path in (common, post, ray))
    offline_shader_pack.validate_dxil_container(common.read_bytes())
    offline_shader_pack.validate_dxil_container(post.read_bytes())


@pytest.mark.parametrize("sampled", [False, True], ids=["stateless", "history"])
def test_film_raster_admission_fails_closed_across_lowering_paths(tmp_path, sampled):
    from dataclasses import replace
    import nw03_compiler as compiler
    import nw05_export as export
    import nw08_preview as preview
    import nw13_film as film

    document = production.load_production(REPO_ROOT, PRODUCTION)
    if not sampled:
        document["effects"].pop("temporal_feedback")
    source = tmp_path / "authored.nwgraph"
    production.import_graph(REPO_ROOT, document, source)
    canonical = compiler.load_graph(source)
    for invalid_options in ({"image_width": 96, "image_height": 54}, {"dispatch_groups": (7, 4, 1)},
                            {"dispatch_groups": (6, 4, 2)}, {"thread_group": (16, 8, 1)}):
        for lower in (compiler.lower_to_fused_hlsl, compiler.lower_to_selective_hlsl):
            shaders, diagnostics = lower(canonical, **invalid_options)
            assert not shaders and diagnostics[0]["code"] == "invalid_film"
    assert film.resolve_dispatch(canonical, canonical.nodes["film"]).groups == (6, 4, 1)
    (generated,), diagnostics = compiler.lower_to_fused_hlsl(canonical)
    assert not diagnostics
    misbound = replace(generated, hlsl=generated.hlsl.replace("#define FRAME_WIDTH 48", "#define FRAME_WIDTH 96"))
    with pytest.raises(compiler.CompilerError) as override:
        compiler.compile_package(source, tmp_path / "bad.nwp", dxc_executable="not-used",
                                 generated_shaders_override=(misbound,))
    assert "pre-lowered film source disagrees" in override.value.diagnostics[0]["message"]

    # The previous real counterexample: alter only the NW05 graph dimensions
    # while leaving the embedded film's workload declaration at 48x27.
    original = source.read_text(encoding="utf-8")
    mismatch = tmp_path / "mismatch.nwgraph"
    mismatch.write_text(original.replace("setting nw05_output_width 48", "setting nw05_output_width 96")
                        .replace("setting nw05_output_height 27", "setting nw05_output_height 54"), encoding="utf-8")
    document["rendering"].update(width=96, height=54)
    too_much = tmp_path / "over-budget.nwgraph"
    production.import_graph(REPO_ROOT, document, too_much)
    for path, message in ((mismatch, "disagree with graph output"), (too_much, "exceeds the verification-v1 evaluation budget")):
        graph = compiler.load_graph(path)
        shaders, diagnostics = compiler.lower_to_fused_hlsl(graph)
        assert not shaders and message in diagnostics[0]["message"]
        with pytest.raises(compiler.CompilerError) as direct:
            compiler.compile_package(path, tmp_path / "bad.nwp", dxc_executable="not-used")
        assert message in direct.value.diagnostics[0]["message"]
        with pytest.raises((compiler.CompilerError, export.ExportError)) as published:
            export.export_graph(path, tmp_path / "bad-export", allow_test_payloads=True, dxc_executable="not-used")
        assert message in str(published.value) or any(message in item["message"] for item in published.value.diagnostics)
        with pytest.raises(preview.PreviewError, match=message):
            preview.ReferencePreviewBackend().render(graph, 0, width=1920, height=1080)
        with pytest.raises(ValueError, match=message):
            film.compile_inline_ray_payload(graph, tmp_path / "bad-ray", "not-used")
    assert not any((tmp_path / name).exists() for name in ("bad.nwp", "bad-export", "bad-ray"))


def test_stateless_direct_package_and_studio_use_authored_raster(tmp_path, monkeypatch):
    import os
    import subprocess
    import nw03_compiler as compiler
    import nw08_preview as preview
    import nw09_export
    import nwp_package as nwp

    document = production.load_production(REPO_ROOT, PRODUCTION)
    document["effects"].pop("temporal_feedback")
    source = tmp_path / "stateless.nwgraph"
    production.import_graph(REPO_ROOT, document, source)
    graph = compiler.load_graph(source)
    tool = nw09_export._test_dxc(tmp_path / "dxc")
    package_path, report_path = tmp_path / "direct.nwp", tmp_path / "build.json"
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST", "1")
    result = subprocess.run([sys.executable, "tools/nodewerkc.py", "compile-package", str(source), str(package_path),
                             "--dxc", tool, "--allow-test-payloads", "--report", str(report_path)],
                            cwd=REPO_ROOT, env=os.environ.copy(), capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stdout + result.stderr
    package = nwp.decode_package(package_path.read_bytes())
    dispatch = next(command for command in package.frame if command.opcode == "frame.dispatch")
    assert tuple(op.value for op in dispatch.operands[:3]) == (6, 4, 1)
    assert next(item.size_bytes for item in package.resources if item.name == "output") == 48 * 27 * 16
    assert package.frame[-1].opcode == "frame.present"
    report = json.loads(report_path.read_bytes())
    assert report["film_workload"]["raster"] == [48, 27]
    assert report["profile"]["profile_fingerprint"] == package.capability.profile_fingerprint
    frame = preview.ReferencePreviewBackend().render(graph, 0, width=1920, height=1080)
    assert (frame.width, frame.height, len(frame.image_data)) == (48, 27, 48 * 27 * 16)


def test_inspection_profile_keeps_same_scene_and_admits_higher_native_detail(tmp_path, monkeypatch):
    from copy import deepcopy
    import nw05_export as export
    import nw09_export
    import nwp_package as nwp

    original = production.load_production(REPO_ROOT, PRODUCTION)
    detail = production.load_production(REPO_ROOT, REPO_ROOT / "fixtures/nw13/hotel_corridor.inspection.production.json")
    small, (_, _, _, _, small_settings, _) = production.film_graph(REPO_ROOT, original)
    large, (_, _, _, _, large_settings, _) = production.film_graph(REPO_ROOT, detail)
    assert original["id"] != detail["id"] and detail["presentation"] == {"mode": "maximized"}
    assert production.playback_song(REPO_ROOT, original) == production.playback_song(REPO_ROOT, detail)
    assert small.nodes["film"].params["scene"] == large.nodes["film"].params["scene"]
    for node in set(small.nodes) - {"film"}:
        assert (small.nodes[node].params, small.nodes[node].inputs) == (large.nodes[node].params, large.nodes[node].inputs)
    comparable = deepcopy(large_settings)
    comparable["rendering"].update(width=48, height=27)
    comparable["rendering"].pop("work_profile")
    assert comparable == small_settings
    for profile in (original, detail):
        regenerated = tmp_path / "compiled-source.nwgraph"
        production.import_graph(REPO_ROOT, profile, regenerated)
        assert regenerated.read_bytes() == (REPO_ROOT / profile["graph"]).read_bytes()
    model = production.validate_production(REPO_ROOT, detail)["film_workload"]
    assert model["raster"] == [320, 180] and model["dispatch_groups"] == [40, 23, 1]
    assert model["rgba32f_surface_bytes"] == 921_600
    assert model["max_scene_passes"] == 2 and model["work_units"] <= model["work_limit"]
    assert model["max_object_frame_initializations"] == 40 * 23 * 17 * 2
    assert "#define FILM_SHARED_OBJECTS 1" in film.emit(large, large.nodes["film"], entry_point="CSMain")
    assert "#define FILM_SHARED_OBJECTS 0" in film.emit(small, small.nodes["film"], entry_point="CSMain")
    projections = film.project_inspection_rasters(large, large.nodes["film"], [(320, 180), (512, 288), (640, 360)])
    assert projections[0]["within_raster_limits"] and projections[0]["within_work_limit"]
    assert projections[1]["within_raster_limits"] and not projections[1]["within_work_limit"]
    assert not projections[2]["within_raster_limits"] and not projections[2]["within_work_limit"]
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST", "1")
    result = export.export_graph(REPO_ROOT / detail["graph"], tmp_path / "inspection-export", allow_test_payloads=True,
                                 dxc_executable=nw09_export._test_dxc(tmp_path / "dxc"))
    artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
    assert artifact.manifest["film_workload"] == model
    assert artifact.package.history[0].state_bytes == model["rgba32f_surface_bytes"]
    assert all(tuple(op.value for op in command.operands[:3]) == (40, 23, 1) for command in artifact.package.frame
               if command.opcode in ("frame.dispatch", "frame.simulation_step"))


def test_shared_export_packages_the_preview_cue_bytes_and_integer_clock(tmp_path):
    import nw03_compiler as compiler
    import nw05_export
    import nw08_preview
    import nwp_package
    from test_nw05_export import _make_dxc

    document = production.load_production(REPO_ROOT, PRODUCTION)
    graph = REPO_ROOT / document["graph"]
    settings = nw05_export.ExportSettings(audio_song_path=str(REPO_ROOT / document["song"]))
    preview = nw08_preview.RuntimePackageExporter(settings=settings)
    expected = preview.selected_audio_payload(compiler.load_graph(graph))
    result = nw05_export.export_graph(
        graph, tmp_path / "export", settings=settings, dxc_executable=str(_make_dxc(tmp_path)),
        allow_test_payloads=True,
    )
    package = result.artifacts[nwp_package.COMMON_PROFILE_ID].package
    assert package.audio_song == expected == production.playback_song(REPO_ROOT, document)
    assert next(parameter for parameter in package.parameters if parameter.name == "time").type == "uint"


def test_controlled_scene_probes_isolate_expected_shadow_and_reflection():
    import nw13_artifact_measure as measure

    document = production.load_production(REPO_ROOT, PRODUCTION)
    graph, _ = production.film_graph(REPO_ROOT, document)
    dimensions = tuple(document["rendering"][axis] for axis in ("width", "height"))
    verdicts = {}
    receivers = {}
    for name, tick, variant in measure._probe_specs(graph, dimensions):
        altered, delta, channels = measure._response_channels(name, graph, variant, tick, dimensions)
        verdicts[name] = max(abs(delta[i]) for i in channels)
        if name in measure._STEADY_CONTROLS:
            receivers[name] = measure._steady_receiver(altered, dimensions[0])
    assert verdicts["moving_occluder_shadow"] > 0.03
    assert verdicts["off_camera_material_reflection"] > 0.15
    assert verdicts["steady_lamp_off"] > 0.1 and verdicts["steady_lamp_blocked"] > 0.1
    assert receivers["steady_lamp_off"] == pytest.approx(receivers["steady_lamp_blocked"], abs=1e-6)
    assert {name for name, _, _ in measure._probe_specs(graph, (320, 180))} == {
        "moving_occluder_shadow", "off_camera_material_reflection",
    }


def test_native_steady_controls_check_readbacks_in_common_and_dxr(tmp_path, monkeypatch):
    import struct
    import nw03_compiler
    import nw13_artifact_measure as measure
    import nw13_evidence

    document = production.load_production(REPO_ROOT, PRODUCTION)
    graph, _ = production.film_graph(REPO_ROOT, document)
    dimensions = (48, 27)
    off_name, blocked_name = measure._STEADY_CONTROLS
    controls = tuple(probe for probe in measure._probe_specs(graph, dimensions) if probe[0] in (off_name, blocked_name))
    monkeypatch.setattr(measure, "_probe_specs", lambda *_: controls)
    authored = {name: variant.nodes["film"].params["scene"] for name, _, variant in controls}
    x0, y0, x1, y1 = measure._STEADY_RECEIVER

    def pixels(receiver, other=0.1):
        image = []
        for y in range(27):
            for x in range(48):
                gray = receiver if x0 <= x < x1 and y0 <= y < y1 else other
                image.extend((gray, gray, gray, 1.0))
        return image

    def rgba(directory, tick, image):
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"tick-{tick:06d}.rgba32f"
        path.write_bytes(struct.pack(f"<{len(image)}f", *image))
        return path

    unlit = pixels(0.2)
    lit = pixels(0.5)
    source = tmp_path / "fixed-ticks"
    rgba(source, 0, lit)
    rgba(source, 120000, lit)
    rgba(source, 123200, pixels(0.5, other=0.2))
    (source / "native-frames.json").write_text(json.dumps({"frames": [
        {"tick": tick, "action_tick": 120000, "frozen": True} for tick in (120000, 123200)
    ]}), encoding="utf-8")
    monkeypatch.setattr(measure, "_reference_pixels", lambda variant, *_: lit if variant is graph else unlit)

    exports = []
    disagree = False

    def export(path, directory, *_args, selection=None, **_kwargs):
        name = directory.name
        assert nw03_compiler.load_graph(path).nodes["film"].params["scene"] == authored[name]
        exports.append((name, selection))
        return name

    def smoke(name, directory, _dimensions, *, tick, **_kwargs):
        assert tick == 0
        # Each negative still matches the independent CPU and Common tolerances;
        # their disagreement with one another must be rejected separately.
        image = pixels(0.215 if name == off_name else 0.185) if disagree else unlit
        capture = rgba(directory, tick, image)
        return {"status": "pass", "capture": capture.name, "capture_sha256": measure._sha256(capture.read_bytes())}

    monkeypatch.setattr(measure, "_export", export)
    monkeypatch.setattr(measure, "_smoke", smoke)

    def run(arm, **kwargs):
        return measure._native_controlled_proofs(
            document, graph, source, tmp_path / arm, tmp_path / f"build-{arm}", None, None, b"", None, **kwargs,
        )

    common = run("common")
    dxr_selection = {"feature": "dxr_inline_ray_query"}
    dxr = run("dxr", selection=dxr_selection, common_proofs=tmp_path / "common")
    assert exports == [(off_name, None), (blocked_name, None), (off_name, dxr_selection), (blocked_name, dxr_selection)]
    for proof in (common, dxr):
        assert proof["steady_lamp_controls"]["off_vs_blocked"]["image_within_tolerance"]
        assert proof[off_name]["receiver_luma_gain"] > 0.25
        assert proof[blocked_name]["receiver_luma_gain"] > 0.25
    assert dxr[off_name]["matched_common"]["image_within_tolerance"]
    assert dxr[blocked_name]["matched_common"]["image_within_tolerance"]
    disagree = True
    with pytest.raises(nw13_evidence.EvidenceError, match="blocked and disabled native steady lamps differ"):
        run("dxr-mismatch", selection=dxr_selection, common_proofs=tmp_path / "common")



def test_native_source_must_be_tracked_and_match_selected_revision(tmp_path):
    import subprocess
    import nw13_artifact_measure as measure
    import nw13_evidence

    location = tmp_path / "repo"
    location.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=location, check=True)
    (location / "film.nwgraph").write_bytes(b"authored")
    subprocess.run(["git", "add", "film.nwgraph"], cwd=location, check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@invalid.local",
                    "commit", "-qm", "fixture"], cwd=location, check=True)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=location, text=True).strip()
    assert measure._tracked_source(location, "film.nwgraph", revision) == ("film.nwgraph", b"authored")
    (location / "film.nwgraph").write_bytes(b"unbound")
    with pytest.raises(nw13_evidence.EvidenceError, match="differs"):
        measure._tracked_source(location, "film.nwgraph", revision)
    with pytest.raises(nw13_evidence.EvidenceError, match="tracked"):
        measure._tracked_source(location, "../not-owned.nwgraph", revision)


def test_typed_scene_history_is_real_and_legacy_film_remains_stateless(tmp_path, monkeypatch):
    import nw03_compiler as compiler
    import nw05_export as export
    import nw13_history
    import nwp_package as nwp

    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST", "1")
    document = production.load_production(REPO_ROOT, PRODUCTION)
    source = REPO_ROOT / document["graph"]
    graph = compiler.load_graph(source)
    feedback = nw13_history.read_feedback(graph)
    assert feedback.source_id == "corridor_render" and feedback.film_id == "film"
    assert graph.nodes[feedback.node_id].inputs == {
        "color": (feedback.source_id, "color"), "depth": (feedback.source_id, "depth"),
        "camera": (feedback.source_id, "camera"),
    }

    song = production.playback_song(REPO_ROOT, document)
    artifact = export.export_graph(source, tmp_path / "stateful", allow_test_payloads=True,
                                   audio_song_payload=song).artifacts[nwp.COMMON_PROFILE_ID]
    package = nwp.decode_package(artifact.package_bytes)
    assert package.audio_song == song and len(package.history) == 1
    record = package.history[0]
    assert record.values_per_element == 4 and record.element_count == 48 * 27
    assert record.initial_state == b"" and record.state_type == nw13_history.STATE_TYPE
    assert package.frame[0].opcode == "frame.set_timeline"
    assert [op.value for op in package.frame[0].operands] == [package.parameters[0].parameter_id, 0]
    steps = [ins for ins in package.frame if ins.opcode == "frame.simulation_step"]
    assert len(steps) == 1 and steps[0].operands[-2].value == 1
    assert steps[0].operands[-1].value == record.state_id
    assert [shader.entry_point for shader in package.shaders] == ["FilmSample", "FilmFeedback"]
    assert [(b.name, b.slot) for b in package.root_signatures[1].bindings if b.usage == "srv"] == [
        ("input", 0), ("film_current", 1)
    ]
    assert artifact.manifest["stateful_extension"]["sampled_scene_history"]["max_predecessor_dispatches_per_frame"] == 1
    assert artifact.manifest["present_geometry"] == {"width": 48, "height": 27}
    source_text = (tmp_path / "stateful" / "common.player.cpp").read_text(encoding="utf-8")
    assert "config.width = 48u;" in source_text and "config.height = 27u;" in source_text

    from dataclasses import replace
    assert any(row["code"] == "package_history_sampled_schedule" for row in
               nwp.validate_package_model(replace(package, parameters=package.parameters[:-1])))
    assert any(row["code"] == "package_history_sampled_schedule" for row in
               nwp.validate_package_model(replace(package, history=(replace(record, initial_state=b"x"),))))

    assert any(row["code"] == "package_history_sampled_schedule" for row in
               nwp.validate_package_model(replace(package, frame=package.frame[1:])))
    for target in (1, 7):
        wrong_order = list(package.frame)
        wrong_order.insert(target, wrong_order.pop(4))
        assert any(row["code"] == "package_history_sampled_schedule" for row in
                   nwp.validate_package_model(replace(package, frame=wrong_order)))
    wrong_view = list(package.frame)
    wrong_view[12] = replace(wrong_view[12], operands=(*wrong_view[12].operands[:2], wrong_view[13].operands[2]))
    assert any(row["code"] == "package_history_sampled_schedule" for row in
               nwp.validate_package_model(replace(package, frame=wrong_view)))

    bad = compiler.load_graph(source)
    bad.nodes[feedback.node_id].inputs["depth"] = (feedback.source_id, "color")
    assert any(row["code"] == "port_type_mismatch" for row in compiler.validate_graph_document(bad))
    with pytest.raises(ValueError, match="same film frame"):
        nw13_history.read_feedback(bad)

    old = {**document, "effects": {key: value for key, value in document["effects"].items()
                                 if key != "temporal_feedback"}}
    old_source = tmp_path / "stateless.nwgraph"
    production.import_graph(REPO_ROOT, old, old_source)
    old_package = export.export_graph(old_source, tmp_path / "stateless", allow_test_payloads=True,
                                      dxc_executable=__import__("nw09_export")._test_dxc(tmp_path / "dxc")
                                      ).artifacts[nwp.COMMON_PROFILE_ID].package
    assert not old_package.history and len(old_package.shaders) == 1

    import nw08_editor
    unrelated = compiler.load_graph(REPO_ROOT / "fixtures" / "nw05" / "procedural_image.nwgraph")
    for node in graph.nodes.values():
        if node.operator_id == "nw.render.present":
            continue
        renamed = replace(node, node_id=f"unreachable_{node.node_id}", inputs={
            port: (f"unreachable_{source}", output) for port, (source, output) in node.inputs.items()
        })
        unrelated.nodes[renamed.node_id] = renamed
    dead_source = tmp_path / "dead.nwgraph"
    dead_source.write_text(nw08_editor.emit_graph_text(unrelated), encoding="utf-8")
    dead_artifact = export.export_graph(dead_source, tmp_path / "dead", allow_test_payloads=True,
                                        dxc_executable=__import__("nw09_export")._test_dxc(tmp_path / "dxc")
                                        ).artifacts[nwp.COMMON_PROFILE_ID]
    assert not dead_artifact.package.history
    assert not {"nw.feedback.scene_image", "nw.render.film_frame"}.intersection(dead_artifact.manifest["retained"]["code"])
    dead_player = next((tmp_path / "dead").glob("*.player.cpp")).read_text(encoding="utf-8")
    assert all(marker not in dead_player for marker in ('"--headless"', '"--film-capture"', 'NW13_STARTUP_US='))
    with pytest.raises(export.ExportError, match="exceeds the byte ceiling"):
        export.export_graph(dead_source, tmp_path / "dead-capped", allow_test_payloads=True,
                            settings=export.ExportSettings(byte_ceiling=1),
                            dxc_executable=__import__("nw09_export")._test_dxc(tmp_path / "dxc"))


def test_scene_history_is_visible_before_cut_and_exactly_reset_after_seek():
    import nw13_film
    import nw13_history

    document = production.load_production(REPO_ROOT, PRODUCTION)
    graph, _ = production.film_graph(REPO_ROOT, document)
    oracle = nw13_film.FrameOracle(graph, graph.nodes["film"], width=48, height=27)
    effect = oracle.render(150400)
    assert render.image_difference(effect, oracle.sample(150400)[0])["max_abs_channel_error"] > 0.02
    for boundary in (192000, 240000):
        assert nw13_history.compatible_tick(boundary, oracle.resets) is None
        assert oracle.render(boundary) == oracle.sample(boundary)[0]
    assert oracle.render(150400) == effect
    assert [nw13_history.predecessor(x) for x in (0, 399, 400, 799, 800)] == [None, None, 0, 0, 400]


def test_scene_history_rejects_disoccluded_depth_before_blending():
    from dataclasses import replace
    import nw13_history

    document = production.load_production(REPO_ROOT, PRODUCTION)
    _graph, (_, _, _, scene, _, _) = production.film_graph(REPO_ROOT, document)
    camera = replace(scene_module.camera_state(scene, 0), position=(0.0, 0.0, 0.0),
                     forward=(0.0, 0.0, 1.0), up=(0.0, 1.0, 0.0), aspect=1.0)
    current = ([1.0, 0.0, 0.0, 1.0], [4.0], camera)
    stale = [0.0, 0.0, 1.0, 1.0]
    def project(depth):
        return nw13_history.composite(current, (stale, [depth], camera), width=1, height=1,
                                      weight=0.25, depth_tolerance=0.04)
    assert project(4.0) == [0.75, 0.0, 0.25, 1.0]
    assert project(2.0) == project(float("inf")) == current[0]


def test_portable_cpp_package_player_accepts_bounded_nonmonotonic_film_ticks(tmp_path, monkeypatch):
    import os
    import shutil
    import subprocess

    import nw05_export
    import nw09_export
    import nwp_package

    native = shutil.which("g++") or shutil.which("clang++")
    if os.name == "nt" or native is None:
        pytest.skip("portable C++ compiler required; Windows runs the actual readback proof")
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST", "1")
    document = production.load_production(REPO_ROOT, PRODUCTION)
    staged = nw05_export.export_graph(
        REPO_ROOT / document["graph"], tmp_path / "package", allow_test_payloads=True,
        dxc_executable=nw09_export._test_dxc(tmp_path / "dxc"),
    ).artifacts[nwp_package.COMMON_PROFILE_ID]
    package_path = tmp_path / "typed-film.nwp"
    package_path.write_bytes(staged.package_bytes)
    binary = tmp_path / "planner"
    sources = [
        "tests/nw13_scene_history_contract.cpp",
        "src/player/package_player.cpp", "src/player/package_loader.cpp", "src/player/diagnostics.cpp",
        "src/player/capability_requirements.cpp", "src/player/capability_check.cpp",
        "src/player/player_instrumentation.cpp", "src/player/resource_plan.cpp",
        "src/player/embedded_package.cpp", "src/platform/win32_window.cpp", "src/package/nwp_format.cpp",
    ]
    compile_result = subprocess.run([
        native, "-std=c++20", "-O1", "-DNW_PROFILE_DEV=1", "-ffunction-sections", "-fdata-sections",
        "-Wl,--gc-sections", "-I", "src", "-I", "src/player", "-I", "src/package", "-I", "src/platform",
        *sources, "-o", str(binary),
    ], cwd=REPO_ROOT, capture_output=True, text=True, timeout=90)
    assert compile_result.returncode == 0, compile_result.stderr
    result = subprocess.run([str(binary), str(package_path)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert "9 bounded predecessor steps" in result.stdout


@pytest.mark.parametrize("frozen", [False, True], ids=["full", "frozen"])
def test_generated_stateless_film_capture_matches_player_specialization(tmp_path, monkeypatch, frozen):
    import os
    import shutil
    import subprocess

    import nw05_export
    import nw09_export
    import nwp_package

    compiler = shutil.which("g++") or shutil.which("clang++")
    if os.name == "nt" or compiler is None:
        pytest.skip("portable C++ syntax check uses GCC or Clang")
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST", "1")
    document = production.load_production(REPO_ROOT, PRODUCTION)
    document["effects"].pop("temporal_feedback")
    source = tmp_path / "stateless.nwgraph"
    production.import_graph(REPO_ROOT, document, source)
    directory = tmp_path / "published"
    result = nw05_export.export_graph(
        source, directory, settings=nw05_export.ExportSettings(frozen_embedded_specialization=frozen),
        allow_test_payloads=True, dxc_executable=nw09_export._test_dxc(tmp_path / "dxc"),
    )
    artifact = result.artifacts[nwp_package.COMMON_PROFILE_ID]
    assert "nw.shader.film" in artifact.manifest["retained"]["code"] and not artifact.package.history
    generated = next(directory.glob("*.player.cpp"))
    command = [
        compiler, "-std=c++20", "-DNW_PROFILE_RELEASE=1", "-DNW_PACKAGE_AUDIO=0", "-DNW07_CAPTURE_CONTROLS=0",
        f"-DNW05_FROZEN_EMBEDDED_SPECIALIZATION={int(frozen)}", "-I", "src", str(generated),
    ]
    syntax = subprocess.run([*command, "-Werror=unused-variable", "-fsyntax-only"], cwd=REPO_ROOT,
                            capture_output=True, text=True, timeout=45)
    assert syntax.returncode == 0, syntax.stderr
    preprocessed = subprocess.run([*command, "-E", "-P"], cwd=REPO_ROOT, check=True,
                                  capture_output=True, text=True, timeout=45).stdout
    for marker in ('"--headless"', '"--film-capture"', "NW13_STARTUP_US=", "NW13_MANAGED_COMMITTED_BYTES="):
        assert (marker in preprocessed) is not frozen


@pytest.mark.parametrize("sampled_history", [True, False])
def test_film_export_reports_large_artifacts_without_waiving_validity(tmp_path, sampled_history, monkeypatch):
    from dataclasses import replace
    import ntpath
    import nw05_export as export
    import nw09_export
    import nw13_artifact_measure as measure
    import nwp_package as nwp
    from test_dependency_closure_and_accounting import build_synthetic_pe64

    document = production.load_production(REPO_ROOT, PRODUCTION)
    source = REPO_ROOT / document["graph"]
    if not sampled_history:
        document["effects"].pop("temporal_feedback")
        source = tmp_path / "stateless.nwgraph"
        production.import_graph(REPO_ROOT, document, source)
    template = tmp_path / "portable-pe-fixture.exe"
    template.write_bytes(build_synthetic_pe64(["kernel32.dll", "d3d12.dll"], extra_text_bytes=700_000))
    tool = nw09_export._test_dxc(tmp_path / "dxc")
    settings = export.ExportSettings(byte_ceiling=1, player_template=str(template))
    directory = tmp_path / "published"
    report_path = directory / "reports" / "full-export.json"
    result = export.export_graph(source, directory, allow_test_payloads=True, dxc_executable=tool,
                                 settings=settings, report_path=report_path)
    artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
    assert bool(artifact.package.history) is sampled_history
    assert "nw.shader.film" in artifact.manifest["retained"]["code"]
    generated_player = next(directory.glob("*.player.cpp")).read_text(encoding="utf-8")
    for marker in ('"--headless"', "config.headless = true;", '"--film-capture"',
                   '::fopen_s(&file, film_capture, "wb")', "player.readbackPresentedOutput(&image)",
                   "NW13_STARTUP_US=", "NW13_MANAGED_COMMITTED_BYTES="):
        assert marker in generated_player
    assert result.settings.byte_ceiling is None
    distribution = artifact.size_report["distribution"]
    assert distribution["byte_ceiling"] is None and distribution["within_byte_ceiling"] is None
    assert distribution["total_distributed_bytes"] > 700_000
    delivered = {p.relative_to(directory).as_posix(): p.stat().st_size for p in directory.rglob("*") if p.is_file()}
    assert distribution["total_distributed_bytes"] == sum(delivered.values())
    actual_auxiliary = {Path(name).as_posix(): length for name, length in distribution["artifact_files"].items()}
    assert actual_auxiliary[report_path.relative_to(directory).as_posix()] == report_path.stat().st_size
    if sampled_history:
        assert json.loads(report_path.read_bytes())["size_report"]["distribution"] == distribution
    original_ledger = (directory / "size-report.json").read_bytes()
    with monkeypatch.context() as windows:
        windows.setattr(export, "_publication_path_key", ntpath.normcase)
        for alias in ("SIZE-REPORT.JSON", "LINK-MANIFEST.JSON"):
            with pytest.raises(export.ExportError, match="replace an existing artifact path"):
                export.export_graph(source, directory, allow_test_payloads=True, dxc_executable=tool,
                                    settings=settings, report_path=directory / alias)
    assert (directory / "size-report.json").read_bytes() == original_ledger
    # The NW-13 native evidence description reads bytes, not a synthetic
    # observation or nominal ceiling. It neither runs nor claims this test PE.
    measured = measure._description(result)
    ledger = measured["size_accounting"]
    assert ledger["status"] == "informational"
    assert measured["distribution_bytes"] == distribution["total_distributed_bytes"]
    assert {Path(name).as_posix(): length for name, length in ledger["export_files"].items()} == delivered
    assert ledger["executable"]["linked_pe_bytes"] == template.stat().st_size
    assert ledger["executable"]["embedded_package_bytes"] == len(artifact.package_bytes)
    assert "smoke" not in measured
    inspected_directory = export.inspect_size(directory)
    assert inspected_directory["total_distributed_bytes"] == measured["distribution_bytes"]
    for inspection in (inspected_directory["artifacts"][0], export.inspect_size(directory / artifact.executable_name)):
        counted = inspection["distribution"]
        assert counted["byte_ceiling"] is None
        assert counted["total_distributed_bytes"] == measured["distribution_bytes"]
        assert inspection["dependency_cost_total_bytes"] == measured["distribution_bytes"]
        assert counted["player_template_bytes"] == template.stat().st_size
        assert counted["embedded_package_growth_bytes"] == len(artifact.executable_bytes) - template.stat().st_size
    broken = artifact.package_bytes[:-1] + bytes([artifact.package_bytes[-1] ^ 1])
    assert nwp.validate_package_bytes(artifact.package_bytes)[0] is True
    assert nwp.validate_package_bytes(broken)[0] is False
    exported_package = next(directory.glob("*.nwp"))
    exported_package.write_bytes(broken)
    with pytest.raises(measure.evidence.EvidenceError, match="differs from measured build bytes"):
        measure._description(result)
    with pytest.raises(export.ExportError, match="memory budget"):
        export.export_graph(source, tmp_path / "denied-memory", allow_test_payloads=True,
                            dxc_executable=tool, settings=replace(settings, memory_budget=1))


def test_single_file_film_cli_counts_requested_exe_and_manifest(tmp_path, capsys):
    import nodewerkc
    import nw05_export as export
    import nw09_export
    from test_dependency_closure_and_accounting import build_synthetic_pe64

    document = production.load_production(REPO_ROOT, PRODUCTION)
    source = REPO_ROOT / document["graph"]
    template = tmp_path / "template.exe"
    template.write_bytes(build_synthetic_pe64(["kernel32.dll", "d3d12.dll"], extra_text_bytes=700_000))
    output = tmp_path / "reel.v1.exe"
    manifest = output.with_suffix(".manifest.json")
    tool = nw09_export._test_dxc(tmp_path / "dxc")
    assert nodewerkc.main(["export", str(source), str(output), "--player-template", str(template),
                           "--allow-test-payloads", "--byte-ceiling", "1", "--dxc", str(tool)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert nodewerkc.main(["inspect-size", str(output)]) == 0
    parsed = json.loads(capsys.readouterr().out)
    dist = parsed["distribution"]
    assert parsed["distribution_discovered"]["executable_path"] == str(output)
    assert parsed["distribution_discovered"]["manifest_path"] == str(manifest)
    assert dist["artifact_files"] == {manifest.name: manifest.stat().st_size}
    assert dist["total_distributed_bytes"] == parsed["dependency_cost_total_bytes"] == output.stat().st_size + manifest.stat().st_size
    assert dist["player_template_bytes"] == template.stat().st_size
    assert dist["embedded_package_growth_bytes"] == output.stat().st_size - template.stat().st_size
    assert dist["embedded_package_growth_bytes"] == (dist["embedded_package_bytes"]
                                                      + dist["embedded_manifest_bytes"] + export.EMBED_FOOTER_SIZE)
    renamed = tmp_path / "standalone.exe"
    renamed.write_bytes(output.read_bytes())
    deployed = export.inspect_size(renamed)
    assert deployed["distribution"]["manifest_bytes"] == 0
    assert deployed["distribution"]["embedded_manifest_bytes"] == dist["embedded_manifest_bytes"]
    assert deployed["distribution"]["total_distributed_bytes"] == renamed.stat().st_size
    assert deployed["dependency_cost_total_bytes"] == renamed.stat().st_size

    # The same-stem CLI names alone are not a build identity. Replacing just
    # the package and loose manifest must not change the old EXE's attribution.
    old_manifest = manifest.read_bytes()
    old_embedded_package, _ = export.extract_embedded_package(output.read_bytes())
    document["rendering"]["width"] = 40
    different_graph = tmp_path / "changed.nwgraph"
    production.import_graph(REPO_ROOT, document, different_graph)
    package_path = output.with_suffix(".nwp")
    assert nodewerkc.main(["export", str(different_graph), str(package_path),
                           "--allow-test-payloads", "--dxc", str(tool)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert package_path.read_bytes() != old_embedded_package and manifest.read_bytes() != old_manifest
    old_exe = export.inspect_size(output)
    assert old_exe["distribution_discovered"]["manifest_path"] == ""
    assert old_exe["manifest_sha256"] == json.loads(old_manifest)["manifest_sha256"]
    assert old_exe["distribution"]["total_distributed_bytes"] == output.stat().st_size
    selected_package = export.inspect_size(package_path)
    assert selected_package["distribution_discovered"]["executable_path"] == ""
    assert selected_package["distribution_discovered"]["manifest_path"] == str(manifest)
    assert selected_package["distribution"]["total_distributed_bytes"] == package_path.stat().st_size + manifest.stat().st_size
    manifest.write_bytes(old_manifest)
    assert export.inspect_size(package_path)["distribution"]["total_distributed_bytes"] == package_path.stat().st_size
    manifest.write_bytes(b"not a manifest")
    assert export.inspect_size(output)["distribution"]["total_distributed_bytes"] == output.stat().st_size


def test_discarded_film_does_not_disable_legacy_ceiling_without_present(tmp_path):
    import nw03_compiler as compiler
    import nw05_export as export
    import nw05_optimizer as optimizer
    import nw08_editor
    import nw09_export
    import nwp_package as nwp

    document = production.load_production(REPO_ROOT, PRODUCTION)
    document["effects"].pop("temporal_feedback")
    film_source = tmp_path / "film.nwgraph"
    production.import_graph(REPO_ROOT, document, film_source)
    film = compiler.load_graph(film_source)
    plain = compiler.load_graph(REPO_ROOT / "fixtures" / "nw05" / "procedural_image.nwgraph")
    del plain.nodes["screen"]
    plain.layout.pop("screen", None)
    base = tmp_path / "base.nwgraph"
    base.write_text(nw08_editor.emit_graph_text(plain), encoding="utf-8")
    for node in film.nodes.values():
        if node.operator_id != "nw.render.present":
            assert node.node_id not in plain.nodes
            plain.nodes[node.node_id] = node
    plain.nodes["unused_bloom"] = compiler.GraphNode(
        "unused_bloom", "nw.post.bloom", "1.0.0", "frame", "gpu",
        params={"threshold": ["1"], "intensity": ["0.2"], "radius": ["1"], "resolution_scale": ["0.5"]},
        inputs={"image": ("corridor_render", "image")},
    )
    with_dead_film = tmp_path / "with-dead-film.nwgraph"
    with_dead_film.write_text(nw08_editor.emit_graph_text(plain), encoding="utf-8")
    assert [item.node_id for item in optimizer.semantic_outputs(plain)] == ["output"]
    tool = nw09_export._test_dxc(tmp_path / "dxc")
    packages = []
    for index, source in enumerate((base, with_dead_film)):
        with pytest.raises(export.ExportError, match="exceeds the byte ceiling"):
            export.export_graph(source, tmp_path / f"denied-{index}", allow_test_payloads=True,
                                dxc_executable=tool, settings=export.ExportSettings(byte_ceiling=1))
        result = export.export_graph(source, tmp_path / f"normal-{index}", allow_test_payloads=True, dxc_executable=tool)
        artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
        assert result.settings.byte_ceiling == export.DEFAULT_BYTE_CEILING
        assert "nw.shader.film" not in artifact.manifest["retained"]["code"]
        packages.append(artifact.package_bytes)
    assert packages[0] == packages[1]


@pytest.mark.parametrize("sampled_history", [True, False])
def test_auxiliary_ledger_binds_the_selected_executable(tmp_path, sampled_history):
    import hashlib
    import nw05_export as export
    import nw09_export
    import nwp_package as nwp
    from test_dependency_closure_and_accounting import build_synthetic_pe64

    document = production.load_production(REPO_ROOT, PRODUCTION)
    source = REPO_ROOT / document["graph"]
    if not sampled_history:
        document["effects"].pop("temporal_feedback")
        source = tmp_path / "stateless.nwgraph"
        production.import_graph(REPO_ROOT, document, source)
    tool = nw09_export._test_dxc(tmp_path / "dxc")
    artifacts = []
    for arm, timestamp in (("a", 20), ("b", 21)):
        template = tmp_path / f"template-{arm}.exe"
        template.write_bytes(build_synthetic_pe64(["kernel32.dll", "d3d12.dll"], time_date_stamp=timestamp))
        directory = tmp_path / arm
        result = export.export_graph(
            source, directory, allow_test_payloads=True, dxc_executable=tool,
            settings=export.ExportSettings(player_template=str(template)),
            report_path=directory / "reports" / "build.json",
        )
        artifacts.append(result.artifacts[nwp.COMMON_PROFILE_ID])
    a, b = artifacts
    manifest_bytes = export.optimizer.manifest_bytes(b.manifest)
    assert a.package_bytes == b.package_bytes and a.manifest == b.manifest
    assert a.executable_bytes != b.executable_bytes
    selected = tmp_path / "b" / b.executable_name
    size_sidecar = selected.parent / ("size-report.json" if sampled_history else f"{selected.stem}.size.json")
    size_record = json.loads(size_sidecar.read_bytes())
    assert size_record["export_file_binding"] == {
        "package_sha256": hashlib.sha256(b.package_bytes).hexdigest(),
        "manifest_file_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "executable_sha256": hashlib.sha256(b.executable_bytes).hexdigest(),
    }
    complete = export.inspect_size(selected)["distribution"]
    assert complete["total_distributed_bytes"] == b.size_report["distribution"]["total_distributed_bytes"]
    assert "reports/build.json" in complete["artifact_files"]
    selected.write_bytes(a.executable_bytes)
    mismatched = export.inspect_size(selected)["distribution"]
    assert mismatched["total_distributed_bytes"] == len(a.executable_bytes) + len(a.package_bytes) + len(manifest_bytes)
    assert "reports/build.json" not in mismatched["artifact_files"]
    assert not any(name.endswith("size.json") or name.endswith("size-report.json") for name in mismatched["artifact_files"])
    package_path = next(selected.parent.glob("*.nwp"))
    from_package = export.inspect_size(package_path)["distribution"]
    assert from_package["total_distributed_bytes"] == mismatched["total_distributed_bytes"]
    assert "reports/build.json" not in from_package["artifact_files"]
    selected.write_bytes(b.executable_bytes)
    size_record.pop("export_file_binding")
    size_sidecar.write_text(json.dumps(size_record), encoding="utf-8")
    assert "reports/build.json" not in export.inspect_size(selected)["distribution"]["artifact_files"]
