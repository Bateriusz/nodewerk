"""Independent RDLA packet, relocation and source-free reader contracts.

Synthetic shader containers qualify grammar and ownership only. Compiled
shaders and native pixels use the separately reviewed qualification route.
"""
from dataclasses import replace
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'tools/ci')]
import nw06_retained_layout as abi
import nw06_retained_shell_wire as shell
import nw06_retained_dots as dots
import nwp_package as wire
import nwp_retained
import retained_sampling_shader_verify as replay
from retained_composition_cases import linked_composition
from retained_shell_cases import shell_document
from test_nw06_groups_delivery import isolated
from test_nw06_raster_package import encode_invalid
from test_nw06_retained_wire import assert_public_roundtrip, retained_public_reader, standalone


@pytest.fixture(scope='module')
def shell_models():
    return {level: standalone(document=shell_document(level)) for level in (1,2,3)}


def altered_parameter(model, kind, word, value):
    selected = next(p for p in model.parameters if p.type == kind)
    payload = bytearray(selected.value)
    struct.pack_into('<I', payload, 4*word, value)
    return replace(model, parameters=[replace(p, value=bytes(payload)) if p == selected else p
                                     for p in model.parameters])


@pytest.mark.parametrize('level', (1,2,3))
def test_rdla_both_readers_bind_level_work_and_exact_typed_uploads(shell_models, level, retained_public_reader, tmp_path):
    model = shell_models[level]
    raw = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(raw, allow_dev=True)) == raw
    assert_public_roundtrip(retained_public_reader, tmp_path/'input.nwp', tmp_path/'copy.nwp', str(level), raw)
    bank, = nwp_retained.parse_ownership(model).banks
    assert bank.version == 10
    shell_parameter = next(p for p in model.parameters if p.type == shell.TYPE)
    dots_parameter = next(p for p in model.parameters if p.type == dots.TYPE)
    assert len(shell_parameter.value) == {1:10848,2:40832,3:138784}[level]
    assert len(dots_parameter.value) == 64
    assert struct.unpack_from('<2I',shell_parameter.value,8) == (bank.table,3)
    assert struct.unpack_from('<2I',dots_parameter.value,8) == (bank.table,3)
    aliases = {1:54,2:150,3:486}[level]
    assert [r.size_bytes for r in model.resources if r.name.startswith('shell_work_')] == [32*aliases]*2
    steps = {s.entry_point for s in model.shaders if 'ShellStep' in s.entry_point}
    assert steps == {f'RetainedV10ShellStep{i}CS' for i in range(1,level+1)}


@pytest.mark.parametrize('case', ('shell-owner', 'shell-ordinal', 'shell-material', 'shell-stencil', 'shell-fan',
    'dots-owner', 'dots-ordinal', 'dots-count', 'dots-reserved', 'shell-type', 'dots-type', 'owner-version',
    'shell-slot', 'dots-slot', 'scratch-size', 'scratch-parity', 'dispatch-count', 'missing-upload', 'root-slot',
    'shell-camera-role', 'dots-thread-group'))
