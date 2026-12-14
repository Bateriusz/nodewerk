"""Independent edit sensitivity and complete ordinary leaf inventory controls."""
from dataclasses import replace
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_export as exporter
import nw06_retained as retained
import nw06_retained_composition_layout as layout
import nw06_retained_composition_shaders as shaders
import nw06_retained_motion as motion
import nw06_static_deform_shader as deformation
import nw06_static_group_shader as group
import nwp_package as wire
from retained_composition_cases import composition_document, moving_composition_document, program, put


def sources(leaf):
    return {s.shader_id: s.generated for s in leaf.shaders}


def test_five_independently_sampled_motion_paths_and_shared_camera_shadow_selection():
    document = moving_composition_document()
    scene = retained.read(document)
    first = [motion.evaluate(model, 0, scene.duration)[2][0][2] for model in scene.models[1:]]
    last = [motion.evaluate(model, 2400, scene.duration)[2][0][2] for model in scene.models[1:]]
    deltas = [tuple(b-a for a,b in zip(x,y)) for x,y in zip(first,last)]
    assert all(any(delta) for delta in deltas) and len(set(deltas)) == 5
    helper = shaders.model_bank(scene, 1)
    assert helper in shaders.camera_vertex(scene, 1)
    assert helper in shaders.shadow_vertex(scene, 1, 0, 0)
    assert "first+instance" in helper and "switch(selected)" in helper
    leaf = retained.lower_program(document)
    assert (len(leaf.resources),len(leaf.parameters),len(leaf.roots),len(leaf.shaders),
            len(leaf.initialization),len(leaf.frame_body)) == (69,12,15,128,420,275)
    assert len({(s.generated.hlsl_sha256,s.generated.entry_point,s.generated.target) for s in leaf.shaders}) == 82
    assert leaf.frame_body[1] == wire.Instruction("frame.barrier", (
        wire.InstructionOperand("u32",14), wire.InstructionOperand("resource_ref",10)))


@pytest.mark.parametrize("edit", ["palette", "material-rgb", "material-sampler", "geometry-operands"])
def test_table_and_recipe_edits_do_not_specialize_geometry_or_model_programs(edit):
    document = moving_composition_document(); before = retained.lower_program(document)
    if edit == "geometry-operands":
        node = document.nodes["geometry1"]; raw = json.loads(node.params["recipe"][0])
        raw["transform"][0] = 1.125; put(node, "recipe", raw)
    else:
        raw = program(document)
        if edit == "palette": raw["batches"][1]["models"].reverse()
        elif edit == "material-rgb": raw["materials"][1]["base_rgb"][0] = .375
        else: raw["materials"][1]["sampling"] = "uv0_wrap_aniso4_v1"
        put(document.nodes["render"], "surface_program", raw)
    after = retained.lower_program(document)
    for field in ("resources", "roots", "initialization", "frame_body"):
        assert getattr(before,field) == getattr(after,field)
    assert sources(before) == sources(after)
    changed = [a.parameter_id for a,b in zip(before.parameters,after.parameters,strict=True) if a != b]
    assert changed == ([151] if edit == "geometry-operands" else [10])


def test_live_model_operand_changes_camera_and_shadow_bank_only():
    document = moving_composition_document(); before = retained.lower_program(document)
    node = document.nodes["model3"]; raw = json.loads(node.params["transforms"][0])
    raw["stages"][0]["terms"][0]["keys"][1][1][0] += .125
    put(node, "transforms", raw)
    after = retained.lower_program(document)
    assert before.resources == after.resources and before.parameters == after.parameters
    assert before.initialization == after.initialization and before.frame_body == after.frame_body
    pairs = list(zip(before.shaders,after.shaders,strict=True))
    changed = [a.generated.entry_point for a,b in pairs if a.generated.hlsl != b.generated.hlsl]
    assert set(changed) == {"RetainedV8CameraVS", "RetainedV8ShadowVS"}
    assert len(changed) == sum(a.generated.target == "vs_6_0" for a in before.shaders)


@pytest.mark.parametrize("deformed", [False,True])
def test_geometry_wrapper_preserves_every_qualified_arithmetic_operation(deformed):
    old = deformation.kernel() if deformed else group.kernel()
    new = shaders.geometry_kernel(deformed)
    # Normalize only the R3-declared entry/binding/address changes. Everything
    # after and before them, including all RGR2 normal/noise steps, is identical.
    new = new.replace("DrawTable : register(t8)", "DrawTable : register(t1)")
    new = new.replace("uint row = DrawTable[18u] + ordinal*12u;",
                      "uint row = 16u + (12u*countbits(DrawTable[11]) + ordinal)*32u;")
    new = new.replace("DrawTable[row+4u]", "DrawTable[row+9u]").replace("DrawTable[row+3u]", "DrawTable[row+8u]")
    new = new.replace("RetainedV8DeformedGroupCS" if deformed else "RetainedV8StaticGroupCS",
                      "RetainedStaticGroupDeformedCS" if deformed else "RetainedStaticGroupCS")
    assert old == new


def test_empty_casters_still_own_and_clear_all_light_faces():
    document = composition_document(); raw = program(document)
    for batch in raw["batches"]: batch["casts_shadow"] = False
    put(document.nodes["render"], "surface_program", raw)
    scene = retained.read(document); leaf = retained.lower_program(document)
    assert scene.plan.header[13] == 0 and scene.plan.header[4] == 12
    assert 81 not in {r.root_signature_id for r in leaf.roots}
    targets = [op.operands[1].value for op in leaf.frame_body if op.opcode == "frame.set_render_targets"]
    assert targets == [*range(40,52),21]
    assert len([op for op in leaf.initialization if op.opcode == "init.upload_resource"]) == 4


def test_new_post_has_uniform_material_choice_and_one_component_multiplication():
    source = shaders.post_pixel(8,8,1)
    assert all(name in source for name in ("SamplePoint(","SampleTrilinear(","SampleAniso4("))
    assert "sampling=DrawTable[row+3u]" in source
    assert "precise float3 color=sampled.rgb*post;return float4(color,1);" in source
    assert "sampled.rgb*2" not in source and "post*2" not in source


def test_direct_uhd_rejects_before_any_dxc_resolution(monkeypatch, tmp_path):
    def forbidden(*args, **kwargs):
        pytest.fail("UHD direct bound must be checked before toolchain resolution")
    monkeypatch.setattr(compiler, "resolve_dxc", forbidden)
    with pytest.raises(compiler.CompilerError, match="RDL8 direct output exceeds"):
        exporter._compile_raster_shaders(composition_document(), (3840,2160), dxc_executable=None,
            optimization="O2", allow_unpinned_dxc=False, allow_test_payloads=False, working_directory=tmp_path)
