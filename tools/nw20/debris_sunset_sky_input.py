"""Emit offline Sunset sky inputs as JSON. No production graph consumes these.

Source: farbrausch/fr_public at 8c8f82c2ae01133370e649bbc05916e7aceecadd,
werkkzeug3/data/debris/debris_9241.k, event 101, job 27. Descriptor offsets
and scope: https://github.com/Bateriusz/nodewerk/issues/111#issuecomment-7790820217

Positions use binary32 angles and binary64 host libm per MinMesh_Sphere.
Unscaled coordinates precede Transform9893. Material,
normal accumulation, extrusion, motion and native admission remain separate.
"""
import json
import math
import struct

SIZE = 64
STRIDE = SIZE + 1
GRID = STRIDE ** 2


def f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def sphere_positions():
    """Primitive XYZ. UV1 wraps longitude only, UV0 drives latitude."""
    positions = []
    step = f32(SIZE / STRIDE)
    offset = f32(0.5 / STRIDE)
    for row in range(STRIDE):
        v = 1 - row / SIZE
        fy = f32(f32(offset + f32(v * step)) * f32(math.pi))
        radius = -0.5 * math.sin(fy)
        y = f32(0.5 * math.cos(fy))
        for col in range(STRIDE):
            u = (col % SIZE) / SIZE
            fx = f32((1 - u) * f32(math.tau))
            positions.append((f32(radius * math.sin(fx)), y,
                              f32(radius * math.cos(fx))))
    # The two center records have zero X/Z and inherit their border Y.
    positions.extend(((0.0, positions[0][1], 0.0),
                      (0.0, positions[-1][1], 0.0)))
    return positions


def selected(vertex):
    """Op 9883, mode 6. X/Z half widths .625 cover radius .5.

    Y in [-1, -.25] iff -.5*cos(pi*(row+.5)/65) <= -.25.
    Monotonicity gives the exact integer test below. The adjacent rows
    have >.003 separation from the threshold. Centers inherit border Y.
    """
    if vertex == GRID:
        row = 0
    elif vertex == GRID + 1:
        row = SIZE
    elif 0 <= vertex < GRID:
        row = vertex // STRIDE
    else:
        raise ValueError("outside Sphere9878")
    return 3 * (2 * row + 1) <= 2 * STRIDE


def headers():
    """MakeGrid(64, 64, 11) in source order, including seam stitches."""
    for row in range(SIZE):
        for col in range(SIZE):
            v = row * STRIDE + col
            yield v, v + STRIDE, v + STRIDE + 1, v + 1
    for side in range(2):
        for col in range(SIZE):
            v = side * SIZE * STRIDE + col
            yield GRID + side, v + side, v + 1 - side
    for row in range(STRIDE):
        yield row * STRIDE, row * STRIDE + SIZE


def uv0(vertex):
    if vertex >= GRID:
        return 1, 1 - (vertex - GRID)
    row, col = divmod(vertex, STRIDE)
    return col / SIZE, 1 - row / SIZE


def prepare():
    """Preserve distinct UV indices and chronological, zero-based draw offsets."""
    faces, stitches = [], []
    for header, vertices in enumerate(headers()):
        if len(vertices) == 2:
            # Keep raw seam connectivity separate even on deleted latitudes.
            stitches.append(vertices)
        elif not all(map(selected, vertices)):
            rank = len(faces)
            faces.append(dict(header=header, rank=rank, vertices=vertices,
                              first_draw=4 + 7 * rank))
    return dict(grid=[SIZE, SIZE], primitive_xyz=sphere_positions(),
                uv0=[uv0(v) for v in range(GRID + 2)],
                raw_stitches=stitches, faces=faces, scale=256,
                seed=1, bind_translation=[0, 0.5, 0])


if __name__ == "__main__":
    print(json.dumps(prepare(), separators=(",", ":")))
