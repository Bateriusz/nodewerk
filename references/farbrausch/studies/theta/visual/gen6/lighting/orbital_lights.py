"""Extract and stage the five connected Gen6 point-light inputs on the camera peer."""
from fractions import Fraction
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent),str(HERE.parents[1]/'late'),str(HERE.parents[1])]
from orbital_camera import START, DURATION, controls, need
from floor_torus import floats,parameters,string
from source_camera import curves,f32 as f,linear
SOURCE=HERE/'orbital-points.json'
PRIOR='af29e94ccf77b7ccb7a8a782c824a09a0e89ac79ceaccbc646a9381692f703b0'
# Ordered scene ancestry. Mesh/material inputs end before the scene-light execution domain.
BRANCH={105228:(104408,104612),104408:(104328,),104612:(104272,),
104272:(103360,103980,104072,104172,103260),103360:(103148,),
103148:(103076,102980,102536,102344),102536:(101072,),102344:(100948,),
103980:(103204,),103204:(102828,102188,102096,102004,101912,101816,102728,102888),
102188:(100788,),100788:(99136,),102096:(100556,),100556:(99080,),99080:(98200,),
102004:(100324,),100324:(99024,),99024:(98108,),101912:(100092,),100092:(98968,),
98968:(98016,),102888:(101264,),101264:(99224,99348),110548:(110492,),110492:(110396,)}
SLOTS=(102728,99348,104072,104172,103260)
def leaves(raw):
    def header(o): return struct.unpack_from('<13I',raw,o)
    def walk(o,anc):
        h=header(o);x,y,w,page=h[2:6]
        if o in BRANCH:
            need(h[0] in (0xc1,0xc2,0xc3,0xc5,2),'unexpected scene group')
            for n in BRANCH[o]:
                a,b,c,q=header(n)[2:6]
                need(page==q and b+1==y and max(a,x)<min(a+c,x+w),'disconnected occurrence')
                yield from walk(n,anc+(o,))
        elif o==104328:
            need(parameters(raw,o,1)[1]==['scene.skybox.stars'] and parameters(raw,110548,2)[0]=='scene.skybox.stars','incorrect sky owner')
            yield from walk(110548,anc+(o,))
        elif h[0]==0xc4:
            yield o,anc
        else: need(0x80<=h[0]<=0xbc,'unexpected non-mesh scene leaf')
    return tuple(walk(105228,()))
def pulse_owner(raw):
    o=104612;h=struct.unpack_from('<13I',raw,o)
    need(h[10]==15 and floats(parameters(raw,o,0xc3)[2])==[1,1,1,0,0,0,0,0,0],'unexpected root SRT')
    p=o+56+36;ops=[]
    for _ in range(h[10]):
        x,y,w,code,arg,k,a,z=struct.unpack_from('<8I',raw,p);p+=32;v=None
        if k==3: v,=struct.unpack_from('<f',raw,p);p+=4
        if k==4:v,p=string(raw,p)
        need(z==0 and k in (0,3,4,5),'unknown expression')
        ops.append((x,y,w,code,arg,k,a,v))
    m=f(.3)
    need(p==105228 and ops==[(12,1,3,2,15,0,0,None),(12,2,3,24,0,3,0,.5),
        (8,3,3,2,15,0,0,None),(12,3,3,24,0,3,1,.5),(8,4,3,24,0,3,0,.5),
        (12,4,3,21,0,0,0,None),(8,5,3,21,0,0,0,None),(12,5,3,25,0,4,0,'echo2'),
        (12,6,3,24,0,3,0,m),(8,6,3,25,0,4,0,'echo2'),(8,7,7,11,0,0,0,None),
        (10,8,3,24,0,3,0,m),(4,8,3,5,6,0,0,None),(4,9,11,12,0,0,0,None),
        (4,10,3,0x92,6,5,0,None)],'unknown global-clock Y-only store')
