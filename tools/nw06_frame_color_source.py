"""Authoring-only, closed frame-color bank topology for NW06."""
from dataclasses import dataclass
import re

SOURCE = "nw.render.frame_color_source"
RESOLVE = "nw.render.frame_color_resolve"
MATERIAL = "nw.material.frame_color_view"
BANK = "nw.render.frame_color_bank"
PRESENT = "nw.render.present"
DIAGNOSTIC = ("NW06 frame-color bank is authoring-only; "
              "package/export/graphics preview is not supported")
IMAGE = ("image", "gpu")
VIEW = ("material", "gpu")
SPECS = {
    SOURCE: ("image", IMAGE, {}, {"duration_ticks": (3, 0xFFFFFFFF)}),
    RESOLVE: ("out", IMAGE, {"image": IMAGE}, {"ordinal": (0, 1)}),
    MATERIAL: ("out", VIEW, {"view": IMAGE}, {
        "ordinal": (0, 1), "uv_u_quarters": (-8, 8), "uv_v_quarters": (-8, 8),
        "mask": (0, 255), "fog_sixteenths": (0, 15), "tint_r": (0, 255),
        "tint_g": (0, 255), "tint_b": (0, 255),
    }),
    BANK: ("image", IMAGE, {"material0": VIEW, "material1": VIEW}, {}),
}
_CLOCK = {"nw06_ticks_per_second": 48000, "nw06_frames_in_flight": 2,
          "nw06_frame_step_numerator": 1, "nw06_frame_step_denominator": 1}


def marked(document):
    return any(node.operator_id in SPECS for node in document.nodes.values())


def refuse_consumer(document, error_type):
    if marked(document):
        raise error_type(DIAGNOSTIC)


def values(node):
    _, (_, residency), inputs, limits = SPECS[node.operator_id]
    if (node.version != "1.0.0" or node.frequency != "frame" or node.residency != residency
            or node.history is not None
            or set(node.inputs) != set(inputs) or set(node.params) != set(limits)):
        raise ValueError(f"{node.node_id}: invalid frame-color type, frequency, ports or parameters")
    result = {}
    for key, (low, high) in limits.items():
        terms = node.params[key]
        if len(terms) != 1 or re.fullmatch(r"[+-]?[0-9]+", terms[0]) is None:
            raise ValueError(f"{node.node_id}.{key}: expected one decimal integer")
        token = terms[0]
        digits = token.lstrip("+-").lstrip("0") or "0"
        if len(digits) > 10:
            raise ValueError(f"{node.node_id}.{key}: must be in [{low}, {high}]")
        value = int(digits) * (-1 if token.startswith("-") else 1)
        if not low <= value <= high:
            raise ValueError(f"{node.node_id}.{key}: must be in [{low}, {high}]")
        result[key] = value
    if node.operator_id == MATERIAL:
        from nwp_frame_color_resolve import _round_even
        f = result["fog_sixteenths"]
        # The unmasked branch admits the full input-code range. The masked
        # branch is monotone and cannot exceed these same global extrema.
        # This checks format-domain sensitivity, not visibility at each tick.
        if not any(_round_even(f * c + (16 - f) * result[k], 16) > _round_even(f * c, 16)
                   for k, c in zip(("tint_r", "tint_g", "tint_b"), (16, 32, 64), strict=True)):
            raise ValueError(f"{node.node_id}: material cannot vary with an RGBA8 view code after output quantization")
    return result


@dataclass(frozen=True)
class Material:
    node_id: str
    resolve_id: str
    ordinal: int
    uv_u_quarters: int
    uv_v_quarters: int
    mask: int
    fog_sixteenths: int
    tint_r: int
    tint_g: int
    tint_b: int


@dataclass(frozen=True)
class Source:
    source_id: str
    bank_id: str
    present_id: str
    duration: int
    materials: tuple[Material, Material]
    width: int = 160
    height: int = 90
    viewport: tuple[int, int, int, int] = (0, 0, 160, 90)
    layers: tuple = ()


