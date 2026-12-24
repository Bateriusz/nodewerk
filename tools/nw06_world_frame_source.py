"""Detached @17 source-token admission; no graph, renderer, or caller route.

The owner supplies decoded immutable graph-token strings and two ledgers.
This is a coordinate/provenance receipt, NOT a valid scene or native digest.
The stock typed reader still owns all remaining recipe and local checks.
"""
from dataclasses import dataclass
from hashlib import sha256
from math import isfinite, ldexp
from struct import Struct
from typing import NamedTuple

from nw06_raster import f32, object_exact, strict_json
from nw06_world_frame import WorkBudget, WorldCoordinate, WorldFrameError, parse_exact_decimal


class WorldFrameSourceError(WorldFrameError):
    """Malformed source-token ownership, shape, representation or work."""


@dataclass
class SourceBudget:
    """Caller-owned logical text-work ledger, not a resident-memory estimate.

    Reserve all existing source character visits before scanning UTF-8 length.
    Reserve the *actual* total UTF-8 bytes before encoding, JSON parsing, hooks,
    decoded strings/keys or frozen output construction. These source debits
    cover the bounded passes/copies of that text; coordinate scanner and search
    still charge the separate landed WorkBudget. No authored lengths trusted.
    """
    scan_chars: int
    materialization_bytes: int

    def _check(self):
        if any(type(n) is not int or n < 0
               for n in (self.scan_chars, self.materialization_bytes)):
            raise WorldFrameSourceError("invalid source work allowance")

    def reserve_scan(self, count):
        self._check()
        if type(count) is not int or count < 0:
            raise WorldFrameSourceError("invalid source scan debit")
        if count > self.scan_chars:
            raise WorldFrameSourceError("insufficient source scan allowance")
        self.scan_chars -= count

    def reserve_materialization(self, count):
        self._check()
        if type(count) is not int or count < 0:
            raise WorldFrameSourceError("invalid source materialization debit")
        if count > self.materialization_bytes:
            raise WorldFrameSourceError("insufficient source materialization allowance")
        self.materialization_bytes -= count


@dataclass(frozen=True, slots=True)
class SourceTokens:
    """Four owners and six existing decoded JSON parameter tokens.

    No graph lexical/closure admission is inferred from this data class:
    caller must validate actual graph owners/edges and reject overwritten
    declarations before supplying these strings. Stage A performs no IO.
    """
    texture_owner: str
    mesh_owner: str
    render_owner: str
    present_owner: str
    texture_recipe: str
    mesh_recipe: str
    camera: str
    lights: str
    grade: str
    receiver_materials: str


@dataclass(frozen=True, slots=True)
class NumberToken:
    # Constructed by strict_json numeric hooks, never by decoded strings.
    text: str
    integer: bool


@dataclass(frozen=True, slots=True)
class FrozenObject:
    fields: tuple


@dataclass(frozen=True, slots=True)
class FrozenArray:
    items: tuple


@dataclass(frozen=True, slots=True)
class Payload:
    owner: str
    parameter: str
    sha256: str
    tree: FrozenObject


class CoordinateSnapshot(NamedTuple):
    """Immutable defensive copy of the canonical signed-cell/remainder pair."""
    cell: int
    remainder: int


def _snapshot(coord: WorldCoordinate) -> CoordinateSnapshot:
    # The landed scalar is frozen but has an instance dictionary. Never let
    # that internal object escape into an immutable source receipt.
    return CoordinateSnapshot(coord.cell, coord.remainder)


@dataclass(frozen=True, slots=True)
class ProjectedAxis:
    token: NumberToken
    absolute: CoordinateSnapshot
    relative_quanta: int
    binary32_bits: int
    value: float


@dataclass(frozen=True, slots=True)
class Position:
    owner: str
    parameter: str
    path: tuple
    axes: tuple[ProjectedAxis, ProjectedAxis, ProjectedAxis]


@dataclass(frozen=True, slots=True)
class SourceReceipt:
    """Seals exact decoded tokens + owners only; not a canonical graph digest.

    Keep original non-coordinate NumberTokens untouched. Position paths index
    this immutable source tree, except final transform paths start at index 6.
    A later typed reader may build a local data view from these proved values.
    """
    owner_seal: str
    owners: tuple
    payloads: tuple[Payload, ...]
    origin: tuple[CoordinateSnapshot, CoordinateSnapshot, CoordinateSnapshot]
    camera_positions: tuple[Position, ...]
    light_positions: tuple[Position, ...]
    assembly_translation: Position


_F32 = Struct("<f")
_U32 = Struct("<I")


def _utf8_size(text):
    """Compute actual UTF-8 byte length without allocating encoded text."""
    count = 0
    for ch in text:
        point = ord(ch)
        if point < 0x80:
            count += 1
        elif point < 0x800:
            count += 2
        elif 0xD800 <= point <= 0xDFFF:
            raise WorldFrameSourceError("unpaired surrogate in source text")
        elif point < 0x10000:
            count += 3
        else:
            count += 4
    return count


