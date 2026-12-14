"""Exact authored start003 source and immutable room contract."""

from copy import deepcopy
import json

import nw06_raster as raster
import start004_projection_native as history

SOURCE = "start003.nwgraph"
SOURCE_BYTES = 315832
SOURCE_SHA256 = "d7beaeafe0491a44d2dcba6e849d2d3f8eb56be6eeff295a1d0d2192f9702dbc"
SOURCE_SEMANTIC = "sha256:v1:813792d3a74123f19fdfbda122f85c6ee76042864e18fb137b43407cbdaa76f5"
ROOM_REVISION = "a02466b4209c0c80e05487aaca16e96fb08ac642"
ROOM_TREE = "fe586a9d7ebb8bd324b6e5ae5c0f9256ecc0bcc3"
ROOM_SHA256 = "95a5f7b90d422a2f8c37bfed9221f4acce89fce067bb881f50b9e809314b7b16"
MASTER_SHA256 = "d834d96ead86a2f9b9c5c6ac811e486b3b244e0eae487dd2aa2d70eeefd83a41"
RECIPE_SHA256 = "abc58a74ddf8aa47d20080b123824cbf098b84fe2ee1119bd2311ac3a7e82a10"
CAGE = ((474880, "37f15ae81a22885af62b40a1185d4c33ff5be76a65410b716f5c567cd8e3b875"),
        (356160, "7dcd5ca91b77e05fb18478251cd6b63135f038d91cd30cfba835c227e71aa65e"))
OCCURRENCES = (2, 8)
CUTS = ((523625, 872708, 0), (1876322, 1891321, 349083))
ROLES = 57
ACTOR_NODES = frozenset(("actor_surface", "actor_mesh_gpu", "actor_scene", "actor_scene_gpu", "actor_reflect_image",
                         "actor_reflect_image_gpu", "actor_uv_image", "actor_uv_image_gpu", "actor_replace", "actor_smooth"))


def need(condition, message):
    if not condition:
        raise ValueError("start003 actor: " + message)


def frozen_room():
    rows, _ = history.authenticated_snapshot(ROOM_REVISION, ROOM_TREE, max_bytes=388579)
    need(history.sha(rows[SOURCE]) == ROOM_SHA256, "historical room identity differs")
    return rows


def restore_room(document):
    restored = deepcopy(document)
    for name in ACTOR_NODES | {"point_near"}:
        del restored.nodes[name]
    far = restored.nodes["point"]
    far.version = "1.0.0"
    del far.params["specular"]
    render = restored.nodes["render"]
    render.version = "3.0.0"
    del render.inputs["light_aux"]
    for port in ("mesh", "scene", "material"):
        render.inputs[port] = render.inputs.pop(port + "_aux")
    return restored


def current_graph(raw):
    need(len(raw) == SOURCE_BYTES and history.sha(raw) == SOURCE_SHA256,
         "current source differs from the attributed key-3 cage scene")
    document = history.parse(raw, SOURCE)
    stock = history.parse(frozen_room()[SOURCE], SOURCE)
    need(set(document.nodes) == set(stock.nodes) | ACTOR_NODES | {"point_near"}, "unexpected scene nodes")
    recipe, = document.nodes["actor_surface"].params["recipe"]
    body = json.loads(recipe)
    need(history.sha(recipe.encode()) == RECIPE_SHA256 and
         (len(body["positions"]), len(body["uv0"]), len(body["faces"]), len(body["twins"]), body["subdivisions"])
         == (884, 884, 970, 3710, 2) and not any(body["creases"]), "control cage differs")
    need(document.nodes["render"].version == "6.0.0", "two-point grouped renderer differs")
    restored = restore_room(document)
    need(all(getattr(restored, field) == getattr(stock, field) for field in
             ("schema_version", "profile_id", "requirements_digest", "settings", "nodes", "layout")),
         "room, camera, glyph, filter or clock changed")
    identity = document.semantic_identity()
    need(not identity.is_test and identity.digest == SOURCE_SEMANTIC, "semantic identity differs")
    scene = raster.read(document)
    cage = scene.primary.cage
    need((cage.vertices, cage.index_count) == (14840, 89040) and
         tuple((len(data), history.sha(data)) for data in (cage.vertex_bytes, cage.index_bytes)) == CAGE,
         "stock indexed cage bake differs")
    motion = scene.primary.motion
    need(tuple((row.local_begin, row.local_end, row.master_begin) for row in motion.windows) ==
         tuple((local, local+end-begin, begin) for begin,end,local in CUTS), "two local phase windows differ")
    need(scene.light["range"] == 168.375 and scene.light_aux["range"] == 14.375 and
         scene.light["specular"] == (0.58203125, 0.6484375, 0.58203125) and
         scene.light_aux["specular"] == (0.37109375, 0.37109375, 0.65625), "source lamp rows differ")
    return document
