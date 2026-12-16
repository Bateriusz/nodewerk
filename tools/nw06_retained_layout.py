"""Retained-lit layouts: frozen v1 ABI and source-side v2 draw planning.

Identifiers here are a canonical *local* allocation, not an ownership proof.
Readers derive ownership from RDL1 references, roots and the complete schedule;
linked films relocate those references. This module has no graph dependencies.
"""
from dataclasses import dataclass, replace
import struct

from nw06_retained_geometry_wire import DEFORMED_ENTRY, PRODUCER_IDS, RECEIVER_ID, RESOURCE_NAME

INIT = "compute.nw06.retained_init"
SURFACE = "graphics.nw06.retained_surface"
OUTPUT = "compute.nw06.retained_output"
FAMILIES = frozenset((INIT, SURFACE, OUTPUT))
V2_INIT, V2_SURFACE, V2_OUTPUT = (name + ".v2" for name in (INIT, SURFACE, OUTPUT))
V2_FAMILIES = frozenset((V2_INIT, V2_SURFACE, V2_OUTPUT))
V3_INIT, V3_SURFACE, V3_OUTPUT = (name + ".v3" for name in (INIT, SURFACE, OUTPUT))
V3_FAMILIES = frozenset((V3_INIT, V3_SURFACE, V3_OUTPUT))
V4_INIT, V4_SURFACE, V4_OUTPUT = (name + ".v4" for name in (INIT, SURFACE, OUTPUT))
V4_FAMILIES = frozenset((V4_INIT, V4_SURFACE, V4_OUTPUT))
V5_INIT, V5_SURFACE, V5_OUTPUT = (name + ".v5" for name in (INIT, SURFACE, OUTPUT))
V5_FAMILIES = frozenset((V5_INIT, V5_SURFACE, V5_OUTPUT))
V6_INIT, V6_SURFACE, V6_OUTPUT = (name + ".v6" for name in (INIT, SURFACE, OUTPUT))
V6_FAMILIES = frozenset((V6_INIT, V6_SURFACE, V6_OUTPUT))
V6_TABLE_TYPE = "retained_draws_v6"
V6_DRAW_MAGIC = 0x364c4452
V7_INIT, V7_SURFACE, V7_OUTPUT = (name + ".v7" for name in (INIT, SURFACE, OUTPUT))
V7_FAMILIES = frozenset((V7_INIT, V7_SURFACE, V7_OUTPUT))
V7_TABLE_TYPE = "retained_draws_v7"
V7_DRAW_MAGIC = 0x374c4452
V8_INIT, V8_SURFACE, V8_OUTPUT = (name + ".v8" for name in (INIT, SURFACE, OUTPUT))
V8_FAMILIES = frozenset((V8_INIT, V8_SURFACE, V8_OUTPUT))
V8_TABLE_TYPE = "retained_draws_v8"
V8_DRAW_MAGIC = 0x384c4452
V9_INIT, V9_SURFACE, V9_OUTPUT = (name + ".v9" for name in (INIT, SURFACE, OUTPUT))
V9_FAMILIES = frozenset((V9_INIT, V9_SURFACE, V9_OUTPUT))
V9_TABLE_TYPE = "retained_draws_v9"
V9_DRAW_MAGIC = 0x394c4452
V10_INIT, V10_SURFACE, V10_OUTPUT = (name + ".v10" for name in (INIT, SURFACE, OUTPUT))
V10_FAMILIES = frozenset((V10_INIT, V10_SURFACE, V10_OUTPUT))
V10_TABLE_TYPE = "retained_draws_v10"
V10_DRAW_MAGIC = 0x414c4452
V11_TABLE_TYPE = "retained_draws_v11"
V11_DRAW_MAGIC = 0x424c4452
V12_INIT, V12_SURFACE, V12_OUTPUT = (name + ".v12" for name in (INIT, SURFACE, OUTPUT))
V12_FAMILIES = frozenset((V12_INIT, V12_SURFACE, V12_OUTPUT))
V12_TABLE_TYPE = "retained_draws_v12"
V12_DRAW_MAGIC = 0x434c4452
ALL_FAMILIES = FAMILIES | V2_FAMILIES | V3_FAMILIES | V4_FAMILIES | V5_FAMILIES | V6_FAMILIES | V7_FAMILIES | V8_FAMILIES | V9_FAMILIES | V10_FAMILIES | V12_FAMILIES
TABLE_TYPE = "retained_draws_v1"
V2_TABLE_TYPE = "retained_draws_v2"
V3_TABLE_TYPE = "retained_draws_v3"
V4_TABLE_TYPE = "retained_draws_v4"
V5_TABLE_TYPE = "retained_draws_v5"
V5_DRAW_MAGIC = 0x354c4452
TABLE_TYPES = frozenset((TABLE_TYPE, V2_TABLE_TYPE, V3_TABLE_TYPE, V4_TABLE_TYPE, V5_TABLE_TYPE, V6_TABLE_TYPE,
                         V7_TABLE_TYPE, V8_TABLE_TYPE, V9_TABLE_TYPE, V10_TABLE_TYPE, V11_TABLE_TYPE, V12_TABLE_TYPE))
