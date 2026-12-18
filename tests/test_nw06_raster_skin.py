"""Neutral shared actor. The cube's stored ring starts and ranks are hand-traced."""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sys
import struct
from types import SimpleNamespace

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path[:0] = [str(TOOLS), str(TOOLS / "ci")]
from nw06_raster_projection import Clock, Window
import nw06_raster_skin as skin
import nwp_raster_skin as wire


def actor():
    positions = [[-1,-1,-1], [1,-1,-1], [1,1,-1], [-1,1,-1],
                 [-1,-1,1], [1,-1,1], [1,1,1], [-1,1,1]]
    faces = [[0,3,2,1], [4,5,6,7], [0,1,5,4], [1,2,6,5], [2,3,7,6], [3,0,4,7]]
    ranks = [6,0,2,4, 14,8,10,12, 5,16,15,18, 3,20,9,17, 1,22,11,21, 7,19,13,23]
    cage = dict(version=2, subdivisions=1, positions=positions,
                uv0=[[x/10, y/10] for x,y,z in positions],
                faces=[[[v,v] for v in face] for face in faces],
                twins=[ranks.index(r ^ 1) for r in ranks], creases=[0]*24, source_halfedges=ranks)
    root = [1,1,1, 0,0,0, 0,0,0]
    child = [1,1,1, 0,0,0, 0.5,0,0]
    bones = [dict(parent=-1, bind_srt=root, from_srt=root, to_srt=root[:6]+[0,1,0]),
             dict(parent=0, bind_srt=child, from_srt=child, to_srt=[1,1,1, 0,0,.25, .5,0,0])]
    phase = dict(version=1, tension_q16=0, continuity_q16=0, base_q16=0,
                 keys=[[0,0], [32768,32768], [65536,65536]])
    return dict(version=1, cage=cage, bones=bones,
                influences=[[[0,135],[1,120]] if x == 1 else [[0,255]] for x,y,z in positions],
                phase=phase, scale_q16=32768, translation_q16=[16384,-8192,0], reflect_z=True)


def prepared():
    view = SimpleNamespace(clock=Clock(1,1,32768), windows=(Window(0,65536,0,0,131072),))
    return skin.prepare(skin.read(json.dumps(actor()), "actor"), view)


def test_skin_cube_layout_and_reentry():
    data = prepared()
    layout = data.layout
    assert layout.counts == (2,8,6,8,24)
    assert (data.vertices, data.index_count, layout.scratch) == (26,144,184)
    assert layout.offsets == (32,88,128,135,231,255,279,358,550)
    assert layout.immutable_bytes == 2776
    window = wire.decode(data.recipe_bytes, data.index_bytes, layout)
    window.occurrence(0,100,0)
    window.occurrence(40000,65536,40000)
    for row in ((40000,65536,0), (0,65537,0), (50,50,50), (100,200,101)):
        with pytest.raises(ValueError, match="foreign clock"):
            window.occurrence(*row)


def test_skin_refuses_unsafe_hierarchy_and_malformed_recipe():
    def refuses(raw, reason):
        with pytest.raises(ValueError, match=reason):
            skin.read(json.dumps(raw), "actor")

    raw = actor()
    raw["bones"][1]["parent"] = 1
    refuses(raw, "ordered root")
    raw = actor()
    for i in range(2, 34):
        raw["bones"].append(dict(raw["bones"][0], parent=i-1))
    refuses(raw, "ancestor path")
    raw = actor()
    for i in range(2, 12):
        raw["bones"].append(dict(raw["bones"][0], parent=i-1, to_srt=[1,1,1,0,0,0,64,0,0]))
    refuses(raw, "affine envelope")
    raw = actor()
    raw["bones"][0]["to_srt"][7] = 64
    raw["scale_q16"] = 65536
    refuses(raw, "radius 64")
    for changes, reason in ((dict(reflect_z=1), "Boolean"), (dict(camera={}), "expected fields"),
                            (dict(phase=dict(actor()["phase"], keys=[[0,0],[0,2]])), "strictly increase"),
                            (dict(cage=dict(actor()["cage"], subdivisions=2)), "one level")):
        refuses(dict(actor(), **changes), reason)
    raw = actor()
    raw["influences"][1] = [[0,135],[0,120]]
    refuses(raw, "influence")
    raw["influences"][1] = [[0,135],[1,121]]
    refuses(raw, "sum to 255")
    raw = actor()
    raw["cage"]["source_halfedges"] = [x ^ 1 for x in raw["cage"]["source_halfedges"]]
    refuses(raw, "canonical source")
    with pytest.raises(ValueError, match="duplicate key"):
        skin.read('{"version":1,' + json.dumps(actor())[1:], "actor")


