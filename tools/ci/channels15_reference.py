"""Independent integer controls for the selected hard-rectangle image recipes.

Arithmetic is from fr_public@8c8f82c2ae01133370e649bbc05916e7aceecadd,
werkkzeug3/genbitmap.cpp: GetColor64, Fade64, BilinearFilter and Blur. This
bounded reference does not import the compiler, generated HLSL or decoder.
It evaluates selected points only, not a production image or source renderer.
"""
import struct


def single(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def expand(rgba8):
    # Replicate a byte to sixteen bits, then retain the signed-positive range.
    return tuple(channel * 257 // 2 for channel in rgba8)


def fade64(before, target, fade):
    second = fade // 2
    first = min(32767, 32768 - second)
    return tuple(2 * (a * first // 65536 + b * second // 65536)
                 for a, b in zip(before, target, strict=True))


def interpolate(a, b, q16):
    # Signed high multiplication rounds negative products downward, then
    # doubles. It is not truncation toward zero or a floating-point lerp.
    return tuple(x + 2 * ((y - x) * (q16 // 2) // 65536)
                 for x, y in zip(a, b, strict=True))


def merge(a, b):
    return tuple(min(32767, x + y) for x, y in zip(a, b, strict=True))


def blur_row(row, span, *, vertical=False):
    fixed = round(single(128 * single(span) * len(row)))
    radius, fringe = divmod(fixed, 128)
    weights = [fringe // 2, *([64] * (2 * radius + 1)), fringe // 2]
    gain = 4194304 // sum(weights)
    return tuple(tuple(min(32767, ((sum(weight * row[i if vertical else (i + j - radius - 1) % len(row)][lane]
                                      for j, weight in enumerate(weights)) // 64) * gain) // 65536)
                       for lane in range(4)) for i in range(len(row)))


def hard_pixel(recipe, x, y):
    """The approved source controls have one zero-radius branch, without blur."""
    if len(recipe["branches"]) != 1 or any(recipe["blur"]) or recipe["branches"][0]["transforms"]:
        raise ValueError("reference is limited to the selected hard-rectangle branch")
    branch = recipe["branches"][0]
    color = expand(branch["base_rgba8"])
    for rectangle in branch["rectangles"]:
        if any(rectangle["radius"]):
            raise ValueError("reference does not approximate feathered rectangles")
        if all(abs(point - single(center) * dimension) <= single(half) * dimension
               for point, center, half, dimension in zip((x, y), rectangle["center"],
                                                        rectangle["half_size"],
                                                        (recipe["width"], recipe["height"]), strict=True)):
            fade = 2 * min(32767, int(single(rectangle["alpha"]) * 32768))
            color = fade64(color, expand(rectangle["rgba8"]), fade)
    return color


def level0(recipe, point, inverse_q16=(65536, 0, 0, 65536, 0, 0)):
    """Sample the source hard rectangles with a separately frozen Q16 matrix."""
    a, b, c, d, tx, ty = inverse_q16
    x, y = point
    qx = (a * x + c * y + tx) % (recipe["width"] * 65536)
    qy = (b * x + d * y + ty) % (recipe["height"] * 65536)
    px, fx = divmod(qx, 65536)
    py, fy = divmod(qy, 65536)
    def at(dx, dy):
        return hard_pixel(recipe, (px + dx) % recipe["width"], (py + dy) % recipe["height"])
    return interpolate(interpolate(at(0, 0), at(1, 0), fx),
                       interpolate(at(0, 1), at(1, 1), fx), fy)
