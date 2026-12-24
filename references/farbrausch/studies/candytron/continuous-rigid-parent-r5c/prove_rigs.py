"""Private source shared-rigid-parent certificate, with full camera authority."""
from fractions import Fraction as F
from hashlib import sha256
from pathlib import Path
import argparse
import json
import re
import runpy
import sys
import time
try:import resource
except ImportError:resource=None
import numpy as np

from rigid_numeric import (Q,U,ER,require,read_curve,evaluate,matrix,transform,direction,
                           suffix_error,pair_lower,squared_lower,direction_certificate,direction_toward,point_toward,reflected_quarter,f32,PI_LO)
HERE=Path(__file__).resolve().parent
BASE=HERE.parent
sys.path[:0]=[str(BASE/"continuous-scale-r2b"),str(BASE/"sprung-room"),str(BASE/"blau-raum-fx5-room")]
from prove_bday import (checked,plus,Meter,norm_box,add,mul,scalar_up,scalar_down,
                        scalar_sum,gram_norm,fraction_box,finite_material,eligible_point)
from check_room import source_bytes,parameters,words,field,generate
from derive_room import derive
import nw03_compiler as compiler
import nw06_indexed_cage as cage
from nw06_raster import rotation,node_values
from nw06_raster_hierarchy_scene import read_scene,plan_scene

CASES={
 "Global42":("blau-raum-fx1-mid-three-owners/mid-three-owners.nwgraph","65507a9a6df81ac4ad8d90daba4ce9a42657de4862165b84ff177abb2c3b426d",
             "blau-raum-fx1-entry-three-owners/entry.nwgraph","4b08a544f204295deb90e0610ee0771a7ef3cac8932a33287a4cc5e2118dd1d4",
             "  store water;","  store blau_raum_fx1;",5777597,6108953,17354752,18350080,5943276,
             (("actor_pose","common"),("room_motion","room_outer","common"),("object_pose","common"))),
 "Global44":("blau-raum-fx5-mid-rig/mid-rig.nwgraph","c1a5f7263175ad44e3cb5e9ea198326cdae88fbe17ebea0463b8cf880a43affc",
             "blau-raum-fx5-room/room.nwgraph","f65772944515e41fafb1b281530f3e5a86720647f952003f173d51f466112b76",
             "  store blau_raum_fx1;","  store blau_raum_fx5;",6108953,7505285,18350080,22544384,6807119,
             (("room_motion","room_outer","common"),)),
 "Sprung":("sprung-room-late-rig/late-rig.nwgraph","5c282da51df343562a040a8643b982469343bef520fd91eba64998a641857b5d",
           "sprung-room/room.nwgraph","47ee5d83db2799baf3c5dda601eaf860706c7eadae5314968450ffde43db0218",
           "  store walk_scene_room;","  store babe_sprung_scene_fx1;",7505285,8945252,22544384,26869760,8911503,
           (("room_motion","room_outer","common"),))
}


def raw_camera(doc):return json.loads(doc.nodes["camera"].params["recipe"][0])
def raw_affine(doc,node):return json.loads(doc.nodes[node].params["transforms"][0])
def vec_upper(v):a=np.asarray(v,dtype=float);return float(norm_box((a,a))[1])
def upper(x):return fraction_box(F(x))[1]
def lower(x):return fraction_box(F(x))[0]


def verify_attachment(path,parent,owned,bank,scale,*,graph_id,attachment_graph_id,stationary=False):
    require(graph_id and graph_id==attachment_graph_id,"foreign source graph")
    require(not stationary and parent in owned and parent==path[-1] and len(set(path))==len(path),"canonical shared parent")
    require(bank is None and tuple(scale)==(1,1,1),"rigid bankless common")
    return True


