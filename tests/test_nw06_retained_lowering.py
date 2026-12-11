"""Actual retained source-to-program controls; no native pixel claims."""
from copy import deepcopy
import json
from pathlib import Path
import re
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
import nw06_retained_shaders as shaders
import nw05_optimizer as optimizer


@pytest.fixture(scope="module")
def document():
    return compiler.load_graph(ROOT/"fixtures/nw06/retained-clothing/full-red-v1.nwgraph")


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


def clothing_graph(name="dual-receiver-fhd"):
    return compiler.load_graph(ROOT/"fixtures/nw06/retained-clothing"/(name+".nwgraph"))


def emitted_array(source,name,*,floating=False):
    """Read literal compiler output independently of its source-side tables."""
    import re
    declaration=next(line for line in source.splitlines() if re.search(r"\b"+name+r"\[\d+\]=",line))
    data=declaration.split("={",1)[1].rsplit("};",1)[0]
    if floating:
        return [struct.unpack("<f",struct.pack("<I",int(x,16)))[0]
                for x in re.findall(r"0x([0-9a-f]{8})u",data)]
    return [int(x) for x in re.findall(r"(?<!\w)(\d+)u",data)]


def test_v2_receiver_shader_keeps_topology_adjacency_and_rng_in_its_own_bank():
    graph=clothing_graph();scene=retained.read(graph)
    source=shaders.receiver(scene)
    assert emitted_array(source,"FragmentFace")==[0,292,1,233]
    assert emitted_array(source,"ReceiverFirst")==[0,1]
    assert emitted_array(source,"NormalStart")==list(range(9))
    assert emitted_array(source,"NormalFace")==[0]*4+[1]*4
    assert "uint local_face=fid-ReceiverFirst[receiver];" in source
    assert "j<local_face*7u+3u" in source
    assert "uint ii=fid*36u" in source and "uint first=fid*24u" in source
    # Source identifiers are private to each receiver and do not select a
    # neighbour's primitive/UV lattice when equal identifiers are reused.
    raw=json.loads(graph.nodes["fragments_aux"].params["recipe"][0])
    raw["branches"][0]["primitive"]["id"]=10286
    raw["branches"][0]["id"]=10352
    graph.nodes["fragments_aux"].params["recipe"]=[json.dumps(raw)]
    assert shaders.receiver(retained.read(graph))==source
    # The actual clothing position-derived UV precedes its half-turn/Z-6.
    selected=source.split("if(branch==1u){",1)[1].split("return d;",1)[0]
    assert selected.index("d.uv[j]=") < selected.index("d.p[j]=mul(")
    assert "0xc0c00000u" in selected  # -6 in its own post-UV translation.
    leaf=retained.lower_program(graph)
    assert next(role.generated.hlsl for role in leaf.shaders
                if role.generated.entry_point=="RetainedReceiverCS")==source


def test_v2_pose_emits_independent_signed_clocks_and_owned_placements():
    scene=retained.read(clothing_graph())
    pose=shaders.pose(scene)
    clocks=emitted_array(pose,"Clock",floating=True)
    assert clocks==[3.125,struct.unpack("<f",struct.pack("<I",0x3f333333))[0],.5,
                   4,struct.unpack("<f",struct.pack("<I",0x3f333333))[0],-.375]
    def f32(value):return struct.unpack("<f",struct.pack("<f",value))[0]
    observed=[]
    for tick in (0,634587,705096):
        u=f32(f32(tick)/f32(705097))
        observed.append(tuple(f32(f32(clocks[i]*f32(clocks[i+1]*u))+clocks[i+2])
                              for i in (0,3)))
    assert observed==[(.5,-.375),(2.4687490463256836,2.144998788833618),
                     (2.6874969005584717,2.4249958992004395)]
    assert "Clock[receiver].x*(Clock[receiver].y*u)+Clock[receiver].z" in pose
    assert "max(0.0,time-asfloat(Attributes[a+3u]))" in pose
    assert "fragment<1u?0u:1u" in pose
    camera=shaders.camera_vertex(scene)
    shadow=shaders.shadow_vertex(scene,1,0)
    for source in (camera,shadow):
        assert emitted_array(source,"PlacementTranslation",floating=True)==[8,8,-30,-28,24,15]
        assert "ReceiverIndex(input.vertex/24u)" in source
    wrong=retained.read(clothing_graph("wrong-clothing-clock-fhd"))
    assert emitted_array(shaders.pose(wrong),"Clock",floating=True)==clocks[:3]*2
    assert shaders.receiver(wrong)==shaders.receiver(scene)
    assert shaders.camera_vertex(wrong)==camera
    assert shaders.shadow_vertex(wrong,1,0)==shadow


