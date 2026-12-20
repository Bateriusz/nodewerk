"""Public package ownership controls for retained composition v16."""
from dataclasses import replace
import json
from pathlib import Path
import struct
import subprocess
import sys

import pytest

import nw03_compiler as compiler
import nw06_retained_layout as abi
import nwp_package as wire
import nwp_retained
import nwp_retained_v12 as v12
from test_nw06_raster_package import encode_invalid, with_capability
from test_nw06_retained_wire import assert_public_roundtrip, retained_public_reader, standalone

ROOT=Path(__file__).resolve().parents[1]
IDENTITY=[1,1,1,0,0,0,0,0,0]


def document(*, unit_box=False, torus=None):
    base=(ROOT/"samples/theta/grid_cascade.nwgraph").read_text().split("node ",1)[0].splitlines()
    for i,line in enumerate(base):
        if line.startswith("setting nw06_output_"):
            base[i]=line.rsplit(' ',1)[0]+" 64"
    rows=list(base)

    def json_value(value):
        return json.dumps(json.dumps(value,separators=(",",":")))

    def leaf(name,typ,recipe):
        rows.extend((f"node {name} {typ} frequency=initialization residency=logical",
                     f"  param recipe {json_value(recipe)}"))

    def part(kind,primitive,steps):
        return dict(kind=kind,primitive=primitive,steps=steps)

    def assembly(material,*parts):
        return dict(version=6,material=material,source_pass=0,parts=list(parts))

    if torus is None:
        first_part=part("capped_cylinder",dict(segments=3,bottom_origin=True),[])
    else:
        major,minor=torus
        first_part=part("closed_torus",dict(major=major,minor=minor,outer=.5,inner=.125,phase=.5),[])
    seed_parts=[first_part]
    if unit_box:
        seed_parts.append(part("unit_box",dict(flags=11),[]))
    leaf("cylinder","nw.mesh.assembly@6.0.0",assembly(31,*seed_parts))
    leaf("sky","nw.mesh.subdivided_shell@1.0.0",dict(version=1,levels=1,position_scale=[256,32],material=32,source_pass=0))
    shell_parts=[part("subdivided_box",dict(levels=1,orientation="outward"),
                     [dict(op="position_srt",srt=[1,1,1,0,0,0,0,0,2],mask=0)])]
    leaf("shell","nw.mesh.assembly@6.0.0",assembly(33,*shell_parts))
    leaf("sphere","nw.mesh.assembly@6.0.0",assembly(34,part("capped_sphere",dict(sectors=8,stacks=4),
        [dict(op="repeat_normal_offset",srt=[1,1,1,0,0,.25,0,0,0],count=2,offset=.003)])))

    colors=dict(width=8,height=8,base_rgba8=[9,8,7,255],glows=[
        dict(center=[.5,.5],radius=[.25,.25],half_size=[0,0],rgba8=[0,101,69,255],alpha=1,power=.5,wrap=0)],
        transform_mul=None,final_affine=None)
    leaf("image","nw.texture.channels15@4.0.0",colors)
    leaf("stars","nw.texture.channels15@3.0.0",dict(width=8,height=8,base_rgba8=[0,0,0,255],
        dots=dict(color0_rgba8=[0,0,0,255],color1_rgba8=[255,255,255,255],density=1,seed=0)))
    leaf("flare","nw.texture.channels15@4.0.0",dict(colors,transform_mul=dict(
        affine=[1,1,1,.5,.5,3],count=2,tint_rgba8=[255]*4,fade_rgba8=[240,240,240,255])))

    fixed=dict(x=[[0,0],[1,0]],y=[[0,0],[1,0]],z=[[0,0],[1,0]])
    poses=dict(clock=dict(numerator=1,denominator=1,remainder=0,offset=0,span=8192),
        position=dict(fixed,z=[[0,-2],[1,-2]]),rotation_turns=fixed,position_term=None,
        models=[dict(parent=IDENTITY,parent_gain=[0,0,0],step=IDENTITY,step_gain=[0,0,0],
                     inner=IDENTITY,count=1,translation_term=None)])
    camera=dict(storage=[64,32],near=.125,zoom=[.5,1.],center=[0,0],poses=poses)
    materials=[]
    for i,(role,sampler,image) in enumerate((
        ("lit_mul2","uv0_wrap_trilinear_v1",0),("unlit_mul2","uv0_point_wrap_nomip_v1",1),
        ("opaque","none",None),("add_one_one","uv0_wrap_trilinear_v1",2))):
        materials.append(dict(id=31+i,role=role,sampling=sampler,image=image,cull="back",base_rgb=[0,0,0],
            post_rgb=[1,1,1],specular=dict(power=12,gain=.25) if i==0 else None))
    batches=[dict(geometry=i,material=31+i,placements=placement,casts_shadow=i==0)
             for i,placement in enumerate((dict(kind="models",groups=[0]),dict(kind="identity"),
                                           dict(kind="identity"),dict(kind="normal_offset")))]
    program=dict(version=2,materials=materials,batches=batches)
    lights=dict(rows=[dict(id=20,position=[2,2,2],rgb=[1,.5,.25],gain=1,range=16,shadow=True)],
                shadow_size=512,shadow_near=.125,shadow_bias=.0005)
    spatial=dict(version=1,color_tint_rgb8=[96]*3,color_gain_rgb8=[64]*3,blur_radius_f32="410e6666",
                 blur_amplify_f32="3f800000",blur_max_stages=4,merge_gain_rgb8=[255]*3)
    rows.extend(("node render nw.render.retained_passes@16.0.0 frequency=frame residency=gpu",
                 "  param duration_ticks 8192","  param content_aspect 2 1","  param output_view receiver"))
    for name,value in (("camera",camera),("surface_program",program),("lights",lights),("spatial_post",spatial),
                       ("grade",dict(c0=[1]*3,c1=[1]*3,gain=1))):
        rows.append(f"  param {name} {json_value(value)}")
    rows.extend(f"  input geometry_{i} {name}.out" for i,name in enumerate(("cylinder","sky","shell","sphere")))
    rows.extend(f"  input image_{i} {name}.out" for i,name in enumerate(("image","stars","flare")))
    rows.extend(("node present nw.render.present@1.0.0 frequency=frame residency=gpu","  input image render.image"))
    parsed,errors=compiler.parse_graph_text("\n".join(rows)+"\n")
    assert not errors,errors
    return parsed