def test_skin_reader_rederives_all_payload_relations():
    data = prepared()
    b, c, f, h, a, r, v, n, size = data.layout.offsets
    words = struct.unpack(f"<{size}I", data.recipe_bytes)
    for i, bad, reason in (
        (12, h+1, "header"), (29, 1, "reserves"), (22, 2, "cut"),
        (b+4, 0x80000000, "noncanonical"), (b+4, 1, "noncanonical"),
        (b+4, 0x7f800000, "noncanonical"), (b+4, 0x7fc00000, "noncanonical"),
        (b+1, 0, "scale"), (b+28, 1, "ordered root"),
        (c+3, 0x100, "padding"), (c+4, 0xff0000, "slot"),
        (f+1, 2, "prefix"), (h+1, 0, "corners"), (h+2, words[h+2]^1, "ranks"),
        (a+2, 2, "fan"), (r, words[r+1], "fan"), (v+2, 1, "normal start"),
        (n, words[n+1], "normal incidences"), (n-1, 0, "normal incidences"),
    ):
        changed = list(words)
        changed[i] = bad
        with pytest.raises(ValueError, match=reason):
            wire.decode(struct.pack(f"<{size}I", *changed), data.index_bytes, data.layout)
    # Reconstruct the oriented normal stencil from IA quads independently
    # of wire.derive: the triangulation diagonal is not a normal neighbor.
    expected = [[] for _ in range(data.vertices)]
    for i, j, k, i2, k2, l in struct.iter_unpack("<6I", data.index_bytes):
        assert (i2, k2) == (i, k)
        ring = (i, j, k, l)
        for corner, vertex in enumerate(ring):
            expected[vertex].append((ring[(corner + 1) % 4], ring[corner - 1]))
    starts = (*words[v+2:n-1:3], words[n-1])
    assert len(starts) == data.vertices + 1
    assert starts[0] == 0 and n + 2 * starts[-1] == size
    for vertex, pairs in enumerate(expected):
        begin, end = starts[vertex:vertex+2]
        actual = [words[n+2*t:n+2*t+2] for t in range(begin, end)]
        assert pairs and sorted(actual) == sorted(pairs)

    # A reversed pair still has two valid distinct IDs and the same valence.
    changed = list(words)
    changed[-2:] = changed[-2:][::-1]
    with pytest.raises(ValueError, match="normal incidences"):
        wire.decode(struct.pack(f"<{size}I", *changed), data.index_bytes, data.layout)

    indices = list(struct.unpack("<144I", data.index_bytes))
    i,j,k,_,_,l = indices[:6]
    indices[:6] = [i,j,l, j,k,l]
    with pytest.raises(ValueError, match="triangle order"):
        wire.decode(data.recipe_bytes, struct.pack("<144I", *indices), data.layout)


def skin_document():
    from test_nw06_raster_hierarchy import hierarchy_document
    document = hierarchy_document()
    render = document.nodes["render"]
    render.version = "12.0.0"
    render.params["duration_ticks"] = ["65536"]
    del render.inputs["light_2"], document.nodes["point"]
    camera = document.nodes["camera"]
    data = json.loads(camera.params["recipe"][0])
    data.update(clock=dict(numerator=1, denominator=1, samples_per_beat=32768),
                windows=[dict(local_begin=0, local_end=65536, master_begin=0,
                              cut_begin_q16=0, cut_end_q16=131072)])
    camera.params["recipe"] = [json.dumps(data)]
    mesh = document.nodes["cage1"]
    mesh.operator_id = skin.OPERATOR
    mesh.version = "1.0.0"
    mesh.params["recipe"] = [json.dumps(actor())]
    return document


