"""Full authored facades against the reviewed source facts, without native claims."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_mesh as mesh

FOLDER = ROOT / "samples/debris-village-study"


def test_retained_v2_catalog_matches_authored_ports_and_rejects_other_versions():
    import nw06_retained_contract as contract
    from schema_validator import SchemaValidationError, validate_instance

    catalog = json.loads((ROOT / "schemas/nw06-operator-contracts.v1.json").read_text())
    schema = json.loads((ROOT / "schemas/nw06-operator-contracts.schema.json").read_text())
    validate_instance(catalog, schema)
    records = {(row["operator_id"], row["operator_version"]): row for row in catalog["operators"]}
    assert len(records) == len(catalog["operators"])
    types = {"mesh": "mesh_recipe", "texture": "texture_recipe", "image": "render_image"}
    for version, specs, optional in (("1.0.0", contract.OPERATORS, contract.OPTIONAL_INPUTS),
                                     ("2.0.0", contract.V2_OPERATORS, contract.V2_OPTIONAL_INPUTS),
                                     ("8.0.0", contract.V8_OPERATORS, contract.V2_OPTIONAL_INPUTS),
                                     ("9.0.0", contract.V9_OPERATORS, contract.V2_OPTIONAL_INPUTS)):
        for identity, (_, _, inputs, parameters) in specs.items():
            row = records[identity, version]
            assert {p["name"]: p["type"] for p in row["parameters"]} == parameters
            assert all(p["required"] for p in row["parameters"])
            assert {p["port"]: (p["logical_type"], p["residency"]) for p in row["inputs"]} == {
                name: (types[kind], residency) for name, (kind, residency) in inputs.items()}
            assert {p["port"] for p in row["inputs"] if p.get("optional")} == set(optional.get(identity, ()))
    invalid = deepcopy(catalog)
    next(row for row in invalid["operators"] if row["operator_id"] == "nw.render.multipart")["operator_version"] = "2.0.0"
    with pytest.raises(SchemaValidationError, match="1.0.0"):
        validate_instance(invalid, schema)
    # Select a known source row explicitly: later valid renderer versions must
    # not turn this negative into a no-op on the last appended catalog entry.
    for identity, rejected in (("nw.render.retained_passes", "7.0.0"),
                               ("nw.mesh.assembly", "3.0.0"),
                               ("nw.mesh.assembly", "8.0.0")):
        invalid = deepcopy(catalog)
        record = next(row for row in invalid["operators"]
                      if (row["operator_id"], row["operator_version"]) == (identity, "2.0.0"))
        record["operator_version"] = rejected
        with pytest.raises(SchemaValidationError):
            validate_instance(invalid, schema)


@pytest.fixture(scope="module")
def product():
    document = compiler.load_graph(FOLDER / "retained-facades.nwgraph")
    return document, retained.read(document)


def raw(document, node, key="recipe"):
    return json.loads(document.nodes[node].params[key][0])


def test_full_clothing_inventory_and_frozen_source_range_order(product):
    document, scene = product
    red, clothing = scene.producers
    recipe = clothing.assembly
    assert [len(p.assembly["placements"]) for p in scene.producers] == [376, 1313]
    assert len(recipe["prototypes"]) == 38
    assert Counter(p["kind"] for p in recipe["prototypes"]) == {"box":25, "grid":13}
    assert sum(len(p["steps"]) for p in recipe["placements"]) == 10338
    assert max(len(p["steps"]) for p in recipe["placements"]) == 17
    assert [len(p.triangles) for p in scene.producers] == [2580, 9402]
    assert [len(r.faces) for r in scene.receivers] == [632, 576]
    assert tuple((r["material"],r["source_pass"],r["first_index"],r["index_count"]) for r in clothing.ranges) == (
        (31613,0,0,36),(15704,8,36,900),(12262,8,936,1152),(15706,8,2088,2016),
        (12269,8,4104,864),(12260,8,4968,864),(38677,0,5832,528),(42000,4,6360,2616),
        (35365,0,8976,4944),(38688,0,13920,150),(12050,0,14070,288),(31212,0,14358,144),
        (15709,8,14502,6),(31100,8,14508,3168),(11652,8,17676,96),(40716,3,17772,702),
        (41956,8,18474,192),(42253,0,18666,7848),(42232,8,26514,1404),
        (42253,8,27918,192),(42235,8,28110,96))
    assert recipe["transform"] == (1,1,1,0,0,0,0,-20.125,0)
    assert clothing.camera["position"] == (0,0,-512)
    assert clothing.camera["projection_scale"] == (21,24.75)
    assert (clothing.camera["near"], clothing.camera["far"]) == (128,4096)
    assert scene.duration == 705097 and scene.viewport == (0,60,1920,960)
    selected = compiler.load_graph(ROOT / "fixtures/nw06/retained-clothing/dual-image1.nwgraph")
    assert raw(document,"house_aux")["placements"][11] == raw(selected,"house_aux")["placements"][0]


def test_red_promotion_preserves_geometry_and_orders_truthful_pass_partitions(product):
    document, scene = product
    original = compiler.load_graph(ROOT / "fixtures/nw06/retained-clothing/full-red-v1.nwgraph")
    old_scene = retained.read(original)
    recipe = raw(document,"house")
    del recipe["range_order"]
    recipe["version"] = 1
    for row in recipe["placements"]:
        del row["source_pass"]
    assert recipe == raw(original,"house")
    assert raw(document,"retained","materials") == raw(original,"retained","materials")
    assert scene.producers[0].triangles == old_scene.triangles
    assert scene.receivers[0].faces == old_scene.faces
    assert scene.camera == old_scene.camera and scene.grade == old_scene.grade
    assert scene.lights["rows"] == old_scene.lights["rows"]
    assert [r for r in scene.producers[0].ranges if r["material"] in (38533,42253)] == [
        dict(material=38533,source_pass=8,first_index=3780,index_count=24,first_vertex=3780,vertex_count=24),
        dict(material=38533,source_pass=0,first_index=3804,index_count=6,first_vertex=3804,vertex_count=6),
        dict(material=42253,source_pass=8,first_index=5280,index_count=444,first_vertex=5280,vertex_count=444),
        dict(material=42253,source_pass=0,first_index=5724,index_count=2016,first_vertex=5724,vertex_count=2016)]
    assert [len(p.ranges) for p in scene.producers] == [21,21]
    rows = scene.draw_plan.rows
    assert len(rows) == 62 and sum(row[1] == 0 for row in rows) == 42
    assert all(row[8:12] == (0,43488,0,28992) for row in rows[42:54])
    assert [(row[27],row[8:12],row[21]) for row in rows[54:]] == [
        (0,(0,22752,0,15168),10264),(1,(22752,20736,15168,13824),9985)]*4


def test_clothing_palette_matches_frozen_literals_and_shared_red_rows(product):
    document, _ = product
    red = {row["id"]:row for row in raw(document,"retained","materials")["rows"]}
    clothing = {row["id"]:row for row in raw(document,"retained_aux","materials")["rows"]}
    shared = {15706,31212,35365,40716,42000,42232,42253}
    assert len(clothing) == 20
    assert all(clothing[material] == red[material] for material in shared)
    expected = (
        (11652,"flat","opaque","3b403d","3b403d"),(12050,"brick","opaque","877263","514c46"),
        (12260,"brick","opaque","8b8274","514c46"),(12262,"brick","opaque","948b7c","514c46"),
        (12269,"brick","opaque","7b756c","514c46"),(15704,"flat","opaque","c4c0af","c4c0af"),
        (15709,"flat","opaque","a5a18e","a5a18e"),(31100,"flat","opaque","66645c","66645c"),
        (31613,"flat","opaque","59564f","59564f"),(38677,"glass","opaque","38464c","a2aaa0"),
        (38688,"glass","opaque","665d3c","d5c887"),(41956,"cutout","cutout","5f6255","2e3735"),
        (42235,"darken","darken","ffffff","737373"))
    rgb = lambda color:[int(color[i:i+2],16)/255 for i in (0,2,4)]
    for material,kind,state,color0,color1 in expected:
        assert clothing[material] == dict(id=material,kind=kind,state=state,color0=rgb(color0),color1=rgb(color1),
                                         period=[1,.125] if material==41956 else [.125,.0625],modulation=0)
    assert raw(document,"retained","rgb_curve") == dict(version=1,mode="identity")
    assert raw(document,"retained_aux","rgb_curve") == dict(version=1,mode="wz3_hscb_rgb",contrast=1.25,brightness=1.5)


def test_source_window_choices_and_masked_uv_are_preserved(product):
    _, scene = product
    recipe = scene.producers[1].assembly
    placements = recipe["placements"]
    selected = [1,1,0,0,1,1,1,1,0,1,0,0,1,1,0,0]
    selected32 = selected+[0,1,1,1,1,1,0,1,1,1,1,1,1,1,0,0]
    # Each source window is five placements. The glass row preserves the
    # independently transcribed seed 1 / emphasize-last 2 input choice:
    # input 0 is lit (38688); input 1 is unlit (38677).
    for start, choices in ((22,selected),(102,selected),(182,selected32)):
        groups = [placements[start+5*i:start+5*i+5] for i in range(len(choices))]
        actual = []
        for group in groups:
            material = next(p["material"] for p in group if p["material"] in (38677,38688))
            actual.append(int(material == 38677))
        assert actual == choices
    placement = placements[1131]
    assert placement["prototype"] == 31073
    step = placement["steps"][1]
    assert step["op"] == "uv_srt" and step["mask"] == 8
    assert step["srt"][1] == .16499999165534973 and step["srt"][7] == -.6100000739097595
    prototype = next(p for p in recipe["prototypes"] if p["id"] == 31073)
    before = [mesh.apply_steps(face, placement["steps"][:1]) for face in mesh.primitive_faces(prototype)]
    after = [mesh.apply_steps(face, (step,)) for face in before]
    changed = unchanged = 0
    for first,last in zip(before,after,strict=True):
        assert first.positions == last.positions
        for mask,a,b in zip(first.masks,first.uv,last.uv,strict=True):
            if mask & 8:
                assert b == (a[0],.16499999165534973*a[1]-.6100000739097595,a[2])
                changed += 1
            else:
                assert a == b
                unchanged += 1
    assert (changed,unchanged) == (4,20)


def test_projected_source_bends_and_post_uv_receiver_transform(product):
    document, scene = product
    recipe = scene.producers[1].assembly
    prototype = next(p for p in recipe["prototypes"] if p["id"] == 31094)
    for index in (1133,1141):
        steps = recipe["placements"][index]["steps"]
        assert recipe["placements"][index]["prototype"] == 31094
        assert steps[6]["srt"][5] == -.25 and steps[8]["srt"][5] == .25
        bend = steps[7]
        assert bend["op"] == "bend" and bend["a"][6] == 4.25 and bend["b"][6:] == (0,0,0)
        lo,hi = bend["range"]
        assert (lo,hi) == pytest.approx((-1.9768409796233755,1.9768409796233755),abs=1e-7)
        for face in mesh.primitive_faces(prototype):
            before = mesh.apply_steps(face,steps[:6])
            after = mesh.apply_steps(before,steps[6:9])
            for a,b in zip(before.positions,after.positions,strict=True):
                t = min(1,max(0,(-a[0]-lo)/(hi-lo)))
                assert b == pytest.approx((a[0],a[1]+4.25*(1-t),a[2]),abs=1e-12)
    branch = raw(document,"fragments_aux")["branches"][0]
    assert len(branch["steps"]) == 1 and branch["post_transform"] == [1,1,1,0,.5,0,0,0,-6]
    points = [(p,uv) for _,face in scene.receivers[1].faces for p,uv in zip(face.positions,face.uv,strict=True)]
    corners = [uv for p,uv in points if abs(p[0]-12)<1e-7 and abs(p[1]-12)<1e-7 and abs(p[2]+6)<1e-7]
    assert corners and all(uv[:2] == pytest.approx((1.0039999932,-.9979999810),abs=1e-9) for uv in corners)
    assert [r.recipe["motion"]["time_scale"] for r in scene.receivers] == [3.125,4]
    assert [r.recipe["motion"]["time_offset"] for r in scene.receivers] == [.5,-.375]
    assert [r.recipe["motion"]["translation"] for r in scene.receivers] == [(8,8,-30),(-28,24,15)]
