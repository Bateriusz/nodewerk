"""Source Gen8 black capped half-torus layer, six actual repeated owners."""
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys

if __package__:
    from . import highway, white_plates
else:
    import highway, white_plates
from floor_torus import floats,parameters
import nw06_retained_procedural as geom

PRIOR='932ad3c6b3bd7b838d176a9739a3f815e75f308448b0dc4c396a6b188efbac59'
NAME='source_highway_black_111276'
SOURCE=dict(torus=[4,4,1.,.22300000488758087,.5,.5,2],
            transform1=[8,32,16,.25,0,0,0,0,-17.625],
            transform2=[1.75,12,1,0,0,.5,0,-2.875,0],
            count=6,step=121.67900085449219)


def definition(raw):
    white_plates.definition(raw)
    def chain(ops):
        prev=None
        for off,code in ops:
            h=struct.unpack_from('<13I',raw,off)
            highway.need(h[0]==code and h[10]==0,'changed black arc operator')
            if prev is not None:
                x,y,w,p=h[2:6];a,b,c,q=prev[2:6]
                highway.need(p==q and b+1==y and max(a,x)<min(a+c,x+w),'disconnected arc')
            prev=h
    chain(((111276,0x83),(111432,0xac),(111588,0x88),(111780,2)))
    chain(((111852,1),(112264,0x96),(112672,0x88),(113404,0x89),(114776,0x92),(115660,0x95),(115960,0xc1)))
    highway.need(parameters(raw,111780,2)[0]=='mesh.highway1' and parameters(raw,111852,1)[1]==['mesh.highway1'],'changed mesh owner')
    highway.need(parameters(raw,111432,0xac)[2]==(0,),'changed source smooth angle')
    highway.need(parameters(raw,112264,0x96)[1:]==(['mat.Black'],(0,0)),'changed arc material')
    name,links,mat=parameters(raw,17952,0xd0)
    highway.need(name=='mat.Black' and links==['']*7 and mat[8:21]==(0,0x10,*[0]*11) and mat[28]==0xff000000 and mat[48:50]==(1,0),'changed black untextured source material')
    a=parameters(raw,111588,0x88)[2];b=parameters(raw,112672,0x88)[2];uv=parameters(raw,113404,0x89)[2]
    highway.need(a[0]==b[0]==uv[0]==0 and uv[-2:]==(0,5),'changed transform or UV-only destination')
    t=parameters(raw,111276,0x83)[2];m=parameters(raw,115660,0x95)[2]
    return dict(torus=[*t[:2],*floats(t[2:6]),t[-1]],transform1=floats(a[1:]),transform2=floats(b[1:]),count=m[9],step=floats(m[8:9])[0])


def bank(d):
    major,minor,outer,inner,phase,arc,flags=d['torus']
    highway.need((major,minor,arc,flags)==(4,4,.5,2),'unexpected open arc topology')
    # The source builds one ring, rotates it by arc/major for each of four
    # extrusions, and retains both caps. Bottom origin shifts Y by inner.
    # Use the stock position transform on those exact source-major steps.
    a,b=map(geom.transform,(d['transform1'],d['transform2']))
    def mapped(point):
        x,y,z=geom.apply(geom.apply(point,a),b)
        return (-x/16,y/16,z/16)
    pts=[];centerline=[]
    for i in range(major+1):
        angle=math.tau*i*arc/major
        centerline.append(mapped((-outer*math.cos(angle),inner,outer*math.sin(angle))))
        for j in range(minor):
            phi=math.tau*(j+phase)/minor;r=math.sin(phi)*inner-outer
            pts.append(mapped((r*math.cos(angle),inner-inner*math.cos(phi),-r*math.sin(angle))))
    center=[(min(p[i] for p in pts)+max(p[i] for p in pts))/2 for i in range(3)]
    local=[[p[i]-center[i] for i in range(3)] for p in pts]
    def sub(v,w):return [a-b for a,b in zip(v,w)]
    def dot(v,w):return sum(a*b for a,b in zip(v,w))
    def cross(a,b):return [a[j]*b[k]-a[k]*b[j] for j,k in ((1,2),(2,0),(0,1))]
    faces=[]
    def triangle(ids,out):
        p,q,r=[local[i] for i in ids];u,v=sub(q,p),sub(r,p)
        if dot(cross(u,v),out)<0:u,v=v,u
        highway.need(dot(cross(u,v),out)>0,'collapsed arc face')
        faces.append(dict(origin=p,u=u,v=v,corners=3,sides='front'))
    def quad(ids,out):
        triangle(ids[:3],out);triangle((ids[0],ids[2],ids[3]),out)
    for i in range(major):
        for j in range(minor):
            n=(j+1)%minor;ids=(i*minor+j,(i+1)*minor+j,(i+1)*minor+n,i*minor+n)
            mid=[sum(pts[k][v] for k in ids)/4 for v in range(3)]
            cm=[(centerline[i][v]+centerline[i+1][v])/2 for v in range(3)]
            quad(ids,sub(mid,cm))
    quad(tuple(range(minor)),sub(centerline[0],centerline[1]))
    quad(tuple(range(major*minor,(major+1)*minor)),sub(centerline[-1],centerline[-2]))
    objects=[dict(id=f'{NAME}_{j}',geometry=NAME+'_enclosure',material=NAME+'_black',
                  transform=dict(position=[center[0],center[1],center[2]+j*d['step']/16],rotation=[0,0,0],scale=[1,1,1])) for j in range(d['count'])]
    return dict(half=[max(abs(p[i]) for p in local)+.01 for i in range(3)],faces=faces,objects=objects,points=local)


def apply(text):
    highway.need(sha256(text.encode()).hexdigest()==PRIOR,'unexpected source-plate peer')
    d=bank(SOURCE)
    def edit(key,fn):
        nonlocal text
        prefix='  param '+key+' ';row,=(s for s in text.splitlines() if s.startswith(prefix))
        value=json.loads(json.loads(row[len(prefix):]));fn(value)
        text=text.replace(row+'\n',prefix+json.dumps(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False))+'\n',1)
    def scene(s):
        s['objects'].extend(d['objects']);s['materials'].append(dict(id=NAME+'_black',base_color=[0,0,0,1],emission=[0]*3,roughness=1,metallic=0,specular=0))
    def prod(s):
        highway.need(not s['rendering']['shadows'] and s['rendering']['reflection_bounces']==0,'scope changed')
        s['finite_patches']['prototypes'].append(dict(geometry=NAME+'_enclosure',faces=d['faces']))
    edit('scene',scene);edit('production',prod)
    box='node '+NAME+'_enclosure nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+' '.join(str(v) for v in d['half'])+'\n'
    lib='node '+NAME+'_lib nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a '+white_plates.NAME+'_lib.out\n  input b '+NAME+'_enclosure.out\n'
    needle='  input geometry '+white_plates.NAME+'_lib.out\n'
    highway.need(text.count(needle)==1,'wrong prior geometry library')
    return text.replace('node film ',box+lib+'node film ',1).replace(needle,'  input geometry '+NAME+'_lib.out\n',1)+'layout '+NAME+'_enclosure 960 1650\nlayout '+NAME+'_lib 1200 1650\n'

if __name__=='__main__':
    highway.need(definition(Path(sys.argv[1]).read_bytes())==SOURCE,'changed pinned source controls')
    print('Pinned open half torus, two SRTs, UV-only route and six copies checked')
