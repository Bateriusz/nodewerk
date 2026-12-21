"""Editable source camera operands for the two Gen12 viewports (no frame history)."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from floor_torus import PIN, floats, parameters, require, string
import nw03_compiler as compiler
import nw06_retained_scalar_curve as curves
import nw13_film as film
import nw13_scene as common

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[5]
ASSET=HERE/"gen12-cameras.json"
# Original byte offsets, op numbers, half-open master intervals (not film-local time).
ARMS=((247612,1829,216080,1816,448,512),(243652,1830,215036,1815,512,592))
F=curves.stage
def sample(beat):
    return (beat*480000+22)//23


def spline(raw,at,name,style,dims):
    kind,count,inter,res,n=struct.unpack_from("<5I",raw,at)
    label,pos=string(raw,at+16)
    require((label,count,inter,res)==(name,dims,style,0),"unexpected Gen12 spline")
    result=[]
    for _ in range(count):
        size,zero=struct.unpack_from("<2I",raw,pos); pos+=8
        require(zero==0 and 2<=size<=16,"invalid Gen12 spline keys")
        keys=[list(p) for p in struct.iter_unpack("<2f",raw[pos:pos+8*size])]
        pos+=8*size
        result.append(keys)
    return result


def source(project):
    raw=project.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==PIN,"expected pinned Theta final project")
    # Identical payloads, different integration arms. Unconnected boxes in
    # the editor are not compiled: follow only input ancestry of the 4 stores.
    digest="d10224a0581dd0b6eceafd14d25a7c46870e70909e07276e8a75608cfed812cc"
    require(all(hashlib.sha256(raw[off+52:off+1044]).hexdigest()==digest
                for _,_,off,_,_,_ in ARMS),"source viewport program changed")
    _,_,view=parameters(raw,215036,0xf0)
    require(view[:3]==(3,3,0xff000000) and view[11:13]==(0,0) and view[13]==view[14],
            "wrong mono viewport inputs")
    p=215036+56+len(view)*4; boxes={}
    for _ in range(26):
        x,y,w,code,arg,kind,auto,zero=struct.unpack_from("<8I",raw,p); p+=32
        value=None
        if kind==3:
            value,=struct.unpack_from("<f",raw,p); p+=4
        elif kind==4:
            value,p=string(raw,p)
        else:
            require(kind in (0,5),"unexpected animation operand")
        boxes[(x,y)]=(w,code,arg,auto,value)
    require(p==216080,"wrong viewport animation extent")
    def tree(x,y):
        w,code,arg,auto,val=boxes[x,y]
        parents=sorted((px,py) for (px,py),(pw,*_) in boxes.items() if py==y-1 and x<px+pw and px<x+w)
        return (code,arg,auto,val,tuple(tree(*k) for k in parents))
    def op(code,*kids,arg=0,auto=0,val=None): return (code,arg,auto,val,kids)
    clock=op(2,arg=0); phase=op(21,clock)
    arg=op(24,op(7,op(25,phase,val="campostime1")),auto=1,val=F(.013))
    expected={(5,9):op(0x91,op(24,op(19,arg),val=F(-94.495)),arg=6),
              (2,9):op(0x94,op(24,op(18,arg),val=F(94.945)),arg=6),
              (11,5):op(0x92,op(25,phase,val="camy"),arg=6),
              (15,5):op(0x97,op(25,phase,val="camrot12"),arg=3)}
    require({k:tree(*k) for k in expected}==expected,"source stores or connected operands changed")
    time,=spline(raw,260508,"campostime1",0,1)
    y=spline(raw,260112,"camy",1,3)[1]
    pitch,yaw,roll=spline(raw,260224,"camrot12",1,3)
    require(all(len(lane)==2 and lane[0][0]==0 and lane[1][0]==1 for lane in (y,pitch,yaw,roll))
            and all(v==0 for _,v in roll),"world-up look-at would lose a roll")
    spans=[]
    for event,gate,_,_,begin,end in ARMS:
        require(struct.unpack_from("<3I",raw,event)==(gate,begin<<16,end<<16),"wrong event window")
        name,off=string(raw,event+48)
        sname,off=string(raw,off+36)
        lo,hi=struct.unpack_from("<2f",raw,off)
        require(not sname and lo==0 and hi==(1 if gate==1829 else F(.202)),"wrong interval remap")
        spans.append(hi)
    return time,y,pitch,yaw,floats(view[9:11]),floats(view[13:14])[0],spans


def build(controls):
    keys,y,pitch,yaw,(far,near),zoom,spans=controls
    source_curve=curves.read(keys,-1,1,"Gen12 orbital parameter")
    def linear(lane,f):
        return F(lane[0][1]+F(f*F(lane[1][1]-lane[0][1])))
    def position(phase):
        t=F(curves.evaluate(source_curve,phase)+F(.013))*math.tau
        eye=(-F(F(-94.495)*F(math.cos(t)))/16,linear(y,phase)/16,F(F(94.945)*F(math.sin(t)))/16)
        p=linear(pitch,phase)*math.tau; a=linear(yaw,phase)*math.tau
        direction=(-math.cos(p)*math.sin(a),-math.sin(p),math.cos(p)*math.cos(a))
        return eye,tuple(x+u for x,u in zip(eye,direction,strict=True))
    shots=[]
    for (_,_,_,ident,begin,end),span in zip(ARMS,spans,strict=True):
        first=sample(begin); duration=sample(end)-first
        def state(t):
            # The end guard is NOT the next event; RAMP(1) wraps in source,
            # so protect its last displayed sample from cross-cut interpolation.
            tick=min(t,duration-1)
            beat_q=(first+tick)*5888//1875
            phase=F(span*F((beat_q-(begin<<16))/((end-begin)<<16)))
            return position(phase-math.floor(phase))
        nodes={0,duration-1,duration}
        def refine(a,b):
            if b-a<=1:return
            pa,ta=state(a);pb,tb=state(b)
            for m in {a+(b-a)*k//4 for k in (1,2,3)}-{a,b}:
                f=(m-a)/(b-a); pm,tm=state(m)
                if max(math.dist(v,[x+(z-x)*f for x,z in zip(l,r,strict=True)])
                       for v,l,r in ((pm,pa,pb),(tm,ta,tb))) > .00012:
                    m=(a+b)//2;nodes.add(m);refine(a,m);refine(m,b);break
        refine(0,duration-1)
        pos=[];aim=[]
        for t in sorted(nodes):
            for target,v in zip((pos,aim),state(t),strict=True):
                target.append(dict(tick=t,value=[round(n,9) for n in v],interpolation="linear"))
        fov=math.degrees(2*math.atan(1080/(2*960*zoom)))
        shots.append(dict(id=f"viewport_{ident}",start_tick=0,end_tick=duration,position=pos[0]["value"],
                          target=aim[0]["value"],up=[0,1,0],projection=dict(aspect=16/9,
                          near=near/16,far=far/16,fov_degrees=fov),position_track=dict(keys=pos),
                          target_track=dict(keys=aim)))
    first,last=(s["position_track"]["keys"] for s in shots)
    require(10.20 < math.dist(first[-1]["value"],last[0]["value"]) < 10.21
            and 8.69 < math.dist(first[-1]["value"],last[-1]["value"]) < 8.70,
            "the independently remapped second event was replaced with a continued or repeated path")
    return shots


def check(shots):
    # Test the actual Common scene reader in an empty-of-demo, temporary
    # structural carrier; neither the stock owner nor an unobserved background
    # is submitted to the study reconstruction.
    carrier=HERE/"terminal/terminal-clear.nwgraph"
    from copy import deepcopy
    import nw13_audio
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        master=compiler.load_graph(HERE/"terminal/terminal.nwgraph")
        first=master.nodes["plate"]; second=deepcopy(first);second.node_id="other";master.nodes["other"]=second
        second.inputs["previous"]=("plate","out");master.nodes["sequence"].inputs["clips"]=("other","out")
        for clip,shot in zip((first,second),shots,strict=True):
            doc=compiler.load_graph(carrier)
            node=doc.nodes["film"]
            scene=json.loads(node.params["scene"][0])
            scene["duration_ticks"]=shot["end_tick"]
            scene["cameras"]=[dict(id="main",shots=[shot])]
            node.params["scene"]=[json.dumps(scene,separators=(",",":"))]
            graph=folder/(shot["id"]+".nwgraph")
            graph.write_text(compiler.emit_semantic_graph_text(doc),encoding="utf-8")
            clip.params.update(production=[graph.name],label=[shot["id"]],duration=[str(shot["end_tick"])])
            loaded=compiler.load_graph(graph)
            root,=compiler._reachable_shader_roots(loaded)
            adopted=film.FrameOracle(loaded,root).scene
            for t in (0,shot["end_tick"]//2,shot["end_tick"]-1):
                c=common.camera_state(adopted,t)
                require(c.shot_id==shot["id"] and c.up==(0,1,0),"stock camera failed")
        clock="terminal-clock.song.json"
        song=json.loads((HERE/"terminal"/clock).read_bytes());song["duration_ticks"]=sum(s["end_tick"] for s in shots)
        (folder/clock).write_text(json.dumps(song),encoding="utf-8")
        master.nodes["score"].params["sha256"]=[hashlib.sha256(nw13_audio.compile_to_nwas(song)).hexdigest()]
        graph=folder/"admission.nwgraph"
        graph.write_text(compiler.emit_semantic_graph_text(master),encoding="utf-8")
        run=subprocess.run([sys.executable,"-B",str(REPO/"tools/nodewerkc.py"),"validate",str(graph)],
                           capture_output=True,text=True,check=True)
        status=json.loads(run.stdout)
        require(status["valid"] and status["diagnostics"]==[] and status["composition"]["clips"]==2
                and status["composition"]["presentation_end"]==song["duration_ticks"],"camera pair linkage failed")
        print("Isolated camera pair, stock composition admission:",status["semantic_digest"])


def check_all(controls,shots):
    """Optional independent vectorized translation of the pinned VM formulas."""
    import numpy as np
    keys,y,pitch,yaw,_,_,spans=controls
    def cubic(t):
        # Nonuniform Hermite basis rather than the production Horner coefficients.
        xx=np.array(keys)[:,0];yy=np.array(keys)[:,1]
        k=np.clip(np.searchsorted(xx,t,side="right")-1,0,len(xx)-2)
        prev=np.maximum(k-1,0);nxt=np.minimum(k+2,len(xx)-1)
        w=xx[k+1]-xx[k];u=(t-xx[k])/w
        m=w*(yy[k+1]-yy[prev])/(xx[k+1]-xx[prev]);n=w*(yy[nxt]-yy[k])/(xx[nxt]-xx[k])
        return (2*u**3-3*u*u+1)*yy[k]+(u**3-2*u*u+u)*m+(-2*u**3+3*u*u)*yy[k+1]+(u**3-u*u)*n
    for (_,_,_,ident,begin,end),shot,span in zip(ARMS,shots,spans,strict=True):
        duration=shot["end_tick"];first=sample(begin)
        lanes=[s["keys"] for s in (shot["position_track"],shot["target_track"])]
        knots=np.array([k["tick"] for k in lanes[0]])
        data=[np.array([k["value"] for k in lane],dtype=np.float32) for lane in lanes]
        maxp=maxa=0.
        for start in range(0,duration,65536):
            ticks=np.arange(start,min(start+65536,duration))
            phase=span*(((ticks+first)*5888//1875)-(begin<<16))/((end-begin)<<16)
            arg=(cubic(phase)+F(.013))*math.tau
            ref=np.column_stack((-F(-94.495)*np.cos(arg)/16,(y[0][1]+phase*(y[1][1]-y[0][1]))/16,
                                 F(94.945)*np.sin(arg)/16))
            rx=(pitch[0][1]+phase*(pitch[1][1]-pitch[0][1]))*math.tau
            ry=(yaw[0][1]+phase*(yaw[1][1]-yaw[0][1]))*math.tau
            ray=np.column_stack((-np.cos(rx)*np.sin(ry),-np.sin(rx),np.cos(rx)*np.cos(ry)))
            k=np.minimum(len(knots)-2,np.searchsorted(knots,ticks,side="right")-1)
            u=((ticks-knots[k])/(knots[k+1]-knots[k])).astype(np.float32)[:,None]
            eye,aim=[v[k]+u*(v[k+1]-v[k]) for v in data]
            d=(aim-eye).astype(float);d/=np.linalg.norm(d,axis=1)[:,None]
            maxp=max(maxp,float(np.max(np.linalg.norm(eye-ref,axis=1))))
            maxa=max(maxa,math.degrees(2*math.asin(float(np.max(np.linalg.norm(ray-d,axis=1)))/2)))
        require(maxp<.00025 and maxa<.015,"camera error exceeds authoring envelope")
        print(ident,duration,len(knots),"knots; worst sampled eye units and angle (degrees):",maxp,maxa)


def serialize(shots):
    return "[\n"+",\n".join(json.dumps(s,separators=(",",":")).replace('{"tick":','\n{"tick":') for s in shots)+"\n]\n"


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("project",type=Path)
    p.add_argument("--check-all",action="store_true",help="verify all displayed samples (NumPy)")
    p.add_argument("--write",type=Path,help="new editable JSON file");args=p.parse_args()
    controls=source(args.project);shots=build(controls);check(shots)
    if args.check_all:check_all(controls,shots)
    if args.write:
        with args.write.open("x",encoding="utf-8",newline="\n") as out:out.write(serialize(shots))
    else:require(json.loads(ASSET.read_bytes())==shots,"mismatched editable shots")
