"""Typed stateless raster source admission and procedural lowering.

The source is an ordinary editable graph.  Derived CPU geometry is used only
for finite admission and reference checks; GPU initialization owns rendering
vertices and images.  No original bitmap, font, mesh payload or player fork.
"""
from dataclasses import dataclass
import json
import math
import re
import struct

import film_screen_layers
import nw06_raster_contract as contract
import nw06_raster_mesh as mesh


def fail(label, message):
    raise ValueError(f"raster {label}: {message}")


def object_exact(raw, required, label, optional=()):
    if type(raw) is not dict or set(raw)-set(required)-set(optional) or set(required)-set(raw):
        fail(label, "expected fields " + ", ".join(required) + ("; optional " + ", ".join(optional) if optional else ""))
    return raw


def integer(raw, low, high, label):
    if type(raw) is not int or not low <= raw <= high: fail(label, f"expected integer in [{low},{high}]")
    return raw


def f32(raw, low, high, label):
    if type(raw) not in (int, float): fail(label, "expected number")
    try: value = struct.unpack("<f", struct.pack("<f", raw))[0]
    except (OverflowError, struct.error): fail(label, "outside binary32")
    if not math.isfinite(value) or (value and abs(value) < 2**-126):
        fail(label, "expected zero or finite normal binary32")
    if not low <= value <= high: fail(label, f"packed value outside [{low},{high}]")
    return 0. if value == 0 else value


def vector(raw, size, low, high, label, integers=False):
    if type(raw) not in (list, tuple) or len(raw) != size: fail(label, f"expected {size} components")
    fn = integer if integers else f32
    return tuple(fn(x, low, high, f"{label}[{i}]") for i, x in enumerate(raw))


def strict_json(text, label):
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out: fail(label, f"duplicate key {key}")
            out[key] = value
        return out
    try: return json.loads(text, object_pairs_hook=pairs, parse_constant=lambda x: fail(label, f"nonfinite {x}"))
    except (json.JSONDecodeError, RecursionError) as exc: fail(label, f"invalid JSON: {exc}")


def _tokens(node, name):
    return [word for token in node.params[name] for word in re.split(r"[,\s]+", token) if word]


def node_values(node):
    """Strict flat descriptor validation shared by CLI, editor and lowering."""
    spec = contract.OPERATORS[node.operator_id][3]
    optional = contract.OPTIONAL_PARAMETERS.get(node.operator_id, ())
    object_exact(node.params, tuple(k for k in spec if k not in optional), node.node_id, optional)
    if node.operator_id in contract.INITIALIZATION_ONLY and node.frequency != "initialization":
        fail(node.node_id, "recipe must be initialization-only")
    if node.frequency not in ("initialization", "frame"): fail(node.node_id, "unsupported frequency")
    values = {}
    for name in node.params:
        typ, label = spec[name], node.node_id + "." + name
        tokens = _tokens(node, name)
        if typ in ("string", "enum"):
            if len(node.params[name]) != 1: fail(label, "expected one quoted value")
            values[name] = node.params[name][0]
        elif typ.startswith("int"):
            size = int(typ[3:]) if typ[3:] else 1
            if len(tokens) != size or any(not re.fullmatch(r"-?(0|[1-9][0-9]*)", t) for t in tokens):
                fail(label, "expected decimal integer components")
            packed = tuple(int(t) for t in tokens)
            values[name] = packed if size != 1 else packed[0]
        else:
            size = int(typ[3:]) if typ.startswith("vec") else 1
            if len(tokens) != size: fail(label, f"expected {size} components")
            try: packed = tuple(float(t) for t in tokens)
            except ValueError: fail(label, "expected numeric components")
            values[name] = packed if size != 1 else packed[0]
    return values


def _rgb(value, label): return vector(value, 3, 0, 1, label)
def _rgba(value, label): return vector(value, 4, 0, 255, label, True)


