"""Rebuild Gen10's direct viewer and explicit light inputs, without running the feedback scene."""
import argparse
from bisect import bisect_right
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import source_pose as pose
from source_inputs import PIN, floats, parameters, require, rgba
import nw13_scene as common

WINDOW = (352,64)
START = 7346087
DURATION = 8681740 - START
SPANS = ((256168,256360,"campos10a",3),(256040,256168,"camrot10a",2))
ASSET = HERE / "direct-rig.json"
ANGLE_LIMIT = math.radians(.014)  # less than a quarter pixel at the FHD optical center (960 px focal length)


def direct(project):
    raw=project.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==PIN and struct.unpack_from("<3I",raw,238476)==
            (1175,352<<16,416<<16), "expected original generation10 window")
    _,_,view=parameters(raw,139948,0xf0)
    require(view[:3]==(3,3,0xff000000) and view[11:13]==(0,0) and floats(view[13:15])==[1,1],
            "wrong direct viewport or projection")
    # At this exact v13 record, the two LOADVAR(0)/SPLINE paths store XYZ at position 6 and rotation 3.
    at=139948+52+4+4*len(view)
    require(struct.unpack_from("<I",raw,139948+40)[0]==6, "wrong animation count")
    for x,y,cmd,index,kind,value in [(1,1,2,0,0,None),(7,1,2,0,0,None),
            (1,2,25,0,4,b"camrot10a"),(7,2,25,0,4,b"campos10a"),
            (7,3,0x97,6,5,None),(1,3,0x97,3,5,None)]:
        row=struct.unpack_from("<8I",raw,at); at+=32
        require(row[:6]==(x,y,3,cmd,index,kind), "source spline/store routing changed")
        if value:
            n,=struct.unpack_from("<I",raw,at)
            require(n==len(value) and raw[at+4:at+4+n]==value, "wrong named camera curve")
            at+=4+((n+3)&~3)
    controls=pose.load(raw,SPANS,source_limit=512)
    eye,aim=pose.tracks(controls,{0,DURATION},START,DURATION,lambda _:0,
                        window=WINDOW,angle_limit=ANGLE_LIMIT)
    far,near=floats(view[9:11])
    # Original 16:9 player setting: 1920x960 inside 1920x1080, vertical zoom 2.
    fov=math.degrees(2*math.atan(1080/(2*960)))
    shot=dict(id="direct_1156",start_tick=0,end_tick=DURATION,position=eye["keys"][0]["value"],
              target=aim["keys"][0]["value"],up=[0,1,0],
              projection=dict(aspect=16/9,fov_degrees=fov,near=near/16,far=far/16),
              position_track=eye,target_track=aim)
    lights=[]
    def emit(source, offset, points):
        _,_,l=parameters(raw,offset,0xc4)
        require(l[:3]==(0,0,0) and l[6:8]==(0,0), "expected an explicit unshadowed source point")
        color=[c/255 for c in rgba(l[8])[:3]]
        gain,reach=floats(l[9:11])
        p=floats(l[3:6])
        for i, transform in enumerate(points):
            x,y,z=transform(*p)
            lights.append(dict(id=f"point_{source}_{i}",type="point",position=[-x/16,y/16,z/16],
                               color=color,intensity=gain,range=reach/16))
    def translations(offset):
        _,_,r=parameters(raw,offset,0xc2)
        srt=floats(r[:9])
        require(srt[:6]==[1,1,1,0,0,0],"not a pure source repetition")
        dx,dy,dz=srt[6:]
        return [lambda x,y,z,k=k:(x+k*dx,y+k*dy,z+k*dz) for k in range(r[9])]
    simple=[lambda x,y,z:(x,y,z)]
    # ExecSceneInputs on Add1154 visits these light-owning inputs in this order.
    emit(1150,139376,simple)
    emit(1148,139200,simple)
    emit(1135,138036,translations(139476))
    emit(1134,137936,translations(138932))
    emit(1153,139664,simple)
    frame=floats(parameters(raw,139028,0xc3)[2])
    require(frame==[1,1,1,0,0,-.25,-160,5,0],"wrong canal frame")
    emit(1365,162604,[lambda x,y,z:(y-160,5-x,z)])
    return dict(cameras=[dict(id="direct_gen10",shots=[shot])],lights=lights),controls