def test_skin_render12_graph_roundtrip_and_preadmission(monkeypatch):
    import nw03_compiler as compiler
    import nw06_raster_hierarchy_scene as scene

    document = skin_document()
    parsed, issues = compiler.parse_graph_text(compiler.emit_semantic_graph_text(document))
    assert parsed is not None and not issues
    admitted = scene.read_scene(parsed)
    assert admitted.actor == 1 and len(admitted.materials[1]) == 2
    assert [g.prototype for g in admitted.groups].count(1) == 2

    def forbidden(*args, **kwargs):
        pytest.fail("prototype refinement before source reservations")

    monkeypatch.setattr(skin, "prepare", forbidden)
    forecast = scene.plan_scene(parsed, (1920,1080))
    assert forecast["actor_bytes"] == 2776
    assert forecast["role_charges"].count(65536) >= 5
    parsed.nodes["render"].version = "11.0.0"
    with pytest.raises(ValueError, match="only render12"):
        scene.read_scene(parsed)
    parsed.nodes["render"].version = "12.0.0"
    parsed.nodes["render"].inputs["mesh_1"] = ("cage_gpu0", "out")
    with pytest.raises(ValueError, match="exactly one"):
        scene.read_scene(parsed)


def chain_model():
    from test_nw06_raster_hierarchy import structural_model

    document = skin_document()
    data = actor()
    for i in range(2, 12):
        data["bones"].append(dict(data["bones"][0], parent=i-1))
    document.nodes["cage1"].params["recipe"] = [json.dumps(data)]
    return structural_model(document)


def structural_models(directory):
    from test_nw06_raster_hierarchy import hierarchy_document, structural_model
    from test_nw06_raster_spatial_package import linked_model

    first = skin_document()
    yield structural_model(first)
    second = hierarchy_document()
    del second.nodes["render"].inputs["light_2"], second.nodes["point"]
    camera = json.loads(second.nodes["camera"].params["recipe"][0])
    camera["windows"][0].update(master_begin=4800, cut_begin_q16=65536, cut_end_q16=2*65536)
    second.nodes["camera"].params["recipe"] = [json.dumps(camera)]
    yield linked_model(directory, (1920,1080), children=(first, second), local_starts=(0, 0, 9600))


def test_skin_frame_owned_direct_and_linked_models(tmp_path):
    import nwp_package as nwp
    import nwp_raster as parser
    import nwp_raster_hierarchy as hierarchy
    from raster_shader_verify import role_contract

    for count, model in enumerate(structural_models(tmp_path), 1):
        assert not nwp.validate_package_model(model)
        data = nwp.encode_package(model)
        assert nwp.encode_package(nwp.decode_package(data)) == data
        proof = parser.parse_ownership(model)
        assert len(proof.banks) == count and len(proof.body_spans) == 2*count-1
        table, = [hierarchy.decode(p.value, skinned=True) for p in model.parameters if p.type == wire.TABLE]
        assert table.header[36] == 1
        assert table.header[45:51] == (2,8,6,8,24,184)
        actor_draws = [row for row in table.draws if row.prototype == 1]
        assert len(actor_draws) == 10
        assert {(d.vertex, d.index) for d in actor_draws} == {table.prototypes[1][1:3]}
        roles = [s for s in model.shaders if s.family == parser.SKIN]
        assert tuple(s.entry_point for s in roles) == wire.ENTRIES
        assert tuple(s.shader_id for s in roles) == table.header[39:44]
        for s in roles:
            group = (s.thread_group_x, s.thread_group_y, s.thread_group_z)
            assert role_contract(s.entry_point, s.target, group, s.family) == s.entry_point.encode("ascii")
        if count == 1:
            data = nwp.encode_package(with_scalar(model))
            assert nwp.encode_package(nwp.decode_package(data)) == data
    for entry, target, group, family in (
        ("SkinPaletteCS", "cs_6_0", (64,1,1), parser.SKIN),
        ("SkinControlsCS", "cs_6_0", (1,1,1), parser.SKIN),
        ("SkinCentresCS", "vs_6_0", (64,1,1), parser.SKIN),
        ("SkinEdgesEvenCS", "cs_6_0", (64,1,1), parser.INIT),
        ("SkinOtherCS", "cs_6_0", (64,1,1), parser.SKIN),
    ):
        with pytest.raises(ValueError, match="unsupported entry"):
            role_contract(entry, target, group, family)


def with_scalar(model, *, parameter_id=400, name="metadata"):
    from nwp_package import ParameterRecord
    scalar = ParameterRecord(parameter_id, name, "uint", "initialization", 1, bytes(4))
    return replace(model, parameters=[*model.parameters, scalar])


