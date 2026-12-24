"""Typed immutable IA payloads for a versioned grouped raster bank."""

import struct

import nwp_raster_skin as skin

from nw06_indexed_cage import MAX_INDICES, MAX_VERTICES, VERTEX_STRIDE
from nwp_raster import FLOAT4, UINT, INIT, require

VERTEX_NAME, INDEX_NAME = "cage_vertices", "cage_indices"
VERTEX_TYPE, INDEX_TYPE = "raster_cage_vertices_v1", "raster_cage_indices_v1"
VERTEX_SLOT, INDEX_SLOT = 29, 30
TYPES = frozenset((VERTEX_TYPE, INDEX_TYPE, *skin.LIMITS))
MAX_PAYLOAD_BYTES = 8 * 1024 * 1024
VALUE_LIMITS = {**skin.LIMITS, VERTEX_TYPE: MAX_VERTICES * VERTEX_STRIDE, INDEX_TYPE: MAX_INDICES * 4}
SHAPES = {
    25: ("skin_recipe", UINT, skin.RECIPE, 4, skin.LIMITS[skin.RECIPE] // 4),
    26: ("skin_indices", UINT, skin.INDICES, 4, skin.LIMITS[skin.INDICES] // 4),
    VERTEX_SLOT: (VERTEX_NAME, FLOAT4, VERTEX_TYPE, VERTEX_STRIDE, MAX_VERTICES),
    INDEX_SLOT: (INDEX_NAME, UINT, INDEX_TYPE, 4, MAX_INDICES),
}


def descriptor_shape(resource):
    shape = SHAPES.get(resource.binding_slot)
    if shape is None:
        return False
    name, fmt, _, stride, maximum = shape
    size = resource.size_bytes
    return ((resource.name, resource.format, resource.usage, resource.pass_family, resource.kind) ==
            (name, fmt, "srv", INIT, "buffer")
            and (resource.width, resource.height, resource.depth, resource.array_size,
                 resource.mip_levels, resource.binding_space, resource.flags) == (0, 0, 0, 1, 1, 0, 0)
            and stride * 3 <= size <= stride * maximum and size % stride == 0
            and (resource.binding_slot != INDEX_SLOT or size % 12 == 0))


def _magnitude(bits):
    require(bits == 0 or 0x00800000 <= bits & 0x7fffffff < 0x7f800000,
            "cage vertex contains nonfinite, subnormal or negative-zero data")
    return bits & 0x7fffffff


def _validate_vertices(payload):
    # Sum squared binary32 values exactly in units of 2^-298. Zero is canonical.
    lower, upper = ((1 << 20) - 1) << 278, ((1 << 20) + 1) << 278
    for row in struct.iter_unpack("<8I", payload):
        x, y, z, nx, ny, nz, u, v = map(_magnitude, row)
        require(max(x, y, z) <= 0x42800000 and max(u, v) <= 0x42000000,
                "cage vertex position or UV exceeds its bound")
        normal = 0
        for bits in (nx, ny, nz):
            if bits:
                exponent = bits >> 23
                mantissa = (1 << 23) | (bits & 0x7fffff)
                normal += mantissa**2 << (2 * (exponent - 1))
        require(lower <= normal <= upper, "cage normal is outside the unit interval")


def validate_ids(parameters, resources):
    found = {}
    size = 0
    for parameter in parameters:
        if parameter.type not in TYPES:
            continue
        rid = parameter.parameter_id
        resource = resources.get(rid)
        require(rid not in found and resource is not None and descriptor_shape(resource)
                and SHAPES[resource.binding_slot][2] == parameter.type
                and parameter.name == f"nw.buffer.init.{rid}" and parameter.phase == "initialization"
                and parameter.component_count * 4 == len(parameter.value) == resource.size_bytes
                and (parameter.timeline_start_frame, parameter.timeline_end_frame,
                     parameter.timeline_step, parameter.timeline_interpolation) == (0, 0, 0, "none")
                and sum(other.name == parameter.name for other in parameters) == 1,
                "cage payload has foreign, duplicate or invalid storage")
        size += len(parameter.value)
        require(size <= MAX_PAYLOAD_BYTES, "total cage payloads exceed 8 MiB")
        found[rid] = parameter
    return found


def validate_pair(parameters, vertex, index, vertices, indices):
    vs, ix = parameters.get(vertex), parameters.get(index)
    require(vs is not None and ix is not None and vs.type == VERTEX_TYPE and ix.type == INDEX_TYPE
            and len(vs.value) == vertices * VERTEX_STRIDE and len(ix.value) == indices * 4,
            "cage draw does not own its exact typed payload pair")
    _validate_vertices(vs.value)
    for a, b, c in struct.iter_unpack("<3I", ix.value):
        require(a != b and a != c and b != c and max(a, b, c) < vertices,
                "cage triangle repeats a corner or escapes its vertex domain")
