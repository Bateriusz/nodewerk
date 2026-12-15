"""Descriptors for the closed v1 stateless procedural raster route."""

OPERATORS = {
    "nw.mesh.box": ("mesh", "logical", {}, {
        "tessellation": "int3", "scale": "vec3", "translation": "vec3"}),
    "nw.mesh.skinned_cage": ("mesh", "logical", {}, {"recipe": "string"}),
    "nw.mesh.indexed_cage": ("mesh", "logical", {}, {"recipe": "string"}),
    "nw.mesh.section_surface": ("mesh", "logical", {}, {"recipe": "string"}),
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
    "nw.mesh.box", "nw.mesh.subdivide", "nw.mesh.section_surface", "nw.mesh.indexed_cage", "nw.mesh.skinned_cage",
    "nw.texture.layered", "nw.scene.affine",
    "nw.texture.channels15", "nw.mesh.displaced_pair", "nw.scene.repeated_affine"})
RASTER_OPERATORS = frozenset(OPERATORS)
# The image grammar is selected by the authored operator version. Other
# operators retain their original v1 contract, including multipart/RPT2.
OPERATOR_VERSIONS = {
    "nw.scene.affine": frozenset({"1.0.0", "2.0.0", "3.0.0", "4.0.0", "5.0.0", "6.0.0", "7.0.0"}),
    "nw.scene.repeated_affine": frozenset({"1.0.0", "2.0.0"}),
    "nw.mesh.box": frozenset({"1.0.0", "2.0.0"}),
    "nw.mesh.indexed_cage": frozenset({"1.0.0", "2.0.0", "3.0.0"}),
    "nw.mesh.subdivide": frozenset({"1.0.0", "2.0.0"}),
    "nw.texture.layered": frozenset({"1.0.0", "2.0.0", "3.0.0", "4.0.0"}),
    "nw.light.point": frozenset({"1.0.0", "2.0.0", "3.0.0"}),
    "nw.material.raster_pass": frozenset({"1.0.0", "2.0.0", "3.0.0"}),
    "nw.texture.channels15": frozenset({"1.0.0", "2.0.0", "3.0.0", "4.0.0"}),
    "nw.camera.tracked": frozenset({"1.0.0", "2.0.0", "3.0.0", "4.0.0"}),
    "nw.light.directional": frozenset({"1.0.0", "2.0.0", "3.0.0", "4.0.0"}),
    "nw.render.raster_passes": frozenset({"1.0.0", "2.0.0", "3.0.0", "4.0.0", "5.0.0", "6.0.0", "7.0.0", "8.0.0", "9.0.0", "10.0.0", "11.0.0", "12.0.0"}),
}
# Directional v1 is a generic instanced-renderer value. Do not put its ID in
# RASTER_OPERATORS: doing so would select this closed route for legacy graphs.
VERSIONED_OPERATORS = {
    ("nw.light.directional", "2.0.0"): ("light", "cpu", {}, {
        "direction": "vec3", "color": "vec3", "ambient": "vec3", "amplitude": "float"}),
    ("nw.render.raster_passes", "2.0.0"): (
        "image", "gpu", {**OPERATORS["nw.render.raster_passes"][2],
                          "light_aux": ("light", "cpu")},
        OPERATORS["nw.render.raster_passes"][3]),
    ("nw.render.raster_passes", "3.0.0"): (
        "image", "gpu", {**OPERATORS["nw.render.raster_passes"][2],
                          "light_aux": ("light", "cpu")},
        {**OPERATORS["nw.render.raster_passes"][3], "rgb_filter": "string"}),
}
for _operator, _version in (("nw.scene.affine", "3.0.0"), ("nw.scene.affine", "4.0.0"), ("nw.texture.layered", "2.0.0"),
                            ("nw.camera.tracked", "2.0.0"), ("nw.scene.repeated_affine", "2.0.0"),
                            ("nw.mesh.subdivide", "2.0.0")):
    VERSIONED_OPERATORS[_operator, _version] = OPERATORS[_operator]
