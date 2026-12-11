"""Ordinary source/lowering contracts for sampled retained INIT material banks."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_shaders as shaders


def graph(name="proposed-neutral"):
    return compiler.load_graph(ROOT / "fixtures/nw06/retained-sampled" / (name + ".nwgraph"))


def value(document, node, key):
    return json.loads(document.nodes[node].params[key][0])


def set_value(document, node, key, item):
    document.nodes[node].params[key] = [json.dumps(item, separators=(",", ":"))]


@pytest.mark.parametrize("name,sha,counts", [
    ("proposed-neutral", "418e6e58cb59454f9e35a36a1954b557997da1ccf883527daf3dc8071f50f0d4", (62,21,106,32732372)),
    ("proposed-source", "140bf777555625b6fe51119d689d50b82660e410a1c3dd1c299f63914d09fed5", (61,21,103,32741728)),
    ("proposed-source-edited", "b84502cd5de0d191f2665403d155a222e226474873e10688574144ac317faeb9", (61,21,103,32741728)),
])
def test_frozen_sampled_sources_lower_to_the_approved_owned_bank(name, sha, counts):
    path = ROOT / "fixtures/nw06/retained-sampled" / (name + ".nwgraph")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == sha
    document = graph(name)
    assert compiler.validate_graph_document(document) == []
    scene = retained.read(document)
    assert scene.version == 4 and scene.draw_plan.maps == (None, (64,64,1,15704))
    leaf = retained.lower_program(document)
    assert (len(leaf.resources), len(leaf.roots), len(leaf.shaders), sum(r.size_bytes for r in leaf.resources)) == counts
    table = next(p for p in leaf.parameters if p.type == abi.V4_TABLE_TYPE)
    assert struct.unpack_from("<16I", table.value) == (abi.V4_DRAW_MAGIC,4,len(scene.draw_plan.rows),10,2,2,0,0,0,0,64,64,1,15704,0,0)
    assert table.component_count * 4 == 64 + 128 * len(scene.draw_plan.rows)
    source_rows = [r for r in scene.draw_plan.rows if not r[abi.PHASE] and r[abi.MATERIAL] == 15704]
    assert len(source_rows) == 1
    assert all((r[abi.STATE],r[abi.SOURCE_PASS],r[abi.ROOT],r[abi.IMAGE]) == (0x107,8,73,216) for r in source_rows)
    assert all(r[abi.SOURCE_PASS] == 0 for r in scene.draw_plan.rows if r[abi.PHASE])


@pytest.mark.parametrize("change", [
    "old-renderer", "old-map", "old-assembly", "old-fragments", "missing-map", "foreign-map-output",
    "missing-aux-peer", "foreign-binding", "duplicate-map", "unused-material", "unsampled-renderer4",
    "sampled-after-darken", "range-before-opaque", "dead-source", "map-input", "wrong-mips",
])
def test_sampled_source_rejects_wrong_versions_ownership_and_material_contract(change):
    document = graph()
    if change == "old-renderer": document.nodes["render"].version = "2.0.0"
    elif change == "old-map": document.nodes["pattern"].version = "1.0.0"
    elif change == "old-assembly": document.nodes["house_aux"].version = "1.0.0"
    elif change == "old-fragments": document.nodes["fragments_aux"].version = "1.0.0"
    elif change == "missing-map": document.nodes["retained_aux"].inputs.pop("material_texture")
    elif change == "foreign-map-output": document.nodes["retained_aux"].inputs["material_texture"] = ("pattern", "image")
    elif change == "missing-aux-peer": document.nodes["render"].inputs.pop("mesh_aux")
    elif change == "foreign-binding":
        raw = value(document,"retained_aux","materials");raw["rows"][1]["texture_input"]="texture_aux";set_value(document,"retained_aux","materials",raw)
    elif change == "duplicate-map":
        raw = value(document,"retained_aux","materials");raw["rows"].insert(2,{**raw["rows"][1],"id":9});set_value(document,"retained_aux","materials",raw)
    elif change == "unused-material":
        raw = value(document,"retained_aux","materials");raw["rows"][1]["id"]=9;set_value(document,"retained_aux","materials",raw)
    elif change == "unsampled-renderer4":
        document.nodes["retained_aux"].version="2.0.0";document.nodes["retained_aux"].inputs.pop("material_texture");document.nodes.pop("pattern")
        raw=value(document,"retained_aux","materials");raw["version"]=1;raw["rows"][1]={**raw["rows"][0],"id":15704};set_value(document,"retained_aux","materials",raw)
    elif change == "sampled-after-darken":
        raw=value(document,"retained_aux","materials");raw["rows"][1:]=reversed(raw["rows"][1:]);set_value(document,"retained_aux","materials",raw)
    elif change == "range-before-opaque":
        raw=value(document,"house_aux","recipe");raw["range_order"]=[[15704,8],[1,0],[2,8]];set_value(document,"house_aux","recipe",raw)
    elif change == "dead-source":
        extra=deepcopy(document.nodes["pattern"]);extra.node_id="dead";document.nodes["dead"]=extra
    elif change == "map-input": document.nodes["pattern"].inputs["extra"]=("house","out")
    elif change == "wrong-mips": document.nodes["retained_aux"].params["mips"]=["packed8"]
    assert compiler.validate_graph_document(document)
    with pytest.raises(ValueError):
        retained.read(document)


def test_sampled_init_keeps_destination_and_binds_each_draw_after_source15():
    leaf=retained.lower_program(graph())
    init=leaf.initialization
    roots={r.root_signature_id:r for r in leaf.roots}
    assert [(b.name,b.slot,b.usage) for b in roots[73].bindings] == [("sampled_image",1,"srv")]
    assert sum(o.opcode == "init.set_render_targets" for o in init) == 2
    assert sum(o.opcode == "init.execute_indirect" for o in init) == 4
    dispatches=[o.operands[-1].value for o in init if o.opcode == "init.dispatch"]
    assert dispatches.index(828) < dispatches.index(835) < dispatches.index(116) < dispatches.index(117)
    start=next(i for i,o in enumerate(init) if o.opcode=="init.set_render_targets" and o.operands[0].value==118)
    end=next(i for i,o in enumerate(init[start:],start) if o.opcode=="init.dispatch")
    bank=init[start:end]
    assert [o.operands[0].value for o in bank if o.opcode=="init.set_graphics_root_signature"] == [19,73,19]
    assert sum(o.opcode=="init.set_render_targets" for o in bank)==1
    assert any(o.opcode=="init.set_graphics_descriptor_table" and [x.value for x in o.operands]==[0,"cbv_srv_uav",216] for o in bank)


def test_source_image_edit_changes_only_its_gpu_generation_roles():
    a=retained.lower_program(graph("proposed-source"))
    b=retained.lower_program(graph("proposed-source-edited"))
    assert (a.resources,a.parameters,a.roots,a.initialization,a.frame_body)==(b.resources,b.parameters,b.roots,b.initialization,b.frame_body)
    changed=[x.generated.entry_point for x,y in zip(a.shaders,b.shaders,strict=True) if x.generated.hlsl!=y.generated.hlsl]
    assert changed==["RetainedImageWorkCS"]
    assert all("material_texture" not in r.generated.hlsl for r in a.shaders)


def test_new_init_geometry_has_shared_precise_cylinder_basis_and_clamp_sampler():
    leaf=retained.lower_program(graph())
    sources=[r.generated for r in leaf.shaders]
    geometry=[s for s in sources if s.entry_point=="RetainedProducerCS"]
    assert len(geometry)==2
    assert all("Cylinder8Trig" in s.hlsl and "StaticTransform" in s.hlsl and "precise float3 offset" in s.hlsl for s in geometry)
    sampled=next(s.hlsl for s in sources if s.entry_point=="RetainedSampledProducerPS")
    assert "p=saturate(uv)*float2(size)-.5" in sampled
    assert "p=frac(uv)" not in sampled and "&mask" not in sampled
    assert "ddx_fine(i.uv),dy=ddy_fine(i.uv)" in sampled
    assert "SamplerFallback" in sampled and "precise float ratio=a/rho" in sampled
    # This use of the shared finite kernel never alters its wrap generator.
    old=shaders.static_post_pixel(64,64)
    assert "p=frac(uv)*float2(size)-.5" in old and "p=saturate(uv)" not in old