def _root_1_1(blob):
    # Keep the same parameters, but use six-word 1.1 ranges. The flags word
    # is zero where 1.0 expects the offset. The actual SRV offset is one.
    assert blob[36:40] == b"RTS0" and struct.unpack_from("<I", blob, 44) == (1,)
    payload = bytearray(struct.pack("<6I", 2, 4, 24, 0, 180, 0))
    payload += struct.pack("<12I", 1,0,72, 0,0,84, 0,0,116, 0,0,148)
    payload += struct.pack("<3I", 0,0,1)
    for kind, slot, offset in ((0,25,1), (1,1,0), (1,2,0)):
        payload += struct.pack("<8I", 1, len(payload)+8, kind, 1, slot, 0, 0, offset)
    return (b"DXBC" + sha256(payload).digest()[:16] + struct.pack("<4I", 1, 44+len(payload), 1, 36)
            + b"RTS0" + struct.pack("<I", len(payload)) + payload)


def bad_models(model):
    """Use the same malformed inputs for portable and native readers."""
    import nwp_raster_hierarchy as hierarchy
    from test_nw06_raster_package import op

    def change_word(parameter, index, *values):
        changed = bytearray(parameter.value)
        struct.pack_into(f"<{len(values)}I", changed, 4*index, *values)
        return replace(model, parameters=[replace(p, value=bytes(changed)) if p == parameter else p
                                          for p in model.parameters])

    table, = [p for p in model.parameters if p.type == wire.TABLE]
    decoded = hierarchy.decode(table.value, skinned=True)
    h = decoded.header
    skin_data, = [p for p in model.parameters if p.type == wire.RECIPE]
    indices, = [p for p in model.parameters if p.type == wire.INDICES]
    cues = [i for i, row in enumerate(model.frame) if row.opcode == "frame.select_cue"]
    if cues:
        at = cues[-1]
        yield "stale_origin", replace(model, frame=[*model.frame[:at], op("frame.select_cue",
                ("u32",9600), ("u32",14400), ("u32",0)), *model.frame[at+1:]])
        return
    if h[45] == 12:
        # An otherwise legal chain whose unused tail alone would overflow.
        bones = list(struct.unpack_from("<336I", skin_data.value, 4*32))
        for i in range(2, 12):
            bones[28*i+25] = 0x42800000  # +64, local endpoint X
        yield "unsafe_chain", change_word(skin_data, 32, *bones)
        return
    duration, = [p for p in model.parameters if p.name == "nw06.timeline.duration_ticks"]
    yield "duration", change_word(duration, 0, 65535)
    yield "mutable_alias", change_word(table, 38, h[37])
    yield "wrong_actor", change_word(table, 36, 0)
    yield "stale_layout", change_word(table, 50, 180)
    yield "malformed_control", change_word(skin_data, 88+4, 254)
    yield "bad_parent", change_word(skin_data, 32+28, 1)
    yield "nonfinite", change_word(skin_data, 88, 0x7f800000)
    yield "unsafe_transform", change_word(skin_data, 18, 64*65536)
    yield "wrong_fan", change_word(skin_data, 255, 1)
    yield "wrong_normal", change_word(skin_data, 358, 99)
    yield "wrong_index", change_word(indices, 0, 99)
    a,b,c,_,_,d = struct.unpack_from("<6I", indices.value)
    yield "in_range_diagonal", change_word(indices, 0, a,b,d, b,c,d)
    first,second,last = struct.unpack_from("<3I", skin_data.value, 4*255)
    yield "fan_rotation", change_word(skin_data, 255, second,last,first)
    corners = list(struct.unpack_from("<96I", skin_data.value, 4*135))
    other = 4*corners[1]+2
    corners[2], corners[other] = corners[other], corners[2]
    yield "reciprocal_swap", change_word(skin_data, 135, *corners)
    upload = op("init.upload_resource", ("resource_ref", h[38]))
    yield "scratch_upload", replace(model, initialization=[*model.initialization, upload])
    yield "stale_type", replace(model, parameters=[
        replace(p, type=hierarchy.TYPE) if p == table else p for p in model.parameters])
    yield "wrong_slot", replace(model, resources=[
        replace(r, binding_slot=2) if r.resource_id == h[38] else r for r in model.resources])
    for at in (8,9,10,11,12,13,14,15,16,17,18):
        yield f"missing_{at}", replace(model, frame=model.frame[:at] + model.frame[at+1:])
    wrong = op("frame.set_descriptor_table", ("u32",3), ("string","cbv_srv_uav"), ("resource_ref",60))
    yield "foreign_vertices", replace(model, frame=[*model.frame[:7], wrong, *model.frame[8:]])
    for label, rid in (("scratch", h[38]), ("vertices", decoded.prototypes[h[36]][1])):
        yield label+"_id_shadow", with_scalar(model, parameter_id=rid)
        yield label+"_name_shadow", with_scalar(model, name=f"nw.buffer.init.{rid}")
    root, = [r for r in model.root_signatures if r.root_signature_id == h[44]]
    changed = replace(root, blob=_root_1_1(root.blob))
    yield "skin_root_1_1", replace(model, root_signatures=[
        changed if r == root else r for r in model.root_signatures])


