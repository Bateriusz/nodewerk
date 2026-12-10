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