def test_v2_material_and_light_sources_keep_receiver_local_meaning():
    graph=clothing_graph();scene=retained.read(graph)
    ambients=[shaders.ambient_pixel(scene,i) for i in range(2)]
    point=[shaders.light_pixel(scene,1,i) for i in range(2)]
    assert ambients[0]!=ambients[1] and point[0]!=point[1]
    # Point attenuation uses light minus this receiver's outer translation.
    # Directional illumination is independent of this placement.
    assert "0xc1980000u,0x00000000u,0xc0f00000u" in point[0]  # (-19,0,-7.5)
    assert "0x41880000u,0xc1800000u,0xc2520000u" in point[1]  # (17,-16,-52.5)
    assert shaders.light_pixel(scene,0,0)==shaders.light_pixel(scene,0,1)
    raw=json.loads(graph.nodes["fragments_aux"].params["recipe"][0])
    raw["motion"]["translation"][0]-=1
    graph.nodes["fragments_aux"].params["recipe"]=[json.dumps(raw)]
    changed=retained.read(graph)
    assert shaders.light_pixel(changed,1,0)==point[0]
    assert shaders.light_pixel(changed,1,1)!=point[1]
    assert [shaders.ambient_pixel(changed,i) for i in range(2)]==ambients
    assert shaders.receiver(changed)==shaders.receiver(scene)
    assert shaders.pose(changed)==shaders.pose(scene)


def test_v1_receiver_shader_bytes_remain_frozen(document):
    from hashlib import sha256
    scene=retained.read(document)
    sources=[shaders.receiver(scene),shaders.pose(scene),shaders.camera_vertex(scene),shaders.ambient_pixel(scene)]
    sources.extend(shaders.light_pixel(scene,i) for i in range(2))
    sources.extend(shaders.shadow_vertex(scene,i,j) for i in range(2) for j in range(6))
    # Captured from the published d6876478 implementation before v2 generation.
    assert sha256("".join(sources).encode()).hexdigest()=="e1473601cb9974ac3f93c71f7de54b10f31116b611b273b1b20e4cbf948af775"


def test_v2_lowering_owns_correction_before_mips_and_repeated_material_ranges():
    graph=clothing_graph();leaf=retained.lower_program(graph)
    packs=[r for r in leaf.shaders if r.generated.entry_point=="RetainedPackCS"]
    assert len(packs)==2 and packs[0].generated.hlsl==shaders.pack()
    lut=emitted_array(packs[1].generated.hlsl,"CorrectedRgb15")
    assert lut[128]==16742 and ((sum(lut[x] for x in (0,0,0,255))+2)>>2)>>7==64
    assert "Store15(i,expanded);Image[i]=Pack(expanded>>7u)" in packs[1].generated.hlsl
    raw=json.loads(graph.nodes["house_aux"].params["recipe"][0])
    extra=deepcopy(raw["placements"][0]);extra["source_pass"]=0;raw["placements"].append(extra)
    graph.nodes["house_aux"].params["recipe"]=[json.dumps(raw)]
    changed=retained.lower_program(graph)
    palette_shaders=[r.generated.hlsl for r in changed.shaders if r.generated.entry_point=="RetainedProducerPS"]
    assert len(palette_shaders)==3 and palette_shaders[1]==palette_shaders[2]
    # Changing one source curve must not substitute a sibling's pack or
    # leave the original corrected PackCS in the emitted program.
    graph.nodes["retained_aux"].params["rgb_curve"]=[json.dumps(dict(mode="identity",version=1))]
    identity=retained.lower_program(graph)
    edits=[a.generated.entry_point for a,b in zip(changed.shaders,identity.shaders,strict=True)
           if a.generated.hlsl!=b.generated.hlsl]
    assert edits==["RetainedPackCS"]
    assert changed.initialization==identity.initialization and changed.frame_body==identity.frame_body


