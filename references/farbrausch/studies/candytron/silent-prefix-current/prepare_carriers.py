"""Opt-in editable current prefix with the real FX9 carrier-only scene."""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from prepare import prepare, STUDIES, SAMPLE

HERE = Path(__file__).resolve().parent
BASE_SHA = "daa44f116ac3800693f87ac123bb57281597fb1ec50bed0093b89f1c685c5a74"
MASTER_SHA = {
    24: "6f4d3bb82193f3f3dd73cbfb8133f8c93e9f11f8ea530132bd79184e5b429226",
    25: "baf19ef3db47f5af060bbe8e261e1f44bfef6708ae7771cdc1993a674af8c4dd",
}
OLD_NAME = "blau_raum_fx9.nwgraph"
OLD_SHA = "88a43fcdcb86175ffea3e76e1ff5989f1351884c5979bca572464e40c60a6a0d"
CARRIERS = STUDIES / "blau-raum-fx9-carriers/carriers.nwgraph"
NEW_NAME = "fx9-carriers.nwgraph"
NEW_SHA = "5e5ac83ec0341e5b5479dc086a7e1b2c355414ddc7fcd7bb1b197883eae51f73"
OLD_CLIP = ('node clip_18 nw.film.clip@1.0.0 frequency=initialization residency=logical\n'
            '  param label "18 blau_raum_fx9 - environment witness"\n'
            '  param production "blau_raum_fx9.nwgraph"\n'
            '  param duration 99543\n  param local_start 0\n'
            '  input previous clip_17.out\n')
NEW_CLIP = OLD_CLIP.replace("environment witness", "original carrier banks only").replace(OLD_NAME, NEW_NAME)


def checked(path, expected):
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError(f"{path.name}: carrier variant source mismatch")
    return data


def prepare_variant(cuts, out, *, sample=SAMPLE, carriers=CARRIERS):
    if cuts not in MASTER_SHA:
        raise ValueError("supported cut counts: 24, 25")
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    checked(HERE / "prepare.py", BASE_SHA)
    layer = checked(carriers, NEW_SHA)
    with TemporaryDirectory() as temp:
        candidate = Path(temp) / "prefix"
        prepare(cuts, candidate, sample=sample)
        master = candidate / "candytron.nwgraph"
        text = checked(master, MASTER_SHA[cuts]).decode()
        checked(candidate / OLD_NAME, OLD_SHA)
        if text.count(OLD_CLIP) != 1 or (candidate / NEW_NAME).exists():
            raise ValueError("exact carrier cut ownership required")
        text = text.replace(OLD_CLIP, NEW_CLIP, 1).replace(
            f"# Candytron experiment: silent, editable {cuts}-cut prefix (not a release).",
            f"# Candytron experiment: silent, editable {cuts}-cut prefix with FX9 carriers only (not a release).", 1)
        master.write_text(text, encoding="utf-8", newline="\n")
        (candidate / NEW_NAME).write_bytes(layer)
        # Only the temporary variant is changed. The control's placeholder is
        # still reproducible from prepare.py, and its repository blob is intact.
        (candidate / OLD_NAME).unlink()
        shutil.copytree(candidate, out)
    print(f"FX9 carrier-only source [3914912,4014455); master {sha256(text.encode()).hexdigest()}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cuts", type=int, choices=(24, 25))
    cli.add_argument("new_directory", type=Path)
    args = cli.parse_args()
    prepare_variant(args.cuts, args.new_directory)
