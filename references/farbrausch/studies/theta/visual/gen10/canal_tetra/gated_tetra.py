"""Recover actual Gen10 gated tetra bank as stock editable procedural recipe."""
from hashlib import sha256
from pathlib import Path
import argparse,math,struct,sys,json,subprocess,tempfile
HERE=Path(__file__).resolve().parent
REPO=HERE.parents[6]
LATE=HERE.parents[1]/"late"
sys.path.insert(0,str(LATE))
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
 for chain in (((9632,0x82),(9776,0x89),(10136,0xa5),(10536,0x86),(11068,0x89),(11908,0x88),(12424,0xac),(12976,2)),
               ((154736,1),(154964,0x96),(155228,0x88),(156108,0x95),(157268,0x95),(158616,0xb0),(159584,0x88),(160428,0xc3),(161728,0xc1),(161928,0x3),(162532,6),(162704,0xc1),(162760,2))):
  for (a,c),(b,d) in zip(chain,chain[1:]):op(a,c,a in (160428,161928));edge(a,b)
 require(op(12976,2)[0]=='mesh.tetra' and op(154736,1)[1]==['mesh.tetra'],'named seed owner')
 require(op(9632,0x82)[2]==(3,1,2,1),'source capped triangular cylinder')
 require(op(154964,0x96)[1:]==(['mat.BWTetra'],(0,0)),'material source')
 name,links,mat=op(25856,0xd0);require(name=='mat.BWTetra' and links==['tex.BWTetra']+['']*6 and op(22776,2)[0]=='tex.BWTetra','actual sampled material owner')
 require(op(158616,0xb0)[2]==(0,),'original no-shadow enable')
 require(sha256(raw[160428:160948]).hexdigest()=='06433d93faa41c689e21795096c04eedc9e17042a2c2deded7369b2774a16ee1' and
         sha256(raw[161928:162276]).hexdigest()=='e89d09344a881f20e7d5be17ec1239ac33ad20c710714ee5959a98e88692da9f',
         'actual animated root and event controls')
 require(op(162532,6)[0]=='g10tetras' and op(162760,2)[0]=='scene.generationcanal','actual gated owner')
 for o,a,b in ((247284,381,415),(247396,415,448),(243768,448,449)):
  require(struct.unpack_from('<3I',raw,o)==(1364,a<<16,b<<16),('source gate',o))
 def step(k,srt,mask=0):return dict(op=k,mask=mask,srt=srt)
 def transf(o,k,extended=False):
  _,_,v=op(o,0x89 if extended else 0x88)
  if extended:require(v[-2:]==(5,5),'UV source/dest');v=v[:-2]
  return step(k,floats(v[1:]),v[0])
 uv=op(10136,0xa5)[2];sel=op(10536,0x86)[2];require(uv[0]==1 and uv[-1]==0 and sel[:2]==(0x10100,2),'cap mask/cube selection')
 xyz=floats(sel[2:]);a=op(156108,0x95)[2];b=op(157268,0x95)[2]
 require(a[9]==35 and b[9]==15 and not any(a[10:]+b[10:]),'original cumulative repeats')
 A,B=floats(a[:9]),floats(b[:9]);require(A[:4]==B[:4]==[1,1,1,0] and A[5:]==[0,0,0,0] and B[5:7]==[0,0] and B[8]==0,'repeat transform source')
 # 35 exceeds stock single-repeat limit 32. Factor as 7 submissions then
 # five ordered blocks with 7x pure-yaw step. The final outer 15 remains
 # exactly the source grouping/order, not 35 independently sorted instances.
 def repeat(srt,count):return dict(op='repeat_srt',srt=srt,count=count)
 big=A[:];big[4]*=7
 steps=[transf(9776,'uv_srt',True),step('cubic_uv',floats(uv[1:-1]),1),dict(op='cube_select',center=xyz[:3],extent=xyz[3:]),transf(11068,'uv_srt',True),transf(11908,'position_srt'),dict(op='crease_angle',angle=floats(op(12424,0xac)[2])[0]),transf(155228,'position_srt'),repeat(A,7),repeat(big,5),repeat(B,15),transf(159584,'position_srt')]
 # This local material numeric label intentionally uses its pinned source byte
 # offset, not a shipping material resource ID or claimed historic operator ordinal.
 return dict(version=6,material=25856,source_pass=0,parts=[dict(kind='capped_cylinder',primitive=dict(segments=3,bottom_origin=True),steps=steps)])


