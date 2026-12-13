"""Re-lower a standalone package around its independently admitted DXIL."""

from pathlib import Path
from unittest.mock import patch

import nw03_compiler as compiler
import nwp_package as nwp
from production_distribution import pinned_dxc_version


def rebind_raster(graph, raw, output):
    import nw05_optimizer
    import nw06_export

    optimized = nw05_optimizer.optimize_graph(compiler.load_graph(graph))
    document = optimized.materialize_document(apply_accepted_fusions=False)
    roles = nw06_export.raster_backend(document).lower_program(document).shaders
    return rebind(graph, raw, output, raster_roles=roles)


def rebind(graph, raw, output, *, raster_roles=None, return_report=False):
    model = nwp.decode_package(raw, allow_dev=False)
    if (model.capability.profile_id != nwp.COMMON_PROFILE_ID or model.capability.optional_profile_id
            or model.stateful or model.audio_song is not None):
        raise ValueError("standalone stateless Common package required")
    version = pinned_dxc_version(model.capability)
    used = []
    records = {record.shader_id: record for record in model.shaders}

    def key(shader):
        return shader.hlsl_sha256, shader.entry_point, shader.target

    role_ids = {}
    if raster_roles is not None:
        for role in raster_roles:
            record = records.get(role.shader_id)
            if record is None or record.root_signature_id != role.root_signature_id:
                raise ValueError("packaged raster shader root differs from its source role")
            role_ids.setdefault(key(role.generated), []).append(role.shader_id)

    def retain(shader, destination, **_):
        if raster_roles is None:
            matches = [item for item in model.shaders
                       if (item.entry_point, item.target) == (shader.entry_point, shader.target)]
            if len(matches) != 1:
                raise ValueError("source shader role is missing or ambiguous")
        else:
            # The stock raster compiler compiles once for every distinct
            # HLSL/entry/target and emits the same blob for every matching role.
            matches = [records[shader_id] for shader_id in role_ids.get(key(shader), ())]
            if not matches or any(item.blob != matches[0].blob for item in matches):
                raise ValueError("raster shader role inventory or shared DXIL differs")
        record = matches[0]
        for item in matches:
            if (item.entry_point, item.target, item.family, item.thread_group_x, item.thread_group_y,
                    item.thread_group_z) != (shader.entry_point, shader.target, shader.family, *shader.thread_group):
                raise ValueError("packaged shader descriptor differs from the lowered source")
        validation = compiler.validate_dxil_container(record.blob, allow_test_container=False,
                                                      reject_debug_reflection=True)
        if validation.get("is_test_container"):
            raise ValueError("test DXIL in independently checked package")
        used.extend(item.shader_id for item in matches)
        Path(destination).write_bytes(record.blob)
        return {"blob": record.blob, "validation": validation, "measured_dxc_version": version,
                "dxc_executable": "retained-validated-dxil", "hlsl_sha256": shader.hlsl_sha256,
                "is_test_container": False}

    with patch.object(compiler, "resolve_dxc", return_value="retained-validated-dxil"), \
         patch.object(compiler, "query_dxc_version", return_value=version), \
         patch.object(compiler, "compile_generated_shader", side_effect=retain):
        report = compiler.compile_package(graph, output, dxc_executable="retained-validated-dxil",
                                          optimization="O2")
    if sorted(used) != sorted(shader.shader_id for shader in model.shaders) or output.read_bytes() != raw:
        raise ValueError("package differs from independently lowered source")
    return report if return_report else report["source_graph"]
