"""Source-free RGR1 wire layouts and canonical retained geometry noise.

The random sequence and gradient table are adapted from fr_public
8c8f82c2ae01133370e649bbc05916e7aceecadd.

Copyright (c) 2002-2012, Dierk Ohlerich, Fabian Giesen, Christoph Muetze,
Tammo Hinrichs. All rights reserved.
Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:
1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
"""

from functools import lru_cache
import struct

TYPE = "retained_geometry_recipe_v1"
RESOURCE_NAME = "geometry_recipe"
SLOT = 14
PRODUCER_IDS = (150, 151)
RECEIVER_ID = 152
MAGIC = 0x31524752
VERSION = 1
PRODUCER = 1
RECEIVER = 2
MAX_BYTES = 8 * 1024 * 1024
HEADER = struct.Struct("<8I")
DIRECTORY_ENTRY = struct.Struct("<2I")

COMMON = (
    ("Scale", "float3", 3), ("Rotation", "float3x3", 9), ("Translation", "float3", 3),
    ("Extra", "float3", 3), ("Primitive", "uint4", 4), ("Tessellation", "uint3", 3),
    ("FaceIndex", "uint3", 3), ("Corner", "uint4", 4), ("Step", "uint4", 4),
    ("Placement", "uint3", 3),
)
SECTIONS = {
    PRODUCER: COMMON + (
        ("TriangleFace", "uint2", 2), ("TriangleCorners", "uint3", 3), ("Assembly", None, 15),
    ),
    RECEIVER: COMMON + (
        ("FragmentFace", "uint2", 2), ("NormalStart", "uint", 1), ("NormalFace", "uint", 1),
        ("ReceiverFirst", "uint", 1), ("Shape", "float2", 2), ("MotionCenter", "float3", 3),
        ("Delay", "float4", 4), ("RotationRate", "float3", 3), ("Branch", None, 46),
        ("Permutation", "uint", 1), ("Gradients", "float3", 3),
    ),
}


class Random:
    def __init__(self, seed=1):
        initial = (seed + 17 * seed + 121 * seed + (121 * seed // 17)) & 0xffffffff
        self.seed = initial
        for _ in range(3):
            self.next()
            self.seed ^= initial
        self.next()

    def next(self):
        a = (self.seed * 0x343fd + 0x269ec3) & 0xffffffff
        self.seed = (a * 0x343fd + 0x269ec3) & 0xffffffff
        return ((self.seed >> 10) & 0xffff) | ((a << 6) & 0xffff0000)

    def uniform(self):
        return (self.next() & 0x3fffffff) / 0x40000000


def perlin_permutation(rng):
    values = [rng.next() % 65536 for _ in range(256)]
    order = list(range(256))
    for i in range(255):
        for j in range(i + 1, 256):
            if values[i] > values[j]:
                values[i], values[j] = values[j], values[i]
                order[i], order[j] = order[j], order[i]
    return tuple(order * 2)


@lru_cache(maxsize=1)
def permutation():
    return perlin_permutation(Random())


GRADIENTS = (
    (1, 1, 0), (-1, 1, 0), (1, -1, 0), (-1, -1, 0),
    (1, 0, 1), (-1, 0, 1), (1, 0, -1), (-1, 0, -1),
    (0, 1, 1), (0, -1, 1), (0, 1, -1), (0, -1, -1),
    (1, 1, 0), (-1, 1, 0), (0, -1, 1), (0, -1, -1),
)
