"""Closed editable sources for the explicit Debris clothing qualification."""
from hashlib import sha256
import json
from pathlib import Path

import nw03_compiler as compiler

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "samples/debris-village-study"
CHILD = FOLDER / "retained-facades.nwgraph"
MASTER = FOLDER / "debris-village-study.nwgraph"
MASTER_SHA = "8944205ca121bc1a4b35d130515512e297a25c2c86752fab562ffc77060ca994"
LIVE_SHA = "ee7ed98b9ca9380f4521d93b0c86eb8059bd7c1a68a5869b019276eb6096f288"
HISTORICAL_SHA = "04b3bd95fba554f1dc223f97c2d33cf43a06a8f00105f28959484de68eed585e"
PATTERN_SHA = "9fdafb21671d8d6e66aa22a1708b7324c113ad1be6c0de92566cb941e0506de7"


def authenticated(raw, expected):
    if sha256(raw).hexdigest() != expected:
        raise ValueError("Debris clothing source differs from the reviewed input")
    return raw


def live_document(raw):
    doc, errors = compiler.parse_graph_text(authenticated(raw, LIVE_SHA).decode("utf-8"))
    if errors or doc is None:
        raise ValueError("invalid retained clothing graph")
    return doc


def historical_projection(raw):
    """Reverse only the authenticated material edit for earlier renderer8 checks."""
    doc = live_document(raw)
    doc.nodes["render"].version = "8.0.0"
    producer = doc.nodes["retained_aux"]
    producer.version = "2.0.0"
    del producer.inputs["material_texture"], doc.nodes["map_15704"]
    palette = json.loads(producer.params["materials"][0])
    palette["version"] = 1
    color = [196/255, 192/255, 175/255]
    palette["rows"].pop(16)
    palette["rows"].insert(1, dict(color0=color, color1=color, id=15704, kind="flat",
                                   modulation=0, period=[.125, .0625], state="opaque"))
    producer.params["materials"] = [json.dumps(palette, separators=(",", ":"))]
    house = doc.nodes["house_aux"]
    recipe = json.loads(house.params["recipe"][0])
    order = recipe["range_order"]
    order.insert(1, order.pop(16))
    house.params["recipe"] = [json.dumps(recipe, separators=(",", ":"))]
    return authenticated(compiler.emit_semantic_graph_text(doc).encode(), HISTORICAL_SHA)


ARMS = ("producer", "producer-black", "receiver", "receiver-black")
VIEWS = {
    "producer": ((512,512), ((374,301,376,303), (130,343,132,345), (429,428,431,430)),
                 ((399,17,401,19), (345,350,347,352))),
    "receiver": ((320,180), ((19,40,21,42), (40,48,42,50), (65,58,67,60)),
                 ((211,43,213,45), (254,87,256,89))),
}


def active_sources():
    return tuple(p.relative_to(ROOT).as_posix() for p in (MASTER, CHILD))


def view(arm):
    if arm not in ARMS:
        raise ValueError("unknown sampled material arm")
    return arm.removesuffix("-black")


def extent(arm):
    return VIEWS[view(arm)][0]


def boxes(arm):
    return VIEWS[view(arm)][1:]


def source_text(arm):
    """Canonical projections of the ordinary editable terminal graph."""
    authenticated(MASTER.read_bytes(), MASTER_SHA)
    doc = live_document(CHILD.read_bytes())
    width, height = extent(arm)
    doc.settings.update(nw06_output_width=str(width), nw06_output_height=str(height))
    if view(arm) == "producer":
        doc.nodes["render"].params.update(output_view=["retained_level0"], observed_image=["1"])
    parameter = doc.nodes["map_15704"].params["recipe"]
    pattern = json.loads(parameter[0])
    authenticated((json.dumps(pattern, indent=2)+"\n").encode(), PATTERN_SHA)
    if arm.endswith("-black"):
        branch, = pattern["branches"]
        rectangle, = branch["rectangles"]
        branch["base_rgba8"][:3] = [0, 0, 0]
        rectangle["rgba8"][:3] = [0, 0, 0]
        parameter[0] = json.dumps(pattern, separators=(",", ":"))
    return authenticated(compiler.emit_semantic_graph_text(doc).encode("utf-8"), PROJECTIONS[arm])


