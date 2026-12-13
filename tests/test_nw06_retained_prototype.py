"""Neutral RGP1 procedural data, ownership and finite-geometry contracts.

No authored graph, source project, shader compiler or adapter is required.
Each case owns immutable bytes and independent decoded mappings; these CPU
cases can use the existing bounded portable pytest owner.
"""

from collections import Counter
from dataclasses import replace
from decimal import Decimal, localcontext
from fractions import Fraction
import math
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw06_retained_prototype as prototype


def sphere(sectors=8, stacks=4, *, uv_scale=1., uv_offset=(.125, 0., .125)):
    return prototype.PrototypeSpec("sphere", sectors=sectors, stacks=stacks,
                                   uv_scale=uv_scale, uv_offset=uv_offset)


def encoded(spec, owner=10):
    return prototype.payload(spec, owner, 2 if spec.kind == "box" else 3)


def word(data, index, value):
    data = bytearray(data)
    struct.pack_into("<I", data, 4 * index, value)
    return bytes(data)


def section(data, name):
    index = next(i for i, (n, _) in enumerate(prototype.SECTIONS) if n == name)
    return struct.unpack_from("<2I", data, 64 + 8 * index)


def expected_sphere_size(n, m):
    # Independent section arithmetic from the closed surface: 2N cap fans,
    # NM quads, M+1 UV aliases and four extra normal pairs per seam alias.
    aliases = n * (m + 1) + 2 + m + 1
    return (168 + 16 + 8 * n * (m + 2) + 4 * n * (4 * m + 6)
            + 4 * aliases + 4 * (aliases + 1)
            + 8 * (n * (4 * m + 6) + 4 * (m + 1))
            + 12 * 2 * n * (m + 1) + 8 * n + 8 * (m + 1))


@pytest.mark.parametrize("spec, size, welded, aliases, triangles", [
    (prototype.PrototypeSpec("box", levels=1), 4712, 26, 26, 48),
    (prototype.PrototypeSpec("box", levels=2), 20112, 98, 98, 192),
    (prototype.PrototypeSpec("box", levels=3), 81592, 386, 386, 768),
    (sphere(8, 4), expected_sphere_size(8, 4), 42, 47, 80),
    (sphere(8, 24), expected_sphere_size(8, 24), 202, 227, 400),
    (sphere(32, 4), expected_sphere_size(32, 4), 162, 167, 320),
    (sphere(32, 24), 73084, 802, 827, 1600),
    (sphere(13, 9), expected_sphere_size(13, 9), 132, 142, 260),
])
def test_packet_round_trip_sizes_and_bounded_expansion(spec, size, welded, aliases, triangles):
    data = encoded(spec)
    packet = prototype.decode(data, owner=10, ordinal=2 if spec.kind == "box" else 3)
    assert (len(data), packet.welded_positions, packet.aliases, packet.triangles) == \
        (size, welded, aliases, triangles)
    assert encoded(packet.spec, packet.owner) == data
    assert packet.spec == spec
    assert isinstance(packet.tables, dict)
    assert all(isinstance(rows, tuple) and all(isinstance(row, tuple) for row in rows)
               for rows in packet.tables.values())
    cursor = 168
    for name, width in prototype.SECTIONS:
        assert section(data, name) == (cursor, len(packet.tables[name]))
        cursor += 4 * width * len(packet.tables[name])
    assert cursor == len(data)
    vertices = prototype.evaluate(packet)
    assert len(vertices) == 3 * triangles
    assert all(len(v) == 8 and all(math.isfinite(x) for x in v) for v in vertices)
    assert all(abs(math.hypot(*v[3:6]) - 1) < 3e-7 for v in vertices)
    if spec.kind == "box":
        assert all(v[6:] == (0., 0.) for v in vertices)
    for first in range(0, len(vertices), 3):
        p, q, r = (v[:3] for v in vertices[first:first + 3])
        a = tuple(y - x for x, y in zip(p, q))
        b = tuple(y - x for x, y in zip(p, r))
        cross = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
                 a[0] * b[1] - a[1] * b[0])
        # A centered convex prototype has every emitted fan triangle outward.
        assert sum(cross[k] * (p[k] + q[k] + r[k]) for k in range(3)) > 0


