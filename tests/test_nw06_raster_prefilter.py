"""Finite pre-gain addition through the ordinary grouped raster contract."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_raster as raster
import nw06_raster_contract as contract
import nw06_raster_spatial as spatial
from test_nw06_raster_spatial import recipe as legacy_recipe


def recipe(addition=(128, 17, 61)):
    return dict(legacy_recipe(), version=2, input_gain_code=127, input_add_rgb8=list(addition))


def document(addition=(128, 17, 61)):
    graph = compiler.load_graph(ROOT / "fixtures/nw06/indexed-cage/two-points.nwgraph")
    graph.settings.update(nw06_output_width="64", nw06_output_height="48")
    graph.nodes["render"].version = contract.PREFILTER_VERSION
    graph.nodes["render"].params["rgb_filter"] = [json.dumps(recipe(addition), separators=(",", ":"))]
    return graph


def test_recipe_v2_requires_explicit_selection_and_preserves_v1_rejection():
    raw = recipe((0, 255, 128))
    admitted = spatial.read_recipe(raw, version=2)
    assert admitted.input_add_rgb8 == (0, 255, 128)
    raw["input_add_rgb8"][0] = 99
    assert admitted.input_add_rgb8 == (0, 255, 128)
    assert spatial.read_recipe(legacy_recipe()).input_add_rgb8 is None
    for value, selected in ((recipe(), 1), (legacy_recipe(), 2), (recipe(), True), (recipe(), 2.0), (recipe(), 3)):
        with pytest.raises(ValueError, match="rgb_filter"):
            spatial.read_recipe(value, version=selected)
    wrong = dict(legacy_recipe(), input_add_rgb8=[0, 0, 0])
    with pytest.raises(ValueError, match="expected fields"):
        spatial.read_recipe(wrong)


def test_recipe_v2_rejects_noninteger_extra_missing_and_nonfinite_addition():
    invalid = (None, {}, (), [0, 0], [0, 0, 0, 0], [True, 0, 0], [1.0, 0, 0],
               [-1, 0, 0], [256, 0, 0], [float("nan"), 0, 0], [float("inf"), 0, 0])
    for value in invalid:
        with pytest.raises(ValueError, match="rgb_filter"):
            spatial.read_recipe(dict(recipe(), input_add_rgb8=value), version=2)
    for name in ("missing", "extra", "duplicate", "nonfinite"):
        raw = recipe()
        if name == "missing":
            del raw["input_add_rgb8"]
        elif name == "extra":
            raw["input_add_alpha8"] = 255
        text = json.dumps(raw)
        if name == "duplicate":
            text = text[:-1] + ',"input_add_rgb8":[0,0,0]}'
        elif name == "nonfinite":
            text = text.replace('[128, 17, 61]', '[NaN, 17, 61]')
        with pytest.raises(ValueError, match="rgb_filter"):
            spatial.read_recipe(raster.strict_json(text, "rgb_filter"), version=2)


def test_v7_inherits_two_point_indexed_closure_and_requires_recipe_v2():
    valid = document()
    assert not compiler.validate_graph_document(valid)
    scene = raster.read(valid)
    assert scene.primary.cage and scene.light and scene.light_aux and scene.directional is None
    assert scene.rgb_filter.input_add_rgb8 == (128, 17, 61)
    for mutation in ("missing-filter", "v1-recipe", "v6-recipe2", "missing-light", "same-light", "old-point", "room-as-cage"):
        graph = deepcopy(valid)
        render = graph.nodes["render"]
        if mutation == "missing-filter":
            del render.params["rgb_filter"]
        elif mutation == "v1-recipe":
            render.params["rgb_filter"] = [json.dumps(legacy_recipe())]
        elif mutation == "v6-recipe2":
            render.version = contract.TWO_POINT_VERSION
        elif mutation == "missing-light":
            del render.inputs["light_aux"]
        elif mutation == "same-light":
            render.inputs["light_aux"] = render.inputs["light"]
        elif mutation == "old-point":
            point = graph.nodes[render.inputs["light_aux"][0]]
            point.version = "1.0.0"
            del point.params["specular"]
        else:
            render.inputs["mesh"] = render.inputs["mesh_aux"]
        assert compiler.validate_graph_document(graph), mutation


def test_zero_addition_preserves_entire_legacy_generated_program():
    new = document((0, 0, 0))
    old = deepcopy(new)
    old.nodes["render"].version = contract.TWO_POINT_VERSION
    raw = recipe((0, 0, 0))
    raw["version"] = 1
    del raw["input_add_rgb8"]
    old.nodes["render"].params["rgb_filter"] = [json.dumps(raw)]
    assert raster.lower_program(new) == raster.lower_program(old)
    assert "SpatialPreAdd" not in spatial.seed(raster.read(new))


def test_addition_changes_only_the_seed_with_existing_schedule_and_scratch():
    a, b = raster.lower_program(document((0, 0, 0))), raster.lower_program(document())
    assert replace(a, shaders=()) == replace(b, shaders=())
    changed = [(left.generated.entry_point, right.generated.hlsl) for left, right in zip(a.shaders, b.shaders, strict=True) if left != right]
    assert len(changed) == 1 and changed[0][0] == "RasterSpatialSeedCS"
    assert "SpatialPreAdd(" in changed[0][1]
    scratch = [resource for resource in b.resources if resource.pass_family == contract.SPATIAL_FAMILY]
    assert len(scratch) == 2 and all((row.width, row.height, row.size_bytes) == (17, 13, 884) for row in scratch)
    assert len(b.shaders) == 16 and len(b.frame_body) == 39
    assert sum(row.opcode == "init.dispatch" for row in b.initialization) == 8
    assert {row.convention for row in b.roots if row.family == contract.INIT_FAMILY} == {"compute.nw06.raster_init.v3"}
