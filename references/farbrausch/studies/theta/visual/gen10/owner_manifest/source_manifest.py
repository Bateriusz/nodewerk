"""Private exact source-owner preflight; never a complete phase or runtime admission."""
from dataclasses import dataclass,asdict,fields,is_dataclass
from hashlib import sha256
from pathlib import Path
from copy import deepcopy
import argparse,json,struct,sys

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent),str(HERE.parents[1]/'late')]
import source_inputs as source
from floor_torus import PIN,parameters,require
import nw06_retained as retained
import nw06_retained_image_program as texture
import nw06_retained_mesh as mesh
import nwp_package as nwp

MAX=(1<<63)-1
B=lambda beat:(beat*480000+22)//23
PROFILE='isolated-source-owner-not-render-profile'
SCOPE='isolated-checker-wall-only'
BASE='0d97804292a35ee794f9b84aca1702a452446177'
DESIGN='425e9919e57d28ed7291918050893d48cd78eef0bbbc3d4a43a802e6f319077b'


def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def digest(value):return sha256(canonical(value)).hexdigest()


def same_typed(actual,expected):
 # Python numeric equality is intentionally not an authorization predicate:
 # e.g. True==1==1.0, tuple/list canonical JSON also shares representation.
 if type(actual) is not type(expected):return False
 if is_dataclass(expected):return all(same_typed(getattr(actual,f.name),getattr(expected,f.name)) for f in fields(expected))
 if type(expected) in (tuple,list):return len(actual)==len(expected) and all(same_typed(a,b) for a,b in zip(actual,expected,strict=True))
 if type(expected) is dict:
  return len(actual)==len(expected) and all(type(k) is str for k in actual) and actual.keys()==expected.keys() and all(same_typed(actual[k],expected[k]) for k in expected)
 return actual==expected


def integer(n,limit=MAX):
 require(type(n) is int and 0<=n<=limit,'bounded nonnegative integer');return n

def add(*values):
 total=0
 for v in values:total=integer(total+integer(v))
 return total

def mul(*values):
 total=1
 for v in values:total=integer(total*integer(v))
 return total

@dataclass(frozen=True)
class SourceOwner:
 identity:str
 kind:str
 source_offsets:tuple
 dependencies:tuple
 view_occurrence:int
 control_sha256:str

@dataclass(frozen=True)
class ResourceSpec:
 identity:str
 owner:str
 storage_id:str
 kind:str
 width:int
 height:int
 mips:int
 samples:int
 stride:int
 reserve_at:int
 retire_after:int
 def bytes(self):
  require(self.kind in ('packed15-work','rgba8-mip-image'),'known resource kind')
  require(type(self.width)is int and type(self.height)is int and self.width==self.height and 2<=self.width<=1024 and self.width&(self.width-1)==0,'finite power-of-two extent')
  require(self.samples==1 and ((self.kind=='packed15-work' and self.mips==1 and self.stride==8) or (self.kind=='rgba8-mip-image' and self.mips==self.width.bit_length() and self.stride==4)),'exact source work/resource format')
  return add(*(mul(self.width>>m,self.height>>m,self.samples,self.stride) for m in range(self.mips)))

@dataclass(frozen=True)
class Operation:
 ordinal:int
 name:str
 reads:tuple
 writes:tuple
 extent:int
 image_level:int|None=None

@dataclass(frozen=True)
class Plan:
 profile:str
 scope:str
 source_sha256:str
 base_sha:str
 design_sha256:str
 event:tuple
 source_owners:tuple
 resources:tuple
 operations:tuple
 geometry_triangles:int
 geometry_corners:int
 image_recipe_bytes:int
 image_glow_count:int
 image_pixel_visits:int
 local_parameter_fields:tuple
 unknown_obligations:tuple
 tube_demand_witness:dict


