"""Offline Hotel Corridor E2 model. Receipts stand for independent observations.

Only the verifier supplies the registry and reader. This module neither obtains
trust nor parses archives, executes children, or qualifies a CI/physical gate.
"""
from __future__ import annotations

import hashlib
import json
from math import isfinite
from struct import iter_unpack
from typing import NamedTuple

from . import hotel_corridor_transfer as e1


class Handles(NamedTuple):
    first: int | None
    tail: int | None = None


class Selection(NamedTuple):
    envelope: e1.Envelope
    workflow: int
    seal: str


class Producer(NamedTuple):
    repository: int
    workflow: int
    job: int
    run: int
    attempt: int
    revision: str
    tested_tree: str
    state: str
    conclusion: str | None


class Marker(NamedTuple):
    job: int
    run: int
    attempt: int
    role: str
    plan: str
    artifact: int
    seal: str
    conclusion: str


class Artifact(NamedTuple):
    repository: int
    run: int
    artifact: int
    expired: bool
    archive_sha256: str
    observed_archive_sha256: str


class ReturnRoot(NamedTuple):
    handoff: str
    session: str
    device: str


class Receipt(NamedTuple):
    handoff: str
    session: str
    role: str
    part: int
    expected: e1.Expected


class Snapshot(NamedTuple):
    envelope: e1.Envelope
    receipt: Receipt
    submitted: e1.Submitted


class MalformedPart(ValueError):
    """The verifier-owned reader observed a malformed part."""


class Trusted(NamedTuple):
    selection: Selection
    producers: tuple[Producer, ...] | None
    marker: Marker | None
    artifact: Artifact | None
    returned: ReturnRoot | None
    anchors: dict[tuple[str, str, str], tuple[int, str]]
    # Verifier-owned reader: returns an immutable Snapshot or None, raises
    # OSError for unavailable evidence or MalformedPart for invalid data.
    read_part: object


_ROLE = "hotel-corridor-dxr-handoff.v1"
_FIRST = "original-first"
_TAIL = "remaining"
_FIRST_SLOTS = ("original/dxr-a", "original/dxr-b")
_MISSING = object()


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")).hexdigest()


def handoff_digest(selection):
    return _digest(["nw13-hotel-handoff/e2-v1", selection.envelope, selection.workflow, selection.seal])


def return_digest(root):
    return _digest(["nw13-hotel-return-session/e2-v1", root.handoff, root.session, root.device])


def receipt_digest(receipt):
    # Every launch has one fixed-size original RGBA32F member and its own raw hash.
    return _digest(["nw13-hotel-return-part/e2-v1", receipt.handoff, receipt.session, receipt.role,
                    receipt.part, receipt.expected.builds, receipt.expected.launches,
                    [[e1.FRAME_BYTES, launch.raw_sha256] for launch in receipt.expected.launches]])


def _hex(value, size=64):
    return type(value) is str and len(value) == size and all(c in "0123456789abcdef" for c in value)


def _id(value):
    return type(value) is int and 0 < value < 1 << 64


def _match(record, kind, expected):
    return type(record) is kind and all(type(x) is type(y) and x == y for x, y in zip(record, expected, strict=True))


def _producer_gate(trusted):
    selection = trusted.selection
    if (type(selection) is not Selection or not e1._envelope(selection.envelope)
            or not _id(selection.workflow) or not _hex(selection.seal)):
        return e1.Status.INVALID_FIRST
    v = selection.envelope
    producers = trusted.producers
    incomplete = False
    if producers is None or type(producers) is tuple and len(producers) == 0:
        incomplete = True
    else:
        if type(producers) is not tuple or len(producers) != 1 or type(producers[0]) is not Producer:
            return e1.Status.INVALID_FIRST
        row = producers[0]
        if (not _match(row[:7], tuple, (v.repository_id, selection.workflow, v.producer_job, v.run,
                                       v.attempt, v.tested_merge, v.tested_tree))
                or type(row.state) is not str):
            return e1.Status.INVALID_FIRST
        if row.state in ("queued", "in_progress") and row.conclusion is None:
            incomplete = True
        elif row.state != "completed" or type(row.conclusion) is not str or row.conclusion != "success":
            return e1.Status.INVALID_FIRST
    if trusted.marker is None:
        incomplete = True
    elif not _match(trusted.marker, Marker, Marker(v.producer_job, v.run, v.attempt, _ROLE, v.ci_plan_sha256,
                                                    v.artifact_id, selection.seal, "success")):
        return e1.Status.INVALID_FIRST
    if trusted.artifact is None:
        incomplete = True
    elif not _match(trusted.artifact, Artifact, Artifact(v.repository_id, v.run, v.artifact_id, False,
                                                         v.artifact_sha256, v.artifact_sha256)):
        return e1.Status.INVALID_FIRST
    return e1.Status.INCOMPLETE_FIRST if incomplete else None


