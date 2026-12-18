"""RDL4 wire and schedule tests; DXIL here is a structural fixture only."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import json
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"tools"), str(ROOT/"tools/ci")]
import nw03_compiler as compiler
import nw05_schedule as schedule
import nw06_retained
import nw06_retained_layout as abi
import nwp_package as wire
import nwp_retained
import nwp_retained_v4 as sampled_wire
from test_nw06_raster_package import encode_invalid, op
from test_nw06_retained_wire import standalone


def sampled_document(name="proposed-source"):
    return compiler.load_graph(ROOT/"fixtures/nw06/retained-sampled"/(name+".nwgraph"))


def json_parameter(document, node, key):
    return json.loads(document.nodes[node].params[key][0])


def set_json(document, node, key, value):
    document.nodes[node].params[key] = [json.dumps(value)]


def single_sampled_document(*, sampled_only=False, material=15704):
    document = sampled_document()
    render = document.nodes["render"]
    render.inputs = {"mesh": render.inputs["mesh_aux"], "texture": render.inputs["texture_aux"]}
    render.params["observed_image"] = ["0"]
    bindings = json_parameter(document,"render","receiver_materials")
    bindings["rows"] = [{**bindings["rows"][1], "mesh_input":"mesh", "texture_input":"texture"}]
    set_json(document,"render","receiver_materials",bindings)
    for name in ("fragments", "retained", "house"):
        del document.nodes[name]
    palette = json_parameter(document,"retained_aux","materials")
    assembly = json_parameter(document,"house_aux","recipe")
    for row in palette["rows"]:
        if row["kind"] == "sampled": row["id"] = material
    for placement in assembly["placements"]:
        if placement["material"] == 15704: placement["material"] = material
    assembly["range_order"] = [[material if mat == 15704 else mat, source_pass]
                               for mat,source_pass in assembly["range_order"]]
    if sampled_only:
        palette["rows"] = [row for row in palette["rows"] if row["kind"] == "sampled"]
        assembly["placements"] = [row for row in assembly["placements"] if row["material"] == material]
        used = {row["prototype"] for row in assembly["placements"]}
        assembly["prototypes"] = [row for row in assembly["prototypes"] if row["id"] in used]
        assembly["range_order"] = [row for row in assembly["range_order"] if row[0] == material]
    set_json(document,"retained_aux","materials",palette)
    set_json(document,"house_aux","recipe",assembly)
    return document


def two_map_document():
    document = sampled_document()
    for original,target in (("house_aux","house"),("retained_aux","retained"),("pattern","pattern_0")):
        document.nodes[target] = deepcopy(document.nodes[original])
        document.nodes[target].node_id = target
    document.nodes["retained"].inputs = {"mesh":("house","out"), "material_texture":("pattern_0","out")}
    recipe = json_parameter(document,"pattern_0","recipe")
    recipe.update(width=32,height=16)
    set_json(document,"pattern_0","recipe",recipe)
    return document


def first_map_document():
    document = sampled_document()
    render = document.nodes["render"]
    for primary,auxiliary in (("mesh","mesh_aux"),("texture","texture_aux")):
        render.inputs[primary],render.inputs[auxiliary] = render.inputs[auxiliary],render.inputs[primary]
    render.params["observed_image"] = ["0"]
    return document


def maximum_image_document():
    document = single_sampled_document()
    recipe = json_parameter(document,"pattern","recipe")
    recipe.update(width=1024,height=512,blur=[.01,.01],transforms=[[0,1,1,.5,.5,0]]*4)
    recipe["branches"] *= 2
    for branch in recipe["branches"]: branch["transforms"] = [[0,1,1,.5,.5,0]]*4
    set_json(document,"pattern","recipe",recipe)
    return document


def repeated_sampled_pass_document():
    document = single_sampled_document(sampled_only=True)
    assembly = json_parameter(document,"house_aux","recipe")
    placement = deepcopy(assembly["placements"][0]); placement["source_pass"] = 9
    assembly["placements"].append(placement)
    assembly["range_order"].append([15704,9])
    set_json(document,"house_aux","recipe",assembly)
    return document


def maximum_rows_document():
    document = single_sampled_document()
    assembly = json_parameter(document,"house_aux","recipe")
    sampled = deepcopy(assembly["placements"][-1])
    assembly["placements"] = assembly["placements"][:1]+[
        {**deepcopy(sampled),"source_pass":i} for i in range(63)]
    assembly["range_order"] = [[1,0]]+[[15704,i] for i in range(63)]
    set_json(document,"house_aux","recipe",assembly)
    return document


@pytest.mark.parametrize("document,expected_maps,omitted", [
    (lambda:sampled_document("proposed-neutral"), (None,(64,64,1,15704)), 0),
    (sampled_document, (None,(64,64,1,15704)), 0),
    (lambda:sampled_document("proposed-source-edited"), (None,(64,64,1,15704)), 0),
    (first_map_document, ((64,64,1,15704),None), 0),
    (single_sampled_document, ((64,64,1,15704),), 0),
    (lambda:single_sampled_document(sampled_only=True,material=0), ((64,64,1,0),), 1),
    (two_map_document, ((32,16,1,15704),(64,64,1,15704)), 0),
    (maximum_image_document, ((1024,512,2,15704),), 0),
    (repeated_sampled_pass_document, ((64,64,1,15704),), 1),
    (maximum_rows_document, ((64,64,1,15704),), 0),
])
def test_rdl4_source_lowering_reader_and_init_lifetimes(document, expected_maps, omitted):
    model = standalone(document=document())
    proof = nwp_retained.parse_ownership(model); bank, = proof.banks
    table = next(p for p in model.parameters if p.type == abi.V4_TABLE_TYPE)
    assert bank.version == 4 and sampled_wire.read_header(table.value) == expected_maps
    count = len(expected_maps); mapped = sum(row is not None for row in expected_maps)
    assert len(bank.resources) == 21+len(bank.rows)+6*count+3*mapped
    assert len(bank.roots) == 9+5*count+2*mapped-omitted
    assert len(table.value) == 64+128*len(bank.rows)
    if document is maximum_rows_document:
        assert len(bank.rows) == 80 and len(table.value) == 10304
    data = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(data,allow_dev=True)) == data
    planned = schedule.build_logical_schedule(model,frames_in_flight=2)
    for resource in planned.resources:
        if resource.name in ("sampled_image","sampled_work_a","sampled_work_b"):
            assert resource.access and all(a.phase == "initialization" for a in resource.access)
            if resource.name == "sampled_image":
                assert any(a.opcode == "init.execute_indirect" and a.access == "read" and
                           a.state == "PIXEL_SHADER_RESOURCE" for a in resource.access)
    image_stages = [s for s in model.shaders if s.entry_point.startswith("RetainedImage")]
    if expected_maps == ((1024,512,2,15704),): assert len(image_stages) == 29
    if omitted:
        assert abi.producer_roots(0)[1] not in bank.roots
    assert all(not row.reserved[1] for row in bank.rows if row.phase)


def alter_table(model, offset, value):
    table = next(p for p in model.parameters if p.type == abi.V4_TABLE_TYPE)
    payload = bytearray(table.value); struct.pack_into("<I",payload,offset,value)
    return replace(model,parameters=[replace(p,value=bytes(payload)) if p == table else p for p in model.parameters])


def rdl4_mutations(model):
    """Complete models with valid sections/checksums are shared with native tests."""
    proof = nwp_retained.parse_ownership(model)
    bank = next(b for b in proof.banks if b.version == 4)
    table = next(p for p in model.parameters if p.type == abi.V4_TABLE_TYPE)
    header = struct.unpack_from("<16I",table.value)
    maps = sampled_wire.read_header(table.value)
    mapped = next(i for i,row in enumerate(maps) if row is not None)
    for name,word,value in (("magic",0,abi.V2_DRAW_MAGIC),("version",1,2),("draw-count",2,16),
        ("table",3,2),("producer-count",4,0),("map-mask-empty",5,0),("map-mask-excess",5,4),
        ("width-nonpower",6+4*mapped,3),("width-overflow",6+4*mapped,2048),
        ("height-zero",7+4*mapped,0),("branches-zero",8+4*mapped,0),
        ("branches-excess",8+4*mapped,3),("material-overflow",9+4*mapped,65536),
        ("header-reserved-a",14,1),("header-reserved-b",15,1)):
        yield name,alter_table(model,4*word,value)
    if header[4] == 1 or None in maps:
        unmapped = 1 if header[4] == 1 else maps.index(None)
        yield "unmapped-metadata",alter_table(model,4*(6+4*unmapped),64)
    sample = next(i for i,row in enumerate(bank.rows) if row.state == abi.SAMPLED_MULTIPLY2)
    shadow = next(i for i,row in enumerate(bank.rows) if row.role == abi.SHADOW_ROLE)
    ordinary = next((i for i,row in enumerate(bank.rows) if not row.phase and row.state != abi.SAMPLED_MULTIPLY2),None)
    for name,row,field,value in (("sample-state",sample,abi.STATE,abi.OPAQUE),
        ("sample-material",sample,abi.MATERIAL,(bank.rows[sample].material+1)%65536),
        ("sample-map-zero",sample,abi.IMAGE,0),("sample-map-foreign",sample,abi.IMAGE,2),
        ("sample-pass-overflow",sample,abi.SOURCE_PASS,65536),("frame-pass",shadow,abi.SOURCE_PASS,1),
        ("reserved-row",sample,29,1),("producer-clock",sample,abi.CLOCK_REF,1),
        ("source-range",sample,abi.FIRST_INDEX,3),("sample-bank",sample,abi.IMAGE_INDEX,1-mapped),
        ("receiver-sentinel",sample,abi.RECEIVER_INDEX,0),
        ("shared-arguments",sample,abi.ARGUMENT,bank.rows[shadow].arguments),
        ("shared-pixel-shader",sample,abi.PS,bank.rows[shadow].ps)):
        yield name,alter_table(model,64+128*row+4*field,value)
    if ordinary is not None:
        yield "ordinary-with-map",alter_table(model,64+128*ordinary+4*abi.IMAGE,bank.rows[sample].retained)
    yield "old-table-type",replace(model,parameters=[replace(p,type=abi.V2_TABLE_TYPE) if p == table else p for p in model.parameters])
    yield "table-trailing-byte",replace(model,parameters=[replace(p,value=p.value+b"\0") if p == table else p for p in model.parameters])
    samples = [i for i,row in enumerate(bank.rows) if row.state == abi.SAMPLED_MULTIPLY2 and row.image == mapped]
    if len(samples) > 1:
        yield "duplicate-source-pass",alter_table(model,64+128*samples[1]+4*abi.SOURCE_PASS,bank.rows[samples[0]].reserved[1])

    owned = [r for r in model.resources if r.resource_id in bank.resources]
    for name in ("sampled_image","sampled_work_a","sampled_work_b"):
        resource = next(r for r in owned if r.name == name)
        yield name+"-capacity",replace(model,resources=[replace(r,size_bytes=r.size_bytes-8) if r == resource else r for r in model.resources])
        yield name+"-v3-family",replace(model,resources=[replace(r,pass_family=abi.V3_INIT) if r == resource else r for r in model.resources])
    root = next(r for r in model.root_signatures if r.root_signature_id in bank.roots and
                any(b.name == "sampled_work_a" for b in r.bindings))
    bindings = (*root.bindings[:1],replace(root.bindings[1],slot=6),*root.bindings[2:])
    yield "work-root-register",replace(model,root_signatures=[replace(r,bindings=bindings) if r == root else r for r in model.root_signatures])
    graphic = next(r for r in model.root_signatures if r.root_signature_id == bank.rows[sample].root)
    yield "sampled-root-clock",replace(model,root_signatures=[replace(r,bindings=(wire.RootBinding("time","cbv",0,0,0),))
                                                            if r == graphic else r for r in model.root_signatures])
    init = list(model.initialization)
    at = init.index(op("init.set_root_signature",("root_signature_ref",root.root_signature_id)))
    work_a,work_b = (init[at+i].operands[-1].value for i in (1,2))
    alias = list(init); alias[at+2] = replace(alias[at+2],operands=(*alias[at+2].operands[:2],wire.InstructionOperand("resource_ref",work_a)))
    yield "work-bank-alias",replace(model,initialization=alias)
    alias = list(init); alias[at+3] = replace(alias[at+3],operands=(*alias[at+3].operands[:2],wire.InstructionOperand("resource_ref",work_b)))
    yield "packed-work-alias",replace(model,initialization=alias)
    sample_root = init.index(op("init.set_graphics_root_signature",("root_signature_ref",graphic.root_signature_id)))
    yield "missing-sampled-bind",replace(model,initialization=init[:sample_root+1]+init[sample_root+2:])
    yield "missing-sampled-root",replace(model,initialization=init[:sample_root]+init[sample_root+1:])
    target = op("init.set_render_targets",("resource_ref",bank.rows[sample].color),("resource_ref",bank.rows[sample].depth))
    yield "second-clear",replace(model,initialization=init[:sample_root]+[target]+init[sample_root:])
    pixel = next(s for s in model.shaders if s.shader_id == bank.rows[sample].ps)
    yield "ordinary-sampled-PS",replace(model,shaders=[replace(s,entry_point="RetainedProducerPS") if s == pixel else s for s in model.shaders])
    yield "old-sampled-family",replace(model,shaders=[replace(s,family=abi.V2_SURFACE) if s == pixel else s for s in model.shaders])
    other_map = next((row.retained for row in bank.rows if row.state == abi.SAMPLED_MULTIPLY2 and row.image != mapped),None)
    if other_map is not None:
        borrowed = list(init)
        borrowed[sample_root+1] = replace(borrowed[sample_root+1],operands=(
            *borrowed[sample_root+1].operands[:2],wire.InstructionOperand("resource_ref",other_map)))
        yield "other-producer-map",replace(model,initialization=borrowed)

    for entry in ("RetainedImageWorkCS","RetainedImageStore15CS","RetainedImageMip15CS"):
        shader = next(s for s in model.shaders if s.shader_id in bank.shaders and s.entry_point == entry)
        site = next(i for i,inst in enumerate(init) if inst.opcode == "init.dispatch" and inst.operands[-1].value == shader.shader_id)
        yield entry+"-missing",replace(model,initialization=init[:site-4]+init[site+1:])
        yield entry+"-duplicate",replace(model,initialization=init[:site+1]+init[site-4:site+1]+init[site+1:])
        wrong = list(init); wrong[site] = replace(wrong[site],operands=(replace(wrong[site].operands[0],value=0xffffffff),*wrong[site].operands[1:]))
        yield entry+"-work-count",replace(model,initialization=wrong)
        yield entry+"-old-family",replace(model,shaders=[replace(s,family=abi.V3_INIT) if s == shader else s for s in model.shaders])
    store = next(s for s in model.shaders if s.shader_id in bank.shaders and s.entry_point == "RetainedImageStore15CS")
    yield "packed8-store",replace(model,shaders=[replace(s,entry_point="RasterStoreCS") if s == store else s for s in model.shaders])
    affine = next((s for s in model.shaders if s.shader_id in bank.shaders and s.entry_point == "RetainedImageBranchAffineCS"),None)
    if affine:
        site = next(i for i,inst in enumerate(init) if inst.opcode == "init.dispatch" and inst.operands[-1].value == affine.shader_id)
        removed = init[:site-4]+init[site+1:]
        removed = [inst for inst in removed if not (inst.opcode == "init.create_pipeline" and inst.operands[0].value == affine.shader_id)]
        yield "branch-parity",replace(model,initialization=removed,shaders=[s for s in model.shaders if s != affine])
    blur = next((s for s in model.shaders if s.shader_id in bank.shaders and s.entry_point == "RetainedImageBlurXCS"),None)
    if blur:
        site = next(i for i,inst in enumerate(init) if inst.opcode == "init.dispatch" and inst.operands[-1].value == blur.shader_id)
        yield "unpaired-blur",replace(model,initialization=init[:site-4]+init[site+1:])
    upload = op("init.upload_resource",("resource_ref",bank.table))
    yield "late-upload",replace(model,initialization=[inst for inst in init if inst != upload]+[upload])
    created = init.index(op("init.create_resource",("resource_ref",work_b)))
    yield "late-work-creation",replace(model,initialization=init[:created]+init[created+1:]+[init[created]])
    yield "late-init-map-write",replace(model,initialization=init+init[at:at+5])
    frame = list(model.frame)
    start,_ = next((a,b) for a,b in proof.body_spans if tuple(frame[a:b]) == bank.body)
    yield "frame-map-touch",replace(model,frame=frame[:start]+[op("frame.barrier",("u32",8),("resource_ref",bank.rows[sample].retained))]+frame[start:])
    other = next((b for b in proof.banks if b.version != 4),None)
    if other:
        yield "foreign-retained-map",alter_table(model,64+128*sample+4*abi.IMAGE,other.rows[-1].retained)


def test_rdl4_public_reader_rejects_malformed_header_and_typed_rows(monkeypatch):
    for document in (sampled_document, lambda:single_sampled_document(sampled_only=True,material=0),
                     two_map_document, maximum_image_document, repeated_sampled_pass_document):
        model = standalone(document=document())
        for name,changed in rdl4_mutations(model):
            with pytest.raises(ValueError):
                nwp_retained.parse_ownership(changed)
            valid, diagnostics = wire.validate_package_bytes(encode_invalid(changed,monkeypatch))
            # The public reader may reject a malformed descriptor/root before
            # its retained pass; the direct owner above must reject it too.
            assert not valid and diagnostics, (name,diagnostics)


def test_sampled_only_bank_rejects_created_unowned_ordinary_root():
    from nw06_export import _root_signature
    model = standalone(document=single_sampled_document(sampled_only=True))
    ordinary = _root_signature(abi.producer_roots(0)[1],abi.V4_SURFACE,(),flags=1)
    changed = replace(model,root_signatures=[*model.root_signatures,ordinary],initialization=[
        op("init.create_root_signature",("root_signature_ref",ordinary.root_signature_id)),*model.initialization])
    with pytest.raises(ValueError,match="records left without ownership"):
        nwp_retained.parse_ownership(changed)


def test_rdl4_requires_init_graphics_and_preserves_version_specific_table_bounds():
    model = standalone(document=sampled_document())
    capability = replace(model.capability,required_init_instructions=tuple(
        name for name in model.capability.required_init_instructions if name != "init.execute_indirect"))
    with pytest.raises(ValueError,match="RDL4 retained"):
        nwp_retained.parse_ownership(replace(model,capability=capability))
    table = next(r for r in model.resources if r.name == "draw_table")
    assert nwp_retained.descriptor_shape(replace(table,size_bytes=10304))
    assert not nwp_retained.descriptor_shape(replace(table,size_bytes=10256))
    old = replace(table,pass_family=abi.V2_INIT)
    assert nwp_retained.descriptor_shape(replace(old,size_bytes=10256))
    assert not nwp_retained.descriptor_shape(replace(old,size_bytes=10304))


def test_rdl4_shader_replay_has_closed_roles():
    from raster_shader_verify import role_contract
    for role in nw06_retained.lower_program(sampled_document()).shaders:
        shader = role.generated
        role_contract(shader.entry_point,shader.target,shader.thread_group,shader.family)
    for entry,target,group,family in (
        ("RetainedStaticCS","cs_6_0",(64,1,1),abi.V4_INIT),
        ("RetainedSampledProducerPS","ps_6_0",(1,1,1),abi.V2_SURFACE),
        ("RetainedSampledProducerPS","ps_6_0",(1,1,1),abi.V4_INIT),
        ("RetainedImageWorkCS","cs_6_0",(64,1,1),abi.V4_OUTPUT),
        ("RetainedProducerCS","cs_6_0",(1,1,1),abi.V4_INIT),
        ("RasterImageCS","cs_6_0",(64,1,1),abi.V4_INIT),
    ):
        with pytest.raises(ValueError,match="unsupported entry"):
            role_contract(entry,target,group,family)
