"""Decode the disposable finite RGB transport and verify the actual neutral buffers."""
from math import hypot, isfinite, radians, tan
from struct import iter_unpack, pack, unpack, unpack_from

import film_quad_runtime as quad
import nw13_film as film
from film_convex_runtime import f32
from film_scene_table import BRANCH, HEADER, NONE, prepared_layout_from_blob
from quad_fracture_sources import EXTENT, TICKS, digest, direct_lower, film_node, need

COLOR = 1/128
POSITION = 2**-10
NORMAL = 2**-8
UV = 2**-10
TRIANGLE_DEPTH = 2**-10
STOCK_DEPTH = 2**-7
RAY = 2**-18
PROJECTED_INTERVAL = 2**-15
PAD = 2**-7
MAP_PAD = (884, 896)
PREPARED_PIXEL_BEGIN = 2624
PRIMARY_PIXEL = (21, 18)
SHADOW_PIXELS = {0: (30, 38), 2399: (34, 38)}
COLOR_PIXELS = (PRIMARY_PIXEL, (20, 38), (30, 38), (34, 38))
# Independent interior orientation and triangulation in stored vertex-slot order.
TRIANGLES = ((0,1,2), (0,2,3), (6,5,4), (7,6,4),
             *((8+4*k,8+4*k+a,8+4*k+b) for k in range(4) for a,b in ((1,2),(2,3))))
MAGIC = 0x51544631


def minus(a, b):
    return tuple(x-y for x, y in zip(a, b, strict=True))


def dot(a, b):
    return sum(x*y for x,y in zip(a,b,strict=True))


def cross(a, b):
    return tuple(a[j]*b[k]-a[k]*b[j] for j,k in ((1,2),(2,0),(0,1)))


def unit(v):
    n = hypot(*v)
    need(isfinite(n) and n > 0, "observer direction is singular")
    return tuple(i/n for i in v)


def close(actual, expected, tolerance, label):
    values = tuple(zip(actual, expected, strict=True))
    error = max(abs(a-b) for a,b in values)
    need(all(isfinite(a) and isfinite(b) for a,b in values) and error <= tolerance,
         f"{label} differs: max error {error:.9g}, limit {tolerance:.9g}")
    return error


def ray_at(camera, site):
    x,y = site
    forward = unit(minus(camera.target, camera.position))
    right = unit(cross(forward, camera.up))
    up = unit(cross(right, forward))
    slope = tan(radians(camera.fov_degrees)*0.5)
    sx = (2*(x+0.5)/EXTENT[0]-1)*slope*camera.aspect
    sy = (1-2*(y+0.5)/EXTENT[1])*slope
    ray = unit(tuple(a+sx*b+sy*c for a,b,c in zip(forward,right,up,strict=True)))
    return ray, camera.near/dot(ray,forward), camera.far/dot(ray,forward)


def hit_row(hit, scene):
    if hit is None:
        return [0, NONE, NONE, None]
    return [1, tuple(scene.objects).index(hit.object_id), hit.quad_ordinal if hit.quad_ordinal is not None else NONE,
            hit.distance]


