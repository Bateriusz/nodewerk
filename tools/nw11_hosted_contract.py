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

# Content pins for the graph and the source inputs of the D1.1 reference.
# These are Git LF contents, not hashes of Windows working-tree text.
SOURCE_DIGESTS = {
    "fixtures/nw07/production_loop.nwgraph": "093b8429d4e592e643dc2eb307ea751a0c78d6544961beb580ea56a9361b7091",
    "shaders/nw07_test_demo/nw07_test_demo_instances_cs.hlsl": "98fd140fec1a3c50fb79e739ed145652fba38b5b2db0c97cfa644aeb6a4268f0",
    "shaders/nw07_test_demo/nw07_test_demo_scene_ps.hlsl": "4abbbd01f1328513f4631d96dfbf0fe6b3514e6c6c01562efc8e5e24ef9403ee",
    "shaders/nw07_test_demo/nw07_test_demo_scene_vs.hlsl": "bf6eeb448565a54ba09c59a7baee75ba82f5bc594267fc0672d09a1884187651",
    "shaders/nw11/mesh/nw11_torus_amplification.as.hlsl": "e3c35d77982bc459b95f421ad52d58e56d05a70e9f8f274900e0aed20f597b90",
    "shaders/nw11/mesh/nw11_torus_meshlet.ms.hlsl": "76d2abbb9a8212a87ff96328d8375741df194bd1ee110ff2fd9ee625daea2f2e",
    "shaders/nw11/reflection/nw11_deform_cs.hlsl": "d9a5f8560a76e840896915ea5744466e50fc629c87397f01cec47976dede1648",
    "shaders/nw11/reflection/nw11_reflection_fixture.hlsli": "36a27df4458eff8ba0d0acc2906ee6071107647e6f55a5e7926f9531068d9e1d",
    "shaders/nw11/reflection/nw11_scene_rayquery_ps.hlsl": "7afc2437e19ce5a113136a4c797bdc553c1caf0a613f2cbb767bba92df9ade85",
    "tools/nw11_graph_scene.py": "f2201913f8466648b7e1cfa369479ca64ff284e046b28cec438eb2bf2a9bdda5",
}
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
    for path, digest in SOURCE_DIGESTS.items():
        data = contents[path]
        _require(type(data) is bytes and hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()
                 == digest, "stale D1.1 model source: " + path)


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
