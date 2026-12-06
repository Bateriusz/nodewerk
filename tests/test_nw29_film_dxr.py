"""Non-Cube opt-in: authentic authored geometry, ordinary path and independent wire reader."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

import nodewerkc
import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
import nw23_dxr as dxr
import whole_film_dxr as rays

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ci"))
import film_dxr_proof as proof

ROOT = Path(__file__).resolve().parents[1]
GRAPH = ROOT / "fixtures/whole_film/rings.nwgraph"


def test_opt_in_only_accepts_a_full_standalone_film(tmp_path, capsys):
    for graph, name in ((GRAPH, "out.nwp"), (ROOT / "fixtures/nw13/hotel_corridor.inspection.nwgraph", "out.exe")):
        assert nodewerkc.main(["export", str(graph), str(tmp_path/name), "--film-dxr-comparison"]) == 1
        assert "--film-dxr-comparison requires a whole-film .exe" in capsys.readouterr().err
        assert not (tmp_path/name).exists()


def test_neutral_fixture_has_real_independent_views_and_comparison_resources(tmp_path):
    film = composition.read(compiler.load_graph(GRAPH))
    assert [(c.label, c.start, c.end, c.local_start) for c in film.clips] == [
        ("Transit entry", 0, 4800, 0), ("Reverse arc", 4800, 9600, 4800)]
    scene = json.loads(GRAPH.with_name("arc.scene.json").read_bytes())
    assert len({tuple(o["transform"]["position"]) for o in scene["objects"]}) == 3
    assert scene["cameras"][0]["shots"][0]["position"][2] > 0 > scene["cameras"][0]["shots"][1]["position"][2]
    script = rays.resource_script(tmp_path / "é")
    assert script.startswith("#pragma code_page(65001)\n") and "the_cube" not in script
    assert '100 RCDATA' in script and '101 257' in script and '102 258' in script
    assert script.count("film.nwp") == 1 and script.count(rays.SIDE) == 1


def test_real_sidecar_binds_ordinary_graph_and_native_non_cube_inventory(tmp_path):
    dxc = shutil.which("dxc")
    if not dxc:
        return  # Actual pinned DXC/linked PE verification is owned by windows-whole-film-proof.
    doc = compiler.load_graph(GRAPH)
    assets = tmp_path / "assets"
    report = whole.export(doc, assets, dxc=dxc, cache_dir=tmp_path / "cache",
                          allow_unpinned_dxc=True, generic_assets=True)
    package = (assets / "film.nwp").read_bytes()
    info = rays.prepare(GRAPH, assets, report, dxc, "O2", dev=True)
    side = (assets / rays.SIDE).read_bytes()
    assert info["sidecar_sha256"] == dxr.digest(side)
    assert package == (assets / "film.nwp").read_bytes()
    assert info["common_sha256"] == dxr.digest(package) == report["package_sha256"]
    assert info["score_sha256"] == report["score_sha256"]
    assert info["hardware"] == "not_run" and info["default_backend"] == "common"
    assert [(r["slots"], r["route"]) for r in info["cues"]] == [([1], "world"), ([4], "world")]
    _, film = dxr.graph(GRAPH)
    _, routes, slots = proof.rebind(doc, film, package, side, dev=True)
    assert routes == info["cues"] and slots == info["shader_slots"]
    # A finite, structurally valid but wrong first AABB passes the generic parser;
    # the consumer must also bind the actual ray table to the pinned geometry.
    bad = bytearray(side)
    first_box = dxr.HEADER.size + 2*dxr.CUE.size + len(slots)*dxr.ROW.size
    lo = dxr.BOX.unpack_from(bad, first_box)
    dxr.BOX.pack_into(bad, first_box, lo[0]-.125, *lo[1:])
    dxr.inspect_sidecar(bytes(bad), package)
    with pytest.raises(dxr.ComparisonContractError, match="ray boxes"):
        proof.rebind(doc, film, package, bytes(bad), dev=True)

    # Export an entire coherent old pair, NOT a mismatched sidecar. Preserve
    # basename, scene labels, score, cue boundaries, profile and shader IDs.
    old = tmp_path / "previous"
    shutil.copytree(GRAPH.parent, old)
    scene_file = old / "arc.scene.json"
    changed = json.loads(scene_file.read_bytes())
    changed["objects"][0]["transform"]["position"][0] += .125
    scene_file.write_text(json.dumps(changed), encoding="utf-8")
    stale_doc, stale_film = dxr.graph(old / GRAPH.name)
    stale_assets = tmp_path / "stale-assets"
    old_report = whole.export(stale_doc, stale_assets, dxc=dxc, cache_dir=tmp_path / "cache",
                              allow_unpinned_dxc=True, generic_assets=True)
    old_info = rays.prepare(old / GRAPH.name, stale_assets, old_report, dxc, "O2", dev=True)
    stale_pair = [(stale_assets / name).read_bytes() for name in ("film.nwp", rays.SIDE)]
    assert old_info["cues"] == routes and old_info["score_sha256"] == info["score_sha256"]
    assert proof.rebind(stale_doc, stale_film, *stale_pair, dev=True)[1] == routes
    with pytest.raises(dxr.ComparisonContractError, match="scene or frame program drift"):
        proof.rebind(doc, film, *stale_pair, dev=True)
    with pytest.raises(dxr.ComparisonContractError, match="Common SHA mismatch"):
        dxr.inspect_sidecar(side, package + b"x")
    # Same graph duration/schedule/score but different independently authored geometry.
    foreign = GRAPH.with_name("signal.nwgraph")
    with pytest.raises(dxr.ComparisonContractError, match="frame program drift"):
        rays.prepare(foreign, assets, report, dxc, "O2", dev=True)
    cxx = shutil.which("c++") or shutil.which("clang++")
    if cxx:
        exe = tmp_path / "native"
        subprocess.run([cxx, "-std=c++20", "-O1", "-DNW23_VERIFY_EXPORTED=1", "-I", "src",
                        "-I", "src/package", "tests/nw23_cube_cli.cpp", "src/package/nwp_format.cpp",
                        "-o", str(exe)], cwd=ROOT, check=True, timeout=180)
        result = subprocess.run([str(exe), str(assets / "film.nwp"), str(assets / rays.SIDE)],
                                capture_output=True, text=True, check=True, timeout=30)
        assert "verified cues:2 shaders:2 boxes:6 parent_words:0" in result.stdout


def test_rings_two_actual_cpu_previews_and_standalone_import(tmp_path):
    help_result = subprocess.run([sys.executable, "-IB", str(ROOT / "tools" / "ci" / "film_dxr_proof.py"), "--help"],
                                 cwd=tmp_path, check=True, capture_output=True, text=True, timeout=30)
    assert "{stage,verify}" in help_result.stdout
    _, film = dxr.graph(GRAPH)
    rows = proof.references(film, tmp_path)
    assert [(r["tick"], r["local_tick"], r["label"]) for r in rows] == [
        (2400, 2400, "Transit entry"), (7200, 7200, "Reverse arc")]
    for row in rows:
        image = (tmp_path / row["file"]).read_bytes()
        header = b"P6\n96 54\n255\n"
        assert image.startswith(header) and len(image) == len(header)+96*54*3
        assert len(set(image[len(header):])) > 32
        assert row["sha256"] == dxr.digest(image)
    assert rows[0]["sha256"] != rows[1]["sha256"]