def check(rig,controls):
    shot=rig["cameras"][0]["shots"][0]; l=rig["lights"]
    position=common._parse_track("transform.position",shot["position_track"],DURATION)
    target=common._parse_track("transform.position",shot["target_track"],DURATION)
    require(len(position.keys)==len(target.keys) and {k.tick for k in position.keys} >=
            pose.landmarks(controls,START,DURATION,WINDOW),"missing source knot or interior extremum")
    require(len(l)==len({v["id"] for v in l})==11 and [sum(v["id"].startswith("point_"+str(i)+"_") for v in l)
            for i in (1134,1135,1148,1150,1153,1365)]==[3,4,1,1,1,1],
            "source multiply instances lost")
    projection=shot["projection"]
    camera=common.CameraShot(shot["id"],0,DURATION,tuple(shot["position"]),tuple(shot["target"]),(0.,1.,0.),
            projection["fov_degrees"],projection["near"],projection["far"],projection["aspect"],position,target)
    for t in (0,1,DURATION//4,DURATION//2,3*DURATION//4,DURATION-1,DURATION):
        view=common._pose_state(camera,t,1,False)
        p,d=pose.exact(controls,pose.phase(t,START,WINDOW))
        require(math.dist(view.position,p)<pose.POSITION_LIMIT and pose.angle(view.forward,d)<ANGLE_LIMIT,
                "stock track/pose mismatch")
    return len(position.keys)


def wall_witness(rig,controls):
    """One direct-frame sphere/frustum + receiver-distance control, not a renderer."""
    t=DURATION//2
    eye,d=pose.exact(controls,pose.phase(t,START,WINDOW))
    e=(-eye[0]*16,eye[1]*16,eye[2]*16); f=(-d[0],d[1],d[2])
    h=math.hypot(f[0],f[2]); right=(f[2]/h,0,-f[0]/h)
    up=(f[1]*right[2],f[2]*right[0]-f[0]*right[2],-f[1]*right[0])
    def view(p):
        return [sum((a-b)*v for a,b,v in zip(p,e,axis,strict=True)) for axis in (right,up,f)]
    # The source player uses q=1; the far plane degenerates. Shift terms are
    # translations in clip XY, not arbitrary offsets to every projected pixel.
    def margins(p,radius,sx,sy):
        x,y,z=view(p); x-=sx; y=2*y+sy
        return [radius+v for v in ((z+x)/math.sqrt(2),(z-x)/math.sqrt(2),
                        (z+y)/math.sqrt(5),(z-y)/math.sqrt(5),z-.125)]
    wall=(-148.,0.,0.)  # center of the original 1349 box's upper face in world space
    # The system viewport used while submitting lights can precede the direct
    # target switch. The plane equations are affine in 1/width and 1/height;
    # all four corners cover every positive viewport size, including 512².
    shifts=((0,0),(0,1),(1,0),(1,1))
    require(all(min(margins(wall,0,*shift))>0 for shift in shifts),"wall outside direct frustum")
    admitted=[]; touches=[]
    for l in rig["lights"]:
        a,b,c=l["position"]; p=(-16*a,16*b,16*c); radius=16*l["range"]
        extrema=tuple(margins(p,radius,*s) for s in shifts)
        if all(min(v)>0 for v in extrema):
            admitted.append(l["id"])
        else:
            require(any(max(plane)<0 for plane in zip(*extrema,strict=True)),
                    "light classification depends on inherited viewport")
        if math.dist(p,wall)<=radius: touches.append(l["id"])
    require(admitted==["point_1148_0","point_1134_0","point_1134_1","point_1134_2",
            "point_1153_0","point_1365_0"] and touches==["point_1365_0"],
            "unexpected source frustum or receiver-light relation")


def check_all(rig, controls):
    """Independent nonuniform Hermite basis vs binary32-staged stock input keys."""
    def hermite(c):
        rows=c.keys; times=tuple(p for p,_ in rows)
        def at(p):
            if p<=times[0]: return rows[0][1]
            if p>=times[-1]: return rows[-1][1]
            i=bisect_right(times,p)-1
            a,x=rows[i]; b,y=rows[i+1]; u=(p-a)/(b-a)
            before,after=rows[max(0,i-1)],rows[min(i+2,len(rows)-1)]
            m=(b-a)*(y-before[1])/(b-before[0]); n=(b-a)*(after[1]-x)/(after[0]-a)
            return (2*u**3-3*u*u+1)*x+(u**3-2*u*u+u)*m+(-2*u**3+3*u*u)*y+(u**3-u*u)*n
        return at
    axes=[hermite(c) for c in controls[:5]]
    f32=struct.Struct("<f")
    def f(x): return f32.unpack(f32.pack(x))[0]
    def sample(rows):
        for a,b in zip(rows,rows[1:]):
            n=b["tick"]-a["tick"]; v=tuple(map(f,a["value"]))
            dv=tuple(f(f(y)-x) for x,y in zip(v,b["value"],strict=True))
            for k in range(n):
                u=f(k/n)
                yield tuple(f(x+f(u*dy)) for x,dy in zip(v,dv,strict=True))
        yield tuple(map(f,rows[-1]["value"]))
    shot=rig["cameras"][0]["shots"][0]
    eye_error=angle_error=0.; count=0
    for t,(eye,aim) in enumerate(zip(sample(shot["position_track"]["keys"]),
                                     sample(shot["target_track"]["keys"]),strict=True)):
        p=pose.phase(t,START,WINDOW)
        x,y,z,a,b=(axis(p) for axis in axes); a*=math.tau; b*=math.tau
        direction=(-math.cos(a)*math.sin(b),-math.sin(a),math.cos(a)*math.cos(b))
        eye_error=max(eye_error,math.dist(eye,(-x/16,y/16,z/16)))
        angle_error=max(angle_error,pose.angle(direction,tuple(b-a for a,b in zip(eye,aim,strict=True))))
        count+=1
    require(count==DURATION+1 and eye_error<pose.POSITION_LIMIT and angle_error<ANGLE_LIMIT,
            "direct stock keys exceeded their geometric limits")
    return count,eye_error,math.degrees(angle_error)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project",type=Path)
    parser.add_argument("--write",type=Path,help="write an independent rebuilt copy to a new file")
    parser.add_argument("--check-all",action="store_true",help="compare every integer tick to the original cubic basis")
    args=parser.parse_args()
    rig,controls=direct(args.project)
    count=check(rig,controls)
    wall_witness(rig,controls)
    if args.check_all:
        print("ticks / maximum eye error / maximum angle in degrees:",check_all(rig,controls))
    if args.write:
        with args.write.open("x", encoding="utf-8",newline="\n") as out:
            out.write(json.dumps(rig,indent=2)+"\n")
    else:
        require(json.loads(ASSET.read_text(encoding="utf-8"))==rig,"source/checked-in inputs differ")
        print(f"OK: {count} direct viewer knots, 11 explicit source lamp instances, no feedback execution.")


if __name__=="__main__":
    main()
