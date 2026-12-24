"""Actual stock Gen10 canal gated torus seed, local geometry only."""
from pathlib import Path
from hashlib import sha256
import argparse,math,struct,json,sys,re
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"late"))
from floor_torus import PIN,parameters,floats,require
import nw06_retained_procedural as geom
import nwp_retained_procedural as wire


def derive(path):
 raw=path.read_bytes();require(sha256(raw).hexdigest()==PIN,'original pin')
 def h(o):return struct.unpack_from('<13I',raw,o)
 def op(o,c,animated=False):
  require(h(o)[0]==c and (animated or not h(o)[10]),('source operator',o));return parameters(raw,o,c)
 def edge(a,b):
  x,y,w,p=h(a)[2:6];u,v,z,q=h(b)[2:6];require(p==q and v==y+1 and max(x,u)<min(x+w,u+z),('source edge',a,b))
 chain=((154808,0x83),(155044,0x96),(155324,0x88),(156232,0xa5),(157392,0xac),(158676,0x88),(159680,0xc1),(160156,0xc3),(161728,0xc1),(161928,0x3),(162532,6),(162704,0xc1),(162760,2))
 for (a,c),(b,d) in zip(chain,chain[1:]):op(a,c,a in (160156,161928));edge(a,b)
 require(op(162760,2)[0]=='scene.generationcanal' and op(162532,6)[0]=='g10tetras','named active owner')
 # Gate record heads; all events cover 381..449 with no inferred open extension.
 for o,a,b in ((247284,381,415),(247396,415,448),(243768,448,449)):
  require(struct.unpack_from('<3I',raw,o)==(1364,a<<16,b<<16),('source gate',o))
 require(op(155044,0x96)[1:]==(['mat.BWSquareChecker'],(0,0)),'material')
 name,links,mat=op(54136,0xd0);require(name=='mat.BWSquareChecker' and links==['tex.BWSquareChecker']+['']*6,'texture source')
 tor=op(154808,0x83)[2];major,minor=tor[:2];outer,inner,phase,arc=floats(tor[2:6]);require((major,minor,outer,inner,phase,arc,tor[6])==(36,4,8.,.25,.5,1.,2),'actual torus')
 a=op(155324,0x88)[2];b=op(156232,0xa5)[2];c=op(158676,0x88)[2];angle=floats(op(157392,0xac)[2])[0]
 require(a[0]==b[0]==c[0]==0 and b[-1]==1,'source transform mask or cylindrical chart')
 def step(k,srt):return dict(op=k,mask=0,srt=srt)
 recipe=dict(version=6,material=433,source_pass=0,parts=[dict(kind='closed_torus',primitive=dict(major=major,minor=minor,outer=outer,inner=inner,phase=phase),steps=[step('position_srt',[1,1,1,0,0,0,0,inner,0]),step('position_srt',floats(a[1:])),step('cylindrical_uv',floats(b[1:-1])),dict(op='crease_angle',angle=angle),step('position_srt',floats(c[1:]))])])
 # Original animated parent is not folded into the seed. Pin its complete VM
 # 160156 and event-driven ancestry including the gate parameter store.
 require(h(160156)[10]==5 and h(161928)[10]==9 and
         sha256(raw[160156:160428]).hexdigest()=='ff313d7ad0ccd3db37236e4166e76289b71a7340bb96c2fdbc3908c5700a5723' and
         sha256(raw[161928:162276]).hexdigest()=='e89d09344a881f20e7d5be17ec1239ac33ad20c710714ee5959a98e88692da9f',
         'changed animated root or event controls')
 loads=(137080,137164,142076,142316,145776)
 require([m.start() for m in re.finditer(b'scene.generationcanal',raw)]==[137140,137224,142136,142376,145836,162816],
         'changed source canal reference census')
 for o in loads:require(op(o,1)[1]==['scene.generationcanal'],'wrong canal load')
 # Actual independent consumers: two in first scene; two direct plus one
 # writer in travel scene. The final nested event recalls the travel writer.
 for path in ((137080,137880,139028,139764,139948),
              (137164,138136,139572,139820,140392),
              (142076,142484,143208,143532,143744),
              (142316,143300,143532,143744),
              (145776,146684,147016,147556,148108,148580)):
  for a,b in zip(path,path[1:]):edge(a,b)
 return recipe