def texture_recipe(raw, label):
    object_exact(raw, ("version", "width", "height", "base_rgba8", "layers"), label)
    integer(raw["version"], 1, 1, label+".version")
    w, h = (integer(raw[x], 2, 256, label+"."+x) for x in ("width", "height"))
    if w & (w-1) or h & (h-1): fail(label, "texture axes must be powers of two")
    base = _rgba(raw["base_rgba8"], label+".base_rgba8")
    if type(raw["layers"]) is not list or not 1 <= len(raw["layers"]) <= 8:
        fail(label, "expected one to eight image layers")
    layers = []
    for i, row in enumerate(raw["layers"]):
        at = f"{label}.layers[{i}]"
        if type(row) is not dict: fail(at, "expected object")
        if row.get("type") == "glow_rect":
            object_exact(row, ("type", "center", "radius", "half_size", "rgba8", "alpha", "power"), at)
            power = f32(row["power"], 0, 4, at+".power")
            if power and power < 2**-16: fail(at, "nonzero power below 2^-16")
            layers.append(dict(type="glow_rect", center=vector(row["center"], 2, -2, 2, at+".center"),
                               radius=vector(row["radius"], 2, 0, 4, at+".radius"),
                               half_size=vector(row["half_size"], 2, 0, 2, at+".half_size"),
                               rgba8=_rgba(row["rgba8"], at+".rgba8"),
                               alpha=f32(row["alpha"], 0, 1, at+".alpha"), power=power))
        elif row.get("type") == "glyph_outline":
            object_exact(row, ("type", "rgba8", "contours_q16", "placements"), at)
            glyphs = row["contours_q16"]
            if type(glyphs) is not dict or not 1 <= len(glyphs) <= 8: fail(at, "expected one to eight glyph outlines")
            clean = {}
            for name, contours in glyphs.items():
                if not re.fullmatch(r"[A-Za-z0-9]", name) or type(contours) is not list or not contours:
                    fail(at, "invalid glyph identifier/contours")
                edges = []
                for contour in contours:
                    if type(contour) is not list or not 3 <= len(contour) <= 64: fail(at, "invalid polygon contour")
                    points = [vector(p, 2, -65536, 65536, at+".point", True) for p in contour]
                    edges.extend((a, b) for a, b in zip(points, points[1:]+points[:1]) if a != b)
                if not 3 <= len(edges) <= 64: fail(at, "glyph must have three to 64 nonzero edges")
                clean[name] = tuple(edges)
            placements = row["placements"]
            if type(placements) is not list or not 1 <= len(placements) <= 8: fail(at, "expected one to eight placements")
            placed = []
            for p in placements:
                object_exact(p, ("glyph", "origin_q16", "scale_q16"), at+".placement")
                if p["glyph"] not in clean: fail(at, "undefined glyph")
                origin = vector(p["origin_q16"], 2, -1048576, 1048576, at+".origin", True)
                scale = vector(p["scale_q16"], 2, -1048576, 1048576, at+".scale", True)
                edges = []
                for edge in clean[p["glyph"]]:
                    converted = tuple(tuple((origin[k]+(v[k]*scale[k]//65536))*(w,h)[k] for k in range(2)) for v in edge)
                    if max(abs(x) for v in converted for x in v) > 4096*65536: fail(at, "glyph endpoint outside pixel Q16 domain")
                    if converted[0] != converted[1]: edges.append(converted)
                if len(edges) < 3: fail(at, "degenerate glyph placement")
                placed.append(tuple(edges))
            layers.append(dict(type="glyph_outline", rgba8=_rgba(row["rgba8"], at+".rgba8"), edges=tuple(placed)))
        else: fail(at, "unsupported layer type")
    return dict(width=w, height=h, base_rgba8=base, layers=tuple(layers))


def transforms(raw, duration, label):
    object_exact(raw, ("version", "clock", "stages"), label)
    integer(raw["version"], 1, 1, label+".version")
    clock = object_exact(raw["clock"], ("numerator", "denominator", "samples_per_beat", "event_beats"), label+".clock")
    clock = {k: integer(v, 1, 256 if k == "event_beats" else 65535, label+".clock."+k) for k,v in clock.items()}
    if math.gcd(clock["numerator"], clock["denominator"]) != 1: fail(label, "source-clock ratio must be reduced")
    if duration*clock["numerator"]//clock["denominator"] > clock["samples_per_beat"]*clock["event_beats"]:
        fail(label, "duration extends beyond source event")
    stages = raw["stages"]
    if type(stages) is not list or not 1 <= len(stages) <= 3: fail(label, "expected one to three SRT stages")
    result, tracks = [], 0
    for i, row in enumerate(stages):
        at = f"{label}.stages[{i}]"
        object_exact(row, ("scale", "rotation_turns", "translation"), at, ("x_scale_track",))
        scale = vector(row["scale"], 3, -32, 32, at+".scale")
        if any(abs(x) < .125 for x in scale): fail(at, "scale magnitude below 1/8")
        stage = dict(scale=scale, rotation_turns=vector(row["rotation_turns"], 3, -16, 16, at+".rotation"),
                     translation=vector(row["translation"], 3, -64, 64, at+".translation"))
        if "x_scale_track" in row:
            tracks += 1
            track = object_exact(row["x_scale_track"], ("start_q16", "end_q16", "offset_start", "offset_end"), at+".track")
            a,b = (integer(track[k], 0, 65536, at+".track."+k) for k in ("start_q16", "end_q16"))
            if a >= b: fail(at, "track endpoints must increase")
            offsets = tuple(f32(track[k], -64, 64, at+".track."+k) for k in ("offset_start", "offset_end"))
            endpoints = [f32(scale[0]+x, -32, 32, at+".tracked_scale") for x in offsets]
            if min(abs(x) for x in endpoints) < .125 or endpoints[0]*endpoints[1] <= 0:
                fail(at, "scale track crosses the singular domain")
            stage["x_scale_track"] = (a,b,*offsets)
        result.append(stage)
    if tracks > 1: fail(label, "only one X-scale track is admitted")
    return clock, tuple(result)


def rotation(angles, turns=True):
    a = tuple(x*(2*math.pi if turns else 1) for x in angles)
    sx,sy,sz = map(math.sin,a); cx,cy,cz = map(math.cos,a)
    return tuple(tuple(f32(x,-65536,65536,"rotation coefficient") for x in r) for r in (
        (cy*cz, cy*sz, -sy), (-cx*sz+sx*sy*cz, cx*cz+sx*sy*sz, sx*cy),
        (sx*sz+cx*sy*cz, -sx*cz+cx*sy*sz, cx*cy)))


def transform_point(p, row, phase):
    scale = list(row["scale"])
    if "x_scale_track" in row:
        a,b,x,y = row["x_scale_track"]
        q = min(1., max(0., (phase*65536-a)/(b-a)))
        scale[0] += x+(y-x)*q
    rot = rotation(row["rotation_turns"])
    out = []
    for k in range(3):
        products = [p[j]*scale[j]*rot[j][k] for j in range(3)]
        if max(map(abs, products)) > 2**24: fail("SRT", "matrix product exceeds 2^24")
        value = row["translation"][k]
        for x in products:
            value += x
            if abs(value) > 2**26: fail("SRT", "partial sum exceeds 2^26")
        out.append(value)
    return tuple(out)


@dataclass(frozen=True)
class RasterScene:
    node_id: str
    source_nodes: tuple
    width: int
    height: int
    duration: int
    aspect: tuple
    tessellation: tuple
    mesh_scale: tuple
    mesh_translation: tuple
    iterations: int
    alpha: float
    grid: tuple
    levels: tuple
    textures: tuple
    stages: tuple
    clock: dict
    camera: dict
    light: dict
    passes: tuple
    layers: tuple

    @property
    def viewport(self):
        a,b = self.aspect
        w = min(self.width, self.height*a//b)
        h = min(self.height, self.width*b//a)
        return ((self.width-w)//2, (self.height-h)//2, w, h)

    def source_time(self, tick):
        tick = min(integer(tick, 0, 0xffffffff, "tick"), self.duration)
        n,d,s,b = (self.clock[x] for x in ("numerator","denominator","samples_per_beat","event_beats"))
        sample = tick//d*n+(tick%d*n)//d
        beat = sample//s*65536+(sample%s*65536)//s
        return sample, beat//b


def _admit_geometry(scene):
    camrot = rotation(scene.camera["euler_radians"], False)
    ends = []
    for phase in (0.,1.):
        world = []
        for p in scene.levels[-1].positions:
            for stage in scene.stages:
                p = transform_point(p, stage, phase)
                if max(map(abs,p)) > 128: fail("scene", "intermediate position outside [-128,128]")
            world.append(p)
            delta = mesh.sub(p, scene.camera["position"])
            view = tuple(mesh.dot(delta,r) for r in camrot)
            if max(map(abs,view)) > 128: fail("camera", "view position outside [-128,128]")
            for pas in scene.passes:
                if pas["coordinates"] == "camera_position":
                    uv = transform_point(view, dict(scale=pas["uv_scale"], rotation_turns=pas["uv_rotation"], translation=pas["uv_translation"]), 0)
                    if max(map(abs,uv)) > 1024: fail("UV", "position projection exceeds 1024")
        ends.append(world)
    for a,b in zip(*ends,strict=True):
        delta, direction = mesh.sub(a,scene.light["position"]), mesh.sub(b,a)
        dd=mesh.dot(direction,direction)
        t=min(1.,max(0.,-mesh.dot(delta,direction)/dd)) if dd else 0.
        nearest=mesh.add(delta,mesh.mul(direction,t))
        if mesh.dot(nearest,nearest) < .125**2: fail("light", "continuous vertex distance below 1/8")


def read(document):
    """Read exactly one presented, fully reached stateless raster closure."""
    nodes=document.nodes
    presents=[n for n in nodes.values() if n.operator_id=="nw.render.present"]
    if len(presents)!=1: fail("closure", "expected one Present")
    reached=set()
    def visit(node):
        if node.node_id in reached: return
        reached.add(node.node_id)
        for source,_ in node.inputs.values():
            if source not in nodes: fail(node.node_id,"unknown input source")
            visit(nodes[source])
    visit(presents[0])
    if reached!=set(nodes): fail("closure","dead side producer")
    def source(node, port, op):
        pair=node.inputs.get(port)
        if pair is None or pair[0] not in nodes: fail(node.node_id, "missing "+port)
        n=nodes[pair[0]]
        if n.operator_id!=op or pair[1]!=("image" if op=="nw.render.raster_passes" else "out"):
            fail(node.node_id,"unexpected producer on "+port)
        return n
    render=source(presents[0],"image","nw.render.raster_passes")
    values={n.node_id:node_values(n) for n in nodes.values() if n.operator_id in contract.RASTER_OPERATORS}
    rv=values[render.node_id]
    duration=integer(rv["duration_ticks"],1,0xfffffffe,render.node_id+".duration")
    aspect=vector(rv["content_aspect"],2,1,65535,"content_aspect",True)
    if math.gcd(*aspect)!=1: fail("content_aspect","expected reduced rational")
    width=integer(int(document.settings.get("nw06_output_width","1920")),2,8192,"output width")
    height=integer(int(document.settings.get("nw06_output_height","1080")),2,8192,"output height")
    mg=source(render,"mesh","nw.residency.generate_mesh")
    subdiv=source(mg,"mesh","nw.mesh.subdivide")
    box=source(subdiv,"mesh","nw.mesh.box")
    bv,sv=values[box.node_id],values[subdiv.node_id]
    tess=vector(bv["tessellation"],3,1,16,"tessellation",True)
    scale=vector(bv["scale"],3,-2,2,"mesh.scale")
    if min(map(abs,scale))<.125: fail("mesh.scale","magnitude below 1/8")
    trans=vector(bv["translation"],3,-4,4,"mesh.translation")
    iterations=integer(sv["iterations"],0,2,"iterations"); alpha=f32(sv["alpha"],0,1,"alpha")
    if sv["normals"]!="smooth_sine": fail("normals","expected smooth_sine")
    grid,levels=mesh.derive(tess,scale,trans,iterations,alpha)
    sg=source(render,"scene","nw.residency.generate_instances")
    affine=source(sg,"scene","nw.scene.affine")
    clock,stages=transforms(strict_json(values[affine.node_id]["transforms"],affine.node_id),duration,affine.node_id)
    camera=values[source(render,"camera","nw.camera.fixed").node_id].copy()
    camera["position"]=vector(camera["position"],3,-64,64,"camera.position")
    camera["euler_radians"]=vector(camera["euler_radians"],3,-16*math.pi,16*math.pi,"camera.euler_radians")
    camera["projection_scale"]=vector(camera["projection_scale"],2,.25,8,"camera.projection")
    camera["near"]=f32(camera["near"],.0625,1,"camera.near");camera["far"]=f32(camera["far"],2,1024,"camera.far")
    if camera["far"]<2*camera["near"]: fail("camera","far must be at least twice near")
    light=values[source(render,"light","nw.light.point").node_id].copy()
    light["position"]=vector(light["position"],3,-128,128,"light.position")
    light["range"]=f32(light["range"],.0625,256,"light.range");light["amplitude"]=f32(light["amplitude"],0,4,"light.amplitude")
    light["diffuse"]=_rgb(light["diffuse"],"light.diffuse");light["ambient"]=_rgb(light["ambient"],"light.ambient")
    if tuple(light["attenuation"])!=(1,0,0): fail("light.attenuation","only constant (1,0,0) is supported")
    chain=[];current=source(render,"material","nw.material.raster_pass")
    while True:
        if len(chain)>=2 or current.node_id in {n.node_id for n in chain}: fail("passes","expected one or two acyclic passes")
        chain.append(current)
        if "previous" not in current.inputs: break
        current=source(current,"previous","nw.material.raster_pass")
    textures=[];passes=[]
    for node in reversed(chain):
        pas=values[node.node_id].copy()
        tg=source(node,"texture","nw.residency.generate_texture");tex=source(tg,"texture","nw.texture.layered")
        textures.append(texture_recipe(strict_json(values[tex.node_id]["recipe"],tex.node_id),tex.node_id))
        for key in ("diffuse","ambient","emissive"): pas[key]=_rgb(pas[key],node.node_id+"."+key)
        for key,bound in (("uv_scale",4),("uv_rotation",16),("uv_translation",4)):
            pas[key]=vector(pas[key],3,-bound,bound,node.node_id+"."+key)
        for key,choices in (("coordinates",("camera_normal","camera_position")),("blend",("replace","add")),("depth",("off","read","read_write")),("cull",("back","front","none"))):
            if pas[key] not in choices: fail(node.node_id+"."+key,"unsupported value")
        passes.append(pas)
    layers=film_screen_layers.parse(strict_json(rv["screen_layers"],"screen_layers"),duration) if "screen_layers" in rv else ()
    if len(layers)>1 or any(l.blend!="multiply" for l in layers): fail("screen_layers","at most one multiply layer")
    allowed=contract.RASTER_OPERATORS|{"nw.render.present","nw.residency.generate_mesh","nw.residency.generate_texture","nw.residency.generate_instances"}
    for n in nodes.values():
        if n.operator_id not in allowed or n.history is not None: fail(n.node_id,"unsupported raster closure node")
        if n.operator_id.startswith("nw.residency.") and (n.frequency!="initialization" or n.params):
            fail(n.node_id,"requires parameter-free initialization residency")
    scene=RasterScene(render.node_id,tuple(sorted(nodes)),width,height,duration,aspect,tess,scale,trans,iterations,alpha,grid,levels,tuple(textures),stages,clock,camera,light,tuple(passes),layers)
    if min(scene.viewport[2:])<1: fail("viewport","aspect produces an empty viewport")
    _admit_geometry(scene)
    return scene
