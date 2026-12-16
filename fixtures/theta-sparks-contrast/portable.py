"""On-demand #295 source and address controls. No archive or native input."""
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack_from
import sys


# Exact Git blob contents (LF), not the bytes of a production package.
SOURCE = {
    "samples/theta/theta.nwgraph":
        "12bbee5bc0d8bf049ef6ccbcba60a220ec314c120731e82e423e2737f9d8de79",
    "samples/theta/tripod_array.nwgraph":
        "7fd7aed1d552c94b23c866ec27e264731d7b8edbebabda9a25d539a2a440cdc0",
    "tools/nw06_retained_procedural_shaders.py":
        "c3114992c06234a5f4b3c3713235293d32aa5f153a7b7cf6791d1660112acbb7",
    "tools/nw06_retained_prototype.py":
        "84487bb397c8da87aa361745e5bc21849ecd3decac50a25eb85126048d4a259c",
    "tools/nw06_retained_procedural.py":
        "4d827a7391c52c6652f95cea130d2d9476c0ba1203bb225f29f2d7c20696578e",
}


class Rejected(ValueError):
    """The witness did not meet its contract."""


class Guard(Rejected):
    """An invalid read was refused before dereference."""


def check_sources(read_bytes):
    for path, digest in SOURCE.items():
        data = read_bytes(path)
        # Allow uniform checkout conversion, not mixed or stray CRs.
        if b"\r" in data and data.count(b"\r\n") == data.count(b"\n"):
            data = data.replace(b"\r\n", b"\n")
        if sha256(data).hexdigest() != digest:
            raise Rejected(f"source mismatch: {path}")


# Independent shape, in source declaration order after excluding Uv0 and Mask.
# Site, live name, rows, DWORDs per row, operator on the loaded word.
N, M = 27, 20
TRIANGLES = 2 * N * M + 2 * N
FAMILIES = (
    ("sphere.row", "Part0Latitude", M + 1, 2, "asfloat"),
    ("sphere.lon", "Part0Longitude", N, 2, "asfloat"),
    ("cap.upper", "Part0Upper", N, 1, "uint"),
    ("cap.lower", "Part0Lower", N, 1, "uint"),
    ("uv.span", "Part0Span", N * M + 2 * N, 2, "uint"),
    ("uv.alias", "Part0Vertex", 4 * N * M + 6 * N, 1, "uint"),
    ("normal.pair", "Part0Edge", 2406, 2, "uint"),
    ("emit.corner", "Part0Corner", 3 * TRIANGLES, 4, "uint"),
    ("emit.face", "Part0Face", 3 * TRIANGLES, 1, "uint"),
)
BYTE_COUNT = 101_928


@dataclass(frozen=True)
class Load:
    site: str
    table: str
    base: int
    count: int
    stride: int
    offsets: tuple[int, ...]
    cast: str
    source: str = "raw:t1:space0"


# Executable portable scalar-load model. Offsets and strides in BYTES;
# these are operands, not a second copy of the expected directory.
PROGRAM = (
    Load("sphere.row", "Part0Latitude", 0, 21, 8, (0, 4), "asfloat"),
    Load("sphere.lon", "Part0Longitude", 168, 27, 8, (0, 4), "asfloat"),
    Load("cap.upper", "Part0Upper", 384, 27, 4, (0,), "uint"),
    Load("cap.lower", "Part0Lower", 492, 27, 4, (0,), "uint"),
    Load("uv.span", "Part0Span", 600, 594, 8, (0, 4), "uint"),
    Load("uv.alias", "Part0Vertex", 5352, 2322, 4, (0,), "uint"),
    Load("normal.pair", "Part0Edge", 14640, 2406, 8, (0, 4), "uint"),
    Load("emit.corner", "Part0Corner", 33888, 3402, 16, (0, 4, 8, 12), "uint"),
    Load("emit.face", "Part0Face", 88320, 3402, 4, (0,), "uint"),
)


def load(op, row, lane, fetch):
    if (type(row) is not int or not 0 <= row < op.count
            or type(lane) is not int or not 0 <= lane < len(op.offsets)):
        raise Guard("local index")
    # Use unbounded intermediate arithmetic; never wrap to a valid u32.
    address = op.base + row * op.stride + op.offsets[lane]
    if address % 4 or not 0 <= address <= BYTE_COUNT - 4:
        raise Guard("raw view extent")
    word = fetch(op.source, address)
    if op.cast == "uint":
        return word
    if op.cast == "asfloat":
        return unpack_from("<f", pack("<I", word))[0]
    raise Rejected("unknown conversion")


def marker(family, row, lane):
    # Unique synthetic words, not geometry. Finite float32 bit patterns in
    # the first two families; high bit set on unsigned integer samples.
    return (0x3F000000 if family < 2 else 0xA0000000) | family << 16 | row << 2 | lane


