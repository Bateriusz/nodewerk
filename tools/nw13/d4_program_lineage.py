"""D4.4-P2.1: program-lineage joins on a closed, synthetic Common fixture.

The verifier owns the manifest; callers supply observations, not expectations
about program identity. Byte spans in this model are inert stand-ins, not
DXIL/root binaries. Nothing here opens an NWP, observes a device, resolves a
view, acquires a frame or qualifies a native executable.
"""
from enum import Enum
from hashlib import sha256
import json
from typing import NamedTuple

from . import d4_native_receipt as prefix


class Result(Enum):
    INVALID_PREFIX = "invalid_prefix"
    INVALID_LINEAGE = "invalid_lineage"
    OFFLINE_PROGRAM_LINEAGE_MATCH = "offline_program_lineage_match"


class Object(NamedTuple):
    session: int
    player: int
    device: int
    token: int
    generation: int


class Slot(NamedTuple):
    logical: int
    generation: int


class Selection(NamedTuple):
    slot: Slot
    object: Object


class RootCreated(NamedTuple):
    instruction: int
    result: Selection
    submitted: bytes
    success: bool


class ProgramCreated(NamedTuple):
    instruction: int
    result: Selection
    init_root: Selection
    submitted_root: Object
    final_cs: bytes
    success: bool


class ProgramAliased(NamedTuple):
    instruction: int
    result: Selection
    init_root: Selection
    source: Selection  # AddRef, not a second API creation


class SetRoot(NamedTuple):
    selected: Selection


class SetProgram(NamedTuple):
    selected: Selection


class Dispatch(NamedTuple):
    cue: int
    instruction: int
    role: str
    groups: tuple


class Recording(NamedTuple):
    submission: prefix.Submission
    retirement: prefix.Retirement
    commands: tuple


class Observation(NamedTuple):
    fixture_sha256: str
    initialization: tuple
    renders: tuple


# Independent inert model, not the package decoder. The extra B root/slot
# is a same-device, same-byte decoy. Register its PSO *before* the A slots.
# (init instruction, logical slot, ...) and (dispatch instruction, slot, grid).
_ROOTS = ((0, 1, "same-root"), (1, 2, "same-root"))
_SHADERS = (
    (2, 20, 2, "CSMain", "main"), (3, 1, 1, "CSMain", "main"),
    (4, 2, 1, "FilmPrepare", "prepare"), (5, 3, 1, "FilmRefit", "refit-stock"),
    (6, 4, 1, "CSMain", "main"), (7, 5, 1, "FilmPrepare", "prepare"),
    (8, 6, 1, "FilmRefit", "refit-donor"), (9, 19, 1, "FilmCompose", "compose"),
    (10, 21, 1, "CSMain", "main"),  # two eligible prior A registrations
)
# Frame setters and init operands are *separate* fixture facts.
_STOCK = ((8, 2, (1, 1, 1)), (10, 3, (1, 1, 1)),
          (12, 1, (240, 135, 1)), (19, 19, (240, 135, 1)))
_DONOR = ((29, 5, (1, 1, 1)), (31, 6, (1, 1, 1)),
          (33, 4, (240, 135, 1)), (40, 19, (240, 135, 1)))
_FRAMES = ((400, 0, 1, 1, _STOCK), (1999, 0, 1, 1, _STOCK), (2000, 1, 1, 1, _DONOR))
_TARGET = "cs_6_0"
_FIXTURE = sha256(json.dumps(("D4.4-P2.1 synthetic v1", _TARGET, _ROOTS, _SHADERS, _FRAMES),
                            separators=(",", ":")).encode("ascii")).hexdigest()


def _same(got, expected):
    """Typed structural equality: numeric/bool and DTO/plain-tuple are distinct."""
    if type(got) is not type(expected):
        return False
    if isinstance(expected, tuple):
        return len(got) == len(expected) and all(_same(a, b) for a, b in zip(got, expected))
    return got == expected


def _positive(n):
    return type(n) is int and 0 < n < 1 << 64


def _selection(s, logical, scope):
    return (type(s) is Selection and type(s.slot) is Slot
            and _same(s.slot.logical, logical) and _positive(s.slot.generation)
            and type(s.object) is Object and _same(s.object[:3], scope)
            and _positive(s.object.token) and _positive(s.object.generation))


