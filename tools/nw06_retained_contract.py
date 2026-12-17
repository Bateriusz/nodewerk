"""Typed authoring surface for the finite retained RGB / rigid-fragment bank.

This contract is independent of the Bunt v1 and multipart-unlit variants.
"""

RAMP15 = "nw.texture.ramp15"
RAMP15_FIELDS = {
    "width": (2, 1024), "height": (2, 1024),
    **{f"{end}_{lane}": (0, 255) for end in ("low", "high") for lane in "rgba"},
    **{key: (-(1 << 20), 1 << 20) for key in ("origin_q15", "step_x_q15", "step_y_q15")},
}

GLOW15 = "nw.texture.glow_rect15"
TONE15 = "nw.texture.tone15"
FILTER15_FIELDS = {
    GLOW15: {
        **{n: ("float", -4, 4) for n in ("cx", "cy")},
        **{n: ("float", 0, 4) for n in ("rx", "ry", "sx", "sy")},
        **{n: ("int", 0, 255) for n in ("r", "g", "b", "a")},
        "alpha": ("float", 0, 1),
        "power": ("float", 2**-16, 16),
    },
    TONE15: {"saturation": ("float", 0, 1), "contrast": ("float", .125, 4),
             "brightness": ("float", 0, 4)},
}
MAX_WORK15_GLOWS = 16

PERLIN15 = "nw.texture.perlin15"
ADD15 = "nw.texture.add15"
PERLIN15_FIELDS = {
    "width": ("int", 2, 1024), "height": ("int", 2, 1024),
    "frequency": ("int", 0, 8), "octaves": ("int", 1, 4), "seed": ("int", 0, 255),
    **{f"{end}_{axis}": ("int", 0, 255) for end in ("low", "high") for axis in "rgba"},
    "fadeoff": ("float", 0, 1), "amplitude": ("float", 0, 1), "gamma": ("float", .5, 4),
}


def work15_node(node):
    return node.operator_id in (PERLIN15, ADD15, *FILTER15_FIELDS) or (
        node.operator_id == RAMP15 and node.version == "2.0.0")


OPERATORS = {
    **{op: ("texture", "logical", {"source": ("texture", "logical")},
            {key: spec[0] for key, spec in fields.items()})
       for op, fields in FILTER15_FIELDS.items()},
    RAMP15: ("texture", "logical", {}, {key: "int" for key in RAMP15_FIELDS}),
    PERLIN15: ("texture", "logical", {}, {key: spec[0] for key, spec in PERLIN15_FIELDS.items()}),
    ADD15: ("texture", "logical", {port: ("texture", "logical") for port in ("left", "right")}, {}),
    "nw.mesh.assembly": ("mesh", "logical", {}, {"recipe": "string"}),
    "nw.mesh.subdivided_shell": ("mesh", "logical", {}, {"recipe": "string"}),
    "nw.mesh.fragments": ("mesh", "logical", {}, {"recipe": "string"}),
    "nw.texture.render_once": ("texture", "logical", {"mesh": ("mesh", "logical")}, {
        "materials": "string", "camera": "string", "mips": "enum"}),
    "nw.render.retained_passes": ("image", "gpu", {
        "texture": ("texture", "logical"), "texture_aux": ("texture", "logical"), "mesh": ("mesh", "logical")}, {
        "duration_ticks": "int", "content_aspect": "int2", "camera": "string",
        "lights": "string", "grade": "string", "output_view": "enum",
        "observed_image": "int"}),
}
RETAINED_OPERATORS = frozenset(OPERATORS)
RENDER_OPERATORS = frozenset({"nw.render.retained_passes"})
OPTIONAL_INPUTS = {"nw.render.retained_passes": frozenset({"texture_aux"})}
V2 = "2.0.0"
V2_OPERATORS = {
    **{key:value for key,value in OPERATORS.items() if key not in ("nw.mesh.subdivided_shell", RAMP15, GLOW15, TONE15, PERLIN15, ADD15)},
    "nw.texture.render_once": (*OPERATORS["nw.texture.render_once"][:3], {
        **OPERATORS["nw.texture.render_once"][3], "rgb_curve": "string"}),
    "nw.render.retained_passes": (*OPERATORS["nw.render.retained_passes"][:2], {
        **OPERATORS["nw.render.retained_passes"][2], "mesh_aux": ("mesh", "logical")}, {
        **OPERATORS["nw.render.retained_passes"][3], "receiver_materials": "string"}),
}
V2_OPTIONAL_INPUTS = {"nw.render.retained_passes": frozenset({"texture_aux", "mesh_aux"})}


