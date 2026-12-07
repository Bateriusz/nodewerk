"""Bounded stock PackagePlayer readback of the neutral screen-layer fixture.

Consumes an independently identified *embedded* shipping NWP. Does not
launch the supplied release EXE, modify programs, claim depth or benchmark.
"""
import argparse
from dataclasses import dataclass
from fractions import Fraction as Q
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

import film_pe
import nwp_package

WIDTH, HEIGHT = 1920, 1080
FRAME_BYTES = WIDTH * HEIGHT * 16
# Avoid the frame-global title at x=480,y=540 while crossing both half-open edges.
POINTS = [(x, y) for y in (527, 553) for x in (100, 479, 480, 959, 960, 1600)]
LOCAL = (600, 1500)
# Re-enter the ordered child through the offset cue after the reversed image.
CUES = tuple((i*2000, (i+1)*2000, 600 if i==4 else 0) for i in range(6))
STOCK, ORDERED, REVERSED, MIXED, REPEAT, MATCHED_OFF = range(len(CUES))


def global_tick(cue, local):
    start, end, offset = CUES[cue]
    tick = start+local-offset
    if not start<=tick<end:
        raise ValueError("screen-layer proof local tick is outside the cue")
    return tick


REENTRY = global_tick(REPEAT, LOCAL[0])
SEQUENCE = tuple(global_tick(cue,t) for cue in range(len(CUES)) for t in LOCAL
                 if t!=LOCAL[0] or cue not in (REPEAT, REVERSED)) + (
                     global_tick(REVERSED,LOCAL[0]), REENTRY)
STAGES = ("FilmPrepare", "FilmRefit", "CSMain", "FilmCompose")


def sha(data):
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class BoundFixture:
    raw_nwp: bytes
    identity: dict


