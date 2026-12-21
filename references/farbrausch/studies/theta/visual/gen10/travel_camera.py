"""Re-author the direct Gen10b tunnel camera as an editable stock shot."""

import argparse
from bisect import bisect_right
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[5]
sys.path.insert(0,str(HERE.parent))
import source_pose as pose
from source_camera import f32
from source_inputs import PIN, floats, parameters, require
import nw03_compiler as compiler
from nw06_retained_scalar_curve import evaluate
import nw13_film as film
import nw13_scene as common

WINDOW=(416,32)
START=8681740
DURATION=9349566-START
SPANS=((256536,256760,"campos10r",3),(256360,256536,"camrot10r",2))
ASSET=HERE/"travel-camera.json"
# Less than 1/2048 of the two-unit wrapped jump; one quarter FHD center
# pixel of angular error at the nominal 960px horizontal focal length.
POS_LIMIT=1/1024
ANGLE_LIMIT=math.radians(.014)
RECORDS=(
    (242880,242996,"865e0c89bd4ae55d8720347d859ccee25273338d4900e822a88af619d497de07"), # event 40
    (143744,144464,"df92d795be28883f9f5a51cd015e578a422939c09a9947aeddb263b9e222ce02"), # direct 1186
    (144464,145184,"f1d3e90894fc9fb4422095f5c43264308026c37600a2c5a9b7af47d7cb6d77ca"), # distinct writer 1187
    (145860,146272,"1b0a02e3df8b3ed379b127292cfc6f954d43ed21930694cb2e345062bef73b73"), # direct wrapper 1192
    (146812,146868,"f82d8ff048e2c1c73788fdb85fac31f2781485cfda82743b8918745abf537fad"), # Select 1196
)
PARAM=struct.Struct("<8I")


def left_controls(raw):
    require(hashlib.sha256(raw).hexdigest()==PIN and struct.unpack_from("<5I",raw,242880)==
            (1176,416<<16,448<<16,0,0x3f800000),"expected final 1.01's original Gen10b event")
    for start,end,pin in RECORDS:
        require(hashlib.sha256(raw[start:end]).hexdigest()==pin,"changed source ownership or animation program")
    _,_,view=parameters(raw,143744,0xf0)
    require(view[:3]==(3,3,0xff000000) and view[11:13]==(0,0) and floats(view[13:15])==[1,1],
            "unexpected direct viewport")
    require(struct.unpack_from("<I",raw,143744+40)==(16,),"unexpected animation box count")
    at=143744+52+4+4*len(view)
    expected=(
        (1,1,3,2,0,0,0,()),(5,1,3,2,0,0,0,()),
        (1,2,3,25,0,4,0,b"camrot10r"),(5,2,3,25,0,4,0,b"campos10r"),
        (5,3,3,24,0,3,1,(0x43020000,)),(8,3,3,24,0,3,0,(0x42000000,)),
        (1,3,3,0x97,3,5,0,()),(5,4,6,14,0,0,0,()),
        (5,5,3,22,0,1,0,(0x40800000,0,0,0)),(12,5,3,2,0,0,0,()),
        (5,6,3,21,0,0,0,()),(12,6,3,25,0,4,0,b"campos10r"),
        (5,7,3,24,0,3,0,(0xc2000000,)),(12,7,3,0x96,6,5,0,()),
        (5,8,3,24,0,3,1,(0xc3020000,)),(5,9,3,0x91,6,5,0,()),
    )
    for *row,value in expected:
        header=PARAM.unpack_from(raw,at); at+=PARAM.size
        require(header==(*row,0),"unexpected curve operation, wiring or register store")
        if isinstance(value,bytes):
            n,=struct.unpack_from("<I",raw,at)
            require(n==len(value) and raw[at+4:at+4+n]==value,"unexpected source curve name")
            at+=4+((n+3)&~3)
        else:
            require(struct.unpack_from(f"<{len(value)}I",raw,at)==value,"unexpected source operand")
            at+=4*len(value)
    require(at==144464,"unexpected size for direct viewport record")
    controls=pose.load(raw,SPANS,source_limit=512)
    require(tuple(len(c.keys) for c in controls)==(4,9,8,7,6,2),"unexpected original curve layout")
    far,near=floats(view[9:11])
    return controls,near,far


def phase(tick):
    return pose.phase(tick,START,WINDOW)


def wrapped(lane):
    # Source stack: add 130, divide 32, multiply the X lane by 4, Ramp,
    # multiply by -32 and add -130. YZ use a second unwrapped lookup.
    scaled=f32(f32(f32(lane+130)/32)*4)
    cell=math.floor(scaled)
    source_x=f32(f32(-32*f32(scaled-cell))-130)
    return cell,-source_x/16


