"""Bounded CFA1 mask sharing through the Python and public C++ NWP readers.

Expanded-mask fixtures isolate atlas storage from rasterization. The shipping
tests separately export the actual public Theta source at all three extents.
Synthetic DXIL in these tests proves format admission, never GPU execution.
"""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp
from test_nw20_cue_package_wire import _exercise_readers, _wire_test_packages


HEADER = struct.Struct("<7I")
ROW = struct.Struct("<7I2fI")
QHD = (2560, 1440)


def atlas_rows(film, extent):
    """Expand authored rows independently of the atlas allocation policy."""
    rows = [(title.start, title.end, title.fade_in, title.fade_out,
             *composition.title_output_pixels(title, extent)) for title in film.titles]
    if film.credit is not None:
        rows.append((film.score_end, film.end, 0., 1., *whole.credit_mask(film.credit)))
    return rows


def pack_atlas(rows, extent, *, score=12000, end=None, aliases=None):
    """Independent original CFA1 serializer, with explicit test-only aliases."""
    end = score if end is None else end
    count = len(rows) - int(end > score)
    header = HEADER.pack(0x31414643, count, score, end, count, *extent)
    base = len(header) + len(rows) * ROW.size
    metadata, payload, offsets = [], bytearray(), []
    for index, (begin, stop, fade_in, fade_out, rect, mask) in enumerate(rows):
        word = offsets[aliases[index]] if aliases and index in aliases else (base + len(payload)) // 4
        offsets.append(word)
        metadata.append(ROW.pack(begin, stop, *rect, word, fade_in, fade_out, 0))
        if not aliases or index not in aliases:
            payload.extend(mask)
            payload.extend(bytes((-len(mask)) % 4))
    return header + b"".join(metadata) + payload


def expanded_fixture(monkeypatch, rows, *, score=12000, end=None, credit=None):
    """Supply already rasterized independent inputs to the ordinary builder."""
    titles = tuple(SimpleNamespace(node=index, start=begin, end=stop, fade_in=fade_in, fade_out=fade_out)
                   for index, (begin, stop, fade_in, fade_out, _, _) in enumerate(rows))
    monkeypatch.setattr(composition, "title_output_pixels", lambda title, _: rows[title.node][4:])
    return SimpleNamespace(titles=titles, score_end=score, end=score if end is None else end, credit=credit)


def repeated_rows(width, height, count, *, value=255):
    mask = bytes([value]) * (width * height)
    return [(100 * index, 100 * index + 90, 0., 1., (0, 0, width, height), mask)
            for index in range(count)]


def set_row_word(atlas, index, field, value):
    changed = bytearray(atlas)
    struct.pack_into("<I", changed, HEADER.size + ROW.size * index + field * 4, value)
    return bytes(changed)


def test_atlas_preserves_unshared_bytes_until_expanded_masks_exceed_bound(monkeypatch):
    # Even repeated masks retain their original separately allocated bytes at
    # FHD and whenever the expanded padded allocation fits the existing bound.
    for extent, rows in (((1920, 1080), repeated_rows(1920, 1080, 3)),
                         (QHD, repeated_rows(2560, 1440, 2)),
                         ((3840, 2160), repeated_rows(3840, 2160, 1))):
        film = expanded_fixture(monkeypatch, rows)
        expected = pack_atlas(rows, extent)
        assert len(expected) <= nwp.MAX_BLOB_BYTES
        assert whole.overlay_atlas(film, extent) == expected
        assert nwp._film_overlay_clock(expected) == (12000, 12000, *extent)

    # FHD remains bounded even if exact sharing could make an oversized atlas
    # fit; storage reuse belongs only to expanded profiles that need it.
    rows = repeated_rows(1920, 1080, 5)
    film = expanded_fixture(monkeypatch, rows)
    assert len(pack_atlas(rows, (1920, 1080))) > nwp.MAX_BLOB_BYTES
    with pytest.raises(ValueError, match="atlas.*bound"):
        whole.overlay_atlas(film, (1920, 1080))

    # A legacy coda keeps the same historical serialization and zero padding.
    rows = [(0, 9000, .1, .9, (11, 12, 5, 1), b"\x01\x02\x03\x04\x05")]
    film = expanded_fixture(monkeypatch, rows, end=13000, credit="A")
    expected = pack_atlas(atlas_rows(film, (1920, 1080)), (1920, 1080), end=13000)
    assert whole.overlay_atlas(film) == expected
    assert nwp._film_overlay_clock(expected) == (12000, 13000, 1920, 1080)