def test_skin_missing_ownership_is_rejected(tmp_path):
    import nwp_raster as parser
    for model in (*structural_models(tmp_path), chain_model()):
        for name, bad in bad_models(model):
            with pytest.raises(parser.RasterError):
                parser.parse_ownership(bad)


def test_skin_scalar_clock_uses_rounded_ratios_even_at_zero_tension():
    from nw06_raster_skin_shaders import scalar
    from nw06_source_tcb import evaluate_q16

    raw = actor()
    values = [-1,0,63,64,65535,65536]
    raw["phase"]["keys"] = [[i*12001, offset] for i, offset in enumerate(values)]
    curve = skin.read(json.dumps(raw), "actor").curve
    observed = [evaluate_q16(curve, i*12001)[0] for i in range(len(values))]
    assert observed == values
    assert [(v&65535)>>6 for v in observed] == [1023,0,0,1,1023,0]
    source = scalar(curve)
    assert source.count("precise float t=SkinRatio(") == 5
    assert all(source.count(f"precise float h{i}=") == 5 for i in range(6))
    assert "round(h5*65536.0)" in source


def test_skin_emitted_rotation_envelope():
    """Outward rational bounds for every turn, including zero crossings."""
    from fractions import Fraction as F
    from math import factorial
    import re
    from nw06_raster_skin_shaders import _TRIG

    def unpack(word):
        return F(struct.unpack("<f", struct.pack("<I", int(word, 16)))[0])

    tau, inv, low, *coefficients = map(unpack, re.findall(r"asfloat\(0x([0-9a-f]+)u\)", _TRIG))
    assert len(coefficients) == 8 and "x-float(n)*1.5703125" in _TRIG
    pi_lo, pi_hi = F(3141592653589793, 10**15), F(3141592653589794, 10**15)
    high = F(201, 128)
    unit = F(1, 2**24)

    def rounding(magnitude):
        return unit*magnitude + F(1, 2**120)

    # Three rounded SRT interpolation operations followed by radians.
    angle = 256*(1+8*unit)
    x = angle*tau + rounding(angle*tau)
    assert x <= 1609
    scaled = x*inv
    assert scaled + rounding(scaled) + F(1,2) <= 1025
    residual = pi_hi/2*(F(1,2) + rounding(scaled)
                        + x*max(abs(inv - 2/pi_lo), abs(inv - 2/pi_hi)))
    # n*high is exact for all admitted signed quadrants.
    high_diff = residual + 1025*(pi_hi/2-high)
    high_err = rounding(high_diff)
    low_err = 1025*max(abs(high+low-pi_lo/2),abs(high+low-pi_hi/2)) + rounding(1025*low)
    reduction_err = high_err+low_err+rounding(residual+high_err+low_err)
    r = F(787,1000)
    assert residual+reduction_err <= r

    def multiply(a, da, b, db):
        magnitude = a*b
        err = a*db + b*da + da*db
        return magnitude, err + rounding(magnitude+err)

    z, dz = multiply(r,0,r,0)
    # Propagate absolute coefficient and operation errors through the
    # emitted Horner chains. Both target functions are 1-Lipschitz.
    for degree, coeffs in ((9, coefficients[:4]+[F(1)]), (10, coefficients[4:]+[F(-1,2),F(1)])):
        magnitude = err = 0
        for i, value in enumerate(coeffs):
            power = degree - 2*i
            expected = F((-1)**(power//2), factorial(power))
            if i:
                magnitude, err = multiply(magnitude, err, z, dz)
            magnitude += abs(expected)
            err += abs(expected-value)
            if i:
                err += rounding(magnitude+err)
        if degree % 2:
            magnitude, err = multiply(magnitude, err, r, 0)
        remainder = r**(degree+2)/factorial(degree+2)
        assert reduction_err + err + remainder <= F(1,100000)


def test_skin_catalog_and_complete_parameter_limits(monkeypatch):
    import nw03_compiler as compiler
    import nw06_raster_hierarchy_catalog as catalog
    import nw06_raster_hierarchy_scene as scene
    import nwp_package as nwp
    import nwp_raster_cage as cage
    from test_nw06_raster_spatial_package import FIXTURES

    first = skin_document()
    legacy = compiler.load_graph(FIXTURES / "neutral-filter-b.nwgraph")
    sources = [compiler.emit_semantic_graph_text(d) for d in (first,legacy,first)]
    film = SimpleNamespace(clips=[SimpleNamespace(graph=text) for text in sources])
    children = {0:first, 1:legacy, 2:first}
    monkeypatch.setattr(skin, "prepare", lambda *args: pytest.fail("premature actor refinement"))
    monkeypatch.setattr(skin.cage, "bake", lambda *a,**k: pytest.fail("premature static refinement"))
    plan = catalog.make_plan(film, children, (1920,1080))
    assert plan.rows[0].family == "hierarchy_rpt8" and plan.rows[0].occurrences == (0,2)
    assert [row.family for row in plan.rows[1:]] == ["legacy_raster", "master_compositor"]
    actual = scene.plan_scene(first, (1920,1080))
    assert actual["actor_bytes"] == 2776
    assert (actual["initialization"], actual["frame_body"]) == (225,128)
    monkeypatch.setattr(scene, "plan_scene", lambda *args: dict(actual, actor_bytes=cage.MAX_PAYLOAD_BYTES))
    catalog.make_plan(film, children, (1920,1080))  # A reentry counts only once.
    film.clips[2].graph += "\n"
    with pytest.raises(compiler.CompilerError, match="immutable skinned geometry"):
        catalog.make_plan(film, children, (1920,1080))
    records = [nwp.ParameterRecord(i, "payload", kind, "initialization", len(data)//4, data)
               for i,(kind,data) in enumerate(((wire.RECIPE,b"r"*128), ("film_overlay_v1",b"x"*512)),1)]
    monkeypatch.setattr(nwp, "MAX_SECTION_BYTES", nwp.parameter_section_bytes(records)-1)
    with pytest.raises(ValueError, match="ordinary package parameter budget"):
        nwp.check_cage_parameter_budget(records)


def test_skin_minimal_two_pass_program_and_reservations():
    import nw06_raster as raster
    import nwp_package as nwp
    import nwp_raster as parser
    from test_nw06_raster_hierarchy import structural_model

    document = skin_document()
    render = document.nodes["render"]
    render.params["draw_groups"] = [json.dumps(dict(version=1, prototype_ids=[0]))]
    render.inputs = dict(camera=("camera","out"), mesh_0=("cage_gpu1","out"),
                         material_0=("material0_pass1","out"), light_0=("light0","out"),
                         scene_0=("instances3","out"))
    keep = {"screen", "render", "camera", "cage1", "cage_gpu1", "light0", "instances3", "local3", "common"}
    document.nodes = {k:v for k,v in document.nodes.items() if k in keep or k.startswith("material0_pass")}
    model = structural_model(document)
    bank, = parser.parse_ownership(model).banks
    assert len(bank.shaders) == len(model.shaders)
    assert sum(op.opcode == "frame.execute_indirect" for op in model.frame) == 2
    assert skin.preflight(model.resources, model.root_signatures, model.initialization,
                          model.frame, linked=False) == 2*65536
    assert nwp.decode_package(nwp.encode_package(model)).parameters == model.parameters
    large = raster.lower_program(document, (3840,2160))
    with pytest.raises(ValueError, match="buffer limit"):
        skin.preflight(large.resources, large.roots, large.initialization, large.frame_body, linked=False)
    assert skin.preflight(large.resources, large.roots, large.initialization,
                          large.frame_body, linked=True) == 2*65536
