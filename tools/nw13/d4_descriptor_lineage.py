"""Offline P3.2 selected-buffer descriptor lineage; no native capture or attestation.

The closed tuple is the complete *modeled* projection from initialization
through retirement of the exact prefix. We cannot detect omitted real-world
events. No scene/upload bytes, other resource registrations, or GPU results
are qualified. Coordinates and object IDs here are inert synthetic numbers.
"""
from enum import Enum
from typing import NamedTuple

from . import d4_native_receipt as prefix
from . import d4_program_lineage as program


class Result(Enum):
    INVALID_PROGRAM = "invalid_program"
    INVALID_DESCRIPTOR = "invalid_descriptor"
    OFFLINE_DESCRIPTOR_LINEAGE_MATCH = "offline_descriptor_lineage_match"


class HeapCreated(NamedTuple):
    object: program.Object
    kind: str
    flags: str
    capacity: int
    cpu: int
    gpu: int
    increment: int
    success: bool


class Registration(NamedTuple):
    slot: program.Slot
    object: program.Object
    backing: program.Object  # lineage token for the committed allocation, not an exposed heap pointer


class BufferDesc(NamedTuple):
    dimension: str
    width: int
    height: int
    depth_or_array: int
    mips: int
    format: str
    samples: int
    quality: int
    layout: str
    alignment: int
    flags: str


class Committed(NamedTuple):
    heap_type: str
    heap_flags: str
    initial_state: str


class Placed(NamedTuple):
    """Negative observation only. The linked route cannot realize these."""
    heap: program.Object
    offset: int
    length: int


class ResourceCreated(NamedTuple):
    result: Registration
    origin: object
    desc: BufferDesc
    success: bool


class Srv(NamedTuple):
    format: str
    dimension: str
    component_mapping: str
    first: int
    count: int
    stride: int
    flags: str


class Uav(NamedTuple):
    format: str
    dimension: str
    first: int
    count: int
    stride: int
    counter_offset: int
    counter_resource: object
    flags: str


class Write(NamedTuple):
    heap: program.Object
    cpu: int
    generation: int
    resource: Registration
    view: object  # actual synthetic SRV/UAV write arguments (void API)


class BeginRecording(NamedTuple):
    timeline: prefix.Timeline
    command_list: int
    generation: int


class BindHeap(NamedTuple):
    heap: program.Object


class BindTable(NamedTuple):
    parameter: int
    selected: Registration  # logical lookup, distinct from the actual GPU handle
    heap: program.Object
    gpu: int


# Fixed six-cue linked resource order, excluding root constants. Four unused
# scene SRVs and the reserved display cell are counted but not attested.
# (resource id, expected cell, committed buffer width, UAV?)
_RESOURCES = ((2, 0, 33177600, True), (7, 1, 592, True), (8, 2, 28, False),
              (16, 3, 972, False), (17, 4, 1176, False))
_CAPACITY = 10
_MAX = (1 << 64) - 1
# Root parameter -> (range type, space, base shader register, single-entry range offset).
_RANGES = {1: (Uav, 0, 0, 0), 2: (Srv, 0, 0, 0), 3: (Uav, 0, 1, 0)}


def _same(got, wanted):
    if type(got) is not type(wanted):
        return False
    if isinstance(wanted, tuple):
        return len(got) == len(wanted) and all(_same(a, b) for a, b in zip(got, wanted))
    return got == wanted


def _uint(n, maximum=_MAX):
    return type(n) is int and 0 <= n <= maximum


def _positive(n):
    return _uint(n) and n > 0


def _object(obj, scope):
    return (type(obj) is program.Object and _same(obj[:3], scope)
            and _positive(obj.token) and _positive(obj.generation))