def test_atlas_aliases_preserve_source_masks_cues_and_first_allocation(monkeypatch):
    # Equal-sized rectangles with the same bytes but different shapes must
    # remain distinct. A same-shape mask with different bytes also owns space.
    # Six rows exceed 8 MiB unshared; their three actual allocations fit.
    size = 2560 * 1080
    a, b = bytearray(b"\xff" * size), bytearray(b"\x7f" * size)
    masks = [(0, 0, 2560, 1080, a), (320, 0, 1920, 1440, a), (0, 300, 2560, 1080, b)]
    rows = [(100 * i, 100 * i + 90, .125, .875, values[:4], values[4])
            for i, values in enumerate(masks * 2)]
    film = expanded_fixture(monkeypatch, rows)
    expected = pack_atlas(rows, QHD, aliases={3: 0, 4: 1, 5: 2})
    assert len(pack_atlas(rows, QHD)) > nwp.MAX_BLOB_BYTES >= len(expected)
    atlas = whole.overlay_atlas(film, QHD)
    assert atlas == expected
    assert nwp._film_overlay_clock(atlas) == (12000, 12000, *QHD)
    offsets = []
    for index, (begin, stop, fade_in, fade_out, rect, mask) in enumerate(rows):
        row = ROW.unpack_from(atlas, HEADER.size + ROW.size * index)
        assert row[:6] == (begin, stop, *rect)
        assert row[7:] == (fade_in, fade_out, 0)
        assert atlas[row[6] * 4:row[6] * 4 + len(mask)] == mask
        offsets.append(row[6])
    assert offsets[:3] == sorted(set(offsets))
    assert offsets[3:] == offsets[:3]

    # No dimensions-only or partial-byte reuse may rescue distinct masks.
    distinct = [(0, 90, 0., 1., (0, 0, 2560, 1080), bytes([v]) * size) for v in range(4)]
    film = expanded_fixture(monkeypatch, distinct)
    with pytest.raises(ValueError, match="atlas.*bound"):
        whole.overlay_atlas(film, QHD)