def _freeze(value):
    # JSON strings and decoded keys can contain escaped lone surrogates
    # although the incoming JSON token bytes were strict UTF-8.
    if type(value) is str:
        _utf8_size(value)
        return value
    if type(value) is dict:
        return FrozenObject(tuple((_freeze(k), _freeze(v)) for k, v in value.items()))
    if type(value) is list:
        return FrozenArray(tuple(_freeze(item) for item in value))
    if type(value) is NumberToken or type(value) is bool or value is None:
        return value
    raise WorldFrameSourceError("unexpected decoded JSON value")


def _hash_piece(hasher, data):
    # Actual Python byte length, not an authored length. Domain and explicit
    # length prefixes prevent ambiguous concatenation of owners and payloads.
    hasher.update(len(data).to_bytes(8, "little"))
    hasher.update(data)


def _token(value):
    if type(value) is not NumberToken:
        raise WorldFrameSourceError("expected an unquoted JSON number")
    return value


def _unsigned(value, lo, hi, label):
    token = _token(value)
    # The small stock integer domains bound digit count *before* int().
    if not token.integer or len(token.text) > len(str(hi)) or not token.text.isascii() or not token.text.isdigit():
        raise WorldFrameSourceError(f"{label}: expected bounded integer token")
    number = int(token.text)
    if not lo <= number <= hi:
        raise WorldFrameSourceError(f"{label}: integer outside [{lo},{hi}]")
    return number


def _zero_lexeme(value):
    token = _token(value)
    # JSON's lexer has already validated numeric syntax. Exponent cannot make
    # a nonzero significand exactly zero. Do not parse a huge exponent.
    for ch in token.text:
        if ch in "eE":
            break
        if ch in "123456789":
            return False
    return True


def _time(value):
    token = _token(value)
    # Avoid unbounded integer materialization. The existing camera time
    # semantics convert finite values to f32, with the original 0..1 check.
    if token.integer and len(token.text) - token.text.startswith("-") > 1:
        raise WorldFrameSourceError("camera time outside unit interval")
    return f32(float(token.text), 0, 1, "camera time")


def _triplet(value, budget):
    if type(value) is not list or len(value) != 3:
        raise WorldFrameSourceError("expected three coordinate axes")
    result = []
    for item in value:
        token = _token(item)
        # Source materialization was already charged. Check coordinate lexical
        # reserve before allocating the small/existing token byte copy; landed
        # parser remains responsible for the sole lexical debit and search.
        budget.__post_init__()
        if len(token.text) > budget.lexical_bytes:
            raise WorldFrameSourceError("insufficient world-coordinate lexical work allowance")
        coord = parse_exact_decimal(token.text.encode("ascii"), budget)
        result.append((token, coord))
    return tuple(result)


def relative_f32_bits(quanta):
    """Round an exact relative 2^-24 lattice integer once, RNE, to binary32.

    The domain follows the difference of two existing canonical coordinates.
    No float conversion occurs until after rounding the integer significand.
    """
    if type(quanta) is not int or quanta.bit_length() > 96:
        raise WorldFrameSourceError("relative quanta outside canonical difference")
    if not quanta:
        return 0
    magnitude = abs(quanta)
    shift = max(0, magnitude.bit_length() - 24)
    significand, remainder = divmod(magnitude, 1 << shift)
    if shift:
        half = 1 << (shift - 1)
        if remainder > half or (remainder == half and significand & 1):
            significand += 1
    if significand == 1 << 24:
        significand >>= 1
        shift += 1
    # Significand has <=24 bits; the power-of-two scale is exact in binary64
    # and finite normal in binary32 for this lattice/domain. Pack is exact.
    value = ldexp(-significand if quanta < 0 else significand, shift - 24)
    if not isfinite(value):
        raise WorldFrameSourceError("relative binary32 overflow")
    return _U32.unpack(_F32.pack(value))[0]


def _position(owner, parameter, path, tokens_and_coords, origin):
    axes = []
    for (token, coord), anchor in zip(tokens_and_coords, origin, strict=True):
        quanta = coord.relative_quanta(anchor)
        bits = relative_f32_bits(quanta)
        axes.append(ProjectedAxis(token, _snapshot(coord), quanta, bits, _F32.unpack(_U32.pack(bits))[0]))
    return Position(owner, parameter, path, tuple(axes))


