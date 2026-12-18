"""Neutral RDL7 span, shadow-mask and source-order contract checks."""
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nw06_retained_layout as abi
import nw06_retained_surface_layout as surface


@pytest.mark.parametrize("light_count,shadow_mask,casters", [(1, 0, 0), (4, 10, 0), (4, 10, 1), (4, 10, 3)])
def test_sparse_shadow_rows_and_owned_prototype_spans(light_count, shadow_mask, casters):
    triangles = (12, 24, 48, 80)
    ranges = ((36, 7, 0), (72, 4, 3))
    batches = ((2, 9, 1, 0), (3, 5, 3, 0), (3, 1, 2, 1))
    rows = surface.draw_rows(ranges, triangles, batches, light_count, shadow_mask, casters)
    assert len(rows) == 6*shadow_mask.bit_count()*casters.bit_count()+2*light_count+4+len(batches)
    starts = (0, 36, 108, 252)
    for ordinal, row in enumerate(rows):
        prototype = row[surface.PROTOTYPE]
        assert row[abi.DRAW_ID] == row[abi.ORDER] == ordinal
        assert (row[abi.FIRST_INDEX], row[abi.INDEX_COUNT]) == (starts[prototype], 3*triangles[prototype])
        assert (row[abi.FIRST_VERTEX], row[abi.VERTEX_COUNT], row[abi.POSE], row[abi.FIRST_INSTANCE]) == (0, 492, 0, 0)
    shadows = rows[:6*shadow_mask.bit_count()*casters.bit_count()]
    for row in shadows:
        light = row[abi.LIGHT_INDEX]-1
        assert shadow_mask & (1 << light)
        assert row[abi.TARGET_DEPTH] == 40+6*(shadow_mask & ((1 << light)-1)).bit_count()+row[abi.FACE]
    assert [row[abi.MATERIAL] for row in rows[-3:]] == [9, 5, 1]
    assert [row[abi.STATE] for row in rows[-3:]] == [abi.OPAQUE, 0x108, 0x108]
    assert [row[abi.IMAGE] for row in rows[-2:]] == [23, 26]
    assert [row[surface.BATCH] for row in rows[-3:]] == [0, 1, 2]
    assert all(row[surface.BATCH] == abi.UINT_MAX for row in rows[:-3])
    roots = surface.roots(light_count, shadow_mask, casters)
    root_ids = [root.id for root in roots]
    assert len(root_ids) == len(set(root_ids))
    assert (54 in root_ids) == bool(shadow_mask and casters)
    for light in range(light_count):
        root = next(r for r in roots if r.id == surface.light_root(light, shadow_mask))
        assert len(root.bindings) == (8 if shadow_mask & (1 << light) else 2)
    data = surface.table_bytes(rows, ((8, 8, 1),)*4, triangles, 3, light_count, shadow_mask, casters, 6)
    header = struct.unpack_from("<32I", data)
    assert len(data) == 128+128*len(rows)
    assert header[20:28] == (*triangles, casters, 6, sum(triangles),
                            sum(r[abi.INDEX_COUNT]//3*r[abi.INSTANCE_COUNT] for r in rows))
    assert header[28:] == (0, 0, 0, 0)


def test_surface_table_rejects_reachable_draw_overflow():
    rows = surface.draw_rows(((3, 1, 0), (3, 2, 0)), (1, 1, 48, 80),
        ((2, 3, 1, 0),)*11+((3, 4, 1, 0),), 8, 15, 3)
    assert len(rows) == 80
    assert len(surface.table_bytes(rows, ((8, 8, 1),)*4, (1, 1, 48, 80), 12, 8, 15, 3, 12)) == 10368
    with pytest.raises(ValueError, match="draw capacity"):
        surface.table_bytes((*rows, rows[-1]), ((8, 8, 1),)*4, (1, 1, 48, 80), 12, 8, 15, 3, 12)
