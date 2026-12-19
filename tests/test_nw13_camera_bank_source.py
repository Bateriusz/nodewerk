"""Authoring-only bank source validation over the stock camera schema."""
from dataclasses import replace
import json

import pytest

import film_camera_bank as bank
import film_camera_bank_source as source
import nw13_film as film
import nw13_scene as stock
from test_nw13_camera_bank_driver import _actual_scene, _source_proof, _tracked_graph


def _track(start, end, a, b):
    return {"keys": [{"tick": start, "degrees": a}, {"tick": end, "degrees": b}]}


@pytest.fixture
def input_scene():
    graph, root = _tracked_graph("smoothstep")
    document = json.loads(root.params["scene"][0])
    ordinary = json.dumps(document, separators=(",", ":"))
    first, middle, last = document["cameras"][0]["shots"]
    # Leave the final shot untracked: seeing it after a tracked cut does not
    # create a default/v1 fallback for a bank-active child.
    first["bank_track"] = _track(0, 4000, 359, 361)
    middle["bank_track"] = _track(4000, 8000, -0.0, -2)
    document["version"] = 2
    document["cameras"][0]["shots"] = [last, middle, first]
    raw = json.dumps(document, separators=(",", ":"))
    return graph, root, ordinary, raw


def test_v2_declarations_bind_real_stock_shots_without_case_order_or_mutation(input_scene):
    graph, root, ordinary, raw = input_scene
    src = source.read(raw)
    assert src.document == json.loads(raw)
    assert [row.shot_id for row in src.banks] == ["incoming", "previous"]
    core, _, extent = _actual_scene(graph, root)

    # Leaf-only witness: use the actual stock compiler's typed camera data
    # while substituting the source identity by hand. This is not a v2
    # compiler, export or rendering path. The eventual typed ingress compiles
    # the same declarations from its own original v2 document.
    bank_scene = replace(core, source=src.document)
    tracks = src.bind(bank_scene)
    assert list(tracks) == [0, 1]
    assert tracks[0].keys == (bank.BankKey(0,bank.q24(359)), bank.BankKey(4000,bank.q24(361)))
    assert tracks[1].keys == (bank.BankKey(4000,0), bank.BankKey(8000,bank.q24(-2)))
    assert tracks[0].phase_at(2000) == 0
    assert tracks[1].phase_at(4000) == 0
    assert tracks[1].phase_at(8000) == bank.q24(-2)
    assert 2 not in tracks
    with pytest.raises(bank.CameraBankError,match="retain its authored source"):
        src.bind(core)
    late_edit = src.document
    late_edit["cameras"][0]["shots"][1]["bank_track"]["keys"][1]["degrees"] = 42
    with pytest.raises(bank.CameraBankError,match="retain its authored source"):
        src.bind(replace(core,source=late_edit))
    with pytest.raises(bank.CameraBankError,match="typed interval"):
        src.bind(replace(bank_scene,shots=(replace(core.shots[0],end_tick=3999), *core.shots[1:])))
    with pytest.raises(bank.CameraBankError,match="does not bind a typed shot"):
        src.bind(replace(bank_scene,shots=core.shots[1:]))

    # Actual stock click/cut and eye/target motion use the same local tick as
    # the proof; their action clock can be frozen or reversed independently.
    assert stock.camera_state(core,3999,action_tick=9999).shot_id == "previous"
    assert stock.camera_state(core,4000,action_tick=30).shot_id == "incoming"
    assert stock.camera_state(core,4300).transition_weight == pytest.approx(.5)
    assert stock.camera_state(core,8000).shot_id == "cut"
    assert stock.camera_state(core,12000).shot_id == "cut"
    # A linked-style nonzero local offset is deliberately not global time.
    local0 = 3999
    witness = _source_proof(core,tracks,extent,visit_budget=50,
                            first_tick=local0,last_tick=local0+4002)
    assert witness.windows[0].start_tick == 3999 and witness.windows[0].shot_index == 0
    assert witness.windows[-1].end_tick_inclusive == 8001 and witness.windows[-1].shot_index == 2
    assert any(window.start_tick == 4000 and window.shot_index == 1 for window in witness.windows)
    assert json.loads(ordinary)["version"] == 1


def test_plain_v1_does_not_get_new_duplicate_or_bank_semantics(input_scene):
    graph,root,ordinary,raw = input_scene
    legacy = ordinary.replace('"version":1', '"version":42,"version":1',1)
    legacy = legacy.replace('"duration_ticks":12000','"duration_ticks":6100,"duration_ticks":12000',1)
    doc = source.read(legacy)
    assert doc.document == json.loads(legacy)
    assert not doc.banks
    initial,_,_ = _actual_scene(graph,root)
    root.params["scene"] = [legacy]
    repeated,_,_ = _actual_scene(graph,root)
    assert repeated.source == initial.source and repeated.shots == initial.shots
    assert doc.bind(repeated) == {}
    root.params["scene"] = [raw]
    with pytest.raises(ValueError,match="version 1|bank.*not connected"):
        film.admit_film(graph, root)


