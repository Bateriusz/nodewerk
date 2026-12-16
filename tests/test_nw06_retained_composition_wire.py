"""RDL8 typed directories, exact roots, ownership and portable C++ parity.

These structural packages neither compile shaders nor exercise a GPU. Native
source replay and ordinary player acceptance have separate engineering gates.
"""
from dataclasses import replace
from pathlib import Path
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import nw05_schedule as schedule
import nw06_retained_layout as abi
import nw06_retained_composition_layout as layout
import nwp_package as wire
import nwp_retained
import nwp_retained_v8 as composition
import nwp_retained_geometry_recipe as geometry
from retained_composition_wire_cases import make_model, mutations, relocated, linked_return
from test_nw06_raster_package import encode_invalid, op
from test_nw06_retained_wire import assert_public_roundtrip, retained_public_reader


@pytest.fixture(scope='module')
def models():
    return {name:make_model(mask,casters,four) for name,mask,casters,four in (
        ('mixed',5,True,True),('no-shadows',0,True,True),('empty-casters',5,False,True),('one-owner',7,True,False))}


def parameter(model):
    return next(p for p in model.parameters if p.type == layout.TABLE_TYPE)


def changed_word(model,index,value):
    table = parameter(model); data = bytearray(table.value)
    struct.pack_into('<I',data,4*index,value)
    return replace(model,parameters=[replace(p,value=bytes(data)) if p == table else p for p in model.parameters])


def rejected_by_both(name,model,reader,tmp_path,monkeypatch,mode='roundtrip'):
    with pytest.raises(ValueError): nwp_retained.parse_ownership(model)
    raw = encode_invalid(model,monkeypatch)
    valid,diagnostics = wire.validate_package_bytes(raw)
    descriptor = name in {'table-slot0','table-space1','table-combined','recipe-slot0','recipe-space1'}
    expected = 'package_resource_binding_contract' if descriptor else 'package_retained_schedule'
    assert not valid and expected in {d['code'] for d in diagnostics}, (name,diagnostics)
    source = tmp_path/(name+'.nwp'); source.write_bytes(raw)
    result = subprocess.run([str(reader),str(source),str(tmp_path/'rejected.nwp'),mode],
                            capture_output=True,text=True,timeout=20)
    assert result.returncode == 3 and expected in result.stderr, (name,result.stderr)


@pytest.mark.parametrize('name',('mixed','no-shadows','empty-casters','one-owner'))
def test_rdl8_both_public_readers_keep_live_mixed_banks(models,name,retained_public_reader,tmp_path):
    model = models[name]
    raw = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(raw)) == raw
    bank, = nwp_retained.parse_ownership(model).banks
    shape = composition.read_header(parameter(model).value)
    assert bank.version == 8 and len(bank.rows) == shape.header[4]
    assert (shape.header[5:9],shape.batches[0][4],shape.instances[:5]) == (
        (1,1,1,5) if name == 'one-owner' else (4,4,4,8),5,(0,1,2,3,4))
    assert shape.materials[0][5] == 0x80000000  # authored negative zero survives.
    assert {p.ordinal for p in (geometry.decode(p,static_group=True,
        composition_owner=geometry.CompositionOwner(bank.table,shape.header[5]))
        for p in model.parameters if p.type in geometry.wire.TYPES)} == set(range(shape.header[5]))
    if name == 'empty-casters':
        assert not any(row.role == abi.SHADOW_ROLE for row in bank.rows)
        assert not any(r.root_signature_id == 81 for r in model.root_signatures)
        assert sum(op.opcode == 'frame.set_render_targets' for op in model.frame) == 13
    assert_public_roundtrip(retained_public_reader,tmp_path/'input.nwp',tmp_path/'roundtrip.nwp',name,raw)


@pytest.fixture(scope='module')
def hostile(models):
    return dict(mutations(models['mixed']))


