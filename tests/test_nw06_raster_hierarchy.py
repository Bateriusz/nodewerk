"""Neutral Render11 ownership, source operations and logical-store controls."""

from copy import deepcopy
from dataclasses import replace
import json
import struct

import pytest

from test_nw06_raster_ordered_source import _source_document
from test_nw06_raster_package import encode_invalid
from test_nw06_raster_spatial_package import linked_model, native_reader, reject, roundtrip

import nw03_compiler as compiler
import nw06_export as export
import nw06_raster as raster
import nw06_raster_hierarchy_post as post
import nwp_package as nwp
import nwp_raster as parser
import nwp_raster_hierarchy as wire


def curve(base=(0, 0, 0), end=(0, 0, 0), tension=0, continuity=0):
    return dict(version=1, tension_q16=tension, continuity_q16=continuity,
                base_q16=list(base), keys=[[0, [0, 0, 0]], [65536, list(end)]])


def hierarchy_document():
    document = _source_document()
    keep = {"cage0", "cage1", "cage_gpu0", "cage_gpu1", "light0", "light1", "camera", "render", "screen"}
    keep.update(name for name in document.nodes if name.startswith(("material0_", "material1_", "material3_")))
    document.nodes = {name: node for name, node in document.nodes.items() if name in keep}

    def add(name, operator, version, *, residency, params=None, inputs=None, frequency="initialization"):
        params = {name: list(map(str, value)) if isinstance(value, tuple) else [str(value)] for name, value in (params or {}).items()}
        document.nodes[name] = compiler.GraphNode(name, operator, version, frequency, residency, params, inputs or {})
        return name, "out"

    stage = dict(scale=[1, 1, 1], rotation_turns=[0, 0, 0], translation=[0, 0, 0])
    common = add("common", "nw.scene.affine", "7.0.0", residency="cpu", params={"transforms": json.dumps(dict(stages=[stage]))})
    rotor = add("rotor", "nw.scene.affine", "7.0.0", residency="cpu", inputs={"parent": common},
                params={"transforms": json.dumps(dict(stages=[stage], rotation_curve=curve(end=(0, 4096, 0), tension=-8192, continuity=2048)))})
    bank = add("repeat", "nw.scene.repeated_affine", "2.0.0", residency="cpu", params={"recipe": json.dumps(dict(
        steps=[dict(copies=4, stage={**stage, "translation": [.25, 0, 0]})]))})
    ports = {}
    for i in range(4):
        inputs = {"parent": rotor if i < 3 else common}
        if i == 1: inputs["bank"] = bank
        owner = add(f"local{i}", "nw.scene.affine", "7.0.0", residency="cpu", inputs=inputs,
                    params={"transforms": json.dumps(dict(stages=[stage]))})
        ports[f"scene_{i}"] = add(f"instances{i}", "nw.residency.generate_instances", "1.0.0", residency="gpu", inputs={"scene": owner})
    recipe = json.loads(document.nodes["cage1"].params["recipe"][0])
    recipe.update(version=3, post_scale_q16=[-65536, 32768, 65536])
    owner = add("cage2", "nw.mesh.indexed_cage", "3.0.0", residency="logical", params={"recipe": json.dumps(recipe)})
    mesh2 = add("cage_gpu2", "nw.residency.generate_mesh", "1.0.0", residency="gpu", inputs={"mesh": owner})
    # One explicit immutable owner is used by two material records.
    document.nodes["material1_pass0"].inputs["texture"] = document.nodes["material0_pass0"].inputs["texture"]
    del document.nodes["material1_pass0_texture"], document.nodes["material1_pass0_image"]
    texture = document.nodes["material3_pass1_texture"]
    raw = json.loads(texture.params["recipe"][0])
    raw.update(version=4, base=dict(type="gradient_noise2d", algorithm="genthree_absolute_gamma1_v1", frequency=1,
               octaves=2, fadeoff_q16=32768, seed=7, amplitude_q16=98304, low_rgba8=[0, 4, 8, 255], high_rgba8=[220, 100, 40, 255]))
    texture.version = "4.0.0"; texture.params["recipe"] = [json.dumps(raw)]
    camera = document.nodes["camera"]
    raw = json.loads(camera.params["recipe"][0])
    raw.pop("position_base"); raw.pop("euler_base")
    raw.update(position=curve(base=(0, 0, -6*65536)), euler_radians=curve())
    camera.version = "4.0.0"; camera.params["recipe"] = [json.dumps(raw)]
    point = add("point", "nw.light.point", "3.0.0", residency="cpu", frequency="frame", params=dict(
        position=(6, 4, 3), range=32, diffuse=(.75, .125, .25), ambient=(0, 0, 0), specular=(1, 1, 1),
        amplitude=.5, attenuation=(1, 0, 0), mask=1))
    document.nodes["light0"].params["color"] = ["0.625", "0.09375", "0.265625"]
    document.nodes["light1"].params["color"] = ["0.625", "0.5625", "0.49609375"]
    settings = dict(version=4, pool_extent=[8, 4], seed_gain_code=256,
                    passes=[dict(kind="quarter", axis="x", offsets_q2=[-10, -2, 6, 14], weight_code=64)],
                    subtract_rgb8=[17, 7, 29], tint_gain_code=340, merge="smooth")
    layers = dict(version=3, layers=[dict(blend="add", rect_q16=[18, 18, 65536, 65536], color=curve(end=(256, 128, -128))),
                                   dict(blend="multiply", rect_q16=[18, 18, 65536, 65536], color=curve(base=(32768,)*3))])
    render = document.nodes["render"]
    render.version = "11.0.0"
    render.params.update(rgb_filter=[json.dumps(settings)], screen_layers=[json.dumps(layers)],
                         draw_groups=[json.dumps(dict(version=1, prototype_ids=[0, 1, 1, 2]))])
    render.inputs = {"camera": ("camera", "out"), "mesh_0": ("cage_gpu0", "out"), "mesh_1": ("cage_gpu1", "out"), "mesh_2": mesh2,
                     "material_0": ("material0_pass1", "out"), "material_1": ("material1_pass1", "out"), "material_2": ("material3_pass1", "out"),
                     "light_0": ("light0", "out"), "light_1": ("light1", "out"), "light_2": point, **ports}
    return document


