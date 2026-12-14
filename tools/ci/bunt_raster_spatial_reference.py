"""Independent exact RGB-filter oracle, preserving the frozen #200 R2 sequence.

This standard-library port keeps the frozen oracle's unreduced 4*extent
coordinates and integer rational stores. It imports no product filter helper
or shader arithmetic. Version 1 retains its approved vectors/hashes; version 2
adds the explicitly selected pre-gain addition and its separate wrong-rule controls.
"""
from dataclasses import dataclass
import hashlib
import math
import struct

VALUE_TOLERANCE = 1 / 255 + 2e-6
LATTICE_TOLERANCE = 2**-20
MUTANTS = ("normalized-taps", "omit-pair-store", "reverse-passes", "luminance",
           "nearest", "wrap", "corner-centers", "omit-grade",
           "omit-combine-quantization", "omit-combine-clipping", "late-first", "stale-zero-branch")
PREFILTER_MUTANTS = ("omit-add", "swap-channels", "move-add-after-blur", "omit-pre-gain-clamp",
                     "add-before-sample", "add-after-gain", "premature-sample-store")


@dataclass(frozen=True)
class Image:
    width: int
    height: int
    pixels: tuple

    def __post_init__(self):
        if self.width < 1 or self.height < 1 or len(self.pixels) != self.width * self.height:
            raise ValueError("spatial reference: inconsistent image extent")


def q8(numerator, denominator, clip=True):
    if numerator < 0 or denominator <= 0:
        raise ValueError("spatial reference: invalid rational")
    code = (2 * numerator + denominator) // (2 * denominator)
    return min(255, code) if clip else code


def sample(image, width, height, offset=(0, 0), *, mutant=None):
    def axis(source, destination, delta):
        denominator = 4 * destination
        result = []
        for position in range(destination):
            numerator = (4 * position * source if mutant == "corner-centers" else
                         2 * (2 * position + 1) * source - 2 * destination) + delta * destination
            index, remainder = divmod(numerator, denominator)
            if mutant == "wrap":
                first, second = index % source, (index + 1) % source
            else:
                first, second = min(max(index, 0), source - 1), min(max(index + 1, 0), source - 1)
            result.append((first, second, remainder))
        return result, denominator
    xs, dx = axis(image.width, width, offset[0])
    ys, dy = axis(image.height, height, offset[1])
    result = []
    for y0, y1, ry in ys:
        for x0, x1, rx in xs:
            if mutant == "nearest":
                result.append(image.pixels[(y1 if 2 * ry >= dy else y0) * image.width +
                                           (x1 if 2 * rx >= dx else x0)])
                continue
            c00, c10 = image.pixels[y0 * image.width + x0], image.pixels[y0 * image.width + x1]
            c01, c11 = image.pixels[y1 * image.width + x0], image.pixels[y1 * image.width + x1]
            result.append(tuple((c00[c] * (dx-rx) + c10[c] * rx) * (dy-ry) +
                                (c01[c] * (dx-rx) + c11[c] * rx) * ry for c in range(3)))
    return Image(width, height, tuple(result)), 1 if mutant == "nearest" else dx * dy


