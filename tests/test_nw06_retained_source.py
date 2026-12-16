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

SOURCE = ROOT / "fixtures/nw06/retained-clothing/full-red-v1.nwgraph"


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


def test_rdl2_source_to_wire_preserves_disjoint_draw_and_root_ownership():
    graph = compiler.load_graph(CLOTHING_FIXTURE / "dual-receiver-fhd.nwgraph")
    plan = retained.read(graph).draw_plan
    data = plan.table_bytes()
    assert struct.unpack_from("<4s3I", data) == (b"RDL2", 2, 22, 10)
    rows = list(struct.iter_unpack("<32I", data[16:]))
    assert len(data) == 2832 and all(r[28:] == (0, 0, 0, 0) for r in rows)
    # Wire expectations are literals, not obtained by calling the writer's
    # helpers again. Positive IDs from separate resource/root/shader namespaces.
    assert [(r[4], r[8:12], r[17:20], r[21], r[27]) for r in rows[:2]] == [
        (0, (0, 36, 0, 36), (11, 102, 103), 15706, 0xffffffff),
        (1, (0, 288, 0, 288), (19, 118, 119), 15704, 0xffffffff),
    ]
    assert [r[19] for r in rows[2:14]] == list(range(40, 52))
    assert all(r[2] == 1 and r[8:12] == (0, 72, 0, 48) and r[27] == 0xffffffff
               for r in rows[2:14])
    assert [r[2] for r in rows[14:]] == [2, 2, 3, 3, 3, 3, 4, 4]
    assert [r[23] for r in rows[14:]] == [0, 0, 1, 1, 2, 2, 0, 0]
    assert [(r[27], r[4], r[8:12], r[21]) for r in rows[14:]] == [
        (0, 0, (0, 36, 0, 24), 10264), (1, 1, (36, 36, 24, 24), 9985)] * 4
    assert [r[22] for r in rows[14:]] == [0]*6 + [104, 120]
    assert len({r[5] for r in rows}) == 22
    assert len({shader for r in rows for shader in r[15:17]}) == 44
    assert all(root.family.endswith(".v2") for root in plan.roots)
    roots = {root.id: root for root in plan.roots}
    assert [roots[r[17]].bindings[-1] for r in rows[-2:]] == [
        ("image", "srv", 1, 104), ("image", "srv", 1, 120)]
    assert len(roots) == len(plan.roots)
    # The versioned table keeps its independent type and cannot be relabeled
    # as a legacy table by changing only the magic or version word.
    import nwp_retained
    assert nwp_retained.decode(data)[0]==10
    damaged=bytearray(data);struct.pack_into("<I",damaged,0,layout.DRAW_MAGIC)
    with pytest.raises(ValueError, match="header or size"):
        nwp_retained.decode(damaged)
    leaf=retained.lower_program(graph)
    assert {root.family for root in leaf.roots}==layout.V2_FAMILIES
    assert next(p.value for p in leaf.parameters if p.type==layout.V2_TABLE_TYPE)==data


def test_rdl2_view_and_source_pass_edits_replay_their_own_bindings():
    def source(name):
        return compiler.load_graph(CLOTHING_FIXTURE / (name + ".nwgraph"))

    a = retained.read(source("dual-image0")).draw_plan
    b = retained.read(source("dual-image1")).draw_plan
    assert a.table_bytes() == b.table_bytes()
    changed = [(x, y) for x, y in zip(a.roots, b.roots, strict=True) if x != y]
    assert len(changed) == 1
    x, y = changed[0]
    assert (x.id, y.id) == (59, 59)
    assert x.bindings[2] == ("image", "srv", 1, 104)
    assert y.bindings[2] == ("image", "srv", 1, 120)

    graph = source("dual-receiver-fhd")
    geom = graph.nodes["house_aux"]
    recipe = json.loads(geom.params["recipe"][0])
    extra = deepcopy(recipe["placements"][0])
    extra["source_pass"] = 0
    recipe["placements"].append(extra)
    geom.params["recipe"] = [json.dumps(recipe)]
    scene = retained.read(graph)
    assert [s["source_pass"] for s in scene.producers[1].ranges] == [0, 8]
    # One palette row, two separate source pass ranges; no merge or duplication.
    assert [(r[3], r[8:12], r[21]) for r in scene.draw_plan.rows[1:3]] == [
        (0, (0, 288, 0, 288), 15704), (1, (288, 288, 288, 288), 15704)]

    render = graph.nodes["render"]
    for port in ("texture_aux", "mesh_aux"):
        del render.inputs[port]
    for node in ("house_aux", "retained_aux", "fragments_aux"):
        del graph.nodes[node]
    materials = json.loads(render.params["receiver_materials"][0])
    materials["rows"] = [r for r in materials["rows"] if r["mesh_input"] == "mesh"]
    render.params["receiver_materials"] = [json.dumps(materials)]
    solo = retained.read(graph).draw_plan
    assert len(solo.rows) == 17 and {r[27] for r in solo.rows[-4:]} == {0}
    assert not any(root.id == 60 for root in solo.roots)


