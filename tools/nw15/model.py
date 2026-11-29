"""Offline composition helpers. They emit only public nodewerk v1 scene/solid data."""
from dataclasses import dataclass, field

HZ = 48_000


def tick(seconds):
    return round(seconds * HZ)


def shape(kind, *children, **params):
    return kind, params, children


def ball(r):
    return shape("sphere", radius=r)


def box(x, y, z):
    return shape("box", half_extents=[x, y, z])


def cylinder(r, h):
    return shape("cylinder", radius=r, half_height=h)


def capsule(r, h):
    return shape("capsule", radius=r, half_height=h)


def ring(r, cross):
    return shape("torus", major_radius=r, minor_radius=cross)


def move(obj, x, y, z):
    return obj if (x, y, z) == (0, 0, 0) else shape("translate", obj, offset=[x, y, z])


def scale(obj, x, y, z):
    return obj if (x, y, z) == (1, 1, 1) else shape("scale", obj, scale=[x, y, z])


def turn(obj, axis, angle):
    return shape("rotate", obj, axis=axis, degrees=angle)


def cut(a, b):
    return shape("subtract", a, b)


def join(*parts, softness=0):
    if len(parts) == 1:
        return parts[0]
    assert parts
    middle = len(parts) // 2
    args = (join(*parts[:middle], softness=softness), join(*parts[middle:], softness=softness))
    return shape("smooth_union", *args, k=softness) if softness else shape("union", *args)


def repeated(part, counts, spacing):
    return shape("repeat", part, counts=list(counts), spacing=list(spacing))


def track(axis, rows):
    return {"channel": "transform." + axis, "value_type": "vec3", "keys": [
        {"tick": tick(time), "value": list(value), "interpolation": kind}
        for time, value, kind in rows
    ]}


def points(*rows, mode="smoothstep"):
    return [(time, value, mode) for time, value in rows]


def camera(id, time, end, eye, target, *, eyes=None, targets=None, fov=49, up=(0, 1, 0)):
    result = {
        "id": id, "start_tick": tick(time), "end_tick": tick(end),
        "position": list(eye), "target": list(target), "up": list(up),
        "projection": {"fov_degrees": fov, "near": .05, "far": 105, "aspect": 16 / 9},
    }
    if eyes:
        result["position_track"] = track("position", eyes)
    if targets:
        result["target_track"] = track("position", targets)
    return result


@dataclass
class World:
    name: str
    seconds: int
    materials: list = field(default_factory=list)
    lights: list = field(default_factory=list)
    objects: list = field(default_factory=list)
    recipes: dict = field(default_factory=dict)
    shots: list = field(default_factory=list)
    cues: list = field(default_factory=list)

    def material(self, id, rgb, *, roughness=.55, metallic=0, specular=.34, emission=(0, 0, 0)):
        self.materials.append({"id": id, "base_color": [*rgb, 1], "roughness": roughness,
                               "metallic": metallic, "specular": specular, "emission": list(emission)})
        return id

    def lamp(self, id, xyz, color, intensity, reach):
        self.lights.append({"id": id, "type": "point", "position": list(xyz), "color": list(color),
                            "intensity": intensity, "range": reach})

    def add(self, id, material, solid, pos=(0, 0, 0), *, parent=None, rotation=(0, 0, 0),
            size=(1, 1, 1), motion=None, spin=None, scale_keys=None):
        geometry = solid if isinstance(solid, str) else id
        if not isinstance(solid, str):
            self.recipes[id] = solid
        channels = (("position", motion), ("rotation", spin), ("scale", scale_keys))
        self.objects.append({"id": id, "parent": parent, "material": material, "geometry": geometry,
                             "transform": {"position": list(pos), "rotation": list(rotation), "scale": list(size)},
                             "tracks": [track(axis, rows) for axis, rows in channels if rows]})
        return id

    def documents(self):
        index = 0

        def recipe(spec, id=None):
            nonlocal index
            index += 1
            kind, params, children = spec
            return {"id": id or f"solid_{index:03}", "operator": "nw.geom." + kind,
                    "version": "1.0.0", **({"parameters": params} if params else {}),
                    **({"children": [recipe(item) for item in children]} if children else {})}

        def library(nodes):
            if len(nodes) == 1:
                return nodes[0]
            mid = len(nodes) // 2
            name = f"assembly_{nodes[0]['id']}_to_{nodes[-1]['id']}"
            return {"id": name, "operator": "nw.geom.union", "version": "1.0.0",
                    "children": [library(nodes[:mid]), library(nodes[mid:])]}

        return (
            {"format": "nw13.geometry", "schema_version": 1,
             "budget": {"max_nodes": 512, "max_depth": 32, "max_repetition_instances": 4096,
                        "max_generated_primitives": 131072, "max_evaluation_steps": 1048576,
                        "max_memory_bytes": 67108864},
             "root": library([recipe(v, k) for k, v in self.recipes.items()])},
            {"format": "nw13.scene", "version": 1, "tick_rate_hz": HZ, "duration_ticks": tick(self.seconds),
             "bounds": {"minimum": [-190, -120, -180], "maximum": [190, 140, 180]},
             "materials": self.materials, "lights": self.lights, "objects": self.objects,
             "cameras": [{"id": "presentation", "shots": self.shots}],
             "cuts": [item["start_tick"] for item in self.shots[1:]], "cues": self.cues,
             "provenance": {"authored": self.name, "clean_room": "Original procedural nodewerk scene."}},
        )


