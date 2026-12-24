"""One shared, frame-evaluated skinned cage for the source hierarchy route."""

from dataclasses import dataclass
from decimal import Decimal
from itertools import accumulate, chain
import struct

import nw06_indexed_cage as cage
from nw06_raster import f32, integer, object_exact, strict_json, vector
import nw06_source_tcb as tcb
from nwp_raster import require
import nwp_raster_skin as wire

OPERATOR = "nw.mesh.skinned_cage"
Q = wire.Q


@dataclass(frozen=True)
class Recipe:
    source: cage.Cage
    layout: wire.Layout
    curve: tcb.SourceCurve
    faces: tuple
    transform: tuple
    bones: tuple
    controls: tuple


@dataclass(frozen=True)
class Prepared:
    layout: wire.Layout
    curve: tcb.SourceCurve
    recipe_bytes: bytes
    index_bytes: bytes

    @property
    def vertices(self):
        return self.layout.vertices

    @property
    def index_count(self):
        return 6 * self.layout.corners


def _curve(raw, label):
    object_exact(raw, ("version", "tension_q16", "continuity_q16", "base_q16", "keys"), label)
    rows = raw["keys"]
    require(type(rows) is list and 1 <= len(rows) <= 8 and
            all(type(row) is list and len(row) == 2 for row in rows), "skin expected scalar phase keys")
    return tcb.read_curve(dict(raw, base_q16=[raw["base_q16"], 0, 0],
                               keys=[[k, [v, 0, 0]] for k, v in rows]), label)


def _bone(raw, label):
    channels = ("bind_srt", "from_srt", "to_srt")
    object_exact(raw, ("parent", *channels), label)
    words = [integer(raw["parent"], -1, 127, label) & 0xffffffff]
    for channel in channels:
        srt = raw[channel]
        require(type(srt) is list and len(srt) == 9, "skin expected nine SRT components")
        for value in srt:
            value = f32(float(value) if type(value) is Decimal else value, -256, 256, label)
            words.append(struct.unpack("<I", struct.pack("<f", value))[0])
    return tuple(words)


def _control(position, slots, label):
    require(type(slots) is list and 1 <= len(slots) <= 4, "skin expected 1–4 influences")
    joints = weights = 0
    for i, slot in enumerate(slots):
        require(type(slot) is list and len(slot) == 2, "skin expected joint and byte weight")
        joints |= integer(slot[0], 0, 127, label) << (8*i)
        weights |= integer(slot[1], 1, 255, label) << (8*i)
    return (*map(cage.binary32, position), joints, weights)


def read(text, label):
    """Plan all counts, controls and transforms before doing any refinement."""
    require(type(text) is str and len(text) <= cage.MAX_RECIPE_BYTES
            and len(text.encode()) <= cage.MAX_RECIPE_BYTES, "skin recipe exceeds byte bound")
    try:
        raw = strict_json(text, label, parse_float=Decimal)
    except ArithmeticError as error:
        raise ValueError(f"skin invalid number in {label}") from error
    object_exact(raw, ("version", "cage", "bones", "influences", "phase",
                       "scale_q16", "translation_q16", "reflect_z"), label)
    integer(raw["version"], 1, 1, label)
    source = cage.read_fields(raw["cage"], version=2)
    topology = source.topology
    require(source.passes == 1 and not any(topology.crease),
            "skin requires one level without creases")
    faces = tuple(tuple(topology.corners[h][0] for h in face) for face in topology.faces)
    require(wire.pair_ranks(faces) == (topology.twin, source.source_order.halfedges),
            "skin requires canonical source twins and ranks")
    require(type(raw["bones"]) is list and type(raw["influences"]) is list and
            len(raw["influences"]) == len(source.positions), "skin invalid bones or influence count")
    layout = wire.Layout(len(raw["bones"]), len(source.positions), len(faces),
                         len(topology.fans()[0]), len(topology.corners))
    require(type(raw["reflect_z"]) is bool, "skin expected Boolean reflection")
    scale = integer(raw["scale_q16"], 1, 4*Q, label)
    offset = vector(raw["translation_q16"], 3, -64*Q, 64*Q, label, integers=True)
    transform = (scale, *(x & 0xffffffff for x in offset), int(raw["reflect_z"]))
    bones = tuple(_bone(row, label) for row in raw["bones"])
    controls = tuple(_control(point, slots, label)
                     for point, slots in zip(source.positions, raw["influences"], strict=True))
    wire.validate_envelope(bones, controls, transform)
    return Recipe(source, layout, _curve(raw["phase"], label), faces, transform, bones, controls)


