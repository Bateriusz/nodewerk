"""The real Generation 6 opaque white 19-gon: geometry, authored motion, and stock scene projection."""
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'lighting'))
from orbital_lights import START,DURATION,need,floats,parameters,linear,f,pulse,pulse_owner,controls,string
import nw06_retained_procedural as geom
PRIOR='6d04b2ed9f825662a033a6354f8800feece3b06da2b545da99853e2b74b8db19'
NAME='white_cylinder_98552'
def spline(raw,begin,end,label):
    t,axes,mode,res,n=struct.unpack_from('<5I',raw,begin)
    need((t,axes,mode,res)==(0,3,1,0) and raw[begin+20:begin+20+n].decode()==label,'wrong spline')
    p=begin+20+((n+3)&~3);out=[]
    for _ in range(3):
        n,res=struct.unpack_from('<II',raw,p);p+=8
        rows=tuple(struct.iter_unpack('<ff',raw[p:p+n*8]));p+=n*8
        need(n==6 and res==0 and rows[0][0]==0 and all(a[0]<b[0] for a,b in zip(rows,rows[1:])),'bad spline knots')
        out.append(rows)
    need(p==end,'incorrect spline span')
    return out
def admitted(raw):
    controls(raw);pulse_owner(raw)
    chain=((98552,0x82),(99520,0x96),(101428,0x88),(102980,0x88),(103148,0xc1),(103360,0xc3),(104272,0xc1),(104612,0xc3),(105228,0xc1))
    headers=[]
    for off,op in chain:
        h=struct.unpack_from('<13I',raw,off);need(h[0]==op,'wrong cylinder ancestor')
        if headers:
            a,b,w,q=headers[-1][2:6];x,y,z,page=h[2:6]
            need(q==page and b+1==y and max(a,x)<min(a+w,x+z),'disconnected cylinder occurrence')
        headers.append(h)
    need(parameters(raw,98552,0x82)[2]==(19,1,0,1),'not a centered closed 19-gon')
    _,link,words=parameters(raw,99520,0x96);name,links,m=parameters(raw,33116,0xd0)
    need(link==[name] and name=='mat.WhiteLit' and words==(0,0) and links==['']*7 and m[0]==0x300
         and m[48:54]==(5,0,0,0x42000000,0xffffffff,0xff000000) and struct.unpack_from('<I',raw,33116+40)[0]==0,'not opaque white base and caster only')
    steps=[]
    for off in (101428,102980):
        w=parameters(raw,off,0x88)[2];need(w[0]==0,'selected mesh mask')
        steps.append(dict(op='position_srt',mask=0,srt=floats(w[1:])))
    h=struct.unpack_from('<13I',raw,103360);p=103360+56+36;ops=[]
    for _ in range(h[10]):
        x,y,w,k,a,kind,auto,z=struct.unpack_from('<8I',raw,p);p+=32;val=None
        if kind==3:val,=struct.unpack_from('<f',raw,p);p+=4
        if kind==4:val,p=string(raw,p)
        need(z==0 and kind in (0,3,4,5),'unknown scale command')
        ops.append((x,y,w,k,a,kind,auto,val))
    need(ops==[(12,1,3,2,15,0,0,None),(12,2,3,24,0,3,0,.5),(12,3,3,24,0,3,1,.5),
        (8,3,3,2,15,0,0,None),(8,4,3,24,0,3,0,.5),(12,4,3,21,0,0,0,None),
        (8,5,3,21,0,0,0,None),(12,5,3,25,0,4,0,'echo2'),(12,6,3,24,0,3,0,f(.3)),
        (8,6,3,25,0,4,0,'basspound5'),(8,7,7,11,0,0,0,None),(4,8,3,5,0,0,0,None),
        (10,8,3,24,0,3,0,f(-.01)),(4,9,11,11,0,0,0,None),(4,10,3,0x97,0,5,0,None)]
        and floats(parameters(raw,103360,0xc3)[2])==[1,1,1,0,0,0,0,0,0],'unknown three-axis source scale')
    return steps,spline(raw,251388,251584,'echo2'),spline(raw,252624,252824,'basspound5')
def face(points,ids):
    # The source mesh is a closed convex hull. Correct its reflected X handedness
    # once; three positive stock scale channels preserve the outward winding.
    def sub(v,w):return [a-b for a,b in zip(v,w)]
    def dot(v,w):return sum(a*b for a,b in zip(v,w))
    def cross(a,b):return [a[j]*b[k]-a[k]*b[j] for j,k in ((1,2),(2,0),(0,1))]
    a,b,d=points[ids[0]],points[ids[1]],points[ids[-1]]
    if dot(a,cross(sub(b,a),sub(d,a)))<0: ids=ids[::-1];a,b,d=points[ids[0]],points[ids[1]],points[ids[-1]]
    need(dot(a,cross(sub(b,a),sub(d,a)))>0,'non-exterior face')
    out=dict(origin=a,u=sub(b,a),v=sub(d,a),corners=len(ids),sides='front')
    if len(ids)==4:out['corner2']=[1,1]
    return out