@dataclass(frozen=True)
class Capture:
    frames: dict  # Tick -> (RGBA samples by point, whole capture SHA-256).
    adapter: dict
    fence_retired: bool


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def oracle(rgb,x,tick,reverse):
    # Independent rational factors from the fixture's authored constants,
    # including signed offset before clamp and floor-to-Q8 conversion.
    t=Q(tick,1200) if tick<=1200 else Q(tick-1200,1800)
    start,end=((-16384,0,0),(16384,-32768,16384)) if tick<=1200 else ((16384,-32768,16384),(0,0,0))
    offset=[a+(b-a)*t for a,b in zip(start,end,strict=True)]
    q=lambda base,off: [max(0,min(255,(Q(a)+b)//256))/255 for a,b in zip(base,off,strict=True)]
    mult=q((49152,65536,32768),offset)
    add=q((8192,0,16384),(0,8192,-8192) if tick<1500 else (8192,16384,0))
    c=list(rgb)
    for blend in (("add","multiply") if reverse else ("multiply","add")):
        if blend=="multiply" and x<960:
            c=[max(0,min(1,v))*k for v,k in zip(c,mult,strict=True)]
        elif blend=="add" and x>=480:
            c=[min(1,max(0,min(1,v))+k) for v,k in zip(c,add,strict=True)]
    return c


def compare(rows):
    """rows[tick][(x,y)] is measured RGBA32F; no production layer evaluator."""
    need(set(rows) == set(SEQUENCE), "wrong capture timeline")
    for pixels in rows.values():
        need(set(pixels) == set(POINTS), "missing sampled pixel")
        for rgba in pixels.values():
            need(len(rgba) == 4 and rgba[3] == 1.0 and all(math.isfinite(v) for v in rgba),
                 "nonfinite sample or nonopaque native alpha")
    worst = 0.0
    separation = 0.0
    for local in LOCAL:
        stock = rows[global_tick(STOCK,local)]
        fwd = rows[global_tick(ORDERED,local)]
        rev = rows[global_tick(REVERSED,local)]
        repeat = rows[global_tick(REPEAT,local)]
        for (x,y) in POINTS:
            p = (x,y)
            # At tick 600 interpolation is a binary-exact midpoint. At 1500
            # the nonintegral factors lie away from a Q8 boundary. The
            # remaining budget covers FP32 blend rounding, not a whole code.
            for reverse, actual in ((False, fwd[p]), (True, rev[p]), (False, repeat[p])):
                expected = oracle(stock[p][:3], x, local, reverse)
                delta = max(abs(a-b) for a,b in zip(actual[:3], expected, strict=True))
                need(delta <= 2e-6, f"wrong RGB at local={local} xy={p} reverse={reverse}: {delta}")
                worst = max(worst, delta)
            need(fwd[p] == repeat[p], "nonzero-local-start replay changed a measured RGBA pixel")
            separation = max(separation, max(abs(a-b) for a,b in zip(fwd[p],rev[p],strict=True)))
    need(separation > .01, "measured controls do not distinguish layer order")
    # The two actual native controls share geometry, material, camera and
    # local tick. The matched off image is the only pre-layer authority.
    mixed_error = 0.0
    mixed_layer_deltas = []
    mixed_material_deltas = []
    for local in LOCAL:
        stock = rows[global_tick(STOCK,local)]
        before = rows[global_tick(MATCHED_OFF,local)]
        after = rows[global_tick(MIXED,local)]
        for p in POINTS:
            expected = oracle(before[p][:3],p[0],local,False)
            delta = max(abs(a-b) for a,b in zip(after[p][:3],expected,strict=True))
            need(delta <= 2e-6,f"co-opted RGB disagrees with matched off at local={local} xy={p}: {delta}")
            mixed_error = max(mixed_error,delta)
            mixed_layer_deltas.append(max(abs(a-b) for a,b in zip(after[p][:3],before[p][:3],strict=True)))
            if p[0] not in (100,1600):
                mixed_material_deltas.append(max(abs(a-b) for a,b in zip(before[p][:3],stock[p][:3],strict=True)))
    need(max(mixed_layer_deltas) > .02 and min(mixed_material_deltas) > .02,
         "matched co-use controls cannot distinguish material and screen effects")
    # A correct clamp can erase a material even when both input arms and the
    # layer effect are distinct. The mixed image itself must retain surface
    # differences and preserve the matching background at local tick 600.
    after = rows[global_tick(MIXED,600)]
    ordered = rows[global_tick(ORDERED,600)]
    visible = []
    background = []
    for p in POINTS:
        delta = max(abs(a-b) for a,b in zip(after[p][:3],ordered[p][:3],strict=True))
        if p[0] in (100,1600):
            need(delta <= 2e-6,f"co-opted material changed layered background at {p}")
            background.append(delta)
        else:
            need(delta > .02,f"layered material no longer visible at {p}")
            visible.append(delta)
    return {"pixels_per_frame": len(POINTS), "local_ticks": list(LOCAL),
            "max_abs_rgb_error": worst, "max_order_difference": separation,
            "min_visible_material_difference_local600": min(visible),
            "max_background_difference_local600": max(background),
            "mixed_local_ticks": list(LOCAL), "max_mixed_abs_rgb_error": mixed_error,
            "max_mixed_layer_difference": max(mixed_layer_deltas),
            "min_mixed_material_difference": min(mixed_material_deltas),
            "sampled_alpha": 1.0}


def at_pixels(path):
    need(path.stat().st_size == FRAME_BYTES, "incomplete RGBA32F frame")
    samples = {}
    with path.open("rb") as f:
        for x,y in POINTS:
            f.seek(16 * (y * WIDTH + x))
            samples[(x,y)] = struct.unpack("<4f", f.read(16))
        f.seek(0)
        frame_hash = hashlib.file_digest(f, "sha256").hexdigest()
    return samples, frame_hash


def session(reader, package, digest, ticks, folder, require_warp):
    folder.mkdir()
    stats = folder / "stats.json"
    proc = subprocess.run([str(reader), "--package", str(package), "--session",
                           "--allow-software-adapter", "--width", str(WIDTH), "--height", str(HEIGHT),
                           "--stats-json", str(stats), "--capture-dir", str(folder)],
                          input="".join(f"render {tick}\n" for tick in ticks) + "quit\n",
                          capture_output=True, text=True, timeout=360, check=True)
    events = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    need(len(events) == len(ticks)+2, "wrong PackagePlayer event count")
    ready, *renders, shut = events
    state = json.loads(stats.read_text(encoding="utf-8"))
    adapter_fields = ("adapter_vendor_id", "adapter_device_id", "adapter_subsystem_id",
                      "adapter_luid_low", "adapter_luid_high", "adapter_is_software",
                      "driver_version", "windows_build_number")
    adapter = {field: ready[field] for field in adapter_fields}
    need(ready.get("event") == "ready" and ready.get("package_sha256") == digest and
         ready.get("adapter_identity_queried") is True and
         state.get("adapter_identity_queried") is True and state.get("fence_retired") is True and
         state.get("package_sha256") == digest and state.get("session_renders") == len(ticks) and
         all(state.get(field) == value for field,value in adapter.items()) and
         (state.get("width"),state.get("height")) == (WIDTH,HEIGHT), "wrong package/readback identity")
    need(not require_warp or (ready.get("adapter_is_software") is True and
         (ready.get("adapter_vendor_id"),ready.get("adapter_device_id")) == (0x1414,0x8c)),
         "expected Microsoft WARP")
    for ev,tick in zip(renders,ticks,strict=True):
        need(ev == {"event":"rendered", "ok":True, "tick":tick, "capture":True,
                    "stats":True, "exit_code":0}, "missing successful render/capture")
    need(shut == {"event":"shutdown", "ok":True, "fence_retired":True,
                  "session_renders":len(ticks)}, "GPU session did not retire")
    return Capture({t: at_pixels(folder/f"tick_{t}.rgba32f") for t in ticks},adapter,True)


def bindings(model):
    """Describe the actual scheduled shipping shader/resource roles by cue."""
    cues = []
    dispatches = []
    scene = None
    shaders = {record.shader_id: record for record in model.shaders}
    for cmd in model.frame:
        values = tuple(op.value for op in cmd.operands)
        if cmd.opcode == "frame.select_cue":
            cues.append(values)
            dispatches.append([])
            scene = None
        elif cmd.opcode == "frame.set_descriptor_table" and values[0] == 2:
            scene = values[2]
        elif cmd.opcode == "frame.dispatch":
            need(bool(dispatches) and values[3] in shaders, "unknown fixture dispatch")
            shader = shaders[values[3]]
            dispatches[-1].append((shader,scene,values[:3]))
    need(tuple(cues) == CUES, "not the six-cue matched screen-layer control")
    roles = []
    for i,program in enumerate(dispatches):
        primary = 1+3*i
        expected_slots = (primary+1,primary+2,primary,3*len(CUES)+1)
        need(tuple(sh.entry_point for sh,_,_ in program) == STAGES and
             tuple(sh.shader_id for sh,_,_ in program) == expected_slots and
             tuple(scene for _,scene,_ in program) == (16+i,16+i,16+i,8) and
             all(sh.target == "cs_6_0" and sh.root_signature_id == 1 for sh,_,_ in program) and
             program[2][2] == (WIDTH//8,HEIGHT//8,1) and program[3][2] == program[2][2],
             f"fixture dispatch/scene/role mismatch for cue {i}")
        roles.append({"cue":i, "scene_resource":16+i, "primary_slot":primary,
                      "dispatch_slots":expected_slots,
                      "dxil_sha256":tuple(sha(sh.blob) for sh,_,_ in program)})
    need(roles[ORDERED]["dxil_sha256"][2] == roles[REPEAT]["dxil_sha256"][2] and
         len({r["dxil_sha256"][2] for r in roles}) == len(roles)-1 and
         roles[MIXED]["dxil_sha256"][:2] == roles[MATCHED_OFF]["dxil_sha256"][:2],
         "screen-layer control lost a distinct primary or exact child reuse")
    return roles


def bind_fixture(image, expected_exe, expected_package):
    need(sha(image) == expected_exe, "EXE differs from independent SHA-256")
    raw = film_pe.embedded_package(image)
    need(sha(raw) == expected_package, "embedded NWP differs from independent package SHA-256")
    model = nwp_package.decode_package(raw,allow_dev=False)
    roles = bindings(model)
    tables = [p.value for p in model.parameters if p.type == "film_scene_v1"]
    need(len(tables) == len(CUES) and all(t == tables[0] for t in tables), "off/on fixture geometry differs")
    atlases = [p.value for p in model.parameters if p.type == "film_overlay_v1"]
    need(len(atlases) == 1, "wrong title atlas count")
    atlas = atlases[0]
    need(len(atlas) >= 68 and struct.unpack_from("<7I",atlas) ==
         (0x31414643,1,12000,12000,1,WIDTH,HEIGHT), "wrong fixture atlas/extent")
    start,end,x,y,w,h = struct.unpack_from("<6I",atlas,28)
    need((start,end) == (0,12000) and w > 0 and h > 0 and
         not any(x <= px < x+w and y <= py < y+h for px,py in POINTS),
         "title intersects the independent RGB samples")
    return BoundFixture(raw,{"role":"screen-layers-common-rgba32f",
                             "package_sha256":expected_package, "exe_sha256":expected_exe,
                             "extent":[WIDTH,HEIGHT], "bindings":roles,
                             "scene_table_sha256":sha(tables[0]), "title_sha256":sha(atlas),
                             "score_sha256":sha(model.audio_song)})


def verify_captures(bound, sequence, fresh):
    """Task-specific evaluator; no launch or archive authority in this function."""
    need(sequence.fence_retired is True and fresh.fence_retired is True and
         fresh.adapter == sequence.adapter, "GPU session did not retire on the same adapter")
    need(list(sequence.frames) == list(SEQUENCE) and list(fresh.frames) == [REENTRY],
         "wrong capture order or fresh timeline")
    sr = sequence.frames[REENTRY]
    fr = fresh.frames[REENTRY]
    need(sr == fr and sr[1] != sequence.frames[SEQUENCE[-2]][1],
         "fresh vs post-reversal re-entry differs or previous frame was not distinct")
    checks = compare({tick: pair[0] for tick,pair in sequence.frames.items()})
    return {**bound.identity, "adapter":sequence.adapter, "fence_retired":True,
            "frame_sha256":{tick: pair[1] for tick,pair in sequence.frames.items()},
            "fresh_reentry_sha256":fr[1], **checks}


def capture(reader, player, expected_exe, expected_package, require_warp):
    need(sys.platform == "win32", "actual Windows PackagePlayer is required")
    bound = bind_fixture(player.read_bytes(),expected_exe,expected_package)
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        nwp = root/"embedded.nwp"
        nwp.write_bytes(bound.raw_nwp)
        fresh = session(reader,nwp,expected_package,(REENTRY,),root/"fresh",require_warp)
        frames = session(reader,nwp,expected_package,SEQUENCE,root/"sequence",require_warp)
        return verify_captures(bound,frames,fresh)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader", type=Path, required=True, help="stock nodewerk-studio-preview.exe")
    parser.add_argument("--player", type=Path, required=True, help="sealed screen-layers.exe (read only)")
    parser.add_argument("--exe-sha256", required=True, help="trusted EXE digest from independent verification")
    parser.add_argument("--package-sha256", required=True, help="trusted NWP digest from independent verification")
    parser.add_argument("--require-warp", action="store_true")
    args = parser.parse_args()
    print(json.dumps(capture(args.reader.resolve(),args.player.resolve(),args.exe_sha256,
                             args.package_sha256,args.require_warp),sort_keys=True))
