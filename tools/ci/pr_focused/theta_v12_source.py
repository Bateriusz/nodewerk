"""Two neutral retained v16 sources and independent integer and projected-pixel controls."""
from hashlib import sha256
from itertools import product
import json
import math
from pathlib import Path
import struct
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
EXTENT = (64, 64)
ARMS = ("A", "B")
FRAMES = ("A0", "hot0", "cold0", "cold4096")
SEED = "RetainedImageProgramSeedCS"
HEADER = """nwgraph 1
profile nw.common.d3d12.fl12_0.sm6_0.v1 sha256:v1:d2c53aeaebb76024b3ec89f59814a00e84aaa5131e190a802ede0a956302e17a
setting api d3d12
setting deterministic true
setting feature_level 12_0
setting frequency_policy strict
setting nw06_frame_step_denominator 1
setting nw06_frame_step_numerator 800
setting nw06_frames_in_flight 2
setting nw06_output_height 64
setting nw06_output_width 64
setting nw06_ticks_per_second 48000
setting optimization O2
setting quantization_bits 0
setting quantization_policy none
setting quantization_step 0
setting shader_blob_policy stable
setting shader_model 6_0"""


def need(ok, message):
    if not ok:
        raise ValueError("neutral retained V12: " + message)


def digest(raw):
    return sha256(raw).hexdigest()


def graph(arm):
    need(arm in ARMS, "unknown arm")
    rows = [HEADER]

    def param(name, value):
        rows.append(f"  param {name} " + json.dumps(json.dumps(value, separators=(",", ":"))))

    def leaf(name, op, recipe):
        rows.append(f"node {name} {op} frequency=initialization residency=logical")
        param("recipe", recipe)

    identity = [1,1,1,0,0,0,0,0,0]
    def box(name, material, width, sampled):
        steps = [dict(op="position_srt", srt=[width,.75,.5,0,0,0,0,0,0], mask=0)]
        if sampled:
            steps.append(dict(op="uv_srt", srt=identity, mask=0))
        part = dict(kind="unit_box", primitive=dict(flags=1), steps=steps)
        leaf(name, "nw.mesh.assembly@6.0.0", dict(version=6, material=material, source_pass=0, parts=[part]))

    box("caster", 31, .75, True)
    leaf("shell", "nw.mesh.subdivided_shell@1.0.0",
         dict(version=1, levels=1, position_scale=[256,32], material=32, source_pass=0))
    box("moving", 33, .375, False)
    glow = dict(center=[-1,-1], radius=[.25,.25], half_size=[0,0], rgba8=[0,0,0,255], alpha=1, power=.5, wrap=0)
    repeat = dict(affine=[0,1,1,.5,.5,3], count=2,
                  tint_rgba8=[255]*4 if arm == "A" else [0,0,0,255], fade_rgba8=[240,240,240,255])
    leaf("paint", "nw.texture.channels15@4.0.0", dict(width=8, height=8, base_rgba8=[0,32,0,255],
         glows=[glow], transform_mul=repeat, final_affine=None))
    blue = [0,0,64,255]
    leaf("dots", "nw.texture.channels15@3.0.0", dict(width=8, height=8, base_rgba8=blue,
         dots=dict(color0_rgba8=blue, color1_rgba8=blue, density=1, seed=0)))

    zero = [[0,0],[1,0]]
    fixed = dict(x=zero, y=zero, z=zero)
    term = dict(axes=dict(fixed, x=[[0,-.5],[.5,.5],[1,-.5]]), cycles=1, gain=0)
    models = [dict(parent=[2,1,1,0,0,0,0,y,0], parent_gain=[0]*3, step=identity,
                   step_gain=[0]*3, inner=identity, count=1,
                   translation_term=dict(gain=1, cycles=1, phase_add=phase))
              for y,phase in ((1,0),(-1,.5))]
    pose = dict(clock=dict(numerator=1, denominator=1, remainder=0, offset=0, span=8192),
                position=dict(fixed, z=[[0,-2],[1,-2]]), rotation_turns=fixed, position_term=term, models=models)
    materials = [dict(id=31+i, role=role, image=image, cull="back", base_rgb=rgb, post_rgb=[1]*3,
                      specular=None, sampling=sampler)
                 for i,(role,sampler,image,rgb) in enumerate((
                     ("lit_mul2","uv0_wrap_trilinear_v1",0,[0,.5,0]),
                     ("unlit_mul2","uv0_point_wrap_nomip_v1",1,[0,0,.5]),
                     ("opaque","none",None,[1,0,0])))]
    batches = [dict(geometry=i, material=31+i, placements=dict(kind="identity") if i < 2 else
                    dict(kind="models", groups=[0,1]), casts_shadow=i == 0) for i in range(3)]
    rows.extend(("node render nw.render.retained_passes@16.0.0 frequency=frame residency=gpu",
                 "  param duration_ticks 8192", "  param content_aspect 1 1", "  param output_view receiver"))
    param("camera", dict(storage=[64,64], near=.125, zoom=[1,1], center=[0,0], poses=pose))
    param("surface_program", dict(version=2, materials=materials, batches=batches))
    param("lights", dict(rows=[dict(id=20, position=[2,2,2], rgb=[1,0,0], gain=1, range=16, shadow=True)],
                         shadow_size=512, shadow_near=.125, shadow_bias=.0005))
    param("spatial_post", dict(version=1, color_tint_rgb8=[96]*3, color_gain_rgb8=[64]*3,
          blur_radius_f32="3f800000", blur_amplify_f32="3f800000", blur_max_stages=1, merge_gain_rgb8=[64]*3))
    param("grade", dict(c0=[1]*3, c1=[1]*3, gain=1))
    rows.extend(("  input geometry_0 caster.out", "  input geometry_1 shell.out", "  input geometry_2 moving.out",
                 "  input image_0 paint.out", "  input image_1 dots.out",
                 "node present nw.render.present@1.0.0 frequency=frame residency=gpu", "  input image render.image"))
    return ("\n".join(rows)+"\n").encode()