DRAW_MAGIC = 0x314C4452
DRAW_VERSION = 1
DRAW_WORDS = 32
MAX_IMAGES = 2
MAX_DRAWS = 80
MAX_PRODUCER_TRIANGLES = 4096
MAX_FRAGMENTS = 1024
MAX_V2_PRODUCER_TRIANGLES = 16384
MAX_V2_FRAGMENTS = 1536
IMAGE_SIZE = SHADOW_SIZE = 512
IMAGE_TEXELS = 349525
MIP_OFFSETS = (0, 262144, 327680, 344064, 348160, 349184, 349440, 349504, 349520, 349524)
UINT_MAX = 0xffffffff

CLOCK, PRESENTED = 1, 2
TABLE, ATTENUATION, VERTICES, INDICES, ATTRIBUTES, POSES = range(10, 16)
COLOR, DEPTH, SHADOW_COLOR = 20, 21, 22
SHADOW_DEPTHS = tuple(range(40, 52))
ARGUMENT_BASE = 1000
DRAW_SHADER_BASE = 2000

OPAQUE, CUTOUT, DARKEN, SHADOW, AMBIENT, LIGHT, POST = range(0x100, 0x107)
STATES = frozenset(range(0x100, 0x107))
MATERIAL_STATES = {"opaque": OPAQUE, "cutout": CUTOUT, "darken": DARKEN}
PRODUCER_ROLE, SHADOW_ROLE, AMBIENT_ROLE, LIGHT_ROLE, POST_ROLE = range(5)

# RDL1 row word positions; range values are ordinary scalar metadata.
(DRAW_ID, PHASE, ROLE, ORDER, IMAGE_INDEX, ARGUMENT, VERTEX, INDEX,
 FIRST_INDEX, INDEX_COUNT, FIRST_VERTEX, VERTEX_COUNT, POSE, FIRST_INSTANCE,
 INSTANCE_COUNT, VS, PS, ROOT, TARGET_COLOR, TARGET_DEPTH, STATE, MATERIAL,
 IMAGE, LIGHT_INDEX, FACE, CLOCK_REF, TABLE_REF) = range(27)
RESOURCE_WORDS = (ARGUMENT, VERTEX, INDEX, POSE, TARGET_COLOR, TARGET_DEPTH,
                  IMAGE, CLOCK_REF, TABLE_REF)
SHADER_WORDS = (VS, PS)
ROOT_WORDS = (ROOT,)

# Exact descriptor roles. Binding slots identify admitted shapes; a repeated
# slot alone never authorizes aliasing between producer or linked leaf banks.
UINT = "DXGI_FORMAT_R32_UINT"
FLOAT4 = "DXGI_FORMAT_R32G32B32A32_FLOAT"
RGBA8 = "DXGI_FORMAT_R8G8B8A8_UNORM"
D32 = "DXGI_FORMAT_D32_FLOAT"
BUFFER_ROLES = (
    ("draw_table", "srv", UINT),
    ("attenuation", "uav_srv", UINT),
    ("receiver_vertices", "uav", FLOAT4),
    ("receiver_indices", "uav", UINT),
    ("attributes", "uav_srv", UINT),
    ("poses", "uav_srv", UINT),
    ("producer_vertices", "uav", FLOAT4),
    ("producer_indices", "uav", UINT),
    ("image", "uav_srv", UINT),
    ("image_work", "uav", UINT),
    ("arguments", "uav", UINT),
)
TARGET_ROLES = (
    ("producer_color", "rtv_srv", RGBA8),
    ("producer_depth", "dsv", D32),
    ("color", "rtv_srv", RGBA8),
    ("depth", "dsv", D32),
    ("shadow_color", "rtv", RGBA8),
    ("shadow_depth", "dsv_srv", D32),
)


def producer_resources(index):
    """vertices, indices, color, depth, retained RGBA8, RGBA15 work."""
    if not 0 <= index < MAX_IMAGES:
        raise ValueError("retained producer index outside 0..1")
    return tuple(range(100 + 16 * index, 106 + 16 * index))


def producer_roots(index):
    """geometry, graphics, pack, mip."""
    if not 0 <= index < MAX_IMAGES:
        raise ValueError("retained producer index outside 0..1")
    return tuple(range(10 + 8 * index, 14 + 8 * index))


ARGS_ROOT, RECEIVER_ROOT, ATTEN_ROOT, POSE_ROOT = 50, 51, 52, 53
SHADOW_ROOT, AMBIENT_ROOT, LIGHT0_ROOT, LIGHT1_ROOT, POST_ROOT, OUTPUT_ROOT = range(54, 60)


