"""Finite paired planar color layers, folded after the same primary hit.

Each row owns one affine support and one facing UV side. The selected modern
order is opaque/sky, ordered layers, ribbons, then linked post-processing.
"""
from dataclasses import dataclass
from itertools import product
from math import hypot, radians, tan

import film_unlit_uv as uv
from film_wire_numeric import fp32


KEY = "ordered_planar_layers"
MARKER = "#define NW_ORDERED_PLANAR_LAYERS_V1 1"
# Includes the Gram/near/depth tests, glow and saturation, and the fixed
# portion of the texture lookup. R3's prospective 192 is refined upward.
PLANE_WORK = 384


def fail(reason):
    raise ValueError(f"{KEY}: {reason}")


def cross(a, b):
    return tuple(fp32(uv.mul(a[j], b[k])-uv.mul(a[k], b[j])) for j, k in ((1, 2), (2, 0), (0, 1)))


def subtract(a, b):
    return tuple(fp32(x-y) for x, y in zip(a, b, strict=True))


def unit(value):
    length = fp32(uv.dot(value, value)**.5)
    return tuple(fp32(x/length) for x in value)


@dataclass(frozen=True)
class Glow:
    center: tuple
    radius: tuple
    plateau: tuple
    alpha: float
    power: float

    def at(self, point):
        delta = tuple(fp32(max(0., fp32(abs(fp32(x-c))-p))/r)
                      for x, c, p, r in zip(point, self.center, self.plateau, self.radius, strict=True))
        square = uv.add(uv.mul(delta[0], delta[0]), uv.mul(delta[1], delta[1]))
        return uv.mul(self.alpha, fp32(1-fp32(min(square, 1.)**fp32(.5/self.power))))


@dataclass(frozen=True)
class Plane:
    owner: int
    instance: int
    rank: int
    material: int
    origin: tuple
    u: tuple
    v: tuple
    normal: tuple
    dual_u: tuple
    dual_v: tuple
    front: int
    blend: str
    field: uv.Texture
    glow: Glow
    bounds: tuple
    gram: tuple

    @property
    def work(self):
        return PLANE_WORK+uv.OCTAVE_WORK*self.field.octaves


@dataclass(frozen=True)
class Profile:
    sky: str
    sky_ordinals: tuple
    planes: tuple

    @property
    def work(self):
        return 64+sum(plane.work for plane in self.planes)