@pytest.fixture(scope="module")
def expected():
    return standalone(document=document())


def test_complete_program_and_exact_three_owner_boundaries(expected):
    raw=wire.encode_package(expected)
    assert wire.encode_package(wire.decode_package(raw,allow_dev=True))==raw
    bank,=nwp_retained.parse_ownership(expected).banks
    assert bank.version==12 and len(bank.rows)==13
    table=next(p for p in expected.parameters if p.type==abi.V12_TABLE_TYPE)
    directory=v12.read_header(table.value)
    assert directory.header[8]==2 and directory.header[10]==5
    assert {row.state for row in bank.rows}>={0x186,0x187}
    assert [row.role for row in bank.rows][-1]==6
    init=expected.initialization
    fades=[op for op in init if op.opcode=="init.dispatch" and
           next(s for s in expected.shaders if s.shader_id==op.operands[-1].value).entry_point=="RetainedImageProgramFadeCS"]
    assert len(fades)==2 and fades[0]==fades[1]


def _reject_recipe(expected,reader,tmp_path,monkeypatch,name,param,changed,message):
    assert changed!=param.value and len(changed)==len(param.value)
    model=replace(expected,parameters=tuple(replace(p,value=bytes(changed)) if p==param else p for p in expected.parameters))
    bad=encode_invalid(model,monkeypatch)
    with pytest.raises(wire.PackageValidationError,match=message):
        wire.decode_package(bad,allow_dev=True)
    file=tmp_path/(name+".nwp");file.write_bytes(bad)
    output=tmp_path/(name+"-out.nwp")
    run=subprocess.run([str(reader),str(file),str(output),"roundtrip"],
                       capture_output=True,text=True,timeout=20)
    assert run.returncode==3 and run.stderr.startswith("package_retained_schedule:"),(name,run.stderr)
    assert not output.exists()


