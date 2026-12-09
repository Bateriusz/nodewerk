"""Portable source/schedule check for the frozen D4.1 direct stock control.

This verifies the ordinary 48x27 two-point control, not directional admission,
linked-film slots, shader equivalence or native execution. Authenticate the
source/toolchain independently before using this as one part of a later proof.
In particular, observed DXIL hashes below are inventory, not compiled-source
attestations. No renderer, package writer or CI consumer imports this helper.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import nw03_compiler as compiler
import nw13_film as film
import nwp_package as nwp


GRAPH_SHA256 = "8fbe590f750b451632dab48785336ecc01113f31d2ba560fad28fccb7a712e10"
SCENE_SHA256 = "fd12c621414474132ac9e69181c36d7d902045cc662f814e6de7b8d14bd1d26d"
PIXELS = ((23, 13), (24, 13))
TICKS = (0, 1199, 1200, 2399, 2400, 3599, 3600, 4799)
FAMILY = "compute.math_noise"


@dataclass(frozen=True)
class SourceDemand:
    graph_sha256: str
    scene: bytes
    extent: tuple[int, int]
    raster: tuple[int, int, int]
    prepared_bytes: int
    prepare: tuple[int, int, int]
    refit: tuple[int, int, int]


def _require(condition, reason):
    if not condition:
        raise ValueError(f"direct stock source/schedule: {reason}")


def source_demand(source: bytes) -> SourceDemand:
    """Derive the trusted control demand before reading a candidate package.

    Keep the raw graph pin as well as the packed pin: authored 0 and 0.0 can
    pack identically. A different authored control needs its own review.
    """
    _require(type(source) is bytes and sha256(source).hexdigest() == GRAPH_SHA256,
             "wrong frozen source bytes")
    document, errors = compiler.parse_graph_text(source.decode("utf-8"), source_name="d4.1-stock.nwgraph")
    _require(document is not None and not errors, "invalid trusted source")
    roots = compiler._reachable_shader_roots(document)
    _require(len(roots) == 1 and roots[0].operator_id == film.OPERATOR,
             "expected one direct film root")
    data, dispatch, _ = film.admit_film(document, roots[0])
    _, recipes, bounds, scene, settings, emitter = data
    _require(emitter is None and dispatch.profile == "production-v1" and
             dispatch.extent == (48, 27) and dispatch.groups == (6, 4, 1),
             "stock admission changed")
    packed = film.packed_scene(scene, recipes, bounds, settings["rendering"]["epsilon"])
    _require(len(packed) == 656 and sha256(packed).hexdigest() == SCENE_SHA256,
             "stock packed source changed")
    prepared_bytes, prepare = film.scene_table.prepared_layout_from_blob(packed, False)
    refit = film.scene_table.refit_groups_from_blob(packed, False)
    _require(prepared_bytes == 272 and prepare == (1, 1, 1) and refit == (1, 1, 1) and
             film.scene_table.particle_groups_from_blob(packed, False) is None,
             "stock preparation demand changed")
    return SourceDemand(GRAPH_SHA256, packed, dispatch.extent, dispatch.groups,
                        prepared_bytes, prepare, refit)


def _ins(opcode, *operands):
    return nwp.Instruction(opcode, tuple(nwp.InstructionOperand(kind, value) for kind, value in operands))


def _verify_model(demand: SourceDemand, package: nwp.NwpPackage):
    """Check decoded records against the independent direct-control contract.

    Do not call the writer's command builder to derive expected commands: an
    omitted barrier in that builder must be visible to this verifier.
    """
    _require(package.flags == 1 and package.dev_metadata is None and
             not package.history and not package.release_checkpoints and package.audio_song is None,
             "non-stock package extension")
    capability = package.capability
    _require((capability.profile_id, capability.requirements_digest,
              capability.optional_profile_id, capability.optional_requirements_digest,
              capability.optional_profile_separate_artifact) ==
             (nwp.COMMON_PROFILE_ID, nwp.COMMON_REQUIREMENTS_DIGEST, "", "", True),
             "ordinary Common profile required; optional profile/fallback is excluded")
    resources = [
        nwp.ResourceDescriptor(1, "params", "buffer", "DXGI_FORMAT_R32G32B32A32_FLOAT", "cbv", FAMILY,
                               size_bytes=64),
        nwp.ResourceDescriptor(2, "output", "buffer", "DXGI_FORMAT_R32_UINT", "uav", FAMILY,
                               size_bytes=demand.extent[0] * demand.extent[1] * 16),
        nwp.ResourceDescriptor(6, "input", "buffer", "DXGI_FORMAT_R32_UINT", "srv", FAMILY,
                               size_bytes=len(demand.scene)),
        nwp.ResourceDescriptor(7, "film_prepared", "buffer", "DXGI_FORMAT_R32_UINT", "uav", FAMILY,
                               binding_slot=1, size_bytes=demand.prepared_bytes),
    ]
    _require(package.resources == resources, "resource inventory or binding mismatch")
    parameters = [
        nwp.ParameterRecord(1, "time", "uint", "frame", 1, bytes(4)),
        nwp.ParameterRecord(2, "nw05.present.width", "uint", "initialization", 1, struct.pack("<I", demand.extent[0])),
        nwp.ParameterRecord(3, "nw05.present.height", "uint", "initialization", 1, struct.pack("<I", demand.extent[1])),
        nwp.ParameterRecord(6, "nw.buffer.init.6", "film_scene_v1", "initialization", len(demand.scene) // 4, demand.scene),
    ]
    _require(package.parameters == parameters, "parameter inventory or source payload mismatch")
    bindings = (nwp.RootBinding("params", "cbv", 0, 0, 0),
                nwp.RootBinding("output", "uav", 0, 0, 1),
                nwp.RootBinding("input", "srv", 0, 0, 2),
                nwp.RootBinding("film_prepared", "uav", 1, 0, 3))
    roots = [nwp.RootSignatureRecord(1, FAMILY, "compute.math_noise.v1", 7,
                                   nwp.make_root_signature_blob(FAMILY, bindings), bindings)]
    _require(package.root_signatures == roots, "root signature or descriptor binding mismatch")
    roles = ((1, "CSMain"), (2, "FilmPrepare"), (3, "FilmRefit"))
    _require(len(package.shaders) == len(roles), "shader inventory mismatch")
    for shader, (slot, entry) in zip(package.shaders, roles, strict=True):
        _require((shader.shader_id, shader.entry_point, shader.target, shader.root_signature_id,
                  shader.family, shader.thread_group_x, shader.thread_group_y, shader.thread_group_z,
                  shader.flags) == (slot, entry, "cs_6_0", 1, FAMILY, 8, 8, 1, 0),
                 "direct shader role/slot metadata mismatch")
        _require(type(shader.blob) is bytes and len(shader.blob) > 0, "missing shader payload")
    initialization = [
        _ins("init.create_resource", ("resource_ref", 1)),
        _ins("init.create_resource", ("resource_ref", 2)),
        _ins("init.create_root_signature", ("root_signature_ref", 1)),
        _ins("init.upload_resource", ("resource_ref", 1)),
        _ins("init.create_resource", ("resource_ref", 6)),
        _ins("init.upload_resource", ("resource_ref", 6)),
        _ins("init.create_resource", ("resource_ref", 7)),
        *(_ins("init.create_pipeline", ("shader_ref", slot), ("root_signature_ref", 1)) for slot, _ in roles),
    ]
    _require(package.initialization == initialization, "initialization sequence mismatch")
    frame = [
        _ins("frame.set_timeline", ("u32", 1), ("u64", 0)),
        _ins("frame.set_root_signature", ("root_signature_ref", 1)),
        _ins("frame.set_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 4)),
        _ins("frame.set_descriptor_table", ("u32", 1), ("string", "cbv_srv_uav"), ("resource_ref", 2)),
        _ins("frame.set_descriptor_table", ("u32", 2), ("string", "cbv_srv_uav"), ("resource_ref", 6)),
        _ins("frame.set_descriptor_table", ("u32", 3), ("string", "cbv_srv_uav"), ("resource_ref", 7)),
        _ins("frame.barrier", ("u32", 4), ("resource_ref", 7)),
        _ins("frame.dispatch", *(("u32", value) for value in demand.prepare), ("shader_ref", 2)),
        _ins("frame.barrier", ("u32", 4), ("resource_ref", 7)),
        _ins("frame.dispatch", *(("u32", value) for value in demand.refit), ("shader_ref", 3)),
        _ins("frame.barrier", ("u32", 4), ("resource_ref", 7)),
        _ins("frame.dispatch", *(("u32", value) for value in demand.raster), ("shader_ref", 1)),
        _ins("frame.present", ("resource_ref", 2)),
    ]
    _require(package.frame == frame, "ordered frame bindings/barriers/dispatch/present mismatch")
    return {
        "scope": "direct-stock-source-schedule-only",
        "graph_sha256": demand.graph_sha256,
        "scene_sha256": sha256(demand.scene).hexdigest(),
        "extent": list(demand.extent), "pixels": [list(p) for p in PIXELS], "ticks": list(TICKS),
        "scene_bytes": len(demand.scene), "prepared_bytes": demand.prepared_bytes,
        "dispatch_slots": [2, 3, 1], "present_resource": 2,
        "observed_shader_sha256": {str(s.shader_id): sha256(s.blob).hexdigest() for s in package.shaders},
        "dxil_source_equivalence_verified": False, "native_execution_verified": False,
    }


def verify_package(source: bytes, candidate: bytes):
    """Reject wrong source before decoding the candidate's NWP bytes."""
    demand = source_demand(source)
    package = nwp.decode_package(candidate)
    result = _verify_model(demand, package)
    result["package_sha256"] = sha256(candidate).hexdigest()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("package", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify_package(args.source.read_bytes(), args.package.read_bytes()), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
