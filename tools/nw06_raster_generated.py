"""Editable generated boxes, repeated affine banks and their draw owners."""

from dataclasses import dataclass
from itertools import product
from math import hypot, prod

from nw06_raster import _material_chain, fail, f32, integer, object_exact, rotation, strict_json, vector
from nw06_raster_affine import phase_hlsl
import nw06_raster_mesh as mesh
from nw06_raster_motion import curve_hlsl, read_curve
from nw06_raster_projection import read_windows

POSITION_SLOTS = (0, 1, 2, 7)
INSTANCE_WORDS = 20
IDENTITY = ((1., 0., 0., 0.), (0., 1., 0., 0.), (0., 0., 1., 0.), (0., 0., 0., 1.))


@dataclass(frozen=True)
class GeneratedBox:
    tessellation: tuple
    mesh_scale: tuple
    mesh_translation: tuple
    iterations: int
    grid: tuple
    levels: tuple
    vertices: tuple
    indices: tuple
    normals: str


def read_box(render, port, source, values):
    bridge = source(render, port, "nw.residency.generate_mesh", "1.0.0")
    subdivide = source(bridge, "mesh", "nw.mesh.subdivide", "2.0.0")
    box = source(subdivide, "mesh", "nw.mesh.box", "2.0.0")
    bv, sv = values[box.node_id], values[subdivide.node_id]
    tess = vector(bv["tessellation"], 3, 1, 16, box.node_id + ".tessellation", True)
    scale = vector(bv["scale"], 3, -2, 2, box.node_id + ".scale")
    if min(map(abs, scale)) < .125:
        fail(box.node_id, "mesh scale magnitude below 1/8")
    shift = vector(bv["translation"], 3, -4, 4, box.node_id + ".translation")
    iterations = integer(sv["iterations"], 0, 3, subdivide.node_id + ".iterations")
    alpha = f32(sv["alpha"], 0, 1, subdivide.node_id + ".alpha")
    normals = sv["normals"]
    if normals not in ("smooth_sine", "zero") or bv["uv_layout"] not in ("position", "cube_faces"):
        fail(subdivide.node_id, "expected an admitted normal calculation and cube UV layout")
    grid, levels = mesh.derive(tess, scale, shift, iterations, alpha, uv_layout=bv["uv_layout"])
    level = levels[-1]
    vertex_ids = {}
    indices = []
    for face, face_uvs in zip(level.faces, level.corner_uvs, strict=True):
        a, b, c, d = (vertex_ids.setdefault((i, *uv), len(vertex_ids))
                      for i, uv in zip(face, face_uvs, strict=True))
        indices.extend((a, b, c, a, c, d))
    return GeneratedBox(tess, scale, shift, iterations, grid, levels, tuple(vertex_ids), tuple(indices), normals)


def read_stage(raw, label):
    object_exact(raw, ("scale", "rotation_turns", "translation"), label)
    return dict(scale=vector(raw["scale"], 3, .125, 64, label + ".scale"),
                rotation_turns=vector(raw["rotation_turns"], 3, -16, 16, label + ".rotation_turns"),
                translation=vector(raw["translation"], 3, -64, 64, label + ".translation"))


def matrix(stage):
    linear = tuple(tuple(a * scale for a in axis)
                   for axis, scale in zip(rotation(stage["rotation_turns"]), stage["scale"], strict=True))
    return (*(row + (0.,) for row in linear), (*stage["translation"], 1.))


def multiply(a, b):
    return tuple(tuple(mesh.dot(row, column) for column in zip(*b, strict=True)) for row in a)


def transform(point, m):
    return tuple(mesh.dot((*point, 1.), column) for column in tuple(zip(*m, strict=True))[:3])


@dataclass(frozen=True)
class RepeatBank:
    powers: tuple

    @property
    def count(self):
        return prod(map(len, self.powers))

    def matrices(self):
        for selected in product(*self.powers):
            value = IDENTITY
            for step in selected:
                value = multiply(step, value)
            yield value


def read_bank(raw, label):
    from nwp_package import MAX_BUFFER_BYTES

    object_exact(raw, ("steps",), label)
    if type(raw["steps"]) is not list or not 1 <= len(raw["steps"]) <= 8:
        fail(label, "expected one to eight nested repeat steps")
    powers = []
    for row in raw["steps"]:
        object_exact(row, ("copies", "stage"), label)
        count = integer(row["copies"], 1, 64, label + ".copies")
        step = matrix(read_stage(row["stage"], label))
        transforms = []
        value = IDENTITY
        for _ in range(count):
            value = multiply(step, value)
            value = tuple(tuple(f32(v, -128, 128, label + ".matrix") for v in axis) for axis in value)
            transforms.append(value)
        powers.append(tuple(transforms))
    bank = RepeatBank(tuple(powers))
    if bank.count * INSTANCE_WORDS * 4 > MAX_BUFFER_BYTES:
        fail(label, "repeated instances exceed the existing package resource limit")
    return bank


