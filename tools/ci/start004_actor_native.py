"""Frozen #215 actor comparison and current Candytron actor ownership."""

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
from copy import deepcopy
from dataclasses import replace

import start004_projection_native as historical
import start003_actor_source as start003
import nw06_raster as raster

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures/nw06/section-surface"
AUTHORITY = FIXTURE / "actor-authority.json"
SOURCE = "samples/candytron/start004.nwgraph"
SOURCE_BYTES = 243376
SOURCE_SHA256 = "76dc95d8b3f294eab111d4f3b78f59a4596d7fc03a69bfadfe1b5d26c66c7837"
SOURCE_SEMANTIC_DIGEST = "sha256:v1:cb79f70ab73f7c9405a4b86baa20fe64ccf65bb94fc53d991cb488c48ee5d5e9"
DIRECT_ROLES = 58
HISTORICAL_LINKED_ROLES = 135
HISTORICAL_V4_COMMIT = "f332d32f343f79ddfce813f3350940c31e8a2dfb"
HISTORICAL_V4_TREE = "4dae2d121918be420ed0de76acd2e4b644f3ac75"
CURRENT_SOURCE_BYTES = 388579
CURRENT_SOURCE_SHA256 = "7e8cd5e81913b59c34b58957448530993e468130b98f4bf60c4198e443302b8b"
CURRENT_SEMANTIC_DIGEST = "sha256:v1:1f7a8849db780c1b7d92ae226a01f22bb9acbff96884e306aa098a605857b27b"
CURRENT_DIRECT_ROLES = 57
CURRENT_LINKED_ROLES = 185
CURRENT_RECIPE_SHA256 = "0d3013c2a5ed1decc592c20f54a86719befb6a9db5502c8376dad47088ac5d37"
CURRENT_CAGE = ((474880, "dac7ed2b701fbbd088e2a7fd900572029855929a35c6b41381c48d460528574a"),
                (356160, "7dcd5ca91b77e05fb18478251cd6b63135f038d91cd30cfba835c227e71aa65e"))
ROOM = start003.SOURCE
ROOM_CUTS = start003.CUTS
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
                "canonical_semantic_digest": SOURCE_SEMANTIC_DIGEST,
                "roles": {"direct": DIRECT_ROLES, "linked": HISTORICAL_LINKED_ROLES},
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


def historical_v4_sources(originals):
    rows, _ = historical.authenticated_snapshot(HISTORICAL_V4_COMMIT, HISTORICAL_V4_TREE, max_bytes=SOURCE_BYTES)
    need(len(rows) == 16 and sum(map(len, rows.values())) == 840542 and
         all(rows[name] == originals[name] for name in historical.PEERS | {historical.MASTER}),
         "historical v4 companion inventory differs")
    adopted_graph(rows[historical.STOCK])
    return rows


def frozen_actor_source():
    rows, _ = historical.authenticated_snapshot(HISTORICAL_V4_COMMIT, HISTORICAL_V4_TREE, max_bytes=SOURCE_BYTES)
    return rows[historical.STOCK]


def current_graph(raw):
    need(len(raw) == CURRENT_SOURCE_BYTES and historical.sha(raw) == CURRENT_SOURCE_SHA256,
         "current child differs from the authorized indexed cage source")
    current = historical.parse(raw, SOURCE)
    frozen = adopted_graph(frozen_actor_source())
    recipe, = current.nodes["actor_surface"].params["recipe"]
    need(historical.sha(recipe.encode()) == CURRENT_RECIPE_SHA256
         and current.nodes["actor_surface"].operator_key == "nw.mesh.indexed_cage@1.0.0"
         and current.nodes["render"].version == "5.0.0", "current actor recipe or operators differ")
    body = json.loads(recipe)
    need((len(body["positions"]), len(body["uv0"]), len(body["faces"]), len(body["twins"]), body["subdivisions"])
         == (884, 884, 970, 3710, 2) and not any(body["creases"]), "current cage topology inventory differs")
    identity = current.semantic_identity()
    need(not identity.is_test and identity.digest == CURRENT_SEMANTIC_DIGEST, "current actor semantic identity differs")
    restored = deepcopy(current)
    surface, old = restored.nodes["actor_surface"], frozen.nodes["actor_surface"]
    surface.operator_id = old.operator_id
    surface.params["recipe"] = old.params["recipe"]
    restored.nodes["render"].version = frozen.nodes["render"].version
    need(all(getattr(restored, key) == getattr(frozen, key) for key in
             ("schema_version", "profile_id", "requirements_digest", "settings", "nodes", "layout")),
         "another symbolic field changed in the current actor scene")
    scene = raster.read(current)
    cage = scene.primary.cage
    need((cage.vertices, cage.index_count) == (14840, 89040) and
         tuple((len(raw), historical.sha(raw)) for raw in (cage.vertex_bytes, cage.index_bytes)) == CURRENT_CAGE,
         "ordinary actor bake differs from the authenticated source cage")
    return current


