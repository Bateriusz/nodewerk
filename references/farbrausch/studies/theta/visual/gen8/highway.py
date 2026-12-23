"""Recover the Generation 8 eye and the connected white end-of-road mesh for the working master."""
from functools import lru_cache
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent),str(HERE.parent/'late')]
import matte_peers
from floor_torus import floats,parameters
from source_camera import PIN,f32,linear
import source_pose
import nw06_retained_scalar_curve as curve
START=(224*480000+22)//23
D=(288*480000+22)//23-START
PRIOR="599b0702a9b5c47b358f899cd5f33b0d43b21d6ceedfb519c3c798fb82accb6f"
NAME="source_highway_white_113692"
def need(ok,msg):
    if not ok:raise ValueError("Theta Gen8: "+msg)
def load_source(raw):
    need(sha256(raw).hexdigest()==PIN,"wrong original")
    matte_peers.check_lens(raw,'highway_lattice.nwgraph')
    need(struct.unpack_from('<6I',raw,239584)==(926,224<<16,288<<16,0,0x3f800000,0),"wrong selected gate")
    path=((113692,0x81),(114924,0x96),(115960,0xc1),(116096,0xf0),(116696,0xea),(116752,6))
    for (a,oa),(b,ob) in zip(path,path[1:]):
        x=struct.unpack_from('<13I',raw,a);y=struct.unpack_from('<13I',raw,b)
        need(x[0]==oa and y[0]==ob and x[5]==y[5] and x[3]+1==y[3] and max(x[2],y[2])<min(x[2]+x[4],y[2]+y[4]),'disconnected original')
    box=parameters(raw,113692,0x81)[2];name,inputs,mat=parameters(raw,18304,0xd0)
    need(parameters(raw,116752,6)[0]=='generation8' and box[:4]==(1,1,1,11) and parameters(raw,114924,0x96)[1:]==([name],(0,0))
         and name=='mat.White' and inputs==['']*7 and struct.unpack_from('<I',raw,18304+40)[0]==0
         and mat[:3]==(0x300,0,0) and mat[8:21]==(0,0x10,*[0]*11) and mat[28]==0xffffffff and mat[48:50]==(1,0),'different white opaque untextured mesh')
    p=116096+56+72;ops=[]
    for _ in range(13):
        x,y,w,c,arg,k,a,res=struct.unpack_from('<8I',raw,p);p+=32;need(a==res==0,'other connected literal operation');v=None
        if k in (1,3):
            n={1:4,3:1}[k];v=struct.unpack_from('<%df'%n,raw,p);p+=4*n
        elif k==4:
            n,=struct.unpack_from('<I',raw,p);p+=4;v=raw[p:p+n].decode('ascii');p+=(n+3)&~3
        else:need(k in (0,5),'unknown instruction')
        ops.append((x,y,w,c,arg,v))
    need(p==116696 and ops==[(7,1,3,2,0,None),(7,2,3,25,0,'campos8b'),(17,2,3,2,15,None),(7,3,3,0x97,6,None),
       (17,3,3,24,0,(2.,)),(17,4,3,21,0,None),(17,5,3,25,0,'rumble'),(17,6,3,7,0,None),(13,6,3,2,0,None),
       (17,7,3,22,0,(f32(.003),0,0,0)),(13,7,3,25,0,'camrot8b'),(13,8,7,11,0,None),(13,9,3,0x97,3,None)],'wrong selected camera program')
    axes=source_pose.load(raw,((254300,254656,'campos8b',3),(254128,254300,'camrot8b',2)),source_limit=1024)
    h=struct.unpack_from('<5I',raw,253944);need(h==(0,1,1,0,6) and raw[253964:253970]==b'rumble' and struct.unpack_from('<2I',raw,253972)==(17,0),'wrong rumble curve')
    pulse=list(struct.iter_unpack('<ff',raw[253980:254116]))
    return dict(posrot=[v.keys for v in axes],rumble=pulse,gain=ops[9][-1][0],cube=floats(box[4:]))
