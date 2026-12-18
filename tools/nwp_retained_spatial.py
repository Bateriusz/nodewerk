"""Canonical RSP1 retained spatial-post parameters and exact axis rows."""
from dataclasses import dataclass
import re
import struct

TYPE = 'retained_spatial_post_v1'
RESOURCE_NAME = 'retained_spatial_post'
MAGIC = 0x31505352
VERSION = 1
RESOURCE = 166
SLOT = 9
WORK_A, WORK_B = 23, 24
PLANES = ((WORK_A, 'retained_spatial_a'), (WORK_B, 'retained_spatial_b'))
COLOR_ROOT, BLUR_ROOT, MERGE_ROOT = 96, 97, 98
MAX_K = 46
MAX_BYTES = 393408
HEADER = struct.Struct('<16I')
STAGE = struct.Struct('<4I')
ROW = struct.Struct('<4I')
CONTROL_FIELDS = (
    'version', 'color_tint_rgb8', 'color_gain_rgb8', 'blur_radius_f32',
    'blur_amplify_f32', 'blur_max_stages', 'merge_gain_rgb8',
)


def require(condition, message):
    if not condition:
        raise ValueError(f'RSP1 {message}')


def _scaleb(word, power):
    if not word:
        return 0
    exponent = (word >> 23 & 255) + power
    require(1 <= exponent < 255, 'nonzero source intermediate outside normal binary32')
    return (word & 0x807fffff) | (exponent << 23)


def _reduced_exponent(numerator, exponent):
    if not numerator:
        return 0
    return max(0, exponent - ((numerator & -numerator).bit_length() - 1))


def _dyadic(word):
    if not word:
        return 0, 0
    exponent = 150 - (word >> 23 & 255)
    numerator = (word & 0x7fffff) | 0x800000
    if word & 0x80000000:
        numerator = -numerator
    if exponent <= 0:
        return numerator << -exponent, 0
    reduced = _reduced_exponent(numerator, exponent)
    return numerator >> (exponent - reduced), reduced


def _rounded_word(numerator, exponent):
    if not numerator:
        return 0
    sign = 0x80000000 if numerator < 0 else 0
    significand = abs(numerator)
    shift = significand.bit_length() - 24
    biased = 150 + shift - exponent
    if shift > 0:
        rounded, tail = divmod(significand, 1 << shift)
        half = 1 << (shift - 1)
        significand = rounded + (tail > half or (tail == half and rounded & 1))
        if significand == 1 << 24:
            significand >>= 1
            biased += 1
    else:
        significand <<= -shift
    require(1 <= biased < 255, 'nonzero source intermediate outside normal binary32')
    return sign | (biased << 23) | (significand & 0x7fffff)


@dataclass(frozen=True)
class Axis:
    extent: int
    first: int
    step: int
    exponent: int
    reduced_exponent: int

    @classmethod
    def from_displacement(cls, extent, displacement):
        start_word = _scaleb(displacement, -(extent.bit_length() - 1))
        start, start_bits = _dyadic(start_word)
        require(start_bits <= MAX_K, 'endpoint precision exceeds canonical bank')
        end_word = _rounded_word((1 << start_bits) + start, start_bits)
        end, end_bits = _dyadic(end_word)
        require(end_bits <= MAX_K, 'endpoint precision exceeds canonical bank')
        bits = max(start_bits, end_bits)
        left = start << (bits - start_bits)
        right = end << (bits - end_bits)
        first = 2 * extent * left + right - left - (1 << bits)
        step = 2 * (right - left)
        exponent = bits + 1
        reduced = max(_reduced_exponent(first, exponent), _reduced_exponent(first + step, exponent))
        require(reduced <= MAX_K, 'interpolated precision exceeds canonical bank')
        return cls(extent, first, step, exponent, reduced)

    def rows(self, exponent):
        numerator = self.first
        for _ in range(self.extent):
            base, remainder = divmod(numerator, 1 << self.exponent)
            remainder = (remainder << exponent) >> self.exponent
            lower = max(0, min(self.extent - 1, base))
            upper = max(0, min(self.extent - 1, base + 1))
            yield lower, upper, remainder & 0xffffffff, remainder >> 32
            numerator += self.step


@dataclass(frozen=True)
class Control:
    radius: int
    amplification: int
    stage_limit: int
    tint: int
    color_gain: int
    merge_gain: int

    @classmethod
    def from_source(cls, value):
        require(type(value) is dict and value.keys() == set(CONTROL_FIELDS), 'source fields')
        require(type(value['version']) is int and value['version'] == VERSION, 'source version')

        def word(field):
            text = value[field]
            require(type(text) is str and re.fullmatch('[0-9a-f]{8}', text), f'{field} word')
            return int(text, 16)

        def rgb(field):
            lanes = value[field]
            require(type(lanes) is list and len(lanes) == 3 and
                    all(type(lane) is int and 0 <= lane <= 255 for lane in lanes), f'{field} RGB8')
            return sum(lane << (8 * i) for i, lane in enumerate(lanes))

        return cls(word('blur_radius_f32'), word('blur_amplify_f32'), value['blur_max_stages'],
                   rgb('color_tint_rgb8'), rgb('color_gain_rgb8'), rgb('merge_gain_rgb8'))

    def stages(self, storage):
        for word, limit in ((self.radius, 0x42c80000), (self.amplification, 0x40800000)):
            require(type(word) is int and (word == 0 or 0x00800000 <= word <= limit),
                    'source word must be canonical positive binary32 within bounds')
        require(type(self.stage_limit) is int and 1 <= self.stage_limit <= 16, 'stage limit')
        require(all(type(rgb) is int and 0 <= rgb <= 0xffffff
                    for rgb in (self.tint, self.color_gain, self.merge_gain)), 'RGB24')
        radii = []
        radius = self.radius
        while len(radii) < self.stage_limit:
            radius = _scaleb(radius, -1)
            radii.append(radius)
            if radius <= 0x3f000000:
                break
        weight_num, weight_bits = _dyadic(_scaleb(self.amplification, 6))
        final_weight = min(255, weight_num >> weight_bits)
        width, height = storage
        result = []
        for radius in reversed(radii):
            vertical = _scaleb(radius, -1)
            axes = (Axis.from_displacement(height, vertical | 0x80000000 if vertical else 0),
                    Axis.from_displacement(width, radius | 0x80000000 if radius else 0),
                    Axis.from_displacement(width, radius), Axis.from_displacement(height, vertical))
            weight = final_weight if len(result) + 1 == len(radii) else 64
            result.append(Stage(radius, weight, max(axis.reduced_exponent for axis in axes), axes))
        return tuple(result)