@pytest.mark.parametrize("n,m", [(8, 4), (13, 9), (32, 24)])
def test_sphere_closed_topology_uses_raw_ring_ids_and_complete_smooth_fans(n, m):
    packet = prototype.decode(encoded(sphere(n, m)))
    tables = packet.tables
    aliases = [row[0] for row in tables["Alias"]]
    faces = [tuple(aliases[tables["Corner"][j][0]] for j in range(first, first + count))
             for first, count in tables["Face"]]
    assert Counter(map(len, faces)) == {3: 2 * n, 4: n * m}
    assert faces[0] == (n * (m + 1), 0, 1)
    assert faces[1] == (n * (m + 1) + 1, n * (m + 1) - 2, n * (m + 1) - 3)
    assert next(f for f in faces if len(f) == 4) == (n, 1, 0, 2 * n - 1)
    incidence = Counter()
    oriented_edges = Counter()
    expected_pairs = {i: set() for i in range(packet.welded_positions)}
    for face in faces:
        for i, v in enumerate(face):
            following, previous = face[(i + 1) % len(face)], face[(i - 1) % len(face)]
            incidence[tuple(sorted((v, following)))] += 1
            oriented_edges[v, following] += 1
            expected_pairs[v].add((following, previous))
    assert set(incidence.values()) == {2}
    assert all(count == oriented_edges[b, a] == 1 for (a, b), count in oriented_edges.items())
    assert packet.welded_positions - len(incidence) + len(faces) == 2
    for alias, welded in enumerate(aliases):
        first, end = tables["NormalStart"][alias][0], tables["NormalStart"][alias + 1][0]
        actual = tables["NormalPair"][first:end]
        # The independent polygon adjacency includes neither triangulation
        # diagonals nor UV-only splits in the smooth normal neighborhood.
        assert len(actual) == len(expected_pairs[welded])
        assert set(actual) == expected_pairs[welded]
    assert len(tables["NormalPair"]) == n * (4 * m + 6) + 4 * (m + 1)
    assert len(set(aliases)) == packet.welded_positions


def test_subdivision_terms_keep_source_order_duplicates_and_level_local_indices():
    packet = prototype.decode(encoded(prototype.PrototypeSpec("box", levels=3)))
    tables = packet.tables
    assert tables["Level"] == ((8, 26, 0, 0), (26, 98, 26, 0), (98, 386, 124, 0))
    assert len(tables["StencilOffset"]) == 511
    assert len(tables["Term"]) == 5676
    for prior, count, first, zero in tables["Level"]:
        assert zero == 0
        for row in range(first, first + count):
            a, b = tables["StencilOffset"][row][0], tables["StencilOffset"][row + 1][0]
            terms = tables["Term"][a:b]
            assert terms and all(index < prior for index, _ in terms)
            weights = [struct.unpack("<f", struct.pack("<I", w))[0] for _, w in terms]
            assert abs(sum(weights) - 1) < 8e-8
    first_end = tables["StencilOffset"][1][0]
    first_terms = tables["Term"][:first_end]
    assert len(first_terms) > len({i for i, _ in first_terms})
    changed = bytearray(packet.data)
    offset, _ = section(changed, "Term")
    # A same-size row with the same weighted sum must still keep exact order.
    changed[offset:offset + 8], changed[offset + 8:offset + 16] = \
        changed[offset + 8:offset + 16], changed[offset:offset + 8]
    with pytest.raises(ValueError, match="noncanonical"):
        prototype.decode(changed)