def prove(recipe):
 bank=geom.read(recipe);require(geom.verify(bank)==288,'stock triangles');packed=wire.payload(bank,1,0);require(wire.decode(packed)==(1,0,bank),'wire round trip')
 mesh,repeat=geom.prepare_part(bank.parts[0]);require(not repeat and len(mesh.points)==len(mesh.faces)==144,'actual closed topology')
 p=recipe['parts'][0]['steps'];sx,sy,sz,*_,tx,ty,tz=p[1]['srt'];scale=p[4]['srt'][0];ax,az=p[2]['srt'][3]*math.tau,p[2]['srt'][5]*math.tau
 X,Y,Z=math.cos(ax),math.sin(ax),math.cos(az);W=math.sin(az)
 ref=[];uv=[]
 for i in range(36):
  for j in range(4):
   phi=math.tau*(j+.5)/4;theta=math.tau*i/36;r=.25*math.sin(phi)-8.
   x,y,z=r*math.cos(theta)*sx+tx,(.25-.25*math.cos(phi))*sy+ty,-r*math.sin(theta)*sz+tz
   ref.append((x*scale,y*scale,z*scale))
   qx=x*Z-X*y*W+Y*z*W;qy=x*W+X*y*Z-Y*z*Z;qz=Y*y+X*z
   uv.append((.5-math.atan2(qx,qz)/math.tau,-qy,0.))
 err=max(abs(a-b) for p,q in zip(mesh.points,ref,strict=True) for a,b in zip(p,q,strict=True));require(err<.0001,('positions',err))
 ue=ve=0.;edges={}
 def sub(a,b):return tuple(x-y for x,y in zip(a,b,strict=True))
 def cross(a,b):return tuple(a[j]*b[k]-a[k]*b[j] for j,k in ((1,2),(2,0),(0,1)))
 for k,f in enumerate(mesh.faces):
  i,j=divmod(k,4);ids=(i*4+j,((i+1)%36)*4+j,((i+1)%36)*4+(j+1)%4,i*4+(j+1)%4);require(f.corners==ids,'closed source winding')
  for idx,actual in zip(ids,f.uv,strict=True):
   u,v,_=uv[idx];ue=max(ue,min(abs(actual[0]-u),abs(actual[0]-u-1),abs(actual[0]-u+1)));ve=max(ve,abs(actual[1]-v))
  n=cross(sub(ref[ids[0]],ref[ids[-1]]),sub(ref[ids[1]],ref[ids[-1]]));length=math.hypot(*n);n=tuple(x/length for x in n)
  for a,b in zip(ids,(*ids[1:],ids[0]),strict=True):edges.setdefault(tuple(sorted((a,b))),[]).append(n)
 require(ue<.00001 and ve<.0001,('cylindrical UV',ue,ve));threshold=math.cos(p[3]['angle']*math.tau*.25)
 expected=frozenset(e for e,(a,b) in edges.items() if abs(sum(x*y for x,y in zip(a,b,strict=True)))<threshold)
 require(expected==mesh.creases,('source smooth-angle crease set',len(expected),len(mesh.creases)))
 return dict(points=len(mesh.points),quads=len(mesh.faces),triangles=bank.triangles,recipe_bytes=len(packed),wire_sha256=sha256(packed).hexdigest(),max_position_residual=err,max_u_residual=ue,max_v_residual=ve,crease_edges=len(expected))

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('project',type=Path);parser.add_argument('--write',type=Path);a=parser.parse_args()
 recipe=derive(a.project);result=prove(recipe)
 if a.write:
  with a.write.open('x',encoding='utf-8') as out:out.write(json.dumps(recipe,sort_keys=True,indent=2)+'\n')
 else:require(json.loads((HERE/'gated_torus.assembly.json').read_text(encoding='utf-8'))==recipe,'checked-in editable owner changed')
 print(json.dumps(result,sort_keys=True))