def _reachable_shifts(duration):
    # For ceil(8*t/duration) == k, intersect its half-open lower/closed
    # upper interval with integer active ticks. Runtime is independent of D.
    return (0, *(k for k in range(1, 9)
                  if ((k - 1) * duration) // 8 + 1 <= min(duration - 1, k * duration // 8)))


def _has_live_sample(material, duration):
    from nwp_frame_color_resolve import _round_even as rte

    f = material.fog_sixteenths
    tint = (material.tint_r, material.tint_g, material.tint_b)
    fog = (16, 32, 64)
    width = 256 if material.ordinal == 0 else 128
    sx, sy = 512 // width, 256 // width
    # Conservative source bounds cheaply eliminate impossible channels;
    # only the fixed-pixel, same-branch phase comparison can admit a role.
    ranges = ((0, 128), (32, 158), (48, 79))

    def shade(code, mask, c):
        return rte((16 - f) * tint[c] * max(0, code - mask) + 255 * f * fog[c], 4080)

    candidates = {m: tuple(c for c, (low, high) in enumerate(ranges)
                           if shade(low, m, c) != shade(high, m, c)) for m in (0, material.mask)}
    if not any(candidates.values()):
        return False

    shifts = _reachable_shifts(duration)

    def producer(c, x, y, shift):
        if c == 0:
            return 255 if x == shift else 0
        if c == 1:
            return 32 + (3 * x + 5 * y + 11 * shift) % 127
        return 48 + ((x // 8 + 2 * (y // 8) + 7 * shift) & 31)

    for y in range(90):
        v = (2 * y + 1 + 45 * material.uv_v_quarters) % 180
        py = (v * width // 180) * sy
        for x in range(80):
            u = (2 * x + 1 + 40 * material.uv_u_quarters) % 160
            px = (u * width // 160) * sx + sx // 2 - 1
            mask = material.mask if u >= 40 and v >= 90 else 0
            for c in candidates[mask]:
                initial = None
                for shift in shifts:
                    total = sum(producer(c, px + dx, py + dy, shift)
                                for dy in range(sy) for dx in (0, 1))
                    value = shade(rte(total, 2 * sy), mask, c)
                    if initial is None:
                        initial = value
                    elif value != initial:
                        return True
    return False


def read(document):
    import nwp_package as nwp
    settings = document.settings
    if (document.profile_id != nwp.COMMON_PROFILE_ID
            or document.requirements_digest != nwp.COMMON_REQUIREMENTS_DIGEST
            or str(settings.get("nw06_output_width")) != "160"
            or str(settings.get("nw06_output_height")) != "90"
            or any(str(settings.get(key, want)) != str(want) for key, want in _CLOCK.items())
            or any(key in settings for key in ("nw05_output_width", "nw05_output_height"))):
        raise ValueError("frame-color source requires Common, a 160x90 receiver, two slots and frame step 1/1")
    nodes = document.nodes
    if len(nodes) != 7:
        raise ValueError("frame-color source requires exactly one closed producer, two ordered views and one receiver")
    presents = [node for node in nodes.values() if node.operator_id == PRESENT]
    if len(presents) != 1:
        raise ValueError("frame-color source requires exactly one Present")
    present = presents[0]
    if (present.version != "1.0.0" or present.frequency != "frame" or present.residency != "gpu"
            or present.history is not None or present.params or set(present.inputs) != {"image"}):
        raise ValueError("invalid frame-color Present")
    used = {present.node_id}

    def follow(consumer, port, operator, *, shared=False):
        link = consumer.inputs.get(port)
        node = nodes.get(link[0]) if link else None
        if node is None or node.operator_id != operator or link[1] != SPECS[operator][0]:
            raise ValueError(f"{consumer.node_id}.{port}: expected owned {operator}@1.0.0")
        if not shared and node.node_id in used:
            raise ValueError(f"{consumer.node_id}.{port}: alias in the ordered frame-color roles")
        used.add(node.node_id)
        return node, values(node)

    bank, _ = follow(present, "image", BANK)
    producer = None
    materials = []
    for ordinal in range(2):
        material, fields = follow(bank, f"material{ordinal}", MATERIAL)
        view, selector = follow(material, "view", RESOLVE)
        source, phase = follow(view, "image", SOURCE, shared=True)
        if fields["ordinal"] != ordinal or selector["ordinal"] != ordinal:
            raise ValueError("frame-color receiver must bind its own ordered view")
        if producer is not None and source.node_id != producer:
            raise ValueError("both frame-color resolves must read the same live producer")
        producer = source.node_id
        materials.append(Material(material.node_id, view.node_id, **fields))
    if used != set(nodes):
        raise ValueError("unowned or mixed frame-color node")
    duration = phase["duration_ticks"]
    for material in materials:
        if not _has_live_sample(material, duration):
            raise ValueError(f"{material.node_id}: no receiver pixel responds to two reachable active phases")
    return Source(producer, bank.node_id, present.node_id, duration, tuple(materials))


_VERTEX = """
struct VertexIn { float3 pos:POSITION; float3 normal:NORMAL; float2 uv:TEXCOORD0; };
struct VertexOut { float4 pos:SV_Position; float2 uv:TEXCOORD0; };
"""


def _vertex(entry, ordinal=None):
    x = "i.pos.x" if ordinal is None else f"i.pos.x*0.5+{('-0.5', '0.5')[ordinal]}"
    return _VERTEX + f"""
VertexOut {entry}(VertexIn i) {{
    VertexOut o;
    o.pos = float4({x}, i.pos.y, 0.5, 1.0);
    o.uv = i.uv;
    return o;
}}
"""


_MESH = """
RWByteAddressBuffer Vertices : register(u1);
RWByteAddressBuffer Indices : register(u2);
[numthreads(1,1,1)] void FrameColorMeshCS() {
    Vertices.Store4(0, asuint(float4(-1, 1, 0, 0)));
    Vertices.Store4(16, asuint(float4(0, 1, 0, 0)));
    Vertices.Store4(32, asuint(float4(3, 1, 0, 0)));
    Vertices.Store4(48, asuint(float4(0, 1, 2, 0)));
    Vertices.Store4(64, asuint(float4(-1, -3, 0, 0)));
    Vertices.Store4(80, asuint(float4(0, 1, 0, 2)));
    Indices.Store3(0, uint3(0, 1, 2));
}
"""
_ARGUMENTS = """
RWByteAddressBuffer Args : register(u4);
[numthreads(1,1,1)] void FrameColorArgsCS() {
    Args.Store4(0, uint4(3, 1, 0, 0));
    Args.Store(16, 0u);
}
"""


def _producer(duration):
    # Use ceil(8 * Tick / duration), including the top phase code 8 at
    # sufficiently late active ticks, then gate at the exclusive endpoint.
    # Comparing against reversed-domain thresholds avoids uint overflow.
    thresholds = " + ".join(f"uint(remainder >= {(k*duration+7)//8}u)" for k in range(1, 9))
    return _VERTEX + f"""
cbuffer RasterTime:register(b0) {{ uint Tick; }};
float4 FrameColorProducerPS(VertexOut i):SV_Target {{
    if (Tick >= {duration}u) return float4(0, 0, 0, 1);
    uint remainder = {duration}u - Tick;
    uint shift = 8u - ({thresholds});
    uint2 p = uint2(i.pos.xy);
    uint3 code = uint3((p.x == shift) ? 255u : 0u,
        32u + ((3u*p.x + 5u*p.y + 11u*shift) % 127u),
        48u + (((p.x/8u) + 2u*(p.y/8u) + 7u*shift) & 31u));
    return float4(float3(code)/255.0, 1);
}}
"""


def _resolve(width, height):
    sx, sy = 512//width, 256//height
    nx, ny = min(2, sx), min(2, sy)
    ox, oy = (sx//2-1 if nx == 2 else 0), (sy//2-1 if ny == 2 else 0)
    taps = "\n".join(f"    total += uint4(round(Source.Load(int3(first+uint2({dx},{dy}),0))*255.0));"
                     for dy in range(ny) for dx in range(nx))
    up = ", ".join(f"RoundUp(q.{c}, r.{c}, count)" for c in "xyzw")
    return _VERTEX + f"""
Texture2D<float4> Source:register(t0);
uint RoundUp(uint q, uint r, uint count) {{
    return uint(r > count || (r == count && (q & 1u) != 0u));
}}
float4 ResolvePS(VertexOut i):SV_Target {{
    uint2 first = uint2(i.pos.xy)*uint2({sx},{sy})+uint2({ox},{oy});
    uint4 total = 0;
{taps}
    uint count = {nx*ny}u;
    uint4 q = total / count;
    uint4 r = (total % count) * 2u;
    q += uint4({up});
    return float4(q)/255.0;
}}
"""


def _material(mat):
    return _VERTEX + f"""
Texture2D<float4> View:register(t0);
uint ToUNorm8(uint n) {{
    uint q=n/4080u, r=n%4080u;
    return q+uint(r>2040u || (r==2040u && (q&1u)!=0u));
}}
float4 FrameColorMaterialPS(VertexOut i):SV_Target {{
    if (any(i.uv < 0.0) || any(i.uv >= 1.0)) discard;
    // Recover the authored odd pixel-center lattice from interpolated UV0.
    int2 lattice = int2(round(i.uv*float2(160,180)))+int2({40*mat.uv_u_quarters},{45*mat.uv_v_quarters});
    int2 wrapped = ((lattice%int2(160,180))+int2(160,180))%int2(160,180);
    uint w, h; View.GetDimensions(w, h);
    uint2 pixel = uint2(wrapped)*uint2(w,h)/uint2(160,180);
    uint3 sampleCode = uint3(round(View.Load(int3(pixel,0)).rgb*255.0));
    uint maskCode = (wrapped.x>=40 && wrapped.y>=90) ? {mat.mask}u : 0u;
    uint3 surface = uint3(max(int3(sampleCode)-int(maskCode), int3(0,0,0)))
                    *uint3({mat.tint_r},{mat.tint_g},{mat.tint_b});
    uint fog = {mat.fog_sixteenths}u;
    uint3 total = (16u-fog)*surface+(255u*fog)*uint3(16,32,64);
    return float4(float3(ToUNorm8(total.x),ToUNorm8(total.y),ToUNorm8(total.z))/255.0,1);
}}
"""


def direct_frame(leaf):
    from nwp_frame_color_resolve import _op
    return (*leaf.frame_body, _op("frame.present", ("resource_ref", leaf.output_id)))


def lower_program(document, extent=None):
    """Emit the real shared NW06 source plan. Package consumers must refuse it."""
    import struct
    import nw03_compiler as compiler
    import nwp_package as nwp
    import nwp_raster as raster
    import nwp_frame_color_resolve as wire
    from nw06_export import _root_signature
    from nw06_raster import RasterLeafProgram, RasterShader
    from nw06_raster_shaders import output

    source = read(document)
    if extent is not None and tuple(extent) != (source.width, source.height):
        raise ValueError("frame-color source does not relocate or resize its receiver")
    O, refs = wire._op, wire._refs
    R, U, G, S = "resource_ref", "u32", "root_signature_ref", "shader_ref"
    generate = "compute.nw06.generate"
    rows = (wire.ResolveRow(0,10,512,256,20,21,256,256,30,31,40,50,60,61),
            wire.ResolveRow(1,10,512,256,22,23,128,128,32,33,40,51,60,61))
    args = (70, rows[0].args, rows[1].args, 71, 72)

    def buffer(i, name, size, fmt, usage, family, slot):
        return nwp.ResourceDescriptor(i,name,"buffer",fmt,usage,family,slot,size_bytes=size)

    def attachments(c, d, w, h, family, slot):
        return tuple(nwp.ResourceDescriptor(i,name,"texture2d",fmt,usage,family,slot,
                    width=w,height=h,size_bytes=w*h*4)
                    for i,name,fmt,usage in ((c,"color",wire.RGBA8,"rtv_srv"),(d,"depth",wire.D32,"dsv")))

    resources = (buffer(1,"params",64,wire.FLOAT4,"cbv",compiler.PASS_FAMILY,0),
        buffer(2,"output",source.width*source.height*16,wire.UINT,"uav",compiler.PASS_FAMILY,0),
        buffer(60,"vertices",96,wire.FLOAT4,"uav",generate,1),
        buffer(61,"indices",12,wire.UINT,"uav",generate,2),
        *attachments(10,11,512,256,raster.SURFACE,0),
        *attachments(12,13,source.width,source.height,raster.SURFACE,0),
        *(r for row in rows for r in attachments(row.color,row.depth,row.dst_w,row.dst_h,wire.FAMILY,row.ordinal)),
        *(buffer(i,"args",20,wire.UINT,"uav",generate,4) for i in args))

    def root(i, family, spec):
        return _root_signature(i,family,tuple((n,k,s,0,j) for j,(n,k,s) in enumerate(spec)),
                               constant_dwords={"time": 1},flags=int(family.startswith("graphics.")))

    roots = (root(40,wire.FAMILY,(("source_color","srv",0),)),
             root(41,raster.SURFACE,(("time","cbv",0),)),
             root(42,raster.SURFACE,(("image0","srv",0),)),
             root(43,raster.OUTPUT,(("time","cbv",0),("color","srv",0),("output","uav",0))),
             root(44,generate,(("vertices","uav",1),("indices","uav",2))),
             root(45,generate,(("args","uav",4),)))
    by_root = {r.root_signature_id: r for r in roots}

    def role(sid, rid, entry, stage, hlsl, owner, threads=(1,1,1)):
        generated = compiler.GeneratedShader(f"nw06.frame-color.{sid}",entry,stage,
            by_root[rid].family,hlsl,(),"",(owner,),threads,
            execution_root=owner,execution_order=sid,unfused=True)
        return RasterShader(sid,rid,generated)

    shaders = [role(46,44,"FrameColorMeshCS","cs_6_0",_MESH,source.bank_id),
               role(47,45,"FrameColorArgsCS","cs_6_0",_ARGUMENTS,source.bank_id),
               role(48,43,"RasterOutputCS","cs_6_0",output(source),source.present_id,(8,8,1)),
               role(34,41,"FrameColorProducerVS","vs_6_0",_vertex("FrameColorProducerVS"),source.source_id),
               role(35,41,"FrameColorProducerPS","ps_6_0",_producer(source.duration),source.source_id)]
    for row, material in zip(rows,source.materials,strict=True):
        shaders += [role(row.vs,40,"ResolveVS","vs_6_0",_vertex("ResolveVS"),material.resolve_id),
                    role(row.ps,40,"ResolvePS","ps_6_0",_resolve(row.dst_w,row.dst_h),material.resolve_id),
                    role(36+2*row.ordinal,42,"FrameColorMaterialVS","vs_6_0",
                         _vertex("FrameColorMaterialVS",row.ordinal),material.node_id),
                    role(37+2*row.ordinal,42,"FrameColorMaterialPS","ps_6_0",_material(material),material.node_id)]

    def table(phase, slot, resource):
        return O(phase+".set_descriptor_table",(U,slot),("string",wire.HEAP),(R,resource))
    def pso(vs,ps,rid,color,depth,state):
        return O("init.create_graphics_pipeline_state",*refs(S,vs,ps),(G,rid),*refs(R,color,depth),(U,state))
    initialization = [O("init.create_resource",(R,r.resource_id)) for r in sorted(resources,key=lambda r:r.resource_id)]
    initialization += [O("init.create_root_signature",(G,r.root_signature_id)) for r in roots]
    initialization += [O("init.create_pipeline",(S,sid),(G,rid)) for sid,rid in ((46,44),(47,45),(48,43))]
    initialization += [pso(34,35,41,10,11,0x2c), *(wire._pipeline(row) for row in rows),
                       pso(36,37,42,12,13,0x2c), pso(38,39,42,12,13,0x2c)]
    initialization += [O("init.set_root_signature",(G,44)),table("init",0,60),table("init",1,61),
                       O("init.dispatch",*refs(U,1,1,1),(S,46))]
    for rid in args:
        initialization += [O("init.set_root_signature",(G,45)),table("init",0,rid),
                           O("init.dispatch",*refs(U,1,1,1),(S,47))]

    def targets(color,depth,w,h):
        return (O("frame.set_render_targets",*refs(R,color,depth)),
                O("frame.set_viewport_scissor",*refs(U,0,0,w,h)),
                O("frame.set_indexed_mesh",*refs(R,60,61)))
    def draw(vs,resource):
        return (O("frame.set_graphics_pipeline",(S,vs)),
                O("frame.execute_indirect",(R,resource),(U,1)))
    frame = [O("frame.set_timeline",(U,1),("u64",0)),*targets(10,11,512,256),
             O("frame.set_graphics_root_signature",(G,41)),
             O("frame.set_graphics_root_constants",(U,0),(R,1),(U,1)),*draw(34,70),
             *wire._frame_resolves(*rows),*targets(12,13,source.width,source.height),
             O("frame.set_graphics_root_signature",(G,42))]
    for row in rows:
        frame += [wire._table(0,row.color),*draw(36+2*row.ordinal,71+row.ordinal)]
    frame += [O("frame.barrier",(U,7),(R,12)), O("frame.set_root_signature",(G,43)),
              O("frame.set_root_constants",(U,0),(R,1),(U,1)),
              table("frame",1,12),table("frame",2,2), O("frame.barrier",(U,4),(R,2)),
              O("frame.dispatch",*refs(U,20,12,1),(S,48))]
    parameters = tuple(nwp.ParameterRecord(idx,name,"uint",phase,1,struct.pack("<I",val))
                       for idx,name,phase,val in ((1,"time","frame",0),
                       (3,"nw06.timeline.duration_ticks","frame",source.duration),
                       (4,"nw05.present.width","initialization",source.width),
                       (5,"nw05.present.height","initialization",source.height)))
    return RasterLeafProgram(resources,parameters,roots,tuple(shaders),tuple(initialization),tuple(frame),source.duration)