@pytest.mark.parametrize("kind, section_name", [
    (kind, name) for kind, names in (
        ("box", ("SeedKey", "Level", "StencilOffset", "Term", "Face", "Corner",
                 "Alias", "NormalStart", "NormalPair", "Triangle")),
        ("sphere", ("Face", "Corner", "Alias", "NormalStart", "NormalPair", "Triangle",
                    "Longitude", "Latitude")),
    ) for name in names
])
def test_every_procedural_section_rejects_noncanonical_same_size_words(kind, section_name):
    spec = prototype.PrototypeSpec("box", levels=1) if kind == "box" else sphere()
    data = encoded(spec)
    start, count = section(data, section_name)
    assert count
    old, = struct.unpack_from("<I", data, start)
    changed = word(data, start // 4, old ^ 1)
    with pytest.raises(ValueError, match="noncanonical"):
        prototype.decode(changed)


@pytest.mark.parametrize("index,value", [
    (0, 0x31524752), (1, 2), (2, 0), (3, 2), (4, 3), (5, 1),
    (6, 33), (7, 25), (8, 81), (9, 43), (10, 48), (11, 0xffffffff),
    (12, 12), (13, 1), (14, 1), (15, 1),
    (16, 172), (17, 0), (18, 188), (19, 0xffffffff),
])
def test_header_and_directory_reject_wrong_shapes_before_evaluation(index, value):
    with pytest.raises(ValueError, match="retained prototype"):
        prototype.decode(word(encoded(sphere()), index, value))


def test_nonempty_unused_section_gaps_aliases_and_tails_are_rejected():
    data = encoded(sphere())
    for name in ("SeedKey", "Level", "StencilOffset", "Term"):
        start, count = section(data, name)
        assert count == 0
        i = next(i for i, (n, _) in enumerate(prototype.SECTIONS) if n == name)
        for changed in (word(data, 16 + 2 * i, start + 4), word(data, 17 + 2 * i, 1)):
            with pytest.raises(ValueError, match="noncanonical"):
                prototype.decode(changed)
    for changed in (data[:-4], data + b"\0" * 4, data + b"x", data[:168]):
        with pytest.raises(ValueError, match="retained prototype"):
            prototype.decode(changed)


def test_same_shape_foreign_owner_and_relocation_are_explicit():
    original = encoded(sphere(), 10)
    relocated = encoded(sphere(), 350)
    assert original[:8] == relocated[:8] and original[12:] == relocated[12:]
    assert struct.unpack_from("<I", relocated, 8) == (350,)
    assert prototype.decode(relocated, owner=350, ordinal=3).data == relocated
    with pytest.raises(ValueError, match="foreign owner"):
        prototype.decode(relocated, owner=10, ordinal=3)
    with pytest.raises(ValueError, match="foreign ordinal"):
        prototype.decode(original, owner=10, ordinal=2)
    with pytest.raises(ValueError, match="ordinal"):
        prototype.payload(sphere(), ordinal=2)
    with pytest.raises(ValueError, match="owner"):
        prototype.payload(prototype.PrototypeSpec("box", levels=1), owner=True)
    # A valid UV edit is a different canonical source recipe. Wire decoding
    # does not pretend to identify a foreign executable from absent shader data.
    other = encoded(replace(sphere(), uv_scale=2))
    assert len(other) == len(original) and other != original
    assert prototype.decode(other).spec.uv_scale == 2


@pytest.mark.parametrize("spec", [
    prototype.PrototypeSpec("unknown"),
    prototype.PrototypeSpec("box", levels=0),
    prototype.PrototypeSpec("box", levels=4),
    prototype.PrototypeSpec("box", levels=True),
    prototype.PrototypeSpec("box", levels=1, sectors=8),
    prototype.PrototypeSpec("box", levels=1, uv_scale=-0.0),
    prototype.PrototypeSpec("box", levels=1, uv_offset=(0., -0., 0.)),
    sphere(7, 4), sphere(33, 4), sphere(8, 3), sphere(8, 25), sphere(8., 4),
    replace(sphere(), levels=1),
    sphere(uv_scale=.249), sphere(uv_scale=8.001), sphere(uv_scale=float("nan")),
    sphere(uv_scale=float("inf")), sphere(uv_scale=10**1000),
    sphere(uv_offset=(0., 0.)), sphere(uv_offset=(0., 1.001, 0.)),
    sphere(uv_offset=(0., float("nan"), 0.)),
])
def test_source_recipe_rejects_invalid_typed_domain(spec):
    with pytest.raises(ValueError, match="retained prototype"):
        encoded(spec)


def test_numeric_uv_axis_has_accepted_and_rejected_neighbors_and_signed_zero():
    for shift in (0., 2**-19):
        with pytest.raises(ValueError, match="UV projection near its axis"):
            encoded(sphere(uv_offset=(shift, 0., 0.)))
    near = prototype.decode(encoded(sphere(uv_offset=(2**-17, 0., 0.))))
    assert all(math.isfinite(x) for v in prototype.evaluate(near) for x in v)
    # Editing only canonical controls can preserve packet shape yet violate the
    # finite geometric domain. The reader must evaluate it independently.
    zero_offset = bytearray(encoded(sphere()))
    offset, _ = section(zero_offset, "Control")
    struct.pack_into("<4I", zero_offset, offset, 0x3f800000, 0, 0, 0)
    with pytest.raises(ValueError, match="UV projection near its axis"):
        prototype.decode(zero_offset)
    signed = prototype.decode(encoded(sphere(uv_offset=(.125, -0.0, .125))))
    assert signed.tables["Control"][0][2] == 0x80000000
    assert math.copysign(1., signed.spec.uv_offset[1]) == -1
    for bad in (0x7f800000, 0xff800000, 0x7fc00000):
        with pytest.raises(ValueError, match="control"):
            prototype.decode(word(signed.data, offset // 4, bad))


def test_cap_reciprocals_are_nearest_even_binary32_for_every_admitted_sector_count():
    for sectors, word_ in enumerate(prototype.CAP_INVERSE_WORDS, 8):
        value = Fraction(prototype._float(word_))
        exact = Fraction(1, sectors)
        neighbors = [Fraction(prototype._float(word_ + step)) for step in (-1, 1)]
        assert all(abs(value-exact) < abs(other-exact) or
                   abs(value-exact) == abs(other-exact) and word_ % 2 == 0 for other in neighbors)


@pytest.mark.parametrize("raw", (0, 0x80000000, 1, 0x80000001, 0x007fffff, 0x807fffff))
def test_raw_offset_preserves_staged_ftz_signs_without_consuming_subnormal_controls(raw):
    offset = prototype._float(raw)
    # Zero, the minimum nonzero scaled source position, and adjacent normal
    # cancellation controls straddle the proof's relevant arithmetic boundary.
    values = (0., -0., 4.806013450727769e-19, -4.806013450727769e-19, .5, -.5)
    for value in values:
        expected = prototype._stage(value+offset)
        assert prototype._bits(prototype._offset(value, raw)) == prototype._bits(expected)


def test_signed_subnormal_and_cap_cancellation_keep_raw_cylindrical_branch():
    negative = prototype._float(0x80000001)
    a = prototype.evaluate(prototype.decode(encoded(sphere(27, 20, uv_scale=4,
        uv_offset=(negative, .125, -.125)))))
    assert a[1][0] == 0 and a[1][2] < 0 and a[1][6] == 1
    b = prototype.evaluate(prototype.decode(encoded(sphere(27, 20, uv_scale=4,
        uv_offset=(-4.423782229423523e-9, .125, -.125)))))
    assert b[0][6] == 0


def test_subnormal_scalar_words_round_nearest_even_without_native_float32_conversion():
    for sign in (0, 0x80000000):
        for fraction in (0, 1, 2, 3, 0x3fffff, 0x7ffffe, 0x7fffff, 0x800000):
            value = math.ldexp(float(fraction), -149)
            if sign:
                value = -value
            assert prototype._bits(value) == sign | fraction
            assert prototype._float(sign | fraction).hex() == value.hex()
        for lower in (0, 1, 2, 0x7ffffe, 0x7fffff):
            midpoint = math.ldexp(lower + .5, -149)
            expected = lower + (lower & 1)
            assert prototype._bits(-midpoint if sign else midpoint) == sign | expected


def test_public_packet_roundtrip_and_uv_branch_survive_host_ftz_and_daz(tmp_path):
    """Set real MXCSR on this thread, and always restore the caller's mode."""
    if platform.machine().lower() not in ("amd64", "x86_64", "x64", "i386", "i686"):
        pytest.skip("MXCSR is an x86-specific host-mode boundary")
    import ctypes
    source = tmp_path / "mode.cpp"
    source.write_text('''#include <xmmintrin.h>
#if defined(_WIN32)
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C"
#endif
API unsigned get_mode() { return _mm_getcsr(); }
API void set_mode(unsigned value) { _mm_setcsr(value); }
''', encoding="utf-8")
    if os.name == "nt":
        cc = shutil.which("clang-cl") or shutil.which("cl")
        assert cc, "the ordinary Windows native compiler is required"
        library = tmp_path / "mode.dll"
        command = [cc, "/nologo", "/LD", str(source), "/Fe:" + str(library)]
    else:
        cc = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
        assert cc, "the ordinary portable C++ compiler is required"
        library = tmp_path / "mode.so"
        command = [cc, "-shared", "-fPIC", str(source), "-o", str(library)]
    subprocess.run(command, cwd=tmp_path, check=True, capture_output=True, timeout=30)
    modes = ctypes.CDLL(str(library))
    modes.get_mode.restype = ctypes.c_uint
    modes.set_mode.argtypes = [ctypes.c_uint]
    baseline = modes.get_mode()
    data = encoded(sphere(27, 20, uv_scale=4,
        uv_offset=(-math.ldexp(1., -149), .125, -.125)))
    reference = prototype.evaluate(prototype.decode(data))
    assert reference[1][6] == 1
    try:
        for selected in (0, 0x40, 0x8000, 0x8040):
            modes.set_mode((baseline & ~0x8040) | selected)
            # These are the public codec/evaluator paths, not just Offset.
            packet = prototype.decode(data)
            assert packet.tables["Control"][0][1] == 0x80000001
            assert encoded(packet.spec, packet.owner) == data
            actual = prototype.evaluate(packet)
            assert actual == reference and actual[1][6] == 1
    finally:
        modes.set_mode(baseline)


def test_frozen_latitudes_match_independent_high_precision_definition(monkeypatch):
    pi = Decimal("3.14159265358979323846264338327950288419716939937510582097494459230781640628620899862803482534211706798214808651")
    expected = []
    with localcontext() as context:
        context.prec = 100
        for stacks in range(4, 25):
            for ring in range(stacks + 1):
                if 2 * ring == stacks:
                    expected.append((0x3f800000, 0))
                    continue
                x = pi * (Decimal(ring) + Decimal("0.5")) / (stacks + 1)
                # Direct series with independently indexed powers/factorials.
                sine = sum(((-1)**k * x**(2*k+1) / math.factorial(2*k+1) for k in range(85)), Decimal(0))
                cosine = sum(((-1)**k * x**(2*k) / math.factorial(2*k) for k in range(85)), Decimal(0))
                values = (sine, -cosine / 2)
                pair = []
                for value in values:
                    guess, = struct.unpack("<I", struct.pack("<f", float(value)))
                    candidates = range(guess - 1, guess + 2)
                    pair.append(min(candidates, key=lambda w: (
                        abs(Decimal.from_float(struct.unpack("<f", struct.pack("<I", w))[0]) - value), w & 1)))
                expected.append(tuple(pair))
    assert tuple(expected) == prototype.LATITUDE_WORDS
    assert len(expected) == 315
    assert tuple(row for stacks in range(4, 25) for row in prototype.latitudes(stacks)) == tuple(expected)
    def forbidden(*_):
        raise AssertionError("runtime procedural controls must use frozen words")
    monkeypatch.setattr(math, "sin", forbidden)
    monkeypatch.setattr(math, "cos", forbidden)
    assert prototype.decode(encoded(sphere())).triangles == 80


def test_evaluate_uses_canonical_bytes_after_mutable_view_is_changed():
    packet = prototype.decode(encoded(sphere()))
    expected = prototype.evaluate(packet)
    packet.tables["Triangle"] = ((0, 0, 0),)
    assert prototype.evaluate(packet) == expected
    assert prototype.decode(memoryview(packet.data)).data == packet.data
    with pytest.raises(ValueError, match="bytes"):
        prototype.decode(1000)