def prove(recipe):
 bank=geom.read(recipe);require(geom.verify(bank)==4200 and bank.placements==525,'actual 35x15 placements');packed=wire.payload(bank,1,0);require(wire.decode(packed)==(1,0,bank) and wire.decode(wire.relocate(packed,{1:17}))==(17,0,bank),'wire decode/relocation')
 mesh,repeat=geom.prepare_part(bank.parts[0]);require(len(mesh.points)==6 and len(mesh.faces)==5 and len(repeat)==4,'triangular seed');placed=geom._static_geometries(mesh,repeat);require(len(placed)==525,'all source placements')
 p=recipe['parts'][0]['steps'];seed_scale=p[4]['srt'];m=p[6]['srt'];A=p[7]['srt'];B=p[9]['srt'];end=p[10]['srt'][0]
 expected_faces=((0,3,4,1),(1,4,5,2),(2,5,3,0),(0,1,2),(5,4,3))
 def turn(x,z,a):return (x*math.cos(a)+z*math.sin(a),z*math.cos(a)-x*math.sin(a))
 # Independently evaluate original per-corner charts: side U seam and cap
 # cubic UV before cube selection, then selected top-only UV translation.
 initial_uv=p[0]['srt'];chart=p[1]['srt'];top_uv=p[3]['srt']
 require(mesh.masks==(0,0,0,1,1,1),'actual selected cap vertex roster')
 maxuv=0.
 for fi,face in enumerate(mesh.faces):
  ids=face.corners
  if fi<3:
   old=((fi/3,1), (fi/3,0), ((fi+1)/3,0), ((fi+1)/3,1))
   uv_ref=[(u*initial_uv[0]+initial_uv[6],v*initial_uv[1]+initial_uv[7]) for u,v in old]
  else:
   sign=-1 if fi==3 else 1
   uv_ref=[]
   for idx in ids:
    theta=math.tau*(idx%3)/3;x=.5*math.sin(theta);z=-.5*math.cos(theta)
    uv_ref.append((x*chart[0]+chart[6],-sign*(z*chart[2]+chart[8])))
  for idx,(u,v),actual in zip(ids,uv_ref,face.uv,strict=True):
   if idx>=3:u=u*top_uv[0]+top_uv[6];v=v*top_uv[1]+top_uv[7]
   maxuv=max(maxuv,abs(u-actual[0]),abs(v-actual[1]))
 require(maxuv<.000002,('source UV residual',maxuv))
 # Source smoothAngle extends original cap creases, and all later rigid
 # transforms/uniform scale preserve them. Independently compare edge set.
 edges={};base=[]
 for idx in range(6):
  a=math.tau*(idx%3)/3;scale=1 if idx<3 else seed_scale[0]
  base.append((.5*math.sin(a)*scale,0 if idx<3 else seed_scale[1],-.5*math.cos(a)*scale))
 def sub(a,b):return tuple(x-y for x,y in zip(a,b,strict=True))
 def cross(a,b):return tuple(a[j]*b[k]-a[k]*b[j] for j,k in ((1,2),(2,0),(0,1)))
 for ids in expected_faces:
  n=cross(sub(base[ids[0]],base[ids[-1]]),sub(base[ids[1]],base[ids[-1]]));length=math.hypot(*n);n=tuple(x/length for x in n)
  for a,b in zip(ids,(*ids[1:],ids[0]),strict=True):edges.setdefault(tuple(sorted((a,b))),[]).append(n)
 threshold=math.cos(p[5]['angle']*math.tau*.25)
 expected=frozenset(e for e,(a,b) in edges.items() if (max(e)<3 or min(e)>=3) or abs(sum(x*y for x,y in zip(a,b,strict=True)))<threshold)
 require(expected==mesh.creases,('source crease owner',len(expected),len(mesh.creases)))
 maxerr=0.
 for index,g in enumerate(placed):
  j,i=divmod(index,35);angle=math.tau*(i*A[4]+j*B[4]);require(tuple(f.corners for f in g.faces)==expected_faces and tuple(f.uv for f in g.faces)==tuple(f.uv for f in mesh.faces),'source face order and repeated UV')
  for k,q in enumerate(g.points):
   theta=math.tau*(k%3)/3;y=0 if k<3 else seed_scale[1];s=1 if k<3 else seed_scale[0]
   x,z=.5*math.sin(theta)*s,-.5*math.cos(theta)*s+m[8];x,z=turn(x,z,angle);ref=(end*x,end*(y+j*B[7]),end*z)
   maxerr=max(maxerr,math.dist(q,ref))
 require(maxerr<.0002,('source placement residual',maxerr))
 return dict(placements=len(placed),triangles=bank.triangles,local_recipe_bytes=len(packed),wire_sha256=sha256(packed).hexdigest(),source_position_residual=maxerr,source_uv_residual=maxuv,crease_edges=len(expected))