def sentinels():
    return b"".join(pack("<I", marker(i, row, lane))
                    for i, (_, _, count, width, _) in enumerate(FAMILIES)
                    for row in range(count) for lane in range(width))


def check_guard(reader, op, row, lane):
    def forbidden(*_):
        raise Rejected("access before guard")

    try:
        reader(op, row, lane, forbidden)
    except Guard:
        return
    raise Rejected("missing guard")


def check_model(program, payload, reader=load):
    """Replay the synthetic domain, NOT a DXIL or archived-table verifier."""
    if type(payload) is not bytes or len(payload) != BYTE_COUNT:
        raise Rejected("wrong payload extent")
    if len(program) != len(FAMILIES):
        raise Rejected("incomplete or additional family")
    expected = 0
    for i, (op, family) in enumerate(zip(program, FAMILIES, strict=True)):
        site, table, count, width, conversion = family
        if (op.site, op.table, op.cast, op.source) != (site, table, conversion, "raw:t1:space0"):
            raise Rejected("wrong family, site, conversion or source")
        if (len(op.offsets) != width or op.count != count
                or any(type(x) is not int or not 0 <= x <= 0xFFFFFFFF
                       for x in (op.count, op.base, op.stride, *op.offsets))):
            raise Rejected("bad operands")
        # No physical bounds guard alone can catch a spill into the next table.
        for invalid in (-1, True, 0.0, count, 0xFFFFFFFF, 1 << 32):
            check_guard(reader, op, invalid, 0)
        for invalid in (-1, False, 0.0, width, 0xFFFFFFFF, 1 << 32):
            check_guard(reader, op, 0, invalid)

        for row in range(count):
            for lane in range(width):
                target = marker(i, row, lane)
                reads = []

                def fetch(source, address):
                    if source != "raw:t1:space0" or type(address) is not int or address != expected:
                        raise Rejected(f"wrong raw address at {site}[{row},{lane}]")
                    word, = unpack_from("<I", payload, address)
                    reads.append(word)
                    return word

                value = reader(op, row, lane, fetch)
                if reads != [target]:
                    raise Rejected(f"missing, repeated or wrong word at {site}[{row},{lane}]")
                if conversion == "asfloat":
                    if type(value) is not float or pack("<f", value) != target.to_bytes(4, "little"):
                        raise Rejected("reinterpreted float bits")
                elif type(value) is not int or value != target:
                    raise Rejected("unsigned value")
                expected += 4
    if expected != BYTE_COUNT:
        raise Rejected("domain does not cover the view")
    return expected // 4


def must_reject(label, operation, *args):
    try:
        operation(*args)
    except Rejected:
        return
    raise RuntimeError(f"false acceptance: {label}")


def controls():
    data = sentinels()
    checked = check_model(PROGRAM, data)

    def wrong(index, **changes):
        ops = list(PROGRAM)
        ops[index] = replace(ops[index], **changes)
        must_reject(str(changes), check_model, ops, data)

    # Keep names, logical spans and bytes fixed; swap the actual load operands.
    swapped = list(PROGRAM)
    swapped[2] = replace(PROGRAM[2], base=492)
    swapped[3] = replace(PROGRAM[3], base=384)
    must_reject("swapped cap loads", check_model, swapped, data)
    # Conversely keep the loads fixed. No candidate-provided seal is trusted.
    mixed = data[:384] + data[492:600] + data[384:492] + data[600:]
    must_reject("swapped cap payload", check_model, PROGRAM, mixed)
    must_reject("truncated", check_model, PROGRAM, data[:-4])
    must_reject("padded", check_model, PROGRAM, data + bytes(4))
    must_reject("missing site", check_model, PROGRAM[:-1], data)
    wrong(0, offsets=(4, 0))
    wrong(0, stride=4)
    wrong(0, base=1)
    wrong(0, base=0xFFFFFFFC)
    wrong(0, base=BYTE_COUNT)
    wrong(0, base=False)
    wrong(0, cast="uint")
    wrong(0, table="Part0Uv0")
    wrong(4, table="Part0Mask")
    wrong(2, source="literal")
    wrong(7, count=3403)

    def premature(op, row, lane, fetch):
        fetch(op.source, op.base)
        return load(op, row, lane, fetch)

    def fallback(op, row, lane, fetch):
        if op.site == "cap.upper" and row == 1 and lane == 0:
            return marker(2, 1, 0)  # Correct bits, but not a raw load.
        return load(op, row, lane, fetch)

    must_reject("pre-guard fetch", check_model, PROGRAM, data, premature)
    must_reject("live literal", check_model, PROGRAM, data, fallback)
    return checked


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("No inputs accepted: archive admission is blocked")
    root = Path(__file__).resolve().parents[2]
    check_sources(lambda path: (root / path).read_bytes())
    print(f"Source pins: {len(SOURCE)}; synthetic words: {controls()}; archive: BLOCKED")
