"""Reusable RDL8 ordered instance, live-directory and exact binding controls."""
from dataclasses import replace
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import nw06_retained_layout as abi
import nw06_retained_composition_layout as layout
import nwp_package as nwp


def inputs():
    geometries = (layout.Geometry(12, 31, 4, 1, 1, 2), layout.Geometry(24, 7, 9, 1, 1),
                  layout.Geometry(12, 103, 2, 1, 1))
    materials = (layout.Material(31,0,0,0,0,(0,0,0),(1,1,1)),
                 layout.Material(7,0,1,1,0,(0,0,0),(1,1,1)),
                 layout.Material(103,1,2,2,1,(1,1,1),(.5,.5,-0.0)))
    batches = (layout.Batch(0,0,(0,),True), layout.Batch(1,1,(1,2,3,4,5),True),
               layout.Batch(2,2,(0,),False))
    return geometries, ((8,8,1),)*3, materials, batches, 6, 3, 5


def test_directories_keep_live_instances_source_order_and_signed_words():
    plan = layout.plan(*inputs())
    header = struct.unpack_from('<32I', plan.encode())
    assert header[:4] == (0x384c4452,8,len(plan.encode())//4,10)
    assert header[4:14] == (36,3,3,3,6,3,7,3,5,3)
    assert header[14:18] == (48,7,144,2268)
    assert header[18:24] == (32,68,92,140,164,171)
    assert header[24:] == (0,)*8
    assert plan.instances == (0,1,2,3,4,5,0)
    assert plan.geometries[1][3:7] == (36,72,36,72)
    assert plan.materials[2][10] == 0x80000000
    assert [r[abi.MATERIAL] for r in plan.draws[-3:]] == [31,7,103]
    assert [r[abi.INSTANCE_COUNT] for r in plan.draws[-3:]] == [1,5,1]
    assert plan.draws[-1][abi.STATE] == layout.POST_FRONT
    assert all(r[abi.PHASE] == 1 and r[abi.FIRST_INSTANCE] == r[abi.POSE] == r[31] == 0 for r in plan.draws)


def test_sparse_shadow_faces_and_all_phases_use_true_instance_count():
    plan = layout.plan(*inputs())
    shadows = [r for r in plan.draws if r[abi.ROLE] == abi.SHADOW_ROLE]
    assert len(shadows) == 24
    assert {r[abi.LIGHT_INDEX] for r in shadows} == {1,3}
    for row in plan.draws:
        assert row[abi.INSTANCE_COUNT] == (5 if row[layout.BATCH] == 1 else 1)
        assert row[abi.VERTEX_COUNT] == 144
        if row[abi.ROLE] == abi.SHADOW_ROLE:
            assert row[abi.TARGET_DEPTH] == 40+(6 if row[abi.LIGHT_INDEX] == 3 else 0)+row[abi.FACE]
    assert [r[layout.BATCH] for r in plan.draws if r[abi.ROLE] == abi.LIGHT_ROLE] == [0,1]*3


def test_table_root_registers_and_serialized_kinds_match_all_stages():
    roles = layout.roots(layout.plan(*inputs()))
    assert len({r.id for r in roles}) == len(roles)
    for root in roles:
        bindings = tuple(nwp.RootBinding(n,u,s,0,p) for p,(n,u,s,_) in enumerate(root.bindings))
        flags, errors = [], []
        blob = nwp.make_root_signature_blob(root.family, bindings, {'time':1}, flags=int(root.graphics))
        parameters, ranges = nwp._decode_root_signature_blob(blob, errors, flags)
        assert not errors and flags == [int(root.graphics)]
        assert all(p[1] == 0 for p in parameters)
        for binding in bindings:
            if binding.name == 'draw_table':
                assert binding.slot == 8 and binding.space == 0
                assert binding.root_parameter == (0 if root.id == 50 else 2 if root.id == 51 else 1)
                p = parameters[binding.root_parameter]
                assert p[0] == 0 and p[3] == 1 and ranges[p[2]] == (0,1,8,0,0)
        assert sum(p[4] if p[0] == 1 else 1 for p in parameters) <= 9 <= nwp.MAX_ROOT_SIGNATURE_DWORD_COST
    geometry = next(r for r in roles if r.id == 51)
    assert geometry.bindings[3] == ('geometry_recipe','srv',0,0)


@pytest.mark.parametrize('mutation', ['unused_geometry','unused_image','unused_model','unlit_caster',
    'wrong_material','bad_sampler','shadow_mask','too_many_instances'])
def test_reject_dead_owners_and_malformed_batch_roles(mutation):
    geo, images, materials, batches, models, lights, shadow = inputs()
    if mutation == 'unused_geometry': geo += (replace(geo[0]),)
    if mutation == 'unused_image': images += ((2,2,1),)
    if mutation == 'unused_model': models += 1
    if mutation == 'unlit_caster': batches = (*batches[:2],replace(batches[2],casts_shadow=True))
    if mutation == 'wrong_material': batches = (replace(batches[0],material=1),*batches[1:])
    if mutation == 'bad_sampler': materials = (replace(materials[0],sampler=2),*materials[1:])
    if mutation == 'shadow_mask': shadow = 8
    if mutation == 'too_many_instances': batches = (replace(batches[0],models=(0,)*33),*batches[1:])
    with pytest.raises(ValueError): layout.plan(geo,images,materials,batches,models,lights,shadow)


def test_triangle_work_charges_multiplicity_and_table_does_not_raise_draw_cap():
    geo, images, materials, batches, models, lights, shadow = inputs()
    expanded = (batches[0],*(replace(batches[1],models=(m,)) for m in batches[1].models),batches[2])
    with pytest.raises(ValueError, match='capacity'):
        layout.plan(geo,images,materials,expanded,models,lights,7)
    compact = layout.plan(geo,images,materials,batches,models,lights,7)
    assert compact.header[4] == 48
    assert compact.header[17] == 3060


def test_image_capacity_accounts_for_packed_mips_and_both_work_buffers():
    geo, _, materials, batches, models, lights, shadow = inputs()
    layout.plan(geo,((1024,1024,1),)*3,materials,batches,models,lights,shadow)
    with pytest.raises(ValueError, match='image capacity'):
        layout.plan(geo,((1024,1024,1),)*3+((2,2,1),),materials,batches,models,lights,shadow)
