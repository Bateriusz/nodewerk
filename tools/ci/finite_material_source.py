"""Frozen Common inputs, ordinary lowering and exact four-resource schedule."""
from dataclasses import replace
from pathlib import Path

import nw03_compiler as compiler
import nw13_film as film
import nwp_package as nwp
from finite_material_pixels import EXTENT, FRAME_BYTES, need
from point_shadow_reference import digest, parsed

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = "tests/finite_material.nwgraph"
HASHES = {"A": "86805f08a3a31e43577e5412c26a46975c8594c3c57187791b4f928a418fb9ca",
          "B": "657693ab0afd46056453e32e703333b99a3395f39c5d278cbba9b40a37e505df"}
VERSION = "1.8.2407.7"
ENTRIES = ("CSMain", "FilmPrepare", "FilmRefit")
FRAME = (("set_timeline", 1, 0), ("set_root_signature", 1), ("set_root_constants", 0, 1, 4),
         ("set_descriptor_table", 1, "cbv_srv_uav", 2), ("set_descriptor_table", 2, "cbv_srv_uav", 6),
         ("set_descriptor_table", 3, "cbv_srv_uav", 7), ("barrier", 4, 7), ("dispatch", 1, 1, 1, 2),
         ("barrier", 4, 7), ("dispatch", 5, 1, 1, 3), ("barrier", 4, 7), ("dispatch", 8, 6, 1, 1),
         ("present", 2))
INIT = (("create_resource", 1), ("create_resource", 2), ("create_root_signature", 1),
        ("upload_resource", 1), ("create_resource", 6), ("upload_resource", 6), ("create_resource", 7),
        ("create_pipeline", 1, 1), ("create_pipeline", 2, 1), ("create_pipeline", 3, 1))


def sources():
    path = ROOT / FIXTURE
    need(path.stat().st_size <= 65536, "oversize graph")
    a = path.read_bytes()
    marker = rb'\"exclude\":[]'
    need(a.count(marker) == 1, "ambiguous exclusion")
    result = {"A": a, "B": a.replace(marker, rb'\"exclude\":[\"foreign\"]')}
    need({k: digest(v) for k, v in result.items()} == HASHES, "frozen graph changed")
    return result


def instructions(ops, namespace, expected):
    got = [(x.opcode, *(v.value for v in x.operands)) for x in ops]
    need(got == [(namespace + "." + op, *args) for op, *args in expected], namespace + " schedule")


def schedule(model):
    need(not model.stateful and model.audio_song is None and len(model.root_signatures) == 1
         and len(model.root_signatures[0].bindings) == 4 and len(model.parameters) == 4,
         "unexpected state, root, or parameter layout")
    scene = model.parameters[-1].value
    need(scene.startswith(b"NFS1") and len(scene) <= 16384, "scene layout")
    need([(r.resource_id, r.size_bytes) for r in model.resources] ==
         [(1, 64), (2, FRAME_BYTES), (6, len(scene)), (7, 560)], "resource layout")
    instructions(model.initialization, "init", INIT)
    instructions(model.frame, "frame", FRAME)
    return dict(scene_bytes=len(scene), scene_sha256=digest(scene), prepared_bytes=560, init=INIT, frame=FRAME)


def check_roles(arm, shaders):
    need(tuple(s.entry_point for s in shaders) == ENTRIES, "role order")
    for slot, shader in enumerate(shaders):
        text = shader.hlsl
        need(shader.target == "cs_6_0" and len(text.encode()) <= 2 << 20, "role limits")
        for marker in ("#define NW_POINT_SHADOW_CASTERS_V2 1", "#define NW_FINITE_PATCHES_V1 1",
                       "traceFinitePatchObject(", "pointShadowLight(i)", "leaf!=ignored && (!occlusion"):
            need((marker in text) == (slot == 0), marker)
    exclusion = "false" if arm == "A" else "(objectId>=1u && objectId<=1u)"
    for marker in ("#define NW_SOLID_SURFACE_V3 1", "solidBumpWeight(bumpUV.x", "solidPulse(colorUV.x)",
                   "rowWeight=saturate(rowWeight+patch)", "#define BLOOM_RADIUS 1", "#define TONEMAP_ENABLED 1",
                   "color=pow(color/(1+color)", "bool pointShadowCaster(uint objectId){return !(" + exclusion + ");}"):
        need(marker in shaders[0].hlsl, marker)


def lower(arm):
    document, root = parsed(sources()[arm])
    semantic = document.semantic_digest()
    data, dispatch, _ = film.admit_film(document, root)
    scene = data[3]
    need(dispatch.profile == "production-v1" and tuple(dispatch.extent) == EXTENT and not data[-1]
         and tuple(scene.objects) == ("receiver", "foreign", "peer") and tuple(scene.lights) == ("lamp",),
         "ordinary renderer or owner order")
    generated, diagnostics = compiler.lower_to_fused_hlsl(document, point_shadow_primary=False)
    need(not diagnostics and len(generated) == 1, "expected one unspecialized production raster")
    base = generated[0]
    roles = [replace(base, entry_point=entry, execution_order=order,
                     specialization_id=base.specialization_id + suffix,
                     hlsl=film.specialize_common_role(base.hlsl, scene, entry, dispatch.extent))
             for entry, order, suffix in zip(ENTRIES, (2, 0, 1), ("", ".prepare", ".refit"), strict=True)]
    check_roles(arm, roles)
    bindings = digest(nwp.canonical_json_bytes(dict(pass_family_bindings=nwp.COMPILER_V1_PASS_FAMILY_BINDINGS,
                                                     convention=compiler.ROOT_SIGNATURE_CONVENTION)))
    rows = []
    for shader in roles:
        key = compiler.ShaderCache.make_key(shader=shader, semantic_digest=semantic, profile_id=document.profile_id,
            requirements_digest=document.requirements_digest, compiler_settings=document.settings,
            dxc_identity="dxc:" + VERSION, dxc_version=VERSION, optimization="O2", bindings_identity=bindings)
        rows.append(dict(entry=shader.entry_point, hlsl_sha256=shader.hlsl_sha256,
                         specialization=shader.specialization_key, producer_key=key))
    # No executable or wire package here. Generate only the producer's CPU
    # instruction layout with empty slots, also checked on the actual NWP.
    layout = compiler._build_package(document, roles, {s.specialization_key: {"blob": b""} for s in roles},
        semantic_digest=semantic, dxc_identity="dxc:" + VERSION, dxc_version=VERSION,
        optimization="O2", release=False, film_dispatch=dispatch)
    return roles, dict(semantic=semantic, source=HASHES[arm], roles=rows, schedule=schedule(layout))


def census(records):
    a, b = records["A"], records["B"]
    need(a["semantic"] != b["semantic"] and a["schedule"] == b["schedule"], "pair source or schedule")
    rows = a["roles"] + b["roles"]
    need(len({r["producer_key"] for r in rows}) == 6 and
         len({r["specialization"] for r in rows}) == 4, "expected six actual slots and four distinct roles")
    for left, right in zip(a["roles"], b["roles"], strict=True):
        need((left["hlsl_sha256"] != right["hlsl_sha256"]) == (left["entry"] == "CSMain"),
             "unexpected role differential")
