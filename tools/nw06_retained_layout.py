"""Finite retained-lit v1 ABI shared by the compiler and package readers.

Identifiers here are a canonical *local* allocation, not an ownership proof.
Readers derive ownership from RDL1 references, roots and the complete schedule;
linked films relocate those references. This module has no graph dependencies.
"""
from dataclasses import dataclass
import struct

INIT = "compute.nw06.retained_init"
SURFACE = "graphics.nw06.retained_surface"
OUTPUT = "compute.nw06.retained_output"
FAMILIES = frozenset((INIT, SURFACE, OUTPUT))
TABLE_TYPE = "retained_draws_v1"
DRAW_MAGIC = 0x314C4452
DRAW_VERSION = 1
DRAW_WORDS = 32
MAX_IMAGES = 2
MAX_DRAWS = 80
MAX_PRODUCER_TRIANGLES = 4096
MAX_FRAGMENTS = 1024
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


def draw_rows(producers, fragment_count):
    """Build literal RDL1 rows from (material ranges, palette) per producer."""
    if not 1 <= len(producers) <= MAX_IMAGES or not 1 <= fragment_count <= MAX_FRAGMENTS:
        raise ValueError("retained source count outside finite bank")
    rows = []
    def append(phase, role, order, image_index, vb, ib, first, count, vfirst, vcount,
               pose, root, color, depth, state, material=0, image=0, light=0, face=UINT_MAX):
        draw = len(rows)
        rows.append((draw, phase, role, order, image_index, ARGUMENT_BASE+draw,
                     vb, ib, first, count, vfirst, vcount, pose, 0, 1,
                     DRAW_SHADER_BASE+2*draw, DRAW_SHADER_BASE+2*draw+1, root,
                     color, depth, state, material, image, light, face,
                     CLOCK if phase else 0, TABLE, 0, 0, 0, 0, 0))
    for image_index, (ranges, palette) in enumerate(producers):
        if not 1 <= len(ranges) <= 32 or len(ranges) != len(palette):
            raise ValueError("retained producer material range count")
        vb, ib, color, depth, _, _ = producer_resources(image_index)
        root = producer_roots(image_index)[1]
        for order, (span, material) in enumerate(zip(ranges, palette, strict=True)):
            if span["material"] != material["id"]:
                raise ValueError("retained material range order differs")
            append(0, PRODUCER_ROLE, order, image_index, vb, ib, span["first_index"], span["index_count"],
                   span["first_vertex"], span["vertex_count"], 0, root, color, depth,
                   MATERIAL_STATES[material["state"]], material["id"])
    nindex, nvertex = 36*fragment_count, 24*fragment_count
    for light in range(2):
        for face in range(6):
            append(1, SHADOW_ROLE, 6*light+face, UINT_MAX, VERTICES, INDICES, 0, nindex, 0, nvertex,
                   POSES, SHADOW_ROOT, SHADOW_COLOR, SHADOW_DEPTHS[6*light+face], SHADOW, light=light+1, face=face)
    append(1, AMBIENT_ROLE, 0, UINT_MAX, VERTICES, INDICES, 0, nindex, 0, nvertex,
           POSES, AMBIENT_ROOT, COLOR, DEPTH, AMBIENT)
    for light, root in enumerate((LIGHT0_ROOT, LIGHT1_ROOT)):
        append(1, LIGHT_ROLE, light, UINT_MAX, VERTICES, INDICES, 0, nindex, 0, nvertex,
               POSES, root, COLOR, DEPTH, LIGHT, light=light+1)
    append(1, POST_ROLE, 0, UINT_MAX, VERTICES, INDICES, 0, nindex, 0, nvertex,
           POSES, POST_ROOT, COLOR, DEPTH, POST, image=producer_resources(0)[4])
    return tuple(rows)


def draw_blob(rows, table_id=TABLE):
    if not 17 <= len(rows) <= MAX_DRAWS or any(len(row) != DRAW_WORDS for row in rows):
        raise ValueError("retained draw table size")
    return struct.pack("<4I", DRAW_MAGIC, DRAW_VERSION, len(rows), table_id) + b"".join(struct.pack("<32I", *row) for row in rows)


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