def clock_words(view):
    require(len(view.windows) == 1 and view.windows[0].local_begin == 0,
            "skin requires one full camera window")
    clock, window = view.clock, view.windows[0]
    words = (clock.numerator, clock.denominator, clock.samples_per_beat, window.master_begin,
             window.local_end, window.cut_begin_q16, window.cut_end_q16)
    wire.clock(words)
    return words


def prepare(recipe, view):
    """Refine the static UV lane and derive the oriented IA and normal order."""
    clock = clock_words(view)
    source, layout = recipe.source, recipe.layout
    links = wire.derive(layout, recipe.faces)
    uv, _ = cage._refine_channel(source.topology, source.uv, 1, cage.UV_CREASE)
    vertices = tuple(word for point, start in zip(uv, links.starts, strict=True)
                     for word in (*map(cage.binary32, point), start))
    size = layout.offsets[-1]
    words = (wire.MAGIC, 1, 4*size, *layout.counts, layout.vertices, *layout.offsets[:-1],
             *recipe.transform, *clock, 0, 0, 0, *chain.from_iterable(recipe.bones),
             *chain.from_iterable(recipe.controls), *accumulate(map(len, recipe.faces), initial=0),
             *links.corners, *links.fans, *links.members, *vertices, 4*layout.corners, *links.neighbors)
    data = struct.pack(f"<{size}I", *words)
    indices = struct.pack(f"<{len(links.indices)}I", *links.indices)
    wire.decode(data, indices, layout)
    return Prepared(layout, recipe.curve, data, indices)


def preflight(resources, roots, init, frame, *, linked):
    """Check the actual emitted or relocated allocations before offline DXC."""
    import nwp_package as nwp

    limits = nwp.derive_capability_requirements(resources, init, frame, (), roots)
    require(limits["max_cbv_srv_uav_descriptors_per_frame"] <= nwp.MAX_CBV_SRV_UAV_DESCRIPTORS_PER_FRAME
            and limits["max_sampler_descriptors_per_frame"] <= nwp.MAX_SAMPLER_DESCRIPTORS_PER_FRAME
            and limits["max_root_signature_dword_cost"] <= nwp.MAX_ROOT_SIGNATURE_DWORD_COST,
            "skin program exceeds descriptor or signature limits")
    sizes = {}
    for resource in resources:
        require(resource.resource_id not in sizes, "skin program aliases resource IDs")
        if resource.kind == "buffer":
            require(0 < resource.size_bytes <= nwp._buffer_limit(resource, linked),
                    "skin program exceeds its buffer limit")
        sizes[resource.resource_id] = resource.size_bytes
    uploads = [op.operands[0].value for op in init if op.opcode == "init.upload_resource"]
    require(uploads and all(rid in sizes for rid in uploads), "skin program has an unresolved upload")
    # Every upload on this route is a buffer. Native MaximumInitialUploadBytes
    # sizes each frame slot to the greatest initial transfer, rounded to 64 KiB.
    peak = max(sizes[rid] for rid in uploads)
    ring = (peak + 65535) & ~65535
    require(0 < ring <= nwp.MAX_BUFFER_BYTES, "skin upload exceeds the Common buffer limit")
    return 2*ring