def green(white, copies):
    # Constant texels. The off-image glow never intersects the lattice. Both affine copies are identity.
    mul = lambda x, y: 2*((x*y) >> 16)
    value = total = mul((32 << 7) | 16, 32767 if white else 0)
    for _ in range(copies):
        value = mul(value, (240 << 7) | 120)
        total += value
    direct = total >> 7
    color = round(direct*96*256/65025)
    filtered = 2*round(2*color*64/255)
    return round((255*direct + filtered*(255-direct))*256/65025)


def centers(tick, *, wrong_order=False, same_phase=False):
    # Both samples hit exact knots. No runtime pose or shader evaluator participates.
    result = []
    for y, offset in ((1,0),(-1,4096)):
        knot = (tick + (0 if same_phase else offset)) % 8192
        x = {0: -.5, 4096: .5}[knot] * (1 if wrong_order else 2)
        result.append((32+16*x, 32-16*y))
    return result


def controls():
    early, late = centers(0), centers(4096)
    need(early == [(16,16),(48,48)] and late == [(48,16),(16,48)], "wrong phase control")
    hulls = []
    for tick in (0,4096):
        actual = centers(tick)
        need(actual != centers(tick, same_phase=True) and actual != centers(4096-tick)
             and all(abs(x-u) == 8 for (x,_),(u,_) in zip(actual, centers(tick, wrong_order=True))),
             "clock or multiplication-order counterexample lost")
        for (cx,cy), (wrong,_) in zip(actual, centers(tick,wrong_order=True), strict=True):
            for depth in (1.75,2.25):
                # One of the required core samples lies strictly beyond even the
                # filtered hull if translation is applied after parent scaling.
                fault_mid = 32 + 2*(wrong-32)/depth + (1-1/depth)/2
                outer = cx-1.5 if cx < 32 else cx+1.5
                need(abs(outer-fault_mid) > 12/depth+1, "wrong-order motion remains indistinguishable")
                bounds = []
                # Apply the source half-pixel correction to both axes. Both possible visible
                # depths cover the interior probes, even allowing one pixel of filter support.
                for c in (cx,cy):
                    mid = 32 + 2*(c-32)/depth + (1-1/depth)/2
                    low, high = mid-12/depth, mid+12/depth
                    need(c-12 < low-1 and high+1 < c+12 and low+1 < c-1.5 and c+1.5 < high-1,
                         "projected motion controls are not contained")
                    bounds.append([low,high])
                hulls.append(dict(tick=tick, center=[cx,cy], depth=depth, bounds=bounds,
                                  wrong_order_mid=fault_mid, omitted_probe=outer))
    code = green(True,2)
    need(code == 112 and green(False,2) == 0 and abs(code-green(True,1)) > 2, "ordered copy control")
    return dict(green=code, early=[list(p) for p in early], late=[list(p) for p in late],
                hulls=hulls, omitted_copy=green(True,1), center=[30,34], blue=[29,35,7,13],
                minimum_blue_pixels=18, core_half=2, motion_half=12, edit=[22,42])


