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


def flight_curve(rows, interval_ticks=9600):
    """Bake a bounded Hermite position/orientation rail to v1 linear keys.

    Every original control stays at its exact authored tick. Same-direction
    neighboring secants share a harmonic-mean tangent; extrema use a zero
    tangent to avoid overshoot. This makes the ship pass *through* intervening
    waypoints instead of easing to a stop at each, without a new runtime op.
    """
    clocks = [tick(seconds) for seconds, _, _ in rows]
    values = [value for _, value, _ in rows]
    if len(clocks) < 2 or interval_ticks < 1 or any(b <= a for a, b in zip(clocks, clocks[1:])):
        raise ValueError("flight rail requires strictly increasing authored ticks")
    widths = [b-a for a,b in zip(clocks,clocks[1:])]
    rates = [tuple((b-a)/dt for a,b in zip(x,y,strict=True))
             for x,y,dt in zip(values,values[1:],widths)]
    tangents = [(0.,0.,0.)]
    for lo,hi in zip(rates,rates[1:]):
        tangents.append(tuple(2*a*b/(a+b) if a*b>0 else 0. for a,b in zip(lo,hi,strict=True)))
    tangents.append((0.,0.,0.))
    baked=[]
    for i, dt in enumerate(widths):
        sections=(dt+interval_ticks-1)//interval_ticks
        a,b=values[i:i+2]
        ma,mb=tangents[i:i+2]
        baked.append((clocks[i]/HZ,a,"linear"))
        for j in range(1,sections):
            elapsed=dt*j//sections
            u=elapsed/dt; u2=u*u; u3=u2*u
            result = [
                min(max((2*u3-3*u2+1)*v+(u3-2*u2+u)*dt*dv+(-2*u3+3*u2)*w+(u3-u2)*dt*dw,
                        min(v,w)), max(v,w))
                for v,w,dv,dw in zip(a,b,ma,mb,strict=True)]
            baked.append(((clocks[i]+elapsed)/HZ,tuple(round(x,9) for x in result),"linear"))
    baked.append((clocks[-1]/HZ,values[-1],"linear"))
    return baked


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
    anchors: dict = field(default_factory=dict)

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
             "budget": {"max_nodes": 4096, "max_depth": 32, "max_repetition_instances": 4096,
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


def at(scene, obj, seconds, local=(0,0,0)):
    from nw13_scene import transform_point, world_matrix
    return transform_point(world_matrix(scene,obj,tick(seconds)),local)


def surface_contact(world, scene, object_id, seconds, source):
    """First exact local SDF crossing along a ray aimed at the solid's center."""
    from nw13_geometry import evaluate_node
    from nw13_scene import transform_point, world_matrix
    from nw13_render import invert_matrix
    geometry,_=world.documents()
    recipes={}
    def flatten(node):
        recipes[node["id"]]=node
        for child in node.get("children",[]):
            flatten(child)
    flatten(geometry["root"])
    inverse=invert_matrix(world_matrix(scene,object_id,tick(seconds)))
    recipe=recipes[scene.objects[object_id].geometry]
    center=at(scene,object_id,seconds)
    point=lambda u:tuple(a+(b-a)*u for a,b in zip(source,center,strict=True))
    def distance(u):
        return evaluate_node(recipe,transform_point(inverse,point(u)))
    # Coarse bounds bracket the *first* surface even if the final center
    # happens to be carved. Retain enough precision for sub-frame anchors.
    previous=0
    if distance(previous)<=0:
        raise ValueError(f"{object_id}: ray origin already inside target")
    for i in range(1,257):
        sample=i/256
        if distance(sample)<=0:
            lo,hi=previous,sample
            for _ in range(23):
                mid=(lo+hi)/2
                if distance(mid)<=0:
                    hi=mid
                else:
                    lo=mid
            return point(hi)
        previous=sample
    raise ValueError(f"{object_id}: the authored ray misses its intended solid")


def add_beams(world, id, material, hide, events, *, half=1.0, radius=.035):
    """Each filmed ray sweeps a short real segment from a muzzle to a contact."""
    from math import asin, atan2, dist, degrees
    directions=[]
    motion=[(0,hide,"step")]
    for start,end,source,contact in events:
        distance=dist(source,contact)
        unit=tuple((b-a)/distance for a,b in zip(source,contact,strict=True))
        yaw=degrees(atan2(unit[0],unit[2]))
        pitch=-degrees(asin(max(-1,min(1,unit[1]))))
        directions.append((start-1/HZ,(pitch,yaw,0),"step"))
        # Both capsule endpoints include radius; align actual mesh caps near
        # rather than offsetting the visual segment from either authored point.
        length=half+radius
        begin=tuple(q+v*length for q,v in zip(source,unit,strict=True))
        arrive=tuple(q-v*length for q,v in zip(contact,unit,strict=True))
        motion.extend([(start,begin,"step"),(end,arrive,"linear"),(end+.075,hide,"step")])
    world.add(id,material,turn(capsule(radius,half),"x",90),hide,motion=motion,spin=directions)