def test_frozen_real_v1_table_bytes_are_unchanged(scene):
    from hashlib import sha256
    assert scene.draw_plan is None
    wire = layout.draw_blob(layout.draw_rows(((scene.ranges, scene.palette),), len(scene.faces)))
    assert sha256(wire).hexdigest() == "6a1bf80ff01d5f489109252ff3602376b8101563b93b9d12fdc9836f78e0e0e9"


def test_rdl2_aggregate_limit_counts_source_passes_not_palette_rows():
    graph = compiler.load_graph(CLOTHING_FIXTURE / "dual-receiver-fhd.nwgraph")
    house = graph.nodes["house"]
    raw = json.loads(house.params["recipe"][0])
    placement = raw["placements"][0]
    raw["placements"].extend(dict(placement, source_pass=i) for i in range(100, 158))
    house.params["recipe"] = [json.dumps(raw)]
    plan = retained.read(graph).draw_plan
    assert len(plan.rows) == 80
    raw["placements"].append(dict(placement, source_pass=158))
    house.params["recipe"] = [json.dumps(raw)]
    assert any("aggregate draw limit" in d["message"]
               for d in compiler.validate_graph_document(graph))


@pytest.mark.parametrize("name,triangles", [("neutral-static-lit",24), ("neutral-static-lit-edited",24),
                                            ("bwsquare-static-source",72)])
def test_static_source_roundtrip_retains_one_authored_range(name, triangles):
    source = ROOT / "fixtures/graphs/channels15" / (name+".nwgraph")
    original = compiler.load_graph(source)
    reopened, diagnostics = compiler.parse_graph_text(compiler.emit_semantic_graph_text(original))
    assert not diagnostics and retained.read(reopened) == retained.read(original)
    scene = retained.read(original)
    assert scene.version == 3 and len(scene.triangles) == triangles and len(scene.ranges) == 1
    assert scene.ranges[0]["source_pass"] == 0
    assert scene.image["version"] == "2.0.0" and scene.assembly["version"] == 2
    if triangles == 72:
        faces = retained.mesh.assembly_faces(scene.assembly)
        assert len(faces) == 36
        assert faces[0][2].positions == ((5.125,0,.5),(5.125,1,.5),(4.125,1,.5),(4.125,0,.5))
        assert faces[0][2].uv == ((3,1,0),(3,0,0),(4,0,0),(4,1,0))


@pytest.mark.parametrize("case", ["aux", "old-image", "fragment", "other-v3", "two-materials", "two-passes",
                                  "unreachable", "sampling", "preview", "position", "uv", "degenerate"])
def test_static_source_rejects_undeclared_pairing_and_ranges(case):
    document = compiler.load_graph(ROOT / "fixtures/graphs/channels15/neutral-static-lit.nwgraph")
    render, image, geometry = (document.nodes[k] for k in ("render","pattern","mesh"))
    recipe = json.loads(geometry.params["recipe"][0])
    if case == "aux": render.inputs["mesh_aux"] = ("mesh","out")
    elif case == "old-image": image.version = "1.0.0"
    elif case == "fragment": geometry.operator_id = "nw.mesh.fragments"
    elif case == "other-v3": geometry.version = "3.0.0"
    elif case == "two-materials": recipe["placements"][1]["material"] = 2
    elif case == "two-passes": recipe["placements"][1]["source_pass"] = 1
    elif case == "unreachable":
        extra = deepcopy(image); extra.node_id="extra"; document.nodes["extra"] = extra
    elif case == "sampling": render.params["sampling"] = ["trilinear"]
    elif case == "preview": render.params["output_view"] = ["retained_level0"]
    elif case == "position": recipe["transform"][6] = 128
    elif case == "uv": recipe["placements"][1]["steps"][0]["srt"][6] = 4096
    elif case == "degenerate":
        recipe["prototypes"][0]["srt"][0] = 0
    geometry.params["recipe"] = [json.dumps(recipe)]
    assert compiler.validate_graph_document(document)
    with pytest.raises((ValueError, KeyError)):
        retained.read(document)