def oracle(paths):
    """Portable expectations regenerated from authenticated, editable declarations."""
    output = {}
    for mode in ("direct", "fallback"):
        doc, _, scene, settings, blob, _ = direct_lower(paths[mode])
        model = film.FrameOracle(doc, film_node(doc))
        renderer = model.renderer
        light = scene.lights["lamp"]
        ticks = {}
        for tick in TICKS[mode]:
            action = model.timing.at(tick)["action_tick"]
            camera = film.scenes.camera_state(scene,tick,action_tick=action)
            renderer.presentation_tick = tick
            renderer.action_tick = action
            primary_ray, begin, end = ray_at(camera, PRIMARY_PIXEL)
            primary = renderer.trace(camera.position, primary_ray)
            ignored = renderer.trace(camera.position, primary_ray, ignore="cells:0")
            shadow_ray, _, _ = ray_at(camera, SHADOW_PIXELS[tick])
            receiver = renderer.trace(camera.position, shadow_ray)
            need(receiver and receiver.object_id == "wall", "portable light probe missed its wall")
            toward = unit(minus(light.position, receiver.position))
            biased = tuple(a + 4*renderer.epsilon*b for a,b in zip(receiver.position,toward,strict=True))
            limit = hypot(*minus(light.position, receiver.position))-2*renderer.epsilon
            common = dict(max_distance=limit, point_occlusion=True)
            block = renderer.trace(biased,toward,ignore="wall",**common)
            rank_ignore = renderer.trace(biased,toward,ignore="cells:0",**common)
            shortened = renderer.trace(biased,toward,ignore="wall",max_distance=1.0,point_occlusion=True)
            other_ignore = renderer.trace(biased,toward,ignore="cells:1",**common)
            need(block and block.object_id == "cells:0" and not rank_ignore and not shortened
                 and other_ignore and other_ignore.object_id == "cells:0", "portable shadow controls differ")
            ranks = quad.prepare(scene.film_quad_fracture,action)
            ticks[str(tick)] = dict(
                action=action, primary=hit_row(primary,scene), ignored=hit_row(ignored,scene), wall=hit_row(receiver,scene),
                ray=[*primary_ray,begin,end], wall_ray=list(shadow_ray), shadow=hit_row(block,scene),
                rgb=[model.render_crop(tick,(x,y,x+1,y+1))[:3] for x,y in COLOR_PIXELS],
                camera=[*camera.position,*camera.target,*camera.up,camera.fov_degrees,camera.aspect,camera.near,camera.far],
                light=[*light.position,*light.color,light.intensity,light.range],
                vertices=[[[*v.position,*v.normal,*v.uv] for v in rank.vertices] for rank in ranks],
                epsilon=settings["rendering"]["epsilon"],
            )
        output[mode] = ticks
    return output


def pixels(path):
    raw = path.read_bytes()
    need(len(raw) == 16*EXTENT[0]*EXTENT[1], "observer capture extent differs")
    values = list(iter_unpack("<4f",raw))
    need(all(a == 1 and all(isfinite(c) and c >= 0 for c in (r,g,b)) for r,g,b,a in values),
         "observer color transport is not finite and opaque")
    return raw,values


def halves_to_bytes(values, begin, end):
    halves = [c for pixel in values[begin:end] for c in pixel[:3]]
    need(all(0 <= c <= 65535 and c == int(c) for c in halves), "invalid observer word encoding")
    return pack(f"<{len(halves)}H", *map(int, halves))


def packet(values):
    prepared = halves_to_bytes(values, PREPARED_PIXEL_BEGIN, 3032)
    raw = halves_to_bytes(values, 3032, 3072)
    words = unpack("<60I", raw)
    floats = unpack("<60f", raw)
    need(words[:2] == (MAGIC, 1) and words[56:] == (0,)*4, "foreign or incomplete trace packet schema")
    return prepared,words,floats


def check_prepared(prepared, scene_bytes, model, tick):
    h = HEADER.unpack_from(scene_bytes)
    objects, branches, immutable, lights = h[2], h[5], h[10], h[13]
    branch_offset = 64+96*objects+32*lights
    map_offset = branch_offset+32*branches
    vertices_offset = map_offset+((4*objects+15)&~15)
    need((objects,branches,lights,vertices_offset) == (5,9,1,896) and
         prepared_layout_from_blob(scene_bytes,False)[0] == len(prepared) == 2448
         and (map_offset+4*objects,vertices_offset) == MAP_PAD, "foreign prepared ownership/layout")
    need(unpack_from("<3I",prepared,52) == (tick,model["action"],0)
         and prepared[MAP_PAD[0]:MAP_PAD[1]] == bytes(12)
         and prepared[-16:] == bytes(16) and prepared[64+96*3:64+96*5] == bytes(192),
         "foreign clock, transport fill, or initialized zero slots")
    close(unpack_from("<13f",prepared),model["camera"],POSITION,"prepared camera")
    close(unpack_from("<8f",prepared,64+96*objects),model["light"],POSITION,"prepared point light")

    table = [BRANCH.unpack_from(prepared,branch_offset+32*i) for i in range(branches)]
    swept = [BRANCH.unpack_from(scene_bytes,immutable+32*i) for i in range(branches)]
    need([(r[3],r[7]) for r in table] == [(r[3],r[7]) for r in swept], "GPU refit changed immutable topology")
    need(all(isfinite(x) for r in table for x in (*r[:3],*r[4:7])), "nonfinite prepared branch")
    locations = unpack_from("<5I",prepared,map_offset)
    need(sorted(locations) == sorted(i for i,row in enumerate(table) if row[7] != NONE)
         and all(table[i][7] == owner for owner,i in enumerate(locations)), "wrong prepared leaf map")

    ranks = []
    errors = [0.,0.,0.]
    for index, expected in enumerate(model["vertices"]):
        at = vertices_offset+768*index
        slots = [unpack_from("<8f",prepared,at+32*j) for j in range(24)]
        for actual, reference in zip(slots,expected,strict=True):
            for i,(piece,tol,label) in enumerate(((slice(3),POSITION,"position"),(slice(3,6),NORMAL,"normal"),
                                                   (slice(6,8),UV,"UV"))):
                errors[i] = max(errors[i],close(actual[piece],reference[piece],tol,label))
        for side in range(4):
            nxt = (side+1)%4
            for j,k in enumerate((side+4,nxt+4,nxt,side)):
                src = at+32*k
                dup = at+32*(8+4*side+j)
                need(prepared[src:src+12] == prepared[dup:dup+12] and
                     prepared[src+24:src+32] == prepared[dup+24:dup+32], "GPU duplicated position or UV is not bit-identical")
        row = table[locations[3+index]]
        exact = [f32(min(v[c] for v in slots)-PAD) for c in range(3)]
        exact += [f32(max(v[c] for v in slots)+PAD) for c in range(3)]
        need(pack("<6f",*row[:3],*row[4:7]) == pack("<6f",*exact), "GPU leaf is not padded stored-slot extrema")
        ranks.append(slots)

    for i,row in enumerate(table):
        if row[7] < 3:
            need(row == swept[i], "static stock leaf changed")
        if row[7] == NONE:
            leaves = [node for node in table[i+1:row[3]] if node[7] != NONE]
            expected = [min(n[c] for n in leaves) for c in range(3)]
            expected += [max(n[c] for n in leaves) for c in range(4,7)]
            need(pack("<6f",*row[:3],*row[4:7]) == pack("<6f",*expected), "GPU subtree is not the actual leaf union")
    return ranks,errors


