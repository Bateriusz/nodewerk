"""Generate one admitted Gen12-ende beat with the original colour programs and point arrays."""
import argparse
from bisect import bisect_left
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import struct
from gen12_emitter import F,HERE,STUDY_BEATS,compiler,floats,graph,load,parameters,require,sample,spline
import nw13_audio

LAMPS=((211096,1795,0xff7d50),(212100,1797,0x5985ff))
LOW_STROBE = (243,113,68,77,121,243)
HIGH_STROBE = (255,129,84,93,137,255)
STUDIES = {
    512: ((0,3943,20869), .006, (LOW_STROBE,HIGH_STROBE),
          "cec88294c0c7f360d5a935cd4ce0512379bf49caca974e5cbb80121519fd8913"),
    513: ((0,3943,20869,20870), .011, (LOW_STROBE,HIGH_STROBE,LOW_STROBE),
          "2ce32850ca2800b746ed4463c0132121774c0e5f1d8c36db839c75ed110b2dc2"),
    514: ((0,3943,20869,20870), .016, (LOW_STROBE,HIGH_STROBE,LOW_STROBE),
          "2ce32850ca2800b746ed4463c0132121774c0e5f1d8c36db839c75ed110b2dc2"),
}

# Same composition layout as 513/512. The emitter still evaluates each
# beat at its own absolute time, including the last low sample of 518/520.
for beat, layout in ((518, 513), (519, 512), (520, 513)):
    cuts, _, palette, digest = STUDIES[layout]
    STUDIES[beat] = cuts, .05, palette, digest


# The absolute event clock produces a distinct one-sample low tail at
# 522: it begins one tick earlier than the other three-phase layouts.
NEXT_BEATS = range(521,528)
for beat, layout in ((521,513),(523,513),(524,512),(525,513),(526,512),(527,513)):
    cuts, _, palette, digest = STUDIES[layout]
    STUDIES[beat] = cuts, None, palette, digest
STUDIES[522] = ((0,3943,20868,20869),None,(LOW_STROBE,HIGH_STROBE,LOW_STROBE),
                "5c363f32b4bde25a5a59040b7b1775cb751b9d75810b5c8a6c4389aa232c6ddc")


def sampled_lamps(shot, rows, duration):
    """Prune only spheres proven outside at every integer presentation sample."""
    from gen12_emitter import value
    require(shot["up"] == [0,1,0], "expected stock world-up camera")
    six = {f"point_{owner}_{i}" for owner in (1795,1797) for i in (1,2,3)}
    candidates = [r for r in rows if r["id"] not in six]
    require(len(rows) == 12 and len(candidates) == 6, "source lamp arrays changed")
    tangent = math.tan(math.radians(shot["projection"]["fov_degrees"]*.5))*shot["projection"]["aspect"]
    norm = math.hypot(1,tangent)
    margin = math.inf
    for tick in range(duration):
        eye = value(shot["position_track"],tick)
        target = value(shot["target_track"],tick)
        dx,dy,dz = (b-a for a,b in zip(eye,target,strict=True))
        length = math.hypot(dx,dy,dz)
        horizontal = math.hypot(dx,dz)
        require(length > .9 and horizontal > .9, "degenerate camera axis")
        for r in candidates:
            x,y,z = (a-b for a,b in zip(r["position"],eye,strict=True))
            forward = (x*dx+y*dy+z*dz)/length
            right = (-x*dz+z*dx)/horizontal  # normalized forward x world-up
            # A whole light sphere must lie outside either the eye plane or
            # an inward horizontal side plane. Otherwise retain/fail closed;
            # never reduce a light's source range to make it fit.
            side = (tangent*forward-abs(right))/norm
            separation = -min(forward,side)-r["range"]
            require(math.isfinite(separation) and separation > .001,
                    f"cannot exclude {r['id']} at local tick {tick}")
            margin = min(margin,separation)
    return [r for r in rows if r["id"] in six], margin


