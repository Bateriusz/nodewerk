"""Closed ownership for the retained RGB and rigid-fragment wire program."""
from dataclasses import astuple, dataclass
import struct
from types import SimpleNamespace

from nwp_raster import (
    D32, FLOAT4, RGBA8, UINT, NEW_PIPELINE, RasterOwnership, _args, _exact,
    _root, _shader, _unique, require,
)

import nw06_retained_layout as abi
import nwp_retained_geometry_recipe as geometry
import nwp_retained_spatial as spatial
import nwp_retained_v12 as v12

INIT, SURFACE, OUTPUT, FAMILIES = abi.INIT, abi.SURFACE, abi.OUTPUT, abi.ALL_FAMILIES
TYPE = abi.TABLE_TYPE
TYPES = abi.TABLE_TYPES
RECIPE_TYPE = geometry.wire.TYPE
RECIPE_TYPES = geometry.wire.TYPES
V12_RECIPE_LIMITS = v12.recipe_limits()
V12_RECIPE_TYPES = frozenset(V12_RECIPE_LIMITS)
ALL_RECIPE_TYPES = RECIPE_TYPES | V12_RECIPE_TYPES
PROTOTYPE_TYPE = "retained_prototype_v1"
SHELL_IMAGE_TYPES = frozenset(('retained_subdivided_shell_v1','retained_ordered_dots_v1'))
PREFIX = "nw.buffer.init."
HEADER = struct.Struct("<4I")
ROW = struct.Struct(f"<{abi.DRAW_WORDS}I")
INIT_GRAPHICS = {
    "init.set_render_targets": ("resource_ref", "resource_ref"),
    "init.set_viewport_scissor": ("u32",) * 4,
    "init.set_indexed_mesh": ("resource_ref", "resource_ref"),
    "init.set_graphics_root_signature": ("root_signature_ref",),
    "init.set_graphics_descriptor_table": ("u32", "string", "resource_ref"),
    "init.set_graphics_pipeline": ("shader_ref",),
    "init.execute_indirect": ("resource_ref", "u32"),
}


@dataclass(frozen=True)
class Draw:
    draw: int
    phase: int
    role: int
    order: int
    image: int
    arguments: int
    vertex: int
    index: int
    first_index: int
    index_count: int
    first_vertex: int
    vertex_count: int
    pose: int
    first_instance: int
    instance_count: int
    vs: int
    ps: int
    root: int
    color: int
    depth: int
    state: int
    material: int
    retained: int
    light: int
    face: int
    clock: int
    table: int
    reserved: tuple


def decode(payload):
    require(len(payload) >= HEADER.size, "truncated retained draw table")
    magic, version, count, table = HEADER.unpack_from(payload)
    header_size = 128 if version == 7 else 64 if version in (4,6) else 32 if version in (3,5) else HEADER.size
    if version == 12:
        shape = v12.read_header(payload)
        count, header_size = shape.header[4], 4*shape.header[23]
    elif version in (8, 9, 10, 11):
        import nwp_retained_v8
        shape = nwp_retained_v8.read_header(payload, version)
        count, header_size = shape.header[4], 4*shape.header[23]
    elif version == 7:
        import nwp_retained_v7
        nwp_retained_v7.read_header(payload)
    elif version == 4:
        import nwp_retained_v4
        nwp_retained_v4.read_header(payload)
    elif version == 6:
        require(magic == abi.V6_DRAW_MAGIC and table and count in (8,20,32) and
                len(payload) == 64+count*ROW.size, "invalid RDL6 header or size")
        header = struct.unpack_from("<16I", payload)
        require(header[4] == 2 and header[11] <= 3 and count == 8+12*header[11].bit_count()
                and not any(header[12:]), "invalid RDL6 group or caster inventory")
        for width, height, branches in (header[5:8], header[8:11]):
            require(2 <= width <= 1024 and 2 <= height <= 1024 and not width & (width-1) and
                    not height & (height-1) and branches in (1,2) and width*height*branches <= 1024**2,
                    "invalid RDL6 image dimensions or work planes")
    elif version in (3,5):
        expected_magic = abi.V5_DRAW_MAGIC if version == 5 else abi.V3_DRAW_MAGIC
        require(magic == expected_magic and count == 16 and len(payload) == 2080 and table,
                f"invalid RDL{version} draw table header or size")
        width, height, branches, reserved = struct.unpack_from("<4I", payload, HEADER.size)
        require(2 <= width <= 1024 and 2 <= height <= 1024 and not width & (width-1) and
                not height & (height-1) and branches in (1,2) and width*height*branches <= 1024**2
                and reserved == 0, f"invalid RDL{version} image dimensions or work planes")
    else:
        require((magic,version) in ((abi.DRAW_MAGIC,1),(abi.V2_DRAW_MAGIC,2)) and 17 <= count <= abi.MAX_DRAWS and table
                and len(payload) == HEADER.size + ROW.size * count, "invalid retained draw table header or size")
    rows = []
    for i in range(count):
        words = ROW.unpack_from(payload, header_size + i * ROW.size)
        rows.append(Draw(*words[:27], words[27:]))
    return table, tuple(rows)


def table_version(payload):
    decode(payload)
    return HEADER.unpack_from(payload)[1]


def relocate(payload, resource_ids, root_ids, shader_ids):
    """Map every resource, shader and root field, including the owning table."""
    table, rows = decode(payload)
    rid = resource_ids[table]
    magic,version,_,_=HEADER.unpack_from(payload)
    if version == 12:
        return v12.relocate(payload, resource_ids, root_ids, shader_ids)
    if version in (8, 9, 10, 11):
        import nwp_retained_v8
        return nwp_retained_v8.relocate(payload, resource_ids, root_ids, shader_ids, version)
    result = bytearray(HEADER.pack(magic, version, len(rows), rid))
    if version in (3,4,5,6,7):
        result.extend(payload[16:128 if version == 7 else 64 if version in (4,6) else 32])
    for row in rows:
        words = list(astuple(row)[:27])
        for field in abi.RESOURCE_WORDS:
            if words[field]:
                words[field] = resource_ids[words[field]]
        for field in abi.SHADER_WORDS:
            words[field] = shader_ids[words[field]]
        words[abi.ROOT] = root_ids[words[abi.ROOT]]
        result.extend(ROW.pack(*words, *row.reserved))
    return rid, bytes(result)


