"""Detached #293 numeric reference, neutral cube ONLY. No device or shader execution.

Input: two 128-byte controls ranges extracted from scratch byte [192,320)
after SkinControlsCS at stock neutral ticks 0 and 32768, respectively.
The caller must independently establish frame ownership and artifact origin.
Do not pass a whole scratch allocation, IA buffer, or production actor capture.
"""
import argparse
import hashlib
import math
from pathlib import Path
import runpy
import struct

# Ordered stock operands: recipe, indices, palette/controls/centres/even-edges/normals sources.
PINS = (
    "f89ac7bf13f5a622c6d0a2759d2aa51f2794fadbad1a0b7fde5e1c6b36261793",
    "f49ddbb815e33b30b0962767315bdc86b7d52f59ba6f9075b1a9f49fe6fe9db3",
    "4b0d44137d279f5a65ac20ca46b5727bee13b2a6aacd687de7d15a6bdcf7a9f8",
    "6697e36aaaf5d2891ee2875dd0ab246c36f2faf30943c7921e61e388b3b9f3d7",
    "6a39f96125cff4111f95800d74341028e9c94ef8d7c591637637c87431c77a3b",
    "3705629a601bd07cff71a78f4295255c7d671d6c94d9ee7adc217a96b63bd630",
    "632e1c60eaae78128e70084f94081962894a8d7a51fa4a6107ca200c29b5955f",
)
CORNERS = ((-1,-1), (1,-1), (1,1), (-1,1))
TICKS = (0, 32768)


def bind():
    fixture = Path(__file__).resolve().parents[2] / "tests/test_nw06_raster_skin.py"
    data = runpy.run_path(str(fixture))["prepared"]()
    from nw06_raster_skin_shaders import sources
    operands = (data.recipe_bytes, data.index_bytes, *(s.encode() for s in sources(data.curve)))
    if tuple(hashlib.sha256(x).hexdigest() for x in operands) != PINS:
        raise ValueError("neutral recipe, indices or ordered HLSL sources changed")


def check(tick, payload):
    if tick not in TICKS or len(payload) != 128:
        raise ValueError("wrong tick or control range length")
    # At exact knots, curve value is the stored key. No Horner replay.
    t = tick / 65536
    angle = t * math.pi / 2
    stamps = (tick, tick, tick, tick >> 6, 0, 0, 0, 0)
    for i, (ox, oy, oz, stamp) in enumerate(struct.iter_unpack("<fffI", payload)):
        x, y = CORNERS[i % 4]
        z = (-1, 1)[i // 4]
        # Independent planar pivot construction, not generated matrix code.
        dx, dy = x - .5, y
        mix = 120 / 255 if x == 1 else 0
        ex = x + mix * ((math.cos(angle)-1)*dx - math.sin(angle)*dy)
        ey = y+t + mix * (math.sin(angle)*dx + (math.cos(angle)-1)*dy)
        err = math.dist((ox,oy,oz), (.25+.5*ex, -.125+.5*ey, -.5*z))
        if stamp != stamps[i] or not math.isfinite(err) or err > .0005:
            raise ValueError(f"tick={tick} control={i} position_error={err} stamp={stamp}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("controls", nargs=2, type=Path, metavar="FILE")
    args = cli.parse_args()
    bind()
    for tick, path in zip(TICKS, args.controls, strict=True):
        check(tick, path.read_bytes())
    print("neutral controls and stamps match; capture provenance and compiled program unverified")
