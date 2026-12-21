"""Rebuild the editable static inputs of Theta's first Gen10 target. No target is executed."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "late"))
from floor_torus import PIN, floats, parameters, require
import nw06_retained as retained
import nw06_retained_image_program as texture
import nw06_retained_mesh as mesh
import nw06_retained_shaders as shaders

ASSET = HERE / "inputs.json"
IDENTITY = [1,1,1,0,0,0,0,0,0]


def rgba(argb):
    return [(argb >> n) & 255 for n in (16,8,0,24)]


def derive(project):
    raw = project.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN, "expected the pinned Theta final project")
    def record(offset, opcode, *, animated=False):
        if not animated:
            require(struct.unpack_from("<I", raw, offset + 40)[0] == 0, "unexpected animation")
        return parameters(raw, offset, opcode)

    require(struct.unpack_from("<3I", raw, 238476) == (1175,352<<16,416<<16)
            and record(142624, 0x06)[0] == "generation10"
            and record(142240, 0x01)[1] == ["scene.g10begin"]
            and record(140752, 0x02)[0] == "scene.g10begin", "wrong event zero")
    require(record(140464,0xea)[2] == () and record(140392,0xeb)[1] == ["rt.g10roehre"]
            and record(140520,0x26) == ("rt.g10roehre", [], (9,9,1)), "wrong target")
    require(record(137164,0x01)[1] == record(137080,0x01)[1] == ["scene.generationcanal"]
            and record(162760,0x02)[0] == "scene.generationcanal", "wrong canal")
    def panel(ident, grid_at, link_at, mesh_at, world_at, mat_id, mat_at):
        flags, u, v = record(grid_at,0x9d)[2]
        _, names, (mask, source_pass) = record(link_at,0x96)
        name, links, mat = record(mat_at,0xd0)
        require(names == [name] and links == ["rt.g10roehre"] + [""]*6 and mask == 0
                and mat[0] == 0x300, "wrong panel material or binding")
        require((mat[9:12], mat[28]) ==
                (((0,0,16),0xffffffff) if ident == 1114 else ((16,0,64),0xffc8c8c8)),
                "wrong self/read modulation")
        select, *pose = record(mesh_at,0x88)[2]
        return dict(version=2,
                    prototypes=[dict(id=ident,kind="grid",tessellation=[u,v,1],flags=flags,srt=IDENTITY)],
                    placements=[dict(prototype=ident,material=mat_id,source_pass=source_pass,
                                     steps=[dict(op="position_srt",mask=select,srt=floats(pose))])],
                    transform=floats(record(world_at,0xc3)[2]))
    writer = panel(1114,136172,136308,136888,139572,1164,140824)
    direct = panel(1115,136240,136392,136984,139028,1165,141192)
    require(writer["transform"] == direct["transform"], "shared wall is not in the same frame")

    cube = record(160948,0x81)[2]
    _, names, (mask, source_pass) = record(161784,0x96)
    name, maps, material = record(54136,0xd0)
    require(names == [name] == ["mat.BWSquareChecker"] and maps == ["tex.BWSquareChecker"]+[""]*6
            and record(53276,0x02)[0] == maps[0] and material[11] == 16 and mask == 0,
            "wrong canal wall material or map")
    mask, *uv, project_mode = record(162276,0xa5)[2]
    require(mask == project_mode == 0 and record(162472,0xb0)[2] == (0,),
            "expected original cubic UVs, no shadow enable")
    wall = dict(version=2, prototypes=[dict(id=1349,kind="box",tessellation=list(cube[:3]),
                    flags=cube[3],srt=floats(cube[4:]))],
                placements=[dict(prototype=1349,material=433,source_pass=source_pass,
                                 steps=[dict(op="uv_project",srt=floats(uv))])], transform=writer["transform"])

    width, height, base = record(44716,0x21)[2]
    glows = []
    for offset in (45512,45684,46148,46616,47900,48520,49172,49856,50660,51284):
        w = record(offset,0x39)[2]
        require(w[10] == 0, "expected original circular/default glow")
        xy, rad, half = [floats(w[i:i+2]) for i in (0,2,4)]
        alpha, power = floats(w[7:9])
        glows.append(dict(center=xy,radius=rad,half_size=half,rgba8=rgba(w[6]),alpha=alpha,power=power,wrap=w[9]))
    w = record(52072,0x36)[2]
    require(w[7] == 0, "expected plain ordered additive RotateMul")
    checker = dict(width=1<<width,height=1<<height,base_rgba8=rgba(base),glows=glows,
                   transform_mul=dict(affine=[*floats(w[:5]), w[5]],count=w[8],
                                      tint_rgba8=rgba(w[6]),fade_rgba8=rgba(w[9])),final_affine=None)

    view = record(139820,0xf0)[2]
    require(view[:3] == (0,3,0xff000000) and view[11:13] == (0,0), "wrong fixed viewport")
    l = record(162604,0xc4)[2]
    require(l[:3] == (0,0,0) and l[6:8] == (0,0), "expected an explicit unshadowed source point light")
    # Exact quarter turn for SceneTransform1152: (x,y,z) -> (y-160,5-x,z).
    x,y,z = floats(l[3:6])
    require(writer["transform"] == [1,1,1,0,0,-.25,-160,5,0], "unexpected light transform")
    gain, reach = floats(l[9:11])
    zoom_x, zoom_y = floats(view[13:15])
    far, near = floats(view[9:11])
    camera = dict(position=floats(view[6:9]),rotation_turns=floats(view[3:6]),
                  projection_scale=[zoom_x,2*zoom_y],near=near,far=far,ambient=[0,0,0],
                  default_light=dict(position=[y-160,5-x,z],rgb=[c/255 for c in rgba(l[8])[:3]],gain=gain,range=reach))
    return dict(writer_panel=writer,direct_panel=direct,canal_wall=wall,canal_checker=checker,writer_camera=camera)


def close(x, y):
    return len(x) == len(y) and all(abs(a-b) < 1e-5 for a,b in zip(x,y))


def validate(inputs):
    for key, material, count in (("writer_panel",1164,4),("direct_panel",1165,4),("canal_wall",433,52)):
        owner = retained.assembly(inputs[key],version=2)
        faces = mesh.assembly_faces(owner)
        ranges, triangles = mesh.assembly_ranges(owner, (material,), faces)
        require(len(faces)*2 == len(triangles) == count and len(ranges)==1
                and ranges[0]["source_pass"]==0 and ranges[0]["index_count"]==3*count, "wrong draw range")
        pts = [mesh.srt(p,owner["transform"]) for _,_,f in faces for p in f.positions]
        bounds = [g(p[k] for p in pts) for k in range(3) for g in (min,max)]
        if key == "canal_wall":
            require(close(bounds,(-164,-132,-1,0,-2,2)), "wall bottom-origin/source scale changed")
            # Remove only the wall's UV operation in a stock control: geometry stays fixed.
            bare=dict(owner,placements=tuple(dict(v,steps=()) for v in owner["placements"]))
            no_uv=mesh.assembly_faces(bare)
            require(all(f.positions==n.positions for (_,_,f),(_,_,n) in zip(faces,no_uv,strict=True))
                    and any(f.uv!=n.uv for (_,_,f),(_,_,n) in zip(faces,no_uv,strict=True)),
                    "wall UV edit must affect mapping but not shape")
            # CubicProjection, in pre-scene coordinates. Infer axis/sign from the six known wall faces.
            for _,_,f in faces:
                p=f.positions
                for axis,lo,hi in ((0,5,6),(1,-4,28),(2,-2,2)):
                    if all(abs(q[axis]-lo)<1e-5 for q in p): sign=-1;break
                    if all(abs(q[axis]-hi)<1e-5 for q in p): sign=1;break
                else: raise ValueError("unexpected face plane")
                scale=.2500000298023224
                for (x,y,z), uv in zip(p, f.uv, strict=True):
                    x,y,z=x*scale,y*scale+.5,z*scale
                    expected=[(sign*z,-y,0),(x,-sign*z,0),(-sign*x,-y,0)][axis]
                    require(close(uv,expected),"wrong position-derived wall UV")
        else:
            require(close(bounds,(-160,-160,-21.875,26.875,-32.5,32.5)), "panel extent or frame changed")
            require({f.mask for _,_,f in faces}=={1,2}, "grid lost an independently wound side")
            for _,_,f in faces:
                for p,uv in zip(f.positions,f.uv,strict=True):
                    _,y,z=mesh.srt(p,owner["transform"])
                    expected=((.5+z/65) if f.mask==1 else (.5-z/65), .5-(y-2.5)/48.75, 0)
                    require(close(uv,expected),"incorrect two-sided UV orientation")
    camera = retained.fixed_camera(inputs["writer_camera"],version=2)
    require(close(camera["position"],(-98,2.5,0)) and close(camera["rotation_turns"],(0,.75,0))
            and close(camera["projection_scale"],(.952,1.904)) and camera["near"]==.125 and camera["far"]==4096,
            "wrong original producer aperture or clipping")
    vs=shaders.producer_vertex(SimpleNamespace(producer_camera=camera))
    require("view.xy*asfloat(uint2(0x3f73b646u,0x3ff3b646u))" in vs, "authored zoom not consumed")
    light=camera["default_light"]
    require(close(light["position"],(-145.25,5,0)) and close(light["rgb"],(1,203/255,203/255))
            and abs(light["gain"]-.98)<1e-6 and light["range"]==18, "wrong explicit canal light")
    program = texture.read(inputs["canal_checker"])
    require(texture.decode(texture.payload(program,1,0)) == (1,0,program), "checker recipe wire mismatch")
    require([g.color for g in program.glows] == [0xffffffff,0xff000000]*5
            and all(g.radius==(0,0) and g.wrap==0 for g in program.glows), "wrong ordered brush colors or mode")
    require(list(texture.fixed_affine(a,1024) for a in texture.repeat_affines(program.repeat)) ==
            [(-65536,0,0,-65536,67108864,67108864,3),(65536,0,0,65536,0,0,3)], "wrong source half/full turn")
    roles=list(texture.stage_roles(program))
    require([name for name,n in roles] == ["RetainedImageProgramGlowCS","RetainedImageProgramSeedCS",
            "RetainedImageProgramCopyCS","RetainedImageProgramCopyCS","RetainedImageProgramStoreCS"]
            +["RetainedImageProgramMipCS"]*10 and roles[0][1]==1024**2 and roles[-1][1]==1,
            "wrong image schedule or mip extents")
    generated=list(texture.stages(program))
    require([(s.entry,s.threads) for s in generated] == roles, "generated checker stages differ")
    # Removing a true source copy is not neutral: only it writes the second motif.
    # These four interior points are strictly on/off the zero-radius rectangles.
    # At full alpha the bound is 32767/32768. RGB channels are equal throughout.
    def stamp(x,y):
        lane=program.base & 255
        require(lane == 0, "source black base")
        for g in program.glows:
            if all(abs(a-b*1024) <= h*1024 for a,b,h in zip((x,y),g.center,g.half_size,strict=True)):
                target=((g.color & 255)*32767)//255
                lane=2*((lane>>16)+((target*32767)>>16))
        return 2*((lane*32767)>>16)  # white tint; no fade stage
    for x,y,base,final in ((300,256,255,255),(724,768,0,255),(256,256,0,0),(950,128,0,0)):
        a=stamp(x,y); opposite=stamp(min(1023,1024-x),min(1023,1024-y))
        require((a>>7,min(32767,2*a+opposite)>>7)==(base,final), "source stamp/half-turn read control")
    # Same ten glows, but intentionally omit RotateMul from an isolated control.
    neutral=texture.read(dict(inputs["canal_checker"],transform_mul=None))
    control=list(texture.stages(neutral))
    require(control[0].source==generated[0].source and not any("CopyCS" in s.entry for s in control),
            "no-copy control changed the original brushes or still emitted an affine copy")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path,help="licensed theta_final.k")
    parser.add_argument("--write",type=Path,help="write an independent copy to a new file")
    args=parser.parse_args()
    inputs=derive(args.project)
    validate(inputs)
    if args.write:
        with args.write.open("x", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps(inputs,indent=2)+"\n")
    else:
        require(json.loads(ASSET.read_text(encoding="utf-8"))==inputs,"checked-in inputs differ from source")
        print("OK: 2 distinct feedback panels, canal wall/UV, 1024-square checker, fixed source camera and light.")


if __name__ == "__main__":
    main()