_box_out, _box_residency, _box_inputs, _box_parameters = OPERATORS["nw.mesh.box"]
VERSIONED_OPERATORS["nw.mesh.box", "2.0.0"] = (
    _box_out, _box_residency, _box_inputs, {**_box_parameters, "uv_layout": "enum"})
_affine_out, _affine_residency, _, _affine_params = OPERATORS["nw.scene.affine"]
VERSIONED_OPERATORS["nw.scene.affine", "5.0.0"] = (
    _affine_out, _affine_residency, {"bank": ("scene", "cpu")}, _affine_params)
VERSIONED_OPERATORS["nw.scene.affine", "6.0.0"] = VERSIONED_OPERATORS["nw.scene.affine", "5.0.0"]
VERSIONED_OPERATORS["nw.scene.affine", "7.0.0"] = (
    _affine_out, _affine_residency, {"bank": ("scene", "cpu"), "parent": ("scene", "cpu")}, _affine_params)
for _operator, _version in (("nw.mesh.indexed_cage", "3.0.0"), ("nw.texture.layered", "4.0.0"),
                            ("nw.camera.tracked", "4.0.0")):
    VERSIONED_OPERATORS[_operator, _version] = OPERATORS[_operator]
for _operator, _version, _fields in (
        ("nw.light.point", "2.0.0", {"specular": "vec3"}),
        ("nw.light.directional", "3.0.0", {"specular": "vec3"}),
        ("nw.material.raster_pass", "2.0.0", {"specular": "vec3", "specular_power": "float", "specular_mode": "enum"})):
    _out, _residency, _inputs, _params = (OPERATORS.get(_operator) or VERSIONED_OPERATORS[_operator, "2.0.0"])
    VERSIONED_OPERATORS[_operator, _version] = (_out, _residency, _inputs, {**_params, **_fields})
for _operator, _new, _previous, _fields in (
        ("nw.light.directional", "4.0.0", "3.0.0", {"mask": "int"}),
        ("nw.light.point", "3.0.0", "2.0.0", {"mask": "int"}),
        ("nw.material.raster_pass", "3.0.0", "2.0.0", {"normal_mode": "enum", "light_mask": "int"})):
    _out, _residency, _inputs, _params = VERSIONED_OPERATORS[_operator, _previous]
    VERSIONED_OPERATORS[_operator, _new] = (_out, _residency, _inputs, {**_params, **_fields})
_out, _residency, _inputs, _params = VERSIONED_OPERATORS["nw.render.raster_passes", "3.0.0"]
VERSIONED_OPERATORS["nw.render.raster_passes", "4.0.0"] = (
    _out, _residency, {**_inputs, **{name + "_aux": _inputs[name] for name in ("mesh", "scene", "material")}}, _params)

TWO_POINT_VERSION = "6.0.0"
PREFILTER_VERSION = "7.0.0"
TWO_DIRECTIONAL_VERSION = "8.0.0"
ORDERED_LIGHT_VERSION = "9.0.0"
SOURCE_SCENE_VERSION = "10.0.0"
HIERARCHY_SCENE_VERSION = "11.0.0"
SKIN_SCENE_VERSION = "12.0.0"
HIERARCHY_VERSIONS = (HIERARCHY_SCENE_VERSION, SKIN_SCENE_VERSION)
LIGHT_PORTS = ("light", "light_aux", "light_extra")
TWO_POINT_VERSIONS = (TWO_POINT_VERSION, PREFILTER_VERSION)
INDEXED_VERSIONS = ("5.0.0", *TWO_POINT_VERSIONS, TWO_DIRECTIONAL_VERSION, ORDERED_LIGHT_VERSION)
GROUPED_VERSIONS = ("4.0.0", *INDEXED_VERSIONS)
for _version in INDEXED_VERSIONS:
    VERSIONED_OPERATORS["nw.render.raster_passes", _version] = VERSIONED_OPERATORS["nw.render.raster_passes", "4.0.0"]
