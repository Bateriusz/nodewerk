"""Finite topology work bound for seven actual Gen10 canal source tubes, not PRNG reconstruction."""
from hashlib import sha256
from pathlib import Path
from collections import Counter
import argparse,struct,sys,json
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"late"))
from floor_torus import PIN,parameters,floats,require


def derive(path):
 raw=path.read_bytes();require(sha256(raw).hexdigest()==PIN,'original visual source pin')
 def h(o):return struct.unpack_from('<13I',raw,o)
 def edge(a,b):
  x,y,w,p=h(a)[2:6];u,v,z,q=h(b)[2:6];require(p==q and v==y+1 and max(x,u)<min(x+w,u+z),('source edge',a,b));return x
 def op(a,c):return parameters(raw,a,c)
 require(op(162984,0x82)[2]==(6,32,2,1) and op(163624,0x96)[1:]==(['mat.FruitShadow'],(0,0)) and op(164336,2)[0]=='mesh.rohrcylin32','original base source cylinder and material')
 edge(162984,163624);edge(163624,164336)
 owners=[]
 paths=((155876,156812,157596,158988,159856,161248),(155800,156908,157884,159420,160096,161632),(155724,156716,157812,159312,160036,161536),(155648,156620,157668,159096,159916,161344),(155572,156524,157740,159204,159976,161440),(155496,156428,157524,158880,159796,161152),(155420,156332,157452,158772,159736,161056))
 for chain in paths:
  for a,b in zip(chain,(*chain[1:],161872),strict=True):edge(a,b)
  load,scale,random,extrude,crease,place=chain
  require(op(load,1)[1]==['mesh.rohrcylin32'] and op(scale,0x88)[2]==(0,1041865115,1107296256,1041865115,0,0,0,0,0,0),'actual shared seed/scaling')
  selection=op(random,0x94)[2];require(selection[:3]==(65792,2,128),'actual random selector inputs')
  require(op(extrude,0x9a)[2]==(1,0,3,1,1040187392,1040187392,1040187392,1065353216,1065353216,1065353216,0,0,0),'single independent face extrusion')
  require(op(crease,0xac)[2]==(1063675494,),'actual crease')
  owners.append(dict(offsets=chain,editor_x=h(load)[2],seed=selection[3],placement=floats(op(place,0x88)[2][1:])))
 require([v['seed'] for v in owners]==[0,1,2,3,4,4,4],'actual repeated seed order')
 for a,b in ((161872,162376),(162376,162704),(162704,162760)):edge(a,b)
 require(op(162760,2)[0]=='scene.generationcanal','actual canal occurrence')
 return owners


MASK=(1<<32)-1

def signed32(v):
 v&=MASK;return v if v<1<<31 else v-(1<<32)

def random_words(seed,n):
 # Pinned _types.cpp sGetRnd (x86 assembly). sSetRndSeed preceding C
 # arithmetic assumes old x86 two's complement wrapping and truncation.
 x=(seed+seed*31743)^(seed<<23);d=signed32(x*121);div=abs(d)//17*(-1 if d<0 else 1);initial=(x+x*17+x*121+div)&MASK
 state=initial
 def step(state):
  first=(state*0x343fd+0x269ec3)&MASK;second=(first*0x343fd+0x269ec3)&MASK
  return second,((second>>10)&0xffff)|((first<<6)&0xffff0000)
 for i in range(4):
  if i:state^=initial
  state,_=step(state)
 words=[]
 for i in range(n):state,v=step(state);words.append(v)
 return words


