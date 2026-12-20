#!/usr/bin/env python3
"""NW-03 compiler-side lowering, DXC compilation, shader cache, and packaging.

This module consumes NW-02 graph semantics and ShaderExpr values, lowers the
reachable ShaderExpr DAG to fused HLSL, compiles offline with pinned DXC,
validates the resulting DXIL containers, stores compiler/profile fingerprints in
development sidecars/build reports, and publishes the `.nwp` package atomically.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from threading import Lock
from typing import Any, Iterable, Sequence

import nw03_oracle
import nwp_package
from nwp_package import (
    CapabilityRecord,
    Instruction,
    InstructionOperand,
    NwpPackage,
    PackageValidationError,
    ParameterRecord,
    ResourceDescriptor,
    RootBinding,
    RootSignatureRecord,
    ShaderRecord,
    package_diagnostic,
    sha256_hex,
)

try:
    from offline_shader_pack import (
        OfflineShaderCompilerError,
        _dxc_command_prefix,
        find_dxc_executable,
        find_windows_kits_dxc_executable,
        load_pinned_dxc_version,
        query_dxc_version,
        validate_dxil_container,
    )
except Exception:  # pragma: no cover - direct script import edge case
    OfflineShaderCompilerError = RuntimeError  # type: ignore[assignment,misc]
    _dxc_command_prefix = lambda value: [str(value)]  # type: ignore[assignment]
    find_dxc_executable = lambda explicit_path=None: None  # type: ignore[assignment]
    find_windows_kits_dxc_executable = lambda: None  # type: ignore[assignment]
    load_pinned_dxc_version = lambda repo_root: "1.8.2407"  # type: ignore[assignment]
    query_dxc_version = lambda dxc_bin: "unknown"  # type: ignore[assignment]
    validate_dxil_container = None  # type: ignore[assignment]


REPO_ROOT = Path(__file__).resolve().parent.parent
PINNED_DXC_VERSION = "1.8.2407"
SHADER_TARGET = "cs_6_0"
ENTRY_POINT = "CSMain"
PASS_FAMILY = "compute.math_noise"
ROOT_SIGNATURE_CONVENTION = "compute.math_noise.v1"
THREAD_GROUP = (64, 1, 1)
DISPATCH_GROUPS = (4, 1, 1)
OUTPUT_ELEMENT_COUNT = 256
PARAMETER_BUFFER_BYTES = 64
OUTPUT_BUFFER_BYTES = OUTPUT_ELEMENT_COUNT * 16

_NW02_DIGEST_BINARY: Path | None | bool = None
_NW02_DIGEST_CACHE: dict[str, str] = {}
_NW02_WINDOWS_ROOT = None
_NW02_WINDOWS_IDENTITY = None
_NW02_WINDOWS_SHA256 = None
_NW02_WINDOWS_LOCK = Lock()
_PARALLEL_DIGEST_HELPER = ContextVar("nw02-verified-parallel-helper", default=None)
_PORTABLE_DIGEST_RUNTIME = ContextVar("nw02-portable-digest-runtime", default=None)


@dataclass(frozen=True)
class SemanticIdentity:
    digest: str
    provenance: str  # "nw02" or "test"

    @property
    def is_test(self) -> bool:
        return self.provenance == "test"


class CompilerError(RuntimeError):
    """Raised when lowering/compilation/package validation fails."""

    def __init__(self, message: str, diagnostics: Sequence[dict[str, Any]] | None = None):
        super().__init__(message)
        self.diagnostics = list(diagnostics or [])


class CanonicalSourceRejected(CompilerError):
    """The available NW-02 helper rejected source in its canonical schema."""


# ---------------------------------------------------------------------------
# Small .nwgraph v1 reader / semantic validator (compiler-side only)
# ---------------------------------------------------------------------------


SHADER_OPERATIONS = {
    "nw.shader.expr": {
        "vec2",
        "vec3",
        "vec4",
        "sin",
        "cos",
        "frac",
        "step",
        "mix",
        "texture2d",
        "uv",
        "time",
        "const",
    },
    "nw.shader.vec4_const": {"vec4", "const"},
    "nw.shader.add": {"add"},
    "nw.shader.mul": {"mul"},
    "nw.shader.mix": {"mix"},
}

# Authored composition graphs use the ordinary logical node/port contract.
# These types are deliberately not ShaderExpr producers or GPU passes.
FILM_COMPOSITION_ROOT = "nw.film.compose"
FILM_COMPOSE_VERSIONS = ("1.0.0", "2.0.0")
_FILM_COMPOSE_V2_PARAMS = {"glare": {"kind": "string", "optional": True}}
_FILM_COMPOSITION_TYPES = {
    "nw.film.clock": ("film_clock", {}),
    "nw.film.clip_begin": ("film_clips", {}),
    "nw.film.clip": ("film_clips", {"previous": "film_clips"}),
    "nw.film.title_begin": ("film_titles", {}),
    "nw.film.title": ("film_titles", {"previous": "film_titles"}),
    "nw.film.title_mirror": ("film_titles", {"previous": "film_titles"}),
    "nw.film.score": ("film_score", {}),
    "nw.film.coda": ("film_coda", {}),
    FILM_COMPOSITION_ROOT: ("film_composition", {
        "clock": "film_clock", "clips": "film_clips", "titles": "film_titles",
        "score": "film_score", "coda": "film_coda",
    }),
}
FILM_COMPOSITION_OPERATORS = frozenset(_FILM_COMPOSITION_TYPES)
FILM_COMPOSITION_DEFAULTS = {
    "nw.film.clock": {"rate": 48000, "width": 1920, "height": 1080},
    "nw.film.title": {"fade_in": .1, "fade_out": .9},
    "nw.film.coda": {"duration": 96000},
}
_MAX_FILM_ENDPOINT = 4294967294

KNOWN_OPERATORS = {
    "nw.math.scalar_const",
    "nw.math.vec2_const",
    "nw.math.vec3_const",
    "nw.math.vec4_const",
    "nw.math.mat4_const",
    "nw.math.add",
    "nw.math.mul",
    "nw.math.sin",
    "nw.math.clamp01",
    "nw.math.vec4_scale",
    "nw.math.vec4_split",
    "nw.math.dot",
    "nw.control.smoothstep",
    "nw.control.seed",
    "nw.control.image_cpu_passthrough",
    "nw.proc.hash_noise",
    "nw.proc.value_noise",
    "nw.proc.checker",
    "nw.proc.palette",
    "nw.curve.keyframes",
    "nw.curve.sample",
    "nw.scene.flat",
    "nw.camera.perspective",
    "nw.light.directional",
    "nw.material.describe",
    "nw.shader.vec4_const",
    "nw.shader.expr",
    "nw.shader.film",
    "nw.shader.add",
    "nw.shader.mul",
    "nw.shader.mix",
    "nw.texture.procedural",
    "nw.texture.noise2d",
    "nw.buffer.recipe",
    "nw.mesh.recipe",
    "nw.mesh.torus",
    "nw.material.standard",
    "nw.scene.instances",
    "nw.camera.curve",
    "nw.animation.twist",
    "nw.post.bloom",
    "nw.post.tonemap",
    "nw.render.instanced",
    "nw.residency.upload_texture",
    "nw.residency.upload_buffer",
    "nw.residency.upload_mesh",
    "nw.residency.generate_texture",
    "nw.residency.generate_mesh",
    "nw.residency.generate_instances",
    "nw.residency.cpu_to_gpu",
    "nw.residency.gpu_to_cpu",
    "nw.readback.scalar",
    "nw.render.fullscreen",
    "nw.render.film",
    "nw.render.film_frame",
    "nw.render.gbuffer",
    "nw.render.composite",
    "nw.render.present",
    # NW-09 temporal state.  These operators are the only built-ins that may
    # declare the `history` frequency and a History declaration.  Previous-tick
    # state is supplied by the fixed-step scheduler as an external input; it is
    # never an ordinary author-supplied graph edge.
    "nw.particles.system",
    "nw.feedback.image",
    "nw.feedback.scene_image",
    # NW-13 bounded procedural geometry recipes.
    "nw.geom.sphere",
    "nw.geom.library",
    "nw.geom.box",
    "nw.geom.cylinder",
    "nw.geom.capsule",
    "nw.geom.section_loft",
    "nw.geom.torus",
    "nw.geom.translate",
    "nw.geom.rotate",
    "nw.geom.scale",
    "nw.geom.union",
    "nw.geom.intersection",
    "nw.geom.subtract",
    "nw.geom.smooth_union",
    "nw.geom.repeat",
    "nw.geom.twist",
    "nw.geom.bend",
    "nw.geom.displace",
} | FILM_COMPOSITION_OPERATORS

# Operators whose schema admits the NW-09 `history` frequency.  Ordinary
# operators remain invalid at that frequency (see `history_not_supported`).
HISTORY_OPERATORS = {"nw.particles.system", "nw.feedback.image", "nw.feedback.scene_image"}

OPERATOR_INPUTS = {
    **{op: set(inputs) for op, (_, inputs) in _FILM_COMPOSITION_TYPES.items()},
    "nw.math.add": {"a", "b"},
    "nw.math.mul": {"a", "b"},
    "nw.math.sin": {"x"},
    "nw.math.clamp01": {"x"},
    "nw.math.vec4_scale": {"v", "s"},
    "nw.math.vec4_split": {"v"},
    "nw.math.dot": {"a", "b"},
    "nw.control.smoothstep": {"edge0", "edge1", "x"},
    "nw.control.image_cpu_passthrough": {"image"},
    "nw.proc.hash_noise": {"seed"},
    "nw.proc.value_noise": {"position"},
    "nw.proc.checker": {"uv", "scale"},
    "nw.proc.palette": {"t"},
    "nw.curve.sample": {"curve", "t"},
    "nw.material.describe": {"base_color", "roughness"},
    "nw.material.standard": {"albedo"},
    "nw.animation.twist": set(),
    "nw.shader.add": {"a", "b"},
    "nw.shader.mul": {"a", "b"},
    "nw.shader.mix": {"a", "b"},
    "nw.residency.upload_texture": {"texture"},
    "nw.residency.upload_buffer": {"buffer"},
    "nw.residency.upload_mesh": {"mesh"},
    "nw.residency.generate_texture": {"texture"},
    "nw.residency.generate_mesh": {"mesh"},
    "nw.residency.generate_instances": {"scene"},
    "nw.residency.cpu_to_gpu": {"image"},
    "nw.residency.gpu_to_cpu": {"image"},
    "nw.readback.scalar": {"image"},
    "nw.render.fullscreen": {"shader", "texture"},
    "nw.render.film": {"shader"},
    "nw.render.film_frame": {"shader"},
    "nw.feedback.scene_image": {"color", "depth", "camera"},
    "nw.render.gbuffer": {"mesh", "material", "camera", "light", "shader"},
    "nw.render.composite": {"color", "normal"},
    "nw.render.present": {"image"},
    "nw.render.instanced": {
        "mesh",
        "texture",
        "scene",
        "material",
        "camera",
        "light",
        "animation",
    },
    "nw.post.bloom": {"image"},
    "nw.post.tonemap": {"image"},
    "nw.geom.translate": {"child"},
    "nw.geom.rotate": {"child"},
    "nw.geom.scale": {"child"},
    "nw.geom.union": {"a", "b"},
    "nw.geom.library": {"a", "b"},
    "nw.shader.film": {"geometry"},
    "nw.geom.intersection": {"a", "b"},
    "nw.geom.subtract": {"a", "b"},
    "nw.geom.smooth_union": {"a", "b"},
    "nw.geom.repeat": {"child"},
    "nw.geom.twist": {"child"},
    "nw.geom.bend": {"child"},
    "nw.geom.displace": {"child"},
}

OUTPUT_PORTS = {
    **{op: {"out"} for op in FILM_COMPOSITION_OPERATORS},
    "nw.math.add": {"out"},
    "nw.math.mul": {"out"},
    "nw.math.sin": {"out"},
    "nw.math.clamp01": {"out"},
    "nw.math.vec4_scale": {"out"},
    "nw.math.vec4_split": {"x", "y", "z", "w"},
    "nw.math.dot": {"out"},
    "nw.control.smoothstep": {"out"},
    "nw.control.seed": {"out"},
    "nw.control.image_cpu_passthrough": {"out"},
    "nw.proc.hash_noise": {"out"},
    "nw.proc.value_noise": {"out"},
    "nw.proc.checker": {"out"},
    "nw.proc.palette": {"out"},
    "nw.curve.keyframes": {"out"},
    "nw.curve.sample": {"out"},
    "nw.scene.flat": {"out"},
    "nw.camera.perspective": {"out"},
    "nw.light.directional": {"out"},
    "nw.material.describe": {"out"},
    "nw.material.standard": {"out"},
    "nw.shader.vec4_const": {"out"},
    "nw.shader.expr": {"out"},
    "nw.shader.film": {"out"},
    "nw.geom.library": {"out"},
    "nw.shader.add": {"out"},
    "nw.shader.mul": {"out"},
    "nw.shader.mix": {"out"},
    "nw.texture.procedural": {"out"},
    "nw.texture.noise2d": {"out"},
    "nw.buffer.recipe": {"out"},
    "nw.mesh.recipe": {"out"},
    "nw.mesh.torus": {"out"},
    "nw.scene.instances": {"out"},
    "nw.camera.curve": {"out"},
    "nw.animation.twist": {"out"},
    "nw.post.bloom": {"out"},
    "nw.post.tonemap": {"out"},
    "nw.render.instanced": {"image"},
    "nw.residency.upload_texture": {"out"},
    "nw.residency.upload_buffer": {"out"},
    "nw.residency.upload_mesh": {"out"},
    "nw.residency.generate_texture": {"out"},
    "nw.residency.generate_mesh": {"out"},
    "nw.residency.generate_instances": {"out"},
    "nw.residency.cpu_to_gpu": {"out"},
    "nw.residency.gpu_to_cpu": {"out"},
    "nw.readback.scalar": {"value"},
    "nw.render.fullscreen": {"image"},
    "nw.render.film": {"image"},
    "nw.render.film_frame": {"color", "depth", "camera"},
    "nw.feedback.scene_image": {"out"},
    "nw.render.gbuffer": {"color", "normals"},
    "nw.render.composite": {"out"},
    "nw.render.present": {"out"},
    "nw.particles.system": {"out"},
    "nw.feedback.image": {"out"},
    "nw.geom.sphere": {"out"},
    "nw.geom.box": {"out"},
    "nw.geom.cylinder": {"out"},
    "nw.geom.capsule": {"out"},
    "nw.geom.section_loft": {"out"},
    "nw.geom.torus": {"out"},
    "nw.geom.translate": {"out"},
    "nw.geom.rotate": {"out"},
    "nw.geom.scale": {"out"},
    "nw.geom.union": {"out"},
    "nw.geom.intersection": {"out"},
    "nw.geom.subtract": {"out"},
    "nw.geom.smooth_union": {"out"},
    "nw.geom.repeat": {"out"},
    "nw.geom.twist": {"out"},
    "nw.geom.bend": {"out"},
    "nw.geom.displace": {"out"},
}

SHADER_OPERATORS = {
    "nw.shader.vec4_const",
    "nw.shader.expr",
    "nw.shader.film",
    "nw.shader.add",
    "nw.shader.mul",
    "nw.shader.mix",
}

RESIDENCY_GPU = {"gpu", "readback"}

# Minimal compiler-side port contracts used for source-linked validation before
# lowering.  The authoritative NW-02 registry remains src/graph/; these entries
# let the standalone Python tool report the same high-level invalid-graph
# categories without linking a graph parser into the player.
PORT_SPECS: dict[str, dict[str, dict[str, tuple[str, int, str]]]] = {
    **{op: {
        "inputs": {port: (kind, 0, "logical") for port, kind in inputs.items()},
        "outputs": {"out": (kind, 0, "logical")},
    } for op, (kind, inputs) in _FILM_COMPOSITION_TYPES.items()},
    "nw.math.scalar_const": {"outputs": {"out": ("scalar", 1, "cpu")}},
    "nw.math.vec2_const": {"outputs": {"out": ("vec2", 2, "cpu")}},
    "nw.math.vec3_const": {"outputs": {"out": ("vec3", 3, "cpu")}},
    "nw.math.vec4_const": {"outputs": {"out": ("vec4", 4, "cpu")}},
    "nw.math.mat4_const": {"outputs": {"out": ("mat4", 16, "cpu")}},
    "nw.math.add": {
        "inputs": {"a": ("scalar", 1, "cpu"), "b": ("scalar", 1, "cpu")},
        "outputs": {"out": ("scalar", 1, "cpu")},
    },
    "nw.math.mul": {
        "inputs": {"a": ("scalar", 1, "cpu"), "b": ("scalar", 1, "cpu")},
        "outputs": {"out": ("scalar", 1, "cpu")},
    },
    "nw.math.sin": {
        "inputs": {"x": ("scalar", 1, "cpu")},
        "outputs": {"out": ("scalar", 1, "cpu")},
    },
    "nw.math.clamp01": {
        "inputs": {"x": ("scalar", 1, "cpu")},
        "outputs": {"out": ("scalar", 1, "cpu")},
    },
    "nw.math.vec4_scale": {
        "inputs": {"v": ("vec4", 4, "cpu"), "s": ("scalar", 1, "cpu")},
        "outputs": {"out": ("vec4", 4, "cpu")},
    },
    "nw.math.vec4_split": {
        "inputs": {"v": ("vec4", 4, "cpu")},
        "outputs": {
            "x": ("scalar", 1, "cpu"),
            "y": ("scalar", 1, "cpu"),
            "z": ("scalar", 1, "cpu"),
            "w": ("scalar", 1, "cpu"),
        },
    },
    "nw.math.dot": {
        "inputs": {"a": ("vec3", 3, "cpu"), "b": ("vec3", 3, "cpu")},
        "outputs": {"out": ("scalar", 1, "cpu")},
    },
    "nw.control.smoothstep": {
        "inputs": {
            "edge0": ("scalar", 1, "cpu"),
            "edge1": ("scalar", 1, "cpu"),
            "x": ("scalar", 1, "cpu"),
        },
        "outputs": {"out": ("scalar", 1, "cpu")},
    },
    "nw.control.seed": {"outputs": {"out": ("scalar", 1, "cpu")}},
    "nw.control.image_cpu_passthrough": {
        "inputs": {"image": ("image", 1, "cpu")},
        "outputs": {"out": ("image", 1, "cpu")},
    },
    "nw.proc.hash_noise": {
        "inputs": {"seed": ("scalar", 1, "cpu")},
        "outputs": {"out": ("scalar", 1, "cpu")},
    },
    "nw.proc.value_noise": {
        "inputs": {"position": ("vec3", 3, "cpu")},
        "outputs": {"out": ("scalar", 1, "cpu")},
    },
    "nw.proc.checker": {
        "inputs": {"uv": ("vec2", 2, "cpu"), "scale": ("scalar", 1, "cpu")},
        "outputs": {"out": ("scalar", 1, "cpu")},
    },
    "nw.proc.palette": {
        "inputs": {"t": ("scalar", 1, "cpu")},
        "outputs": {"out": ("vec3", 3, "cpu")},
    },
    "nw.curve.keyframes": {"outputs": {"out": ("curve", 1, "cpu")}},
    "nw.curve.sample": {
        "inputs": {"curve": ("curve", 1, "cpu"), "t": ("scalar", 1, "cpu")},
        "outputs": {"out": ("scalar", 1, "cpu")},
    },
    "nw.scene.flat": {"outputs": {"out": ("scene", 1, "cpu")}},
    "nw.camera.perspective": {"outputs": {"out": ("camera", 1, "cpu")}},
    "nw.light.directional": {"outputs": {"out": ("light", 1, "cpu")}},
    "nw.material.describe": {
        "inputs": {
            "base_color": ("vec4", 4, "cpu"),
            "roughness": ("scalar", 1, "cpu"),
        },
        "outputs": {"out": ("material", 1, "cpu")},
    },
    "nw.material.standard": {
        "inputs": {"albedo": ("texture", 1, "gpu")},
        "outputs": {"out": ("material", 1, "cpu")},
    },
    "nw.shader.vec4_const": {"outputs": {"out": ("shader_expr", 1, "logical")}},
    "nw.shader.film": {
        "inputs": {"geometry": ("geometry", 1, "logical")},
        "outputs": {"out": ("shader_expr", 1, "logical")},
    },
    "nw.geom.library": {
        "inputs": {"a": ("geometry", 1, "logical"), "b": ("geometry", 1, "logical")},
        "outputs": {"out": ("geometry", 1, "logical")},
    },
    "nw.shader.expr": {"outputs": {"out": ("shader_expr", 1, "logical")}},
    "nw.shader.add": {
        "inputs": {
            "a": ("shader_expr", 1, "logical"),
            "b": ("shader_expr", 1, "logical"),
        },
        "outputs": {"out": ("shader_expr", 1, "logical")},
    },
    "nw.shader.mul": {
        "inputs": {
            "a": ("shader_expr", 1, "logical"),
            "b": ("shader_expr", 1, "logical"),
        },
        "outputs": {"out": ("shader_expr", 1, "logical")},
    },
    "nw.shader.mix": {
        "inputs": {
            "a": ("shader_expr", 1, "logical"),
            "b": ("shader_expr", 1, "logical"),
        },
        "outputs": {"out": ("shader_expr", 1, "logical")},
    },
    "nw.texture.procedural": {"outputs": {"out": ("texture", 1, "logical")}},
    "nw.texture.noise2d": {"outputs": {"out": ("texture", 1, "logical")}},
    "nw.buffer.recipe": {"outputs": {"out": ("buffer", 1, "logical")}},
    "nw.mesh.recipe": {"outputs": {"out": ("mesh", 1, "logical")}},
    "nw.mesh.torus": {"outputs": {"out": ("mesh", 1, "logical")}},
    "nw.scene.instances": {"outputs": {"out": ("scene", 1, "cpu")}},
    "nw.camera.curve": {"outputs": {"out": ("camera", 1, "cpu")}},
    "nw.animation.twist": {"outputs": {"out": ("curve", 1, "cpu")}},
    "nw.post.bloom": {
        "inputs": {"image": ("image", 1, "gpu")},
        "outputs": {"out": ("image", 1, "gpu")},
    },
    "nw.post.tonemap": {
        "inputs": {"image": ("image", 1, "gpu")},
        "outputs": {"out": ("image", 1, "gpu")},
    },
    "nw.render.instanced": {
        "inputs": {
            "mesh": ("mesh", 1, "gpu"),
            "texture": ("texture", 1, "gpu"),
            "scene": ("scene", 1, "gpu"),
            "material": ("material", 1, "cpu"),
            "camera": ("camera", 1, "cpu"),
            "light": ("light", 1, "cpu"),
            "animation": ("curve", 1, "cpu"),
        },
        "outputs": {"image": ("image", 1, "gpu")},
    },
    "nw.residency.upload_texture": {
        "inputs": {"texture": ("texture", 1, "logical")},
        "outputs": {"out": ("texture", 1, "gpu")},
    },
    "nw.residency.upload_buffer": {
        "inputs": {"buffer": ("buffer", 1, "logical")},
        "outputs": {"out": ("buffer", 1, "gpu")},
    },
    "nw.residency.upload_mesh": {
        "inputs": {"mesh": ("mesh", 1, "logical")},
        "outputs": {"out": ("mesh", 1, "gpu")},
    },
    "nw.residency.generate_texture": {
        "inputs": {"texture": ("texture", 1, "logical")},
        "outputs": {"out": ("texture", 1, "gpu")},
    },
    "nw.residency.generate_mesh": {
        "inputs": {"mesh": ("mesh", 1, "logical")},
        "outputs": {"out": ("mesh", 1, "gpu")},
    },
    "nw.residency.generate_instances": {
        "inputs": {"scene": ("scene", 1, "cpu")},
        "outputs": {"out": ("scene", 1, "gpu")},
    },
    "nw.residency.cpu_to_gpu": {
        "inputs": {"image": ("image", 1, "cpu")},
        "outputs": {"out": ("image", 1, "gpu")},
    },
    "nw.residency.gpu_to_cpu": {
        "inputs": {"image": ("image", 1, "gpu")},
        "outputs": {"out": ("image", 1, "cpu")},
    },
    "nw.readback.scalar": {
        "inputs": {"image": ("image", 1, "gpu")},
        "outputs": {"value": ("scalar", 1, "cpu")},
    },
    "nw.render.film": {
        "inputs": {"shader": ("shader_expr", 1, "logical")},
        "outputs": {"image": ("image", 1, "gpu")},
    },
    "nw.render.film_frame": {
        "inputs": {"shader": ("shader_expr", 1, "logical")},
        "outputs": {"color": ("image", 1, "gpu"), "depth": ("view_depth", 1, "gpu"),
                    "camera": ("camera", 1, "logical")},
    },
    "nw.feedback.scene_image": {
        "inputs": {"color": ("image", 1, "gpu"), "depth": ("view_depth", 1, "gpu"),
                   "camera": ("camera", 1, "logical")},
        "outputs": {"out": ("image", 1, "gpu")},
    },
    "nw.render.fullscreen": {
        "inputs": {
            "shader": ("shader_expr", 1, "logical"),
            "texture": ("texture", 1, "gpu"),
        },
        "outputs": {"image": ("image", 1, "gpu")},
    },
    "nw.render.gbuffer": {
        "inputs": {
            "mesh": ("mesh", 1, "gpu"),
            "material": ("material", 1, "cpu"),
            "camera": ("camera", 1, "cpu"),
            "light": ("light", 1, "cpu"),
            "shader": ("shader_expr", 1, "logical"),
        },
        "outputs": {
            "color": ("image", 1, "gpu"),
            "normals": ("image", 1, "gpu"),
        },
    },
    "nw.render.composite": {
        "inputs": {
            "color": ("image", 1, "gpu"),
            "normal": ("image", 1, "gpu"),
        },
        "outputs": {"out": ("image", 1, "gpu")},
    },
    "nw.render.present": {
        "inputs": {"image": ("image", 1, "gpu")},
        "outputs": {"out": ("image", 1, "gpu")},
    },
    # NW-09 temporal state outputs.  `previous` is intentionally absent from
    # authored inputs: it is an external scheduler input, not a DAG edge.
    "nw.particles.system": {
        "outputs": {"out": ("image", 1, "gpu")},
    },
    "nw.feedback.image": {
        "outputs": {"out": ("image", 1, "gpu")},
    },
    # NW-13 geometry recipes are a distinct logical type from mesh recipes and
    # scene tables.  They remain compiler/authoring data; the C++ registry is
    # the authoritative implementation contract.
    "nw.geom.sphere": {"outputs": {"out": ("geometry", 1, "logical")}},
    "nw.geom.box": {"outputs": {"out": ("geometry", 1, "logical")}},
    "nw.geom.cylinder": {"outputs": {"out": ("geometry", 1, "logical")}},
    "nw.geom.capsule": {"outputs": {"out": ("geometry", 1, "logical")}},
    "nw.geom.section_loft": {"outputs": {"out": ("geometry", 1, "logical")}},
    "nw.geom.torus": {"outputs": {"out": ("geometry", 1, "logical")}},
    "nw.geom.translate": {
        "inputs": {"child": ("geometry", 1, "logical")},
        "outputs": {"out": ("geometry", 1, "logical")},
    },
    "nw.geom.rotate": {
        "inputs": {"child": ("geometry", 1, "logical")},
        "outputs": {"out": ("geometry", 1, "logical")},
    },
    "nw.geom.scale": {
        "inputs": {"child": ("geometry", 1, "logical")},
        "outputs": {"out": ("geometry", 1, "logical")},
    },
    "nw.geom.union": {
        "inputs": {"a": ("geometry", 1, "logical"), "b": ("geometry", 1, "logical")},
        "outputs": {"out": ("geometry", 1, "logical")},
    },
    "nw.geom.intersection": {
        "inputs": {"a": ("geometry", 1, "logical"), "b": ("geometry", 1, "logical")},
        "outputs": {"out": ("geometry", 1, "logical")},
    },
    "nw.geom.subtract": {
        "inputs": {"a": ("geometry", 1, "logical"), "b": ("geometry", 1, "logical")},
        "outputs": {"out": ("geometry", 1, "logical")},
    },
    "nw.geom.smooth_union": {
        "inputs": {"a": ("geometry", 1, "logical"), "b": ("geometry", 1, "logical")},
        "outputs": {"out": ("geometry", 1, "logical")},
    },
    "nw.geom.repeat": {
        "inputs": {"child": ("geometry", 1, "logical")},
        "outputs": {"out": ("geometry", 1, "logical")},
    },
    "nw.geom.twist": {
        "inputs": {"child": ("geometry", 1, "logical")},
        "outputs": {"out": ("geometry", 1, "logical")},
    },
    "nw.geom.bend": {
        "inputs": {"child": ("geometry", 1, "logical")},
        "outputs": {"out": ("geometry", 1, "logical")},
    },
    "nw.geom.displace": {
        "inputs": {"child": ("geometry", 1, "logical")},
        "outputs": {"out": ("geometry", 1, "logical")},
    },
}

PARAM_RULES: dict[str, dict[str, dict[str, Any]]] = {
    "nw.film.clock": {
        name: {"kind": "int", "min": value, "max": value, "optional": True}
        for name, value in FILM_COMPOSITION_DEFAULTS["nw.film.clock"].items()
    },
    "nw.film.clip": {
        "production": {"kind": "string"},
        "label": {"kind": "string"},
        "duration": {"kind": "int", "min": 1, "max": _MAX_FILM_ENDPOINT},
        "local_start": {"kind": "int", "min": 0, "max": _MAX_FILM_ENDPOINT - 1},
    },
    "nw.film.title": {
        "source": {"kind": "string"},
        "layer": {"kind": "string"},
        "begin": {"kind": "int", "min": 0, "max": _MAX_FILM_ENDPOINT},
        "end": {"kind": "int", "min": 0, "max": _MAX_FILM_ENDPOINT},
        "fade_in": {"kind": "float", "min": 0, "max": 1, "optional": True},
        "fade_out": {"kind": "float", "min": 0, "max": 1, "optional": True},
    },
    "nw.film.title_mirror": {"source": {"kind": "string"}, "text": {"kind": "string"}},
    FILM_COMPOSITION_ROOT: {},
    "nw.film.score": {"source": {"kind": "string"}, "sha256": {"kind": "string"}},
    "nw.film.coda": {
        "duration": {"kind": "int", "min": 1, "max": _MAX_FILM_ENDPOINT, "optional": True},
        "text": {"kind": "string"},
    },
    "nw.shader.film": {"scene": {"kind": "string"}, "production": {"kind": "string"}},
    "nw.feedback.scene_image": {
        "weight": {"kind": "float", "min": 0.0, "max": 0.5},
        "depth_tolerance": {"kind": "float", "min": 0.0001, "max": 0.25},
    },
    "nw.shader.mix": {"factor": {"kind": "float", "min": 0.0, "max": 1.0, "clamp01": True}},
    "nw.material.describe": {
        "metallic": {"kind": "float", "min": 0.0, "max": 1.0, "clamp01": True},
        "specular": {"kind": "float", "min": 0.0, "max": 1.0, "clamp01": True},
    },
    "nw.math.scalar_const": {"value": {"kind": "float"}},
    "nw.math.vec2_const": {"value": {"kind": "vec2"}},
    "nw.math.vec3_const": {"value": {"kind": "vec3"}},
    "nw.math.vec4_const": {"value": {"kind": "vec4"}},
    "nw.math.mat4_const": {"value": {"kind": "mat4", "allow_identity": True}},
    "nw.texture.procedural": {
        "width": {"kind": "int", "min": 1, "max": 8192},
        "height": {"kind": "int", "min": 1, "max": 8192},
        "format": {"kind": "enum", "values": {"r8g8b8a8_unorm", "rgba32f"}},
        "seed": {"kind": "int", "min": 0, "max": 4294967295},
        "octaves": {"kind": "int", "min": 1, "max": 8, "optional": True},
        "scale": {"kind": "float", "min": 0.000001, "optional": True},
        "lacunarity": {"kind": "float", "min": 1.0, "optional": True},
        "gain": {"kind": "float", "min": 0.0, "max": 1.0, "optional": True},
    },
    "nw.texture.noise2d": {
        "width": {"kind": "int", "min": 1, "max": 8192},
        "height": {"kind": "int", "min": 1, "max": 8192},
        "format": {"kind": "enum", "values": {"r8g8b8a8_unorm", "rgba32f"}},
        "seed": {"kind": "int", "min": 0, "max": 4294967295},
        "octaves": {"kind": "int", "min": 1, "max": 8},
        "scale": {"kind": "float", "min": 0.000001},
        "lacunarity": {"kind": "float", "min": 1.0},
        "gain": {"kind": "float", "min": 0.0, "max": 1.0},
    },
    "nw.buffer.recipe": {
        "bytes": {"kind": "int", "min": 1, "max": 67108864},
        "format": {"kind": "enum", "values": {"r32_uint", "rgba32f"}},
    },
    "nw.mesh.recipe": {
        "vertices": {"kind": "int", "min": 1, "max": 1048576},
        "indices": {"kind": "int", "min": 1, "max": 3145728},
    },
    "nw.mesh.torus": {
        "major_segments": {"kind": "int", "min": 3, "max": 4096},
        "minor_segments": {"kind": "int", "min": 3, "max": 4096},
        "major_radius": {"kind": "float", "min": 0.000001},
        "minor_radius": {"kind": "float", "min": 0.000001},
    },
    "nw.material.standard": {
        "base_color": {"kind": "vec4"},
        "roughness": {"kind": "float", "min": 0.0, "max": 1.0},
        "metallic": {"kind": "float", "min": 0.0, "max": 1.0, "clamp01": True},
        "specular": {"kind": "float", "min": 0.0, "max": 1.0, "clamp01": True},
        "texture_index": {"kind": "int", "min": 0, "max": 4294967295},
    },
    "nw.scene.instances": {
        "count": {"kind": "int", "min": 1, "max": 4096},
        "seed": {"kind": "int", "min": 0, "max": 4294967295},
        "placement_radius": {"kind": "float", "min": 0.000001},
        "scale_min": {"kind": "float", "min": 0.0},
        "scale_max": {"kind": "float", "min": 0.0},
        "twist_radians": {"kind": "float"},
    },
    "nw.camera.curve": {
        "keys": {"kind": "string"},
        "interpolation": {"kind": "enum", "values": {"linear", "step"}},
        "fov_degrees": {"kind": "float", "min": 1.0, "max": 179.0},
        "aspect": {"kind": "float", "min": 0.01},
        "near": {"kind": "float", "min": 0.0001},
        "far": {"kind": "float", "min": 0.0002},
        "radius_min": {"kind": "float", "min": 0.0},
        "radius_max": {"kind": "float", "min": 0.0},
        "height": {"kind": "float"},
        "curve_value_min": {"kind": "float", "optional": True},
        "curve_value_max": {"kind": "float", "optional": True},
        "curve_quantization_bits": {
            "kind": "int",
            "min": 0,
            "max": 24,
            "optional": True,
        },
        "curve_tolerance": {
            "kind": "float",
            "min": 0.0,
            "optional": True,
        },
    },
    "nw.animation.twist": {
        "max_twist_degrees": {"kind": "float", "min": -3600.0, "max": 3600.0},
    },
    "nw.post.bloom": {
        "threshold": {"kind": "float", "min": 0.0},
        "intensity": {"kind": "float", "min": 0.0},
        "radius": {"kind": "float", "min": 0.0},
        "resolution_scale": {"kind": "float", "min": 0.01, "max": 1.0},
    },
    "nw.post.tonemap": {
        "exposure": {"kind": "float", "min": 0.0},
        "gamma": {"kind": "float", "min": 0.000001},
        "operator": {"kind": "enum", "values": {"aces", "reinhard", "linear"}},
    },
    "nw.camera.perspective": {
        "fov_degrees": {"kind": "float", "min": 1.0, "max": 179.0},
        "aspect": {"kind": "float", "min": 0.01},
        "near": {"kind": "float", "min": 0.0001},
        "far": {"kind": "float", "min": 0.0002},
    },
    "nw.particles.system": {
        "count": {"kind": "int", "min": 1, "max": 65536},
        "seed": {"kind": "int", "min": 0, "max": 4294967295},
        "gravity": {"kind": "float"},
        "initial_velocity": {"kind": "float", "min": 0.0},
        "lifetime_ticks": {"kind": "int", "min": 1},
        "width": {"kind": "int", "min": 1, "max": 8192},
        "height": {"kind": "int", "min": 1, "max": 8192},
    },
    "nw.feedback.image": {
        "width": {"kind": "int", "min": 1, "max": 8192},
        "height": {"kind": "int", "min": 1, "max": 8192},
        "seed": {"kind": "int", "min": 0, "max": 4294967295},
        "decay": {"kind": "float", "min": 0.0, "max": 1.0},
        "gain": {"kind": "float", "min": 0.0},
    },
    "nw.geom.sphere": {
        "radius": {"kind": "float", "min": 0.000001, "max": 1000000.0},
    },
    "nw.geom.box": {
        "half_extents": {"kind": "vec3"},
    },
    "nw.geom.cylinder": {
        "radius": {"kind": "float", "min": 0.000001, "max": 1000000.0},
        "half_height": {"kind": "float", "min": 0.000001, "max": 1000000.0},
    },
    "nw.geom.capsule": {
        "radius": {"kind": "float", "min": 0.000001, "max": 1000000.0},
        "half_height": {"kind": "float", "min": 0.0, "max": 1000000.0},
    },
    "nw.geom.section_loft": {"sections": {"kind": "string"}},
    "nw.geom.torus": {
        "major_radius": {"kind": "float", "min": 0.000001, "max": 1000000.0},
        "minor_radius": {"kind": "float", "min": 0.000001, "max": 1000000.0},
    },
    "nw.geom.translate": {
        "offset": {"kind": "vec3"},
    },
    "nw.geom.rotate": {
        "axis": {"kind": "enum", "values": {"x", "y", "z"}},
        "degrees": {"kind": "float", "min": -3600.0, "max": 3600.0},
    },
    "nw.geom.scale": {
        "scale": {"kind": "vec3"},
    },
    "nw.geom.smooth_union": {
        "k": {"kind": "float", "min": 0.0, "max": 1000000.0},
    },
    "nw.geom.repeat": {
        "spacing": {"kind": "vec3"},
        "counts": {"kind": "vec3"},
    },
    "nw.geom.twist": {
        "half_height": {"kind": "float", "min": 0.000001, "max": 1000000.0},
        "max_degrees": {"kind": "float", "min": -3600.0, "max": 3600.0},
    },
    "nw.geom.bend": {
        "half_width": {"kind": "float", "min": 0.000001, "max": 1000000.0},
        "max_degrees": {"kind": "float", "min": -180.0, "max": 180.0},
    },
    "nw.geom.displace": {
        "seed": {"kind": "int", "min": 0, "max": 4294967295},
        "amplitude": {"kind": "float", "min": 0.0, "max": 1000000.0},
        "frequency": {"kind": "float", "min": 0.000001, "max": 1000000.0},
    },
}

import nw06_frame_color_source as _frame_color_source
import nw06_raster_contract as _raster_contract
import nw06_retained_contract as _retained_contract
KNOWN_OPERATORS.update(_raster_contract.RASTER_OPERATORS)
KNOWN_OPERATORS.update(_retained_contract.RETAINED_OPERATORS)
for _op, (_type, _residency, _inputs, _params) in {**_raster_contract.OPERATORS, **_retained_contract.OPERATORS}.items():
    OPERATOR_INPUTS[_op] = set(_inputs)
    _out = "image" if _op in _raster_contract.RENDER_OPERATORS | _retained_contract.RENDER_OPERATORS else "out"
    OUTPUT_PORTS[_op] = {_out}
    PORT_SPECS[_op] = {
        "inputs": {name: (typ, 1, residency) for name, (typ, residency) in _inputs.items()},
        "outputs": {_out: (_type, 1, _residency)},
    }

for _op, (_out, (_type, _residency), _inputs, _) in _frame_color_source.SPECS.items():
    KNOWN_OPERATORS.add(_op)
    OPERATOR_INPUTS[_op] = set(_inputs)
    OUTPUT_PORTS[_op] = {_out}
    PORT_SPECS[_op] = {
        "inputs": {name: (typ, 1, residency) for name, (typ, residency) in _inputs.items()},
        "outputs": {_out: (_type, 1, _residency)},
    }

SHADER_SEED_BEHAVIORS = {
    "nw.control.seed": {"explicit", "derived-from-graph", "node-id", "derived"},
    "nw.proc.hash_noise": {"explicit", "derived", "derived-from-upstream"},
}


NW09_FIXED_STEP_HZ = 120
NW09_TIMELINE_TICKS_PER_SECOND = 48_000
NW09_TIMELINE_TICKS_PER_SIMULATION_TICK = 400
NW09_CHECKPOINT_VERSION = 2
NW09_RESET_POLICIES = frozenset({"on-loop", "on-seek", "never", "manual"})
# Revision tag for the deterministic per-element state update/mix.  It is part
# of the checkpoint/layout identity so a runtime or shader change cannot accept
# an otherwise field-identical older checkpoint.
NW09_STATE_SEMANTICS = "nw09.uint32-mix.v1"


@dataclass(frozen=True)
class HistoryDeclaration:
    """Explicit NW-09 temporal-state declaration attached to a history node.

    The declaration is semantic graph content: it participates in the node's
    structural identity and therefore in the package semantic digest.  It does
    not make the node a pure cached expression; the previous-tick value is an
    external scheduler input and the produced current-tick value becomes
    visible only after the tick completes.
    """

    state_type: str
    initial_value: str
    reset_policy: str = "on-loop"
    step_rate_hz: int = NW09_FIXED_STEP_HZ

    def canonical_dict(self) -> dict[str, Any]:
        return {
            "state_type": self.state_type,
            "initial_value": self.initial_value,
            "reset_policy": self.reset_policy,
            "step_rate_hz": self.step_rate_hz,
            "timeline_ticks_per_step": (
                NW09_TIMELINE_TICKS_PER_SECOND // self.step_rate_hz
                if self.step_rate_hz > 0
                and NW09_TIMELINE_TICKS_PER_SECOND % self.step_rate_hz == 0
                else 0
            ),
        }

    def state_layout_hash(self) -> str:
        return (
            "sha256:v1:"
            + sha256_hex(
                nwp_package.canonical_json_bytes(
                    {
                        "domain": "nw09.history-layout.v2",
                        "state_semantics": (self.state_type if self.state_type == "nw.feedback.scene_image.v1"
                                            else NW09_STATE_SEMANTICS),
                        "state_type": self.state_type,
                        "initial_value": self.initial_value,
                        "reset_policy": self.reset_policy,
                        "step_rate_hz": self.step_rate_hz,
                    }
                )
            )
        )


@dataclass
class GraphNode:
    node_id: str
    operator_id: str
    version: str
    frequency: str
    residency: str
    params: dict[str, list[str]] = field(default_factory=dict)
    inputs: dict[str, tuple[str, str]] = field(default_factory=dict)
    history: HistoryDeclaration | None = None
    # NW-05 dead-output elimination: retained output ports for this node.
    # Empty means the operator's full declared output set.
    selected_outputs: tuple[str, ...] = ()

    @property
    def operator_key(self) -> str:
        return f"{self.operator_id}@{self.version}"


@dataclass
class GraphDocument:
    schema_version: int
    profile_id: str
    requirements_digest: str
    settings: dict[str, str]
    nodes: dict[str, GraphNode]
    source_name: str
    source_text: str
    layout: dict[str, tuple[float, float]] = field(default_factory=dict)

    def ordered_nodes(self) -> list[GraphNode]:
        return [self.nodes[node_id] for node_id in self.nodes]

    def semantic_identity(self) -> SemanticIdentity:
        try:
            native = _native_nw02_digest(self)
        except CanonicalSourceRejected:
            if (portable_digest_active() or _PARALLEL_DIGEST_HELPER.get() is not None
                    or os.environ.get("NODEWERK_NW03_TEST_DIGEST") != "1"):
                raise
            native = None  # Retain the existing explicit, test-only identity.
        if native is not None:
            return SemanticIdentity(native, "nw02")
        if (not portable_digest_active() and _PARALLEL_DIGEST_HELPER.get() is None
                and os.environ.get("NODEWERK_NW03_TEST_DIGEST") == "1"):
            # Explicit test-only identity used by packaging/cache tests on hosts
            # without a C++ compiler. Production never takes this path.
            return SemanticIdentity(
                "sha256:v1:"
                + sha256_hex(
                    b"nw03-test-semantic-digest:"
                    + self.source_text.encode("utf-8")
                ),
                "test",
            )
        raise CompilerError(
            "NW-02 canonical semantic digest helper is unavailable; refusing "
            "to substitute an incompatible package identity"
        )

    def semantic_digest(self) -> str:
        return self.semantic_identity().digest


def _diagnostic(
    code: str,
    message: str,
    *,
    node_id: str = "",
    operator_id: str = "",
    port_id: str = "",
    line: int = 0,
    column: int = 0,
    category: str = "graph_validation",
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "category": category,
        "severity": "error",
        "code": code,
        "message": message,
    }
    source = {
        "node_id": node_id,
        "operator_id": operator_id,
        "port_id": port_id,
        "line": line,
        "column": column,
    }
    if any(source.values()):
        result["source"] = source
    return result


NW06_SETTING_BOUNDS = {
    "nw06_ticks_per_second": (48_000, 48_000),
    "nw06_output_width": (2, 8192),
    "nw06_output_height": (2, 8192),
    "nw06_frames_in_flight": (2, 2),
    "nw06_frame_step_numerator": (1, 0xFFFFFFFF),
    "nw06_frame_step_denominator": (1, 0xFFFFFFFF),
}
NW07_LOOP_SETTING_BOUNDS = {
    "nw07_loop_ticks": (1, 0xFFFFFFFF),
    "nw07_loop_seconds": (1, 0xFFFFFFFF),
}
_AUTHORED_UINT_SETTING_BOUNDS = {**NW06_SETTING_BOUNDS, **NW07_LOOP_SETTING_BOUNDS}


def _normalise_nw06_setting(name: str, raw: Any, *, line: int = 0) -> str:
    minimum, maximum = _AUTHORED_UINT_SETTING_BOUNDS[name]
    token = str(raw)
    # Match the native unsigned ASCII-decimal grammar, including leading zeros.
    # Bound before int() so arbitrarily many leading zeros need no big integer.
    digits = token.lstrip("0") or "0"
    if (re.fullmatch(r"[0-9]+", token) is None or len(digits) > 10
            or not minimum <= int(digits) <= maximum):
        message = f"{name} must be an unsigned ASCII-decimal integer in {minimum}..{maximum}"
        raise CompilerError(message, [_diagnostic("invalid_compiler_setting", message, line=line)])
    return str(int(digits))


def _validate_nw07_loop_pair(settings: dict[str, str], *, line: int = 0) -> None:
    if ("nw07_loop_ticks" in settings and "nw07_loop_seconds" in settings
            and int(settings["nw07_loop_ticks"]) != int(settings["nw07_loop_seconds"]) * 48_000):
        message = "nw07_loop_ticks and nw07_loop_seconds must agree at 48000 ticks per second"
        raise CompilerError(message, [_diagnostic("invalid_compiler_setting", message, line=line)])


def normalise_nw06_settings(settings: dict[str, str]) -> dict[str, str]:
    """Validate native NW-06 and NW-07 loop values, preserving absent keys."""
    result = dict(settings)
    for name in _AUTHORED_UINT_SETTING_BOUNDS:
        if name in result:
            result[name] = _normalise_nw06_setting(name, result[name])
    if ("nw06_output_width" in result) != ("nw06_output_height" in result):
        message = "nw06_output_width and nw06_output_height must be authored together"
        raise CompilerError(message, [_diagnostic("invalid_compiler_setting", message)])
    _validate_nw07_loop_pair(result)
    return result


_NATIVE_PARAMETER_LEXERS = {
    (_retained_contract.RAMP15, "1.0.0"): "ramp15 parameter",
    (_retained_contract.RAMP15, "2.0.0"): "ramp15 parameter",
    **{(op, "1.0.0"): "packed-15 filter parameter" for op in _retained_contract.FILTER15_FIELDS},
    (_retained_contract.PERLIN15, "1.0.0"): "perlin15 parameter",
    ("nw.light.directional", "2.0.0"): "directional v2 parameter",
    ("nw.light.directional", "4.0.0"): "directional v4 parameter",
    ("nw.render.raster_passes", "3.0.0"): "raster v3 parameter",
    ("nw.render.raster_passes", "6.0.0"): "raster v6 parameter",
    ("nw.render.raster_passes", "7.0.0"): "raster v7 parameter",
    ("nw.render.raster_passes", "8.0.0"): "raster v8 parameter",
    ("nw.render.raster_passes", "9.0.0"): "raster v9 parameter",
    ("nw.scene.affine", "2.0.0"): "affine v2 parameter",
    ("nw.scene.affine", "4.0.0"): "affine v4 parameter",
    ("nw.render.retained_passes", "5.0.0"): "retained v5 parameter",
    ("nw.render.retained_passes", "7.0.0"): "retained v7 parameter",
    ("nw.render.retained_passes", "10.0.0"): "retained v10 parameter",
    ("nw.render.retained_passes", "11.0.0"): "retained v11 parameter",
    ("nw.render.retained_passes", "12.0.0"): "retained v12 parameter",
    ("nw.render.retained_passes", "13.0.0"): "retained v13 parameter",
    ("nw.render.retained_passes", "14.0.0"): "retained v14 parameter",
    ("nw.render.retained_passes", "15.0.0"): "retained v15 parameter",
    ("nw.render.retained_passes", "16.0.0"): "retained v16 parameter",
    ("nw.render.retained_passes", "6.0.0"): "retained v6 parameter",
}


def _nw06_setting_tokens(line: str, legacy: list[str], *,
                        parameter_label: str = "") -> tuple[list[str], str]:
    """Use native tokens for admitted NW06/NW07 integers and versioned params."""
    tokens: list[str] = []
    token = ""
    quoted = started = False
    def known(row: list[str]) -> bool:
        return (len(row) >= 2 and row[0] == "setting" and row[1] in _AUTHORED_UINT_SETTING_BOUNDS
                or bool(parameter_label) and bool(row) and row[0] == "param")

    legacy_known = known(legacy)
    index = 0
    while index < len(line):
        character = line[index]
        if quoted:
            if character == "\\" and index + 1 < len(line):
                index += 1
                escaped = line[index]
                if escaped == "x" and re.fullmatch(r"[0-9a-fA-F]{2}", line[index + 1:index + 3]):
                    token += chr(int(line[index + 1:index + 3], 16))
                    index += 2
                else:
                    token += {"n": "\n", "r": "\r", "t": "\t"}.get(escaped, escaped)
            elif character == '"':
                quoted = False
            else:
                token += character
        elif character == "#":
            break
        elif character == '"':
            quoted = started = True
        elif character in " \t\n\r\v\f":
            if started or token:
                tokens.append(token)
                token, started = "", False
                if not legacy_known and ((tokens[0] != "setting" and
                        not (parameter_label and tokens[0] == "param")) or
                        tokens[0] == "setting" and len(tokens) == 2 and tokens[1] not in _AUTHORED_UINT_SETTING_BOUNDS):
                    return legacy, ""
        else:
            token += character
            started = True
        index += 1
    candidate = tokens + ([token] if started or token else [])
    unterminated_key = (quoted and len(candidate) == 2 and candidate[0] == "setting"
                        and any(candidate[1].startswith(name + separator)
                                for name in _AUTHORED_UINT_SETTING_BOUNDS for separator in " \t\r\n\v\f"))
    if not (known(candidate) or known(legacy) or unterminated_key):
        return legacy, ""
    if quoted:
        return candidate, "unterminated quoted string"
    if known(legacy) and not known(candidate):
        directive = (parameter_label if legacy[0] == "param" else
                     "NW07 loop setting" if legacy[1] in NW07_LOOP_SETTING_BOUNDS else "NW06 setting")
        return candidate, directive + " directive requires native ASCII token separators"
    return candidate, ""


def _tokenize_line(line: str) -> list[str]:
    tokens: list[str] = []
    current: list[str] = []
    quoted = False
    escaped = False
    for character in line:
        if quoted:
            if escaped:
                current.append(
                    {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}.get(
                        character, character
                    )
                )
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quoted = False
                tokens.append("".join(current))
                current = []
            else:
                current.append(character)
            continue
        if character == "#":
            break
        if character == '"':
            if current:
                tokens.append("".join(current))
                current = []
            quoted = True
            continue
        if character.isspace():
            if current:
                tokens.append("".join(current))
                current = []
            continue
        current.append(character)
    if current:
        tokens.append("".join(current))
    return tokens


def parse_graph_text(
    text: str,
    *,
    source_name: str = "<memory>",
    _defer_source_admission: bool = False,
) -> tuple[GraphDocument | None, list[dict[str, Any]]]:
    diagnostics: list[dict[str, Any]] = []
    schema_version = 1
    seen_header = False
    profile_id = ""
    requirements_digest = ""
    settings: dict[str, str] = {}
    setting_lines: dict[str, int] = {}
    nodes: dict[str, GraphNode] = {}
    layout: dict[str, tuple[float, float]] = {}
    current: GraphNode | None = None
    duplicate_inputs: list[dict[str, Any]] = []
    # Match the native reader's physical LF lines. CR/VT/FF are inline token
    # whitespace, and Unicode separators cannot end a directive or comment.
    # Keep legacy grammar outside the six settings and exact versions above.
    for line_number, raw_line in enumerate(text.split("\n"), start=1):
        tokens = _tokenize_line(raw_line)
        tokens, lexical_error = _nw06_setting_tokens(raw_line, tokens,
            parameter_label=_NATIVE_PARAMETER_LEXERS.get(
                (current.operator_id, current.version), "") if current is not None else "")
        if lexical_error:
            diagnostics.append(_diagnostic("parse_error", lexical_error, line=line_number))
            continue
        if not tokens:
            continue
        keyword = tokens[0]
        if keyword == "nwgraph":
            if len(tokens) != 2:
                diagnostics.append(
                    _diagnostic(
                        "parse_error",
                        "nwgraph header requires exactly one schema version",
                        line=line_number,
                    )
                )
                continue
            seen_header = True
            try:
                schema_version = int(tokens[1], 10)
            except ValueError:
                diagnostics.append(
                    _diagnostic(
                        "parse_error",
                        f"invalid schema version '{tokens[1]}'",
                        line=line_number,
                    )
                )
            continue
        if keyword == "profile":
            if len(tokens) != 3:
                diagnostics.append(
                    _diagnostic(
                        "malformed_capability_profile",
                        "profile requires an id and a requirements digest",
                        line=line_number,
                    )
                )
                continue
            profile_id = tokens[1]
            requirements_digest = tokens[2]
            current = None
            continue
        if keyword == "setting":
            if len(tokens) < 3:
                diagnostics.append(
                    _diagnostic(
                        "parse_error", "setting requires a key and value", line=line_number
                    )
                )
                continue
            name, value = tokens[1], " ".join(tokens[2:])
            if name in _AUTHORED_UINT_SETTING_BOUNDS:
                try:
                    value = _normalise_nw06_setting(name, value, line=line_number)
                except CompilerError as exc:
                    diagnostics.extend(exc.diagnostics)
                    continue
            # Every occurrence is checked above; valid duplicates retain the
            # native last-value behavior without hiding an earlier bad token.
            settings[name] = value
            setting_lines[name] = line_number
            current = None
            continue
        if keyword == "node":
            if len(tokens) < 3 or "@" not in tokens[2]:
                diagnostics.append(
                    _diagnostic(
                        "parse_error",
                        "node requires an id and operator@version",
                        line=line_number,
                    )
                )
                current = None
                continue
            node_id = tokens[1]
            operator_id, version = tokens[2].split("@", 1)
            film_composition = operator_id in FILM_COMPOSITION_OPERATORS
            frequency = "initialization" if film_composition else "frame"
            residency = (_retained_contract.OPERATORS[operator_id][1] if operator_id in _retained_contract.OPERATORS
                         else _raster_contract.OPERATORS[operator_id][1] if operator_id in _raster_contract.OPERATORS
                         else _frame_color_source.SPECS[operator_id][1][1] if operator_id in _frame_color_source.SPECS
                         else "logical" if film_composition else "cpu")
            film_seed: str | None = None
            for attribute in tokens[3:]:
                if attribute.startswith("frequency="):
                    frequency = attribute.split("=", 1)[1]
                    if film_composition and frequency == "init":
                        frequency = "initialization"
                elif attribute.startswith("residency="):
                    residency = attribute.split("=", 1)[1]
                elif film_composition and attribute.startswith("seed="):
                    film_seed = attribute.split("=", 1)[1]
                elif film_composition:
                    diagnostics.append(_diagnostic(
                        "parse_error", f"unknown node attribute '{attribute}'",
                        node_id=node_id, operator_id=operator_id, line=line_number,
                    ))
            if node_id in nodes:
                diagnostics.append(
                    _diagnostic(
                        "duplicate_node_id",
                        f"duplicate node id '{node_id}'",
                        node_id=node_id,
                        line=line_number,
                    )
                )
            node = GraphNode(
                node_id=node_id,
                operator_id=operator_id,
                version=version,
                frequency=frequency,
                residency=residency,
            )
            if film_seed is not None:
                node.params["__seed__"] = [film_seed]
            nodes[node_id] = node
            current = node
            continue
        if keyword == "layout":
            current = None
            if len(tokens) >= 4:
                try:
                    layout[tokens[1]] = (float(tokens[2]), float(tokens[3]))
                except ValueError:
                    diagnostics.append(
                        _diagnostic(
                            "parse_error",
                            "layout coordinates must be numeric",
                            line=line_number,
                        )
                    )
            continue
        if current is None:
            diagnostics.append(
                _diagnostic(
                    "parse_error",
                    f"unexpected directive '{keyword}'",
                    line=line_number,
                )
            )
            continue
        if keyword == "param":
            if len(tokens) < 2:
                diagnostics.append(
                    _diagnostic(
                        "parse_error",
                        "param requires a name",
                        node_id=current.node_id,
                        line=line_number,
                    )
                )
                continue
            if current.operator_id in FILM_COMPOSITION_OPERATORS and tokens[1] == "__seed__":
                diagnostics.append(_diagnostic(
                    "unknown_parameter", "use a seed directive, not a __seed__ parameter",
                    node_id=current.node_id, operator_id=current.operator_id, line=line_number,
                ))
            elif current.operator_id in _frame_color_source.SPECS and tokens[1] in current.params:
                diagnostics.append(_diagnostic(
                    "invalid_frame_color_source", f"parameter {tokens[1]!r} is declared more than once",
                    node_id=current.node_id, operator_id=current.operator_id, line=line_number,
                ))
            elif (current.operator_id == _retained_contract.RAMP15 or
                  _retained_contract.work15_node(current)) and tokens[1] in current.params:
                name = "ramp15" if current.operator_id == _retained_contract.RAMP15 else "packed-15"
                diagnostics.append(_diagnostic(
                    "invalid_retained_source", f"{name} parameter '{tokens[1]}' is declared more than once",
                    node_id=current.node_id, operator_id=current.operator_id, line=line_number,
                ))
            else:
                current.params[tokens[1]] = tokens[2:]
        elif keyword == "input":
            if len(tokens) != 3 or "." not in tokens[2]:
                diagnostics.append(
                    _diagnostic(
                        "parse_error",
                        "input requires <port> <node>.<port>",
                        node_id=current.node_id,
                        line=line_number,
                    )
                )
                continue
            source_node, source_port = tokens[2].rsplit(".", 1)
            if current.operator_id in FILM_COMPOSITION_OPERATORS and not (source_node and source_port):
                diagnostics.append(_diagnostic(
                    "parse_error", "input source must be '<source-node>.<source-port>'",
                    node_id=current.node_id, operator_id=current.operator_id, line=line_number,
                ))
                continue
            if tokens[1] in current.inputs:
                error = _diagnostic(
                    "duplicate_input_port", f"input '{tokens[1]}' connected more than once",
                    node_id=current.node_id, operator_id=current.operator_id, port_id=tokens[1],
                    line=line_number,
                )
                if current.operator_id in FILM_COMPOSITION_OPERATORS:
                    diagnostics.append(error)
                else:
                    duplicate_inputs.append(error)
            current.inputs[tokens[1]] = (source_node, source_port)
        elif keyword == "seed":
            if current.operator_id in FILM_COMPOSITION_OPERATORS:
                current.params["__seed__"] = tokens[1:]
            else:
                current.params.setdefault("__seed__", tokens[1:])
        elif keyword == "history":
            if len(tokens) < 3 or (len(tokens) - 1) % 2 != 0:
                diagnostics.append(
                    _diagnostic(
                        "parse_error",
                        "history requires <key> <value> pairs",
                        node_id=current.node_id,
                        line=line_number,
                    )
                )
                continue
            fields: dict[str, str] = {}
            for index in range(1, len(tokens), 2):
                fields[tokens[index].replace("_", "-")] = tokens[index + 1]
            allowed = {"state-type", "initial", "reset", "step-rate"}
            unknown = sorted(set(fields) - allowed)
            missing = sorted(allowed - set(fields))
            if unknown:
                diagnostics.append(
                    _diagnostic(
                        "parse_error",
                        "unknown history field(s): " + ", ".join(unknown),
                        node_id=current.node_id,
                        line=line_number,
                    )
                )
                continue
            if missing:
                diagnostics.append(
                    _diagnostic(
                        "parse_error",
                        "history declaration is missing field(s): "
                        + ", ".join(missing),
                        node_id=current.node_id,
                        line=line_number,
                    )
                )
                continue
            try:
                step_rate = int(fields["step-rate"], 10)
            except ValueError:
                diagnostics.append(
                    _diagnostic(
                        "invalid_history_declaration",
                        f"history step-rate '{fields['step-rate']}' is not an integer",
                        node_id=current.node_id,
                        line=line_number,
                    )
                )
                continue
            current.history = HistoryDeclaration(
                state_type=fields["state-type"],
                initial_value=fields["initial"],
                reset_policy=fields["reset"],
                step_rate_hz=step_rate,
            )
        else:
            diagnostics.append(
                _diagnostic(
                    "parse_error",
                    f"unexpected node directive '{keyword}'",
                    node_id=current.node_id,
                    line=line_number,
                )
            )

    if not seen_header:
        diagnostics.append(
            _diagnostic("parse_error", "missing nwgraph header", line=1)
        )
    if not profile_id or not requirements_digest:
        diagnostics.append(
            _diagnostic(
                "malformed_capability_profile",
                "graph is missing a complete profile identity",
            )
        )
    if ("nw06_output_width" in settings) != ("nw06_output_height" in settings):
        diagnostics.append(_diagnostic(
            "invalid_compiler_setting",
            "nw06_output_width and nw06_output_height must be authored together",
            line=setting_lines.get("nw06_output_width", setting_lines.get("nw06_output_height", 0)),
        ))
    if any(node.operator_id in _frame_color_source.SPECS or node.operator_id == _retained_contract.RAMP15 or _retained_contract.work15_node(node)
           for node in nodes.values()):
        diagnostics.extend(duplicate_inputs)
    try:
        _validate_nw07_loop_pair(settings, line=setting_lines.get("nw07_loop_ticks", 0))
    except CompilerError as exc:
        diagnostics.extend(exc.diagnostics)
    if any(item["severity"] == "error" for item in diagnostics):
        return None, diagnostics
    _apply_clamp01_normalisation(nodes)
    document = GraphDocument(
        schema_version=schema_version,
        profile_id=profile_id,
        requirements_digest=requirements_digest,
        settings=_normalise_settings(settings),
        nodes=nodes,
        source_name=source_name,
        source_text=text,
        layout=layout,
    )
    diagnostics.extend(validate_graph_document(document, _defer_source_admission=_defer_source_admission))
    return document, diagnostics


def _normalise_settings(settings: dict[str, str]) -> dict[str, str]:
    result = {
        "optimization": "O2",
        "deterministic": "true",
        "api": "d3d12",
        "feature_level": "12_0",
        "shader_model": "6_0",
        "frequency_policy": "strict",
        "shader_blob_policy": "stable",
        "quantization_policy": "none",
        "quantization_bits": "0",
        "quantization_step": "0",
    }
    result.update(normalise_nw06_settings(settings))
    return result


def _quote_graph_token(value: str, *, native_param: bool = False) -> str:
    if not value:
        return '""'
    if any(character.isspace() or character in {'#', '"', "\\"} for character in value):
        escaped = (value.replace("\\", "\\\\").replace('"', '\\"')
                   .replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t"))
        if native_param:
            # Native numeric whitespace stays inside one editor source line.
            escaped = escaped.replace("\v", "\\x0b").replace("\f", "\\x0c")
        return f'"{escaped}"'
    return value


def emit_semantic_graph_text(document: GraphDocument) -> str:
    """The existing editor's source writer, shared with canonical model binding."""
    settings = normalise_nw06_settings(document.settings)
    implicit_recipes: dict[str, str] = {}
    for line in document.source_text.split("\n"):
        tokens = _tokenize_line(line)
        if (len(tokens) >= 3 and tokens[0] == "node"
                and tokens[2].split("@", 1)[0] in {"nw.texture.noise2d", "nw.mesh.torus"}
                and not any(token.startswith("residency=") for token in tokens[3:])):
            implicit_recipes[tokens[1]] = tokens[2]
    lines = [f"nwgraph {document.schema_version}",
             f"profile {document.profile_id} {document.requirements_digest}"]
    lines.extend(f"setting {key} {settings[key]}" for key in sorted(settings))
    for node_id in sorted(document.nodes):
        node = document.nodes[node_id]
        # Preserve these two source omissions: the canonical registry infers
        # logical recipes, while historical Python IR retains its CPU default.
        # An explicit or changed residency is always emitted truthfully.
        residency = "" if (implicit_recipes.get(node_id) == node.operator_key and node.residency == "cpu") else f" residency={node.residency}"
        lines.append(f"node {node.node_id} {node.operator_id}@{node.version} "
                     f"frequency={node.frequency}{residency}")
        for name in sorted(node.params):
            if name != "__seed__":
                joined = " ".join(_quote_graph_token(str(token), native_param=
                    (node.operator_id, node.version) in _NATIVE_PARAMETER_LEXERS)
                    for token in node.params[name])
                lines.append(f"  param {name} {joined}".rstrip())
        if node.params.get("__seed__"):
            lines.append("  seed " + " ".join(str(token) for token in node.params["__seed__"]))
        if node.history is not None:
            lines.append("  history "
                         f"state-type {_quote_graph_token(node.history.state_type)} "
                         f"initial {_quote_graph_token(node.history.initial_value)} "
                         f"reset {_quote_graph_token(node.history.reset_policy)} "
                         f"step-rate {node.history.step_rate_hz}")
        for port in sorted(node.inputs):
            source_node, source_port = node.inputs[port]
            lines.append(f"  input {port} {source_node}.{source_port}")
    return "\n".join(lines) + "\n"