PROJECTIONS = {
    "producer": "8928581cfd1ee1e72dd5950bdc685ec9e4f7d7ba0518f7ff06ad6daa7799e482",
    "producer-black": "8fbccf3fe0a2914f794d7e20485d1dd192523a48caea6ddb25be2fbe9b496943",
    "receiver": "c5b2493b26592dc7aee1010bd59c05fde7f68692eedc66d9fa8b5de1d513fa51",
    "receiver-black": "6823086517d011eb3ffe1c967ec6a4fcd35d37511fc4b32f19116973780bd366",
}


def package_models(packages, scratch, deadline):
    """Independently reassemble each complete NWP from its authenticated editable source."""
    import nw06_retained as retained
    import nwp_package as nwp
    import rebind_package
    from retained_geometry_native import bounded_file
    from retained_sampling_native import json_file

    models = {}
    for arm in ARMS:
        folder = packages / arm
        path = folder / "source.nwgraph"
        text = authenticated(bounded_file(path, 2 * 1024**2), PROJECTIONS[arm])
        if text != deadline.call("project authenticated source " + arm, source_text, arm):
            raise ValueError("foreign sampled material projection")
        raw = bounded_file(folder / "material.nwp", nwp.MAX_PACKAGE_BYTES)
        model = deadline.call("admit ordinary sampled material package", nwp.decode_package, raw, allow_dev=False)
        rebound = deadline.call("reconstruct sampled material package", rebind_package.rebind_raster,
                                path, raw, scratch / (arm + "-rebound.nwp"))
        report = json_file(folder / "build.json")
        if not (model.flags == 1 and model.capability.toolchain_identity == "dxc:1.8.2407.7"
                and model.capability.toolchain_dxc_version == "1.8.2407.7"
                and rebound["canonical_semantic_digest"] == report["source_graph"]["canonical_semantic_digest"]
                and rebound["semantic_digest_test_identity"] is report["source_graph"]["semantic_digest_test_identity"] is False
                and json_file(folder / "compile-count.json") == {"actual_compiles":141, "shader_slots":220}):
            raise ValueError("wrong compiler, canonical source digest or direct compiler count")
        doc, errors = compiler.parse_graph_text(text.decode())
        if errors:
            raise ValueError("invalid sampled material source")
        leaf = deadline.call("select all sampled material roles " + arm, retained.lower_program, doc)
        recipes = {p.parameter_id:p.value for p in leaf.parameters if p.type == "retained_geometry_recipe_v1"}
        if not ([(i, len(data)) for i,data in sorted(recipes.items())] == [(150,127892), (151,437184), (152,196816)]
                and recipes == {p.parameter_id:p.value for p in model.parameters if p.type == "retained_geometry_recipe_v1"}
                and (len(leaf.resources), len(leaf.initialization), len(leaf.frame_body), len(leaf.shaders), len(leaf.roots))
                    == (103,849,198,220,21)
                and sum(op.opcode == "init.dispatch" for op in model.initialization) == 94):
            raise ValueError("wrong sampled material recipe or schedule inventory")
        models[arm] = model, leaf.shaders
    for view_name in ("producer", "receiver"):
        a,b = (models[arm][0] for arm in (view_name, view_name+"-black"))
        if ((a.resources, a.parameters, a.root_signatures, a.initialization, a.frame)
                != (b.resources, b.parameters, b.root_signatures, b.initialization, b.frame)
                or [x.shader_id for x,y in zip(a.shaders, b.shaders, strict=True) if x != y] != [828]):
            raise ValueError("black material edit changed anything outside WorkCS")
    return models
