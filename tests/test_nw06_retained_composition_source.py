"""Live source admission and neutral model-bank controls, without shader export."""
from copy import deepcopy
import json
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_contract as contract
import nw06_retained_layout as abi
from retained_composition_cases import composition_document, program, put


def test_mixed_geometry_and_five_model_lit_batch_have_only_live_owners():
    document = composition_document()
    assert not compiler.validate_graph_document(document)
    scene = retained.read(document)
    assert scene.version == 8 and len(scene.models) == 6
    assert [row[2] for row in scene.plan.geometries] == [2, 1, 1]
    assert scene.batches[1].models == (1, 2, 3, 4, 5)
    assert scene.plan.header[4:14] == (36, 3, 3, 3, 6, 3, 7, 3, 5, 3)
    assert all(row[abi.INSTANCE_COUNT] == (5 if row[29] == 1 else 1) for row in scene.plan.draws)
    assert struct.pack("<f", scene.materials[2].post_rgb[2]) == struct.pack("<I", 0x80000000)


def test_minimum_closure_has_no_padding_or_dummy_producer():
    document = composition_document()
    render = document.nodes["render"]
    raw = program(document)
    raw["materials"] = raw["materials"][:1]
    raw["batches"] = raw["batches"][:1]
    put(render, "surface_program", raw)
    for port in tuple(render.inputs):
        if port not in ("geometry_0", "image_0", "model_0"):
            del document.nodes[render.inputs.pop(port)[0]]
    assert not compiler.validate_graph_document(document)
    scene = retained.read(document)
    assert scene.plan.header[5:11] == (1, 1, 1, 1, 1, 1)


def test_palette_order_is_data_identity_even_when_union_is_unchanged():
    document = composition_document()
    before = retained.read(document)
    raw = program(document)
    raw["batches"][1]["models"].reverse()
    put(document.nodes["render"], "surface_program", raw)
    after = retained.read(document)
    assert before.models == after.models
    assert before.plan.instances != after.plan.instances
    assert sorted(before.plan.instances) == sorted(after.plan.instances)
    assert before.plan.encode() != after.plan.encode()


@pytest.mark.parametrize("case", ["gap", "shared", "dead", "wrong-output", "assembly4", "assembly6",
    "image3", "model3", "old-renderer", "future-renderer", "unused-model", "unused-image", "unused-geometry",
    "unknown-material", "wrong-range", "unlit-caster", "no-lit", "lit-front", "wrong-sampler", "boolean-model",
    "too-many-models", "different-clock", "nontranslation-common", "duplicate-json", "subnormal", "nonfinite",
    "radius", "foreign-field", "sparse-materials"])
def test_source12_rejects_outside_the_closed_contract(case):
    document = composition_document()
    render = document.nodes["render"]
    raw = program(document)
    if case == "gap": render.inputs["geometry_3"] = render.inputs.pop("geometry_2")
    elif case == "shared":
        render.inputs["model_5"] = render.inputs["model_4"]
        del document.nodes["model5"]
    elif case == "dead": render.inputs.pop("image_2")
    elif case == "wrong-output": render.inputs["model_0"] = ("model0", "image")
    elif case in ("assembly4", "assembly6", "image3", "model3", "old-renderer", "future-renderer"):
        name, version = {"assembly4": ("geometry0", "4.0.0"), "assembly6": ("geometry0", "6.0.0"),
            "image3": ("image0", "3.0.0"), "model3": ("model0", "3.0.0"),
            "old-renderer": ("render", "11.0.0"), "future-renderer": ("render", "14.0.0")}[case]
        document.nodes[name].version = version
    elif case == "unused-model": raw["batches"][1]["models"] = [1,2,3,4]
    elif case == "unused-image": raw["materials"][2]["image"] = 1
    elif case == "unused-geometry": raw["batches"] = raw["batches"][:2]
    elif case == "unknown-material": raw["batches"][0]["material"] = 0
    elif case == "wrong-range": raw["batches"][0]["material"] = 71
    elif case == "unlit-caster": raw["batches"][2]["casts_shadow"] = True
    elif case == "no-lit":
        for row in raw["materials"]: row.update(role="unlit_mul2", sampling="uv0_point_wrap_nomip_v1")
        for row in raw["batches"]: row["casts_shadow"] = False
    elif case == "lit-front": raw["materials"][0]["cull"] = "front"
    elif case == "wrong-sampler": raw["materials"][0]["sampling"] = "uv0_point_wrap_nomip_v1"
    elif case == "boolean-model": raw["batches"][0]["models"] = [False]
    elif case == "too-many-models": raw["batches"][0]["models"] = [0]*33
    elif case in ("different-clock", "radius"):
        recipe = json.loads(document.nodes["model0"].params["transforms"][0])
        if case == "different-clock": recipe["clock"]["offset"] = 1
        else: recipe["stages"][0]["scale"] = [32,32,32]
        put(document.nodes["model0"], "transforms", recipe)
    elif case == "nontranslation-common":
        node = deepcopy(document.nodes["model0"]); node.node_id = "common"
        recipe = json.loads(node.params["transforms"][0]); recipe["stages"][0]["scale"] = [2,2,2]
        put(node, "transforms", recipe); document.nodes["common"] = node
        render.inputs["scene_translation"] = ("common", "out")
    elif case == "subnormal": raw["materials"][0]["post_rgb"][0] = 1e-40
    elif case == "nonfinite": raw["materials"][0]["post_rgb"][0] = float("inf")
    elif case == "foreign-field": raw["materials"][0]["ambient"] = [0,0,0]
    elif case == "sparse-materials": raw["materials"].append(dict(raw["materials"][0], id=50))
    put(render, "surface_program", raw)
    if case == "duplicate-json":
        render.params["surface_program"][0] = render.params["surface_program"][0].replace('"version":1', '"version":1,"version":1')
    assert compiler.validate_graph_document(document)


def test_source_version_only_extends_the_renderer_and_preserves_legacy_maps():
    assert set(contract.V12_OPERATORS) == {"nw.render.retained_passes"}
    assert contract.V6_OPERATORS == {
        "nw.render.retained_passes": contract.V5_OPERATORS["nw.render.retained_passes"],
        "nw.mesh.assembly": contract.OPERATORS["nw.mesh.assembly"],
    }
    assert contract.V6_OPERATORS["nw.render.retained_passes"] == contract.V5_OPERATORS["nw.render.retained_passes"]
    assert set(contract.V12_OPTIONAL_INPUTS["nw.render.retained_passes"]) == (
        set(contract.V12_OPERATORS["nw.render.retained_passes"][2]) - {"geometry_0", "image_0", "model_0"})
