"""Lower an admitted Render11 scene into its ordinary owned RPT7 leaf."""

from contextlib import contextmanager
from dataclasses import replace
from types import MappingProxyType
import struct

import nw03_compiler as compiler
import nw06_raster_contract as contract
import nw06_raster_generated as generated
import nw06_raster_hierarchy_post as post
import nw06_raster_hierarchy_surface as surface
import nw06_raster_shaders as shaders
import nwp_package as nwp
import nwp_raster_cage as cage_wire
import nwp_raster_hierarchy as wire
from nw06_export import _root_signature
from nw06_raster import RasterLeafProgram, RasterShader, fail, mip_layout, vector
from nw06_raster_hierarchy_scene import MAX_ROLE_BYTES, MAX_SOURCE_BYTES
from nw06_raster_source_program import _buffer, _descriptor, _ins, _parameter, _texture


def _state(material):
    return ({"replace": 0, "add": 1, "smooth": 2}[material["blend"]]
            | {"off": 0, "read": 4, "read_write": 12}[material["depth"]]
            | {"back": 0, "front": 16, "none": 32}[material["cull"]])


_ARGUMENTS_LEADING = shaders._HEADER + """
Buffer<uint> Parts:register(t8);
RWBuffer<uint> Args:register(u17);
""" + shaders._THREAD + """
void RasterArgumentsCS(uint3 id:SV_DispatchThreadID){
    uint i=id.x;
    if(i<5u)Args[i]=i==0u?Parts["""
_ARGUMENTS_TRAILING = """u]:i==1u?1u:0u;
}
"""