def _reject_image_shrink(expected,reader,tmp_path,monkeypatch,count,source_scale):
    import nw06_retained_image_program as image
    (param,)=tuple(p for p in expected.parameters if p.type==image.TYPE and image.HEADER.unpack_from(p.value)[8])
    changed=bytearray(param.value)
    at=image.HEADER.size+image.HEADER.unpack_from(changed)[7]*image.GLOW.size
    assert struct.unpack_from("<f",changed,at+4)==(source_scale,)
    assert struct.unpack_from("<I",changed,at+24)==(count,)
    struct.pack_into("<f",changed,at+4,.25)
    _reject_recipe(expected,reader,tmp_path,monkeypatch,"shrink-"+str(count),param,changed,
                   "copy scale becomes singular")


def test_native_reader_and_wrong_frame_pose_owner(expected,retained_public_reader,tmp_path,monkeypatch):
    raw=wire.encode_package(expected)
    assert_public_roundtrip(retained_public_reader,tmp_path/"source.nwp",tmp_path/"roundtrip.nwp","retained-v12",raw)
    # Both readers must reject a different FRAME recipe owner after resealing.
    pose=next(p for p in expected.parameters if p.type=="retained_frame_pose_v1")
    changed=bytearray(pose.value)
    struct.pack_into("<I",changed,8,12)
    _reject_recipe(expected,retained_public_reader,tmp_path,monkeypatch,"foreign",pose,changed,
                   "^RDL12 recipe must belong to exactly one live typed resource")
    _reject_image_shrink(expected,retained_public_reader,tmp_path,monkeypatch,2,1.)

    # Independently validate the ordinary native reader with the real RPG1
    # bytes. These are structural shader containers, not compiled shaders.
    import nwp_retained_procedural as recipe
    for major, minor, over_limit in ((24,42,43), (3,341,342), (64,16,17)):
        model=standalone(document=document(torus=(major,minor)))
        raw=wire.encode_package(model)
        assert wire.encode_package(wire.decode_package(raw,allow_dev=True))==raw
        assert_public_roundtrip(retained_public_reader,tmp_path/"torus.nwp",tmp_path/"torus-out.nwp",
                                "ordinary-torus",raw)
        param,=(p for p in model.parameters if p.type==recipe.TYPE and
                struct.unpack_from("<I",p.value,12)[0]==0)
        changed=bytearray(param.value)
        struct.pack_into("<I",changed,recipe.HEADER.size+12,over_limit)
        _reject_recipe(model,retained_public_reader,tmp_path,monkeypatch,
                       f"torus-{major}-over-limit",param,changed,"torus minor")

    # One coherent safe package owns all twelve placements and a three-copy
    # negative Image scale. Reseal each single-field mutation independently.
    import nw06_retained_pose_bank as poses
    doc=document()
    camera=doc.nodes["render"].params["camera"]
    bank=json.loads(camera[0])
    bank["poses"]["models"][0]["count"]=12
    camera[0]=json.dumps(bank)
    colors=doc.nodes["flare"].params["recipe"]
    flare=json.loads(colors[0])
    flare["transform_mul"]["affine"][1]=-.25
    flare["transform_mul"]["count"]=3
    colors[0]=json.dumps(flare)
    safe=standalone(document=doc)
    raw=wire.encode_package(safe)
    assert wire.encode_package(wire.decode_package(raw,allow_dev=True))==raw
    assert_public_roundtrip(retained_public_reader,tmp_path/"safe.nwp",tmp_path/"safe-out.nwp","signed-repeat",raw)
    _reject_image_shrink(safe,retained_public_reader,tmp_path,monkeypatch,3,-.25)
    pose=next(p for p in safe.parameters if p.type==poses.TYPE)
    changed=bytearray(pose.value)
    at=len(changed)-poses.MODEL.size
    assert struct.unpack_from("<I",changed,at)==(12,)
    assert struct.unpack_from("<3f",changed,at+13*4)==(1.,1.,1.)
    struct.pack_into("<3f",changed,at+13*4,.125,.125,.125)
    _reject_recipe(safe,retained_public_reader,tmp_path,monkeypatch,"unsafe-normal",pose,changed,
                   "frame pose normal conditioning")


