"""Finite diagnostic construction and verifier controls; no native execution."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci")]
import nw03_compiler as compiler
import nw06_raster as raster
import nwp_package as nwp
import bunt_raster_reference as reference
import bunt_raster_witness as witness

SOURCE=ROOT/"samples/candytron-opening/bunt.nwgraph"


def _assert_derivatives_dominate_pixel_exits(disassembly):
    """Check real DXIL paths, including early-return branches merged at output."""
    match=re.search(r"^define void @RasterPS\(\)\s*\{(.*?)^\}",disassembly,re.M|re.S)
    assert match is not None,"missing compiled pixel entry"
    blocks={"0":[]};current="0"
    for line in match.group(1).splitlines():
        label=re.match(r"\s*; <label>:(\d+)",line) or re.match(r"^([\w.$-]+):",line)
        if label:
            current=label.group(1);blocks[current]=[]
        elif line.strip():blocks[current].append(line.strip())
    successors={name:set(re.findall(r"\blabel %([\w.$-]+)","\n".join(lines)))
                for name,lines in blocks.items()}
    assert all(target in blocks for targets in successors.values() for target in targets)
    reachable=set();pending=["0"]
    while pending:
        name=pending.pop()
        if name not in reachable:
            reachable.add(name);pending.extend(successors[name])
    predecessors={name:{p for p in reachable if name in successors[p]} for name in reachable}
    dominators={name:({"0"} if name=="0" else set(reachable)) for name in reachable}
    changed=True
    while changed:
        changed=False
        for name in reachable-{"0"}:
            before=set.intersection(*(dominators[p] for p in predecessors[name]))|{name}
            if before!=dominators[name]:dominators[name]=before;changed=True
    derivatives=[];exits=[]
    for name in reachable:
        for index,line in enumerate(blocks[name]):
            if re.search(r"@dx\.op\.unary\.f32\(i32 (83|84),",line):
                derivatives.append((name,index))
            if "@dx.op.discard(" in line or "@dx.op.storeOutput." in line or line=="ret void":
                exits.append((name,index))
    assert len(derivatives)==4 and exits,"missing sampler derivatives or observable exits"
    for block,index in exits:
        for derivative,position in derivatives:
            assert derivative in dominators[block] and (derivative!=block or position<index), \
                "sampler derivative does not dominate a pixel exit/discard"


def test_real_sampler_derivatives_dominate_evidence_exits(tmp_path):
    dxc=compiler.resolve_dxc()
    if not dxc:
        assert sys.platform!="win32","the Windows native lane requires its bootstrapped DXC"
        pytest.skip("real DXC is unavailable for sampler control-flow regression")
    document=compiler.load_graph(SOURCE)
    scene=replace(raster.read(document),width=64,height=48)
    leaf=raster.lower_program(document,(64,48))
    shader=next(r.generated for r in witness.diagnostic_roles(scene,leaf,6) if r.shader_id==25)
    source=shader.hlsl
    start=source.index("    uint column=")
    end=source.index("    uint lane=EvidenceLane",start)
    sampling=source[start:end]
    assert sampling.count("ShippingSampler(input)")==1
    # Recreate the actual regression: evidence lanes finish before their
    # neighboring sampler lanes differentiate shader-computed UV temporaries.
    regressed=source[:start]+source[end:]
    regressed=regressed.replace("    return sampled;",sampling+"    return sampled;",1)
    for name,hlsl in (("uniform",source),("divergent",regressed)):
        path=tmp_path/(name+".dxil")
        # This is a control-flow regression, not release-tool qualification.
        # Native CI independently authenticates its pinned Windows toolchain;
        # the same test can inspect an explicitly supplied development DXC.
        compiler.compile_generated_shader(replace(shader,hlsl=hlsl),path,
            dxc_executable=dxc,allow_unpinned_dxc=True)
        dump=subprocess.run([dxc,"-dumpbin",str(path)],check=True,capture_output=True,text=True).stdout
        if name=="uniform":_assert_derivatives_dominate_pixel_exits(dump)
        else:
            with pytest.raises(AssertionError,match="does not dominate"):
                _assert_derivatives_dominate_pixel_exits(dump)


def test_diagnostic_budget_transports_every_real_vertex_without_extra_resources():
    scene=raster.read(compiler.load_graph(SOURCE));leaf=raster.lower_program(compiler.load_graph(SOURCE),(64,48))
    assert len(witness.CELLS)==86 and len(set(witness.CELLS))==86
    assert 86*3==258 and 86*3*3==774<1536
    for case in range(7):
        pixels=witness.proof_pixels(case)
        assert len(pixels)==516 and set(pixels.values())=={(v,a) for v in range(258) for a in (2*case,2*case+1)}
        assert all(0<=x<64 and 0<=y<48 for x,y in pixels)
        assert not any((x,12) in pixels for x in range(20,44))
        roles=witness.diagnostic_roles(scene,leaf,case)
        assert [(r.shader_id,r.root_signature_id) for r in roles]==[(r.shader_id,r.root_signature_id) for r in leaf.shaders]
        assert roles[3].generated.hlsl.split("float3 LoadPosition")[1].split("if(i<1536u)")[0]==leaf.shaders[3].generated.hlsl.split("float3 LoadPosition")[1].split("if(i<1536u)")[0]
        assert "Vertices.Store3(i*32u,asuint(p))" in roles[3].generated.hlsl
    # Exact first/last rows of a clockwise 32x24 center triangle. No boundary
    # ambiguity is accepted as a separate sample or hidden extra draw.
    assert witness.expected_color(0,24,24,(),())==(160,160,160)
    assert witness.expected_color(3,24,24,(),())==(255,0,0)
    assert witness.expected_color(4,24,24,(),())==(0,255,0)
    assert witness.expected_color(5,24,24,(),())==(0,255,0)


def test_reference_signed_high_products_glyph_and_sampler_thresholds():
    assert reference.fade64((32640,)*4,(32640,)*4,65536)==(32638,)*4
    assert reference.fade64((768,640,1024,0),(0,0,0,0),0)==(766,638,1022,0)
    pattern=witness._pattern_levels()
    assert reference.sample(pattern,(1.5/256,)*2,0)==pytest.approx((64/255,64/255,0,1))
    assert reference.sample(pattern,(0,0),0)==pytest.approx((96/255,96/255,126/255,1))
    assert reference.sample(pattern,(-.125/256,)*2,0)[:3]==pytest.approx((120/255,120/255,118.125/255))
    assert reference.sample(pattern,(1.5/256,)*2,1)[:3]==pytest.approx((64/255,64/255,126/255))
    assert reference.sample(pattern,(0,0),7.5)[:3]==pytest.approx((96/255,96/255,124/255))
    assert reference.sample(pattern,(float("nan"),0),0)==(0,0,0,1)


@pytest.fixture(scope="module")
def diagnostics(tmp_path_factory):
    folder=tmp_path_factory.mktemp("bunt-diagnostics")
    return witness.build(SOURCE,folder,dxc=None,allow_test_payloads=True)


def test_seven_diagnostic_packages_retain_closed_source_storage(diagnostics):
    manifest=json.loads(diagnostics.read_bytes());assert len(manifest["cases"])==7
    for case,entry in enumerate(manifest["cases"]):
        package=nwp.decode_package((diagnostics.parent/entry["package"]).read_bytes(),allow_dev=True)
        assert len(package.resources)==13 and len(package.shaders)==28
        assert [op.operands[-1].value for op in package.initialization if op.opcode=="init.create_graphics_pipeline_state"]==list(witness.STATES[case])
        assert sum(op.opcode=="frame.present" for op in package.frame)==1
        assert sum(op.opcode=="frame.set_render_targets" for op in package.frame)==1
        assert package.flags==0


def test_complete_verifier_rejects_missing_state_source_and_attribute_evidence(diagnostics,tmp_path):
    manifest=json.loads(diagnostics.read_bytes())
    source=(diagnostics.parent/manifest["source"]).read_bytes()
    attributes,levels,pattern=witness._reference_readings(source)
    readbacks={}
    # Synthetic expected files test the verifier only. Native receipt creation
    # is owned by the actual preview-reader operation, outside this test.
    for case,name in enumerate(witness.NAMES):
        proof=witness.proof_pixels(case);data=bytearray()
        for y in range(48):
            for x in range(64):
                if (x,y) in proof:
                    vertex,attr=proof[x,y]
                    q=round((attributes[vertex][attr]+witness.OFFSETS[attr])*witness.SCALES[attr])
                    codes=(q&255,(q>>8)&255,(q>>16)&255)
                else:codes=witness.expected_color(case,x,y,levels,pattern)
                data.extend(struct.pack("<4f",*(c/255 for c in codes),1))
        path=tmp_path/(name+".rgba32f");path.write_bytes(data);readbacks[name]=path
    result=witness.verify(diagnostics,readbacks)
    assert len(result["frames"])==7 and result["maximum_normal_angle_radians"]<1e-4
    with pytest.raises(ValueError,match="seven"):witness.verify(diagnostics,{k:v for k,v in readbacks.items() if k!="sampler"})
    bad=readbacks["depth-enabled"];original=bad.read_bytes();data=bytearray(original)
    struct.pack_into("<4f",data,(24+24*64)*16,0,1,0,1);bad.write_bytes(data)
    with pytest.raises(ValueError,match="LDR/depth/sampler"):witness.verify(diagnostics,readbacks)
    bad.write_bytes(original)
    bad=readbacks["replace-add"];original=bad.read_bytes();data=bytearray(original)
    struct.pack_into("<4f",data,(16+12*64)*16,0,0,0,1);bad.write_bytes(data)
    with pytest.raises(ValueError,match="source attribute"):witness.verify(diagnostics,readbacks)
    bad.write_bytes(original)
    data=bytearray(original);struct.pack_into("<4f",data,(22+12*64)*16,0,0,0,1);bad.write_bytes(data)
    with pytest.raises(ValueError,match="LDR/depth/sampler"):witness.verify(diagnostics,readbacks)
    bad.write_bytes(original)
    bad=readbacks["sampler"];original=bad.read_bytes();data=bytearray(original)
    struct.pack_into("<4f",data,(26+13*64)*16,0,0,0,1);bad.write_bytes(data)
    with pytest.raises(ValueError,match="LDR/depth/sampler"):witness.verify(diagnostics,readbacks)
    bad.write_bytes(original)
    changed=deepcopy(manifest);changed["cases"][0]["source_roles"][0]="0"*64
    altered=diagnostics.parent/"altered.json";altered.write_text(json.dumps(changed))
    with pytest.raises(ValueError,match="source roles"):witness.verify(altered,readbacks)


def test_theta_diagnostic_measures_generated_vertices_bounds_instance_and_order():
    import theta_raster_reference as expected
    import theta_raster_witness as theta
    data=bytearray(struct.pack("<4f",0,0,0,1)*theta.WIDTH*theta.HEIGHT)

    def pixel(x,y,channels):
        struct.pack_into("<4f",data,16*(theta.WIDTH*y+x),*(v/255 for v in channels),1)

    def encode_fields(x,y,values):
        for lane,value in enumerate(values):
            code=round((value+512)*8192)
            pixel(x+lane,y,tuple((code>>bits)&255 for bits in (0,8,16)))

    for part,ids in enumerate(theta.GROUPS):
        for j,index in enumerate(ids):
            local,uv,_=expected.vertex(part,index)
            cs,sn,z=expected.instance(25 if part else 0)
            x,y,h=local
            world=(cs*x-sn*y,sn*x+cs*y,(cs**2+sn**2)**.5*h+z)
            encode_fields(8+32*(4*part+j),9,(*local,*uv,*world,*expected.normal(part,index)))
    encode_fields(256,81,(-128,128,11.75,1,1,-128,128,11.75,*expected.center()))
    for x,value in zip(theta.CHECK_X,(204,178,255)):
        pixel(x,84,(value,)*3)
    assert len(theta.readings(data)["vertices_and_instances"])==8
    for x,y,value,reason in ((8,9,0,"generated vertex"),(8+9,9,0,"normal"),(256+8,81,0,"computed pair bounds"),
                             (270,84,51,"no-write"),(271,84,255,"ordered RGB"),(272,84,178,"ordered RGB")):
        offset=16*(theta.WIDTH*y+x)
        original=data[offset:offset+16]
        pixel(x,y,(value,)*3)
        with pytest.raises(ValueError,match=reason):
            theta.readings(data)
        data[offset:offset+16]=original


def test_theta_diagnostic_preserves_source_geometry_and_changes_only_declared_controls():
    import theta_raster_witness as theta
    path=ROOT/"samples/theta/wormhole.nwgraph"
    original=compiler.load_graph(path)
    diagnostic=theta.control_scene(original)
    changed={key for key,node in original.nodes.items() if node.params!=diagnostic.nodes[key].params}
    assert changed=={"neutral_theta","neutral_fr","checker","raster"}
    for node in ("neutral_theta","neutral_fr","checker"):
        recipe=json.loads(diagnostic.nodes[node].params["recipe"][0])
        assert recipe["width"]==recipe["height"]==2
    source=raster.read(original)
    control=raster.read(diagnostic)
    assert control.band_counts==source.band_counts==(2056,6132)
    assert control.instances==source.instances and control.camera==source.camera
    assert [row["blend"] for row in control.layers]==["add","reverse_subtract"]
    shader=theta.output_probe(control)
    assert shader.count("color=saturate(color+")==shader.count("color=saturate(color-")==2
    ordinary,reversed_order=shader.split("else if(all(pixel==uint2(272,84)))")
    assert ordinary.index("color=saturate(color+")<ordinary.index("color=saturate(color-")
    assert reversed_order.index("color=saturate(color-")<reversed_order.index("color=saturate(color+")


def test_theta_height_edit_changes_one_init_role_and_requires_cold_scratch(tmp_path):
    from dataclasses import replace
    import theta_raster_reference as expected
    import theta_raster_witness as theta
    from test_nw06_raster_package import raster_source_model
    path=ROOT/"samples/theta/wormhole.nwgraph"
    edited=tmp_path/path.name
    edited.write_bytes(theta.height_edit(path.read_bytes()))
    before,after=(raster.lower_program(compiler.load_graph(p)) for p in (path,edited))
    assert before.resources==after.resources and before.parameters==after.parameters
    assert before.roots==after.roots and before.initialization==after.initialization and before.frame_body==after.frame_body
    differences=[b for a,b in zip(before.shaders,after.shaders,strict=True) if a.generated.hlsl!=b.generated.hlsl]
    assert [(r.shader_id,r.generated.entry_point) for r in differences]==[(6,"RasterFilterCS")]
    scene=raster.read(compiler.load_graph(edited))
    translation=scene.height_image["transforms"][0][3]
    assert expected.source_height(translation)[0]==30787
    # The terminal checker occupies the same scratch after the original bank.
    # Reduce its two actual rectangle rows independently, then blur the columns
    # sampled by the edited affine at texel (0,0).
    checker=scene.textures[-1];size=checker["width"];rects=checker["branches"][0][0]
    def contains(center,radius,pixel):
        return abs(pixel-center*size)<=radius*size
    def twice(row,span):
        return expected.box_blur_row(expected.box_blur_row(row,span,False),span,False)
    rows={}
    taps={30:[],31:[]}
    for y in range(size):
        selected=tuple(r for r in rects if contains(r[1],r[5],y))
        if selected not in rows:
            rows[selected]=twice([32766 if any(contains(r[0],r[4],x) for r in selected) else 0
                                  for x in range(size)],checker["blur"][0])
        for x in taps:taps[x].append(rows[selected][x])
    a,b=(twice(column,checker["blur"][1])[0] for column in taps.values())
    assert (a,b)==(16587,16592)
    assert expected.interp(a,b,47184)==16589
    # Keep the edited package's identity and structurally valid original
    # shader. A parser can admit it, but the edit discriminator must reject.
    model=raster_source_model("theta/wormhole.nwgraph")
    cap=replace(model.capability,compiler_fingerprint="sha256:v1:"+compiler.load_graph(edited).semantic_digest().split(":")[-1])
    cap=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())
    stale=nwp.decode_package(nwp.encode_package(replace(model,capability=cap)),allow_dev=True)
    with pytest.raises(ValueError,match="actual affine shader"):
        theta.check_height_edit(model,stale)
    with pytest.raises(ValueError,match="in-place edited reload"):
        theta.check_reload_pixels(b"original",b"old checker",b"cold stripes")
    with pytest.raises(ValueError,match="original presented image"):
        theta.check_reload_pixels(b"original",b"original",b"original")


def test_theta_reader_accepts_completed_build_after_independent_diagnostic_failure(tmp_path):
    import bunt_raster_native as host
    import theta_raster_witness as theta
    reader=tmp_path/"reader.exe"
    reader.write_bytes(b"fresh reader")
    dxc=tmp_path/"dxc.exe"
    dxc.write_bytes(b"pinned DXC")
    tooling=tmp_path/"toolchain.json"
    bootstrap=tmp_path/"bootstrap-provenance.json"
    bootstrap.write_text("{}")
    tooling.write_text(json.dumps({"bootstrap_sha256":host.digest(bootstrap),
                                  "files":{"dxc.exe":{"sha256":host.digest(dxc)}}}))
    path=tmp_path/"receipt.json"
    info=dict(format="nodewerk.bunt-raster-native",version=1,revision="revision",tree="tree",
              phase="independent-witness",status="stopped",toolchain_sha256=host.digest(tooling),
              reader=dict(path=str(reader),sha256=host.digest(reader),observer="PackagePlayer.readbackPresentedOutput"))
    def write(**changes):
        path.write_text(json.dumps({**info,**changes}))
    def qualify():
        return theta.eligible_reader(path,"revision","tree",dxc)
    write()
    assert qualify()==(reader,info)
    for changes,error in (({"phase":"reader-build"},"build did not complete"),
                          ({"revision":"old"},"provenance"),({"tree":"old"},"provenance"),
                          ({"toolchain_sha256":"old"},"toolchain receipt")):
        write(**changes)
        with pytest.raises(ValueError,match=error):
            qualify()
    write()
    bootstrap.write_text("changed")
    with pytest.raises(ValueError,match="bootstrap provenance"):
        qualify()
    bootstrap.write_text("{}")
    reader.write_bytes(b"other reader")
    with pytest.raises(ValueError,match="observer or bytes"):
        qualify()
    reader.write_bytes(b"fresh reader");dxc.write_bytes(b"changed toolchain")
    with pytest.raises(ValueError,match="compiler differs"):
        qualify()
    workflow=(ROOT/".github/workflows/ci.yml").read_text()
    step=workflow.split("- name: Observe Theta source, reload and raster controls",1)[1].split("- name:",1)[0]
    assert "!cancelled() &&" in step and "release_samples.theta" in step
