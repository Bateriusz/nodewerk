"""Ordinary source/lowering contracts for sampled retained INIT material banks."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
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


@pytest.mark.parametrize("bank", ["house", "house_aux"])
@pytest.mark.parametrize("case", ["collapse", "intermediate-overflow"])
def test_new_renderer_checks_ordered_binary32_geometry_in_each_bank(bank, case):
    document = graph()
    recipe = value(document,bank,"recipe")
    if case == "collapse":
        for prototype in recipe["prototypes"]:
            prototype["srt"] = [2**-16,2**-16,2**-16,0,0,0,0,0,0]
        recipe["transform"] = [2**-16,2**-16,2**-16,0,0,0,1,1,1]
    else:
        for placement in recipe["placements"]:
            placement["steps"] = ([{"op":"position_srt","mask":0,"srt":[4096,4096,4096,0,0,0,0,0,0]}]*12 +
                                  [{"op":"position_srt","mask":0,"srt":[1/4096,1/4096,1/4096,0,0,0,0,0,0]}]*12)
    set_value(document,bank,"recipe",recipe)
    with pytest.raises(ValueError,match="binary32"):
        retained.read(document)


def test_sampled_and_ordinary_bank_cannot_share_the_source_image():
    document=graph()
    document.nodes["retained"].version="3.0.0"
    document.nodes["retained"].inputs["material_texture"]=("pattern","out")
    old=value(document,"retained","materials")
    set_value(document,"retained","materials",{"version":2,"rows":[dict(id=old["rows"][0]["id"],kind="sampled",
        state="multiply2",texture_input="material_texture",sampling="uv0_clamp_aniso4_v1")]})
    with pytest.raises(ValueError,match="duplicate retained source ownership"):
        retained.read(document)


def test_new_sampled_init_preserves_the_existing_receiver_frame_program():
    document=graph()
    before=retained.lower_program(document)
    ordinary=deepcopy(document)
    ordinary.nodes["render"].version="2.0.0"
    ordinary.nodes["retained_aux"].version="2.0.0"
    ordinary.nodes["retained_aux"].inputs.pop("material_texture")
    ordinary.nodes.pop("pattern")
    materials=value(ordinary,"retained_aux","materials")
    materials["version"]=1
    materials["rows"][1]={**materials["rows"][0],"id":15704}
    set_value(ordinary,"retained_aux","materials",materials)
    after=retained.lower_program(ordinary)
    assert before.frame_body==after.frame_body
    frame_ids={row[abi.VS] for row in retained.read(document).draw_plan.rows if row[abi.PHASE]}
    frame_ids|={row[abi.PS] for row in retained.read(document).draw_plan.rows if row[abi.PHASE]}
    frame_ids|={602,603}
    assert {r.shader_id:r.generated.hlsl for r in before.shaders if r.shader_id in frame_ids} == {
        r.shader_id:r.generated.hlsl for r in after.shaders if r.shader_id in frame_ids}


def test_sampled_source_retains_the_existing_renderer_and_present_frequency_contract():
    document=graph()
    document.nodes["render"].frequency="initialization"
    assert compiler.validate_graph_document(document)==[]
    assert retained.lower_program(document).frame_body==retained.lower_program(graph()).frame_body
    document.nodes["present"].frequency="initialization"
    with pytest.raises(ValueError,match="ordinary Present1"):
        retained.read(document)
    assert compiler.validate_graph_document(document)


def test_real_dxc_sampled_clamp_is_bounded_and_guarded(tmp_path):
    dxc=shutil.which("dxc") or shutil.which("dxc.exe")
    if not dxc:
        pytest.skip("real DXC is required to inspect finite sampled clamp arithmetic")
    source=shaders.sampled_producer_pixel(64,32)
    def compile_ir(label,hlsl,target="cs_6_0",entry="ProbeCS"):
        path=tmp_path/(label+".hlsl");blob=tmp_path/(label+".dxil")
        path.write_text(hlsl,encoding="utf-8")
        subprocess.run([dxc,"-T",target,"-E",entry,"-Ges","-WX","-O2","-Fo",str(blob),str(path)],
                       check=True,capture_output=True,text=True,timeout=60)
        return subprocess.run([dxc,"-dumpbin",str(blob)],check=True,capture_output=True,text=True,timeout=60).stdout
    compiled=compile_ir("sampled-pixel",source,"ps_6_0","RetainedSampledProducerPS")
    body=compiled.split("define void @RetainedSampledProducerPS()",1)[1].split("\n}",1)[0]
    assert len(re.findall(r"@dx\.op\.unary\.f32\(i32 (85|86),",body))==4
    assert "2139095040" in body
    definitions=dict(re.findall(r"^\s*(%[\w.]+) = (.*)$",body,re.M))
    pending=re.findall(r"bitcast float (%[\w.]+) to i32",body)
    assert pending
    visited=set()
    while pending:
        value=pending.pop()
        if value in visited or value not in definitions:continue
        visited.add(value);instruction=definitions[value]
        assert not re.search(r"\b(fast|nnan|ninf)\b",instruction),instruction
        pending.extend(re.findall(r"%[\w.]+",instruction))
    prefix=source.split("float4 RetainedSampledProducerPS(",1)[0]
    def probe(label,expression,body=prefix):
        return compile_ir(label,body+"\nRWStructuredBuffer<float4> Result:register(u0);\n"+
            "[numthreads(1,1,1)]void ProbeCS(uint3 id:SV_DispatchThreadID){Result[id.x]="+expression+";}\n")
    def addresses(ir):
        return sorted(set(int(x) for x in re.findall(
            r"@dx\.op\.bufferLoad\.i32\(i32 68, %dx\.types\.Handle %\w+, i32 (\d+),",ir)))
    expected=addresses(probe("coarse","SampleLevel(float2(.75,.5),5u)"))
    assert expected==[2729]
    for label,derivatives in {
        "helper-pole":"float2(asfloat(0x7f800000u),0),float2(0,0)",
        "nan":"float2(asfloat(0x7fc00000u),0),float2(0,0)",
        "scale-overflow":"float2(asfloat(0x7e967699u),0),float2(0,0)",
        "dot-overflow":"float2(1e30,0),float2(0,0)",
        "det-overflow":"float2(2e18,2e18),float2(-2e18,2e18)",
    }.items():
        assert addresses(probe(label,"SampleStaticImage(float2(.75,.5),"+derivatives+")"))==expected
    assert addresses(probe("nan-v","SampleStaticImage(float2(.75,asfloat(0x7fc00000u)),float2(0,0),float2(0,0))"))==expected
    assert addresses(probe("nan-u","SampleStaticImage(float2(asfloat(0x7fc00000u),.5),float2(0,0),float2(0,0))"))==[2728]
    huge="SampleStaticImage(float2(1.2676506002282294e30,-1.2676506002282294e30),float2(0,0),float2(0,0))"
    assert addresses(probe("finite-large-clamp",huge))==[63]
    # A finite wrap substitution is a meaningful wrong-addressing control.
    assert addresses(probe("finite-large-wrong-wrap",huge,prefix.replace("saturate(uv)","frac(uv)")))!=[63]
    normal=addresses(probe("zero-derivatives","SampleStaticImage(float2(.75,.5),float2(0,0),float2(0,0))"))
    assert normal==addresses(probe("magnification","SampleLevel(float2(.75,.5),0u)")) and normal!=expected