def test_v2_ordinary_export_rejects_stale_curve_material_motion_and_geometry_roles(tmp_path):
    # Explicit DEV DXIL containers exercise the ordinary source/role handoff.
    # Native compilation and independent replay of real DXIL remain separate.
    graph=clothing_graph()
    optimized=optimizer.optimize_graph(graph)
    document=optimized.materialize_document(apply_accepted_fusions=False)
    rows=export._compile_raster_shaders(document,(1920,1080),dxc_executable=None,optimization="O2",
        allow_unpinned_dxc=False,allow_test_payloads=True,working_directory=tmp_path)
    model=retained.build_package(document,rows,(1920,1080),semantic_digest=optimized.ir_sha256(),allow_test_payloads=True)
    assert len(model.shaders)==92 and {row["family"] for row in rows}==abi.V2_FAMILIES
    assert not model.flags

    # The independent replay grammar admits exactly the retained stage/family
    # combinations; a suffix does not promote an unrelated shader family.
    sys.path.insert(0,str(ROOT/"tools/ci"))
    from raster_shader_verify import role_contract
    for row in rows:
        assert role_contract(row["entry_point"],row["target"],row["thread_group"],row["family"])==row["entry_point"].encode("ascii")
    for family in ("compute.nw06.raster_init.v2","compute.math_noise.v2","compute.nw06.retained_init.v3"):
        with pytest.raises(ValueError,match="unsupported entry"):
            role_contract("RetainedPackCS","cs_6_0",(64,1,1),family)

    originals=retained.lower_program(document)
    controls=[]
    identity=deepcopy(document)
    identity.nodes["retained_aux"].params["rgb_curve"]=[json.dumps(dict(mode="identity",version=1))]
    controls.append(identity)
    for parameter,editor in (
        ("receiver_materials",lambda raw:raw["rows"][1].update(ambient=raw["rows"][0]["ambient"])),
    ):
        changed=deepcopy(document)
        raw=json.loads(changed.nodes["render"].params[parameter][0]);editor(raw)
        changed.nodes["render"].params[parameter]=[json.dumps(raw)]
        controls.append(changed)
    for field,value in (("time_scale",3.125),("time_offset",.5)):
        changed=deepcopy(document)
        raw=json.loads(changed.nodes["fragments_aux"].params["recipe"][0])
        raw["motion"][field]=value
        changed.nodes["fragments_aux"].params["recipe"]=[json.dumps(raw)]
        controls.append(changed)
    moved=deepcopy(document)
    raw=json.loads(moved.nodes["fragments_aux"].params["recipe"][0])
    branch=raw["branches"][0]
    branch["steps"].append(dict(op="position_srt",mask=0,srt=branch["post_transform"]))
    branch["post_transform"]=[1,1,1,0,0,0,0,0,0]
    moved.nodes["fragments_aux"].params["recipe"]=[json.dumps(raw)]
    controls.append(moved)
    for changed in controls:
        lowered=retained.lower_program(changed)
        assert (lowered.parameters,lowered.initialization,lowered.frame_body)==(
            originals.parameters,originals.initialization,originals.frame_body)
        with pytest.raises(ValueError,match="compiled role does not match the saved graph"):
            retained.build_package(changed,rows,(1920,1080),semantic_digest=optimized.ir_sha256(),allow_test_payloads=True)