@dataclass(frozen=True)
class RootRole:
    id: int
    family: str
    # name, access, HLSL register, canonical local resource ID
    bindings: tuple
    graphics: bool = False


def root_roles(image_count=1, observed_image=0):
    """Dense root parameters; b0 is one clock DWORD only in FRAME roots."""
    if not 1 <= image_count <= MAX_IMAGES or not 0 <= observed_image < image_count:
        raise ValueError("retained image/observation count")
    result = []
    for i in range(image_count):
        vb, ib, color, _, image, work = producer_resources(i)
        geometry, graphics, pack, mip = producer_roots(i)
        result.extend((
            RootRole(geometry, INIT, (("vertices", "uav", 0, vb), ("indices", "uav", 1, ib))),
            RootRole(graphics, SURFACE, (("attenuation", "srv", 0, ATTENUATION),), True),
            RootRole(pack, INIT, (("color", "srv", 0, color), ("image_work", "uav", 0, work), ("image", "uav", 1, image))),
            RootRole(mip, INIT, (("image_work", "uav", 0, work), ("image", "uav", 1, image))),
        ))
    # The arguments resource in this root is supplied by each owned draw row.
    result.extend((
        RootRole(ARGS_ROOT, INIT, (("draw_table", "srv", 0, TABLE), ("arguments", "uav", 0, 0))),
        RootRole(RECEIVER_ROOT, INIT, (("vertices", "uav", 0, VERTICES), ("indices", "uav", 1, INDICES), ("attributes", "uav", 2, ATTRIBUTES))),
        RootRole(ATTEN_ROOT, INIT, (("attenuation", "uav", 0, ATTENUATION),)),
        RootRole(POSE_ROOT, OUTPUT, (("time", "cbv", 0, CLOCK), ("attributes", "srv", 0, ATTRIBUTES), ("poses", "uav", 0, POSES))),
        RootRole(SHADOW_ROOT, SURFACE, (("time", "cbv", 0, CLOCK), ("poses", "srv", 0, POSES)), True),
        RootRole(AMBIENT_ROOT, SURFACE, (("time", "cbv", 0, CLOCK), ("poses", "srv", 0, POSES)), True),
    ))
    for i, root in enumerate((LIGHT0_ROOT, LIGHT1_ROOT)):
        bindings = (("time", "cbv", 0, CLOCK), ("poses", "srv", 0, POSES), ("attenuation", "srv", 1, ATTENUATION))
        bindings += tuple((f"shadow{face}", "srv", 2+face, SHADOW_DEPTHS[6*i+face]) for face in range(6))
        result.append(RootRole(root, SURFACE, bindings, True))
    result.extend((
        RootRole(POST_ROOT, SURFACE, (("time", "cbv", 0, CLOCK), ("poses", "srv", 0, POSES), ("image", "srv", 1, producer_resources(0)[4])), True),
        RootRole(OUTPUT_ROOT, OUTPUT, (("time", "cbv", 0, CLOCK), ("color", "srv", 0, COLOR), ("image", "srv", 1, producer_resources(observed_image)[4]), ("output", "uav", 0, PRESENTED))),
    ))
    return tuple(result)


def _append_row(rows, phase, role, order, image_index, vb, ib, first, count, vfirst, vcount,
                pose, root, color, depth, state, material=0, image=0, light=0,
                face=UINT_MAX, receiver=0):
    draw = len(rows)
    rows.append((draw, phase, role, order, image_index, ARGUMENT_BASE+draw,
                 vb, ib, first, count, vfirst, vcount, pose, 0, 1,
                 DRAW_SHADER_BASE+2*draw, DRAW_SHADER_BASE+2*draw+1, root,
                 color, depth, state, material, image, light, face,
                 CLOCK if phase else 0, TABLE, receiver, 0, 0, 0, 0))


