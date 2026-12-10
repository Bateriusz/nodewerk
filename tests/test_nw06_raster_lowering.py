"""Closed Bunt program and authoring dependency controls, without GPU claims."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import nw03_compiler as compiler
import nw06_export as export
import nw06_raster as raster
import nw05_optimizer as optimizer
import nw05_export as ordinary_export
import nwp_package as nwp


@pytest.fixture(scope="module")
def document():return compiler.load_graph(ROOT/"samples/candytron-opening/bunt.nwgraph")


def test_closed_leaf_geometry_images_and_exact_stage_clock(document):
    leaf=raster.lower_program(document)
    resources={r.resource_id:r for r in leaf.resources}
    assert (leaf.clock_id,leaf.output_id,leaf.duration)==(1,2,174542)
    assert [(resources[i].name,resources[i].size_bytes) for i in (10,11,12,13,14,15,16)]==[
        ("position0",18*12),("position1",66*12),("position2",258*12),
        ("vertices",258*32),("indices",256*6*4),("instance",80),("args",20)]
    assert [(resources[i].name,resources[i].size_bytes) for i in (17,18)]==[("image0",87381*4),("image1",87381*4)]
    assert resources[20].format=="DXGI_FORMAT_R8G8B8A8_UNORM" and resources[21].format=="DXGI_FORMAT_D32_FLOAT"
    assert resources[1].size_bytes==64 and resources[1].pass_family==resources[2].pass_family==compiler.PASS_FAMILY
    assert not any(op.opcode in {"init.upload_resource","init.set_root_constants"} for op in leaf.initialization)
    assert [(p.parameter_id,p.name,p.value) for p in leaf.parameters[:1]]==[(1,"time",bytes(4))]
    assert not any(p.name.startswith(("nw06.params.","nw.buffer.init.")) for p in leaf.parameters)
    roots={r.root_signature_id:r for r in leaf.roots}
    for role in leaf.shaders:
        root=roots[role.root_signature_id]
        assert root.family==role.generated.family
        if root.family=="compute.nw06.raster_init":assert all(b.usage=="uav" for b in root.bindings)
    clocks=[op for op in leaf.frame_body if op.opcode.endswith("root_constants")]
    assert [tuple(a.value for a in op.operands) for op in clocks]==[(0,1,1),(0,1,1)]


def test_ordered_passes_bind_and_clear_once_before_output(document):
    leaf=raster.lower_program(document,(64,48));frame=list(leaf.frame_body)
    creates=[op for op in leaf.initialization if op.opcode=="init.create_graphics_pipeline_state"]
    assert [op.operands[-1].value for op in creates]==[0x0c,0x0d]
    assert [op.opcode for op in frame[:4]]==["frame.set_timeline","frame.set_render_targets","frame.set_viewport_scissor","frame.set_indexed_mesh"]
    assert tuple(x.value for x in frame[2].operands)==(0,0,64,48)
    assert sum(op.opcode=="frame.set_render_targets" for op in frame)==1
    assert sum(op.opcode=="frame.execute_indirect" for op in frame)==2
    assert frame[-1].opcode=="frame.dispatch" and [a.value for a in frame[-1].operands[:3]]==[8,6,1]
    assert not any(op.opcode=="frame.present" for op in frame)
    assert leaf.shaders[-1].generated.entry_point=="RasterOutputCS"
    assert "nwSLApply" in leaf.shaders[-1].generated.hlsl
    assert leaf.shaders[-1].generated.hlsl.count("float3 factor=float3(nwSLTrack0(t))/255.0;")==1


def test_every_init_dispatch_rebinds_its_dense_tables(document):
    leaf=raster.lower_program(document);roots={r.root_signature_id:r for r in leaf.roots}
    roles={r.shader_id:r for r in leaf.shaders};active=None;tables=[];dispatches=[]
    for op in leaf.initialization:
        values=[a.value for a in op.operands]
        if op.opcode=="init.set_root_signature":
            assert active is None
            active=values[0];tables=[]
        elif op.opcode=="init.set_descriptor_table":tables.append(values[0])
        elif op.opcode=="init.dispatch":
            assert active==roles[values[-1]].root_signature_id
            assert tables==list(range(len(roots[active].bindings)))
            dispatches.append(tuple(values[:3]));active=None
    assert len(dispatches)==23 and active is None
    assert dispatches[:6]==[(1,1,1),(2,1,1),(5,1,1),(24,1,1),(1,1,1),(1024,1,1)]
    assert dispatches[6:14]==[(256,1,1),(64,1,1),(16,1,1),(4,1,1),(1,1,1),(1,1,1),(1,1,1),(1,1,1)]


def test_edit_changes_only_reached_generation_roles_and_roundtrips(document):
    before=raster.lower_program(document)
    edited=deepcopy(document)
    raw=json.loads(edited.nodes["glow"].params["recipe"][0]);raw["layers"][0]["center"][0]=.625
    edited.nodes["glow"].params["recipe"]=[json.dumps(raw)]
    text=compiler.emit_semantic_graph_text(edited);reopened,issues=compiler.parse_graph_text(text)
    assert not issues
    after=raster.lower_program(reopened)
    changed=[a.shader_id for a,b in zip(before.shaders,after.shaders,strict=True) if a.generated.hlsl!=b.generated.hlsl]
    assert changed==[6]
    edited.nodes["box"].params["scale"][0]="-.875"
    after_mesh=raster.lower_program(edited)
    assert [a.shader_id for a,b in zip(after.shaders,after_mesh.shaders,strict=True) if a.generated.hlsl!=b.generated.hlsl]==[1]
    raw["layers"].reverse();edited.nodes["glow"].params["recipe"]=[json.dumps(raw)]
    assert raster.lower_program(edited).shaders[5].generated.hlsl!=after.shaders[5].generated.hlsl


def test_one_pass_zero_uv_and_rectangular_mips_are_supported(document):
    edited=deepcopy(document)
    for name in ("text_material","digits_gpu","digits"):del edited.nodes[name]
    edited.nodes["render"].inputs["material"]=("glow_material","out")
    edited.nodes["smooth"].params["iterations"]=["0"]
    edited.nodes["glow_material"].params["uv_scale"]=["0","0","0"]
    raw=json.loads(edited.nodes["glow"].params["recipe"][0]);raw.update(width=2,height=4)
    edited.nodes["glow"].params["recipe"]=[json.dumps(raw)]
    leaf=raster.lower_program(edited)
    assert raster.mip_layout(raster.read(edited).textures[0])==((0,2,4),(8,1,2),(10,1,1))
    assert {r.resource_id for r in leaf.resources}.isdisjoint({11,12,18})
    graphics=next(r for r in leaf.roots if r.family=="graphics.nw06.raster_surface")
    assert [(b.name,b.slot,b.root_parameter) for b in graphics.bindings]==[("time",0,0),("image0",0,1),("instance",2,2)]
    ps=next(r.generated.hlsl for r in leaf.shaders if r.generated.target=="ps_6_0")
    assert ps.index("ddx(safeUV)")<ps.index("if(!valid)return")
    assert "rho2>1.0" in ps and "wrapped=uv-floor(uv)" in ps


def test_compiler_role_inventory_is_selected_from_actual_source(document,tmp_path):
    rows=export._compile_raster_shaders(document,(64,48),dxc_executable=None,optimization="O2",
        allow_unpinned_dxc=False,allow_test_payloads=True,working_directory=tmp_path)
    assert len(rows)==28
    assert {r["target"] for r in rows}=={"cs_6_0","vs_6_0","ps_6_0"}
    assert rows[23]["blob"]==rows[25]["blob"]
    assert rows[23]["hlsl_sha256"]==rows[25]["hlsl_sha256"]
    assert rows[24]["hlsl_sha256"]!=rows[26]["hlsl_sha256"]
    assert all(r["measured_dxc_version"]=="test" for r in rows)


def test_optimizer_materialization_preserves_integer_and_nested_source(document):
    optimized=optimizer.optimize_graph(document)
    materialized=optimized.materialize_document(apply_accepted_fusions=False)
    assert materialized.nodes["box"].params["tessellation"]==["1","2","2"]
    for node,name in (("glow","recipe"),("digits","recipe"),("scene","transforms"),("render","screen_layers")):
        assert materialized.nodes[node].params[name]==document.nodes[node].params[name]
    assert raster.read(materialized)==raster.read(document)
    assert [r.generated.hlsl_sha256 for r in raster.lower_program(materialized).shaders]==[
        r.generated.hlsl_sha256 for r in raster.lower_program(document).shaders]


def test_actual_raster_ordinary_export_retains_exact_runtime_features(tmp_path):
    from test_nw06_export import _export_graph
    result=_export_graph(tmp_path,ROOT/"samples/candytron-opening/bunt.nwgraph","bunt")
    artifact=result.artifacts[nwp.COMMON_PROFILE_ID]
    assert artifact.manifest["retained"]["runtime_implementations"]==[
        "player.display-r8g8b8a8","player.nw06.gpu-initialization",
        "player.nw06.indexed-instanced-indirect","player.package-core"]
    assert ordinary_export._specialized_implementation_mask(artifact.manifest)==24
    assert {s.target for s in artifact.package.shaders}=={"cs_6_0","vs_6_0","ps_6_0"}
    assert len(artifact.package.shaders)==28
    assert sum(op.opcode=="frame.present" for op in artifact.package.frame)==1
    assert sum(op.opcode=="init.create_graphics_pipeline_state" for op in artifact.package.initialization)==2
    assert artifact.package.flags==0  # Explicit test PE/DXIL; no release claim.
    player=next(Path(result.output_directory).glob("*.player.cpp")).read_text()
    assert "CheckedTicksFromNanoseconds" in player and "48000u, &tick" in player and "174542ULL" in player
    assert artifact.manifest["timeline"]["frame_step_numerator"]==800
    assert artifact.manifest["timeline"]["frame_step_denominator"]==1


def test_public_package_cli_uses_same_raster_backend_and_preserves_prior_artifact(tmp_path,document,capsys):
    import nodewerkc
    source=tmp_path/"small.nwgraph";small=deepcopy(document)
    small.settings.update(nw06_output_width="64",nw06_output_height="48")
    source.write_text(compiler.emit_semantic_graph_text(small))
    package=tmp_path/"small.nwp";report=tmp_path/"report.json"
    assert nodewerkc.main(["compile-package",str(source),str(package),"--report",str(report),"--allow-test-payloads"])==0
    capsys.readouterr();original=package.read_bytes();model=nwp.decode_package(original,allow_dev=True)
    assert len(model.shaders)==28 and model.flags==0
    assert {r.size_bytes for r in model.resources if r.name=="output"}=={64*48*16}
    assert json.loads(report.read_bytes())["fixture"]["name"]=="nw06_raster_passes"
    assert nodewerkc.main(["compile-package",str(source),str(package),"--allow-test-payloads","--byte-ceiling","1"])==1
    capsys.readouterr();assert package.read_bytes()==original
    with pytest.raises(compiler.CompilerError,match="no shader or identity overrides"):
        compiler.compile_package(source,package,document=small,allow_test_payloads=True,generated_shaders_override=[])
    assert package.read_bytes()==original


@pytest.mark.parametrize("settings,extent",[
    ({},(1920,1080)),
    ({"nw06_output_width":None,"nw06_output_height":None},(256,256)),
    ({"nw07_output_width":"384"},(384,1080)),
])
def test_raster_effective_extent_agrees_in_ordinary_cli_and_linked_admission(tmp_path,document,capsys,settings,extent):
    import nodewerkc
    import nw20_composition as composition
    from test_nw06_export import _export_graph
    changed=deepcopy(document)
    for key,value in settings.items():
        if value is None:changed.settings.pop(key)
        else:changed.settings[key]=value
    source=tmp_path/"extent.nwgraph";source.write_text(compiler.emit_semantic_graph_text(changed),encoding="utf-8")
    scene=raster.read(changed);assert (scene.width,scene.height)==extent
    standalone=_export_graph(tmp_path,source,"ordinary").artifacts[nwp.COMMON_PROFILE_ID].package
    package=tmp_path/"package.nwp"
    assert nodewerkc.main(["compile-package",str(source),str(package),"--allow-test-payloads"])==0
    capsys.readouterr();cli=nwp.decode_package(package.read_bytes(),allow_dev=True)
    for model in (standalone,cli):
        color=next(r for r in model.resources if r.name=="color")
        output=next(r for r in model.resources if r.name=="output")
        assert (color.width,color.height)==extent and output.size_bytes==16*extent[0]*extent[1]
    # The current ordinary composition canvas is FHD. A differently sized leaf
    # must reject there, rather than silently acquire FHD in the linked path.
    peer=lambda *_:source.read_bytes()
    assert composition._linked_graph(peer,"extent.nwgraph",*extent)[2]==scene.duration
    if extent!=(1920,1080):
        with pytest.raises(ValueError,match="authored canvas"):
            composition._linked_graph(peer,"extent.nwgraph",1920,1080)
