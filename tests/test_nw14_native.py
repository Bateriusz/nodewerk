"""Native-film regressions, runnable without a GPU. Test DXIL is not hardware evidence."""
import json
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import nw03_compiler as compiler
import nw05_export as export
import nw09_export
import nw13_artifact_measure as measure
import nw13_film as film
import nw13_production as production
import nwp_package as nwp


ROOT = Path(__file__).resolve().parents[1]
SOURCE = "fixtures/nw14/hotel_corridor.production.json"


def source():
    doc = production.load_production(ROOT, SOURCE)
    graph, _ = production.film_graph(ROOT, doc)
    return doc, graph, compiler._reachable_shader_roots(graph)[0]


def test_fullhd_source_graph_and_portable_package(tmp_path, monkeypatch):
    doc, graph, root = source()
    rebuilt = tmp_path / "import.nwgraph"
    production.import_graph(ROOT, doc, rebuilt)
    assert rebuilt.read_bytes() == (ROOT / doc["graph"]).read_bytes()
    small = json.loads((ROOT / "fixtures/nw13/hotel_corridor.inspection.production.json").read_text())
    for key in ("scene", "geometry", "song", "fixed_ticks", "particles", "effects", "transport_script"):
        assert doc[key] == small[key]
    assert {k:v for k,v in doc["rendering"].items() if k not in {"width", "height", "work_profile"}} == {
        k:v for k,v in small["rendering"].items() if k not in {"width", "height", "work_profile"}}
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST", "1")
    path = ROOT / doc["graph"]
    result = export.export_graph(path, tmp_path / "export", allow_test_payloads=True,
            settings=export.ExportSettings(memory_budget=measure.film_memory_budget(path)),
            audio_song_payload=production.playback_song(ROOT, doc, graph=graph),
            dxc_executable=nw09_export._test_dxc(tmp_path / "dxc"))
    artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
    model = artifact.manifest["film_workload"]
    assert model["raster"] == [1920, 1080]
    assert model["max_particle_evaluations"] == 2 * 240 * 135 * doc["particles"]["emitter"]["count"]
    assert model["max_particle_evaluations"] < model["max_particle_coverage_tests"] // 90
    assert model["work_units"] <= model["work_limit"]
    assert artifact.package.history[0].state_bytes == 1920 * 1080 * 16
    assert artifact.package.audio_song == production.playback_song(ROOT, doc, graph=graph)
    assert not nwp.validate_package_model(artifact.package)
    assert all(tuple(o.value for o in cmd.operands[:3]) == (240, 135, 1) for cmd in artifact.package.frame
               if cmd.opcode in ("frame.dispatch", "frame.simulation_step"))


def test_swept_broad_phase_covers_all_objects_and_respects_hierarchy():
    _, graph, root = source()
    _, _, bounds, scene, settings, _ = film.read_film(graph, root)
    tree = film._bounds_tree(scene, bounds, settings["rendering"]["epsilon"])
    def leaves(node):
        lo, hi, child = node
        if isinstance(child, int):
            return [child]
        for lower, upper, _ in child:
            assert all(a <= b <= c <= d for a,b,c,d in zip(lo, lower, upper, hi))
        return leaves(child[0])+leaves(child[1])
    assert sorted(leaves(tree)) == list(range(len(scene.objects)))
    hlsl = film.emit(graph, root, entry_point="NativeFilm")
    assert "firstbitlow(mask)" in hlsl and "query.Abort()" in hlsl
    assert hlsl.index("hit.localHit=p;") < hlsl.index("uint i=hit.objectId;") < hlsl.index("normal[axis]+=")
    assert "i+=GROUP_X*GROUP_Y" in hlsl
    assert hlsl.index("prepareDust(lane,group.xy,action,cam)") < hlsl.index("if (pixel.x>=FRAME_WIDTH")
