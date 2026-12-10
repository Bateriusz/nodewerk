"""Actual retained source-to-program controls; no native pixel claims."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import nw03_compiler as compiler
import nw06_export as export
import nw06_retained as retained
import nw06_retained_layout as abi
import nw05_optimizer as optimizer


@pytest.fixture(scope="module")
def document():
    return compiler.load_graph(ROOT/"samples/debris-village-study/red-house-fragments.nwgraph")


def node(document,operator):
    return next(n for n in document.nodes.values() if n.operator_id==operator)


def test_actual_retained_bank_draw_and_clock_schedule(document):
    leaf=retained.lower_program(document)
    resources={r.resource_id:r for r in leaf.resources}
    assert (len(resources),len(leaf.roots),len(leaf.shaders))==(64,14,120)
    assert [resources[i].size_bytes for i in (10,11,12,13,14,15)]==[4496,131072,485376,91008,20224,40448]
    assert [resources[i].size_bytes for i in (100,101,102,103,104,105)]==[247680,30960,1048576,1048576,1398100,2796200]
    assert sum(o.opcode=="init.set_render_targets" for o in leaf.initialization)==1
    assert sum(o.opcode=="init.execute_indirect" for o in leaf.initialization)==19
    assert sum(o.opcode=="frame.set_render_targets" for o in leaf.frame_body)==13
    assert sum(o.opcode=="frame.execute_indirect" for o in leaf.frame_body)==16
    assert sum(o.opcode=="frame.set_timeline" for o in leaf.frame_body)==1
    assert leaf.frame_body[-1].opcode=="frame.dispatch"
    assert not any(o.opcode=="frame.present" for o in leaf.frame_body)
    table=next(p for p in leaf.parameters if p.type==abi.TABLE_TYPE)
    assert (table.name,table.phase,table.component_count)==("nw.buffer.init.10","initialization",1124)
    assert struct.unpack_from("<4I",table.value)==(abi.DRAW_MAGIC,1,35,10)
    # Producer roots have no frame clock, while all camera positions are the
    # identical generated code despite unique target/state-keyed VS IDs.
    assert all(b.name!="time" for r in leaf.roots if r.root_signature_id in range(10,14) for b in r.bindings)
    camera=[r for r in leaf.shaders if r.generated.entry_point=="RetainedCameraVS"]
    assert len(camera)==4 and len({r.shader_id for r in camera})==4
    assert len({r.generated.hlsl for r in camera})==1


def test_observation_pair_keeps_real_init_and_frame_consumer(document):
    normal=deepcopy(document)
    for key in ("nw06_output_width","nw06_output_height","nw07_output_width","nw07_output_height"):
        normal.settings[key]="512"
    diagnostic=deepcopy(normal);node(diagnostic,"nw.render.retained_passes").params["output_view"]=["retained_level0"]
    a,b=retained.lower_program(normal),retained.lower_program(diagnostic)
    assert (a.resources,a.parameters,a.roots,a.initialization,a.frame_body)==(b.resources,b.parameters,b.roots,b.initialization,b.frame_body)
    changed=[x.generated.entry_point for x,y in zip(a.shaders,b.shaders,strict=True) if x.generated.hlsl!=y.generated.hlsl]
    assert changed==["RetainedOutputCS"]
    assert "uint packed=Image[id.x+512u*id.y]" in next(r.generated.hlsl for r in b.shaders if r.generated.entry_point=="RetainedOutputCS")


@pytest.mark.parametrize("view",["receiver","retained_level0"])
def test_real_dxc_presented_output_uses_the_shared_raw_uav(document,tmp_path,view):
    dxc=shutil.which("dxc") or shutil.which("dxc.exe")
    if not dxc:
        pytest.skip("real DXC is required to inspect the emitted resource binding")
    selected=deepcopy(document)
    for key in ("nw06_output_width","nw06_output_height","nw07_output_width","nw07_output_height"):
        selected.settings[key]="512"
    node(selected,"nw.render.retained_passes").params["output_view"]=[view]
    leaf=retained.lower_program(selected)
    output=next(r for r in leaf.resources if r.resource_id==2)
    assert output.pass_family==compiler.PASS_FAMILY and output.usage=="uav" and output.size_bytes==512*512*16
    role=next(r.generated for r in leaf.shaders if r.generated.entry_point=="RetainedOutputCS")
    source=tmp_path/(view+".hlsl");blob=tmp_path/(view+".dxil")
    source.write_text(role.hlsl,encoding="utf-8")
    subprocess.run([dxc,"-T",role.target,"-E",role.entry_point,"-Ges","-WX","-O2","-Fo",str(blob),str(source)],
                   check=True,capture_output=True,text=True,timeout=60)
    dumped=subprocess.run([dxc,"-dumpbin",str(blob)],check=True,capture_output=True,text=True,timeout=60).stdout
    # Validate actual compiled metadata rather than just the HLSL spelling.
    # A typed uint UAV would disagree with the stock shared RAW descriptor.
    binding=next(line.split() for line in dumped.splitlines() if line.startswith("; Output") and "UAV" in line)
    assert binding[1:5]==["Output","UAV","byte","r/w"]
    assert "u0" in binding


def test_material_and_motion_edits_have_separate_shader_ownership(document):
    before=retained.lower_program(document)
    material=deepcopy(document);image=node(material,"nw.texture.render_once")
    palette=json.loads(image.params["materials"][0]);palette["rows"][0]["color0"]=[1,0,0];image.params["materials"]=[json.dumps(palette)]
    after=retained.lower_program(material)
    assert [a.shader_id for a,b in zip(before.shaders,after.shaders,strict=True) if a.generated.hlsl!=b.generated.hlsl]==[2001]
    moved=deepcopy(document);fragments=node(moved,"nw.mesh.fragments")
    recipe=json.loads(fragments.params["recipe"][0]);recipe["motion"]["gravity"][1]=-12;fragments.params["recipe"]=[json.dumps(recipe)]
    animated=retained.lower_program(moved)
    assert [a.generated.entry_point for a,b in zip(before.shaders,animated.shaders,strict=True) if a.generated.hlsl!=b.generated.hlsl]==["RetainedPoseCS"]
    assert before.parameters==after.parameters==animated.parameters


def two_producers(document):
    result=deepcopy(document);house=deepcopy(node(result,"nw.mesh.assembly"));house.node_id="aux_geometry"
    house.params["recipe"]=[json.dumps(dict(version=1,prototypes=[dict(id=7,kind="box",tessellation=[1,1,1],flags=0,srt=[2,2,2,0,0,0,0,0,0])],
        placements=[dict(prototype=7,material=7,steps=[])],transform=[1,1,1,0,0,0,0,0,0]))]
    image=deepcopy(node(result,"nw.texture.render_once"));image.node_id="aux_image";image.inputs["mesh"]=(house.node_id,"out")
    image.params["materials"]=[json.dumps(dict(version=1,rows=[dict(id=7,kind="flat",state="opaque",color0=[0,1,0],color1=[0,1,0],period=[1,1],modulation=0)]))]
    result.nodes[house.node_id]=house;result.nodes[image.node_id]=image
    node(result,"nw.render.retained_passes").inputs["texture_aux"]=(image.node_id,"out")
    return result


def test_synthetic_second_producer_owns_separate_target_mips_and_ranges(document):
    edited=two_producers(document);scene=retained.read(edited);leaf=retained.lower_program(edited)
    assert len(scene.producers)==2 and len(scene.producers[1].triangles)==12
    table=next(p for p in leaf.parameters if p.type==abi.TABLE_TYPE)
    assert struct.unpack_from("<4I",table.value)==(abi.DRAW_MAGIC,1,36,10)
    row=struct.unpack_from("<32I",table.value,16+19*128)
    assert row[abi.IMAGE_INDEX]==1 and row[abi.VERTEX]==116 and row[abi.INDEX]==117
    assert row[abi.TARGET_COLOR]==118 and row[abi.TARGET_DEPTH]==119
    assert row[abi.FIRST_INDEX]==0 and row[abi.INDEX_COUNT]==36
    assert sum(o.opcode=="init.set_render_targets" for o in leaf.initialization)==2
    assert len(leaf.roots)==18
    # Observing auxiliary0/1 is an authored selection of an owned retained
    # image, never an arbitrary buffer-ID output facility.
    node(edited,"nw.render.retained_passes").params["observed_image"]=["1"]
    observed=retained.lower_program(edited)
    assert any(o.opcode=="frame.set_descriptor_table" and [a.value for a in o.operands]==[2,"cbv_srv_uav",120] for o in observed.frame_body[-6:])


def test_ordinary_optimizer_and_compiler_preserve_selected_recipe_roles(document,tmp_path):
    optimized=optimizer.optimize_graph(document)
    materialized=optimized.materialize_document(apply_accepted_fusions=False)
    assert export.uses_nw06(optimized)
    assert retained.read(materialized)==retained.read(document)
    rows=export._compile_raster_shaders(materialized,(512,512),dxc_executable=None,optimization="O2",allow_unpinned_dxc=False,
                                         allow_test_payloads=True,working_directory=tmp_path)
    assert len(rows)==120
    assert {row["family"] for row in rows}==abi.FAMILIES
    assert {row["target"] for row in rows}=={"cs_6_0","vs_6_0","ps_6_0"}
