"""Reproduce the two source-owned Global42 entry-pose geometry branches in one viewport."""
from hashlib import sha256
from pathlib import Path
import argparse
import re

HERE = Path(__file__).resolve().parent
ROOM = ("blau-raum-fx1-entry-room/room.nwgraph", "224eaf4b661945e33f92ec95e6f76caca481a77d736ab8a698f80dc68b4343c4")
SOLID = ("blau-raum-fx1-entry-object/object.nwgraph", "f6c3c9f9d683d090a656b1b41cd3753cd7a714ea1c64d029ff13ad9d9852c119")


def read_pinned(path, digest):
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"{path.name}: source digest mismatch")
    return data


def nodes(text):
    return {m[1]: m[0] for m in re.finditer(r"(?m)^node (\w+) [^\n]+(?:\n  [^\n]*)*", text)}


def compose(source):
    text = read_pinned(source, "11ef6a83302afd02cd702725558eb5886932f96b79d0deee246ed5b6512b5aeb").decode("latin1")
    shot = text.split("  store water;", 1)[1].split("  store blau_raum_fx1;", 1)[0].split("  FXResetAlloc();", 1)[1]
    # Linked branches are the preexisting walk_scene_room and the distinct third
    # mesh, not the deforming character that precedes the two light additions.
    landmarks = ("  load walk_scene_room;", "  AddScene();", "  NewMesh(1,19);", "  Cube(9,6,14,0);",
                 "  store _temp0061;", "  load _temp0061;", "  AddScene();", "  LabelScene(39);", "  Viewport(")
    rest = shot
    for item in landmarks:
        before, sep, rest = rest.partition(item)
        if not sep:
            raise ValueError(f"Global42 source no longer contains ordered landmark {item!r}")
    room_text, solid_text = [read_pinned(HERE.parent/p, h).decode() for p,h in (ROOM, SOLID)]
    room, solid = nodes(room_text), nodes(solid_text)
    both = set(room) & set(solid)
    if both != {"camera", "common", "screen", "light_0", "light_1", "viewport"} or any(
        room[k] != solid[k] for k in both - {"viewport"}
    ):
        raise ValueError("two inputs do not describe the same camera, lights, parent and screen")
    v = room["viewport"]
    if re.sub(r"(?m)^  input (mesh|material|scene)_0 [^\n]+\n", "", v) != re.sub(
        r"(?m)^  input (mesh|material|scene)_0 [^\n]+\n", "", solid["viewport"]
    ):
        raise ValueError("unmatched render contract")
    extra = re.findall(r"(?m)^  input (?:mesh|material|scene)_0 [^\n]+$", solid["viewport"])
    if len(extra) != 3:
        raise ValueError("expected one solid mesh/material/scene tuple")
    room["viewport"] = v.replace(":[0]", ":[0,1]", 1).replace(
        "  input light_0 ", "\n".join(x.replace("_0 ", "_1 ", 1) for x in extra) + "\n  input light_0 ", 1)
    if ":[0,1]" not in room["viewport"]:
        raise ValueError("expected two prototype IDs")
    room.update({k:v for k,v in solid.items() if k not in both})
    keys = sorted(room)
    return room_text.split("node camera ",1)[0] + "\n\n".join(room[k] for k in keys) + "\n\n" + "".join(
        f"layout {k} {20+(i%5)*280} {80+(i//5)*170}\n" for i,k in enumerate(keys))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("original_csl", type=Path)
    ap.add_argument("--emit", action="store_true", help="write the reconstructed graph to stdout")
    a = ap.parse_args()
    result = compose(a.original_csl)
    if a.emit:
        print(result, end="")
    elif result != (HERE/"entry.nwgraph").read_text():
        raise SystemExit("editable graph differs from its source reconstruction")
    else:
        print("PASS: original source order and two distinct owners reproduced")
