"""Canonical RGP1 procedural prototypes for the retained RDL7 bank.

This source-free packet stores a bounded recipe's topology, subdivision
stencils and canonical ring controls. It never stores final positions,
normals or UVs. Both the producer and the wire reader reconstruct all packet
words; ownership in a draw bank is checked by the calling package reader.

Half-edge operations adapt GenMesh at fr_public
8c8f82c2ae01133370e649bbc05916e7aceecadd.

Copyright (c) 2002-2012, Dierk Ohlerich, Fabian Giesen, Christoph Muetze,
Tammo Hinrichs. All rights reserved.
Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:
1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
"""

from dataclasses import dataclass
from functools import lru_cache
import math
import struct

import nw06_raster_mesh as mesh
from nw06_retained_geometry_wire import cylinder_ring


TYPE = "retained_prototype_v1"
RESOURCE_NAME = "retained_prototype"
SLOT = 15
MAGIC = 0x31504752
VERSION = 1
MAX_BYTES = 8 * 1024 * 1024
MAX_WELDED_POSITIONS = 802
HEADER = struct.Struct("<16I")
DIRECTORY_ENTRY = struct.Struct("<2I")
SECTIONS = (
    ("Control", 4), ("SeedKey", 3), ("Level", 4),
    ("StencilOffset", 1), ("Term", 2), ("Face", 2), ("Corner", 1),
    ("Alias", 1), ("NormalStart", 1), ("NormalPair", 2),
    ("Triangle", 3), ("Longitude", 2), ("Latitude", 2),
)
DATA_OFFSET = HEADER.size + DIRECTORY_ENTRY.size * len(SECTIONS)
_UINT = struct.Struct("<I")
_FLOAT = struct.Struct("<f")
_DOUBLE = struct.Struct("<d")
_DOUBLE_WORD = struct.Struct("<Q")

# Nearest-even binary32 reciprocals for N=8..32; code constants, not packet data.
CAP_INVERSE_WORDS = (
    0x3e000000, 0x3de38e39, 0x3dcccccd, 0x3dba2e8c, 0x3daaaaab, 0x3d9d89d9, 0x3d924925, 0x3d888889,
    0x3d800000, 0x3d70f0f1, 0x3d638e39, 0x3d579436, 0x3d4ccccd, 0x3d430c31, 0x3d3a2e8c, 0x3d321643,
    0x3d2aaaab, 0x3d23d70a, 0x3d1d89d9, 0x3d17b426, 0x3d124925, 0x3d0d3dcb, 0x3d088889, 0x3d042108, 0x3d000000,
)


@dataclass(frozen=True)
class PrototypeSpec:
    kind: str
    levels: int = 0
    sectors: int = 0
    stacks: int = 0
    uv_scale: float = 0.0
    uv_offset: tuple = (0.0, 0.0, 0.0)


@dataclass(frozen=True)
class Packet:
    spec: PrototypeSpec
    owner: int
    ordinal: int
    triangles: int
    welded_positions: int
    aliases: int
    tables: dict
    data: bytes


def _require(condition, message):
    if not condition:
        raise ValueError("retained prototype: " + message)


def _bits(value):
    try:
        # A host float32 cast can flush a subnormal result when MXCSR.FTZ
        # is set. Controls are wire words, so round the small binary64 input
        # using integer bits before any float32 arithmetic can consume it.
        raw = _DOUBLE_WORD.unpack(_DOUBLE.pack(value))[0]
        exponent = (raw >> 52) & 0x7ff
        if exponent < 897:  # abs(value) < 2**-126, including signed zero.
            significand = raw & ((1 << 52) - 1)
            power = -1074
            if exponent:
                significand |= 1 << 52
                power = exponent - 1075
            # One subnormal binary32 unit is exactly 2**-149. Integer RNE
            # also handles the halfway transition to the smallest normal.
            shift = -149 - power
            quotient, remainder = divmod(significand, 1 << shift)
            half = 1 << (shift - 1)
            quotient += remainder > half or (remainder == half and quotient & 1)
            return ((raw >> 32) & 0x80000000) | quotient
        return _UINT.unpack(_FLOAT.pack(value))[0]
    except (OverflowError, TypeError, struct.error) as exc:
        raise ValueError("retained prototype: invalid binary32 control") from exc


def _float(word):
    # cvtss2sd may consume a subnormal float32 as zero under MXCSR.DAZ.
    # Every float32 subnormal is an exactly representable *normal* binary64
    # number. Construct that value without ever loading it as a float32.
    fraction = word & 0x7fffff
    if word & 0x7f800000 == 0 and fraction:
        value = math.ldexp(float(fraction), -149)
        return -value if word & 0x80000000 else value
    return _FLOAT.unpack(_UINT.pack(word))[0]


def _stage(value):
    """One finite binary32 operation with the existing signed-FTZ policy."""
    value = _float(_bits(value))
    _require(math.isfinite(value), "nonfinite geometry intermediate")
    return math.copysign(0.0, value) if abs(value) < 2**-126 else value


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