def present(package):
    return (any(p.type in TYPES or p.type in (*ALL_RECIPE_TYPES, PROTOTYPE_TYPE, *SHELL_IMAGE_TYPES, spatial.TYPE) for p in package.parameters)
            or any(r.pass_family in FAMILIES for r in package.resources)
            or any(r.family in FAMILIES for r in (*package.root_signatures, *package.shaders))
            or any(i.opcode in INIT_GRAPHICS for i in package.initialization))


def descriptor_shape(r):
    if r.pass_family in abi.V12_FAMILIES:
        return v12.descriptor_shape(r)
    if r.pass_family in abi.V8_FAMILIES | abi.V9_FAMILIES | abi.V10_FAMILIES:
        import nwp_retained_v8
        return nwp_retained_v8.descriptor_shape(r)
    if r.pass_family in abi.V7_FAMILIES:
        import nwp_retained_v7
        return nwp_retained_v7.descriptor_shape(r)
    if r.pass_family == abi.V2_INIT and r.binding_slot == geometry.wire.SLOT:
        return geometry.descriptor_shape(r)
    if r.pass_family in abi.V6_FAMILIES:
        import nwp_retained_v3
        return nwp_retained_v3.descriptor_shape(r, version=6)
    if r.pass_family in abi.V5_FAMILIES:
        import nwp_retained_v3
        return nwp_retained_v3.descriptor_shape(r, version=5)
    if r.pass_family in abi.V4_FAMILIES:
        import nwp_retained_v4
        return nwp_retained_v4.descriptor_shape(r)
    if r.pass_family in abi.V3_FAMILIES:
        import nwp_retained_v3
        return nwp_retained_v3.descriptor_shape(r)
    if r.binding_space or r.flags or r.array_size != 1 or r.mip_levels != 1:
        return False
    slot = r.binding_slot
    v2=r.pass_family in abi.V2_FAMILIES
    maximum_fragments=abi.MAX_V2_FRAGMENTS if v2 else abi.MAX_FRAGMENTS
    maximum_triangles=abi.MAX_V2_PRODUCER_TRIANGLES if v2 else abi.MAX_PRODUCER_TRIANGLES
    if r.pass_family in (INIT,abi.V2_INIT):
        if r.kind != "buffer" or r.width or r.height or r.depth or not 0 <= slot < len(abi.BUFFER_ROLES):
            return False
        if (r.name, r.usage, r.format) != abi.BUFFER_ROLES[slot]:
            return False
        size = r.size_bytes
        sizes = {
            1: (32**3 * 4, 32**3 * 4), 2: (24 * 32, 24 * 32 * maximum_fragments),
            3: (36 * 4, 36 * 4 * maximum_fragments), 4: (32, 32 * maximum_fragments),
            5: (64, 64 * maximum_fragments), 6: (3 * 32, 3 * 32 * maximum_triangles),
            7: (3 * 4, 3 * 4 * maximum_triangles), 8: (4 * abi.IMAGE_TEXELS, 4 * abi.IMAGE_TEXELS),
            9: (8 * abi.IMAGE_TEXELS, 8 * abi.IMAGE_TEXELS), 10: (20, 20),
        }
        if slot == 0:
            return HEADER.size + 17 * ROW.size <= size <= HEADER.size + abi.MAX_DRAWS * ROW.size and (size - HEADER.size) % ROW.size == 0
        unit, maximum = sizes[slot]
        return unit <= size <= maximum and size % unit == 0
    if r.pass_family not in (SURFACE,abi.V2_SURFACE) or r.kind != "texture2d" or r.depth or not 0 <= slot < len(abi.TARGET_ROLES):
        return False
    if (r.name, r.usage, r.format) != abi.TARGET_ROLES[slot] or r.size_bytes != 4 * r.width * r.height:
        return False
    return (2 <= r.width <= 8192 and 2 <= r.height <= 8192) if slot in (2, 3) else (r.width, r.height) == (512, 512)


def resource_spec(counts, fragments, rows, extent, version=1):
    """Role slot and exact allocation dimensions indexed by an abstract ID."""
    result = {
        abi.TABLE: (INIT, 0, HEADER.size + len(rows) * ROW.size),
        abi.ATTENUATION: (INIT, 1, 32**3 * 4),
        abi.VERTICES: (INIT, 2, fragments * 24 * 32),
        abi.INDICES: (INIT, 3, fragments * 36 * 4),
        abi.ATTRIBUTES: (INIT, 4, fragments * 32),
        abi.POSES: (INIT, 5, fragments * 64),
        abi.COLOR: (SURFACE, 2, 4 * extent[0] * extent[1]),
        abi.DEPTH: (SURFACE, 3, 4 * extent[0] * extent[1]),
        abi.SHADOW_COLOR: (SURFACE, 4, 4 * 512**2),
    }
    result.update((rid, (SURFACE, 5, 4 * 512**2)) for rid in abi.SHADOW_DEPTHS)
    result.update((row[abi.ARGUMENT], (INIT, 10, 20)) for row in rows)
    for i, count in enumerate(counts):
        slots = ((INIT, 6, count * 32), (INIT, 7, count * 4), (SURFACE, 0, 4 * 512**2),
                 (SURFACE, 1, 4 * 512**2), (INIT, 8, 4 * abi.IMAGE_TEXELS), (INIT, 9, 8 * abi.IMAGE_TEXELS))
        result.update(zip(abi.producer_resources(i), slots, strict=True))
    return {rid:(family+".v2" if version==2 else family,slot,size) for rid,(family,slot,size) in result.items()}


def _reference(kind, value):
    return (kind + "_ref", value)