def observe(frames, label, raw):
    need(label == FRAMES[len(frames)] and len(raw) == 65536, "capture order or size")
    pixels = tuple(struct.iter_unpack("<4f",raw))
    need(all(a == 1 and all(math.isfinite(v) and 0 <= v <= 1 for v in (r,g,b)) for r,g,b,a in pixels),
         "invalid RGBA32F")
    control = controls()
    if label == "cold0":
        need(raw == frames["hot0"], "hot/cold bytes differ")
    motion = label == "cold4096"
    active = centers(4096 if motion else 0)
    for cx,cy in product((16,48), repeat=2):
        red = [pixels[64*y+x][0] for x,y in product(range(cx-2,cx+2),range(cy-2,cy+2))]
        need(min(red) >= .9 if (cx,cy) in active else max(red) <= .05, f"motion core {label} {cx},{cy}")
    greens = [255*pixels[64*y+x][1] for x,y in product(range(30,34),repeat=2)]
    need(all(abs(v-control["green"]) <= 2 if label == "A0" else v <= 1 for v in greens), "seed/copy core")
    blue = sum(pixels[64*y+x][2] > .15 for x,y in product(range(29,35),range(7,13)))
    need(blue >= control["minimum_blue_pixels"], "stable shell underlay absent")
    changed = 0
    if frames:
        reference = frames["cold0" if motion else "A0"]
        for pos in range(4096):
            if raw[16*pos:16*pos+16] == reference[16*pos:16*pos+16]:
                continue
            changed += 1
            x, y = pos%64, pos//64
            allowed = (all(4 <= u < 28 or 36 <= u < 60 for u in (x,y)) if motion
                       else 22 <= x < 42 and 22 <= y < 42)
            need(allowed, f"change outside predicted region {x},{y}")
        need(changed > 0, "missing edit or motion")
    frames[label] = raw
    return dict(label=label, sha256=digest(raw), green_range=[min(greens),max(greens)],
                blue_pixels=blue, changed_pixels=changed)


def key(shader):
    return (shader.hlsl, shader.entry_point, shader.target, shader.family, tuple(shader.thread_group))


# V12 uploads are typed buffer SRVs, with no nw05.texture_seed.* parameters.
# Stock authoring reload recreates these eight even when only one payload changes.
UPLOADS = {
    10: ("draw_table", 8, "retained_draws_v12"),
    150: ("procedural_geometry_recipe", 14, "retained_procedural_geometry_v1"),
    151: ("subdivided_shell_recipe", 15, "retained_subdivided_shell_v1"),
    152: ("procedural_geometry_recipe", 14, "retained_procedural_geometry_v1"),
    160: ("retained_image_recipe", 18, "retained_image_program_v1"),
    161: ("ordered_dots_recipe", 18, "retained_ordered_dots_v1"),
    172: ("frame_pose_recipe", 20, "retained_frame_pose_v1"),
    166: ("retained_spatial_post", 9, "retained_spatial_post_v1"),
}


def resource_ownership(program):
    """Check both the source leaf and each decoded package before trusting reload counts."""
    ids = [1, 2, *range(10,16), 124, 125, 100, 103, 150, 151, 152, 160, 161, 172, 166,
           174, 175, 20, 21, 22, *range(40,46), 23, 24, *range(1000,1012)]
    resources = {r.resource_id:r for r in program.resources}
    textures = {20, 21, 22, *range(40,46), 23, 24}
    need(len(resources) == len(program.resources) == 44 and list(resources) == ids
         and all(r.kind == ("texture2d" if rid in textures else "buffer") for rid,r in resources.items()),
         "resource roster")

    def targets(opcode):
        refs = [op.operands for op in program.initialization if op.opcode == opcode]
        need(all(len(args) == 1 and args[0].type == "resource_ref" for args in refs), opcode)
        return [args[0].value for args in refs]

    uploaded = targets("init.upload_resource")
    need(targets("init.create_resource") == ids and uploaded == list(UPLOADS), "INIT resource ownership")
    params = {p.parameter_id:p for p in program.parameters}
    need(len(params) == len(program.parameters) == 16 and list(params) == [*range(1,9), *uploaded]
         and not any(p.name.startswith("nw05.texture_seed.") for p in program.parameters),
         "foreign upload owner")
    for rid, (name, slot, kind) in UPLOADS.items():
        r, p = resources[rid], params[rid]
        need((r.name, r.binding_slot, r.usage, r.format, r.pass_family) ==
             (name, slot, "srv", "DXGI_FORMAT_R32_UINT", "compute.nw06.retained_init.v12")
             and (p.name, p.type, p.phase) == (f"nw.buffer.init.{rid}", kind, "initialization")
             and r.size_bytes == len(p.value) == p.component_count*4, "typed upload " + str(rid))
    return dict(resources=[r.to_dict() for r in program.resources], upload_ids=uploaded,
                upload_types=[params[rid].type for rid in uploaded],
                reused=len(ids)-len(uploaded), recreated=len(uploaded))


