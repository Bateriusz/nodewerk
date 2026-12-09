"""Synthetic-only D4.2 check for the fixed linked stock/donor cut.

No collection, native provenance, retirement observation, or physical result
is established here. An offline test supplies the independent observations.
"""
from enum import Enum
from hashlib import sha256
from math import isfinite
from struct import unpack
from typing import NamedTuple


class SyntheticFixture(Enum):
    D4_STOCK_DONOR = "offline-d4-stock-donor"


class Readback(Enum):
    D4_STAGE_WORDS = "d4-stage-words"


class ResourceState(Enum):
    UAV = "uav"
    COPY_SOURCE = "copy_source"


class Result(Enum):
    SYNTHETIC_WORDS_MATCH = "synthetic_words_match"
    REFUSED_AUTHORITY = "refused_authority"
    INVALID_PLAN = "invalid_plan"
    INVALID_OBSERVATION = "invalid_observation"
    INVALID_CAPTURE = "invalid_capture"
    WORD_MISMATCH = "word_mismatch"


class Artifact(NamedTuple):
    source: str
    tree: str
    plan_sha256: str
    role: str
    fixture_sha256: str
    pe_sha256: str
    nwp_sha256: str


class Clock(NamedTuple):
    cue: int
    global_tick: int
    local_tick: int
    action_tick: int


class Stage(NamedTuple):
    entry: str
    slot: int
    program_sha256: str
    scene_table: int
    scene_srv: int
    prepared_table: int
    prepared_uav: int
    dispatch_position: int
    barrier_position: int
    transition_position: int
    copy_position: int
    restore_position: int
    source: int
    source_offset: int
    destination: Readback
    destination_offset: int
    length: int


class ExpectedStagePlan(NamedTuple):
    artifact: Artifact
    stock: Clock
    donor: Clock
    stages: tuple[Stage, Stage]
    primary_position: int


class Submission(NamedTuple):
    clock: Clock
    session: int
    player: int
    allocation: int
    generation: int
    queue: int
    fence: int
    target: int
    submission: int
    command_list: int
    host_order: int


class Retirement(NamedTuple):
    submission: int
    command_list: int
    queue: int
    fence: int
    target: int
    completed: int
    success: bool
    on_time: bool
    host_order: int


class Continuity(NamedTuple):
    session: int
    player: int
    allocation: int
    generation: int
    stock_retired_order: int
    donor_submitted_order: int
    donor_retired_order: int
    # Closed modeled history apart from the authorized ordered frame commands.
    interruptions: tuple[()]


class ReadbackAllocation(NamedTuple):
    identity: Readback
    allocation: int
    generation: int
    capacity: int
    host_order: int


class Transition(NamedTuple):
    submission: int
    command_list: int
    resource: int
    allocation: int
    generation: int
    position: int
    before: ResourceState
    after: ResourceState


class CopyFact(NamedTuple):
    stage: Stage
    clock: Clock
    submission: int
    command_list: int
    queue: int
    source_allocation: int
    source_generation: int
    destination_allocation: int
    destination_generation: int
    transition: Transition
    restore: Transition
    words_sha256: str


class PrimaryBoundary(NamedTuple):
    slot: int
    submission: int
    command_list: int
    position: int


class Mapping(NamedTuple):
    submission: int
    queue: int
    fence: int
    target: int
    destination: Readback
    allocation: int
    generation: int
    length: int
    host_order: int


class PrepareWords(NamedTuple):
    local_tick: int
    action_tick: int


class StageFacts(NamedTuple):
    artifact: Artifact
    stock: Submission
    stock_retired: Retirement
    donor: Submission
    continuity: Continuity
    readback: ReadbackAllocation
    copies: tuple[CopyFact, CopyFact]
    primary: PrimaryBoundary
    donor_retired: Retirement
    mapped: Mapping
    prepare_words: PrepareWords


class TrustedObservation(NamedTuple):
    facts: StageFacts


class SubmittedCapture(NamedTuple):
    claims: StageFacts
    raw: bytes