@dataclass(frozen=True)
class Translation:
    curve: object
    clock: object
    windows: tuple


@dataclass(frozen=True)
class DrawGroup:
    box: GeneratedBox
    clock: object
    stages: tuple
    motion: object
    translation: Translation
    bank: RepeatBank
    textures: tuple
    passes: tuple


def timeline(track, duration, label, base):
    object_exact(track, ("clock", "windows", "position"), label, ("fraction_bits",))
    clock, windows = read_windows(track["clock"], track["windows"], duration, label)
    if windows[-1].local_end != duration or any(row.local_begin != start for row, start in
            zip(windows, (0, *(row.local_end for row in windows[:-1])), strict=True)):
        fail(label, "motion clock must cover the visible interval without gaps")
    fraction_bits = integer(track["fraction_bits"], 0, 18, label + ".fraction_bits") if "fraction_bits" in track else None
    return Translation(read_curve(track["position"], label + ".position", fraction_bits=fraction_bits, base=list(base)),
                       clock, windows)


def read_draw_group(render, port, source, values, duration, box, textures, materials, banks):
    bridge = source(render, port, "nw.residency.generate_instances", "1.0.0")
    node = source(bridge, "scene", "nw.scene.affine", "5.0.0")
    raw = strict_json(values[node.node_id]["transforms"], node.node_id)
    object_exact(raw, ("stages", "translation_track"), node.node_id)
    if type(raw["stages"]) is not list or not 1 <= len(raw["stages"]) <= 3:
        fail(node.node_id, "expected one to three outer transform stages")
    stages = tuple(read_stage(stage, node.node_id) for stage in raw["stages"])
    motion = timeline(raw["translation_track"], duration, node.node_id, stages[-1]["translation"])
    stages[-1]["translation"] = (0., 0., 0.)
    edge = node.inputs.get("bank")
    if edge is None:
        bank = banks.setdefault(None, RepeatBank(()))
    else:
        if edge[0] not in banks:
            owner = source(node, "bank", "nw.scene.repeated_affine", "2.0.0")
            banks[owner.node_id] = read_bank(strict_json(values[owner.node_id]["recipe"], owner.node_id), owner.node_id)
        elif edge[1] != "out":
            fail(node.node_id, "shared instance bank must connect its declared output")
        bank = banks[edge[0]]
    return DrawGroup(box, None, stages, None, motion, bank, tuple(textures), tuple(materials))


def read_groups(render, source, values, duration):
    carrier = read_box(render, "mesh", source, values)
    room = read_box(render, "mesh_aux", source, values)
    carrier_textures, carrier_passes = _material_chain(render, "material", source, values, duration, True)
    room_textures, room_passes = _material_chain(render, "material_aux", source, values, duration, True)
    banks = {}
    first = read_draw_group(render, "scene", source, values, duration, carrier, carrier_textures, carrier_passes, banks)
    second = read_draw_group(render, "scene_extra", source, values, duration, carrier, carrier_textures, carrier_passes, banks)
    wall = read_draw_group(render, "scene_aux", source, values, duration, room, room_textures, room_passes, banks)
    if first.bank is not second.bank or first.bank.count < 2 or wall.bank.count != 1:
        fail(render.node_id, "generated draw groups require two owners of one repeat bank and a single-room bank")
    return first, second, wall


