"""Primitive wire and ownership tests; none of these claims native drawing."""
from dataclasses import replace
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nwp_package as nwp


def op(name, *values):
    return nwp.Instruction(name, tuple(nwp.InstructionOperand(k, v) for k, v in values))


def primitive_model():
    family = "graphics.nw06.instanced"
    resources = (
        nwp.ResourceDescriptor(20, "color", "texture2d", "DXGI_FORMAT_R8G8B8A8_UNORM", "rtv_srv", family,
                               width=64, height=48, size_bytes=64*48*4),
        nwp.ResourceDescriptor(21, "depth", "texture2d", "DXGI_FORMAT_D32_FLOAT", "dsv", family,
                               width=64, height=48, size_bytes=64*48*4),
        nwp.ResourceDescriptor(13, "vertices", "buffer", "DXGI_FORMAT_R32G32B32A32_FLOAT", "uav", "compute.nw06.generate", size_bytes=96),
        nwp.ResourceDescriptor(14, "indices", "buffer", "DXGI_FORMAT_R32_UINT", "uav", "compute.nw06.generate", size_bytes=12),
    )
    shaders = (
        nwp.ShaderRecord(1, "VS", "vs_6_0", b"", 1, family),
        nwp.ShaderRecord(2, "PS", "ps_6_0", b"", 1, family),
    )
    roots = (nwp.RootSignatureRecord(1, family, family+".v1", 0, b""),)
    init = (op("init.create_graphics_pipeline_state", ("shader_ref",1), ("shader_ref",2),
               ("root_signature_ref",1), ("resource_ref",20), ("resource_ref",21), ("u32",0x0d)),)
    frame = (op("frame.set_render_targets", ("resource_ref",20), ("resource_ref",21)),
             op("frame.set_viewport_scissor", ("u32",0), ("u32",0), ("u32",64), ("u32",48)),
             op("frame.set_indexed_mesh", ("resource_ref",13), ("resource_ref",14)))
    return init, frame, resources, shaders, roots


def primitive_diagnostics(init, frame, resources, shaders, roots):
    diagnostics = []
    # This unit tests the instruction layer. Empty shader/root blobs are not
    # release payloads and are never encoded or executed.
    nwp._validate_instructions(init, frame, resources, shaders, roots, (), diagnostics)
    return {d["code"] for d in diagnostics}


def test_raster_state_has_exact_closed_encoding():
    admitted = {blend | depth | cull for blend in (0,1) for depth in (0,4,12) for cull in (0,16,32)}
    assert {s for s in range(256) if nwp.valid_raster_pipeline_state(s)} == admitted
    assert not any(nwp.valid_raster_pipeline_state(s) for s in (-1, 0x10000, 0xffffffff, True, 12.0))


def test_raster_primitive_operand_and_attachment_checks():
    model = primitive_model()
    assert primitive_diagnostics(*model) == set()
    init, frame, resources, shaders, roots = model
    for bad in (2, 8, 48, 64, 0xffffffff):
        changed = (replace(init[0], operands=(*init[0].operands[:5], nwp.InstructionOperand("u32", bad))),)
        assert "package_raster_pipeline_state" in primitive_diagnostics(changed, frame, resources, shaders, roots)
    for changed in (replace(resources[0], format="DXGI_FORMAT_R32G32B32A32_FLOAT"),
                    replace(resources[0], width=63), replace(resources[0], mip_levels=2)):
        assert "package_raster_pipeline_state" in primitive_diagnostics(init, frame, (changed,*resources[1:]), shaders, roots)


def test_raster_viewport_requires_current_target_and_checked_extent():
    init, frame, resources, shaders, roots = primitive_model()
    assert "package_viewport_scissor" in primitive_diagnostics(init, frame[1:], resources, shaders, roots)
    for box in ((0,0,0,48),(1,0,64,48),(0,1,64,48),(0xffffffff,0,1,1),(0,0,0xffffffff,1)):
        changed = (frame[0], op("frame.set_viewport_scissor", *(("u32",v) for v in box)), frame[2])
        assert "package_viewport_scissor" in primitive_diagnostics(init, changed, resources, shaders, roots)


def test_raster_mesh_rejects_bad_stride_and_partial_triangle():
    init, frame, resources, shaders, roots = primitive_model()
    for index, value in ((2,replace(resources[2],size_bytes=95)), (3,replace(resources[3],size_bytes=16)),
                         (2,replace(resources[2],format="DXGI_FORMAT_R32_UINT"))):
        changed = list(resources)
        changed[index] = value
        assert "package_indexed_mesh" in primitive_diagnostics(init, frame, changed, shaders, roots)
