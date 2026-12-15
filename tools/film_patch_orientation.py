"""Orientation of the actual compressed NFS1 affine traversal.

Call only for an admitted Scene, after transform_failure has certified every
packed interval. The ordinary Scene validator already requires all animated
scale keys to be strictly positive; the packed proof also excludes underflow
or singular rounded intervals. Do not rescan shared key spans here. Its
strict singular-value/error margin supplies a homotopy from each nominal
kernel/product to all permitted rounded products without reaching rank loss.
Determinant sign is constant on that homotopy. Static kernels below use the
exact dyadic determinant of the packed, signed-FTZ matrix, not source scales.
Dynamic rotations have positive nominal determinant; ordinary animated scale
keys remain strictly positive, while an untracked signed scale is preserved.
"""
from fractions import Fraction
import math


def determinant_sign(matrix):
    rows = tuple(tuple(Fraction(0. if abs(x) < 2**-126 else x) for x in row[:3]) for row in matrix[:3])
    (a, b, c), (d, e, f), (g, h, i) = rows
    determinant = a*(e*i-f*h)-b*(d*i-f*g)+c*(d*h-e*g)
    if not determinant:
        raise ValueError("finite_patches: packed orientation has a singular cached kernel")
    return 1 if determinant > 0 else -1


def after_affine_certificate(count, object_at):
    """Memoized parity on exactly frameAt's compressed parent links."""
    local, parents = [], []
    for index in range(count):
        row = object_at(index)
        if row[13] or row[15] or row[17]:
            if row[17]:
                # Positivity belongs to ordinary Scene admission; packed
                # all-interval invertibility has already passed. Shared
                # interned spans need no object-times-key work here.
                sign = 1
            else:
                scale = row[9:12]
                if any(not math.isfinite(x) or x == 0 for x in scale):
                    raise ValueError("finite_patches: noninvertible packed untracked scale")
                sign = -1 if sum(x < 0 for x in scale) % 2 else 1
            parents.append(row[0])
        else:
            sign = determinant_sign(tuple(row[19+4*r:23+4*r] for r in range(4)))
            parents.append(row[18])
        local.append(sign)
    result = [0]*count
    for index in range(count):
        path, current = [], index
        while current != 0xffffffff and not result[current]:
            path.append(current)
            current = parents[current]
            if len(path) > count:
                raise ValueError("finite_patches: cyclic packed orientation chain")
        sign = 1 if current == 0xffffffff else result[current]
        for current in reversed(path):
            sign *= local[current]
            result[current] = sign
    return tuple(result)
