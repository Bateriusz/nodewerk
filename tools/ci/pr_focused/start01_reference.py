"""Neutral direct fixtures and the scalar observation for the two light slots."""
from copy import deepcopy
from dataclasses import replace
from math import hypot, sqrt

import nw03_compiler as compiler
import nw06_raster as raster
from nw06_raster_mesh import add, cross, dot, mul, sub
from struct import iter_unpack

NEUTRAL = ("a-only", "b-only", "pair")
COMPACT = (96, 96)
TEST_PIXELS = ((26, 47), (29, 50), (70, 49))


def need(ok, message):
    if not ok:
        raise ValueError("start01 scalar control: " + message)


def neutral_documents(root):
    leaf = compiler.load_graph(root / "fixtures/nw06/indexed-cage/two-points.nwgraph")
    leaf.settings.update(nw06_output_width="96", nw06_output_height="96")
    leaf.nodes["render"].version = "8.0.0"
    for node_id, direction, color, ambient, specular, gain in (
        ("light", (0, 0, 1), (.65, .05, .1), (.10, .015625, .015625), (.30, .07, .07), .7),
        ("light_b", (3, 0, 4), (.05, .65, .1), (.015625, .10, .015625), (.07, .30, .07), .6),
    ):
        fields = dict(direction=direction, color=color, ambient=ambient, specular=specular, amplitude=(gain,))
        leaf.nodes[node_id] = replace(leaf.nodes[node_id], operator_id="nw.light.directional", version="3.0.0",
                                     params={k: list(map(str, v)) for k, v in fields.items()})
    a_only, b_only = deepcopy(leaf), deepcopy(leaf)
    a_only.nodes["light_b"].params["amplitude"] = ["0"]
    b_only.nodes["light"].params["amplitude"] = ["0"]
    return dict(zip(NEUTRAL, (a_only, b_only, leaf), strict=True))


def unit(vector):
    length = hypot(*vector)
    return mul(vector, 1 / length) if length >= 2**-18 else (0., 0., 0.)


def room_normals(room):
    points = room.positions
    normals = []
    for origin, fan in zip(points, room.normal_pairs(), strict=True):
        normal = (0., 0., 0.)
        for a_index, b_index in fan:
            a, b = sub(points[a_index], origin), sub(points[b_index], origin)
            aa, bb = dot(a, a), dot(b, b)
            need(min(aa, bb) >= 2**-28, "degenerate room edge")
            normal = add(normal, mul(cross(a, b), 1 / sqrt(aa * bb)))
        need(dot(normal, normal) >= 2**-16, "degenerate room normal")
        normals.append(unit(normal))
    return normals


def vertex_colors(scene, points, normals, material, *, actor):
    result = []
    for point, normal in zip(points, normals, strict=True):
        light_rgb = list(material["emissive"])
        highlight = [0., 0., 0.]
        for lamp in scene.directional_pair:
            light = mul(lamp["direction"], -1)
            if actor:
                light = unit(light)
            lambert = max(0., dot(normal, light))
            for i in range(3):
                light_rgb[i] += lamp["amplitude"] * (material["ambient"][i] * lamp["ambient"][i]
                                                      + lambert * material["diffuse"][i] * lamp["color"][i])
            if actor and lambert and material["specular_mode"] == "camera_local":
                viewer = unit(sub(scene.camera["position"], point))
                halfway = unit(add(viewer, light))
                weight = max(0., dot(normal, halfway)) ** material["specular_power"] if any(viewer) and any(halfway) else 0.
                for i in range(3):
                    highlight[i] += lamp["amplitude"] * weight * material["specular"][i] * lamp["specular"][i]
        result.append(tuple(min(1., a) + min(1., b) for a, b in zip(light_rgb, highlight, strict=True)))
    return result


def triangles(scene):
    need(scene.camera["euler_radians"] == (0, 0, 0) and not scene.layers and scene.rgb_filter is None,
         "neutral view or post processing differs")
    for stage in (*scene.primary.stages, *scene.stages):
        need(stage["scale"] == (1, 1, 1) and stage["rotation_turns"] == (0, 0, 0), "neutral transform differs")
    need(len(scene.primary.stages) == len(scene.stages) == 1 and len(scene.primary.passes) == len(scene.passes) == 1,
         "neutral draw closure differs")
    cage = scene.primary.cage
    packed = tuple(iter_unpack("<8f", cage.vertex_bytes))
    room = scene.levels[-1]
    for name, points, normals, faces, transform, material in (
        ("actor", [row[:3] for row in packed], [row[3:6] for row in packed],
         iter_unpack("<3I", cage.index_bytes), scene.primary.stages[0], scene.primary.passes[0]),
        ("room", room.positions, room_normals(room),
         ((a,b,d) for i,j,k,l in room.faces for a,b,d in ((i,j,k),(i,k,l))), scene.stages[0], scene.passes[0]),
    ):
        need(material["blend"] == "replace" and material["cull"] == "back", "neutral draw state differs")
        world = [add(p, transform["translation"]) for p in points]
        colors = vertex_colors(scene, world, normals, material, actor=name == "actor")
        view = [sub(p, scene.camera["position"]) for p in world]
        yield name, view, colors, tuple(faces)


def sample(scene, groups, x, y):
    left, top, width, height = scene.viewport
    kx, ky = scene.camera["projection_scale"]
    ray = ((2*(x+.5-left)/width-1)/kx, (1-2*(y+.5-top)/height)/ky, 1.)
    closest, result = scene.camera["far"], None
    for name, points, colors, faces in groups:
        for i,j,k in faces:
            origin = points[i]
            a, b = sub(points[j], origin), sub(points[k], origin)
            normal = cross(ray, b)
            determinant = dot(a, normal)
            if determinant <= 1e-14:
                continue
            negative_origin = mul(origin, -1)
            ad = cross(negative_origin, a)
            u, v = dot(negative_origin, normal) / determinant, dot(ray, ad) / determinant
            w = 1-u-v
            if min(u, v, w) <= 0:
                continue
            depth = dot(b, ad) / determinant
            if scene.camera["near"] <= depth < closest:
                channels = add(add(mul(colors[i], w), mul(colors[j], u)), mul(colors[k], v))
                closest, result = depth, (name, min(u,v,w), [round(min(1.,c)*255) for c in channels])
    need(result is not None, "no visible neutral primitive")
    return result


def neutral_expected(documents):
    observed = {}
    for role, doc in documents.items():
        scene = raster.read(doc)
        groups = tuple(triangles(scene))
        observed[role] = [sample(scene,groups,x,y) for x,y in TEST_PIXELS]
    result = []
    for cell, (x, y) in enumerate(TEST_PIXELS):
        values = {role: rows[cell] for role,rows in observed.items()}
        group, _, armed = values["pair"]
        need(all(name==group and margin>=.05 for name,margin,_ in values.values()), "invalid interior control")
        for off in ("a-only", "b-only"):
            need(max(a-b for a,b in zip(armed,values[off][2],strict=True))>=8 and 0<max(armed)<245,
                 "one contribution cannot be resolved without clipping")
        result.append(dict(x=x,y=y,group=group,expected_rgb8={role: v[2] for role,v in values.items()}))
    need({point["group"] for point in result} == {"actor", "room"}, "both groups are required")
    return result
