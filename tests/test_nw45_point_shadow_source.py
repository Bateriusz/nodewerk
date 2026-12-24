"""Explicit authored-source qualification, outside mandatory neutral engine CI."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import nw03_compiler as compiler
import nw13_film as film
import nw20_composition as composition
import nw20_whole_film as whole
import nw45_point_shadow_source as authority
import point_shadow_shader_verify as programs
import film_point_shadow_casters as casters


def test_exact_gallery_adoption_reverses_one_member_and_keeps_all_content(monkeypatch):
    # This is the original relief-era child, not today's gallery. Its
    # historical material, BVH and caster ordinals must remain exact.
    live = subprocess.check_output(
        ["git","show",f"bfd64449e6911b46b04df84849cd8bc96cee015c:{authority.SOURCE}"], cwd=ROOT)
    raw = authority.prior_gallery(live)
    assert sha256(live).hexdigest() == authority.RELIEF_SHA
    for change in (
        live.replace(br'\"height\":0.041', br'\"height\":0.042', 1),
        live.replace(br'\"height\":1080', br'\"height\":1081', 1),
        live.replace(br'\"exclude\":[', br'\"exclude\": [', 1),
        live.replace(b"hotel_screen",b"hotel_screen_changed",1),
    ):
        assert change != live
        with pytest.raises(ValueError,match="live relief source drift"):
            authority.prior_gallery(change)
        with monkeypatch.context() as pins:
            pins.setattr(authority,"RELIEF_SHA",sha256(change).hexdigest())
            with pytest.raises(ValueError,match="beyond the selected material"):
                authority.prior_gallery(change)
    old = authority.stock_projection(raw)
    assert sha256(raw).hexdigest() == authority.LIVE_SHA
    assert sha256(old).hexdigest() == authority.STOCK_SHA
    assert raw.count(authority.MEMBER) == 1 and raw.replace(authority.MEMBER, b"") == old
    assert sha256(authority.historical_projection(raw)).hexdigest() == authority.PREVIOUS_SHA
    actual, diagnostics = compiler.parse_graph_text(raw.decode())
    previous, old_diagnostics = compiler.parse_graph_text(old.decode())
    assert not diagnostics and not old_diagnostics
    assert actual.nodes["film"].params["scene"] == previous.nodes["film"].params["scene"]
    values, _, report = film.admit_film(actual, actual.nodes["film"])
    scene = values[3]
    assert len(scene.objects) == 200 and len(scene.lights) == 6
    assert scene.film_point_shadow_casters.ids == ("outer_es07_shell",)
    assert scene.film_point_shadow_casters.ordinals == {125}
    import film_scene_table
    # This actual source is the non-identity ordinal/BVH counterexample.
    # Excluding BVH node 125 would affect object 36 and retain the roof.
    for portable in (False, True):
        selected, _, _ = film.admit_film(actual, actual.nodes["film"], portable_scene=portable)
        branches = film_scene_table.flatten(selected[3].film_tree)
        assert branches[125][-1] == 36
        assert branches[155][-1] == 125
        assert list(selected[3].objects)[155] == "paired_ladder_back_1"
        shader = film.emit(actual, actual.nodes["film"], entry_point="CSMain", portable_scene=portable)
        assert "(!occlusion || pointShadowCaster(leaf))" in shader
        assert "pointShadowCaster(node)" not in shader
    assert report["point_shadow_caster_pixel_work"] == 28000
    assert report["work_units"] == 286698
    # An authenticated change to the live and shadow-only digests must
    # still pass the independent historical material and camera boundary.
    for original, wrong in ((b"[-0.375,0,0]", b"[0.375,0,0]"), (b"[0.09375,0.97625]", b"[0,0]")):
        wrong_live = raw.replace(original, wrong)
        assert wrong_live != raw
        with monkeypatch.context() as pins:
            pins.setattr(authority, "LIVE_SHA", sha256(wrong_live).hexdigest())
            pins.setattr(authority, "STOCK_SHA", sha256(wrong_live.replace(authority.MEMBER, b"")).hexdigest())
            with pytest.raises(ValueError, match="registered course source drift"):
                authority.historical_projection(wrong_live)
    bad = raw.replace(b"\n", b"\r\n")
    with pytest.raises(ValueError, match="live source drift"):
        authority.historical_projection(bad)
    monkeypatch.setattr(authority, "LIVE_SHA", sha256(bad).hexdigest())
    with pytest.raises(ValueError, match="differs beyond"):
        authority.historical_projection(bad)


@pytest.mark.parametrize("extent", [(1920, 1080), (2560, 1440), (3840, 2160)])
def test_thirteen_cue_source_changes_only_three_scheduled_primary_programs(tmp_path, extent):
    current = ROOT / "samples/nw45-stairwell"
    historical, selected_source = tmp_path / "historical", tmp_path / "shadow"
    shutil.copytree(current, historical)
    shutil.copytree(current, selected_source)
    child = historical / "end-gallery.nwgraph"
    # Both arms use the separately authenticated registration fixture.
    # Do not back-project the current geometry/lights into this proof.
    registered = authority.calibration_source()
    (selected_source / child.name).write_bytes(registered)
    child.write_bytes(authority.stock_projection(registered))
    def lower(folder):
        document = compiler.load_graph(folder / "nw45-stairwell.nwgraph")
        score = composition.read(document)
        return score, whole.lower_program(document, score, whole.overlay_atlas(score, extent), extent)
    old_film, old = lower(historical)
    selected_film, selected = lower(selected_source)
    assert len(selected_film.clips) == 13
    assert selected_film.score == old_film.score and selected_film.end == old_film.end
    for index in (0, 1, 2, 3, 4, 6):
        assert selected[index] == old[index]
    changed = [i for i, (a, b) in enumerate(zip(old[5], selected[5], strict=True), 1) if a != b]
    demands, _ = programs.source_demands(selected_film, selected[3], selected[5])
    # Other scenes also have legitimate CSMain roles. Select the historical
    # gallery by its authored caster policy, independently of changed slots.
    primary = [
        row for row in demands if row.entry == "CSMain"
        and selected_film.clips[row.cue].target == child.name
        and selected_film.clips[row.cue].sources == {"graph": authority.CALIBRATION_SHA}
        and any(
            feature.name == casters.KEY and feature.version == 1
            and feature.marker == casters.MARKER
            and feature.marker_entries == ("CSMain",)
            for feature in row.authored.features
        )
    ]
    assert [row.cue for row in primary] == [7, 8, 9]
    assert changed == [row.slot for row in primary] == [22, 25, 28]
    assert len({selected[5][row.slot - 1].hlsl_sha256 for row in primary}) == 1
    assert len({row.authored.child_digest for row in primary}) == 1
