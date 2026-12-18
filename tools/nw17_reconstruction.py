"""Offline contract for the optional SR/DLAA package, not authored graph semantics."""

from __future__ import annotations

import copy
from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path
import math
import struct
import tempfile

import nw03_compiler as compiler
import nwp_package as nwp

MODE_NAMES = ("native", "dlss-quality", "dlaa")
SDK_VERSION = "2.14.16"
SDK_COMMIT = "625db07d4bca5abc67d781c42af7e7fb0761f1b6"
FULL_HD = (1920, 1080)
PREFIX = "nw17.reconstruction."
GUIDE = "FilmGuides"


@dataclass(frozen=True)
class Reconstruction:
    mode: str
    input_extent: tuple[int, int]
    output_extent: tuple[int, int]
    tone_enabled: bool
    exposure: float = 1.0
    gamma: float = 2.2

    @property
    def mode_id(self) -> int:
        return MODE_NAMES.index(self.mode)

    def metadata(self) -> dict:
        return {
            "version": 1,
            "mode": self.mode,
            "backend": "nvidia-streamline-dlss-d3d12",
            "sdk": {"version": SDK_VERSION, "commit": SDK_COMMIT},
            "input_extent": list(self.input_extent),
            "output_extent": list(self.output_extent),
            "tonemap": {"enabled": self.tone_enabled, "exposure": self.exposure, "gamma": self.gamma},
            "qualification": "implemented-not-physically-qualified",
            "deployment": "separately-provisioned-offline-vendor-runtime-not-bundled",
            "fallback": "use-independent-native-common-artifact",
        }

    def parameters(self, first_id: int) -> tuple[nwp.ParameterRecord, ...]:
        def f32_bits(value: float) -> int:
            return struct.unpack("<I", struct.pack("<f", value))[0]

        return tuple(nwp.ParameterRecord(first_id + index, PREFIX + name, "uint", "initialization", 1,
                                         struct.pack("<I", value))
                     for index, (name, value) in enumerate((
                         ("version", 1), ("mode", self.mode_id),
                         ("width", self.output_extent[0]), ("height", self.output_extent[1]),
                         ("tone_enabled", int(self.tone_enabled)),
                         ("exposure", f32_bits(self.exposure)), ("gamma", f32_bits(self.gamma)))))


def prepare(document, mode: str):
    """Specialize a private lowering copy; never edit a scene, song or .nwgraph."""
    if mode not in MODE_NAMES:
        raise ValueError(f"unknown reconstruction mode '{mode}'")
    if mode == "native":
        return document, None
    import nw13_film

    roots = compiler._reachable_shader_roots(document)
    if len(roots) != 1 or roots[0].operator_id != nw13_film.OPERATOR:
        raise ValueError("DLSS/DLAA requires exactly one production-v1 film renderer")
    root = roots[0]
    dispatch = nw13_film.resolve_dispatch(document, root)
    if dispatch.profile != "production-v1" or dispatch.extent != FULL_HD:
        raise ValueError("the qualified DLSS/DLAA output profile requires an authored 1920x1080 production-v1 film")
    # Quality's fixed input is later checked against the live pinned SDK's
    # supported/optimal dimensions. The package never silently scales it.
    extent = (1280, 720) if mode == "dlss-quality" else FULL_HD
    product = nw13_film.film_solid_surface.strict_production(root.params["production"][0],
        extra_keys=(*nw13_film.COMMON_SOURCE_KEYS,nw13_film.film_convex_fields.KEY))
    for feature in nw13_film.common_keys(product):
        if feature in product:
            raise ValueError(f"{feature} requires the ordinary Common renderer without reconstruction")
    if nw13_film.film_solid_surface.KEY in product:
        raise ValueError("solid-surface fields require Common, not DLSS/DLAA reconstruction")
    if nw13_film.film_convex_fields.KEY in product:
        raise ValueError("convex_fields requires the ordinary Common or inline-ray renderer without reconstruction")
    effects = product.get("effects", {})
    tone = effects.pop("tonemap", None)
    if tone is not None and (not isinstance(tone, dict) or tone.get("operator", "reinhard") != "reinhard"):
        raise ValueError("DLSS/DLAA only supports the existing film Reinhard tone curve")
    exposure, gamma = (float((tone or {}).get(name, default))
                       for name, default in (("exposure", 1.0), ("gamma", 2.2)))
    if not math.isfinite(exposure) or not 0 <= exposure <= 1e12 or not 0.1 <= gamma <= 5:
        raise ValueError("DLSS/DLAA film tone settings are outside the existing finite contract")
    result = copy.deepcopy(document)
    product["rendering"].update(width=extent[0], height=extent[1])
    result.settings.update(nw05_output_width=str(extent[0]), nw05_output_height=str(extent[1]))
    result.nodes[root.node_id].params["production"] = [json.dumps(
        product, sort_keys=True, separators=(",", ":"), allow_nan=False)]
    return result, Reconstruction(mode, extent, FULL_HD, tone is not None, exposure, gamma)