def test_rdla_both_readers_reject_resealed_foreign_recipe_or_execution(shell_models, case, retained_public_reader, tmp_path, monkeypatch):
    model = shell_models[2]
    shell_parameter = next(p for p in model.parameters if p.type == shell.TYPE)
    dots_parameter = next(p for p in model.parameters if p.type == dots.TYPE)
    edits = {'shell-owner': (shell.TYPE,2,999), 'shell-ordinal': (shell.TYPE,3,2),
             'shell-material': (shell.TYPE,5,98), 'shell-stencil': (shell.TYPE,16+2*8+2,0xffffffff),
             'shell-fan': (shell.TYPE,len(shell_parameter.value)//4-1,0xffffffff),
             'dots-owner': (dots.TYPE,2,999), 'dots-ordinal': (dots.TYPE,3,2),
             'dots-count': (dots.TYPE,11,31), 'dots-reserved': (dots.TYPE,15,1)}
    if case in edits: model = altered_parameter(model,*edits[case])
    elif case in ('shell-type','dots-type','owner-version'):
        target, kind = {'shell-type': (shell.TYPE,'retained_geometry_recipe_v1'),
                        'dots-type': (dots.TYPE,shell.TYPE), 'owner-version': (abi.V10_TABLE_TYPE,abi.V9_TABLE_TYPE)}[case]
        model = replace(model, parameters=[replace(p,type=kind) if p.type == target else p for p in model.parameters])
    elif case in ('shell-slot','dots-slot','scratch-size'):
        target = shell_parameter.parameter_id if case == 'shell-slot' else dots_parameter.parameter_id if case == 'dots-slot' else shell.WORK_A
        model = replace(model, resources=[replace(r,**({'size_bytes':r.size_bytes-16} if case == 'scratch-size' else {'binding_slot':14}))
                                         if r.resource_id == target else r for r in model.resources])
    elif case == 'root-slot':
        root = next(r for r in model.root_signatures if r.root_signature_id == shell.ROOT)
        changed = replace(root, bindings=tuple(replace(b,slot=3) if i == 2 else b for i,b in enumerate(root.bindings)))
        model = replace(model,root_signatures=[changed if r == root else r for r in model.root_signatures])
    elif case in ('shell-camera-role','dots-thread-group'):
        model = replace(model,shaders=[replace(s,entry_point='RetainedV10CameraVS') if case == 'shell-camera-role' and s.entry_point == 'RetainedV10ShellCameraVS'
            else replace(s,thread_group_x=64) if case == 'dots-thread-group' and s.entry_point == 'RetainedV10DotsScatter15CS'
            else s for s in model.shaders])
    else:
        commands = list(model.initialization)
        if case == 'missing-upload':
            commands = [op for op in commands if not (op.opcode == 'init.upload_resource' and op.operands[0].value == dots_parameter.parameter_id)]
        elif case == 'dispatch-count':
            index = next(i for i,op in enumerate(commands) if op.opcode == 'init.dispatch' and op.operands[-1].value == 611)
            op = commands[index]
            commands[index] = replace(op,operands=(replace(op.operands[0],value=op.operands[0].value+1),*op.operands[1:]))
        else:
            index = next(i for i,op in enumerate(commands) if op.opcode == 'init.set_descriptor_table'
                         and op.operands[0].value == 2 and op.operands[-1].value == shell.WORK_B)
            op = commands[index]
            commands[index] = replace(op,operands=(*op.operands[:-1],replace(op.operands[-1],value=shell.WORK_A)))
        model = replace(model,initialization=commands)
    with pytest.raises(ValueError): nwp_retained.parse_ownership(model)
    raw = encode_invalid(model,monkeypatch)
    with pytest.raises(wire.PackageValidationError): wire.decode_package(raw,allow_dev=True)
    source = tmp_path/(case+'.nwp')
    source.write_bytes(raw)
    run = subprocess.run([str(retained_public_reader),str(source),str(tmp_path/'reject.nwp'),'roundtrip'],
                         capture_output=True,text=True,timeout=20)
    assert run.returncode == 3, (case,run.stdout,run.stderr)


def test_rdla_linked_relocation_and_source_free_reader_inventories(retained_public_reader, tmp_path):
    document,film,lowered,model = linked_composition(tmp_path/'film',shell_document)
    raw = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(raw,allow_dev=True)) == raw
    assert_public_roundtrip(retained_public_reader,tmp_path/'linked.nwp',tmp_path/'copy.nwp','linked',raw)
    banks = nwp_retained.parse_ownership(model).banks
    assert [bank.version for bank in banks] == [10,10]
    owners = {bank.table for bank in banks}
    for kind in (shell.TYPE,dots.TYPE):
        assert {struct.unpack_from('<I',p.value,8)[0] for p in model.parameters if p.type == kind} == owners
    assert len(replay.demands(document,film,model,lowered,(1920,1080))) == len(model.shaders)-1
    from nw11_build_bundle import TOOL_FILES
    from nw13_physical_film import HELPERS
    script = '''import importlib.util,pathlib,sys
root=pathlib.Path.cwd();sys.path.insert(0,str(root/'tools'))
for name in ('nw03_compiler','nw06_retained_shell_shaders','nw06_retained_composition_v12'):
    assert importlib.util.find_spec(name) is None
shared = ('nw06_retained_shell',)
for name in shared:
    assert pathlib.Path(importlib.util.find_spec(name).origin).resolve() == root/'tools'/(name+'.py')
    assert name not in sys.modules
import nwp_package,nwp_retained
raw=(root/'linked.nwp').read_bytes()
model=nwp_package.decode_package(raw,allow_dev=True)
assert nwp_package.encode_package(model)==raw
assert [b.version for b in nwp_retained.parse_ownership(model).banks]==[10,10]
assert all(name not in sys.modules for name in shared)
'''
    for owner,modules in (('nw11',TOOL_FILES),('nw13',HELPERS)):
        extracted = tmp_path/owner
        (extracted/'tools').mkdir(parents=True)
        for module in modules: shutil.copyfile(ROOT/'tools'/module,extracted/'tools'/module)
        shutil.copyfile(tmp_path/'linked.nwp',extracted/'linked.nwp')
        run = isolated(extracted,script)
        assert run.returncode == 0, (owner,run.stderr)