def test_static_shadow_bias_endpoint_is_the_authored_binary32_value():
    document = compiler.load_graph(ROOT / "fixtures/graphs/channels15/neutral-static-lit.nwgraph")
    row = document.nodes["render"]
    raw = json.loads(row.params["lights"][0])
    assert retained.read(document).lights["shadow_bias"] == struct.unpack("<f",struct.pack("<f",.001))[0]
    bits, = struct.unpack("<I",struct.pack("<f",.001))
    raw["shadow_bias"], = struct.unpack("<f",struct.pack("<I",bits+1))
    row.params["lights"] = [json.dumps(raw)]
    with pytest.raises(ValueError,match="shadow_bias|lights"):
        retained.read(document)
    # The old source contract remains unchanged.
    raw["shadow_bias"] = .001
    with pytest.raises(ValueError):
        retained.lights(raw,version=2)


@pytest.mark.parametrize("case", ["final-collapse", "ordered-collapse", "position-overflow",
                                  "uv-overflow", "position-underflow", "zero-normal"])
def test_static_source_rejects_lost_binary32_geometry_before_gpu_dispatch(case):
    document = compiler.load_graph(ROOT / "fixtures/graphs/channels15/neutral-static-lit.nwgraph")
    geometry = document.nodes["mesh"]
    recipe = json.loads(geometry.params["recipe"][0])
    recipe["prototypes"] = recipe["prototypes"][:1]
    recipe["placements"] = recipe["placements"][:1]
    identity = [1,1,1,0,0,0,0,0,0]
    recipe["prototypes"][0]["srt"] = identity.copy()
    recipe["transform"] = identity.copy()
    steps = recipe["placements"][0]["steps"] = []
    if case in ("final-collapse", "zero-normal"):
        recipe["prototypes"][0]["srt"][:3] = [2**-16]*3
        recipe["transform"][:3] = [2**-16]*3
        if case == "final-collapse":
            recipe["transform"][6:] = [1,1,1]
    elif case == "ordered-collapse":
        steps.extend(dict(op="position_srt",mask=0,srt=[2**-16]*3+[0,0,0,1,1,1]) for _ in range(2))
        steps.append(dict(op="position_srt",mask=0,srt=[4096]*3+[0,0,0,-4096,-4096,-4096]))
        steps.append(dict(op="position_srt",mask=0,srt=[4096]*3+[0,0,0,-256,-256,-256]))
        # Restore the finite mathematical output into the camera's domain.
        recipe["transform"] = [256,256,256,0,0,0,0,0,0]
    else:
        op = "uv_srt" if case == "uv-overflow" else "position_srt"
        first = 2**-16 if case == "position-underflow" else 4096
        second = 4096 if case == "position-underflow" else 1/4096
        count = 8 if case == "position-underflow" else 12
        steps.extend(dict(op=op,mask=0,srt=[first]*3+[0,0,0,0,0,0]) for _ in range(count))
        steps.extend(dict(op=op,mask=0,srt=[second]*3+[0,0,0,0,0,0]) for _ in range(count))
    geometry.params["recipe"] = [json.dumps(recipe)]
    assert any(d["code"] == "invalid_retained_source" for d in compiler.validate_graph_document(document))
    with pytest.raises(ValueError,match="binary32"):
        retained.read(document)


def test_static_source_keeps_representable_ordered_scale_and_small_geometry():
    document = compiler.load_graph(ROOT / "fixtures/graphs/channels15/neutral-static-lit.nwgraph")
    geometry = document.nodes["mesh"]
    recipe = json.loads(geometry.params["recipe"][0])
    recipe["prototypes"] = recipe["prototypes"][:1]
    recipe["placements"] = recipe["placements"][:1]
    recipe["prototypes"][0]["srt"] = [2**-16]*3+[0,0,0,0,0,0]
    recipe["placements"][0]["steps"] = [
        dict(op="position_srt",mask=0,srt=[4096]*3+[0,0,0,0,0,0]),
        dict(op="position_srt",mask=0,srt=[1/4096]*3+[0,0,0,0,0,0])]
    geometry.params["recipe"] = [json.dumps(recipe)]
    assert not compiler.validate_graph_document(document)
    assert len(retained.read(document).triangles) == 12


