"""Extract only exact authenticated R6 rosters, never expose negatives to INIT."""
import hashlib
import json
import os
from pathlib import Path
import time
import zipfile


def receive(phase):
    deadline = time.monotonic() + 30
    rosters = {
        "original": ("r6-original", {"arm9.nwp", "arm11.nwp", "wrong9.nwp", "wrong11.nwp", "observer.bin"}),
        "permit": ("", {"permit.json", "r6-replay.json"}),
        "capture": ("r6-capture", {"observations.json", "arm9-vertices.bin", "arm9-indices.bin",
                                  "arm11-vertices.bin", "arm11-indices.bin"}),
    }
    for kind in {"permit": ("original",), "capture": ("original", "permit"),
                 "result": ("permit", "capture")}[phase]:
        target, roster = rosters[kind]
        archive = Path(kind + ".zip")
        digest = json.loads(os.environ[kind.upper()])["digest"]
        if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
            raise ValueError("archive changed")
        dest = Path("build") / target
        dest.mkdir(parents=True, exist_ok=not target)
        with zipfile.ZipFile(archive) as z:
            if sorted(z.namelist()) != sorted(roster) or sum(i.file_size for i in z.infolist()) > 134217728:
                raise ValueError("foreign roster")
            for item in z.infolist():
                if item.orig_filename != item.filename or (item.external_attr >> 16) & 0o170000 not in (0, 0o100000):
                    raise ValueError("unexpected member")
                if phase == "capture" and item.filename.startswith("wrong"):
                    continue
                with (dest / item.filename).open("xb") as output:
                    output.write(z.read(item))
        archive.unlink()
        if time.monotonic() >= deadline:
            raise TimeoutError("late intake")


if __name__ == "__main__":
    receive(os.environ["PHASE"])