def source_data(project):
 raw=project.read_bytes();require(sha256(raw).hexdigest()==PIN,'source identity');controls=source.derive(project)
 stored=json.loads(source.ASSET.read_text(encoding='utf-8'));require(stored==controls,'exact stock source input controls')
 def h(o):return struct.unpack_from('<13I',raw,o)
 def edge(a,b):
  x,y,w,p=h(a)[2:6];u,v,z,q=h(b)[2:6];require(p==q and v==y+1 and max(x,u)<min(x+w,u+z),('source edge',a,b));return x
 for chain in ((160948,161784,162276,162472,162704,162760),(162604,162704,162760),(137164,138136,139572,139820,140392,140464,140752)):
  for a,b in zip(chain,chain[1:]):edge(a,b)
 require(edge(140392,140464)<edge(139948,140464),'source fixed writer precedes direct view')
 require(parameters(raw,137164,1)[1]==['scene.generationcanal']==[parameters(raw,162760,2)[0]],'actual fixed writer named canal occurrence')
 require(parameters(raw,140752,2)[0]=='scene.g10begin' and parameters(raw,142240,1)[1]==['scene.g10begin'] and parameters(raw,142624,6)[0]=='generation10','actual parent event owner')
 require(struct.unpack_from('<I',raw,8)==(13,),'source event version13')
 at=238476;w=struct.unpack_from('<12I',raw,at);n,=struct.unpack_from('<I',raw,at+48);s=at+52+((n+3)&~3)
 require(w==(1175,352<<16,416<<16,0,0x3f800000,0,5,0,0,0xffffffff,0,0) and raw[at+52:at+52+n]==b'generation10' and struct.unpack_from('<9fI2f',raw,s)==(1.,1.,1.,0.,0.,0.,0.,0.,0.,0,0.,1.),'parent event format/clock/interval')
 material=parameters(raw,54136,0xd0);require(material[:2]==('mat.BWSquareChecker',['tex.BWSquareChecker']+['']*6) and material[2][0]==0 and material[2][11]==16 and material[2][48]==15,'actual multipass source material')
 light=parameters(raw,162604,0xc4);require(light[2][:3]==(0,0,0) and light[2][6:8]==(0,0) and parameters(raw,162472,0xb0)[2]==(0,),'actual no shadow caster/light')
 # Only source-local rigid origin shift, not Common conversion or a view render.
 wall=deepcopy(controls['canal_wall']);wall['transform'][6]+=160
 camera=deepcopy(controls['writer_camera']);camera['position'][0]+=160;camera['default_light']['position'][0]+=160
 require(wall['transform'][6]==0 and camera['position']==[62.,2.5,0.] and camera['default_light']['position']==[14.75,5.,0.],'source rigid rebase')
 # Exact source material words preserved, not reclassified BaseFlags0 as unlit.
 data=dict(wall=wall,image=controls['canal_checker'],camera=camera,material=material,light=light,epoch=(352,416,B(352),B(416),238476,1175),source_link=137164)
 return data