def _control(value, low, high):
    # Check bounds before isfinite so an arbitrarily large integer supplied by
    # a graph parser cannot overflow a conversion to binary64 first.
    _require(type(value) in (int, float) and low <= value <= high
             and math.isfinite(value), "control outside finite domain")
    return _float(_bits(value))


def _spec(spec):
    _require(isinstance(spec, PrototypeSpec), "expected a procedural prototype")
    _require(spec.kind in ("box", "sphere"), "unknown procedural kind")
    _require(isinstance(spec.uv_offset, (tuple, list)) and len(spec.uv_offset) == 3,
             "UV offset needs three components")
    if spec.kind == "box":
        _require(_integer(spec.levels, 1, 3) and _integer(spec.sectors, 0, 0)
                 and _integer(spec.stacks, 0, 0), "box subdivision domain")
        controls = (spec.uv_scale, *spec.uv_offset)
        _require(all(type(x) in (int, float) and _bits(x) == 0 for x in controls),
                 "box controls must be positive zero")
        return PrototypeSpec("box", levels=spec.levels)
    _require(_integer(spec.levels, 0, 0) and _integer(spec.sectors, 8, 32)
             and _integer(spec.stacks, 4, 24), "sphere sector/stack domain")
    return PrototypeSpec("sphere", sectors=spec.sectors, stacks=spec.stacks,
                         uv_scale=_control(spec.uv_scale, .25, 8),
                         uv_offset=tuple(_control(x, -1, 1) for x in spec.uv_offset))


def _owner(owner, ordinal, spec):
    _require(_integer(owner, 1, 0xffffffff), "owner must be a nonzero uint32")
    _require(_integer(ordinal, 2, 3) and ordinal == (2 if spec.kind == "box" else 3),
             "prototype ordinal does not match its procedural kind")