def draw_rows(producers, fragment_count):
    """Build literal RDL1 rows from (material ranges, palette) per producer."""
    if not 1 <= len(producers) <= MAX_IMAGES or not 1 <= fragment_count <= MAX_FRAGMENTS:
        raise ValueError("retained source count outside finite bank")
    rows = []
    for image_index, (ranges, palette) in enumerate(producers):
        if not 1 <= len(ranges) <= 32 or len(ranges) != len(palette):
            raise ValueError("retained producer material range count")
        vb, ib, color, depth, _, _ = producer_resources(image_index)
        root = producer_roots(image_index)[1]
        for order, (span, material) in enumerate(zip(ranges, palette, strict=True)):
            if span["material"] != material["id"]:
                raise ValueError("retained material range order differs")
            _append_row(rows, 0, PRODUCER_ROLE, order, image_index, vb, ib, span["first_index"], span["index_count"],
                   span["first_vertex"], span["vertex_count"], 0, root, color, depth,
                   MATERIAL_STATES[material["state"]], material["id"])
    nindex, nvertex = 36*fragment_count, 24*fragment_count
    for light in range(2):
        for face in range(6):
            _append_row(rows, 1, SHADOW_ROLE, 6*light+face, UINT_MAX, VERTICES, INDICES, 0, nindex, 0, nvertex,
                   POSES, SHADOW_ROOT, SHADOW_COLOR, SHADOW_DEPTHS[6*light+face], SHADOW, light=light+1, face=face)
    _append_row(rows, 1, AMBIENT_ROLE, 0, UINT_MAX, VERTICES, INDICES, 0, nindex, 0, nvertex,
           POSES, AMBIENT_ROOT, COLOR, DEPTH, AMBIENT)
    for light, root in enumerate((LIGHT0_ROOT, LIGHT1_ROOT)):
        _append_row(rows, 1, LIGHT_ROLE, light, UINT_MAX, VERTICES, INDICES, 0, nindex, 0, nvertex,
               POSES, root, COLOR, DEPTH, LIGHT, light=light+1)
    _append_row(rows, 1, POST_ROLE, 0, UINT_MAX, VERTICES, INDICES, 0, nindex, 0, nvertex,
           POSES, POST_ROOT, COLOR, DEPTH, POST, image=producer_resources(0)[4])
    return tuple(rows)


def draw_blob(rows, table_id=TABLE):
    if not 17 <= len(rows) <= MAX_DRAWS or any(len(row) != DRAW_WORDS for row in rows):
        raise ValueError("retained draw table size")
    return struct.pack("<4I", DRAW_MAGIC, DRAW_VERSION, len(rows), table_id) + b"".join(struct.pack("<32I", *row) for row in rows)


# RDL2 reuses the 32-word record width, not RDL1's admission or families.
# Word 27 is an ordinal (never a relocatable resource ID).
RECEIVER_INDEX = 27
V2_DRAW_MAGIC = 0x324C4452
V2_POST_AUX_ROOT = 60


@dataclass(frozen=True)
class DrawPlanV2:
    rows: tuple
    roots: tuple

    def table_bytes(self):
        return struct.pack("<4I", V2_DRAW_MAGIC, 2, len(self.rows), TABLE) + b"".join(
            struct.pack("<32I", *row) for row in self.rows)


def draw_plan_v2(producers, receivers, observed_image):
    """Lower admitted source pairs into a local bank, before package relocation.

    Palette order and range order are not interchangeable: the same material
    can occur in two distinct source mesh passes. The range ordinal identifies
    that source span; material IDs do not select runtime behavior.
    """
    if not 1 <= len(producers) == len(receivers) <= MAX_IMAGES:
        raise ValueError("RDL2 requires one or two matched image/receiver bindings")
    if sum(len(p.ranges) for p in producers) + 12 + 4*len(receivers) > MAX_DRAWS:
        raise ValueError("RDL2 source exceeds the aggregate draw limit")
    roots = root_roles_v2(len(producers), observed_image)
    rows = []
    for i, producer in enumerate(producers):
        palette = {m["id"]: m for m in producer.palette}
        vb, ib, color, depth, _, _ = producer_resources(i)
        for order, span in enumerate(producer.ranges):
            material = palette[span["material"]]
            _append_row(rows, 0, PRODUCER_ROLE, order, i, vb, ib,
                        span["first_index"], span["index_count"], span["first_vertex"],
                        span["vertex_count"], 0, producer_roots(i)[1], color, depth,
                        MATERIAL_STATES[material["state"]], material["id"], receiver=UINT_MAX)

    spans = []
    total = 0
    for receiver in receivers:
        count = len(receiver.faces)
        spans.append((36*total, 36*count, 24*total, 24*count))
        total += count
    for light in range(2):
        for face in range(6):
            order = 6*light + face
            _append_row(rows, 1, SHADOW_ROLE, order, UINT_MAX, VERTICES, INDICES,
                        0, 36*total, 0, 24*total, POSES, SHADOW_ROOT, SHADOW_COLOR,
                        SHADOW_DEPTHS[order], SHADOW, light=light+1, face=face, receiver=UINT_MAX)

    for role, state, root, light in ((AMBIENT_ROLE, AMBIENT, AMBIENT_ROOT, 0),
                                     (LIGHT_ROLE, LIGHT, LIGHT0_ROOT, 1),
                                     (LIGHT_ROLE, LIGHT, LIGHT1_ROOT, 2),
                                     (POST_ROLE, POST, POST_ROOT, 0)):
        for i, (receiver, span) in enumerate(zip(receivers, spans, strict=True)):
            post = role == POST_ROLE
            draw_root = V2_POST_AUX_ROOT if post and i else root
            order = (light-1)*len(receivers)+i if role == LIGHT_ROLE else i
            _append_row(rows, 1, role, order, i, VERTICES, INDICES, *span, POSES,
                        draw_root, COLOR, DEPTH, state, receiver.material,
                        image=producer_resources(i)[4] if post else 0, light=light, receiver=i)
    return DrawPlanV2(tuple(rows), tuple(roots))