def build(data,tube):
 occurrence=139820
 def owner(name,kind,offsets,deps,controls):return SourceOwner(name,kind,offsets,deps,occurrence,digest(controls))
 owners=(owner('wall','assembly@2',(160948,161784,162276,162472,162704,162760,137164,138136,139572),('material','view'),data['wall']),
         owner('image','channels15@4/RPI1',(44716,45512,45684,46148,46616,47900,48520,49172,49856,50660,51284,52072,53276),(),data['image']),
         owner('material','source-ambient-light-post',(54136,161784,162472),('image','light'),data['material']),
         owner('view','fixed-source-camera',(139820,140392,140464,140752,142240,142624,238476),('light',),data['camera']),
         owner('light','unshadowed-source-point',(162604,137164,139572),(),data['light']))
 # Prospective formula from source controls only. Do not materialize faces,
 # generate HLSL, emit wire or allocate resource data before preflight.
 raw=data['wall'];require(len(raw['prototypes'])==len(raw['placements'])==1 and raw['prototypes'][0]['kind']=='box' and raw['prototypes'][0]['flags']==15 and len(raw['placements'][0]['steps'])==1 and raw['placements'][0]['steps'][0]['op']=='uv_project','single source owner shape')
 x,y,z=raw['prototypes'][0]['tessellation'];quads=mul(2,add(mul(x,y),mul(x,z),mul(y,z)));tri=mul(2,quads);corners=mul(4,quads)
 img=data['image'];w,h=img['width'],img['height'];require((w,h)==(1024,1024) and len(img['glows'])==10 and all(g['wrap']==0 for g in img['glows']) and img['transform_mul']['count']==2 and img['transform_mul']['fade_rgba8']==[255]*4 and img['final_affine'] is None,'exact source checker structure')
 recipe_bytes=add(48,mul(44,len(img['glows'])),36) # RPI1 known local payload formula
 resources=(ResourceSpec('A','image','local-A','packed15-work',w,h,1,1,8,0,14),ResourceSpec('B','image','local-B','packed15-work',w,h,1,1,8,0,14),ResourceSpec('image','image','local-image','rgba8-mip-image',w,h,11,1,4,0,17))
 ops=[Operation(0,'Glow',(),('A',),w),Operation(1,'Seed',('A',),('A','B'),w),Operation(2,'Copy',('A','B'),('B',),w),Operation(3,'Copy',('A','B'),('B',),w),Operation(4,'Store',('B',),('A','image'),w,0)]
 live='A'
 for level in range(1,11):
  dst='B' if live=='A' else 'A';ops.append(Operation(4+level,'Mip',(live,),(dst,'image'),w>>level,level));live=dst
 # These three logical source submissions are a scoped work reservation,
 # not dispatch/draw counts or a declared native attachment allocation.
 ops.extend((Operation(15,'Ambient',(),(),0),Operation(16,'AddLight',(),(),0),Operation(17,'PostMul2',('image',),(),0)))
 visits=add(*(mul(o.extent,o.extent) for o in ops if o.ordinal<15))
 unknown=('full-phase writer feedback panel and prior/current source target contents','complete seven actual tube geometry/attributes and material bindings (only source triangle bound known)','actual whole view and direct-branch geometry/light/pose/filter closure','historical target configuration, seed and presentation cadence','typed whole-view geometry/pose/material/camera parameter wire and actual metadata','actual public INIT/FRAM/SHDR/RSIG/descriptor/target-depth/source-materializer reservations','aggregate existing and candidate whole-film retained resources and pre-emission cap proof')
 # Explicit inert local-one-record arithmetic only: future actual metadata
 # unknown and therefore never qualifies complete PARM.
 fields=('local_checker_image',texture.TYPE,'init','none')
 return Plan(PROFILE,SCOPE,PIN,BASE,DESIGN,data['epoch'],owners,resources,tuple(ops),tri,corners,recipe_bytes,len(img['glows']),visits,fields,unknown,tube)


def sum_liveness(resources,ops):
 identities={r.identity:r for r in resources};require(len(identities)==len(resources) and len({r.storage_id for r in resources})==len(resources),'resource identity/alias')
 initialized=set();levels=set();last={r.identity:-1 for r in resources};peak=0;ledger=[]
 for index,o in enumerate(ops):
  require(o.ordinal==index and len(set(o.reads))==len(o.reads) and len(set(o.writes))==len(o.writes),'ordered operation/unique resource use')
  live={r.identity for r in resources if r.reserve_at<=index<=r.retire_after};require(set(o.reads+o.writes)<=live,'use outside live reservation')
  require(set(o.reads)<=initialized,'read before initialized')
  if 'image' in o.reads:require(levels==set(range(11)),'retained image incomplete before consumption')
  if 'image' in o.writes:
   require(o.image_level==len(levels) and 0<=o.image_level<11,'exact mip order');levels.add(o.image_level)
  else:require(o.image_level is None,'orphan image level')
  for r in o.reads+o.writes:last[r]=index
  initialized.update(o.writes);total=add(*(identities[k].bytes() for k in sorted(live)));peak=max(peak,total)
  ledger.append(dict(operation=index,live=sorted(live),known_bytes=total))
 require(all(r.retire_after==last[r.identity] and r.reserve_at==0 and r.owner=='image' for r in resources),'retirement after exact last use/known owner')
 return peak,ledger