def lower(arm):
    """No NW-02 identity, package export, DXC or device. Reconstruct the ordinary retained shader directory."""
    import nw03_compiler as compiler
    import nw05_optimizer as optimizer
    import nw06_retained as retained
    from raster_shader_verify import role_contract

    raw = graph(arm)
    document, errors = compiler.parse_graph_text(raw.decode())
    need(not errors, str(errors))
    optimized = optimizer.optimize_graph(document)
    materialized = optimized.materialize_document(apply_accepted_fusions=False)
    scene = retained.read(materialized)
    need(scene.version == 12 and scene.aperture.present == scene.aperture.storage == EXTENT
         and scene.plan.header[4:14] == (12,3,2,3,3,3,4,1,1,1), "surface, pose or light ownership")
    leaf = retained.lower_program(materialized, EXTENT)
    ownership = resource_ownership(leaf)
    by_id = {role.shader_id: role.generated for role in leaf.shaders}
    need(len(by_id) == len(leaf.shaders) == 62, "shader roster")
    for g in by_id.values():
        role_contract(g.entry_point, g.target, g.thread_group, g.family)
        need(len(g.hlsl.encode()) <= 512*1024, "role source size")
    need(sum(len(g.hlsl.encode()) for g in by_id.values()) <= 8*1024**2, "arm source size")
    init = [op.operands[-1].value for op in leaf.initialization if op.opcode == "init.dispatch"]
    expected = (["RetainedV12ArgsCS"]*12 + ["RetainedAttenuationCS","RetainedV12ProceduralGeometryCS",
                "RetainedV10ShellSeedCS","RetainedV10ShellStep1CS","RetainedV10ShellEmitCS",
                "RetainedV12ProceduralGeometryCS"] + ["RetainedImageProgram"+stage+"CS" for stage in
                ("Glow","Seed","Fade","Copy","Fade","Copy","Store","Mip","Mip","Mip")] +
                ["RetainedV10DotsClear15CS","RetainedV10DotsScatter15CS","RetainedImageStore15CS"] +
                ["RetainedImageMip15CS"]*3)
    need([by_id[i].entry_point for i in init] == expected and init[20] == init[22]
         and init[21] != init[23] and key(by_id[init[21]]) == key(by_id[init[23]]), "ordered INIT")
    frame = [by_id[op.operands[-1].value].entry_point for op in leaf.frame_body if op.opcode == "frame.dispatch"]
    need(frame == ["RetainedV12FramePoseCS","RetainedSpatialColorCS","RetainedSpatialBlurCS",
                   "RetainedSpatialMergeCS","RetainedSpatialOutputCS"]
         and sum(op.opcode == "frame.execute_indirect" for op in leaf.frame_body) == 12, "FRAME sequence")
    need(len({key(g) for g in by_id.values()}) == 53, "unique translations")
    info = dict(graph_sha256=digest(raw), ir=optimized.ir_sha256(), init_ids=init, frame=frame, ownership=ownership,
                slots=[dict(shader_id=r.shader_id, root=r.root_signature_id, entry_point=g.entry_point,
                            family=g.family, target=g.target, thread_group=list(g.thread_group), hlsl_sha256=g.hlsl_sha256)
                       for r in leaf.shaders for g in (r.generated,)])
    return info, materialized, leaf


def inventory():
    programs = {arm:lower(arm) for arm in ARMS}
    unique = {}
    for arm, (info, _, leaf) in programs.items():
        for row, role in zip(info["slots"], leaf.shaders, strict=True):
            ident = key(role.generated)
            if ident not in unique:
                unique[ident] = (f"{len(unique):03d}", role)
            row["key"] = unique[ident][0]
    a,b = (programs[arm][0] for arm in ARMS)
    need(a["ownership"] == b["ownership"], "reloaded resource shape changed")
    differences = [(x,y) for x,y in zip(a["slots"],b["slots"],strict=True) if x != y]
    need(len(unique) == 54 and len(differences) == 1 and a["init_ids"] == b["init_ids"], "A/B roles")
    (x,y), = differences
    need(x["entry_point"] == SEED and x == dict(y, hlsl_sha256=x["hlsl_sha256"], key=x["key"])
         and x["hlsl_sha256"] != y["hlsl_sha256"] and a["ir"] != b["ir"], "single seed mutation")
    return dict(arms=dict(A=a,B=b), controls=controls()), programs, unique


def preflight():
    """Only print source-derived expectations. This command never exports a package."""
    print(json.dumps(inventory()[0], sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    need(sys.argv[1:] == ["preflight"], "expected preflight")
    preflight()
