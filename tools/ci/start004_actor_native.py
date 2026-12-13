"""Explicit current-source start004 actor evidence through the ordinary compiler."""

from pathlib import Path
import hashlib
import json
from copy import deepcopy

import start004_projection_native as historical
import nw06_raster as raster

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures/nw06/section-surface"
AUTHORITY = FIXTURE / "actor-authority.json"
SOURCE = "samples/candytron/start004.nwgraph"
SOURCE_BYTES = 243376
SOURCE_SHA256 = "76dc95d8b3f294eab111d4f3b78f59a4596d7fc03a69bfadfe1b5d26c66c7837"
SOURCE_SEMANTIC_DIGEST = "sha256:v1:cb79f70ab73f7c9405a4b86baa20fe64ccf65bb94fc53d991cb488c48ee5d5e9"
DIRECT_ROLES = 58
LINKED_ROLES = 135
ACTOR_NODES = frozenset(("actor_surface", "actor_mesh_gpu", "actor_scene", "actor_scene_gpu", "actor_reflect_image",
                         "actor_reflect_image_gpu", "actor_uv_image", "actor_uv_image_gpu", "actor_replace", "actor_smooth"))


def need(ok, reason):
    if not ok:
        raise ValueError("start004 actor: " + reason)


def adopted_graph(raw):
    need(len(raw) == SOURCE_BYTES and hashlib.sha256(raw).hexdigest() == SOURCE_SHA256,
         "live child differs from the frozen actor source")
    document = historical.parse(raw, SOURCE)
    stock = historical.parse(historical.historical_v3_source(), SOURCE)
    authority = json.loads(AUTHORITY.read_bytes())
    expected = {"source_bytes": SOURCE_BYTES, "source_sha256": SOURCE_SHA256,
                "historical_v3_sha256": historical.HISTORICAL_V3_CHILD_SHA256,
                "canonical_semantic_digest": SOURCE_SEMANTIC_DIGEST, "roles": {"direct": DIRECT_ROLES, "linked": LINKED_ROLES},
                "recipe_sha256": hashlib.sha256((FIXTURE / "actor-recipe.json").read_bytes()).hexdigest()}
    need(authority == expected, "actor authority differs from its frozen source and recipe")
    need(set(document.nodes) == set(stock.nodes) | ACTOR_NODES, "unexpected actor source nodes")
    recipe = json.loads((FIXTURE / "actor-recipe.json").read_bytes())
    need(json.loads(document.nodes["actor_surface"].params["recipe"][0]) == recipe,
         "live actor differs from its independent section recipe")
    live_render = document.nodes["render"]
    need(live_render.version == "4.0.0" and all(live_render.inputs[port + "_aux"] == stock.nodes["render"].inputs[port]
        for port in ("mesh", "scene", "material")), "room is not the unchanged auxiliary group")
    restored = deepcopy(document)
    for key in ACTOR_NODES:
        del restored.nodes[key]
    for key, version, color in (("point", "2.0.0", (95,133,95)), ("directional", "3.0.0", (255,0,147))):
        node = restored.nodes[key]
        need(node.version == version and tuple(float(x) for x in node.params.pop("specular")) ==
             tuple(x/256 for x in color), "source light specular row differs")
        node.version = stock.nodes[key].version
    original_render = restored.nodes["render"]
    original_render.version = "3.0.0"
    for port in ("mesh", "scene", "material"):
        original_render.inputs[port] = original_render.inputs.pop(port + "_aux")
    need(all(getattr(restored, key) == getattr(stock, key) for key in
             ("schema_version", "profile_id", "requirements_digest", "settings", "nodes", "layout")),
         "the underlying room, filter, camera or late layer changed")
    scene = raster.read(document)
    need(scene.primary is not None and scene.primary.motion is not None and scene.rgb_filter is not None and
         (scene.primary.surface.vertices, scene.primary.surface.index_count) == (2880,17016) and
         (len(scene.primary.passes), len(scene.passes), len(scene.layers)) == (2,2,1), "live actor closure differs")
    need(tuple((row.local_begin, row.local_end, row.master_begin, row.cut_begin_q16, row.cut_end_q16)
               for row in scene.primary.motion.windows) == tuple((local, local+end-begin, begin, lo, hi)
               for begin, end, local, lo, hi in historical.CUTS), "live actor clock does not own all original cuts")
    return document


def current_sources(originals):
    raw = historical.pinned_reference(ROOT / SOURCE, SOURCE_BYTES, SOURCE_SHA256, "actor checkout source changed")
    adopted_graph(raw)
    return {**historical.authenticated_companions(originals), historical.STOCK: raw}


def stage_current(folder, originals):
    rows = current_sources(originals)
    need(len(rows) == 16 and sum(map(len, rows.values())) == 840542, "actor staging inventory differs")
    folder.mkdir()
    for name, raw in rows.items():
        with (folder / name).open("xb") as stream:
            stream.write(raw)
    return folder / historical.MASTER


def linked_spatial_roles(model, rows):
    import nwp_raster as wire

    proof = wire.parse_ownership(model)
    groups = [bank for bank in proof.banks if len(bank.parts) == 4 and
              any(model.shaders[slot-1].family == wire.SPATIAL for slot in bank.shaders)]
    need(len(groups) == 1, "linked actor has ambiguous grouped filter ownership")
    bank, = groups
    ids = tuple(op.operands[-1].value for op in bank.body if op.opcode == "frame.dispatch")
    need(ids == tuple(range(80, 87)) and set(ids) <= bank.shaders and
         tuple(model.shaders[slot-1].entry_point for slot in ids) ==
         ("RasterSpatialSeedCS", *("RasterSpatialTapCS",)*5, "RasterOutputCS"), "linked actor spatial role order differs")
    expected = [[index, SOURCE_SHA256] for index in (1, 7, 10)]
    need(all(rows[slot-1]["slot"] == slot and rows[slot-1]["occurrences"] == expected for slot in bank.shaders),
         "linked actor spatial source occurrences differ")
    actor_role = bank.shaders - set(ids)
    need(len(actor_role) == DIRECT_ROLES-len(ids), "linked actor program inventory differs")
    ordinals = tuple(rows[slot-1]["ordinal"] for slot in ids)
    need(ordinals == tuple(range(71, 78)), "linked actor spatial source ordinals differ")
    return ids
