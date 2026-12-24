"""Private Stage-B full-interval positive-scale proof on fixed authored inputs.

No shared parser, package, native, shader compiler or master changes. The proof
uses the actual stock static rotation constants, not host trigonometry as an
oracle for unknown GPU dynamic rotation.
"""
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction as F
from hashlib import sha256
from pathlib import Path
import argparse
import json
import math
import re
import sys
import time
try:
    import resource
except ImportError:
    resource=None
import numpy as np

from scale_curve import Q, require, read_private, trace, emit_private
import nw03_compiler as compiler
import nw06_indexed_cage as cage
from nw06_raster import rotation, node_values
from nw06_raster_hierarchy_scene import read_scene, plan_scene
import nw06_raster_hierarchy_bounds as b

HERE = Path(__file__).resolve().parent
BASE = HERE.parent/"bday-post"
sys.path.insert(0,str(BASE))
from derive_scene import derive
from check_room import field, source_bytes, words

U64=(1<<64)-1
SOURCE_GRAPH="f1b6b5f60a2e9cf0e89bface781babdb50a4a8cd4f3b62461a2187fef56fa5a2"


def checked(*values):
    total=1
    for v in values:
        require(type(v) is int and 0<=v<=U64 and (not v or total<=U64//v),"checked u64 product")
        total*=v
    return total


def plus(*values):
    total=0
    for v in values:
        require(type(v) is int and 0<=v<=U64-total,"checked u64 sum")
        total+=v
    return total


def reserve(corners,passes,intervals,placements,stages,lamps):
    require(type(passes) is int and 0<=passes<=2,"subdivision count")
    for x in (corners,intervals,placements,stages):
        require(type(x) is int and x>0,"positive reservation cardinality")
    require(type(lamps) is int and 0<=lamps<=4,"eligible light count")
    verts=checked(corners,4**passes)
    v=checked(intervals,placements,verts)
    return dict(corners0=corners,corners1=checked(corners,4) if passes else 0,
                corners2=checked(corners,16) if passes==2 else 0,vertices=verts,
                intervals=checked(intervals,placements),box=checked(intervals,placements),
                matrix=checked(2,intervals,placements,plus(stages,1)),
                world=v,point_eval=checked(2,v),remainder=v,line=checked(v,lamps))


class Meter:
    def __init__(self,caps):
        self.caps=caps
        self.actual=Counter()

    def charge(self,key,n=1):
        require(key in self.caps,"unknown proof charge")
        new=plus(self.actual[key],n)
        require(new<=self.caps[key],"proof reservation undercount: "+key)
        self.actual[key]=new


def lo(x):return np.nextafter(x,-np.inf)
def hi(x):return np.nextafter(x,np.inf)
def scalar_up(x):return math.nextafter(float(x),math.inf)
def scalar_down(x):return math.nextafter(float(x),-math.inf)
def scalar_sum(*values):
    result=0.
    for value in values:result=scalar_up(result+value)
    return result
def add(a,c):return lo(a[0]+c[0]),hi(a[1]+c[1])
def mul(a,c):
    rows=np.stack(np.broadcast_arrays(a[0]*c[0],a[0]*c[1],a[1]*c[0],a[1]*c[1]))
    return lo(np.min(rows,axis=0)),hi(np.max(rows,axis=0))


def fraction_box(x):
    y=float(x)
    return (scalar_down(y) if F(y)>x else y,scalar_up(y) if F(y)<x else y)


def scale_jet(curve,begin,end):
    mid=(begin+end)/2
    if mid<=F(curve.keys[0][0],Q) or mid>=F(curve.keys[-1][0],Q):
        p=curve.keys[0 if mid<=F(curve.keys[0][0],Q) else -1][1]
        return tuple(b._constant((x+y)/Q) for x,y in zip(p,curve.base_q16))
    seg=next(s for s in curve.segments if mid<F(s.end,Q))
    origin,span=F(seg.begin,Q),F(seg.end-seg.begin,Q)
    t=(fraction_box((begin-origin)/span)[0],fraction_box((end-origin)/span)[1])
    out=[]
    for (a,c,d,e),base in zip(seg.axes,curve.base_q16):
        # ascending coefficients; all supplied coefficients are exact binary32
        value=b._add(b._mul(b._add(b._mul(b._add(b._scale(t,e),(d,d)),t),(c,c)),t),
                     fraction_box(F(a)+F(base,Q)))
        derivative=b._mul(b._add(b._mul(b._add(b._scale(t,3*e),(2*d,2*d)),t),(c,c)),fraction_box(1/span))
        second=b._mul(b._add(b._scale(t,6*e),(2*d,2*d)),fraction_box(1/(span*span)))
        out.append((value,derivative,second))
    return tuple(out)


def matrix(path,bank,curve,owner,begin,end,meter):
    value=b._identity()
    for n,node in enumerate(path):
        require(node.transform.rotation is None and node.transform.translation is None,"fixed study static peer transforms")
        for i,stage in enumerate(node.transform.stages):
            rot=rotation(stage["rotation_turns"])
            scale=scale_jet(curve,begin,end) if node.source_id==owner and i==len(node.transform.stages)-1 else tuple(b._constant(x) for x in stage["scale"])
            local=tuple(tuple(b._jscale(s,x) for x in row)+(b._constant(0.),)
                        for s,row in zip(scale,rot))+(tuple(b._constant(x) for x in stage["translation"])+(b._constant(1.),),)
            meter.charge("matrix")
            value=b._product(value,local)
        if n==0:
            meter.charge("matrix")
            value=b._product(value,tuple(tuple(b._constant(x) for x in row) for row in bank))
    return value


def norm_box(box):
    a,c=box
    mx=np.maximum(np.abs(a),np.abs(c))
    mn=np.where((a<=0)&(c>=0),0.,np.minimum(np.abs(a),np.abs(c)))
    lower=np.zeros(mx.shape[:-1]);upper=np.zeros_like(lower)
    for i in range(mx.shape[-1]):
        lower=lo(lower+lo(mn[...,i]*mn[...,i]))
        upper=hi(upper+hi(mx[...,i]*mx[...,i]))
    return np.maximum(0.,lo(np.sqrt(np.maximum(0.,lower)))),hi(np.sqrt(upper))


def gram_norm(rot):
    # Gershgorin upper bound on spectral norm of exact emitted f32 matrix.
    q=tuple(tuple(F(x) for x in row) for row in rot)
    g=tuple(tuple(sum(q[k][i]*q[k][j] for k in range(3)) for j in range(3)) for i in range(3))
    upper=max(sum(abs(x) for x in r) for r in g)
    return scalar_up(math.sqrt(fraction_box(upper)[1]))


def error_bounds(path,bank,curve,owner,points,normals):
    radius=float(np.max(norm_box((points,points))[1]))
    normal=float(np.max(norm_box((normals,normals))[1]))
    error=0.;peak_normal=normal
    require(bank==tuple(tuple(float(i==j) for j in range(4)) for i in range(4)),"fixed study identity bank")
    up=lambda a,c:scalar_up(a*c)
    for n,node in enumerate(path):
        for i,stage in enumerate(node.transform.stages):
            dynamic=node.source_id==owner and i==len(node.transform.stages)-1
            s_max=max(fraction_box(x[1])[1] for x in curve.bounds) if dynamic else max(stage["scale"])
            s_min=min(fraction_box(x[0])[0] for x in curve.bounds) if dynamic else min(stage["scale"])
            se=max(fraction_box(x)[1] for x in curve.errors) if dynamic else 0.
            require(s_min>=.125 and s_max<=64,"scale bound at stage")
            rn=gram_norm(rotation(stage["rotation_turns"]))
            # Propagate enclosure for actual rounded scale, before rotating.
            error=up(scalar_up(up(error,s_max)+up(scalar_up(radius+error),se)),rn)
            radius=up(up(radius,s_max),rn)
            shift=float(norm_box((np.array(stage["translation"]),np.array(stage["translation"])))[1])
            radius=scalar_up(radius+shift)
            # Same conservative stock per-stage arithmetic budget. Exact F32
            # rotation constants and Gram upper remove an orthogonality assumption.
            error=scalar_up(error+up(scalar_sum(1,radius,error),2**-13))
            normal=up(up(scalar_up(normal/s_min),rn),1+2**-13)
            peak_normal=max(peak_normal,normal)
        if n==0:
            # Even identity bank follows the ordinary bank arithmetic allowance.
            radius=up(radius,1+2**-12)
            error=scalar_up(up(error,1+2**-12)+up(scalar_sum(1,radius),2**-13))
            normal=up(normal,1+2**-11);peak_normal=max(peak_normal,normal)
        require(peak_normal<=128,"normal bound")
    return scalar_up(radius+error),error,peak_normal,normal


def project(mat,p,derivative):
    rows=[]
    for k in range(3):
        q=(np.full(len(p),mat[3][k][derivative][0]),np.full(len(p),mat[3][k][derivative][1]))
        for j in range(3):
            q=add(q,mul((p[:,j],p[:,j]),mat[j][k][derivative]))
        rows.append(q)
    return tuple(np.stack([r[i] for r in rows],axis=-1) for i in range(2))


def finite_material(world,normal,uv,eye,materials):
    view=scalar_up(scalar_up(world/4)+eye)
    require(view<128,"camera bound")
    bounds=[]
    for mat in materials:
        n=normal if mat["normal_mode"]=="source" else 1.
        coords={"uv0":uv,"camera_position":scalar_up(view*4),"camera_normal":n,
                "camera_reflection":scalar_up(2*scalar_up(n*n)+1)}
        bound=scalar_up(coords[mat["coordinates"]]*max(map(abs,mat["uv_scale"])))
        shift=float(norm_box((np.array(mat["uv_translation"]),np.array(mat["uv_translation"])))[1])
        result=scalar_up(scalar_up(bound*(1+2**-16))+shift)
        require(result<=1024,"material coordinate bound")
        bounds.append(result)
    return view,bounds


def finite_interval(position,velocity,second,half,error,lamps):
    # A directed component interval for the entire center line (not a sampled
    # distance), widened by componentwise second-derivative remainder and all
    # stage error. Distance-to-box is a conservative lower bound on line distance.
    h=fraction_box(half)[1]
    d=mul(velocity,(-h,h));box=add(position,d)
    remainder=hi(hi(np.maximum(np.abs(second[0]),np.abs(second[1]))*h)*h/2)
    widen=hi(remainder+error)
    box=(lo(box[0]-widen),hi(box[1]+widen))
    require(np.all(np.isfinite(box)),"finite directed interval")
    world=float(np.max(norm_box(box)[1]))
    require(world<=128,"world bound")
    nearest=math.inf
    for lamp in lamps:
        l=np.asarray(lamp)
        delta=(lo(box[0]-l),hi(box[1]-l))
        near=float(np.min(norm_box(delta)[0]))
        require(near>=2**-8,"point distance bound")
        nearest=min(nearest,near)
    return world,nearest


def position_normal(path,point,normal,scale_q16,*,wrong_normal=False,wrong_order=False):
    """Independent sample witness; not the continuous interval proof."""
    p=np.asarray(point,dtype=np.float64);n=np.asarray(normal,dtype=np.float64)
    stages=[(node.source_id,stage) for node in path for stage in node.transform.stages]
    for owner,stage in reversed(stages) if wrong_order else stages:
        scale=np.asarray([x/Q for x in scale_q16] if owner=="room_motion" else stage["scale"])
        rot=np.asarray(rotation(stage["rotation_turns"]))
        p=(p*scale)@rot+np.asarray(stage["translation"])
        n=(n*scale if wrong_normal else n/scale)@rot
    return p,n


def eligible_point(light, materials):
    return light["amplitude"] and any(m["light_mask"]&light["mask"] and (
        any(m["ambient"]) or any(m["diffuse"]) or m["specular_mode"]=="camera_local" and any(m["specular"]))
        for m in materials)


def preflight_roster(doc):
    render=doc.nodes["viewport"]
    require(tuple(render.inputs)==("camera","mesh_0","material_0","scene_0","light_0","light_1","light_2"),"fixed group and light roster")
    groups=json.loads(render.params["draw_groups"][0])
    require(groups=={"version":1,"prototype_ids":[0]},"one ordered group")
    bridge=doc.nodes[render.inputs["scene_0"][0]]
    path=[];stages=0
    owner=doc.nodes[bridge.inputs["scene"][0]]
    while True:
        require(owner.node_id not in path and "bank" not in owner.inputs,"acyclic bankless path")
        path.append(owner.node_id)
        recipe=json.loads(owner.params["transforms"][0])
        require(set(recipe)=={"stages"},"static peer source path")
        stages=plus(stages,len(recipe["stages"]))
        if "parent" not in owner.inputs:break
        owner=doc.nodes[owner.inputs["parent"][0]]
    require(path==["room_motion","room_outer","common"] and stages==3,"exact source path")
    materials=[];m=doc.nodes[render.inputs["material_0"][0]]
    while True:
        materials.append(node_values(m))
        if "previous" not in m.inputs:break
        require(len(materials)<2,"two material passes")
        m=doc.nodes[m.inputs["previous"][0]]
    ids=[]
    for port in ("light_0","light_1","light_2"):
        light=doc.nodes[render.inputs[port][0]]
        if light.operator_id=="nw.light.point" and eligible_point(node_values(light),materials):
            ids.append(light.node_id)
    return stages,tuple(ids)


def prepare(source):
    text=(BASE/"room.nwgraph").read_text()
    require(sha256(text.encode()).hexdigest()==SOURCE_GRAPH and derive(source)==text,"authenticated Bday graph")
    csl=source_bytes(source,"CSL").decode("latin1")
    owner="bday_walk_room_anim"
    require(f"load bday; FindLabel(3); store {owner};" in csl and
            f"load Spline_39; {owner}.scale = {owner}.scale + SplineCalc3(time);" in csl,"actual Bday scale owner")
    base=words(re.search(rf"^  {owner}\.scale = (.*);$",csl,re.M)[1])
    curve=read_private(field(csl,39,3,base))
    doc,errors=compiler.parse_graph_text(text,_defer_source_admission=True)
    require(doc is not None and not errors,"structural source parse")
    # Existing plan-only path guarantees stock geometry/source/resource caps
    # without baking. Fixed graph digest binds one group, path, lamp/port masks.
    forecast=plan_scene(doc,(1920,1080))
    recipe=doc.nodes["room_cage"].params["recipe"][0]
    parsed=cage.read(recipe,version=2)
    corners=len(parsed.topology.corners);passes=parsed.passes
    require((corners,passes)==(256,2),"confirmed pre-bake corner topology")
    stages,light_ids=preflight_roster(doc)
    require(light_ids==("light_1","light_2"),"pre-bake eligible point masks")
    cuts=sorted({0,Q,*(phase for phase,_ in curve.keys)})
    reserve_caps=reserve(corners,passes,64*(len(cuts)-1),1,stages,len(light_ids))
    require(reserve_caps["vertices"]==4096 and reserve_caps["world"]==262144 and reserve_caps["line"]==524288 and reserve_caps["matrix"]==512,"pre-refinement budget")
    return doc,curve,forecast,reserve_caps,cuts


def proof(source):
    started=time.perf_counter();cpu=time.process_time()
    doc,curve,forecast,caps,cuts=prepare(source)
    meter=Meter(caps)
    # No actual refinement or vertex materialization before above reservation.
    scene=read_scene(doc)
    g,=scene.groups
    bank,=scene.banks[g.bank].matrices()
    path=tuple(scene.path(g.scene))
    require([n.source_id for n in path]==["room_motion","room_outer","common"] and sum(len(n.transform.stages) for n in path)==3,"actual ordered path")
    require(tuple(path[0].transform.stages[-1]["scale"])==tuple(x/Q for x in curve.base_q16),"base equals actual local stage")
    materials=scene.materials[g.prototype]
    lamps=tuple(l["position"] for kind,l in scene.lights if kind=="point" and eligible_point(l,materials))
    require(len(lamps)==2 and scene.forecast==forecast,"actual source forecast/mask roster")
    received=np.frombuffer(scene.prototypes[g.prototype].vertex_bytes,dtype="<f4").reshape((-1,8)).astype(np.float64)
    meter.charge("vertices",len(received))
    points=np.array(tuple(dict.fromkeys(map(tuple,received[:,:3]))))
    require(len(points)<=len(received) and (len(received),len(points))==(1190,1026),"actual post-bake roster")
    coarse,error,peak_normal,normal=error_bounds(path,bank,curve,"room_motion",points,received[:,3:6])
    world=0.;nearest=math.inf
    for left,right in zip(cuts,cuts[1:]):
        for i in range(64):
            begin=F(left,Q)+F(right-left,Q)*F(i,64);end=F(left,Q)+F(right-left,Q)*F(i+1,64)
            mid=(begin+end)/2;half=(end-begin)/2
            meter.charge("intervals");meter.charge("box")
            mat=matrix(path,bank,curve,"room_motion",begin,end,meter)
            center=matrix(path,bank,curve,"room_motion",mid,mid,meter)
            for k,n in (("world",len(points)),("point_eval",2*len(points)),("remainder",len(points)),("line",len(points)*len(lamps))):
                meter.charge(k,n)
            p=project(center,points,0);v=project(center,points,1);a=project(mat,points,2)
            w,d=finite_interval(p,v,a,half,error,lamps)
            world=max(w,world);nearest=min(d,nearest)
    uv=float(np.max(norm_box((received[:,6:],received[:,6:]))[1]))
    eye_bounds=np.asarray(scene.camera["source_euler"].position.bounds)
    eye=scalar_up(float(norm_box((eye_bounds[:,0],eye_bounds[:,1]))[1])/4)
    view,material_bounds=finite_material(world,normal,uv,eye,materials)
    view_track=scene.camera["source_euler"];window,=view_track.windows;clock=view_track.clock
    def phase(tick):
        samples=tick*clock.numerator//clock.denominator
        beat=samples*Q//clock.samples_per_beat
        return (beat-window.cut_begin_q16)*Q//(window.cut_end_q16-window.cut_begin_q16)
    phases=[phase(window.master_begin),phase(5207610),phase(5353515)]
    values=[trace(curve,p)[2] for p in phases]
    require(phases[0]==0 and phases[1]==32768 and 0<=phases[2]<Q and len(set(values))==3,"actual clock witnesses")
    representative=received[0]
    actual=[position_normal(path,representative[:3],representative[3:6],value) for value in values]
    frozen=position_normal(path,representative[:3],representative[3:6],values[0])
    wrong=position_normal(path,representative[:3],representative[3:6],values[1],wrong_normal=True)
    order=position_normal(path,representative[:3],representative[3:6],values[1],wrong_order=True)
    require(np.max(np.abs(actual[1][0]-frozen[0]))>1e-3 and np.max(np.abs(actual[2][0]-frozen[0]))>1e-3
            and np.max(np.abs(actual[1][1]-wrong[1]))>1e-3 and np.max(np.abs(actual[1][0]-order[0]))>1e-3,
            "actual scale / normal / stage-order controls")
    return dict(reserved=caps,actual=dict(meter.actual),world=world,point_lower=nearest,normal_peak=peak_normal,
                normal_final=normal,error=error,coarse=coarse,view=view,material_bounds=material_bounds,clock_phases=phases,scales_q16=values,
                endpoint_q16=trace(curve,Q)[2],sample_position_delta=float(np.max(np.abs(actual[1][0]-frozen[0]))),
                sample_normal_negative_delta=float(np.max(np.abs(actual[1][1]-wrong[1]))),
                source_roles=forecast["roles"],source_charge=forecast["source_bytes"],
                wall_seconds=time.perf_counter()-started,cpu_seconds=time.process_time()-cpu,
                peak_process_rss_platform_units=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss if resource else None)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("source",type=Path)
    print(json.dumps(proof(cli.parse_args().source),indent=2))