def light_inputs(raw):
    # Both original animated operators are wired to the same scene Add and
    # Multiply. The ancestor viewport is 1815 (outside the pulsed transform).
    def rect(o):return struct.unpack_from("<4I",raw,o+8)
    def edge(c,p):
        x,y,w,page=rect(c);a,b,n,q=rect(p)
        return page==q and y+1==b and max(x,a)<min(x+w,a+n)
    require(all(edge(c,p) for c,p in ((211096,213108),(212100,213108),(213108,213568),
                (213568,214364),(214364,215036))),"wrong source light owner")
    mult=parameters(raw,213568,0xc2)[2]
    require(mult[:3]==(0x3f800000,)*3 and mult[3]==0 and mult[5:]==(0,0,0,0,6),"wrong multiplier")
    require(struct.unpack_from("<3I",raw,249732)==(1792,480<<16,512<<16),"warnlight gap changed")
    result=[]
    for off,ident,base in LAMPS:
        _,_,w=parameters(raw,off,0xc4)
        require(w[:3]==(0,0,0) and w[8]==0xff000000,"wrong light program defaults")
        h=struct.unpack_from("<13I",raw,off);p=off+56+4*len(w)
        rows=[]
        for i in range(h[10]):
            x,y,width,op,arg,kind,auto,zero=struct.unpack_from("<8I",raw,p);p+=32;val=None
            if kind==2:val,=struct.unpack_from("<I",raw,p);p+=4
            if kind==3:val,=struct.unpack_from("<f",raw,p);p+=4
            if kind==4:
                from floor_torus import string
                val,p=string(raw,p)
            rows.append((x,y,width,op,arg,auto,val))
        sh=0 if ident==1795 else 4
        require(sorted((x-sh,y,width,op,arg,auto,val) for x,y,width,op,arg,auto,val in rows)==sorted([
            (17,1,3,2,15,0,None),(17,2,3,21,0,0,None),(17,3,3,25,0,0,"stropulse"),
            (17,4,3,7,0,0,None),(14,5,3,2,0,0,None),(17,5,3,24,0,1,-.5),
            (17,6,3,24,0,0,2.),(14,6,3,25,0,0,"strobo"),(11,7,3,23,0,0,0xffffff),
            (14,7,6,13,0,0,None),(11,8,6,13,0,0,None),(8,8,3,23,0,0,base),
            (8,9,6,11,0,0,None),(8,10,3,191,8,0,None)]),"unexpected light VM")
        xyz=floats(w[3:6]);intensity,radius=floats(w[9:11])
        for i in range(6):
            a=i*floats(mult[4:5])[0]*math.tau;c,s=math.cos(a),math.sin(a);x,y,z=xyz
            result.append(dict(id=f"point_{ident}_{i}",type="point",position=[-(c*x+s*z)/16,y/16,(c*z-s*x)/16],
                        range=radius/16,intensity=intensity,base=base,shadow=bool(w[6]&2)))
    return result,spline(raw,259948,"strobo",2,3),spline(raw,260048,"stropulse",2,1)[0]