def root_roles_v2(count, observed_image=0):
    roots = [RootRole(r.id, r.family + ".v2", r.bindings, r.graphics)
             for r in root_roles(count, observed_image)]
    if count == 2:
        first_post = next(r for r in roots if r.id == POST_ROOT)
        bindings = tuple((name, access, slot, producer_resources(1)[4] if name == "image" else resource)
                         for name, access, slot, resource in first_post.bindings)
        roots.append(RootRole(V2_POST_AUX_ROOT, first_post.family, bindings, True))
    return tuple(roots)


@dataclass(frozen=True)
class ComputeRole:
    id: int
    root: int
    entry: str
    phase: str
    group: tuple
    dispatch: tuple
    # Exact per-dispatch resources in dense root-parameter order; clock uses
    # a root constant. Names/access/registers are given by root_roles().
    resources: tuple
    role: str
    index: int = 0
    level: int = 0


def compute_roles(producer_vertex_counts, fragment_count, rows, extent, observed_image=0):
    """Source-specialized stage order, IDs, groups and finite dispatch counts."""
    result = []
    def add(id_, root, entry, resources, count, role, index=0, level=0, phase="init"):
        result.append(ComputeRole(id_, root, entry, phase, (64, 1, 1), ((count+63)//64, 1, 1), resources, role, index, level))
    # Table upload precedes these dispatches. Distinct args receive one command.
    for row in rows:
        result.append(ComputeRole(500+row[DRAW_ID], ARGS_ROOT, "RetainedArgsCS", "init", (1,1,1), (1,1,1),
                                  (TABLE,row[ARGUMENT]), "arguments", row[DRAW_ID]))
    add(600, ATTEN_ROOT, "RetainedAttenuationCS", (ATTENUATION,), 32**3, "attenuation")
    for i, count in enumerate(producer_vertex_counts):
        vb, ib, color, _, image, work = producer_resources(i)
        geometry, _, pack, mip = producer_roots(i)
        add(100+16*i, geometry, "RetainedProducerCS", (vb,ib), count, "producer", i)
        # These pack/mip roles execute after this producer's INIT graphics rows.
        add(101+16*i, pack, "RetainedPackCS", (color,work,image), IMAGE_SIZE**2, "pack", i)
        for level in range(1,10):
            add(101+16*i+level, mip, "RetainedMipCS", (work,image), (IMAGE_SIZE>>level)**2, "mip", i, level)
    add(601, RECEIVER_ROOT, "RetainedReceiverCS", (VERTICES,INDICES,ATTRIBUTES), 36*fragment_count, "receiver")
    add(602, POSE_ROOT, "RetainedPoseCS", (CLOCK,ATTRIBUTES,POSES), fragment_count, "pose", phase="frame")
    w,h = extent
    result.append(ComputeRole(603, OUTPUT_ROOT, "RetainedOutputCS", "frame", (8,8,1), ((w+7)//8,(h+7)//8,1),
                              (CLOCK,COLOR,producer_resources(observed_image)[4],PRESENTED), "output"))
    return tuple(result)



def geometry_recipe_resources(computes):
    """The extra dense t0 slot is private to each RDL2 geometry dispatch."""
    return {role.id: PRODUCER_IDS[role.index] if role.role == "producer" else RECEIVER_ID
            for role in computes if role.role in ("producer", "receiver")}


def with_geometry_recipes(roots, computes):
    extra = geometry_recipe_resources(computes)
    root_resources = {role.root: extra[role.id] for role in computes if role.id in extra}
    roots = tuple(replace(root, bindings=(*root.bindings, (RESOURCE_NAME, "srv", 0, root_resources[root.id])))
                  if root.id in root_resources else root for root in roots)
    computes = tuple(replace(role, resources=(*role.resources, extra[role.id])) if role.id in extra else role
                     for role in computes)
    return roots, computes


# RDL3 has a distinct header and static receiver resources. RDL1/2 functions
# above remain byte-for-byte lowering authorities for their existing consumers.
V3_DRAW_MAGIC = 0x334c4452
V3_HEADER_WORDS = 8
V3_IMAGE, V3_WORK_A, V3_WORK_B = 14, 15, 16
V3_IMAGE_ROOT = 53
V3_BUFFER_ROLES = (
    ("draw_table", "srv", UINT), ("attenuation", "uav_srv", UINT),
    ("receiver_vertices", "uav", FLOAT4), ("receiver_indices", "uav", UINT),
    ("image", "uav_srv", UINT), ("image_work_a", "uav", UINT),
    ("image_work_b", "uav", UINT), ("arguments", "uav", UINT),
)
V3_TARGET_ROLES = (("color", "rtv_srv", RGBA8), ("depth", "dsv", D32),
                   ("shadow_color", "rtv", RGBA8), ("shadow_depth", "dsv_srv", D32))
SOURCE_PASS = 28


def static_mip_layout(width, height):
    levels = []
    offset = 0
    while True:
        levels.append((offset, width, height))
        offset += width * height
        if min(width, height) == 1:
            return tuple(levels)
        width //= 2
        height //= 2


def static_draw_rows(vertices, material, source_pass):
    rows = []
    for light in range(2):
        for face in range(6):
            order = light*6+face
            _append_row(rows, 1, SHADOW_ROLE, order, UINT_MAX, VERTICES, INDICES,
                        0, vertices, 0, vertices, 0, SHADOW_ROOT, SHADOW_COLOR,
                        SHADOW_DEPTHS[order], SHADOW, light=light+1, face=face,
                        receiver=UINT_MAX)
    for role, state, root, light in ((AMBIENT_ROLE, AMBIENT, AMBIENT_ROOT, 0),
                                    (LIGHT_ROLE, LIGHT, LIGHT0_ROOT, 1),
                                    (LIGHT_ROLE, LIGHT, LIGHT1_ROOT, 2),
                                    (POST_ROLE, POST, POST_ROOT, 0)):
        post = role == POST_ROLE
        _append_row(rows, 1, role, light-1 if light else 0, 0 if post else UINT_MAX,
                    VERTICES, INDICES, 0, vertices, 0, vertices, 0, root,
                    COLOR, DEPTH, state, material, image=V3_IMAGE if post else 0, light=light)
        row = list(rows[-1]); row[SOURCE_PASS] = source_pass; rows[-1] = tuple(row)
    return tuple(rows)


def static_draw_blob(rows, width, height, branches, table=TABLE):
    return struct.pack("<8I", V3_DRAW_MAGIC, 3, 16, table, width, height, branches, 0) + b"".join(
        struct.pack("<32I", *row) for row in rows)


def static_roots():
    roots = [
        RootRole(ARGS_ROOT, V3_INIT, (("draw_table", "srv", 0, TABLE), ("arguments", "uav", 0, 0))),
        RootRole(RECEIVER_ROOT, V3_INIT, (("vertices", "uav", 0, VERTICES), ("indices", "uav", 1, INDICES))),
        RootRole(ATTEN_ROOT, V3_INIT, (("attenuation", "uav", 0, ATTENUATION),)),
        RootRole(V3_IMAGE_ROOT, V3_INIT, (("image_work_a", "uav", 6, V3_WORK_A),
                                        ("image_work_b", "uav", 7, V3_WORK_B), ("image", "uav", 8, V3_IMAGE))),
        RootRole(SHADOW_ROOT, V3_SURFACE, (("time", "cbv", 0, CLOCK),), True),
        RootRole(AMBIENT_ROOT, V3_SURFACE, (("time", "cbv", 0, CLOCK),), True),
    ]
    for light, root in enumerate((LIGHT0_ROOT, LIGHT1_ROOT)):
        bindings = (("time", "cbv", 0, CLOCK), ("attenuation", "srv", 1, ATTENUATION))
        bindings += tuple((f"shadow{face}", "srv", 2+face, SHADOW_DEPTHS[light*6+face]) for face in range(6))
        roots.append(RootRole(root, V3_SURFACE, bindings, True))
    roots.extend((
        RootRole(POST_ROOT, V3_SURFACE, (("time", "cbv", 0, CLOCK), ("image", "srv", 1, V3_IMAGE)), True),
        RootRole(OUTPUT_ROOT, V3_OUTPUT, (("time", "cbv", 0, CLOCK), ("color", "srv", 0, COLOR),
                                        ("output", "uav", 0, PRESENTED))),
    ))
    return tuple(roots)


def static_computes(rows, vertices, image_stages, extent):
    result = [ComputeRole(500+r[DRAW_ID], ARGS_ROOT, "RetainedArgsCS", "init", (1,1,1), (1,1,1),
                          (TABLE, r[ARGUMENT]), "arguments", r[DRAW_ID]) for r in rows]
    result.append(ComputeRole(600, ATTEN_ROOT, "RetainedAttenuationCS", "init", (64,1,1), (512,1,1),
                              (ATTENUATION,), "attenuation"))
    result.append(ComputeRole(601, RECEIVER_ROOT, "RetainedStaticCS", "init", (64,1,1), ((vertices+63)//64,1,1),
                              (VERTICES, INDICES), "static"))
    for index, (entry, threads) in enumerate(image_stages):
        result.append(ComputeRole(100+index, V3_IMAGE_ROOT, entry, "init", (64,1,1), ((threads+63)//64,1,1),
                                  (V3_WORK_A,V3_WORK_B,V3_IMAGE), "image", index))
    w,h = extent
    result.append(ComputeRole(603, OUTPUT_ROOT, "RetainedOutputCS", "frame", (8,8,1), ((w+7)//8,(h+7)//8,1),
                              (CLOCK,COLOR,PRESENTED), "output"))
    return tuple(result)


# RDL4 retains the RDL2 receiver schedule and gives each sampled INIT bank
# its own procedural image, compute root and sampled graphics root.
V4_DRAW_MAGIC = 0x344c4452
V4_HEADER_WORDS = 16
V4_MAX_TABLE_BYTES = 64 + MAX_DRAWS * DRAW_WORDS * 4
SAMPLED_MULTIPLY2 = 0x107
V4_STATES = STATES | frozenset((SAMPLED_MULTIPLY2,))
V4_BUFFER_ROLES = BUFFER_ROLES + (
    ("sampled_image", "uav_srv", UINT),
    ("sampled_work_a", "uav", UINT),
    ("sampled_work_b", "uav", UINT),
)


def sampled_resources(index):
    """packed source15 image, source15 work A, source15 work B."""
    if not 0 <= index < MAX_IMAGES:
        raise ValueError("sampled producer index outside 0..1")
    return tuple(range(200 + 16 * index, 203 + 16 * index))


def sampled_roots(index):
    """source15 compute root, sampled graphics root."""
    if not 0 <= index < MAX_IMAGES:
        raise ValueError("sampled producer index outside 0..1")
    return 70 + 2 * index, 71 + 2 * index


@dataclass(frozen=True)
class DrawPlanV4:
    rows: tuple
    roots: tuple
    # One row per producer: None, or (width, height, branches, material).
    maps: tuple

    def table_bytes(self):
        mask = sum(1 << i for i, image in enumerate(self.maps) if image is not None)
        if not 1 <= len(self.maps) <= 2 or not mask or not 1 <= len(self.rows) <= MAX_DRAWS:
            raise ValueError("RDL4 requires a bounded mapped producer bank")
        header = [V4_DRAW_MAGIC, 4, len(self.rows), TABLE, len(self.maps), mask]
        for i in range(2):
            header.extend(self.maps[i] if i < len(self.maps) and self.maps[i] is not None else (0, 0, 0, 0))
        header.extend((0, 0))
        return struct.pack("<16I", *header) + b"".join(struct.pack("<32I", *row) for row in self.rows)


def draw_plan_v4(producers, receivers, observed_image):
    """Versioned sampled INIT rows with the unchanged RDL2 FRAME partition."""
    from dataclasses import replace
    from types import SimpleNamespace
    ordinary = [SimpleNamespace(ranges=p.ranges, palette=tuple(
        {**m, "state": "opaque"} if m["state"] == "multiply2" else m for m in p.palette)) for p in producers]
    base = draw_plan_v2(ordinary, receivers, observed_image)
    maps = tuple(None if p.image is None else
                 (p.image["width"], p.image["height"], len(p.image["branches"]), p.sampled_material)
                 for p in producers)
    if not any(row is not None for row in maps):
        raise ValueError("RDL4 requires at least one sampled producer")
    omitted = {producer_roots(i)[1] for i, p in enumerate(producers)
               if p.image is not None and all(m["state"] == "multiply2" for m in p.palette)}
    roots = [replace(root, family=root.family[:-3] + ".v4") for root in base.roots if root.id not in omitted]
    for i, image in enumerate(maps):
        if image is None:
            continue
        packed, work_a, work_b = sampled_resources(i)
        compute, graphics = sampled_roots(i)
        roots.extend((
            RootRole(compute, V4_INIT, (("sampled_work_a", "uav", 6, work_a),
                ("sampled_work_b", "uav", 7, work_b), ("sampled_image", "uav", 8, packed))),
            RootRole(graphics, V4_SURFACE, (("sampled_image", "srv", 1, packed),), True),
        ))
    rows = []
    for old in base.rows:
        row = list(old)
        if row[PHASE] == 0:
            bank = row[IMAGE_INDEX]
            producer = producers[bank]
            row[SOURCE_PASS] = producer.ranges[row[ORDER]]["source_pass"]
            if producer.image is not None and row[MATERIAL] == producer.sampled_material:
                row[STATE], row[ROOT], row[IMAGE] = SAMPLED_MULTIPLY2, sampled_roots(bank)[1], sampled_resources(bank)[0]
        rows.append(tuple(row))
    return DrawPlanV4(tuple(rows), tuple(roots), maps)


def compute_roles_v4(producer_vertex_counts, fragment_count, rows, extent, observed_image=0, image_stages=()):
    """Image-stage metadata is (entry, threads) per stage, grouped by bank."""
    if len(image_stages) != len(producer_vertex_counts):
        raise ValueError("RDL4 image stage banks must match producer count")
    result = list(compute_roles(producer_vertex_counts, fragment_count, rows, extent, observed_image))
    for bank, stages in enumerate(image_stages):
        packed, work_a, work_b = sampled_resources(bank)
        if len(stages) > 29:
            raise ValueError("RDL4 source image exceeds the closed stage limit")
        for ordinal, (entry, threads) in enumerate(stages):
            result.append(ComputeRole(700 + 128 * bank + ordinal, sampled_roots(bank)[0], entry,
                "init", (64, 1, 1), ((threads + 63) // 64, 1, 1), (work_a, work_b, packed),
                "sampled_image", bank, ordinal))
    return tuple(result)


# RDL6 reuses static target/argument shapes and owns two independent image
# chains. Only the table, attenuation and paired VB/IB are shared by the groups.
V6_IMAGES = (14, 17)
V6_IMAGE_ROOTS = (V3_IMAGE_ROOT, 60)
V6_POST_ROOTS = (POST_ROOT, 61)
GROUP = 27


def group_rows(ranges, mask):
    """Build from two (index_count, material, source_pass) triples."""
    rows = []
    total = sum(span[0] for span in ranges)

    def add(i, role, root, state, light=0, face=0):
        count, material, source_pass = ranges[i]
        shadow, post = role == SHADOW_ROLE, role == POST_ROLE
        _append_row(rows, 1, role, len(rows), i if post else UINT_MAX, VERTICES, INDICES,
                    ranges[0][0] if i else 0, count, 0, total, 0, root, SHADOW_COLOR if shadow else COLOR,
                    SHADOW_DEPTHS[6*(light-1)+face] if shadow else DEPTH, state,
                    material, V6_IMAGES[i] if post else 0, light, face, i)
        row = list(rows[-1])
        row[SOURCE_PASS] = source_pass
        rows[-1] = tuple(row)

    for light in (1, 2):
        for face in range(6):
            for i in range(2):
                if mask & (1 << i):
                    add(i, SHADOW_ROLE, SHADOW_ROOT, SHADOW, light, face)
    for i in range(2):
        add(i, AMBIENT_ROLE, AMBIENT_ROOT, AMBIENT)
    for light, root in enumerate((LIGHT0_ROOT, LIGHT1_ROOT), 1):
        for i in range(2):
            add(i, LIGHT_ROLE, root, LIGHT, light)
    for i in range(2):
        add(i, POST_ROLE, V6_POST_ROOTS[i], POST)
    return tuple(rows)


def group_blob(rows, dimensions, mask):
    return struct.pack("<16I", V6_DRAW_MAGIC, 6, len(rows), TABLE, 2, *dimensions[0], *dimensions[1],
                       mask, 0, 0, 0, 0) + b"".join(struct.pack("<32I", *row) for row in rows)


def group_roots(mask):
    families = {V3_INIT: V6_INIT, V3_SURFACE: V6_SURFACE, V3_OUTPUT: V6_OUTPUT}
    roots = []
    for root in static_roots():
        if root.id == SHADOW_ROOT and not mask:
            continue
        if root.id == RECEIVER_ROOT:
            root = replace(root, bindings=(*root.bindings, ("draw_table", "srv", 1, TABLE),
                                           (RESOURCE_NAME, "srv", 0, 0)))
        roots.append(replace(root, family=families[root.family]))
    for primary, auxiliary in (V6_IMAGE_ROOTS, V6_POST_ROOTS):
        root = next(r for r in roots if r.id == primary)
        bindings = tuple((name, access, slot, rid+3 if rid != CLOCK else CLOCK)
                         for name, access, slot, rid in root.bindings)
        roots.append(replace(root, id=auxiliary, bindings=bindings))
    return tuple(roots)


def group_computes(rows, ranges, chains, extent, *, deformed=False):
    # All argument kernels, attenuation and output match the static shapes.
    common = static_computes(rows, ranges[0][0], (), extent)
    roles = list(common[:-2])
    for i, ident in enumerate((601, 604)):
        entry = DEFORMED_ENTRY if deformed else "RetainedStaticGroupCS"
        roles.append(ComputeRole(ident, RECEIVER_ROOT, entry, "init", (64, 1, 1),
                                 ((ranges[i][0]+63)//64, 1, 1), (VERTICES, INDICES, TABLE, PRODUCER_IDS[i]),
                                 "group", i))
    for i, stages in enumerate(chains):
        if len(stages) > 29:
            raise ValueError("group image exceeds the closed stage limit")
        image = V6_IMAGES[i]
        for j, stage in enumerate(stages):
            roles.append(ComputeRole(100+40*i+j, V6_IMAGE_ROOTS[i], stage.entry, "init", (64, 1, 1),
                                     ((stage.threads+63)//64, 1, 1), (image+1, image+2, image), "chain", i, j))
    return (*roles, common[-1])
