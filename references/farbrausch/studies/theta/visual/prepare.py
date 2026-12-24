"""Assemble the editable silent Theta study outside the production catalog."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil

import matte_peers
import subtract_keys
from gen7 import runway_camera, runway_points
from gen8 import highway, highway_light, white_plates, black_arc
from gen6 import orbital_camera
from gen6.lighting import orbital_lights
from gen6.white_cylinder import cylinder as orbital_cylinder

HERE = Path(__file__).resolve().parent
SAMPLES = HERE.parents[4] / "samples"
THETA = SAMPLES / "theta"
MASTER_SHA = "b223bdfa895ce367ce369be623a85a3f76df682c9e65851b0078fa8e9ee37820"
MARKER_SHA = "e73eea5d7ad38561dbd6f6c98679ec2a5fea5aa1652035bab9f0ba1a0ef7a6a5"
SILENCE_SHA = "73798d9c083f7b96dd1b14a8892f1e9506bd197c777a84038532355a4320d0aa"


GEN9_BASE = "c745acb119a3f9e4269d76ed73453390c20fb01ed429c0ab5c5907dbddf75f44"
GEN9_GRID = "ec229b6fffecf885cb922cef503242455ea1ec8c762892e7a212f6f5af93f6f5"


def gen9_join(city: str, grid: str) -> str:
    """Stage the established city and the source 956 finite grid as one editable peer."""
    if hashlib.sha256(city.encode()).hexdigest() != GEN9_BASE or hashlib.sha256(grid.encode()).hexdigest() != GEN9_GRID:
        raise ValueError("generation9: source changed before the finite grid join")
    def parameter(graph, key):
        prefix = "  param " + key + " "
        line, = (x for x in graph.splitlines() if x.startswith(prefix))
        return line, json.loads(json.loads(line[len(prefix):]))
    def update(graph, old, key, value):
        new = "  param " + key + " " + json.dumps(json.dumps(value, separators=(",", ":"), allow_nan=False, sort_keys=True))
        return graph.replace(old+"\n", new+"\n", 1)
    scene_line, scene = parameter(city, "scene")
    _, donor_scene = parameter(grid, "scene")
    object_, = donor_scene["objects"]
    material, = donor_scene["materials"]
    scene["objects"].append(object_)
    # In the joined scene a light actually exists. A zero specular term
    # keeps source mat.White independent of the inherited city headlight.
    scene["materials"].append(dict(material, specular=0))
    production_line, product = parameter(city, "production")
    _, donor_product = parameter(grid, "production")
    product["finite_patches"] = donor_product["finite_patches"]
    city = update(update(city, scene_line, "scene", scene), production_line, "production", product)
    # Copy only the donor enclosure, not its camera, light or present chain.
    enclosure, = re.findall(r"^node grid_956_enclosure [^\n]+\n  param half_extents [^\n]+\n", grid, flags=re.M)
    join = ("node joined_grid_city nw.geom.library@1.0.0 frequency=initialization residency=logical\n"
            "  input a city_library.out\n  input b grid_956_enclosure.out\n")
    return (city.replace("node film ", enclosure+join+"node film ", 1)
            .replace("  input geometry city_library.out\n", "  input geometry joined_grid_city.out\n", 1)
            + "layout grid_956_enclosure 960 1320\nlayout joined_grid_city 1200 1320\n")


def prepare(output: Path, *, exact_subtract: bool = True, source_gen6_pose: bool = True,
            source_gen6_points: bool = True, source_gen6_cylinder: bool = True,
            source_gen7_pose: bool | None = None, source_gen8: bool | None = None,
            source_gen8_light: bool | None = None,
            source_gen8_plates: bool | None = None,
            source_gen8_arc: bool | None = None, source_gen7_lights: bool | None = None) -> Path:
    """Materialize editable stock peer inputs; never write into shipping samples."""
    output = output.resolve()
    if output.is_relative_to(SAMPLES) or output.is_relative_to(HERE):
        raise ValueError("use a new directory outside the samples and study sources")
    # Use normalized source text so an ordinary Windows CRLF checkout also works.
    source = (THETA / "theta.nwgraph").read_text(encoding="utf-8")
    if hashlib.sha256(source.encode()).hexdigest() != MASTER_SHA:
        raise ValueError("shipping master changed; reconcile the study before staging")
    peers = set(re.findall(r"^  param production ([a-z0-9_]+\.nwgraph)$", source, re.M))
    peers.update(re.findall(r"^  param source ([a-z0-9_]+\.json)$", source, re.M))
    master = source.replace("theta_marker_clock.song.json", "visual_clock.song.json").replace(MARKER_SHA, SILENCE_SHA)
    inputs = {name: (HERE if name == "generation9.nwgraph" else THETA) / name for name in peers}
    inputs["visual_clock.song.json"] = HERE / "visual_clock.song.json"
    if not all(p.is_file() for p in inputs.values()):
        raise FileNotFoundError("missing study composition peer")
    # Validate all six source preimages before exposing any new output directory.
    if not matte_peers.PINS.keys() <= inputs.keys():
        raise ValueError("the six eligible band peers no longer belong to this master")
    framed = {name: matte_peers.apply(name, inputs[name].read_text(encoding="utf-8"))
              for name in matte_peers.PINS}
    if source_gen6_pose:
        name = "orbital_transit.nwgraph"
        framed[name] = orbital_camera.apply(framed[name])
    if exact_subtract:
        if not subtract_keys.CUES.keys() <= inputs.keys():
            raise ValueError("the six eligible subtract peers no longer belong to this master")
        for name in subtract_keys.CUES:
            raw = inputs[name].read_text(encoding="utf-8")
            framed[name] = subtract_keys.apply(name, raw, framed.get(name, raw))
    # The source-point projection is admitted only on the exact normal camera
    # and matte/subtract receiver corpus. Historical optics/subtract arms retain
    # their original three-lamp control; never reinterpret an old receipt.
    if source_gen6_pose and source_gen6_points and exact_subtract:
        name = "orbital_transit.nwgraph"
        framed[name] = orbital_lights.apply(framed[name])
        if source_gen6_cylinder:
            framed[name] = orbital_cylinder.authored(framed[name])
    # Earlier historical switches must continue reproducing their original
    # whole corpus. An explicit True can select the independent Gen7 pose on
    # an earlier Gen6 stage if the exact Gen7 receiver is available.
    if source_gen7_pose is None:
        source_gen7_pose = exact_subtract and source_gen6_pose and source_gen6_points and source_gen6_cylinder
    if source_gen7_pose:
        name = "long_runway.nwgraph"
        framed[name] = runway_camera.apply(framed[name])
    if source_gen8 is None:
        source_gen8 = source_gen7_pose and source_gen6_pose and source_gen6_points and source_gen6_cylinder and exact_subtract
    if source_gen8:
        name = "highway_lattice.nwgraph"
        framed[name] = highway.authored(framed[name])
    if source_gen8_light is None:
        source_gen8_light = source_gen8 and source_gen7_pose and source_gen6_pose and source_gen6_points and source_gen6_cylinder and exact_subtract
    if source_gen8_light:
        if not source_gen8:
            raise ValueError("Gen8 source light requires its source camera")
        name = "highway_lattice.nwgraph"
        framed[name] = highway_light.apply(framed[name])
    if source_gen8_plates is None:
        source_gen8_plates = source_gen8_light and source_gen8 and source_gen7_pose and source_gen6_pose and source_gen6_points and source_gen6_cylinder and exact_subtract
    if source_gen8_plates:
        if not source_gen8_light:
            raise ValueError("Gen8 source plates require the source viewport light")
        name = "highway_lattice.nwgraph"
        framed[name] = white_plates.apply(framed[name])
    if source_gen8_arc is None:
        source_gen8_arc = source_gen8_plates and source_gen8_light and source_gen8 and source_gen7_pose and source_gen6_pose and source_gen6_points and source_gen6_cylinder and exact_subtract
    if source_gen8_arc:
        if not source_gen8_plates:
            raise ValueError("Gen8 source arc requires the source plate peer")
        name = "highway_lattice.nwgraph"
        framed[name] = black_arc.apply(framed[name])
    # New lighting is appended to the ordinary full visual staging profile.
    # An explicit historical switch must keep its entire archived corpus.
    if source_gen7_lights is None:
        source_gen7_lights = all((source_gen8_arc, source_gen8_plates, source_gen8_light, source_gen8,
                                  source_gen7_pose, source_gen6_pose, source_gen6_points, source_gen6_cylinder, exact_subtract))
    if source_gen7_lights:
        name = "long_runway.nwgraph"
        framed[name] = runway_points.apply(framed[name])
    framed["generation9.nwgraph"] = gen9_join(
        inputs["generation9.nwgraph"].read_text(encoding="utf-8"),
        (HERE/"gen9_white_grid/study/gen9-white-grid.nwgraph").read_text(encoding="utf-8"))
    output.mkdir(parents=True, exist_ok=False)
    for name, path in sorted(inputs.items()):
        if name in framed:
            (output / name).write_text(framed[name], encoding="utf-8", newline="\n")
        else:
            shutil.copyfile(path, output / name)
    graph = output / "theta.nwgraph"
    graph.write_text(master, encoding="utf-8", newline="\n")
    return graph


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="a new, empty-by-construction directory")
    parser.add_argument("--historical-gen6-camera", action="store_true",
                        help="stage the preceding visual corpus with its old Gen6 proxy camera")
    parser.add_argument("--historical-gen6-lights", action="store_true",
                        help="stage the preceding visual corpus with its source camera and three proxy lamps")
    parser.add_argument("--historical-gen6-no-cylinder", action="store_true",
                        help="stage the preceding five-source-point visual corpus without the original 19-sided hull")
    parser.add_argument("--historical-gen7-camera", action="store_true",
                        help="stage the preceding visual corpus with eight historical runway camera shots")
    parser.add_argument("--historical-gen8-highway", action="store_true",
                        help="stage the preceding visual corpus without the original highway camera and terminal marker")
    parser.add_argument("--historical-gen8-light", action="store_true",
                        help="retain preceding source-camera and marker peer with proxy lights")
    parser.add_argument("--historical-gen8-plates", action="store_true",
                        help="retain preceding source-camera, marker and light peer without the plates")
    parser.add_argument("--historical-gen8-arc", action="store_true",
                        help="retain preceding source-camera, marker, light and plates without the black arc")
    parser.add_argument("--historical-gen7-lights", action="store_true", help="retain the prior three Long Runway lamps")
    args = parser.parse_args()
    print(prepare(args.output, source_gen6_pose=not args.historical_gen6_camera,
                  source_gen6_points=not args.historical_gen6_lights,
                  source_gen6_cylinder=not args.historical_gen6_no_cylinder,
                  source_gen7_pose=False if args.historical_gen7_camera else None,
                  source_gen8=False if args.historical_gen8_highway else None,
                  source_gen8_light=False if args.historical_gen8_light else None,
                  source_gen8_plates=False if args.historical_gen8_plates else None,
                  source_gen8_arc=False if args.historical_gen8_arc else None,
                  source_gen7_lights=False if args.historical_gen7_lights else None))
