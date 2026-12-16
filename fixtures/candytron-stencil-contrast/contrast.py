"""Opt-in #290 M1.1 portable witness, not a native or shipping test."""

from argparse import ArgumentParser
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import math
import re
import struct
from typing import Callable


# Independently pinned source authority: main ddefa593; see README.
SOURCE_PINS = (
    (33350, "200b97b490de98d35a3780107dc58b5bc16ee5892bdc29c1ea3fa8e24494c331"),
    (818, "d56f1a7fd9157ff974845ef0c07091c2232785d7c9d62790e775934c9f5a0b66"),
    (17185, "08b6315afd33e121e426770189c594fd596e3503d5684e2e7014ca572f5e4b6a"),
    (68037, "08f1af2528b188c23d04605cb29cf9ce9f6a4570163815a432e0d3cf6798d45a"),
    (278631, "75e39e0f53e0c8162f98edfe5d6e4242f80003e65ca4e3723244d766bba92d22"),
)
SOURCE_ROLES = ("graph", "seed", "level1", "level2", "level3")
LEVEL_LAYOUT = ((18, 66, 722), (66, 258, 2882), (258, 1026, 11522))
U32 = struct.Struct("<I")
F32 = struct.Struct("<f")
PAYLOAD_BYTES = 96284
DISPATCH_LANES = 17 * 64
TERM_BASE = 4108


class InvalidWitness(ValueError):
    """The evidence does not establish exact source and transport parity."""


@dataclass(frozen=True)
class Stencils:
    offsets: tuple[int, ...]
    terms: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class StockReference:
    level2: tuple[int, ...]
    level3: tuple[int, ...]
    stencils: Stencils


def _f32(value: float) -> float:
    return F32.unpack(F32.pack(value))[0]


def _float_from_bits(word: int) -> float:
    return F32.unpack(U32.pack(word))[0]


def _bits(value: float) -> int:
    return U32.unpack(F32.pack(value))[0]


def _unique(pattern: bytes, source: bytes) -> tuple[bytes, ...]:
    matches = tuple(re.finditer(pattern, source, flags=re.MULTILINE))
    if len(matches) != 1:
        raise InvalidWitness("missing or ambiguous stock literal")
    return matches[0].groups()


def _tuples(body: bytes, pattern: bytes, count: int) -> tuple:
    # fullmatch prevents silently skipping malformed or unexpected tokens.
    matches = tuple(re.finditer(pattern, body))
    if len(matches) != count or b",".join(m[0] for m in matches) != body:
        raise InvalidWitness("invalid stock constructor sequence")
    return tuple(m.groups() for m in matches)


def _stock_grid(source: bytes) -> tuple[int, ...]:
    (body,) = _unique(rb"^static const uint3 Grid\[18\]=\{([^\n]*)\};$", source)
    grid = _tuples(body, rb"uint3\((\d+)u,(\d+)u,(\d+)u\)", 18)
    denom = tuple(map(int, _unique(rb"Grid\[i\]\)/float3\((\d+),(\d+),(\d+)\)-0\.5;", source)))
    pair = rb"asfloat\(uint3\(0x([0-9a-f]{8})u,0x([0-9a-f]{8})u,0x([0-9a-f]{8})u\)\)"
    words = _unique(rb"precise float3 p=q\*" + pair + rb"\+" + pair + rb";", source)
    values = tuple(_float_from_bits(int(word, 16)) for word in words)
    return tuple(
        _bits(_f32(_f32(_f32(int(g) / d) - .5) * scale) + shift)
        for row in grid
        for g, d, scale, shift in zip(row, denom, values[:3], values[3:], strict=True)
    )


def _stock_stencils(source: bytes, old: int, rows: int, terms: int) -> Stencils:
    (offset_raw,) = _unique(rb"^static const uint Offsets\[" + str(rows + 1).encode()
                           + rb"\]=\{([^\n]*)\};$", source)
    if not re.fullmatch(rb"\d+u(?:,\d+u)*", offset_raw):
        raise InvalidWitness("invalid stock offset sequence")
    offsets = tuple(int(word[:-1]) for word in offset_raw.split(b","))
    (term_raw,) = _unique(rb"^static const uint2 Terms\[" + str(terms).encode()
                         + rb"\]=\{([^\n]*)\};$", source)
    pairs = tuple((int(i), int(w, 16))
                  for i, w in _tuples(term_raw, rb"uint2\((\d+)u,0x([0-9a-f]{8})u\)", terms))
    if (len(offsets) != rows + 1 or offsets[0] != 0 or offsets[-1] != terms
            or any(a >= b for a, b in zip(offsets, offsets[1:]))
            or any(i >= old or not math.isfinite(_float_from_bits(w)) for i, w in pairs)):
        raise InvalidWitness("stock stencil bounds")
    return Stencils(offsets, pairs)


def _stock_step(previous: tuple[int, ...], stencil: Stencils) -> tuple[int, ...]:
    # The stock replay has no dependency on the raw byte evaluator.
    positions = tuple(map(_float_from_bits, previous))
    return tuple(_bits(_stock_scalar(positions, stencil.terms[start:stop], xyz))
                 for start, stop in zip(stencil.offsets, stencil.offsets[1:])
                 for xyz in range(3))


def _stock_scalar(positions: tuple[float, ...], row: tuple, xyz: int) -> float:
    value = 0.0
    for index, word in row:
        product = _f32(positions[3 * index + xyz] * _float_from_bits(word))
        value = _f32(value + product)
    return value