def current_target(revision, tree):
    from production_distribution import catalog, git, verify_checkout_sources

    need((git(ROOT, "rev-parse", "HEAD").decode().strip(),
          git(ROOT, "rev-parse", "HEAD^{tree}").decode().strip()) == (revision, tree),
         "current Candytron checkout source or tree differs")
    target, = (target for target in catalog(ROOT, revision) if target["id"] == "sample.candytron")
    verify_checkout_sources(ROOT, [target])
    return target


def current_film(target, directory):
    from production_distribution import read_film, verify_sources

    verify_sources(ROOT, target, directory)
    names = {entry["name"] for entry in target["inputs"].values()}
    need({p.name for p in (directory / "source").iterdir()} == names, "current staged source inventory differs")
    document, film = read_film(target, directory)
    actor = [c for c in film.clips if c.node in historical.TARGETS]
    room = [c for c in film.clips if c.node in {"clip_03", "clip_09"}]
    stock = (directory / "source" / historical.STOCK).read_bytes()
    current_graph(stock)
    need([index for index, c in enumerate(film.clips) if c.node in historical.TARGETS] == [1, 7, 10]
         and [(c.start, c.end, c.local_start) for c in actor] == [row[:3] for row in historical.CUTS]
         and all(c.graph.encode() == stock for c in actor), "current actor source or cue origins differ")
    room_bytes = (directory / "source" / ROOM).read_bytes()
    start003.current_graph(room_bytes)
    need(tuple(index for index, c in enumerate(film.clips) if c.node in {"clip_03", "clip_09"}) == start003.OCCURRENCES
         and tuple((c.start, c.end, c.local_start) for c in room) == ROOM_CUTS
         and all(c.graph.encode() == room_bytes for c in room), "current start003 source or cue origins differ")
    need(len(film.clips) == 20 and film.end == film.score_end == 4712621 and not film.titles and film.credit is None
         and historical.sha(film.score) == "63f1da31492c6f4bae415df090bfdd55fb3c0c82fc4f6eccdc3d4d1ee0c5e023",
         "current Candytron cue, score or title bounds differ")
    return document, film


def linked_spatial_roles(model, rows, *, historical_comparison=True):
    import nwp_raster as wire

    proof = wire.parse_ownership(model)
    groups = [bank for bank in proof.banks if len(bank.parts) == 4 and
              any(model.shaders[slot-1].family == wire.SPATIAL for slot in bank.shaders)]
    need(len(groups) == 1, "linked actor has ambiguous grouped filter ownership")
    bank, = groups
    ids = tuple(op.operands[-1].value for op in bank.body if op.opcode == "frame.dispatch")
    need(len(ids) == 7 and len(set(ids)) == 7 and set(ids) <= bank.shaders and
         tuple(model.shaders[slot-1].entry_point for slot in ids) ==
         ("RasterSpatialSeedCS", *("RasterSpatialTapCS",)*5, "RasterOutputCS"), "linked actor spatial role order differs")
    expected = [[index, SOURCE_SHA256] for index in (1, 7, 10)]
    need(all(rows[slot-1]["slot"] == slot and rows[slot-1]["occurrences"] == expected for slot in bank.shaders),
         "linked actor spatial source occurrences differ")
    actor_role = bank.shaders - set(ids)
    need(len(actor_role) == DIRECT_ROLES-len(ids), "linked actor program inventory differs")
    ordinals = tuple(rows[slot-1]["ordinal"] for slot in ids)
    need(len(set(ordinals)) == 7 and (not historical_comparison or
         (ids == tuple(range(80, 87)) and ordinals == tuple(range(71, 78)))),
         "linked actor spatial source ordinals differ")
    return ids


def authored_bank(proof, rows, film, indices, source_sha):
    occurrences = [[index, source_sha] for index in indices]
    need(all(historical.sha(film.clips[index].graph.encode()) == source_sha for index in indices),
         "current actor occurrence or role inventory differs")
    banks = [bank for bank in proof.banks if any(rows[slot-1]["occurrences"] == occurrences for slot in bank.shaders)]
    need(len(banks) == 1, "current actor cage bank is missing or ambiguous")
    bank, = banks
    need(all(rows[slot-1]["slot"] == slot and rows[slot-1]["occurrences"] == occurrences for slot in bank.shaders),
         "current actor bank is not restricted to its source occurrences")
    return bank


