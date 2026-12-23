"""Typed stateless raster source admission and procedural lowering.

The source is an ordinary editable graph.  Derived CPU geometry is used only
for finite admission and reference checks; GPU initialization owns rendering
vertices and images.  No original bitmap, font, mesh payload or player fork.
"""
from dataclasses import dataclass, replace
import hashlib
import json
import math
import re
import struct

import film_screen_layers
import nw06_raster_contract as contract
import nw06_raster_mesh as mesh
import nw06_raster_projection as projection
import nw06_raster_spatial as spatial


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


def strict_json(text, label, *, parse_float=float, parse_int=int):
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out: fail(label, f"duplicate key {key}")
            out[key] = value
        return out
    try: return json.loads(text, object_pairs_hook=pairs, parse_constant=lambda x: fail(label, f"nonfinite {x}"),
                           parse_float=parse_float, parse_int=parse_int)
    except (json.JSONDecodeError, RecursionError) as exc: fail(label, f"invalid JSON: {exc}")


def _tokens(node, name):
    return [word for token in node.params[name] for word in re.split(r"[,\s]+", token) if word]


def _directional_numbers(raw, size, label):
    # Match the native reader's finite numeric spellings for directional lights.
    # Only vectors split commas; a scalar such as "1," is not one number.
    # Quoted whitespace is retained, just as in ParseDouble/SplitCommaTokens.
    tokens = [part for token in raw for part in token.split(",") if part] if size > 1 else raw
    if len(tokens) != size: fail(label, f"expected {size} components")
    sign = r"[ \t\r\n\v\f]*[+-]?"
    decimal = sign + r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
    hexadecimal = sign + r"0[xX](?:[0-9a-fA-F]+(?:\.[0-9a-fA-F]*)?|\.[0-9a-fA-F]+)(?:[pP][+-]?[0-9]+)?"
    values = []
    for token in tokens:
        try:
            if re.fullmatch(decimal, token): values.append(float(token))
            elif re.fullmatch(hexadecimal, token): values.append(float.fromhex(token))
            else: fail(label, "expected native numeric spelling for zero or finite normal binary32")
        except OverflowError: fail(label, "outside binary32")
    return tuple(values)


def node_values(node):
    """Strict flat descriptor validation shared by CLI, editor and lowering."""
    if node.version not in contract.OPERATOR_VERSIONS.get(node.operator_id, ("1.0.0",)):
        fail(node.node_id, "unsupported operator version")
    descriptor = contract.operator_spec(node)
    spec = descriptor[3]
    directional = node.operator_id == "nw.light.directional" and node.version in ("2.0.0", "3.0.0", "4.0.0")
    if directional and node.inputs:
        fail(node.node_id, f"directional v{node.version[0]} does not accept input ports")
    optional = contract.optional_parameters(node)
    object_exact(node.params, tuple(k for k in spec if k not in optional), node.node_id, optional)
    if node.residency != descriptor[1]:
        fail(node.node_id,"residency differs from the typed operator output")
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
            if directional:
                packed = _directional_numbers(node.params[name], size, label)
            else:
                if len(tokens) != size: fail(label, f"expected {size} components")
                try: packed = tuple(float(t) for t in tokens)
                except ValueError: fail(label, "expected numeric components")
            values[name] = packed if size != 1 else packed[0]
    return values


def _rgb(value, label): return vector(value, 3, 0, 1, label)
def _rgba(value, label): return vector(value, 4, 0, 255, label, True)


def _directional(values):
    """Normalize packed source emission without an overflowing squared length."""
    maximum = float.fromhex("0x1.fffffep+127")
    direction = vector(values["direction"], 3, -maximum, maximum, "light.direction")
    scale = max(map(abs, direction))
    if not scale: fail("light.direction", "expected a nonzero packed direction")
    def derived(value):
        packed = struct.unpack("<f", struct.pack("<f", value))[0]
        return 0. if abs(packed) < 2**-126 else packed
    # R1 uses binary64 for both divisions and the scaled length. Round only
    # the final normalized components; rounding the first division changes
    # even a small ordinary direction such as (1, 1, 6).
    scaled = tuple(v / scale for v in direction)
    length = math.sqrt(sum(v * v for v in scaled))
    return dict(direction=tuple(derived(v / length) for v in scaled),
                color=_rgb(values["color"], "light.color"),
                ambient=_rgb(values["ambient"], "light.ambient"),
                amplitude=f32(values["amplitude"], 0, 4, "light.amplitude"))


def _point_light(values, label):
    point = values.copy()
    point["position"] = vector(point["position"], 3, -128, 128, label+".position")
    point["range"] = f32(point["range"], .0625, 256, label+".range")
    point["amplitude"] = f32(point["amplitude"], 0, 4, label+".amplitude")
    point["diffuse"] = _rgb(point["diffuse"], label+".diffuse")
    point["ambient"] = _rgb(point["ambient"], label+".ambient")
    if "specular" in point:
        point["specular"] = _rgb(point["specular"], label+".specular")
    if tuple(point["attenuation"]) != (1, 0, 0):
        fail(label+".attenuation", "only constant (1,0,0) is supported")
    return point


def _lights(render, nodes, values):
    """Resolve the selected source version's ordered lights."""
    required = contract.operator_spec(render)[2]
    optional = contract.optional_inputs(render)
    object_exact(render.inputs, tuple(k for k in required if k not in optional), render.node_id, optional)
    if render.version in contract.TWO_POINT_VERSIONS:
        label = "raster v7" if render.version == contract.PREFILTER_VERSION else "raster v6"
        lights = []
        for port in ("light", "light_aux"):
            node_id, output = render.inputs[port]
            if output != "out" or nodes[node_id].operator_key != "nw.light.point@2.0.0":
                fail(port, label + " requires a point@2.0.0 producer")
            if port == "light_aux" and node_id == render.inputs["light"][0]:
                fail(port, label + " requires distinct point producers")
            lights.append(_point_light(values[node_id], port))
        return lights[0], None, lights[1], (), ()

    if render.version == contract.TWO_DIRECTIONAL_VERSION:
        directional_pair = []
        for port in ("light", "light_aux"):
            node_id, output = render.inputs[port]
            if output != "out" or nodes[node_id].operator_key != "nw.light.directional@3.0.0":
                fail(port, "raster v8 requires a directional@3.0.0 producer")
            if port == "light_aux" and node_id == render.inputs["light"][0]:
                fail(port, "raster v8 requires distinct directional producers")
            light = _directional(values[node_id])
            light["specular"] = _rgb(values[node_id]["specular"], "light.specular")
            directional_pair.append(light)
        return None, None, None, tuple(directional_pair), ()

    if render.version == contract.ORDERED_LIGHT_VERSION:
        occupied = tuple(port for port in contract.LIGHT_PORTS if port in render.inputs)
        if occupied != contract.LIGHT_PORTS[:len(occupied)]:
            fail(render.node_id, "ordered lights require contiguous inputs")
        ordered = []
        producers = set()
        for port in occupied:
            node_id, output = render.inputs[port]
            node = nodes[node_id]
            if output != "out" or node.operator_key not in ("nw.light.point@2.0.0", "nw.light.directional@3.0.0"):
                fail(port, "raster v9 requires point@2.0.0 or directional@3.0.0")
            if node_id in producers:
                fail(port, "raster v9 requires distinct light producers")
            producers.add(node_id)
            if node.operator_id == "nw.light.point":
                ordered.append(("point", _point_light(values[node_id], port)))
            else:
                light = _directional(values[node_id])
                light["specular"] = _rgb(values[node_id]["specular"], port + ".specular")
                ordered.append(("directional", light))
        return None, None, None, (), tuple(ordered)

    point = directional = None
    grouped = render.version in contract.GROUPED_VERSIONS
    for port in ("light", "light_aux"):
        if port not in render.inputs: continue
        node_id, output = render.inputs[port]
        node = nodes[node_id]
        if output != "out": fail(port, "expected light output")
        if node.operator_id == "nw.light.point" and (node.version == "1.0.0" or (grouped and node.version == "2.0.0")):
            if point is not None: fail(port, "duplicate point light")
            point = _point_light(values[node_id], "light")
        elif (render.version in ("2.0.0", "3.0.0", *contract.GROUPED_VERSIONS) and node.operator_id == "nw.light.directional"
              and (node.version == "2.0.0" or (grouped and node.version == "3.0.0"))):
            if directional is not None: fail(port, "duplicate directional light")
            directional = _directional(values[node_id])
            if "specular" in values[node_id]:
                directional["specular"] = _rgb(values[node_id]["specular"], "light.specular")
        else:
            fail(render.node_id, "unexpected producer on " + port)
    return point, directional, None, (), ()


