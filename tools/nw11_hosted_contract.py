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

# Current-only stock fixed-view source inventory after retained/multipart raster
# integration. Each entry is phase, Git blob, SHA-256 of Git LF bytes. Replay
# historical receipts only with their matching immutable checker and sources:
# 89a55242 (25 entries), 431ca44a (20) and 56122628 (15). None is a fallback.
# This is not a full build manifest; registering an operator or hashing its
# source does not prove execution.
MODEL_AUTHORITIES = {
    "tools/nw06_export.py": (
        "stock lowering, fixed shader selection and camera constants", "84c2b06ea15e82ed258e99436d3806a8aac166bf",
        "809981b74dc1b67e778614f13a2ccc7dd194d007bcaca932f22cdc0f9b35f20d"),
    "tools/nw03_compiler.py": (
        "parsed graph, typed operators and settings", "55ec957b043be3d7c5fb24c17347c309c6abae16",
        "3563282af4dd21d8a890c9c57560bb988ddec334a88db8e5a610fd66dc319514"),
    "tools/nw05_optimizer.py": (
        "optimized graph and materialization", "806974be4dcfbee0712afe518bd4baa2955ed771",
        "724c1e8af8af06a5d5d9c505e880bd12dfd0718177947fcc971053986c5a6bf8"),
    "tools/nw05_export.py": (
        "effective dimensions and backend selection", "ad40132b0230b47eecf8c1a8c99e9e91aef337b0",
        "a473e5396f371824cdcd11541061dd02ea1ae2aba3413c790b00af49a8f4b3f0"),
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
        "package writer/reader and shared validation guards", "1fbf7cea07fb5ee965178bfc847b2f121c081a37",
        "feeeb39a5e3b0c1f3a16f2e609952028be1a4e675683a4ca4b45ce5e86d6792c"),
    "tools/nwp_raster.py": (
        "shared package family/advertisement guards", "b54ce8929c8af08f2376aa8c9006d35f6a705c97",
        "2a4970e7ce61152a523e75c9dbb94703efc3d7ffd0f01c606fdef5a9d7b9d3d4"),
    "tools/nw06_retained_contract.py": (
        "typed retained operator registry; stock selects none", "235d329a02d98004ab54a3783594c24d714ff96b",
        "1384ea7c95f44a8bb0091afd32e6e6b9b641183a5308d1191fd4c30f2eea31cc"),
    "tools/nw06_retained_layout.py": (
        "family and role constants shared by registry and codec", "4233c4faad137604d73f077621aebcc4b8e7ef6b",
        "6c984f5ab42fc71e094aab25246646c5f0091c0cb93e031faae5b9c60ac28f35"),
    "tools/nwp_retained.py": (
        "shared retained-package advertisement and initialization guards", "b287a860aa5c3ad1fcd7cb82f2722286fa4d9d7f",
        "cfb42786b79fa8f859fced64255f6a76848357d98f1224d01f16bb56dfd0e0f9"),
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
    roles = ("frame.set_graphics_pipeline", "frame.execute_indirect", "frame.present")
    sequence = [(ins.opcode, tuple((op.type, op.value) for op in ins.operands))
                for ins in package.frame if ins.opcode in roles]
    _require(sequence == [
        (roles[0], (("shader_ref", 6),)),
        (roles[1], (("resource_ref", 7), ("u32", 1))),
        (roles[2], (("resource_ref", 19),))] and package.frame[-1].opcode == roles[2],
        "stock instanced draw or Present changed")
    _require((len(package.shaders), len(package.initialization), len(package.frame)) == (9, 57, 33)
             and [(r.resource_id, r.name, r.kind, r.usage, r.width, r.height)
                  for r in package.resources if r.resource_id in (15, 17)] == [
                      (15, "depth", "texture2d", "dsv", 1920, 1080),
                      (17, "input", "texture2d", "rtv_srv", 1920, 1080)],
             "not the stock FHD instanced package shape")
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