def cage_pair(model, bank):
    import nwp_raster_cage as cage

    parameters = [p for p in model.parameters if p.type in cage.TYPES and p.parameter_id in bank.resources]
    typed = {p.type: p.value for p in parameters}
    need(len(parameters) == len(typed) == 2 and set(typed) == cage.TYPES, "current actor cage pair is incomplete")
    return typed[cage.VERTEX_TYPE], typed[cage.INDEX_TYPE]


def current_linked_roles(model, rows, film):
    import nwp_raster as wire
    import nwp_raster_cage as cage

    proof = wire.parse_ownership(model)
    need(len(rows) == len(model.shaders) == CURRENT_LINKED_ROLES and len(proof.banks) == 3 and
         sum(p.type in cage.TYPES for p in model.parameters) == 4, "current linked program inventory differs")
    bank = authored_bank(proof, rows, film, (1, 7, 10), CURRENT_SOURCE_SHA256)
    return_bank = authored_bank(proof, rows, film, start003.OCCURRENCES, start003.SOURCE_SHA256)
    need(len(bank.parts) == len(return_bank.parts) == 4 and len(bank.shaders) == CURRENT_DIRECT_ROLES and
         len(return_bank.shaders) == start003.ROLES and bank.resources.isdisjoint(return_bank.resources),
         "current actor banks or independent resource ownership differ")
    for group, expected in ((bank, CURRENT_CAGE), (return_bank, start003.CAGE)):
        need(tuple((len(raw), historical.sha(raw)) for raw in cage_pair(model, group)) == expected,
             "current linked actor is missing its exact source cage pair")
    spatial = tuple(op.operands[-1].value for op in bank.body if op.opcode == "frame.dispatch")
    need(len(spatial) == len(set(spatial)) == 7 and set(spatial) <= bank.shaders
         and tuple(model.shaders[slot-1].entry_point for slot in spatial) ==
         ("RasterSpatialSeedCS", *("RasterSpatialTapCS",)*5, "RasterOutputCS")
         and all(model.shaders[slot-1].entry_point != "RasterSectionCS" for slot in bank.shaders),
         "current actor shader or spatial role order differs")
    need(tuple(rows[slot-1]["ordinal"] for slot in spatial) == tuple(range(70, 77)),
         "current actor spatial source ordinals differ")
    return spatial


NEUTRAL_EXTENT = (96, 96)
NEUTRAL_TICK = 174541
DIRECT_TICKS = (174541, 357946, 369877)
LINKED_TICKS = (349083, 1867458, 1910752, 349083)
LIVE_TICKS = dict(zip(LINKED_TICKS[:3], DIRECT_TICKS, strict=True))
ROLE_REQUESTS = 330
WORK_SECONDS = 360
CLEANUP_SECONDS = 30
FRAME_LIMIT = 11
ACQUIRED_BYTES = 232833024
NEUTRAL_ROLES = 25
COMPILER_FILES = ("dxc.exe", "dxcompiler.dll", "dxil.dll")
INVENTORY = "inventory.json"
SESSIONS = {
    "actor_neutral_reload": (NEUTRAL_TICK,)*3,
    "actor_neutral_cold": (NEUTRAL_TICK,),
    "actor_direct": DIRECT_TICKS,
    "actor_linked": LINKED_TICKS,
}