def _new_origin(obj, tokens):
    # This fixture has no release/reload. Even another generation of the same
    # live typed token is not a second object. Aliases never enter this set.
    if obj.token in tokens:
        return False
    tokens.add(obj.token)
    return True


def _registry(rows, scope):
    if type(rows) is not tuple or len(rows) != len(_ROOTS) + len(_SHADERS):
        return None
    roots, programs, cache = {}, {}, []
    root_tokens, pso_tokens = set(), set()
    for row, (position, root, span) in zip(rows, _ROOTS):
        if (type(row) is not RootCreated or not _same(row.instruction, position)
                or row.success is not True or not _same(row.submitted, span.encode("ascii"))
                or not _selection(row.result, root, scope)
                or not _new_origin(row.result.object, root_tokens)):
            return None
        roots[root] = row.result
    for row, (position, logical, root, entry, program) in zip(rows[len(_ROOTS):], _SHADERS):
        if (type(row) not in (ProgramAliased, ProgramCreated)
                or not _same(row.instruction, position)
                or not _selection(row.result, logical, scope)
                or not _same(row.init_root, roots[root])):
            return None
        # The stock cache walks earlier registrations in insertion order. Its
        # predicate uses the declared root ID, target and bytes; NOT just
        # an equal serialized root, entry name or object pointer.
        key = (root, _TARGET, program.encode("ascii"))
        first = next((sel for k, sel in cache if k == key), None)
        if first is None:
            if (type(row) is not ProgramCreated or row.success is not True
                    or not _same(row.submitted_root, row.init_root.object)
                    or not _same(row.final_cs, key[2])
                    or not _new_origin(row.result.object, pso_tokens)):
                return None
        elif (type(row) is not ProgramAliased or not _same(row.source, first)
              or not _same(row.result.object, first.object)):
            return None
        programs[logical] = (row.result, roots[root], entry)
        cache.append((key, row.result))
    return roots, programs


def _render(commands, frame, roots, programs):
    _, cue, scene_root, compose_root, uses = frame
    if type(commands) is not tuple or len(commands) != 2 + 2 * len(uses):
        return False
    it = iter(commands)
    active_root = None  # never inherit bindings across recording generations
    for i, (position, slot, groups) in enumerate(uses):
        if i in (0, 3):  # scene setter; global-clock/Compose setter
            bind = next(it)
            expected_root = roots[scene_root if i == 0 else compose_root]
            if type(bind) is not SetRoot or not _same(bind.selected, expected_root):
                return False
            active_root = bind.selected
        bind, dispatch = next(it), next(it)
        registered, realized_root, entry = programs[slot]
        if (not _same(active_root, realized_root)
                or type(bind) is not SetProgram or not _same(bind.selected, registered)
                or not _same(dispatch, Dispatch(cue, position, entry, groups))):
            return False
    return True


def check_program_lineage(plan, prefix_events, observation):
    """Model the fixed interval, through the final retirement, with no releases.

    A release/reset/replacement/extra dispatch anywhere in this closed grammar
    refuses. No claim is made about custody or unobserved out-of-band events.
    """
    if prefix.check_prefix(plan, prefix_events) is not prefix.Outcome.PREFIX_MODEL_MATCH:
        return Result.INVALID_PREFIX
    if (type(observation) is not Observation or not _same(observation.fixture_sha256, _FIXTURE)
            or type(observation.renders) is not tuple or len(observation.renders) != len(_FRAMES)):
        return Result.INVALID_LINEAGE
    registry = _registry(observation.initialization, plan.timeline[:3])
    if registry is None:
        return Result.INVALID_LINEAGE
    for i, (recording, frame) in enumerate(zip(observation.renders, _FRAMES)):
        submit, retire = prefix_events[4*i:4*i+2]  # never use OUTPUT_COPY's later fence
        if (type(recording) is not Recording or not _same(recording.submission, submit)
                or not _same(recording.retirement, retire) or submit.global_tick != frame[0]
                or not _render(recording.commands, frame, *registry)):
            return Result.INVALID_LINEAGE
    return Result.OFFLINE_PROGRAM_LINEAGE_MATCH