def admit(settings, scene, dispatch, feedback, emitter, graph_settings):
    if KEY not in settings:
        return None
    uv.common(settings, scene, dispatch, feedback, emitter, graph_settings, KEY)
    raw = uv.record(settings[KEY], "version sky_material planes")
    uv.uint(raw["version"], 1, 1)
    sky = raw["sky_material"]
    bindings = scene.film_unlit_uv
    if (type(sky) is not str or bindings is None or sky not in bindings.materials
            or bindings.materials[sky].kind != "latitude_sky" or len(bindings.materials[sky].objects) != 1):
        fail("sky_material must resolve one registered ordinary sky-shell binding")
    sky_ordinals = tuple(i for i, material in bindings.ordinals.items() if material == sky)
    rows = raw["planes"]
    if type(rows) is not list or not 1 <= len(rows) <= 8:
        fail("requires 1..8 ordered finite paired planes")
    planes, identities, prior = [], set(), -1
    for row in rows:
        uv.record(row, "owner instance rank material origin u v front blend texture glow")
        owner = uv.uint(row["owner"], 1, 0xfffffffe)
        instance = uv.uint(row["instance"], 0, 0xfffffffe)
        rank = uv.uint(row["rank"], 0, 0xfffffffe)
        material = uv.uint(row["material"], 1, 0xfffffffe)
        if (owner, instance) in identities or rank <= prior:
            fail("owner/instance pairs and increasing ranks must be unique")
        identities.add((owner, instance))
        prior = rank
        origin = uv.vector(row["origin"], 3, -uv.DOMAIN, uv.DOMAIN)
        u, v = (uv.vector(row[name], 3, -2*uv.DOMAIN, 2*uv.DOMAIN) for name in ("u", "v"))
        front = row["front"]
        if type(front) is not int or front not in (-1, 1) or row["blend"] not in ("add", "subtract"):
            fail("front must be +/-1 and blend must be add or subtract")
        uu, vv, mixed = (sum(x*y for x, y in zip(a, b, strict=True)) for a, b in ((u, u), (v, v), (u, v)))
        determinant = uu*vv-mixed*mixed
        if not min(uu, vv) >= 2**-16 or determinant <= 2**-16*uu*vv:
            fail("affine plane basis/Gram determinant is degenerate or ill-conditioned")
        dual_u = tuple(fp32((vv*x-mixed*y)/determinant) for x, y in zip(u, v, strict=True))
        dual_v = tuple(fp32((uu*y-mixed*x)/determinant) for x, y in zip(u, v, strict=True))
        normal = unit(cross(u, v))
        corners = tuple(tuple(uv.add(uv.add(x, uv.mul(a, y)), uv.mul(b, z))
                              for x, y, z in zip(origin, u, v, strict=True)) for a, b in product((0., 1.), repeat=2))
        if any(max(map(abs, point)) > uv.DOMAIN or not scene.contains_point(point) for point in corners):
            fail("complete affine support must fit the finite scene domain")
        margin = max(1., *(abs(x) for point in corners for x in point))*2**-18
        if min(hypot(*u), hypot(*v)) <= 32*margin:
            fail("plane support is too small for finite stored coordinates")
        for point, expected in zip(corners, product((0., 1.), repeat=2), strict=True):
            delta = subtract(point, origin)
            got = uv.dot(delta, dual_u), uv.dot(delta, dual_v)
            if max(abs(a-b) for a, b in zip(got, expected, strict=True)) > 2**-10:
                fail("packed Gram inverse loses the complete corner support")
        bounds = tuple(tuple((min if i == 0 else max)(point[j] for point in corners)+(-margin if i == 0 else margin)
                             for j in range(3)) for i in range(2))
        if any(max(map(abs, point)) > uv.DOMAIN or not scene.contains_point(point) for point in bounds):
            fail("conservative plane bounds must fit the finite scene domain")
        glow = uv.record(row["glow"], "center radius plateau alpha power")
        glow = Glow(uv.vector(glow["center"], 2, 0, 1), uv.vector(glow["radius"], 2, 2**-16, 2),
                    uv.vector(glow["plateau"], 2, 0, 1), uv.number(glow["alpha"], 0, 1),
                    uv.number(glow["power"], 2**-8, 4))
        planes.append(Plane(owner, instance, rank, material, origin, u, v, normal, dual_u, dual_v,
                            front, row["blend"], uv.texture(row["texture"]), glow, bounds,
                            (uu, vv, mixed, determinant)))
    return Profile(sky, sky_ordinals, tuple(planes))


def certify(profile, scene, rendering):
    if profile is None:
        return {}
    eye = uv.eye_bounds(scene)
    shot = scene.shots[0]
    tangent = tan(radians(shot.fov_degrees)*.5)
    projection_lower = 1/hypot(1., tangent, tangent*shot.aspect)
    end = shot.far/projection_lower*(1+2**-16)
    if not 0 < shot.near < shot.far or end >= rendering["max_distance"]:
        fail("complete aperture near/far domain must fit the finite primary reach")
    results = []
    for row in profile.planes:
        low = high = 0.
        for normal, origin, (a, b) in zip(row.normal, row.origin, eye, strict=True):
            low += min((origin-a)*normal, (origin-b)*normal)
            high += max((origin-a)*normal, (origin-b)*normal)
        margin = max(1., abs(low), abs(high), *(abs(x) for pair in eye for x in pair))*2**-17
        clearance = min(abs(low), abs(high))-margin
        if low <= 0 <= high or clearance <= 32*rendering["epsilon"]:
            fail("entire camera domain must retain positive plane clearance")
        results.append({"owner": row.owner, "instance": row.instance, "rank": row.rank,
                        "gram": row.gram, "camera_clearance_lower": clearance,
                        "bounds": row.bounds, "dual_u": row.dual_u, "dual_v": row.dual_v})
    return {"planes": results, "ray_end_upper": end, "sky_material": profile.sky}


def intersect(plane, eye, direction, begin, end, projection, opaque):
    numerator = uv.dot(subtract(plane.origin, eye), plane.normal)
    denominator = uv.dot(direction, plane.normal)
    # Guard the division before an almost-parallel direction can overflow.
    if denominator == 0 or abs(numerator) > uv.mul(abs(denominator), end):
        return None
    distance = fp32(numerator/denominator)
    if not begin <= distance < end or uv.mul(distance, projection) > opaque:
        return None
    point = tuple(uv.add(x, uv.mul(distance, r)) for x, r in zip(eye, direction, strict=True))
    delta = subtract(point, plane.origin)
    a, b = uv.dot(delta, plane.dual_u), uv.dot(delta, plane.dual_v)
    if not 0 <= a <= 1 or not 0 <= b <= 1:
        return None
    return fp32(1-a) if denominator*plane.front > 0 else a, b