def check_carrier(asset):
 # This existing shipping-derived structural carrier is intentionally not an
 # actual Gen10 material/view. Preserve its stock policy, inspect refusal.
 import nw03_compiler as compiler
 from arrow import check_link
 positive=json.loads((LATE/'arrow.assembly.json').read_text(encoding='utf-8'))
 require(check_link(positive),'reciprocal known stock carrier failed')
 doc=compiler.load_graph(REPO/'samples/theta/tripod_array.nwgraph')
 mesh=doc.nodes['geometry_grid'];require((mesh.operator_id,mesh.version)==('nw.mesh.assembly','6.0.0'),'carrier mesh')
 mesh.params['recipe']=[json.dumps(asset,separators=(',',':'))]
 render=doc.nodes['render'];require(render.inputs['geometry_2']==('geometry_grid','out'),'carrier batch')
 draw=json.loads(render.params['surface_program'][0]);mat,=(m for m in draw['materials'] if m['id']==1553);batch,=(b for b in draw['batches'] if b['geometry']==2)
 require(batch['material']==1553,'carrier material');mat['id']=batch['material']=asset['material']
 render.params['surface_program']=[json.dumps(draw,separators=(',',':'))]
 terminal=LATE/'terminal'
 with tempfile.TemporaryDirectory() as tmp:
  folder=Path(tmp);(folder/'admission.nwgraph').write_text(compiler.emit_semantic_graph_text(doc),encoding='utf-8')
  graph=folder/'terminal.nwgraph';graph.write_text((terminal/'terminal.nwgraph').read_text(encoding='utf-8').replace('terminal-clear.nwgraph','admission.nwgraph').replace('Theta source end clear','Tetra structural control'),encoding='utf-8')
  clock='terminal-clock.song.json';(folder/clock).write_bytes((terminal/clock).read_bytes())
  run=subprocess.run([sys.executable,'-B',str(REPO/'tools/nodewerkc.py'),'validate',str(graph)],check=False,capture_output=True,text=True)
  status=json.loads(run.stdout);require(run.returncode!=0 and status.get('valid') is False and status.get('error')=='invalid linked film graph admission.nwgraph: RDL12 visual work capacity',('unexpected stock capacity boundary',status))
  return status['error']

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('project',type=Path);parser.add_argument('--write',type=Path);parser.add_argument('--check-carrier',action='store_true');a=parser.parse_args()
 recipe=derive(a.project);result=prove(recipe)
 if a.write:
  with a.write.open('x',encoding='utf-8') as out:out.write(json.dumps(recipe,sort_keys=True,indent=2)+'\n')
 else:require(json.loads((HERE/'gated_tetra.assembly.json').read_text(encoding='utf-8'))==recipe,'checked-in editable owner changed')
 if a.check_carrier:result['carrier_refusal']=check_carrier(recipe)
 print(json.dumps(result,sort_keys=True))
