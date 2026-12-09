"""One original NW-13 DXR pre-link *input*, never a build or launch receipt.

The caller supplies immutable source snapshots and an independently authenticated
compile identity/shader. The header being evaluated is never their authority.
No PE, filesystem, Windows toolchain or GPU is touched here.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from hashlib import sha1, sha256
import json
import struct

import film_resources
import nw03_compiler as compiler
import nw13_evidence
import nw13_film
import offline_shader_pack
from .hotel_corridor_arm_verify import Key
from .hotel_corridor_transfer import SOURCE_BLOBS


# Original 48x27 control, in authored order. Independently checked by packing
# the source literals as binary32 and by compiling them as a C++ float array.
_BOUNDS = "99b266e05e1285dea3bd85ae7536d9fdb033706ebf541f0fac677505c57d03c1"
_PREFIX_BYTES = 1289
_PREFIX = "623c5ac78212a97b22a851ff7b7152d747945600d9712df49902bbb08ba8a50c"
_ALLOCATOR_LIMIT = 64 * 1024**2
_MEASURED_AS_LIMIT = 16 * 1024**2


@dataclass(frozen=True)
class CompilePin:
    key: Key
    build_origin_sha256: str
    dxil_sha256: str  # offline compiler output, NOT derived from submitted header


@dataclass(frozen=True)
class SubmittedHeader:
    key: Key
    build_origin_sha256: str
    header: bytes


class Status(Enum):
    INVALID = "invalid"
    UNAVAILABLE = "unavailable"
    SOURCE_PRELINK_HEADER_MATCH_ONLY = "source_prelink_header_match_only"


@dataclass(frozen=True)
class Observation:
    status: Status
    header_sha256: str | None = None

    def __bool__(self):
        raise TypeError("pre-link source bytes are not a build or launch receipt")


def _need(value):
    if not value:
        raise ValueError("unexpected NW-13 pre-link input")


def _hex(value, size):
    return type(value) is str and len(value) == size and all(c in "0123456789abcdef" for c in value)


def _identity(key, origin):
    _need(type(key) is Key and _hex(key.revision, 40) and _hex(origin, 64))
    _need(type(key.source_blobs) is tuple and len(key.source_blobs) == len(SOURCE_BLOBS)
          and all(type(x) is str and x == y for x, y in zip(key.source_blobs, SOURCE_BLOBS)))
    _need(type(key.slot) is str and key.slot in ("original/dxr-a", "original/dxr-b"))
    _need(all(type(i) is int and 0 < i < 2**64 for i in (key.artifact_id, key.run, key.attempt)))


def _sha(data):
    return sha256(data).hexdigest()


def _git_blob(data):
    h = sha1(f"blob {len(data)}\0".encode("ascii"))
    h.update(data)
    return h.hexdigest()


def _literal(x):
    s = format(x, ".9g")
    return s if "." in s or "e" in s else s + ".0"


def _source_prefix(sources):
    _need(type(sources) is tuple and len(sources) == len(SOURCE_BLOBS)
          and all(type(b) is bytes and _git_blob(b) == oid for b, oid in zip(sources, SOURCE_BLOBS)))
    production = json.loads(sources[0])
    graph, diagnostics = compiler.parse_graph_text(sources[1].decode("utf-8"))
    _need(graph is not None and not any(d.get("severity") == "error" for d in diagnostics))
    roots = compiler._reachable_shader_roots(graph)
    _need(len(roots) == 1 and roots[0].operator_id == nw13_film.OPERATOR)
    (_, _, bounds, scene, settings, _), dispatch, _ = nw13_film.admit_film(graph, roots[0])
    render = settings["rendering"]
    _need((dispatch.width, dispatch.height, dispatch.profile) == (48, 27, "verification-v1"))
    _need((production["rendering"]["width"], production["rendering"]["height"]) == (48, 27))
    # Do not silently substitute the separate, tighter *telemetry* comparison
    # for the ceiling used by the native allocator, or assert any measured use.
    optional = nw13_evidence.select_lowering("dxr_inline_ray_query", {
        "d3d_feature_level": "12_0", "highest_shader_model": "6_5", "raytracing_tier": 1.1})
    _need(film_resources.policy(render)["max_acceleration_bytes"] == _ALLOCATOR_LIMIT
          and optional["budgets"]["max_as_bytes"] == _MEASURED_AS_LIMIT)
    rows = [tuple(_literal(x) for x in (*low, *high))
            for low, high in nw13_film._swept_candidate_bounds(scene, bounds, render["epsilon"])]
    _need(len(rows) == 17 and _sha(b"".join(struct.pack("<6f", *map(float, row)) for row in rows)) == _BOUNDS)
    bounds_text = ",\n".join("{" + ",".join(x + "f" for x in row) + "}" for row in rows)
    prefix = ("#pragma once\n#define NW_FILM_AS_BUDGET 67108864ull\n"
              "#define NW_FILM_SCENE_TABLE 0\n#define NW_FILM_PREPARED_TABLE 0\n#include <d3d12.h>\n"
              "inline constexpr D3D12_RAYTRACING_AABB kFilmRayBounds[]={\n"
              + bounds_text + "\n};\ninline constexpr unsigned char kFilmRayDxil[]={\n").encode("ascii")
    _need(len(prefix) == _PREFIX_BYTES and _sha(prefix) == _PREFIX)
    return prefix


def _shader(blob):
    _need(type(blob) is bytes and bool(blob))
    offline_shader_pack.validate_dxil_container(blob, allow_test_container=False,
                                                qualified_shader_model="cs_6_5")


def _submitted(header):
    # Authenticate the whole non-shader declaration even when the trusted
    # compile/source snapshot is missing. Do not accept byte scans or C++ suffixes.
    _need(type(header) is bytes and _sha(header[:_PREFIX_BYTES]) == _PREFIX
          and header.endswith(b"\n};\n"))
    start, stop = _PREFIX_BYTES, len(header) - 4
    shader = bytearray()
    while start < stop:
        # Twenty-four lowercase byte literals per line in the original emitter;
        # separators between lines are a comma and LF. Never join arbitrary C++.
        end = header.find(b"\n", start, min(start + 121, stop))
        if end == -1:
            end = stop
            _need(0 < end - start <= 119 and (end - start + 1) % 5 == 0)
            row = header[start:end]
        else:
            _need(end - start == 120 and header[end-1:end] == b"," and end + 1 < stop)
            row = header[start:end-1]
        tokens = row.split(b",")
        _need(all(len(t) == 4 and t[:2] == b"0x" and all(c in b"0123456789abcdef" for c in t[2:])
                  for t in tokens))
        shader.extend(int(t[2:], 16) for t in tokens)
        start = end + 1
    shader = bytes(shader)
    _shader(shader)
    return shader


def observe(sources: tuple[bytes, ...] | None, pin: CompilePin | None,
            offline_dxil: bytes | None, submitted: SubmittedHeader | None) -> Observation:
    """Compare exact input bytes. No file generation, telemetry or launch admission."""
    try:
        if pin is not None:
            _need(type(pin) is CompilePin and _hex(pin.dxil_sha256, 64))
            _identity(pin.key, pin.build_origin_sha256)
        if offline_dxil is not None:
            _shader(offline_dxil)
            if pin is not None:
                _need(_sha(offline_dxil) == pin.dxil_sha256)
        prefix = _source_prefix(sources) if sources is not None else None
        if submitted is not None:
            _need(type(submitted) is SubmittedHeader)
            _identity(submitted.key, submitted.build_origin_sha256)
            embedded = _submitted(submitted.header)
            if pin is not None:
                _need(pin.key == submitted.key and pin.build_origin_sha256 == submitted.build_origin_sha256
                      and _sha(embedded) == pin.dxil_sha256)
            if offline_dxil is not None:
                _need(embedded == offline_dxil)
            if prefix is not None:
                _need(submitted.header[:_PREFIX_BYTES] == prefix)
        if any(x is None for x in (sources, pin, offline_dxil, submitted)):
            return Observation(Status.UNAVAILABLE)
        return Observation(Status.SOURCE_PRELINK_HEADER_MATCH_ONLY, _sha(submitted.header))
    except (ValueError, KeyError, struct.error, compiler.CompilerError):
        return Observation(Status.INVALID)