def phase(t):
    b=F(((sample(512)+t)*5888//1875)/65536)
    return F(F((b-512)/80)*F(.202)),b%1


def color(row,strobo,pulse,t):
    e,g=phase(t)
    def step(keys,at):
        return next(v for k,v in reversed(keys) if at>=k)
    gain=F(F(step(pulse,g)-.5)*2)
    result=[]
    for k,i in zip(strobo,(0,8,16)):
        val=(row["base"]>>i)&255
        word=max(0,min(255,int(F(F(F(val/255)+F(step(k,e)*gain))*255))))
        result.append(word)
    return tuple(reversed(result))


def trim(track,a,b):
    keys=track["keys"];ticks=[k["tick"] for k in keys]
    def at(t):
        j=bisect_left(ticks,t)
        if j==0 or ticks[j]==t:return keys[j]["value"]
        v,w=keys[j-1]["value"],keys[j]["value"];f=(t-ticks[j-1])/(ticks[j]-ticks[j-1])
        return [s+(e-s)*f for s,e in zip(v,w)]
    times=[a]+[t for t in ticks if a<t<b-1]+([b-1] if b-1>a else [])
    out=[dict(tick=t-a,value=at(t)) for t in times];out.append(dict(out[-1],tick=b-a));return dict(track,keys=out)


def legacy_lamps(late,rows,beat,direction_bound):
    interval_bounds={}
    for field in ("position","target"):
        points=[k["value"] for k in late[field+"_track"]["keys"]]
        interval_bounds[field]=[(min(p[a] for p in points),max(p[a] for p in points)) for a in range(3)]
    def bound_dist(box,anchor):return math.sqrt(sum(max(abs(l-c),abs(h-c))**2 for (l,h),c in zip(box,anchor)))
    eye=late["position"];target=late["target"]
    # Component hulls of linear keys hold at all interior samples; point/eye
    # vary little, as does the normalized forward (crossing up is impossible).
    ed=bound_dist(interval_bounds["position"],eye)
    # A sharper bound for target-eye is available by joining breakpoints, as
    # interpolation is linear between *either* lane's boundaries.
    pkeys=late["position_track"]["keys"];tkeys=late["target_track"]["keys"]
    require([k["tick"] for k in pkeys]==[k["tick"] for k in tkeys],"unmatched camera partition")
    slopes=[[(t["value"][j]-p["value"][j]) for j in range(3)] for p,t in zip(pkeys,tkeys)]
    df=math.sqrt(sum(max(abs(q[j]-v) for q in slopes)**2 for j,v in enumerate((0,0,-1))))
    require(ed<.04 and df<direction_bound,"frustum/eye envelope changed")
    tangent=math.tan(math.radians(late["projection"]["fov_degrees"]*.5))*late["projection"]["aspect"]
    rotation=4*df
    if beat in (518,519,520):
        require(late["up"]==[0,1,0] and df<.05,"expected near-horizontal world-up camera")
        # For unit u and v within df of u, |v-u|^2 =
        # (|v|-1)^2 + |v|*|normalize(v)-u|^2. Apply this to both
        # forward and its horizontal projection (right after rotation).
        # Unit side-plane coefficients have L1 norm at most sqrt(2).
        # sqrt(2/.95) < 1.5. Reserve an additional numeric margin.
        rotation=1.5*df+1e-5
    retained=[]
    for r in rows:
        x,y,z=[v-o for v,o in zip(r["position"],eye)]
        hplane=( -z*tangent-abs(x))/math.sqrt(1+tangent*tangent)
        reserve=ed+rotation*(math.hypot(x,y,z)+ed)
        if min(hplane,-z)+r["range"] < -reserve:continue
        retained.append(r)
    return retained


def produce(raw,directory,beat=512):
    require(beat in STUDIES,"only one admitted beat of cut 1815")
    cuts,direction_bound,_,_=STUDIES[beat]
    inputs=load(raw);rows,strobo,pulse=light_inputs(raw)
    start,stop=sample(beat),sample(beat+1)
    origin=start-sample(512)
    text=graph(inputs,start,stop);duration=stop-start
    changes=[0];last=None
    for t in range(duration):
        pair=tuple(color(r,strobo,pulse,origin+t) for r in (rows[0],rows[6]))
        if last is not None and pair!=last:changes.append(t)
        last=pair
    changes.append(duration);require(tuple(changes)==cuts,"unexpected exact light-color cuts")
    doc,errors=compiler.parse_graph_text(text);require(doc is not None and not errors,"bad geometry graph")
    holder=doc.nodes["film"]
    src=json.loads(holder.params["scene"][0]);settings=json.loads(holder.params["production"][0])
    mat=parameters(raw,219616,0xd0)[2]
    require(mat[48:54]==(3,0,0,0x42000000,0xffffffff,0xff000000),"wrong material1839")
    for f in settings["finite_patches"]["prototypes"][0]["faces"]:f["sides"]="front"
    # The original has 12 sphere lights. For each admitted beat the source
    # camera looks near -Z. Discard only six lamps proven off
    # screen by a positive camera envelope; keep the two borderline lamps.
    late=src["cameras"][0]["shots"][0]
    if beat in NEXT_BEATS:
        retained, margin = sampled_lamps(late,rows,duration)
        print("minimum omitted-sphere separation",margin)
    else:
        retained = legacy_lamps(late,rows,beat,direction_bound)
    require([r["id"] for r in retained]==[f"point_{n}_{i}" for n in (1795,1797) for i in (1,2,3)],
            "changed visible lamp roster")
    directory.mkdir()
    master=compiler.load_graph(HERE/"terminal/terminal.nwgraph")
    clips=[master.nodes["plate"]]
    for suffix in ("b","c")[:len(changes)-2]:
        other=deepcopy(master.nodes["plate"]);other.node_id="phase_"+suffix
        other.inputs["previous"]=(clips[-1].node_id,"out")
        master.nodes[other.node_id]=other;clips.append(other)
    master.nodes["sequence"].inputs["clips"]=(clips[-1].node_id,"out")
    for index,(a,b,clip) in enumerate(zip(changes,changes[1:],clips)):
        s=deepcopy(src);s["duration_ticks"]=b-a
        m=s["materials"][0];m.update(id="mat_1839",base_color=[1,1,1,1],specular=0,emission=[0,0,0])
        for obj in s["objects"]:
            obj["material"]=m["id"]
            obj["tracks"]=[trim(tr,a,b) for tr in obj["tracks"]]
            for tr in obj["tracks"]:obj["transform"][tr["channel"].split(".")[1]]=tr["keys"][0]["value"]
        shot=s["cameras"][0]["shots"][0];shot["end_tick"]=b-a
        for key in ("position","target"):
            tr=shot[key+"_track"]=trim(shot[key+"_track"],a,b);shot[key]=tr["keys"][0]["value"]
        s["lights"]=[dict(id=r["id"],type="point",position=r["position"],intensity=r["intensity"],
                          range=r["range"],color=[c/255 for c in color(r,strobo,pulse,origin+a)]) for r in retained]
        settings["source_point_lights"]=dict(version=1,viewport=[0,1,b-a],scene_scale=1,
                        ambient=[0,0,0],receivers={m["id"]:[r["id"] for r in retained]},movement={})
        for k,v in (("scene",s),("production",settings)):holder.params[k]=[json.dumps(v,separators=(",",":"))]
        name=f"gen12-light-{index}.nwgraph"
        (directory/name).write_text(compiler.emit_semantic_graph_text(doc),encoding="utf-8")
        clip.params.update(production=[name],label=[f"source lamp phase {index}"],duration=[str(b-a)])
    clock="terminal-clock.song.json";song=json.loads((HERE/"terminal"/clock).read_bytes());song["duration_ticks"]=duration
    (directory/clock).write_text(json.dumps(song),encoding="utf-8")
    master.nodes["score"].params["sha256"]=[hashlib.sha256(nw13_audio.compile_to_nwas(song)).hexdigest()]
    (directory/"lights.nwgraph").write_text(compiler.emit_semantic_graph_text(master),encoding="utf-8")
    print("cuts",changes,"lamps",[r["id"] for r in retained])
def check_late_motion(raw, directory, beat):
    """Distinguish source motion from a prior beat with identical clip layout."""
    from gen12_emitter import poses, value
    import nw20_composition as composition
    import nw20_whole_film as whole
    inputs=load(raw)
    doc=compiler.load_graph(directory/"lights.nwgraph")
    film=composition.read(doc)
    cuts=STUDIES[beat][0]
    for clip, start, end in zip(film.clips,cuts[:-1],cuts[1:],strict=True):
        require((clip.start,clip.end,clip.local_start)==(start,end,0),"shifted light phase")
        child,errors=compiler.parse_graph_text(clip.graph)
        require(child is not None and not errors,"invalid linked Arrow peer")
        root,=compiler._reachable_shader_roots(child)
        scene=json.loads(root.params["scene"][0])
        require(len(scene["objects"])==178 and len(scene["lights"])==6,"wrong Arrow roster")
        if beat == 522 and start == 0:
            # A deliberately visible formerly omitted sphere must be refused.
            # Moving the lamp is a negative test in RAM, not an authored edit.
            rows,_,_=light_inputs(raw)
            shot=scene["cameras"][0]["shots"][0]
            moved=[dict(r,position=shot["target"]) if r["id"]=="point_1795_0" else r for r in rows]
            try:
                sampled_lamps(shot,moved,1)
            except ValueError as exc:
                require("cannot exclude point_1795_0 at local tick 0" in str(exc),"wrong negative control")
            else:
                raise ValueError("accepted a visible omitted lamp")
        for t in (start,(start+end-1)//2,end-1):
            worst=0.
            for i,(obj,(pos,rot),(previous,_)) in enumerate(zip(
                    scene["objects"],poses(inputs,sample(beat)+t),
                    poses(inputs,sample(beat-1)+t),strict=True)):
                xyz,angles=(value(track,t-start) for track in obj["tracks"])
                require(obj["id"]==f"arrow_{i:03}" and math.dist(xyz,pos)<.00029
                        and abs((angles[1]-rot[1]+180)%360-180)<.13,"source motion mismatch")
                worst=max(worst,math.dist(xyz,previous))
            require(worst>.39,"prior beat control no longer discriminates")
    if beat in NEXT_BEATS and cuts[-1]-cuts[-2]==1:
        rows,strobo,pulse=light_inputs(raw)
        def pair(t):
            return tuple(v for r in (rows[0],rows[6])
                         for v in color(r,strobo,pulse,sample(beat)-sample(512)+t))
        require(pair(cuts[-1]-2)==HIGH_STROBE and pair(cuts[-1]-1)==LOW_STROBE,
                "extending the preceding bright clip by one tick must lose the source tail")
    for extent in ((1920,1080),(2560,1440),(3840,2160)):
        parts=whole.lower_program(doc,film,whole.overlay_atlas(film,extent),extent)
        require(len(parts[5])==1+3*len(film.clips),"wrong Arrow shader role count")


def check(directory,beat=512):
    import nw13_film as film
    import subprocess
    import sys
    require(beat in STUDIES,"only one admitted beat of cut 1815")
    cuts,_,colors,digest=STUDIES[beat]
    boundary=[]
    for i,expected in enumerate(colors):
        d=compiler.load_graph(directory/f"gen12-light-{i}.nwgraph");root,=compiler._reachable_shader_roots(d)
        o=film.FrameOracle(d,root)
        actual=tuple(round(255*c) for n in ("point_1795_2","point_1797_2") for c in o.scene.lights[n].color)
        require(actual==expected and o.scene.duration_ticks==cuts[i+1]-cuts[i],"wrong source colors or cut")
        def ray(x,y,gains,t=0):
            rgba,depth=o.renderer.render_region(t,(x,y,x+1,y+1),light_gain=gains)
            return rgba[:3],depth[0]
        muted=lambda n:{k:0 for k in o.scene.lights if f"_{n}_" in k}
        if beat==512 and i==1:
            warm,d1=ray(161,581,{});off,d2=ray(161,581,muted(1795))
            require(d1==d2 and .87<d1<.89 and warm[0]-off[0]>.28 and warm[0]>warm[2],"warm collector")
            cool,d1=ray(490,462,{});off,d2=ray(490,462,muted(1797))
            require(d1==d2 and 2.4<d1<2.42 and cool[2]>.49 and off==[0,0,0],"cool collector")
        if beat==513 and i>=1:
            t=o.scene.duration_ticks-1
            rgb,depth=ray(480,420,{},t);off,mute_depth=ray(480,420,muted(1797),t)
            require(depth==mute_depth and 2.33<depth<2.34 and off==[0,0,0],"terminal cool collector")
            boundary.append((rgb[2],depth))
        if beat==514 and i>=1:
            t=o.scene.duration_ticks-1
            rgb,d=ray(400,460,{},t)
            warm,d1=ray(400,460,muted(1797),t)
            cool,d2=ray(400,460,muted(1795),t)
            require(d==d1==d2 and 1.355<d<1.357 and warm[0]>.15 and cool[2]>.14,"wrong 514 pose or light ownership")
            boundary.append((rgb[0],d))
    if beat==514:
        (r0,d0),(r1,d1)=boundary
        require(.016<r0-r1<.018 and abs(d0-d1)<.0001,"514 terminal spectral switch lost")
    if beat==513:
        (b0,d0),(b1,d1)=boundary
        require(.022<b0-b1<.026 and abs(d0-d1)<.0001,"missing final low-strobe tick before nominal beat 514")
    result=json.loads(subprocess.check_output([sys.executable,"-B",str(HERE.parents[5]/"tools/nodewerkc.py"),
                                              "validate",str(directory/"lights.nwgraph")],text=True))
    require(result["valid"] and result["composition"]==dict(clips=len(colors),presentation_end=cuts[-1],
                                                            score_end=cuts[-1],titles=0)
            and result["semantic_digest"]=="sha256:v1:"+digest,"stock composition did not preserve the source phases")
    print("Exact source colours, cuts and stock composition pass.")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("project",type=Path);cli.add_argument("new_directory",type=Path)
    cli.add_argument("--beat",type=int,choices=STUDY_BEATS,default=512,help="select one original beat (default: 512)")
    cli.add_argument("--check",action="store_true",help="verify the two editable films and their stock composition")
    a=cli.parse_args();produce(a.project.read_bytes(),a.new_directory,a.beat)
    if a.check:
        check(a.new_directory,a.beat)
        if a.beat in (518,519,520) or a.beat in NEXT_BEATS:
            check_late_motion(a.project.read_bytes(),a.new_directory,a.beat)