def _canonical_source_text(document: GraphDocument) -> str:
    """Retain parsed raw bytes, but never hash stale text for a changed model."""
    settings = normalise_nw06_settings(document.settings)
    parsed, diagnostics = parse_graph_text(document.source_text, source_name=document.source_name)
    if (parsed is not None and not any(row.get("severity") == "error" for row in diagnostics)
            and parsed.schema_version == document.schema_version
            and parsed.profile_id == document.profile_id
            and parsed.requirements_digest == document.requirements_digest
            and parsed.settings == settings and parsed.nodes == document.nodes):
        return document.source_text
    return emit_semantic_graph_text(document)


def _is_wellformed_profile_id(value: str) -> bool:
    if not value.startswith("nw.") or len(value) < 6:
        return False
    version_position = value.rfind(".v")
    if version_position < 0 or version_position + 2 >= len(value):
        return False
    if not value[version_position + 2 :].isdigit():
        return False
    return value.count(".") >= 4


def _is_wellformed_digest(value: str) -> bool:
    prefix = "sha256:v1:"
    return value.startswith(prefix) and len(value) == len(prefix) + 64 and all(
        character in "0123456789abcdef" for character in value[len(prefix):]
    )


def _param_tokens(node: GraphNode, name: str) -> list[str]:
    result: list[str] = []
    for token in node.params.get(name, []):
        result.extend(part for part in re.split(r"[,\s]+", token) if part)
    return result


