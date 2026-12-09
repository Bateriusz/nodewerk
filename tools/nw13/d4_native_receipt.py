"""Offline D4.4 prefix model. No native collector or GPU attestation.

The expectation is supplied separately from the ordered observation stream.
A match concerns only the modeled prefix, not pipeline/view provenance,
image or stage bytes, equivalence of arms, or physical qualification.
"""
from enum import Enum
from typing import NamedTuple


class Role(Enum):
    RENDER = "render"
    OUTPUT_COPY = "output_copy"


class Outcome(Enum):
    PREFIX_MODEL_MATCH = "prefix_model_match"
    INVALID_EXPECTATION = "invalid_expectation"
    INVALID_OBSERVATION = "invalid_observation"


class Timeline(NamedTuple):
    session: int
    player: int
    device: int
    queue: int
    fence: int


class ExpectedPrefix(NamedTuple):
    timeline: Timeline
    # Verifier-owned global/local ticks in the fixed stock/donor prefix.
    ticks: tuple[tuple[int, int], ...]


class Submission(NamedTuple):
    timeline: Timeline
    role: Role
    global_tick: int
    local_tick: int
    command_list: int
    recording_generation: int
    target: int
    output_copy_bytes: int


class Retirement(NamedTuple):
    # Observed identity of the producing submission; a fence value alone
    # cannot distinguish an output copy from the render it follows.
    submission: Submission
    success: bool
    on_time: bool
    completed: int


_PREFIX = ((400, 600), (1999, 2199), (2000, 200))
_FRAME_BYTES = 1920 * 1080 * 16
_REMOVED = (1 << 64) - 1


def _positive(value):
    return type(value) is int and 0 < value <= _REMOVED


def _timeline(value):
    return type(value) is Timeline and all(_positive(v) for v in value)


def _submission(value):
    return (type(value) is Submission and _timeline(value.timeline)
            and type(value.role) is Role and _positive(value.global_tick)
            and _positive(value.local_tick) and _positive(value.command_list)
            and _positive(value.recording_generation) and _positive(value.target)
            and value.target != _REMOVED and type(value.output_copy_bytes) is int)


def check_prefix(expected: ExpectedPrefix, events: tuple) -> Outcome:
    """Check one serialized, fixture-scoped arm; never infer a native PASS."""
    if (type(expected) is not ExpectedPrefix or not _timeline(expected.timeline)
            or type(expected.ticks) is not tuple or len(expected.ticks) != len(_PREFIX)
            or not all(type(pair) is tuple and len(pair) == 2 and all(_positive(x) for x in pair)
                       for pair in expected.ticks)
            or expected.ticks != _PREFIX):
        return Outcome.INVALID_EXPECTATION
    if type(events) is not tuple or len(events) != 4 * len(_PREFIX):
        return Outcome.INVALID_OBSERVATION

    generations = {}
    previous_completed = 0
    cursor = iter(events)
    for global_tick, local_tick in expected.ticks:
        for role, size in ((Role.RENDER, 0), (Role.OUTPUT_COPY, _FRAME_BYTES)):
            submit, retire = next(cursor), next(cursor)
            if (not _submission(submit) or submit.timeline != expected.timeline
                    or submit.role is not role or submit.global_tick != global_tick
                    or submit.local_tick != local_tick or submit.output_copy_bytes != size
                    or submit.recording_generation <= generations.get(submit.command_list, 0)
                    or submit.target <= previous_completed):
                return Outcome.INVALID_OBSERVATION
            if (type(retire) is not Retirement or not _submission(retire.submission)
                    or retire.submission != submit or retire.success is not True
                    or retire.on_time is not True or not _positive(retire.completed)
                    or not submit.target <= retire.completed < _REMOVED):
                return Outcome.INVALID_OBSERVATION
            generations[submit.command_list] = submit.recording_generation
            previous_completed = retire.completed
    return Outcome.PREFIX_MODEL_MATCH
