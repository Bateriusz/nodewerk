"""Finite diagnostic construction and verifier controls; no native execution."""
from copy import deepcopy
import json
from pathlib import Path
import struct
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