def _parse_numeric_token(token: str) -> float | None:
    try:
        value = float(token)
    except ValueError:
        return None
    return value


def _normalise_zero(value: float) -> float:
    return 0.0 if value == 0.0 else value


def _shader_number_text(value: float) -> str:
    """Match NW-02 ``ShaderNumberText`` for normalized parameter values."""
    value = _normalise_zero(value)
    text = format(value, ".17g")
    if "." not in text and "e" not in text and "E" not in text:
        text += ".0"
    return text


def parameter_rules(node: GraphNode) -> dict[str, dict[str, Any]]:
    """Select authoring metadata by the complete operator identity."""
    if node.operator_id == FILM_COMPOSITION_ROOT and node.version == "2.0.0":
        return _FILM_COMPOSE_V2_PARAMS
    if node.operator_id in _retained_contract.FILTER15_FIELDS and node.version == "1.0.0":
        return {name: {"type": kind, "minimum": low, "maximum": high}
                for name, (kind, low, high) in _retained_contract.FILTER15_FIELDS[node.operator_id].items()}
    if node.operator_id == _retained_contract.PERLIN15 and node.version == "1.0.0":
        return {name: {"type": kind, "minimum": low, "maximum": high}
                for name, (kind, low, high) in _retained_contract.PERLIN15_FIELDS.items()}
    if node.operator_id == _retained_contract.RAMP15 and node.version in ("1.0.0", "2.0.0"):
        return {name: {"type": "int", "minimum": low, "maximum": high}
                for name, (low, high) in _retained_contract.RAMP15_FIELDS.items()}
    return PARAM_RULES.get(node.operator_id, {})


def _apply_clamp01_normalisation(nodes: dict[str, GraphNode]) -> None:
    """Apply NW-02's clamp01 parameter normalization before evaluation."""
    for node in nodes.values():
        rules = parameter_rules(node)
        for name, rule in rules.items():
            if not rule.get("clamp01"):
                continue
            tokens = _param_tokens(node, name)
            if not tokens:
                continue
            normalized: list[str] = []
            valid = True
            for token in tokens:
                value = _parse_numeric_token(token)
                if value is None or not math.isfinite(value):
                    valid = False
                    break
                normalized.append(
                    _shader_number_text(
                        _normalise_zero(min(max(value, 0.0), 1.0))
                    )
                )
            if valid:
                node.params[name] = [" ".join(normalized)]


def _nw02_digest_compiler() -> str | None:
    for name in ("c++", "g++", "clang++", "clang-cl", "cl"):
        compiler = shutil.which(name)
        if compiler:
            return compiler
    return None


def _nw02_digest_sources() -> list[Path]:
    source_dir = REPO_ROOT / "src" / "graph"
    return [source_dir / "nw_graph.cpp", source_dir / "nw_graph_cli.cpp"]


def _compile_nw02_digest_binary(compiler: str, sources: list[Path], executable: Path, *, cwd=None) -> bool:
    compiler_name = Path(compiler).name.lower()
    if compiler_name in {"cl", "cl.exe", "clang-cl", "clang-cl.exe"}:
        command = [
            compiler, "/nologo", "/std:c++20", "/EHsc", "/O2",
            "/I", str(sources[0].parent),
            *[str(source) for source in sources], f"/Fe:{executable}",
        ]
    else:
        command = [compiler, "-std=c++20", "-O2", *[str(source) for source in sources], "-o", str(executable)]
    # MSVC-family tools emit .obj files in cwd even with an explicit executable path.
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False, timeout=120)
    return result.returncode == 0 and executable.is_file()


def _active_windows_digest_tools():
    """Resolve the actual owned x64 cl/link pair and the activated input context."""
    manifest = json.loads((REPO_ROOT / "benchmarks/toolchain-manifest.v1.json").read_text(encoding="utf-8"))
    sources = json.loads((REPO_ROOT / "tools/nw01/toolchain-sources.json").read_text(encoding="utf-8"))
    pin = next(t for t in manifest["evaluated_toolchains"] if t["toolchain_id"] == "msvc-ltcg")
    package = sources["visual_studio"]["msvc_toolset_package"]
    sdk_version = manifest["pinned_dependencies"]["windows_sdk_version"]
    vc = Path(os.environ.get("VCToolsInstallDir", ""))
    install = Path(os.environ.get("VCINSTALLDIR", ""))
    sdk = Path(os.environ.get("WindowsSdkDir", ""))
    if (not all(p.is_absolute() and p.is_dir() for p in (vc, install, sdk))
            or vc.resolve() != (install / "Tools/MSVC" / package).resolve()
            or os.environ.get("VCToolsVersion", "").rstrip("\\/") != package
            or os.environ.get("WindowsSDKVersion", "").rstrip("\\/") != sdk_version):
        return None
    owned = vc / "bin/Hostx64/x64"
    tools = []
    for name in ("cl.exe", "link.exe"):
        selected = shutil.which(name)
        expected = owned / name
        if not selected or not expected.is_file() or Path(selected).resolve() != expected.resolve():
            return None
        tools.append(expected.resolve())
    # Check first-match build inputs using the existing SDK search rule.
    from ci.film_toolchain import SDK, sdk_file
    try:
        for name, spec in SDK.items():
            sdk_file(os.environ, sdk, sdk_version, name, *spec)
        for key, name, expected in (
            ("INCLUDE", "yvals_core.h", vc / "include/yvals_core.h"),
            ("INCLUDE", "vcruntime.h", vc / "include/vcruntime.h"),
            ("LIB", "libcmt.lib", vc / "lib/x64/libcmt.lib"),
            ("LIB", "libcpmt.lib", vc / "lib/x64/libcpmt.lib"),
        ):
            actual = next((Path(p.strip().strip('"')) / name
                           for p in os.environ[key].split(";")
                           if p.strip() and (Path(p.strip().strip('"')) / name).is_file()), None)
            if actual is None or actual.resolve() != expected.resolve() or not expected.is_file():
                return None
    except (OSError, KeyError, ValueError):
        return None
    return (tools[0], tools[1], pin["compiler_version"], pin["linker_version"],
            sdk_version, os.environ.get("INCLUDE"), os.environ.get("LIB"))


def _ci_shared_digest_binary() -> Path | None:
    """Only admit the exact current-attempt helper transferred by release_inputs."""
    raw, expected, source = (os.environ.get(name) for name in (
        "NW_CI_SHARED_DIGEST_HELPER", "NW_CI_SHARED_DIGEST_SHA256", "NW_CI_SHARED_DIGEST_SOURCE"))
    if not any((raw, expected, source)):
        return None
    if not raw or not expected or not source or not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise CompilerError("incomplete shared graph digest receipt")
    path = Path(raw)
    if (not path.is_absolute() or path.is_symlink() or not path.is_file() or
            hashlib.sha256(path.read_bytes()).hexdigest() != expected):
        raise CompilerError("shared graph digest helper SHA-256 mismatch")
    if (not re.fullmatch(r"[a-f0-9]{40}", source) or
            subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True).strip() != source):
        raise CompilerError("shared graph digest helper has foreign source")
    return path


