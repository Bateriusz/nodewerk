"""The same fixed NW-45 linear RGB controls on the hosted and local paths."""
from hashlib import sha256
import math
import struct

import bunt_raster_native as native
import nw45_point_shadow_source as source

ARMS = ("stock", "selected")
FRAME_BYTES = math.prod(source.EXTENT) * 16


def need(condition, reason):
    if not condition:
        raise ValueError("point-shadow witness: " + reason)


# These observed source-side RGBs are fixed before any Windows execution.
DARK = (.14200000095367432, .09891999983787537, .08403999948501586)
CLEAR = (.15555645127631726, .10817940740212124, .09098998330472677)
RIB_OFF = (.15071793992969862, .10490179895475495, .08855127417047587)
ROOF_VISIBLE = (.08005163369600933, .05118305876074421, .03933480970099884)
ROOF_REMOVED = (.1651531004662945, .11437178300564377, .09535274940806726)
RGB = {"stock": (DARK, DARK, ROOF_VISIBLE), "selected": (CLEAR, DARK, ROOF_VISIBLE),
       "global-off": (CLEAR, RIB_OFF, ROOF_VISIBLE), "rib-roof": (CLEAR, RIB_OFF, ROOF_VISIBLE),
       "removed": (CLEAR, DARK, ROOF_REMOVED)}
NEGATIVES = ((0, "stock"), (1, "global-off"), (1, "rib-roof"), (2, "removed"))


def compare_frame(path, arm):
    need(path.is_file() and not path.is_symlink() and path.stat().st_size == FRAME_BYTES,
         "unexpected source frame")
    raw = path.read_bytes()
    measured = native.scan_capture(path, extent=source.EXTENT, linear_rgb=True)
    need(measured["sha256"] == sha256(raw).hexdigest() and measured["bytes"] == FRAME_BYTES, "source readback bytes changed")
    observed = []
    for (x, y), expected in zip(source.ANCHORS, RGB[arm], strict=True):
        actual = struct.unpack_from("<3f", raw, 16 * (y * source.EXTENT[0] + x))
        error = max(abs(a-b) for a,b in zip(actual, expected, strict=True))
        need(error <= source.TOLERANCE, f"{arm} at {(x, y)} differs from the predeclared source RGB interval")
        observed.append(list(actual))
    if arm == "selected":
        for index, other in NEGATIVES:
            need(max(abs(a-b) for a,b in zip(observed[index], RGB[other][index], strict=True)) > source.TOLERANCE,
                 "selected source ray registered a predeclared negative")
    return {"sha256": measured["sha256"], "bytes": measured["bytes"], "rgb": observed}


def compare_pair(measurements):
    stock, selected = (measurements[name]["rgb"][0] for name in ARMS)
    need(all(b > a for a,b in zip(stock, selected, strict=True)), "natively selected wall did not brighten in every channel")