@pytest.mark.parametrize("kind",["nw11","nw13"])
def test_isolated_helper_reads_procedural_program(isolated_unit_box,kind,tmp_path):
    from nw11_build_bundle import TOOL_FILES
    from nw13_physical_film import HELPERS

    helpers=tmp_path/"tools"
    helpers.mkdir()
    for filename in TOOL_FILES if kind=="nw11" else HELPERS:
        with (helpers/filename).open("xb") as stream:
            stream.write((ROOT/"tools"/filename).read_bytes())
    (tmp_path/"test.nwp").write_bytes(isolated_unit_box)
    code="""import importlib.util
import pathlib
import sys
sys.path.insert(0,str(pathlib.Path.cwd() / 'tools'))
for name in ('nw03_compiler', 'nw06_raster_shaders', 'nw06_retained_shell_shaders', 'nw06_retained_composition_v12'):
    assert importlib.util.find_spec(name) is None
import nwp_package
raw=pathlib.Path('test.nwp').read_bytes()
shared = ('nw06_retained_geometry_recipe', 'nw06_retained_shell', 'nw06_raster')
assert all(name not in sys.modules for name in shared)
assert nwp_package.encode_package(nwp_package.decode_package(raw, allow_dev=True))==raw
for name in shared:
    assert pathlib.Path(sys.modules[name].__file__).resolve() == pathlib.Path.cwd()/'tools'/(name+'.py')
"""
    run=subprocess.run([sys.executable,"-I","-c",code],capture_output=True,text=True,cwd=tmp_path,timeout=12)
    assert run.returncode==0,run.stderr


@pytest.fixture(scope="module")
def isolated_unit_box():
    return wire.encode_package(standalone(document=document(unit_box=True)))


def test_v12_direct_uhd_output_uses_one_reviewed_allocation(expected):
    from nw06_retained import lower_program
    from test_nw06_retained_wire import make_dxil_container

    leaf=lower_program(document(),extent=(3840,2160))
    shader_types={"cs_6_0":5,"vs_6_0":1,"ps_6_0":0}
    model=with_capability(replace(expected,resources=leaf.resources,parameters=leaf.parameters,initialization=leaf.initialization,
        frame=[*leaf.frame_body,expected.frame[-1]],shaders=tuple(
            wire.ShaderRecord(r.shader_id,r.generated.entry_point,r.generated.target,
                make_dxil_container(shader_type=shader_types[r.generated.target]),r.root_signature_id,
                r.generated.family,*r.generated.thread_group) for r in leaf.shaders)))
    assert not wire.validate_package_model(model)
    large=[r for r in model.resources if r.size_bytes>wire.MAX_BUFFER_BYTES]
    assert [(r.resource_id,r.name,r.size_bytes) for r in large]==[(2,"output",132710400)]