def neutral_documents(actual):
    a = deepcopy(actual)
    a.settings.update(nw06_output_width="96", nw06_output_height="96")
    for key in ("rgb_filter", "screen_layers"):
        a.nodes["render"].params.pop(key)
    a.nodes["render"].params["content_aspect"] = ["1", "1"]
    a.nodes["camera"].params.update(position=["0","0.5","-6"], euler_radians=["0"]*3,
                                    projection_scale=["2.5","2.5"], near=["0.125"], far=["256"])
    a.nodes["box"].params.update(scale=["0.8","2","0.25"], translation=["0.25","0","0"], tessellation=["1"]*3)
    a.nodes["smooth"].params["iterations"] = ["0"]
    motion = json.loads(a.nodes["scene"].params["transforms"][0])
    motion["stages"] = [dict(scale=[1,1,1], rotation_turns=[0,0,0], translation=[0,0,0])]
    set_json(a, "scene", "transforms", motion)
    a.nodes["render"].inputs["material_aux"] = ("glow_material", "out")
    for key in ("text_material", "digits_gpu", "digits"):
        del a.nodes[key]
    a.nodes["glow_material"].params.update(emissive=["1"]*3, diffuse=["0"]*3, ambient=["0"]*3,
        uv_scale=["0"]*3, uv_rotation=["0"]*3, uv_translation=["0.25","0.25","0"])
    outside = dict(type="glow_rect", center=[-2,-2], radius=[0,0], half_size=[0,0],
                   rgba8=[0,0,0,0], alpha=0, power=0)
    set_json(a, "glow", "recipe", dict(version=1, width=2, height=2, base_rgba8=[192,40,176,255], layers=[outside]))
    noise = json.loads(a.nodes["actor_uv_image"].params["recipe"][0]); noise["layers"] = [outside]
    set_json(a, "actor_reflect_image", "recipe", noise)
    set_json(a, "actor_uv_image", "recipe", dict(version=2, width=2, height=2,
        base=dict(type="flat", rgba8=[0,0,192,0]), layers=[{**outside,"center":[0,0],"alpha":1.5,"rgba8":[0,0,161,255]}]))
    for key, uv in (("actor_replace", [str(19.5/256), str(.5/256), "0"]),
                    ("actor_smooth", ["0.25","0.25","0"])):
        a.nodes[key].params.update(coordinates=["uv0"], emissive=["1"]*3, diffuse=["0"]*3, ambient=["0"]*3,
            specular=["0"]*3, specular_power=["0"], specular_mode=["off"], uv_scale=["0"]*3,
            uv_rotation=["0"]*3, uv_translation=uv)
    c = deepcopy(a)
    section = json.loads(c.nodes["actor_surface"].params["recipe"][0])
    leg, = (piece for piece in section["parts"] if piece["name"] == "far_leg")
    need(leg["sections"][2][3] == .6, "neutral C no longer selects the reviewed radius")
    leg["sections"][2][3] = 1.
    set_json(c, "actor_surface", "recipe", section)
    for document in (a,c):
        need(not historical.compiler.validate_graph_document(document), "neutral actor graph is not editable")
    return a, c


def set_json(document, node, key, value):
    document.nodes[node].params[key] = [json.dumps(value, separators=(",", ":"))]


def neutral_pixels(raw):
    import struct

    need(len(raw) == 96*96*16, "neutral pixel extent differs")
    for (x,y), rgb in (((48,54),(103,92,121)), ((55,57),(192,40,176))):
        for row in range(y-2,y+3):
            for col in range(x-2,x+3):
                values = struct.unpack_from("<4f", raw, 16*(row*96+col))
                need(values[3] == 1 and all(abs(v-code/255) <= 2**-20 for v,code in zip(values[:3],rgb,strict=True)),
                     f"neutral group depth/material discriminator differs at ({col},{row})")


def source_package(source, output, dxc, cache):
    import nwp_package as nwp

    historical.host.command([sys.executable, ROOT / "tools/nodewerkc.py", "compile-package", source, output,
                             "--dxc", dxc, "--report", output.with_suffix(".json"),
                             "--cache-dir", cache], cwd=ROOT, log=output.with_suffix(".log"))
    model = nwp.decode_package(output.read_bytes(), allow_dev=False)
    need(model.flags & 1, "native actor package is not pinned release output")
    return model


def replay_roles(generated, compiled, slots, dxc, folder):
    folder.mkdir()
    checks = {}
    for slot in slots:
        destination = folder / f"role-{slot}"
        checks[slot] = historical.windows_role(generated[slot-1], compiled.shaders[slot-1].blob,
            f"raster-{slot}", destination, dxc)
    return checks


def changed_role(old, replacement, expected):
    roles = tuple((index, role.generated) for index,(before,role) in enumerate(zip(old.shaders,replacement.shaders,strict=True), 1)
                  if before.generated != role.generated)
    need(len(roles) == 1 and roles[0][1].entry_point == expected, "neutral material edit changed another shader role")
    return roles[0]


def reject_mutant(generated, expected_blob, stem, output, dxc):
    blob = historical.compile_windows_source(generated, stem, output, dxc)
    try:
        historical.require_role_bytes(expected_blob, blob)
    except ValueError:
        return hashlib.sha256(blob).hexdigest()
    raise ValueError("start004 actor: compiled wrong-source program was admitted")