@pytest.mark.parametrize('name',(
    'table-slot0','table-space1','table-combined','recipe-slot0','recipe-space1','recipe-old-family',
    'missing-table-barrier','duplicate-table-upload','recipe-owner','recipe-ordinal','deformed-entry-mismatch',
    'draw-material-ordinal','draw-instance-count','draw-legacy-state','draw-future-state','work-resource-alias',
    'geometry-resource-alias','root-table-register','root-recipe-register'))
def test_rdl8_both_readers_reject_resealed_wrong_ownership(hostile,name,retained_public_reader,tmp_path,monkeypatch):
    rejected_by_both(name,hostile[name],retained_public_reader,tmp_path,monkeypatch)


@pytest.mark.parametrize('name',(
    'word-count','owner','draw-cap','geometry-count','model-count','shadow-mask','caster-mask','placements',
    'view-work','submitted-work','offset','reserved','span','recipe-version','image-branch','material-nan',
    'material-subnormal','lit-front-cull','unlit-caster','dead-model','palette-range','reserved-row'))
def test_rdl8_directories_reject_foreign_roles_and_wrong_costs(models,name,retained_public_reader,tmp_path,monkeypatch):
    model = models['mixed']; h = composition.read_header(parameter(model).value).header
    edits = {'word-count':(2,h[2]-1),'owner':(3,11),'draw-cap':(4,81),'geometry-count':(5,5),
        'model-count':(8,9),'shadow-mask':(12,8),'caster-mask':(13,1),'placements':(15,2049),
        'view-work':(16,131073),'submitted-work':(17,262145),'offset':(18,33),'reserved':(24,1),
        'span':(h[18]+3,1),'recipe-version':(h[18]+2,3),'image-branch':(h[19]+6,2),
        'material-nan':(h[20]+5,0x7fc00000),'material-subnormal':(h[20]+5,1),
        'lit-front-cull':(h[20]+4,1),'unlit-caster':(h[21]+2*8+5,1),
        'dead-model':(h[22]+h[10]-1,0),'palette-range':(h[22],h[8]),'reserved-row':(h[23]+31,1)}
    rejected_by_both(name,changed_word(model,*edits[name]),retained_public_reader,tmp_path,monkeypatch)


@pytest.mark.parametrize('root_id,table_index',((50,0),(51,2),(80,1)))
@pytest.mark.parametrize('change',('version2','flags','visibility','kind','range-count','register','space','offset'))
def test_rdl8_root_table_kind_slot_space_are_exact(models,root_id,table_index,change,retained_public_reader,tmp_path,monkeypatch):
    model = models['mixed']
    root = next(r for r in model.root_signatures if r.root_signature_id == root_id)
    blob = bytearray(root.blob); payload = 44
    at = payload+24+12*table_index
    data = payload+struct.unpack_from('<I',blob,at+8)[0]
    ranges = payload+struct.unpack_from('<I',blob,data+4)[0]
    offset,value = {'version2':(payload,2),'flags':(payload+20,int(root_id != 80)),
        'visibility':(at+4,1),'kind':(at,3),'range-count':(data,2),'register':(ranges+8,0),
        'space':(ranges+12,1),'offset':(ranges+16,1)}[change]
    struct.pack_into('<I',blob,offset,value)
    model = replace(model,root_signatures=[replace(r,blob=bytes(blob)) if r == root else r for r in model.root_signatures])
    rejected_by_both(f'root{root_id}-{change}',model,retained_public_reader,tmp_path,monkeypatch)


def test_rdl8_recipe_owner_context_does_not_change_standalone_limits(models):
    model = models['mixed']; header = composition.read_header(parameter(model).value).header
    context = geometry.CompositionOwner(header[3],header[5])
    for p in model.parameters:
        if p.type not in geometry.wire.TYPES: continue
        actual = geometry.decode(p,static_group=True,composition_owner=context)
        if actual.ordinal < 2:
            legacy = geometry.decode(p,static_group=True)
            assert (legacy.owner,legacy.ordinal,legacy.deformed) == (actual.owner,actual.ordinal,actual.deformed)
            assert {name:tuple(rows) for name,rows in legacy.tables.items()} == {
                name:tuple(rows) for name,rows in actual.tables.items()}
        else:
            with pytest.raises(ValueError,match='header ordinal'): geometry.decode(p,static_group=True)
        for invalid in (geometry.CompositionOwner(header[3]+1,header[5]),geometry.CompositionOwner(header[3],5)):
            with pytest.raises(ValueError,match='owner context'):
                geometry.decode(p,static_group=True,composition_owner=invalid)