def _probe_windows_nw02_banners(identity, *, command=None, cwd=None) -> bool:
    cl, link, cl_version, link_version, *_ = identity
    for phase, tool, version, help_option in (
            ("cl-banner", cl, cl_version, "/HELP"), ("link-banner", link, link_version, "/?")):
        if command is None:
            # Preserve the cached local/historical protocol and its bare tools.
            probe = subprocess.run([str(tool)], capture_output=True, text=True, errors="replace", timeout=30)
        else:
            # LINK /? may return LNK1100 after emitting its help/version.
            # Only that exact bounded read-only probe admits this status.
            probe = command(phase, [str(tool), help_option], cwd=cwd, timeout=30)
            if probe.returncode not in ((0, 1100) if phase == "link-banner" else (0,)):
                raise CompilerError(f"pinned MSVC {phase} command failed")
            if phase == "link-banner" and not re.search(
                    r"(?i)Incremental Linker Version\s+" + re.escape(version) + r"(?![\d.])",
                    probe.stdout + probe.stderr):
                return False
        if not re.search(r"(?<![\d.])" + re.escape(version) + r"(?![\d.])", probe.stdout + probe.stderr):
            return False
    return True


def _build_private_windows_nw02(identity, sources, root, *, shared=None, command=None):
    executable = root / "nw_graph_cli.exe"
    if shared is not None:
        shutil.copyfile(shared, executable)
        if hashlib.sha256(executable.read_bytes()).hexdigest() != os.environ["NW_CI_SHARED_DIGEST_SHA256"]:
            raise CompilerError("shared graph digest copy changed")
    else:
        def run(phase, argv):
            if command is None:
                return subprocess.run(argv, cwd=root, capture_output=True, text=True, errors="replace",
                                      timeout=120)
            return command(phase, argv, cwd=root, timeout=120)

        cl, link, *_ = identity
        # Compile and link explicitly with the admitted tools, never with an
        # ambient linker selected by the compiler driver.
        compiled = run("compile", [str(cl), "/nologo", "/c", "/std:c++20", "/EHsc", "/O2", "/MT",
                                   "/I", str(sources[0].parent), *map(str, sources)])
        if compiled.returncode:
            raise CompilerError("pinned MSVC could not compile NW-02 helper: " + compiled.stderr)
        linked = run("link", [str(link), "/NOLOGO", "/MACHINE:X64", f"/OUT:{executable}",
                              *[str(root / (source.stem + ".obj")) for source in sources]])
        if linked.returncode or not executable.is_file():
            raise CompilerError("pinned MSVC could not link NW-02 helper: " + linked.stderr)

    with _verified_nw02_executable(executable, root, command=command) as (_, digest):
        pass
    return executable, digest


def _prepare_hosted_windows_nw02_digest_binary(root, *, command):
    """Cold, owned build; never reuse an ambient cache or delete failed scratch.

    The caller owns checkout/clock validation and passes its scoped command
    boundary. Do not bind a failed predecessor into the local global cache.
    """
    if os.environ.get("NODEWERK_NW03_TEST_DIGEST") == "1":
        raise CompilerError("native CI requires the real NW-02 digest protocol")
    root = Path(root).absolute()
    if root.resolve() != root:
        raise CompilerError("linked hosted NW-02 predecessor directory")
    root.mkdir(exist_ok=False)
    identity = _active_windows_digest_tools()
    if identity is None or not _probe_windows_nw02_banners(identity, command=command, cwd=root):
        raise CompilerError("hosted NW-02 helper requires the exact pinned x64 MSVC toolchain")
    sources = _nw02_digest_sources()
    if not all(path.is_file() for path in sources):
        raise CompilerError("missing hosted NW-02 helper source")
    return _build_private_windows_nw02(identity, sources, root, command=command)


def _ensure_windows_nw02_digest_binary() -> Path | None:
    global _NW02_DIGEST_BINARY, _NW02_WINDOWS_ROOT, _NW02_WINDOWS_IDENTITY, _NW02_WINDOWS_SHA256
    if os.environ.get("NODEWERK_NW03_TEST_DIGEST") == "1" or _NW02_DIGEST_BINARY is False:
        return None
    with _NW02_WINDOWS_LOCK:
        identity = _active_windows_digest_tools()
        if identity is None:
            return None
        if _NW02_DIGEST_BINARY is not None:
            executable = _NW02_DIGEST_BINARY
            if (identity != _NW02_WINDOWS_IDENTITY or _NW02_WINDOWS_ROOT is None
                    or executable.is_symlink() or not executable.is_file()
                    or hashlib.sha256(executable.read_bytes()).hexdigest() != _NW02_WINDOWS_SHA256):
                raise CompilerError("stale or foreign private Windows NW-02 helper; enter the pinned build environment and restart the process")
            return executable
        if not _probe_windows_nw02_banners(identity):
            return None
        sources = _nw02_digest_sources()
        if not all(path.is_file() for path in sources):
            return None
        private = tempfile.TemporaryDirectory(prefix="nw03-nw02-windows-")
        root = Path(private.name).resolve()
        try:
            executable, digest = _build_private_windows_nw02(identity, sources, root, shared=_ci_shared_digest_binary())
        except BaseException:
            private.cleanup()
            raise
        _NW02_WINDOWS_ROOT = private
        _NW02_WINDOWS_IDENTITY = identity
        _NW02_WINDOWS_SHA256 = digest
        _NW02_DIGEST_BINARY = executable
        return executable


def _ensure_nw02_digest_binary() -> Path | None:
    """Build the authoritative NW-02 digest CLI once when a compiler exists."""
    global _NW02_DIGEST_BINARY
    if os.name == "nt":
        return _ensure_windows_nw02_digest_binary()
    if _NW02_DIGEST_BINARY is not None:
        return _NW02_DIGEST_BINARY or None  # type: ignore[return-value]
    compiler = _nw02_digest_compiler()
    sources = _nw02_digest_sources()
    if compiler is None or not all(path.is_file() for path in sources):
        _NW02_DIGEST_BINARY = False
        return None
    digest = hashlib.sha256()
    for source in sources:
        digest.update(source.read_bytes())
    output_dir = Path(tempfile.gettempdir()) / ("nw03-nw02-digest-" + digest.hexdigest()[:16])
    executable = output_dir / ("nw_graph_cli.exe" if os.name == "nt" else "nw_graph_cli")
    if not executable.is_file():
        output_dir.mkdir(parents=True, exist_ok=True)
        if not _compile_nw02_digest_binary(compiler, sources, executable):
            _NW02_DIGEST_BINARY = False
            return None
    _NW02_DIGEST_BINARY = executable
    return executable


@contextmanager
def _verified_nw02_executable(executable, root, *, expected_hash=None, command=None):
    """Admit an owned helper for this execution context; never use ambient tools."""
    if os.environ.get("NODEWERK_NW03_TEST_DIGEST") == "1":
        raise CompilerError("native CI requires the real NW-02 digest protocol")
    if (not executable.is_absolute() or not executable.resolve().is_relative_to(root)
            or executable.is_symlink() or not executable.is_file()):
        raise CompilerError("private NW-02 digest helper is unavailable")
    original = hashlib.sha256(executable.read_bytes()).hexdigest()
    if expected_hash is not None and original != expected_hash:
        raise CompilerError("private NW-02 digest helper SHA-256 mismatch")
    golden = json.loads((REPO_ROOT / "fixtures/graphs/golden-field-digests.json").read_bytes())
    args = [str(executable), "field-digest"]
    if command is None:
        probe = subprocess.run(args, cwd=root, capture_output=True, text=True, check=False, timeout=30)
    else:
        probe = command("golden", args, cwd=root, timeout=30)
    try:
        actual = json.loads(probe.stdout)
    except ValueError as exc:
        raise CompilerError("private NW-02 digest helper did not return golden field digests") from exc
    if probe.returncode != 0 or actual != golden:
        raise CompilerError("private NW-02 digest helper failed the NW-02 golden vector check")
    token = _PARALLEL_DIGEST_HELPER.set((executable, {}))
    try:
        yield executable, original
        if (executable.is_symlink() or not executable.is_file()
                or hashlib.sha256(executable.read_bytes()).hexdigest() != original):
            raise CompilerError("private NW-02 digest helper changed during execution")
    finally:
        _PARALLEL_DIGEST_HELPER.reset(token)


@contextmanager
def verified_parallel_digest_helper(build, *, temporary_root=None):
    """Compile and scope one real private NW-02 CLI for an offline CI workload."""
    if os.environ.get("NODEWERK_NW03_TEST_DIGEST") == "1":
        raise CompilerError("native CI requires the real NW-02 digest protocol")
    with tempfile.TemporaryDirectory(prefix="nw18-nw02-", dir=temporary_root) as directory:
        root = Path(directory).resolve()
        with _verified_nw02_executable(build(root), root) as evidence:
            yield evidence


@dataclass(frozen=True)
class _PortableDigestRuntime:
    """An explicitly admitted installed helper, never an ambient tool."""
    installed: Path
    executable: Path
    sha256: str
    golden: Path
    golden_sha256: str
    cache: dict[str, str] = field(default_factory=dict, compare=False)
    lock: Any = field(default_factory=Lock, compare=False)

    def verify(self):
        _reject_portable_digest_injection()
        _verify_portable_member(self.installed, self.sha256)
        _verify_portable_member(self.executable, self.sha256)
        _verify_portable_member(self.golden, self.golden_sha256)


def portable_digest_active() -> bool:
    return _PORTABLE_DIGEST_RUNTIME.get() is not None


def _reject_portable_digest_injection():
    if (os.environ.get("NODEWERK_NW03_TEST_DIGEST") is not None or
            any(name in os.environ for name in (
                "NW_CI_SHARED_DIGEST_HELPER", "NW_CI_SHARED_DIGEST_SHA256", "NW_CI_SHARED_DIGEST_SOURCE"))):
        raise CompilerError("portable Studio refuses test or CI helper injection")


def _verify_portable_member(path: Path, expected: str):
    if (not isinstance(expected, str) or re.fullmatch(r"[a-f0-9]{64}", expected) is None
            or not path.is_absolute() or path.resolve() != path or not path.is_file()
            or any(p.is_symlink() or getattr(p, "is_junction", lambda: False)()
                   for p in (path, *path.parents))):
        raise CompilerError("portable Studio helper/fixture path or digest is invalid")
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise CompilerError("portable Studio helper/fixture SHA-256 mismatch")


@contextmanager
def portable_digest_runtime(root: Path, record: dict, *, scratch_parent=None):
    """Admit a separately verified Studio manifest's canonical NW-02 member.

    The distribution verifier authenticates the manifest against its source
    and producer. This local runtime check is not a signature for the whole
    install. It deliberately does not require Git, MSVC, SDK, or PATH.
    All callers and GUI workers must drain before this scope exits.
    """
    if os.name != "nt" or portable_digest_active() or _PARALLEL_DIGEST_HELPER.get() is not None:
        raise CompilerError("portable Windows helper requires an independent runtime scope")
    _reject_portable_digest_injection()
    root = Path(root).absolute()
    if root.resolve() != root or root != REPO_ROOT or not root.is_dir():
        raise CompilerError("portable Studio runtime must use the exact installed root")
    if (not isinstance(record, dict)
            or set(record) != {"role", "source", "tree", "helper", "golden"}
            or record["role"] != "nw57.portable-digest.v1"
            or any(not isinstance(record[k], str) or re.fullmatch(r"[a-f0-9]{40}", record[k]) is None
                   for k in ("source", "tree"))):
        raise CompilerError("invalid portable Studio digest receipt")
    def member(key, expected_path):
        row = record[key]
        if (not isinstance(row, dict) or set(row) != {"path", "sha256"}
                or row["path"] != expected_path):
            raise CompilerError("invalid portable Studio digest member")
        path = root / expected_path
        _verify_portable_member(path, row["sha256"])
        return path, row["sha256"]
    installed, expected = member("helper", "bin/nw_graph_cli.exe")
    golden, golden_hash = member("golden", "fixtures/graphs/golden-field-digests.json")
    with tempfile.TemporaryDirectory(prefix="nw57-portable-digest-", dir=scratch_parent) as directory:
        private = Path(directory).resolve(strict=True)
        executable = private / installed.name
        shutil.copyfile(installed, executable)
        # Reuse the existing authoritative protocol probe, but do not expose
        # the hosted CI ContextVar as portable runtime admission.
        with _verified_nw02_executable(executable, private, expected_hash=expected):
            pass
        runtime = _PortableDigestRuntime(installed, executable, expected, golden, golden_hash)
        runtime.verify()
        binding = _PORTABLE_DIGEST_RUNTIME.set(runtime)
        try:
            yield
        finally:
            _PORTABLE_DIGEST_RUNTIME.reset(binding)
            with runtime.lock:
                runtime.verify()


def _native_nw02_digest(document: GraphDocument) -> str | None:
    portable = _PORTABLE_DIGEST_RUNTIME.get()
    if portable is not None:
        with portable.lock:
            portable.verify()  # Even a cache hit must not admit changed bytes.
            return _native_nw02_digest_impl(document, portable=portable)
    return _native_nw02_digest_impl(document)


def _native_nw02_digest_impl(document: GraphDocument, *, portable=None) -> str | None:
    source_text = _canonical_source_text(document)
    key = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
    scoped = _PARALLEL_DIGEST_HELPER.get()
    cache = portable.cache if portable is not None else (scoped[1] if scoped is not None else _NW02_DIGEST_CACHE)
    executable = portable.executable if portable is not None else (scoped[0] if scoped is not None else _ensure_nw02_digest_binary())
    if executable is None:
        return None
    cached = cache.get(key)
    if cached is not None:
        return cached
    temporary = None
    try:
        fd, raw_path = tempfile.mkstemp(
            prefix="nw02-digest-", suffix=".nwgraph",
            dir=executable.parent if portable is not None or scoped is not None or os.name == "nt" else None,
        )
        temporary = Path(raw_path)
        with os.fdopen(fd, "wb") as stream:
            stream.write(source_text.encode("utf-8"))
        process = subprocess.run(
            [str(executable), "digest", str(temporary)],
            capture_output=True,
            text=True,
            check=False,
            cwd=executable.parent if portable is not None or scoped is not None or os.name == "nt" else None,
            timeout=30,
        )
        if process.returncode != 0:
            try:
                response = json.loads(process.stdout)
            except ValueError:
                response = None
            rows = response.get("diagnostics") if isinstance(response, dict) else None
            if (isinstance(response, dict) and response.get("valid") is False
                    and isinstance(rows, list) and rows
                    and all(isinstance(row, dict) and isinstance(row.get("code"), str)
                            and isinstance(row.get("message"), str)
                            and row.get("severity") in {"error", "warning"} for row in rows)
                    and any(row["severity"] == "error" for row in rows)):
                diagnostics = []
                for row in rows:
                    linked = dict(row)
                    linked["category"] = "canonical_source_validation"
                    linked["source"] = {key: row.get(key, "" if key.endswith("_id") else 0)
                                        for key in ("node_id", "operator_id", "port_id", "line", "column")}
                    diagnostics.append(linked)
                raise CanonicalSourceRejected("NW-02 canonical source validation rejected the graph", diagnostics)
            raise CompilerError("NW-02 canonical helper returned a malformed rejection response")
        value = process.stdout.strip()
        if re.fullmatch(r"sha256:v1:[0-9a-f]{64}", value) is None:
            raise CompilerError("NW-02 canonical helper returned a malformed digest response")
        cache[key] = value
        return value
    except (OSError, subprocess.TimeoutExpired) as exc:
        if portable is not None:
            raise CompilerError("portable Studio native helper execution failed") from exc
        return None
    finally:
        if temporary is not None:
            try:
                temporary.unlink()
            except OSError:
                pass


def _validate_film_composition_params(node: GraphNode) -> list[dict[str, Any]]:
    rules = parameter_rules(node)
    values = dict(FILM_COMPOSITION_DEFAULTS.get(node.operator_id, {}))
    diagnostics: list[dict[str, Any]] = []

    def error(code: str, name: str, message: str) -> None:
        diagnostics.append(_diagnostic(code, message, node_id=node.node_id,
                                       operator_id=node.operator_id, port_id=name))

    for name in sorted(set(node.params) - set(rules) - {"__seed__"}):
        error("unknown_parameter", name, f"unknown composition parameter '{name}'")
    for name, rule in rules.items():
        tokens = node.params.get(name)
        if tokens is None:
            if not rule.get("optional"):
                error("missing_parameter", name, f"missing composition parameter '{name}'")
            continue
        kind = rule["kind"]
        if kind == "string":
            if len(tokens) != 1:
                error("invalid_parameter_type", name, f"expected one string value for '{name}'")
                continue
            value = tokens[0]
            if not value.strip(" \t\r\n\v\f"):
                error("invalid_parameter_value", name, "film composition text must not be empty")
                continue
            if name == "sha256" and not re.fullmatch(r"[0-9a-f]{64}", value):
                error("invalid_parameter_value", name, "film score SHA-256 must be 64 lowercase hexadecimal digits")
                continue
            if name == "glare":
                from film_glare_wire import parse
                try:
                    parse(value)
                except (TypeError, ValueError, ArithmeticError) as exc:
                    error("invalid_parameter_value",name,str(exc))
                    continue
        else:
            try:
                if len(tokens) != 1:
                    raise ValueError
                token = tokens[0]
                if kind == "int":
                    if not re.fullmatch(r"[+-]?[0-9]+", token):
                        raise ValueError
                    value = int(token, 10)
                    if not -(1 << 63) <= value < 1 << 63:
                        raise ValueError
                else:
                    if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", token):
                        raise ValueError
                    value = float(token)
            except (ValueError, OverflowError):
                error("invalid_parameter_type", name, f"expected one {kind} value for '{name}'")
                continue
            if kind == "float" and not math.isfinite(value):
                error("non_finite_parameter", name, f"parameter '{name}' must be finite")
                continue
            if not rule["min"] <= value <= rule["max"]:
                error("parameter_out_of_range", name, f"parameter '{name}' is outside its declared range")
                continue
        values[name] = value

    if "__seed__" in node.params and node.params["__seed__"] != ["none"]:
        error("unsupported_seed_behavior", "seed", "film composition values cannot be seeded")
    if diagnostics:
        return diagnostics
    if node.operator_id == "nw.film.clip" and values["local_start"] + values["duration"] > _MAX_FILM_ENDPOINT:
        error("invalid_parameter_value", "duration", "film clip local endpoint exceeds the tick range")
    elif node.operator_id == "nw.film.title":
        if values["begin"] >= values["end"]:
            error("invalid_parameter_value", "end", "film title end tick must follow its begin tick")
        if values["fade_in"] > values["fade_out"]:
            error("invalid_parameter_value", "fade_out", "film title fade-out must not precede fade-in")
    return diagnostics


def _validate_node_parameters(node: GraphNode) -> list[dict[str, Any]]:
    if node.operator_id in _frame_color_source.SPECS:
        try:
            _frame_color_source.values(node)
        except ValueError as exc:
            return [_diagnostic("invalid_frame_color_source", str(exc), node_id=node.node_id,
                                operator_id=node.operator_id)]
        return []
    if _retained_contract.work15_node(node):
        from nw06_work_chain15 import read_node as read
        try:
            read(node)
        except ValueError as exc:
            return [_diagnostic("invalid_retained_source", str(exc), node_id=node.node_id,
                                operator_id=node.operator_id)]
        return []
    if node.operator_id == _retained_contract.RAMP15:
        from nw06_ramp15 import read
        try:
            read(node)
        except ValueError as exc:
            return [_diagnostic("invalid_retained_source", str(exc), node_id=node.node_id,
                                operator_id=node.operator_id)]
        return []
    if node.operator_id in _retained_contract.RETAINED_OPERATORS:
        import nw06_retained
        try:
            nw06_retained.node_values(node)
            return []
        except (ValueError, TypeError, OverflowError) as exc:
            return [_diagnostic("invalid_retained_source", str(exc), node_id=node.node_id,
                                operator_id=node.operator_id)]
    if _raster_contract.is_raster_value(node):
        import nw06_raster
        try:
            nw06_raster.node_values(node)
            return []
        except (ValueError, TypeError, OverflowError) as exc:
            return [_diagnostic("invalid_raster_source", str(exc), node_id=node.node_id,
                                operator_id=node.operator_id)]
    if node.operator_id in FILM_COMPOSITION_OPERATORS:
        return _validate_film_composition_params(node)
    diagnostics: list[dict[str, Any]] = []
    rules = PARAM_RULES.get(node.operator_id, {})
    for name, rule in rules.items():
        tokens = _param_tokens(node, name)
        if not tokens:
            if rule.get("optional"):
                continue
            diagnostics.append(
                _diagnostic(
                    "missing_parameter",
                    f"node '{node.node_id}' is missing parameter '{name}'",
                    node_id=node.node_id,
                    operator_id=node.operator_id,
                    port_id=name,
                )
            )
            continue
        kind = rule["kind"]
        if rule.get("allow_identity") and tokens and tokens[0] == "identity":
            continue
        if kind == "enum":
            if tokens[0] not in rule["values"]:
                diagnostics.append(
                    _diagnostic(
                        "invalid_parameter_value",
                        f"parameter '{name}' value '{tokens[0]}' is not supported",
                        node_id=node.node_id,
                        operator_id=node.operator_id,
                        port_id=name,
                    )
                )
            continue
        if kind == "string":
            if node.operator_id=="nw.geom.section_loft" and name=="sections":
                import section_loft
                try:
                    raw=node.params.get(name,[])
                    if len(raw)!=1:raise ValueError("sections requires one quoted JSON table")
                    section_loft.parse(raw[0])
                except ValueError as exc:
                    diagnostics.append(_diagnostic("invalid_parameter_value",str(exc),
                        node_id=node.node_id,operator_id=node.operator_id,port_id=name))
            continue
        numeric_values: list[float] = []
        for token in tokens:
            value = _parse_numeric_token(token)
            if value is None:
                diagnostics.append(
                    _diagnostic(
                        "invalid_parameter_value",
                        f"parameter '{name}' has non-numeric value '{token}'",
                        node_id=node.node_id,
                        operator_id=node.operator_id,
                        port_id=name,
                    )
                )
                break
            if not math.isfinite(value):
                diagnostics.append(
                    _diagnostic(
                        "non_finite_parameter",
                        f"parameter '{name}' contains a non-finite value",
                        node_id=node.node_id,
                        operator_id=node.operator_id,
                        port_id=name,
                    )
                )
                break
            numeric_values.append(value)
        expected_width = {"float": 1, "int": 1, "vec2": 2, "vec3": 3, "vec4": 4, "mat4": 16}.get(kind)
        if expected_width is not None and len(numeric_values) != expected_width:
            diagnostics.append(
                _diagnostic(
                    "invalid_parameter_value",
                    f"parameter '{name}' has {len(numeric_values)} components, "
                    f"expected {expected_width}",
                    node_id=node.node_id,
                    operator_id=node.operator_id,
                    port_id=name,
                )
            )
        if kind == "int":
            for value in numeric_values:
                if not float(value).is_integer():
                    diagnostics.append(
                        _diagnostic(
                            "invalid_parameter_value",
                            f"parameter '{name}' must be an integer",
                            node_id=node.node_id,
                            operator_id=node.operator_id,
                            port_id=name,
                        )
                    )
                    break
        for value in numeric_values:
            if rule.get("clamp01"):
                continue
            if "min" in rule and value < rule["min"]:
                diagnostics.append(
                    _diagnostic(
                        "parameter_out_of_range",
                        f"parameter '{name}' value {value} is below {rule['min']}",
                        node_id=node.node_id,
                        operator_id=node.operator_id,
                        port_id=name,
                    )
                )
                break
            if "max" in rule and value > rule["max"]:
                diagnostics.append(
                    _diagnostic(
                        "parameter_out_of_range",
                        f"parameter '{name}' value {value} is above {rule['max']}",
                        node_id=node.node_id,
                        operator_id=node.operator_id,
                        port_id=name,
                    )
                )
                break

    if node.operator_id == "nw.texture.procedural":
        width_tokens = _param_tokens(node, "width")
        height_tokens = _param_tokens(node, "height")
        format_tokens = _param_tokens(node, "format")
        if width_tokens and height_tokens:
            width = _parse_numeric_token(width_tokens[0])
            height = _parse_numeric_token(height_tokens[0])
            format_name = format_tokens[0] if format_tokens else "r8g8b8a8_unorm"
            bytes_per_element = {"r8g8b8a8_unorm": 4, "rgba32f": 16}.get(format_name)
            if width is not None and height is not None and bytes_per_element is not None:
                if width > 8192 or height > 8192:
                    diagnostics.append(
                        _diagnostic(
                            "bounded_resource_exceeded",
                            f"texture dimensions {width}x{height} exceed 8192",
                            node_id=node.node_id,
                            operator_id=node.operator_id,
                        )
                    )
                elif width * height * bytes_per_element > 8192 * 8192 * 4:
                    diagnostics.append(
                        _diagnostic(
                            "bounded_resource_exceeded",
                            "texture byte budget exceeds the bounded 256 MiB descriptor",
                            node_id=node.node_id,
                            operator_id=node.operator_id,
                        )
                    )

    if node.operator_id == "nw.curve.keyframes":
        keys = " ".join(node.params.get("keys", []))
        valid = bool(keys.strip())
        if valid:
            for entry in keys.split(";"):
                if ":" not in entry:
                    valid = False
                    break
                time_text, value_text = entry.split(":", 1)
                time_value = _parse_numeric_token(time_text.strip())
                sample_value = _parse_numeric_token(value_text.strip())
                if (
                    time_value is None
                    or sample_value is None
                    or not math.isfinite(time_value)
                    or not math.isfinite(sample_value)
                ):
                    valid = False
                    break
        if not valid:
            diagnostics.append(
                _diagnostic(
                    "invalid_parameter_value",
                    "curve keys must be finite '<time>:<value>' entries",
                    node_id=node.node_id,
                    operator_id=node.operator_id,
                    port_id="keys",
                )
            )

    seed_tokens = node.params.get("__seed__", [])
    if seed_tokens:
        behavior = seed_tokens[0]
        allowed = SHADER_SEED_BEHAVIORS.get(node.operator_id)
        if behavior not in {"none", "explicit", "node-id", "derived", "derived-from-graph", "derived-from-upstream"}:
            diagnostics.append(
                _diagnostic(
                    "invalid_seed_source",
                    f"unknown seed behavior '{behavior}'",
                    node_id=node.node_id,
                    operator_id=node.operator_id,
                )
            )
        elif allowed is not None and behavior not in allowed:
            diagnostics.append(
                _diagnostic(
                    "unsupported_seed_behavior",
                    f"seed behavior '{behavior}' is not supported by {node.operator_id}",
                    node_id=node.node_id,
                    operator_id=node.operator_id,
                )
            )
        if behavior == "explicit" and len(seed_tokens) < 2:
            diagnostics.append(
                _diagnostic(
                    "missing_explicit_seed",
                    "explicit seed behavior requires a uint64 value",
                    node_id=node.node_id,
                    operator_id=node.operator_id,
                )
            )
        if behavior == "node-id" and len(seed_tokens) < 2:
            diagnostics.append(
                _diagnostic(
                    "invalid_seed_source",
                    "node-id seed behavior requires a node id",
                    node_id=node.node_id,
                    operator_id=node.operator_id,
                )
            )
    return diagnostics