def build(controls,near,far):
    @lru_cache(maxsize=2048)
    def x_at(t):
        return wrapped(evaluate(controls[0],phase(t)))

    @lru_cache(None)
    def state(t):
        p,d=pose.exact(controls,phase(t))
        return (x_at(t)[1],p[1],p[2]),d

    times={0,DURATION}|pose.landmarks(controls,START,DURATION,WINDOW)
    # Roots are discovered by the authoritative source clock, not from
    # a video or rounded beat grid; preserve both adjacent integer samples.
    previous=x_at(0)[0]
    jumps=[]
    for t in range(1,DURATION+1):
        cell=x_at(t)[0]
        if cell!=previous:
            require(cell==previous+1,"unexpected skipped or reversing cell")
            jumps.append(t)
            times.update((t-1,t))
        previous=cell
    require(len(jumps)==56 and 225042 in jumps,"unexpected source wrap count or reference boundary")

    def refine(a,b):
        if b-a<2:
            return
        x,dx=state(a); y,dy=state(b)
        for t in {a+(b-a)*i//4 for i in (1,2,3)}-{a,b}:
            p,d=state(t); u=(t-a)/(b-a)
            if (math.dist(p,pose.mix(x,y,u))>POS_LIMIT*.78 or
                    pose.angle(d,pose.mix(dx,dy,u))>ANGLE_LIMIT*.78):
                m=(a+b)//2
                times.add(m)
                refine(a,m)
                refine(m,b)
                return
    original=sorted(times)
    for a,b in zip(original,original[1:]):
        refine(a,b)

    eye,aim=[],[]
    for t in sorted(times):
        p,d=state(t)
        for rows,v in ((eye,p),(aim,tuple(x+y for x,y in zip(p,d,strict=True)))):
            rows.append(dict(tick=t,value=[round(n,9) for n in v],interpolation="linear"))
    # Use the finite stock projection only to express the authored slopes.
    # The original rendered a different (infinite) depth mapping.
    fov=math.degrees(2*math.atan(1080/(2*960)))
    return dict(cameras=[dict(id="direct_gen10b",shots=[dict(
        id="direct_1186",start_tick=0,end_tick=DURATION,position=eye[0]["value"],target=aim[0]["value"],
        up=[0,1,0],projection=dict(aspect=16/9,fov_degrees=fov,near=near/16,far=far/16),
        position_track=dict(keys=eye),target_track=dict(keys=aim))])]),jumps


def literal_spline(c):
    # Independent evaluation in the original KSplineChannel's expression
    # order, retaining the binary32 terms in the C++ arithmetic.
    rows=c.keys
    x_axis=tuple(k for k,_ in rows)
    def at(t):
        if t<=x_axis[0]:
            return rows[0][1]
        if t>=x_axis[-1]:
            return rows[-1][1]
        k=bisect_right(x_axis,t)-1
        a,x=rows[k]; b,y=rows[k+1]
        dif,span=f32(y-x),f32(b-a)
        u=f32(f32(t-a)/span)
        p0,d0=rows[k-1] if k else (None,None)
        p1,d1=rows[k+2] if k+2<len(rows) else (None,None)
        m=dif if p0 is None else f32(f32(span*f32(y-d0))/f32(b-p0))
        n=dif if p1 is None else f32(f32(span*f32(d1-x))/f32(p1-a))
        cube=f32(f32(m+n)-f32(2*dif))
        h=f32(f32(f32(f32(cube*u)+f32(3*dif))-f32(2*m))-n)
        return f32(f32(f32(f32(h*u)+m)*u)+x)
    return at


def verify_stock(asset,controls,jumps):
    shot=asset["cameras"][0]["shots"][0]
    trial=REPO/"samples/theta/generation5.nwgraph"  # same duration, admission fixture only
    original=trial.read_bytes()
    doc=compiler.load_graph(trial)
    scene=json.loads(doc.nodes["film"].params["scene"][0])
    require(scene["duration_ticks"]==DURATION and len(scene["cameras"])==1,"wrong stock camera shell")
    target_camera=scene["cameras"][0]["id"]
    source_camera=asset["cameras"][0]
    scene["cameras"]=[dict(source_camera,id=target_camera)]
    # Only the camera bank is being exercised; the lattice is not tunnel
    # geometry, so don't render this temporary shell or treat it as a demo.
    doc.nodes["film"].params["scene"]=[json.dumps(scene,separators=(",",":"))]
    with tempfile.TemporaryDirectory() as tmp:
        graph=Path(tmp)/"source-camera-admission.nwgraph"
        graph.write_text(compiler.emit_semantic_graph_text(doc),encoding="utf-8")
        status=subprocess.run([sys.executable,"-B",str(REPO/"tools/nodewerkc.py"),"validate",str(graph)],
                              capture_output=True,text=True,check=True)
        status=json.loads(status.stdout)
        require(status["valid"] and not status["diagnostics"],"stock compiler did not admit direct shot")
        checked=compiler.load_graph(graph)
        root,=compiler._reachable_shader_roots(checked)
        admitted=film.FrameOracle(checked,root).scene
    require(trial.read_bytes()==original and admitted.duration_ticks==DURATION,"stock fixture changed")
    camera,=admitted.shots
    eye,target=camera.position_track,camera.target_track
    ticks={k.tick for k in eye.keys}
    require(camera.id==shot["id"] and ticks=={k.tick for k in target.keys}
            and all({t-1,t}<=ticks for t in jumps),"stock tracks lost adjacent wraps")
    for t in (0,1,*(v for t in jumps for v in (t-1,t)),DURATION-1,DURATION):
        view=common.camera_state(admitted,t)
        require(view.position==eye.value_at(t) and view.shot_id==shot["id"],"stock pose did not consume eye")
    return camera,status["semantic_digest"]


def verify_samples(camera,controls,jumps):
    axes=tuple(literal_spline(c) for c in controls[:5])
    known=set(jumps)
    last=None
    worst_pos=worst_angle=0.
    eye,target=camera.position_track,camera.target_track
    for t in range(DURATION+1):
        p=phase(t)
        x,y,z,pitch,yaw=(a(p) for a in axes)
        # Independent cell arithmetic: power-of-two division by 8 and
        # subtract the cell's integer part before applying the source scale.
        q=f32(f32(x+130)/8)
        cell,remainder=divmod(q,1.)
        require(t==0 or (cell!=last)==(t in known),"source/stock cell disagreement or missed wrap")
        last=cell
        expected=(f32(130+32*remainder)/16,y/16,z/16)
        a,b=pitch*math.tau,yaw*math.tau
        direction=(-math.cos(a)*math.sin(b),-math.sin(a),math.cos(a)*math.cos(b))
        position=eye.value_at(t)
        aim=target.value_at(t)
        worst_pos=max(worst_pos,math.dist(position,expected))
        worst_angle=max(worst_angle,pose.angle(direction,tuple(b-a for a,b in zip(position,aim,strict=True))))
    require(worst_pos<POS_LIMIT and worst_angle<ANGLE_LIMIT,"stock shot exceeded source geometric bounds")
    return DURATION+1,worst_pos,math.degrees(worst_angle)


def serialize(asset):
    # Keep one JSON row per key for editable review without kilobytes of
    # repeated float indentation; all numbers retain their original precision.
    shot=asset["cameras"][0]["shots"][0]
    plain={k:v for k,v in shot.items() if not k.endswith("_track")}
    breaks=[]
    for track in ("position_track","target_track"):
        rows=",\n".join("      "+json.dumps(row,separators=(",",":")) for row in shot[track]["keys"])
        breaks.append(f',\n    "{track}": {{"keys": [\n{rows}\n    ]}}')
    base=",\n".join(f"    {json.dumps(key)}: {json.dumps(value,separators=(',',':'))}" for key,value in plain.items())
    return '{"cameras":[{"id":"direct_gen10b","shots":[{\n'+base+"".join(breaks)+'\n}]}]}\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path)
    parser.add_argument("--write",type=Path,help="write an independent rebuilt camera asset")
    parser.add_argument("--check-all",action="store_true",help="compare all ticks with the independent source evaluator")
    args=parser.parse_args()
    controls,near,far=left_controls(args.project.read_bytes())
    asset,jumps=build(controls,near,far)
    camera,admission=verify_stock(asset,controls,jumps)
    if args.check_all:
        print("samples, maximum position in world units, maximum angle in degrees:",verify_samples(camera,controls,jumps))
    if args.write:
        with args.write.open("x",encoding="utf-8",newline="\n") as out:
            out.write(serialize(asset))
    else:
        require(json.loads(ASSET.read_bytes())==asset,"the checked-in camera differs from the original motion")
    print("position/aim keys, integer jumps, stock validation:",len(camera.position_track.keys),len(jumps),admission)


if __name__=="__main__":
    main()