@pytest.mark.parametrize("name,vertices,image_bytes,work_bytes,stages,total", [
    ("neutral-static-lit",72,87380,131072,9,14338324),
    ("bwsquare-static-source",216,5592404,8388608,13,37322068),
])
def test_static_lowering_has_only_gpu_init_and_the_owned_frame_bank(name, vertices, image_bytes, work_bytes, stages, total):
    document=compiler.load_graph(ROOT/"fixtures/graphs/channels15"/(name+".nwgraph"))
    leaf=retained.lower_program(document)
    resources={r.resource_id:r for r in leaf.resources}
    assert len(resources)==40 and len(leaf.roots)==10 and sum(r.size_bytes for r in resources.values())==total
    assert [resources[i].size_bytes for i in (10,12,13,14,15,16)]==[2080,vertices*32,vertices*4,image_bytes,work_bytes,work_bytes]
    table=next(p for p in leaf.parameters if p.type==abi.V3_TABLE_TYPE)
    assert struct.unpack_from("<4I",table.value)==(abi.V3_DRAW_MAGIC,3,16,10)
    assert sum(o.opcode=="init.dispatch" for o in leaf.initialization)==18+stages
    assert not any(o.opcode.startswith("init.set_graphics") or o.opcode=="init.execute_indirect" for o in leaf.initialization)
    assert sum(o.opcode=="frame.execute_indirect" for o in leaf.frame_body)==16
    assert sum(o.opcode=="frame.dispatch" for o in leaf.frame_body)==1
    assert [i.operands[0].value for i in leaf.initialization if i.opcode=="init.upload_resource"]==[10]
    images=[r for r in leaf.shaders if r.generated.entry_point.startswith("RetainedImage")]
    assert len(images)==stages
    image_root=next(r for r in leaf.roots if r.root_signature_id==abi.V3_IMAGE_ROOT)
    assert [(b.name,b.usage,b.slot) for b in image_root.bindings]==[
        ("image_work_a","uav",6),("image_work_b","uav",7),("image","uav",8)]
    for r in leaf.shaders:
        text=r.generated.hlsl
        if r.generated.entry_point in ("RetainedCameraVS","RetainedShadowVS"):
            assert "Poses" not in text and "Pose(" not in text and "input.position" in text
        if r.generated.entry_point=="RetainedArgsCS": assert "uint row=8u+" in text
    post=next(r.generated.hlsl for r in leaf.shaders if r.generated.entry_point=="RetainedPostPS")
    assert "ddx_fine(i.uv)" in post and "ddy_fine(i.uv)" in post and "abs(determinant)/a" in post
    assert "max(b,a/4.0)" in post and "ceil(ratio),1.0,4.0" in post


def test_static_color_edit_rebuilds_init_without_changing_geometry_or_frame():
    folder=ROOT/"fixtures/graphs/channels15"
    original=retained.lower_program(compiler.load_graph(folder/"neutral-static-lit.nwgraph"))
    edited=retained.lower_program(compiler.load_graph(folder/"neutral-static-lit-edited.nwgraph"))
    assert (original.resources,original.parameters,original.roots,original.initialization,original.frame_body)==(
        edited.resources,edited.parameters,edited.roots,edited.initialization,edited.frame_body)
    changed=[a.generated.entry_point for a,b in zip(original.shaders,edited.shaders,strict=True) if a.generated.hlsl!=b.generated.hlsl]
    assert changed==["RetainedImageWorkCS"]
    sys.path.insert(0,str(ROOT/"tools/ci"))
    from raster_shader_verify import role_contract
    for role in original.shaders:
        s=role.generated
        role_contract(s.entry_point,s.target,s.thread_group,s.family)
    with pytest.raises(ValueError,match="unsupported"):
        role_contract("RetainedPoseCS","cs_6_0",(64,1,1),abi.V3_OUTPUT)


def test_real_dxc_static_cylinder_mask_has_no_approximate_trig(tmp_path):
    from test_nw06_retained_source import static_cylinder_boundary_document
    dxc=shutil.which("dxc") or shutil.which("dxc.exe")
    if not dxc:
        pytest.skip("real DXC is required to inspect cylinder primitive arithmetic")
    document=static_cylinder_boundary_document()
    scene=retained.read(document)
    leaf=retained.lower_program(document)
    role=next(r.generated for r in leaf.shaders if r.generated.entry_point=="RetainedStaticCS")
    for label,entry,source in (("static",role.entry_point,role.hlsl),
                               ("legacy","RetainedProducerCS",shaders.producer(scene))):
        path=tmp_path/(label+".hlsl");blob=tmp_path/(label+".dxil")
        path.write_text(source,encoding="utf-8")
        subprocess.run([dxc,"-T","cs_6_0","-E",entry,"-Ges","-WX","-O2","-Fo",str(blob),str(path)],
                       check=True,capture_output=True,text=True,timeout=60)
        dumped=subprocess.run([dxc,"-dumpbin",str(blob)],check=True,capture_output=True,text=True,timeout=60).stdout
        # DXIL unary op12/13 are Cos/Sin. Check compiled instructions, with
        # the unchanged legacy generator as a positive detector control.
        trig=re.findall(r"call float @dx\.op\.unary\.f32\(i32 (12|13),",dumped)
        assert (set(trig)=={"12","13"}) if label=="legacy" else not trig


