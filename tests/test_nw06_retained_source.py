"""Actual red-house source controls. These tests do not observe native pixels."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_layout as layout

SOURCE = ROOT / "samples/debris-village-study/red-house-fragments.nwgraph"


@pytest.fixture(scope="module")
def document():
    return compiler.load_graph(SOURCE)


@pytest.fixture(scope="module")
def scene(document):
    return retained.read(document)


def test_actual_house_and_source_ordered_fragment_inventory(scene):
    assert len(scene.assembly["prototypes"]) == 43
    assert Counter(p["kind"] for p in scene.assembly["prototypes"]) == {"box":25,"grid":16,"cylinder8":2}
    assert len(scene.assembly["placements"]) == 376
    assert len(scene.triangles) == 2580
    assert [(r["material"],r["first_index"],r["index_count"]) for r in scene.ranges] == [
        (0,0,144),(11801,144,144),(11804,288,144),(15706,432,576),(21522,1008,576),
        (23116,1584,144),(25920,1728,24),(26318,1752,36),(26464,1788,504),
        (31212,2292,144),(35365,2436,1344),(38533,3780,30),(38539,3810,96),
        (39539,3906,6),(42000,3912,672),(40716,4584,336),(38389,4920,24),
        (42232,4944,336),(42253,5280,2460)]
    assert Counter(branch for branch,_ in scene.faces) == {10351:192,10352:384,10364:28,10365:28}
    expected = [1,4,6,10,14,18,22,26,30,34,38,42,46,50,54,58,62,67,101,135,169,203,237,271,305,339,373,407]
    for branch in (10364,10365):
        assert [face.source_face for b,face in scene.faces if b==branch] == expected
    assert scene.duration == 705097
    assert scene.viewport == (0,60,1920,960)


def test_literal_draw_authority_matches_approved_real_ranges(scene):
    rows = layout.draw_rows(((scene.ranges,scene.palette),),len(scene.faces))
    blob = layout.draw_blob(rows)
    assert len(rows)==35 and len(blob)==4496
    assert struct.unpack_from("<4I",blob)==(0x314c4452,1,35,10)
    assert [r[layout.STATE] for r in rows[:19]] == [0x100]*15+[0x101,0x100,0x102,0x102]
    assert len({r[layout.ARGUMENT] for r in rows})==35
    assert len({r[layout.VS] for r in rows})==35
    assert [r[layout.TARGET_DEPTH] for r in rows[19:31]]==list(range(40,52))
    assert all(r[layout.INDEX_COUNT]==22752 and r[layout.VERTEX_COUNT]==15168 for r in rows[19:])
    assert [r[layout.STATE] for r in rows[31:]]==[0x104,0x105,0x105,0x106]
    roles = layout.compute_roles((7740,),632,rows,(1920,1080))
    assert next(r for r in roles if r.role=="producer").dispatch==(121,1,1)
    assert next(r for r in roles if r.role=="receiver").dispatch==(356,1,1)
    assert next(r for r in roles if r.role=="pose").dispatch==(10,1,1)


def test_editable_source_roundtrip_material_and_geometry_changes(document,scene):
    text = compiler.emit_semantic_graph_text(document)
    reopened, diagnostics = compiler.parse_graph_text(text)
    assert not diagnostics and retained.read(reopened)==scene
    changed = deepcopy(reopened)
    image = next(n for n in changed.nodes.values() if n.operator_id=="nw.texture.render_once")
    raw=json.loads(image.params["materials"][0]); raw["rows"][0]["color0"]=[1,0,0]
    image.params["materials"]=[json.dumps(raw)]
    edited=retained.read(changed)
    assert edited.palette!=scene.palette and edited.faces==scene.faces
    assert edited.ranges==scene.ranges and edited.triangles==scene.triangles


def test_finite_source_rejects_foreign_payload_and_dead_dependency(document):
    changed=deepcopy(document)
    house=next(n for n in changed.nodes.values() if n.operator_id=="nw.mesh.assembly")
    raw=json.loads(house.params["recipe"][0]);raw["raw_vertices"]=[0,0,0]
    house.params["recipe"]=[json.dumps(raw)]
    with pytest.raises(ValueError,match="expected fields"):
        retained.read(changed)
    changed=deepcopy(document); node=deepcopy(next(iter(changed.nodes.values())))
    node.node_id="unused"; changed.nodes[node.node_id]=node
    with pytest.raises(ValueError,match="dead side|one Present"):
        retained.read(changed)


def test_source_observer_has_exact_view_and_size_scope(document):
    changed=deepcopy(document)
    render=next(n for n in changed.nodes.values() if n.operator_id=="nw.render.retained_passes")
    render.params["output_view"]=["retained_level0"]
    with pytest.raises(ValueError,match="512 square"):
        retained.read(changed)
    render.params["output_view"]=["receiver"];render.params["observed_image"]=["1"]
    with pytest.raises(ValueError,match="actual declared image"):
        retained.read(changed)


CLOTHING_FIXTURE = ROOT / "fixtures/nw06/retained-clothing"


def test_dual_source_keeps_closed_mesh_image_pairs_and_source_planes():
    graph = compiler.load_graph(CLOTHING_FIXTURE / "dual-receiver-fhd.nwgraph")
    scene = retained.read(graph)
    assert scene.viewport == (420, 0, 1080, 1080)
    assert [len(producer.triangles) for producer in scene.producers] == [12, 96]
    assert [producer.ranges[0]["source_pass"] for producer in scene.producers] == [8, 8]
    assert scene.producers[1].camera["near"] == 128
    assert [receiver.material for receiver in scene.receivers] == [10264, 9985]
    assert [receiver.recipe["motion"]["time_offset"] for receiver in scene.receivers] == [.5, -.375]
    assert [[face.source_face for _, face in receiver.faces] for receiver in scene.receivers] == [[292], [233]]
    for input_changes, message in (
        ({"mesh_aux": None}, "owned pair"),
        ({"mesh_aux": ("fragments", "out")}, "duplicate retained source"),
        ({"texture_aux": ("retained", "out")}, "duplicate retained source"),
    ):
        changed = deepcopy(graph)
        for port, binding in input_changes.items():
            if binding is None:
                del changed.nodes["render"].inputs[port]
            else:
                changed.nodes["render"].inputs[port] = binding
        with pytest.raises(ValueError, match=message):
            retained.read(changed)
    changed = deepcopy(graph)
    bindings = json.loads(changed.nodes["render"].params["receiver_materials"][0])
    bindings["rows"][1]["texture_input"] = "texture"
    changed.nodes["render"].params["receiver_materials"] = [json.dumps(bindings)]
    with pytest.raises(ValueError, match="foreign receiver material"):
        retained.read(changed)


def test_selected_clothing_curve_matches_frozen_integer_oracle():
    from hashlib import sha256

    graph = compiler.load_graph(CLOTHING_FIXTURE / "dual-image1.nwgraph")
    scene = retained.read(graph)
    assert scene.producers[0].curve is None
    corrected = retained.curve_lut(*scene.producers[1].curve)
    assert sha256(struct.pack("<256I", *corrected)).hexdigest() == (
        "722ee29674bd889886c43d0d12501e81ac80bdf53206e5e9f94a7251dd8f6e25"
    )
    assert corrected[128] == 16742
    assert ((sum(corrected[i] for i in [0, 0, 0, 255]) + 2) >> 2) >> 7 == 64
    assert corrected[64] >> 7 == 44
