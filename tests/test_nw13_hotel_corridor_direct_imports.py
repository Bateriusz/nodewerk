"""Portable non-executed PE table fixtures, not a build or GPU qualification."""
from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from nw13 import hotel_corridor_direct_imports as d
import test_nw13_hotel_corridor_arm_verify as arm_fixture
from test_nw13_hotel_corridor_arm_verify import source  # source/package fixture, not an import oracle


BASE = 0x140000000
OPT = arm_fixture.OPT
DIR = OPT + 112
NORMAL = (d.Descriptor("Static.dll", ("MappedName", 101, "MappedName")),)
DELAY = (d.Descriptor("Delay.dll", ("MappedName", 101)),)
INVENTORY = d.Inventory(NORMAL, DELAY)
SHA = lambda b: sha256(b).hexdigest()


def put(b, off, fmt, *values):
    struct.pack_into("<"+fmt, b, off, *values)


def raw(rva):
    return rva-0x1000+0x200


def fixture(uiat=True, handle=0x3040):
    # Three section mappings plus space for a true mapped but file-unbacked
    # zero-initialized handle. Executable-section contents are never interpreted.
    b = bytearray(arm_fixture.image([
        (0x600, 0x1000, 0x600, 0x200, 0x40000040, b""),
        (0x200, 0x2000, 0x200, 0x800, 0x60000020, b""),
        (0x400, 0x3000, 0x200, 0xa00, 0xc0000040, b""),
    ]))
    put(b, OPT+24, "Q", BASE)
    put(b, OPT+56, "I", 0x4000)
    put(b, DIR+8, "2I", 0x1000, 40)
    put(b, DIR+13*8, "2I", 0x1050, 64)
    put(b, raw(0x1000), "5I", 0x1100, 0, 0, 0x11d0, 0x1120)
    put(b, raw(0x1050), "8I", 1, 0x11e0, handle, 0x1160, 0x1140, 0, 0x1190 if uiat else 0, 0)
    for rva in (0x1100, 0x1120):
        put(b, raw(rva), "4Q", 0x11c0, (1 << 63) | 101, 0x11c0, 0)
    put(b, raw(0x1140), "3Q", 0x11c0, (1 << 63) | 101, 0)
    for rva in (0x1160, 0x1190):
        put(b, raw(rva), "3Q", BASE+0x2000, BASE+0x2008, 0)
    for rva, text in ((0x11c2, b"MappedName"), (0x11d0, b"Static.dll"), (0x11e0,b"Delay.dll")):
        b[raw(rva):raw(rva)+len(text)] = text
    return b


def original(source, b=None):
    e31pins, a = arm_fixture.fixture(source, template=bytes(fixture() if b is None else b))
    arm = d.Candidate(a.key, a.build_origin_sha256, SHA(b"toolchain fixture"), a.pe)
    pin = d.LinkPin(arm.key, arm.build_origin_sha256, arm.toolchain_sha256,
                    e31pins.pe_sha256, SHA(b"independent reference-link fixture"), INVENTORY)
    return pin, arm


@pytest.mark.parametrize("uiat", [False, True])
@pytest.mark.parametrize("handle", [0x3040, 0x3200])
def test_distinct_delay_shape_and_shared_names(uiat, handle):
    b = fixture(uiat=uiat, handle=handle)
    assert b[raw(0x1140):raw(0x1140)+24] != b[raw(0x1160):raw(0x1160)+24]
    assert d.decode(bytes(b)) == INVENTORY


def test_repeated_dll_descriptors_not_folded():
    b = fixture()
    put(b, DIR+8, "2I", 0x1000, 60)
    put(b, raw(0x1014), "5I", 0x1300, 0, 0, 0x11d0, 0x1310)
    for rva in (0x1300, 0x1310):
        put(b, raw(rva), "2Q", 0x11c0, 0)
    assert d.decode(bytes(b)).normal == NORMAL + (d.Descriptor("Static.dll", ("MappedName",)),)


