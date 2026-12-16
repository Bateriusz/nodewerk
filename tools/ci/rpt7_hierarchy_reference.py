"""Independent rational post/output witness for the neutral RPT7 native proof.

The observed off image supplies logical RGB8 values, not unrounded raster
samples. This module neither reconstructs geometry nor imports production
post, Q8-normalization, shader-generation or sampling helpers for its oracle.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
EXTENT = (96, 64)
POOL = (32, 64)
TICK = 2400
D = 12
FRAME_BYTES = 96 * 64 * 16
VARIANTS = ("off", "a", "b")
ADD = (17, 33, 65)
MULTIPLY = {"a": (128, 128, 128), "b": (96, 160, 224)}
EDGES = {"a": (9, 17, 33), "b": (6, 21, 57)}
OFFSETS = (-10, -2, 6, 14)
SUBTRACT = (1, 2, 3)


def need(condition, reason):
    if not condition:
        raise ValueError("RPT7 reference: " + reason)


def neutral_document(variant):
    """Edit the authoritative factory, including its unchanged geometry owners."""
    need(variant in VARIANTS, "unknown neutral variant")
    # These imports are source dependencies, not numerical oracle dependencies.
    for directory in (ROOT / "tests", ROOT / "tools"):
        if str(directory) not in sys.path:
            sys.path.insert(0, str(directory))
    from test_nw06_raster_hierarchy import hierarchy_document, curve

    document = hierarchy_document()
    document.source_name = f"neutral-rpt7-{variant}.nwgraph"
    document.settings.update(nw06_output_width="96", nw06_output_height="64")
    params = document.nodes["render"].params
    params["content_aspect"] = ["3", "2"]
    recipe = {"version": 4, "pool_extent": list(POOL),
              "seed_gain_code": 0 if variant == "off" else 255,
              "passes": [{"kind": "quarter", "axis": "x", "offsets_q2": list(OFFSETS), "weight_code": 64}],
              "subtract_rgb8": list(SUBTRACT), "tint_gain_code": 340, "merge": "smooth"}
    add = (0, 0, 0) if variant == "off" else ADD
    multiply = (255, 255, 255) if variant == "off" else MULTIPLY[variant]
    layers = {"version": 3, "layers": [
        {"blend": blend, "rect_q16": [0, 0, 65536, 65536], "color": curve(tuple(v * 256 for v in codes))}
        for blend, codes in (("add", add), ("multiply", multiply))]}
    params["rgb_filter"] = [json.dumps(recipe, sort_keys=True, separators=(",", ":"))]
    params["screen_layers"] = [json.dumps(layers, sort_keys=True, separators=(",", ":"))]
    return document


def graph_bytes(variant):
    import nw03_compiler as compiler
    return compiler.emit_semantic_graph_text(neutral_document(variant)).encode("utf-8")


def q8(value):
    """Nearest half up in code units; the store saturates to [0,255]."""
    value = Fraction(value)
    rounded = (2 * value.numerator + value.denominator) // (2 * value.denominator)
    return max(0, min(255, rounded))


def binary32_word(value):
    """Positive normal rational -> nearest-even IEEE754, using integers only."""
    value = Fraction(value)
    need(0 <= value <= 1, "normalization operand outside [0,1]")
    if not value:
        return 0
    numerator, denominator = value.numerator, value.denominator
    exponent = numerator.bit_length() - denominator.bit_length()
    if (numerator < denominator << exponent if exponent >= 0 else numerator << -exponent < denominator):
        exponent -= 1
    need(exponent >= -126, "unexpected subnormal normalization operand")
    quotient, remainder = divmod(numerator << (23 - exponent), denominator)
    quotient += int(2 * remainder > denominator or (2 * remainder == denominator and quotient & 1))
    if quotient == 1 << 24:
        quotient >>= 1
        exponent += 1
    return ((exponent + 127) << 23) | (quotient - (1 << 23))


# Constructed independently from exact fractions; no production normal_word.
WORDS = tuple(binary32_word(Fraction(code, 255)) for code in range(256))
CODES = {word: code for code, word in enumerate(WORDS)}


def pixel_codes(words, where):
    need(len(words) == 4 and words[3] == 0x3F800000, f"alpha is not exactly one at {where}")
    need(all(word in CODES for word in words[:3]), f"non-Q8 binary32 lattice at {where}")
    return tuple(CODES[word] for word in words[:3])


def decode_codes(raw):
    need(type(raw) is bytes and len(raw) == FRAME_BYTES, "wrong 96x64 RGBA32F extent")
    return tuple(pixel_codes(words, (i % 96, i // 96))
                 for i, words in enumerate(struct.iter_unpack("<4I", raw)))


def sample_row(row, coordinate):
    """Exact clamp-to-edge linear sampling, including negative half positions."""
    coordinate = Fraction(coordinate)
    cell = coordinate.numerator // coordinate.denominator
    fraction = coordinate - cell
    left = row[max(0, min(len(row) - 1, cell))]
    right = row[max(0, min(len(row) - 1, cell + 1))]
    return tuple((1 - fraction) * a + fraction * b for a, b in zip(left, right, strict=True))


def quarter_row(row):
    result = []
    for x in range(len(row)):
        samples = [sample_row(row, x + Fraction(offset, 4)) for offset in OFFSETS]
        first = tuple(q8((a + b) * Fraction(64, 255)) for a, b in zip(*samples[:2], strict=True))
        result.append(tuple(q8(a + (b + c) * Fraction(64, 255))
                            for a, b, c in zip(first, *samples[2:], strict=True)))
    return tuple(result)


def tint_grid(seed):
    need(len(seed) == 32 * 64, "wrong seed grid")
    tinted = []
    for y in range(64):
        for pixel in quarter_row(seed[32*y:32*(y+1)]):
            tinted.append(tuple(q8(Fraction(max(0, value - subtract) * 340, 255))
                                for value, subtract in zip(pixel, SUBTRACT, strict=True)))
    return tuple(tinted)


def late(code, channel, variant):
    need(variant in MULTIPLY and 0 <= channel < 3, "invalid layer control")
    added = q8(code + ADD[channel])
    return q8(Fraction(added * MULTIPLY[variant][channel], 255))


def merged(main_numerator, branch_numerator):
    need(0 <= main_numerator <= 255*D and 0 <= branch_numerator <= 255*D,
         "sample numerator exceeds its rational domain")
    return q8(Fraction(main_numerator * (255*D - branch_numerator) + branch_numerator * 255*D,
                       255*D*D))


def interval(off_code, branch_numerator, channel, variant):
    need(type(off_code) is int and 0 <= off_code <= 255, "invalid off code")
    low = max(0, D*off_code - D//2)
    high = min(255*D, D*off_code + D//2 - 1)
    return (late(merged(low, branch_numerator), channel, variant),
            late(merged(high, branch_numerator), channel, variant))


def branch_numerators(tinted, x, y):
    values = sample_row(tinted[y*32:(y+1)*32], Fraction(x - 1, 3))
    integers = tuple(value * D for value in values)
    need(all(value.denominator == 1 for value in integers), "branch is not on the declared D12 lattice")
    return tuple(int(value) for value in integers)


def check_edges(codes, variant):
    expected = (0, 0, 0) if variant == "off" else EDGES[variant]
    for y in (*range(4), *range(60, 64)):
        for x in range(96):
            need(codes[y*96+x] == expected, f"fixed-row {variant} differs at {(x, y)}: expected {expected}")


def code_hash(codes):
    return sha256(bytes(c for pixel in codes for c in pixel)).hexdigest()


@dataclass(frozen=True)
class Reference:
    off: tuple
    seed: tuple
    tinted: tuple
    evidence: dict


def prepare(off_raw):
    off = decode_codes(off_raw)
    check_edges(off, "off")
    nonblack = sum(any(pixel) for pixel in off)
    distinct = len(set(off))
    need(nonblack >= 16 and distinct >= 4, "off image lacks required nontrivial geometry output")
    seed = tuple(off[y*96 + 3*x+1] for y in range(64) for x in range(32))
    need(len(set(seed)) >= 2, "seed image has no distinguishing values")
    tinted = tint_grid(seed)
    need(any(any(pixel) for pixel in tinted), "post branch is inactive after tint")
    # Prove at least one final observable distinction, after both late stores.
    discriminating = 0
    for y in range(64):
        for x in range(96):
            branch = branch_numerators(tinted, x, y)
            before = off[y*96+x]
            for variant in ("a", "b"):
                for channel in range(3):
                    low, high = interval(before[channel], branch[channel], channel, variant)
                    disabled = late(before[channel], channel, variant)
                    discriminating += int(not low <= disabled <= high)
    need(discriminating > 0, "enabled filter is indistinguishable after the late stores")
    return Reference(off, seed, tinted, {
        "off_rgb8_sha256": code_hash(off), "seed_rgb8_sha256": code_hash(seed),
        "tint_rgb8_sha256": code_hash(tinted), "nonblack_off_pixels": nonblack,
        "distinct_off_rgb": distinct, "distinct_seed_rgb": len(set(seed)),
        "nonzero_tint_pixels": sum(any(p) for p in tinted),
        "discriminating_channels": discriminating, "denominator": D,
        "scope": "post/output intervals from observed Q8 off samples; no geometry image oracle"})


def check_frame(raw, reference, variant):
    need(variant in MULTIPLY, "output must be A or B")
    codes = decode_codes(raw)
    check_edges(codes, variant)
    singletons = ambiguous = largest = 0
    for y in range(64):
        for x in range(96):
            branch = branch_numerators(reference.tinted, x, y)
            index = y*96+x
            for channel, actual in enumerate(codes[index]):
                low, high = interval(reference.off[index][channel], branch[channel], channel, variant)
                need(low <= actual <= high,
                     f"{variant} output outside [{low},{high}] at {(x, y, channel)}: received {actual}")
                singletons += int(low == high)
                ambiguous += int(low != high)
                largest = max(largest, high-low)
    return {"rgb8_sha256": code_hash(codes), "singleton_channels": singletons,
            "ambiguous_channels": ambiguous, "maximum_interval_width": largest,
            "fixed_row_rgb": list(EDGES[variant]), "checked_channels": 96*64*3}


def _rejection(action, required):
    try:
        action()
    except ValueError as error:
        reason = str(error)
        need(required in reason, "negative failed at a different boundary: " + reason)
        return reason
    raise ValueError("RPT7 reference: negative was accepted")


def negative_controls(actual_a, reference):
    stale = _rejection(lambda: check_frame(actual_a, reference, "b"), "fixed-row b")
    # On a black input reversing multiply/add leaves [17,33,65].
    reordered = tuple(q8(Fraction(0 * multiplier, 255) + add)
                      for add, multiplier in zip(ADD, MULTIPLY["a"], strict=True))
    order = _rejection(lambda: need(reordered == EDGES["a"], "fixed-row a reordered multiply/add"), "fixed-row")
    # Removing the last Q8 store leaves a nonlattice normalized rational.
    omitted = tuple(binary32_word(Fraction(add * multiplier, 255*255))
                    for add, multiplier in zip(ADD, MULTIPLY["a"], strict=True))
    store = _rejection(lambda: pixel_codes((*omitted, 0x3F800000), "omitted-store"), "non-Q8")
    return {"stale_a_as_b": stale, "multiply_then_add": order, "omitted_multiply_store": store}
