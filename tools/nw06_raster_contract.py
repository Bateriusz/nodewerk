"""Descriptors for the closed v1 stateless procedural raster route."""

OPERATORS = {
    "nw.mesh.box": ("mesh", "logical", {}, {
        "tessellation": "int3", "scale": "vec3", "translation": "vec3"}),
    "nw.mesh.subdivide": ("mesh", "logical", {"mesh": ("mesh", "logical")}, {
        "iterations": "int", "alpha": "float", "normals": "enum"}),
    "nw.texture.layered": ("texture", "logical", {}, {"recipe": "string"}),
    "nw.scene.affine": ("scene", "cpu", {}, {"transforms": "string"}),
    "nw.camera.fixed": ("camera", "cpu", {}, {
        "position": "vec3", "euler_radians": "vec3", "projection_scale": "vec2",
        "near": "float", "far": "float"}),
    "nw.light.point": ("light", "cpu", {}, {
        "position": "vec3", "diffuse": "vec3", "ambient": "vec3", "range": "float",
        "amplitude": "float", "attenuation": "vec3"}),
    "nw.material.raster_pass": ("material", "cpu", {
        "texture": ("texture", "gpu"), "previous": ("material", "cpu")}, {
        "coordinates": "enum", "uv_scale": "vec3", "uv_rotation": "vec3",
        "uv_translation": "vec3", "diffuse": "vec3", "ambient": "vec3",
        "emissive": "vec3", "blend": "enum", "depth": "enum", "cull": "enum",
        "projection_translation_track": "string"}),
    "nw.render.raster_passes": ("image", "gpu", {
        "mesh": ("mesh", "gpu"), "scene": ("scene", "gpu"),
        "material": ("material", "cpu"), "camera": ("camera", "cpu"),
        "light": ("light", "cpu")}, {
        "duration_ticks": "int", "content_aspect": "int2", "screen_layers": "string"}),
}
RENDER_OPERATORS = frozenset({"nw.render.raster_passes", "nw.render.multipart"})
OPERATORS.update({
    "nw.texture.channels15": ("texture", "logical", {}, {"recipe": "string"}),
    "nw.mesh.displaced_pair": ("mesh", "logical", {"height": ("texture", "logical")}, {"recipe": "string"}),
    "nw.scene.repeated_affine": ("scene", "cpu", {}, {"recipe": "string"}),
    "nw.camera.tracked": ("camera", "cpu", {}, {"recipe": "string"}),
    "nw.render.multipart": ("image", "gpu", {
        "mesh": ("mesh", "gpu"), "scene": ("scene", "gpu"), "camera": ("camera", "cpu"),
        **{f"image{i}": ("texture", "gpu") for i in range(6)}}, {
        "duration_ticks": "int", "content_aspect": "int2", "clock": "string",
        "parts": "string", "layers": "string", "checker_motion": "string"}),
})
OPTIONAL_PARAMETERS = {
    "nw.render.raster_passes": frozenset({"screen_layers"}),
    "nw.material.raster_pass": frozenset({"projection_translation_track"}),
}
OPTIONAL_INPUTS = {"nw.material.raster_pass": frozenset({"previous"})}
INITIALIZATION_ONLY = frozenset({
    "nw.mesh.box", "nw.mesh.subdivide", "nw.texture.layered", "nw.scene.affine",
    "nw.texture.channels15", "nw.mesh.displaced_pair", "nw.scene.repeated_affine"})
RASTER_OPERATORS = frozenset(OPERATORS)
# The image grammar is selected by the authored operator version. Other
# operators retain their original v1 contract, including multipart/RPT2.
OPERATOR_VERSIONS = {"nw.texture.channels15": frozenset({"1.0.0", "2.0.0"})}
INIT_FAMILY = "compute.nw06.raster_init"
SURFACE_FAMILY = "graphics.nw06.raster_surface"
OUTPUT_FAMILY = "compute.nw06.raster_output"