def tracks(s):
    cs=[curve.read([list(k) for k in row],-1024,1024,'source cam') for row in s['posrot']]
    @lru_cache(None)
    def pose(t):
        ph=source_pose.phase(t,START,(224,64));xyz=[curve.evaluate(k,ph) for k in cs]
        q=(START+t)*5888//1875;pul=linear(s['rumble'],(f32(q/65536)*2)%1)
        p=f32(xyz[3]+f32(s['gain']*pul))*math.tau;y=xyz[4]*math.tau
        return (-xyz[0]/16,xyz[1]/16,xyz[2]/16),(-math.cos(p)*math.sin(y),-math.sin(p),math.cos(p)*math.cos(y))
    ts=source_pose.landmarks(cs,START,D,(224,64))|{0,D}
    def refine(a,b,bank,eye):
        if b-a<3:return
        x,dx=pose(a);y,dy=pose(b)
        for t in (a+(b-a)//4,(a+b)//2,a+3*(b-a)//4):
            u=(t-a)/(b-a);z,dz=pose(t)
            bad=math.dist(source_pose.mix(x,y,u),z)>.00002 if eye else source_pose.angle(source_pose.mix(dx,dy,u),dz)>math.radians(.006)
            if bad:
                m=(a+b)//2;bank.add(m);refine(a,m,bank,eye);refine(m,b,bank,eye);break
    for a,b in zip(sorted(ts),sorted(ts)[1:]):refine(a,b,ts,True)
    targets=set(ts)
    for i in range(128):
        for ph,_ in s['rumble']:
            q=(224<<16)+math.ceil((i+ph)*32768);t=(q*1875+5887)//5888-START
            # Register 15 is binary32, so above beat 256 it can round a
            # 16:16 counter to the *next* half-beat. Bracket the real
            # discontinuity rather than interpolating through that earlier tick.
            wanted=448+i+ph
            outer=lambda k:f32(((START+k)*5888//1875)/65536)*2
            while outer(t)<wanted:t+=1
            while outer(t-1)>=wanted:t-=1
            targets.update(k for k in ((t-1,t) if ph in (0.,1.) else (t,)) if 0<=k<=D)
    for a,b in zip(sorted(targets),sorted(targets)[1:]):refine(a,b,targets,False)
    eye=[];tar=[]
    for t in sorted(targets):
        v,d=pose(t)
        if t in ts:eye.append(dict(tick=t,value=[round(n,9) for n in v],interpolation='linear'))
        tar.append(dict(tick=t,value=[round(a+b,9) for a,b in zip(v,d,strict=True)],interpolation='linear'))
    return dict(position=eye[0]['value'],target=tar[0]['value'],up=[0,1,0],position_track=dict(keys=eye),target_track=dict(keys=tar))
def apply(old,s,*,marker=True):
    need(sha256(old.encode()).hexdigest()==PRIOR,'unexpected receiver')
    prefix='  param scene ';line,=[x for x in old.splitlines() if x.startswith(prefix)]
    scene=json.loads(json.loads(line[len(prefix):]));shot,=scene['cameras'][0]['shots'];need(shot['end_tick']==D and not scene['cuts'],'wrong clock')
    shot.update(tracks(s));dims,rot,pos=s['cube'][:3],s['cube'][3:6],s['cube'][6:]
    if marker:
        need(dims==[1,4.375,4.375] and rot[:2]==[0,0] and pos==[5.875,-6.125,633.75],'unexpected fixed cube')
        scene['materials'].append(dict(id=NAME+'_white',base_color=[0,0,0,1],emission=[.975]*3,roughness=1,metallic=0,specular=0))
        scene['objects'].append(dict(id=NAME,geometry=NAME+'_geometry',material=NAME+'_white',
            transform=dict(position=[-pos[0]/16,pos[1]/16,pos[2]/16],rotation=[0,0,-360*rot[2]],scale=[1,1,1])))
    # Same spatial model; enlarge only the old stage's bounds for real distant
    # camera/target path and actual marker, never the global engine safety limits.
    zs=[k['value'][2] for key in ('position_track','target_track') for k in shot[key]['keys']]
    need(scene['bounds']==dict(minimum=[-37]*3,maximum=[37]*3) and 39<max(zs)<42,'bad source sweep')
    scene['bounds']['maximum'][2]=math.ceil(max(max(zs),pos[2]/16+dims[2]/32))
    out=old.replace(line+'\n',prefix+json.dumps(json.dumps(scene,sort_keys=True,separators=(',',':'),allow_nan=False))+'\n',1)
    if not marker:return out
    half=' '.join(str(v/32) for v in dims)
    add='node '+NAME+'_geometry nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+half+'\nnode '+NAME+'_library nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a geometry_library.out\n  input b '+NAME+'_geometry.out\n'
    need(out.count('  input geometry geometry_library.out\n')==1,'wrong geometry library')
    return out.replace('node film ',add+'node film ',1).replace('  input geometry geometry_library.out\n','  input geometry '+NAME+'_library.out\n',1)+'layout '+NAME+'_geometry 960 1350\nlayout '+NAME+'_library 1200 1350\n'

def authored(peer_text,*,marker=True):
    """Ordinary staging can run with only the compact, checked source controls."""
    data=(HERE/'source-view-and-cube.json').read_bytes()
    if data.endswith(b'\r\n'):data=data[:-2]+b'\n'
    need(sha256(data).hexdigest()=="d487f01bd3d48a5ff91d7b1df95de484f92caa56351152ed849725d2ef729c36","changed authored source record")
    return apply(peer_text,json.loads(data),marker=marker)