# Frozen nearest-even binary32 sin(pi*(j+.5)/(M+1)) and
# -.5*cos(pi*(j+.5)/(M+1)), M=4..24 in increasing M/ring order.
# An exact equator is (1,+0). The independent design witness generated these
# with Machin pi and Taylor sums at both 96 and 128 decimal digits.
LATITUDE_WORDS = (
    (0x3e9e377a, 0xbef37871), (0x3f4f1bbd, 0xbe967918), (0x3f800000, 0x00000000),
    (0x3f4f1bbd, 0x3e967918), (0x3e9e377a, 0x3ef37871), (0x3e8483ee, 0xbef746ea),
    (0x3f3504f3, 0xbeb504f3), (0x3f7746ea, 0xbe0483ee), (0x3f7746ea, 0x3e0483ee),
    (0x3f3504f3, 0x3eb504f3), (0x3e8483ee, 0x3ef746ea), (0x3e63dc87, 0xbef994e0),
    (0x3f1f9d07, 0xbec8261c), (0x3f66a5e5, 0xbe5e2602), (0x3f800000, 0x00000000),
    (0x3f66a5e5, 0x3e5e2602), (0x3f1f9d07, 0x3ec8261c), (0x3e63dc87, 0x3ef994e0),
    (0x3e47c5c2, 0xbefb14be), (0x3f0e39da, 0xbed4db31), (0x3f54db31, 0xbe8e39da),
    (0x3f7b14be, 0xbdc7c5c2), (0x3f7b14be, 0x3dc7c5c2), (0x3f54db31, 0x3e8e39da),
    (0x3f0e39da, 0x3ed4db31), (0x3e47c5c2, 0x3efb14be), (0x3e31d0d4, 0xbefc1c5c),
    (0x3f000000, 0xbeddb3d7), (0x3f441b7d, 0xbea48dbb), (0x3f708fb2, 0xbe2f1d44),
    (0x3f800000, 0x00000000), (0x3f708fb2, 0x3e2f1d44), (0x3f441b7d, 0x3ea48dbb),
    (0x3f000000, 0x3eddb3d7), (0x3e31d0d4, 0x3efc1c5c), (0x3e20305b, 0xbefcd925),
    (0x3ee87171, 0xbee41901), (0x3f3504f3, 0xbeb504f3), (0x3f641901, 0xbe687171),
    (0x3f7cd925, 0xbda0305b), (0x3f7cd925, 0x3da0305b), (0x3f641901, 0x3e687171),
    (0x3f3504f3, 0x3eb504f3), (0x3ee87171, 0x3ee41901), (0x3e20305b, 0x3efcd925),
    (0x3e11bafb, 0xbefd64f0), (0x3ed4b147, 0xbee8dda4), (0x3f27a4f4, 0xbec178ce),
    (0x3f575c64, 0xbe8a6770), (0x3f75a155, 0xbe103f40), (0x3f800000, 0x00000000),
    (0x3f75a155, 0x3e103f40), (0x3f575c64, 0x3e8a6770), (0x3f27a4f4, 0x3ec178ce),
    (0x3ed4b147, 0x3ee8dda4), (0x3e11bafb, 0x3efd64f0), (0x3e05a8a8, 0xbefdcf55),
    (0x3ec3ef15, 0xbeec835e), (0x3f1bd7ca, 0xbecb1934), (0x3f4b1934, 0xbe9bd7ca),
    (0x3f6c835e, 0xbe43ef15), (0x3f7dcf55, 0xbd85a8a8), (0x3f7dcf55, 0x3d85a8a8),
    (0x3f6c835e, 0x3e43ef15), (0x3f4b1934, 0x3e9bd7ca), (0x3f1bd7ca, 0x3ecb1934),
    (0x3ec3ef15, 0x3eec835e), (0x3e05a8a8, 0x3efdcf55), (0x3df6dbef, 0xbefe222b),
    (0x3eb58ec6, 0xbeef5d39), (0x3f116cb1, 0xbed2af12), (0x3f3f9e67, 0xbea9c268),
    (0x3f62ad3f, 0xbe6df032), (0x3f788fa5, 0xbdf50f2a), (0x3f800000, 0x00000000),
    (0x3f788fa5, 0x3df50f2a), (0x3f62ad3f, 0x3e6df032), (0x3f3f9e67, 0x3ea9c268),
    (0x3f116cb1, 0x3ed2af12), (0x3eb58ec6, 0x3eef5d39), (0x3df6dbef, 0x3efe222b),
    (0x3de54da2, 0xbefe63ec), (0x3ea91a56, 0xbef1a257), (0x3f083341, 0xbed8c2eb),
    (0x3f3504f3, 0xbeb504f3), (0x3f58c2eb, 0xbe883341), (0x3f71a257, 0xbe291a56),
    (0x3f7e63ec, 0xbd654da2), (0x3f7e63ec, 0x3d654da2), (0x3f71a257, 0x3e291a56),
    (0x3f58c2eb, 0x3e883341), (0x3f3504f3, 0x3eb504f3), (0x3f083341, 0x3ed8c2eb),
    (0x3ea91a56, 0x3ef1a257), (0x3de54da2, 0x3efe63ec), (0x3dd61305, 0xbefe98fd),
    (0x3e9e377a, 0xbef37871), (0x3f000000, 0xbeddb3d7), (0x3f2b4c25, 0xbebe3ebd),
    (0x3f4f1bbd, 0xbe967918), (0x3f69de1d, 0xbe503fc9), (0x3f7a67e2, 0xbdd4e6cd),
    (0x3f800000, 0x00000000), (0x3f7a67e2, 0x3dd4e6cd), (0x3f69de1d, 0x3e503fc9),
    (0x3f4f1bbd, 0x3e967918), (0x3f2b4c25, 0x3ebe3ebd), (0x3f000000, 0x3eddb3d7),
    (0x3e9e377a, 0x3ef37871), (0x3dd61305, 0x3efe98fd), (0x3dc8bd36, 0xbefec46d),
    (0x3e94a031, 0xbef4fa0b), (0x3ef15aea, 0xbee1c598), (0x3f226799, 0xbec5e403),
    (0x3f45e403, 0xbea26799), (0x3f61c598, 0xbe715aea), (0x3f74fa0b, 0xbe14a031),
    (0x3f7ec46d, 0xbd48bd36), (0x3f7ec46d, 0x3d48bd36), (0x3f74fa0b, 0x3e14a031),
    (0x3f61c598, 0x3e715aea), (0x3f45e403, 0x3ea26799), (0x3f226799, 0x3ec5e403),
    (0x3ef15aea, 0x3ee1c598), (0x3e94a031, 0x3ef4fa0b), (0x3dc8bd36, 0x3efec46d),
    (0x3dbcf732, 0xbefee86f), (0x3e8c1d8e, 0xbef63a35), (0x3ee437d1, 0xbee5296c),
    (0x3f1a4643, 0xbecc4adb), (0x3f3d2fb0, 0xbeac7751), (0x3f59a7d5, 0xbe86c442),
    (0x3f6eb680, 0xbe38f4ab), (0x3f7ba420, 0xbdbc28d5), (0x3f800000, 0x00000000),
    (0x3f7ba420, 0x3dbc28d5), (0x3f6eb680, 0x3e38f4ab), (0x3f59a7d5, 0x3e86c442),
    (0x3f3d2fb0, 0x3eac7751), (0x3f1a4643, 0x3ecc4adb), (0x3ee437d1, 0x3ee5296c),
    (0x3e8c1d8e, 0x3ef63a35), (0x3dbcf732, 0x3efee86f), (0x3db27eb6, 0xbeff069e),
    (0x3e8483ee, 0xbef746ea), (0x3ed8616c, 0xbee803ca), (0x3f12d5e8, 0xbed1b3f3),
    (0x3f3504f3, 0xbeb504f3), (0x3f51b3f3, 0xbe92d5e8), (0x3f6803ca, 0xbe58616c),
    (0x3f7746ea, 0xbe0483ee), (0x3f7f069e, 0xbd327eb6), (0x3f7f069e, 0x3d327eb6),
    (0x3f7746ea, 0x3e0483ee), (0x3f6803ca, 0x3e58616c), (0x3f51b3f3, 0x3e92d5e8),
    (0x3f3504f3, 0x3eb504f3), (0x3f12d5e8, 0x3ed1b3f3), (0x3ed8616c, 0x3ee803ca),
    (0x3e8483ee, 0x3ef746ea), (0x3db27eb6, 0x3eff069e), (0x3da91f5c, 0xbeff2029),
    (0x3e7b608c, 0xbef82a9e), (0x3ecdab06, 0xbeea701f), (0x3f0c04cb, 0xbed6508b),
    (0x3f2d6253, 0xbebc5867), (0x3f4a051d, 0xbe9d3d0b), (0x3f612531, 0xbe73af60),
    (0x3f722114, 0xbe263f02), (0x3f7c822d, 0xbda88b7c), (0x3f800000, 0x00000000),
    (0x3f7c822d, 0x3da88b7c), (0x3f722114, 0x3e263f02), (0x3f612531, 0x3e73af60),
    (0x3f4a051d, 0x3e9d3d0b), (0x3f2d6253, 0x3ebc5867), (0x3f0c04cb, 0x3ed6508b),
    (0x3ecdab06, 0x3eea701f), (0x3e7b608c, 0x3ef82a9e), (0x3da91f5c, 0x3eff2029),
    (0x3da0af2a, 0xbeff35f9), (0x3e6f0c4d, 0xbef8ed3c), (0x3ec3ef15, 0xbeec835e),
    (0x3f05c277, 0xbeda46a0), (0x3f26423a, 0xbec2a9f7), (0x3f42a9f7, 0xbea6423a),
    (0x3f5a46a0, 0xbe85c277), (0x3f6c835e, 0xbe43ef15), (0x3f78ed3c, 0xbdef0c4d),
    (0x3f7f35f9, 0xbd20af2a), (0x3f7f35f9, 0x3d20af2a), (0x3f78ed3c, 0x3def0c4d),
    (0x3f6c835e, 0x3e43ef15), (0x3f5a46a0, 0x3e85c277), (0x3f42a9f7, 0x3ea6423a),
    (0x3f26423a, 0x3ec2a9f7), (0x3f05c277, 0x3eda46a0), (0x3ec3ef15, 0x3eec835e),
    (0x3e6f0c4d, 0x3ef8ed3c), (0x3da0af2a, 0x3eff35f9), (0x3d990c17, 0xbeff48c0),
    (0x3e63dc87, 0xbef994e0), (0x3ebb0dfb, 0xbeee4dbe), (0x3f000000, 0xbeddb3d7),
    (0x3f1f9d07, 0xbec8261c), (0x3f3ba94a, 0xbeae1fcd), (0x3f538462, 0xbe9035be),
    (0x3f66a5e5, 0xbe5e2602), (0x3f74a06b, 0xbe16ea26), (0x3f7d2404, 0xbd989e89),
    (0x3f800000, 0x00000000), (0x3f7d2404, 0x3d989e89), (0x3f74a06b, 0x3e16ea26),
    (0x3f66a5e5, 0x3e5e2602), (0x3f538462, 0x3e9035be), (0x3f3ba94a, 0x3eae1fcd),
    (0x3f1f9d07, 0x3ec8261c), (0x3f000000, 0x3eddb3d7), (0x3ebb0dfb, 0x3eee4dbe),
    (0x3e63dc87, 0x3ef994e0), (0x3d990c17, 0x3eff48c0), (0x3d921a47, 0xbeff5906),
    (0x3e59aab7, 0xbefa264c), (0x3eb2ecf8, 0xbeefdbf0), (0x3ef56020, 0xbee0af92),
    (0x3f196a43, 0xbeccf045), (0x3f3504f3, 0xbeb504f3), (0x3f4cf045, 0xbe996a43),
    (0x3f60af92, 0xbe756020), (0x3f6fdbf0, 0xbe32ecf8), (0x3f7a264c, 0xbdd9aab7),
    (0x3f7f5906, 0xbd121a47), (0x3f7f5906, 0x3d121a47), (0x3f7a264c, 0x3dd9aab7),
    (0x3f6fdbf0, 0x3e32ecf8), (0x3f60af92, 0x3e756020), (0x3f4cf045, 0x3e996a43),
    (0x3f3504f3, 0x3eb504f3), (0x3f196a43, 0x3eccf045), (0x3ef56020, 0x3ee0af92),
    (0x3eb2ecf8, 0x3eefdbf0), (0x3e59aab7, 0x3efa264c), (0x3d921a47, 0x3eff5906),
    (0x3d8bc2ae, 0xbeff6738), (0x3e5056c6, 0xbefaa541), (0x3eab7557, 0xbef13803),
    (0x3eeb8da5, 0xbee34c72), (0x3f13a152, 0xbed124f0), (0x3f2ebbce, 0xbebb1811),
    (0x3f469504, 0xbea18efb), (0x3f5abb3b, 0xbe850374), (0x3f6ace5c, 0xbe4bfb3a),
    (0x3f7681bf, 0xbe0a22cd), (0x3f7d9d98, 0xbd8b6f45), (0x3f800000, 0x00000000),
    (0x3f7d9d98, 0x3d8b6f45), (0x3f7681bf, 0x3e0a22cd), (0x3f6ace5c, 0x3e4bfb3a),
    (0x3f5abb3b, 0x3e850374), (0x3f469504, 0x3ea18efb), (0x3f2ebbce, 0x3ebb1811),
    (0x3f13a152, 0x3ed124f0), (0x3eeb8da5, 0x3ee34c72), (0x3eab7557, 0x3ef13803),
    (0x3e5056c6, 0x3efaa541), (0x3d8bc2ae, 0x3eff6738), (0x3d85f213, 0xbeff73af),
    (0x3e47c5c2, 0xbefb14be), (0x3ea493b7, 0xbef26a03), (0x3ee273aa, 0xbee59974),
    (0x3f0e39da, 0xbed4db31), (0x3f28cae3, 0xbec07893), (0x3f407893, 0xbea8cae3),
    (0x3f54db31, 0xbe8e39da), (0x3f659974, 0xbe6273aa), (0x3f726a03, 0xbe2493b7),
    (0x3f7b14be, 0xbdc7c5c2), (0x3f7f73af, 0xbd05f213), (0x3f7f73af, 0x3d05f213),
    (0x3f7b14be, 0x3dc7c5c2), (0x3f726a03, 0x3e2493b7), (0x3f659974, 0x3e6273aa),
    (0x3f54db31, 0x3e8e39da), (0x3f407893, 0x3ea8cae3), (0x3f28cae3, 0x3ec07893),
    (0x3f0e39da, 0x3ed4db31), (0x3ee273aa, 0x3ee59974), (0x3ea493b7, 0x3ef26a03),
    (0x3e47c5c2, 0x3efb14be), (0x3d85f213, 0x3eff73af), (0x3d809851, 0xbeff7eae),
    (0x3e3fe0e3, 0xbefb772d), (0x3e9e377a, 0xbef37871), (0x3ed9ffbe, 0xbee7a2bf),
    (0x3f092bf2, 0xbed825e0), (0x3f232e38, 0xbec5405b), (0x3f3a9db0, 0xbeaf3e7b),
    (0x3f4f1bbd, 0xbe967918), (0x3f6055a2, 0xbe76a86b), (0x3f6e05d5, 0xbe3c7ad2),
    (0x3f77f511, 0xbdfea890), (0x3f7dfb3b, 0xbd80575b), (0x3f800000, 0x00000000),
    (0x3f7dfb3b, 0x3d80575b), (0x3f77f511, 0x3dfea890), (0x3f6e05d5, 0x3e3c7ad2),
    (0x3f6055a2, 0x3e76a86b), (0x3f4f1bbd, 0x3e967918), (0x3f3a9db0, 0x3eaf3e7b),
    (0x3f232e38, 0x3ec5405b), (0x3f092bf2, 0x3ed825e0), (0x3ed9ffbe, 0x3ee7a2bf),
    (0x3e9e377a, 0x3ef37871), (0x3e3fe0e3, 0x3efb772d), (0x3d809851, 0x3eff7eae),
)