_SOURCE = "ca5a195b440340d4f51a3aa3f96e9880b7eb834f"
_TREE = "70892fc6d90ce15baa4ed97fdaa1c42780816b55"
_FIXTURE = "5e82f506aab539543f43ff720f2012708fedbf8991e46d3c41e2492ac2c1f743"
_ROLE = "d4-stage-diagnostic.v1"
_STOCK = Clock(0, 1999, 2199, 2199)
_DONOR = Clock(1, 2000, 200, 200)
_FIRST = bytes.fromhex("0200000001000000")
_REFIT_X_MAX = unpack("<f", bytes.fromhex("b08f6ebf"))[0]
_DEVICE_REMOVED = (1 << 64) - 1


def _uint(value):
    return type(value) is int and 0 <= value < 1 << 64


def _id(value):
    return _uint(value) and value > 0


def _fence_value(value):
    return _uint(value) and value != _DEVICE_REMOVED


def _target(value):
    return _fence_value(value) and value > 0


def _readback(value):
    return value is Readback.D4_STAGE_WORDS


def _state(value):
    return value is ResourceState.UAV or value is ResourceState.COPY_SOURCE


def _hex(value, length):
    return type(value) is str and len(value) == length and all(c in "0123456789abcdef" for c in value)


def _git(value):
    return _hex(value, 40)


def _digest(value):
    return _hex(value, 64)


def _role(value):
    return type(value) is str and value == _ROLE


def _entry(value):
    return type(value) is str and value in ("FilmPrepare", "FilmRefit")


def _bool(value):
    return type(value) is bool


def _record(value, kind, *validators):
    return (type(value) is kind and len(value) == len(validators)
            and all(check(field) for check, field in zip(validators, value, strict=True)))


def _pair(value, check):
    return type(value) is tuple and len(value) == 2 and all(check(row) for row in value)


def _artifact(value):
    return _record(value, Artifact, _git, _git, _digest, _role, _digest, _digest, _digest)


def _clock(value):
    return _record(value, Clock, *(_uint,) * 4)


def _stage(value):
    return _record(value, Stage, _entry, _id, _digest, *(_uint,) * 11, _readback, _uint, _uint)


def _continuity(value):
    return _record(value, Continuity, *(_id,) * 4, _uint, _uint, _uint,
                   lambda rows: type(rows) is tuple and len(rows) == 0)


def _allocation(value):
    return _record(value, ReadbackAllocation, _readback, _id, _id, _id, _uint)


def _transition(value):
    return _record(value, Transition, *(_id,) * 5, _uint, _state, _state)


def _copy(value):
    return _record(value, CopyFact, _stage, _clock, *(_id,) * 7, _transition, _transition, _digest)


def _submission(value):
    return _record(value, Submission, _clock, *(_id,) * 6, _target, _id, _id, _uint)


def _retirement(value):
    return _record(value, Retirement, *(_id,) * 4, _target, _fence_value, _bool, _bool, _uint)


def _mapping(value):
    return _record(value, Mapping, *(_id,) * 3, _target, _readback, _id, _id, _id, _uint)


def _facts(value):
    return _record(value, StageFacts, _artifact, _submission, _retirement, _submission,
                   _continuity, _allocation, lambda rows: _pair(rows, _copy),
                   lambda op: _record(op, PrimaryBoundary, _id, _id, _id, _uint), _retirement, _mapping,
                   lambda row: _record(row, PrepareWords, _uint, _uint))


def _plan(value):
    if not _record(value, ExpectedStagePlan, _artifact, _clock, _clock, lambda rows: _pair(rows, _stage), _uint):
        return False
    if ((value.artifact.source, value.artifact.tree, value.artifact.fixture_sha256) != (_SOURCE, _TREE, _FIXTURE)
            or (value.stock, value.donor) != (_STOCK, _DONOR)):
        return False
    prepare, refit = value.stages
    if prepare.program_sha256 == refit.program_sha256:
        return False
    for stage, entry, slot, offset in zip(value.stages, ("FilmPrepare", "FilmRefit"), (5, 6), (0, 8), strict=True):
        if ((stage.entry, stage.slot, stage.scene_table, stage.scene_srv, stage.prepared_table, stage.prepared_uav,
             stage.source, stage.source_offset, stage.destination_offset, stage.length)
                != (entry, slot, 2, 17, 3, 7, 7, 416, offset, 8)
                or stage.barrier_position != stage.dispatch_position + 1
                or not stage.barrier_position < stage.transition_position < stage.copy_position < stage.restore_position):
            return False
    return prepare.restore_position < refit.dispatch_position and refit.restore_position < value.primary_position


