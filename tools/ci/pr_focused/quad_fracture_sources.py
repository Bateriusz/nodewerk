"""Frozen disposable neutral source closure and independent package binding."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from struct import unpack_from

import film_quad_fracture as quad
import nw03_compiler as compiler
import nw13_audio as audio
import nw13_film as film
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as wire
from quad_fracture_shader_verify import source_demands, verify_roles

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = ROOT / "fixtures"
FRACTURE = FIXTURES / "nw13/quad-fracture/neutral.nwgraph"
STOCK = FIXTURES / "release-samples/point-shadow/neutral-stock.nwgraph"
TEMPLATE = FIXTURES / "whole_film/projection-translation"
TAP = Path(__file__).with_name("quad_fracture_tap.hlsl")
SOURCE_SHA256 = {
    FRACTURE: "5fa93943831fd67f97b552b8d4fb24b1b3cd7eed12fb43c007ba1ba761d2be3d",
    STOCK: "d82f695f3c48763ece3fd399415bd890dae64f0ed7b16556d08f26005a3f9df2",
    TEMPLATE / "neutral-clock.song.json": "0e005affeef9ffd6ab60ef4bbb0596ad52b2ef74b3ec45f3b25c8461ff6be543",
    TEMPLATE / "neutral-film.nwgraph": "a7bf63e553606684e6f78863aa568b0a134ad67d35b0c6c463039b66ccfd0b05",
}
ARM_SHA256 = {
    "direct": "5fa93943831fd67f97b552b8d4fb24b1b3cd7eed12fb43c007ba1ba761d2be3d",
    "fallback": "df052c564f9270b0e7f455224b555aebdda34cb8c5454a0a108c6dc6d72286bb",
    "linked": "ea4bb707e09108f8490f6b83cde4e7585a36340a939053f8d284d84f7c522247",
}
EXTENT, FHD = (64, 48), (1920, 1080)
CLOCKS = ((0, 2400, 0), (2400, 4799, 1))
ORDINARY = ("direct", "fallback", "linked")
ARMS = ("direct", "direct-tap", "fallback", "fallback-tap")
TICKS = {"direct": (0, 2399), "direct-tap": (0, 2399), "fallback": (0,), "fallback-tap": (0,)}
PIN = "1.8.2407.7"
ENTRIES = ("CSMain", "FilmPrepare", "FilmRefit")
NFS = b"NFS1"
TAP_MARK = "    int2 local=int2(pixel.xy)-corner;"
TILE_SAMPLE = """        if (all(pixelCoord>=0) && pixelCoord.x<FRAME_WIDTH && pixelCoord.y<FRAME_HEIGHT)
            value=scenePixel(pixelCoord,cam,t,stateBase,FILM_OBJECT_ARG depth);