def fold(profile, color, tag, eye, direction, begin, end, projection, opaque):
    if tag != 1:
        return tuple(color)
    for plane in profile.planes:
        point = intersect(plane, eye, direction, begin, end, projection, opaque)
        if point is None:
            continue
        sample = plane.field.at(point)
        glow = plane.glow.at(point)
        sign = 1 if plane.blend == "add" else -1
        color = tuple(fp32(int(uv.add(uv.mul(uv.saturate(uv.add(c, sign*uv.mul(s, glow))), 255.), .5))/255)
                      for c, s in zip(color, sample, strict=True))
    return tuple(color)


def apply_crop(profile, image, depth, tags, region, extent, camera, rectangle):
    if profile is None:
        return image
    x0, y0, x1, y1 = region
    if len(tags) != (x1-x0)*(y1-y0) or len(depth) != len(tags) or len(image) != 4*len(tags):
        fail("primary hit tags must match the exact color/depth crop")
    left, top, width, height = rectangle
    eye = tuple(map(fp32, camera.position))
    forward = unit(camera.forward)
    right = unit(cross(forward, camera.up))
    up = unit(cross(right, forward))
    tangent = fp32(tan(radians(camera.fov_degrees)*.5))
    for y in range(y0, y1):
        for x in range(x0, x1):
            if not left <= x < left+width or not top <= y < top+height:
                continue
            index = (y-y0)*(x1-x0)+x-x0
            slope = (uv.mul(uv.mul(fp32((x-left+.5)/width*2-1), tangent), camera.aspect),
                     -uv.mul(fp32((y-top+.5)/height*2-1), tangent))
            direction = unit(tuple(uv.add(uv.add(f, uv.mul(slope[0], r)), uv.mul(slope[1], u))
                                   for f, r, u in zip(forward, right, up, strict=True)))
            projection = uv.dot(direction, forward)
            image[4*index:4*index+3] = fold(profile, image[4*index:4*index+3], tags[index], eye, direction,
                                          fp32(camera.near/projection), fp32(camera.far/projection), projection, depth[index])
    return image