def structural_model(document=None):
    document = hierarchy_document() if document is None else document
    leaf = raster.lower_program(document)
    stage = {"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}
    rows = [dict(shader_id=row.shader_id, entry_point=g.entry_point, target=g.target, family=g.family,
                 hlsl_sha256=g.hlsl_sha256, blob=export._test_dxil_container(stage[g.target]))
            for row in leaf.shaders for g in (row.generated,)]
    return raster.build_package(document, rows, None, semantic_digest="structure-only", allow_test_payloads=True)


def test_hierarchy_scene_has_fourteen_ordered_draws_and_private_placement_owners():
    document = hierarchy_document()
    scene = raster.read(document)
    assert not compiler.validate_graph_document(document)
    assert [b.count for b in scene.banks] == [1, 4, 1, 1]
    assert scene.prototype_versions == (2, 2, 3)
    assert scene.images == ((0, 1), (0, 2), (3, 4))
    assert [kind for kind, _ in scene.lights] == ["directional", "directional", "point"]
    assert scene.forecast["resources"] == 29 and scene.forecast["draws"] == 14
    leaf = raster.lower_program(document)
    table = wire.decode(next(p.value for p in leaf.parameters if p.type == wire.TYPE))
    assert len(table.header) == 36 and table.header[32:] == (4, 3, 0, 0)
    assert len(table.draws) == 14 and len({d.arguments for d in table.draws}) == 7
    assert [(d.first_instance, d.instance_count) for d in table.draws[2:10:2]] == [(i, 1) for i in range(4)]
    vs = [r.generated.hlsl for r in leaf.shaders if r.generated.entry_point == "RasterVS"]
    assert "normal=FiniteUnit(normal);" in vs[0] and "normal=FiniteUnit(normal);" not in vs[1]
    assert vs[0].index("Local0(viewPhase,world,normal);") < vs[0].index("ApplyBank(input.instanceID,world,normal);") < vs[0].index("Local1(viewPhase,world,normal);")
    output = leaf.shaders[-1].generated.hlsl
    assert "RptNormalizedCode[code.x]" in output and "code=(code*layer+127u)/255u;" in output
    assert len(leaf.shaders) == scene.forecast["roles"]


def test_hierarchy_rejects_noncanonical_dense_ports_cycles_and_unbounded_operands():
    cases = []
    bad = hierarchy_document(); bad.nodes["render"].inputs["mesh_3"] = bad.nodes["render"].inputs.pop("mesh_2"); cases.append((bad, "dense canonical"))
    bad = hierarchy_document(); bad.nodes["common"].inputs["parent"] = ("rotor", "out"); cases.append((bad, "cycle"))
    bad = hierarchy_document(); bad.nodes["render"].inputs["light_2"] = ("light0", "out"); cases.append((bad, "distinct"))
    bad = hierarchy_document(); raw = json.loads(bad.nodes["repeat"].params["recipe"][0]); raw["steps"][0]["copies"] = 33
    bad.nodes["repeat"].params["recipe"] = [json.dumps(raw)]; cases.append((bad, "integer"))
    bad = hierarchy_document(); raw = json.loads(bad.nodes["rotor"].params["transforms"][0]); raw["rotation_curve"]["base_q16"][0] = 1
    bad.nodes["rotor"].params["transforms"] = [json.dumps(raw)]; cases.append((bad, "curve base"))
    for document, reason in cases:
        with pytest.raises(ValueError, match=reason): raster.read(document)


def test_hierarchy_presentation_domain_and_layer_stores_keep_quantized_boundaries():
    for extent, expected in (((1920, 1080), 24300), ((2560, 1440), 2700), ((3840, 2160), 24300)):
        viewport, denominator = wire.output_domain(*extent, (4, 3), (128, 64))
        assert denominator[2] == expected
        assert post.layer_edges((18, 18, 65536, 65536), *viewport[2:])[:2] == {
            (1920, 1080): (0, 0), (2560, 1440): (1, 0), (3840, 2160): (1, 1)}[extent]
    with pytest.raises(parser.RasterError, match="denominator"):
        wire.output_domain(3839, 2159, (3839, 2159), (128, 64))
    # A logical RGB8 multiply rounds each covered layer before any downstream
    # float compositor: code 1 * code 128 remains code 1, normalized to 1/255.
    assert (1*128+127)//255 == 1
    assert post.layer_edges((18, 18, 65536, 65536), 1920, 1440) == (1, 0, 1920, 1440)
    source = post.output(raster.read(hierarchy_document()))
    assert source.index("code[c]=RptQ8(") < source.index("code=min(255u,code+layer)") < source.index("code=(code*layer+127u)/255u")


def test_hierarchy_point_cover_uses_curved_vertex_paths_and_rejects_a_coincident_lamp():
    document = hierarchy_document()
    document.nodes["point"].params["position"] = ["0", "0", "0"]
    scene = raster.read(document)
    assert all(row[3] is not None and row[3] >= 2**-8 for row in scene.admission)
    assert any(row[4] == 64 for row in scene.admission)
    vertex = struct.unpack_from("<3f", scene.prototypes[0].vertex_bytes)
    document.nodes["point"].params["position"] = [str(x) for x in vertex]
    with pytest.raises(ValueError, match="point light.*outward cover"):
        raster.read(document)


def test_hierarchy_both_readers_require_revision_two_aspect_and_complete_owned_banks(native_reader, tmp_path, monkeypatch):
    model = structural_model()
    roundtrip(native_reader, tmp_path, model)
    table = next(p for p in model.parameters if p.type == wire.TYPE)
    decoded = wire.decode(table.value)
    bank, = parser.parse_ownership(model).banks
    assert (bank.width, bank.height) == (96, 64)
    cases = []
    for offset, value in ((4, 1), (33*4, 6), (34*4, 1), (decoded.header[31]+4, decoded.draws[2].arguments)):
        payload = bytearray(table.value); struct.pack_into("<I", payload, offset, value)
        cases.append(replace(model, parameters=[replace(p, value=bytes(payload)) if p == table else p for p in model.parameters]))
    for i, changed in enumerate(cases):
        with pytest.raises(nwp.PackageValidationError): nwp.decode_package(encode_invalid(changed, monkeypatch), allow_dev=True)
        reject(native_reader, tmp_path, changed, monkeypatch, i)


def test_hierarchy_linker_preserves_reentry_and_standard_profile_admission(native_reader, tmp_path):
    for width, height in ((1920, 1080), (2560, 1440), (3840, 2160)):
        directory = tmp_path / f"{width}x{height}"
        directory.mkdir()
        first, second = hierarchy_document(), hierarchy_document()
        # A is one source-clock leaf reentered at a later effective local Tick.
        # Its absolute source origin stays zero; B starts at master tick 4800.
        first.nodes["render"].params["duration_ticks"] = ["14400"]
        camera = json.loads(first.nodes["camera"].params["recipe"][0])
        camera["windows"][0].update(local_end=14400, cut_end_q16=3*65536)
        first.nodes["camera"].params["recipe"] = [json.dumps(camera)]
        camera = json.loads(second.nodes["camera"].params["recipe"][0])
        camera["windows"][0].update(master_begin=4800, cut_begin_q16=65536, cut_end_q16=2*65536)
        second.nodes["camera"].params["recipe"] = [json.dumps(camera)]
        value = json.loads(second.nodes["render"].params["rgb_filter"][0]); value["merge"] = "add"
        second.nodes["render"].params["rgb_filter"] = [json.dumps(value)]
        model = linked_model(directory, (width, height), children=(first, second), local_starts=(0, 0, 9600))
        roundtrip(native_reader, directory, model)
        tables = [wire.decode(p.value) for p in model.parameters if p.type == wire.TYPE]
        assert len(tables) == 2
        assert all(t.header[13:15] == (width, height) and t.header[32:34] == (4, 3) for t in tables)
        assert not tables[0].resource_ids.intersection(tables[1].resource_ids)-set(tables[0].header[19:21])
        proof = parser.parse_ownership(model)
        assert len(proof.banks) == 2 and len(proof.body_spans) == 3
