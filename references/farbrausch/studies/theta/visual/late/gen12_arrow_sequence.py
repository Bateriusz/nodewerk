"""Materialize the scene peers for the editable silent Gen12 Arrow master [512,515)."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

import gen12_lights as light


def main(project, out):
    raw = project.read_bytes()
    out.mkdir()  # Never overwrite an existing export.
    master = light.HERE / "gen12-arrow-512-515.nwgraph"
    song = json.loads((light.HERE / "terminal/terminal-clock.song.json").read_bytes())
    song["duration_ticks"] = light.sample(515) - light.sample(512)
    with tempfile.TemporaryDirectory() as scratch:
        for beat in (512, 513, 514):
            p = Path(scratch) / str(beat)
            light.produce(raw, p, beat)
            for i in range(len(light.STUDIES[beat][0]) - 1):
                shutil.copyfile(p / f"gen12-light-{i}.nwgraph", out / f"arrow-{beat}-{i}.nwgraph")
    (out / "arrow-clock.song.json").write_text(json.dumps(song), encoding="utf-8")
    sha = hashlib.sha256(light.nw13_audio.compile_to_nwas(song)).hexdigest()
    d = light.compiler.load_graph(master)
    light.require(d.nodes["score"].params["sha256"] == [sha], "incorrect silent timing carrier")
    shutil.copyfile(master, out / master.name)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("new_directory", type=Path)
    args = cli.parse_args()
    main(args.project, args.new_directory)