def test_absent_and_terminated_empty_differ():
    b = fixture()
    put(b, DIR+13*8, "2I", 0, 0)
    b[raw(0x1000):raw(0x1000)+40] = bytes(40)
    assert d.decode(bytes(b)) == d.Inventory((), None)
    put(b, OPT+108, "I", 0)
    assert d.decode(bytes(b)) == d.Inventory(None, None)


def test_only_authenticated_original_static_match(source):
    pin, arm = original(source)
    result = d.observe(pin, arm)
    assert result == d.Observation(d.Status.DIRECT_IMPORT_DECLARATIONS_MATCH_ONLY, INVENTORY)
    with pytest.raises(TypeError):
        bool(result)
    for missing in ((None, arm), (pin, None), (None, None)):
        assert d.observe(*missing) == d.Observation(d.Status.UNAVAILABLE)
    for changed in (
        replace(pin, intended=d.Inventory(tuple(reversed(DELAY)), NORMAL)),
        replace(pin, intended=d.Inventory((d.Descriptor("Static.dll", ("Other", 101, "MappedName")),), DELAY)),
        replace(pin, intended=d.Inventory((d.Descriptor("Static.dll", ("MappedName", "#101", "MappedName")),), DELAY)),
        replace(pin, intended=d.Inventory((d.Descriptor("Static.dll", ("MappedName", 101)),), DELAY)),
        replace(pin, intended=d.Inventory((d.Descriptor("OTHER.dll", NORMAL[0].symbols),), DELAY)),
        replace(pin, reference_link_receipt_sha256=""),
        replace(pin, pe_sha256=SHA(b"other PE")),
        replace(pin, toolchain_sha256=SHA(b"other toolchain")),
        replace(pin, build_origin_sha256=SHA(b"other origin")),
        replace(pin, key=replace(pin.key, slot="original/dxr-b")),
    ):
        assert d.observe(changed, arm).status is d.Status.INVALID
    assert d.observe(None, replace(arm, key=replace(arm.key, source_blobs=("0"*40,)*5))).status is d.Status.INVALID
    assert d.observe(pin, replace(arm, pe=arm.pe[:-1])).status is d.Status.INVALID


@pytest.mark.parametrize("address,fmt,value", [
    (DIR+8+4, "I", 20),                            # missing descriptor termination
    (DIR+13*8+4, "I", 0),                         # declared but incomplete
    (OPT+108, "I", 17),                           # exceeds optional header
    (raw(0x1000)+12, "I", 0x200),                 # unmapped DLL name
    (raw(0x1100), "Q", (1 << 63) | 0x10000),     # reserved ordinal bits
    (raw(0x1120)+8, "Q", (1 << 63) | 102),       # mismatched normal mirror
    (raw(0x1160)+8, "Q", 0),                     # short initial delay IAT
    (raw(0x1160)+16, "Q", BASE+0x2008),          # extra address after INT end
    (raw(0x1160), "Q", 0x11c0),                  # INT token is not an address
    (raw(0x1160), "Q", BASE+0x1100),             # non-executable target
    (raw(0x1190)+8, "Q", BASE+0x2000),           # unload array mismatches initial IAT
    (raw(0x1050), "I", 3),                       # reserved descriptor attribute
    (raw(0x1050)+8, "I", 0),
    (raw(0x1050)+8, "I", 0x3041),                # misaligned module handle
    (raw(0x1050)+8, "I", 0x1480),                # nonwritable storage
    (0xa40, "Q", 1),                             # initialized module handle
    (raw(0x1050)+24, "I", 0x1160),               # UIAT overlapping initial IAT
    (raw(0x1050)+24, "I", 0x3020),               # writable unload copy
    (raw(0x1000), "I", 0x15fe),                  # unterminated/unbacked span
    (raw(0x1050)+12, "I", 0x3210),               # address table placed in BSS
])
def test_malformed_supported_is_not_unavailable(source, address, fmt, value):
    b = fixture()
    put(b, address, fmt, value)
    _, arm = original(source, b)
    assert d.observe(None, arm).status is d.Status.INVALID


