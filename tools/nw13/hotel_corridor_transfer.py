"""Portable input admission for the Hotel Corridor v1 transfer (no I/O).

The caller, not this module or the submitted report, authenticates the expected
envelope, build receipts and original per-child launch witnesses. Admission
does not establish their custody, Windows/RTX execution, resource bounds, or
the numeric/History predicates. No implementation here produces that evidence.
"""
from __future__ import annotations

from enum import Enum
from hashlib import sha256
from math import isfinite
from struct import iter_unpack
from typing import NamedTuple

# Production, saved graph, geometry, scene and complete song (Git blobs, in order).
SOURCE_BLOBS = (
    "5b6455b434ec99c68efca657f321eb33c0449084",
    "023aa46a84a77dc11c6449ab664c16422ca1102d",
    "ff019cc696eb8c500984b993e10c6b46f3c3b401",
    "e0105066a789c0562c994abc18d24d77bcefd4f6",
    "8147cd56258db33d5e3ca534e0744c1a572b185a",
)
MATRIX_SHA256 = "a178e377fa4c3c303708c33fb28970f648e22b2c2d6eebe23346d29ff4801bb2"
FRAME_BYTES = 48 * 27 * 16
_HEX = frozenset("0123456789abcdef")
_FIXED = (0, 96000, 120000, 123200, 124800, 144000, 148800, 150400, 191600,
          192000, 192400, 240000, 252000, 264000, 288000)
_ALTERED = (("moving_occluder_shadow", 0), ("off_camera_material_reflection", 148800),
            ("steady_lamp_off", 0), ("steady_lamp_blocked", 0))
_HISTORY = (("visible_previous_flash", 150400), ("clean_shot_cut", 192000))
_ARMS = ("common", "dxr-a")
_FIRST_SLOTS = ("original/dxr-a", "original/dxr-b")
_TAIL_SLOTS = ("original/common", *(f"{phase}/{arm}" for phase, _ in _ALTERED for arm in _ARMS),
               "zero-weight/common", "zero-weight/dxr-a")


class Key(NamedTuple):
    ordinal: int  # zero based
    phase: str
    arm: str
    tick: int
    slot: str
    action_tick: int
    direction: int
    frozen: bool
    generation: int


def _plan() -> tuple[Key, ...]:
    rows = (("first", arm, 148800, "original") for arm in ("dxr-a", "dxr-b"))
    fixed = (("fixed", arm, tick, "original") for tick in _FIXED for arm in _ARMS)
    altered = ((phase, arm, tick, phase) for phase, tick in _ALTERED for arm in _ARMS)
    history = ((phase, arm, tick, "zero-weight") for phase, tick in _HISTORY for arm in _ARMS)
    keys = []
    for i, (phase, arm, tick, build) in enumerate((*rows, *fixed, *altered, *history)):
        # Pinned authored transport: hold at 120000; reverse at 240000, then resume.
        frozen = 120000 <= tick < 124800
        action = (tick if tick < 120000 else 120000 if frozen else tick - 4800 if tick < 240000
                  else 235200 - (tick - 240000) if tick < 264000 else 211200 + (tick - 264000))
        keys.append(Key(i, phase, arm, tick, f"{build}/{arm}", action,
                        -1 if 240000 <= tick < 264000 else 1, frozen, 0))
    return tuple(keys)


PLAN = _plan()


class Envelope(NamedTuple):
    repository_id: int
    pr: int
    head: str
    base: str
    tested_merge: str
    parents: tuple[str, str]  # ordered base, head
    tested_tree: str
    source_blobs: tuple[str, ...]
    fixture_matrix_sha256: str  # digest of the 44 pinned capture triples
    ci_plan_sha256: str  # independently authenticated hosted product plan ID
    run: int
    attempt: int
    producer_job: int
    artifact_id: int
    artifact_sha256: str


class Build(NamedTuple):
    slot: str
    origin_sha256: str  # independent immutable build receipt, NOT a hash of the slot label
    pe_sha256: str
    nwp_sha256: str
    manifest_sha256: str
    consumed_program_sha256: str
    audio_sha256: str


class Launch(NamedTuple):
    key: Key
    build_origin_sha256: str
    child_id: int
    child_session_sha256: str  # authenticated origin independent of the claimed child label
    command_sha256: str
    raw_sha256: str


class Expected(NamedTuple):
    builds: tuple[Build, ...]
    launches: tuple[Launch, ...]


class Submitted(NamedTuple):
    builds: tuple[Build, ...]
    launches: tuple[Launch, ...]
    frames: tuple[bytes, ...]


class Status(Enum):
    INVALID_FIRST = "invalid_first"
    INCOMPLETE_FIRST = "incomplete_first"
    FIRST_AB_MISMATCH = "first_ab_mismatch"
    INVALID_TAIL = "invalid_tail"
    INCOMPLETE_TAIL = "incomplete_tail"
    INPUTS_ADMITTED = "inputs_admitted"  # NOT a qualification result


class Result(NamedTuple):
    status: Status
    first_raw_sha256: tuple[str, str] | None = None


def _tuple(x, n):
    return type(x) is tuple and len(x) == n


def _record(x, kind):
    return type(x) is kind and len(x) == len(kind._fields)


