"""Typed authoring surface for the finite retained RGB / rigid-fragment bank.

This contract is independent of the Bunt v1 and multipart-unlit variants.
"""

OPERATORS = {
    "nw.mesh.assembly": ("mesh", "logical", {}, {"recipe": "string"}),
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
INITIALIZATION_ONLY = RETAINED_OPERATORS - RENDER_OPERATORS
from nw06_retained_layout import (INIT, SURFACE, OUTPUT, FAMILIES, IMAGE_SIZE,
                                 MIP_OFFSETS, IMAGE_TEXELS, DRAW_MAGIC, DRAW_WORDS,
                                 MAX_PRODUCER_TRIANGLES, MAX_FRAGMENTS)
SOURCE_PIN = "8c8f82c2ae01133370e649bbc05916e7aceecadd"
MAX_PROTOTYPES = 64
MAX_PLACEMENTS = 512
