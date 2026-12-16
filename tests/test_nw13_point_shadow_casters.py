"""Neutral source, CPU, cost and role boundaries for point-shadow participation."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import film_point_shadow_casters as casters
import nw03_compiler as compiler
import nw13_film as film
import nw20_whole_film as whole

SOURCE = ROOT / "fixtures/release-samples/point-shadow/neutral-stock.nwgraph"


def document(selected=True):
    doc = compiler.load_graph(SOURCE)
    if selected:
        production(doc, lambda p: p.update(point_shadow_casters={"version": 1, "exclude": ["excluded"]}))
    return doc


def edit(doc, field, change):
    root = doc.nodes["film"]
    value = json.loads(root.params[field][0])
    change(value)
    root.params[field] = [json.dumps(value, sort_keys=True, separators=(",", ":"))]


def production(doc, change):
    edit(doc, "production", change)


def admit(doc):
    return film.admit_film(doc, doc.nodes["film"])


def test_omitted_feature_keeps_original_shader_and_scene_bytes():
    assert sha256(SOURCE.read_bytes()).hexdigest() == "d82f695f3c48763ece3fd399415bd890dae64f0ed7b16556d08f26005a3f9df2"
    stock = document(False)
    original = film.emit(stock, stock.nodes["film"], entry_point="CSMain")
    assert sha256(original.encode()).hexdigest() == "b7d0b0ed5b590dabd4c5bf1dde721cf5504cbe0a5192476ccaa10cb30928bcd4"
    for selected in (False, True):
        doc = document(selected)
        (_, recipes, bounds, scene, settings, _), _, _ = admit(doc)
        blob = film.packed_scene(scene, recipes, bounds, settings["rendering"]["epsilon"])
        assert sha256(blob).hexdigest() == "ec2ae4d40e52158b6f86586926041622f341b26cf4680fb8ac060a0f55e8beef"


@pytest.mark.parametrize("value", [None, [], {}, {"version": 1},
    {"version": True, "exclude": ["excluded"]}, {"version": 1.0, "exclude": ["excluded"]},
    {"version": 2, "exclude": ["excluded"]}, {"version": 1, "exclude": []},
    {"version": 1, "exclude": "excluded"}, {"version": 1, "exclude": [True]},
    {"version": 1, "exclude": ["excluded", "excluded"]},
    {"version": 1, "exclude": ["Excluded"]}, {"version": 1, "exclude": ["solid"]},
    {"version": 1, "exclude": ["excluded"], "include": []}])
def test_strict_closed_source_rejects_bad_policy(value):
    doc = document()
    production(doc, lambda p: p.update(point_shadow_casters=value))
    with pytest.raises(ValueError, match="point_shadow_casters"):
        admit(doc)


@pytest.mark.parametrize("members", [
    '"version":1,"version":1,"exclude":["excluded"]',
    '"version":1.0,"exclude":["excluded"]',
    '"version":1e0,"exclude":["excluded"]',
    '"version":1,"exclude":["excluded"],"exclude":["excluded"]',
])
def test_original_json_duplicate_and_numeric_spelling_is_rejected(members):
    doc = document(False)
    root = doc.nodes["film"]
    root.params["production"] = [root.params["production"][0][:-1] + ',"point_shadow_casters":{' + members + '}}']
    with pytest.raises(ValueError, match="point_shadow_casters"):
        admit(doc)


@pytest.mark.parametrize("types", [(), ("directional",), ("point", "directional"), ("ambient", "point")])
@pytest.mark.parametrize("solid", [False, True])
def test_every_authored_light_must_be_point_even_with_bare_or_v1_materials(types, solid):
    doc = document()
    def lights(scene):
        sample = scene["lights"][0]
        scene["lights"] = [dict(sample, id=f"lamp{i}", type=kind) for i, kind in enumerate(types)]
    edit(doc, "scene", lights)
    if solid:
        production(doc, lambda p: p.update(solid_surface={"version": 1, "materials": {"receiver": {
            "color": {"axes": [[1, 0, 0], [0, 1, 0]], "phase": [0, 0],
                      "low": [.1, .2, .3], "high": [.6, .7, .8]}}}}))
    with pytest.raises(ValueError, match="every authored light"):
        admit(doc)


@pytest.mark.parametrize("key,value", [("shadows", False), ("reflection_bounces", 1),
                                      ("work_profile", "verification-v1")])
def test_incompatible_rendering_fails_before_emission(key, value):
    doc = document()
    production(doc, lambda p: p["rendering"].update({key: value}))
    with pytest.raises(ValueError, match="point_shadow_casters"):
        film.emit(doc, doc.nodes["film"], entry_point="CSMain")


@pytest.mark.parametrize("key", ["analytic_surfaces", "projected_surface", "screen_layers", "media"])
def test_other_feature_families_do_not_silently_ignore_caster_policy(key):
    doc = document()
    production(doc, lambda p: p.update({key: {}}))
    with pytest.raises(ValueError):
        admit(doc)


def test_optimization_target_and_alternate_runtime_overrides_fail_closed(tmp_path):
    doc = document()
    doc.settings["optimization"] = "O0"
    with pytest.raises(ValueError, match="O2"):
        admit(doc)
    doc = document()
    rows, diagnostics = compiler.lower_to_fused_hlsl(doc, target="cs_6_5")
    assert not rows and any("point_shadow_casters" in d["message"] for d in diagnostics)
    rows, diagnostics = compiler.lower_to_fused_hlsl(doc)
    assert not diagnostics and len(rows) == 1
    with pytest.raises(ValueError, match="O2"):
        compiler.compile_generated_shader(rows[0], tmp_path / "must-not-exist.dxil",
                                          dxc_executable="missing-dxc", optimization="O0")
    assert not list(tmp_path.iterdir())
    with pytest.raises(ValueError, match="point_shadow_casters"):
        film.emit_reconstruction(doc, doc.nodes["film"], entry_point="CSMain")
    with pytest.raises(ValueError, match="point_shadow_casters"):
        film.compile_inline_ray_payload(doc, tmp_path, "missing-dxc")


def test_coalesced_object_ordinals_and_work_budget_boundary():
    policy = casters.parse({"version": 1, "exclude": ["e", "b", "c"]}, ("a", "b", "c", "d", "e"))
    assert policy.ids == ("b", "c", "e") and policy.ordinals == {1, 2, 4}
    assert policy.ranges == ((1, 2), (4, 4)) and policy.leaf_work == 24
    stock = document(False)
    selected = document()
    before = admit(stock)[2]
    after = admit(selected)[2]
    assert before["work_units"] == 631 and after["work_units"] == 751
    assert after["point_shadow_caster_pixel_work"] == 120
    assert after["point_shadow_caster_dispatch_work"] == 120 * 3072
    production(selected, lambda p: p["rendering"].update(resource_budget={"max_pixel_iterations": 750}))
    with pytest.raises(ValueError, match="point-shadow caster selection"):
        admit(selected)
    production(stock, lambda p: p["rendering"].update(resource_budget={"max_pixel_iterations": 750}))
    assert admit(stock)[2]["work_units"] == 631


@pytest.mark.parametrize("extent", [(1920, 1080), (2560, 1440), (3840, 2160)])
def test_primary_role_alone_changes_at_each_production_extent(extent):
    def lower(selected):
        doc = document(selected)
        production(doc, lambda p: p["rendering"].update(width=1920, height=1080))
        doc.settings.update(nw05_output_width="1920", nw05_output_height="1080")
        clip = SimpleNamespace(graph=compiler.emit_semantic_graph_text(doc), target="neutral.nwgraph",
                               label="neutral", start=0, end=2400, local_start=0)
        return whole.scene_program(clip, 0, 16, 1, extent)
    stock, chosen = lower(False), lower(True)
    assert stock[:2] == chosen[:2] and stock[3] == chosen[3]
    original, actual = stock[2], chosen[2]
    assert [s.entry_point for s in actual] == ["CSMain", "FilmPrepare", "FilmRefit"]
    assert original[0].hlsl != actual[0].hlsl
    assert [s.hlsl for s in original[1:]] == [s.hlsl for s in actual[1:]]
    assert [s.hlsl.count(casters.MARKER) for s in actual] == [1, 0, 0]
    assert "(!occlusion || pointShadowCaster(leaf))" in actual[0].hlsl
    assert "pointShadowCaster(node)" not in actual[0].hlsl
    assert actual[0].hlsl.index("if(!boundHit(origin,ray,begin,rayEnd,branch.low,branch.high))") < actual[0].hlsl.index("pointShadowCaster(leaf)")


def test_neutral_shadow_membership_preserves_primary_depth_and_other_blocker():
    docs = {"stock": document(False), "selected": document(), "global": document(False), "removed": document(False)}
    production(docs["global"], lambda p: p["rendering"].update(shadows=False))
    edit(docs["removed"], "scene", lambda s: s.update(objects=[o for o in s["objects"] if o["id"] != "excluded"]))
    results = {name: film.FrameOracle(doc, doc.nodes["film"]).sample(0) for name, doc in docs.items()}
    assert results["stock"][1] == results["selected"][1]
    anchors = {(34, 17): ((.053, .049, .045), (.33723189463566, .2931749614667163, .24911802829777252)),
               (46, 13): ((.053, .049, .045), (.053, .049, .045)),
               (7, 7): ((.38374817499811564, .525100848303717, .6664535216093184),) * 2}
    for (x, y), pair in anchors.items():
        offset = 4 * (y * 64 + x)
        for name, expected in zip(("stock", "selected"), pair, strict=True):
            assert results[name][0][offset:offset + 3] == pytest.approx(expected, abs=1e-12)
    other = 4 * (13 * 64 + 46)
    assert results["global"][0][other] - results["selected"][0][other] > .1
    visible = 7 * 64 + 7
    assert results["removed"][1][visible] - results["selected"][1][visible] > 1
    permuted = document()
    edit(permuted, "scene", lambda s: s.update(objects=[s["objects"][2], s["objects"][0], s["objects"][1]]))
    oracle = film.FrameOracle(permuted, permuted.nodes["film"])
    assert oracle.scene.film_point_shadow_casters.ordinals == {2}
    assert oracle.sample(0)[:2] == results["selected"][:2]
