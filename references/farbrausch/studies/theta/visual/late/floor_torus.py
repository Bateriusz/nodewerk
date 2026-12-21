"""Rebuild or check Theta's editable late floor from the pinned final project."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shlex
import struct
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[5]
sys.path.insert(0, str(ROOT / "tools"))
import nw06_multipart as image
import nw06_retained_procedural as geometry
import nwp_retained_procedural as wire

PIN = "abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48"
ASSET = HERE / "floor-torus.assembly.json"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def string(raw, offset):
    n, = struct.unpack_from("<I", raw, offset)
    return raw[offset+4:offset+4+n].decode("latin-1"), offset + 4 + ((n + 3) & ~3)


def parameters(raw, offset, opcode):
    header = struct.unpack_from("<13I", raw, offset)
    require(header[0] == opcode, "unexpected source operator")
    count = header[6]
    name, offset = string(raw, offset + 52)
    links = []
    for _ in range((count >> 12) & 15):
        link, offset = string(raw, offset)
        links.append(link)
    return name, links, struct.unpack_from(f"<{count & 255}I", raw, offset)


def floats(words):
    return list(struct.unpack(f"<{len(words)}f", struct.pack(f"<{len(words)}I", *words)))


def derive(project):
    raw = project.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN, "expected Theta final 1.01")
    require(struct.unpack_from("<3I", raw, 249620) == (1806, 448 << 16, 512 << 16)
            and parameters(raw, 213324, 0x06)[0] == "floortorus", "wrong event 103")
    torus = parameters(raw, 209040, 0x83)[2]
    major, minor = torus[:2]
    outer, inner, phase, arc = floats(torus[2:6])
    require(arc == 1 and torus[6] == 2, "expected closed torus with bottom origin")
    mask, *scale = parameters(raw, 209572, 0x88)[2]
    _, link, mat = parameters(raw, 210540, 0x96)
    mask_uv, *uv, source, dest = parameters(raw, 212760, 0x89)[2]
    require(mask == mask_uv == 0 and source == dest == 5 and mat == (0, 0)
            and link == ["mat.BWSquareWaveFB2"], "wrong mask, UV domain or pass")
    scale, uv = floats(scale), floats(uv)
    orient = floats(parameters(raw, 212864, 0xc3)[2])
    def step(tag, srt):
        return dict(op=tag, mask=0, srt=srt)
    # Decompose the source's 187.25 scale to fit assembly6's per-step limit.
    steps = [step("position_srt", [1,1,1,0,0,0,0,inner,0]),
             step("position_srt", [8,1,8,0,0,0,0,0,0]),
             step("position_srt", [scale[0]/8, scale[1], scale[2]/8, *scale[3:]]),
             step("uv_srt", uv), step("position_srt", orient)]
    primitive = dict(major=major, minor=minor, outer=outer, inner=inner, phase=phase)
    owner = dict(version=6, material=1820, source_pass=mat[1],
                 parts=[dict(kind="closed_torus", primitive=primitive, steps=steps)])

    name, layers, _ = parameters(raw, 217472, 0xd0)
    require(name == link[0] and layers == ["tex.BWSquareWave"] + [""]*6
            and parameters(raw, 49412, 0x02)[0] == layers[0], "wrong texture owner")
    width, height, rgba = parameters(raw, 46248, 0x21)[2]
    require(rgba == 0xff000000, "expected black base")
    rectangles = []
    for offset in (46716, 48000, 48348, 48908):
        brush = parameters(raw, offset, 0x39)[2]
        require(brush[6] == 0xffffffff and brush[9:] == (0, 0), "expected white default brush")
        rectangles.append(floats((*brush[:6], *brush[7:9])))
    texture = dict(width=1 << width, height=1 << height,
                   branches=[dict(rectangles=rectangles, transforms=[])], blur=[0,0], transforms=[])
    return owner, texture


def check(owner, texture):
    recipe = json.loads(ASSET.read_text(encoding="utf-8"))
    require(owner == recipe, "checked-in floor differs from source")
    scene = geometry.read(recipe)
    require(geometry.verify(scene) == 480, "floor triangle count changed")
    packed = wire.payload(scene, 1, 0)  # local test owner, not a shipping resource ID
    require(wire.decode(packed) == (1, 0, scene), "retained assembly round trip failed")
    mesh, repeat = geometry.prepare_part(scene.parts[0])
    require(not repeat and len(mesh.points) == len(mesh.faces) == 240, "unexpected floor topology")
    # Closed-form source ring and face-space UV; independent of the step-by-step interpreter.
    for k, point in enumerate(mesh.points):
        i, j = divmod(k, 4)
        ring, angle = math.tau*(j+.5)/4, math.tau*(i/60+.008)
        radius = (math.sin(ring)*.125-.5)*187.25
        expected = (radius*math.cos(angle), (.125-.125*math.cos(ring))*.001-11.616999626159668,
                    -radius*math.sin(angle))
        for actual, ref, tolerance in zip(point, expected, (.0003,.0000005,.0003), strict=True):
            require(abs(actual-ref) <= tolerance, "floor vertex differs from source ring")
        face = mesh.faces[k]
        corners = [(i,j),(i+1,j),(i+1,j+1),(i,j+1)]
        require(face.corners == tuple((u%60)*4+v%4 for u,v in corners), "bad wrap/winding")
        for p,(u,v) in zip(face.uv, corners, strict=True):
            require(max(abs(x-y) for x,y in zip(p, (15-16*u/60, .1+3.755*v/4, -2), strict=True))
                    < .000003, "incorrect corner UV or seam")
    # Consume the existing source-equivalent image, without duplicating its asset or baking pixels.
    graph = (ROOT / "samples/theta/wormhole.nwgraph").read_text(encoding="utf-8")
    lines = graph.split("\nnode square_wave nw.texture.channels15@1.0.0 ", 1)[1].splitlines()
    tag, key, value = shlex.split(lines[1])
    require((tag, key) == ("param", "recipe") and json.loads(value) == texture,
            "Wormhole's named editable square wave no longer matches the original four brushes")
    image.image_recipe(texture)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="licensed theta_final.k")
    parser.add_argument("--write", type=Path, help="write an independent assembly copy to a new file")
    args = parser.parse_args()
    owner, texture = derive(args.project)
    if args.write:
        with args.write.open("x", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps(owner, indent=2) + "\n")
    else:
        check(owner, texture)
        print("OK: source floor; 240 vertices, 480 triangles, 960 corner UVs; four editable brushes.")