V3 = "3.0.0"
V3_OPERATORS = {
    "nw.mesh.assembly": OPERATORS["nw.mesh.assembly"],
    "nw.texture.render_once": (*V2_OPERATORS["nw.texture.render_once"][:2], {
        "mesh": ("mesh", "logical"), "material_texture": ("texture", "logical")},
        V2_OPERATORS["nw.texture.render_once"][3]),
    "nw.render.retained_passes": ("image", "gpu", {
        "texture": ("texture", "logical"), "mesh": ("mesh", "logical")}, {
        "duration_ticks": "int", "content_aspect": "int2", "camera": "string",
        "lights": "string", "grade": "string", "receiver_materials": "string",
        "sampling": "enum", "output_view": "enum"}),
}

V4 = "4.0.0"
V4_OPERATORS = {"nw.render.retained_passes": V2_OPERATORS["nw.render.retained_passes"],
                "nw.mesh.assembly": OPERATORS["nw.mesh.assembly"]}


V5 = "5.0.0"
V5_OPERATORS = {"nw.render.retained_passes": (*V3_OPERATORS["nw.render.retained_passes"][:2], {
    **V3_OPERATORS["nw.render.retained_passes"][2],
    "model_transform": ("scene", "cpu"), "scene_translation": ("scene", "cpu")},
    V3_OPERATORS["nw.render.retained_passes"][3])}
V5_OPTIONAL_INPUTS = {"nw.render.retained_passes": frozenset({"scene_translation"})}

# Source-only light-policy extension. Its package remains the existing RDL5
# bank; source admission must not infer this version from a wire header.
V6 = "6.0.0"
V6_OPERATORS = {**V5_OPERATORS, "nw.mesh.assembly": OPERATORS["nw.mesh.assembly"]}

V7 = "7.0.0"
V7_OPERATORS = {"nw.render.retained_passes": (*V5_OPERATORS["nw.render.retained_passes"][:2], {
    **V5_OPERATORS["nw.render.retained_passes"][2], "mesh_aux": ("mesh", "logical"),
    "texture_aux": ("texture", "logical"), "model_transform_aux": ("scene", "cpu")},
    V5_OPERATORS["nw.render.retained_passes"][3])}

# Source renderer selection for versioned data-backed RDL2 geometry INIT.
V8 = "8.0.0"
V8_OPERATORS = {"nw.render.retained_passes": V2_OPERATORS["nw.render.retained_passes"]}

# The sampled renderer paired with the existing raw producer/receiver sidecars.
V9 = "9.0.0"
V9_OPERATORS = dict(V4_OPERATORS)
V9_OPERATORS.pop("nw.mesh.assembly")

# RDL7 explicitly adds procedural body/shell owners and ordered surfaces.
V10 = "10.0.0"
V10_OPERATORS = {"nw.render.retained_passes": (*V7_OPERATORS["nw.render.retained_passes"][:2], {
    **V7_OPERATORS["nw.render.retained_passes"][2],
    "body": ("mesh", "logical"), "shell": ("mesh", "logical"),
    "texture_add": ("texture", "logical"), "texture_add_aux": ("texture", "logical"),
    **{f"model_{i}": ("scene", "cpu") for i in range(8)}}, {
    **V7_OPERATORS["nw.render.retained_passes"][3], "instances": "string", "screen_layers": "string"})}
