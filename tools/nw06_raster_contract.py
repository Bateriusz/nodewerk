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
        "emissive": "vec3", "blend": "enum", "depth": "enum", "cull": "enum"}),
    "nw.render.raster_passes": ("image", "gpu", {
        "mesh": ("mesh", "gpu"), "scene": ("scene", "gpu"),
        "material": ("material", "cpu"), "camera": ("camera", "cpu"),
        "light": ("light", "cpu")}, {
        "duration_ticks": "int", "content_aspect": "int2", "screen_layers": "string"}),
}
OPTIONAL_PARAMETERS = {"nw.render.raster_passes": frozenset({"screen_layers"})}
OPTIONAL_INPUTS = {"nw.material.raster_pass": frozenset({"previous"})}
INITIALIZATION_ONLY = frozenset({
    "nw.mesh.box", "nw.mesh.subdivide", "nw.texture.layered", "nw.scene.affine"})
RASTER_OPERATORS = frozenset(OPERATORS)
RENDER_OPERATORS = frozenset({"nw.render.raster_passes"})
INIT_FAMILY = "compute.nw06.raster_init"
SURFACE_FAMILY = "graphics.nw06.raster_surface"
OUTPUT_FAMILY = "compute.nw06.raster_output"