def replace_package_atlas(model, atlas, monkeypatch):
    """Reseal all sections; only malformed test encodes bypass admission."""
    changed = replace(model,
        resources=[replace(r, size_bytes=len(atlas)) if r.resource_id == whole.ATLAS else r
                   for r in model.resources],
        parameters=[replace(p, value=atlas, component_count=len(atlas) // 4)
                    if p.type == "film_overlay_v1" else p for p in model.parameters])
    with monkeypatch.context() as encoder:
        encoder.setattr(nwp, "validate_package_model", lambda *_args, **_kwargs: [])
        return nwp.encode_package(changed)


def test_atlas_aliases_reject_malformed_regions_in_both_public_readers(tmp_path, monkeypatch):
    # One compile invokes the actual public C++ DecodePackage for every
    # checksummed case. The surrounding scenes, score and command program use
    # the existing structural whole-film fixture, never a private atlas shim.
    qhd, _ = _wire_test_packages(tmp_path, monkeypatch, high_profiles=True)
    model = nwp.decode_package(qhd, allow_dev=True)
    rows = repeated_rows(*QHD, 3)
    shared = pack_atlas(rows, QHD, aliases={1: 0, 2: 0})
    two = [rows[0], (*rows[1][:5], b"\x7f" * (QHD[0] * QHD[1])), rows[2]]
    two_allocations = pack_atlas(two, QHD, aliases={2: 0})
    first, second = (ROW.unpack_from(two_allocations, HEADER.size + ROW.size * i)[6] for i in (0, 1))

    small = (0, 90, 0., 1., (0, 0, 5, 1), b"\x01\x02\x03\x04\x05")
    padded_rows = [small, *rows, small]
    padded = pack_atlas(padded_rows, QHD, aliases={2: 1, 3: 1, 4: 0})
    padded_first = ROW.unpack_from(padded, HEADER.size)[6]
    nonzero_padding = bytearray(padded)
    nonzero_padding[padded_first * 4 + 5] = 1
    shape_rows = repeated_rows(2560, 1080, 4)
    shapes = pack_atlas(shape_rows, QHD, aliases={1: 0, 2: 0, 3: 0})
    reshaped = set_row_word(set_row_word(shapes, 2, 4, 1920), 2, 5, 1440)
    coda_rows = [*rows[:2], (12000, 13000, 0., 1., rows[2][4], rows[2][5])]
    wrong_allocation = set_row_word(two_allocations, 2, 6, second)
    # This counterfactual allocation wraps below 8 MiB in uint32 arithmetic.
    # The compact actual atlas is small; admitting it requires a wider sum.
    many_rows = [rows[0]] * 1166
    virtual_bytes = HEADER.size + len(many_rows) * (ROW.size + QHD[0] * QHD[1])
    assert virtual_bytes > 0xFFFFFFFF and virtual_bytes % (1 << 32) < nwp.MAX_BLOB_BYTES
    wide_total = pack_atlas(many_rows, QHD, aliases={index: 0 for index in range(1, len(many_rows))})

    valid = {
        "expanded_exact_alias": shared,
        "expanded_two_allocations": two_allocations,
        "expanded_zero_padded_allocation": padded,
        "expanded_shape_control": shapes,
        "expanded_virtual_bytes_above_uint32": wide_total,
        # Source identity is a separate gate: a prior allocated region of the
        # same shape is format-valid even when it contains different pixels.
        "valid_format_wrong_source_mask": wrong_allocation,
    }
    invalid = {
        "alias_metadata": set_row_word(shared, 2, 6, 1),
        "alias_interior": set_row_word(two_allocations, 2, 6, first + 1),
        "alias_padded_tail": set_row_word(padded, 4, 6, padded_first + 1),
        "alias_forward": set_row_word(two_allocations, 0, 6, second),
        "alias_changed_shape": reshaped,
        "first_allocation_gap": set_row_word(two_allocations, 0, 6, first + 1),
        "allocation_nonzero_padding": bytes(nonzero_padding),
        "unclaimed_trailing_words": shared + bytes(4),
        "truncated_mask": shared[:-4],
        "alias_fitting_expanded": pack_atlas(repeated_rows(1024, 1024, 3), QHD, aliases={1: 0, 2: 0}),
        "alias_fhd_overflow": pack_atlas(repeated_rows(1920, 1080, 5), (1920, 1080),
                                          aliases={1: 0, 2: 0, 3: 0, 4: 0}),
        "alias_legacy_coda": pack_atlas(coda_rows, QHD, end=13000, aliases={1: 0, 2: 0}),
    }
    for name, atlas in valid.items():
        assert nwp._film_overlay_clock(atlas) == (12000, 12000, *QHD), name
    for name, atlas in invalid.items():
        assert nwp._film_overlay_clock(atlas) is None, name
    cases = [(name, replace_package_atlas(model, atlas, monkeypatch), None) for name, atlas in valid.items()]
    cases.extend((name, replace_package_atlas(model, atlas, monkeypatch), "package_film_overlay")
                 for name, atlas in invalid.items())
    _exercise_readers(tmp_path, cases)