@pytest.mark.parametrize(("which", "match"), [
    ("v1","explicit nw13.scene version 2"),
    ("v2_float","explicit nw13.scene version 2"),
    ("v2_to_v1","duplicate JSON field 'version'"),
    ("v2_to_v1_no_track","duplicate JSON field 'version'"),
    ("drop_cameras","duplicate JSON field 'cameras'"),
    ("drop_bank","duplicate JSON field 'bank_track'"),
    ("duplicate_degree","duplicate JSON field 'degrees'"),
    ("duplicate_tick","duplicate JSON field 'tick'"),
    ("duplicate_keys","duplicate JSON field 'keys'"),
    ("empty","at least one camera bank track"),
    ("misplaced","only allowed directly on"),
    ("unknown_interpolation","exactly tick and degrees"),
    ("non_finite","finite JSON number"),
    ("bool_tick","supported integer presentation tick"),
    ("wrong_start","anchor the shot start and end"),
    ("duplicate_shot","unique nonempty strings"),
    ("duplicate_key_time","strictly increasing"),
    ("half_turn","ambiguous half-turn"),
])
def test_bank_attempts_never_silently_disappear(input_scene,which,match):
    _,_,ordinary,raw = input_scene
    if which == "v1":
        modified = raw.replace('"version":2','"version":1',1)
    elif which == "v2_float":
        modified = raw.replace('"version":2','"version":2.0',1)
    elif which == "v2_to_v1":
        modified = raw.replace('"version":2','"version":2,"version":1',1)
    elif which == "v2_to_v1_no_track":
        modified = ordinary.replace('"version":1','"version":2,"version":1',1)
    elif which == "drop_cameras":
        modified = raw[:-1]+',"cameras":[]}'
    elif which == "drop_bank":
        modified = raw.replace('"bank_track":{','"bank_track":null,"bank_track":{',1)
    elif which == "duplicate_degree":
        modified = raw.replace('"degrees":-0.0','"degrees":180,"degrees":-0.0',1)
    elif which == "duplicate_tick":
        modified = raw.replace('"tick":4000,"degrees":','"tick":7000,"tick":4000,"degrees":',1)
    elif which == "duplicate_keys":
        modified = raw.replace('"bank_track":{"keys":[','"bank_track":{"keys":[],"keys":[',1)
    elif which == "empty":
        modified = ordinary.replace('"version":1','"version":2',1)
    else:
        doc = json.loads(raw)
        shots = doc["cameras"][0]["shots"]
        active = shots[1]["bank_track"]["keys"]
        if which == "misplaced":
            doc["bank_track"] = shots[1].pop("bank_track")
        elif which == "unknown_interpolation":
            active[1]["interpolation"] = "step"
        elif which == "non_finite":
            active[1]["degrees"] = float("inf")
        elif which == "bool_tick":
            active[0]["tick"] = True
        elif which == "wrong_start":
            active[0]["tick"] += 1
        elif which == "duplicate_shot":
            shots[2]["id"] = shots[1]["id"]
        elif which == "duplicate_key_time":
            active.insert(1,dict(active[0]))
        elif which == "half_turn":
            active[1]["degrees"] = 180
        else:
            assert False, which
        modified = json.dumps(doc)
    with pytest.raises(bank.CameraBankError,match=match):
        source.read(modified)


def test_new_schema_only_extends_v1_and_matches_the_authored_v2_shape():
    from pathlib import Path
    from schema_validator import SchemaValidationError, validate_instance

    root = Path(__file__).resolve().parents[1]
    schemas = root / "schemas"
    v1 = json.loads((schemas/"nw13-scene.v1.json").read_bytes())
    v2 = json.loads((schemas/"nw13-scene.v2.json").read_bytes())
    raw = (root/"fixtures/nw13/hotel_corridor.scene.json").read_bytes()
    before = json.loads(raw)
    banked = json.loads(raw)
    banked["version"] = 2
    shot = banked["cameras"][0]["shots"][0]
    shot["bank_track"] = _track(shot["start_tick"],shot["end_tick"],359,361)
    validate_instance(before,v1)
    validate_instance(banked,v2)
    with pytest.raises(SchemaValidationError):
        validate_instance(banked,v1)
    with pytest.raises(SchemaValidationError):
        validate_instance(before,v2)
    before["version"] = 2
    with pytest.raises(SchemaValidationError,match="contains"):
        validate_instance(before,v2)

    assert source.read(json.dumps(banked)).banks[0].shot_id == shot["id"]
    shot["bank_track"]["keys"][1]["interpolation"] = "step"
    with pytest.raises(SchemaValidationError,match="interpolation"):
        validate_instance(banked,v2)

    # The current repository validator resolves only local references, so the
    # standalone v2 file preserves the entire unchanged v1 body explicitly.
    for field in ("$id","title","description"):
        v2[field] = v1[field]
    v2["properties"]["version"]["const"] = 1
    del v2["properties"]["cameras"]["contains"]
    del v2["$defs"]["bank_track"],v2["$defs"]["bank_key"]
    del v2["$defs"]["shot"]["properties"]["bank_track"]
    assert v2 == v1
