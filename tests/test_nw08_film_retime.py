"""NW-16 Studio selection retime, from the GUI action to the production wire."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import film_scene_table as wire
from nw08_editor import EditorError
from nw08_film_retime import FilmKeyRef
from nw08_gui import GuiActions
from nw08_studio import StudioApplication
from nw08_test_toolchain import create_toolchain
import nw13_film
import nw13_production
import nw13_scene
import nwp_package

FILM = "film"
POSITION = "transform.position"
ROTATION = "transform.rotation"
SCALE = "transform.scale"
DURATION = 48_000
BOOTS = ("protagonist_left_boot", "protagonist_right_boot")


def _document(app: StudioApplication) -> dict:
    return json.loads(app.session.node(FILM).params["scene"][0])


def _track(document: dict, object_id: str, channel: str) -> list[dict]:
    obj = next(obj for obj in document["objects"] if obj["id"] == object_id)
    return next(track["keys"] for track in obj["tracks"] if track["channel"] == channel)


def _state(app: StudioApplication) -> tuple:
    session = app.session
    return (session.source_text, session.semantic_digest, session.snapshot_generation,
            session.can_undo, session.can_redo, session.timeline_tick, session.selection,
            session.draft_diagnostics, app.pipeline.queue.snapshot_generation)


def _changed(edit) -> bool:
    return edit.valid and edit.semantic_digest != edit.previous_semantic_digest


def _sample(app: StudioApplication, presentation_tick: int):
    app.scrub(presentation_tick)
    assert app.session.timeline_tick == presentation_tick
    graph = app.session.document
    _, _, _, scene, settings, _ = nw13_film.read_film(graph, graph.nodes[FILM])
    timeline, _ = nw13_film.film_timing(scene, settings)
    action_tick = timeline.at(app.session.timeline_tick)["action_tick"]
    return scene, timeline, action_tick


def _package(actions: GuiActions, path: Path):
    report = actions.export_to(path)
    raw = (path / f'{report["profile_id"].replace(".", "_")}.nwp').read_bytes()
    package = nwp_package.decode_package(raw)
    assert package.audio_song
    blob = next(p.value for p in package.parameters if p.type == "film_scene_v1")
    assert wire.validate(blob)
    return report, raw, package.audio_song, blob


def _packed_rotation(blob: bytes, scene: nw13_scene.Scene, object_id: str):
    item = list(scene.objects).index(object_id)
    header = wire.HEADER.unpack_from(blob)
    obj = wire.OBJECT.unpack_from(blob, header[7] + item * wire.OBJECT.size)
    first, count = obj[14:16]
    return [wire.KEY.unpack_from(blob, header[11] + (first + i) * wire.KEY.size)
            for i in range(count)]


def test_latchkey_brass_hinge_retime_through_studio_undo_seek_and_export(tmp_path, monkeypatch):
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST", "1")
    production = nw13_production.load_production(ROOT, "productions/nw15/latchkey.production.json")
    source = ROOT / production["graph"]
    score = ROOT / production["song"]
    source_bytes, score_bytes = source.read_bytes(), score.read_bytes()
    scratch = tmp_path / "latchkey-scratch.nwgraph"
    scratch.write_bytes(source_bytes)
    toolchain = create_toolchain(tmp_path / "fixture-dxc")
    app = StudioApplication.create(
        scratch, dxc_executable=toolchain["dxc"], allow_test_payloads=True,
        export_settings={"byte_ceiling": None, "audio_song_path": str(score)},
    )
    actions = GuiActions(app)
    later_tick, contact_tick = 1_015_200, 996_960
    before_scene, before_timeline, before_action = _sample(app, contact_tick)
    assert before_action == contact_tick
    assert before_timeline.cue_onsets("heel-contact") == (contact_tick,)
    assert nw13_scene.camera_state(before_scene, contact_tick).shot_id == "brass_hinge"
    before_doc = _document(app)
    before_source = app.session.source_text
    before_digest = app.session.semantic_digest
    before_generation = app.session.snapshot_generation
    before_render = app.session.node(FILM).params["production"][:]
    before_report, before_package, before_song, before_blob = _package(actions, tmp_path / "before")
    assert before_song == nw13_production.playback_song(ROOT, production)

    catalog = actions.film_key_catalog(FILM)
    selected = tuple(FilmKeyRef(boot, ROTATION, 986_400) for boot in BOOTS)
    assert all(key in catalog.keys for key in selected)
    result = actions.retime_film_keys(catalog, selected, +2_000)
    assert _changed(result)
    assert result.snapshot_generation == before_generation + 1
    assert app.session.can_undo and not app.session.can_redo
    after_source = app.session.source_text
    after_doc = _document(app)
    expected = copy.deepcopy(before_doc)
    for boot in BOOTS:
        key = next(k for k in _track(expected, boot, ROTATION) if k["tick"] == 986_400)
        key["tick"] = 988_400
    # Includes the hinged leaf, cuts, cues, cameras, object order, values and modes.
    assert after_doc == expected
    assert app.session.node(FILM).params["production"] == before_render

    after_scene, after_timeline, after_action = _sample(app, contact_tick)
    assert after_action == contact_tick
    assert after_timeline.cue_onsets("heel-contact") == (contact_tick,)
    assert next(c["tick"] for c in after_scene.cues if c["id"] == "heel-contact") == contact_tick
    assert after_timeline.at(later_tick)["action_tick"] == later_tick
    for boot in BOOTS:
        a = before_scene.objects[boot].tracks[ROTATION].value_at(contact_tick)
        b = after_scene.objects[boot].tracks[ROTATION].value_at(contact_tick)
        assert a != pytest.approx(b), (boot, a, b)
        assert nw13_scene.world_matrix(before_scene, boot, contact_tick) != nw13_scene.world_matrix(
            after_scene, boot, contact_tick)
    for object_id in (*BOOTS, "protagonist_root", "hinged_leaf"):
        assert nw13_scene.world_matrix(after_scene, object_id, later_tick) == nw13_scene.world_matrix(
            before_scene, object_id, later_tick)

    saved = app.session.save(tmp_path / "retimed.nwgraph")
    assert saved.read_bytes() == after_source.encode("utf-8")
    after_report, after_package, after_song, after_blob = _package(actions, tmp_path / "after")
    assert before_package != after_package and before_blob != after_blob
    assert before_report["package_sha256"] != after_report["package_sha256"]
    assert after_song == before_song
    for boot in BOOTS:
        initial = _packed_rotation(before_blob, before_scene, boot)
        moved = _packed_rotation(after_blob, after_scene, boot)
        assert moved == [(988_400 if tick == 986_400 else tick, *value)
                         for tick, *value in initial]

    reopened = app.reopen(saved)
    assert reopened.session.source_text == after_source
    assert not reopened.session.can_undo
    _, reopened_timeline, seek_tick = _sample(reopened, later_tick)
    assert seek_tick == later_tick
    assert reopened_timeline.cue_onsets("heel-contact") == (contact_tick,)
    reopened_scene, _, seek_tick = _sample(reopened, contact_tick)
    assert seek_tick == contact_tick  # Seek backwards, without a mutable sample cursor.
    for boot in BOOTS:
        assert nw13_scene.world_matrix(reopened_scene, boot, contact_tick) == nw13_scene.world_matrix(
            after_scene, boot, contact_tick)
    reopened_actions = GuiActions(reopened)
    assert _package(reopened_actions, tmp_path / "reopened")[1] == after_package

    assert _changed(app.undo()) and not app.session.can_undo and app.session.can_redo
    assert app.session.source_text == before_source and app.session.semantic_digest == before_digest
    assert _package(actions, tmp_path / "undone")[1] == before_package
    assert _changed(app.redo()) and not app.session.can_redo
    assert app.session.source_text == after_source
    assert scratch.read_bytes() == source.read_bytes() == source_bytes
    assert score.read_bytes() == score_bytes
    reopened_actions.close()
    reopened.close()
    actions.close()
    app.close()


def _test_graph(path: Path, *, duplicate: bool = False, empty_endpoints: bool = False) -> Path:
    def key(tick, value, interpolation="linear"):
        return {"tick": tick, "value": value, "interpolation": interpolation}

    def track(channel, *keys):
        return {"channel": channel, "value_type": "vec3", "keys": list(keys)}

    first_tick = 5 if empty_endpoints else 0
    final_tick = DURATION - 5 if empty_endpoints else DURATION
    position = track(POSITION, key(first_tick, [-1, 0, 0]), key(10, [0, 0, 0]),
                     key(20, [1, 0, 0], "smoothstep"), key(40, [2, 0, 0]))
    if duplicate:
        position["keys"].append(key(40, [3, 0, 0], "step"))
    scene = {
        "format": "nw13.scene", "version": 1, "duration_ticks": DURATION, "tick_rate_hz": 48_000,
        "bounds": {"minimum": [-12, -12, -12], "maximum": [12, 12, 12]},
        "materials": [{"id": "plain"}],
        "objects": [
            {"id": "mover", "geometry": "sphere", "material": "plain", "tracks": [
                position, track(SCALE, key(0, [1, 1, 1]), key(10, [1, 2, 1]))]},
            {"id": "turner", "geometry": "sphere", "material": "plain",
             "transform": {"position": [0, 2, 0]}, "tracks": [
                track(ROTATION, key(0, [0, 0, 0]), key(20, [0, 0, 30], "step"),
                      key(final_tick, [0, 0, 60], "smoothstep"))]},
        ],
        "cameras": [{"id": "camera", "shots": [{"id": "shot", "start_tick": 0,
            "end_tick": DURATION, "position": [0, 0, 6], "target": [0, 0, 0], "up": [0, 1, 0],
            "projection": {"fov_degrees": 45, "aspect": 16/9, "near": 0.1, "far": 12}}]}],
        "cues": [{"id": "beat", "tick": 20, "kind": "action", "policy": "one-shot"}],
    }
    geometry = {"format": "nw13.geometry", "schema_version": 1, "root": {
        "id": "sphere", "operator": "nw.geom.sphere", "version": "1.0.0", "parameters": {"radius": 0.5}}}
    settings = {"rendering": {"work_profile": "production-v1", "width": 32, "height": 18,
        "max_steps": 32, "max_distance": 12, "epsilon": 0.002, "samples": 1,
        "shadows": False, "reflection_bounces": 0}}
    path.write_text(nw13_film.import_graph(geometry, scene, settings, source_name=str(path)),
                    encoding="utf-8", newline="\n")
    return path


def test_mixed_retime_is_order_independent_accepts_vacated_ticks_and_preserves_steps(tmp_path):
    path = _test_graph(tmp_path / "mixed.nwgraph")
    first, second = [StudioApplication.create(path) for _ in range(2)]
    selection = (FilmKeyRef("mover", POSITION, 10), FilmKeyRef("turner", ROTATION, 20),
                 FilmKeyRef("mover", POSITION, 20))
    original = _document(first)
    for app, refs in ((first, selection), (second, tuple(reversed(selection)))):
        catalog = app.film_key_catalog(FILM)
        assert all(ref in catalog.keys for ref in selection)
        app.scrub(20)  # A non-semantic edit does not stale the catalogue.
        baseline = _state(app)
        assert not _changed(app.retime_film_keys(catalog, refs, 0))
        assert _state(app) == baseline
        assert _changed(app.retime_film_keys(catalog, refs, +10))

    assert first.session.source_text == second.session.source_text
    assert first.session.semantic_digest == second.session.semantic_digest
    expected = copy.deepcopy(original)
    moved_positions = _track(expected, "mover", POSITION)
    moved_positions[1]["tick"], moved_positions[2]["tick"] = 20, 30
    _track(expected, "turner", ROTATION)[1]["tick"] = 30
    assert _document(first) == expected  # Occupied tick 20 was vacated by this same transaction.
    compiled = nw13_scene.compile_scene(expected)
    rotation = compiled.objects["turner"].tracks[ROTATION]
    # The existing step semantics are right-inclusive: tick 30 itself samples the previous key.
    assert rotation.value_at(30) == (0.0, 0.0, 0.0)
    assert rotation.value_at(31)[2] >= 30.0

    new_selection = tuple(FilmKeyRef(key.object_id, key.channel, key.tick + 10) for key in selection)
    assert _changed(first.retime_film_keys(first.film_key_catalog(FILM), new_selection, -10))
    assert _document(first) == original
    assert _changed(second.undo()) and not second.session.can_undo
    assert _document(second) == original
    first.close()
    second.close()


@pytest.mark.parametrize(("keys", "offset"), [
    ((FilmKeyRef("turner", ROTATION, 20), FilmKeyRef("mover", POSITION, 10)), 30),  # collision with 40
    ((FilmKeyRef("mover", POSITION, 10),), -11),
    ((FilmKeyRef("turner", ROTATION, DURATION),), 1),
    ((FilmKeyRef("turner", ROTATION, 20),), 1 << 64),
    ((FilmKeyRef("mover", POSITION, 10),), 1.5),
    ((FilmKeyRef("mover", POSITION, 10),), True),
    ((FilmKeyRef("mover", POSITION, 10),), "+10"),
    ((FilmKeyRef("mover", POSITION, 10), FilmKeyRef("mover", POSITION, 10)), 10),
    ((FilmKeyRef("mover", POSITION, 11),), 10),
    ((FilmKeyRef("mover", POSITION, "10"),), 10),
    ((FilmKeyRef("mover", POSITION, False),), 10),  # False must not alias valid tick 0.
    ((FilmKeyRef("missing", POSITION, 10),), 10),
    ((FilmKeyRef("mover", SCALE, 10),), 10),
    ((), 10),
])
def test_invalid_retime_leaves_scene_and_existing_redo_untouched(tmp_path, keys, offset):
    app = StudioApplication.create(_test_graph(tmp_path / "invalid.nwgraph"))
    seeds = app.film_key_catalog(FILM)
    assert _changed(app.retime_film_keys(seeds, (FilmKeyRef("turner", ROTATION, 20),), -1))
    assert _changed(app.undo())
    assert app.session.can_redo and not app.session.can_undo
    catalog = app.film_key_catalog(FILM)
    before = _state(app)
    with pytest.raises(EditorError):
        app.retime_film_keys(catalog, keys, offset)
    assert _state(app) == before
    assert _changed(app.redo())
    assert any(k["tick"] == 19 for k in _track(_document(app), "turner", ROTATION))
    app.close()


def test_uncolliding_retime_that_breaks_film_admission_is_atomic(tmp_path):
    path = _test_graph(tmp_path / "wide-motion.nwgraph")
    initial = StudioApplication.create(path)
    document = _document(initial)
    document["bounds"] = {"minimum": [-2.1e38] * 3, "maximum": [2.1e38] * 3}
    _track(document, "mover", POSITION)[:] = [
        {"tick": 0, "value": [-2e38, 0, 0]},
        {"tick": 20, "value": [0, 0, 0]},
        {"tick": 40, "value": [2e38, 0, 0]},
    ]
    assert _changed(initial.set_parameter(FILM, "scene", [json.dumps(document)]))
    app = initial.reopen(initial.session.save(tmp_path / "wide-valid.nwgraph"))
    _sample(app, 20)  # Ordinary admission accepts the finite two-span source.
    catalog = app.film_key_catalog(FILM)
    before = _state(app)
    selection = (FilmKeyRef("turner", ROTATION, 20), FilmKeyRef("mover", POSITION, 20))
    # No key collision. Moving the zero midpoint after tick 40 creates a lerp
    # directly from -2e38 to +2e38; the existing binary32 admission rejects it.
    with pytest.raises(EditorError, match="binary32 right-left difference"):
        app.retime_film_keys(catalog, selection, +30)
    assert _state(app) == before
    app.close()
    initial.close()


def test_retime_accepts_unoccupied_timeline_endpoints(tmp_path):
    app = StudioApplication.create(_test_graph(tmp_path / "ends.nwgraph", empty_endpoints=True))
    for reference, delta in ((FilmKeyRef("mover", POSITION, 5), -5),
                             (FilmKeyRef("turner", ROTATION, DURATION - 5), 5)):
        assert _changed(app.retime_film_keys(app.film_key_catalog(FILM), (reference,), delta))
    assert _track(_document(app), "mover", POSITION)[0]["tick"] == 0
    assert _track(_document(app), "turner", ROTATION)[-1]["tick"] == DURATION
    # Crossing stationary keys is valid when the destination is unoccupied.
    pick = (FilmKeyRef("mover", POSITION, 10),)
    assert _changed(app.retime_film_keys(app.film_key_catalog(FILM), pick, +40))
    assert [k["tick"] for k in _track(_document(app), "mover", POSITION)] == [0, 20, 40, 50]
    app.close()


def test_ambiguous_source_not_selectable_and_unrelated_legacy_keys_keep_order(tmp_path):
    app = StudioApplication.create(_test_graph(tmp_path / "ambiguous.nwgraph", duplicate=True))
    catalog = app.film_key_catalog(FILM)
    repeated = FilmKeyRef("mover", POSITION, 40)
    assert repeated in catalog.ambiguous and repeated not in catalog.keys
    before = _state(app)
    with pytest.raises(EditorError):
        app.retime_film_keys(catalog, (FilmKeyRef("turner", ROTATION, 20), repeated), +5)
    assert _state(app) == before
    legacy = _track(_document(app), "mover", POSITION)[-2:]
    assert _changed(app.retime_film_keys(catalog, (FilmKeyRef("mover", POSITION, 20),), +5))
    assert _track(_document(app), "mover", POSITION)[-2:] == legacy
    app.close()


def test_retime_rejects_stale_catalogue_after_edit_undo_and_reopen(tmp_path):
    path = _test_graph(tmp_path / "stale.nwgraph")
    app = StudioApplication.create(path)
    catalog = app.film_key_catalog(FILM)
    pick = (FilmKeyRef("turner", ROTATION, 20),)
    assert _changed(app.retime_film_keys(catalog, pick, +5))
    after_edit = _state(app)
    with pytest.raises(EditorError):
        app.retime_film_keys(catalog, pick, +6)
    assert _state(app) == after_edit
    assert _changed(app.undo())
    after_undo = _state(app)
    with pytest.raises(EditorError):
        app.retime_film_keys(catalog, pick, +6)  # Same bytes, stale editor generation.
    assert _state(app) == after_undo
    reopened = app.reopen(path)
    after_open = _state(reopened)
    with pytest.raises(EditorError):
        reopened.retime_film_keys(catalog, pick, +6)  # Same bytes and generation, wrong session.
    assert _state(reopened) == after_open
    reopened.close()
    app.close()