@pytest.mark.parametrize("kind,tessellation,flags,triangles", [
    ("box", [2,3,1], 15, 44), ("grid", [3,5,1], 1, 60), ("cylinder8", [8,1,1], 0, 32)])
def test_static_binary32_admission_keeps_primitive_and_ordered_step_grammar(kind, tessellation, flags, triangles):
    document = compiler.load_graph(ROOT / "fixtures/graphs/channels15/neutral-static-lit.nwgraph")
    geometry = document.nodes["mesh"]
    recipe = json.loads(geometry.params["recipe"][0])
    identity = [1,1,1,0,0,0,0,0,0]
    recipe["prototypes"] = [dict(id=1,kind=kind,tessellation=tessellation,flags=flags,srt=identity)]
    recipe["placements"] = [dict(prototype=1,material=1,source_pass=0,steps=[
        dict(op="select_box",bit=128,center=[0,.25,0],size=[2,2,2]),
        dict(op="position_srt",mask=128,srt=[1,.75,1,0,.125,0,0,0,0]),
        dict(op="uv_srt",mask=128,srt=[2,3,1,0,0,0,.125,0,0]),
        dict(op="uv_project",srt=identity),
        dict(op="bend",a=identity,b=[1,1,1,0,0,0,.125,0,0],range=[-2,2]),
        dict(op="invert"), dict(op="drop_faces",mask=64)])]
    geometry.params["recipe"] = [json.dumps(recipe)]
    assert not compiler.validate_graph_document(document)
    assert len(retained.read(document).triangles) == triangles


def test_static_binary32_cylinder_keeps_small_deterministic_geometry():
    document = compiler.load_graph(ROOT / "fixtures/graphs/channels15/neutral-static-lit.nwgraph")
    geometry = document.nodes["mesh"]
    recipe = json.loads(geometry.params["recipe"][0])
    recipe["prototypes"] = [dict(id=1,kind="cylinder8",tessellation=[8,1,1],flags=0,
                                 srt=[1,2**-16,1,0,0,0,0,0,0])]
    recipe["placements"] = [dict(prototype=1,material=1,source_pass=0,steps=[])]
    recipe["transform"] = [1,1/128,1,0,0,0,1,1,1]
    geometry.params["recipe"] = [json.dumps(recipe)]
    assert not compiler.validate_graph_document(document)
    assert len(retained.read(document).triangles) == 32


def test_static_admitted_grid_has_an_exact_fine_derivative_helper_pole():
    from fractions import Fraction
    import nw06_static_retained as static
    import nw06_retained_shaders as shaders
    document = compiler.load_graph(ROOT / "fixtures/graphs/channels15/neutral-static-lit.nwgraph")
    recipe = dict(version=2, prototypes=[dict(id=1,kind="grid",flags=2,tessellation=[1,1,1],
                  srt=[1,1,1,.25,0,0,0,0,0])], placements=[dict(prototype=1,material=1,source_pass=0,
                  steps=[dict(op="position_srt",mask=0,srt=[1,1,1,0,-.125,0,0,0,0])])],
                  transform=[.008286407592029855,.046875,2**.5,0,0,0,.0029296875,0,1.5])
    document.nodes["mesh"].params["recipe"] = [json.dumps(recipe)]
    camera = dict(near=.125,far=32,interpolation="hermite_time",time_scale=0,keys=[
        dict(time=t,position=[2**-32,0,0],rotation_turns=[0,0,0],zoom=1) for t in (0,1)])
    document.nodes["render"].params["camera"] = [json.dumps(camera)]
    assert not compiler.validate_graph_document(document)
    scene = retained.read(document)
    leaf = retained.lower_program(document,(512,512))
    assert (len(leaf.resources),len(leaf.roots),len(leaf.shaders)) == (40,10,60)
    primitive = scene.assembly["prototypes"][0]
    points, uv, _ = static._primitive32(primitive,shaders._topology(primitive)[0])
    step = scene.assembly["placements"][0]["steps"][0]
    view = [static._sub32(static._srt32(static._srt32(p,step["srt"]),scene.assembly["transform"]),
                          scene.camera["keys"][0]["position"]) for p in points]
    projection = [(256+256*Fraction(x)/Fraction(z),256-256*Fraction(y)/Fraction(z)) for x,y,z in view]
    assert projection == [(Fraction(1027,4),253),(Fraction(1027,4),259),(256,262),(256,250)]
    assert [z for _,_,z in view] == [2,2,1,1] and [u for u,_,_ in uv] == [1,1,0,0]
    # This clockwise triangle covers (256.5,256.5). Its same-quad x helper
    # extrapolates outside the primitive: U/W=1, reciprocal W=0, not finite U.
    def interpolate(x):
        weight = (x-256)/Fraction(3,4)
        return 1-weight+weight/2, weight/2
    assert interpolate(Fraction(513,2)) == (Fraction(2,3),Fraction(1,3))
    assert interpolate(Fraction(515,2)) == (0,1)