def _shape(part, role, original):
    is_first = role == _FIRST
    keys = e1.PLAN[:2] if is_first else e1.PLAN[2:]
    slots = _FIRST_SLOTS if is_first else tuple(dict.fromkeys(key.slot for key in keys if key.slot != "original/dxr-a"))
    if not (type(part.builds) is tuple and len(part.builds) == len(slots)
            and type(part.launches) is tuple and len(part.launches) == len(keys)):
        return False
    if not all(e1._build(row, slot) for row, slot in zip(part.builds, slots, strict=True)):
        return False
    earlier = original.receipt.expected if original is not None else e1.Expected((), ())
    all_builds = (*earlier.builds, *part.builds)
    builds = {row.slot: row for row in all_builds}
    if (len({row.origin_sha256 for row in all_builds}) != len(all_builds)
            or any(row.audio_sha256 != all_builds[0].audio_sha256 for row in all_builds)
            or (is_first and all_builds[0][2:] != all_builds[1][2:])):
        return False
    if not all(e1._launch(row, key, builds[key.slot]) for row, key in zip(part.launches, keys, strict=True)):
        return False
    launches = (*earlier.launches, *part.launches)
    return (len({row.child_id for row in launches}) == len(launches)
            and len({row.child_session_sha256 for row in launches}) == len(launches))


def _frames(part, count):
    if type(part.frames) is not tuple or len(part.frames) != count:
        return False
    if not all(type(raw) is bytes and len(raw) == e1.FRAME_BYTES for raw in part.frames):
        return False
    return all(hashlib.sha256(raw).hexdigest() == launch.raw_sha256
               and all(a == 1.0 and isfinite(r) and isfinite(g) and isfinite(b)
                       for r, g, b, a in iter_unpack("<ffff", raw))
               for raw, launch in zip(part.frames, part.launches, strict=True))


def _part(trusted, root, handle, role, original=None):
    is_first = role == _FIRST
    invalid = e1.Status.INVALID_FIRST if is_first else e1.Status.INVALID_TAIL
    incomplete = e1.Status.INCOMPLETE_FIRST if is_first else e1.Status.INCOMPLETE_TAIL
    if handle is not None and not _id(handle):
        return invalid, None
    if root is None:
        return incomplete, None
    anchor = trusted.anchors.get((root.handoff, return_digest(root), role), _MISSING)
    if anchor is _MISSING:
        return incomplete, None
    if not (type(anchor) is tuple and len(anchor) == 2 and _id(anchor[0]) and _hex(anchor[1])):
        return invalid, None
    # A role-specific digest does not authorize rereading an original locator.
    if original is not None and anchor[0] == original.receipt.part:
        return invalid, None
    if handle is None:
        return incomplete, None
    if handle != anchor[0]:
        return invalid, None
    try:
        # Resolve only the prior independently anchored role, at most once.
        snapshot = trusted.read_part(anchor[0])
    except OSError:
        return incomplete, None
    except MalformedPart:
        return invalid, None
    if snapshot is None:
        return incomplete, None
    if (type(snapshot) is not Snapshot or not e1._envelope(snapshot.envelope)
            or snapshot.envelope != trusted.selection.envelope):
        return invalid, None
    receipt, submitted = snapshot.receipt, snapshot.submitted
    if (type(receipt) is not Receipt or not _hex(receipt.handoff) or not _hex(receipt.session)
            or receipt.handoff != handoff_digest(trusted.selection)
            or (root is not None and receipt.session != return_digest(root))
            or type(receipt.role) is not str or receipt.role != role
            or not _id(receipt.part) or receipt.part != handle
            or type(receipt.expected) is not e1.Expected or type(submitted) is not e1.Submitted
            or not _shape(receipt.expected, role, original) or not _shape(submitted, role, original)
            or receipt.expected.builds != submitted.builds or receipt.expected.launches != submitted.launches):
        return invalid, None
    if receipt_digest(receipt) != anchor[1]:
        return invalid, None
    if not _frames(submitted, 2 if is_first else len(e1.PLAN) - 2):
        return invalid, None
    return None, snapshot


def admit_from_custody(trusted, handles):
    """Apply the anchored membership model, preserving a terminal first mismatch."""
    if type(trusted) is not Trusted or type(handles) is not Handles:
        return e1.Result(e1.Status.INVALID_FIRST)
    if handles.first is not None and not _id(handles.first):
        return e1.Result(e1.Status.INVALID_FIRST)
    gate = _producer_gate(trusted)
    if gate is not None:
        return e1.Result(gate)
    root = trusted.returned
    if root is not None and (type(root) is not ReturnRoot or not _hex(root.handoff)
                             or root.handoff != handoff_digest(trusted.selection)
                             or not _hex(root.session) or not _hex(root.device)):
        return e1.Result(e1.Status.INVALID_FIRST)
    status, original = _part(trusted, root, handles.first, _FIRST)
    if status is not None:
        return e1.Result(status)
    expected = trusted.selection.envelope
    first = e1.admit(expected, original.envelope, original.receipt.expected, original.submitted)
    if first.status is not e1.Status.INCOMPLETE_TAIL:
        return first
    status, rest = _part(trusted, root, handles.tail, _TAIL, original)
    if status is not None:
        return e1.Result(status, first.first_raw_sha256)
    return e1.admit(expected, original.envelope, original.receipt.expected, original.submitted,
                    rest.receipt.expected, rest.submitted)
