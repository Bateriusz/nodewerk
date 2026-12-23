"""Compile editable Gen12 arrow coverage in individually admitted beats of cut 1815."""
import argparse
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
from gen12_camera import HERE,PIN,compiler,curves,F,require,sample,spline
from floor_torus import floats,parameters,geometry
import film_finite_patches as finite

STUDY_BEATS = (512, 513, 514, 518, 519, 520, *range(521,528))


def offsets(scale):
    # _types.cpp sGetRnd and zero sSetRndSeed. Even the zero-speed/rotation
    # channels consume draws; their three-vector speed rejection is variable.
    state=0
    def draw():
        nonlocal state
        first=(state*214013+2531011)&0xffffffff
        state=(first*214013+2531011)&0xffffffff
        return ((((first<<6)&0xffff0000)|((state>>10)&65535))&0x3fffffff)
    def sign():
        return F(F(draw()*2.0)/(1<<30)-1)
    for _ in range(4):draw()
    for i in range(178):
        xyz=[F(sign()*F(n*.5)) for n in scale]
        while True:
            x,y,z=(sign() for _ in range(3))
            if F(F(F(x*x)+F(y*y))+F(z*z))<=1:break
        for _ in range(7):draw()
        yield xyz


def load(raw):
    require(hashlib.sha256(raw).hexdigest()==PIN,"use the final pinned Theta project")
    require(hashlib.sha256(raw[213724:214140]).hexdigest()=="67561e54ab2ac8554bfb48e3af530a6dea7e124de6bd16f8a3f574f43306b995",
            "source emitter animation/inputs changed")
    _,_,w=parameters(raw,213724,197)
    require(w[:3]==(49,178,0),"wrong source emitter")
    path=[curves.read(k,-128,128,"arrowparticles") for k in spline(raw,259472,"arrowparticles",0,3)]
    juggle=curves.read(spline(raw,259660,"juggle",0,3)[0],-1,1,"juggle")
    return path,juggle,list(offsets(floats(w[3:6])))


def poses(inputs,tick):
    require(sample(512)<=tick<sample(592),"only the direct 1815 viewport (no parent pulse)")
    path,juggle,spread=inputs
    anim=phase_at(juggle,tick)
    for i,v in enumerate(spread):
        yield pose(path,i,v,anim)