def test_mixed_linked_reentry_owns_poses_and_source_roles(tmp_path,monkeypatch,request):
    from copy import deepcopy
    from hashlib import sha256
    import nw13_audio
    import nw06_retained_v12_program as program
    import production_distribution
    import retained_sampling_shader_verify as native_roles
    from test_nw06_retained_film import structural_program
    from test_nw06_retained_spatial_post import spatial_document
    from nwp_retained_procedural import TYPE as geometry_recipe
    from release_sample_delivery import check_raster_program

    # The fixture tests wire relocation with synthetic shader containers.
    # It does not need a native helper or a production graph fingerprint.
    monkeypatch.setattr(compiler,"_NW02_DIGEST_BINARY",False)
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST","1")
    operands=(("new.nwgraph",document()),("old.nwgraph",spatial_document()))
    for name,child in operands:
        child.settings.update(nw06_output_width="1920",nw06_output_height="1080")
        (tmp_path/name).write_text(compiler.emit_semantic_graph_text(child),encoding="utf-8")
    fixtures=ROOT/"fixtures/whole_film/projection-translation"
    master=compiler.load_graph(fixtures/"neutral-film.nwgraph")
    template=master.nodes.pop("plate")
    prior="clips"
    for cue,name,local in (("open","new.nwgraph",0),("peer","old.nwgraph",0),("return","new.nwgraph",0)):
        node=deepcopy(template)
        node.node_id=cue
        node.params=dict(production=[name],duration=["1000"],local_start=[str(local)],label=[cue])
        node.inputs={"previous":(prior,"out")}
        master.nodes[cue]=node
        prior=cue
    master.nodes["sequence"].inputs["clips"]=(prior,"out")
    song=json.loads((fixtures/"neutral-clock.song.json").read_bytes())
    song["duration_ticks"]=3000
    score=nw13_audio.compile_to_nwas(song)
    (tmp_path/"neutral-clock.song.json").write_text(json.dumps(song),encoding="utf-8")
    master.nodes["score"].params["sha256"]=[sha256(score).hexdigest()]
    source=tmp_path/"master.nwgraph"
    source.write_text(compiler.emit_semantic_graph_text(master),encoding="utf-8")
    proof_source,film,lowered,model=structural_program(compiler.load_graph(source))
    raw=wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(raw,allow_dev=True))==raw
    ownership=nwp_retained.parse_ownership(model)
    assert [b.version for b in ownership.banks]==[12,11]
    assert ownership.banks[0].resources.isdisjoint(ownership.banks[1].resources)
    first,peer,last=(model.frame[a:b] for a,b in ownership.body_spans)
    assert first==last and first!=peer
    new_entries=program.fingerprint_entries(model.parameters)
    assert production_distribution._verified_procedural_compositions(model.parameters)==new_entries
    roles=native_roles.demands(proof_source,film,model,lowered,(1920,1080))
    assert {row[0] for row in roles}=={b.table for b in ownership.banks}
    assert [row[4].shader_id for row in roles if row[0]==ownership.banks[0].table]==sorted(ownership.banks[0].shaders)

    # The V12 shadow faces stay fixed even in a full-size mixed cue film.
    assert (ownership.banks[0].width,ownership.banks[0].height)==(1920,1080)
    shadows=[r for r in model.resources if r.pass_family==abi.V12_SURFACE and r.binding_slot in (2,3)]
    assert sorted(r.binding_slot for r in shadows)==[2]+[3]*6
    assert all((r.width,r.height,r.size_bytes)==(512,512,4*512**2) for r in shadows)
    reader=None if sys.platform=="win32" else request.getfixturevalue("retained_public_reader")
    if reader:
        assert_public_roundtrip(reader,tmp_path/"mixed.nwp",tmp_path/"mixed-out.nwp","mixed",raw)

    def reject(name,changed,python_code,native_code):
        bad=encode_invalid(changed,monkeypatch)
        with pytest.raises(wire.PackageValidationError) as error:
            wire.decode_package(bad,allow_dev=True)
        assert error.value.diagnostics[0]["code"]==python_code,(name,error.value.diagnostics)
        if reader:
            source=tmp_path/(name+".nwp");source.write_bytes(bad)
            output=tmp_path/(name+"-out.nwp")
            run=subprocess.run([str(reader),str(source),str(output),"roundtrip"],
                               capture_output=True,text=True,timeout=20)
            assert run.returncode==3 and run.stderr.startswith(native_code+":"),(name,run.stderr)
            assert not output.exists()

    for slot in (2,3):
        target=next(r for r in shadows if r.binding_slot==slot)
        resources=tuple(replace(r,height=256,size_bytes=4*512*256) if r==target else r for r in model.resources)
        reject(target.name,replace(model,resources=resources),"package_retained_schedule","package_resource_binding_contract")

    # Mismatch the declared aperture, then change only the valid CFA1 canvas.
    width,=(p for p in model.parameters if p.name=="nw05.present.width")
    params=tuple(replace(p,value=struct.pack("<I",2560)) if p==width else p for p in model.parameters)
    reject("width",replace(model,parameters=params),"package_retained_schedule","package_retained_schedule")
    atlas,=(p for p in model.parameters if p.type=="film_overlay_v1")
    changed=bytearray(atlas.value)
    struct.pack_into("<II",changed,20,2560,1440)
    assert wire._film_overlay_clock(changed)[2:]==(2560,1440)
    params=tuple(replace(p,value=bytes(changed)) if p==atlas else p for p in model.parameters)
    mismatch=replace(model,parameters=params)
    assert nwp_retained.parse_ownership(mismatch)==ownership
    reject("canvas",mismatch,"package_film_cue_schedule","package_film_cue_schedule")

    # A and B have the same topology counts, owner, root and dispatch
    # allocation. Re-lower each actual authored source, then cross the
    # peer's package and linked shader plan in both directions. Structural
    # readers alone are deliberately not shader-bit authority.
    cases=[]
    for major,minor in ((24,37),(37,24)):
        child=document(torus=(major,minor))
        child.settings.update(nw06_output_width="1920",nw06_output_height="1080")
        (tmp_path/"new.nwgraph").write_text(compiler.emit_semantic_graph_text(child),encoding="utf-8")
        selected,proof,lowering,package=structural_program(compiler.load_graph(source))
        check_raster_program(selected,proof,package,lowering)
        demanded=native_roles.demands(selected,proof,package,lowering,(1920,1080))
        encoded=wire.encode_package(package)
        assert wire.encode_package(wire.decode_package(encoded,allow_dev=True))==encoded
        if reader:
            assert_public_roundtrip(reader,tmp_path/"linked-torus.nwp",tmp_path/"linked-torus-out.nwp",
                                    "linked-torus",encoded)
        recipe,=(p for p in package.parameters if p.type==geometry_recipe and
                  struct.unpack_from("<I",p.value,12)[0]==0)
        cases.append((selected,proof,lowering,package,demanded,recipe))

    a,b=cases
    assert a[3].resources==b[3].resources and a[3].root_signatures==b[3].root_signatures
    assert a[3].initialization==b[3].initialization and a[3].frame==b[3].frame
    assert a[5].parameter_id==b[5].parameter_id and len(a[5].value)==len(b[5].value)
    assert a[5].value!=b[5].value
    assert program.fingerprint_entries(a[3].parameters)!=program.fingerprint_entries(b[3].parameters)
    changed=[(ra,rb) for ra,rb in zip(a[4],b[4],strict=True) if ra[3]!=rb[3]]
    (ra,rb),=changed
    assert ra[0]==rb[0] and ra[2]==rb[2] and ra[4]==rb[4]  # Synthetic bytes only.
    assert [cue for cue,_ in ra[1]]==[cue for cue,_ in rb[1]]==[0,2]
    assert [digest for _,digest in ra[1]]!=[digest for _,digest in rb[1]]
    assert ra[3].entry_point==rb[3].entry_point=="RetainedV12ProceduralGeometryCS"
    assert native_roles.expected_key(ra[3])!=native_roles.expected_key(rb[3])
    for (selected,proof,lowering,_,_,_),(_,_,donor_lowering,donor,_,_) in ((a,b),(b,a)):
        with pytest.raises(ValueError,match="schedule disagrees with source"):
            check_raster_program(selected,proof,donor,lowering)
        with pytest.raises(ValueError,match="wrong relocation or linked source program"):
            native_roles.demands(selected,proof,donor,donor_lowering,(1920,1080))