def admit_source_tokens(source, source_budget, coordinate_budget):
    """Validate Stage-A ownership, JSON and coordinate projection only.

    The caller still owes lexical closed-graph admission, full stock
    recipe checks, local geometry/light/camera bounds and canonical identity.
    """
    if type(source) is not SourceTokens or type(source_budget) is not SourceBudget or type(coordinate_budget) is not WorkBudget:
        raise WorldFrameSourceError("expected source tokens and distinct source/coordinate ledgers")
    owners = (source.texture_owner, source.mesh_owner, source.render_owner, source.present_owner)
    texts = ((source.texture_owner, "recipe", source.texture_recipe),
             (source.mesh_owner, "recipe", source.mesh_recipe),
             (source.render_owner, "camera", source.camera),
             (source.render_owner, "lights", source.lights),
             (source.render_owner, "grade", source.grade),
             (source.render_owner, "receiver_materials", source.receiver_materials))
    all_text = owners + tuple(text for _, _, text in texts)
    if any(type(text) is not str for text in all_text):
        raise WorldFrameSourceError("expected existing immutable decoded text")
    coordinate_budget.__post_init__()
    source_budget.reserve_scan(sum(len(text) for text in all_text))
    size = sum(_utf8_size(text) for text in all_text)
    source_budget.reserve_materialization(size)
    # Hashing and all materialization now occur only after whole-text debit.
    if not all(owners) or len(set(owners)) != 4:
        raise WorldFrameSourceError("expected four distinct nonempty source owners")
    try:
        seal = sha256(b"nw06.world-frame.source-tokens.v1\0")
        for owner in owners:
            _hash_piece(seal, owner.encode("utf-8"))
        values = []
        payloads = []
        for owner, parameter, text in texts:
            encoded = text.encode("utf-8")
            _hash_piece(seal, parameter.encode("ascii"))
            _hash_piece(seal, encoded)
            tree = strict_json(text, parameter,
                               parse_int=lambda s: NumberToken(s, True),
                               parse_float=lambda s: NumberToken(s, False))
            if type(tree) is not dict:
                raise WorldFrameSourceError(f"{parameter}: expected JSON object")
            frozen = _freeze(tree)
            payloads.append(Payload(owner, parameter, sha256(encoded).hexdigest(), frozen))
            values.append(tree)
        _, assembly, camera, lights, _, _ = values
        object_exact(assembly, ("version", "prototypes", "placements", "transform"),
                     "world assembly", ("range_order",))
        _unsigned(assembly["version"], 2, 2, "assembly version")
        transform = assembly["transform"]
        if type(transform) is not list or len(transform) != 9:
            raise WorldFrameSourceError("expected final nine-component assembly transform")
        # Other transform coefficients are numbers but remain unconverted.
        for item in transform[:6]:
            _token(item)

        object_exact(camera, ("interpolation", "keys", "near", "far", "time_scale"), "world camera")
        if camera["interpolation"] != "hermite_time":
            raise WorldFrameSourceError("expected time-aware Hermite keys")
        keys = camera["keys"]
        if type(keys) is not list or not 2 <= len(keys) <= 8:
            raise WorldFrameSourceError("expected two to eight camera keys")
        for row in keys:
            object_exact(row, ("time", "position", "rotation_turns", "zoom"), "world camera key")
        if not _zero_lexeme(keys[0]["time"]):
            raise WorldFrameSourceError("first camera key time must be exact lexical zero")
        times = tuple(_time(row["time"]) for row in keys)
        if times[0] != 0 or times[-1] != 1 or any(b - a < 2**-16 for a, b in zip(times, times[1:])):
            raise WorldFrameSourceError("camera keys must strictly span 0..1")
        camera_raw = tuple(_triplet(row["position"], coordinate_budget) for row in keys)
        origin = tuple(coord for _, coord in camera_raw[0])

        object_exact(lights, ("rows", "shadow_size", "shadow_near", "shadow_bias"), "world lights")
        rows = lights["rows"]
        if type(rows) is not list or len(rows) != 2:
            raise WorldFrameSourceError("expected two ordered light rows")
        for row in rows:
            object_exact(row, ("id", "kind", "rotation_turns", "position", "rgb", "gain", "range"), "world light")
        if tuple(row["kind"] for row in rows) != ("directional", "point"):
            raise WorldFrameSourceError("expected directional then point light")
        ids = tuple(_unsigned(row["id"], 1, 65535, "light id") for row in rows)
        if ids[0] == ids[1]:
            raise WorldFrameSourceError("duplicate light IDs")
        light_raw = tuple(_triplet(row["position"], coordinate_budget) for row in rows)
        assembly_raw = _triplet(transform[6:], coordinate_budget)
        return SourceReceipt(seal.hexdigest(), owners, tuple(payloads), tuple(_snapshot(coord) for coord in origin),
                             tuple(_position(source.render_owner, "camera", ("keys", i, "position"), triple, origin)
                                   for i, triple in enumerate(camera_raw)),
                             tuple(_position(source.render_owner, "lights", ("rows", i, "position"), triple, origin)
                                   for i, triple in enumerate(light_raw)),
                             _position(source.mesh_owner, "recipe", ("transform", 6), assembly_raw, origin))
    except (MemoryError, RecursionError, UnicodeError, OverflowError) as exc:
        raise WorldFrameSourceError("source text materialization failed") from exc