NW09_STATE_TYPES = frozenset(
    {"nw.particles.v1", "nw.feedback.image.v1", "nw.feedback.scene_image.v1"}
)

# A History state type is bound to exactly one operator schema.  The operator
# and state type are both semantic content; a feedback-image layout on a
# particle operator (or the reverse) is never a valid declaration.
NW09_OPERATOR_STATE_TYPE = {
    "nw.particles.system": "nw.particles.v1",
    "nw.feedback.image": "nw.feedback.image.v1",
    "nw.feedback.scene_image": "nw.feedback.scene_image.v1",
}


def _validate_history_declaration(
    node: GraphNode,
) -> list[dict[str, Any]]:
    assert node.history is not None
    declaration = node.history
    diagnostics: list[dict[str, Any]] = []

    def error(code: str, message: str) -> None:
        diagnostics.append(
            _diagnostic(
                code,
                message,
                node_id=node.node_id,
                operator_id=node.operator_id,
            )
        )

    if declaration.state_type not in NW09_STATE_TYPES:
        error(
            "invalid_history_declaration",
            f"unknown History state type '{declaration.state_type}'",
        )
    expected_state_type = NW09_OPERATOR_STATE_TYPE.get(node.operator_id)
    if (
        expected_state_type is not None
        and declaration.state_type != expected_state_type
    ):
        error(
            "invalid_history_declaration",
            f"History state type '{declaration.state_type}' does not belong to "
            f"operator '{node.operator_id}' (expected '{expected_state_type}')",
        )
    if not declaration.initial_value.strip():
        error(
            "invalid_history_declaration",
            "History declaration requires a non-empty initial value",
        )
    if declaration.reset_policy not in NW09_RESET_POLICIES:
        error(
            "invalid_history_declaration",
            f"unknown History reset policy '{declaration.reset_policy}'",
        )
    if declaration.step_rate_hz != NW09_FIXED_STEP_HZ:
        error(
            "invalid_history_step_rate",
            "NW-09 History requires a fixed 120 Hz step rate",
        )
    if (
        declaration.step_rate_hz <= 0
        or NW09_TIMELINE_TICKS_PER_SECOND % declaration.step_rate_hz != 0
        or NW09_TIMELINE_TICKS_PER_SECOND // declaration.step_rate_hz != 400
    ):
        error(
            "invalid_history_step_rate",
            "History step rate must divide 48000 timeline ticks/second into "
            "exactly 400 ticks per simulation tick",
        )
    # A History node may not author the external previous-state port as an
    # ordinary graph edge.  The scheduler injects it.
    if "previous" in node.inputs:
        error(
            "ordinary_cycle",
            "History previous-tick state is an external scheduler input and "
            "must not be authored as an ordinary graph edge",
        )
    return diagnostics


def document_has_history(document: GraphDocument) -> bool:
    """True when the document declares any NW-09 temporal state."""

    return any(
        node.frequency == "history" or node.history is not None
        for node in document.nodes.values()
    )


def history_declarations(
    document: GraphDocument,
) -> dict[str, HistoryDeclaration]:
    """Return node-id -> declaration for every valid history node."""

    return {
        node_id: node.history
        for node_id, node in document.nodes.items()
        if node.frequency == "history" and node.history is not None
    }


def validate_graph_document(document: GraphDocument, *, _defer_source_admission=False) -> list[dict[str, Any]]:
    diagnostics: list[dict[str, Any]] = []
    try:
        normalise_nw06_settings(document.settings)
    except CompilerError as exc:
        diagnostics.extend(exc.diagnostics)
    if document.schema_version != 1:
        diagnostics.append(
            _diagnostic(
                "unknown_schema_version",
                f"unknown graph schema version {document.schema_version}",
            )
        )
        return diagnostics
    if not _is_wellformed_profile_id(document.profile_id):
        diagnostics.append(
            _diagnostic(
                "malformed_capability_profile",
                f"malformed capability-profile identity '{document.profile_id}'",
            )
        )
    elif document.profile_id != nwp_package.COMMON_PROFILE_ID:
        diagnostics.append(
            _diagnostic(
                "unknown_capability_profile",
                f"unknown capability-profile identity '{document.profile_id}'",
            )
        )
    if not _is_wellformed_digest(document.requirements_digest):
        diagnostics.append(
            _diagnostic(
                "malformed_capability_profile",
                "malformed capability-profile requirements digest",
            )
        )
    elif document.requirements_digest != nwp_package.COMMON_REQUIREMENTS_DIGEST:
        diagnostics.append(
            _diagnostic(
                "capability_profile_digest_mismatch",
                "capability-profile requirements digest does not match the common profile",
            )
        )
    if document.settings.get("shader_model") != "6_0":
        diagnostics.append(
            _diagnostic(
                "invalid_compiler_setting",
                f"unsupported shader_model '{document.settings.get('shader_model')}'",
            )
        )
    if document.settings.get("feature_level") != "12_0":
        diagnostics.append(
            _diagnostic(
                "invalid_compiler_setting",
                f"unsupported feature_level '{document.settings.get('feature_level')}'",
            )
        )
    if document.settings.get("shader_blob_policy") != "stable":
        diagnostics.append(
            _diagnostic(
                "invalid_compiler_setting",
                "shader_blob_policy must be 'stable'",
            )
        )

    frequency_rank = {
        "compile-time": 0,
        "initialization": 1,
        "history": 2,
        "frame": 3,
    }
    residency_rank = {"logical": 0, "cpu": 1, "gpu": 2, "readback": 3}
    for node in document.ordered_nodes():
        if node.operator_id not in KNOWN_OPERATORS:
            diagnostics.append(
                _diagnostic(
                    "unknown_operator",
                    f"unknown operator '{node.operator_id}'",
                    node_id=node.node_id,
                    operator_id=node.operator_id,
                )
            )
            continue
        retained_v2 = (node.version == _retained_contract.V2 and
                       node.operator_id in _retained_contract.V2_OPERATORS)
        retained_new = (node.version == _retained_contract.V3 and
                        node.operator_id in _retained_contract.V3_OPERATORS or
                        node.version == _retained_contract.V4 and
                        node.operator_id in _retained_contract.V4_OPERATORS or
                        node.version == _retained_contract.V5 and
                        node.operator_id in _retained_contract.V5_OPERATORS or
                        node.version == _retained_contract.V6 and
                        node.operator_id in _retained_contract.V6_OPERATORS or
                        node.version == _retained_contract.V7 and
                        node.operator_id in _retained_contract.V7_OPERATORS or
                        node.version == _retained_contract.V8 and
                        node.operator_id in _retained_contract.V8_OPERATORS or
                        node.version == _retained_contract.V9 and
                        node.operator_id in _retained_contract.V9_OPERATORS or
                        node.version == _retained_contract.V10 and
                        node.operator_id in _retained_contract.V10_OPERATORS or
                        node.version == _retained_contract.V11 and
                        node.operator_id in _retained_contract.V11_OPERATORS or
                        node.version in _retained_contract.COMPOSITION_VERSIONS and
                        node.operator_id in _retained_contract.V12_OPERATORS or
                        node.version == _retained_contract.V16 and
                        node.operator_id in _retained_contract.V16_OPERATORS)
        film_compose_version = (node.operator_id == FILM_COMPOSITION_ROOT
                                and node.version in FILM_COMPOSE_VERSIONS)
        if (node.version not in _raster_contract.OPERATOR_VERSIONS.get(node.operator_id, ("1.0.0",))
                and (node.operator_id, node.version) != (_retained_contract.RAMP15, "2.0.0")
                and not retained_v2 and not retained_new and not film_compose_version):
            diagnostics.append(
                _diagnostic(
                    "unknown_operator_version",
                    f"unknown operator version '{node.operator_key}'",
                    node_id=node.node_id,
                    operator_id=node.operator_id,
                )
            )
        if node.frequency == "history":
            if node.history is None:
                # Preserve the pre-NW-09 diagnostic for a bare
                # `frequency=history` declaration that provides no History
                # schema.  This is the historical invalid fixture.
                diagnostics.append(
                    _diagnostic(
                        "history_not_supported",
                        "history frequency requires an explicit History "
                        "declaration (state type, initial value, reset policy, "
                        "and fixed step rate)",
                        node_id=node.node_id,
                        operator_id=node.operator_id,
                    )
                )
            elif node.operator_id not in HISTORY_OPERATORS:
                diagnostics.append(
                    _diagnostic(
                        "unsupported_frequency",
                        f"operator '{node.operator_id}' has no History schema",
                        node_id=node.node_id,
                        operator_id=node.operator_id,
                    )
                )
            else:
                diagnostics.extend(_validate_history_declaration(node))
        elif node.frequency not in frequency_rank:
            diagnostics.append(
                _diagnostic(
                    "unsupported_frequency",
                    f"unsupported frequency '{node.frequency}'",
                    node_id=node.node_id,
                    operator_id=node.operator_id,
                )
            )
        elif node.history is not None:
            diagnostics.append(
                _diagnostic(
                    "invalid_history_declaration",
                    "a History declaration requires frequency=history",
                    node_id=node.node_id,
                    operator_id=node.operator_id,
                )
            )
        elif node.operator_id in FILM_COMPOSITION_OPERATORS and node.frequency != "initialization":
            diagnostics.append(_diagnostic(
                "unsupported_frequency", "film composition values run at initialization",
                node_id=node.node_id, operator_id=node.operator_id,
            ))
        if node.residency not in residency_rank or (
            node.operator_id in FILM_COMPOSITION_OPERATORS and node.residency != "logical"
        ):
            diagnostics.append(
                _diagnostic(
                    "invalid_residency",
                    f"invalid residency '{node.residency}'",
                    node_id=node.node_id,
                    operator_id=node.operator_id,
                )
            )
        if node.operator_id in SHADER_OPERATORS:
            if node.operator_id == "nw.shader.expr":
                expression_values = node.params.get("expression", [])
                expression = " ".join(expression_values)
                try:
                    parsed = nw03_oracle.parse_expression(expression)
                    _validate_declared_shader_operations(parsed, node.operator_id, node.node_id)
                except nw03_oracle.ExpressionError as exc:
                    diagnostics.append(
                        _diagnostic(
                            "invalid_expression",
                            str(exc),
                            node_id=node.node_id,
                            operator_id=node.operator_id,
                            port_id="expression",
                        )
                    )
        diagnostics.extend(_validate_node_parameters(node))
        input_specs = PORT_SPECS.get(node.operator_id, {}).get("inputs", {})
        if (node.operator_id, node.version) in _raster_contract.VERSIONED_OPERATORS:
            declared = _raster_contract.operator_spec(node)[2]
            input_specs = {name: (typ, 1, residency) for name, (typ, residency) in declared.items()}
        if retained_v2 or retained_new:
            declared = _retained_contract.operator_specs(node.version)[node.operator_id][2]
            input_specs = {name: (typ, 1, residency) for name, (typ, residency) in declared.items()}
        required_inputs = set(input_specs)
        required_inputs.difference_update(_raster_contract.optional_inputs(node))
        retained_optional = (_retained_contract.V16_OPTIONAL_INPUTS if node.version == _retained_contract.V16 else
                             _retained_contract.V12_OPTIONAL_INPUTS if node.version in _retained_contract.COMPOSITION_VERSIONS else
                             _retained_contract.V10_OPTIONAL_INPUTS if node.version == _retained_contract.V10 else
                             _retained_contract.V5_OPTIONAL_INPUTS if node.version in (_retained_contract.V5, _retained_contract.V6, _retained_contract.V7) else
                             {} if node.version == _retained_contract.V3 else
                             _retained_contract.V2_OPTIONAL_INPUTS if retained_v2 or node.version in (_retained_contract.V4, _retained_contract.V8, _retained_contract.V9)
                             else _retained_contract.OPTIONAL_INPUTS)
        required_inputs.difference_update(retained_optional.get(node.operator_id, ()))
        if node.operator_id == FILM_COMPOSITION_ROOT:
            required_inputs.discard("coda")  # score-end is an ordinary film ending
        for missing in sorted(required_inputs - set(node.inputs)):
            diagnostics.append(
                _diagnostic(
                    "missing_input_port",
                    f"node '{node.node_id}' is missing input port '{missing}'",
                    node_id=node.node_id,
                    operator_id=node.operator_id,
                    port_id=missing,
                )
            )
        for port, (source_node, source_port) in node.inputs.items():
            if (input_specs or node.operator_id in FILM_COMPOSITION_OPERATORS or
                    (node.operator_id, node.version) in _raster_contract.VERSIONED_OPERATORS) and port not in input_specs:
                diagnostics.append(
                    _diagnostic(
                        "unknown_input_port",
                        f"node '{node.node_id}' has no input port '{port}'",
                        node_id=node.node_id,
                        operator_id=node.operator_id,
                        port_id=port,
                    )
                )
            if source_node not in document.nodes:
                diagnostics.append(
                    _diagnostic(
                        "unknown_input_node",
                        f"input '{port}' references unknown node '{source_node}'",
                        node_id=node.node_id,
                        operator_id=node.operator_id,
                        port_id=port,
                    )
                )
                continue
            source = document.nodes[source_node]
            allowed_ports = set(
                PORT_SPECS.get(source.operator_id, {}).get("outputs", {})
            )
            if not allowed_ports:
                allowed_ports = OUTPUT_PORTS.get(source.operator_id)
            if allowed_ports is not None and source_port not in allowed_ports:
                diagnostics.append(
                    _diagnostic(
                        "unknown_output_port",
                        f"input '{port}' references unknown output port "
                        f"'{source_node}.{source_port}'",
                        node_id=node.node_id,
                        operator_id=node.operator_id,
                        port_id=port,
                    )
                )
            if (
                source.frequency in frequency_rank
                and node.frequency in frequency_rank
                and frequency_rank[source.frequency] > frequency_rank[node.frequency]
                and not (node.operator_id == "nw.feedback.scene_image"
                         and source.operator_id == "nw.render.film_frame"
                         and node.frequency == "history" and source.frequency == "frame")
            ):
                diagnostics.append(
                    _diagnostic(
                        "frequency_transition",
                        f"node '{node.node_id}' runs earlier than upstream '{source_node}'",
                        node_id=node.node_id,
                        operator_id=node.operator_id,
                        port_id=port,
                    )
                )
            output_spec = (
                PORT_SPECS.get(source.operator_id, {})
                .get("outputs", {})
                .get(source_port)
            )
            input_spec = input_specs.get(port)
            if output_spec and input_spec:
                source_type, source_dimension, source_residency = output_spec
                expected_type, expected_dimension, expected_residency = input_spec
                both_vectors = source_type.startswith("vec") and expected_type.startswith(
                    "vec"
                )
                if both_vectors and source_dimension != expected_dimension:
                    diagnostics.append(
                        _diagnostic(
                            "port_dimension_mismatch",
                            f"input '{port}' expects dimension {expected_dimension}, "
                            f"got {source_dimension}",
                            node_id=node.node_id,
                            operator_id=node.operator_id,
                            port_id=port,
                        )
                    )
                elif source_type != expected_type:
                    diagnostics.append(
                        _diagnostic(
                            "port_type_mismatch",
                            f"input '{port}' expects {expected_type}, got {source_type} "
                            f"from '{source_node}.{source_port}'",
                            node_id=node.node_id,
                            operator_id=node.operator_id,
                            port_id=port,
                        )
                    )
                elif source_dimension != expected_dimension:
                    diagnostics.append(
                        _diagnostic(
                            "port_dimension_mismatch",
                            f"input '{port}' expects dimension {expected_dimension}, "
                            f"got {source_dimension}",
                            node_id=node.node_id,
                            operator_id=node.operator_id,
                            port_id=port,
                        )
                    )
                if source_residency == "gpu" and expected_residency == "cpu":
                    diagnostics.append(
                        _diagnostic(
                            "implicit_readback",
                            f"input '{port}' consumes GPU residency without an explicit "
                            "readback/passthrough node",
                            node_id=node.node_id,
                            operator_id=node.operator_id,
                            port_id=port,
                        )
                    )
                elif source_residency == "logical" and expected_residency == "gpu":
                    diagnostics.append(
                        _diagnostic(
                            "implicit_upload",
                            f"input '{port}' consumes a logical recipe without an explicit upload",
                            node_id=node.node_id,
                            operator_id=node.operator_id,
                            port_id=port,
                        )
                    )

    # Ordinary cycle detection and topological order.
    visited: dict[str, int] = {}

    def visit(node_id: str, path: list[str]) -> None:
        state = visited.get(node_id, 0)
        if state == 2:
            return
        if state == 1:
            cycle = " -> ".join(path + [node_id])
            diagnostics.append(
                _diagnostic(
                    "ordinary_cycle",
                    f"ordinary graph cycle detected: {cycle}",
                    node_id=node_id,
                )
            )
            return
        visited[node_id] = 1
        node = document.nodes.get(node_id)
        if node is not None:
            for source_node, _source_port in node.inputs.values():
                if source_node in document.nodes:
                    visit(source_node, path + [node_id])
        visited[node_id] = 2

    for node_id in document.nodes:
        visit(node_id, [])
    if any(n.operator_id == "nw.mesh.assembly" and n.version == "3.0.0" for n in document.nodes.values()):
        if not any(n.operator_id == "nw.render.retained_passes" and n.version in ("7.0.0", "10.0.0", "12.0.0", "13.0.0", "14.0.0", "15.0.0")
                   for n in document.nodes.values()):
            diagnostics.append(_diagnostic("invalid_retained_source", "assembly v3 requires retained_passes v7"))
    if any(n.operator_id == "nw.mesh.assembly" and n.version == "4.0.0" for n in document.nodes.values()):
        if not any(n.operator_id == "nw.render.retained_passes" and n.version == "10.0.0"
                   for n in document.nodes.values()):
            diagnostics.append(_diagnostic("invalid_retained_source", "assembly v4 requires retained_passes v10"))
    if any(n.operator_id == "nw.mesh.assembly" and n.version == "5.0.0" for n in document.nodes.values()):
        if not any(n.operator_id == "nw.render.retained_passes" and n.version in ("11.0.0", "12.0.0", "13.0.0", "14.0.0", "15.0.0")
                   for n in document.nodes.values()):
            diagnostics.append(_diagnostic("invalid_retained_source", "assembly v5 requires retained_passes v11"))
    # affine@2 is a CPU recipe for the explicit retained@5/@6/@7 closure. Merely
    # admitting its registry version must not widen old instance consumers.
    if any(n.operator_id == "nw.scene.affine" and n.version == "2.0.0" for n in document.nodes.values()):
        if not any(n.operator_id == "nw.render.retained_passes" and n.version in ("5.0.0", "6.0.0", "7.0.0", "10.0.0", "11.0.0", "12.0.0", "13.0.0", "14.0.0", "15.0.0")
                   for n in document.nodes.values()):
            diagnostics.append(_diagnostic("invalid_retained_source", "affine v2 requires retained_passes v5, v6 or v7"))
    if any(n.operator_id == "nw.scene.affine" and n.version == "4.0.0" for n in document.nodes.values()):
        if not any(n.operator_id == "nw.render.retained_passes" and n.version in ("13.0.0","14.0.0", "15.0.0")
                   for n in document.nodes.values()):
            diagnostics.append(_diagnostic("invalid_retained_source", "affine v4 requires retained_passes v13 model ownership"))
    if any(n.operator_id=='nw.mesh.subdivided_shell' or
           (n.operator_id=='nw.texture.channels15' and n.version=='3.0.0') for n in document.nodes.values()):
        if not any(n.operator_id=='nw.render.retained_passes' and n.version in ('14.0.0', '15.0.0', _retained_contract.V16) for n in document.nodes.values()):
            diagnostics.append(_diagnostic('invalid_retained_source','subdivided shell and ordered Dots require retained_passes v14 or v15 ownership'))
    if any((n.operator_id, n.version) in (("nw.mesh.assembly", "6.0.0"), ("nw.texture.channels15", "4.0.0"))
           for n in document.nodes.values()):
        if not any(n.operator_id in _retained_contract.V16_OPERATORS and n.version == _retained_contract.V16
                   for n in document.nodes.values()):
            diagnostics.append(_diagnostic("invalid_retained_source", "procedural geometry and ordered images require retained_passes v16 ownership"))
    # Source ownership is not one of the expensive semantic checks deferred by
    # catalog discovery. The RDL3 reader repeats it for direct lowering.
    if any(n.operator_id == _retained_contract.RAMP15 for n in document.nodes.values()):
        from nw06_ramp15 import owned_source
        try:
            owned_source(document)
        except ValueError as exc:
            diagnostics.append(_diagnostic("invalid_retained_source", str(exc),
                                           operator_id=_retained_contract.RAMP15))
    if any(_retained_contract.work15_node(n) for n in document.nodes.values()):
        from nw06_work_chain15 import owned_source
        try:
            owned_source(document)
        except ValueError as exc:
            diagnostics.append(_diagnostic("invalid_retained_source", str(exc)))
    # Internal catalog scanning still validates graph records and ports, but
    # defers source consumers which can materialize geometry. All ordinary
    # parse/validate callers retain full admission by default; the actual
    # composition/leaf lowering performs it after complete reservation.
    if not _defer_source_admission and not diagnostics and any(n.operator_id=="nw.geom.section_loft" for n in document.nodes.values()):
        import nw13_film
        for n in document.nodes.values():
            if n.operator_id=="nw.shader.film":
                try:nw13_film.section_scene_inputs(document,n)
                except (ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError) as exc:
                    diagnostics.append(_diagnostic("invalid_geometry_precision",str(exc),node_id=n.node_id,
                                                   operator_id=n.operator_id,port_id="geometry"))
    if not diagnostics and _frame_color_source.marked(document):
        try:
            _frame_color_source.read(document)
        except ValueError as exc:
            diagnostics.append(_diagnostic("invalid_frame_color_source", str(exc)))
    if (not _defer_source_admission and not diagnostics and any(_raster_contract.is_raster_value(n) for n in document.nodes.values())
            and not any(n.operator_id in _retained_contract.RENDER_OPERATORS for n in document.nodes.values())):
        import nw06_raster
        try:
            nw06_raster.read(document)
        except (ValueError, TypeError, KeyError, IndexError, OverflowError) as exc:
            diagnostics.append(_diagnostic("invalid_raster_source", str(exc)))
    if not _defer_source_admission and not diagnostics and any(n.operator_id in _retained_contract.RETAINED_OPERATORS for n in document.nodes.values()):
        import nw06_retained
        try:
            nw06_retained.read(document)
        except (ValueError, TypeError, KeyError, IndexError, OverflowError) as exc:
            diagnostics.append(_diagnostic("invalid_retained_source", str(exc)))
    return diagnostics


def _validate_declared_shader_operations(
    expression: nw03_oracle.Expression,
    operator_id: str,
    node_id: str,
) -> None:
    allowed = SHADER_OPERATIONS.get(operator_id, set())
    for node in nw03_oracle.expression_nodes(expression):
        if isinstance(node, nw03_oracle.Call) and node.name not in allowed:
            raise nw03_oracle.ExpressionError(
                f"shader expression uses operation '{node.name}' not declared by "
                f"{operator_id}"
            )
        if isinstance(node, nw03_oracle.Variable) and node.name not in allowed:
            raise nw03_oracle.ExpressionError(
                f"shader expression uses identifier '{node.name}' not declared by "
                f"{operator_id}"
            )


def load_graph(path: str | os.PathLike[str]) -> GraphDocument:
    path = Path(path)
    try:
        source_bytes = path.read_bytes()
        text = source_bytes.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CompilerError(f"cannot read graph '{path}': {exc}") from exc
    document, diagnostics = parse_graph_text(text, source_name=str(path))
    if document is None:
        raise CompilerError(
            f"graph '{path}' is invalid",
            [item for item in diagnostics if item.get("severity") == "error"],
        )
    errors = [item for item in diagnostics if item.get("severity") == "error"]
    if errors:
        raise CompilerError(f"graph '{path}' is invalid", errors)
    return document