class Program:
    """Validate emitted commands while learning an injective per-bank ID map."""

    def __init__(self, resources, roots, shaders, version=1):
        self.resources, self.roots, self.shaders = resources, roots, shaders
        self.version=version
        self.init_family,self.surface_family,self.output_family = (
            (abi.V12_INIT,abi.V12_SURFACE,abi.V12_OUTPUT) if version == 12 else
            (abi.V10_INIT,abi.V10_SURFACE,abi.V10_OUTPUT) if version == 10 else
            (abi.V9_INIT,abi.V9_SURFACE,abi.V9_OUTPUT) if version == 9 else
            (abi.V8_INIT,abi.V8_SURFACE,abi.V8_OUTPUT) if version == 8 else
            (abi.V7_INIT,abi.V7_SURFACE,abi.V7_OUTPUT) if version == 7 else
            (abi.V6_INIT,abi.V6_SURFACE,abi.V6_OUTPUT) if version == 6 else
            (abi.V5_INIT,abi.V5_SURFACE,abi.V5_OUTPUT) if version == 5 else
            (abi.V4_INIT,abi.V4_SURFACE,abi.V4_OUTPUT) if version == 4 else
            (abi.V3_INIT,abi.V3_SURFACE,abi.V3_OUTPUT) if version == 3 else
            (abi.V2_INIT,abi.V2_SURFACE,abi.V2_OUTPUT) if version == 2 else (INIT,SURFACE,OUTPUT))
        self.ids = {"resource_ref": {1: 1, 2: 2}, "shader_ref": {}, "root_signature_ref": {}}
        self.bindings = set()
        self.rootspec = {}
        self.shell_geometries = frozenset()

    def bind(self, kind, expected, actual):
        if kind in self.ids and expected:
            ids = self.ids[kind]
            if expected not in ids:
                require(actual > 0 and actual not in ids.values(), "retained ID reused for another bank role")
                ids[expected] = actual
            require(ids[expected] == actual, "retained binding does not refer to the declared bank role")
        else:
            require(expected == actual, "retained operation has stale role operands")

    def cursor(self, ops, at, end):
        return Cursor(self, ops, at, end)

    def bind_table(self, actual_rows):
        if self.version==2:
            return self.bind_table_v2(actual_rows)
        producer_rows = actual_rows[:-16]
        fragment_count, remainder = divmod(actual_rows[-1].vertex_count, 24)
        require(fragment_count and not remainder and fragment_count <= abi.MAX_FRAGMENTS, "retained receiver vertex capacity")
        counts, producers = [], []
        states = {ident: name for name, ident in abi.MATERIAL_STATES.items()}
        pos = 0
        for i in range(abi.MAX_IMAGES):
            if pos == len(producer_rows):
                break
            ranges, palette, materials = [], [], set()
            count = 0
            while pos < len(producer_rows) and producer_rows[pos].image == i:
                row = producer_rows[pos]
                require(row.first_index == row.first_vertex == count and row.index_count == row.vertex_count and
                        row.index_count and row.index_count % 3 == 0, "retained producer ranges do not partition its expanded mesh")
                require(row.material <= 65535 and row.material not in materials and row.state in states,
                        "retained material role or state is undeclared or repeated")
                materials.add(row.material)
                ranges.append(dict(material=row.material, first_index=row.first_index, index_count=row.index_count,
                                   first_vertex=row.first_vertex, vertex_count=row.vertex_count))
                palette.append(dict(id=row.material, state=states[row.state]))
                count += row.index_count
                pos += 1
            require(1 <= len(ranges) <= 32 and count <= 3 * abi.MAX_PRODUCER_TRIANGLES, "retained producer range count")
            producers.append((ranges, palette))
            counts.append(count)
        require(pos == len(producer_rows), "unexpected retained producer ordering")
        rows = abi.draw_rows(producers, fragment_count)
        for expected, actual in zip(rows, actual_rows, strict=True):
            flat = astuple(actual)[:27] + actual.reserved
            for i, (a, b) in enumerate(zip(expected, flat, strict=True)):
                kind = ("resource_ref" if i in abi.RESOURCE_WORDS else "shader_ref" if i in abi.SHADER_WORDS
                        else "root_signature_ref" if i in abi.ROOT_WORDS else "u32")
                self.bind(kind, a, b)
        return rows, counts, fragment_count

    def bind_table_v2(self, actual_rows):
        """Derive finite partitions first; then bind every typed row field."""
        start=next((i for i,row in enumerate(actual_rows) if row.phase!=0),len(actual_rows))
        producer_rows=actual_rows[:start]
        counts=[];producers=[];pos=0
        states={ident:name for name,ident in abi.MATERIAL_STATES.items()}
        for image in range(abi.MAX_IMAGES):
            if pos==len(producer_rows):break
            ranges=[];palette={};vertices=0;darken=False
            while pos<len(producer_rows) and producer_rows[pos].image==image:
                row=producer_rows[pos]
                require(row.first_index==row.first_vertex==vertices and row.index_count==row.vertex_count and
                        row.index_count>0 and row.index_count%3==0,"retained v2 producer ranges do not partition its mesh")
                require(row.material<=65535 and row.state in states and
                        (row.material not in palette or palette[row.material]["state"]==states[row.state]),
                        "retained v2 material role or state differs between source ranges")
                darken=darken or row.state==abi.DARKEN
                require(not darken or row.state==abi.DARKEN,"retained v2 darkening ranges are not terminal")
                palette[row.material]=dict(id=row.material,state=states[row.state])
                ranges.append(dict(material=row.material,first_index=row.first_index,index_count=row.index_count,
                                   first_vertex=row.first_vertex,vertex_count=row.vertex_count))
                vertices+=row.index_count;pos+=1
            require(ranges and len(palette)<=32 and vertices<=3*abi.MAX_V2_PRODUCER_TRIANGLES,
                    "retained v2 producer capacity")
            counts.append(vertices)
            producers.append(SimpleNamespace(ranges=ranges,palette=tuple(palette.values())))
        count=len(producers)
        require(pos==len(producer_rows) and 1<=count<=2 and len(actual_rows)==start+12+4*count and
                sum(counts)<=3*abi.MAX_V2_PRODUCER_TRIANGLES,"retained v2 aggregate producer/frame capacity")
        receivers=[];fragments=0;materials=set()
        for index in range(count):
            row=actual_rows[start+12+index]
            size,remainder=divmod(row.vertex_count,24)
            require(size>0 and not remainder and size<=abi.MAX_V2_FRAGMENTS-fragments and
                    row.first_vertex==24*fragments and row.first_index==36*fragments and row.index_count==36*size and
                    row.material<=65535 and row.material not in materials,"retained v2 receiver ranges or material ownership")
            receivers.append(SimpleNamespace(faces=range(size),material=row.material))
            materials.add(row.material);fragments+=size
        rows=abi.draw_plan_v2(producers,receivers,0).rows
        for expected,actual in zip(rows,actual_rows,strict=True):
            flat=astuple(actual)[:27]+actual.reserved
            for index,(requested,supplied) in enumerate(zip(expected,flat,strict=True)):
                kind=("resource_ref" if index in abi.RESOURCE_WORDS else "shader_ref" if index in abi.SHADER_WORDS
                      else "root_signature_ref" if index in abi.ROOT_WORDS else "u32")
                self.bind(kind,requested,supplied)
        return rows,counts,fragments

    def check_root(self, local):
        role = self.rootspec[local]
        actual = self.ids["root_signature_ref"][local]
        if self.version in (8, 9, 10):
            import nwp_retained_v8
            nwp_retained_v8.check_root(self.roots[actual], role)
        else:
            _root(self.roots[actual], role.family, tuple((name, access, slot) for name, access, slot, _ in role.bindings))
        return role, actual

    def graphics_shader(self, row, stage):
        role = row[abi.ROLE]
        vs = ("RetainedProducerVS" if role == abi.PRODUCER_ROLE else "RetainedShadowVS" if role == abi.SHADOW_ROLE else "RetainedCameraVS")
        ps = ("RetainedProducerPS", "RetainedShadowPS", "RetainedAmbientPS", "RetainedLightPS", "RetainedPostPS",
              "RetainedOpaquePS", "RetainedAdditivePS")[role]
        if self.version == 4 and role == abi.PRODUCER_ROLE and row[abi.STATE] == abi.SAMPLED_MULTIPLY2:
            ps = "RetainedSampledProducerPS"
        if self.version in (8, 9, 10):
            require(1 <= role <= 4, f"RDL{self.version} graphics role")
            prefix = f"RetainedV{self.version}"
            vs = prefix+("ShadowVS" if role == abi.SHADOW_ROLE else "CameraVS")
            if self.version==10 and row[27] in self.shell_geometries:
                require(role in (abi.AMBIENT_ROLE,abi.POST_ROLE),'RDL10 shell has no shadow/light role')
                vs=prefix+'ShellCameraVS'
            ps = ("", "RetainedShadowPS", prefix+"BasePS", prefix+"LightPS", prefix+"PostPS")[role]
        root = self.ids["root_signature_ref"][row[abi.ROOT]]
        sid = self.ids["shader_ref"][row[abi.VS if stage == "vs" else abi.PS]]
        _shader(self.shaders[sid], self.surface_family, root, vs if stage == "vs" else ps, f"{stage}_6_0", (1, 1, 1))


