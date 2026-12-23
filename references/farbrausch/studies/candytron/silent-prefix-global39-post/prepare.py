"""Generate an editable silent prefix using the filtered third-collapse room at cut 25."""
import argparse
from hashlib import sha256
import importlib.util
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

STUDIES = Path(__file__).resolve().parents[1]
BASE_PREPARE = STUDIES / "silent-prefix/prepare.py"
FILTERED = STUDIES / "zusammenbruch3-post/room.nwgraph"
BASE_MASTER = "baf19ef3db47f5af060bbe8e261e1f44bfef6708ae7771cdc1993a674af8c4dd"
BASE_LEAF = "c19d4e0207e6154ba87098d3db728eaf40509af7fad9b74afdfe8b0efbb4ef20"
FILTERED_LEAF = "a795b611bead887ff8f27e9ee0aa47679f8699656e5dfbacd330784974e711c7"


def check(path, expected):
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError(f"{path.name}: source changed; recheck this assembly")
    return data


def prepare(out):
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    filtered = check(FILTERED, FILTERED_LEAF)
    spec = importlib.util.spec_from_file_location("candytron_silent_prefix", BASE_PREPARE)
    original = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)

    with TemporaryDirectory() as temp:
        candidate = Path(temp) / "prefix"
        original.prepare(25, candidate)
        check(candidate / "candytron.nwgraph", BASE_MASTER)
        leaf = candidate / "global39.nwgraph"
        check(leaf, BASE_LEAF)
        leaf.write_bytes(filtered)
        # copytree creates the new directory exclusively; never edit a prepared
        # CAT control, shipping graph or an existing output directory in place.
        shutil.copytree(candidate, out)
    print(f"Global39 filtered: [5541693,5777597); child {FILTERED_LEAF}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("new_directory", type=Path)
    prepare(cli.parse_args().new_directory)