# ---------------------------------------------------------------------------
# ShaderExpr lowering and fused HLSL emission
# ---------------------------------------------------------------------------


_GENERATED_SOURCE_BUDGET = ContextVar("nw03-generated-source-budget", default=None)


def generated_source_bytes(source: str) -> int:
    """Count UTF-8 bytes without allocating a second full source buffer."""
    if source.isascii():
        return len(source)
    return sum(len(source[i:i+4096].encode("utf-8")) for i in range(0, len(source), 4096))


@contextmanager
def generated_source_budget(byte_limit: int, label: str):
    """Opt-in finite construction budget, including intermediate role copies.

    An inactive scope preserves the historical compiler behavior. Every new
    GeneratedShader, including replace() of a shared HLSL string, is charged;
    this conservative construction sum bounds retained child source strings.
    The caller separately admits the final role catalog before global append.
    """
    if type(byte_limit) is not int or byte_limit <= 0 or _GENERATED_SOURCE_BUDGET.get() is not None:
        raise CompilerError("invalid or nested generated-source construction budget")
    budget = {"limit": byte_limit, "bytes": 0, "roles": 0, "label": label}
    token = _GENERATED_SOURCE_BUDGET.set(budget)
    try:
        yield budget
    finally:
        _GENERATED_SOURCE_BUDGET.reset(token)


@dataclass(frozen=True)
class GeneratedShader:
    specialization_id: str
    entry_point: str
    target: str
    family: str
    hlsl: str
    source_map: tuple[dict[str, Any], ...]
    root_expression: str
    root_node_ids: tuple[str, ...]
    thread_group: tuple[int, int, int] = THREAD_GROUP
    execution_root: str = ""
    execution_order: int = 0
    output_region: int = 0
    region_count: int = 1
    unfused: bool = False

    def __post_init__(self):
        budget = _GENERATED_SOURCE_BUDGET.get()
        if budget is not None:
            size = generated_source_bytes(self.hlsl)
            if size > budget["limit"] - budget["bytes"]:
                raise CompilerError(f'{budget["label"]}: transient source construction exceeds {budget["limit"]} bytes')
            budget["bytes"] += size
            budget["roles"] += 1

    @property
    def hlsl_sha256(self) -> str:
        return sha256_hex(self.hlsl.encode("utf-8"))

    @property
    def specialization_key(self) -> str:
        return sha256_hex(
            nwp_package.canonical_json_bytes(
                {
                    "entry": self.entry_point,
                    "target": self.target,
                    "family": self.family,
                    "hlsl_sha256": self.hlsl_sha256,
                    "thread_group": list(self.thread_group),
                }
            )
        )


def _shader_expression_text(document: GraphDocument, node: GraphNode) -> str:
    if node.operator_id in {"nw.shader.expr"}:
        return " ".join(node.params.get("expression", []))
    if node.operator_id == "nw.shader.vec4_const":
        values: list[str] = []
        for token in node.params.get("value", []):
            values.extend(part for part in re.split(r"[,\s]+", token) if part)
        values = values[:4]
        while len(values) < 4:
            values.append("0.0")
        return "vec4(" + ", ".join(values) + ")"
    if node.operator_id in {"nw.shader.add", "nw.shader.mul", "nw.shader.mix"}:
        required = ("a", "b")
        parts: list[str] = []
        for port in required:
            connection = node.inputs.get(port)
            if connection is None:
                raise CompilerError(
                    f"shader node '{node.node_id}' is missing input '{port}'"
                )
            source_node, _source_port = connection
            source = document.nodes.get(source_node)
            if source is None:
                raise CompilerError(
                    f"shader node '{node.node_id}' references unknown node '{source_node}'"
                )
            if source.selected_outputs and _source_port not in source.selected_outputs:
                raise CompilerError(
                    f"shader node '{node.node_id}' reads dead output port "
                    f"'{source_node}.{_source_port}'"
                )
            parts.append(_shader_expression_text(document, source))
        if node.operator_id == "nw.shader.add":
            return f"({parts[0]} + {parts[1]})"
        if node.operator_id == "nw.shader.mul":
            return f"({parts[0]} * {parts[1]})"
        factor = node.params.get("factor", ["0.5"])
        return f"mix({parts[0]}, {parts[1]}, {' '.join(factor)})"
    raise CompilerError(
        f"node '{node.node_id}' ({node.operator_id}) is not a ShaderExpr producer"
    )


def _reachable_shader_roots(document: GraphDocument) -> list[GraphNode]:
    # Entry points are shader inputs of reachable GPU passes.  A ShaderExpr
    # that is not consumed by any GPU pass is not emitted when the graph has an
    # explicit render path; standalone authoring-expression documents (no GPU
    # pass) use their terminal ShaderExpr nodes as entry points instead.
    gpu_roots: list[GraphNode] = []
    for node in sorted(document.nodes.values(), key=lambda item: item.node_id):
        if not node.operator_id.startswith("nw.render."):
            continue
        connection = node.inputs.get("shader")
        if connection is None:
            continue
        source_node, _source_port = connection
        source = document.nodes.get(source_node)
        if (
            source is not None
            and source.node_id not in {item.node_id for item in gpu_roots}
            and (
                not source.selected_outputs
                or _source_port in source.selected_outputs
            )
        ):
            gpu_roots.append(source)
    if gpu_roots:
        return [node for node in gpu_roots if node.operator_id in SHADER_OPERATORS]

    consumers: dict[str, list[str]] = {node_id: [] for node_id in document.nodes}
    for node in document.nodes.values():
        for source_node, _source_port in node.inputs.values():
            if source_node in consumers:
                consumers[source_node].append(node.node_id)

    roots: list[GraphNode] = []
    seen: set[str] = set()
    for node in sorted(document.nodes.values(), key=lambda item: item.node_id):
        if node.operator_id not in SHADER_OPERATORS:
            continue
        # A shader expression is a root when consumed by a GPU pass or when no
        # downstream shader composition consumes it (standalone authoring
        # expression).  Nodes only used by another shader node remain part of
        # that fused expression.
        is_consumed_by_shader = any(
            document.nodes[consumer].operator_id in SHADER_OPERATORS
            for consumer in consumers.get(node.node_id, [])
        )
        if is_consumed_by_shader:
            continue
        if node.selected_outputs and "out" not in node.selected_outputs:
            continue
        if node.node_id not in seen:
            roots.append(node)
            seen.add(node.node_id)
    return roots


def _shader_dependencies(document: GraphDocument, root: GraphNode) -> set[str]:
    reachable: set[str] = set()

    def visit(node_id: str) -> None:
        if node_id in reachable:
            return
        reachable.add(node_id)
        node = document.nodes.get(node_id)
        if node is None:
            return
        for source_node, _source_port in node.inputs.values():
            visit(source_node)

    visit(root.node_id)
    return reachable


def _lower_film_shader(document, root, entry_point, target, thread_group, dispatch_groups,
                       image_width, image_height, composition_extent=None, *, portable_scene=False,
                       point_shadow_primary=True):
    import nw13_film
    dependencies = tuple(sorted(_shader_dependencies(document, root)))
    try:
        hlsl = nw13_film.emit(
            document, root, entry_point=entry_point, thread_group=thread_group,
            dispatch_groups=dispatch_groups, width=image_width, height=image_height,
            composition_extent=composition_extent, portable_scene=portable_scene,
            point_shadow_primary=point_shadow_primary,
        )
        source_settings = nw13_film.parse_production(root.params["production"][0])
        feature = next((key for key in nw13_film.common_keys(source_settings) if key in source_settings),None)
        if feature is not None:
            nw13_film.film_point_shadow_casters.compile_options(
                optimization=document.settings.get("optimization", "O2"), target=target, feature=feature)
        if nw13_film.film_convex_fields.KEY in source_settings:
            nw13_film.film_convex_fields.compile_options(
                optimization=document.settings.get("optimization", "O2"), target=target)
        if target != SHADER_TARGET and nw13_film.film_projected_surface_hlsl.MARKER in hlsl:
            raise ValueError("projected_surface fields require the Common cs_6_0 film target")
        if target != SHADER_TARGET and (
            nw13_film.film_solid_surface.MARKER in hlsl
            or nw13_film.film_solid_surface.POSTLIGHT_MARKER in hlsl
            or nw13_film.film_solid_surface.ROUNDED_RECT_MARKER in hlsl
        ):
            raise ValueError("solid-surface fields require the Common cs_6_0 film target")
        if target != SHADER_TARGET and nw13_film.film_screen_layers_hlsl.MARKER in hlsl:
            raise ValueError("screen_layers requires the Common cs_6_0 film target")
    except (KeyError, ValueError, TypeError, OSError) as error:
        diagnostics = getattr(error, "diagnostics", []) or [
            _diagnostic("invalid_film", str(error), node_id=root.node_id, operator_id=root.operator_id)
        ]
        raise CompilerError(f"film node {root.node_id}: {error}", diagnostics) from error
    return GeneratedShader(
        specialization_id=root.node_id, entry_point=entry_point, target=target,
        family=PASS_FAMILY, hlsl=hlsl, source_map=(), root_expression="",
        root_node_ids=dependencies, thread_group=nw13_film.THREAD_GROUP, execution_root=root.node_id,
    )


def lower_to_fused_hlsl(
    document: GraphDocument,
    *,
    target: str = SHADER_TARGET,
    entry_point: str = ENTRY_POINT,
    thread_group: tuple[int, int, int] | None = None,
    dispatch_groups: tuple[int, int, int] | None = None,
    image_width: int | None = None,
    image_height: int | None = None,
    composition_extent: tuple[int, int] | None = None,
    portable_scene: bool = False,
    point_shadow_primary: bool = True,
) -> tuple[list[GeneratedShader], list[dict[str, Any]]]:
    """Lower shader roots; whole-film export selects its bounds topology policy."""
    diagnostics: list[dict[str, Any]] = []
    roots = _reachable_shader_roots(document)
    if not roots:
        diagnostics.append(
            _diagnostic(
                "missing_implementation",
                "graph has no reachable ShaderExpr producer",
            )
        )
        return [], diagnostics

    generated: list[GeneratedShader] = []
    seen_keys: set[str] = set()
    shader_threads = THREAD_GROUP if thread_group is None else thread_group
    shader_dispatch = DISPATCH_GROUPS if dispatch_groups is None else dispatch_groups
    for root in roots:
        if root.operator_id == "nw.shader.film":
            try:
                generated.append(_lower_film_shader(
                    document, root, entry_point, target, thread_group, dispatch_groups,
                    image_width, image_height, composition_extent, portable_scene=portable_scene,
                    point_shadow_primary=point_shadow_primary,
                ))
            except CompilerError as error:
                diagnostics.extend(error.diagnostics)
            continue
        try:
            expression_text = _shader_expression_text(document, root)
            parsed = nw03_oracle.parse_expression(expression_text)
            hlsl_expression = nw03_oracle.lower_to_hlsl(parsed)
        except (CompilerError, nw03_oracle.ExpressionError) as exc:
            diagnostics.append(
                _diagnostic(
                    "invalid_expression",
                    str(exc),
                    node_id=root.node_id,
                    operator_id=root.operator_id,
                    port_id="expression",
                )
            )
            continue

        dependency_ids = sorted(_shader_dependencies(document, root))
        hlsl, source_map = _emit_compute_hlsl(
            hlsl_expression,
            dependency_ids,
            thread_group=shader_threads,
            dispatch_groups=shader_dispatch,
            entry_point=entry_point,
            image_width=image_width,
            image_height=image_height,
        )
        candidate = GeneratedShader(
            specialization_id=root.node_id,
            entry_point=entry_point,
            target=target,
            family=PASS_FAMILY,
            hlsl=hlsl,
            source_map=tuple(source_map),
            root_expression=expression_text,
            root_node_ids=tuple(dependency_ids),
            thread_group=shader_threads,
            execution_root=root.node_id,
        )
        if candidate.specialization_key in seen_keys:
            continue
        seen_keys.add(candidate.specialization_key)
        generated.append(candidate)
    return generated, diagnostics


def _shader_topological_members(
    document: GraphDocument, root: GraphNode
) -> list[GraphNode]:
    order: list[GraphNode] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: GraphNode) -> None:
        if node.node_id in visited:
            return
        if node.node_id in visiting:
            raise CompilerError(
                f"cycle detected while lowering shader node '{node.node_id}'"
            )
        visiting.add(node.node_id)
        for port in sorted(node.inputs):
            source_id, source_port = node.inputs[port]
            source = document.nodes.get(source_id)
            if source is None:
                raise CompilerError(
                    f"shader node '{node.node_id}' references unknown node "
                    f"'{source_id}'"
                )
            if source.operator_id not in SHADER_OPERATORS:
                raise CompilerError(
                    f"shader node '{node.node_id}' input '{port}' references "
                    f"non-shader producer '{source_id}'"
                )
            if source.selected_outputs and source_port not in source.selected_outputs:
                raise CompilerError(
                    f"shader node '{node.node_id}' reads dead output port "
                    f"'{source_id}.{source_port}'"
                )
            visit(source)
        visiting.remove(node.node_id)
        visited.add(node.node_id)
        order.append(node)

    visit(root)
    return order


def _texture_binding_hlsl() -> list[str]:
    """HLSL declarations for the fixed fullscreen SRV binding at t0."""
    return [
        "Texture2D<float4> nw_input : register(t0);",
        "float4 nw_texture2d(float2 nw_uv) {",
        "    uint nw_width = 0u;",
        "    uint nw_height = 0u;",
        "    nw_input.GetDimensions(nw_width, nw_height);",
        "    if (nw_width == 0u || nw_height == 0u) return float4(0.0, 0.0, 0.0, 0.0);",
        "    float2 nw_clamped_uv = saturate(nw_uv);",
        "    uint nw_x = min((uint)(nw_clamped_uv.x * (float)nw_width), nw_width - 1u);",
        "    uint nw_y = min((uint)(nw_clamped_uv.y * (float)nw_height), nw_height - 1u);",
        "    return nw_input.Load(int3(nw_x, nw_y, 0));",
        "}",
    ]


def _emit_unfused_compute_hlsl(
    document: GraphDocument,
    node: GraphNode,
    *,
    region_by_node: dict[str, int],
    region_count: int,
    thread_group: tuple[int, int, int],
    dispatch_groups: tuple[int, int, int],
    entry_point: str,
    image_width: int | None = None,
    image_height: int | None = None,
    sample_texture: bool = False,
) -> tuple[str, list[dict[str, Any]], str]:
    group_x, group_y, group_z = thread_group
    dispatch_x, dispatch_y, dispatch_z = dispatch_groups
    width = image_width or group_x * dispatch_x
    height = image_height or group_y * dispatch_y
    plane_elements = width * height * max(1, dispatch_z)
    output_region = region_by_node[node.node_id]
    output_base = output_region * plane_elements

    expression_text = ""
    prelude: list[str] = []
    if node.operator_id in {"nw.shader.expr", "nw.shader.vec4_const"}:
        expression_text = _shader_expression_text(document, node)
        parsed = nw03_oracle.parse_expression(expression_text)
        hlsl_expression = nw03_oracle.lower_to_hlsl(
            parsed,
            texture_function="nw_texture2d" if sample_texture else None,
        )
    elif node.operator_id in {"nw.shader.add", "nw.shader.mul", "nw.shader.mix"}:
        values: dict[str, str] = {}
        for port, local_name in (("a", "nw_a"), ("b", "nw_b")):
            connection = node.inputs.get(port)
            if connection is None:
                raise CompilerError(
                    f"shader node '{node.node_id}' is missing input '{port}'"
                )
            source_id, _source_port = connection
            if source_id not in region_by_node:
                raise CompilerError(
                    f"shader node '{node.node_id}' input '{port}' has no "
                    f"unfused storage region"
                )
            source_base = region_by_node[source_id] * plane_elements
            prelude.append(
                f"    float4 {local_name} = asfloat(nw_output.Load4("
                f"({source_base}u + nw_index) * 16u));"
            )
            values[port] = local_name
        if node.operator_id == "nw.shader.add":
            hlsl_expression = f"({values['a']} + {values['b']})"
        elif node.operator_id == "nw.shader.mul":
            hlsl_expression = f"({values['a']} * {values['b']})"
        else:
            factor_text = " ".join(node.params.get("factor", ["0.5"]))
            try:
                factor = float(factor_text)
            except ValueError as exc:
                raise CompilerError(
                    f"shader mix node '{node.node_id}' has invalid factor "
                    f"'{factor_text}'"
                ) from exc
            hlsl_expression = f"lerp({values['a']}, {values['b']}, {factor!r})"
        expression_text = node.operator_id
    else:
        raise CompilerError(
            f"node '{node.node_id}' ({node.operator_id}) has no unfused shader lowering"
        )

    texture_declarations = _texture_binding_hlsl() if sample_texture else []
    lines = [
        "// Generated by nodewerkc NW-05; unfused multi-dispatch ShaderExpr node.",
        "// Intermediate values occupy deterministic regions of the same UAV.",
        "cbuffer NwParams : register(b0) { float4 g_params[4]; };",
        "RWByteAddressBuffer nw_output : register(u0);",
        *texture_declarations,
        "",
        f"[numthreads({group_x}, {group_y}, {group_z})]",
        f"void {entry_point}(uint3 nw_dispatch_id : SV_DispatchThreadID) {{",
        f"    if (nw_dispatch_id.x >= {width}u || nw_dispatch_id.y >= {height}u) return;",
        f"    float2 uv = (float2(nw_dispatch_id.xy) + 0.5) / float2({float(width)}, {float(height)});",
        "    float g_time = g_params[0].x;",
        "    uint nw_index = nw_dispatch_id.x + nw_dispatch_id.y * "
        f"{width}u + nw_dispatch_id.z * {width * height}u;",
        *prelude,
        f"    float4 nw_value = {hlsl_expression};",
        f"    nw_output.Store4(({output_base}u + nw_index) * 16u, asuint(nw_value));",
        "}",
        "",
    ]
    value_line = next(
        index + 1
        for index, line in enumerate(lines)
        if "float4 nw_value =" in line
    )
    source_map = [
        {
            "generated_line": value_line,
            "generated_column": 24,
            "node_id": node.node_id,
            "expression_id": "nw_value",
        }
    ]
    return "\n".join(lines), source_map, expression_text


def lower_to_selective_hlsl(
    document: GraphDocument,
    *,
    fused_roots: Iterable[str] = (),
    target: str = SHADER_TARGET,
    entry_point: str = ENTRY_POINT,
    thread_group: tuple[int, int, int] | None = None,
    dispatch_groups: tuple[int, int, int] | None = None,
    image_width: int | None = None,
    image_height: int | None = None,
    texture_sample_roots: Iterable[str] = (),
) -> tuple[list[GeneratedShader], list[dict[str, Any]]]:
    """Lower accepted fusion roots as one shader and rejected roots as real
    multi-dispatch shaders sharing a deterministic UAV scratch image.

    This keeps .nwp v1 unchanged: every unfused member is an ordinary compute
    shader/pipeline and frame ordering plus UAV barriers preserve dependencies.
    """
    diagnostics: list[dict[str, Any]] = []
    roots = _reachable_shader_roots(document)
    if not roots:
        return [], [
            _diagnostic(
                "missing_implementation",
                "graph has no reachable ShaderExpr producer",
            )
        ]
    fused = set(fused_roots)
    texture_roots = set(texture_sample_roots)
    generated: list[GeneratedShader] = []
    shader_threads, shader_dispatch = thread_group, dispatch_groups
    thread_group = THREAD_GROUP if shader_threads is None else shader_threads
    dispatch_groups = DISPATCH_GROUPS if shader_dispatch is None else shader_dispatch
    for root in roots:
        if root.operator_id == "nw.shader.film":
            try:
                generated.append(_lower_film_shader(
                    document, root, entry_point, target, shader_threads, shader_dispatch,
                    image_width, image_height,
                ))
            except CompilerError as error:
                diagnostics.extend(error.diagnostics)
            continue
        try:
            members = _shader_topological_members(document, root)
            if root.node_id in fused or len(members) == 1:
                expression_text = _shader_expression_text(document, root)
                parsed = nw03_oracle.parse_expression(expression_text)
                hlsl_expression = nw03_oracle.lower_to_hlsl(
                    parsed,
                    texture_function=(
                        "nw_texture2d"
                        if root.node_id in texture_roots
                        else None
                    ),
                )
                dependency_ids = sorted(_shader_dependencies(document, root))
                hlsl, source_map = _emit_compute_hlsl(
                    hlsl_expression,
                    dependency_ids,
                    thread_group=thread_group,
                    dispatch_groups=dispatch_groups,
                    entry_point=entry_point,
                    image_width=image_width,
                    image_height=image_height,
                    sample_texture=root.node_id in texture_roots,
                )
                generated.append(
                    GeneratedShader(
                        specialization_id=root.node_id,
                        entry_point=entry_point,
                        target=target,
                        family=PASS_FAMILY,
                        hlsl=hlsl,
                        source_map=tuple(source_map),
                        root_expression=expression_text,
                        root_node_ids=tuple(dependency_ids),
                        thread_group=thread_group,
                        execution_root=root.node_id,
                    )
                )
                continue

            region_by_node: dict[str, int] = {root.node_id: 0}
            next_region = 1
            for member in members:
                if member.node_id == root.node_id:
                    continue
                region_by_node[member.node_id] = next_region
                next_region += 1
            region_count = len(region_by_node)
            for execution_order, member in enumerate(members):
                hlsl, source_map, expression_text = _emit_unfused_compute_hlsl(
                    document,
                    member,
                    region_by_node=region_by_node,
                    region_count=region_count,
                    thread_group=thread_group,
                    dispatch_groups=dispatch_groups,
                    entry_point=entry_point,
                    image_width=image_width,
                    image_height=image_height,
                    sample_texture=root.node_id in texture_roots,
                )
                generated.append(
                    GeneratedShader(
                        specialization_id=(
                            f"{root.node_id}::unfused::{execution_order:04d}::"
                            f"{member.node_id}"
                        ),
                        entry_point=entry_point,
                        target=target,
                        family=PASS_FAMILY,
                        hlsl=hlsl,
                        source_map=tuple(source_map),
                        root_expression=expression_text,
                        root_node_ids=(root.node_id, member.node_id),
                        thread_group=thread_group,
                        execution_root=root.node_id,
                        execution_order=execution_order,
                        output_region=region_by_node[member.node_id],
                        region_count=region_count,
                        unfused=True,
                    )
                )
        except (CompilerError, nw03_oracle.ExpressionError) as exc:
            diagnostics.append(
                _diagnostic(
                    "invalid_expression",
                    str(exc),
                    node_id=root.node_id,
                    operator_id=root.operator_id,
                    port_id="expression",
                )
            )
    return generated, diagnostics


def _emit_compute_hlsl(
    hlsl_expression: str,
    node_ids: Sequence[str],
    *,
    thread_group: tuple[int, int, int],
    dispatch_groups: tuple[int, int, int],
    entry_point: str,
    image_width: int | None = None,
    image_height: int | None = None,
    sample_texture: bool = False,
) -> tuple[str, list[dict[str, Any]]]:
    group_x, group_y, group_z = thread_group
    dispatch_x, dispatch_y, dispatch_z = dispatch_groups
    width = image_width or group_x * dispatch_x
    height = image_height or group_y * dispatch_y
    texture_declarations = _texture_binding_hlsl() if sample_texture else []
    lines = [
        "// Generated by nodewerkc NW-03; fused ShaderExpr compute entry point.",
        "// No source paths, editor layout, reflection, or debug metadata are emitted.",
        "cbuffer NwParams : register(b0) { float4 g_params[4]; };",
        "RWByteAddressBuffer nw_output : register(u0);",
        *texture_declarations,
        "",
        f"[numthreads({group_x}, {group_y}, {group_z})]",
        f"void {entry_point}(uint3 nw_dispatch_id : SV_DispatchThreadID) {{",
        f"    if (nw_dispatch_id.x >= {width}u || nw_dispatch_id.y >= {height}u) return;",
        f"    float2 uv = (float2(nw_dispatch_id.xy) + 0.5) / float2({float(width)}, {float(height)});",
        "    float g_time = g_params[0].x;",
        f"    float4 nw_value = {hlsl_expression};",
        "    uint nw_index = nw_dispatch_id.x + nw_dispatch_id.y * "
        f"{width}u + nw_dispatch_id.z * {width * height}u;",
        "    nw_output.Store4(nw_index * 16u, asuint(nw_value));",
        "}",
        "",
    ]
    value_line = next(
        index + 1
        for index, line in enumerate(lines)
        if "float4 nw_value =" in line
    )
    source_map = []
    for node_id in node_ids:
        source_map.append(
            {
                "generated_line": value_line,
                "generated_column": 24,
                "node_id": node_id,
                "expression_id": "nw_value",
            }
        )
    return "\n".join(lines), source_map


def generated_shader_to_dict(shader: GeneratedShader) -> dict[str, Any]:
    return {
        "specialization_id": shader.specialization_id,
        "specialization_key": shader.specialization_key,
        "entry_point": shader.entry_point,
        "target": shader.target,
        "family": shader.family,
        "hlsl_sha256": shader.hlsl_sha256,
        "hlsl": shader.hlsl,
        "source_map": list(shader.source_map),
        "root_expression": shader.root_expression,
        "root_node_ids": list(shader.root_node_ids),
        "thread_group": list(shader.thread_group),
        "execution_root": shader.execution_root or shader.specialization_id,
        "execution_order": shader.execution_order,
        "output_region": shader.output_region,
        "region_count": shader.region_count,
        "unfused": shader.unfused,
    }