@pytest.mark.parametrize("changes", [
    [(raw(0x1000), 0)],                           # normal no separate ILT
    [(raw(0x1000), 0x1120)],                      # normal single-table alias
    [(raw(0x1000)+4, 1)],                         # bound timestamp
    [(DIR+11*8, 0x1400), (DIR+11*8+4, 8)],       # explicit bound directory
    [(raw(0x1050), 0)],                           # legacy VA-based descriptor
    [(raw(0x1050)+28, 1)],                        # bound delay timestamp
    [(raw(0x1050)+20, 0x1420)],                   # bound delay table
])
def test_known_nonadmitting_modes(source, changes):
    b = fixture()
    for off,value in changes:
        put(b, off, "I", value)
    pin, arm = original(source, b)
    assert d.observe(pin, arm).status is d.Status.UNSUPPORTED
    assert d.observe(None, arm).status is d.Status.UNSUPPORTED


def test_bound_alias_does_not_decode_bound_addresses_as_symbols(source):
    b = fixture()
    put(b, raw(0x1000), "2I", 0x1120, 1)
    put(b, raw(0x1120), "Q", BASE+0x2000)
    _, arm = original(source, b)
    assert d.observe(None, arm).status is d.Status.UNSUPPORTED


def test_invalid_supported_sibling_beats_unsupported_and_missing(source):
    for unsupported, invalid in ((raw(0x1000), raw(0x1160)), (raw(0x1050), raw(0x1120))):
        b = fixture()
        put(b, unsupported, "I", 0)
        put(b, invalid, "Q", 0)
        pin, arm = original(source, b)
        assert d.observe(pin, arm).status is d.Status.INVALID
        assert d.observe(None, arm).status is d.Status.INVALID


def test_wrong_extent_and_trailer_as_table_rejected(source):
    _, original_arm = arm_fixture.fixture(source, template=bytes(fixture()),
        mutate=lambda m: m["present_geometry"].update(width=1920, height=1080))
    key = original_arm.key
    arm = d.Candidate(key, original_arm.build_origin_sha256, SHA(b"toolchain"), original_arm.pe)
    assert d.observe(None, arm).status is d.Status.INVALID
    b = fixture()
    # Section enlarged beyond the end of the sealed template, into embedded
    # trailer data. Never make these bytes available to an RVA read.
    put(b, arm_fixture.TABLE+80+16, "I", 0x400)
    _, a = original(source, b)
    assert d.observe(None, a).status is d.Status.INVALID


@pytest.mark.parametrize("kind", ["normal", "delay"])
def test_name_token_width_precedes_lookup_for_both_declaration_tables(kind):
    # Pure token/routing test: no PE, file, loader, or executable code.
    from unittest.mock import Mock
    view = Mock(spec=d._Image)
    view.b, view.base = bytes(8), BASE
    view.symbols = lambda words: d._Image.symbols(view, words)
    view.span.return_value = (0, 8, 0xa0000000)
    mapped = []

    def name(rva, hint=False):
        if not hint:
            return "Direct.dll"
        mapped.append(rva)
        return "LegalName"

    view.string.side_effect = name
    # Compare encoding independently of section addressability.
    legal = (1 << 31) - 2
    words = (legal, (1 << 63) | 101)
    view.table.side_effect = lambda rva: (BASE + 8,) * len(words) if kind == "delay" and rva == 32 else words
    read = (lambda: d._Image.normal(view, (8, 0, 0, 16, 32))) if kind == "normal" else (
        lambda: d._Image.delay(view, (1, 16, 24, 32, 8, 0, 0, 0)))
    assert read() == d.Descriptor("Direct.dll", ("LegalName", 101))
    assert mapped == [legal]
    mapped.clear()
    words = (1 << 31,)
    with pytest.raises(ValueError):
        read()
    assert mapped == []
