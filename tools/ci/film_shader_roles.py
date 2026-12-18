"""Closed entry contract for the independent Common film program replay.

The expected role comes from authenticated source lowering and the actual
scheduled dispatch, never from the sealed program's own entry name.
"""
import re
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from film_glare_wire import STAGES as GLARE_STAGES

# The fixed title pass is admitted only by an explicit fixture replay call.
# All admitted entries use (8,8,1) and target cs_6_0.
ENTRIES = frozenset(("CSMain", "FilmPrepare", "FilmRefit", *GLARE_STAGES))
_LAYERED_COMPOSITOR = "FilmCompose"


def entry_name(entry_point, *, layered_compositor=False):
    admitted = {_LAYERED_COMPOSITOR} if layered_compositor else ENTRIES
    if type(entry_point) is not str or entry_point not in admitted:
        raise ValueError("solid surface replay: unsupported Common film entry")
    return entry_point.encode("ascii")


def validate_entry(lines, entry_point, *, layered_compositor=False):
    """Require the scheduled compute entry, group, and exact DXIL metadata.

    This is a structural check only. Container validation and exact canonical
    IR comparison remain the responsibility of SolidSurfaceReplay.
    """
    entry = entry_name(entry_point, layered_compositor=layered_compositor)
    metadata = rb'![0-9]+ = !\{void \(\)\* @' + entry + rb', !"' + entry + rb'", null, ![0-9]+, ![0-9]+\}'
    if (lines.count(b"; NumThreads=(8,8,1)") != 1
            or lines.count(b"define void @" + entry + b"() {") != 1
            or sum(re.fullmatch(metadata, line) is not None for line in lines) != 1):
        label = "primary" if entry_point == "CSMain" else entry_point
        raise ValueError(f"solid surface replay: not the scheduled Common {label} entry")
    # The supported roles are separate compute programs, never multiple
    # entries in one blob. Do not normalize or select one among competitors.
    for other in ENTRIES - {entry_point}:
        name = other.encode("ascii")
        if b"define void @" + name + b"() {" in lines:
            raise ValueError("solid surface replay: multiple Common film entries")
