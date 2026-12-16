"""Independent scalar lanes and source-aperture ownership through ordinary export."""

from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'tools/ci')]
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_composition as composition
import nw06_retained_layout as abi
import nw06_retained_motion as motion
import nw06_retained_scalar_curve as curve
import nw08_editor as editor
import nwp_package as wire
import nwp_retained
import raster_shader_verify as replay_roles
import retained_sampling_shader_verify as replay
from retained_composition_cases import linked_composition, moving_composition_document, put
from test_nw06_raster_package import encode_invalid
from test_nw06_groups_delivery import isolated
from test_nw06_retained_composition_source_native import native, native_helper, save
from test_nw06_retained_wire import assert_public_roundtrip, retained_public_reader, standalone


def source_window_document():
    document = moving_composition_document()
    document.settings.update(nw06_output_width='256', nw06_output_height='144')
    render = document.nodes['render']
    render.version = '13.0.0'
    render.params['content_aspect'] = ['2','1']
    put(render, 'camera', dict(version=2,time_scale=1,
        position=dict(x=[[0,0],[.5,.25],[1,0]], y=[[0,.25],[1,.5]], z=[[0,-5],[1,-4]]),
        rotation_turns=dict(x=[[0,0],[1,.01]], y=[[0,0],[.125,-.01],[1,.02]], z=[[0,0],[1,0]]),
        projection=dict(kind='infinite_source_window', zoom=[.4,.8], center=[0,0], near=.125,
                        storage_extent=[1024,512])))
    model = document.nodes['model4']
    model.version = '4.0.0'
    recipe = json.loads(model.params['transforms'][0])
    recipe['version'] = 4
    recipe['stages'][0]['terms'].append(dict(channel='transform.position', axis='y', interpolation='cubic',
        phase=dict(multiply=8,add=.4999999701976776,repeat=True),gain=1,keys=[[0,0],[.25,1],[1,.125]]))
    put(model, 'transforms', recipe)
    return document


