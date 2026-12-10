"""Portable NW-11 D1.1 discrimination experiment; no runtime/CI caller.

This consumer does not authenticate a run, inspect an adapter, establish that a
command consumed a shader, or qualify Mesh/Ray. Supply upstream identities
from a separate authenticated source, NEVER by copying the candidate receipt.
The capture blobs are the two small raw inputs, not PE or DXIL fixtures.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import struct
from dataclasses import dataclass

# Current-only stock fixed-view source inventory after the native-UHD
# reader/export split. Each entry is phase, Git blob, SHA-256 of Git LF bytes. Replay
# historical receipts only with their matching immutable checker and sources:
# 7199a59c (previous 28), 89a55242 (25), 431ca44a (20), 56122628 (15).
# No historical cohort is a fallback.
# This is not a full build manifest; registering an operator or hashing its
# source does not prove execution.
MODEL_AUTHORITIES = {
    "tools/nw06_export.py": (
        "stock lowering, fixed shader selection and camera constants", "84c2b06ea15e82ed258e99436d3806a8aac166bf",
        "809981b74dc1b67e778614f13a2ccc7dd194d007bcaca932f22cdc0f9b35f20d"),
    "tools/nw03_compiler.py": (
        "parsed graph, typed operators and settings", "4a7b2e6c4fac284549e026466a2f23a39f7eda10",
        "292afa09777ad4e1b7acd403d8d2e233b7e62cd028deb3514a5ad8ed165b4bc7"),
    "tools/nw05_optimizer.py": (
        "optimized graph and materialization", "806974be4dcfbee0712afe518bd4baa2955ed771",
        "724c1e8af8af06a5d5d9c505e880bd12dfd0718177947fcc971053986c5a6bf8"),
    "tools/nw05_export.py": (
        "effective dimensions and backend selection", "80cb86af6c6479d71bb6b69ad83b67fe3b4b5c12",
        "53032c988596f14a8322908b04d613634ba836724f77d0a217b62c19acae43b2"),
    "tools/nw11_contract.py": (
        "stock graph/config identity for header", "7f4c1f88413881462d9628b59c213325484bd36e",
        "716bd2f439a90cf72d2d3697573548baa4d2a34285087bd985a76f0901eeb9a8"),
    "benchmarks/nw07/canonical-production.v1.json": (
        "stock header input", "05413bb337d5d6f79eeaee6b6c1e20eec155f71f",
        "3740d6a0ee7604dd5b51469456c8db7d54ff60826411541df5ff8eddc7da810b"),
    "tools/nw06_procedural.py": (
        "stock geometry and instance specifications", "6c7044c50aa13e12d765340a0d1e44ec84491a6a",
        "8c5fdd9ec85776679733df80c5012182ddf8084cf10b6abb6d0b76e5a9b867e4"),
    "tools/nw11_graph_scene.py": (
        "optional fixture header lowering", "81eb956afff99bf42059014fdb8f39fe085f8e98",
        "f2201913f8466648b7e1cfa369479ca64ff284e046b28cec438eb2bf2a9bdda5"),
    "fixtures/nw07/production_loop.nwgraph": (
        "authored stock scene and clock", "a1500ae3fd0d0aa6413515b22ec06f6ab25378c5",
        "093b8429d4e592e643dc2eb307ea751a0c78d6544961beb580ea56a9361b7091"),
    "tools/nw06_raster_contract.py": (
        "parsed and optimized typed-operator registration", "d3ea403e4b12a1c2b72f5a75107e2ed2926af9e9",
        "e6b21ed5e0b0981bf9a2a6c9929a956fb822dbbf3173bc3b1118080a6b327747"),
    "tools/nwp_package.py": (
        "package writer/reader and shared validation guards", "49892390ce4ef926b0720c16d080255055b5b6e8",
        "09e24312ad69de0dfa63828023bf678b8c42f6886179ede3b562665b6ff152df"),
    "tools/nwp_raster.py": (
        "shared package family/advertisement guards", "5c023bf6f80f1035e99ccfa71f4ff2c31840b4c8",
        "ca5aa1f4631c6d3808560e593979eb78d83e337b9e2672856a60908c9beb04f5"),
    "tools/nw06_retained_contract.py": (
        "typed retained operator registry; stock selects none", "235d329a02d98004ab54a3783594c24d714ff96b",
        "1384ea7c95f44a8bb0091afd32e6e6b9b641183a5308d1191fd4c30f2eea31cc"),
    "tools/nw06_retained_layout.py": (
        "family and role constants shared by registry and codec", "4233c4faad137604d73f077621aebcc4b8e7ef6b",
        "6c984f5ab42fc71e094aab25246646c5f0091c0cb93e031faae5b9c60ac28f35"),
    "tools/nwp_retained.py": (
        "shared retained-package advertisement and initialization guards", "9b4c37e090bbba9fb3cb3ac7e24e27bb722c3f9f",
        "de87607dcec81a2ad087f7346292f78cb3bb4d10e58d41011c18cf50ed91ef72"),
    "tools/nw05_schedule.py": (
        "logical schedule validation and retained report", "629a0e37f5ef1396f388779c157afd71dcfbc7bd",
        "877111ee9652da5b60c0b62e337c38194817d49de016cff0f34657c322e1d558"),
    "tools/nw06_timeline.py": (
        "absolute camera key encoding and quantization", "88c067027b306dee2882b8a4737e1f53191418bc",
        "c481aafaf948387dfc4eea36f712385d970d3dcc182e6f56c8b49d4b1217a81e"),
    "shaders/nw06/nw06_generate_cs.hlsl": (
        "pre-bloom fixed shader", "0911ac02d8746f5eacd14b7e26bce35a39e1ea28",
        "f18bea56adf0da908ba6fc4bf6687e584b0f67b7e098ea5c7c9e5854a9a7be71"),
    "shaders/nw06/nw06_instances_cs.hlsl": (
        "pre-bloom fixed shader", "17d94a36574d93635f8510f6839090b2154e6324",
        "6ee7723792039a45945a4a13a8cd37ef78ed5333d855da4b6348eb9feda76eb4"),
    "shaders/nw06/nw06_material_cs.hlsl": (
        "pre-bloom fixed shader", "a098e6bc224e35ef507c28fbb2086702fb5b3f6e",
        "164af56bc506bd00cc8ea8869ab59a62348a455897d7691ab9cf38d253e4b155"),
    "shaders/nw06/nw06_scene_data_cs.hlsl": (
        "pre-bloom fixed shader", "356c249a3f77ac8bf300a1fb0196b1d47e2572af",
        "13d9bfeb247408adb2d9aaeecfb43fc8914a938762e9fa0265681e5cb8acaee4"),
    "shaders/nw06/nw06_scene_vs.hlsl": (
        "pre-bloom fixed shader", "5dc87c83056656428794396c9caabd654e23f1e2",
        "f0d909b5a20817508f885d7f8754f628dd95dfa3b6898066bff9a5f7e8af4300"),
    "shaders/nw06/nw06_scene_ps.hlsl": (
        "pre-bloom fixed shader", "f0b6eeecec1ae73675606c48af1ab040b8c84772",
        "f263d0dee0ff7ebc89beeeb604b3ae9f495ef50d3d503b92f3888395089d1e91"),
    "shaders/nw11/mesh/nw11_torus_amplification.as.hlsl": (
        "optional reference source (not execution)", "860abd6d36f96682b7ca335730509e1bda050a30",
        "e3c35d77982bc459b95f421ad52d58e56d05a70e9f8f274900e0aed20f597b90"),
    "shaders/nw11/mesh/nw11_torus_meshlet.ms.hlsl": (
        "optional reference source (not execution)", "c34b743511116f69acf844d13fd29ebf452c043d",
        "76d2abbb9a8212a87ff96328d8375741df194bd1ee110ff2fd9ee625daea2f2e"),
    "shaders/nw11/reflection/nw11_deform_cs.hlsl": (
        "optional reference source (not execution)", "beb6ee3b3084bdd60763d19d851513696fd7d22b",
        "d9a5f8560a76e840896915ea5744466e50fc629c87397f01cec47976dede1648"),
    "shaders/nw11/reflection/nw11_reflection_fixture.hlsli": (
        "optional reference source (not execution)", "82a33afd67d4907f81ee1e63c99f515705622279",
        "36a27df4458eff8ba0d0acc2906ee6071107647e6f55a5e7926f9531068d9e1d"),
    "shaders/nw11/reflection/nw11_scene_rayquery_ps.hlsl": (
        "optional reference source (not execution)", "5720485b8051e74d0de26dabf1c5115576459bda",
        "7afc2437e19ce5a113136a4c797bdc553c1caf0a613f2cbb767bba92df9ade85"),
}
SOURCE_DIGESTS = {p: row[2] for p, row in MODEL_AUTHORITIES.items()}
GRAPH = "fixtures/nw07/production_loop.nwgraph"
TAPS = ((1232, 620), (1016, 540))
_RGBA = struct.Struct("<8f")
# D1.1 FP64 reference, NOT measured Windows colors. No shipping tolerance.
_MODEL = {
    "mesh": ((.491800, .532783, .587427), (.612448, .662947, .730279)),
    "ray": ((.592931, .550371, .592924), (.633352, .686635, .758488)),
}
_PROGRAMS = {
    "mesh": ("nw11_torus_amplification_as_dxil.dxil", "nw11_torus_meshlet_ms_dxil.dxil"),
    "ray": ("nw11_scene_rayquery_ps_dxil.dxil", "nw11_deform_cs_dxil.dxil"),
}
_DISPLACED = {"mesh": (6, "SceneVS", "vs_6_0"), "ray": (7, "ScenePS", "ps_6_0")}


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _digest(value, length=64):
    return type(value) is str and re.fullmatch("[0-9a-f]{%d}" % length, value) is not None


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "duplicate JSON key: " + key)
        result[key] = value
    return result


def _closed(obj, keys):
    _require(type(obj) is dict and obj.keys() == set(keys), "unexpected receipt fields")


def _exact(got, expected):
    # Python structural equality accepts True for 1, 0.0 for 0, etc.
    return json.dumps(got, sort_keys=True, allow_nan=False) == json.dumps(
        expected, sort_keys=True, allow_nan=False)


@dataclass(frozen=True)
class Origin:
    source: str
    tree: str
    plan_sha256: str
    run: int
    attempt: int
    producer: str
    artifact: int
    artifact_sha256: str

    def fields(self):
        _require(_digest(self.source, 40) and _digest(self.tree, 40)
                 and _digest(self.plan_sha256) and _digest(self.artifact_sha256),
                 "invalid independently supplied revision/digest")
        _require(all(type(i) is int and i > 0 for i in (self.run, self.attempt, self.artifact))
                 and type(self.producer) is str and self.producer.strip() == self.producer
                 and bool(self.producer), "invalid independently supplied origin")
        return {"repository": "Bateriusz/nodewerk", **vars(self)}


@dataclass(frozen=True)
class UpstreamArm:
    """Inputs from independently checked PE/NWP, displacement and linked DXIL."""
    role: str
    pe_sha256: str
    nwp_sha256: str
    programs: tuple[tuple[str, str], ...]

    def fields(self):
        _require(self.role in _PROGRAMS and _digest(self.pe_sha256) and _digest(self.nwp_sha256),
                 "missing upstream arm identity")
        _require(isinstance(self.programs, tuple) and len(self.programs) == 2
                 and all(isinstance(p, tuple) and len(p) == 2 and _digest(p[1])
                         for p in self.programs)
                 and tuple(p[0] for p in self.programs) == _PROGRAMS[self.role],
                 "upstream programs do not match stock role")
        return {"role": self.role, "pe_sha256": self.pe_sha256, "nwp_sha256": self.nwp_sha256,
                "displaced": list(_DISPLACED[self.role]), "programs": list(self.programs)}


def verify_model_sources(contents):
    """Check trusted repository TEXT; accept checkout CRLF as the same Git LF text."""
    _require(contents.keys() == SOURCE_DIGESTS.keys(), "missing/foreign model source")
    for path, (_, git_blob, sha256) in MODEL_AUTHORITIES.items():
        data = contents[path]
        _require(type(data) is bytes, "invalid model source type: " + path)
        canonical = data.replace(b"\r\n", b"\n")
        frame = b"blob " + str(len(canonical)).encode("ascii") + b"\0"
        _require(hashlib.sha256(canonical).hexdigest() == sha256
                 and hashlib.sha1(frame + canonical).hexdigest() == git_blob,
                 "stale D1.1 model source: " + path)


def inspect_portable(receipt: bytes, captures: dict[str, bytes], *,
                     origin: Origin, upstream: tuple[UpstreamArm, ...], sources):
    """Compare two candidate arms against independent origins and ordered RGB controls.

    Success is an exploratory PORTABLE result only. Both inputs must be
    present: unsupported/no-sample outcomes are outside this consumer.
    """
    verify_model_sources(sources)
    _require(len(upstream) == 2 and tuple(a.role for a in upstream) == ("mesh", "ray"),
             "need exactly trusted Mesh then Ray")
    identities = [a.fields() for a in upstream]
    all_programs = [digest for arm in upstream for _, digest in arm.programs]
    _require(upstream[0].pe_sha256 != upstream[1].pe_sha256
             and upstream[0].nwp_sha256 != upstream[1].nwp_sha256
             and len(set(all_programs)) == 4, "ambiguous upstream bindings")
    expected_origin = origin.fields()
    _require(type(receipt) is bytes and len(receipt) <= 8192, "invalid receipt size/type")
    doc = json.loads(receipt.decode("utf-8"), object_pairs_hook=_pairs)
    _closed(doc, ("format", "origin", "view", "arms"))
    _require(doc["format"] == "nw11-portable-taps.v1"
             and _exact(doc["origin"], expected_origin), "foreign origin or format")
    view = {"graph_sha256": SOURCE_DIGESTS[GRAPH], "extent": [1920, 1080], "tick": 0,
            "surface": "pre-bloom-scene-hdr", "layout": "RGBA32F-LE", "taps": list(TAPS)}
    _require(_exact(doc["view"], view), "foreign view, ordering, tick or layout")
    _require(type(doc["arms"]) is list and len(doc["arms"]) == 2
             and type(captures) is dict and set(captures) == set(_MODEL),
             "need one receipt and capture per role")
    errors = {}
    for arm, expected in zip(doc["arms"], identities):
        _closed(arm, ("identity", "capture_sha256"))
        role = expected["role"]
        _require(_exact(arm["identity"], expected), "wrong upstream role/PE/NWP/program")
        raw = captures[role]
        _require(type(raw) is bytes and len(raw) == _RGBA.size
                 and hashlib.sha256(raw).hexdigest() == arm["capture_sha256"],
                 "missing or corrupt ordered capture for " + role)
        values = _RGBA.unpack(raw)
        _require(all(math.isfinite(x) for x in values) and values[3] == values[7] == 1.,
                 "nonfinite sample or wrong alpha for " + role)
        err = max(abs(values[4*i+j] - rgb[j])
                  for i, rgb in enumerate(_MODEL[role]) for j in range(3))
        _require(err <= .008, "outside exploratory D1.1 envelope for " + role)
        errors[role] = err
    return {"classification": "PORTABLE_MODEL_MATCH", "max_abs_rgb_error": errors}


# Independent predicates for the one stock graph and decoded Common package.
# The receipt consumer above still accepts no claims about native execution.
_STOCK_NODES = {
    "texture": "nw.texture.noise2d", "texture_gpu": "nw.residency.generate_texture",
    "torus": "nw.mesh.torus", "mesh_gpu": "nw.residency.generate_mesh",
    "instances": "nw.scene.instances", "scene_gpu": "nw.residency.generate_instances",
    "material": "nw.material.standard", "camera": "nw.camera.curve",
    "sun": "nw.light.directional", "twist": "nw.animation.twist",
    "render": "nw.render.instanced", "bloom": "nw.post.bloom",
    "tonemap": "nw.post.tonemap", "screen": "nw.render.present",
}
_STOCK_SETTINGS = {
    "optimization": "O2", "deterministic": "true", "api": "d3d12",
    "feature_level": "12_0", "shader_model": "6_0", "frequency_policy": "strict",
    "shader_blob_policy": "stable", "quantization_policy": "none",
    "quantization_bits": "0", "quantization_step": "0",
    "nw06_ticks_per_second": "48000", "nw06_output_width": "1920",
    "nw06_output_height": "1080", "nw06_frames_in_flight": "2",
    "nw06_frame_step_numerator": "800", "nw06_frame_step_denominator": "1",
    "nw07_output_width": "1920", "nw07_output_height": "1080",
    "nw07_loop_ticks": "960000", "nw07_loop_seconds": "20",
}


def verify_stock_graph_stage(stage):
    """Call on each actual parsed, optimized and materialized stock graph."""
    rows = stage.nodes.values() if isinstance(stage.nodes, dict) else stage.nodes
    observed = [(node.node_id, node.operator_id) for node in rows]
    _require(len(observed) == len(_STOCK_NODES) and dict(observed) == _STOCK_NODES,
             "not the stock typed graph")
    _require(stage.settings == _STOCK_SETTINGS, "not the stock effective settings")


# Fixed coordinate pairs, not independent sets of angles and ticks. Values
# are the four serialized FP32 values in the ordinary stock Common NWP.
_STOCK_CAMERA = ((0, 0.0), (320000, 2.094395160675049),
                 (640000, 4.188790321350098), (960000, 6.2831854820251465))


# Independently enrolled from production_loop.nwgraph and the fixed NW06
# lowering (blob 84c2b06e); cross-checked against the offline NWP identified
# below. Do not derive expected rows by inspecting the package being tested.
_OUTPUT_BYTES = 1920 * 1080 * 16
_STOCK_UINT_ROWS = (
    (46, "nw06.params.14.tick", "frame", 0),
    (54, "nw06.params.16.width", "frame", 1920),
    (55, "nw06.params.16.height", "frame", 1080),
    (56, "nw06.params.16.half_width", "frame", 960),
    (57, "nw06.params.16.half_height", "frame", 540),
    (64, "nw06.timeline.ticks_per_second", "frame", 48000),
    (65, "nw06.timeline.duration_ticks", "frame", 960000),
    (66, "nw06.timeline.frame_step_numerator", "frame", 800),
    (67, "nw06.timeline.frame_step_denominator", "frame", 1),
    (68, "nw06.timeline.stateless_scene", "frame", 1),
    (69, "nw05.present.width", "initialization", 1920),
    (70, "nw05.present.height", "initialization", 1080),
)


# Register assignments are enrolled from nw06_export._root_signature calls;
# the serialized RTS0 hashes come independently from the recorded stock NWP.
# A generic legal table layout can connect the same frame slot to a different
# shader register. Check both the reflection-free bytes and the binding rows.
def _stock_selected_roots(package):
    layouts = {
        6: ("graphics.nw06.instanced", "498ddf630b026189658bf5caf4663c49d99d4ea5b87dbf2ffb46542addeda65f",
            (("params", "cbv", 0), ("texture", "srv", 0), ("instances", "srv", 1),
             ("materials", "srv", 2), ("camera", "srv", 3), ("light", "srv", 4))),
        7: ("compute.nw06.post", "fdf9ac35b9ce9808b9e77c109985722c7e21dd5b9633d9bc02f61ed8a499c758",
            (("params", "cbv", 0), ("input", "srv", 0), ("bloom", "srv", 1), ("output", "uav", 0))),
    }
    for rid, (family, digest, entries) in layouts.items():
        roots = [r for r in package.root_signatures if r.root_signature_id == rid]
        _require(len(roots) == 1, "wrong stock root layout count")
        root = roots[0]
        expected = tuple((name, usage, register, 0, index)
                         for index, (name, usage, register) in enumerate(entries))
        bindings = tuple((b.name, b.usage, b.slot, b.space, b.root_parameter) for b in root.bindings)
        _require((root.family, root.convention, root.dword_cost) == (family, family + ".v1", 13)
                 and bindings == expected and hashlib.sha256(root.blob).hexdigest() == digest,
                 "wrong stock root layout: " + str(rid))

    # Resolve the selected PSOs to those roots, not merely to frame IDs.
    init = [(i, row.opcode, tuple((o.type, o.value) for o in row.operands))
            for i, row in enumerate(package.initialization)
            if row.opcode in ("init.create_pipeline", "init.create_graphics_pipeline")
            and any(o.type == "shader_ref" and o.value in (6, 7, 8, 9) for o in row.operands)]
    _require(init == [(31, "init.create_pipeline", (("shader_ref", 8), ("root_signature_ref", 7))),
                      (32, "init.create_pipeline", (("shader_ref", 9), ("root_signature_ref", 7))),
                      (33, "init.create_graphics_pipeline",
                       (("shader_ref", 6), ("shader_ref", 7), ("root_signature_ref", 6)))],
             "wrong stock root pipeline linkage")


def _stock_pass_barriers(frame):
    # Only the selected indirect draw and color→bloom→output chain. An extra barrier against
    # one of these resources also changes this witness, even when the
    # expected barriers are present. Other resource lifetimes are not proved.
    expected = ((8, 13, 7), (9, 3, 17), (20, 14, 17), (21, 4, 18), (27, 14, 18), (31, 4, 19))
    actual = [(i, tuple((o.type, o.value) for o in row.operands))
              for i, row in enumerate(frame) if row.opcode == "frame.barrier"
              and any(o.type == "resource_ref" and o.value in (7, 17, 18, 19) for o in row.operands)]
    _require(actual == [(i, (("u32", state), ("resource_ref", rid))) for i, state, rid in expected],
             "wrong stock pass boundary state/target")


def _stock_frame_route(package):
    # Fixed instruction positions are intentional: the evidence concerns only
    # this scene-color producer through Present, plus its stock clock. Together
    # with _stock_pass_barriers this covers the contiguous rows 8–32.
    # This is neither a general interpreter nor an assertion about every row.
    def table(slot, resource):
        return (("u32", slot), ("string", "cbv_srv_uav"), ("resource_ref", resource))

    def dispatch(x, y, shader):
        return (("u32", x), ("u32", y), ("u32", 1), ("shader_ref", shader))

    expected = (
        (0, "frame.set_timeline", (("u32", 46), ("u64", 0))),
        (10, "frame.set_graphics_root_signature", (("root_signature_ref", 6),)),
        (11, "frame.set_graphics_root_constants", (("u32", 0), ("resource_ref", 14), ("u32", 8))),
        (12, "frame.set_graphics_descriptor_table", table(1, 2)),
        (13, "frame.set_graphics_descriptor_table", table(2, 6)),
        (14, "frame.set_graphics_descriptor_table", table(3, 9)),
        (15, "frame.set_graphics_descriptor_table", table(4, 11)),
        (16, "frame.set_graphics_descriptor_table", table(5, 13)),
        (17, "frame.set_graphics_pipeline", (("shader_ref", 6),)),
        (18, "frame.set_render_targets", (("resource_ref", 17), ("resource_ref", 15))),
        (19, "frame.execute_indirect", (("resource_ref", 7), ("u32", 1))),
        (22, "frame.set_root_signature", (("root_signature_ref", 7),)),
        (23, "frame.set_root_constants", (("u32", 0), ("resource_ref", 16), ("u32", 10))),
        (24, "frame.set_descriptor_table", table(1, 17)),
        (25, "frame.set_descriptor_table", table(3, 18)),
        (26, "frame.dispatch", dispatch(120, 68, 8)),
        (28, "frame.set_descriptor_table", table(2, 18)),
        (29, "frame.set_descriptor_table", table(3, 19)),
        (30, "frame.dispatch", dispatch(240, 135, 9)),
        (32, "frame.present", (("resource_ref", 19),)),
    )
    selected = {opcode for _, opcode, _ in expected}
    actual = tuple((index, i.opcode, tuple((o.type, o.value) for o in i.operands))
                   for index, i in enumerate(package.frame) if i.opcode in selected)
    _require(actual == expected, "wrong stock timeline/dispatch bindings (instanced producer through Present)")
    shaders = [(s.shader_id, s.entry_point, s.target, s.family, s.root_signature_id,
                s.thread_group_x, s.thread_group_y, s.thread_group_z)
               for s in package.shaders if s.shader_id in (6, 7, 8, 9)]
    _require(shaders == [(6, "SceneVS", "vs_6_0", "graphics.nw06.instanced", 6, 1, 1, 1),
                         (7, "ScenePS", "ps_6_0", "graphics.nw06.instanced", 6, 1, 1, 1),
                         (8, "BloomCS", "cs_6_0", "compute.nw06.post", 7, 8, 8, 1),
                         (9, "TonemapCS", "cs_6_0", "compute.nw06.post", 7, 8, 8, 1)],
             "wrong stock dispatch pass")


def _stock_fhd_operands(package):
    from nwp_package import ParameterRecord, ResourceDescriptor

    # The ordinary decoder permits many sizes; 64 MiB is its ordinary
    # ceiling, NOT the value of the stock capability or allocation.
    _require(package.capability.limit_max_buffer_bytes == _OUTPUT_BYTES,
             "wrong stock FHD buffer capability")
    output = [r for r in package.resources if r.resource_id == 19]
    _require(output == [ResourceDescriptor(
        19, "output", "buffer", "DXGI_FORMAT_R32_UINT", "uav", "compute.nw06.post",
        binding_slot=0, binding_space=0, width=0, height=0, depth=0, array_size=1,
        mip_levels=1, size_bytes=_OUTPUT_BYTES, flags=0)],
             "wrong stock FHD output descriptor")
    _require([(r.resource_id, r.name, r.kind, r.usage, r.width, r.height)
              for r in package.resources if r.resource_id == 18] ==
             [(18, "bloom", "texture2d", "uav_srv", 960, 540)],
             "wrong stock bloom extent")
    for index, name, phase, value in _STOCK_UINT_ROWS:
        # Either key selects: a duplicate ID with a foreign name and a
        # duplicate name with a different ID must both be rejected.
        matches = [p for p in package.parameters if p.name == name or p.parameter_id == index]
        _require(matches == [ParameterRecord(index, name, "uint", phase, 1, struct.pack("<I", value))],
                 "wrong stock fixed parameter: " + name)
    _stock_frame_route(package)
    _stock_selected_roots(package)
    _stock_pass_barriers(package.frame)


def verify_decoded_stock_view(package):
    """Model/route witnesses only, not a general package validator or PE verifier."""
    import nwp_raster
    import nwp_retained

    cap = package.capability
    _require(cap.profile_id == "nw.common.d3d12.fl12_0.sm6_0.v1"
             and cap.requirements_digest == "sha256:v1:d2c53aeaebb76024b3ec89f59814a00e84aaa5131e190a802ede0a956302e17a"
             and not cap.optional_profile_id and not cap.optional_requirements_digest
             and not nwp_raster.present(package)
             and not nwp_raster.NEW_FRAME.intersection(cap.required_frame_instructions),
             "not the stock Common package route")
    # Do not let an advertised typed buffer or a lone role on a partial
    # package stand in for the stock graph, even without a complete program.
    families = nwp_raster.FAMILIES | nwp_retained.FAMILIES
    _require(not any(p.type in ("raster_parts_v2", nwp_retained.TYPE) for p in package.parameters)
             and families.isdisjoint(r.pass_family for r in package.resources)
             and families.isdisjoint(r.family for r in package.root_signatures)
             and families.isdisjoint(s.family for s in package.shaders),
             "not the stock Common package: retained or raster family/parameter")
    # A retained init declaration alone is invisible to both emitted-record
    # detectors. Check declarations and actual instructions independently.
    retained_init = nwp_retained.INIT_GRAPHICS.keys()
    _require(retained_init.isdisjoint(cap.required_init_instructions)
             and retained_init.isdisjoint(i.opcode for i in package.initialization)
             and not nwp_retained.present(package),
             "not the stock Common package: retained route")
    _require("frame.select_cue" not in cap.required_frame_instructions
             and not any(i.opcode == "frame.select_cue" for i in package.frame),
             "not the stock Common package: cue route")
    _require((len(package.shaders), len(package.initialization), len(package.frame)) == (9, 57, 33)
             and [(r.resource_id, r.name, r.kind, r.usage, r.width, r.height)
                  for r in package.resources if r.resource_id in (15, 17)] == [
                      (15, "depth", "texture2d", "dsv", 1920, 1080),
                      (17, "input", "texture2d", "rtv_srv", 1920, 1080)],
             "not the stock FHD instanced package shape")
    _stock_fhd_operands(package)
    for index, (tick, angle) in enumerate(_STOCK_CAMERA):
        for label, param_id, typ, fmt, value in (
                ("tick", 26 + index, "uint", "<I", tick),
                ("value", 30 + index, "float", "<f", angle)):
            name = f"nw06.params.10.curve_{label}_{index}"
            matched = [(p.parameter_id, p.type, p.phase, p.component_count, p.value)
                       for p in package.parameters if p.name == name]
            _require(matched == [(param_id, typ, "initialization", 1, struct.pack(fmt, value))],
                     "wrong stock camera tick/value: " + name)


def verify_recorded_stock_nwp(raw):
    """Check a supplied artifact against the recorded Linux DXC 1.8.2407 A/B.

    The complete bytes matched at 431ca44a and its f6234103 integration tree
    196a9c08; later c1c48d65 integration reproduced them. The 3d17bdf8
    integration independently round-tripped them with unchanged fixed shader
    inputs, not a second DXC build. No Windows/native evidence is implied.
    """
    import nwp_package

    _require(type(raw) is bytes and len(raw) == 43654
             and hashlib.sha256(raw).hexdigest() ==
             "4b27848e978be6fdbba33bc5c0fee6d66eb7104ce0f6412a72cfb8f7ff95fca9",
             "not the recorded offline stock NWP")
    verify_decoded_stock_view(nwp_package.decode_package(raw))
