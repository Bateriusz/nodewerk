"""One real stock FHD lower and synthetic RGB/coordinate witnesses; no rendering."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys

import numpy as np

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[4]/"tools"))
import nw03_compiler as compiler
import nw06_raster_generated as geo
import nw06_raster_hierarchy_scene as stock
import nw06_raster_hierarchy_program as lowering
from nw06_source_tcb import evaluate_q16
from derive_scene import ORIGIN, require

D=131072
N=256
X,Y=np.meshgrid(np.arange(N),np.arange(N))


def bilinear(im,u,v):
    """Integer numerator; shared denominator is D². No pre-rounded samples."""
    ix=np.floor_divide(u,D); iy=np.floor_divide(v,D)
    rx=(u-ix*D)[...,None]; ry=(v-iy*D)[...,None]
    x0=np.clip(ix,0,N-1); x1=np.clip(ix+1,0,N-1)
    y0=np.clip(iy,0,N-1); y1=np.clip(iy+1,0,N-1)
    low=im[y0,x0]*(D-rx)+im[y0,x1]*rx
    high=im[y1,x0]*(D-rx)+im[y1,x1]*rx
    return low*(D-ry)+high*ry


def round_store(n,d):
    return np.minimum(255,(n+d//2)//d)


def filtered(initial,post, *, passes=None, reverse_tint=False):
    image=initial.copy()
    den=255*D*D
    for row in post.passes if passes is None else passes:
        if row["kind"]=="quarter":
            positions=[(X*D+(o*32768 if row["axis"]=="x" else 0),
                        Y*D+(o*32768 if row["axis"]=="y" else 0)) for o in row["offsets_q2"]]
        else:
            positions=[(2*N*l+(2*X+1)*(r-l)-65536,2*N*t+(2*Y+1)*(b-t)-65536)
                       for l,t,r,b in row["rects_q16"]]
        a,b,c,d=(bilinear(image,*p) for p in positions)
        w=row["weight_code"]
        first=round_store((a+b)*w,den)
        image=round_store((c+d)*w+first*den,den)
    tint=post.subtract_rgb8[::-1] if reverse_tint else post.subtract_rgb8
    return round_store(np.maximum(0,image-np.array(tint))*post.tint_gain_code,255)


def rgb_controls(scene):
    tx=np.arange(1024)
    x,y=np.meshgrid(tx,tx)
    source=np.stack(((3*x+y+x*y//12)%181+8,(x+3*y+x*y//40)%187+5,(x+7*y+x*y//33)%173+9),axis=-1).astype("int64")
    # Seed is bilinear at (4*x+1.5,4*y+1.5) from the real 1024² input;
    # every source texel pair is stored with gain 256/255.
    seed=round_store(sum(source[j::4,i::4] for i,j in ((1,1),(2,1),(1,2),(2,2)))*256,1020)
    post=scene.post
    branch=filtered(seed,post)
    reversed_pass=filtered(seed,post,passes=(*post.passes[:2],*post.passes[:1:-1]))
    wrong_tint=filtered(seed,post,reverse_tint=True)
    no_blur=filtered(seed,post,passes=post.passes[2:])
    phase=0xe500
    rgb=np.array(evaluate_q16(scene.layers[0].color,phase))//256
    add=lambda value: np.minimum(255,value+rgb)
    main=np.minimum(255,seed+branch)
    correct=add(main)
    smooth=add(round_store(seed*(255-branch)+branch*255,255))
    wrong_multiply=round_store(main*rgb,255)
    # The source texture alpha is zero, but ONE/ONE uses no alpha gate.
    wrong_alpha_gate=main
    early_seed=add(seed)
    early_branch=np.minimum(255,early_seed+filtered(early_seed,post))
    variants=(wrong_multiply,wrong_alpha_gate,early_branch,smooth,
              add(np.minimum(255,seed+reversed_pass)),add(np.minimum(255,seed+wrong_tint)),
              add(np.minimum(255,seed+no_blur)))
    same_xy=np.logical_and.reduce([np.any(correct!=a,axis=-1) for a in variants])
    options=np.argwhere(same_xy)
    require(len(options)>10,"reciprocal filter controls don't distinguish the source")
    row,col=map(int,options[len(options)//2])
    values=(correct,*variants)
    observed=(col,row),tuple(map(int,rgb)),[tuple(map(int,a[row,col])) for a in values],len(options)
    require(observed==((156,109),(58,58,58),[(255,255,246),(58,58,43),(255,255,188),(255,255,255),
                                          (255,255,218),(255,255,245),(255,255,255),(255,227,117)],7897),
            "exact asymmetric Q8 control drifted")
    return observed


def room_controls(scene):
    group,=scene.groups
    bank,=scene.banks[group.bank].matrices()
    require(np.max(np.abs(np.asarray(bank)-np.identity(4)))==0,"unexpected extra instance transform")
    mesh=scene.prototypes[group.prototype]
    pts=np.frombuffer(mesh.vertex_bytes,"<f4").reshape((-1,8))[:,:3].astype(float)
    for node in scene.path(group.scene):
        require(node.transform.rotation is None and node.transform.translation is None,"expected entry-static room")
        for stage in node.transform.stages:
            aff=np.asarray(geo.matrix(stage))
            pts=pts@aff[:3,:3]+aff[3,:3]
    o=np.asarray(ORIGIN)
    eye=np.asarray(scene.camera["source_euler"].position.base)
    lights=np.asarray([light["position"] for kind,light in scene.lights if kind=="point"])
    unshifted=pts+o
    eye_delta=(pts-eye)-(unshifted-(eye+o))
    lamp_delta=(pts-lights[:,None,:])-(unshifted-(lights+o)[:,None,:])
    err=max(float(np.max(np.abs(eye_delta))),float(np.max(np.abs(lamp_delta))))
    require(err<5e-14 and abs(np.max(np.abs((pts-eye)-(pts-(eye+o))))-30)<5e-14,"changing the common frame must not change relative shading")
    return float(np.linalg.norm(unshifted,axis=1).max()),float(np.linalg.norm(pts,axis=1).max()),err


def main():
    cli=argparse.ArgumentParser(description=__doc__); cli.add_argument("graph",type=Path)
    p=cli.parse_args().graph
    doc,errors=compiler.parse_graph_text(p.read_text(),source_name=str(p))
    require(doc and not errors,"stock graph validation")
    scene=stock.read_scene(doc)
    extent=1920,1080
    program=lowering.lower(scene,doc,extent)
    phases=program.projection_windows
    require(len(phases)==1 and (phases[0].master_begin,program.duration)==(5061704,291812),
            "unchanged Bday cut")
    stages=[s.generated for s in program.shaders if "Spatial" in s.generated.entry_point or s.generated.entry_point=="RasterOutputCS"]
    require([s.entry_point for s in stages]==["RasterSpatialSeedCS"]+["RasterSpatialTapCS"]*6+
            ["RasterSpatialTintCS","RasterOutputCS"],"ordinary ordered stock post role sequence")
    require("RasterSpatialSeedCS" in stages[0].hlsl and "256u" in stages[0].hlsl and
            "32u,121u,125u" in stages[-2].hlsl and "340u" in stages[-2].hlsl and
            "RptAdd(uint2(main.lo[c],main.hi[c]),uint2(branch.lo[c],branch.hi[c]))" in stages[-1].hlsl
            and "code=min(255u,code+layer)" in stages[-1].hlsl
            and "code=(code*layer+127u)/255u" not in stages[-1].hlsl
            and "if(pixel.x>=240u&&pixel.x<1680u&&pixel.y>=0u&&pixel.y<1080u" in stages[-1].hlsl
            and stages[-1].hlsl.count("local.x>=0u&&local.x<1440u&&local.y>=0u&&local.y<1080u")==1,
            "stock branch and additive clipped final layer")
    print("counts",len(scene.prototypes),scene.forecast,len(program.shaders),sum(len(s.generated.hlsl.encode()) for s in program.shaders))
    print("visual-stage SHA-256",sha256("".join(s.hlsl for s in stages).encode()).hexdigest())
    print("coordinate controls",room_controls(scene))
    print("RGB witness logical pool coordinates, Spline41 channels, expected+seven alternates, distinguishing count",rgb_controls(scene))

if __name__=="__main__":
    main()
