"""Stage the source presentation bands and per-viewport optics on six eligible Common peers."""
from hashlib import sha256
from pathlib import Path
import json
import math
import shlex
import struct

import gen5_motion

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


# Source viewport header, end of the animation sequence and identical stored
# ZoomX/ZoomY (binary32). These are direct viewer roles, not an RTT camera.
VIEWPORTS = {
    "red_wells.nwgraph":       (88172,  88516, 0x3f4147ae),
    "interlock.nwgraph":       (190236, 190660, 0x3f000000),
    "orbital_transit.nwgraph": (105284, 105628, 0x3f800000),
    "long_runway.nwgraph":     (109576, 110176, 0x3ea3d70a),
    "highway_lattice.nwgraph": (116096, 116696, 0x3ee147ae),
    "generation5.nwgraph":     (92480,   93664, 0x3f800000),
}


def vertical_fov(name):
    zoom, = struct.unpack("<f", struct.pack("<I", VIEWPORTS[name][2]))
    # Source zoom_y * sector aspect 2; 960 source viewport rows per 1080
    # FHD rows with the pinned 16:9 choice. Width spans the whole frame.
    return math.degrees(2 * math.atan(1 / (zoom * 2 * (8/9))))


def check_lens(raw, name):
    offset, end, zoom = VIEWPORTS[name]
    header = struct.unpack_from("<13I", raw, offset)
    # No store name, links, string parameters or blob in these six records.
    if (header[0], header[6], header[9], header[12], raw[offset+52:offset+56]) != (
            0xf0, 0x08000112, 0, 0, bytes(4)):
        raise ValueError(f"{name}: wrong viewport layout")
    p = offset + 56
    size, flags = struct.unpack_from("<2I", raw, p)
    if (size != 3 or flags != (0 if name == "red_wells.nwgraph" else 3) or
            struct.unpack_from("<4I", raw, p+44) != (0, 0, zoom, zoom)):
        raise ValueError(f"{name}: wrong viewport flags, center or lens")
    p += 18 * 4
    for _ in range(header[10]):
        _, _, _, opcode, parameter, kind, _, _ = struct.unpack_from("<8I", raw, p)
        p += 32
        if opcode >= 0x80:
            if opcode & 0xf0 != 0x90 or parameter not in (3, 6) or opcode & 8:
                raise ValueError(f"{name}: non-pose parameter store")
        if kind == 4:
            length, = struct.unpack_from("<I", raw, p)
            p += 4 + ((length + 3) // 4) * 4
        else:
            p += 4 * {0:0, 1:4, 2:1, 3:1, 5:0, 6:2, 7:2}[kind]
    if p != end:
        raise ValueError(f"{name}: unexpected viewport animation extent")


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
        check_lens(raw, name)
    gen5_motion.check_original(project)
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
    ix, = (i for i, line in enumerate(lines) if line.startswith("  param scene "))
    scene = json.loads(shlex.split(lines[ix])[2])
    for camera in scene["cameras"]:
        for shot in camera["shots"]:
            if shot["projection"]["aspect"] != 16/9:
                raise ValueError(f"{name}: stock camera does not use a 16:9 full-frame projection")
            shot["projection"]["fov_degrees"] = vertical_fov(name)
    if name == "generation5.nwgraph":
        gen5_motion.apply(scene)
    lines[ix] = "  param scene " + json.dumps(json.dumps(scene, sort_keys=True, separators=(",", ":")))
    return "\n".join(lines)+"\n"


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Check the original event roles and matte parameters.")
    parser.add_argument("project", type=Path)
    print(f"{check_original(parser.parse_args().project)} pinned events, direct lenses, source bands and Gen5 motion verified")