def _hex(x, length):
    return type(x) is str and len(x) == length and all(c in _HEX for c in x)


def _literal(x, literal):
    # Reject bool-as-int, overloaded equality, and oversized text before comparison.
    return type(x) is type(literal) and x == literal


def _id(x):
    return type(x) is int and 0 < x < 1 << 64


def _envelope(e):
    return (_record(e, Envelope)
            and all(_id(x) for x in (e.repository_id, e.pr, e.run, e.attempt, e.producer_job, e.artifact_id))
            and all(_hex(x, 40) for x in (e.head, e.base, e.tested_merge, e.tested_tree))
            and len({e.base, e.head, e.tested_merge}) == 3
            and _tuple(e.parents, 2) and all(_hex(x, 40) for x in e.parents)
            and e.parents == (e.base, e.head)
            and _tuple(e.source_blobs, len(SOURCE_BLOBS))
            and all(_literal(x, y) for x, y in zip(e.source_blobs, SOURCE_BLOBS))
            and _literal(e.fixture_matrix_sha256, MATRIX_SHA256)
            and _hex(e.ci_plan_sha256, 64) and e.ci_plan_sha256 != MATRIX_SHA256
            and _hex(e.artifact_sha256, 64))


def _build(b, slot):
    return (_record(b, Build) and _literal(b.slot, slot)
            and all(_hex(x, 64) for x in b[1:]))


def _launch(row, key, build):
    return (_record(row, Launch) and _record(row.key, Key)
            and all(_literal(x, y) for x, y in zip(row.key, key))
            and _literal(row.build_origin_sha256, build.origin_sha256) and _id(row.child_id)
            and all(_hex(x, 64) for x in (row.child_session_sha256, row.command_sha256, row.raw_sha256)))


def _part(expected, submitted, slots, keys, builds, origins, children, sessions):
    # The bundle shapes and admission budgets are closed before walking a single record.
    if not (_record(expected, Expected) and _record(submitted, Submitted)
            and _tuple(expected.builds, len(slots)) and _tuple(submitted.builds, len(slots))
            and _tuple(expected.launches, len(keys)) and _tuple(submitted.launches, len(keys))
            and _tuple(submitted.frames, len(keys))):
        return False

    for slot, want, got in zip(slots, expected.builds, submitted.builds):
        if not (_build(want, slot) and _build(got, slot) and got == want
                and want.origin_sha256 not in origins):
            return False
        # All slots consume the same complete song; only first A/B require identical
        # PE, NWP, exterior manifest and actual consumed program as well.
        if builds and want.audio_sha256 != builds[_FIRST_SLOTS[0]].audio_sha256:
            return False
        if slot == _FIRST_SLOTS[1] and want[2:] != builds[_FIRST_SLOTS[0]][2:]:
            return False
        builds[slot] = want
        origins.add(want.origin_sha256)

    for key, want, got, raw in zip(keys, expected.launches, submitted.launches, submitted.frames):
        build = builds[key.slot]
        if not (_launch(want, key, build) and _launch(got, key, build) and got == want
                and want.child_id not in children and want.child_session_sha256 not in sessions
                and type(raw) is bytes and len(raw) == FRAME_BYTES):
            return False
        children.add(want.child_id)
        sessions.add(want.child_session_sha256)
    # No frame is hashed or decoded until *all* roles for this part join.
    for want, raw in zip(expected.launches, submitted.frames):
        if sha256(raw).hexdigest() != want.raw_sha256:
            return False
        if not all(alpha == 1.0 and isfinite(r) and isfinite(g) and isfinite(b)
                   for r, g, b, alpha in iter_unpack("<ffff", raw)):
            return False
    return True


def admit(expected_context: Envelope, submitted_context: Envelope,
          expected_first: Expected | None, submitted_first: Submitted | None,
          expected_tail: Expected | None = None, submitted_tail: Submitted | None = None) -> Result:
    """Check original A/B first. Neither tail is inspected on authentic mismatch.

    Only separately authenticated *expected* inputs can supply authority. Each
    part carries just its new build slots; original builds are reused by the
    fixed captures. A missing part is distinct from a malformed provided part.
    """
    if not (_envelope(expected_context) and _envelope(submitted_context)
            and expected_context == submitted_context):
        return Result(Status.INVALID_FIRST)
    if expected_first is None or submitted_first is None:
        return Result(Status.INCOMPLETE_FIRST)
    builds, origins, children, sessions = {}, set(), set(), set()
    if not _part(expected_first, submitted_first, _FIRST_SLOTS, PLAN[:2], builds, origins, children, sessions):
        return Result(Status.INVALID_FIRST)
    pair = tuple(row.raw_sha256 for row in expected_first.launches)
    if submitted_first.frames[0] != submitted_first.frames[1]:
        return Result(Status.FIRST_AB_MISMATCH, pair)
    if expected_tail is None or submitted_tail is None:
        return Result(Status.INCOMPLETE_TAIL, pair)
    if not _part(expected_tail, submitted_tail, _TAIL_SLOTS, PLAN[2:], builds, origins, children, sessions):
        return Result(Status.INVALID_TAIL, pair)
    return Result(Status.INPUTS_ADMITTED, pair)
