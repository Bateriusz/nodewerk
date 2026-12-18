"""Exercise the stock entry points for the source-ordered raster branch."""

from copy import deepcopy
from dataclasses import replace
import json
import struct

import pytest

from test_nw06_indexed_cage import neutral
from test_nw06_raster_package import encode_invalid
from test_nw06_raster_spatial_package import FIXTURES, linked_model, native_reader, reject, roundtrip

import nw03_compiler as compiler
import nw05_optimizer as optimizer
import nw06_export as export
import nw06_raster as raster
import nwp_package as nwp
import nwp_raster as parser
import nwp_raster_grouped as grouped
import nwp_raster_source as source

def _source_document(master_begin=0):
    nodes = {}
    def add(name, operator, version, *, residency, params=None, inputs=None, frequency="initialization"):
        params = {name: list(map(str, value)) if isinstance(value, tuple) else [str(value)]
                  for name, value in (params or {}).items()}
        nodes[name] = compiler.GraphNode(name, operator, version, frequency, residency, params, inputs or {})
        return name, "out"

    def bridge(name, kind, port, owner):
        return add(name, f"nw.residency.generate_{kind}", "1.0.0", residency="gpu", inputs={port: owner})

    def stage(scale=(1, 1, 1), translation=(0, 0, 0), turns=(0, 0, 0)):
        return dict(scale=scale, translation=translation, rotation_turns=turns)

    def track(y=0):
        return [[0, [0, 0, 0]], [65536, [0, y, 0]]]

    def bank(name, stages):
        return add(name, "nw.scene.repeated_affine", "2.0.0", residency="cpu", params={"recipe": json.dumps({
            "steps": [dict(copies=count, stage=value) for count, value in stages]})})

    def affine(name, stages, initial=None, **curves):
        return add(name, "nw.scene.affine", "6.0.0", residency="cpu", params={"transforms": json.dumps(dict(stages=stages, **curves))},
                   inputs={"bank": initial} if initial else None)

    mesh_ports = {}
    for i, port in enumerate(("mesh_cage", "mesh_cage_aux")):
        recipe = neutral(1)
        ranks = [-1]*len(recipe["twins"])
        for rank, (h, opposite) in enumerate((h, t) for h, t in enumerate(recipe["twins"]) if h < t):
            ranks[h], ranks[opposite] = 2*rank, 2*rank+1
        recipe.update(version=2, source_halfedges=ranks)
        owner = add(f"cage{i}", "nw.mesh.indexed_cage", "2.0.0", residency="logical", params={"recipe": json.dumps(recipe)})
        mesh_ports[port] = bridge(f"cage_gpu{i}", "mesh", "mesh", owner)
    for i, port in enumerate(("mesh", "mesh_aux")):
        box = add(f"box{i}", "nw.mesh.box", "2.0.0", residency="logical",
                  params=dict(tessellation=(1, 1, 1), scale=(1, 1, 1), translation=(0, 0, 0), uv_layout="position"))
        mesh = add(f"sub{i}", "nw.mesh.subdivide", "2.0.0", residency="logical", inputs={"mesh": box},
                   params=dict(iterations=i, alpha=1, normals="smooth_sine"))
        mesh_ports[port] = bridge(f"box_gpu{i}", "mesh", "mesh", mesh)

    bank3 = bank("repeat3", [(3, stage(turns=(0,.0625,0)))])
    bank72 = bank("repeat72", [(8,stage()),(9,stage(translation=(.125,0,0)))])
    scene_ports = {}
    for i, (port, initial, curves) in enumerate((
            ("scene_cage",bank3,{}),("scene_cage_aux",bank3,{}),("scene",bank72,dict(position_keys=track(1))),
            ("scene_extra",bank72,dict(position_keys=track(2))),("scene_aux",None,dict(rotation_keys=track(.125))))):
        motion = affine(f"motion{i}", [stage()], initial, **curves)
        scene_ports[port] = bridge(f"instances{i}", "instances", "scene", motion)
    rotor = affine("rotor", [stage()], rotation_keys=track(.125))

    material_ports = {}
    for i, (port, count) in enumerate((("material_cage",2),("material_cage_aux",2),("material",1),("material_aux",2))):
        previous = None
        for j in range(count):
            name = f"material{i}_pass{j}"
            image = dict(version=2,width=8,height=8,base=dict(type="flat",rgba8=[0,0,0,255]),
                layers=[dict(type="glow_rect",center=[.5,.5],radius=[.4,.4],half_size=[0,0],rgba8=[96,128,64,255],alpha=1,power=.5)])
            if i == 0 and j == 1:
                image.update(version=3, base=dict(type="gradient_noise2d",algorithm="genthree_sine_v1",frequency=1,
                    octaves=2,fadeoff=.5,seed=5,amplitude=.75,gamma=1.5,low_rgba8=[0,0,0,255],high_rgba8=[220,200,100,255]))
            texture = add(name+"_texture", "nw.texture.layered", f"{image['version']}.0.0", residency="logical",
                          params={"recipe": json.dumps(image)})
            inputs={"texture":bridge(name+"_image", "texture", "texture", texture)}
            if previous:
                inputs["previous"] = previous
            previous=add(name,"nw.material.raster_pass","3.0.0",residency="cpu",inputs=inputs,frequency="frame",params=dict(
                coordinates="uv0",uv_scale=(1,1,1),uv_rotation=(0,0,0),uv_translation=(0,0,0),
                diffuse=(1,1,1),ambient=(0,0,0),emissive=(0,0,0),specular=(0,0,0),specular_power=1,specular_mode="off",
                blend="smooth" if j else "replace",depth="read_write",cull="back",light_mask=0 if i==2 else 1,
                normal_mode="source" if i==0 and j==1 else "unit"))
        material_ports[port] = previous

    camera = add("camera", "nw.camera.tracked", "3.0.0", residency="cpu", frequency="frame", params={"recipe":json.dumps(dict(
         clock=dict(numerator=1,denominator=1,samples_per_beat=4800),
         windows=[dict(local_begin=0,local_end=4800,master_begin=master_begin,
                       cut_begin_q16=(master_begin//4800)*65536,cut_end_q16=(master_begin//4800+1)*65536)],
         position=track(),position_base=[0,0,-6],euler_radians=track(.25),euler_base=[0,0,0],projection_scale=[1,1],near=.03125,far=64))})
    lights = [add(f"light{i}","nw.light.directional","4.0.0",residency="cpu",frequency="frame",
        params=dict(direction=direction,color=(1,1,1),ambient=(0,0,0),specular=(0,0,0),amplitude=.5,mask=1))
        for i,direction in enumerate(((0,0,1),(1,0,0)))]
    post=dict(version=3,input_gain_code=255,passes=[dict(offsets_q2=[[0,0]]*4,weight_code=64)]*3,tint_rgb8=[70,80,90],tint_alpha=96)
    add("render","nw.render.raster_passes","10.0.0",residency="gpu",frequency="frame",
        params=dict(duration_ticks=4800,content_aspect=(4,3),rgb_filter=json.dumps(post)),
        inputs={"camera":camera,"rotor":rotor,"light":lights[0],"light_aux":lights[1],**mesh_ports,**scene_ports,**material_ports})
    add("screen","nw.render.present","1.0.0",residency="gpu",frequency="frame",inputs={"image":("render","image")})
    settings=dict(compiler.load_graph(FIXTURES / "neutral-filter-a.nwgraph").settings)
    settings.update(nw06_output_width="96",nw06_output_height="64")
    return compiler.GraphDocument(1,nwp.COMMON_PROFILE_ID,nwp.COMMON_REQUIREMENTS_DIGEST,settings,nodes,"neutral-source.nwgraph","")


def test_source_scene_editable_owners_and_versioned_ordinary_roles():
    document = _source_document()
    scene = raster.read(document)
    assert not compiler.validate_graph_document(document)
    assert scene.viewport == (5, 0, 85, 64)
    assert [bank.count for bank in scene.banks] == [3, 72, 1]
    assert [(o.mesh, o.bank) for o in scene.owners] == [(0, 0), (1, 0), (2, 1), (2, 1), (3, 2)]
    assert scene.owners[2].materials is scene.owners[3].materials
    assert scene.owners[2].transform.translation != scene.owners[3].transform.translation
    assert [row["normal_mode"] for row in scene.owners[0].materials] == ["unit", "source"]
    assert [row["normal_mode"] for row in scene.owners[1].materials] == ["unit", "unit"]
    spelling = deepcopy(document)
    spelling.nodes["light0"].params["amplitude"] = ["0x1p-1"]
    assert raster.read(spelling).lights == scene.lights
    spelling.nodes["light0"].params["amplitude"] = ["0.5,"]
    with pytest.raises(ValueError, match=r"light0\.amplitude: expected native numeric spelling"):
        raster.read(spelling)
    spelling.nodes["light0"].params["amplitude"] = ["0x1p-1"]
    spelling.nodes["light0"].params["mask"] = ["0x1p0"]
    with pytest.raises(ValueError, match=r"light0\.mask: expected decimal integer"):
        raster.read(spelling)
    text = compiler.emit_semantic_graph_text(document)
    line = "node light0 nw.light.directional@4.0.0 frequency=frame residency=cpu\n  param ambient 0 0 0\n  param amplitude "
    assert text.count(line + "0.5\n") == 1
    for token in (r'"\x30x1p-1"', '"0x1"p-1'):
        parsed, issues = compiler.parse_graph_text(text.replace(line + "0.5\n", line + token + "\n"))
        assert parsed is not None and not issues
        assert raster.read(parsed).lights == scene.lights
    # The ordered directional nodes remain distinct typed data even when a
    # Studio edit gives the two local rows identical values.
    edited = deepcopy(document)
    edited.nodes["light1"].params = deepcopy(edited.nodes["light0"].params)
    materialized = optimizer.optimize_graph(edited).materialize_document(apply_accepted_fusions=False)
    assert raster.read(materialized).lights[0] == raster.read(materialized).lights[1]
    assert materialized.nodes["light1"].params["mask"] == ["1"]
    normal = raster.lower_program(document)
    edited_leaf = raster.lower_program(materialized)
    assert len(normal.shaders) == len(edited_leaf.shaders)
    assert [i.generated.entry_point for i in normal.shaders[-6:]] == [
        "RasterSpatialSeedCS", "RasterSpatialTapCS", "RasterSpatialTapCS", "RasterSpatialTapCS",
        "RasterSpatialTintCS", "RasterOutputCS"]
    changed = [a for a, b in zip(normal.shaders, edited_leaf.shaders, strict=True)
               if a.generated.hlsl_sha256 != b.generated.hlsl_sha256]
    assert len(changed) == 14 and all(i.generated.entry_point == "RasterVS" for i in changed)


def _structural_model():
    document = _source_document()
    leaf = raster.lower_program(document)
    stage = {"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}
    rows = [dict(shader_id=row.shader_id, entry_point=g.entry_point, target=g.target,
                  family=g.family, hlsl_sha256=g.hlsl_sha256, blob=export._test_dxil_container(stage[g.target]))
            for row in leaf.shaders for g in (row.generated,)]
    return raster.build_package(document, rows, None, semantic_digest="structure-only", allow_test_payloads=True)


def test_ordered_source_scene_both_readers_and_codec_negatives(native_reader, tmp_path, monkeypatch):
    model = _structural_model()
    roundtrip(native_reader, tmp_path, model)
    roundtrip(native_reader, tmp_path, linked_model(tmp_path, (1920,1080), children=tuple(_source_document(tick) for tick in (0,4800,9600))))
    table = next(p for p in model.parameters if p.type == source.TYPE)
    table_id, draws = grouped.decode(table.value, table.type)
    bank, = parser.parse_ownership(model).banks
    assert (bank.width, bank.height) == (96, 64)
    c = next(r for r in model.resources if r.resource_id == bank.color)
    assert (c.width, c.height) == (1024, 1024)
    assert table_id == table.parameter_id
    assert [(row.group, row.first_instance, row.instance_count) for row in draws] == [
        (owner, first, count) for owner, _, _, first, count in source.DRAW_LAYOUT]
    assert len({row.arguments for row in draws}) == 9
    assert len({row.instance for row in draws}) == 3
    assert len({(row.vertex, row.index) for row in draws}) == 4
    assert len({row.material for row in draws}) == 7

    def corrupt_table(draw, column, value):
        changed = bytearray(table.value)
        struct.pack_into("<I", changed, 16 + 64*draw + 4*column, value)
        return replace(model, parameters=[replace(p, value=bytes(changed)) if p == table else p for p in model.parameters])

    cases = (
        corrupt_table(2, 15, 0),                         # reordered owner
        corrupt_table(8, 9, 3),                          # valid bank, out-of-range slice
        corrupt_table(13, 1, draws[12].arguments),       # shared mutable carrier arguments
        corrupt_table(13, 14, draws[14].material),       # foreign immutable carrier material
        replace(model, root_signatures=[replace(r, convention="compute.nw06.raster_output.v2")
                if r.root_signature_id == bank.output_root else r for r in model.root_signatures]),
    )
    for number, changed in enumerate(cases):
        with pytest.raises(nwp.PackageValidationError):
            nwp.decode_package(encode_invalid(changed, monkeypatch), allow_dev=True)
        reject(native_reader, tmp_path, changed, monkeypatch, number)
