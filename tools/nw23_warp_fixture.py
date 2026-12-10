"""Exact bounded native Common WARP smoke built from the canonical NW-01 CS."""
from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import struct
import tempfile

import nw03_compiler as compiler
import nwp_package as nwp

ROOT=Path(__file__).resolve().parents[1]
SOURCE="shaders/compute_fixture.hlsl"
ROLE="nw23.native-warp-smoke.v1"
NAME="nw23-warp-smoke.nwp"
WIDTH=HEIGHT=64
OUTPUT_BYTES=WIDTH*HEIGHT*16
ELEMENTS=OUTPUT_BYTES//4
SEED=0x5EED1234
MAX_BYTES=64*1024
RESOURCE_TYPE,RESOURCE_ID=258,102
ORACLE_SHA256=sha256(b"".join(struct.pack("<I",((i*1664525+1013904223)&0xffffffff)^SEED)
                               for i in range(ELEMENTS))).hexdigest()


def source_bytes():
    return (ROOT/SOURCE).read_bytes()


def shipping_binding_source():
    """Adapt only the legacy NW-01 fixture's structured UAV to the player
    ABI: PackagePlayer always builds a raw buffer UAV, including Cube.
    """
    src=source_bytes().decode("utf-8")
    binding="RWStructuredBuffer<uint> OutBuffer : register(u0, space0);"
    store="OutBuffer[tid] = lcg ^ SeedMask;"
    if src.count(binding)!=1 or src.count(store)!=1:
        raise ValueError("the canonical compute shader raw-UAV adaptation is stale")
    return src.replace(binding,"RWByteAddressBuffer OutBuffer : register(u0, space0);").replace(
        store,"OutBuffer.Store(tid * 4u, lcg ^ SeedMask);")


def _model(blob,version,*,dev=False):
    fingerprint=sha256(nwp.canonical_json_bytes([ROLE,SOURCE,sha256(source_bytes()).hexdigest(),
                                               sha256(shipping_binding_source().encode()).hexdigest(),
                                               version,sha256(blob).hexdigest(),WIDTH,HEIGHT,SEED])).hexdigest()
    cap=nwp.CapabilityRecord(toolchain_dxc_version=version,toolchain_identity="dxc:"+version,
                             compiler_fingerprint="sha256:v1:"+fingerprint)
    base=nwp.make_test_package(shader_blob=blob,capability=cap)
    resources=[base.resources[0],replace(base.resources[1],size_bytes=OUTPUT_BYTES)]
    keys=(("nw06.params.1.element_count",ELEMENTS),("nw06.params.1.seed_mask",SEED),
          ("nw06.params.1.reserved0",0),("nw06.params.1.reserved1",0),
          ("nw05.present.width",WIDTH),("nw05.present.height",HEIGHT))
    parameters=[nwp.ParameterRecord(i,name,"uint","frame",1,struct.pack("<I",value))
                for i,(name,value) in enumerate(keys,1)]
    operand=nwp.InstructionOperand
    frame=base.frame[:-1]+[
        nwp.Instruction("frame.dispatch",(operand("u32",ELEMENTS//64),operand("u32",1),
                                           operand("u32",1),operand("shader_ref",1))),
        nwp.Instruction("frame.present",(operand("resource_ref",2),)),
    ]
    derived=nwp.derive_capability_requirements(resources,base.initialization,frame,base.shaders,base.root_signatures)
    cap=replace(base.capability,**derived,required_frame_instructions=tuple(sorted({op.opcode for op in frame})))
    cap=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())
    return replace(base,capability=cap,resources=resources,parameters=parameters,frame=frame,flags=0 if dev else 1)


def inspect(raw,version,*,dev=False):
    if not 0<len(raw)<=MAX_BYTES:
        raise ValueError("unbounded native WARP smoke fixture")
    model=nwp.decode_package(raw)
    if len(model.shaders)!=1 or model.capability.toolchain_dxc_version!=version:
        raise ValueError("wrong native WARP smoke shader count or toolchain")
    shader=model.shaders[0]
    pin=compiler.load_pinned_dxc_version(ROOT)
    if not dev and pin not in version:
        raise ValueError("unqualified native WARP smoke toolchain")
    validation=compiler.validate_dxil_container(shader.blob,allow_test_container=False,reject_debug_reflection=True)
    if validation["shader_model"]!="cs_6_0":
        raise ValueError("native WARP smoke must use the exact Common baseline shader model")
    if raw!=nwp.encode_package(_model(shader.blob,version,dev=dev)):
        raise ValueError("native WARP smoke commands, inputs, metadata or output contract changed")
    return {"role":ROLE,"source":SOURCE,"source_sha256":sha256(source_bytes()).hexdigest(),
            "lowered_source_sha256":sha256(shipping_binding_source().encode()).hexdigest(),
            "dxc":version,"shader_sha256":sha256(shader.blob).hexdigest(),"package_sha256":sha256(raw).hexdigest(),
            "package_bytes":len(raw),"extent":[WIDTH,HEIGHT],"readback_bytes":OUTPUT_BYTES,
            "readback_sha256":ORACLE_SHA256,"dxil_slots":1,"groups":[ELEMENTS//64,1,1]}


def build(dxc,version,*,dev=False):
    if compiler.query_dxc_version(str(dxc))!=version:
        raise ValueError("native WARP smoke DXC differs from the UHD comparison build")
    shader=compiler.GeneratedShader("nw23_warp_smoke","CSMain","cs_6_0","compute.math_noise",
                                    shipping_binding_source(),(),"",(),thread_group=(64,1,1))
    with tempfile.TemporaryDirectory(prefix="nw23-warp-cs-") as work:
        result=compiler.compile_generated_shader(shader,Path(work)/"canonical.dxil",dxc_executable=str(dxc),
                   pinned_dxc_version=compiler.load_pinned_dxc_version(ROOT),allow_unpinned_dxc=dev)
    raw=nwp.encode_package(_model(result["blob"],version,dev=dev))
    return raw,inspect(raw,version,dev=dev)