def static_cylinder_boundary_document():
    document = compiler.load_graph(ROOT / "fixtures/graphs/channels15/neutral-static-lit.nwgraph")
    recipe = dict(version=2,prototypes=[dict(id=1,kind="cylinder8",tessellation=[8,1,1],flags=0,
                                           srt=[1,1,1,0,0,0,0,0,0])],
                  placements=[dict(prototype=1,material=1,source_pass=0,steps=[
                      dict(op="select_box",bit=128,center=[.35356104373931885,0,-.3535533845424652],
                           size=[2**-16,2,.1]),
                      dict(op="position_srt",mask=128,srt=[1,1,1,0,0,0,129,0,0])])],
                  transform=[1,1,1,0,0,0,0,0,0])
    document.nodes["mesh"].params["recipe"] = [json.dumps(recipe)]
    return document


def test_static_cylinder_boundary_mask_uses_the_same_fixed_binary32_basis(monkeypatch):
    import nw06_static_retained as static
    import nw06_retained_shaders as shaders
    document = static_cylinder_boundary_document()
    scene = retained.read(document)
    assert not compiler.validate_graph_document(document) and len(scene.triangles) == 32
    # The fixed primitive basis keeps ring1 outside this box. A one-ULP
    # transcendental variation used to put it inside and translate it by129.
    ring1, = struct.unpack("<f",struct.pack("<I",0x3eb504f3))
    next_ring1, = struct.unpack("<f",struct.pack("<I",0x3eb504f4))
    center = .35356104373931885
    assert static._rounded(center-ring1) > 2**-17
    assert static._rounded(center-next_ring1) == 2**-17
    topology = shaders._topology(scene.assembly["prototypes"][0])[1]
    points, _, _ = static._primitive32(scene.assembly["prototypes"][0],topology)
    assert points[0][0] == ring1
    # The cylinder basis no longer depends on runtime libm. The separate
    # authored identity rotations still evaluate sin(0)/cos(0).
    original_sin = static.math.sin
    original_cos = static.math.cos
    with monkeypatch.context() as local:
        local.setattr(static.math,"sin",lambda x: original_sin(x) if x == 0 else float("nan"))
        local.setattr(static.math,"cos",lambda x: original_cos(x) if x == 0 else float("nan"))
        assert static._primitive32(scene.assembly["prototypes"][0],topology)[0] == points
        source = shaders.static_producer(scene)
        assert "sin(" not in source and "cos(" not in source
    # Moving the selection center one binary32 ULP inward legitimately selects
    # ring1. The ordinary source validator must reject its out-of-bounds result.
    recipe = json.loads(document.nodes["mesh"].params["recipe"][0])
    bits, = struct.unpack("<I",struct.pack("<f",center))
    recipe["placements"][0]["steps"][0]["center"][0], = struct.unpack("<f",struct.pack("<I",bits-1))
    document.nodes["mesh"].params["recipe"] = [json.dumps(recipe)]
    with pytest.raises(ValueError,match="position exceeds finite bound"):
        retained.read(document)