def phase_at(juggle,tick):
    beat=F((tick*5888//1875)/65536)
    return F(F(beat*F(.01))+curves.evaluate(juggle,beat%1))%1


def pose(path,i,v,anim):
    phase=F(anim+F(i/178))%1
    base=[curves.evaluate(c,phase) for c in path]
    future=[curves.evaluate(c,F(phase+F(.01))) for c in path]
    dx,dy,dz=[F(b-a) for a,b in zip(base,future)]
    require(base[1]==0 and dy==0,"this planar tangent assumption no longer applies")
    if dx*dx+dz*dz<=1e-20:dx,dz=1,0
    # Named spline adds spread, and lack of an input GenSpline adds spread
    # once more in the separate line-mode else. No heuristic randomizer.
    x,y,z=[F(F(a+b)+b)/16 for a,b in zip(base,v)]
    return [-x,y,z],[0,-math.degrees(math.atan2(dx,dz)),0]


def face_source():
    result=[]
    prototype=geometry.read(json.loads((HERE/"arrow.assembly.json").read_bytes()))
    for part in prototype.parts:
        mesh,_=geometry.prepare_part(part)
        for f in mesh.faces:
            # Flip x into the camera chart, reverse source winding to match.
            pp=[[-mesh.points[k][0],*mesh.points[k][1:]] for k in reversed(f.corners)]
            for r in range(len(pp)):
                p=pp[r:]+pp[:r];origin=p[0]
                u=[x-y for x,y in zip(p[1],origin)]
                v=[x-y for x,y in zip(p[-1],origin)]
                decl=dict(origin=origin,u=u,v=v,corners=len(p),sides="both")
                if len(p)==4:
                    w=[x-y for x,y in zip(p[2],origin)]
                    a,b,c=finite.dot(u,u),finite.dot(u,v),finite.dot(v,v)
                    d,e=finite.dot(u,w),finite.dot(v,w)
                    decl["corner2"]=[(c*d-b*e)/(a*c-b*b),(a*e-b*d)/(a*c-b*b)]
                try:record=finite.face(decl,[-4]*3,[4]*3)
                except ValueError:continue
                require(max(math.dist(x,y) for x,y in zip(p,record.points))<.000003,"stock face differs from Arrow")
                result.append(decl);break
            else:raise ValueError("no numerically safe unmodified original face chart")
    require(len(result)==10,"both Arrow closed surfaces are required")
    return result


def value(track,t):
    keys=track["keys"]
    for a,b in zip(keys,keys[1:]):
        if t<=b["tick"]:
            k=(t-a["tick"])/(b["tick"]-a["tick"])
            return [x+k*(y-x) for x,y in zip(a["value"],b["value"])]
    raise ValueError("tick outside shot")


def movement(inputs,idx,start,stop):
    path,juggle,spread=inputs
    @lru_cache(maxsize=None)
    def state(t):
        pos,rot=pose(path,idx,spread[idx],phase_at(juggle,start+t))
        return pos,rot[1]
    def delta(a,b):
        return (b-a+180)%360-180
    last=stop-start-1
    # Compare against actual source motion. Resolve wrap/fallback on adjacent
    # integer presentation ticks, never tween unwrapped clocks over a reset.
    knots={0,last}
    def fit(a,b):
        if b-a<=1:return
        pa,ra=state(a);pb,rb=state(b)
        for t in sorted({a+(b-a)*k//8 for k in range(1,8)}-{a,b}):
            f=(t-a)/(b-a);pc,rc=state(t)
            if (math.dist(pc,[x+(y-x)*f for x,y in zip(pa,pb)])>.00025 or
                    abs(delta(ra+delta(ra,rb)*f,rc))>.12):
                m=(a+b)//2;knots.add(m);fit(a,m);fit(m,b);break
    fit(0,last)
    pos=[];rot=[];prev=None
    for t in sorted(knots):
        p,r=state(t);r=r if prev is None else prev+delta(prev,r)
        pos.append(dict(tick=t,value=[round(v,7) for v in p]))
        rot.append(dict(tick=t,value=[0,round(r,6),0]));prev=r
    for lane in (pos,rot):
        lane.append(dict(lane[-1],tick=last+1))
    return [dict(channel="transform.position",keys=pos),dict(channel="transform.rotation",keys=rot)]


def graph(inputs,tick,stop=None):
    doc=compiler.load_graph(HERE/"terminal/terminal-clear.nwgraph")
    film=doc.nodes["film"]; geom=doc.nodes.pop("unseen_stock_owner")
    geom.node_id="mesh_arrow_1852";geom.params["half_extents"]=["2","2","2"]
    doc.nodes[geom.node_id]=geom;film.inputs["geometry"]=(geom.node_id,"out")
    scene=json.loads(film.params["scene"][0]); settings=json.loads(film.params["production"][0])
    faces=face_source()
    settings.update(finite_patches=dict(version=1,prototypes=[dict(geometry=geom.node_id,faces=faces)]))
    settings["rendering"].update(max_distance=24)
    duration=1 if stop is None else stop-tick
    require(stop is None or any((tick, stop) == (sample(beat), sample(beat+1)) for beat in STUDY_BEATS),
            "only one admitted beat of cut 1815")
    scene["duration_ticks"]=duration
    scene["materials"]=[dict(id="coverage",base_color=[0,0,0,1],emission=[1,1,1],roughness=1,metallic=0)]
    scene["objects"]=[dict(id=f"arrow_{i:03d}",geometry=geom.node_id,material="coverage",
        transform=dict(position=position,rotation=rotation,scale=[1/16]*3)) for i,(position,rotation) in enumerate(poses(inputs,tick))]
    if stop is not None:
        for i,obj in enumerate(scene["objects"]):obj["tracks"]=movement(inputs,i,tick,stop)
    shot=json.loads((HERE/"gen12-cameras.json").read_bytes())[1]
    require(shot["id"]=="viewport_1815","wrong camera cut")
    for field in ("position","target"):
        lane=shot.pop(field+"_track");t=tick-sample(512)
        shot[field]=value(lane,t)
        if stop is not None:
            e=stop-1-sample(512)
            points=sorted({t,e}|{k["tick"] for k in lane["keys"] if t<k["tick"]<e})
            keys=[dict(tick=x-t,value=value(lane,x),interpolation="linear") for x in points]
            keys.append(dict(keys[-1],tick=duration))
            shot[field+"_track"]=dict(keys=keys)
    shot["end_tick"]=duration
    scene["cameras"]=[dict(id="main",shots=[shot])]
    for k,data in (("scene",scene),("production",settings)):
        film.params[k]=[json.dumps(data,separators=(",",":"))]
    return compiler.emit_semantic_graph_text(doc)


if __name__=="__main__":
    cmd=argparse.ArgumentParser(description=__doc__)
    cmd.add_argument("project",type=Path);cmd.add_argument("graph",type=Path)
    a=cmd.parse_args()
    data=graph(load(a.project.read_bytes()),sample(512),sample(513))
    with a.graph.open("x",encoding="utf-8",newline="\n") as out:out.write(data)
