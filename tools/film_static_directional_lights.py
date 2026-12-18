"""Source-only admission and scalar light ordering for static_directional_lights v1.

An admitted recipe binds names from a caller's ordinary source scene. It does
not authorize a linked shader, compiler, package, preview, or runtime path.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
import struct


def _fail(message):
    raise ValueError(f"static_directional_lights: {message}")


def _members(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _fail(f"duplicate JSON member: {key}")
        result[key] = value
    return result


def _keys(row, fields):
    if type(row) is not dict or set(row) != set(fields.split()):
        _fail(f"expected exactly: {fields}")


def _id(value):
    # Stock scene IDs are nonempty strings; do not strip, normalize, or coerce.
    if type(value) is not str or not value:
        _fail("expected a nonempty source ID")
    return value


def _roster(values):
    if not isinstance(values, (tuple, list)):
        _fail("expected an ordered scene roster")
    result = tuple(_id(x) for x in values)
    if len(set(result)) != len(result):
        _fail("duplicate scene owner")
    return result


def _uint(x):
    if type(x) is not int or not 0 <= x <= 0xffffffff:
        _fail("expected uint32")
    return x


def _word(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def _float(word):
    return struct.unpack("<f", struct.pack("<I", word))[0]


def _f(x):
    """Round a finite arithmetic result to binary32; flush subnormals and -0."""
    try:
        rounded = _float(_word(x))
    except (OverflowError, struct.error):
        _fail("binary32 overflow")
    if not math.isfinite(rounded):
        _fail("nonfinite binary32 result")
    return rounded if abs(rounded) >= 2.0**-126 else 0.0


def _decimal(value):
    if type(value) not in (int, Decimal):
        _fail("expected a JSON number")
    x = Decimal(value)
    if not x.is_finite():
        _fail("expected finite numeric input")
    return x


def _bounded(value, low, high):
    x = _decimal(value)
    if not low <= x <= high:
        _fail(f"number outside [{low}, {high}]")
    # Use binary64 only to locate a candidate. An exact decimal can be on
    # either side of a binary32 midpoint while mapping to the same binary64.
    mag = x.copy_abs()
    word = _word(float(mag))
    guess = _float(word)
    if mag != Decimal.from_float(guess):
        step = 1 if mag > Decimal.from_float(guess) else -1
        neighbor = _float(word + step)
        mid = Decimal.from_float((guess + neighbor) * .5)
        if ((step == 1 and mag > mid) or (step == -1 and mag < mid)
                or (mag == mid and word & 1)):
            guess = neighbor
    return _f(-guess if x.is_signed() else guess)


def _triple(x):
    if type(x) is not list or len(x) != 3:
        _fail("expected three components")
    return x


def _rgb(row, key):
    return tuple(_bounded(x, 0, 1) for x in _triple(row[key]))


def _ray(raw):
    # The source lanes are binary32 first. Normalize in binary64, then
    # round each normalized component exactly once into the emitted word.
    limit = _float(0x7f7fffff)
    values = tuple(_bounded(x, -limit, limit) for x in _triple(raw))
    scale = max(abs(x) for x in values)
    if scale == 0:
        _fail("zero or unsafe ray norm")
    scaled = tuple(x / scale for x in values)
    length = math.sqrt(sum(x * x for x in scaled))
    return tuple(_f(x / length) for x in scaled)


@dataclass(frozen=True)
class Light:
    id: str
    gap: int
    ray: tuple
    diffuse: tuple
    ambient: tuple
    specular: tuple
    amplitude: float
    mask: int


@dataclass(frozen=True)
class Receiver:
    material: str
    mask: int
    diffuse: tuple
    ambient: tuple
    specular: tuple
    enabled: bool
    power: float


@dataclass(frozen=True)
class Recipe:
    points: tuple
    materials: tuple
    lights: tuple
    receivers: tuple

    def canonical_bytes(self):
        def words(v):
            return [_word(x) for x in v]

        data = ["static_directional_lights", 1, self.points, self.materials,
                [[r.id, r.gap, words(r.ray), words(r.diffuse), words(r.ambient),
                  words(r.specular), _word(r.amplitude), r.mask] for r in self.lights],
                [[r.material, r.mask, words(r.diffuse), words(r.ambient),
                  words(r.specular), r.enabled, _word(r.power)] for r in self.receivers]]
        return json.dumps(data, ensure_ascii=True, separators=(",", ":")).encode("ascii")

    def digest(self):
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


def parse(source, *, point_ids, used_materials):
    """Parse raw recipe JSON. Rosters are ordered, unique, actual scene owners.

    Do not pass an already-decoded mapping: duplicate members and exact JSON
    numbers are relevant to admission. This detached contract is not proof
    that a caller obtained either roster from a real linked occurrence.
    """
    if type(source) is not str:
        _fail("expected raw JSON text")
    try:
        raw = json.loads(source, parse_float=Decimal, parse_constant=_fail,
                         object_pairs_hook=_members)
    except (InvalidOperation, RecursionError):
        _fail("invalid numeric literal or JSON nesting")
    points, materials = _roster(point_ids), _roster(used_materials)
    _keys(raw, "version lights receivers")
    if type(raw["version"]) is not int or raw["version"] != 1:
        _fail("unsupported version")
    for key in ("lights", "receivers"):
        if type(raw[key]) is not list or not raw[key]:
            _fail(f"expected nonempty {key} array")
    ordinals = {name: i for i, name in enumerate(points)}
    occupied = set(points)
    lights = []
    for row in raw["lights"]:
        _keys(row, "id before_point ray_direction diffuse ambient specular amplitude mask")
        name, before = _id(row["id"]), row["before_point"]
        if name in occupied or (before is not None and _id(before) not in ordinals):
            _fail("duplicate light or unknown point gap")
        occupied.add(name)
        gap = len(points) if before is None else ordinals[before]
        if lights and lights[-1].gap > gap:
            _fail("nonmonotone source gap")
        lights.append(Light(name, gap, _ray(row["ray_direction"]), _rgb(row, "diffuse"),
                            _rgb(row, "ambient"), _rgb(row, "specular"),
                            _bounded(row["amplitude"], 0, 4), _uint(row["mask"])))
    bound = {}
    owners = set(materials)
    for row in raw["receivers"]:
        _keys(row, "material mask diffuse ambient specular specular_enabled specular_power")
        material = _id(row["material"])
        enabled = row["specular_enabled"]
        power = _bounded(row["specular_power"], 0, 128)
        if material not in owners or material in bound:
            _fail("unknown, unused, or repeated receiver material")
        if type(enabled) is not bool or power <= 0:
            _fail("invalid specular enable or packed power")
        bound[material] = Receiver(material, _uint(row["mask"]), _rgb(row, "diffuse"),
                                   _rgb(row, "ambient"), _rgb(row, "specular"), enabled, power)
    return Recipe(points, materials, tuple(lights), tuple(bound[m] for m in materials if m in bound))


def _packed(x):
    if type(x) not in (int, float):
        _fail("expected a finite packed stage operand")
    return _f(x)


def _vec3(v):
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        _fail("expected three stage operands")
    return tuple(_packed(x) for x in v)


def _dot(a, b):
    x, y, z = (_f(x * y) for x, y in zip(a, b, strict=True))
    return _f(_f(x + y) + z)


def _unit(v):
    v = _vec3(v)
    if abs(_dot(v, v) - 1) > 2.0**-18:
        _fail("expected a packed unit normal or view direction")
    return v


def _spec(n, l, v, power):
    h = tuple(_f(a + b) for a, b in zip(l, v, strict=True))
    h2 = _dot(h, h)
    if not 2.0**-80 <= h2 <= 4.0 + 2.0**-18:
        return 0.
    length = _f(math.sqrt(h2))
    inv_length = _f(1. / length)
    cosine = min(1., _dot(n, tuple(_f(x * inv_length) for x in h)))
    if cosine < 2.0**-126:
        return 0.
    return min(1., _f(math.exp2(_f(power * _f(math.log2(cosine))))))


def _directional(light, receiver, n, v):
    if receiver is None or not (receiver.mask & light.mask):
        return (0., 0., 0.)
    l = tuple(-x for x in light.ray)
    lambert = max(0., min(1., _dot(n, l)))
    shine = _spec(n, l, v, receiver.power) if receiver.enabled and lambert > 0 else 0.
    result = []
    for c in range(3):
        a = _f(receiver.ambient[c] * light.ambient[c])
        d = _f(_f(receiver.diffuse[c] * light.diffuse[c]) * lambert)
        s = _f(_f(receiver.specular[c] * light.specular[c]) * shine)
        result.append(_f(_f(_f(a + d) + s) * light.amplitude))
    return tuple(result)

# At the packed component limit every square and addition is exact. The
# monotone rounded three-axis length is the outward bound on the scalar d.
_MAX_POINT_DISTANCE = _f(math.sqrt(3.0 * 2.0**120))
# This is the conservative coefficient in the selected 16*abs(base)+2
# envelope, not a normalization tolerance or a clamp on the stock cosine.
_MAX_POINT_COSINE = 16.0


def point_term(base, rgb, *, distance, radius, intensity, cosine, shine, specular, metallic):
    """Accepted point at its stock arithmetic boundary, after cull/phase/cone gates.

    The caller checks finite packed hit-to-light components, the stock
    distance epsilon, and the full scene accumulation/work bounds. Geometry
    and point-half construction are external; intensity includes any
    already-admitted strength factor.
    """
    base, rgb = _vec3(base), _vec3(rgb)
    d, radius, intensity = map(_packed, (distance, radius, intensity))
    cosine, shine, specular, metallic = map(_packed, (cosine, shine, specular, metallic))
    if (not 0 < d <= _MAX_POINT_DISTANCE or radius <= 0 or intensity < 0
            or not 0 < cosine <= _MAX_POINT_COSINE
            or not all(0 <= x <= 1 for x in (shine, specular, metallic))):
        _fail("point stage operand outside its domain")
    if d >= radius:
        return (0., 0., 0.)
    fall = _f(1. - _f(d / radius))
    att = _f(_f(_f(intensity * fall) * fall) / _f(1. + _f(d * d)))
    shine_term = _f(_f(shine * specular) * _f(.25 + metallic))
    return tuple(_f(_f(_f(_f(b * cosine) + shine_term) * color) * att)
                 for b, color in zip(base, rgb, strict=True))


def shade(recipe, material, *, base, emission, normal, view, visited_points):
    """Fold a hit's already-gated points and ungated directionals in source order.

    Each ascending visited (stock ordinal, point RGB or None) can skip many
    culled ordinals. None denotes a visited leaf whose per-point gate failed.
    Not a traversal, package proof, shader oracle, or executable admission.
    """
    if _id(material) not in recipe.materials:
        _fail("hit has no source material owner")
    base, emission = _vec3(base), _vec3(emission)
    n, v = _unit(normal), _unit(view)
    totals = [_f(_f(_f(.025) + _f(_f(.04) * b)) + e)
              for b, e in zip(base, emission, strict=True)]
    receiver = next((r for r in recipe.receivers if r.material == material), None)
    next_row = 0

    def add(rgb):
        for c, term in enumerate(rgb):
            totals[c] = _f(totals[c] + term)

    def drain(through):
        nonlocal next_row
        while next_row < len(recipe.lights) and recipe.lights[next_row].gap <= through:
            add(_directional(recipe.lights[next_row], receiver, n, v))
            next_row += 1

    last = -1
    for ordinal, term in visited_points:
        if type(ordinal) is not int or not last < ordinal < len(recipe.points):
            _fail("invalid or nonmonotone surviving point ordinal")
        drain(ordinal)
        last = ordinal
        if term is not None:
            add(_vec3(term))
    drain(len(recipe.points))
    return tuple(totals)