def specialize(source, scene, entry, extent):
    profile = scene.film_ordered_planar
    if profile is None or entry != "CSMain":
        return source
    from film_resources import require
    from nw13_film import _literal as literal, _specialize_once as change
    from nwp_package import MAX_BLOB_BYTES

    # One tag accompanies the exact same Hit and projected depth. No second
    # trace and no rounded-depth inference of which object won.
    source = change(source, "float3 sceneSample(int2 pixel,float2 jitter,Camera cam,uint t,uint stateBase,FILM_OBJECT_PARAM out float depth) {",
                    "float3 sceneSample(int2 pixel,float2 jitter,Camera cam,uint t,uint stateBase,FILM_OBJECT_PARAM out float depth,out uint primaryTag) {\n    primaryTag=0u;")
    sky = " || ".join(f"hit.objectId=={i}u" for i in profile.sky_ordinals)
    source = change(source, "        depth=hit.distance*projection;",
                    f"        primaryTag=({sky})?2u:1u;\n        depth=hit.distance*projection;")
    source = change(source, "float3 scenePixel(int2 pixel,Camera cam,uint t,uint stateBase,FILM_OBJECT_PARAM out float depth) {",
                    "float3 scenePixel(int2 pixel,Camera cam,uint t,uint stateBase,FILM_OBJECT_PARAM out float depth,out uint primaryTag) {\n    primaryTag=0u;")
    source = change(source, "sceneSample(pixel,jitter,cam,t,stateBase,FILM_OBJECT_ARG d)",
                    "sceneSample(pixel,jitter,cam,t,stateBase,FILM_OBJECT_ARG d,primaryTag)")
    source = change(source, "groupshared float3 tile[TILE_WIDTH*TILE_HEIGHT];",
                    "groupshared uint tilePrimaryTag[TILE_WIDTH*TILE_HEIGHT];\ngroupshared float3 tile[TILE_WIDTH*TILE_HEIGHT];")
    source = change(source, "        float depth=1e20;", "        float depth=1e20;uint primaryTag=0u;")
    source = change(source, "scenePixel(pixelCoord,cam,t,stateBase,FILM_OBJECT_ARG depth)",
                    "scenePixel(pixelCoord,cam,t,stateBase,FILM_OBJECT_ARG depth,primaryTag)")
    source = change(source, "        tile[slot]=value;", "        tile[slot]=value;tilePrimaryTag[slot]=primaryTag;")
    optics = scene.film_camera_optics
    left, top, width, height = optics.rectangle(*extent) if optics else (0, 0, *extent)
    helper = """
float3 planeQ8(float3 color){precise float3 bytes=saturate(color)*255.0+0.5;return floor(bytes)/255.0;}
bool planeUV(float3 eye,float3 ray,float begin,float end,float projection,float opaque,
             float3 origin,float3 normal,float3 dualU,float3 dualV,float front,out float2 uv){
    uv=0;precise float numerator=unlitDot(origin-eye,normal),denominator=unlitDot(ray,normal);
    if(denominator==0.0 || abs(numerator)>abs(denominator)*end)return false;
    precise float distance=numerator/denominator;
    if(distance<begin || distance>=end || distance*projection>opaque)return false;
    precise float3 delta=(eye+distance*ray)-origin;
    uv=float2(unlitDot(delta,dualU),unlitDot(delta,dualV));
    if(any(uv<0.0) || any(uv>1.0))return false;
    if(denominator*front>0.0)uv.x=1.0-uv.x;
    return true;
}
float planeGlow(float2 uv,float2 center,float2 radius,float2 plateau,float alpha,float power){
    precise float2 d=max(abs(uv-center)-plateau,0.0)/radius;
    precise float square=d.x*d.x+d.y*d.y;
    return alpha*(1.0-pow(min(square,1.0),0.5/power));
}
"""
    helper += "float3 planeComposite(float3 color,int2 pixel,Camera cam,float opaque,uint primaryTag){\n    if(primaryTag!=1u)return color;\n"
    helper += (f"    int2 local=pixel-int2({left},{top});if(any(local<0)||any(local>=int2({width},{height})))return color;\n"
               f"    float2 uv=(float2(local)+0.5)/float2({width},{height});\n")
    if scene.film_ordered_ribbons:
        helper += "    float3x3 axes=ribbonBasis(cam);float3 right=axes[0],up=axes[1],forward=axes[2];float2 q=ribbonSlope(uv,cam);\n"
    else:
        helper += ("    float3 forward=normalize(cam.target-cam.eye),right=normalize(cross(forward,cam.up));\n"
                   "    float3 up=normalize(cross(right,forward));\n"
                   "    float2 q=(uv*2-1)*tan(radians(cam.lens.x)*0.5)*float2(cam.lens.y,-1);\n")
    helper += ("    float3 ray=normalize(forward+q.x*right+q.y*up);float projection=dot(ray,forward);\n"
               "    float begin=cam.lens.z/projection,end=cam.lens.w/projection;float2 mapped;\n")
    for row in profile.planes:
        glow = row.glow
        helper += (f"    if(planeUV(cam.eye,ray,begin,end,projection,opaque,{literal(row.origin)},{literal(row.normal)},"
                   f"{literal(row.dual_u)},{literal(row.dual_v)},{literal(row.front)},mapped)){{\n"
                   f"        float amount=planeGlow(mapped,{literal(glow.center)},{literal(glow.radius)},"
                   f"{literal(glow.plateau)},{literal(glow.alpha)},{literal(glow.power)});\n"
                   f"        float3 sampled={uv.texture_expression(row.field, 'mapped', literal)}*amount;\n"
                   f"        color=planeQ8(color{'+' if row.blend == 'add' else '-'}sampled);\n    }}\n")
    helper += "    return color;\n}\n"
    source = change(source, "float3 sceneSample(", helper+"\nfloat3 sceneSample(")
    call = "    color=planeComposite(color,int2(pixel.xy),cam,tileDepth[local.x+local.y*TILE_WIDTH],tilePrimaryTag[local.x+local.y*TILE_WIDTH]);\n"
    anchor = "    color=ribbonComposite(" if scene.film_ordered_ribbons else "#if FILM_CAPTURE_DEPTH\n    outputImage.Store4"
    source = change(source, anchor, call+anchor)
    source = MARKER+"\n"+source
    require("ordered planar generated shader bytes", len(source.encode("utf-8")), MAX_BLOB_BYTES,
            "reuse finite plane owners or split the film")
    return source