_out, _residency, _inputs, _params = VERSIONED_OPERATORS["nw.render.raster_passes", "4.0.0"]
VERSIONED_OPERATORS["nw.render.raster_passes", ORDERED_LIGHT_VERSION] = (
    _out, _residency, {**_inputs, "light_extra": _inputs["light"], "scene_extra": _inputs["scene"]}, _params)
VERSIONED_OPERATORS["nw.render.raster_passes", SOURCE_SCENE_VERSION] = (
    _out, _residency, {**_inputs, "scene_extra": _inputs["scene"], "rotor": ("scene", "cpu"),
                     **{name + suffix: _inputs[name] for name in ("mesh", "scene", "material")
                        for suffix in ("_cage", "_cage_aux")}}, _params)
VERSIONED_OPERATORS["nw.render.raster_passes", HIERARCHY_SCENE_VERSION] = (
    "image", "gpu", {"camera": ("camera", "cpu"),
        **{f"{prefix}_{index}": (kind, residency) for prefix, kind, residency, maximum in (
            ("mesh", "mesh", "gpu", 4), ("material", "material", "cpu", 4),
            ("scene", "scene", "gpu", 8), ("light", "light", "cpu", 4)) for index in range(maximum)}},
    {"duration_ticks": "int", "content_aspect": "int2", "draw_groups": "string", "rgb_filter": "string", "screen_layers": "string"})


VERSIONED_OPERATORS["nw.render.raster_passes", SKIN_SCENE_VERSION] = VERSIONED_OPERATORS[
    "nw.render.raster_passes", HIERARCHY_SCENE_VERSION]


def optional_parameters(node):
    if node.operator_id == "nw.render.raster_passes" and node.version in HIERARCHY_VERSIONS:
        return frozenset()
    if node.operator_id == "nw.render.raster_passes" and node.version == PREFILTER_VERSION:
        return frozenset({"screen_layers"})
    if node.operator_id == "nw.render.raster_passes" and node.version in GROUPED_VERSIONS:
        return frozenset({"screen_layers", "rgb_filter"})
    return OPTIONAL_PARAMETERS.get(node.operator_id, ())


def operator_spec(node):
    return VERSIONED_OPERATORS.get((node.operator_id, node.version)) or OPERATORS[node.operator_id]


def is_raster_value(node):
    return node.operator_id in RASTER_OPERATORS or (node.operator_id, node.version) in VERSIONED_OPERATORS


def optional_inputs(node):
    if node.operator_id == "nw.scene.affine" and node.version == "7.0.0":
        return frozenset({"bank", "parent"})
    if node.operator_id == "nw.render.raster_passes" and node.version in HIERARCHY_VERSIONS:
        return frozenset(port for port in operator_spec(node)[2] if port not in
                         {"camera", "mesh_0", "material_0", "scene_0", "light_0"})
    if node.operator_id == "nw.scene.affine" and node.version in ("5.0.0", "6.0.0"):
        return frozenset({"bank"})
    if node.operator_id == "nw.render.raster_passes" and node.version == ORDERED_LIGHT_VERSION:
        return frozenset((*LIGHT_PORTS[1:], "scene_extra"))
    if node.operator_id == "nw.render.raster_passes" and node.version in ("2.0.0", "3.0.0", "4.0.0", "5.0.0"):
        return frozenset({"light_aux"})
    return OPTIONAL_INPUTS.get(node.operator_id, ())


INIT_FAMILY = "compute.nw06.raster_init"
SURFACE_FAMILY = "graphics.nw06.raster_surface"
OUTPUT_FAMILY = "compute.nw06.raster_output"
SPATIAL_FAMILY = "compute.nw06.raster_spatial"
