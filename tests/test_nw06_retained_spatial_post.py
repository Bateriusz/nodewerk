"""Neutral retained spatial-post source, wire, and isolated delivery contracts."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
import struct
import subprocess

import pytest

import nw06_retained
import nw06_retained_layout as abi
import nwp_package as wire
import nwp_retained
import nwp_retained_spatial as spatial
import retained_sampling_shader_verify as replay
from retained_composition_cases import linked_composition
from retained_shell_cases import shell_document
from test_nw06_groups_delivery import isolated
from test_nw06_raster_package import encode_invalid
from test_nw06_retained_shell_package import altered_parameter
from test_nw06_retained_wire import assert_public_roundtrip, retained_public_reader, standalone

ROOT = Path(__file__).resolve().parents[1]


def spatial_document():
    document = shell_document()
    render = document.nodes['render']
    render.version = '15.0.0'
    render.params['spatial_post'] = [json.dumps(dict(
        version=1, color_tint_rgb8=[96, 91, 87], color_gain_rgb8=[64, 65, 66],
        blur_radius_f32='410e6666', blur_amplify_f32='40800000', blur_max_stages=4,
        merge_gain_rgb8=[64, 61, 58]))]
    return document


def test_rsp1_canonical_precision_and_zero_radius():
    control = spatial.Control(0x410e6666, 0x40800000, 4, 0x606060, 0x404040, 0x404040)

    def plan(radius):
        return spatial.Bank.plan(166, 10, (1024, 512), (1024, 512), replace(control, radius=radius))

    selected = plan(control.radius)
    assert tuple((s.radius, s.weight, s.exponent) for s in selected.stages) == (
        (0x3f0e6666, 64, 34), (0x3f8e6666, 64, 33), (0x400e6666, 64, 32), (0x408e6666, 255, 31))
    payload = selected.encode()
    assert len(payload) == 196736 and spatial.decode(payload) == selected
    assert sha256(payload[128:]).hexdigest() == '003fdf2912355c2e8ca08194ef5ffb811f2e69c366fe56a52193dc5144d519d6'
    assert plan(0x2e800000).stages[0].exponent == 46
    for rejected in (0x2e000000, 0x2e7fffff, 0x2e800001, 0x80000000, 1, 0x00800000, 0x7f800000):
        with pytest.raises(ValueError):
            plan(rejected)
    zero = plan(0)
    assert len(zero.stages) == 1 and (zero.stages[0].weight, zero.stages[0].exponent) == (255, 0)
    assert next(zero.rows(0)) == (0, 1, 0, 0)
    assert (zero.final_blur, zero.final_merge) == (spatial.WORK_B, spatial.WORK_A)


def test_rdlb_preserves_graphics_source_abi_and_binds_partial_post():
    old = shell_document()
    modern = spatial_document()
    extents = (37, 18)
    previous = nw06_retained.lower_program(old, extent=extents)
    updated = nw06_retained.lower_program(modern, extent=extents)
    old_shaders = {s.shader_id: (s.root_signature_id, s.generated.hlsl, s.generated.entry_point)
                   for s in previous.shaders if s.shader_id != 900}
    new_shaders = {s.shader_id: (s.root_signature_id, s.generated.hlsl, s.generated.entry_point)
                   for s in updated.shaders if s.shader_id not in range(880, 901)}
    assert old_shaders == new_shaders
    parameter = next(p for p in updated.parameters if p.type == spatial.TYPE)
    bank = spatial.decode(parameter.value)
    assert bank.active == (36, 18) and bank.storage == (128, 64) and bank.final_merge == spatial.WORK_B
    new_planes = tuple(r for r in updated.resources if r.resource_id in (spatial.WORK_A, spatial.WORK_B))
    assert [(p.width, p.height, p.usage) for p in new_planes] == [(128, 64, 'uav_srv')] * 2
    root = next(r for r in updated.roots if r.root_signature_id == 99)
    assert [(b.name, b.slot) for b in root.bindings] == [('time', 0), ('color', 1), ('output', 0)]
    merge = next(op for op in updated.frame_body if op.opcode == 'frame.dispatch' and op.operands[-1].value == 889)
    assert [a.value for a in merge.operands] == [5, 3, 1, 889]


def test_rdlb_both_readers_reject_resealed_post_table_and_schedule(retained_public_reader, tmp_path, monkeypatch):
    model = standalone(document=spatial_document())
    data = wire.encode_package(model)
    assert_public_roundtrip(retained_public_reader, tmp_path/'direct.nwp', tmp_path/'direct-copy.nwp', 'RDLB', data)
    parameter = next(p for p in model.parameters if p.type == spatial.TYPE)
    bank = spatial.decode(parameter.value)
    word = bank.axis_start//4 + 2
    fraction, = struct.unpack_from('<I', parameter.value, word*4)
    mutated_frame = list(model.frame)
    index = next(i for i,op in enumerate(mutated_frame)
                 if op.opcode == 'frame.dispatch' and op.operands[-1].value == 881)
    command = mutated_frame[index-2]
    mutated_frame[index-2] = replace(command, operands=(*command.operands[:-1], replace(command.operands[-1],value=23)))
    malformed = {
        'range-valid-remainder': altered_parameter(model, spatial.TYPE, word, fraction ^ 1),
        'foreign-owner': altered_parameter(model, spatial.TYPE, 4, 999),
        'foreign-table-reference': altered_parameter(model, abi.V11_TABLE_TYPE, 30, 999),
        'stage-offset': altered_parameter(model, spatial.TYPE, 19, bank.stage_fields(0)[3] + 4),
        'wrong-alternate-target': replace(model, frame=mutated_frame),
    }
    for case, changed in malformed.items():
        with pytest.raises(ValueError):
            nwp_retained.parse_ownership(changed)
        raw = encode_invalid(changed, monkeypatch)
        with pytest.raises(wire.PackageValidationError):
            wire.decode_package(raw, allow_dev=True)
        source = tmp_path/(case + '.nwp')
        source.write_bytes(raw)
        run = subprocess.run([str(retained_public_reader),str(source),str(tmp_path/'rejected.nwp'),'roundtrip'],
                             capture_output=True,text=True,timeout=20)
        assert run.returncode == 3, (case, run.stderr)


def test_rdlb_relocation_and_source_free_reader_closure(retained_public_reader, tmp_path):
    from nw11_build_bundle import TOOL_FILES
    from nw13_physical_film import HELPERS
    from nw06_retained_composition_program import fingerprint_entries
    from production_distribution import _verified_composition_fingerprints

    document,film,lowered,model = linked_composition(tmp_path/'film', spatial_document)
    raw = wire.encode_package(model)
    assert_public_roundtrip(retained_public_reader,tmp_path/'linked.nwp',tmp_path/'linked-copy.nwp','linked RDLB',raw)
    owners = {b.table for b in nwp_retained.parse_ownership(model).banks if b.version == 11}
    parameters = [p for p in model.parameters if p.type == spatial.TYPE]
    assert len(parameters) == len(owners) == 2
    assert {spatial.decode(p.value).owner for p in parameters} == owners
    assert len(replay.demands(document,film,model,lowered,(1920,1080))) == len(model.shaders)-1
    assert fingerprint_entries(model.parameters) == _verified_composition_fingerprints(model.parameters)
    script = '''import importlib.util,pathlib,sys
root=pathlib.Path.cwd();sys.path.insert(0,str(root/'tools'))
for name in ('nw03_compiler','nw06_retained_spatial_shaders'):
    assert importlib.util.find_spec(name) is None
import nwp_package,nwp_retained
raw=(root/'linked.nwp').read_bytes()
model=nwp_package.decode_package(raw,allow_dev=True)
assert nwp_package.encode_package(model)==raw
assert [b.version for b in nwp_retained.parse_ownership(model).banks]==[11,11]
'''
    for owner,modules in (('nw11',TOOL_FILES),('nw13',HELPERS)):
        extracted = tmp_path/owner
        (extracted/'tools').mkdir(parents=True)
        for module in modules:
            shutil.copyfile(ROOT/'tools'/module, extracted/'tools'/module)
        shutil.copyfile(tmp_path/'linked.nwp', extracted/'linked.nwp')
        run = isolated(extracted, script)
        assert run.returncode == 0, (owner, run.stderr)