"""
SPARSE_DEFINES = {
    "FRAME_WIDTH": "64", "FRAME_HEIGHT": "48", "FILM_CAPTURE_DEPTH": "0", "BLOOM_RADIUS": "0",
    "BLOOM_GAIN": "0.0", "TONEMAP_ENABLED": "0", "RAY_SAMPLES": "1", "REFLECTIONS": "0", "LIGHT_COUNT": "1u",
}
PRIMARY_MARK = """    float3 forward=normalize(cam.target-cam.eye), right=normalize(cross(forward,cam.up));
    float3 up=normalize(cross(right,forward));
    float2 q=(uv*2-1)*tan(radians(cam.lens.x)*0.5)*float2(cam.lens.y,-1);
    float3 ray=normalize(forward+q.x*right+q.y*up);
    float projection=dot(ray,forward);"""
SHADOW_MARK = """        float3 delta=light.position-hit.position;
        float d=length(delta);
        if (light.intensity==0 || d>=light.range || d<EPS) continue;
        float3 toward=delta/d;
        float cosine=dot(hit.normal,toward);
        if (cosine<=0) continue;
        Hit occluder;
        if (SHADOWS && trace(FILM_OBJECT_ARG hit.position+toward*4*EPS,toward,0,d-2*EPS,hit.objectId,stateBase,true,occluder)) continue;"""


def need(condition, reason):
    if not condition:
        raise ValueError("neutral quad-fracture proof: " + reason)


def digest(data):
    return sha256(data).hexdigest()


def json_text(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)


def save(path, doc):
    path.write_bytes(compiler.emit_semantic_graph_text(doc).encode())


def film_node(doc):
    node, = compiler._reachable_shader_roots(doc)
    need(node.operator_id == film.OPERATOR, "expected the ordinary film root")
    return node


def linked_child(source, target):
    doc = compiler.load_graph(source)
    doc.settings.update(nw05_output_width="1920", nw05_output_height="1080")
    node = film_node(doc)
    production = json.loads(node.params["production"][0])
    scene = json.loads(node.params["scene"][0])
    need(scene["duration_ticks"] == scene["cameras"][0]["shots"][0]["end_tick"] == 2400,
         "linked source shot endpoint differs")
    production["rendering"].update(width=1920, height=1080)
    scene["cameras"][0]["shots"][0]["projection"]["aspect"] = 16/9
    node.params.update(production=[json_text(production)], scene=[json_text(scene)])
    save(target, doc)


def inputs(stage):
    need({p:digest(p.read_bytes()) for p in SOURCE_SHA256} == SOURCE_SHA256, "frozen neutral fixture changed")
    fallback = compiler.load_graph(FRACTURE)
    root = film_node(fallback)
    scene = json.loads(root.params["scene"][0])
    need(scene["objects"][1]["id"] == "excluded", "wrong fallback stock transform")
    scene["bounds"]["maximum"][0] = 400000
    scene["objects"][1]["transform"]["position"][0] = 300000
    root.params["scene"] = [json_text(scene)]
    save(stage / "fallback.nwgraph", fallback)

    linked_child(STOCK, stage / "stock.nwgraph")
    linked_child(FRACTURE, stage / "fracture.nwgraph")
    clock = json.loads((TEMPLATE / "neutral-clock.song.json").read_bytes())
    clock["duration_ticks"] = 4799
    (stage / "neutral-clock.song.json").write_bytes(json_text(clock).encode())
    doc = compiler.load_graph(TEMPLATE / "neutral-film.nwgraph")
    plate = doc.nodes["plate"]
    shot = deepcopy(plate)
    shot.node_id = "fracture"
    shot.inputs = {"previous": ("plate", "out")}
    shot.params = dict(production=["fracture.nwgraph"], label=["Ordered quad"], duration=["2399"], local_start=["1"])
    plate.params = dict(production=["stock.nwgraph"], label=["Stock"], duration=["2400"], local_start=["0"])
    doc.nodes["fracture"] = shot
    doc.nodes["sequence"].inputs["clips"] = ("fracture", "out")
    doc.nodes["score"].params["sha256"] = [digest(audio.compile_to_nwas(clock))]
    save(stage / "neutral-film.nwgraph", doc)
    paths = {"direct": FRACTURE, "fallback": stage / "fallback.nwgraph", "linked": stage / "neutral-film.nwgraph"}
    need({name:digest(path.read_bytes()) for name,path in paths.items()} == ARM_SHA256, "derived neutral arms differ")
    return paths


def direct_lower(path):
    doc = compiler.load_graph(path)
    root = film_node(doc)
    data, dispatch, report = film.admit_film(doc, root)
    _, recipes, bounds, scene, settings, particles = data
    need(dispatch.extent == EXTENT and dispatch.profile == "production-v1" and particles is None
         and tuple(scene.objects) == ("wall", "excluded", "remaining", "cells:0", "cells:1")
         and tuple(scene.lights) == ("lamp",), "foreign direct scene shape")
    generated, errors = compiler.lower_to_fused_hlsl(doc, point_shadow_primary=False)
    need(not errors and len(generated) == 1 and generated[0].entry_point == "CSMain"
         and report["prepared_scene_bytes"] == 2448 and report["work_units"] == 22897,
         "incomplete direct program or frozen work differs")
    sample = replace(generated[0], execution_order=2)
    generated = (sample, replace(sample, specialization_id=sample.specialization_id + ".prepare",
                                 entry_point="FilmPrepare", execution_order=0),
                 replace(sample, specialization_id=sample.specialization_id + ".refit",
                         entry_point="FilmRefit", execution_order=1))
    blob = film.packed_scene(scene, recipes, bounds, settings["rendering"]["epsilon"])
    return doc, dispatch, scene, settings, blob, generated


def tap_source(sample):
    source = sample.hlsl
    for landmark in (TAP_MARK, TILE_SAMPLE, PRIMARY_MARK, SHADOW_MARK,
                     "float2 uv=(float2(pixel)+jitter)/float2(FRAME_WIDTH,FRAME_HEIGHT);",
                     "RAY_SAMPLES==1 ? float2(.5,.5)",
                     "void applyDust(uint lane,uint2 group,int2 corner,uint t,uint stateBase,Camera cam){}"):
        need(source.count(landmark) == 1, "observer source landmark differs: " + landmark)
    lines = source.splitlines()
    need(all(lines.count(f"#define {name} {value}") == 1 for name, value in SPARSE_DEFINES.items()),
         "sparse observer requires the frozen extent, single sample and light, and disabled image effects")
    need("cam.lens.z/projection,cam.lens.w/projection,0xffffffffu,stateBase,false,hit)" in source,
         "observer near and far convention differs")
    # Retain tile initialization and every group barrier. The tap shades only the four observed RGB sites.
    source = source.replace(TILE_SAMPLE, "")
    return replace(sample, hlsl=source.replace(TAP_MARK, TAP.read_text(encoding="utf-8") + TAP_MARK))


def package(path, *, windows=True):
    raw = path.read_bytes()
    model = wire.decode_package(raw, allow_dev=not windows)
    need(wire.encode_package(model) == raw, "noncanonical package: " + path.name)
    if windows:
        need(model.capability.toolchain_identity == "dxc:" + PIN, "foreign Windows DXC")
    return model


def direct_model(path, model, *, windows=True):
    doc, dispatch, _, _, _, generated = direct_lower(path)
    need(len(model.shaders) == 3, "direct shape differs")
    identity = doc.semantic_identity()
    need(not identity.is_test, "noncanonical direct graph")
    expected = compiler._build_package(
        doc, generated, {s.specialization_key: {"blob": r.blob} for s, r in zip(generated, model.shaders, strict=True)},
        semantic_digest=identity.digest, dxc_identity=model.capability.toolchain_identity,
        dxc_version=model.capability.toolchain_dxc_version, optimization="O2", release=windows, film_dispatch=dispatch)
    need(wire.encode_package(expected) == wire.encode_package(model), "direct program differs from ordinary lowering")
    return generated


def linked_model(path, model, direct_recipe):
    doc = compiler.load_graph(path)
    movie = composition.read(doc)
    need(tuple((c.start, c.end, c.local_start) for c in movie.clips) == CLOCKS and movie.end == 4799
         and movie.credit is None and not movie.titles, "foreign linked clock")
    for clip in movie.clips:
        authored, errors = compiler.parse_graph_text(clip.graph, source_name=clip.target)
        need(authored is not None and not errors, "foreign linked scene source")
        node = film_node(authored)
        data, dimensions, _ = film.admit_film(authored, node, portable_scene=True)
        _, _, _, scene, settings, _ = data
        need(dimensions.extent == FHD and scene.shots[-1].end_tick == 2400 and scene.shots[0].aspect == 16/9,
             "linked full projection or source clock differs")
        timeline, _ = film.film_timing(scene, settings)
        local = (1, 2399) if clip.start == 2400 else (0, 2399)
        need(tuple(timeline.at(tick)["action_tick"] for tick in local) == local, "linked action clock differs")
    lowered = whole.lower_program(doc, movie, whole.overlay_atlas(movie, FHD), FHD)
    resources, params, init, frame, selected, generated, _ = lowered
    roots = whole.program_roots(selected)
    need((list(model.resources), list(model.parameters), list(model.initialization), list(model.frame),
          list(model.root_signatures), model.audio_song) == (resources, params, init, frame, roots, movie.score),
         "linked resources, program, score, or clocks differ from ordinary lowering")
    root_ids = whole.shader_root_ids(init)
    need(len(model.shaders) == len(generated), "linked shader inventory differs")
    for slot, (actual, shader) in enumerate(zip(model.shaders, generated, strict=True), 1):
        need(actual == wire.ShaderRecord(slot, shader.entry_point, shader.target, actual.blob, root_ids[slot],
                                         shader.family, *shader.thread_group), "linked role descriptor differs")
    demands = source_demands(movie, frame, generated)
    need({(d.cue, d.slot, d.entry) for d in demands} == {(1, k, e) for k, e in enumerate(ENTRIES, 4)},
         "linked selected owner or role order differs")
    blob = next(p.value for p in params if p.parameter_id == 17 and p.type == "film_scene_v1")
    need(recipe_bytes(blob) == direct_recipe, "linked selected recipe differs")
    return generated, tuple((d.slot, d.entry) for d in demands)


def recipe_bytes(blob):
    header = film.scene_table.HEADER.unpack_from(blob)
    tail = header[28] + 4*header[29]
    need(blob[:4] == NFS and header[1] == 5 and unpack_from("<I", blob, tail)[0] == quad.MAGIC,
         "foreign quad recipe table")
    return blob[tail:]


def tapped_package(ordinary, blob):
    return replace(ordinary, shaders=[replace(ordinary.shaders[0], blob=blob), *ordinary.shaders[1:]])


class RoleWindow:
    """Use one pinned tool setup while preserving the verifier's per-scene counts."""
    def __init__(self, tool):
        self.tool = tool
        self.before = tool.metrics()

    def verify(self, **args):
        return self.tool.verify(**args)

    def metrics(self):
        after = self.tool.metrics()
        return {key: after[key]-self.before[key] for key in ("distinct_compiles","matched_slots")}