def _valid_heap(h, scope):
    return (type(h) is HeapCreated and _object(h.object, scope) and h.success is True
            and _same((h.kind, h.flags, h.capacity), ("CBV_SRV_UAV", "SHADER_VISIBLE", _CAPACITY))
            and _uint(h.increment, (1 << 32) - 1) and h.increment > 0
            and _positive(h.cpu) and _positive(h.gpu)
            and all(_CAPACITY - 1 <= (_MAX - base) // h.increment for base in (h.cpu, h.gpu)))


def _cell(handle, base, heap):
    if not _uint(handle) or handle < base:
        return None
    index, remainder = divmod(handle - base, heap.increment)
    return index if remainder == 0 and index < heap.capacity else None


def view_fits_width(view, width):
    """Check the complete active 4-byte element interval, not allocation size."""
    if type(view) not in (Srv, Uav) or not _uint(width) or not _uint(view.first):
        return False
    return (_uint(view.count, (1 << 32) - 1) and view.count > 0
            and view.first <= width // 4 and view.count <= (width - 4 * view.first) // 4)


def _resource(row, logical, width, uav, scope):
    if type(row) is not ResourceCreated or row.success is not True:
        return False
    reg = row.result
    return (type(reg) is Registration and type(reg.slot) is program.Slot
            and _same(reg.slot.logical, logical) and _positive(reg.slot.generation)
            and all(_object(x, scope) for x in (reg.object, reg.backing))
            and _same(row.origin, Committed("DEFAULT", "NONE", "COMMON"))
            and _same(row.desc, BufferDesc("BUFFER", width, 1, 1, 1, "UNKNOWN", 1, 0, "ROW_MAJOR",
                                          0, "ALLOW_UNORDERED_ACCESS" if uav else "NONE")))


def _initial(iterator, scope):
    heap = next(iterator)
    if not _valid_heap(heap, scope):
        return None
    registry, cells = {}, {}
    objects, backings = set(), set()
    for logical, cell, width, uav in _RESOURCES:
        row, write = next(iterator), next(iterator)
        if not _resource(row, logical, width, uav, scope):
            return None
        reg = row.result
        # All five committed resources remain live. A new generation of a
        # still-live token cannot represent another committed allocation.
        if reg.object.token in objects or reg.backing.token in backings:
            return None
        objects.add(reg.object.token)
        backings.add(reg.backing.token)
        want = (Uav("R32_TYPELESS", "BUFFER", 0, width//4, 0, 0, None, "RAW") if uav else
                Srv("R32_UINT", "BUFFER", "DEFAULT", 0, width//4, 0, "NONE"))
        if (type(write) is not Write or not _same(write.heap, heap.object)
                or _cell(write.cpu, heap.cpu, heap) != cell or not _same(write.resource, reg)
                or not _same(write.generation, 1) or not _same(write.view, want)
                or not view_fits_width(write.view, row.desc.width)):
            return None
        registry[logical] = reg
        cells[cell] = write
    return heap, registry, cells


def _bind(iterator, heap, registry, cells, tables, parameter, logical):
    bind = next(iterator)
    if (type(bind) is not BindTable or not _same(bind.parameter, parameter)
            or not _same(bind.selected, registry[logical]) or not _same(bind.heap, heap.object)):
        return False
    base = _cell(bind.gpu, heap.gpu, heap)
    kind, _, _, offset = _RANGES[parameter]
    if base is None or base > heap.capacity - 1 - offset:
        return False
    idx = base + offset
    view = cells.get(idx)
    if not view or type(view.view) is not kind or not _same(view.resource, registry[logical]):
        return False
    tables[parameter] = (idx, view.generation)
    return True


def _record(iterator, recording, registry_state, scene):
    heap, registry, cells = registry_state
    s = recording.submission
    if (not _same(next(iterator), BeginRecording(s.timeline, s.command_list, s.recording_generation))
            or not _same(next(iterator), BindHeap(heap.object))):
        return False
    root, tables = None, {}
    uses = 0
    for cmd in recording.commands:  # accepted P2.1 recording, not its verdict alone
        if not _same(next(iterator), cmd):
            return False
        if type(cmd) is program.SetRoot:
            if root != cmd.selected:
                tables.clear()
            root = cmd.selected
            targets = ((1, 2), (2, scene), (3, 7)) if uses == 0 else ((1, 2), (2, 8))
            for param, logical in targets:
                if not _bind(iterator, heap, registry, cells, tables, param, logical):
                    return False
        if type(cmd) is program.Dispatch:
            # At Compose table 3 survives reselecting the same root; this
            # confirms its binding state, not that Compose reads its contents.
            selected = ((1, 2), (2, scene if uses < 3 else 8), (3, 7))
            for param, logical in selected:
                if param not in tables:
                    return False
                cell, generation = tables[param]
                write = cells[cell]
                if generation != write.generation or not _same(write.resource, registry[logical]):
                    return False
            uses += 1
    return uses == 4


def check_descriptor_lineage(plan, prefix_events, program_observation, events):
    """Closed projection; an overwrite, alias, or reset at ANY later position refuses."""
    if program.check_program_lineage(plan, prefix_events, program_observation) is not (
            program.Result.OFFLINE_PROGRAM_LINEAGE_MATCH):
        return Result.INVALID_PROGRAM
    if type(events) is not tuple:
        return Result.INVALID_DESCRIPTOR
    iterator = iter(events)
    try:
        state = _initial(iterator, plan.timeline[:3])
        if state is None:
            return Result.INVALID_DESCRIPTOR
        for i, scene in enumerate((16, 16, 17)):
            if not _record(iterator, program_observation.renders[i], state, scene):
                return Result.INVALID_DESCRIPTOR
            # The CPU can rewrite descriptors after submission, not just
            # during recording. Require the exact closed interval through both
            # render and following output-copy retirements, with no writes.
            for event in prefix_events[4*i:4*i+4]:
                if not _same(next(iterator), event):
                    return Result.INVALID_DESCRIPTOR
    except StopIteration:
        return Result.INVALID_DESCRIPTOR
    end = object()
    if next(iterator, end) is not end:
        return Result.INVALID_DESCRIPTOR
    return Result.OFFLINE_DESCRIPTOR_LINEAGE_MATCH
