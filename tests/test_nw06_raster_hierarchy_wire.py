"""Neutral RPT7 directory and presentation-domain negative controls."""

from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nwp_raster_hierarchy as wire


def neutral_table():
    # Two distinct triangles, one parent and two leaves, three placements.
    # Directory words are assembled independently from the public ABI.
    directories = [
        [(0, 60, 61, 3, 3, 2, 0, 0), (1, 62, 63, 3, 3, 3, 0, 0)],
        [(0, 0, 1, 0, 0, 0, 1, 0), (1, 1, 1, 1, 100, 2, 2, 0), (2, 1, 1, 2, 101, 1, 2, 0)],
        [(0, 0, 1, 0, 1, 0, 2, 100), (1, 1, 2, 1, 1, 2, 1, 101)],
        [(0, 0, 300, 0, 0, 12, 0, 1), (1, 1, 301, 1, 0, 14, 1, 3)],
        [(0, 300, 8, 8, 4, 85, 2, 1), (1, 301, 8, 8, 4, 85, 4, 1)],
        [(0, 2, 1, 0, 0, 0, 0, 0)],
        [(0, 200, 60, 61, 0, 3, 0, 3, 100, 0, 1, 1, 2, 50, 300, 0, 0, 0, 1, 0),
         (1, 201, 60, 61, 0, 3, 0, 3, 100, 1, 1, 3, 4, 51, 300, 0, 0, 0, 1, 0),
         (2, 202, 62, 63, 0, 3, 0, 3, 101, 0, 1, 5, 6, 52, 301, 1, 1, 1, 2, 0)],
    ]
    offsets, size = [], 144
    for index, rows in enumerate(directories):
        offsets.append(size)
        size += len(rows) * (80 if index == 6 else 32)
    header = [0x37545052, 2, size, 24, *(len(rows) for rows in directories),
              2, 1, 1920, 1080, 1024, 1024, 128, 64, 1, 2, 20, 21, 22, 23,
              *offsets, 4, 3, 0, 0]
    words = header + [value for rows in directories for row in rows for value in row]
    return struct.pack(f"<{len(words)}I", *words)


def changed(payload, index, value):
    result = bytearray(payload)
    struct.pack_into("<I", result, index * 4, value)
    return bytes(result)


def test_hierarchy_wire_has_independent_canonical_aspect_authority():
    table = wire.decode(neutral_table())
    assert len(neutral_table()) == 768 and table.header[25] == 144
    assert table.viewport == (240, 0, 1440, 1080)
    assert table.denominator == (90, 270, 24300)
    assert [wire.output_domain(w, h, (4, 3), (128, 64))[1][2]
            for w, h in ((1920, 1080), (2560, 1440), (3840, 2160))] == [24300, 2700, 24300]
    assert wire.output_domain(3839, 2159, (4, 3), (128, 64)) == ((480, 0, 2878, 2159), (2878, 4318, 12427204))
    with pytest.raises(ValueError, match="denominator"):
        wire.output_domain(3839, 2159, (3839, 2159), (128, 64))
    for aspect in ((8, 6), (0, 1), (65536, 1), (1, 65535)):
        with pytest.raises(ValueError):
            wire.output_domain(1920, 1080, aspect, (128, 64))
    for pool in ((1, 64), (128, 63), (1024, 64)):
        with pytest.raises(ValueError):
            wire.output_domain(1920, 1080, (4, 3), pool)


def test_hierarchy_wire_rejects_foreign_order_alias_and_unclosed_directories():
    payload = neutral_table()
    table = wire.decode(payload)
    proto, scene, group, material, image, light, draw = [n // 4 for n in table.header[25:32]]
    mutations = ((0, 0x36545052), (1, 1), (2, len(payload) - 4), (3, 0), (25, 128),
                 (32, 6), (34, 1), (35, 1), (15, 512), (11, 9),
                 (proto + 6, 1), (proto + 8 + 1, 60), (proto + 5, 1),
                 (scene + 8 + 1, 2), (scene + 8 + 6, 1), (scene + 8 + 4, 101),
                 (group + 5, 1), (group + 6, 1), (group + 8 + 1, 0),
                 (material + 5, 8), (material + 2, 301), (material + 6, 2),
                 (image + 5, 84), (image + 7, 0), (light + 1, 3), (light + 4, 1),
                 (draw + 20 + 1, 200), (draw + 20 + 9, 0), (draw + 40 + 2, 60),
                 (draw + 20 + 11, 1), (draw + 20 + 13, 50), (draw + 40 + 19, 1))
    for index, value in mutations:
        try:
            wire.decode(changed(payload, index, value))
        except ValueError:
            continue
        pytest.fail(f"RPT7 accepted invalid word {index}={value}")
    for broken in (payload[:143], payload[:-4], payload + bytes(4)):
        with pytest.raises(ValueError):
            wire.decode(broken)


def test_hierarchy_relocation_changes_only_closed_typed_references():
    payload = neutral_table()
    original = wire.decode(payload)
    resources = {rid: rid + 1000 for rid in original.resource_ids}
    roots = {draw.root: draw.root + 2000 for draw in original.draws}
    shaders = {sid: sid + 3000 for draw in original.draws for sid in (draw.vs, draw.ps)}
    rid, relocated = wire.relocate(payload, resources, roots, shaders)
    table = wire.decode(relocated)
    assert rid == 1024 and table.header[32:] == (4, 3, 0, 0)
    assert table.viewport == original.viewport and table.denominator == original.denominator
    assert table.header[4:19] == original.header[4:19] and table.header[25:] == original.header[25:]
    assert table.resource_ids == frozenset(resources.values())
    assert table.prototypes[1][1:3] == (1062, 1063)
    assert table.scenes[0][4] == 0 and table.scenes[1][1] == 1 and table.scenes[1][4] == 1100
    assert table.draws[-1].root == 2052 and table.draws[-1].vs == 3005
    assert table.draws[-1].prototype == 1 and table.draws[1].first_instance == 1
    for invalid in ({key: value for key, value in resources.items() if key != 62},
                    {**resources, 62: resources[60]}):
        with pytest.raises(ValueError):
            wire.relocate(payload, invalid, roots, shaders)