# ---------------------------------------------------------------------------
# Offline DXC compilation and shader cache
# ---------------------------------------------------------------------------


@dataclass
class CacheStats:
    hits: int = 0
    misses: int = 0
    stores: int = 0
    invalidations: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "hits": self.hits,
            "misses": self.misses,
            "stores": self.stores,
            "invalidations": self.invalidations,
        }


class ShaderCache:
    """Content-addressed cache for complete DXIL blobs and their metadata."""

    def __init__(self, directory: str | os.PathLike[str] | None):
        self.directory = Path(directory) if directory is not None else None
        self.stats = CacheStats()
        if self.directory is not None:
            self.directory.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def make_key(
        *,
        shader: GeneratedShader,
        semantic_digest: str,
        profile_id: str,
        requirements_digest: str,
        compiler_settings: dict[str, str],
        dxc_identity: str,
        dxc_version: str,
        optimization: str,
        bindings_identity: str,
    ) -> str:
        return sha256_hex(
            nwp_package.canonical_json_bytes(
                {
                    "semantic_digest": semantic_digest,
                    "profile_id": profile_id,
                    "requirements_digest": requirements_digest,
                    "compiler_settings": compiler_settings,
                    "dxc_identity": dxc_identity,
                    "dxc_version": dxc_version,
                    "optimization": optimization,
                    "bindings_identity": bindings_identity,
                    "entry_point": shader.entry_point,
                    "target": shader.target,
                    "family": shader.family,
                    "thread_group": list(shader.thread_group),
                    "hlsl_sha256": shader.hlsl_sha256,
                }
            )
        )

    def lookup(self, key: str, expected_meta: dict[str, Any]) -> bytes | None:
        if self.directory is None:
            self.stats.misses += 1
            return None
        blob_path = self.directory / f"{key}.dxil"
        meta_path = self.directory / f"{key}.json"
        if not blob_path.is_file() or not meta_path.is_file():
            self.stats.misses += 1
            return None
        try:
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.stats.invalidations += 1
            self.stats.misses += 1
            return None
        if any(metadata.get(name) != value for name, value in expected_meta.items()):
            self.stats.invalidations += 1
            self.stats.misses += 1
            return None
        blob = blob_path.read_bytes()
        if sha256_hex(blob) != metadata.get("blob_sha256"):
            self.stats.invalidations += 1
            self.stats.misses += 1
            return None
        self.stats.hits += 1
        return blob

    def store(self, key: str, blob: bytes, metadata: dict[str, Any]) -> None:
        if self.directory is None:
            return
        metadata = dict(metadata)
        metadata["blob_sha256"] = sha256_hex(blob)
        blob_path = self.directory / f"{key}.dxil"
        meta_path = self.directory / f"{key}.json"
        _atomic_write(blob_path, blob)
        _atomic_write(meta_path, json.dumps(metadata, indent=2, sort_keys=True).encode("utf-8"))
        self.stats.stores += 1

    def invalidate(self, key: str) -> None:
        if self.directory is None:
            return
        for suffix in (".dxil", ".json"):
            try:
                (self.directory / f"{key}{suffix}").unlink()
                self.stats.invalidations += 1
            except FileNotFoundError:
                pass


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, raw_tmp = tempfile.mkstemp(prefix=".nw03-", suffix=".tmp", dir=str(path.parent))
    temporary = Path(raw_tmp)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def resolve_dxc(explicit: str | None = None) -> str | None:
    if explicit:
        candidate = Path(explicit)
        if candidate.is_file():
            return str(candidate.resolve())
        resolved = shutil.which(explicit)
        if resolved:
            return resolved
        return None
    return find_dxc_executable() or find_windows_kits_dxc_executable()


def _run_dxc(
    dxc_bin: str,
    hlsl_path: Path,
    output_path: Path,
    *,
    target: str,
    entry_point: str,
    optimization: str,
    working_directory: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    # DXC can retain the source filename in the DXIL module even after
    # -Qstrip_debug.  Compile with a stable relative source/output name from a
    # private working directory so two clean export directories do not produce
    # path-dependent shader blobs.
    source_argument = (
        hlsl_path.name if working_directory is not None else str(hlsl_path)
    )
    output_argument = (
        output_path.name if working_directory is not None else str(output_path)
    )
    command = [
        *_dxc_command_prefix(dxc_bin),
        "-T",
        target,
        "-E",
        entry_point,
        "-HV",
        "2021",
        f"-{optimization}",
        "-Qstrip_reflect",
        "-Qstrip_debug",
        "-Fo",
        output_argument,
        source_argument,
    ]
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
        cwd=str(working_directory) if working_directory is not None else None,
    )


def compile_generated_shader(
    shader: GeneratedShader,
    output_path: Path,
    *,
    dxc_executable: str,
    optimization: str = "O2",
    pinned_dxc_version: str = PINNED_DXC_VERSION,
    allow_unpinned_dxc: bool = False,
    allow_test_payloads: bool = False,
    qualified_shader_model: str | None = None,
) -> dict[str, Any]:
    from film_point_shadow_casters import require_common_shader
    require_common_shader(shader, optimization)
    from film_convex_fields import require_shader as require_convex_shader
    require_convex_shader(shader, optimization)
    if qualified_shader_model and (qualified_shader_model != shader.target or allow_test_payloads):
        raise CompilerError("qualified compile must bind the exact real shader target")
    measured_version = query_dxc_version(dxc_executable)
    if not allow_test_payloads and str(dxc_executable).lower().endswith(".py"):
        raise CompilerError(
            "test/mock DXC payloads are not accepted for release compilation",
            [
                package_diagnostic(
                    "toolchain_test_mock_forbidden",
                    "release verification requires a real pinned DXC executable",
                )
            ],
        )
    if not allow_unpinned_dxc and pinned_dxc_version not in measured_version:
        raise CompilerError(
            f"DXC version '{measured_version}' does not match pinned '{pinned_dxc_version}'"
        )
    hlsl_path = output_path.with_suffix(".hlsl")
    hlsl_path.parent.mkdir(parents=True, exist_ok=True)
    hlsl_path.write_text(shader.hlsl, encoding="utf-8")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    proc = _run_dxc(
        dxc_executable,
        hlsl_path,
        output_path,
        target=shader.target,
        entry_point=shader.entry_point,
        optimization=optimization,
        working_directory=hlsl_path.parent,
    )
    source = shader.specialization_id or (
        shader.source_map[0]["node_id"] if shader.source_map else ""
    )
    if proc.returncode != 0 or not output_path.is_file():
        raise CompilerError(
            f"DXC failed for specialization '{shader.specialization_id}' "
            f"(exit {proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}",
            [
                package_diagnostic(
                    "shader_compilation_failed",
                    proc.stderr.strip() or proc.stdout.strip() or "DXC returned nonzero",
                    node_id=source,
                    expression_id=shader.specialization_id,
                )
            ],
        )
    blob = output_path.read_bytes()
    if validate_dxil_container is None:
        raise CompilerError("offline DXIL structural validator is unavailable")
    try:
        validation = validate_dxil_container(
            blob,
            allow_test_container=allow_test_payloads,
            reject_debug_reflection=not allow_test_payloads,
            **({"qualified_shader_model": qualified_shader_model} if qualified_shader_model else {}),
        )
    except Exception as exc:
        raise CompilerError(
            f"compiled shader '{shader.specialization_id}' failed DXIL validation: {exc}",
            [
                package_diagnostic(
                    "shader_payload_invalid",
                    str(exc),
                    node_id=source,
                    expression_id=shader.specialization_id,
                )
            ],
        ) from exc
    if validation.get("is_test_container") and not allow_test_payloads:
        raise CompilerError(
            f"compiled shader '{shader.specialization_id}' is a synthetic test payload",
            [
                package_diagnostic(
                    "shader_payload_synthetic_forbidden",
                    "release packages must contain real DXC-compiled DXIL",
                    node_id=source,
                    expression_id=shader.specialization_id,
                )
            ],
        )
    if validation.get("shader_model") != shader.target:
        raise CompilerError(
            f"compiled shader target '{validation.get('shader_model')}' does not match "
            f"'{shader.target}'"
        )
    return {
        "blob": blob,
        "validation": validation,
        "measured_dxc_version": measured_version,
        "dxc_executable": dxc_executable,
        "hlsl_sha256": shader.hlsl_sha256,
        "is_test_container": bool(validation.get("is_test_container")),
        "dxc_flags": [
            "-T",
            shader.target,
            "-E",
            shader.entry_point,
            "-HV",
            "2021",
            f"-{optimization}",
            "-Qstrip_reflect",
            "-Qstrip_debug",
        ],
    }


# ---------------------------------------------------------------------------
# Package assembly / build report
# ---------------------------------------------------------------------------


def _compiler_fingerprint(
    document: GraphDocument,
    generated: Sequence[GeneratedShader],
    *,
    semantic_digest: str,
    dxc_identity: str,
    optimization: str,
) -> str:
    return "sha256:v1:" + sha256_hex(
        nwp_package.canonical_json_bytes(
            {
                "graph_semantic_digest": semantic_digest,
                "compiler_settings": document.settings,
                "selected_outputs": {
                    node.node_id: list(node.selected_outputs)
                    for node in sorted(
                        document.nodes.values(), key=lambda item: item.node_id
                    )
                    if node.selected_outputs
                },
                "generated": [shader.specialization_key for shader in generated],
                "dxc_identity": dxc_identity,
                "optimization": optimization,
                "bindings": nwp_package.COMPILER_V1_PASS_FAMILY_BINDINGS,
            }
        )
    )