def render(base, recipe, *, mutant=None, late=(255, 255, 255)):
    if any(type(code) is not int or not 0 <= code <= 255 for rgb in base.pixels for code in rgb):
        raise ValueError("spatial reference: input is not RGB8")
    source = Image(base.width, base.height, tuple(tuple(rgb[c] * late[c] for c in range(3))
                   for rgb in base.pixels)) if mutant == "late-first" else base
    source_denominator = 255 if mutant == "late-first" else 1
    addition = recipe["input_add_rgb8"] if recipe["version"] == 2 else (0, 0, 0)
    if mutant == "swap-channels":
        addition = addition[::-1]
    if mutant in ("omit-add", "move-add-after-blur"):
        addition = (0, 0, 0)
    sampled_source = source
    if mutant == "add-before-sample":
        sampled_source = Image(source.width, source.height, tuple(tuple(
            min(rgb[c] + addition[c] * source_denominator, 255 * source_denominator)
            for c in range(3)) for rgb in source.pixels))
    pw, ph = recipe["pool_extent"]
    numerator, denominator = sample(sampled_source, pw, ph, mutant=mutant)
    divisor = denominator * source_denominator
    def seed(value, channel):
        add = 0 if mutant == "add-before-sample" else addition[channel]
        if mutant == "premature-sample-store":
            value = q8(value, divisor) * divisor
        if mutant == "add-after-gain":
            return q8(value * recipe["input_gain_code"] + add * divisor * 255, divisor * 255)
        value += add * divisor
        if mutant != "omit-pre-gain-clamp":
            value = min(value, 255 * divisor)
        return q8(value * recipe["input_gain_code"], divisor * 255)
    pool = Image(pw, ph, tuple(tuple(seed(value, channel) for channel, value in enumerate(rgb))
                             for rgb in numerator.pixels))
    trace = {"seed": pool, "first_pairs": [], "passes": []}
    rows = recipe["passes"][::-1] if mutant == "reverse-passes" else recipe["passes"]
    for row in rows:
        taps = [sample(pool, pw, ph, offset, mutant=mutant) for offset in row["offsets_q2"]]
        denominator = taps[0][1] * (4 if mutant == "normalized-taps" else 255)
        weight = 1 if mutant == "normalized-taps" else row["weight_code"]
        first_pixels, next_pixels = [], []
        for values in zip(*(image.pixels for image, _ in taps), strict=True):
            first, second = [], []
            for channel in range(3):
                a = (values[0][channel] + values[1][channel]) * weight
                b = (values[2][channel] + values[3][channel]) * weight
                stored = q8(a, denominator)
                first.append(stored)
                second.append(q8(a + b if mutant == "omit-pair-store" else stored * denominator + b,
                                 denominator))
            first_pixels.append(tuple(first)); next_pixels.append(tuple(second))
        trace["first_pairs"].append(Image(pw, ph, tuple(first_pixels)))
        pool = Image(pw, ph, tuple(next_pixels)); trace["passes"].append(pool)
    if mutant == "move-add-after-blur":
        pool = Image(pw, ph, tuple(tuple(min(rgb[c] + recipe["input_add_rgb8"][c], 255)
                                        for c in range(3)) for rgb in pool.pixels))
    grade = []
    for rgb in pool.pixels:
        if mutant == "omit-grade":
            grade.append(rgb)
        elif mutant == "luminance":
            gray = sum(code * weight for code, weight in zip(rgb, (2126, 7152, 722), strict=True))
            grade.append(tuple(q8(max(gray - tint * 10000, 0) * recipe["output_gain_code"], 2550000)
                               for tint in recipe["subtract_rgb8"]))
        else:
            grade.append(tuple(q8(max(code - tint, 0) * recipe["output_gain_code"], 255)
                               for code, tint in zip(rgb, recipe["subtract_rgb8"], strict=True)))
    trace["grade"] = Image(pw, ph, tuple(grade))
    branch, denominator = sample(trace["grade"], base.width, base.height, mutant=mutant)
    combined = tuple(tuple(original[c] * denominator +
                           (0 if mutant == "stale-zero-branch" else filtered[c]) * source_denominator
                           for c in range(3))
                     for original, filtered in zip(source.pixels, branch.pixels, strict=True))
    denominator *= source_denominator
    trace["combine_numerator"] = Image(base.width, base.height, combined)
    trace["combine_denominator"] = denominator
    codes = Image(base.width, base.height, tuple(tuple(q8(value, denominator, mutant != "omit-combine-clipping")
                                                       for value in rgb) for rgb in combined))
    trace["output_codes"] = codes
    return codes, trace


def values(codes, late):
    return Image(codes.width, codes.height, tuple(tuple(code * factor / 65025
                 for code, factor in zip(rgb, late, strict=True)) for rgb in codes.pixels))


def float32(image):
    return Image(image.width, image.height, tuple(struct.unpack("<3f", struct.pack("<3f", *rgb))
                                                 for rgb in image.pixels))


def lattice(image, late):
    failures, maximum = 0, 0.
    for rgb in image.pixels:
        failed = False
        for value, factor in zip(rgb, late, strict=True):
            if not math.isfinite(value):
                raise ValueError("spatial reference: nonfinite output")
            code = math.floor(value * 65025 / factor + .5) if factor else 0
            error = abs(value - code * factor / 65025)
            maximum = max(maximum, error)
            failed |= (code < 0 or code > 255 or error > LATTICE_TOLERANCE) if factor else value != 0
        failures += failed
    return {"failed_pixels": failures, "max_forward_error": maximum, "tolerance": LATTICE_TOLERANCE}


def recover(image, late):
    if not all(0 < code <= 255 for code in late) or lattice(image, late)["failed_pixels"]:
        raise ValueError("spatial reference: off frame is not on the known RGB8 input lattice")
    return Image(image.width, image.height, tuple(tuple(math.floor(value * 65025 / factor + .5)
                 for value, factor in zip(rgb, late, strict=True)) for rgb in image.pixels))


def compare(actual, expected, late):
    if (actual.width, actual.height) != (expected.width, expected.height):
        raise ValueError("spatial reference: comparison extent differs")
    deltas = [max(abs(a-b) for a,b in zip(row, want, strict=True))
              for row,want in zip(actual.pixels, expected.pixels, strict=True)]
    return {"pixels_outside_value_tolerance": sum(delta > VALUE_TOLERANCE for delta in deltas),
            "max_normalized_rgb_difference": max(deltas), "lattice": lattice(actual, late)}


def mutants(base, recipe, late):
    correct, trace = render(base, recipe)
    expected = values(correct, late)
    results = {}
    for mutation in MUTANTS + (PREFILTER_MUTANTS if recipe["version"] == 2 else ()):
        if mutation == "omit-combine-quantization":
            denominator = trace["combine_denominator"]
            output = Image(base.width, base.height, tuple(tuple(min(value / denominator, 255) * factor / 65025
                           for value,factor in zip(rgb, late, strict=True))
                           for rgb in trace["combine_numerator"].pixels))
        else:
            changed, _ = render(base, recipe, mutant=mutation, late=late)
            output = values(changed, (255,255,255) if mutation == "late-first" else late)
        results[mutation] = compare(float32(output), expected, late)
    return results


def code_hash(image):
    return hashlib.sha256(bytes(code for rgb in image.pixels for code in rgb)).hexdigest()