def latitudes(stacks):
    _require(_integer(stacks, 4, 24), "latitude stack domain")
    first = stacks * (stacks + 1) // 2 - 10
    return LATITUDE_WORDS[first:first + stacks + 1]


class _HalfEdges:
    """Integer-only Ring/Extrude/fan/UV-crease construction in source order."""

    def __init__(self, sectors):
        self.parent = list(range(sectors))
        self.v, self.n, self.prev, self.face = [], [], [], []
        self.anchor = [0, 1]
        for i in range(sectors):
            before, after = (i - 1) % sectors, (i + 1) % sectors
            self.push((i, after), (2 * after, 2 * before + 1),
                      (2 * before, 2 * after + 1), (0, 1))

    def push(self, vertices, next_edges, prev_edges, faces):
        for target, values in ((self.v, vertices), (self.n, next_edges),
                               (self.prev, prev_edges), (self.face, faces)):
            target.extend(values)

    def vertex(self, source=None):
        i = len(self.parent)
        self.parent.append(i if source is None else self.parent[source])
        return i

    def next_vertex(self, edge):
        return self.prev[edge] ^ 1

    def loop(self, edge, vertex=False):
        start, result, visited = edge, [], set()
        while edge not in visited:
            _require(0 <= edge < len(self.v), "invalid canonical half-edge")
            visited.add(edge)
            result.append(edge)
            edge = self.next_vertex(edge) if vertex else self.n[edge]
        _require(edge == start, "invalid canonical half-edge cycle")
        return result

    def bridge(self, a, d, new_vertex):
        a ^= 1
        edge = len(self.v)
        p0, n1 = self.prev[d], self.n[a]
        old_vertex = self.v[n1]
        _require(old_vertex == self.v[d], "canonical bridge endpoints differ")
        if n1 == d:
            p0, n1 = edge + 1, edge
        self.push((new_vertex, old_vertex), (d, n1), (p0, a),
                  (self.face[d], self.face[a]))
        self.prev[d] = self.n[p0] = edge
        self.prev[n1] = self.n[a] = edge + 1
        for tail in (edge, edge + 1):
            for h in self.loop(tail, True):
                self.v[h] = self.v[tail]

    def split(self, i0, i1):
        p0, p1 = self.prev[i0], self.prev[i1]
        f0, f1 = self.face[i0], len(self.anchor)
        _require(f0 == self.face[i1] and i0 != i1, "canonical split face mismatch")
        edge = len(self.v)
        self.push((self.v[i1], self.v[i0]), (i0, i1), (p1, p0), (f0, f0))
        self.prev[i0] = self.n[p1] = edge
        self.prev[i1] = self.n[p0] = edge + 1
        self.anchor[f0] = i0
        self.anchor.append(i1)
        for h in self.loop(i1):
            self.face[h] = f1

    def extrude(self, cap):
        def border(h):
            return self.face[h] == cap and self.face[h ^ 1] != cap
        borders = []
        for h in range(len(self.v)):
            if border(h):
                borders.append(h)
                q = self.next_vertex(h)
                while not border(q ^ 1):
                    q = self.next_vertex(q)
                self.bridge(q, h, self.vertex())
        for h in borders:
            self.split(self.n[self.n[h]], self.prev[h])

    def corners(self, face):
        return tuple(self.v[h] for h in self.loop(self.anchor[face]))

    def fan_cap(self, face):
        edges = self.loop(self.anchor[face])
        ring = tuple(self.v[h] for h in edges)
        center = self.vertex()
        self.bridge(self.next_vertex(edges[0]), edges[0], center)
        for h in edges[1:]:
            self.split(self.prev[self.prev[h]], h)
        return ring

    def crease_uv(self, seam):
        cut = set()
        for h in range(0, len(self.v), 2):
            if self.v[h] not in seam or self.v[h ^ 1] not in seam:
                continue
            for k in (h, h ^ 1):
                if any(e // 2 in cut for e in self.loop(k, True)):
                    old = self.v[k]
                    alias = self.vertex(old)
                    while True:
                        _require(self.v[k] == old, "canonical UV seam fan mismatch")
                        self.v[k] = alias
                        k = self.next_vertex(k)
                        if k // 2 in cut:
                            break
            cut.add(h // 2)
            seam.update(i for i, parent in enumerate(self.parent) if parent in seam)


def _empty_tables():
    return {name: [] for name, _ in SECTIONS}


def _face_tables(tables, faces):
    for face in faces:
        tables["Face"].append((len(tables["Corner"]), len(face)))
        tables["Corner"].extend((v,) for v in face)
        tables["Triangle"].extend((face[0], face[i], face[i + 1])
                                  for i in range(1, len(face) - 1))


@lru_cache(maxsize=16)
def _topology(kind, levels, sectors, stacks):
    """Cache only bounded, immutable, source-free canonical topology."""
    tables = _empty_tables()
    cap_rings = ()
    if kind == "box":
        seeds, derived = mesh.derive((1, 1, 1), (1, 1, 1), (0, 0, 0), levels, 1.)
        tables["SeedKey"] = list(seeds)
        tables["StencilOffset"] = [(0,)]
        first = 0
        for before, after in zip(derived, derived[1:]):
            tables["Level"].append((len(before.positions), len(after.positions), first, 0))
            for stencil in after.stencils:
                tables["Term"].extend((i, _bits(weight)) for i, weight in stencil)
                tables["StencilOffset"].append((len(tables["Term"]),))
            first += len(after.positions)
        final = derived[-1]
        welded = len(final.positions)
        tables["Alias"] = [(i,) for i in range(welded)]
        tables["NormalStart"] = [(0,)]
        for pairs in final.normal_pairs():
            tables["NormalPair"].extend(pairs)
            tables["NormalStart"].append((len(tables["NormalPair"]),))
        _face_tables(tables, final.faces)
    else:
        half = _HalfEdges(sectors)
        for _ in range(stacks):
            half.extrude(1)
        ring_vertices = sectors * (stacks + 1)
        _require(len(half.parent) == ring_vertices, "canonical extrusion count")
        seam = {0, *(sectors * j + sectors - 1 for j in range(1, stacks + 1))}
        cap_rings = (half.fan_cap(0), half.fan_cap(1))
        welded = ring_vertices + 2
        half.crease_uv(seam | {ring_vertices, ring_vertices + 1})
        tables["Alias"] = [(v,) for v in half.parent]
        tables["NormalStart"] = [(0,)]
        last = {v: h for h, v in enumerate(half.v)}
        for alias in range(len(half.parent)):
            neighbors = [half.parent[half.v[half.n[h]]]
                         for h in half.loop(last[alias], True)]
            tables["NormalPair"].extend(zip(neighbors, neighbors[1:] + neighbors[:1]))
            tables["NormalStart"].append((len(tables["NormalPair"]),))
        _face_tables(tables, (half.corners(f) for f in range(len(half.anchor))))
        tables["Longitude"] = list(cylinder_ring(sectors))
        tables["Latitude"] = list(latitudes(stacks))
    _require(welded <= MAX_WELDED_POSITIONS, "canonical welded-position limit")
    return tuple((name, tuple(tables[name])) for name, _ in SECTIONS), welded, cap_rings


def _tables(spec):
    frozen, welded, cap_rings = _topology(spec.kind, spec.levels, spec.sectors, spec.stacks)
    tables = dict(frozen)
    tables["Control"] = (tuple(_bits(x) for x in (spec.uv_scale, *spec.uv_offset)),)
    return tables, welded, cap_rings


def _encode(spec, owner, ordinal, tables, welded):
    cursor, directory, body = DATA_OFFSET, [], []
    for name, width in SECTIONS:
        rows = tables[name]
        directory.append(DIRECTORY_ENTRY.pack(cursor, len(rows)))
        chunk = b"".join(struct.pack(f"<{width}I", *row) for row in rows)
        body.append(chunk)
        cursor += len(chunk)
    _require(cursor <= MAX_BYTES, "canonical packet exceeds blob budget")
    header = HEADER.pack(MAGIC, VERSION, owner, ordinal, 1 if spec.kind == "box" else 2,
                         spec.levels, spec.sectors, spec.stacks,
                         len(tables["Triangle"]), welded, len(tables["Alias"]), cursor,
                         len(SECTIONS), 0, 0, 0)
    return header + b"".join(directory) + b"".join(body)


def payload(spec, owner=10, ordinal=2):
    """Encode an admitted procedural recipe; no final geometry is serialized."""
    spec = _spec(spec)
    _owner(owner, ordinal, spec)
    tables, welded, cap_rings = _tables(spec)
    _evaluate(spec, tables, cap_rings)
    return _encode(spec, owner, ordinal, tables, welded)


def decode(data, *, owner=None, ordinal=None):
    """Reject every noncanonical word before exposing the bounded packet.

    Optional owner/ordinal expectations bind a same-shape packet to its bank.
    Matching a canonical packet cannot establish source-only shader constants;
    the independent program verifier remains responsible for that relation.
    """
    _require(isinstance(data, (bytes, bytearray, memoryview)), "packet must be bytes")
    size = data.nbytes if isinstance(data, memoryview) else len(data)
    _require(DATA_OFFSET + 16 <= size <= MAX_BYTES and size % 4 == 0,
             "packet byte length")
    data = bytes(data)
    words = HEADER.unpack_from(data)
    _require(words[:2] == (MAGIC, VERSION) and words[12:] == (len(SECTIONS), 0, 0, 0),
             "header magic/version/reserved words")
    _require(words[4] in (1, 2), "unknown procedural kind")
    _require(DIRECTORY_ENTRY.unpack_from(data, HEADER.size) == (DATA_OFFSET, 1),
             "control section bounds")
    control = struct.unpack_from("<4I", data, DATA_OFFSET)
    spec = _spec(PrototypeSpec("box" if words[4] == 1 else "sphere", *words[5:8],
                               _float(control[0]), tuple(_float(x) for x in control[1:])))
    _owner(words[2], words[3], spec)
    if owner is not None:
        _require(_integer(owner, 1, 0xffffffff) and words[2] == owner, "foreign owner")
    if ordinal is not None:
        _require(_integer(ordinal, 2, 3) and words[3] == ordinal, "foreign ordinal")
    tables, welded, cap_rings = _tables(spec)
    canonical = _encode(spec, words[2], words[3], tables, welded)
    _require(data == canonical, "noncanonical header, directory or procedural data")
    _evaluate(spec, tables, cap_rings)
    return Packet(spec, words[2], words[3], len(tables["Triangle"]), welded,
                  len(tables["Alias"]), tables, data)


def _dot(v):
    x, y, z = (_stage(x * x) for x in v)
    return _stage(_stage(x + y) + z)


def _sub(a, b):
    return tuple(_stage(x - y) for x, y in zip(a, b, strict=True))


def _cross(a, b):
    return tuple(_stage(_stage(a[j] * b[k]) - _stage(a[k] * b[j]))
                 for j, k in ((1, 2), (2, 0), (0, 1)))


def _positions(spec, tables, cap_rings):
    if spec.kind == "box":
        positions = [tuple(_stage(k - .5) for k in key) for key in tables["SeedKey"]]
        for prior, count, first, _ in tables["Level"]:
            _require(len(positions) == prior, "stencil prior-level count")
            output = []
            for row in range(first, first + count):
                begin, end = tables["StencilOffset"][row][0], tables["StencilOffset"][row + 1][0]
                value = (0., 0., 0.)
                for source, weight in tables["Term"][begin:end]:
                    weight = _float(weight)
                    value = tuple(_stage(x + _stage(y * weight))
                                  for x, y in zip(value, positions[source], strict=True))
                output.append(value)
            positions = output
        return positions
    positions = []
    for j, latitude in enumerate(tables["Latitude"]):
        sine, y = map(_float, latitude)
        for k in range(spec.sectors):
            angle = (k + (j > 0)) % spec.sectors
            x, z = map(_float, tables["Longitude"][angle])
            positions.append((_stage(x * sine), y, _stage(z * sine)))
    inverse = _float(CAP_INVERSE_WORDS[spec.sectors - 8])
    for ring in cap_rings:
        center = (0., 0., 0.)
        for vertex in ring:
            center = tuple(_stage(x + _stage(y * inverse))
                           for x, y in zip(center, positions[vertex], strict=True))
        positions.append(center)
    return positions


def _offset(scaled, raw):
    # Preserve the admitted output-only staged FTZ result without performing
    # arithmetic on a subnormal control. A finite-domain proof establishes
    # that it cannot affect a nonzero product or cause normal cancellation.
    magnitude = raw & 0x7fffffff
    if 0 < magnitude < 0x00800000:
        return _float(raw & 0x80000000) if _bits(scaled) & 0x7fffffff == 0 else scaled
    return _stage(scaled + _float(raw))


def _evaluate(spec, tables, cap_rings):
    positions = _positions(spec, tables, cap_rings)
    _require(all(math.isfinite(x) and abs(x) <= 128 for p in positions for x in p),
             "finite position domain")
    threshold = _stage(1e-20)
    normals, uv = [], []
    for alias, (welded,) in enumerate(tables["Alias"]):
        center, accum = positions[welded], (0., 0., 0.)
        begin = tables["NormalStart"][alias][0]
        end = tables["NormalStart"][alias + 1][0]
        for a, b in tables["NormalPair"][begin:end]:
            a, b = _sub(positions[a], center), _sub(positions[b], center)
            aa, bb = _dot(a), _dot(b)
            denominator = _stage(aa * bb)
            if spec.kind == "box":
                _require(min(aa, bb) >= 2**-24, "box edge squared length")
                inverse = _stage(1 / math.sqrt(denominator))
            else:
                if denominator <= threshold:
                    continue
                inverse = _stage(1 / denominator)
            cross = _cross(a, b)
            accum = tuple(_stage(x + _stage(y * inverse))
                          for x, y in zip(accum, cross, strict=True))
        squared = _dot(accum)
        _require(squared > threshold, "normal accumulator below safe threshold")
        if spec.kind == "box":
            _require(squared >= 2**-12, "box smooth-normal squared length")
        inverse = _stage(1 / math.sqrt(squared))
        normals.append(tuple(_stage(x * inverse) for x in accum))
        if spec.kind == "box":
            uv.append((0., 0.))
        else:
            x, y, z = (_offset(_stage(p * spec.uv_scale), _bits(offset))
                       for p, offset in zip(center, spec.uv_offset, strict=True))
            axis = _stage(_stage(x * x) + _stage(z * z))
            _require(axis > 2**-36, "cylindrical UV projection near its axis")
            angle = _stage(math.atan2(x, z))
            uv.append((_stage(.5 - _stage(angle / _stage(math.tau))), _stage(-y)))
    vertices = []
    for triangle in tables["Triangle"]:
        corners = [positions[tables["Alias"][alias][0]] for alias in triangle]
        cross = _cross(_sub(corners[1], corners[0]), _sub(corners[2], corners[0]))
        _require(_dot(cross) > threshold, "degenerate binary32 triangle")
        vertices.extend((*positions[tables["Alias"][alias][0]], *normals[alias], *uv[alias])
                        for alias in triangle)
    _require(all(math.isfinite(x) and abs(x) <= 4096 for vertex in vertices for x in vertex),
             "finite expanded vertex domain")
    return tuple(vertices)


def evaluate(packet):
    """Return CPU binary32 reference (XYZ, normal XYZ, UV) expanded vertices.

    This is admission/reference arithmetic, not native execution or an
    original-player/libm identity claim. Aliases retain independent normal
    rows and the unmodified cylindrical branch-crossing interpolation.
    """
    _require(isinstance(packet, Packet), "expected a decoded packet")
    # Evaluate from the immutable canonical packet bytes, not a caller-mutated
    # tables mapping. Decode also rechecks owner, topology and numeric admission.
    admitted = decode(packet.data, owner=packet.owner, ordinal=packet.ordinal)
    _, _, cap_rings = _tables(admitted.spec)
    return _evaluate(admitted.spec, admitted.tables, cap_rings)