# One-line vector stencil lettering, physically placed and lit like other geometry.
# The glyphs are authored straight strokes, not embedded glyph textures or fonts.
GLYPHS = {
    "A": [(0,0,1,2),(1,2,2,0),(.5,.85,1.5,.85)],
    "B": [(0,0,0,2),(0,2,1.55,2),(1.55,2,2,1.55),(2,1.55,1.55,1),
          (0,1,1.55,1),(1.55,1,2,.45),(2,.45,1.55,0),(1.55,0,0,0)],
    "C": [(2,1.85,.35,1.85),(.35,1.85,0,1.5),(0,1.5,0,.35),(0,.35,.35,0),(.35,0,2,0)],
    "E": [(0,0,0,2),(0,2,2,2),(0,1,1.6,1),(0,0,2,0)],
    "H": [(0,0,0,2),(2,0,2,2),(0,1,2,1)],
    "K": [(0,0,0,2),(0,1,2,2),(0,1,2,0)],
    "L": [(0,2,0,0),(0,0,2,0)],
    "M": [(0,0,0,2),(0,2,1,1),(1,1,2,2),(2,2,2,0)],
    "R": [(0,0,0,2),(0,2,1.6,2),(1.6,2,2,1.55),(2,1.55,1.6,1),(1.6,1,0,1),(.95,1,2,0)],
    "T": [(0,2,2,2),(1,2,1,0)],
    "U": [(0,2,0,.3),(0,.3,.3,0),(.3,0,1.7,0),(1.7,0,2,.3),(2,.3,2,2)],
    "Y": [(0,2,1,1),(2,2,1,1),(1,1,1,0)],
}


def stencil(text, unit=.23, stroke=.024):
    from math import atan2, degrees, hypot
    parts = []
    for i, letter in enumerate(text):
        cx = (i - (len(text) - 1) / 2) * 2.65 - 1
        for x1, y1, x2, y2 in GLYPHS[letter]:
            length = hypot(x2 - x1, y2 - y1) * unit
            half = length / 2 + stroke * .55
            if y1 == y2:
                plate = box(half, stroke, .04)
            elif x1 == x2:
                plate = box(stroke, half, .04)
            else:
                plate = turn(box(half, stroke, .04), "z", degrees(atan2(y2-y1, x2-x1)))
            parts.append(move(plate, (cx+(x1+x2)/2)*unit, ((y1+y2)/2-1)*unit, 0))
    return join(*parts)
