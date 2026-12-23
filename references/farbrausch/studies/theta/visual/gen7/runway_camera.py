"""Re-author the original Gen7 viewport as a single conventional look-at shot."""
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import matte_peers
from source_camera import f32,linear,PIN
START=(208*480000+22)//23
D=(224*480000+22)//23-START
PRIOR="94c9fe08bcc122435270882f8ded99d8b50c1dffb42979ccf5b65d347273efe5"
SOURCE=HERE/"source-camera.json"
FILENAME="long_runway.nwgraph"

def need(ok,msg):
    if not ok:raise ValueError("Theta Gen7: "+msg)

def source_controls(raw):
    need(sha256(raw).hexdigest()==PIN,"wrong original")
    matte_peers.check_lens(raw,FILENAME)
    need(struct.unpack_from('<6I',raw,239472)==(858,208<<16,224<<16,0,0x3f800000,0),"wrong event window")
    for pos,c,y in ((108960,0xc3,12),(109576,0xf0,13),(110176,6,14)):
        h=struct.unpack_from('<13I',raw,pos)
        need((h[0],h[2],h[3],h[5])==(c,19,y,11),"disconnected viewport")
    need(raw[110232:110243]==b'generation7',"wrong event store")
    p=109704;vm=[]
    for _ in range(13):
        x,y,w,c,arg,k,a,res=struct.unpack_from('<8I',raw,p);p+=32
        need(a==res==0,"not ordinary multiply for connected immediate inputs")
        v=None
        if k in (1,3):
            n={1:4,3:1}[k];v=struct.unpack_from('<%df'%n,raw,p);p+=4*n
        elif k==4:
            n,=struct.unpack_from('<I',raw,p);p+=4;v=raw[p:p+n].decode('ascii');p+=(n+3)&~3
        else:need(k in (0,5),"unknown VM instruction")
        vm.append((x,y,w,c,arg,k,v))
    need(p==110176 and vm==[(15,2,3,2,15,0,None),(15,3,3,0x18,0,3,(2.,)),(15,4,3,0x15,0,0,None),
        (15,5,3,0x19,0,4,'rumble'),(15,6,3,7,0,0,None),(11,6,3,2,0,0,None),(1,7,3,2,0,0,None),
        (15,7,3,0x16,0,1,(f32(.005),0.,0.,0.)),(11,7,3,0x19,0,4,'camrot7'),(11,8,7,11,0,0,None),
        (1,8,3,0x19,0,4,'campos7'),(11,9,3,0x93,3,5,None),(1,9,3,0x97,6,5,None)],"changed evaluation graph or axis mask")
    out={}
    for lo,hi,kind,dim,mode,name in ((253728,253844,3,3,1,"campos7"),(253844,253944,2,3,0,"camrot7"),(253944,254116,0,1,1,"rumble")):
        tag,dims,interp,z,n=struct.unpack_from('<5I',raw,lo)
        need((tag,dims,interp,z,raw[lo+20:lo+20+n])==(kind,dim,mode,0,name.encode()),"wrong source spline")
        p=lo+20+((n+3)&~3);lanes=[]
        for i in range(dim):
            count,z=struct.unpack_from('<II',raw,p);p+=8
            need(2<=count<=32 and z==0,"unsupported key block")
            ks=[list(v) for v in struct.iter_unpack('<ff',raw[p:p+count*8])];p+=count*8
            need(ks[0][0]==0 and all(a[0]<b[0] for a,b in zip(ks,ks[1:])) and ks[-1][0]<=1,"wrong knot domain")
            if mode==0:need(count==2 and ks[-1][0]==1,"cubic no longer reduces to linear")
            lanes.append(ks)
        need(p==hi,"wrong spline extent");out[name]=lanes
    roll,=struct.unpack_from('<f',raw,109576+56+5*4)
    need(roll==-0.08400000631809235,"wrong original fixed roll")
    out['roll']=roll;out['rumble_gain']=vm[7][6][0]
    return out

def pose(a,t):
    q=(START+t)*5888//1875
    p=max(0.,min(1.,(q-(208<<16))/(16<<16)))
    pos=[linear(k,p) for k in a['campos7']]
    pitch,yaw=(linear(k,p) for k in a['camrot7'][:2])
    rumble=linear(a['rumble'][0],(f32(q/65536)*2)%1)
    A,B,C=[v*math.tau for v in (f32(pitch+f32(rumble*a['rumble_gain'])),yaw,a['roll'])]
    sx,cx,sy,cy,sz,cz=math.sin(A),math.cos(A),math.sin(B),math.cos(B),math.sin(C),math.cos(C)
    return (-pos[0]/16,pos[1]/16,pos[2]/16),(-sx*sz-cx*sy*cz,-sx*cz+cx*sy*sz,cx*cy)

def keys(a):
    # Boundaries in the source 16:16 beat counter (ceil to first reached tick).
    # All source section boundaries including 32 modulo wraps; enclose the
    # discontinuity in at most one film tick. Curved directional segments
    # then use the exact ends, independent all-tick proof measures the bound.
    def tick(q):return (math.ceil(q)*1875+5887)//5888-START
    q0=208<<16
    ticks={0,D}
    phases={x for lane in a['campos7']+a['camrot7'] for x,_ in lane}
    for x in phases:
        n=tick(q0+x*(16<<16))
        ticks.update(i for i in (n-1,n,n+1) if 0<=i<=D)
    eye_ticks=set(ticks)
    for cycle in range(32):
        for x,_ in a['rumble'][0]:
            n=tick(q0+(cycle+x)*32768)
            ticks.update(i for i in ((n-1,n,n+1) if x in (0.,1.) else (n,)) if 0<=i<=D)
    p,z=[],[]
    for t in sorted(ticks):
        eye,d=pose(a,t)
        for bank,value in ((p,eye),(z,tuple(i+j for i,j in zip(eye,d,strict=True)))):
            if bank is p and t not in eye_ticks:continue
            bank.append(dict(tick=t,value=[round(n,9) for n in value],interpolation="linear"))
    c=a['roll']*math.tau
    return dict(position=p[0]['value'],target=z[0]['value'],up=[math.sin(c),math.cos(c),0.],position_track=dict(keys=p),target_track=dict(keys=z))

def apply(peer_text):
    need(sha256(peer_text.encode()).hexdigest()==PRIOR,"reconcile prior staged receiver first")
    r,=[s for s in peer_text.splitlines() if s.startswith('  param scene ')]
    doc=json.loads(json.loads(r[len('  param scene '):]))
    shots=doc['cameras'][0]['shots'];need(len(doc['cameras'])==1 and not doc['cuts'] and len(shots)==8 and shots[0]['start_tick']==0 and shots[-1]['end_tick']==D,"unexpected historical cameras")
    need(all(s['projection']==shots[0]['projection'] for s in shots) and abs(shots[0]['projection']['fov_degrees']-matte_peers.vertical_fov(FILENAME))<1e-10,"different source optics")
    data=SOURCE.read_bytes()
    if data.endswith(b'\r\n'):data=data[:-2]+b'\n'
    need(sha256(data).hexdigest()=="47877a1dd2f925638168196edce277fefb6a80189654d4c94a3ff4f0541cd2fd","source control digest")
    s=shots[0].copy();s.update(keys(json.loads(data)));s['end_tick']=D
    doc['cameras'][0]['shots']=[s]
    return peer_text.replace(r+'\n','  param scene '+json.dumps(json.dumps(doc,sort_keys=True,separators=(',',':'),allow_nan=False))+'\n',1)
