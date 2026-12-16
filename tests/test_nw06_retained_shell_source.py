"""Closed source14 roles, Studio authority and analytic admission controls."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'tools/ci')]
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_shell as shell
import nw06_retained_layout as abi
import nw08_editor as editor
import raster_shader_verify
from retained_composition_cases import program, put
from retained_shell_cases import shell_document
from test_nw06_retained_composition_source_native import native, native_helper, save


def test_source14_native_registry_studio_and_shader_role_closure(native_helper, tmp_path):
    document = shell_document()
    source = save(tmp_path, document, 'shell')
    result = native(native_helper, 'validate', source)
    assert result.returncode == 0, result.stdout+result.stderr
    assert not compiler.validate_graph_document(document)
    session = editor.GraphEditorSession.open(source)
    assert session.semantic_digest_canonical
    digest = session.semantic_digest
    recipe = json.loads(document.nodes['dots'].params['recipe'][0])
    recipe['dots']['seed'] = 12
    assert session.set_parameter('dots', 'recipe', [json.dumps(recipe)]).valid
    assert session.semantic_digest_canonical and session.semantic_digest != digest
    saved = session.save(tmp_path/'edited.nwgraph')
    assert editor.GraphEditorSession.open(saved).semantic_digest == session.semantic_digest
    assert session.undo().valid and session.semantic_digest == digest
    leaf = retained.lower_program(document)
    assert next(p for p in leaf.parameters if p.type == abi.V10_TABLE_TYPE)
    for role in leaf.shaders:
        code = role.generated
        raster_shader_verify.role_contract(code.entry_point, code.target, code.thread_group, code.family)
    entries = {row.generated.entry_point: row.generated for row in leaf.shaders}
    assert 'RetainedV10ShellStep2CS' in entries and 'RetainedV10ShellStep3CS' not in entries
    assert entries['RetainedV10DotsScatter15CS'].thread_group == (1,1,1)
    assert 'literalModel' not in entries['RetainedV10ShellCameraVS'].hlsl
    with pytest.raises(ValueError):
        raster_shader_verify.role_contract('RetainedV10DotsScatter15CS', 'cs_6_0', (64,1,1), abi.V10_INIT)
    with pytest.raises(ValueError):
        raster_shader_verify.role_contract('RetainedV10ShellSeedCS', 'cs_6_0', (64,1,1), abi.V9_INIT)


@pytest.mark.parametrize('case', ('legacy-owner', 'dead-shell', 'shared-shell', 'wrong-image-port', 'duplicate-dots'))
def test_source14_native_boundary_rejects_foreign_or_missing_roles(native_helper, tmp_path, case):
    document = shell_document()
    render = document.nodes['render']
    if case == 'legacy-owner': render.version = '13.0.0'
    elif case == 'dead-shell': render.inputs.pop('geometry_3')
    elif case == 'shared-shell': render.inputs['geometry_2'] = render.inputs['geometry_3']
    elif case == 'wrong-image-port': render.inputs['image_3'] = ('shell','out')
    else: document.nodes['image2'].version = '3.0.0'
    result = native(native_helper, 'validate', save(tmp_path, document, case))
    assert result.returncode == 1 and 'port_type_mismatch' in result.stdout, result.stdout+result.stderr
    assert compiler.validate_graph_document(document)


@pytest.mark.parametrize('case', ('model', 'terms', 'caster', 'cull', 'lit', 'shared-image',
                                  'small-shell', 'depth', 'fractional-first-scale',
                                  'oversized-positive-scale', 'oversized-negative-scale', 'dot-count', 'dots-extra-key'))
def test_source14_rejects_invalid_material_model_and_finite_domains(case):
    document = shell_document()
    surface = program(document)
    if case in ('model', 'caster', 'cull', 'lit', 'shared-image'):
        if case == 'model': surface['batches'][-1]['models'] = [1]
        elif case == 'caster': surface['batches'][-1]['casts_shadow'] = True
        elif case == 'cull': surface['materials'][-1]['cull'] = 'front'
        elif case == 'lit': surface['materials'][-1]['role'] = 'lit_mul2'
        else: surface['materials'][0]['image'] = 3
        put(document.nodes['render'], 'surface_program', surface)
    elif case == 'terms':
        recipe = json.loads(document.nodes['model0'].params['transforms'][0])
        recipe['stages'][0]['terms'] = deepcopy(json.loads(document.nodes['model1'].params['transforms'][0])['stages'][0]['terms'])
        put(document.nodes['model0'], 'transforms', recipe)
    elif case in ('small-shell', 'depth', 'fractional-first-scale', 'oversized-positive-scale', 'oversized-negative-scale'):
        recipe = json.loads(document.nodes['shell'].params['recipe'][0])
        if case == 'depth': recipe['levels'] = 4
        elif case.startswith('oversized-'):
            recipe['position_scale'] = [256, 10**400 if case == 'oversized-positive-scale' else -(10**400)]
        else: recipe['position_scale'] = [1,1] if case == 'small-shell' else [255.999999,16]
        put(document.nodes['shell'], 'recipe', recipe)
    else:
        recipe = json.loads(document.nodes['dots'].params['recipe'][0])
        if case == 'dot-count': recipe.update(width=1024, height=1024)
        else: recipe['dots']['branch'] = 0
        put(document.nodes['dots'], 'recipe', recipe)
    diagnostic = ('^RSH1 first scale power of two 1\\.\\.512 and second scale 1\\.\\.64 required$'
                  if case.startswith('oversized-') else None)
    with pytest.raises(ValueError, match=diagnostic): retained.read(document)


def test_source14_analytic_separation_is_distinct_from_raster_depth():
    scene = retained.read(shell_document())
    certificate = shell.certify(scene.assembly[3], scene.camera, scene.scene_translation, scene.viewport)
    assert certificate['support_lower'] > certificate['eye_radius_upper'] + 129
    assert certificate['shell_depth_lower'] > certificate['foreground_depth_upper']
    assert certificate['analytic_depth_gap_after_reserve'] > 0
    assert set(certificate) == {'support_lower','radius_upper','eye_radius_upper',
        'shell_depth_lower','foreground_depth_upper','analytic_depth_gap_after_reserve'}