@dataclass(frozen=True)
class Stage:
    radius: int
    weight: int
    exponent: int
    axes: tuple[Axis, ...]


@dataclass(frozen=True)
class Bank:
    resource: int
    owner: int
    storage: tuple[int, int]
    active: tuple[int, int]
    control: Control
    stages: tuple[Stage, ...]

    @classmethod
    def plan(cls, resource, owner, storage, active, control):
        require(0 < resource <= 0xffffffff and 0 < owner <= 0xffffffff and resource != owner, 'self/owner')
        width, height = storage
        aw, ah = active
        require(all(2 <= n <= 1024 and not n & (n - 1) for n in storage) and
                width * height <= 524288 and 1 <= aw <= width and 1 <= ah <= height, 'extents')
        stages = control.stages(storage)
        result = cls(resource, owner, tuple(storage), tuple(active), control, stages)
        work = result.frame_budget()
        require(result.size <= MAX_BYTES and work['pixels'] <= 5242880 and work['texture_loads'] <= 38273024 and
                work['axis_word_loads'] <= 67108864, 'bank or frame work capacity')
        return result

    @property
    def stage_bytes(self):
        return ROW.size * 2 * sum(self.storage)

    @property
    def axis_start(self):
        return HEADER.size + STAGE.size * len(self.stages)

    @property
    def size(self):
        return self.axis_start + self.stage_bytes * len(self.stages)

    @property
    def final_blur(self):
        return WORK_B if len(self.stages) % 2 else WORK_A

    @property
    def final_merge(self):
        return WORK_A if len(self.stages) % 2 else WORK_B

    def frame_budget(self):
        width, height = self.storage
        aw, ah = self.active
        full_pixels = width * height
        active_pixels = aw * ah
        blur_pixels = full_pixels * len(self.stages)
        resample_loads = 1 if self.storage == self.active else 4
        return dict(logical_bytes=8*full_pixels+self.size, resources=3, view_descriptors=5,
                    pixels=full_pixels+blur_pixels+active_pixels,
                    texture_loads=resample_loads*full_pixels+8*blur_pixels+(1+resample_loads)*active_pixels,
                    axis_word_loads=16*blur_pixels)

    def stage_fields(self, index):
        stage = self.stages[index]
        return stage.radius, stage.weight, stage.exponent, (self.axis_start + self.stage_bytes * index) // 4

    def rows(self, index):
        stage = self.stages[index]
        for axis in stage.axes:
            yield from axis.rows(stage.exponent)

    def encode(self):
        data = bytearray(self.size)
        c = self.control
        HEADER.pack_into(data, 0, MAGIC, VERSION, self.size, self.resource, self.owner, *self.storage,
                         *self.active, c.radius, c.amplification, c.stage_limit, len(self.stages),
                         c.tint, c.color_gain, c.merge_gain)
        for i in range(len(self.stages)):
            STAGE.pack_into(data, HEADER.size + i * STAGE.size, *self.stage_fields(i))
            for j, row in enumerate(self.rows(i)):
                ROW.pack_into(data, self.axis_start + i * self.stage_bytes + j * ROW.size, *row)
        return bytes(data)


def decode(payload):
    require(HEADER.size <= len(payload) <= MAX_BYTES, 'payload capacity')
    magic, version, total, resource, owner, w, h, aw, ah, radius, amp, cap, count, tint, gain, merge = HEADER.unpack_from(payload)
    require((magic, version, total) == (MAGIC, VERSION, len(payload)), 'header')
    result = Bank.plan(resource, owner, (w, h), (aw, ah), Control(radius, amp, cap, tint, gain, merge))
    require(count == len(result.stages) and total == result.size, 'noncanonical stage count or size')
    for i in range(count):
        require(STAGE.unpack_from(payload, HEADER.size + i * STAGE.size) == result.stage_fields(i),
                'noncanonical stage')
        for j, row in enumerate(result.rows(i)):
            require(ROW.unpack_from(payload, result.axis_start + i * result.stage_bytes + j * ROW.size) == row,
                    'noncanonical axis row')
    return result


def relocate(payload, resource_ids):
    bank = decode(payload)
    data = bytearray(payload)
    struct.pack_into('<2I', data, 12, resource_ids[bank.resource], resource_ids[bank.owner])
    return bytes(data)
