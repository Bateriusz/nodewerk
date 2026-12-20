"""Manually run CPU-only checks; synthetic controls, not device readback."""
import math
import struct
import unittest

from neutral_controls import bind, check


def synthetic(tick):
    # Independently tabulated unit-square control offsets at the two knots.
    # For child points the two possible rotated local displacements are
    # (3,-1)/sqrt(8) and (-1,3)/sqrt(8).
    mid = tick == 32768
    right = [(1.,-1.),(1.,1.)]
    if mid:
        right = [((135+120*(.5+a/math.sqrt(8)))/255,
                  (135*y+120*b/math.sqrt(8))/255)
                 for a,b,y in ((3,-1,-1),(-1,3,1))]
    quad = [(-1.,-1.),*right,(-1.,1.)]
    stamps = [tick,tick,tick,tick//64,0,0,0,0]
    return b"".join(struct.pack("<fffI", x/2+.25, (y+.5*mid)/2-.125, z, stamps[i+4*h])
                    for h,z in enumerate((.5,-.5)) for i,(x,y) in enumerate(quad))


class Neutral(unittest.TestCase):
    def test_pins(self):
        bind()

    def test_positive(self):
        for tick in (0,32768):
            check(tick, synthetic(tick))

    def test_refusals(self):
        good = synthetic(32768)
        for label, blob in (("NaN", struct.pack("<f", math.nan)+good[4:]),
                            ("phase", good[:28]+bytes(4)+good[32:]),
                            ("truncated", good[:-1]), ("oversized", good+b"x"),
                            ("swapped", synthetic(0)),
                            ("position", struct.pack("<f", -.249)+good[4:])):
            with self.subTest(label=label), self.assertRaises(ValueError):
                check(32768, blob)


if __name__ == "__main__":
    unittest.main()