def _build_package(
    document: GraphDocument,
    generated: Sequence[GeneratedShader],
    compiled: dict[str, dict[str, Any]],
    *,
    semantic_digest: str,
    dxc_identity: str,
    dxc_version: str,
    optimization: str,
    release: bool = True,
    film_dispatch: Any = None,
) -> NwpPackage:
    bindings = (
        RootBinding("params", "cbv", 0, 0, 0),
        RootBinding("output", "uav", 0, 0, 1),
    )
    scene_bytes = None
    prepared_layout = None
    if film_dispatch and film_dispatch.profile == "production-v1":
        import nw13_film as film
        film_root = next(n for n in _reachable_shader_roots(document) if n.operator_id == film.OPERATOR)
        _, recipes, bounds, scene, film_settings, _ = film.read_film(document, film_root)
        scene_bytes = film.packed_scene(scene, recipes, bounds, film_settings["rendering"]["epsilon"])
        prepared_layout = film.scene_table.prepared_layout_from_blob(scene_bytes,False)
        if scene.film_surfaces and scene.film_surfaces["screen"] is not None:
            from film_surface_screen import scratch_bytes
            depth=bool(scene.film_surfaces["screen"]["depth_of_field"])
            prepared_layout=(prepared_layout[0]+scratch_bytes(film_dispatch.width,film_dispatch.height,depth),prepared_layout[1])
        bindings += (RootBinding("input","srv",0,0,2),
                     RootBinding("film_prepared","uav",1,0,3))
    root_blob = nwp_package.make_root_signature_blob(PASS_FAMILY, bindings)
    root_signature = RootSignatureRecord(
        root_signature_id=1,
        family=PASS_FAMILY,
        convention=ROOT_SIGNATURE_CONVENTION,
        dword_cost=5 + 2*int(scene_bytes is not None),
        blob=root_blob,
        bindings=bindings,
    )
    resources = [
        ResourceDescriptor(
            resource_id=1,
            name="params",
            kind="buffer",
            format="DXGI_FORMAT_R32G32B32A32_FLOAT",
            usage="cbv",
            pass_family=PASS_FAMILY,
            binding_slot=0,
            binding_space=0,
            size_bytes=PARAMETER_BUFFER_BYTES,
        ),
        ResourceDescriptor(
            resource_id=2,
            name="output",
            kind="buffer",
            format="DXGI_FORMAT_R32_UINT",
            usage="uav",
            pass_family=PASS_FAMILY,
            binding_slot=0,
            binding_space=0,
            size_bytes=(film_dispatch.width * film_dispatch.height * 16 if film_dispatch else OUTPUT_BUFFER_BYTES),
        ),
    ]
    film_shaders = [
        shader for shader in generated
        if (shader.execution_root or shader.specialization_id) in document.nodes
        and document.nodes[shader.execution_root or shader.specialization_id].operator_id == "nw.shader.film"
    ]
    film_clock = bool(film_shaders)
    if film_clock and len(generated) != len(film_shaders):
        raise CompilerError("film integer clock cannot share a root-constant block with legacy float-time shaders")
    parameters = [
        ParameterRecord(
            parameter_id=1,
            name="time",
            type="uint" if film_clock else "float",
            phase="frame",
            component_count=1,
            value=bytes(4),
            timeline_start_frame=0,
            timeline_end_frame=0,
            timeline_step=0,
            timeline_interpolation="none",
        )
    ]
    if film_clock:
        parameters.extend(
            ParameterRecord(index, f"nw05.present.{axis}", "uint", "initialization", 1, struct.pack("<I", value))
            for index, (axis, value) in enumerate(zip(("width", "height"), film_dispatch.extent, strict=True), start=2)
        )
    shaders: list[ShaderRecord] = []
    for index, shader in enumerate(generated, start=1):
        shader_compiled = compiled[shader.specialization_key]
        shaders.append(
            ShaderRecord(
                shader_id=index,
                entry_point=shader.entry_point,
                target=shader.target,
                blob=shader_compiled["blob"],
                root_signature_id=1,
                family=shader.family,
                thread_group_x=shader.thread_group[0],
                thread_group_y=shader.thread_group[1],
                thread_group_z=shader.thread_group[2],
                flags=0,
            )
        )

    initialization = [
        Instruction("init.create_resource", (InstructionOperand("resource_ref", 1),)),
        Instruction("init.create_resource", (InstructionOperand("resource_ref", 2),)),
        Instruction(
            "init.create_root_signature",
            (InstructionOperand("root_signature_ref", 1),),
        ),
        Instruction(
            "init.upload_resource",
            (InstructionOperand("resource_ref", 1),),
        ),
    ]
    frame = [
        Instruction(
            "frame.set_root_signature",
            (InstructionOperand("root_signature_ref", 1),),
        ),
        Instruction(
            "frame.set_root_constants",
            (
                InstructionOperand("u32", 0),
                InstructionOperand("resource_ref", 1),
                InstructionOperand("u32", 4),
            ),
        ),
        Instruction(
            "frame.set_descriptor_table",
            (
                InstructionOperand("u32", 1),
                InstructionOperand("string", "cbv_srv_uav"),
                InstructionOperand("resource_ref", 2),
            ),
        ),
    ]
    if scene_bytes is not None:
        from film_scene_table import RESOURCE_ID, PARAMETER
        resources.append(ResourceDescriptor(resource_id=RESOURCE_ID, name="input", kind="buffer",
            format="DXGI_FORMAT_R32_UINT", usage="srv", pass_family=PASS_FAMILY,
            binding_slot=0, binding_space=0, size_bytes=len(scene_bytes)))
        parameters.append(ParameterRecord(6,PARAMETER,"film_scene_v1","initialization",len(scene_bytes)//4,scene_bytes))
        ref=InstructionOperand("resource_ref",RESOURCE_ID)
        initialization.extend((Instruction("init.create_resource",(ref,)), Instruction("init.upload_resource",(ref,))))
        frame.append(Instruction("frame.set_descriptor_table",(InstructionOperand("u32",2),
                    InstructionOperand("string","cbv_srv_uav"),ref)))
        from film_scene_table import PREPARED_RESOURCE_ID,PREPARED_NAME
        prepared_bytes,prepared_groups=prepared_layout
        resources.append(ResourceDescriptor(resource_id=PREPARED_RESOURCE_ID,name=PREPARED_NAME,
            kind="buffer",format="DXGI_FORMAT_R32_UINT",usage="uav",pass_family=PASS_FAMILY,
            binding_slot=1,binding_space=0,size_bytes=prepared_bytes))
        initialization.append(Instruction("init.create_resource",(InstructionOperand("resource_ref",PREPARED_RESOURCE_ID),)))
        prepare_id=next(shader.shader_id for shader in shaders if shader.entry_point=="FilmPrepare")
        refit_grid=film.scene_table.refit_groups_from_blob(scene_bytes,False)
        particle_grid=film.scene_table.particle_groups_from_blob(scene_bytes,False)
        frame.extend(nwp_package.prepared_scene_commands(prepared_groups,prepare_id,refit_groups=refit_grid,
                                                        particle_groups=particle_grid))
    if film_clock:
        frame.insert(0, Instruction("frame.set_timeline", (InstructionOperand("u32", 1), InstructionOperand("u64", 0))))
    for shader in shaders:
        initialization.append(
            Instruction(
                "init.create_pipeline",
                (
                    InstructionOperand("shader_ref", shader.shader_id),
                    InstructionOperand("root_signature_ref", 1),
                ),
            )
        )
        if prepared_layout is not None and shader.entry_point in {"FilmPrepare","FilmRefit","FilmParticles"}:
            continue # already scheduled once, before the actual raster passes
        groups=film_dispatch.groups if film_dispatch else DISPATCH_GROUPS
        if shader.entry_point.startswith("FilmSurface"):
            from film_surface_screen import entry_groups
            groups=entry_groups(shader.entry_point,film_dispatch.width,film_dispatch.height)
            for resource_id in (2,7):
                frame.append(Instruction("frame.barrier",(InstructionOperand("u32",4),InstructionOperand("resource_ref",resource_id))))
        frame.append(
            Instruction(
                "frame.dispatch",
                (
                    *(InstructionOperand("u32", group) for group in groups),
                    InstructionOperand("shader_ref", shader.shader_id),
                ),
            )
        )
    if film_clock:
        frame.append(Instruction("frame.present", (InstructionOperand("resource_ref", 2),)))
    derived = nwp_package.derive_capability_requirements(
        resources, initialization, frame, shaders, [root_signature]
    )
    capability = CapabilityRecord(
        **derived,
        emitted_shader_targets=tuple(sorted({shader.target for shader in generated})),
        required_init_instructions=tuple(sorted({item.opcode for item in initialization})),
        required_frame_instructions=tuple(sorted({item.opcode for item in frame})),
        toolchain_dxc_version=dxc_version,
        toolchain_identity=dxc_identity,
        compiler_fingerprint=_compiler_fingerprint(
            document,
            generated,
            semantic_digest=semantic_digest,
            dxc_identity=dxc_identity,
            optimization=optimization,
        ),
    )
    capability = replace(
        capability,
        profile_fingerprint=capability.computed_profile_fingerprint(),
    )
    return NwpPackage(
        capability=capability,
        resources=resources,
        initialization=initialization,
        frame=frame,
        parameters=parameters,
        shaders=shaders,
        root_signatures=[root_signature],
        flags=1 if release else 0,
    )


def _build_sidecar(
    document: GraphDocument,
    generated: Sequence[GeneratedShader],
    compiled: dict[str, dict[str, Any]],
    *,
    semantic_digest: str,
    semantic_digest_test_identity: bool,
    dxc_identity: str,
    dxc_version: str,
    optimization: str,
) -> bytes:
    payload = {
        "format": "nw03-development-sidecar",
        "version": 1,
        "profile": {
            "id": document.profile_id,
            "requirements_digest": document.requirements_digest,
        },
        "compiler_fingerprint": _compiler_fingerprint(
            document,
            generated,
            semantic_digest=semantic_digest,
            dxc_identity=dxc_identity,
            optimization=optimization,
        ),
        "toolchain": {
            "dxc_identity": dxc_identity,
            "dxc_version": dxc_version,
            "optimization": optimization,
            "semantic_digest_test_identity": semantic_digest_test_identity,
        },
        "source_graph": {
            "name": document.source_name,
            "sha256": sha256_hex(document.source_text.encode("utf-8")),
            "text": document.source_text,
        },
        "source_maps": [
            {
                "specialization_id": shader.specialization_id,
                "specialization_key": shader.specialization_key,
                "hlsl_sha256": shader.hlsl_sha256,
                "hlsl": shader.hlsl,
                "source_map": list(shader.source_map),
            }
            for shader in sorted(generated, key=lambda item: item.specialization_id)
        ],
        "reflection": {
            "note": "Development-only explicit binding reflection; never linked into the player.",
            "pass_family": PASS_FAMILY,
            "bindings": {
                "params": {"visibility": "compute", "type": "cbv", "slot": 0, "space": 0},
                "output": {"visibility": "compute", "type": "uav", "slot": 0, "space": 0},
            },
            "specializations": [
                {
                    "specialization_id": shader.specialization_id,
                    "target": shader.target,
                    "entry_point": shader.entry_point,
                    "blob_sha256": sha256_hex(compiled[shader.specialization_key]["blob"]),
                    "blob_size": len(compiled[shader.specialization_key]["blob"]),
                }
                for shader in sorted(generated, key=lambda item: item.specialization_id)
            ],
        },
    }
    return json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")


@dataclass(frozen=True)
class _NativeUhdCompilation:
    """Private compiler model. Only a completed native assembler can publish it."""
    model: NwpPackage
    document: GraphDocument
    generated: tuple[GeneratedShader, ...]
    compiled: dict[str, dict[str, Any]]
    semantic_digest: str
    dxc_identity: str
    dxc_version: str
    optimization: str
    cache_stats: Any
    workload: dict[str, Any]

    def assembly_rows(self) -> dict[str, Any]:
        # These are typed compiler inputs, not a successful package report.
        return {"fixture": {"shaders": _shader_report_rows(self.generated, self.compiled)}}

    def final_report(self, model: NwpPackage) -> dict[str, Any]:
        if not nwp_package._native_uhd_program(model):
            raise CompilerError("UHD report requires the completed native program")
        if (len(model.shaders) != len(self.model.shaders) or any(
                replace(final, root_signature_id=base.root_signature_id) != base
                for final, base in zip(model.shaders, self.model.shaders))):
            raise CompilerError("native UHD assembler changed compiled shader identities")
        raw = nwp_package.encode_package(model)
        valid, diagnostics = nwp_package.validate_package_bytes(raw)
        if not valid:
            raise PackageValidationError(diagnostics)
        leakage = nwp_package.check_release_leakage(raw)
        if leakage:
            raise CompilerError("release package leakage check failed: " + "; ".join(leakage))
        report = _build_report(self.document, self.generated, self.compiled, raw, self.cache_stats,
            semantic_digest=self.semantic_digest, semantic_digest_test_identity=False,
            dxc_identity=self.dxc_identity, dxc_version=self.dxc_version, optimization=self.optimization,
            release=True, profile_fingerprint=model.capability.profile_fingerprint,
            source_path=self.document.source_name)
        report["film_workload"] = self.workload
        return report


def _native_uhd_document(document: GraphDocument) -> bool:
    """Recognize explicit source opt-in; admission still checks the full film."""
    from film_resources import native_uhd_projection
    roots = _reachable_shader_roots(document)
    if len(roots) != 1 or roots[0].operator_id != "nw.shader.film":
        return False
    try:
        return native_uhd_projection(json.loads(roots[0].params["production"][0])["rendering"])
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return False


def _native_uhd_source_identity(document: GraphDocument) -> SemanticIdentity:
    # NW-05 passes typed materialized IR here. Its normalized numeric spelling
    # (for example integer-valued geometry seeds) is not an authoring document
    # and must not be reserialized through the NW-02 authoring grammar. Validate
    # the preserved authored source with the real canonical helper, while the
    # common worker validates the materialized film and shader sources below.
    authored, diagnostics = parse_graph_text(document.source_text, source_name=document.source_name)
    if diagnostics or authored is None or not _native_uhd_document(authored):
        raise CompilerError("private native UHD lowering requires canonical opted-in authored source", diagnostics)
    identity = authored.semantic_identity()
    if identity.is_test:
        raise CompilerError("private native UHD lowering requires real canonical source identity")
    return identity


def _compile_native_uhd_model(document: GraphDocument, *, semantic_digest: str,
                              generated_shaders_override=None, dxc_executable, cache_dir,
                              optimization="O2") -> _NativeUhdCompilation:
    """Compile exact opted-in UHD to typed assembly inputs, never a binary NWP."""
    with tempfile.TemporaryDirectory(prefix="nw03-native-uhd-model-") as temporary:
        result = _compile_package_work(document.source_name, Path(temporary) / "unpublished.nwp",
            document=document, semantic_digest_override=semantic_digest, semantic_digest_test_identity=False,
            generated_shaders_override=generated_shaders_override, dxc_executable=dxc_executable,
            cache_dir=cache_dir, optimization=optimization, _native_model=True)
        if not isinstance(result, _NativeUhdCompilation) or list(Path(temporary).rglob("*.nwp")):
            raise CompilerError("native UHD lowering must remain a non-published typed model")
        return result


def compile_package(
    graph_path: str | os.PathLike[str], output_path: str | os.PathLike[str], *,
    document: GraphDocument | None = None, semantic_digest_override: str | None = None,
    semantic_digest_test_identity: bool | None = None, report_path: str | os.PathLike[str] | None = None,
    dev_sidecar_path: str | os.PathLike[str] | None = None, cache_dir: str | os.PathLike[str] | None = None,
    dxc_executable: str | None = None, optimization: str = "O2", allow_unpinned_dxc: bool = False,
    allow_test_payloads: bool = False, shader_thread_group: tuple[int, int, int] | None = None,
    dispatch_groups: tuple[int, int, int] | None = None, image_width: int | None = None,
    image_height: int | None = None, generated_shaders_override: Sequence[GeneratedShader] | None = None,
    film_reconstruction: bool = False,
) -> dict[str, Any]:
    """Compile and atomically publish a fully validated binary package."""
    return _compile_package_work(graph_path, output_path, document=document,
        semantic_digest_override=semantic_digest_override, semantic_digest_test_identity=semantic_digest_test_identity,
        report_path=report_path, dev_sidecar_path=dev_sidecar_path, cache_dir=cache_dir,
        dxc_executable=dxc_executable, optimization=optimization, allow_unpinned_dxc=allow_unpinned_dxc,
        allow_test_payloads=allow_test_payloads, shader_thread_group=shader_thread_group,
        dispatch_groups=dispatch_groups, image_width=image_width, image_height=image_height,
        generated_shaders_override=generated_shaders_override, film_reconstruction=film_reconstruction)


def _compile_package_work(
    graph_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    *,
    document: GraphDocument | None = None,
    semantic_digest_override: str | None = None,
    semantic_digest_test_identity: bool | None = None,
    report_path: str | os.PathLike[str] | None = None,
    dev_sidecar_path: str | os.PathLike[str] | None = None,
    cache_dir: str | os.PathLike[str] | None = None,
    dxc_executable: str | None = None,
    optimization: str = "O2",
    allow_unpinned_dxc: bool = False,
    allow_test_payloads: bool = False,
    shader_thread_group: tuple[int, int, int] | None = None,
    dispatch_groups: tuple[int, int, int] | None = None,
    image_width: int | None = None,
    image_height: int | None = None,
    generated_shaders_override: Sequence[GeneratedShader] | None = None,
    film_reconstruction: bool = False,
    _native_model: bool = False,
) -> dict[str, Any] | _NativeUhdCompilation:
    """Compile a graph to a validated `.nwp` package and publish atomically."""
    output_path = Path(output_path)
    if document is None:
        document = load_graph(graph_path)
    _frame_color_source.refuse_consumer(document, CompilerError)
    if _native_model and (not _native_uhd_document(document)
            or document.profile_id != nwp_package.COMMON_PROFILE_ID
            or document.requirements_digest != nwp_package.COMMON_REQUIREMENTS_DIGEST
            or allow_test_payloads or allow_unpinned_dxc or semantic_digest_test_identity
            or film_reconstruction or report_path is not None or dev_sidecar_path is not None
            or any(value is not None for value in (shader_thread_group, dispatch_groups, image_width, image_height))):
        raise CompilerError("private native UHD lowering requires exact admitted release source")
    if _native_model:
        _native_uhd_source_identity(document)
    if any(n.operator_id in FILM_COMPOSITION_OPERATORS for n in document.nodes.values()):
        from nw20_whole_film import export as export_whole_film
        if (allow_test_payloads or film_reconstruction or
                any(value is not None for value in (dev_sidecar_path, semantic_digest_override,
                    semantic_digest_test_identity, shader_thread_group, dispatch_groups,
                    image_width, image_height, generated_shaders_override))):
            raise CompilerError("whole-film compilation cannot use a single-scene sidecar or compiler overrides")
        # Same whole-program backend as Studio/normal export. compile-package
        # publishes only the requested package and optional caller report.
        output_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(prefix=".nw03-whole-film-", dir=output_path.parent) as temp:
                directory = Path(temp) / "export"
                report = export_whole_film(document, directory, dxc=dxc_executable,
                         cache_dir=cache_dir, optimization=optimization,
                         allow_unpinned_dxc=allow_unpinned_dxc)
                _atomic_write(output_path, (directory / report["package_file"]).read_bytes())
            if report_path is not None:
                _atomic_write(Path(report_path), (json.dumps(report, indent=2, sort_keys=True) + "\n").encode())
            return report
        except (KeyError, ValueError, TypeError, OSError) as exc:
            raise CompilerError(f"whole-film package admission failed: {exc}",
                                getattr(exc, "diagnostics", ())) from exc
    if any(n.operator_id in _raster_contract.RENDER_OPERATORS | _retained_contract.RENDER_OPERATORS for n in document.nodes.values()):
        # The public package-only CLI uses the same typed raster backend as
        # ordinary standalone export. Authored dimensions remain authoritative;
        # generic ShaderExpr/identity/dispatch overrides cannot replace a role.
        if film_reconstruction or any(value is not None for value in (
                dev_sidecar_path,semantic_digest_override,semantic_digest_test_identity,
                shader_thread_group,dispatch_groups,image_width,image_height,generated_shaders_override)):
            raise CompilerError("procedural raster compilation requires authored dimensions and has no shader or identity overrides")
        import nw05_optimizer
        import nw06_export
        try:
            identity=document.semantic_identity()
            if identity.is_test and not allow_test_payloads:
                raise CompilerError("procedural raster release compilation requires the native canonical source identity")
            optimized=nw05_optimizer.optimize_graph(document)
            materialized=optimized.materialize_document(apply_accepted_fusions=False)
            scene=nw06_export.raster_backend(materialized).read(materialized)
            output_path.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".nw03-raster-",dir=output_path.parent) as temp:
                payload,package,report=nw06_export.compile_profile_package(optimized,materialized,Path(temp)/"raster.nwp",
                    dxc_executable=dxc_executable,optimization=optimization,allow_unpinned_dxc=allow_unpinned_dxc,
                    allow_test_payloads=allow_test_payloads,width=scene.width,height=scene.height)
                if package.flags&1:
                    leakage=nwp_package.check_release_leakage(payload)
                    if leakage:raise CompilerError("release package leakage check failed: "+"; ".join(leakage))
                report["source_graph"]["canonical_semantic_digest"]=identity.digest
                report["source_graph"]["semantic_digest_test_identity"]=identity.is_test
                _atomic_write(output_path,payload)
            if report_path is not None:
                _atomic_write(Path(report_path),(json.dumps(report,indent=2,sort_keys=True)+"\n").encode())
            return report
        except (KeyError,ValueError,TypeError,OSError) as exc:
            raise CompilerError(f"procedural raster package admission failed: {exc}",getattr(exc,"diagnostics",())) from exc
    film_dispatch = None
    film_workload = None
    film_roots = [root for root in _reachable_shader_roots(document) if root.operator_id == "nw.shader.film"]
    if film_reconstruction and not film_roots:
        raise CompilerError("reconstruction requires a production film")
    if film_roots:
        import nw13_film
        try:
            if len(film_roots) != 1:
                raise ValueError("a compiled film package requires exactly one film root")
            root = film_roots[0]
            film_options = dict(thread_group=shader_thread_group, dispatch_groups=dispatch_groups,
                                width=image_width, height=image_height)
            film_data, source_dispatch, film_workload = nw13_film.admit_film(document, root, **film_options)
            feature = next((key for key in nw13_film.common_keys(film_data[4]) if key in film_data[4]),None)
            if feature is not None:
                nw13_film.film_point_shadow_casters.compile_options(optimization=optimization,feature=feature)
            if film_data[3].film_convex_fields:
                nw13_film.film_convex_fields.compile_options(optimization=optimization)
            if film_data[3].film_solid_surfaces:
                raise ValueError("solid-surface fields require the ordinary linked-film export")
            if film_data[3].film_screen_layers:
                raise ValueError("screen_layers requires the ordinary linked-film export")
            feedback = nw13_film.history.read_feedback(document)
            if generated_shaders_override is None:
                if feedback is not None:
                    raise ValueError("typed film History requires the full graph exporter, not a shader-only package")
                film_dispatch = source_dispatch
            else:
                # Internal pre-lowered paths must still admit the same authored
                # dimensions and work. The typed History assembler replaces the
                # temporary shader-only package with its actual command ABI.
                if any(shader.thread_group != source_dispatch.thread_group for shader in generated_shaders_override):
                    raise ValueError("pre-lowered film shader thread group disagrees with the authored dispatch")
                actual_sources = {(shader.specialization_id, shader.entry_point): shader.hlsl
                                  for shader in generated_shaders_override}
                if feedback is not None:
                    _, _, _, scene, settings, _ = film_data
                    timing, _ = nw13_film.film_timing(scene, settings)
                    expected = nw13_film.history.sampled_shader_sources(
                        document, root, feedback, scene, timing, source_dispatch,
                        reconstruction=film_reconstruction,
                    )
                else:
                    emit_film = nw13_film.emit_reconstruction if film_reconstruction else nw13_film.emit
                    expected = {(root.node_id, entry): emit_film(
                        document, root, entry_point=entry, **film_options,
                    ) for node_id, entry in actual_sources if node_id == root.node_id}
                    if len(expected) != 1:
                        raise ValueError("pre-lowered stateless film needs exactly one authored pass")
                    film_dispatch = source_dispatch
                if len(actual_sources) != len(generated_shaders_override) or actual_sources != expected:
                    raise ValueError("pre-lowered film source disagrees with the admitted raster or passes")
        except (KeyError, ValueError, TypeError, OSError) as exc:
            raise CompilerError("film package admission failed", [
                _diagnostic("invalid_film", str(exc), node_id=film_roots[0].node_id, operator_id="nw.shader.film")
            ]) from exc
    if generated_shaders_override is None:
        generated, diagnostics = lower_to_fused_hlsl(
            document,
            thread_group=shader_thread_group,
            dispatch_groups=dispatch_groups,
            image_width=image_width,
            image_height=image_height,
            point_shadow_primary=False,
        )
    else:
        generated = list(generated_shaders_override)
        diagnostics = []
    if diagnostics:
        raise CompilerError("failed to lower graph", diagnostics)
    if not generated:
        raise CompilerError("graph produced no shader specializations")
    if film_reconstruction and generated_shaders_override is None:
        if not film_dispatch or film_dispatch.profile != "production-v1" or len(generated) != 1:
            raise CompilerError("reconstruction requires one production-v1 film raster")
        shader = generated[0]
        generated = [replace(shader, hlsl=nw13_film.emit_reconstruction(
            document, film_roots[0], entry_point=shader.entry_point,
            width=film_dispatch.width, height=film_dispatch.height,
            thread_group=film_dispatch.thread_group, dispatch_groups=film_dispatch.groups))]
    if film_dispatch and film_dispatch.profile=="production-v1":
        # The render entry and preparation entry come from the same admitted
        # source. Keep the render shader at ID 1 (also the DXR replacement).
        if len(generated)!=1 or generated[0].entry_point in {"FilmPrepare","FilmRefit","FilmParticles"}:
            raise CompilerError("production film requires one raster shader before preparation lowering")
        has_particles=film_data[-1] is not None
        sample=replace(generated[0],execution_order=2+int(has_particles))
        scene=film_data[3]
        specialized=(scene.film_point_shadow_casters is not None or scene.film_finite_receivers
                     or scene.film_camera_optics or scene.film_source_point_lights or scene.film_ordered_ribbons
                     or scene.film_unlit_uv or scene.film_ordered_planar or scene.film_finite_patches)
        if specialized and generated_shaders_override is not None:
            # The supplied primary was already source-authenticated above.
            # Derive the original translation unit for the unchanged helpers.
            sample=replace(sample,hlsl=nw13_film.emit(
                document,film_roots[0],entry_point=sample.entry_point,
                point_shadow_primary=False,**film_options))
        generated=[sample,replace(sample,specialization_id=sample.specialization_id+".prepare",
                                  entry_point="FilmPrepare",execution_order=0),
                   replace(sample,specialization_id=sample.specialization_id+".refit",
                                  entry_point="FilmRefit",execution_order=1)]
        if has_particles:
            generated.append(replace(sample,specialization_id=sample.specialization_id+".sprites",
                                     entry_point="FilmParticles",execution_order=2))
        if specialized:
            generated=[replace(shader,hlsl=nw13_film.specialize_common_role(
                shader.hlsl,scene,shader.entry_point,film_dispatch.extent)) for shader in generated]
        surface=film_data[3].film_surfaces
        if surface and surface["screen"] is not None:
            from film_surface_screen import ordered_entries
            entries=ordered_entries(surface["screen"]["order"])
            generated.extend(replace(sample,specialization_id=sample.specialization_id+"."+entry,
                                     entry_point=entry,execution_order=3+i) for i,entry in enumerate(entries))
    if semantic_digest_override is not None:
        semantic_digest = semantic_digest_override
        test_semantic_digest = (
            bool(semantic_digest_test_identity)
            if semantic_digest_test_identity is not None
            else False
        )
    else:
        semantic_identity = document.semantic_identity()
        semantic_digest = semantic_identity.digest
        test_semantic_digest = semantic_identity.is_test

    dxc_bin = resolve_dxc(dxc_executable)
    if not dxc_bin:
        raise CompilerError(
            "offline DXC compiler (dxc / dxc.exe) was not found; "
            "runtime shader compilation is forbidden",
            [
                package_diagnostic(
                    "toolchain_unavailable",
                    "offline DXC compiler is unavailable",
                )
            ],
        )
    dxc_version = query_dxc_version(dxc_bin)
    pinned_version = PINNED_DXC_VERSION
    try:
        pinned_version = load_pinned_dxc_version(REPO_ROOT)
    except Exception:
        pass
    if not allow_unpinned_dxc and pinned_version not in dxc_version:
        raise CompilerError(
            f"DXC version '{dxc_version}' does not match pinned '{pinned_version}'",
            [
                package_diagnostic(
                    "toolchain_version_mismatch",
                    f"DXC version '{dxc_version}' does not match pinned '{pinned_version}'",
                )
            ],
        )
    release = (pinned_version in dxc_version) and not test_semantic_digest
    dxc_identity = f"dxc:{dxc_version}"
    cache = ShaderCache(cache_dir)
    bindings_identity = sha256_hex(
        nwp_package.canonical_json_bytes(
            {
                "pass_family_bindings": nwp_package.COMPILER_V1_PASS_FAMILY_BINDINGS,
                "convention": ROOT_SIGNATURE_CONVENTION,
            }
        )
    )
    compiled: dict[str, dict[str, Any]] = {}
    # Publish targets may live in a directory that does not exist yet.  Create
    # it up front so the staging directory never falls back to the (possibly
    # read-only) process working directory.
    output_path.parent.mkdir(parents=True, exist_ok=True)
    staging_root = Path(
        tempfile.mkdtemp(prefix=".nw03-compile-", dir=str(output_path.parent))
    )
    try:
        for index, shader in enumerate(sorted(generated, key=lambda item: item.specialization_id)):
            cache_key = ShaderCache.make_key(
                shader=shader,
                semantic_digest=semantic_digest,
                profile_id=document.profile_id,
                requirements_digest=document.requirements_digest,
                compiler_settings=document.settings,
                dxc_identity=dxc_identity,
                dxc_version=dxc_version,
                optimization=optimization,
                bindings_identity=bindings_identity,
            )
            meta = {
                "key": cache_key,
                "semantic_digest": semantic_digest,
                "profile_id": document.profile_id,
                "requirements_digest": document.requirements_digest,
                "compiler_settings": document.settings,
                "dxc_identity": dxc_identity,
                "dxc_version": dxc_version,
                "optimization": optimization,
                "bindings_identity": bindings_identity,
                "hlsl_sha256": shader.hlsl_sha256,
                "entry_point": shader.entry_point,
                "target": shader.target,
                "family": shader.family,
                "thread_group": list(shader.thread_group),
            }
            cached = cache.lookup(cache_key, meta)
            if cached is not None:
                try:
                    cached_validation = (
                        validate_dxil_container(
                            cached,
                            allow_test_container=allow_test_payloads,
                            reject_debug_reflection=not allow_test_payloads,
                        )
                        if validate_dxil_container is not None
                        else {}
                    )
                except Exception:
                    cache.invalidate(cache_key)
                    cached = None
                    cached_validation = {}
                if (
                    cached_validation.get("is_test_container")
                    and not allow_test_payloads
                ):
                    cache.invalidate(cache_key)
                    cached = None
            if cached is not None:
                compiled[shader.specialization_key] = {
                    "blob": cached,
                    "validation": cached_validation,
                    "measured_dxc_version": dxc_version,
                    "dxc_executable": dxc_bin,
                    "hlsl_sha256": shader.hlsl_sha256,
                    "is_test_container": bool(
                        cached_validation.get("is_test_container")
                    ),
                    "cache_hit": True,
                }
                continue
            result = compile_generated_shader(
                shader,
                staging_root / f"shader_{index}{'.dxil'}",
                dxc_executable=dxc_bin,
                optimization=optimization,
                pinned_dxc_version=pinned_version,
                allow_unpinned_dxc=allow_unpinned_dxc,
                allow_test_payloads=allow_test_payloads,
            )
            result["cache_hit"] = False
            cache.store(cache_key, result["blob"], meta)
            compiled[shader.specialization_key] = result

        package = _build_package(
            document,
            generated,
            compiled,
            semantic_digest=semantic_digest,
            dxc_identity=dxc_identity,
            dxc_version=dxc_version,
            optimization=optimization,
            release=release,
            film_dispatch=film_dispatch,
        )
        if _native_model:
            if not release or film_workload is None or any(v.get("is_test_container") for v in compiled.values()):
                raise CompilerError("private native UHD lowering requires real pinned release shaders")
            return _NativeUhdCompilation(package, document, tuple(generated), compiled, semantic_digest,
                dxc_identity, dxc_version, optimization, cache.stats, film_workload)
        package_bytes = nwp_package.encode_package(package)
        valid, package_diagnostics = nwp_package.validate_package_bytes(package_bytes)
        if not valid:
            raise PackageValidationError(package_diagnostics)
        if release:
            leakage = nwp_package.check_release_leakage(package_bytes)
            if leakage:
                raise CompilerError(
                    "release package leakage check failed: " + "; ".join(leakage)
                )
        dev_sidecar = _build_sidecar(
            document,
            generated,
            compiled,
            semantic_digest=semantic_digest,
            semantic_digest_test_identity=test_semantic_digest,
            dxc_identity=dxc_identity,
            dxc_version=dxc_version,
            optimization=optimization,
        )
        report = _build_report(
            document,
            generated,
            compiled,
            package_bytes,
            cache.stats,
            semantic_digest=semantic_digest,
            semantic_digest_test_identity=test_semantic_digest,
            dxc_identity=dxc_identity,
            dxc_version=dxc_version,
            optimization=optimization,
            release=release,
            profile_fingerprint=package.capability.profile_fingerprint,
            source_path=str(graph_path),
        )
        if film_workload is not None:
            report["film_workload"] = film_workload
        # Publish only after every validation succeeded.
        nwp_package.write_package_atomic(package, output_path)
        if dev_sidecar_path is not None:
            _atomic_write(Path(dev_sidecar_path), dev_sidecar)
        if report_path is not None:
            _atomic_write(
                Path(report_path),
                json.dumps(report, indent=2, sort_keys=True).encode("utf-8"),
            )
        return report
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)


def _shader_report_rows(generated, compiled):
    rows = []
    for shader_id, shader in enumerate(generated, start=1):
        result = compiled[shader.specialization_key]
        rows.append({"shader_id": shader_id, "specialization_id": shader.specialization_id,
            "specialization_key": shader.specialization_key, "entry_point": shader.entry_point,
            "target": shader.target, "family": shader.family, "hlsl_sha256": shader.hlsl_sha256,
            "blob_sha256": sha256_hex(result["blob"]), "blob_size": len(result["blob"]),
            "cache_hit": bool(result.get("cache_hit")), "root_node_ids": list(shader.root_node_ids),
            "execution_root": shader.execution_root or shader.specialization_id,
            "execution_order": shader.execution_order, "output_region": shader.output_region,
            "region_count": shader.region_count, "unfused": shader.unfused})
    return rows


def _build_report(
    document: GraphDocument,
    generated: Sequence[GeneratedShader],
    compiled: dict[str, dict[str, Any]],
    package_bytes: bytes,
    cache_stats: CacheStats,
    *,
    semantic_digest: str,
    semantic_digest_test_identity: bool,
    dxc_identity: str,
    dxc_version: str,
    optimization: str,
    release: bool,
    profile_fingerprint: str,
    source_path: str = "",
) -> dict[str, Any]:
    shader_rows = _shader_report_rows(generated, compiled)
    unique_blobs = {row["blob_sha256"]: row["blob_size"] for row in shader_rows}
    roots = _reachable_shader_roots(document)
    emitted_roots = {
        shader.execution_root or shader.specialization_id for shader in generated
    }
    reachable_nodes: set[str] = set()
    for root in roots:
        reachable_nodes.update(_shader_dependencies(document, root))
    return {
        "format": "nw03-build-report",
        "version": 1,
        "source_graph": {
            "path": source_path,
            "sha256": sha256_hex(document.source_text.encode("utf-8")),
            "semantic_digest": semantic_digest,
        },
        "profile": {
            "id": document.profile_id,
            "requirements_digest": document.requirements_digest,
            "profile_fingerprint": profile_fingerprint,
        },
        "compiler": {
            "fingerprint": _compiler_fingerprint(
                document,
                generated,
                semantic_digest=semantic_digest,
                dxc_identity=dxc_identity,
                optimization=optimization,
            ),
            "settings": document.settings,
        },
        "toolchain": {
            "identity": dxc_identity,
            "dxc_version": dxc_version,
            "optimization": optimization,
            "pinned": release,
            "semantic_digest_test_identity": semantic_digest_test_identity,
            "test_payload": any(
                bool(item.get("is_test_container"))
                for item in compiled.values()
            ),
            "runtime_dxc_dependency": False,
            "runtime_slang_dependency": False,
        },
        "fixture": {
            "name": "math_noise",
            "specializations": len(shader_rows),
            "shader_specialization_count": len(shader_rows),
            "reachable_root_count": len(roots),
            "deduplicated_root_count": len(
                [root for root in roots if root.node_id not in emitted_roots]
            ),
            "deduplicated_roots": sorted(
                root.node_id for root in roots if root.node_id not in emitted_roots
            ),
            "unreachable_shader_nodes": sorted(
                node.node_id
                for node in document.nodes.values()
                if node.operator_id in SHADER_OPERATORS
                and node.node_id not in reachable_nodes
            ),
            "unique_shader_blob_count": len(unique_blobs),
            "specialization_bytes": sum(row["blob_size"] for row in shader_rows),
            "unique_shader_bytes": sum(unique_blobs.values()),
            "shaders": shader_rows,
        },
        "shader_cache": cache_stats.to_dict(),
        "package": {
            "size_bytes": len(package_bytes),
            "sha256": sha256_hex(package_bytes),
            "release": release,
            "contains_authoring_metadata": False,
        },
        "release": {
            "authoring_metadata_in_package": False,
            "source_maps_in_package": False,
            "reflection_tables_in_package": False,
            "debug_data_in_package": False,
        },
    }


def build_report_from_graph(
    graph_path: str | os.PathLike[str],
    *,
    optimization: str = "O2",
) -> dict[str, Any]:
    """Non-compiling lowering report used by contract/CI checks."""
    document = load_graph(graph_path)
    generated, diagnostics = lower_to_fused_hlsl(document)
    if diagnostics:
        raise CompilerError("failed to lower graph", diagnostics)
    roots = _reachable_shader_roots(document)
    reachable_nodes: set[str] = set()
    for root in roots:
        reachable_nodes.update(_shader_dependencies(document, root))
    emitted_roots = {shader.specialization_id for shader in generated}
    semantic_identity = document.semantic_identity()
    return {
        "format": "nw03-lowering-report",
        "version": 1,
        "source_graph": {
            "path": str(graph_path),
            "sha256": sha256_hex(document.source_text.encode("utf-8")),
            "semantic_digest": semantic_identity.digest,
        },
        "profile": {
            "id": document.profile_id,
            "requirements_digest": document.requirements_digest,
        },
        "specialization_count": len(generated),
        "reachable_root_count": len(roots),
        "deduplicated_root_count": len(
            [root for root in roots if root.node_id not in emitted_roots]
        ),
        "specializations": [generated_shader_to_dict(item) for item in generated],
        "reachable_nodes": sorted(reachable_nodes),
        "deduplicated_roots": sorted(
            root.node_id for root in roots if root.node_id not in emitted_roots
        ),
        "non_reachable_shader_nodes": sorted(
            node.node_id
            for node in document.nodes.values()
            if node.operator_id in SHADER_OPERATORS
            and node.node_id not in reachable_nodes
        ),
        "optimization": optimization,
    }


def default_fixture_shader() -> GeneratedShader:
    """Return the documented math/noise shader without requiring a graph file."""
    document = GraphDocument(
        schema_version=1,
        profile_id=nwp_package.COMMON_PROFILE_ID,
        requirements_digest=nwp_package.COMMON_REQUIREMENTS_DIGEST,
        settings=_normalise_settings({}),
        nodes={},
        source_name="<generated>",
        source_text="",
    )
    hlsl, source_map = _emit_compute_hlsl(
        nw03_oracle.lower_expression_text_to_hlsl(nw03_oracle.MATH_NOISE_EXPRESSION),
        ("nw03.math_noise",),
        thread_group=THREAD_GROUP,
        dispatch_groups=DISPATCH_GROUPS,
        entry_point=ENTRY_POINT,
    )
    return GeneratedShader(
        specialization_id="nw03.math_noise",
        entry_point=ENTRY_POINT,
        target=SHADER_TARGET,
        family=PASS_FAMILY,
        hlsl=hlsl,
        source_map=tuple(source_map),
        root_expression=nw03_oracle.MATH_NOISE_EXPRESSION,
        root_node_ids=("nw03.math_noise",),
    )