def preflight(candidate,expected,*,complete=False):
 # Exact source closure pin is an independent expected-plan input, not a
 # caller-provided digest used to self-authorize. Rebuild before emission.
 require(candidate.profile==PROFILE and candidate.scope==SCOPE and candidate.source_sha256==PIN and candidate.base_sha==BASE and candidate.design_sha256==DESIGN,'wrong source/profile/scope')
 require(candidate.event==(352,416,B(352),B(416),238476,1175),'wrong source phase/clock')
 allowners={o.identity:o for o in candidate.source_owners};require(len(allowners)==5 and len(allowners)==len(candidate.source_owners),'missing/duplicate source owner')
 done=set();active=set()
 def visit(k):
  require(k in allowners and k not in active,'unknown/cyclic source dependency')
  if k in done:return
  active.add(k);o=allowners[k];require(o.view_occurrence==139820 and len(o.source_offsets)>0 and len(o.control_sha256)==64,'wrong actual view owner identity')
  for target in o.dependencies:visit(target)
  active.remove(k);done.add(k)
 for o in candidate.source_owners:visit(o.identity)
 peak,ledger=sum_liveness(candidate.resources,candidate.operations)
 require(candidate.geometry_triangles==52 and candidate.geometry_corners==104,'actual isolated wall cardinality')
 require(candidate.image_recipe_bytes==524 and candidate.image_glow_count==10 and candidate.image_pixel_visits==5592405,'actual known checker cost')
 require(candidate.local_parameter_fields==expected.local_parameter_fields,'unknown local metadata')
 parm=add(6,40,candidate.image_recipe_bytes,*(len(v.encode('utf-8')) for v in candidate.local_parameter_fields));require(parm<=nwp.MAX_SECTION_BYTES and 1<=nwp.MAX_RECORD_COUNT,'known inert local record bound')
 require(same_typed(candidate,expected) and canonical(asdict(candidate))==canonical(asdict(expected)),'stale or changed prospective source plan / noncanonical type or bytes')
 # Return a detached snapshot of authenticated expected facts; never expose
 # mutable nested ownership from the caller or expected plan.
 candidate=expected
 require(candidate.unknown_obligations,'missing unresolved production obligations')
 if complete:raise ValueError('FULL_PHASE_REFUSED: '+ '; '.join(candidate.unknown_obligations))
 return dict(scope=SCOPE,private_isolated_preflight=True,full_phase_admitted=False,geometry_quads=26,geometry_triangles=52,geometry_corners=104,geometry_placements=1,submitted_triangles_upper=156,source_material_submissions=['ambient_depth_test_write','one_unshadowed_additive_equal_depth_light','texture_postlight_mul2_equal_depth'],generated_source_shadow_phase_no_submission=True,checker_packet_bytes=candidate.image_recipe_bytes,checker_image_stage_count=15,checker_pixel_visits=candidate.image_pixel_visits,checker_glow_evaluations_upper=mul(candidate.image_glow_count,1024,1024),known_resources={r.identity:r.bytes() for r in candidate.resources},known_resource_peak_bytes=peak,known_resource_liveness=ledger,inert_local_parameter_record_bytes=parm,known_wire_cap_context=[nwp.MAX_SECTION_BYTES,nwp.MAX_LINKED_FILM_PARAMETER_BYTES],unknown_obligations=list(candidate.unknown_obligations),tube_witness=deepcopy(candidate.tube_demand_witness),manifest_sha256=digest(asdict(candidate)))