def reference(graph: bytes, seed: bytes, level1: bytes, level2: bytes, level3: bytes) -> StockReference:
    """Authenticate all stock source identities before parsing or replay."""
    sources = (graph, seed, level1, level2, level3)
    for role, raw, (n, digest) in zip(SOURCE_ROLES, sources, SOURCE_PINS, strict=True):
        if type(raw) is not bytes or len(raw) != n or sha256(raw).hexdigest() != digest:
            raise InvalidWitness(f"wrong stock source: {role}")
    position = _stock_grid(seed)
    for source, layout in zip((level1, level2), LEVEL_LAYOUT[:2], strict=True):
        position = _stock_step(position, _stock_stencils(source, *layout))
    stencil = _stock_stencils(level3, *LEVEL_LAYOUT[2])
    return StockReference(position, _stock_step(position, stencil), stencil)


def candidate_address(role: str, index: int) -> int:
    if role == "offset":
        return index * 4
    if role == "index":
        return TERM_BASE + index * 8
    if role == "weight":
        return TERM_BASE + index * 8 + 4
    raise InvalidWitness("unknown raw read role")


def _pack_words(words: tuple[int, ...]) -> bytes:
    return struct.pack(f"<{len(words)}I", *words)


def candidate_store(write: Callable[[int, int], None], index: int, word: int) -> None:
    write(index, word)


def verify_transport(
    stock: StockReference,
    level2: bytes,
    raw: bytes,
    *,
    address: Callable[[str, int], int] = candidate_address,
    store: Callable[[Callable[[int, int], None], int, int], None] = candidate_store,
) -> tuple[int, ...]:
    """Check all executed candidate loads and writes against the independent replay."""
    if type(level2) is not bytes or level2 != _pack_words(stock.level2):
        raise InvalidWitness("level 2 input differs from authenticated stock replay")
    if type(raw) is not bytes or len(raw) != PAYLOAD_BYTES:
        raise InvalidWitness("raw payload length or immutability")
    offsets, pairs = stock.stencils.offsets, stock.stencils.terms
    previous = tuple(map(_float_from_bits, struct.unpack("<774I", level2)))
    output = [0] * 3078
    written = bytearray(len(output))

    def write(index: int, word: int) -> None:
        if type(index) is not int or not 0 <= index < len(output):
            raise InvalidWitness("level 3 write index out of bounds")
        if type(word) is not int or not 0 <= word <= 0xffffffff:
            raise InvalidWitness("invalid level 3 output word")
        if written[index]:
            raise InvalidWitness("duplicate level 3 write")
        output[index], written[index] = word, 1

    def load(role: str, idx: int) -> int:
        # Independent expected address formulas avoid trusting candidate_address.
        if role == "offset":
            expected_addr, expected_word = 4 * idx, offsets[idx]
        else:
            lane = 0 if role == "index" else 1
            expected_addr, expected_word = 4 * (len(offsets) + 2 * idx + lane), pairs[idx][lane]
        addr = address(role, idx)
        if type(addr) is not int or addr < 0 or addr % 4 or addr > len(raw) - 4:
            raise InvalidWitness(f"raw {role} address outside alignment/range")
        if addr != expected_addr:
            raise InvalidWitness(f"wrong raw {role} address")
        observed = U32.unpack_from(raw, addr)[0]
        if observed != expected_word:
            raise InvalidWitness(f"raw {role} word differs from stock")
        return observed

    for lane in range(DISPATCH_LANES):
        # Must precede even the first load of Offsets.
        if lane >= 1026:
            continue
        start, stop = load("offset", lane), load("offset", lane + 1)
        if not start < stop <= 11522:
            raise InvalidWitness("invalid stencil range")
        result = [0.0, 0.0, 0.0]
        for q in range(start, stop):
            index, word = load("index", q), load("weight", q)
            if index >= 258:
                raise InvalidWitness("previous vertex index out of bounds")
            weight = _float_from_bits(word)
            for xyz in range(3):
                result[xyz] = _f32(result[xyz] + _f32(previous[index * 3 + xyz] * weight))
        for xyz, component in enumerate(result):
            store(write, lane * 3 + xyz, _bits(component))
    if not all(written):
        raise InvalidWitness("incomplete level 3 writes")
    actual = tuple(output)
    if actual != stock.level3:
        raise InvalidWitness("different level 3 output")
    return actual


def _read_exact(path: Path, size: int) -> bytes:
    # Bound reads even on a too-large input. No path is reported in the receipt.
    with path.open("rb") as stream:
        return stream.read(size + 1)


def main() -> int:
    parser = ArgumentParser(description=__doc__)
    for role in (*SOURCE_ROLES, "previous", "payload"):
        parser.add_argument(role, type=Path)
    args = parser.parse_args()
    try:
        stock = reference(*(_read_exact(getattr(args, role), pin[0])
                            for role, pin in zip(SOURCE_ROLES, SOURCE_PINS, strict=True)))
        result = verify_transport(stock, _read_exact(args.previous, 3096),
                                  _read_exact(args.payload, PAYLOAD_BYTES))
    except OSError:
        parser.exit(1, "M1.1 REFUSED: cannot read input\n")
    except InvalidWitness as error:
        parser.exit(1, f"M1.1 REFUSED: {error}\n")
    print(f"M1.1 SOURCE_TRANSPORT_MATCH level2_words=774 level3_words={len(result)} "
          f"level3_sha256={sha256(_pack_words(result)).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