def triangle_hits(ranks, origin, ray, begin, end):
    """Independent double-precision oriented intersections for interior probes."""
    hits = []
    for rank, vertices in enumerate(ranks):
        for ordinal, (i,j,k) in enumerate(TRIANGLES):
            a,b,c = (vertices[v] for v in (i,j,k))
            e,f = minus(b[:3],a[:3]),minus(c[:3],a[:3])
            p = cross(ray,f)
            det = dot(e,p)
            if det <= 1e-10:
                continue
            t = minus(origin,a[:3])
            u = dot(t,p)/det
            q = cross(t,e)
            v = dot(ray,q)/det
            depth = dot(f,q)/det
            if min(u,v,1-u-v)>1e-6 and begin<=depth<end:
                weights = (1-u-v,u,v)
                attrs = [sum(w*x[col] for w,x in zip(weights,(a,b,c),strict=True)) for col in range(3,8)]
                hits.append((depth,rank+3,ordinal,unit(attrs[:3]),attrs[3:]))
    return sorted(hits)


def check_hit(words, floats, offset, expected, label):
    need(list(words[offset:offset+3]) == expected[:3], "wrong observed " + label + " identity")
    if expected[0]:
        close((floats[offset+3],), (expected[3],), TRIANGLE_DEPTH if expected[1]>=3 else STOCK_DEPTH, label)