def test_source_window_lowers_exact_apertures_and_scoped_roles():
    document = source_window_document()
    assert not compiler.validate_graph_document(document)
    scene = retained.read(document)
    assert scene.version == 9 and scene.models[4]['version'] == 4
    assert scene.viewport == (0,0,256,128)
    for extent, active in (((256,144),(256,128)), ((800,700),(800,400)), ((1920,1080),(1024,512)),
                           ((2560,1440),(1024,512)), ((3840,2160),(1024,512))):
        leaf = retained.lower_program(document, extent)
        table, = (p for p in leaf.parameters if p.type == abi.V9_TABLE_TYPE)
        assert struct.unpack_from('<8I',table.value,96) == (1024,512,*extent,2,1,0,0)
        camera_targets = [r for r in leaf.resources if r.name in ('color','depth')]
        assert [(r.width,r.height,r.size_bytes) for r in camera_targets] == [(1024,512,2097152)]*2
        assert list(leaf.frame_body[-1].operands[:3]) == [wire.InstructionOperand('u32',n)
            for n in ((extent[0]+7)//8,(extent[1]+7)//8,1)]
        commands = [tuple(a.value for a in op.operands) for op in leaf.frame_body if op.opcode == 'frame.set_viewport_scissor']
        assert commands[-1] == (0,0,*active) and set(commands[:-1]) == {(0,0,512,512)}
        for row in leaf.shaders:
            code = row.generated
            replay_roles.role_contract(code.entry_point,code.target,code.thread_group,code.family)
        output, = (r.generated.hlsl for r in leaf.shaders if r.generated.entry_point == 'RetainedV9OutputCS')
        assert ('return Color.Load(int3(local,0)).rgb;' in output) == (extent[0] <= 1024)
        assert 'asuint(float4(0,0,0,1)));return;' in output


def test_scalar_controls_pin_right_knot_ftz_and_hull():
    lane = curve.read([[0,-0.0],[.25,1],[.5,0],[1,.5]], -2, 2, 'lane')
    assert struct.pack('<f',curve.evaluate(lane,0)) == bytes.fromhex('00000080')
    assert curve.evaluate(lane, .25) == 1 and curve.evaluate(lane, .5) == 0
    assert curve.evaluate(lane, .75) == .1458333283662796
    assert struct.pack('<f',curve.stage(-2**-130)) == bytes.fromhex('00000080')
    with pytest.raises(ValueError, match='outside finite binary32'):
        motion.scalar_json('[1e-500]', 'lane')
    for keys in ([[0,0],[2**-17,1],[1,0]], [[0,0],[1,2**-150]], [[0,0],[1,float('inf')]],
                 [[0,0],[0,1],[1,0]], [[0,0],[1,0],[.75,1]]):
        with pytest.raises(ValueError):
            curve.read(keys, -2, 2, 'lane')
    camera = json.loads(source_window_document().nodes['render'].params['camera'][0])
    camera['position']['x'] = [[0,124],[.25,126.75],[.5,126.75],[1,124]]
    with pytest.raises(ValueError, match='hull exceeds'):
        motion.scalar_camera(camera)
    del camera['rotation_turns']['z']
    with pytest.raises(ValueError):
        motion.scalar_camera(camera)


def test_curve_edits_are_bound_to_actual_shader_roles():
    document = source_window_document()
    before = retained.lower_program(document)
    camera = json.loads(document.nodes['render'].params['camera'][0])
    camera['position']['x'][1][1] += .125
    put(document.nodes['render'],'camera',camera)
    after = retained.lower_program(document)
    assert before.parameters == after.parameters and before.frame_body == after.frame_body
    changed = {row.generated.entry_point for old,row in zip(before.shaders,after.shaders,strict=True)
               if old.generated.hlsl_sha256 != row.generated.hlsl_sha256}
    assert changed == {'RetainedV9CameraVS'}
    invalid = deepcopy(document)
    invalid.nodes['render'].inputs['scene_translation'] = invalid.nodes['render'].inputs.pop('model_4')
    assert compiler.validate_graph_document(invalid)


def test_source_window_counts_every_live_vertex_curve_before_lowering(monkeypatch):
    document = source_window_document()
    scene = retained.read(document)
    camera, models = composition.scalar_work(scene.models,scene.camera,scene.plan)
    assert camera == 6*sum(row[abi.INDEX_COUNT]*row[abi.INSTANCE_COUNT] for row in scene.plan.draws
                           if row[abi.ROLE] != abi.SHADOW_ROLE)
    assert models == sum(row[abi.INDEX_COUNT] for row in scene.plan.draws if row[composition.layout.BATCH] == 1)
    work = curve.LANE_WORK*(camera+models)
    monkeypatch.setattr(curve,'MAX_WORK',work)
    assert retained.read(document).version == 9
    monkeypatch.setattr(curve,'MAX_WORK',work-1)
    with pytest.raises(ValueError,match='scalar evaluation exceeds'):
        retained.lower_program(document)


def test_studio_and_native_graph_preserve_selected_scalar_and_its_owner(native_helper,tmp_path):
    document = source_window_document()
    path = save(tmp_path,document,'window')
    result = native(native_helper,'validate',path)
    assert result.returncode == 0, result.stdout+result.stderr
    session = editor.GraphEditorSession.open(path)
    original = session.semantic_digest
    assert session.semantic_digest_canonical
    camera = json.loads(document.nodes['render'].params['camera'][0])
    del camera['position']['z']
    assert not session.set_parameter('render','camera',[json.dumps(camera)]).valid
    assert session.semantic_digest == original and not session.undo_available
    camera = json.loads(document.nodes['render'].params['camera'][0])
    camera['position']['z'][0][1] -= .125
    changed = session.set_parameter('render','camera',[json.dumps(camera)])
    assert changed.valid and session.semantic_digest != original
    assert set(changed.invalidated_nodes) == {'render','present'}
    saved = session.save(tmp_path/'window-edited.nwgraph')
    assert editor.GraphEditorSession.open(saved).semantic_digest == session.semantic_digest
    assert session.undo().valid and session.semantic_digest == original

    owner = document.nodes['render'].inputs.pop('model_4')
    document.nodes['render'].inputs.update(model_4=document.nodes['render'].inputs.pop('model_5'),scene_translation=owner)
    result = native(native_helper,'validate',save(tmp_path,document,'foreign-scalar-owner'))
    assert result.returncode == 1 and 'port_type_mismatch' in result.stdout, result.stdout+result.stderr


def test_both_readers_bind_the_storage_and_presentation_in_direct_and_relocated_banks(
        retained_public_reader, tmp_path, monkeypatch):
    direct = standalone(document=source_window_document())
    document,film,lowered,linked = linked_composition(tmp_path/'linked', source_window_document)
    for name,model,bank_count in (('direct',direct,1),('linked',linked,2)):
        raw = wire.encode_package(model)
        assert wire.encode_package(wire.decode_package(raw,allow_dev=True)) == raw
        assert_public_roundtrip(retained_public_reader,tmp_path/f'{name}.nwp',tmp_path/f'{name}-copy.nwp',name,raw)
        assert [bank.version for bank in nwp_retained.parse_ownership(model).banks] == [9]*bank_count
        table = next(p for p in model.parameters if p.type == abi.V9_TABLE_TYPE)
        malformed_models = []
        for tag,index,value in (('legacy-magic',0,abi.V8_DRAW_MAGIC),('storage-area',25,1024),
                                ('present-width',26,1111),('unreduced',29,2),('reserved',31,1)):
            payload = bytearray(table.value)
            struct.pack_into('<I',payload,index*4,value)
            params = [replace(p,value=bytes(payload)) if p==table else p for p in model.parameters]
            malformed_models.append((tag,replace(model,parameters=params)))
        commands = list(model.frame)
        index = next(i for i,op in enumerate(commands) if op.opcode == 'frame.set_viewport_scissor'
                     and tuple(a.value for a in op.operands[2:]) != (512,512))
        viewport = commands[index]
        commands[index] = replace(viewport,operands=(*viewport.operands[:2],
            replace(viewport.operands[2],value=viewport.operands[2].value-1),viewport.operands[3]))
        malformed_models.append(('wrong-active-window',replace(model,frame=commands)))
        for tag,changed in malformed_models:
            raw = encode_invalid(changed, monkeypatch)
            with pytest.raises(wire.PackageValidationError):
                wire.decode_package(raw,allow_dev=True)
            malformed = tmp_path/f'{name}-{tag}.nwp'
            malformed.write_bytes(raw)
            run = subprocess.run([str(retained_public_reader),str(malformed),str(tmp_path/'reject.nwp'),'roundtrip'],
                                 capture_output=True,text=True,timeout=20)
            assert run.returncode == 3 and 'package_retained_schedule' in run.stderr, (name,tag,run.stderr)
    demands = replay.demands(document,film,linked,lowered,(1920,1080))
    assert len(demands) == len(linked.shaders)-1
    assert len({table for table,*_ in demands}) == 2

    from nw11_build_bundle import TOOL_FILES
    from nw13_physical_film import HELPERS
    script = '''import importlib.util, pathlib, sys
root = pathlib.Path.cwd()
sys.path.insert(0,str(root/'tools'))
for name in ('nw03_compiler','nw06_retained_motion'):
    assert importlib.util.find_spec(name) is None
assert pathlib.Path(importlib.util.find_spec('nw06_retained_scalar_curve').origin).resolve() == root/'tools/nw06_retained_scalar_curve.py'
assert 'nw06_retained_scalar_curve' not in sys.modules
import nwp_package,nwp_retained
for path,count in ((root/'direct.nwp',1),(root/'linked.nwp',2)):
    raw=path.read_bytes()
    model=nwp_package.decode_package(raw,allow_dev=True)
    assert nwp_package.encode_package(model)==raw
    assert [row.version for row in nwp_retained.parse_ownership(model).banks]==[9]*count
assert 'nw06_retained_scalar_curve' not in sys.modules
'''
    for owner,modules in (('nw11',TOOL_FILES),('nw13',HELPERS)):
        extracted = tmp_path/owner
        (extracted/'tools').mkdir(parents=True)
        for module in modules:
            shutil.copyfile(ROOT/'tools'/module,extracted/'tools'/module)
        for name in ('direct.nwp','linked.nwp'):
            shutil.copyfile(tmp_path/name,extracted/name)
        checked = isolated(extracted,script)
        assert checked.returncode == 0, (owner,checked.stderr)
