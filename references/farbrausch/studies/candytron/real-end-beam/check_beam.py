"""Optional source check/generator for the isolated Candytron 1.01 finale beam."""

import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
import json
from math import cos, sin, tau
from pathlib import Path
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[4] / "tools"))
import nw06_indexed_cage
from nw06_source_tcb import evaluate_q16, read_curve

GRAPH = HERE / "beam.nwgraph"
Q = 65536
SOURCE = {
    "CSL": "11ef6a83302afd02cd702725558eb5886932f96b79d0deee246ed5b6512b5aeb",
    "PAC": "9993154e2f07d49efde3d7815d003f6dca05050036d39705446c37283bdc0228",
    "host": "35f636f7133fcd9d3707c58fb8d98b6bbde17063aa28de498c1cb1c4cada2765",
}
CLOCK = {"numerator": 147, "denominator": 160, "samples_per_beat": 20045}


def require(condition, label):
    if not condition:
        raise ValueError(label)


def pin(path, label):
    data = path.read_bytes()
    require(sha256(data).hexdigest() == SOURCE[label], f"not the pinned 1.01 {label}")
    return data


def q16(text):
    return [(int(token.replace(".", ""), 16) + 2**31) % 2**32 - 2**31
            for token in re.findall(r"0x[0-9a-f]{4}\.[0-9a-f]{4}", text)]


def calls(name, text):
    return re.findall(r"(?<!\w)" + name + r"\(([^;]+)\);", text)


def packed_check(data):
    """Check real packed operator order and the actual global, not an FX comment."""
    pc, table, im, _, _, _, var = struct.unpack_from("<7I", data)
    ops = {}
    while True:
        off, op = pc, data[pc]
        pc += 1
        value = None
        if op == 0:
            value = struct.unpack_from("<i", data, im)[0]
            im += 4
        elif op == 0x20:
            value = struct.unpack_from("<I", data, table + 8 * data[pc])[0]
            pc += 1
        elif op in (0x21, 0x22, 0x23):
            value = int.from_bytes(data[pc:pc + 2], "big")
            pc += 2
        elif 0x30 <= op < 0x40:
            value = struct.unpack_from("<H", data, var)[0]
            var += 2
        elif 0x40 < op < 0x80:
            value = struct.unpack_from("<I", data, table + 4 * (op - 0x40))[0]
            op = 0x20
        ops[off] = op, value
        if op == 1:
            break
    require([ops[i] for i in range(12088, 12093)] == [(0, 3 * Q)] * 3 + [(0, Q), (32, 1)],
            "packed source Cube(3,3,3,1)")
    expected = [(12113, 32, 6), (12119, 32, 4), (12131, 32, 225), (12159, 32, 135),
                (12168, 32, 226), (12178, 32, 227), (12184, 53, 70), (12185, 55, 70),
                (12204, 32, 193), (12226, 32, 194), (12242, 32, 266),
                (12371, 33, 261), (12379, 33, 258), (12414, 32, 260), (12416, 55, 16),
                (12447, 53, 17)]
    require(all(ops[idx] == (op, val) for idx, op, val in expected), "packed beam, order and store identity")


def f32(n):
    return struct.unpack("<f", struct.pack("<f", n))[0]


def matrix(angles):
    sx, sy, sz = map(sin, angles)
    cx, cy, cz = map(cos, angles)
    return ((cy * cz, cy * sz, -sy), (-cx * sz + sx * sy * cz, cx * cz + sx * sy * sz, sx * cy),
            (sx * sz + cx * sy * cz, -sx * cz + cx * sy * sz, cx * cy))


def mul(p, mat):
    return tuple(sum(p[j] * mat[j][i] for j in range(3)) for i in range(3))


def affine(p, row):
    sc, ro, tr = row
    mapped = mul(tuple(x * y for x, y in zip(p, sc, strict=True)), matrix(tuple(tau * x for x in ro)))
    return tuple(x + y for x, y in zip(mapped, tr, strict=True))


def srt(operands):
    values = q16(operands)
    require(len(values) == 9, "expected a source affine stage")
    return tuple(tuple(v / Q for v in values[i:i + 3]) for i in (0, 3, 6))