def check_packet(words, floats, ranks, model, tick, fallback):
    need(words[2:4] == (tick,model["action"]) and words[5] == int(not fallback)
         and (floats[4] == 0 if fallback else abs(floats[4]-178.739745)<POSITION),
         "wrong GPU action clock or ordinary/immutable traversal")
    check_hit(words,floats,6,model["primary"],"primary")
    check_hit(words,floats,18,model["ignored"],"ignored primary")
    close(floats[22:25],model["ray"][:3],RAY,"camera ray")
    close(floats[25:27],model["ray"][3:],PROJECTED_INTERVAL,"projected near and far")
    need(words[27:29] == (1,0) and words[54:56] == SHADOW_PIXELS[tick], "wrong observed stock receiver")
    close(floats[29:30],(model["wall"][3],),STOCK_DEPTH,"receiver depth")
    close(floats[36:39],model["wall_ray"],RAY,"receiver ray")
    need(words[39:45] == (1,int(not fallback),1,0,0,1), "wrong light enable, immutable eligibility, or shadow/ignore bits")
    eye = model["camera"][:3]
    primary = triangle_hits(ranks,eye,model["ray"][:3],*model["ray"][3:])
    if model["primary"][1]>=3:
        need(primary and primary[0][1:3] == tuple(model["primary"][1:3]), "independent measured-triangle winner differs")
        depth,obj,ordinal,n,uv = primary[0]
        close(floats[9:10],(depth,),TRIANGLE_DEPTH,"observed triangle depth")
        close(floats[10:13],tuple(a+depth*b for a,b in zip(eye,model["ray"][:3],strict=True)),POSITION,"triangle position")
        close(floats[13:16],n,NORMAL,"interpolated triangle normal")
        close(floats[16:18],uv,UV,"interpolated triangle UV")
    else:
        need(not primary or primary[0][0] > floats[9], "independent geometry loses closest stock precedence")
    wall_point = tuple(a+floats[29]*b for a,b in zip(eye,model["wall_ray"],strict=True))
    close(floats[30:33],wall_point,POSITION,"receiver world point")
    close(floats[33:36],(0,0,1),NORMAL,"receiver normal")
    light_delta = minus(model["light"][:3],wall_point)
    toward = unit(light_delta)
    distance = hypot(*light_delta)
    shadow_origin = tuple(a+model["epsilon"]*4*b for a,b in zip(wall_point,toward,strict=True))
    end = distance-model["epsilon"]*2
    close(floats[45:48],shadow_origin,POSITION,"biased shadow origin")
    close(floats[48:51],toward,POSITION,"independent light direction")
    close(floats[51:54],(end,toward[2],distance),POSITION,"light interval and facing")
    blockers = triangle_hits(ranks,shadow_origin,toward,0,end)
    need(blockers and blockers[0][1:3] == tuple(model["shadow"][1:3]) and blockers[0][0] > 1
         and all(hit[1] == 3 for hit in blockers) and shadow_origin[2] > 0.05 and toward[2] > 0,
         "independent triangle-only blocker or wall escape differs")
    close((blockers[0][0],),(model["shadow"][3],),STOCK_DEPTH,"independent blocker distance")
    return {"class": "immutable" if fallback else "refitted", "primary": list(words[6:9]),
            "ignored_primary": list(words[18:21]), "shadow_positive_ignored_short_other": list(words[41:45])}


def ordinary_pixels(path, reference):
    raw,values = pixels(path)
    for (x,y),rgb in zip(COLOR_PIXELS,reference["rgb"],strict=True):
        close(values[x+EXTENT[0]*y][:3],rgb,COLOR,"ordinary source RGB")
    return raw,values


def compare_frame(original_path, tap_path, scene_bytes, reference, tick, fallback):
    original,ova = ordinary_pixels(original_path,reference)
    tapped,tva = pixels(tap_path)
    color_indices = {x+EXTENT[0]*y for x,y in COLOR_PIXELS}
    need(all(value == (0,0,0,1) for i,value in enumerate(tva[:PREPARED_PIXEL_BEGIN]) if i not in color_indices),
         "unobserved tap pixels must be opaque black")
    for x,y in COLOR_PIXELS:
        i = x+EXTENT[0]*y
        close(tva[i][:3],ova[i][:3],COLOR,"observed ordinary RGB")
    prepared,words,floats = packet(tva)
    ranks,errors = check_prepared(prepared,scene_bytes,reference,tick)
    facts = check_packet(words,floats,ranks,reference,tick,fallback)
    return dict(facts,ordinary=digest(original),tap=digest(tapped),prepared=digest(prepared),slot_errors=errors)


def compare(frames, paths, expected):
    receipts = {}
    for mode in ("direct","fallback"):
        scene_bytes = direct_lower(paths[mode])[4]
        for tick in TICKS[mode]:
            name = f"tick_{tick}.rgba32f"
            receipts[f"{mode}/{tick}"] = compare_frame(frames/mode/name,frames/(mode+"-tap")/name,
                                                     scene_bytes,expected[mode][str(tick)],tick,mode=="fallback")
    return receipts


def verify_oracle(expected, regenerated):
    if isinstance(expected, dict):
        need(type(regenerated) is dict and expected.keys()==regenerated.keys(),"portable oracle fields differ")
        for key in expected:
            verify_oracle(expected[key],regenerated[key])
    elif isinstance(expected,list):
        need(type(regenerated) is list and len(expected)==len(regenerated),"portable oracle length differs")
        for a,b in zip(expected,regenerated,strict=True):
            verify_oracle(a,b)
    elif type(expected) is float:
        close((regenerated,),(expected,),2**-21,"regenerated portable expectation")
    else:
        need(type(expected) is type(regenerated) and expected==regenerated,"portable oracle classification differs")