def test_real_dxc_static_sampler_guards_exceptional_arithmetic(tmp_path):
    dxc=shutil.which("dxc") or shutil.which("dxc.exe")
    if not dxc:
        pytest.skip("real DXC is required to inspect finite static sampler arithmetic")
    # A rectangular last mip retains two different texel addresses. A square
    # 1x1 tail would hide an incorrect fallback coordinate or mip choice.
    source=shaders.static_post_pixel(64,32)
    def compile_ir(label,hlsl,target="cs_6_0",entry="ProbeCS"):
        path=tmp_path/(label+".hlsl");blob=tmp_path/(label+".dxil")
        path.write_text(hlsl,encoding="utf-8")
        subprocess.run([dxc,"-T",target,"-E",entry,"-Ges","-WX","-O2","-Fo",str(blob),str(path)],
                       check=True,capture_output=True,text=True,timeout=60)
        return subprocess.run([dxc,"-dumpbin",str(blob)],check=True,capture_output=True,text=True,timeout=60).stdout
    compiled=compile_ir("pixel",source,"ps_6_0","RetainedPostPS")
    body=compiled.split("define void @RetainedPostPS()",1)[1].split("\n}",1)[0]
    assert len(re.findall(r"@dx\.op\.unary\.f32\(i32 (85|86),",body))==4
    assert "2139095040" in body  # binary32 exponent mask 0x7f800000
    # Every float value reinterpreted for finiteness must be produced without
    # fast/nnan/ninf assumptions. Follow its SSA arithmetic dependencies too.
    def assert_guarded_arithmetic(body):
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
    assert_guarded_arithmetic(body)
    unprotected=compile_ir("fast-negative",source.replace("precise ",""),"ps_6_0","RetainedPostPS")
    with pytest.raises(AssertionError,match="fast|nnan|ninf"):
        assert_guarded_arithmetic(unprotected)
    # Use the actual emitted sampling helper in constant compiler probes.
    # DXC folds exceptional paths to exactly the expected coarsest read;
    # this exercises guards/branches rather than a copied Python sampler.
    prefix=source.split("float4 RetainedPostPS(",1)[0]
    def probe(label,expression):
        hlsl=prefix+"\nRWStructuredBuffer<float4> Result:register(u0);\n"+\
            "[numthreads(1,1,1)]void ProbeCS(uint3 id:SV_DispatchThreadID){Result[id.x]="+expression+";}\n"
        return compile_ir(label,hlsl)
    def addresses(ir):
        return sorted(set(int(x) for x in re.findall(
            r"@dx\.op\.bufferLoad\.i32\(i32 68, %dx\.types\.Handle %\w+, i32 (\d+),",ir)))
    expected=addresses(probe("coarse","SampleLevel(float2(.75,.5),5u)"))
    assert expected==[2729]
    cases={
        "infinite-derivative":"float2(asfloat(0x7f800000u),0),float2(0,0)",
        "nan-derivative":"float2(asfloat(0x7fc00000u),0),float2(0,0)",
        "scale-overflow":"float2(asfloat(0x7e967699u),0),float2(0,0)",
        "square-overflow":"float2(1e30,0),float2(0,0)",
        "determinant-overflow":"float2(2e18,2e18),float2(-2e18,2e18)",
    }
    for label,derivatives in cases.items():
        assert addresses(probe(label,"SampleStaticImage(float2(.75,.5),"+derivatives+")"))==expected
    for label,coordinate,safe in (
        ("infinite-u","float2(asfloat(0x7f800000u),.5)","float2(0,.5)"),
        ("nan-v","float2(.75,asfloat(0x7fc00000u))","float2(.75,0)"),
    ):
        actual=probe(label,"SampleStaticImage("+coordinate+",float2(0,0),float2(0,0))")
        assert addresses(actual)==addresses(probe(label+"-expected","SampleLevel("+safe+",5u)"))
    normal=addresses(probe("zero-derivatives","SampleStaticImage(float2(.75,.5),float2(0,0),float2(0,0))"))
    assert normal==addresses(probe("magnification","SampleLevel(float2(.75,.5),0u)"))
    assert normal!=expected