def verify_known(plan,data,receipt,project):
 # Rebuild authenticated source controls and exact expected plan immediately
 # before any stock consumer; a previously returned receipt is not a token
 # capable of widening a bound or substituting another data owner.
 expected_data=source_data(project)
 require(same_typed(data,expected_data) and canonical(data)==canonical(expected_data),'changed or noncanonical materialization source data')
 expected=build(expected_data,load_tube_witness());preflight(plan,expected);fresh=preflight(expected,expected)
 require(same_typed(receipt,fresh) and canonical(receipt)==canonical(fresh) and fresh['manifest_sha256']==digest(asdict(plan)),'stale or changed preflight receipt')
 # Use the fresh receipt and authenticated input, not mutable caller objects.
 plan=expected;data=expected_data;receipt=fresh
 # Isolated post-preflight exact stock readers/materialization only, no
 # shader source emission, pipeline assembly or native runtime operations.
 parsed=retained.assembly(data['wall'],version=2);faces=mesh.assembly_faces(parsed,triangle_limit=plan.geometry_triangles);ranges,tri=mesh.assembly_ranges(parsed,(433,),faces)
 require(len(faces)==26 and sum(len(f.positions) for _,_,f in faces)==104 and len(tri)==52 and len(ranges)==1 and ranges[0]['index_count']==156 and ranges[0]['source_pass']==0,'stock materialization disagrees with prospective geometry')
 pts=[mesh.srt(p,parsed['transform']) for _,_,f in faces for p in f.positions];bounds=[g(p[k] for p in pts) for k in range(3) for g in (min,max)]
 require(source.close(bounds,(-4,28,-1,0,-2,2)),'rigid source-local wall bounds')
 # Independent position-derived face chart control preserves original UVs
 # before the outer rebase and camera/view transform.
 max_uv_residual=0.
 for _,_,f in faces:
  for axis,lo,hi in ((0,5,6),(1,-4,28),(2,-2,2)):
   if all(abs(q[axis]-lo)<1e-5 for q in f.positions):sign=-1;break
   if all(abs(q[axis]-hi)<1e-5 for q in f.positions):sign=1;break
  else:raise ValueError('unknown source wall plane')
  for (x,y,z),uv in zip(f.positions,f.uv,strict=True):
   x,y,z=x*.2500000298023224,y*.2500000298023224+.5,z*.2500000298023224
   expected=[(sign*z,-y,0),(x,-sign*z,0),(-sign*x,-y,0)][axis]
   max_uv_residual=max(max_uv_residual,max(abs(a-b) for a,b in zip(uv,expected,strict=True)))
 require(max_uv_residual<1e-5,'source pre-scene UV chart mismatch')
 cam=retained.fixed_camera(data['camera'],version=2);require(source.close(cam['position'],(62,2.5,0)) and source.close(cam['default_light']['position'],(14.75,5,0)) and source.close(cam['projection_scale'],(.952,1.904)),'stock fixed camera/light control')
 program=texture.read(data['image']);payload=texture.payload(program,1,0);require(len(payload)==plan.image_recipe_bytes and texture.decode(payload)==(1,0,program),'stock RPI1 known payload cost mismatch')
 roles=list(texture.stage_roles(program));expected=['RetainedImageProgram'+o.name+'CS' for o in plan.operations[:15]]
 require([r[0] for r in roles]==expected and [r[1] for r in roles]==[o.extent**2 for o in plan.operations[:15]] and sum(r[1] for r in roles)==plan.image_pixel_visits,'stock image stage/visit mismatch')
 n,t,p,i=plan.local_parameter_fields;record=nwp.ParameterRecord(1,n,t,p,1,payload,timeline_interpolation=i);require(nwp.parameter_section_bytes([record])==receipt['inert_local_parameter_record_bytes'],'exact local one-record accounting mismatch')
 receipt.update(checker_packet_sha256=sha256(payload).hexdigest(),stock_materialization_bounds=bounds,stock_uv_max_residual=max_uv_residual,stock_geometry_range=ranges[0],stock_image_roles=roles,stock_image_local_owner=1)
 return receipt


def load_tube_witness():
 p=HERE.parent/'canal_tubes'/'source.receipt.json';raw=p.read_bytes();require(sha256(raw).hexdigest()=='e8bbb2e50bb775d9dcebb19251ede4edeaa81b569142b361a0204795f07b23d5','tube source receipt changed')
 v=json.loads(raw);require(v['max_triangles_all_seven']==14028 and v['conditional_seven_total']==9122 and len(v['tube_roles'])==7,'source tube bound receipt')
 return dict(receipt_sha256=sha256(raw).hexdigest(),unconditional_triangle_upper=v['max_triangles_all_seven'],conditional_triangle_upper=v['conditional_seven_total'],conditional_on='x86 signed seed wrap, original face index order and 200..804 aliased vertex-record range; no exact geometry or full route',not_reserved_in_isolated_slice=True)


def prove(project):
 data=source_data(project);plan=build(data,load_tube_witness());expected=build(source_data(project),load_tube_witness());receipt=preflight(plan,expected)
 receipt=verify_known(plan,data,receipt,project)
 try:preflight(plan,expected,complete=True)
 except ValueError as ex:require(str(ex).startswith('FULL_PHASE_REFUSED:'),'wrong full phase refusal');receipt['full_phase_refusal']=str(ex)
 else:raise ValueError('missing refusal')
 return asdict(plan),receipt

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('project',type=Path);p.add_argument('--write-manifest',type=Path);p.add_argument('--write-receipt',type=Path);a=p.parse_args();plan,receipt=prove(a.project)
 for path,which,value in ((a.write_manifest,'manifest.json',plan),(a.write_receipt,'source.receipt.json',receipt)):
  text=json.dumps(value,sort_keys=True,indent=2)+'\n'
  if path:
   with path.open('x',encoding='utf-8') as out:out.write(text)
  else:require(text==(HERE/which).read_text(encoding='utf-8'),'source plan/receipt differs')
 print(json.dumps({k:v for k,v in receipt.items() if k not in ('known_resource_liveness','stock_image_roles','unknown_obligations')},sort_keys=True))