def clock_phase(camera,tick):
    w,=camera["windows"];c=camera["clock"]
    require(w["master_begin"]<=tick<w["master_begin"]+w["local_end"],"source clock active tick")
    beat=(tick*c["numerator"]//c["denominator"])*Q//c["samples_per_beat"]
    phase=(beat-w["cut_begin_q16"])*Q//(w["cut_end_q16"]-w["cut_begin_q16"])
    require(0<=phase<Q,"visible source phase")
    return phase


def verify_camera(camera,name,case):
    w,=camera["windows"];start,end,lo,hi=case[6:10]
    require(w==dict(local_begin=0,local_end=end-start,master_begin=start,cut_begin_q16=lo,cut_end_q16=hi),"full original camera window")
    require(camera["clock"]==dict(numerator=147,denominator=160,samples_per_beat=20045),"original source clock")
    require(camera["near"]==.03125 and camera["far"]==64,"original clip bounds")
    require(len(camera["position"]["keys"])==(5 if name=="Global44" else 1) and len(camera["euler_radians"]["keys"])==1,"full independent source camera")
    return camera


def parse_graph(path,digest):
    text=(BASE/path).read_text()
    require(sha256(text.encode()).hexdigest()==digest,"exact registered study input")
    doc,errors=compiler.parse_graph_text(text,_defer_source_admission=True)
    require(doc is not None and not errors,"structural graph parse")
    return text,doc


def source_inputs(name,source):
    case=CASES[name]
    text,doc=parse_graph(*case[:2]);full_text,full=parse_graph(*case[2:4])
    src=source_bytes(source,"CSL").decode("latin1")
    shot=src.split(case[4],1)[1].split(case[5],1)[0]
    camera=verify_camera(raw_camera(full),name,case)
    # Source script stack places the light siblings before the final common
    # scene transformation and its labeled viewport.
    label=22 if name=="Sprung" else 39
    common_end=re.search(rf"TransScene\([^;]+\);\s*LabelScene\({label}\);\s*Viewport",shot)
    require(common_end is not None and shot.rfind("LightScene(")<common_end.start(),"actual source common light owner")
    # Independent existing source replay; no PAC or source audio. G42 prior
    # received geometry is pinned, and midpoint source rig rederives from CSL.
    if name=="Global42":
        replay=runpy.run_path(str(BASE/"blau-raum-fx1-mid-three-owners/derive_pose.py"))["build"](source)[0]
        owner="blau_raum_fx1_schwimm"
        raw_rot=field(src,107,3,words(re.search(rf"^  {owner}\.rotate = (.*);$",src,re.M)[1]))
        pos=field(src,108,3,words(re.search(rf"^  {owner}\.translate = (.*);$",src,re.M)[1]))
        pos["version"]=2;pos["tangent_guard"]=pos["keys"].pop()
        raw_common=raw_affine(full,"common")["stages"][0]
    elif name=="Global44":
        require(derive(source)==full_text,"full original Global44 camera/room replay")
        replay=runpy.run_path(str(BASE/"blau-raum-fx5-mid-rig/derive_rig.py"))["build"](source)[0]
        raw_common=raw_affine(full,"common")["stages"][0]
        raw_rot=raw_affine(full,"common")["rotation_curve"];pos=None
    else:
        require(generate(source)==full_text,"full original Sprung source replay")
        replay=runpy.run_path(str(BASE/"sprung-room-late-rig/derive_rig.py"))["build"](source)[0]
        raw_common=raw_affine(full,"common")["stages"][0]
        raw_rot=raw_affine(full,"common")["rotation_curve"];pos=None
    require(replay==text,"detached source rig byte identity")
    require(raw_common["scale"]==[1,1,1],"source rigid common")
    if name!="Global44":
        v,=parameters("Viewport",shot);fields=words(v)
        require(camera["position"]["base_q16"]==fields[:3] and camera["euler_radians"]["base_q16"]==fields[3:6],"actual fixed source camera")
    curves={"parent_rotation":(raw_rot,32,False),"camera_position":(camera["position"],64,False),
            "camera_angle":(camera["euler_radians"],16*PI_LO,False)}
    if pos:curves["parent_position"]=(pos,128,True)
    lamps=[]
    for row in parameters("LightScene",shot):
        angles,position=[words(x) for x in re.findall(r"\[([^\]]+)\]",row)][1:]
        kind=int(row.split("],")[-1].split(",")[0])
        require(kind in (0,2),"original light kind")
        key=None
        if name=="Global44" and kind==2:
            owner="blau_raum_fx5_licht";base=words(re.search(rf"^  {owner}\.rotate = (.*);$",src,re.M)[1])
            require(base==angles,"actual local direction base")
            key="local_direction";curves[key]=(field(src,93,3,base),32,False)
        lamps.append(dict(kind=kind,angles=tuple(angles),position=tuple(position),curve=key,source_range=words(row.split("],")[-1])[0]/Q if kind==0 else None))
    require(tuple(l["kind"] for l in lamps)=={"Global42":(0,0),"Global44":(0,2),"Sprung":(2,2,0,0)}[name],"ordered original light roster")
    return doc,full,camera,raw_common,curves,lamps


def preflight(name,doc,full,raw_curves,lamps):
    render=doc.nodes["viewport"]
    # Stock ordinary planners, without cage refinement, both source inputs.
    forecast=plan_scene(doc,(1920,1080));plan_scene(full,(1920,1080))
    proto_ids=json.loads(render.params["draw_groups"][0])["prototype_ids"]
    rows=[]
    for gi,pi in enumerate(proto_ids):
        mesh=doc.nodes[render.inputs[f"mesh_{pi}"][0]]
        node=doc.nodes[mesh.inputs["mesh"][0]]
        c=cage.read(node.params["recipe"][0],version=int(node.version[0]))
        v=checked(len(c.topology.corners),4**c.passes)
        bridge=doc.nodes[render.inputs[f"scene_{gi}"][0]]
        owner=doc.nodes[bridge.inputs["scene"][0]];path=[];stages=0
        while True:
            require(owner.node_id not in path and "bank" not in owner.inputs,"identity bank source path")
            path.append(owner.node_id)
            r=raw_affine(doc,owner.node_id)
            require(set(r)=={"stages"},"detached static source path")
            if owner.node_id!="common":stages=plus(stages,len(r["stages"]))
            if "parent" not in owner.inputs:break
            owner=doc.nodes[owner.inputs["parent"][0]]
        require(tuple(path)==CASES[name][-1][gi],"exact group source path")
        verify_attachment(path,"common",doc.nodes,None,raw_affine(doc,"common")["stages"][0]["scale"],graph_id=CASES[name][1],attachment_graph_id=CASES[name][1])
        m=doc.nodes[render.inputs[f"material_{pi}"][0]];mats=[]
        while True:
            mats.append(node_values(m))
            if "previous" not in m.inputs:break
            require(len(mats)<2,"material roster")
            m=doc.nodes[m.inputs["previous"][0]]
        indexes=[]
        for i,lamp in enumerate(lamps):
            l=doc.nodes[render.inputs[f"light_{i}"][0]]
            require(l.operator_id==("nw.light.point" if lamp["kind"]==0 else "nw.light.directional"),"source graph light kind")
            if lamp["kind"]==0 and eligible_point(node_values(l),mats):indexes.append(i)
        rows.append(dict(v=v,stages=stages,points=tuple(indexes),path=tuple(path)))
    K=plus(*(len(x[0]["keys"]) for x in raw_curves.values()));C=len(raw_curves)
    S=plus(*(len(x[0]["keys"])-1 for x in raw_curves.values()));G=plus(*(int(x[2]) for x in raw_curves.values()))
    N=plus(checked(3,K),4);D=plus(*(int(x["kind"]==2) for x in lamps));L=plus(*(int(x["kind"]==0) for x in lamps))
    caps=dict(vertices=plus(*(r["v"] for r in rows)),stage_matrix=plus(*(r["stages"] for r in rows)),
              bank_matrix=len(rows),stage_vertex=plus(*(checked(r["v"],r["stages"]) for r in rows)),
              bank_vertex=plus(*(r["v"] for r in rows)),pair=plus(*(checked(r["v"],len(r["points"])) for r in rows)),
              error_stage=plus(*(plus(r["stages"],1) for r in rows)),error_lamp=checked(len(rows),L),identity=len(rows),
              shared_bound=1,keys=K,end_lanes=checked(3,K),coeff_lanes=checked(3,S),
              hull=checked(12,S),margin=checked(3,S),guards=G,probe=N,
              curve_eval=checked(N,C),ratio=checked(N,C),horner=checked(18,N,C),
              sample_matrix=checked(N,1+D),trig_terms=checked(N,1+D,168),matrix_lanes=checked(N,1+D,9),sample_direction=checked(N,D),
              sample_point=checked(N,L),sample_control=checked(N,plus(L,D)),direction_bound=D)
    return rows,caps,forecast


def prefix(s,g,row,meter,graph_id):
    proto=s.prototypes[g.prototype];raw=np.frombuffer(proto.vertex_bytes,"<f4").reshape((-1,8)).astype(float)
    require(len(raw)<=row["v"],"received vertices over prospective count")
    meter.charge("vertices",len(raw))
    p=np.asarray(tuple(dict.fromkeys(map(tuple,raw[:,:3]))));require(len(p)<=len(raw),"dedup")
    box=(p,p);rad=float(np.max(norm_box(box)[1]));err=0.
    normal=float(np.max(norm_box((raw[:,3:6],raw[:,3:6]))[1]));peak=normal
    nodes=tuple(s.path(g.scene))
    common=nodes[-1];verify_attachment(tuple(x.source_id for x in nodes),"common",tuple(x.source_id for x in s.scenes),common.bank,common.transform.stages[0]["scale"],graph_id=graph_id,attachment_graph_id=graph_id)
    require(s.scenes[0] is common and common.parent is None and common.bank is None,"canonical actual bankless ordinal zero")
    require(tuple(x.source_id for x in nodes)==row["path"],"actual path")
    meter.charge("identity")
    bank,=s.banks[g.bank].matrices();require(np.array_equal(bank,np.identity(4)),"actual identity bank")
    for k,node in enumerate(nodes[:-1]):
        require(node.transform.rotation is None and node.transform.translation is None,"fixed prefix")
        for stage in node.transform.stages:
            meter.charge("stage_matrix");meter.charge("stage_vertex",len(p));meter.charge("error_stage")
            r=rotation(stage["rotation_turns"]);rn=gram_norm(r);scale=stage["scale"]
            box=mul(box,(np.array(scale),np.array(scale)))
            out=[]
            for j in range(3):
                q=(np.full(len(p),stage["translation"][j]),np.full(len(p),stage["translation"][j]))
                for i in range(3):q=add(q,mul((box[0][:,i],box[1][:,i]),(r[i][j],r[i][j])))
                out.append(q)
            box=tuple(np.stack([v[d] for v in out],axis=-1) for d in range(2))
            err=scalar_up(scalar_up(err*max(scale))*rn)
            rad=scalar_sum(scalar_up(scalar_up(rad*max(scale))*rn),vec_upper(stage["translation"]))
            err=scalar_sum(err,scalar_up(scalar_sum(1.,rad,err)*2**-13))
            normal=scalar_up(scalar_up(scalar_up(normal/min(scale))*rn)*(1+2**-13));peak=max(peak,normal)
        if k==0:
            meter.charge("bank_matrix");meter.charge("bank_vertex",len(p))
            err=scalar_sum(scalar_up(err*(1+2**-12)),scalar_up(scalar_sum(1.,rad)*2**-13))
            normal=scalar_up(normal*(1+2**-11));peak=max(peak,normal)
    rad=float(np.max(norm_box(box)[1]))
    normal=upper(F(normal)+suffix_error(normal,0,0));peak=max(peak,normal)
    require(peak<=128,"normal finite domain")
    uv=float(np.max(norm_box((raw[:,6:],raw[:,6:]))[1]))
    return box,rad,err,normal,peak,uv,len(raw),len(p)


def study(name,source):
    doc,full,camera,common,raw,lamps=source_inputs(name,source)
    specs,caps,forecast=preflight(name,doc,full,raw,lamps);meter=Meter(caps)
    curves={}
    for key,(r,bound,guard) in raw.items():
        k=len(r["keys"]);s=k-1
        for n,v in (("keys",k),("end_lanes",3*k),("coeff_lanes",3*s),("hull",12*s),("margin",3*s),("guards",int(guard))):meter.charge(n,v)
        curves[key]=read_curve(r,bound,guard=guard)
    meter.charge("shared_bound")
    shift=vec_upper([upper(max(abs(a),abs(b))) for a,b in curves["parent_position"].bounds]) if "parent_position" in curves else vec_upper(common["translation"])
    # Existing stock camera4 finite bounds remain authoritative; use union
    # with private exact bounds (constant endpoints can have tighter private
    # bound, not a reason to shrink the old finite envelope).
    from nw06_source_tcb import read_curve as stock_curve
    stock_pos=stock_curve(camera["position"],"full original eye",result_bound=64).bounds
    stock_angles=stock_curve(camera["euler_radians"],"full original angle",result_bound=16*np.pi).bounds
    eye_bounds=tuple((min(a,F(c)),max(b,F(d))) for (a,b),(c,d) in zip(curves["camera_position"].bounds,stock_pos))
    angle_bounds=tuple((min(a,F(c)),max(b,F(d))) for (a,b),(c,d) in zip(curves["camera_angle"].bounds,stock_angles))
    eye=scalar_up(vec_upper([upper(max(abs(a),abs(b))) for a,b in eye_bounds])/4)
    require(eye<128 and all(max(abs(a),abs(b))<=64 for a,b in curves["camera_angle"].bounds),"full camera finite")
    if name=="Global44":require(eye>.69337429 and eye<.69337431,"full five-key eye, not frozen midpoint")
    # Actual source bake starts only after all checked prospective reservation.
    scene=read_scene(doc);require(scene.forecast==forecast,"stock plan/readback")
    results=[]
    for row,g in zip(specs,scene.groups,strict=True):
        actual_indexes=tuple(i for i,(kind,light) in enumerate(scene.lights) if kind=="point" and eligible_point(light,scene.materials[g.prototype]))
        require(actual_indexes==row["points"],"post-bake eligible light mask readback")
        box,r,e,normal,peak,uv,recv,unique=prefix(scene,g,row,meter,CASES[name][1])
        meter.charge("error_stage")
        eg=suffix_error(r,e,shift);world=upper(F(r)+F(shift)+eg)
        require(world<=128,"world bound")
        distances=[]
        for i in row["points"]:
            meter.charge("pair",unique);meter.charge("error_lamp")
            lamp=lamps[i];local=np.array(lamp["position"])/Q
            require(np.all(np.abs(local)<=128),"source point axis domain")
            lr=vec_upper(local);el=suffix_error(lr,0,shift)
            require(upper(F(lr)+F(shift)+el)<=128,"fixed case point axis proof")
            d=float(np.min(norm_box((np.nextafter(box[0]-local,-np.inf),np.nextafter(box[1]-local,np.inf)))[0]))
            world_pair,shader_pair,eg2,el2=pair_lower(d,r,e,lr,shift)
            squared=squared_lower(shader_pair);require(squared>=F(1,2**20),"point shader distance threshold")
            distances.append(dict(local_lower=d,world_pair_lower=lower(world_pair),shader_lower=lower(shader_pair),squared_lower=lower(squared)))
        view_radius=scalar_sum(world/4,eye);cam_e=U*F(view_radius)+F(1,10**36)
        view_extra=upper(suffix_error(view_radius,cam_e,0))
        view,bounds=finite_material(world,normal,uv,scalar_sum(eye,view_extra),scene.materials[g.prototype])
        results.append(dict(path=row["path"],received=recv,unique=unique,prefix_radius=r,prefix_error=e,world_upper=world,
                            normal_peak=peak,view_upper=view,material_bounds=bounds,point_evidence=distances))
    direction_results=[]
    for l in lamps:
        if l["kind"]==2:
            meter.charge("direction_bound");err,mn=direction_certificate()
            direction_results.append(dict(norm_error=upper(err),squared_lower=lower(mn)))
    case=CASES[name];tick=case[10];sample=clock_phase(camera,tick);last=clock_phase(camera,case[7]-1)
    phases={0,Q,sample,last}
    for c in curves.values():
        for p,_ in c.keys:phases.update(x for x in (p-1,p,p+1) if 0<=x<=Q)
    actual_sample=None
    def sampled_matrix(angles):
        meter.charge("sample_matrix")
        # Each of 3 lanes uses 4 exact Taylor endpoint enclosures; 13 terms
        # and its next remainder term each. No trig invocation uncharged.
        meter.charge("trig_terms",168);meter.charge("matrix_lanes",9)
        return matrix(angles)
    for phase in sorted(phases):
        meter.charge("probe")
        values={}
        for key,c in curves.items():
            meter.charge("curve_eval")
            if c.keys[0][0]<phase<c.keys[-1][0] and all(phase!=p for p,_ in c.keys):
                meter.charge("ratio");meter.charge("horner",18)
            values[key]=evaluate(c,phase)
        rot=sampled_matrix(values["parent_rotation"])
        t=tuple(x/Q for x in values["parent_position"]) if "parent_position" in values else tuple(common["translation"])
        predicted=[]
        for l in lamps:
            if l["kind"]==0:
                meter.charge("sample_point")
                predicted.append(transform(tuple(x/Q for x in l["position"]),rot,t))
            else:
                meter.charge("sample_direction")
                d=transform(sampled_matrix(values[l["curve"]] if l["curve"] else l["angles"])[2],rot)
                require(sum(F(x)**2 for x in d)>F(1,2**36),"sample rounded direction threshold")
                predicted.append(d)
        if phase==sample:
            # Compare original full-camera evaluation to frozen detached camera
            # only at its authenticated single source tick, never for a hull.
            detached=raw_camera(doc)
            require(values["camera_position"]==tuple(detached["position"]["base_q16"]) and
                    values["camera_angle"]==tuple(detached["euler_radians"]["base_q16"]),"detached camera reciprocal")
            for pred,(kind,l) in zip(predicted,scene.lights,strict=True):
                actual=l["position"] if kind=="point" else l["direction"]
                require(np.max(np.abs(np.array(pred)-actual))<1e-5,"actual sampled source light reciprocal")
            shader_controls=[]
            for l,(kind,actual),pred in zip(lamps,scene.lights,predicted,strict=True):
                meter.charge("sample_control")
                if kind=="point":
                    require(actual["range"]==l["source_range"],"source point range readback")
                    toward=reflected_quarter(pred);rr=f32(F(l["source_range"])/4)
                    shader_controls.append(dict(reflected_toward_origin=toward,range_quarter=rr))
                else:shader_controls.append(dict(reflected_negated_direction=tuple(-sign*x for sign,x in zip((-1,1,1),pred))))
            actual_sample=dict(tick=tick,phase=sample,values=values,lights=predicted,shader_controls=shader_controls)
    require(actual_sample is not None,"actual source sample")
    return dict(case=name,reserved=caps,actual=dict(meter.actual),full_eye_upper=eye,full_angle_bounds=[[lower(a),upper(b)] for a,b in angle_bounds],
                full_window=camera["windows"][0],shift_upper=shift,groups=results,directions=direction_results,sample=actual_sample,last_visible_phase=last,
                source_roles=forecast["roles"],source_charge=forecast["source_bytes"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("source",type=Path);args=cli.parse_args()
    t=time.perf_counter();cpu=time.process_time()
    rows=[study(n,args.source) for n in CASES]
    print(json.dumps(dict(cases=rows,wall=time.perf_counter()-t,cpu=time.process_time()-cpu,
                         peak_rss_platform_units=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss if resource else None),indent=2))
