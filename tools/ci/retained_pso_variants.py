"""Diagnostic-only retained recipe representation; no shipping ABI change.

The static arm is the ordinary producer's unchanged HLSL. Transform only its
closed table declarations and reads, after an independent source-word check.
"""
from __future__ import annotations

from copy import deepcopy
import re
import struct
from types import SimpleNamespace

TABLES = (
    ("Scale", "float3", 3), ("Rotation", "float3x3", 9),
    ("Translation", "float3", 3), ("Extra", "float3", 3),
    ("Primitive", "uint4", 4), ("Tessellation", "uint3", 3),
    ("FaceIndex", "uint2", 2), ("Corner", "uint4", 4),
    ("Step", "uint4", 4), ("Placement", "uint3", 3),
    ("TriangleFace", "uint2", 2), ("TriangleCorners", "uint3", 3),
)
MAX_WORDS = 2**22
DECL = re.compile(r"^static const (\w+) (\w+)\[(\d+)\]=\{([^\n]*)\};\n", re.M)


def need(ok, message):
    if not ok:
        raise ValueError(message)


def decode_table(kind, width, count, text):
    """Admit only the exact uint/asfloat constructor grammar of the emitter."""
    if kind == "float3":
        word = r"0x([0-9a-f]{8})u"
        pattern = r"asfloat\(uint3\(" + ",".join([word] * width) + r"\)\)"
    elif kind == "float3x3":
        word = r"asfloat\(0x([0-9a-f]{8})u\)"
        pattern = r"float3x3\(" + ",".join([word] * width) + r"\)"
    else:
        pattern = kind + r"\(" + ",".join([r"(0|[1-9][0-9]*)u"] * width) + r"\)"
    matcher = re.compile(pattern)
    pos, rows = 0, []
    need(0 < count <= MAX_WORDS // width, "invalid recipe table count")
    for i in range(count):
        m = matcher.match(text, pos)
        need(m is not None, "unexpected stock recipe initializer")
        row = tuple(int(x, 16 if kind.startswith("float") else 10) for x in m.groups())
        need(all(0 <= x <= 0xffffffff for x in row), "recipe word overflow")
        rows.append(row)
        pos = m.end()
        if i + 1 < count:
            need(text[pos:pos + 1] == ",", "missing recipe row separator")
            pos += 1
    need(pos == len(text), "unexpected recipe initializer suffix")
    return rows


def emitted_tables(hlsl):
    found = list(DECL.finditer(hlsl))
    need([(m[2], m[1]) for m in found] == [(n, k) for n, k, _ in TABLES],
         "stock recipe declaration inventory differs")
    return {name: decode_table(kind, width, int(m[3]), m[4])
            for (name, kind, width), m in zip(TABLES, found, strict=True)}


def fbits(value):
    return struct.unpack("<I", struct.pack("<f", value))[0]


def expected_tables(scene):
    """Reconstruct words from admitted source/topology, not HLSL or its manifest."""
    import nw06_retained_mesh as mesh
    from nw06_raster import rotation

    recipe = scene.assembly
    out = {name: [] for name, _, _ in TABLES}
    srt_ids = {}

    def transform(value):
        key = tuple(value)
        if key not in srt_ids:
            srt_ids[key] = len(srt_ids)
            out["Scale"].append(tuple(map(fbits, key[:3])))
            out["Rotation"].append(tuple(fbits(x) for row in rotation(key[3:6]) for x in row))
            out["Translation"].append(tuple(map(fbits, key[6:])))
        return srt_ids[key]

    def extra(value):
        i = len(out["Extra"])
        out["Extra"].append(tuple(map(fbits, value)))
        return i

    proto_ids = {}
    for p in recipe["prototypes"]:
        proto_ids[p["id"]] = len(out["Primitive"])
        kind, tess = p["kind"], p["tessellation"]
        out["Primitive"].append(({"box": 0, "grid": 1, "cylinder8": 2}[kind],
                                 len(out["FaceIndex"]), p["flags"], transform(p["srt"])))
        out["Tessellation"].append(tuple(tess))
        rows = []
        if kind != "cylinder8":
            topology = mesh.box(tess) if kind == "box" else mesh.grid(*tess[:2])
            for fi in range(len(topology.faces)):
                points = [topology.positions[i] for i in topology.corners(fi)]
                if kind == "box":
                    side = next(i for i in range(6) if all(abs(q[i//2] - (-.5 if i%2 == 0 else .5)) < 1e-7 for q in points))
                    rows.append(tuple(tuple(round((q[j]+.5)*tess[j]) for j in range(3)) + (side,) for q in points))
                else:
                    cross = mesh.cross(mesh.sub(points[1], points[0]), mesh.sub(points[2], points[0]))
                    rows.append(tuple((round((q[0]+.5)*tess[0]), 0, round((q[2]+.5)*tess[1]), int(cross[1]>=0)) for q in points))
        else:
            for i in range(8):
                j = (i+1)%8
                rows.append(((i,1,0,0),(i,0,0,0),(j,0,0,0),(j,1,0,0)))
            for cap in range(2):
                y, side = 1-cap, cap+1
                for i in range(8):
                    a,b = (i,y,0,side), ((i+1)%8,y,0,side)
                    rows.append(((0,y,1,side), b if cap==0 else a, a if cap==0 else b))
        for row in rows:
            out["FaceIndex"].append((len(out["Corner"]), len(row)))
            out["Corner"].extend((*row, row[0]) if len(row)==3 else row)
    for placement in recipe["placements"]:
        start = len(out["Step"])
        for t in placement["steps"]:
            op = t["op"]
            if op in ("position_srt", "uv_srt"):
                words = (int(op=="uv_srt"), t["mask"], transform(t["srt"]), 0)
            elif op == "select_box":
                words = (2, t["bit"], extra(t["center"]), extra(t["size"]))
            elif op == "drop_faces":
                words = (3, t["mask"], 0, 0)
            elif op == "invert":
                words = (4,0,0,0)
            elif op == "uv_project":
                words = (5,0,transform(t["srt"]),0)
            elif op == "bend":
                words = (6,transform(t["a"]),transform(t["b"]),extra((*t["range"],0)))
            else:
                raise ValueError("unadmitted recipe step")
            out["Step"].append(words)
        out["Placement"].append((proto_ids[placement["prototype"]], start, len(out["Step"])-start))
    if not out["Extra"]:
        out["Extra"].append((0,0,0))
    if not out["Step"]:
        out["Step"].append((3,0,0,0))
    for instance, face, corners in scene.triangles:
        out["TriangleFace"].append((instance, face))
        out["TriangleCorners"].append(tuple(corners))
    return out


def rewrite(hlsl, expected):
    """Return SRV HLSL, tightly packed words and closed offset/stride inventory."""
    tables = emitted_tables(hlsl)
    need(tables == expected, "stock tables differ from independent source words")
    body = DECL.sub("", hlsl)
    packed = bytearray()
    layout = []
    helpers = ["ByteAddressBuffer Recipe : register(t0);\n"]
    for name, kind, width in TABLES:
        rows = tables[name]
        offset, stride = len(packed), width * 4
        need(offset//4 + len(rows)*width <= MAX_WORDS, "recipe buffer exceeds bound")
        for row in rows:
            packed.extend(struct.pack(f"<{width}I", *row))
        layout.append({"name":name,"offset":offset,"stride":stride,"count":len(rows)})
        load = f"Recipe.Load{width}(a)"
        if kind == "float3x3":
            load = "float3x3(" + ",".join(f"asfloat(Recipe.Load(a+{4*i}u))" for i in range(9)) + ")"
        elif kind == "float3":
            load = "asfloat(" + load + ")"
        helpers.append(f"{kind} Load{name}(uint i){{uint a={offset}u+i*{stride}u;return {load};}}\n")
        body, count = re.subn(r"\b" + name + r"\[([^\[\]\n]+)\]", lambda m: "Load"+name+"("+m[1]+")", body)
        need(count and not re.search(r"\b"+name+r"\b", body), "unmatched recipe table use")
    return "".join(helpers)+body, bytes(packed), layout


def generate(scene):
    from nw06_retained_shaders import producer
    static = producer(scene)
    srv, words, layout = rewrite(static, expected_tables(scene))
    return static, srv, words, layout


def neutral_recipe():
    i = [1,1,1,0,0,0,0,0,0]
    def p(id_, kind, tess, flags, srt):
        return dict(id=id_,kind=kind,tessellation=tess,flags=flags,srt=srt)
    def pos(srt,mask=0):
        return dict(op="position_srt",mask=mask,srt=srt)
    def uv(srt):
        return dict(op="uv_srt",mask=0,srt=srt)
    recipe = dict(version=1, transform=i, prototypes=[p(1,"box",[1,1,1],14,[2,1,1.5,0,0,0,0,0,0]),
        p(2,"grid",[2,2,1],1,i),p(3,"cylinder8",[8,1,1],0,i)], placements=[
        dict(prototype=1,material=1,steps=[dict(op="select_box",bit=128,center=[0,1,0],size=[3,.5,2]),
             pos([1,1,1,0,0,0,.125,0,0],128),dict(op="drop_faces",mask=128),
             dict(op="uv_project",srt=[.5,.25,1,0,0,0,.125,-.25,0]),uv([1,1,1,0,0,0,.125,.25,0]),
             dict(op="invert"),pos([1.25,.75,1,.125,.25,0,2,.5,-1])]),
        dict(prototype=2,material=1,steps=[dict(op="bend",a=i,b=[1,1,1,0,0,0,.25,.125,0],range=[-1,1]),
             pos([1,1,1,0,0,.25,-2,1,.5])]),
        dict(prototype=3,material=1,steps=[pos([.75,1.25,1.5,0,.125,0,.5,-1,2]),uv([.5,.75,1,0,0,0,.125,-.125,0])])])
    return deepcopy(recipe)


def admit(raw, material_order):
    """Reuse actual assembly admission and topology/range lowering."""
    import nw06_retained as retained
    import nw06_retained_mesh as mesh
    version = raw["version"]
    a = retained.assembly(raw,version=version)
    faces = mesh.assembly_faces(a,triangle_limit=retained.contract.MAX_V2_PRODUCER_TRIANGLES if version==2 else retained.contract.MAX_PRODUCER_TRIANGLES)
    _, triangles = mesh.assembly_ranges(a,tuple(material_order),faces)
    need(bool(triangles), "empty geometry witness")
    for _,_,face in faces:
        need(all(max(map(abs,mesh.srt(p,a["transform"])))<=128 for p in face.positions)
             and all(max(map(abs,u))<=4096 for u in face.uv), "geometry witness exceeds admitted bounds")
    return SimpleNamespace(assembly=a,triangles=triangles)


def verify_buffer(raw, layout, expected):
    """Independently verify every word and canonical contiguous table extent."""
    need(type(raw) is bytes and len(raw) <= 4*MAX_WORDS and len(raw)%4 == 0, "invalid recipe buffer size")
    need(isinstance(layout,list) and len(layout)==len(TABLES), "invalid recipe layout count")
    cursor = 0
    for (name, _, width), actual in zip(TABLES, layout, strict=True):
        rows = expected[name]
        stride = width*4
        need(len(rows)>0 and actual == dict(name=name,offset=cursor,stride=stride,count=len(rows)), "recipe layout differs")
        end = cursor + len(rows)*stride
        need(end<=len(raw), "recipe table outside buffer")
        observed = list(struct.iter_unpack(f"<{width}I", raw[cursor:end]))
        need(observed==rows, "recipe table words differ: "+name)
        cursor = end
    need(cursor==len(raw), "unowned recipe buffer suffix")


def table_read_shader(word_count):
    need(type(word_count) is int and 0<word_count<=MAX_WORDS, "invalid table read count")
    return ("ByteAddressBuffer Recipe:register(t0);\nRWBuffer<uint> Words:register(u0);\n"
            "[numthreads(64,1,1)]\nvoid ReadRecipeCS(uint3 id:SV_DispatchThreadID){\n"
            f"if(id.x<{word_count}u)Words[id.x]=Recipe.Load(id.x*4u);\n}}\n")