def replay_programs(params, models, replay, *, windows=True):
    direct_recipe = recipe_bytes(direct_lower(params["direct"])[4])
    need(recipe_bytes(direct_lower(params["fallback"])[4]) == direct_recipe, "fallback recipe differs")
    rows = {}
    ordinary = [(name, direct_model(params[name], models[name], windows=windows), tuple(enumerate(ENTRIES, 1)))
                for name in ("direct", "fallback")]
    linked, demands = linked_model(params["linked"], models["linked"], direct_recipe)
    with replay() as tool:
        for name, generated, roles in (*ordinary, ("linked", linked, demands)):
            rows[name], _ = verify_roles(generated, models[name].shaders, roles, RoleWindow(tool))
            if name == "linked":
                slot = next(i for i, (_, entry) in enumerate(roles) if entry == "CSMain")
                stock = models[name].shaders[0].blob
                need(stock != models[name].shaders[3].blob, "linked donor equals the selected program")
                reject_shader(lambda: tool.verify(hlsl=generated[3].hlsl,slot=slot,actual_dxil=stock,
                                                  entry_point="CSMain"), "linked donor")
                continue
            tap = models[name + "-tap"]
            need(tapped_package(models[name], tap.shaders[0].blob) == tap and tap.shaders[0].blob != models[name].shaders[0].blob,
                 "tap replacement escaped the selected primary slot")
            observer = tap_source(generated[0])
            rows[name + "-tap"] = tool.verify(hlsl=observer.hlsl, slot=90, actual_dxil=tap.shaders[0].blob, entry_point="CSMain")
            reject_shader(lambda: tool.verify(hlsl=generated[0].hlsl, slot=0, actual_dxil=tap.shaders[0].blob,
                                             entry_point="CSMain"), "tap in ordinary partition")
        need(tool.metrics()["matched_slots"] == tool.metrics()["distinct_compiles"] == 11,
             "expected three ordinary three-role banks and two taps")
    return rows