def test_rdl8_relocation_preserves_scalar_ordinals_rgb_and_all_typed_references(models,retained_public_reader,tmp_path):
    model = models['mixed']; relocated_model = relocated(model,10000)
    old = composition.read_header(parameter(model).value)
    new = composition.read_header(parameter(relocated_model).value)
    assert old.header[:3] == new.header[:3] and old.header[4:] == new.header[4:]
    assert new.header[3] == old.header[3]+10000
    assert (old.materials,old.batches,old.instances) == (new.materials,new.batches,new.instances)
    for a,b in zip(old.geometries,new.geometries,strict=True):
        assert a[:1]+a[2:] == b[:1]+b[2:] and b[1] == a[1]+10000
    for a,b in zip(old.images,new.images,strict=True):
        assert a[:1]+a[4:] == b[:1]+b[4:] and b[1:4] == tuple(v+10000 for v in a[1:4])
    bank, = nwp_retained.parse_ownership(relocated_model).banks
    assert bank.table == new.header[3]
    raw = wire.encode_package(relocated_model)
    assert_public_roundtrip(retained_public_reader,tmp_path/'input.nwp',tmp_path/'roundtrip.nwp','relocated',raw)


def test_rdl8_linked_reentry_keeps_cached_inputs_and_rejects_donor_bank(models,retained_public_reader,tmp_path,monkeypatch):
    model = linked_return(models['mixed'],models['no-shadows'])
    proof = nwp_retained.parse_ownership(model)
    assert len(proof.banks) == 2 and len(proof.body_spans) == 3
    assert proof.banks[0].resources.isdisjoint(proof.banks[1].resources)
    bodies = [tuple(model.frame[a:b]) for a,b in proof.body_spans]
    assert bodies[0] == bodies[2] and bodies[0] != bodies[1]
    logical = schedule.build_logical_schedule(model,frames_in_flight=2)
    planned = {r.resource_id:r for r in logical.resources}
    first = proof.banks[0]
    h = composition.read_header(parameter(models['mixed']).value)
    for rid in (first.table,12,13,*(row[1] for row in h.images),*(row[1] for row in h.geometries)):
        assert planned[rid].lifetime.persistent and not planned[rid].alias_eligible
    source = tmp_path/'linked.nwp'; source.write_bytes(encode_invalid(model,monkeypatch))
    result = subprocess.run([str(retained_public_reader),str(source),str(tmp_path/'unused.nwp'),'ownership-only'],
                            capture_output=True,text=True,timeout=20)
    assert result.returncode == 0, result.stderr
    allocation = {row[0]:row[1:] for row in (list(map(int,line.split())) for line in result.stdout.splitlines())}
    last_begin,last_end = proof.body_spans[-1]
    last_draw = max(i for i in range(last_begin,last_end) if model.frame[i].opcode == 'frame.execute_indirect')
    assert allocation[12][1:] == [last_draw,0] and allocation[13][1:] == [last_draw,0]
    assert allocation[first.table][1] >= last_begin and allocation[first.table][2] == 0
    frame = list(model.frame)
    at = next(i for i in range(last_begin,last_end) if frame[i].opcode == 'frame.set_graphics_descriptor_table'
              and frame[i].operands[-1].value == first.table)
    operands = list(frame[at].operands); operands[-1] = replace(operands[-1],value=proof.banks[1].table)
    frame[at] = replace(frame[at],operands=tuple(operands))
    rejected_by_both('donor-table-reentry',replace(model,frame=frame),retained_public_reader,tmp_path,monkeypatch,'ownership-only')