def _arguments(draw_offset, first_row):
    return _ARGUMENTS_LEADING + str(draw_offset//4 + 20*first_row + 5) + _ARGUMENTS_TRAILING


def _metered_arguments(draw_offset, first_row, table_size, meter):
    if (type(draw_offset) is not int or type(first_row) is not int
            or type(table_size) is not int or draw_offset < wire.HEADER_BYTES
            or draw_offset % 16 or first_row < 0
            or draw_offset + 80*(first_row+1) > table_size
            or table_size > wire.MAX_TABLE_BYTES):
        raise ValueError("CAT emission argument row outside admitted table")
    return meter._one_uint(_ARGUMENTS_LEADING, draw_offset//4 + 20*first_row + 5,
                           _ARGUMENTS_TRAILING, upper=wire.MAX_TABLE_BYTES//4-1,
                           maximum=8192)


def _lower_argument_slice(scene, document, extent, meter):
    """Only real RPT7 argument roles are privately metered; no whole-leaf quote."""
    with meter._batch():
        return lower(scene, document, extent, _catalog_argument_meter=meter)


def _image_input_shape(texture, version):
    """Check all formatting inputs at this private boundary, without formatting."""
    from math import isfinite

    def reject():
        raise ValueError("CAT emission image input outside typed lanes and bounds")

    def keys(row, required, optional=()):
        if (type(row) not in (dict,MappingProxyType) or not len(required) <= len(row) <= len(required)+len(optional)
                or any(name not in row for name in required)
                or any(type(name) is not str or name not in (*required,*optional) for name in row)):
            reject()

    def integer(value, low, high):
        return type(value) is int and low <= value <= high

    def finite(value, low, high):
        return type(value) in (int,float) and low <= value <= high and isfinite(value)

    def lanes(value, count, valid):
        if type(value) is not tuple or len(value) != count or not all(map(valid,value)):
            reject()

    def rgba(value):
        lanes(value,4,lambda v:integer(v,0,255))

    keys(texture,("width","height","base_rgba8","layers"),("signed_lanes","gradient_noise2d"))
    if not integer(version,1,4):
        reject()
    w,h = texture["width"],texture["height"]
    if not all(integer(x,2,256) and not x&(x-1) for x in (w,h)):
        reject()
    layers = texture["layers"]
    if type(layers) is not tuple or not 1 <= len(layers) <= 8:
        reject()
    rgba(texture["base_rgba8"])
    if texture.get("signed_lanes",False) is not (version!=1):
        reject()
    if "gradient_noise2d" in texture:
        recipes = {2: (),3: ("amplitude","gamma"),4: ("absolute_per_octave","amplitude")}
        if version not in recipes or w != h:
            reject()
        noise = texture["gradient_noise2d"]
        keys(noise,("frequency","octaves","fadeoff","seed","high_rgba8",*recipes[version]))
        freq,octaves=noise["frequency"],noise["octaves"]
        if (not integer(freq,0,7) or not integer(octaves,1,8-freq)
                or not finite(noise["fadeoff"],0.,.5 if version == 3 else 1.)
                or not integer(noise["seed"],0,255)):
            reject()
        rgba(noise["high_rgba8"])
        if version == 3:
            from nw06_raster_noise import sine_power_domain
            if (not finite(noise["amplitude"],0.,1.25) or not finite(noise["gamma"],.5,4.)
                    or octaves > 3):
                reject()
            # Match the exact packed constants the actual HLSL role uses,
            # even if a mutable admitted object now holds a binary64 value.
            from nw06_raster import f32
            amplitude=f32(noise["amplitude"],0.,1.25,"CAT image amplitude")
            fadeoff=f32(noise["fadeoff"],0.,.5,"CAT image fadeoff")
            if not sine_power_domain(amplitude,fadeoff,octaves):
                raise ValueError("CAT emission packed sine noise can leave the admitted power domain")
        if version == 4 and (noise["absolute_per_octave"] is not True
                             or not finite(noise["amplitude"],0.,64.)):
            reject()
    elif version >= 3:
        reject()
    edges=placed=0
    for layer in layers:
        if type(layer) not in (dict,MappingProxyType):
            reject()
        if layer.get("type") == "glow_rect":
            keys(layer,("type","rgba8","center","radius","half_size","power","alpha"))
            rgba(layer["rgba8"])
            for name,lo,hi in (("center",-2.,2.),("radius",0.,4.),("half_size",0.,2.)):
                lanes(layer[name],2,lambda v:finite(v,lo,hi))
            power=layer["power"]
            if (not finite(power,0.,4.) or (power and power < 2**-16)
                    or not finite(layer["alpha"],0.,1. if version == 1 else 2.)):
                reject()
            continue
        keys(layer,("type","rgba8","edges","pixel_bounds"))
        if layer["type"] != "glyph_outline":
            reject()
        rgba(layer["rgba8"])
        outlines=layer["edges"]
        if type(outlines) is not tuple or not 1 <= len(outlines) <= 8:
            reject()
        boxes=layer["pixel_bounds"]
        lanes(boxes,len(outlines),lambda b:type(b) is tuple and len(b)==4)
        placed += len(outlines)
        for outline,box in zip(outlines,boxes,strict=True):
            left,top,right,bottom=box
            if (not integer(left,0,w) or not integer(right,left,w)
                    or not integer(top,0,h) or not integer(bottom,top,h)
                    or type(outline) is not tuple or not 3 <= len(outline) <= 64):
                reject()
            edges += len(outline)
            for edge in outline:
                lanes(edge,2,lambda end:
                    type(end) is tuple and len(end)==2
                    and all(integer(v,-4096*65536,4096*65536) for v in end))
                if edge[0] == edge[1]:
                    reject()
    return len(layers),edges,placed


@contextmanager
def _image_custody(scene,meter):
    """Own only the closed image descriptor collection, before mip/layout."""
    textures,versions=scene.textures,scene.texture_versions
    if (type(textures) is not tuple or not 1 <= len(textures) <= 8 or type(versions) is not tuple
            or len(versions) != len(textures)):
        fail(scene.node_id,"CAT image outside admitted texture collection")
    checked=tuple(_image_input_shape(texture,version) for texture,version in zip(textures,versions,strict=True))
    # Only compact dictionaries and tuple references are copied: at most
    # one root + eight layer mappings + one noise mapping per texture.
    # All variable contours and numeric arrays are immutable checked tuples.
    # This descriptor backing remains live through all layout/emission.
    with meter._live_metadata(16*1024*len(textures)):
        owned=[]
        for texture,version,shape in zip(textures,versions,checked,strict=True):
            copy={key:texture[key] for key in ("width","height","base_rgba8","layers")}
            if "signed_lanes" in texture:
                copy["signed_lanes"]=texture["signed_lanes"]
            if "gradient_noise2d" in texture:
                noise=texture["gradient_noise2d"]
                copy["gradient_noise2d"]=MappingProxyType({k:noise[k] for k in (
                    "frequency","octaves","fadeoff","seed","high_rgba8",
                    "amplitude","gamma","absolute_per_octave") if k in noise})
            layers=copy["layers"]
            if type(layers) is not tuple or len(layers)!=shape[0]:
                fail(scene.node_id,"CAT image layers changed before capture")
            copy["layers"]=tuple(MappingProxyType({k:l[k] for k in (
                "type","rgba8","center","radius","half_size","power","alpha",
                "edges","pixel_bounds") if k in l}) for l in layers)
            if _image_input_shape(copy,version) != shape:
                fail(scene.node_id,"CAT image source shape changed before capture")
            owned.append(MappingProxyType(copy))
        yield replace(scene,textures=tuple(owned),texture_versions=versions)


def _metered_image(scene, index, meter, role_charge):
    if (type(index) is not int or type(scene.textures) is not tuple
            or not 0 <= index < min(8,len(scene.textures))):
        fail(scene.node_id,"CAT image outside admitted texture index")
    if type(scene.textures[index]) is not MappingProxyType:
        with _image_custody(scene,meter) as owned:
            return _metered_image(owned,index,meter,role_charge)
    layers,edges,placed=_image_input_shape(scene.textures[index],scene.texture_versions[index])
    forecast=65536+2048*layers+256*edges+256*placed
    if forecast != role_charge or not 0 < role_charge <= MAX_ROLE_BYTES:
        fail(scene.node_id,"CAT image lacks exact hierarchy forecast")
    # Four source-sized controlled strings for per-array formatting/join and
    # staged fragments, <=128/edge for flattening record and differences,
    # <=4096/layer and fixed 64 KiB for the cold bounded noise coefficients.
    # Descriptor metadata is a distinct live pool, not source or RSS.
    scratch=4*role_charge+128*edges+4096*layers+65536
    return meter._checked_pieces(role_maximum=role_charge,scratch=scratch,
        pieces=lambda:shaders._image_parts(scene,index,image_slot=wire.IMAGE_SLOT,
                                           _catalog_private_noise=True))


def _lower_image_slice(scene, document, extent, meter):
    """Only stock RasterImageCS roles are metered; no whole-leaf quote."""
    with meter._batch():
        return lower(scene, document, extent, _catalog_image_meter=meter)



def _lower_image_argument_slice(scene, document, extent, meter):
    """Private combined cohort only; other Render11 roles are not metered."""
    with meter._batch():
        return lower(scene, document, extent, _catalog_argument_meter=meter,
                     _catalog_image_meter=meter)


def _source_role_bytes(source, *, catalog_ascii_source):
    if not catalog_ascii_source:
        return len(source.encode("utf-8"))
    # The private meter has already admitted this actual ASCII source. A
    # second encoded backing copy here would escape that reservation.
    if type(source) is not str or not source.isascii():
        raise ValueError("CAT emission role lost its exact ASCII source identity")
    return len(source)

def lower(scene, document, extent, *, _catalog_argument_meter=None, _catalog_image_meter=None):
    if _catalog_image_meter is None:
        return _lower_rpt7(scene,document,extent,_catalog_argument_meter=_catalog_argument_meter)
    with _image_custody(scene,_catalog_image_meter) as owned:
        return _lower_rpt7(owned,document,extent,_catalog_argument_meter=_catalog_argument_meter,
                           _catalog_image_meter=_catalog_image_meter)


def _lower_rpt7(scene, document, extent, *, _catalog_argument_meter=None, _catalog_image_meter=None):
    if not scene.admission:
        fail(scene.node_id, "hierarchy emission requires complete geometry and path admission")
    if extent is not None:
        width, height = vector(extent, 2, 2, 8192, "output extent", True)
        scene = replace(scene, width=width, height=height)
    wire.output_domain(scene.width, scene.height, scene.aspect, scene.post.pool_extent)
    width, height = scene.width, scene.height
    pw, ph = scene.post.pool_extent
    counts = (len(scene.prototypes), len(scene.scenes), len(scene.groups), sum(map(len, scene.materials)),
              len(scene.textures), len(scene.lights), scene.forecast["draws"])
    offsets, cursor = [], wire.HEADER_BYTES
    for i, count in enumerate(counts):
        offsets.append(cursor); cursor += count*(80 if i == 6 else 32)
    resources = [
        _buffer(1, "params", compiler.PARAMETER_BUFFER_BYTES, 0, "cbv", compiler.PASS_FAMILY, "DXGI_FORMAT_R32G32B32A32_FLOAT"),
        _buffer(2, "output", 16*width*height, 0, "uav", compiler.PASS_FAMILY),
        _texture(20, "color", 1024, 1024, "rtv_srv", contract.SURFACE_FAMILY),
        _texture(21, "depth", 1024, 1024, "dsv", contract.SURFACE_FAMILY, kind="DXGI_FORMAT_D32_FLOAT"),
        _texture(22, "spatial_a", pw, ph, "uav_srv", contract.SPATIAL_FAMILY),
        _texture(23, "spatial_b", pw, ph, "uav_srv", contract.SPATIAL_FAMILY, 1),
        _buffer(24, "parts", cursor, 8, "srv")]
    settings = compiler.normalise_nw06_settings(document.settings)
    metadata = (("time", 0, "frame"), ("nw05.present.width", width, "initialization"),
                ("nw05.present.height", height, "initialization"), ("nw06.timeline.ticks_per_second", 48000, "frame"),
                ("nw06.timeline.duration_ticks", scene.duration, "frame"),
                ("nw06.timeline.frame_step_numerator", int(settings["nw06_frame_step_numerator"]), "frame"),
                ("nw06.timeline.frame_step_denominator", int(settings["nw06_frame_step_denominator"]), "frame"),
                ("nw06.timeline.stateless_scene", 1, "frame"))
    parameters = [nwp.ParameterRecord(i+1, name, "uint", phase, 1, struct.pack("<I", value))
                  for i, (name, value, phase) in enumerate(metadata)]
    roots, roles, dispatches, pipelines, frame = [], [], [], [], []
    emitted_bytes = 0

    def root(family, bindings, version=1, *, graphics=False):
        rid = len(roots)+1
        record = _root_signature(rid, family, tuple((name, usage, slot, 0, i)
                                 for i, (name, usage, slot) in enumerate(bindings)),
                                 constant_dwords={"time": 1}, flags=int(graphics))
        roots.append(replace(record, convention=f"{family}.v{version}"))
        return rid

    def role(root_id, entry, target, family, source, group=(64, 1, 1), *, catalog_ascii_source=False):
        nonlocal emitted_bytes
        sid = len(roles)+1
        size = _source_role_bytes(source, catalog_ascii_source=catalog_ascii_source)
        charges = scene.forecast["role_charges"]
        if sid > len(charges) or size > min(charges[sid-1], MAX_ROLE_BYTES) or emitted_bytes+size > MAX_SOURCE_BYTES:
            fail(scene.node_id, "emitted specialization exceeds its prior finite HLSL charge")
        emitted_bytes += size
        shader = compiler.GeneratedShader(specialization_id=f"{scene.node_id}.raster.{sid}", entry_point=entry, target=target,
            family=family, hlsl=source, source_map=(), root_expression=scene.node_id, root_node_ids=scene.source_nodes,
            thread_group=group, execution_root=scene.node_id, execution_order=sid-1, unfused=True)
        roles.append(RasterShader(sid, root_id, shader))
        return sid

    def generate(bindings, entry, source, count, root_id=None, *, catalog_ascii_source=False):
        if root_id is None:
            root_id = root(contract.INIT_FAMILY, [(name, "srv" if rid == 24 else "uav", slot)
                           for name, slot, rid in bindings], wire.ROOT_VERSION)
        sid = role(root_id, entry, "cs_6_0", contract.INIT_FAMILY, source,
                   catalog_ascii_source=catalog_ascii_source)
        dispatches.append(_ins("init.set_root_signature", ("root_signature_ref", root_id)))
        dispatches.extend(_descriptor("init", i, rid) for i, (_, _, rid) in enumerate(bindings))
        dispatches.append(_ins("init.dispatch", ("u32", (count+63)//64), ("u32", 1), ("u32", 1), ("shader_ref", sid)))
        return root_id

    prototype_rows = []
    for i, (proto, version) in enumerate(zip(scene.prototypes, scene.prototype_versions, strict=True)):
        vertex, index = 60+2*i, 61+2*i
        prototype_rows.append((i, vertex, index, proto.vertices, proto.index_count, version, 0, 0))
        for rid, name, slot, kind, data, fmt in (
                (vertex, cage_wire.VERTEX_NAME, cage_wire.VERTEX_SLOT, cage_wire.VERTEX_TYPE, proto.vertex_bytes, "DXGI_FORMAT_R32G32B32A32_FLOAT"),
                (index, cage_wire.INDEX_NAME, cage_wire.INDEX_SLOT, cage_wire.INDEX_TYPE, proto.index_bytes, "DXGI_FORMAT_R32_UINT")):
            resources.append(_buffer(rid, name, len(data), slot, "srv", kind=fmt))
            parameters.append(_parameter(rid, kind, data))
    for i, bank in enumerate(scene.banks):
        rid, slot, name = 100+i, wire.BANK_SLOT+i, f"instance_bank{i}"
        resources.append(_buffer(rid, name, 80*bank.count, slot))
        generate(((name, slot, rid),), "RasterInstanceBankCS", generated.instance_hlsl(bank, slot), bank.count)
    first_rows, row_at = [], 0
    for group in scene.groups:
        for _ in range(scene.banks[group.bank].count):
            first_rows.append(row_at); row_at += len(scene.materials[group.prototype])
    for i, first_row in enumerate(first_rows):
        rid, name = 200+i, f"draw_args{i}"
        resources.append(_buffer(rid, name, 20, wire.ARGUMENT_SLOT, "uav"))
        source = (_arguments(offsets[6], first_row) if _catalog_argument_meter is None
                  else _metered_arguments(offsets[6], first_row, cursor, _catalog_argument_meter))
        generate((("parts", 8, 24), (name, wire.ARGUMENT_SLOT, rid)), "RasterArgumentsCS", source, 5,
                 catalog_ascii_source=_catalog_argument_meter is not None)
    image_rows = []
    for i, (texture, version) in enumerate(zip(scene.textures, scene.texture_versions, strict=True)):
        rid, slot, name = 300+i, wire.IMAGE_SLOT+i, f"image{i}"
        layout = mip_layout(texture)
        offset, mw, mh = layout[-1]
        image_rows.append((i, rid, texture["width"], texture["height"], len(layout), offset+mw*mh, version, int(version != 1)))
        resources.append(_buffer(rid, name, 4*(offset+mw*mh), slot))
        bindings = ((name, slot, rid),)
        image_source = (shaders.image(scene, i, image_slot=wire.IMAGE_SLOT) if _catalog_image_meter is None
                        else _metered_image(scene, i, _catalog_image_meter,
                                            scene.forecast["role_charges"][len(roles)]))
        image_root = generate(bindings, "RasterImageCS", image_source, texture["width"]*texture["height"],
                              catalog_ascii_source=_catalog_image_meter is not None)
        for level, (_, mw, mh) in enumerate(layout[1:], 1):
            generate(bindings, "RasterMipCS", shaders.mip(scene, i, level, image_slot=wire.IMAGE_SLOT), mw*mh, image_root)
    scene_rows = []
    for i, node in enumerate(scene.scenes):
        bank = 0 if node.bank is None else 100+node.bank
        count = 0 if node.bank is None else scene.banks[node.bank].count
        depth = 1 if node.parent is None else scene_rows[node.parent][6]+1
        flags = int(node.transform.translation is not None) | (int(node.transform.rotation is not None) << 1)
        scene_rows.append((i, 0 if node.parent is None else node.parent+1, len(node.transform.stages), flags, bank, count, depth, 0))
    material_rows, first_materials = [], []
    for p, materials in enumerate(scene.materials):
        first_materials.append(len(material_rows))
        for ordinal, (material, image) in enumerate(zip(materials, scene.images[p], strict=True)):
            material_rows.append((len(material_rows), image, 300+image, p, ordinal, _state(material),
                                  int(material["normal_mode"] == "source"), material["light_mask"]))
    light_rows = [(i, 1 if kind == "directional" else 2, light["mask"], 0, 0, 0, 0, 0)
                  for i, (kind, light) in enumerate(scene.lights)]
    frame.extend((_ins("frame.set_timeline", ("u32", 1), ("u64", 0)),
                  _ins("frame.set_render_targets", ("resource_ref", 20), ("resource_ref", 21)),
                  _ins("frame.set_viewport_scissor", ("u32", 0), ("u32", 0), ("u32", 1024), ("u32", 1024))))
    draw_rows, group_rows, old_mesh, placement = [], [], None, 0
    for group_id, group in enumerate(scene.groups):
        proto = prototype_rows[group.prototype]
        count = len(scene.materials[group.prototype])
        group_rows.append((group_id, group.prototype, group.scene, first_materials[group.prototype], count,
                           len(draw_rows), count*scene.banks[group.bank].count, 100+group.bank))
        for instance in range(scene.banks[group.bank].count):
            for ordinal, material in enumerate(scene.materials[group.prototype]):
                image = scene.images[group.prototype][ordinal]
                graphics = root(contract.SURFACE_FAMILY, (("time", "cbv", 0), ("material", "srv", 0), ("instance", "srv", 2)),
                                wire.ROOT_VERSION, graphics=True)
                vs = role(graphics, "RasterVS", "vs_6_0", contract.SURFACE_FAMILY, surface.vertex(scene, group_id, ordinal, instance), (1, 1, 1))
                ps = role(graphics, "RasterPS", "ps_6_0", contract.SURFACE_FAMILY, shaders.pixel(scene, image, grouped=True), (1, 1, 1))
                pipelines.append(_ins("init.create_graphics_pipeline_state", ("shader_ref", vs), ("shader_ref", ps),
                                      ("root_signature_ref", graphics), ("resource_ref", 20), ("resource_ref", 21), ("u32", _state(material))))
                draw_rows.append((len(draw_rows), 200+placement, proto[1], proto[2], 0, proto[4], 0, proto[3], 100+group.bank,
                                  instance, 1, vs, ps, graphics, 300+image, group_id, group.prototype,
                                  first_materials[group.prototype]+ordinal, group.scene, ordinal))
                if old_mesh != proto[1:3]:
                    frame.append(_ins("frame.set_indexed_mesh", ("resource_ref", proto[1]), ("resource_ref", proto[2])))
                    old_mesh = proto[1:3]
                frame.extend((_ins("frame.set_graphics_root_signature", ("root_signature_ref", graphics)),
                              _ins("frame.set_graphics_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1)),
                              _descriptor("frame", 1, 300+image, graphics=True), _descriptor("frame", 2, 100+group.bank, graphics=True),
                              _ins("frame.set_graphics_pipeline", ("shader_ref", vs)),
                              _ins("frame.execute_indirect", ("resource_ref", 200+placement), ("u32", 1))))
            placement += 1
    header = (wire.MAGIC, wire.REVISION, cursor, 24, *counts, len(scene.post.passes), len(scene.layers),
              width, height, 1024, 1024, pw, ph, 1, 2, 20, 21, 22, 23, *offsets, *scene.aspect, 0, 0)
    directories = (prototype_rows, scene_rows, group_rows, material_rows, image_rows, light_rows, draw_rows)
    words = (*header, *(value for directory in directories for row in directory for value in row))
    payload = struct.pack(f"<{len(words)}I", *words)
    wire.decode(payload)
    parameters.append(_parameter(24, wire.TYPE, payload))
    nwp.check_cage_parameter_budget(parameters)
    post_root = root(contract.SPATIAL_FAMILY, (("source", "srv", 0), ("destination", "uav", 0)))
    effects = [("RasterSpatialSeedCS", post.seed(scene.post))] + [
        ("RasterSpatialTapCS", post.tap(scene.post, i)) for i in range(len(scene.post.passes))]
    effects.append(("RasterSpatialTintCS", post.tint(scene.post)))
    previous = 20
    for i, (entry, source) in enumerate(effects):
        destination = 22+i%2
        sid = role(post_root, entry, "cs_6_0", contract.SPATIAL_FAMILY, source, (8, 8, 1))
        frame.extend((_ins("frame.set_root_signature", ("root_signature_ref", post_root)), _descriptor("frame", 0, previous),
                      _descriptor("frame", 1, destination), _ins("frame.barrier", ("u32", 4), ("resource_ref", destination)),
                      _ins("frame.dispatch", ("u32", (pw+7)//8), ("u32", (ph+7)//8), ("u32", 1), ("shader_ref", sid))))
        previous = destination
    final = root(contract.OUTPUT_FAMILY, (("time", "cbv", 0), ("color", "srv", 0), ("filtered", "srv", 1), ("output", "uav", 0)), wire.OUTPUT_VERSION)
    sid = role(final, "RasterOutputCS", "cs_6_0", contract.OUTPUT_FAMILY, post.output(scene), (8, 8, 1))
    frame.extend((_ins("frame.set_root_signature", ("root_signature_ref", final)),
                  _ins("frame.set_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1)),
                  _descriptor("frame", 1, 20), _descriptor("frame", 2, previous), _descriptor("frame", 3, 2),
                  _ins("frame.barrier", ("u32", 4), ("resource_ref", 2)),
                  _ins("frame.dispatch", ("u32", (width+7)//8), ("u32", (height+7)//8), ("u32", 1), ("shader_ref", sid))))
    if (len(resources), len(roots), len(roles)) != tuple(scene.forecast[name] for name in ("resources", "roots", "roles")):
        fail(scene.node_id, "emitted hierarchy differs from its prior finite ledger")
    init = [_ins("init.create_resource", ("resource_ref", r.resource_id)) for r in resources]
    init.extend(_ins("init.create_root_signature", ("root_signature_ref", r.root_signature_id)) for r in roots)
    init.extend(_ins("init.create_pipeline", ("shader_ref", r.shader_id), ("root_signature_ref", r.root_signature_id))
                for r in roles if r.generated.target == "cs_6_0")
    init.extend(pipelines)
    init.extend(_ins("init.upload_resource", ("resource_ref", rid)) for rid in (24, *(r for p in prototype_rows for r in p[1:3])))
    init.extend(dispatches)
    return RasterLeafProgram(tuple(resources), tuple(parameters), tuple(roots), tuple(roles), tuple(init), tuple(frame), scene.duration,
                             projection_windows=scene.camera["source_euler"].windows)
