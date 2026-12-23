"""Assemble the editable silent Theta study outside the production catalog."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import shutil

import matte_peers
import subtract_keys

HERE = Path(__file__).resolve().parent
SAMPLES = HERE.parents[4] / "samples"
THETA = SAMPLES / "theta"
MASTER_SHA = "b223bdfa895ce367ce369be623a85a3f76df682c9e65851b0078fa8e9ee37820"
MARKER_SHA = "e73eea5d7ad38561dbd6f6c98679ec2a5fea5aa1652035bab9f0ba1a0ef7a6a5"
SILENCE_SHA = "73798d9c083f7b96dd1b14a8892f1e9506bd197c777a84038532355a4320d0aa"


def prepare(output: Path, *, exact_subtract: bool = True) -> Path:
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
    if exact_subtract:
        if not subtract_keys.CUES.keys() <= inputs.keys():
            raise ValueError("the six eligible subtract peers no longer belong to this master")
        for name in subtract_keys.CUES:
            raw = inputs[name].read_text(encoding="utf-8")
            framed[name] = subtract_keys.apply(name, raw, framed.get(name, raw))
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
    print(prepare(parser.parse_args().output))