def capture_neutral(reader, packages, work, receipt, deadline):
    import bunt_film_native as capture

    frames = []
    def measure(tick,path,elapsed,stats):
        measured = capture.scan_frame(path, width=96, height=96)
        raw = path.read_bytes()
        neutral_pixels(raw)
        if len(frames) == 1:
            need(raw != frames[0], "neutral edited frame did not change")
        elif len(frames) == 2:
            need(raw == frames[0], "restored neutral A differs")
        elif len(frames) == 3:
            need(raw == frames[1], "hot and cold neutral C differ")
        frames.append(raw)
        return dict(path=path.relative_to(work).as_posix(), elapsed_ms=elapsed, stats=stats, **measured)

    common = dict(frame_limit=11, offline_frame_wait_ms=5000, deadline=deadline, validation=True,
                  observation_roles=SESSIONS, cleanup_seconds=30, graceful_quit_seconds=10, extent=NEUTRAL_EXTENT)
    for name in ("actor_neutral_reload", "actor_neutral_cold"):
        options = dict(common, observation_role=name)
        if name == "actor_neutral_reload":
            options["reload_packages"] = (packages["c"], packages["a"])
        capture._capture_session(reader, packages["a" if name.endswith("reload") else "c"], SESSIONS[name],
                                 work/name, receipt, measure, **options)


def capture_live(reader, packages, work, receipt, deadline):
    import bunt_film_native as capture

    baselines = {}
    def measure_direct(tick,path,elapsed,stats):
        baselines[tick] = path
        return dict(path=path.relative_to(work).as_posix(), elapsed_ms=elapsed, stats=stats, **capture.scan_frame(path))

    def compare_linked(tick,path,elapsed,stats):
        source = baselines[LIVE_TICKS[tick]]
        result = capture.scan_frame(path, baseline=source)
        path.unlink()
        return dict(compared_direct_tick=LIVE_TICKS[tick], elapsed_ms=elapsed, stats=stats, **result)

    for name, callback in (("actor_direct",measure_direct), ("actor_linked",compare_linked)):
        capture._capture_session(reader, packages[name], SESSIONS[name], work/name, receipt, callback,
            frame_limit=11, offline_frame_wait_ms=5000, observation_role=name, observation_roles=SESSIONS,
            deadline=deadline, validation=True, cleanup_seconds=30, graceful_quit_seconds=10)


def historical_peer_baseline(args, originals, source_dir, revision, tree, reader_sha, dxc_sha, adapter):
    receipt = args.historical_receipt
    expected = {"format": "nodewerk.start004-projection-native.v2", "scope": "historical_projection_spatial_compatibility",
                "status": "passed", "phase": "complete", "live_adoption_checked": False,
                "revision": revision, "tree": tree, "reader_sha256": reader_sha, "dxc_sha256": dxc_sha,
                "adapter": adapter, "frames_submitted": historical.FRAME_LIMIT, "frames_captured": historical.FRAME_LIMIT,
                "actions": historical.actions_identity(revision, tree)}
    old = read_receipt(receipt)
    need(all(old.get(key) == value for key, value in expected.items()), "historical projection receipt differs")
    need(old["shared_reader_receipt_sha256"] == historical.host.digest(args.reader_receipt)
         and old["historical_v3_stage_sha256"] == {name: historical.sha(raw)
              for name, raw in historical.historical_v3_sources(originals).items()},
         "historical projection source or reader authority differs")
    package = receipt.with_name("actual-color-linked.nwp")
    need(package.is_file() and not package.is_symlink() and package.stat().st_size <= 64 * 1024**2
         and historical.host.digest(package) == old["package_sha256"]["actual-color-linked"],
         "historical linked package differs from the successful observation")
    import nwp_package as nwp

    model = nwp.decode_package(package.read_bytes(), allow_dev=False)
    master = historical.stage_historical_v3(source_dir / "historical-v3-master", originals)
    document = historical.compiler.load_graph(master)
    graph = historical.parse(historical.historical_v3_source(), historical.STOCK)
    generated, _, _, _ = historical.linked_model(document, graph, originals, model, current=True)
    need(len(generated) == 111, "historical linked role inventory differs")
    return model, generated


def shader_key(shader):
    return (shader.hlsl_sha256, shader.entry_point, shader.target, shader.family, shader.thread_group)


def compare_roles(expected_keys, expected_records, keys, records):
    count = 0
    for lhs, lrecord, rhs, rrecord in zip(expected_keys, expected_records, keys, records, strict=True):
        need(shader_key(lhs) == shader_key(rhs), "generated source role differs")
        historical.require_role_bytes(lrecord.blob, rrecord.blob)
        count += 1
    return count