def definition(raw):
    steps,echo,bass=admitted(raw)
    return dict(steps=steps,echo=echo,bass=bass)
def realize(definition):
    steps,echo,bass=(definition[k] for k in ('steps','echo','bass'))
    recipe=dict(version=6,material=1,source_pass=0,parts=[dict(kind='capped_cylinder',primitive=dict(segments=19,bottom_origin=False),steps=steps)])
    assembly=geom.read(recipe);need(geom.verify(assembly)==76,'wrong capped cylinder topology')
    g,rep=geom.prepare_part(assembly.parts[0]);need(not rep and len(g.points)==40 and len(g.faces)==21,'unexpected source shape')
    mapped=[(-x/16,y/16,z/16) for x,y,z in g.points]
    center=[(a+b)/2 for a,b in zip(mapped[-1],mapped[-2])]
    points=[[a-b for a,b in zip(p,center)] for p in mapped];faces=[]
    for poly in g.faces:
        ids=poly.corners
        if len(ids)==4:faces.append(face(points,ids))
        else:
            need(poly.fan is not None and len(ids)==19,'wrong cap')
            for i,j in zip(ids,ids[1:]+ids[:1]):faces.append(face(points,(i,j,poly.fan)))
    ts={0,DURATION}
    for lanes,offset in ((bass,0),(echo,.5),(echo,0)):
        for phase in {x for lane in lanes for x,_ in lane}:
            for n in range(79,106):
                tt=Fraction(960000,23)*(n+Fraction(phase)-Fraction(offset))-START;k=tt.numerator//tt.denominator
                ts.update(t for t in (k,k+1) if 0<=t<=DURATION)
    pos=[];sc=[]
    for t in sorted(ts):
        half=f(f(((START+t)*5888//1875)/65536)*.5)
        scale=[f(1+f(f(-.01)*f(linear(b,half%1)+f(f(.3)*linear(e,f(half+.5)%1))))) for b,e in zip(bass,echo)]
        pos.append(dict(tick=t,value=[f(center[i]*scale[i]+(pulse(echo[1],t) if i==1 else 0)) for i in range(3)],interpolation='linear'))
        sc.append(dict(tick=t,value=scale,interpolation='linear'))
    o=dict(id=NAME,geometry=NAME+'_enclosure',material=NAME+'_white',
        transform=dict(position=pos[0]['value'],rotation=[0,0,0],scale=sc[0]['value']),
        tracks=[dict(channel='transform.position',keys=pos),dict(channel='transform.scale',keys=sc)])
    return dict(object=o,geometry=dict(geometry=o['geometry'],faces=faces),half=[max(abs(p[i]) for p in points)+.01 for i in range(3)])
def apply(text,bank):
    need(sha256(text.encode()).hexdigest()==PRIOR,'unexpected source-point peer, reconcile any receiver change')
    def prop(k,work):
        nonlocal text
        prefix='  param '+k+' ';old,=[l for l in text.splitlines() if l.startswith(prefix)]
        val=json.loads(json.loads(old[len(prefix):]));work(val)
        new=prefix+json.dumps(json.dumps(val,sort_keys=True,separators=(',',':'),allow_nan=False))
        text=text.replace(old+'\n',new+'\n',1)
    def scene(s):
        s['objects'].append(bank['object']);s['materials'].append(dict(id=NAME+'_white',base_color=[0,0,0,1],emission=[.975]*3,roughness=1,metallic=0,specular=0))
    def prod(s):
        need('finite_patches' not in s and not s['rendering']['shadows'] and s['rendering']['reflection_bounces']==0,'scope changed')
        s['finite_patches']=dict(version=1,prototypes=[bank['geometry']])
    prop('scene',scene);prop('production',prod)
    box='node '+NAME+'_enclosure nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+' '.join(str(v) for v in bank['half'])+'\n'
    lib='node '+NAME+'_lib nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a geometry_library.out\n  input b '+NAME+'_enclosure.out\n'
    need(text.count('  input geometry geometry_library.out\n')==1,'wrong geometry peer')
    return text.replace('node film ',box+lib+'node film ',1).replace('  input geometry geometry_library.out\n','  input geometry '+NAME+'_lib.out\n',1)+'layout '+NAME+'_enclosure 960 1350\nlayout '+NAME+'_lib 1200 1350\n'
def authored(text):
    asset=(HERE/'source-shape.json').read_text(encoding='utf-8')
    need(sha256(asset.encode()).hexdigest()=='a7e481df4e230a845fbe7be23f400aaea646e481bedfa99482b13a03388668e1','different committed source recipe')
    return apply(text,realize(json.loads(asset)))