def clock_tick(beat):
    return -(-(-(-beat * 20045 // Q) * 160) // 147)


def closure(csl, pac, host):
    source = pin(csl, "CSL").decode("latin1")
    packed_check(pin(pac, "PAC"))
    host = pin(host, "host").decode("latin1")
    pattern = r"sAppHandler\(sAPPCODE_PAINT,0\);.*?DXDev->Present\(0,0,0,0\);.*?DSTime\(\);.*?" \
              r"GetCurrentSample\(\) > \(\(0x1af\*60\+15\)\*44100/132\)\)\s+PostQuitMessage\(0\);"
    require(re.search(pattern, host, re.S), "normal source quit requires PAINT, Present and sample update")
    cut = re.search(r"t0=(0x019a\.0000);t1=(0x01bb\.6000);[^\n]+\n  \{([^}]+)}", source)
    require(cut and "load Spline_87; real_end_blend.color" in cut[3]
            and "load Spline_88; real_end_end_rot.rotate" in cut[3]
            and "load real_end; RenderChain();" in cut[3], "source ending callback")
    require("SystemBPM = 132.0;" in source and "SystemBeatMax = 420;" in source, "source beat authority")
    lo, hi = q16(cut[1] + cut[2])
    start, stop = clock_tick(lo), clock_tick(hi)
    quit_sample = ((0x1af * 60 + 15) * 44100) // 132 + 1
    require((start, stop, quit_sample) == (8945252, 9673418, 8644603), "timing identities")
    body = source.split("  store bunt;", 1)[1].split("  store real_end;", 1)[0]
    beam = body.split("  NewMesh(0,0);", 1)[1].split("  Viewport(", 1)[0]
    require(calls("Cube", beam) == ["3,3,3,1"] and calls("Subdivide", beam)==["0x0000.0000,0x0001.0000,2"],
            "authored tessellation, creases and subdivision")
    require(calls("MatBase", beam) == ["0,770,2,0,#ffff8080"] and calls("MatTexture", beam) == ["0,0,3079"]
            and calls("MatFinalizer", beam) == ["0,1,0x0002.9100,0x0000.0082,0x0000.0000"],
            "authored unlit wrapped modelview-projected material")
    require(calls("Flat", beam) == ["#00000000"] and "SetSize(" not in body, "expected stock 256² flat source image")
    require(calls("Scene", beam) == ["[0x0001.0000,0x0001.0000,0x0001.0000],[0x0000.0000,0x0000.0000,0x0000.0000],\n"
                                    "    [0x0000.0000,0x0000.0000,0x0000.0000]"], "beam attachment must be identity")
    mesh, parent = srt(calls("Transform", beam)[0].split(",", 1)[1]), srt(calls("TransScene", beam)[0])
    require(parent[0][0] == parent[0][1] == parent[0][2], "UV cancellation requires a uniform scene parent")
    viewport, = calls("Viewport", body)
    require(",0,1,#ff000000," in viewport, "expected fixed Euler view and one source output")
    cam = q16(viewport)
    zoom = cam[-1] / Q
    constant = lambda row: dict(version=1, keys=[[0, [0, 0, 0]]], base_q16=row, tension_q16=0, continuity_q16=0)
    camera = dict(clock=CLOCK, windows=[dict(local_begin=0, local_end=stop-start, master_begin=start,
                                            cut_begin_q16=lo, cut_end_q16=hi)],
                  position=constant(cam[:3]), euler_radians=constant(cam[3:6]),
                  projection_scale=[zoom, zoom * f32(1.333)], near=.03125, far=64)
    glower, = calls("GlowRect", beam)
    require("#ffffffff" in glower, "white original gradient")
    x, y, rx, ry, hx, hy, alpha, power = q16(glower)
    # All source texels see d.x=0; canonical 1.0 avoids the graph's unrelated authored radius cap.
    max_dx = max(x, 255 * Q // 256 - x)
    require(max_dx < min(hx, Q) and hy == 0, "horizontal saturation is not equivalent")
    texture = dict(version=2, width=256, height=256, base=dict(type="flat", rgba8=[0, 0, 0, 0]),
                   layers=[dict(type="glow_rect", center=[x/Q, y/Q], radius=[rx/Q, ry/Q], half_size=[1, 0],
                                rgba8=[255, 255, 255, 255], alpha=alpha/Q, power=power/Q)])
    last = body.split("  load blender;", 1)[1]
    require("MatBase(0,12290,2,0,#ffff8080);\n  Flat(#00ffffff);" in source and
            "LabelChain(9,-1);" in last, "final multiply owner's flags and label")
    outside = calls("Layer2D", last)[0]
    layer = q16(outside)
    require(layer[4:]==[0, 0, Q, Q, Q, Q, Q, 0, 33423, 32768], "static ending multiplier rectangle detail")
    curve = re.search(r"Spline\(4,([^;]*);\s*((?:SplineKey4\([^;]+;\s*)+)store Spline_87;", source)
    keys = [q16(row) for row in calls("SplineKey4", curve[2])]
    base = q16(re.search(r"^  real_end_blend\.color = (.*);$", source, re.M)[1])
    tension, continuity = q16(curve[1])
    color = dict(version=1, base_q16=base[:3], tension_q16=tension, continuity_q16=continuity,
                 keys=[[row[0], row[1:4]] for row in keys])
    require(keys[2][0] * (hi-lo) // Q + lo < quit_sample * Q // 20045 < hi and keys[2][1:4]==[256,256,-256],
            "source bright key must precede the host quit check")
    layers = dict(version=3, layers=[dict(blend="multiply", rect_q16=layer[:4], color=color)])
    return camera, texture, mesh, parent, layers, quit_sample


def cage_recipe(mesh, parent):
    # Cube grows 3 steps per axis, maps to [-.5,.5], then receives signed mesh SRT.
    ids = {p: i for i, p in enumerate(p for p in product(range(4), repeat=3) if 0 in p or 3 in p)}
    pos = [affine(tuple(x / 3 - .5 for x in p), mesh) for p in ids]
    # GetTransform(sGT_MODELVIEW).TransR cancels translation and applies A^T A=s²I.
    # The source material never reads Cube's per-face UV attribute. Bake the affine XY
    # into the editable uv0 channel and apply the same smooth stencil as position.
    st = parent[0][0] ** 2
    rounded = lambda seq: [round(v, 12) for v in seq]
    uv = [rounded((v[0]*st, v[1]*st)) for v in pos]
    faces, owners = [], []
    for axis, side in product(range(3), (0, 3)):
        b, c = (axis+1)%3, (axis+2)%3
        for m, n in product(range(3), repeat=2):
            ring = []
            for i, j in ((m,n), (m+1,n), (m+1,n+1), (m,n+1)):
                p = [0, 0, 0]
                p[axis], p[b], p[c] = side, i, j
                ring.append(ids[tuple(p)])
            faces.append(ring if side else list(reversed(ring)))
            owners.append((axis, side))
    edges = {(a, face[(i+1)%4]): n*4+i for n, face in enumerate(faces) for i,a in enumerate(face)}
    twins = [0]*len(edges)
    for (a,b), idx in edges.items(): twins[idx] = edges[b,a]
    crease = [4 if owners[i//4] != owners[j//4] else 0 for i,j in enumerate(twins)]
    ranks = [0]*len(edges)
    for pair,(i,j) in enumerate((i,j) for i,j in enumerate(twins) if i<j):
        ranks[i],ranks[j] = 2*pair,2*pair+1
    require(len(pos)==56 and len(faces)==54 and Counter(crease)=={0:144,4:72}, "closed cube topology")
    return dict(version=2, subdivisions=2, positions=[rounded(v) for v in pos], uv0=uv,
                faces=[[[i,i] for i in row] for row in faces], twins=twins, creases=crease, source_halfedges=ranks)


def build(data):
    camera, texture, mesh, parent, layers, _ = data
    def obj(value): return json.dumps(json.dumps(value, separators=(",", ":")))
    scale, rot, tr = parent
    return HEADER + f'''node camera nw.camera.tracked@4.0.0 frequency=frame residency=cpu
  param recipe {obj(camera)}

node beam_cage nw.mesh.indexed_cage@2.0.0 frequency=initialization residency=logical
  param recipe {obj(cage_recipe(mesh, parent))}

node beam_mesh nw.residency.generate_mesh@1.0.0 frequency=initialization residency=gpu
  input mesh beam_cage.out

node beam_pose nw.scene.affine@7.0.0 frequency=initialization residency=cpu
  param transforms {obj(dict(stages=[dict(scale=scale, rotation_turns=rot, translation=tr)]))}

node beam_scene nw.residency.generate_instances@1.0.0 frequency=initialization residency=gpu
  input scene beam_pose.out

node glow_texture nw.texture.layered@2.0.0 frequency=initialization residency=logical
  param recipe {obj(texture)}

node glow_image nw.residency.generate_texture@1.0.0 frequency=initialization residency=gpu
  input texture glow_texture.out

node beam_pass nw.material.raster_pass@3.0.0 frequency=frame residency=cpu
  param ambient 0 0 0
  param blend replace
  param coordinates uv0
  param cull back
  param depth read_write
  param diffuse 0 0 0
  param emissive 1 1 1
  param light_mask 0
  param normal_mode source
  param specular 0 0 0
  param specular_mode off
  param specular_power 1
  param uv_rotation 0 0 0
  param uv_scale 1 1 1
  param uv_translation 0 0 0
  input texture glow_image.out

node required_light_slot nw.light.directional@4.0.0 frequency=frame residency=cpu
  param ambient 0 0 0
  param amplitude 0
  param color 0 0 0
  param direction 0 0 1
  param mask 1
  param specular 0 0 0

node viewport nw.render.raster_passes@11.0.0 frequency=frame residency=gpu
  param content_aspect 4 3
  param draw_groups {obj(dict(version=1, prototype_ids=[0]))}
  param duration_ticks {camera['windows'][0]['local_end']}
  param rgb_filter {obj(NEUTRAL_BRANCH)}
  param screen_layers {obj(layers)}
  input camera camera.out
  input mesh_0 beam_mesh.out
  input material_0 beam_pass.out
  input scene_0 beam_scene.out
  input light_0 required_light_slot.out

node screen nw.render.present@1.0.0 frequency=frame residency=gpu
  input image viewport.image

layout camera 20 80
layout beam_cage 20 250
layout beam_mesh 300 250
layout beam_pose 20 420
layout beam_scene 300 420
layout glow_texture 20 590
layout glow_image 300 590
layout beam_pass 580 590
layout required_light_slot 580 80
layout viewport 860 280
layout screen 1140 280
'''


HEADER = '''nwgraph 1
profile nw.common.d3d12.fl12_0.sm6_0.v1 sha256:v1:d2c53aeaebb76024b3ec89f59814a00e84aaa5131e190a802ede0a956302e17a
setting api d3d12
setting deterministic true
setting feature_level 12_0
setting frequency_policy strict
setting nw06_frame_step_denominator 1
setting nw06_frame_step_numerator 800
setting nw06_frames_in_flight 2
setting nw06_output_height 1080
setting nw06_output_width 1920
setting nw06_ticks_per_second 48000
setting optimization O2
setting quantization_bits 0
setting quantization_policy none
setting quantization_step 0
setting shader_blob_policy stable
setting shader_model 6_0

'''
# No intermediate effect is substituted for original Blur8 or Crashzoom.
# Both seed/tap gains are zero: the required stock add branch emits black.
NEUTRAL_BRANCH = dict(version=4, pool_extent=[2,2], seed_gain_code=0,
                      passes=[dict(kind="quarter", axis="x", offsets_q2=[0,0,0,0], weight_code=0)],
                      subtract_rgb8=[0,0,0], tint_gain_code=0, merge="add")


def audit(data):
    camera, texture, mesh, parent, layers, quit_sample = data
    source = cage_recipe(mesh, parent)
    baked = nw06_indexed_cage.bake(json.dumps(source), version=2)
    s2 = parent[0][0] ** 2
    eye = tuple(v/Q for v in camera['position']['base_q16'])
    basis = matrix(tuple(v/Q for v in camera['euler_radians']['base_q16']))
    rows = list(struct.iter_unpack("<8f", baked.vertex_bytes))
    uv_error, uv_control, points = 0., 0., []
    for x,y,z, _,_,_, u,v in rows:
        world = affine((x,y,z), parent)
        view = tuple(sum((world[j]-eye[j])*basis[i][j] for j in range(3)) for i in range(3))
        points.append((camera["projection_scale"][0]*view[0]/view[2],
                       camera["projection_scale"][1]*view[1]/view[2], view[2]))
        modelview = tuple(tuple(a*parent[0][0] for a in mul(r, tuple(zip(*basis))))
                          for r in matrix(tuple(tau*t for t in parent[1])))
        translation = mul(tuple(a-b for a,b in zip(parent[2], eye, strict=True)), tuple(zip(*basis)))
        projected = mul(tuple(a-b for a,b in zip(view,translation,strict=True)), tuple(zip(*modelview)))
        uv_error = max(uv_error, abs(u-projected[0]), abs(v-projected[1]))
        uv_control = max(uv_control, abs(u-view[0]),abs(v-view[1]))
        require(abs(projected[0]-x*s2) < 1e-12 and abs(projected[1]-y*s2) < 1e-12, "source TransR algebra")
    require(baked.index_count == 5184 and uv_error < 3e-7 and uv_control > 1, "baked geometry or UV modelview mismatch")
    require(all(-1 < x < 1 and -1 < y < 1 and .125 < z < 256 for x,y,z in points), "source beam is outside selected view")
    span = [[min(row[i] for row in points), max(row[i] for row in points)] for i in range(3)]
    require(span[0][1]-span[0][0]>1.2 and span[1][1]-span[1][0]>.35, "bounded projection must show a material layer")
    glow = texture["layers"][0]
    y_ramp = []
    for y in range(256):
        a = 1 - ((y/256-glow['center'][1])/glow['radius'][1])**2
        fade = round(max(a, 0)**(.25/glow['power'])*glow['alpha']*Q)
        y_ramp.append(((32640*min(fade//2,32767))//65536*2)//128)
    require(sum(v>0 for v in y_ramp)==9 and max(y_ramp)==254, "source beam texture must contain real bright rows")
    window = camera["windows"][0]
    color = read_curve(layers['layers'][0]['color'], "source Spline 87", result_bound=128)
    threshold_q16 = quit_sample*Q//20045
    end_phase = ((threshold_q16-window['cut_begin_q16'])*Q)//(window['cut_end_q16']-window['cut_begin_q16'])
    code = lambda phase: [min(255,max(0,int(v)>>8)) for v in evaluate_q16(color,phase)]
    authored_controls = [code(0),code(40354),code(41221),code(end_phase)]
    require(authored_controls[1] == [255,255,254] and max(authored_controls[3]) < max(authored_controls[1]),
            "source pre-quit brightening and attenuation")
    return dict(vertices=baked.vertices, indices=baked.index_count, xyz_uv_errors=uv_error,
                wrong_camera_uv_error=uv_control, ndc_xy_source_depth_bounds=span, nonzero_texel_rows=sum(v>0 for v in y_ramp),
                texture_max=max(y_ramp), local_ticks=window['local_end'], source_eof_check_sample=quit_sample,
                source_eof_check_beat_q16=threshold_q16, authored_color_controls=authored_controls)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for field in ("csl", "pac", "host"): p.add_argument(field, type=Path)
    p.add_argument("--graph", type=Path, default=GRAPH)
    p.add_argument("--write", action="store_true", help="regenerate the editable graph from the pinned source")
    args = p.parse_args()
    data = closure(args.csl, args.pac, args.host)
    canonical = build(data)
    if args.write:
        args.graph.write_text(canonical, encoding="utf-8")
    require(args.graph.read_text(encoding="utf-8") == canonical, "graph differs from the selected source adaptation")
    print(json.dumps(audit(data), sort_keys=True))


if __name__ == "__main__":
    main()