def independent_words(seed,n):
 # Independent double-step affine recurrence and source signed quotient.
 # No historical binary/compiler claim; x86 wrapping explicitly assumed.
 w=(seed*31744)^(seed*8388608)
 product=(w*121)%2**32
 signed_product=product-2**32 if product>=2**31 else product
 quotient=abs(signed_product)//17*(-1 if signed_product<0 else 1)
 initial=(139*w+quotient)%2**32
 a,c,m=214013,2531011,2**32
 aa,cc=a*a%m,c*(a+1)%m
 state=initial
 for i in range(4):
  state=(aa*(state^initial if i else state)+cc)%m
 out=[]
 for _ in range(n):
  a1=(a*state+c)%m;state=(aa*state+cc)%m
  out.append(((a1//1024)%65536)*65536+((state//1024)%65536))
 return out

def possible_selection(seed,edges,vertices_lo,vertices_hi,faces,side_faces):
 words=random_words(seed,edges+vertices_hi+faces)
 require(words==independent_words(seed,len(words)),"independent source PRNG affine recurrence")
 # Keep all possible alias counts, not a guessed vertex roster. Original
 # source consumes one word per edge/vertex before face selection. Alias
 # copying consumes no random words. Material rejection can only reduce
 # selected faces. Sum selected face degrees by original face index order:
 # two original cap triangles, then ring strip quads, ten new cap triangles.
 results=[]
 for n in range(vertices_lo,vertices_hi+1):
  vals=words[edges+n:edges+n+faces];chosen=[i for i,v in enumerate(vals) if v>>24<=128]
  total=sum(4 if 2<=i<2+side_faces else 3 for i in chosen)
  results.append((total,len(chosen),n))
 best=max(results);worst_quads=max(r[0] for r in results)
 require(best[0]==worst_quads and worst_quads<=804,'bound across possible actual vertex aliases')
 return dict(seed=seed,possible_alias_record_counts=[vertices_lo,vertices_hi],maximum_side_faces=worst_quads,conditional_max_triangles=396+2*worst_quads,maximum_selected_face_count=max(r[1] for r in results),witness_alias_count=best[2],conditional_x86_seed_wrap=True)

def proof(owners):
 # Independent closed combinatorial model of source Ring, 32 extrusion
 # ring strips, then type0 cap triangulation fans (one center per cap).
 n,h=6,32;faces=[]
 for row in range(h):
  for u in range(n):
   v=(u+1)%n;faces.append((row*n+u,(row+1)*n+u,(row+1)*n+v,row*n+v))
 for u in range(n):
  v=(u+1)%n;faces.append((u,v,n*(h+1)));faces.append((h*n+v,h*n+u,n*(h+1)+1))
 edges=Counter(tuple(sorted((a,b))) for face in faces for a,b in zip(face,(*face[1:],face[0]),strict=True));verts=set().union(*map(set,faces))
 require(len(verts)==200 and len(edges)==402 and len(faces)==204 and set(edges.values())=={2} and len(verts)-len(edges)+len(faces)==2,'closed topology')
 base_tri=sum(len(f)-2 for f in faces);corner=sum(map(len,faces));require(base_tri==396 and corner==804,'independent topology cardinality')
 # Original mode=3 gives IsBorderEdge(e,mode&1=1): every selected face's
 # oriented edge is a border even when opposite face is also selected.
 # One GenMesh::Extrude adds exactly one side face per selected directed
 # border. All selected is an upper bound, not an actual random roster.
 all_selected=len(faces);added_faces=corner;added_tri=2*corner;maximum=base_tri+added_tri
 require(maximum==2004 and len(owners)==7,'owner bound')
 # Per-source canal maximum over these seven tube roles ONLY. General
 # material stages/work, true normals and actual face selections unresolved.
 conditional=[possible_selection(i,len(edges),len(verts),corner,len(faces),192) for i in range(5)]
 return dict(conditional_selection_bound=conditional,conditional_seven_total=sum(conditional[v['seed']]['conditional_max_triangles'] for v in owners),proof='topological triangle cardinality bound, not actual PRNG roster or stock scene admission',base_topological_vertices=len(verts),base_topological_edges=len(edges),base_faces=len(faces),base_triangles=base_tri,base_face_corners=corner,all_selected_extra_side_quads=added_faces,max_triangles_per_owner=maximum,max_triangles_all_seven=maximum*len(owners),tube_roles=owners)

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('project',type=Path);parser.add_argument('--write-receipt',type=Path);parser.add_argument('--compare-cpp',type=Path);a=parser.parse_args()
 result=proof(derive(a.project));encoded=json.dumps(result,sort_keys=True,indent=2)+'\n'
 if a.write_receipt:
  with a.write_receipt.open('x',encoding='utf-8') as out:out.write(encoded)
 else:require(encoded==(HERE/'source.receipt.json').read_text(encoding='utf-8'),'source demand receipt differs')
 if a.compare_cpp:
  words=[f'{x:08x}' for seed in range(5) for x in random_words(seed,1410)]
  require(a.compare_cpp.read_text(encoding='ascii').splitlines()==words,'independent C++ source recurrence')
 print(json.dumps({k:v for k,v in result.items() if k!='tube_roles'},sort_keys=True))