def admit_groups(groups, camera, lights):
    margin = 1 + 2**-16
    point_guard = .125
    eye = camera["look_at"].position.bounds
    for group in groups:
        geometry = group.box.levels[-1].positions
        corners = tuple(product(*((min(row[i] for row in geometry), max(row[i] for row in geometry))
                                  for i in range(3))))
        bounds = group.translation.curve.bounds
        stages = tuple(map(matrix, group.stages))
        lit = any(any(material["ambient"]) or any(material["diffuse"]) or
                  (material["specular_mode"] == "camera_local" and any(material["specular"]))
                  for material in group.passes)
        points = tuple(light["position"] for kind, light in lights if lit and kind == "point" and light["amplitude"])
        timeline = tuple(group.translation.curve.subsegment_bounds()) if points else ()
        for instance in group.bank.matrices():
            current = tuple(transform(p, instance) for p in corners)
            if max(abs(x) for p in current for x in p) * margin > 128:
                fail("instances", "repeated position exceeds the finite raster domain")
            for stage in stages:
                current = tuple(transform(p, stage) for p in current)
                if max(abs(x) for p in current for x in p) * margin > 128:
                    fail("instances", "intermediate position exceeds the finite raster domain")
            fixed = tuple((min(p[i] for p in current), max(p[i] for p in current)) for i in range(3))
            world = tuple((lo + dx, hi + dy) for (lo, hi), (dx, dy) in zip(fixed, bounds, strict=True))
            if max(abs(x) for axis in world for x in axis) * margin > 128:
                fail("instances", "animated position exceeds the finite raster domain")
            view = hypot(*(max(abs(lo - hi_eye), abs(hi - lo_eye))
                           for (lo, hi), (lo_eye, hi_eye) in zip(world, eye, strict=True))) * margin
            if view > 128:
                fail("camera", "animated view position exceeds the finite raster domain")
            for material in group.passes:
                if material["coordinates"] == "camera_position" and (
                    view * max(map(abs, material["uv_scale"])) * margin + hypot(*material["uv_translation"]) > 1024
                ):
                    fail("UV", "animated position projection exceeds 1024")
            candidates = tuple(point for point in points if _box_distance(world, point) < point_guard)
            if candidates:
                composite = instance
                for stage in stages:
                    composite = multiply(composite, stage)
                for position in geometry:
                    p = transform(position, composite)
                    for light in candidates:
                        target = tuple(a-b for a, b in zip(light, p, strict=True))
                        if any(_box_distance(box, target) < point_guard for box in timeline):
                            fail("light", "cannot prove animated vertices clear the packed point-light guard")


def _box_distance(bounds, point):
    return hypot(*(max(0., lo-value, value-hi) for (lo, hi), value in zip(bounds, point, strict=True)))


def translation_hlsl(track):
    return phase_hlsl(track.clock, track.windows, "OffsetPhaseQ16") + curve_hlsl(track.curve, "GroupOffset")


@dataclass(frozen=True)
class Draw:
    group: int
    mesh: int
    texture: int
    bank: int
    material: dict


def draw_layout(groups):
    models = (groups[0].box, groups[2].box)
    banks = (groups[0].bank, groups[2].bank)
    carrier = groups[0].textures
    textures = (*carrier, *groups[2].textures)
    rows = []
    for owner, group in enumerate(groups):
        prototype = int(owner == 2)
        first_texture = len(carrier) if prototype else 0
        rows.extend(Draw(owner, prototype, first_texture + index, prototype, material)
                    for index, material in enumerate(group.passes))
    return models, banks, textures, tuple(rows)


def instance_hlsl(bank, slot):
    from nw06_raster_shaders import _HEADER, _THREAD, array, v

    tables, operations = [], []
    for i, matrices in enumerate(bank.powers):
        tables.append(array("float4x4", f"Power{i}", ("float4x4(" + ",".join(map(v, m)) + ")" for m in matrices)))
    remainder = prod(map(len, bank.powers))
    for i, matrices in enumerate(bank.powers):
        remainder //= len(matrices)
        operations.append(f"    model=mul(Power{i}[(i/{remainder}u)%{len(matrices)}u],model);")
    identity = "float4x4(" + ",".join(map(v, IDENTITY)) + ")"
    return _HEADER + f"RWBuffer<uint> Instances : register(u{slot});\n" + "".join(tables) + _THREAD + f"""
void RasterInstanceBankCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;if(i>={bank.count}u)return;
    precise float4x4 model={identity};
{chr(10).join(operations)}
    [unroll]for(uint r=0u;r<4u;++r){{
        uint4 row=asuint(model[r]);
        uint at=i*20u+r*4u;
        Instances[at]=row.x;Instances[at+1u]=row.y;Instances[at+2u]=row.z;Instances[at+3u]=row.w;
    }}
    [unroll]for(uint r=16u;r<20u;++r)Instances[i*20u+r]=0u;
}}
"""


def arguments_hlsl(group, draw):
    from nw06_raster_shaders import _HEADER, _THREAD

    first = 4 + 16 * draw
    return _HEADER + f"""
Buffer<uint> Parts : register(t8);
RWBuffer<uint> Args : register(u{17+group});
""" + _THREAD + f"""
void RasterArgumentsCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;
    if(i<5u)Args[i]=i==0u?Parts[{first+5}u]:i==1u?Parts[{first+10}u]:
        i==2u?Parts[{first+4}u]:i==3u?Parts[{first+6}u]:Parts[{first+9}u];
}}
"""