V10_OPTIONAL_INPUTS = {"nw.render.retained_passes": frozenset(
    ("scene_translation", *(f"model_{i}" for i in range(8))))}
V10_OPTIONAL_PARAMETERS = frozenset(("screen_layers",))

V11 = "11.0.0"
V11_OPERATORS = dict(V7_OPERATORS)
V5_OPERATORS["nw.mesh.assembly"] = OPERATORS["nw.mesh.assembly"]

# Live owned directories and true lit instance batches. Producer versions stay
# explicit: assembly@3/@5, channels15@2 and affine@2 are not inferred from this
# consumer's version.
V12 = "12.0.0"
V12_OPERATORS = {"nw.render.retained_passes": ("image", "gpu", {
    **{f"geometry_{i}": ("mesh", "logical") for i in range(4)},
    **{f"image_{i}": ("texture", "logical") for i in range(4)},
    **{f"model_{i}": ("scene", "cpu") for i in range(8)},
    "scene_translation": ("scene", "cpu")}, {
    "duration_ticks": "int", "content_aspect": "int2", "camera": "string",
    "lights": "string", "grade": "string", "output_view": "enum",
    "surface_program": "string", "screen_layers": "string"})}
V12_OPTIONAL_INPUTS = {"nw.render.retained_passes": frozenset(
    ("scene_translation", *(f"geometry_{i}" for i in range(1, 4)),
     *(f"image_{i}" for i in range(1, 4)), *(f"model_{i}" for i in range(1, 8))))}
V12_OPTIONAL_PARAMETERS = frozenset(("screen_layers",))
V13 = "13.0.0"
V14 = "14.0.0"
V15 = "15.0.0"
COMPOSITION_VERSIONS = (V12, V13, V14, V15)
V15_OPERATORS = {name: (output, residency, ports, dict(params, spatial_post="string"))
                 for name, (output, residency, ports, params) in V12_OPERATORS.items()}
V16 = "16.0.0"
V16_OPERATORS = {"nw.render.retained_passes": ("image", "gpu", {
    **{f"geometry_{i}": ("mesh", "logical") for i in range(8)},
    **{f"image_{i}": ("texture", "logical") for i in range(8)}},
    V15_OPERATORS["nw.render.retained_passes"][3])}
V16_OPTIONAL_INPUTS = {"nw.render.retained_passes": frozenset(
    f"{kind}_{i}" for kind in ("geometry", "image") for i in range(1, 8))}



def operator_specs(version):
    if version == V16:
        return V16_OPERATORS
    if version == V15:
        return V15_OPERATORS
    if version in (V12, V13, V14):
        return V12_OPERATORS
    if version == V11:
        return V11_OPERATORS
    if version == V10:
        return V10_OPERATORS
    if version == V9:
        return V9_OPERATORS
    if version == V8:
        return V8_OPERATORS
    if version == V7:
        return V7_OPERATORS
    if version == V6:
        return V6_OPERATORS
    if version == V5:
        return V5_OPERATORS
    if version == V4:
        return V4_OPERATORS
    if version == V3:
        return V3_OPERATORS
    return V2_OPERATORS if version == V2 else OPERATORS


INITIALIZATION_ONLY = RETAINED_OPERATORS - RENDER_OPERATORS
from nw06_retained_layout import (INIT, SURFACE, OUTPUT, FAMILIES, IMAGE_SIZE,
                                 MIP_OFFSETS, IMAGE_TEXELS, DRAW_MAGIC, DRAW_WORDS,
                                 MAX_PRODUCER_TRIANGLES, MAX_FRAGMENTS)
SOURCE_PIN = "8c8f82c2ae01133370e649bbc05916e7aceecadd"
MAX_PROTOTYPES = 64
MAX_PLACEMENTS = 512

MAX_V2_PLACEMENTS = 2048
MAX_V2_PRODUCER_TRIANGLES = 16384
MAX_V2_FRAGMENTS = 1536