def live_source_mutants(document, generated, model, dxc, folder):
    folder.mkdir()
    reset = deepcopy(document)
    transforms = json.loads(reset.nodes["actor_scene"].params["transforms"][0])
    transforms["stages"][0]["translation"][1] = 0
    set_json(reset, "actor_scene", "transforms", transforms)
    reflection = deepcopy(document)
    reflection.nodes["actor_replace"].params["coordinates"] = ["camera_normal"]
    checks = {}
    for name, changed in (("actor-reset", reset), ("reflection-as-normal", reflection)):
        slot = 44
        shader = raster.lower_program(changed).shaders[slot-1].generated
        need(shader.entry_point == generated[slot-1].entry_point == "RasterVS"
             and shader.hlsl != generated[slot-1].hlsl, "live mutant did not change the selected actor VS")
        checks[name] = reject_mutant(shader, model.shaders[slot-1].blob,
                                    f"raster-{slot}", folder/name, dxc)
    return checks


def read_receipt(path):
    from release_samples import load

    need(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= 1024**2,
         "invalid reader or historical receipt input")
    return load(path.read_bytes())


def checked_compiler(reader_receipt, dxc, revision):
    host = historical.host
    previous = read_receipt(reader_receipt.with_name("toolchain.json"))
    observed = host.toolchain(ROOT, reader_receipt.with_name("bootstrap-provenance.json"), dxc, revision)
    need(all(observed["files"][name] == previous["files"][name] for name in COMPILER_FILES)
         and observed["dxc_banner"] == previous["dxc_banner"], "active compiler executable, DLL or banner differs")
    return {"banner": observed["dxc_banner"], "files": {name: observed["files"][name] for name in COMPILER_FILES}}


