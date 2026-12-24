"""Assemble the current Water and two collapse leaves without changing CAT receipts."""
import argparse
from hashlib import sha256
import importlib.util
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
STUDIES = HERE.parent
ROOT = next(parent for parent in HERE.parents if (parent / "tools/nw13_audio.py").is_file())
SAMPLE = ROOT / "samples/candytron"
HISTORICAL = STUDIES / "silent-prefix/prepare.py"
HISTORICAL_SHA = "3712bc89b3b12c97bf43dc0dd6bc9f5894e738fe49b7065e39739a0e195a6164"
CURRENT_ROSTER_SHA = "af55c01a873e02ea1f57669e5043a195ea0b0e4db8418a99eff6e1bb126d60e3"
CURRENT_WATER_SHA = "49d40c423ee85802e68a6aff1ba87a0c0cd97560886d17b1ec8e038dd8f01aa3"
FILTERED_SHA = "a795b611bead887ff8f27e9ee0aa47679f8699656e5dfbacd330784974e711c7"


def checked(path, expected):
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError(f"{path.name}: current source mismatch")
    return data


def prepare(cuts, out, *, sample=SAMPLE):
    if cuts not in (24, 25):
        raise ValueError("supported cut counts: 24, 25")
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    checked(HISTORICAL, HISTORICAL_SHA)
    checked(sample / "water.nwgraph", CURRENT_WATER_SHA)
    if cuts == 25:
        checked(STUDIES / "zusammenbruch3-post/room.nwgraph", FILTERED_SHA)

    # Load a private instance of the exact historical assembler. Override only
    # its input selection, NOT its file or its historical control/receipt.
    # The existing silent timing metadata and all original cut math are reused.
    spec = importlib.util.spec_from_file_location("candytron_current_source_assembly", HISTORICAL)
    source = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(source)
    source.SAMPLE = sample
    source.CHILD_SET_SHA = CURRENT_ROSTER_SHA
    end, name, _, _, label = source.ADDITIONS[1]
    source.ADDITIONS = (source.ADDITIONS[0],
                        (end, name, "zusammenbruch3-post/room.nwgraph", FILTERED_SHA, label))
    with TemporaryDirectory() as temp:
        candidate = Path(temp) / "prefix"
        source.prepare(cuts, candidate)
        checked(candidate / "water.nwgraph", CURRENT_WATER_SHA)
        if cuts == 25:
            checked(candidate / "global39.nwgraph", FILTERED_SHA)
        # Never write an existing source directory or old qualification input.
        shutil.copytree(candidate, out)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cuts", type=int, choices=(24, 25))
    cli.add_argument("new_directory", type=Path)
    args = cli.parse_args()
    prepare(args.cuts, args.new_directory)
