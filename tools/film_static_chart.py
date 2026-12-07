"""Offline integer reference for the narrow `value-noise-u8/v1` chart.

The result is immutable top-down, tightly packed linear scalar bytes. This
leaf does not register a graph feature, choose a package layout, sample a
surface, or change the legacy NW-06 noise generator.
"""
from __future__ import annotations

from dataclasses import dataclass
import json

from nw06_procedural import UINT32_MAX, hash_coord_u32


PROCEDURE = "value-noise-u8/v1"
MIN_DIMENSION = 2
MAX_DIMENSION = 512
_OCTAVES = ((8, 8), (16, 4), (32, 2), (64, 1))  # (frequency, weight)
_WEIGHT_SUM = 15


@dataclass(frozen=True)
class ChartRecipe:
    """One validated value recipe, also suitable as a source-local dedup key."""

    width: int
    height: int
    seed: int

    def __post_init__(self):
        if any(type(n) is not int or not MIN_DIMENSION <= n <= MAX_DIMENSION or n & (n - 1)
               for n in (self.width, self.height)):
            raise ValueError("chart width and height must be integers and powers of two in 2..512")
        if type(self.seed) is not int or not 0 <= self.seed <= UINT32_MAX:
            raise ValueError("chart seed must be a uint32 integer")

    @property
    def byte_count(self) -> int:
        return self.width * self.height  # one scalar byte; no wire padding

    @property
    def octave_evaluations(self) -> int:
        return len(_OCTAVES) * self.byte_count

    @property
    def corner_references(self) -> int:
        return 4 * self.octave_evaluations


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate chart recipe field")
        result[key] = value
    return result


def _integer_token(token):
    # Reject huge integer text without constructing an arbitrary-precision
    # value. The closed recipe has no signed members (including negative zero).
    if len(token) > 10 or token.startswith("-"):
        raise ValueError("chart recipe requires unsigned integer tokens")
    return int(token)


def _forbid_number(_token):
    raise ValueError("chart recipe requires unsigned integer tokens")


def parse_recipe(source: str) -> ChartRecipe:
    """Read the isolated source recipe before normalizing numeric tokens.

    No legacy defaults or controls are inherited. A graph may not opt in to
    this leaf until the producer/consumer handoff is separately qualified.
    """
    if type(source) is not str:
        raise ValueError("chart recipe must be raw JSON text")
    value = json.loads(source, object_pairs_hook=_pairs, parse_int=_integer_token,
                       parse_float=_forbid_number, parse_constant=_forbid_number)
    if type(value) is not dict or set(value) != {"procedure", "width", "height", "seed"}:
        raise ValueError("chart recipe needs exactly procedure, width, height and seed")
    if value["procedure"] != PROCEDURE:
        raise ValueError("unsupported chart procedure")
    return ChartRecipe(value["width"], value["height"], value["seed"])


def _axis(extent: int, frequency: int):
    denominator = 2 * extent
    fade_scale = denominator**5
    taps = []
    for pixel in range(extent):
        cell, r = divmod((2 * pixel + 1) * frequency, denominator)
        # 6t^5 - 15t^4 + 10t^3 for t=r/denominator.
        fade = r**3 * (6 * r**2 - 15 * r * denominator + 10 * denominator**2)
        taps.append((cell, fade_scale - fade, fade))
    return taps


def _round_even(numerator: int, denominator: int) -> int:
    whole, remainder = divmod(numerator, denominator)
    twice = 2 * remainder
    return whole + (twice > denominator or twice == denominator and bool(whole & 1))


def generate(recipe: ChartRecipe) -> bytes:
    """Evaluate the exact convex filter and round only the final scalar byte."""
    if type(recipe) is not ChartRecipe:
        raise ValueError("validated chart recipe required")
    # Validate direct callers before allocating output or evaluating taps.
    width, height, seed = recipe.width, recipe.height, recipe.seed
    total_bytes = recipe.byte_count
    # The common denominator works for all four octaves and texel centers.
    # Convex weights give a <=144-bit numerator including 255 at 512²
    # (<=184 bits for the non-admitted 8192 comparison ceiling).
    denominator = _WEIGHT_SUM * (2 * width)**5 * (2 * height)**5 * (1 << 32)
    octaves = []
    for i, (frequency, weight) in enumerate(_OCTAVES):
        octave_seed = (seed + i * 0x9E3779B9) & UINT32_MAX
        # The largest lattice is 65²; this bounded reuse does not make
        # corners wrap or change the specified 16 references per texel.
        lattice = tuple(tuple(hash_coord_u32(x, y, octave_seed)
                              for x in range(frequency + 1))
                        for y in range(frequency + 1))
        octaves.append((weight, _axis(width, frequency), _axis(height, frequency), lattice))
    output = bytearray(total_bytes)
    for y in range(height):
        rows = []
        for weight, columns, vertical, lattice in octaves:
            cell, low, high = vertical[y]
            rows.append((weight, columns, lattice[cell], lattice[cell + 1], low, high))
        for x in range(width):
            numerator = 0
            for weight, columns, top, bottom, low, high in rows:
                cell, left, right = columns[x]
                upper = top[cell] * left + top[cell + 1] * right
                lower = bottom[cell] * left + bottom[cell + 1] * right
                numerator += weight * (upper * low + lower * high)
            output[y * width + x] = _round_even(255 * numerator, denominator)
    return bytes(output)