class Cursor:
    def __init__(self, program, ops, at, end):
        self.program, self.ops, self.pos, self.end = program, ops, at, end

    def take(self, op, *expected):
        require(self.pos < self.end, "truncated retained instruction stream")
        actual = _args(self.ops[self.pos], op, (kind for kind, _ in expected))
        self.pos += 1
        for (kind, requested), supplied in zip(expected, actual, strict=True):
            self.program.bind(kind, requested, supplied)

    def set_root(self, phase, local, resources=None, *, graphics=False):
        mode = "graphics_" if graphics else ""
        self.take(f"{phase}.set_{mode}root_signature", _reference("root_signature", local))
        role, actual = self.program.check_root(local)
        if resources is None:
            resources = tuple(b[3] for b in role.bindings)
        for offset, (binding, rid) in enumerate(zip(role.bindings, resources, strict=True)):
            if binding[1] == "cbv":
                self.take(f"{phase}.set_{mode}root_constants", ("u32", offset), _reference("resource", rid), ("u32", 1))
            else:
                self.take(f"{phase}.set_{mode}descriptor_table", ("u32", offset), ("string", "cbv_srv_uav"),
                          _reference("resource", rid))
            self.program.bindings.add((actual, offset, self.program.ids["resource_ref"][rid]))

    def dispatch(self, role, *, barrier=None):
        self.set_root(role.phase, role.root, role.resources)
        if barrier is not None:
            self.barrier(*barrier)
        self.take(f"{role.phase}.dispatch", *(("u32", n) for n in role.dispatch), _reference("shader", role.id))
        family = self.program.init_family if role.phase == "init" else self.program.output_family
        root = self.program.ids["root_signature_ref"][role.root]
        shader = self.program.shaders[self.program.ids["shader_ref"][role.id]]
        _shader(shader, family, root, role.entry, "cs_6_0", role.group)

    def barrier(self, state, resource):
        self.take("frame.barrier", ("u32", state), _reference("resource", resource))

    def targets(self, phase, row, viewport=None):
        self.take(f"{phase}.set_render_targets", _reference("resource", row[abi.TARGET_COLOR]), _reference("resource", row[abi.TARGET_DEPTH]))
        if viewport is None:
            viewport = _args(self.ops[self.pos], f"{phase}.set_viewport_scissor", ("u32",) * 4)
            rid = self.program.ids["resource_ref"][row[abi.TARGET_COLOR]]
            cw, ch = self.program.resources[rid].width, self.program.resources[rid].height
            x, y, w, h = viewport
            require(0 < w <= cw and 0 < h <= ch and (w == cw or h == ch) and
                    (x, y) == ((cw - w) // 2, (ch - h) // 2), "retained camera viewport is outside centered aperture")
        self.take(f"{phase}.set_viewport_scissor", *(("u32", n) for n in viewport))
        self.take(f"{phase}.set_indexed_mesh", _reference("resource", row[abi.VERTEX]), _reference("resource", row[abi.INDEX]))

    def draw(self, phase, row):
        self.take(f"{phase}.set_graphics_pipeline", _reference("shader", row[abi.VS]))
        self.take(f"{phase}.execute_indirect", _reference("resource", row[abi.ARGUMENT]), ("u32", 1))
        self.program.graphics_shader(row, "vs")
        self.program.graphics_shader(row, "ps")


@dataclass(frozen=True)
class RetainedBank:
    table: int
    rows: tuple
    resources: frozenset
    roots: frozenset
    shaders: frozenset
    body: tuple
    width: int
    height: int
    version: int = 1


def _creation_records(package):
    groups = {"resource_ref": {}, "root_signature_ref": {}, "shader_ref": {}}
    for i, op in enumerate(package.initialization):
        if op.opcode in ("init.create_resource", "init.create_root_signature", "init.create_pipeline", NEW_PIPELINE, "init.create_graphics_pipeline"):
            for k, arg in enumerate(op.operands):
                is_created = k == 0 or (k == 1 and op.opcode in (NEW_PIPELINE, "init.create_graphics_pipeline"))
                if is_created and arg.type in groups:
                    records = groups[arg.type]
                    require(arg.value not in records, "non-unique retained or legacy creation")
                    records[arg.value] = i
    return groups


def _check_creation(program, package, created, rows, begin):
    init = package.initialization
    graphics = {row[abi.VS]: row for row in rows}
    graphics_pixels = {row[abi.PS] for row in rows}
    graphics_ids = program.ids["shader_ref"]
    root_ids = program.ids["root_signature_ref"]
    resources = program.ids["resource_ref"]
    for kind, mapped in program.ids.items():
        require(all(rid in created[kind] and created[kind][rid] < begin for rid in mapped.values()),
                "retained role is used before creation")
    for local, rid in graphics_ids.items():
        if local in graphics_pixels:
            continue
        op = init[created["shader_ref"][rid]]
        if local in graphics:
            row = graphics[local]
            ps, root = graphics_ids[row[abi.PS]], root_ids[row[abi.ROOT]]
            _exact(op, NEW_PIPELINE, _reference("shader", rid), _reference("shader", ps),
                   _reference("root_signature", root), _reference("resource", resources[row[abi.TARGET_COLOR]]),
                   _reference("resource", resources[row[abi.TARGET_DEPTH]]), ("u32", row[abi.STATE]))
            require(created["shader_ref"][ps] == created["shader_ref"][rid], "retained VS/PS pipeline pair does not match")
            require(all(created["resource_ref"][resources[row[k]]] < created["shader_ref"][rid]
                        for k in (abi.TARGET_COLOR, abi.TARGET_DEPTH)), "retained graphics pipeline precedes its targets")
        else:
            root = program.shaders[rid].root_signature_id
            _exact(op, "init.create_pipeline", _reference("shader", rid), _reference("root_signature", root))
        require(created["root_signature_ref"][root] < created["shader_ref"][rid], "retained pipeline precedes its root")


def _validate_bank(package, table, draw_rows, resources, roots, shaders, created, uploads, bodies,
                   version=1, dimensions=None, recipes=None):
    if version == 12:
        return v12.validate_bank(package, table, draw_rows, resources, roots, shaders, created, uploads, bodies, dimensions, recipes)
    if version in (8, 9, 10, 11):
        import nwp_retained_v8
        return nwp_retained_v8.validate_bank(package, table, draw_rows, resources, roots, shaders,
                                             created, uploads, bodies, dimensions, recipes)
    if version == 7:
        import nwp_retained_v7
        return nwp_retained_v7.validate_bank(package, table, draw_rows, resources, roots, shaders,
                                             created, uploads, bodies, dimensions, recipes)
    if version == 4:
        import nwp_retained_v4
        return nwp_retained_v4.validate_bank(package, table, draw_rows, resources, roots, shaders,
                                             created, uploads, bodies, dimensions, recipes)
    if version in (3,5,6):
        import nwp_retained_v3
        return nwp_retained_v3.validate_bank(package, table, draw_rows, resources, roots, shaders,
                                             created, uploads, bodies, dimensions, version=version, recipes=recipes)
    p = Program(resources, roots, shaders,version)
    p.bind("resource_ref", abi.TABLE, table)
    rows, counts, fragments = p.bind_table(draw_rows)
    color = resources[p.ids["resource_ref"][abi.COLOR]]
    width, height = extent = (color.width, color.height)
    require(width and height and resources[abi.PRESENTED].size_bytes == 16 * width * height, "retained output extent")
    root_roles=abi.root_roles_v2 if version==2 else abi.root_roles
    roots_for_init = root_roles(len(counts))
    compute = abi.compute_roles(counts, fragments, rows, extent)
    roots_for_init, compute, recipe_specs = _bind_geometry(
        p, recipes, counts, draw_rows, roots_for_init, compute, abi.V2_INIT)
    p.rootspec = {role.id: role for role in roots_for_init}
    init = package.initialization
    table_ref = ("u32", 0), ("string", "cbv_srv_uav"), _reference("resource", table)
    anchors = [i - 1 for i, op in enumerate(init) if i > 0 and op.opcode == "init.set_descriptor_table" and
               tuple((a.type, a.value) for a in op.operands) == table_ref]
    require(table in uploads and anchors and created["resource_ref"][table] < uploads[table] < anchors[0],
            "retained draw table must be created and uploaded before argument generation")
    first = anchors[0]
    cursor = p.cursor(init, first, len(init))
    stage = 0
    for role in compute[:len(rows) + 1]:
        cursor.dispatch(role)
        stage += 1
    for image in range(len(counts)):
        group = [row for row in rows if row[abi.PHASE] == 0 and row[abi.IMAGE_INDEX] == image]
        cursor.dispatch(compute[stage])
        stage += 1
        cursor.targets("init", group[0], (0, 0, 512, 512))
        cursor.set_root("init", group[0][abi.ROOT], graphics=True)
        for row in group:
            cursor.draw("init", row)
        for role in compute[stage:stage + 10]:
            cursor.dispatch(role)
        stage += 10
    cursor.dispatch(compute[stage])
    init_span = set(range(first, cursor.pos)) | {uploads[table]}
    _check_geometry_uploads(p, recipe_specs, created, uploads, first, init_span)

    require(bodies and all(body == bodies[0][2] for _, _, body in bodies), "retained bank has no reachable body or incompatible re-entry")
    body = bodies[0][2]
    require(len(body) >= 7, "truncated retained output suffix")
    _, _, observed = _args(body[-4], "frame.set_descriptor_table", ("u32", "string", "resource_ref"))
    image_ids = [p.ids["resource_ref"][abi.producer_resources(i)[4]] for i in range(len(counts))]
    require(observed in image_ids, "retained output names an unowned image")
    observed_index = image_ids.index(observed)
    p.rootspec = {role.id: role for role in root_roles(len(counts), observed_index)}
    output = abi.compute_roles(counts, fragments, rows, extent, observed_index)[-1]
    cursor = p.cursor(body, 0, len(body))
    cursor.take("frame.set_timeline", ("u32", 1), ("u64", 0))
    cursor.dispatch(compute[-2])
    cursor.barrier(4, abi.POSES)
    cursor.barrier(7, abi.POSES)
    shadows=[row for row in rows if row[abi.ROLE]==abi.SHADOW_ROLE]
    camera=[row for row in rows if row[abi.PHASE] and row[abi.ROLE]>=abi.AMBIENT_ROLE]
    for row in shadows:
        cursor.targets("frame", row, (0, 0, 512, 512))
        cursor.set_root("frame", row[abi.ROOT], graphics=True)
        cursor.draw("frame", row)
    for row in shadows:
        cursor.barrier(8, row[abi.TARGET_DEPTH])
    cursor.targets("frame", camera[0])
    for row in camera:
        if row[abi.ROLE]==abi.POST_ROLE:
            cursor.barrier(8, row[abi.IMAGE])
        cursor.set_root("frame", row[abi.ROOT], graphics=True)
        cursor.draw("frame", row)
    cursor.dispatch(output, barrier=(4, abi.PRESENTED))
    require(cursor.pos == len(body), "unexpected command after retained output")

    specs = resource_spec(counts, fragments, rows, extent,version)
    specs.update(recipe_specs)
    require(set(p.ids["resource_ref"]) == {1, 2, *specs}, "incomplete retained storage roles")
    for local, (family, slot, size) in specs.items():
        r = resources[p.ids["resource_ref"][local]]
        require(descriptor_shape(r) and (r.pass_family, r.binding_slot, r.size_bytes) == (family, slot, size),
                "retained resource role or checked capacity differs")
        if slot in (2, 3) and family == p.surface_family:
            require((r.width, r.height) == extent, "retained camera attachment extent differs")
    _check_creation(p, package, created, rows, first)
    used = {kind: frozenset(mapping.values()) for kind, mapping in p.ids.items()}
    used["resource_ref"] -= {1, 2}
    for kind, ids in used.items():
        init_span.update(created[kind][rid] for rid in ids)
    bank = RetainedBank(table, draw_rows, used["resource_ref"], used["root_signature_ref"], used["shader_ref"], body, *extent,version)
    return bank, init_span, p.bindings



def _bind_geometry(p, recipes, counts, rows, roots, compute, family):
    if not recipes:
        return roots, compute, {}
    roots, compute = abi.with_geometry_recipes(roots, compute)
    specs = {}
    for local, sidecar in _recipe_bank(recipes, counts, rows).items():
        p.bind("resource_ref", local, sidecar.resource)
        specs[local] = (family, geometry.wire.SLOT, sidecar.size)
    return roots, compute, specs


def _check_geometry_uploads(p, specs, created, uploads, first, init_span):
    for local in specs:
        rid = p.ids["resource_ref"][local]
        require(rid in uploads and rid in created["resource_ref"] and created["resource_ref"][rid] < uploads[rid] < first,
                "retained geometry recipe upload must precede its bank INIT")
        init_span.add(uploads[rid])


def _recipe_bank(recipes, counts, draw_rows):
    required = {(geometry.wire.PRODUCER, i) for i in range(len(counts))} | {(geometry.wire.RECEIVER, 0)}
    require(set(recipes) == required, "retained geometry recipe bank roles are incomplete or excess")
    checked = {}
    placement_count = 0
    for i, count in enumerate(counts):
        producer = recipes[geometry.wire.PRODUCER, i]
        placement_count += geometry.validate_producer(producer, count//3)
        checked[geometry.wire.PRODUCER_IDS[i]] = producer
    require(placement_count <= 2048, "retained geometry recipe aggregate placements")
    receiver = recipes[geometry.wire.RECEIVER, 0]
    receiver_counts = tuple(row.vertex_count//24 for row in draw_rows if row.role == abi.AMBIENT_ROLE)
    geometry.validate_receiver(receiver, receiver_counts)
    checked[geometry.wire.RECEIVER_ID] = receiver
    return checked


def parse_ownership(package):
    require(present(package) and NEW_PIPELINE in package.capability.required_init_instructions,
            "retained draw bank requires its exact initialization feature opcodes")
    if any(p.type in (TYPE, abi.V2_TABLE_TYPE) for p in package.parameters):
        require(set(INIT_GRAPHICS) <= set(package.capability.required_init_instructions),
                "legacy retained bank requires its initialization graphics opcodes")
    if any(p.type == abi.V4_TABLE_TYPE for p in package.parameters):
        require(set(INIT_GRAPHICS) <= set(package.capability.required_init_instructions),
                "RDL4 retained bank requires its initialization graphics opcodes")
    require(not package.history and not package.release_checkpoints, "retained stateless bank contains History")
    resources = _unique(package.resources, "resource_id")
    roots = _unique(package.root_signatures, "root_signature_id")
    shaders = _unique(package.shaders, "shader_id")
    aliases = ((1, "params", "cbv", FLOAT4, 64), (2, "output", "uav", UINT, resources[2].size_bytes))
    for rid, name, usage, fmt, size in aliases:
        r = resources[rid]
        require((r.name, r.kind, r.usage, r.format, r.pass_family, r.binding_slot, r.binding_space,
                 r.width, r.height, r.depth, r.array_size, r.mip_levels, r.flags, r.size_bytes) ==
                (name, "buffer", usage, fmt, "compute.math_noise", 0, 0, 0, 0, 0, 1, 1, 0, size), "retained aliases differ")
    clock = package.parameters[0]
    require((clock.parameter_id, clock.name, clock.type, clock.phase, clock.component_count, clock.value,
             clock.timeline_start_frame, clock.timeline_end_frame, clock.timeline_step, clock.timeline_interpolation) ==
            (1, "time", "uint", "frame", 1, bytes(4), 0, 0, 0, "none"), "retained bank requires the ordinary shared clock")
    names = [p.name for p in package.parameters]
    tables = {};versions={};dimensions={}
    for param in package.parameters:
        if param.type not in TYPES:
            continue
        table, rows = decode(param.value)
        version=table_version(param.value)
        require(param.type=={1:TYPE, 2:abi.V2_TABLE_TYPE, 3:abi.V3_TABLE_TYPE, 4:abi.V4_TABLE_TYPE,
                            5:abi.V5_TABLE_TYPE, 6:abi.V6_TABLE_TYPE, 7:abi.V7_TABLE_TYPE,
                            8:abi.V8_TABLE_TYPE, 9:abi.V9_TABLE_TYPE, 10:abi.V10_TABLE_TYPE, 11:abi.V11_TABLE_TYPE,12:abi.V12_TABLE_TYPE}[version],"retained draw type/version mismatch")
        require(table not in tables and names.count(param.name) == 1 and param.name == PREFIX + str(table) and
                (param.phase, param.component_count * 4, param.timeline_start_frame, param.timeline_end_frame,
                 param.timeline_step, param.timeline_interpolation) == ("initialization", len(param.value), 0, 0, 0, "none"),
                "invalid retained draw table association or phase")
        tables[table] = rows
        versions[table]=version
        if version == 12:
            require(param.parameter_id==table,"RDL12 parameter id differs from owning table")
            dimensions[table]=v12.read_header(param.value)
        elif version in (8, 9, 10, 11):
            import nwp_retained_v8
            require(param.parameter_id == table, f"RDL{version} parameter ID differs from owning table")
            dimensions[table] = nwp_retained_v8.read_header(param.value, version)
        elif version == 7:
            import nwp_retained_v7
            require(param.parameter_id == table, "RDL7 parameter ID differs from owning table")
            dimensions[table] = nwp_retained_v7.read_header(param.value)
        elif version == 4:
            import nwp_retained_v4
            dimensions[table] = nwp_retained_v4.read_header(param.value)
        elif version == 6:
            require(param.parameter_id == table, "RDL6 parameter ID differs from owning table")
            header = struct.unpack_from("<16I", param.value)
            dimensions[table] = (header[5:8], header[8:11], header[11])
        else:
            dimensions[table] = struct.unpack_from("<3I", param.value, 16) if version in (3,5) else None
    require(tables, "retained schedule has no typed draw authority")
    recipes, recipe_ids = {}, set()
    for param in package.parameters:
        if param.type in V12_RECIPE_TYPES or param.type in (*SHELL_IMAGE_TYPES,spatial.TYPE) and versions.get(v12.owner(param))==12:
            owner=v12.owner(param);rid=param.parameter_id
            require(versions.get(owner)==12 and rid in resources and rid not in recipe_ids and names.count(param.name)==1,
                    "RDL12 recipe must belong to exactly one live typed resource")
            recipes.setdefault(owner,{})[rid]=param
            recipe_ids.add(rid)
            continue
        if param.type == spatial.TYPE:
            import nwp_retained_v8
            sidecar = spatial.decode(param.value)
            rid, owner = sidecar.resource, sidecar.owner
            require(versions.get(owner) == 11 and rid in resources and rid not in recipe_ids and
                    nwp_retained_v8.descriptor_shape(resources[rid]) and
                    (resources[rid].name,resources[rid].size_bytes) == (spatial.RESOURCE_NAME,sidecar.size) and
                    (param.parameter_id,param.name,param.phase,param.component_count*4,param.timeline_start_frame,
                     param.timeline_end_frame,param.timeline_step,param.timeline_interpolation) ==
                    (rid,PREFIX+str(rid),'initialization',sidecar.size,0,0,0,'none') and names.count(param.name) == 1,
                    'RDLB spatial post parameter association or descriptor')
            bank = recipes.setdefault(owner,{})
            require((7,0) not in bank, 'RDLB duplicate spatial post')
            bank[7,0] = sidecar
            recipe_ids.add(rid)
            continue
        if param.type in SHELL_IMAGE_TYPES:
            import nwp_retained_v8
            sidecar=nwp_retained_v8.read_recipe(param)
            expected_slot=nwp_retained_v8.shell.SLOT if sidecar.role==5 else nwp_retained_v8.dots.SLOT
            require(versions.get(sidecar.owner) in (10,11) and sidecar.resource in resources and
                    resources[sidecar.resource].pass_family==abi.V10_INIT and
                    resources[sidecar.resource].binding_slot==expected_slot and
                    resources[sidecar.resource].size_bytes==sidecar.size and
                    nwp_retained_v8.descriptor_shape(resources[sidecar.resource]) and
                    sidecar.resource not in recipe_ids and names.count(param.name)==1,
                    'RDL10 typed recipe owner, resource or size')
            bank=recipes.setdefault(sidecar.owner,{})
            key=(sidecar.role,sidecar.ordinal)
            require(key not in bank,'RDL10 duplicate typed recipe ordinal')
            bank[key]=sidecar;recipe_ids.add(sidecar.resource)
            continue
        if param.type == PROTOTYPE_TYPE:
            import nwp_retained_v7
            sidecar = nwp_retained_v7.read_prototype(param)
            owner, ordinal = sidecar.packet.owner, sidecar.packet.ordinal
            require(versions.get(owner) == 7 and sidecar.resource in resources
                    and nwp_retained_v7.descriptor_shape(resources[sidecar.resource])
                    and resources[sidecar.resource].binding_slot == nwp_retained_v7.prototype.SLOT
                    and resources[sidecar.resource].size_bytes == sidecar.size
                    and sidecar.resource not in recipe_ids and names.count(param.name) == 1,
                    "invalid retained prototype owner, resource or size")
            bank = recipes.setdefault(owner, {})
            require((4, ordinal) not in bank, "duplicate retained prototype ordinal")
            bank[4, ordinal] = sidecar
            recipe_ids.add(sidecar.resource)
            continue
        if param.type not in RECIPE_TYPES:
            continue
        require(len(param.value) >= geometry.wire.HEADER.size, "truncated geometry recipe header")
        owner = geometry.wire.HEADER.unpack_from(param.value)[4]
        paired = versions.get(owner) in (6, 7, 8, 9, 10, 11)
        context = geometry.CompositionOwner(owner, dimensions[owner].header[5]) if versions.get(owner) in (8, 9, 10, 11) else None
        require(param.type == RECIPE_TYPE or versions.get(owner) in (6, 8, 9, 10, 11),
                "deformed geometry requires an RDL6, RDL8, RDL9 or RDL10 owner")
        sidecar = geometry.decode(param, static_group=paired, composition_owner=context)
        require(versions.get(sidecar.owner) in (2, 4, 6, 7, 8, 9, 10, 11) and sidecar.resource in resources
                and geometry.descriptor_shape(resources[sidecar.resource], owner_version=min(10,versions[sidecar.owner]))
                and resources[sidecar.resource].size_bytes == sidecar.size
                and sidecar.resource not in recipe_ids and names.count(param.name) == 1,
                "invalid retained geometry recipe owner, resource or size")
        bank = recipes.setdefault(sidecar.owner, {})
        key = (sidecar.role, sidecar.ordinal)
        require(key not in bank, "duplicate retained geometry recipe bank role")
        bank[key] = sidecar
        recipe_ids.add(sidecar.resource)

    association = {}
    for rid, rows in tables.items():
        anchor = abi.AMBIENT_ROLE if versions[rid] in (6, 7, 8, 9, 10) else abi.SHADOW_ROLE
        first_argument = next((row.arguments for row in rows if row.phase==1 and row.role==anchor),None)
        require(first_argument is not None,"retained draw bank has no anchor")
        require(first_argument not in association, "two retained banks share an argument resource")
        association[first_argument] = rid
    frame = tuple(package.frame)
    starts = [i for i, op in enumerate(frame) if op.opcode == "frame.select_cue"]
    if starts:
        require(starts[0] == 0, "frame operations precede the first cue")
        candidates = ((a + 1, b - 8) for a, b in zip(starts, (*starts[1:], len(frame))))
    else:
        _exact(frame[-1], "frame.present", _reference("resource", 2))
        candidates = ((0, len(frame) - 1),)
    visited = {rid: [] for rid in tables}
    for a, b in candidates:
        require(a <= b, "truncated cue output suffix")
        selected = {association[op.operands[0].value] for op in frame[a:b]
                    if op.opcode == "frame.execute_indirect" and op.operands and op.operands[0].value in association}
        require(len(selected) <= 1, "one body reaches two retained banks")
        if selected:
            visited[selected.pop()].append((a, b, frame[a:b]))
    uploads = {}
    for i, op in enumerate(package.initialization):
        if op.opcode == "init.upload_resource" and op.operands and (op.operands[0].value in tables or op.operands[0].value in recipe_ids):
            rid, = _args(op, op.opcode, ("resource_ref",))
            require(rid not in uploads, "duplicate retained immutable upload")
            uploads[rid] = i
    created = _creation_records(package)
    banks, owned_resources, owned_roots, owned_shaders, init_use, binds, spans = [], set(), set(), set(), set(), set(), []
    for table, rows in tables.items():
        bank, bank_init, bank_views = _validate_bank(package, table, rows, resources, roots, shaders, created, uploads, visited[table], versions[table], dimensions[table], recipes.get(table))
        require(not (owned_resources & bank.resources or owned_roots & bank.roots or
                     owned_shaders & bank.shaders or init_use & bank_init), "retained banks overlap")
        banks.append(bank)
        owned_resources.update(bank.resources)
        owned_roots.update(bank.roots)
        owned_shaders.update(bank.shaders)
        init_use.update(bank_init)
        binds.update(bank_views)
        spans.extend((a, b) for a, b, _ in visited[table])
    declared = {"resource_ref": {rid for rid, r in resources.items() if r.pass_family in FAMILIES},
                "root_signature_ref": {rid for rid, r in roots.items() if r.family in FAMILIES},
                "shader_ref": {rid for rid, s in shaders.items() if s.family in FAMILIES}}
    require((owned_resources, owned_roots, owned_shaders) == tuple(declared.values()), "retained records left without ownership")

    def touches(op):
        return op.opcode in INIT_GRAPHICS or any(a.value in declared.get(a.type, ()) for a in op.operands)

    require(all(i in init_use or not touches(op) for i, op in enumerate(package.initialization)),
            "an unclaimed initializer references the retained bank")
    owned_frame = {i for a, b in spans for i in range(a, b)}
    require(all(i in owned_frame or not touches(op) for i, op in enumerate(frame)),
            "a foreign body references the retained bank")
    if not starts:
        require(len(banks) == 1 and set(resources) == {1, 2, *owned_resources} and
                set(roots) == owned_roots and set(shaders) == owned_shaders, "standalone retained bank contains unrelated records")
        require(all(i in init_use or op.opcode == "init.create_resource" and op.operands[0].value in (1, 2)
                    for i, op in enumerate(package.initialization)), "standalone retained initializer has unrelated operations")
    return RasterOwnership(tuple(banks), frozenset(owned_resources), frozenset(owned_roots), frozenset(owned_shaders),
                           frozenset(init_use), tuple(sorted(spans)), tuple(sorted(binds)))