def _retired(row, dispatch):
    return (row.success and row.on_time and row.completed >= dispatch.target
            and (row.submission, row.command_list, row.queue, row.fence, row.target)
            == (dispatch.submission, dispatch.command_list, dispatch.queue, dispatch.fence, dispatch.target))


def _observed(facts, plan):
    stock, donor, earlier, later = facts.stock, facts.donor, facts.stock_retired, facts.donor_retired
    mapped, readback = facts.mapped, facts.readback
    expected_continuity = Continuity(donor.session, donor.player, donor.allocation, donor.generation,
                                     earlier.host_order, donor.host_order, later.host_order, ())
    if (facts.artifact != plan.artifact or (stock.clock, donor.clock) != (plan.stock, plan.donor)
            or (stock.session, stock.player, stock.allocation, stock.generation, stock.queue, stock.fence)
            != (donor.session, donor.player, donor.allocation, donor.generation, donor.queue, donor.fence)
            or stock.submission == donor.submission or stock.command_list == donor.command_list
            or not stock.target <= earlier.completed < donor.target
            or not _retired(earlier, stock) or not _retired(later, donor)
            or not stock.host_order < earlier.host_order < donor.host_order < later.host_order < mapped.host_order
            or (mapped.submission, mapped.queue, mapped.fence, mapped.target, mapped.destination, mapped.length)
            != (donor.submission, donor.queue, donor.fence, donor.target, plan.stages[0].destination, 16)
            or facts.continuity != expected_continuity
            or facts.primary != PrimaryBoundary(4, donor.submission, donor.command_list, plan.primary_position)
            or readback.capacity != 16 or readback.host_order >= stock.host_order
            or readback.allocation == donor.allocation
            or (mapped.destination, mapped.allocation, mapped.generation, mapped.length)
            != (readback.identity, readback.allocation, readback.generation, readback.capacity)
            or facts.prepare_words != PrepareWords(plan.donor.local_tick, plan.donor.action_tick)):
        return False
    for item, stage in zip(facts.copies, plan.stages, strict=True):
        if ((item.stage, item.clock, item.submission, item.command_list, item.queue, item.source_allocation,
             item.source_generation, item.destination_allocation, item.destination_generation)
                != (stage, plan.donor, donor.submission, donor.command_list, donor.queue, donor.allocation,
                    donor.generation, readback.allocation, readback.generation)):
            return False
        bound = (donor.submission, donor.command_list, stage.source, donor.allocation, donor.generation)
        if (item.transition != Transition(*bound, stage.transition_position, ResourceState.UAV, ResourceState.COPY_SOURCE)
                or item.restore != Transition(*bound, stage.restore_position, ResourceState.COPY_SOURCE, ResourceState.UAV)):
            return False
    return True


def check_stage_receipt(activation, expected, observation, capture):
    """Check a synthetic structure and its two finite, fixed-size word slices."""
    if activation is not SyntheticFixture.D4_STOCK_DONOR:
        return Result.REFUSED_AUTHORITY
    if not _plan(expected):
        return Result.INVALID_PLAN
    if not _record(observation, TrustedObservation, _facts) or not _observed(observation.facts, expected):
        return Result.INVALID_OBSERVATION
    if (not _record(capture, SubmittedCapture, _facts, lambda raw: type(raw) is bytes and len(raw) == 16)
            or capture.claims != observation.facts):
        return Result.INVALID_CAPTURE
    first, second = capture.raw[:8], capture.raw[8:]
    if any(sha256(raw).hexdigest() != item.words_sha256
           for raw, item in zip((first, second), observation.facts.copies, strict=True)):
        return Result.INVALID_CAPTURE
    root_low_x = unpack("<f", second[:4])[0]
    if first != _FIRST or not isfinite(root_low_x) or root_low_x > _REFIT_X_MAX:
        return Result.WORD_MISMATCH
    return Result.SYNTHETIC_WORDS_MATCH