def test_retained_new_versions_have_explicit_operator_allowlists():
    from schema_validator import SchemaValidationError, validate_instance
    contracts = json.loads((ROOT / "schemas/nw06-operator-contracts.v1.json").read_text())
    schema = json.loads((ROOT / "schemas/nw06-operator-contracts.schema.json").read_text())
    validate_instance(contracts,schema)
    version3 = [row for row in contracts["operators"] if row["operator_version"] == "3.0.0"]
    assert sorted(row["operator_id"] for row in version3) == [
        "nw.camera.tracked", "nw.light.directional", "nw.material.raster_pass", "nw.mesh.assembly",
        "nw.render.retained_passes", "nw.scene.affine", "nw.texture.channels15", "nw.texture.layered", "nw.texture.render_once",
    ]
    version4 = [row for row in contracts["operators"] if row["operator_version"] == "4.0.0"]
    assert sorted(row["operator_id"] for row in version4) == [
        "nw.light.directional", "nw.mesh.assembly", "nw.render.raster_passes", "nw.render.retained_passes", "nw.scene.affine", "nw.texture.channels15",
    ]
    version5 = {row["operator_id"]: row for row in contracts["operators"] if row["operator_version"] == "5.0.0"}
    assert set(version5) == {"nw.mesh.assembly", "nw.render.raster_passes", "nw.render.retained_passes", "nw.scene.affine"}
    retained5 = version5["nw.render.retained_passes"]
    assert {row["port"] for row in retained5["inputs"]} == {"texture", "mesh", "model_transform", "scene_translation"}
    affine = {row["operator_version"]: row for row in contracts["operators"] if row["operator_id"] == "nw.scene.affine"}
    for version in ("2.0.0", "3.0.0", "4.0.0", "5.0.0"):
        assert affine[version]["frequencies"] == ["initialization"]
    assert affine["5.0.0"]["inputs"] == [
        {"port": "bank", "logical_type": "scene_table", "residency": "cpu", "optional": True},
    ]
    version10 = [row["operator_id"] for row in contracts["operators"] if row["operator_version"] == "10.0.0"]
    assert sorted(version10) == ["nw.render.raster_passes", "nw.render.retained_passes"]
    version11 = [row["operator_id"] for row in contracts["operators"] if row["operator_version"] == "11.0.0"]
    assert version11 == ["nw.render.retained_passes"]
    version13 = [row["operator_id"] for row in contracts["operators"] if row["operator_version"] == "13.0.0"]
    assert version13 == ["nw.render.retained_passes"]
    retained14, = [row for row in contracts["operators"] if row["operator_version"] == "14.0.0"]
    retained15, = [row for row in contracts["operators"] if row["operator_version"] == "15.0.0"]
    assert retained14["operator_id"] == "nw.render.retained_passes"
    assert retained15 == {
        **retained14,
        "operator_version": "15.0.0",
        "parameters": [*retained14["parameters"], {"name": "spatial_post", "type": "string", "required": True}],
    }
    retained16, = [row for row in contracts["operators"] if row["operator_version"] == "16.0.0"]
    assert retained16["operator_id"] == retained15["operator_id"]
    assert retained16["parameters"] == retained15["parameters"]
    assert {row["port"] for row in retained16["inputs"]} == {f"{kind}_{i}" for kind in ("geometry", "image") for i in range(8)}
    mesh6, = [row for row in contracts["operators"] if row["operator_id"] == "nw.mesh.assembly" and row["operator_version"] == "6.0.0"]
    assert mesh6["parameters"] == version5["nw.mesh.assembly"]["parameters"]
    for operator, version in (("nw.texture.render_once", "4.0.0"),
                              ("nw.texture.channels15", "6.0.0"), ("nw.scene.affine", "7.0.0"),
                              ("nw.texture.render_once", "5.0.0"), ("nw.texture.channels15", "5.0.0"),
                              ("nw.mesh.assembly", "10.0.0"), ("nw.render.raster_passes", "11.0.0"),
                              ("nw.render.raster_passes", "13.0.0"), ("nw.render.raster_passes", "14.0.0"),
                              ("nw.render.raster_passes", "15.0.0"), ("nw.texture.channels15", "15.0.0"),
                              ("nw.render.raster_passes", "16.0.0"), ("nw.mesh.assembly", "16.0.0"),
                              ("nw.mesh.subdivided_shell", "2.0.0")):
        changed=deepcopy(contracts)
        next(row for row in changed["operators"] if row["operator_id"] == operator)["operator_version"]=version
        with pytest.raises(SchemaValidationError):
            validate_instance(changed,schema)