def collect(args, receipt, deadline):
    host = historical.host
    revision, tree = host.git(ROOT, "rev-parse", "HEAD"), host.git(ROOT, "rev-parse", "HEAD^{tree}")
    need(args.revision == revision and not host.git(ROOT, "status", "--porcelain", "--untracked-files=no"),
         "worktree differs from the exact authored revision")
    reader, reader_receipt = historical.observation_reader(args.reader_receipt, revision, tree, args.dxc)
    reader_sha, dxc_sha = host.digest(reader), host.digest(args.dxc)
    historical_record = read_receipt(args.historical_receipt)
    adapter = historical_record["adapter"]
    need("adapter" not in reader_receipt or reader_receipt["adapter"] == adapter,
         "historical actor proof names another adapter")
    compiler = checked_compiler(args.reader_receipt, args.dxc, revision)
    receipt.update(revision=revision, tree=tree, adapter=adapter, reader_sha256=reader_sha, dxc_sha256=dxc_sha,
                   historical_receipt_sha256=host.digest(args.historical_receipt),
                   reader_receipt_sha256=host.digest(args.reader_receipt), compiler=compiler,
                   actions=historical.actions_identity(revision, tree))
    originals = historical.authenticated_sources()
    frozen = historical_v4_sources(originals)
    actual = adopted_graph(frozen[historical.STOCK])
    source_dir = args.out / "source"
    source_dir.mkdir()
    baseline, old_generated = historical_peer_baseline(args, originals, source_dir, revision, tree,
                                                      reader_sha, dxc_sha, adapter)
    sources = {}
    packages = {}
    receipt.update(source_sha256={"live": SOURCE_SHA256, "historical-v3": historical.HISTORICAL_V3_CHILD_SHA256},
                   ordinary_role_counts={}, windows_roles={}, negative_controls={}, package_sha256={})
    receipt["historical_v4_stage"] = {"commit": HISTORICAL_V4_COMMIT, "tree": HISTORICAL_V4_TREE,
                                     "sha256": {name: historical.sha(raw) for name, raw in frozen.items()}}

    receipt["phase"] = "neutral compilation and source replay"
    neutral = neutral_documents(actual)
    neutral_models = {}
    neutral_leaves = {}
    for role, doc in zip(("a", "c"), neutral, strict=True):
        source = sources[role] = source_dir / f"actor-{role}.nwgraph"
        source.write_text(historical.compiler.emit_semantic_graph_text(doc), encoding="utf-8", newline="\n")
        receipt["source_sha256"][role] = host.digest(source)
        packages[role] = args.out / f"actor-{role}.nwp"
        model = neutral_models[role] = source_package(source, packages[role], args.dxc, args.cache)
        neutral_leaves[role] = historical.direct_model(historical.compiler.load_graph(source), model)
        need(len(model.shaders) == NEUTRAL_ROLES, "neutral role count differs")
        receipt["ordinary_role_counts"][role] = len(model.shaders)
        receipt["package_sha256"][role] = host.digest(packages[role])
    a, c = neutral_leaves["a"], neutral_leaves["c"]
    changed_slot, _ = changed_role(a, c, "RasterSectionCS")
    generated = {key: tuple(role.generated for role in leaf.shaders) for key, leaf in neutral_leaves.items()}
    for key, slots in (("a", range(1, NEUTRAL_ROLES+1)), ("c", (changed_slot,))):
        receipt["windows_roles"][key] = replay_roles(generated[key], neutral_models[key], slots, args.dxc,
                                                   args.out / f"replay-{key}")
    unchanged = [i for i in range(NEUTRAL_ROLES) if i+1 != changed_slot]
    need(compare_roles([generated["a"][i] for i in unchanged], [neutral_models["a"].shaders[i] for i in unchanged],
                       [generated["c"][i] for i in unchanged], [neutral_models["c"].shaders[i] for i in unchanged]) == 24,
         "neutral edit preserved the wrong source role count")
    noise_role, = [(i, s) for i, s in enumerate(generated["a"], 1) if "int(factor)" in s.hlsl]
    i, noise = noise_role
    rne = replace(noise, hlsl=noise.hlsl.replace("int(factor)", "int(round(factor))"))
    receipt["negative_controls"]["noise-rne"] = reject_mutant(rne, neutral_models["a"].shaders[i-1].blob,
                                                              f"raster-{i}", args.out/"mutant-noise-rne", args.dxc)
    need(checked_compiler(args.reader_receipt, args.dxc, revision) == compiler, "neutral compiler changed during replay")
    receipt["phase"] = "neutral A/C/A and cold C"
    capture_neutral(reader, packages, args.out, receipt, deadline)

    receipt["phase"] = "live compilation and source replay"
    sources["actor_direct"] = source_dir / historical.STOCK
    sources["actor_direct"].write_bytes(frozen[historical.STOCK])
    sources["actor_linked"] = historical.stage_snapshot(source_dir / "historical-v4-master", frozen)
    models = {}
    for role in ("actor_direct", "actor_linked"):
        packages[role] = args.out / f"{role}.nwp"
        models[role] = source_package(sources[role], packages[role], args.dxc, args.cache)
        receipt["ordinary_role_counts"][role] = len(models[role].shaders)
        receipt["package_sha256"][role] = host.digest(packages[role])
    direct, linked = (models[role] for role in ("actor_direct", "actor_linked"))
    direct_report = read_receipt(packages["actor_direct"].with_suffix(".json"))
    need(direct_report["source_graph"]["canonical_semantic_digest"] == SOURCE_SEMANTIC_DIGEST
         and direct_report["source_graph"]["semantic_digest_test_identity"] is False,
         "ordinary actor compiler did not authenticate the live canonical source")
    direct_roles = tuple(role.generated for role in historical.direct_model(
        historical.compiler.load_graph(sources["actor_direct"]), direct).shaders)
    doc = historical.compiler.load_graph(sources["actor_linked"])
    historical.check_staged_master(doc, frozen)
    film, lowered = historical.canonical_linked_model(doc, originals, linked, historical.STOCK, frozen[historical.STOCK])
    linked_roles = lowered[5]
    rows = historical.raster_program_rows(doc, film, linked, lowered)
    spatial = linked_spatial_roles(linked, rows)
    need((len(direct_roles), len(linked_roles)) == (DIRECT_ROLES, HISTORICAL_LINKED_ROLES),
         "historical actor compiler role budget differs")
    receipt["windows_roles"]["actor_direct"] = replay_roles(direct_roles, direct, range(1, DIRECT_ROLES+1),
                                                           args.dxc, args.out/"replay-live")
    receipt["linked_role_match"] = {
        "direct": compare_roles(direct_roles, direct.shaders, linked_roles[28:86], linked.shaders[28:86]),
        "historical": compare_roles(old_generated[:28] + old_generated[62:], baseline.shaders[:28] + baseline.shaders[62:],
                                   linked_roles[:28] + linked_roles[86:], linked.shaders[:28] + linked.shaders[86:])}
    need(receipt["linked_role_match"] == {"direct": 58, "historical": 77}, "linked source correspondence differs")
    receipt["negative_controls"].update(live_source_mutants(actual, direct_roles, direct, args.dxc, args.out/"mutants-live"))
    for key, (target, donor) in (("wrong-filter-tap", spatial[1:3]), ("wrong-room-vs", (78, 76))):
        expected = linked.shaders[target-1].blob
        receipt["negative_controls"][key] = historical.reject_compiled_donor(
            linked, target, donor, lambda changed: historical.require_role_bytes(expected, changed.shaders[target-1].blob))
    need(checked_compiler(args.reader_receipt, args.dxc, revision) == compiler, "live compiler changed during replay")
    count = sum(receipt["ordinary_role_counts"].values()) + sum(map(len, receipt["windows_roles"].values())) + 3
    need(count == ROLE_REQUESTS, "actor compiler request inventory differs")
    receipt["phase"] = "paired direct and linked observations"
    capture_live(reader, packages, args.out, receipt, deadline)
    need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAME_LIMIT and len(receipt["sessions"]) == len(SESSIONS),
         "incomplete actor session inventory")
    need(sum(frame["bytes"] for session in receipt["sessions"] for frame in session["captures"]) == ACQUIRED_BYTES,
         "actor capture byte inventory differs")
    need(all(host.digest(path) == receipt["package_sha256"][role] for role, path in packages.items())
         and host.digest(reader) == reader_sha and host.digest(args.dxc) == dxc_sha, "actor package or tool changed")
    receipt["phase"] = "complete"