def attach(package: nwp.NwpPackage, document, spec: Reconstruction, *, dxc_executable: str | None,
           optimization: str, allow_unpinned_dxc: bool, allow_test_payloads: bool):
    """Attach the offline guide shader on the existing film root; do not edit the History schedule."""
    import nw13_film

    roots = compiler._reachable_shader_roots(document)
    root = roots[0]
    if (not any(parameter.type == "film_scene_v1" for parameter in package.parameters)
            or not any(shader.entry_point == "FilmPrepare" for shader in package.shaders)
            or not any(record.root_signature_id == 1 for record in package.root_signatures)
            or any(parameter.name.startswith(PREFIX) for parameter in package.parameters)
            or any(shader.entry_point == GUIDE for shader in package.shaders)):
        raise ValueError("DLSS/DLAA requires unmodified NFS1 film package bindings")
    dxc = compiler.resolve_dxc(dxc_executable)
    if not dxc:
        raise ValueError("DLSS/DLAA requires the offline DXC executable")
    source = nw13_film.emit_guides(document, root, entry_point=GUIDE)
    generated = compiler.GeneratedShader(
        specialization_id="nw17.reconstruction.guides." + root.node_id,
        entry_point=GUIDE, target="cs_6_0", family=compiler.PASS_FAMILY,
        hlsl=source, source_map=(), root_expression="", root_node_ids=(root.node_id,),
        thread_group=(8, 8, 1), execution_root=root.node_id,
    )
    with tempfile.TemporaryDirectory(prefix="nw17-guide-") as temp:
        compiled = compiler.compile_generated_shader(
            generated, Path(temp) / "guides.dxil", dxc_executable=dxc, optimization=optimization,
            allow_unpinned_dxc=allow_unpinned_dxc, allow_test_payloads=allow_test_payloads)
    shader = nwp.ShaderRecord(max(item.shader_id for item in package.shaders) + 1,
                              GUIDE, generated.target, compiled["blob"], 1, generated.family, 8, 8, 1)
    offset = max(parameter.parameter_id for parameter in package.parameters) + 1
    _, _, _, scene, product, _ = nw13_film.read_film(document, root)
    timing, _ = nw13_film.film_timing(scene, product)
    transitions = sorted({event["presentation_tick"] for event in timing.events
                          if event["kind"] in {"freeze", "reverse", "resume"}})
    params = spec.parameters(offset)
    params += tuple(nwp.ParameterRecord(offset + len(params) + i, f"nw17.transport_reset.{i:04x}",
                                        "uint", "initialization", 1, struct.pack("<I", tick))
                    for i, tick in enumerate(transitions))
    package = replace(package, parameters=[*package.parameters, *params],
                      shaders=[*package.shaders, shader])
    # The guide is owned by PackagePlayer's optional reconstruction stage,
    # not by the authored frame sequence. It is not a second render operator.
    return package, {"entry_point": GUIDE, "shader_model": generated.target,
                     "blob_sha256": hashlib.sha256(shader.blob).hexdigest(),
                     "hlsl_sha256": generated.hlsl_sha256,
                     "dxc_version": compiled["measured_dxc_version"],
                     "transport_resets": transitions,
                     "test_payload": compiled["is_test_container"]}
