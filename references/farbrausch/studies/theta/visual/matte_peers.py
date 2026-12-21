"""Re-author the original final root bands on the six eligible existing Common peers."""
from hashlib import sha256
from pathlib import Path
import json
import shlex
import struct

# Exact normalized stock source, not a general graph or arbitrary-file transformer.
PINS = {
    "red_wells.nwgraph": "f6bb5d4ea7b5f55bf2075e768c6d6f347816c3bfa773d12d3a128f86cfc3568d",
    "interlock.nwgraph": "312d658f1b36261d5001ad508b058092625953609feb9bfb3ffa83db91d8f45a",
    "orbital_transit.nwgraph": "fc69f5b781100114f6f1df1035c66b342ba3f31d4387f0eb0e1a428eff89e52f",
    "long_runway.nwgraph": "c4f42c40f732624bac045c029d74a31453982c975064087a753ba4149d812dc4",
    "highway_lattice.nwgraph": "5436ca5c0ee40d75b0219e37fae6d6ec409f11078756577337b2bf2d23fd8803",
    "generation5.nwgraph": "4eceb9f00e5d30d39ed2f0d43fb78cc0789970f6a37fed96008042052cd20def",
}


# Offset of the event in the pinned final project's static event table,
# child gate, and half-open original beat interval. Not new authored time.
EVENTS = {
    "red_wells.nwgraph": (238920, 698, 80, 112),
    "interlock.nwgraph": (244432, 1623, 112, 128),
    "orbital_transit.nwgraph": (238808, 828, 160, 208),
    "long_runway.nwgraph": (239472, 858, 208, 224),
    "highway_lattice.nwgraph": (239584, 926, 224, 288),
    "generation5.nwgraph": (239032, 727, 288, 320),
}


def root_bands():
    # 16:9 player setting and 2:1 master viewport. Original draw order:
    # Ipp_Layer 528 bottom and 527 top, then the two outside PaintHole strips.
    records = (("subtract", 56070, 61895, 65280), ("subtract", 3641, 9466, 65280),
               ("multiply", 0, 3641, 0), ("multiply", 61895, 65536, 0))
    return [dict(blend=op, rect_q16=[0, y0, 65536, y1], base_rgb_q16=[code]*3,
                 offset_q16=[0]*3) for op, y0, y1, code in records]


def check_original(project):
    from source_camera import presentation
    # Verifies the complete source hash, band material and both original rectangles.
    if presentation(project)[2] != root_bands():
        raise ValueError("the editable rows do not match the final project")
    raw = Path(project).read_bytes()
    for name, (offset, gate, start, end) in EVENTS.items():
        if struct.unpack_from("<3I", raw, offset) != (gate, start << 16, end << 16):
            raise ValueError(f"{name}: wrong source event")
    return len(EVENTS)


def apply(name, source):
    if name not in PINS or sha256(source.encode("utf-8")).hexdigest() != PINS[name]:
        raise ValueError(f"{name}: source changed; reconcile the Theta band study before staging")
    lines = source.splitlines()
    ix, = (i for i, line in enumerate(lines) if line.startswith("  param production "))
    tag, key, raw = shlex.split(lines[ix])
    production = json.loads(raw)
    if (tag, key) != ("param", "production") or production["screen_layers"]["version"] not in (1, 2):
        raise ValueError(f"{name}: expected the existing Common screen-layer role")
    production["screen_layers"]["version"] = 2
    production["screen_layers"]["layers"].extend(root_bands())
    lines[ix] = "  param production " + json.dumps(json.dumps(production, sort_keys=True, separators=(",", ":")))
    return "\n".join(lines)+"\n"


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Check the original event roles and matte parameters.")
    parser.add_argument("project", type=Path)
    print(f"{check_original(parser.parse_args().project)} pinned event roles and two source bands verified")