def pulse(echo,t):
    b=f(((START+t)*5888//1875)/65536);half=f(b*.5)
    return -f(f(linear(echo,half%1)+f(f(.3)*linear(echo,f(half+.5)%1)))*f(.3))/16
def derive(project):
    raw=Path(project).read_bytes();controls(raw);pulse_owner(raw);echo=curves(project)['echo2']
    found=leaves(raw);need(tuple(o for o,_ in found)==SLOTS,'different light job order')
    result=[]
    for i,(o,ancestry) in enumerate(found):
        h=struct.unpack_from('<13I',raw,o);_,_,w=parameters(raw,o,0xc4)
        need(h[10]==0 and w[0:3]==(0,0,0) and w[6:8]==(2 if o==99348 else 0,0),'different light VM or flags')
        x,y,z=floats(w[3:6])
        for tr in reversed(ancestry):
            if tr in (103980,102888):
                s=floats(parameters(raw,tr,0xc3)[2]);need(s[:4]==[1,1,1,0] and s[5]==0 and struct.unpack_from('<I',raw,tr+40)==(0,),'not a fixed yaw and translation')
                c=f(math.cos(s[4]*math.tau));sn=f(math.sin(s[4]*math.tau))
                x,y,z=f(f(f(c*x)+f(sn*z))+s[6]),f(y+s[7]),f(f(f(c*z)-f(sn*x))+s[8])
        need(104612 in ancestry and w[8]>>24==255,'unowned root motion or color')
        gain,radius=floats(w[9:11])
        result.append(dict(id=f'orbital_point_{i}',occurrence=o,shadow=bool(w[6]&2),rgb8=[(w[8]>>k)&255 for k in (16,8,0)],gain=gain,radius=radius/16,position=[-x/16,y/16,z/16]))
    ts={0,DURATION}
    for b in range(160,209):
        for phase,_ in echo:
            t=Fraction(480000,23)*(b+2*Fraction(phase))-START
            k=t.numerator//t.denominator
            ts.update(i for i in (k,k+1) if 0<=i<=DURATION)
    return dict(points=result,y_offset_keys=[[t,pulse(echo,t)] for t in sorted(ts)])
def lights(data):
    out=[]
    for slot in data['points']:
        x,y,z=slot['position']
        ks=[dict(tick=t,value=[x,f(y+k),z],interpolation='linear') for t,k in data['y_offset_keys']]
        out.append(dict(id=slot['id'],type='point',color=[b/255 for b in slot['rgb8']],intensity=slot['gain'],range=slot['radius'],position=ks[0]['value'],position_track=dict(keys=ks)))
    return out
def read_point_asset(raw):
    # The canonical record has exactly one final LF. Git on Windows may materialize
    # only that terminator as CRLF; do not strip/replace whitespace or interior bytes.
    if raw.endswith(b'\r\n'):
        raw=raw[:-2]+b'\n'
    need(sha256(raw).hexdigest()=='d091232e2f2e0fd101d3b782f2b24cf59847659be3a1daba0ab72a68730f28b8','reprove point identity and shadow exclusion')
    return json.loads(raw)
def apply(text):
    # This projection is for this exact scoped receiver cohort only. Its one shadowed
    # source has no receiver inside its swept sphere; see check_points.py. Extending
    # the scene requires re-proving the bound or enabling real per-point shadows.
    need(sha256(text.encode()).hexdigest()==PRIOR,'different receiver set; do not reuse shadow proof')
    data=read_point_asset(SOURCE.read_bytes())
    row,=[r for r in text.splitlines() if r.startswith('  param scene ')]
    scene=json.loads(json.loads(row[14:]));scene['lights']=lights(data)
    new='  param scene '+json.dumps(json.dumps(scene,sort_keys=True,separators=(',',':'),allow_nan=False))
    return text.replace(row+'\n',new+'\n',1)
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('project',type=Path);p.add_argument('--write',type=Path);args=p.parse_args()
    d=derive(args.project)
    if args.write:
        with args.write.open('x') as out:out.write(json.dumps(d,sort_keys=True,separators=(',',':'))+'\n')
    else:need(json.loads(SOURCE.read_text())==d,'derived light bank changed')