def reject_shader(verify, label):
    try:
        verify()
    except ValueError as exc:
        need("differs from independently compiled program" in str(exc), "wrong shader rejection: " + label)
    else:
        raise ValueError("accepted wrong selected " + label)


def wire_controls(models, stage):
    """Reuse the actual portable C++ and Python readers for the observed packages."""
    sys_path = str(ROOT / "tests")
    import sys

    sys.path.insert(0,sys_path)
    try:
        from test_nw20_cue_package_wire import _exercise_readers, _set_u32, _with_param
    finally:
        sys.path.remove(sys_path)
    cases = [(name,wire.encode_package(models[name]),None) for name in models]
    for name in ("direct","fallback","linked"):
        model = models[name]
        raw = wire.encode_package(model)
        resource = 17 if name=="linked" else 6
        param = next(p for p in model.parameters if p.parameter_id==resource and p.type=="film_scene_v1")
        header = film.scene_table.HEADER.unpack_from(param.value)
        tail = header[28]+4*header[29]
        first = quad.HEADER.unpack_from(param.value,tail)[3]

        def collapsed(blob):
            at = next(header[10]+32*i for i in range(header[5])
                      if film.scene_table.BRANCH.unpack_from(blob,header[10]+32*i)[7]==first)
            out = bytearray(blob)
            out[at+16:at+28] = blob[at:at+12]
            return bytes(out)

        for label, change in (
                ("recipe-version",lambda b:_set_u32(b,tail+4,2)),
                ("prepared-version",lambda b:_set_u32(b,tail+8,2)),
                ("contracted-leaf",collapsed)):
            cases.append((name+"-"+label,_with_param(raw,model,param.name,change),"package_film_scene_table"))
    _exercise_readers(stage,cases)
    return {name:expected or "accepted" for name,_,expected in cases}