def texture_recipe(raw, label, *, glow_alpha_max=1):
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
                               alpha=f32(row["alpha"], 0, glow_alpha_max, at+".alpha"), power=power))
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
            placed, bounds = [], []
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
                # Conservative half-open pixel bounds, clipped to the image.
                # A sample outside this box cannot cross the placed outline.
                points = [v for edge in edges for v in edge]
                bounds.append(tuple(max(0, min((w,h)[k], min(v[k] for v in points)//65536)) for k in range(2)) +
                              tuple(max(0, min((w,h)[k], -(-max(v[k] for v in points)//65536))) for k in range(2)))
            layers.append(dict(type="glyph_outline", rgba8=_rgba(row["rgba8"], at+".rgba8"),
                               edges=tuple(placed), pixel_bounds=tuple(bounds)))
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
    light: dict | None
    passes: tuple
    layers: tuple
    directional: dict | None = None
    rgb_filter: spatial.Recipe | None = None
    primary: object | None = None
    light_aux: dict | None = None
    directional_pair: tuple[dict, ...] = ()
    ordered_lights: tuple[tuple[str, dict], ...] = ()
    generated_groups: tuple = ()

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
    from nw06_raster_motion import view_radius

    moving_camera = "look_at" in scene.camera
    camrot = None if moving_camera else rotation(scene.camera["euler_radians"], False)
    ends = []
    for phase in (0.,1.):
        world = []
        for p in scene.levels[-1].positions:
            for stage in scene.stages:
                p = transform_point(p, stage, phase)
                if max(map(abs,p)) > 128: fail("scene", "intermediate position outside [-128,128]")
            world.append(p)
            if moving_camera:
                camera_radius = view_radius(scene.camera, p)
                if camera_radius > 128: fail("camera", "tracked view position outside [-128,128]")
            else:
                delta = mesh.sub(p, scene.camera["position"])
                view = tuple(mesh.dot(delta,r) for r in camrot)
                if max(map(abs,view)) > 128: fail("camera", "view position outside [-128,128]")
            for pas in scene.passes:
                if pas["coordinates"] == "camera_position":
                    translation = pas["uv_translation"]
                    extrema = (translation,)
                    if projection.FIELD in pas:
                        track = pas[projection.FIELD]
                        extrema += tuple((value / projection.Q, *translation[1:])
                                         for value in (track.start_q16, track.end_q16))
                    for shift in extrema:
                        if moving_camera:
                            uv_radius = camera_radius * max(map(abs, pas["uv_scale"])) * (1 + 2**-16) + math.hypot(*shift)
                            if uv_radius > 1024: fail("UV", "position projection exceeds 1024")
                        else:
                            uv = transform_point(view, dict(scale=pas["uv_scale"], rotation_turns=pas["uv_rotation"], translation=shift), 0)
                            if max(map(abs,uv)) > 1024: fail("UV", "position projection exceeds 1024")
        ends.append(world)
    points = [("light", scene.light), ("light_aux", scene.light_aux)]
    points.extend((port, light) for port, (kind, light) in zip(contract.LIGHT_PORTS, scene.ordered_lights)
                  if kind == "point")
    for label, point in points:
        if point is None:
            continue
        for a,b in zip(*ends,strict=True):
            delta, direction = mesh.sub(a,point["position"]), mesh.sub(b,a)
            dd=mesh.dot(direction,direction)
            t=min(1.,max(0.,-mesh.dot(delta,direction)/dd)) if dd else 0.
            nearest=mesh.add(delta,mesh.mul(direction,t))
            if mesh.dot(nearest,nearest) < .125**2: fail(label, "continuous vertex distance below 1/8")


def effective_render_extent(document):
    """The closed raster leaf shares ordinary NW07/NW06/NW05 precedence.

    Its bitmap recipes are independent of render size. Unlike the legacy
    NW06 noise-texture closure, it contains no nw.texture dimensions to use
    as a fallback. Missing output settings therefore retain NW05's 256².
    """
    import nw03_compiler as compiler
    settings = compiler.normalise_nw06_settings(document.settings)
    def dimension(name, default):
        try:
            value = float(str(settings.get(name, default)).strip())
        except ValueError:
            return default
        return max(1, min(8192, int(value))) if math.isfinite(value) and value.is_integer() else default
    if any(key in settings for key in ("nw07_output_width", "nw07_output_height")):
        return dimension("nw07_output_width", 1920), dimension("nw07_output_height", 1080)
    if "nw06_output_width" in settings:
        return int(settings["nw06_output_width"]), int(settings["nw06_output_height"])
    return dimension("nw05_output_width", 256), dimension("nw05_output_height", 256)


def read(document):
    """Read exactly one presented, fully reached stateless raster closure."""
    nodes=document.nodes
    if any(n.operator_id == "nw.render.raster_passes" and n.version == contract.HIERARCHY_SCENE_VERSION
           for n in nodes.values()):
        from nw06_raster_hierarchy_scene import read_scene
        return read_scene(document)
    if any(n.operator_id == "nw.render.raster_passes" and n.version == contract.SOURCE_SCENE_VERSION
           for n in nodes.values()):
        from nw06_raster_source_scene import read_source_scene

        return read_source_scene(document)
    grouped = any(n.operator_id == "nw.render.raster_passes" and n.version in contract.GROUPED_VERSIONS
                  for n in nodes.values())
    if not grouped and any(n.operator_id == "nw.scene.affine" and n.version != "1.0.0" for n in nodes.values()):
        fail("affine", "the raster consumer requires affine v1")
    if any(n.operator_id == "nw.render.multipart" for n in nodes.values()):
        import nw06_multipart
        return nw06_multipart.read(document)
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
    if not grouped and reached != set(nodes): fail("closure","dead side producer")
    seen = {presents[0].node_id}

    def source(node, port, op, version=None):
        pair=node.inputs.get(port)
        if pair is None or pair[0] not in nodes: fail(node.node_id, "missing "+port)
        n=nodes[pair[0]]
        if (n.operator_id != op or pair[1] != ("image" if op == "nw.render.raster_passes" else "out")
                or (version is not None and n.version != version)):
            fail(node.node_id,"unexpected producer on "+port)
        if grouped:
            if n.node_id in seen:
                fail(node.node_id, "repeated producer on " + port)
            seen.add(n.node_id)
        return n
    render=source(presents[0],"image","nw.render.raster_passes")
    values={n.node_id:node_values(n) for n in nodes.values() if contract.is_raster_value(n)}
    if grouped and render.version not in contract.GROUPED_VERSIONS:
        fail(render.node_id, "grouped nodes require a presented grouped raster owner")
    rv=values[render.node_id]
    duration=integer(rv["duration_ticks"],1,0xfffffffe,render.node_id+".duration")
    aspect=vector(rv["content_aspect"],2,1,65535,"content_aspect",True)
    if math.gcd(*aspect)!=1: fail("content_aspect","expected reduced rational")
    width,height=effective_render_extent(document)
    integer(width,2,8192,"output width");integer(height,2,8192,"output height")
    generated_groups = ()
    if render.version == contract.ORDERED_LIGHT_VERSION and "scene_extra" in render.inputs:
        from nw06_raster_generated import read_groups

        generated_groups = read_groups(render, source, values, duration)
        room = generated_groups[-1]
        tess, scale, trans = room.box.tessellation, room.box.mesh_scale, room.box.mesh_translation
        iterations, alpha, grid, levels = room.box.iterations, 1, room.box.grid, room.box.levels
        clock, stages = {}, room.stages
    else:
        mg=source(render,"mesh_aux" if grouped else "mesh","nw.residency.generate_mesh", "1.0.0" if grouped else None)
        subdiv=source(mg,"mesh","nw.mesh.subdivide", "1.0.0")
        box=source(subdiv,"mesh","nw.mesh.box", "1.0.0")
        bv,sv=values[box.node_id],values[subdiv.node_id]
        tess=vector(bv["tessellation"],3,1,16,"tessellation",True)
        scale=vector(bv["scale"],3,-2,2,"mesh.scale")
        if min(map(abs,scale))<.125: fail("mesh.scale","magnitude below 1/8")
        trans=vector(bv["translation"],3,-4,4,"mesh.translation")
        iterations=integer(sv["iterations"],0,2,"iterations"); alpha=f32(sv["alpha"],0,1,"alpha")
        if sv["normals"]!="smooth_sine": fail("normals","expected smooth_sine")
        grid,levels=mesh.derive(tess,scale,trans,iterations,alpha)
        sg=source(render,"scene_aux" if grouped else "scene","nw.residency.generate_instances", "1.0.0" if grouped else None)
        affine=source(sg,"scene","nw.scene.affine", "1.0.0")
        clock,stages=transforms(strict_json(values[affine.node_id]["transforms"],affine.node_id),duration,affine.node_id)
    camera_node = nodes[render.inputs["camera"][0]] if "camera" in render.inputs else None
    if render.version == contract.ORDERED_LIGHT_VERSION and camera_node and camera_node.operator_id == "nw.camera.tracked":
        from nw06_raster_motion import read_camera

        tracked = source(render, "camera", "nw.camera.tracked", "2.0.0")
        camera = read_camera(strict_json(values[tracked.node_id]["recipe"], tracked.node_id), duration, tracked.node_id)
    else:
        camera=values[source(render,"camera","nw.camera.fixed").node_id].copy()
        camera["position"]=vector(camera["position"],3,-64,64,"camera.position")
        camera["euler_radians"]=vector(camera["euler_radians"],3,-16*math.pi,16*math.pi,"camera.euler_radians")
        camera["projection_scale"]=vector(camera["projection_scale"],2,.25,8,"camera.projection")
        camera["near"]=f32(camera["near"],.0625,1,"camera.near");camera["far"]=f32(camera["far"],2,1024,"camera.far")
        if camera["far"]<2*camera["near"]: fail("camera","far must be at least twice near")
    light,directional,light_aux,directional_pair,ordered_lights = _lights(render,nodes,values)
    if generated_groups:
        textures, passes = generated_groups[-1].textures, generated_groups[-1].passes
    else:
        textures, passes = _material_chain(render, "material_aux" if grouped else "material", source, values, duration, False)
    primary = None
    if grouped:
        if not generated_groups:
            from nw06_raster_grouped import read_primary

            primary = read_primary(render, source, values, duration, levels[-1], camera)
        for name in contract.LIGHT_PORTS:
            if name in render.inputs:
                light_id, _ = render.inputs[name]
                if light_id in seen:
                    fail(render.node_id, "shared light already belongs to another role")
                seen.add(light_id)
        if seen != set(nodes):
            fail(render.node_id, "grouped raster closure contains unowned nodes")
    layers=film_screen_layers.parse(strict_json(rv["screen_layers"],"screen_layers"),duration,
                                    max_version=1) if "screen_layers" in rv else ()
    if len(layers)>1 or any(l.blend!="multiply" for l in layers): fail("screen_layers","at most one multiply layer")
    allowed=contract.RASTER_OPERATORS|{"nw.render.present","nw.residency.generate_mesh","nw.residency.generate_texture","nw.residency.generate_instances"}
    for n in nodes.values():
        if (n.operator_id not in allowed and not contract.is_raster_value(n)) or n.history is not None:
            fail(n.node_id,"unsupported raster closure node")
        if n.operator_id.startswith("nw.residency.") and (n.frequency!="initialization" or n.params):
            fail(n.node_id,"requires parameter-free initialization residency")
    rgb_filter = spatial.read_recipe(strict_json(rv["rgb_filter"], "rgb_filter"),
                                     version=2 if render.version in (contract.PREFILTER_VERSION, contract.ORDERED_LIGHT_VERSION) else 1) if "rgb_filter" in rv else None
    scene=RasterScene(render.node_id,tuple(sorted(nodes)),width,height,duration,aspect,tess,scale,trans,iterations,alpha,grid,levels,tuple(textures),stages,clock,camera,light,tuple(passes),layers,directional,rgb_filter,primary,light_aux,directional_pair,ordered_lights,generated_groups)
    if min(scene.viewport[2:])<1: fail("viewport","aspect produces an empty viewport")
    if generated_groups:
        if "look_at" not in camera:
            fail(render.node_id, "generated draw groups require a tracked look-at camera")
        from nw06_raster_generated import admit_groups

        admit_groups(generated_groups, camera, ordered_lights)
    else:
        _admit_geometry(scene)
    return scene


def _material_chain(render, port, source, values, duration, revised, *, source_material=False, hierarchy=False):
    version = "3.0.0" if source_material else "2.0.0" if revised else "1.0.0"
    chain=[];current=source(render,port,"nw.material.raster_pass",version)
    while True:
        if len(chain)>=2 or current.node_id in {n.node_id for n in chain}: fail("passes","expected one or two acyclic passes")
        chain.append(current)
        if "previous" not in current.inputs: break
        current=source(current,"previous","nw.material.raster_pass",version)
    textures=[];passes=[]
    for index,node in enumerate(reversed(chain)):
        pas=values[node.node_id].copy()
        tg=source(node,"texture","nw.residency.generate_texture", "1.0.0")
        tex=source(tg,"texture","nw.texture.layered", None if source_material else version)
        texture = strict_json(values[tex.node_id]["recipe"], tex.node_id)
        if revised:
            from nw06_raster_noise import absolute_texture_recipe, source_texture_recipe, texture_recipe as gradient_recipe
            if hierarchy and tex.version == "4.0.0":
                textures.append(absolute_texture_recipe(texture, tex.node_id))
            elif hierarchy and tex.version == "1.0.0":
                textures.append(texture_recipe(texture, tex.node_id))
            elif source_material and tex.version == "3.0.0":
                textures.append(source_texture_recipe(texture, tex.node_id))
            elif tex.version == "2.0.0":
                textures.append(gradient_recipe(texture, tex.node_id))
            else:
                fail(tex.node_id, "raster material requires a bounded layered texture v2 or v3")
        else:
            textures.append(texture_recipe(texture, tex.node_id))
        for key in ("diffuse","ambient","emissive"): pas[key]=_rgb(pas[key],node.node_id+"."+key)
        for key,bound in (("uv_scale",4),("uv_rotation",16),("uv_translation",4)):
            pas[key]=vector(pas[key],3,-bound,bound,node.node_id+"."+key)
        coordinates = ("camera_normal", "camera_position")
        blends = ("replace", "add")
        if revised:
            coordinates += ("uv0", "camera_reflection")
            blends += ("smooth",)
            pas["specular"] = _rgb(pas["specular"], node.node_id + ".specular")
            pas["specular_power"] = f32(pas["specular_power"], 0, 128, node.node_id + ".specular_power")
            if pas["specular_mode"] not in ("off", "camera_local"):
                fail(node.node_id, "unsupported specular mode")
        if source_material:
            if pas["normal_mode"] not in ("unit", "source"):
                fail(node.node_id, "expected unit or source normal magnitude")
            pas["light_mask"] = integer(pas["light_mask"], 0, 0xffffff, node.node_id + ".light_mask")
        for key,choices in (("coordinates",coordinates),("blend",blends),("depth",("off","read","read_write")),("cull",("back","front","none"))):
            if pas[key] not in choices: fail(node.node_id+"."+key,"unsupported value")
        if projection.FIELD in pas:
            label = node.node_id + "." + projection.FIELD
            if source_material:
                fail(label, "source-scene materials use their declared projection and affine owners")
            if index != 1 or pas["coordinates"] != "camera_position" or pas["blend"] != "add":
                fail(label, "requires additive camera-position pass 1")
            pas[projection.FIELD] = projection.read_track(
                strict_json(pas[projection.FIELD], label), duration, label)
        passes.append(pas)
    return textures, passes


@dataclass(frozen=True)
class RasterShader:
    """One typed source-selected shader role, before compilation or relocation."""
    shader_id: int
    root_signature_id: int
    generated: object


@dataclass(frozen=True)
class RasterLeafProgram:
    """Closed local program. Only clock/output may alias a containing film."""
    resources: tuple
    parameters: tuple
    roots: tuple
    shaders: tuple
    initialization: tuple
    frame_body: tuple
    duration: int
    clock_id: int = 1
    output_id: int = 2
    # Authoring metadata only; not serialized into the package or Player.
    projection_windows: tuple[projection.Window, ...] = ()


def mip_layout(texture):
    """Packed levels, including the final 1x1 texel; no implicit image data."""
    w,h=texture["width"],texture["height"]
    result=[];offset=0
    while True:
        result.append((offset,w,h));offset+=w*h
        if (w,h)==(1,1):return tuple(result)
        w,h=max(1,w//2),max(1,h//2)


def lower_program(document, extent=None):
    """Lower an editable graph into a relocatable stateless raster leaf.

    Generation produces shader code and topology/outline metadata, never a
    serialized position, normal, texture pixel or CPU-uploaded recipe bank.
    """
    return _lower_admitted_raster(document, read(document), extent)


def _lower_admitted_raster(document, scene, extent):
    """Reuse the ordinary typed reader's result within one owned invocation."""
    import nw03_compiler as compiler
    import nw06_raster_shaders as shaders
    import nwp_package as nwp
    from nw06_export import _root_signature
    from nw06_raster_hierarchy_scene import HierarchyScene
    if isinstance(scene, HierarchyScene):
        from nw06_raster_hierarchy_program import lower
        return lower(scene, document, extent)
    from nw06_raster_source_scene import SourceScene, lower_source_scene

    if isinstance(scene, SourceScene):
        return lower_source_scene(scene, document, extent)
    if hasattr(scene, "geometry"):
        import nw06_multipart
        return nw06_multipart.lower(document, scene, extent)
    if extent is not None:
        w,h=vector(extent,2,2,8192,"output extent",True)
        scene=replace(scene,width=w,height=h)
        if min(scene.viewport[2:])<1:fail("viewport","aspect produces an empty viewport")
    w,h=scene.width,scene.height
    primary = scene.primary
    cage = primary.cage if primary is not None else None
    if scene.generated_groups:
        import nw06_raster_generated as generated
        import nw06_raster_grouped as grouped

        models, instance_banks, textures, draws = generated.draw_layout(scene.generated_groups)
        draw_scene = replace(scene, textures=textures, passes=tuple(row.material for row in draws))
    elif primary is not None:
        import nw06_raster_grouped as grouped
        draw_scene = replace(scene, textures=primary.textures + scene.textures, passes=primary.passes + scene.passes)
    else:
        draw_scene = scene
    if scene.rgb_filter is not None:
        # The actual program retains the existing per-section record ceiling.
        # Bound before emitting P separate source-specialized shader strings.
        frame_records = 14 + (6 if primary or scene.generated_groups else 3)*len(draw_scene.passes) + 5*(len(scene.rgb_filter.passes)+1) + 1
        frame_records += int(cage is not None)
        frame_records += int(bool(scene.generated_groups))
        if frame_records > nwp.MAX_RECORD_COUNT:
            fail("rgb_filter.passes", "complete FRAME program exceeds the existing record limit")
    def ins(op,*args):return nwp.Instruction(op,tuple(nwp.InstructionOperand(k,v) for k,v in args))
    def buffer(id_,name,size,slot,usage="uav_srv",family=contract.INIT_FAMILY,fmt="DXGI_FORMAT_R32_UINT"):
        return nwp.ResourceDescriptor(id_,name,"buffer",fmt,usage,family,slot,0,size_bytes=size)
    resources=[buffer(1,"params",compiler.PARAMETER_BUFFER_BYTES,0,"cbv",compiler.PASS_FAMILY,"DXGI_FORMAT_R32G32B32A32_FLOAT"),
               buffer(2,"output",16*w*h,0,"uav",compiler.PASS_FAMILY)]
    if scene.generated_groups:
        mesh_resources = []
        for mesh_index, box in enumerate(models):
            first = 100 + mesh_index * 10
            levels = tuple((f"position{i}", generated.POSITION_SLOTS[i], first+i) for i in range(len(box.levels)))
            vertices, indices = ("vertices", 3, first+4), ("indices", 4, first+5)
            mesh_resources.append((levels, vertices, indices))
            for binding, level in zip(levels, box.levels, strict=True):
                name, slot, rid = binding
                resources.append(buffer(rid, name, 12*len(level.positions), slot))
            resources.extend((buffer(first+4, "vertices", 32*len(box.vertices), 3, "uav", fmt="DXGI_FORMAT_R32G32B32A32_FLOAT"),
                              buffer(first+5, "indices", 4*len(box.indices), 4, "uav")))
    else:
        resources.extend(buffer(10+i,f"position{i}",12*len(level.positions),i) for i,level in enumerate(scene.levels))
        vertex_count = len(scene.levels[-1].positions)
        index_count = len(scene.levels[-1].faces) * 6
        total_vertices = vertex_count + (primary.surface.vertices if primary and cage is None else 0)
        total_indices = index_count + (primary.surface.index_count if primary and cage is None else 0)
        resources.extend((buffer(13,"vertices",32*total_vertices,3,"uav",fmt="DXGI_FORMAT_R32G32B32A32_FLOAT"),
                          buffer(14,"indices",4*total_indices,4,"uav")))
    image_id, image_slot = 17, 7
    if cage is not None:
        from nwp_raster_cage import VERTEX_SLOT, INDEX_SLOT, VERTEX_TYPE, INDEX_TYPE, VERTEX_NAME, INDEX_NAME
        cage_vertex, cage_index = 60, 61
        resources.extend((buffer(cage_vertex, VERTEX_NAME, len(cage.vertex_bytes), VERTEX_SLOT, "srv", fmt="DXGI_FORMAT_R32G32B32A32_FLOAT"),
                          buffer(cage_index, INDEX_NAME, len(cage.index_bytes), INDEX_SLOT, "srv")))
    if scene.generated_groups:
        image_id, image_slot = 50, 25
        resources.append(buffer(24, "parts", 16 + 64 * len(draws), 8, "srv"))
        for bank_index, bank in enumerate(instance_banks):
            resources.append(buffer(30+bank_index, f"instance_bank{bank_index}", 80*bank.count, 9+bank_index))
        for group in range(len(scene.generated_groups)):
            resources.append(buffer(40+group, f"draw_args{group}", 20, 17+group, "uav"))
    elif primary:
        image_id, image_slot = 50, 25
        resources.append(buffer(24,"parts",16 + 64 * len(draw_scene.passes),8,"srv"))
        for group in range(2):
            resources.extend((buffer(30+group,f"instance{group}",80,9+group),
                              buffer(40+group,f"args{group}",20,17+group,"uav")))
    else:
        resources.extend((buffer(15,"instance",80,5),buffer(16,"args",20,6,"uav")))
    for i,texture in enumerate(draw_scene.textures):
        offset,mw,mh=mip_layout(texture)[-1]
        resources.append(buffer(image_id+i,f"image{i}",4*(offset+mw*mh),image_slot+i))
    resources.extend((nwp.ResourceDescriptor(20,"color","texture2d","DXGI_FORMAT_R8G8B8A8_UNORM","rtv_srv",contract.SURFACE_FAMILY,0,0,width=w,height=h,size_bytes=4*w*h),
                      nwp.ResourceDescriptor(21,"depth","texture2d","DXGI_FORMAT_D32_FLOAT","dsv",contract.SURFACE_FAMILY,0,0,width=w,height=h,size_bytes=4*w*h)))
    if scene.rgb_filter is not None:
        pw,ph=scene.rgb_filter.pool_extent
        resources.extend(nwp.ResourceDescriptor(22+i,name,"texture2d","DXGI_FORMAT_R8G8B8A8_UNORM",
                         "uav_srv",contract.SPATIAL_FAMILY,i,0,width=pw,height=ph,size_bytes=4*pw*ph)
                         for i,name in enumerate(("spatial_a","spatial_b")))
    settings=compiler.normalise_nw06_settings(document.settings)
    metadata=(("time",0,"frame"),("nw05.present.width",w,"initialization"),("nw05.present.height",h,"initialization"),
              ("nw06.timeline.ticks_per_second",48000,"frame"),("nw06.timeline.duration_ticks",scene.duration,"frame"),
              ("nw06.timeline.frame_step_numerator",int(settings["nw06_frame_step_numerator"]),"frame"),
              ("nw06.timeline.frame_step_denominator",int(settings["nw06_frame_step_denominator"]),"frame"),
              ("nw06.timeline.stateless_scene",1,"frame"))
    parameters=tuple(nwp.ParameterRecord(i+1,name,"uint",phase,1,struct.pack("<I",value)) for i,(name,value,phase) in enumerate(metadata))
    roots=[];roles=[];dispatches=[];pipelines=[]
    from nwp_raster_mesh_topology import ENTRY as topology_entry
    topology_ids = []
    stencil_ids = []
    def root(family,bindings,graphics=False,version=1):
        id_=len(roots)+1
        roots.append(_root_signature(id_,family,tuple((name,usage,slot,0,i) for i,(name,usage,slot) in enumerate(bindings)),
                                     constant_dwords={"time":1},flags=1 if graphics else 0))
        if version != 1: roots[-1]=replace(roots[-1],convention=f"{family}.v{version}")
        return id_
    def role(root_id,entry,target,family,source,group=(64,1,1)):
        id_=len(roles)+1
        generated=compiler.GeneratedShader(specialization_id=f"{scene.node_id}.raster.{id_}",entry_point=entry,target=target,
            family=family,hlsl=source,source_map=(),root_expression=scene.node_id,root_node_ids=scene.source_nodes,
            thread_group=group,execution_root=scene.node_id,execution_order=id_-1,unfused=True)
        roles.append(RasterShader(id_,root_id,generated));return id_
    def generation(bindings,entry,source,count,root_id=None):
        if root_id is None:
            descriptors = [(name, "srv" if resource == 24 or resource in stencil_ids or resource in topology_ids else "uav", slot) for name,slot,resource in bindings]
            root_id = root(contract.INIT_FAMILY,descriptors,version=3 if primary or scene.generated_groups else 1)
        shader_id=role(root_id,entry,"cs_6_0",contract.INIT_FAMILY,source)
        dispatches.append(ins("init.set_root_signature",("root_signature_ref",root_id)))
        dispatches.extend(ins("init.set_descriptor_table",("u32",i),("string","cbv_srv_uav"),("resource_ref",resource)) for i,(_,_,resource) in enumerate(bindings))
        dispatches.append(ins("init.dispatch",("u32",(count+63)//64),("u32",1),("u32",1),("shader_ref",shader_id)))
        return root_id
    if scene.generated_groups:
        for box, (levels, vertices, indices) in zip(models, mesh_resources, strict=True):
            generation([levels[0]], "RasterSeedCS", shaders.seed(box), len(box.grid))
            for i in range(1, len(levels)):
                bindings = levels[i-1:i+1]
                if i == 3:
                    import nwp_raster_grouped as wire
                    previous, current = (row[2] for row in bindings)
                    rid = levels[0][2] + 6
                    offsets, terms = shaders.subdivision_tables(box.levels[i].stencils)
                    raw = struct.pack(f"<{len(offsets)}I", *offsets) + b"".join(
                        struct.pack("<II", index, shaders.bits(weight)) for index, weight in terms)
                    raw += wire.STENCIL_OWNER.pack(wire.STENCIL_MAGIC, rid, previous, current)
                    storage = buffer(rid, wire.STENCIL_NAME, len(raw), 0, "srv")
                    if any(r.resource_id == rid for r in resources):
                        fail("subdivision stencils", "immutable resource ID collides")
                    parameter = nwp.ParameterRecord(rid, f"nw.buffer.init.{rid}", wire.STENCIL_TYPE,
                                                    "initialization", len(raw) // 4, raw)
                    wire.prove_stencil(parameter, storage, next(r for r in resources if r.resource_id == previous),
                                       next(r for r in resources if r.resource_id == current))
                    resources.append(storage)
                    parameters += (parameter,)
                    stencil_ids.append(rid)
                    generation((*bindings, (wire.STENCIL_NAME, 0, rid)), wire.STENCIL_ENTRY,
                               shaders.subdivide_stencils(box, i, slots=generated.POSITION_SLOTS), len(box.levels[i].positions))
                else:
                    generation(bindings, "RasterSubdivideCS", shaders.subdivide(box, i, slots=generated.POSITION_SLOTS),
                               len(box.levels[i].positions))
            import nwp_raster_mesh_topology as topology
            zero = box.normals == "zero"
            layout = topology.layout(len(box.levels[-1].positions), len(box.vertices), len(box.indices), zero)
            count = max(len(box.vertices), len(box.indices))
            if topology.uses_table(layout[-1]):
                position, slot, index = levels[-1][2], levels[-1][1], indices[2]
                vertex, rid = vertices[2], levels[0][2] + 7
                by_id = {r.resource_id:r for r in resources}
                if rid in by_id:
                    fail("mesh topology", "immutable resource ID collides")
                tables = topology.table_bytes(*shaders.generated_final_mesh_tables(box), zero)
                if len(tables) != layout[-1]:
                    fail("mesh topology", "legacy table byte extent differs")
                raw = tables + topology.TRAILER.pack(topology.MAGIC, rid, position, vertex, index, int(zero))
                storage = buffer(rid, topology.NAME, len(raw), 0, "srv")
                parameter = nwp.ParameterRecord(rid, topology.PREFIX + str(rid), topology.TYPE,
                                                "initialization", len(raw) // 4, raw)
                topology.prove(parameter, storage, by_id[position], by_id[vertex], by_id[index])
                resources.append(storage)
                parameters += (parameter,)
                topology_ids.append(rid)
                generation((levels[-1], vertices, indices, (topology.NAME, 0, rid)), topology_entry,
                           shaders.final_mesh_topology(box, position_slot=slot, layout=layout), count)
            else:
                generation((levels[-1], vertices, indices), "RasterMeshCS",
                           shaders.final_mesh(box, position_slot=levels[-1][1], mapped_vertices=box.vertices,
                                              mapped_indices=box.indices, zero_normals=zero), count)
        for i, bank in enumerate(instance_banks):
            generation([(f"instance_bank{i}", 9+i, 30+i)], "RasterInstanceBankCS",
                       generated.instance_hlsl(bank, 9+i), bank.count)
        first_rows = {group: next(i for i, row in enumerate(draws) if row.group == group)
                      for group in range(len(scene.generated_groups))}
        for group, first_row in first_rows.items():
            generation([("parts", 8, 24), (f"draw_args{group}", 17+group, 40+group)],
                       "RasterArgumentsCS", generated.arguments_hlsl(group, first_row), 5)
    else:
        generation([("position0",0,10)],"RasterSeedCS",shaders.seed(scene),len(scene.grid))
        for i in range(1,len(scene.levels)):
            generation([(f"position{i-1}",i-1,9+i),(f"position{i}",i,10+i)],"RasterSubdivideCS",shaders.subdivide(scene,i),len(scene.levels[i].positions))
        generation([(f"position{scene.iterations}",scene.iterations,10+scene.iterations),("vertices",3,13),("indices",4,14)],
                   "RasterMeshCS",shaders.final_mesh(scene),max(len(scene.levels[-1].positions),index_count))
    if primary:
        def group_instance(group, first_row):
            generation([("parts",8,24),(f"instance{group}",9+group,30+group),(f"args{group}",17+group,40+group)],
                       "RasterInstanceCS",grouped.instance_shader(group,first_row),20)
        group_instance(1, len(primary.passes))
        if cage is None:
            generation([("vertices",3,13),("indices",4,14)], "RasterSectionCS",
                       grouped.section.shader(primary.surface,vertex_count,index_count),
                       max(primary.surface.vertices,primary.surface.index_count))
        group_instance(0, 0)
    elif not scene.generated_groups:
        generation([("instance",5,15),("args",6,16)],"RasterInstanceCS",shaders.instance(scene),20)
    for i,texture in enumerate(draw_scene.textures):
        bindings=[(f"image{i}",image_slot+i,image_id+i)]
        image_root=generation(bindings,"RasterImageCS",shaders.image(draw_scene,i,image_slot=image_slot),texture["width"]*texture["height"])
        for level,(_,mw,mh) in enumerate(mip_layout(texture)[1:],1):
            generation(bindings,"RasterMipCS",shaders.mip(draw_scene,i,level,image_slot=image_slot),mw*mh,image_root)
    if not (primary or scene.generated_groups):
        graphics_root=root(contract.SURFACE_FAMILY,[("time","cbv",0),*((f"image{i}","srv",i) for i in range(len(scene.textures))),("instance","srv",2)],True)
        vertex=shaders.vertex(scene)
    table_rows = []
    for i,pas in enumerate(draw_scene.passes):
        if scene.generated_groups:
            row = draws[i]
            graphics_root = root(contract.SURFACE_FAMILY, [("time", "cbv", 0), ("material", "srv", 0), ("instance", "srv", 2)], True, version=3)
            surface_vertex = grouped.vertex_shader(scene, pas, group=scene.generated_groups[row.group])
            surface_pixel = shaders.pixel(draw_scene, row.texture, grouped=True)
        elif primary:
            graphics_root = root(contract.SURFACE_FAMILY, [("time","cbv",0),("material","srv",0),("instance","srv",2)], True, version=3)
            group = int(i >= len(primary.passes))
            if group == 0:
                surface_vertex = grouped.vertex_shader(scene, pas)
                surface_pixel = shaders.pixel(draw_scene, i, grouped=True)
                first_vertex, vertices = (vertex_count, primary.surface.vertices) if cage is None else (0, cage.vertices)
                first_index, indices = (index_count, primary.surface.index_count) if cage is None else (0, cage.index_count)
            else:
                if scene.ordered_lights:
                    room = replace(primary, stages=scene.stages, motion=None, clock=scene.clock)
                    surface_vertex = grouped.vertex_shader(scene, pas, group=room)
                    surface_pixel = shaders.pixel(draw_scene, i, grouped=True)
                else:
                    local = replace(scene, passes=(pas,), textures=(draw_scene.textures[i],))
                    surface_vertex = shaders.vertex(local, tracked_pass=projection.FIELD in pas)
                    surface_pixel = shaders.pixel(local, 0)
                first_vertex, vertices = 0, vertex_count
                first_index, indices = 0, index_count
        else:
            surface_vertex=shaders.vertex(scene, tracked_pass=True) if projection.FIELD in pas else vertex
            surface_pixel=shaders.pixel(scene,i)
        vs=role(graphics_root,"RasterVS","vs_6_0",contract.SURFACE_FAMILY,surface_vertex,(1,1,1))
        ps=role(graphics_root,"RasterPS","ps_6_0",contract.SURFACE_FAMILY,surface_pixel,(1,1,1))
        state={"replace":0,"add":1,"smooth":2}[pas["blend"]]|{"off":0,"read":4,"read_write":12}[pas["depth"]]|{"back":0,"front":16,"none":32}[pas["cull"]]
        pipelines.append(ins("init.create_graphics_pipeline_state",("shader_ref",vs),("shader_ref",ps),("root_signature_ref",graphics_root),("resource_ref",20),("resource_ref",21),("u32",state)))
        if scene.generated_groups:
            _, vertices, indices = mesh_resources[row.mesh]
            table_rows.append((i, 40+row.group, vertices[2], indices[2], 0, len(models[row.mesh].indices), 0,
                               len(models[row.mesh].vertices), 30+row.bank, 0, instance_banks[row.bank].count,
                               vs, ps, graphics_root, image_id+row.texture, row.group))
        elif primary:
            mesh_pair = (cage_vertex, cage_index) if cage is not None and group == 0 else (13, 14)
            table_rows.append((i,40+group,*mesh_pair,first_index,indices,first_vertex,vertices,
                               30+group,0,1,vs,ps,graphics_root,image_id+i,group))
    if primary or scene.generated_groups:
        import nwp_raster_grouped as wire
        magic, table_type = (wire.MAGIC, wire.TYPE) if cage is None else (wire.CAGE_MAGIC, wire.CAGE_TYPE)
        if scene.generated_groups:
            magic, table_type = wire.GENERATED_MAGIC, wire.GENERATED_TYPE
        words = (magic, 1, len(table_rows), 24, *(value for row in table_rows for value in row))
        parameters += (nwp.ParameterRecord(24, "nw.buffer.init.24", table_type, "initialization",
                                           len(words), struct.pack(f"<{len(words)}I", *words)),)
        if cage is not None:
            parameters += tuple(nwp.ParameterRecord(rid, f"nw.buffer.init.{rid}", kind, "initialization",
                                                    len(raw)//4, raw)
                                for rid, kind, raw in ((cage_vertex, VERTEX_TYPE, cage.vertex_bytes),
                                                       (cage_index, INDEX_TYPE, cage.index_bytes)))
    if cage is not None:
        nwp.check_cage_parameter_budget(parameters)
    spatial_stages=[]
    output_bindings=[("time","cbv",0),("color","srv",0),("output","uav",0)]
    if scene.rgb_filter is not None:
        spatial_root=root(contract.SPATIAL_FAMILY,[("source","srv",0),("destination","uav",0)])
        seed_shader=role(spatial_root,"RasterSpatialSeedCS","cs_6_0",contract.SPATIAL_FAMILY,spatial.seed(scene),(8,8,1))
        spatial_stages.append((20,22,seed_shader))
        previous=22
        for index in range(len(scene.rgb_filter.passes)):
            destination=23 if previous==22 else 22
            tap_shader=role(spatial_root,"RasterSpatialTapCS","cs_6_0",contract.SPATIAL_FAMILY,spatial.tap(scene,index),(8,8,1))
            spatial_stages.append((previous,destination,tap_shader));previous=destination
        output_bindings.insert(2,("filtered","srv",1))
    output_root=root(contract.OUTPUT_FAMILY,output_bindings,version=2 if spatial_stages else 1)
    output_source=spatial.output(scene) if spatial_stages else shaders.output(scene)
    output_shader=role(output_root,"RasterOutputCS","cs_6_0",contract.OUTPUT_FAMILY,output_source,(8,8,1))
    init=[ins("init.create_resource",("resource_ref",r.resource_id)) for r in resources]
    init.extend(ins("init.create_root_signature",("root_signature_ref",r.root_signature_id)) for r in roots)
    init.extend(ins("init.create_pipeline",("shader_ref",r.shader_id),("root_signature_ref",r.root_signature_id)) for r in roles if r.generated.target=="cs_6_0")
    init.extend(pipelines)
    if primary or scene.generated_groups:
        init.append(ins("init.upload_resource",("resource_ref",24)))
    if cage is not None:
        init.extend(ins("init.upload_resource", ("resource_ref", rid)) for rid in (cage_vertex, cage_index))
    init.extend(ins("init.upload_resource", ("resource_ref", rid)) for rid in stencil_ids)
    init.extend(ins("init.upload_resource", ("resource_ref", rid)) for rid in topology_ids)
    nwp.check_stencil_parameter_budget(parameters)
    init.extend(dispatches)
    frame=[ins("frame.set_timeline",("u32",1),("u64",0)),
           ins("frame.set_render_targets",("resource_ref",20),("resource_ref",21)),
           ins("frame.set_viewport_scissor",*(("u32",v) for v in scene.viewport))]
    if cage is None and not scene.generated_groups:
        frame.append(ins("frame.set_indexed_mesh", ("resource_ref", 13), ("resource_ref", 14)))
    if primary or scene.generated_groups:
        last_group = None
        last_mesh = None
        for row in table_rows:
            if (cage is not None and row[15] != last_group) or (scene.generated_groups and row[2:4] != last_mesh):
                frame.append(ins("frame.set_indexed_mesh", ("resource_ref", row[2]), ("resource_ref", row[3])))
                last_group = row[15]
                last_mesh = row[2:4]
            frame.extend((ins("frame.set_graphics_root_signature",("root_signature_ref",row[13])),
                          ins("frame.set_graphics_root_constants",("u32",0),("resource_ref",1),("u32",1)),
                          ins("frame.set_graphics_descriptor_table",("u32",1),("string","cbv_srv_uav"),("resource_ref",row[14])),
                          ins("frame.set_graphics_descriptor_table",("u32",2),("string","cbv_srv_uav"),("resource_ref",row[8])),
                          ins("frame.set_graphics_pipeline",("shader_ref",row[11])),
                          ins("frame.execute_indirect",("resource_ref",row[1]),("u32",1))))
    else:
        frame.extend((ins("frame.set_graphics_root_signature",("root_signature_ref",graphics_root)),
                      ins("frame.set_graphics_root_constants",("u32",0),("resource_ref",1),("u32",1))))
        frame.extend(ins("frame.set_graphics_descriptor_table",("u32",i+1),("string","cbv_srv_uav"),("resource_ref",17+i)) for i in range(len(scene.textures)))
        frame.append(ins("frame.set_graphics_descriptor_table",("u32",len(scene.textures)+1),("string","cbv_srv_uav"),("resource_ref",15)))
        for pipeline in pipelines:
            frame.extend((ins("frame.set_graphics_pipeline",("shader_ref",pipeline.operands[0].value)),
                          ins("frame.execute_indirect",("resource_ref",16),("u32",1))))
    for source,destination,shader in spatial_stages:
        frame.extend((ins("frame.set_root_signature",("root_signature_ref",spatial_root)),
                      ins("frame.set_descriptor_table",("u32",0),("string","cbv_srv_uav"),("resource_ref",source)),
                      ins("frame.set_descriptor_table",("u32",1),("string","cbv_srv_uav"),("resource_ref",destination)),
                      ins("frame.barrier",("u32",4),("resource_ref",destination)),
                      ins("frame.dispatch",("u32",(pw+7)//8),("u32",(ph+7)//8),("u32",1),("shader_ref",shader))))
    frame.extend((ins("frame.set_root_signature",("root_signature_ref",output_root)),
                  ins("frame.set_root_constants",("u32",0),("resource_ref",1),("u32",1)),
                  ins("frame.set_descriptor_table",("u32",1),("string","cbv_srv_uav"),("resource_ref",20))))
    if spatial_stages:
        frame.append(ins("frame.set_descriptor_table",("u32",2),("string","cbv_srv_uav"),("resource_ref",previous)))
    frame.extend((ins("frame.set_descriptor_table",("u32",3 if spatial_stages else 2),("string","cbv_srv_uav"),("resource_ref",2)),
                  ins("frame.barrier",("u32",4),("resource_ref",2)),
                  ins("frame.dispatch",("u32",(w+7)//8),("u32",(h+7)//8),("u32",1),("shader_ref",output_shader))))
    tracks = tuple(p[projection.FIELD] for p in draw_scene.passes if projection.FIELD in p)
    windows = tuple(row for track in tracks for row in track.windows)
    if "look_at" in scene.camera:
        windows += scene.camera["look_at"].windows
    if primary and primary.motion:
        windows += primary.motion.windows
    windows += tuple(window for group in scene.generated_groups for window in group.translation.windows)
    return RasterLeafProgram(tuple(resources),parameters,tuple(roots),tuple(roles),tuple(init),tuple(frame),scene.duration,
                             projection_windows=tuple(dict.fromkeys(windows)))


def build_package(document,shader_rows,extent,*,semantic_digest,allow_test_payloads):
    """Assemble the same ordinary package used by the existing NW06 exporter."""
    import nw03_compiler as compiler
    import nwp_package as nwp
    import nw05_schedule as schedule
    leaf=lower_program(document,extent)
    expected={role.shader_id:role for role in leaf.shaders}
    if len(shader_rows)!=len(expected) or {r["shader_id"] for r in shader_rows}!=set(expected):
        fail("shaders","source-selected shader inventory differs")
    records=[]
    for row in shader_rows:
        role=expected[row["shader_id"]];generated=role.generated
        if any(row[key]!=getattr(generated,key) for key in ("entry_point","target","family")) or row["hlsl_sha256"]!=generated.hlsl_sha256:
            fail("shaders","compiled role does not match the saved graph")
        records.append(nwp.ShaderRecord(role.shader_id,generated.entry_point,generated.target,bytes(row["blob"]),role.root_signature_id,
                                       generated.family,*generated.thread_group,flags=0))
    frame=[*leaf.frame_body,nwp.Instruction("frame.present",(nwp.InstructionOperand("resource_ref",leaf.output_id),))]
    derived=nwp.derive_capability_requirements(leaf.resources,leaf.initialization,frame,records,leaf.roots)
    versions={row.get("measured_dxc_version","test") for row in shader_rows}
    if len(versions)!=1:fail("toolchain","inconsistent compiler identities")
    version=versions.pop()
    release=not allow_test_payloads and compiler.PINNED_DXC_VERSION in version
    import nwp_raster_grouped as wire
    fingerprint = {"graph": semantic_digest,
        "roles": [{"id": role.shader_id, "root": role.root_signature_id, "target": role.generated.target,
                   "family": role.generated.family, "hlsl": role.generated.hlsl_sha256} for role in leaf.shaders]}
    stencils = wire.stencil_fingerprints(leaf.parameters, leaf.roots, leaf.initialization)
    if stencils:
        fingerprint[wire.STENCIL_FINGERPRINT] = stencils
    import nwp_raster_mesh_topology as topology
    rows = topology.fingerprints(leaf.parameters, leaf.roots, leaf.initialization)
    if rows:
        fingerprint[topology.FINGERPRINT] = rows
    cap=nwp.CapabilityRecord(**derived,emitted_shader_targets=tuple(sorted({s.target for s in records})),
        required_init_instructions=tuple(sorted({op.opcode for op in leaf.initialization})),
        required_frame_instructions=tuple(sorted({op.opcode for op in frame})),
        toolchain_dxc_version=version,toolchain_identity="dxc:"+version,
        compiler_fingerprint="sha256:v1:"+hashlib.sha256(nwp.canonical_json_bytes(fingerprint)).hexdigest())
    cap=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())
    model=nwp.NwpPackage(capability=cap,resources=list(leaf.resources),parameters=list(leaf.parameters),
        initialization=list(leaf.initialization),frame=frame,shaders=records,root_signatures=list(leaf.roots),flags=1 if release else 0)
    schedule.build_logical_schedule(model,frames_in_flight=2)
    return model