def evidence_inventory(folder, deadline):
    from bunt_film_native import filehash

    files = {}
    for path in sorted(folder.rglob("*")):
        need(time.monotonic() < deadline, "actor evidence seal exceeded the absolute deadline")
        need(not path.is_symlink() and (path.is_dir() or path.is_file()), "nonordinary actor evidence member")
        if path.is_file() and path != folder/INVENTORY:
            files[path.relative_to(folder).as_posix()] = {
                "bytes": path.stat().st_size, "sha256": filehash(path)}
    need(time.monotonic() < deadline, "actor evidence seal exceeded the absolute deadline")
    return files


def seal(folder, deadline, started):
    files = evidence_inventory(folder, deadline)
    manifest = dict(format="nodewerk.start004-actor-evidence.v1", files=files,
                    elapsed_seconds=time.monotonic() - started)
    with (folder/INVENTORY).open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2, sort_keys=True)
        stream.write("\n")
    need(time.monotonic() < deadline, "actor evidence seal exceeded the absolute deadline")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader-receipt", type=Path, required=True)
    parser.add_argument("--historical-receipt", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--dxc", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    for name in ("reader_receipt", "historical_receipt", "dxc", "out"):
        setattr(args, name, getattr(args, name).absolute())
    from tempfile import TemporaryDirectory

    started = time.monotonic()
    deadline = started + WORK_SECONDS
    args.out.mkdir(parents=True, exist_ok=False)
    host = historical.host
    previous, host._command_deadline = host._command_deadline, deadline - CLEANUP_SECONDS
    receipt = dict(format="nodewerk.start004-actor-native.v1", status="stopped", phase="reader eligibility",
                   sessions=[], frames_submitted=0, frames_captured=0, frame_budget=FRAME_LIMIT,
                   work_seconds=WORK_SECONDS, cleanup_seconds=CLEANUP_SECONDS, offline_frame_wait_ms=5000)
    try:
        need(sys.platform == "win32", "requires actual Windows D3D12 execution")
        with TemporaryDirectory(prefix="start004-actor-compiler-") as scratch:
            args.cache = Path(scratch)
            collect(args, receipt, deadline)
        host.remaining(1)
        receipt["status"] = "passed"
    except Exception as exc:
        receipt.update(reason=str(exc), failure_type=type(exc).__name__)
    finally:
        host._command_deadline = previous
        receipt["elapsed_seconds_before_seal"] = time.monotonic() - started
        path = args.out/"receipt.json"
        host.save(path, json.loads(json.dumps(receipt, default=str)))
        try:
            seal(args.out, deadline, started)
        except (OSError, ValueError) as exc:
            (args.out/INVENTORY).unlink(missing_ok=True)
            if receipt["status"] == "passed":
                receipt.update(status="stopped", phase="evidence seal", reason=str(exc), failure_type=type(exc).__name__)
            else:
                receipt["seal_failure"] = str(exc)
            host.save(path, json.loads(json.dumps(receipt, default=str)))
    print(json.dumps({key: receipt.get(key) for key in ("status", "phase", "reason", "frames_submitted", "frames_captured")}))
    return int(receipt["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
