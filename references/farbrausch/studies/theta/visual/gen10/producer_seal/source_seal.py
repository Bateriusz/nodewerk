"""Dormant private source-specialization transcript; never a public renderer/compiled receipt."""
from dataclasses import dataclass,asdict,replace
from copy import deepcopy
from pathlib import Path
from hashlib import sha256
import argparse,ast,json,math,struct,sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'direct_owner'))
import source_direct as d
import nw06_retained_pose_bank as pose
import nw06_retained_image_program as image
import nw06_static_group_shader as geom_shader

DESIGN='e6d44712067e6ff9485a8ad4bd73e054aa7631212af1e2889af0d5574e1629e0'
POSE_SHA='9a672d035df2c10501e42f9eab871eb9481f6fef5caa152a49e86a8830f081ea'
PREVIOUS='c62b71316173f6a645cf9e246571697dcbe3f1f15e542aa73476f2e4c8b56c5a'
LOCAL=(10,150,160,172,170) # owner, geometry recipe, image recipe, pose recipe, pose result
RELOCATED=(20,250,260,272,270)
DURATION=1335653
LIMIT=1<<20
STOCK_PREIMAGES='538c84e4cf652518b5ef2d849ff01b318e7f8a143c5ce055e9796a8d225bbea1'
HELPER_PINS={'source_direct.py':'ce91ad3a1774a64e3bf9cfd858618b94588d991ed3925f40029126a2d4296de6','source_manifest.py':'c754458e97fc29c525e7e6893ee2a2361f115b58c7dfee6192ed89f7c08d0e43','source_group.py':'270ed9b70e0b4f1a901db167661b02e6f6075f0e89ce8550cdfd594bf33a8fff','source_inputs.py':'171c674b3e7e99d6b2a0a30945a045a66b25bdcd984d3879e8a00658c8490c20'}
require=d.require
canonical=d.m.canonical

def H(raw):return sha256(raw).hexdigest()

def same(a,b):return d.m.same_typed(a,b)

@dataclass(frozen=True)
class Packet:
 role:str
 resource:int
 kind:str
 data:bytes

@dataclass(frozen=True)
class Role:
 ordinal:int
 name:str
 entry:str
 group:int
 groups:int
 live:int
 bindings:tuple
 source:str

@dataclass(frozen=True)
class Seal:
 scope:str
 source:bytes
 ids:tuple
 controls:bytes
 preimages:tuple
 packets:tuple
 roles:tuple


def signed_zero(x):return x==0. and struct.pack('<f',x)==b'\0\0\0\x80'

def finite_controls(value):
 if type(value) is float:require(math.isfinite(value) and not signed_zero(value),'nonfinite/negative-zero control')
 elif isinstance(value,(tuple,list)):
  for x in value:finite_controls(x)
 elif type(value) is dict:
  for x in value.values():finite_controls(x)


def pose_raw(view):
 def axes(values):return {k:[[0.,v],[1.,v]] for k,v in zip('xyz',values,strict=True)}
 identity=list(pose.IDENTITY_SRT)
 return dict(clock=dict(numerator=1,denominator=1,remainder=0,offset=0,span=1<<21),position=axes(view.position),rotation_turns=axes(view.rotation_turns),position_term=None,models=[dict(parent=identity.copy(),parent_gain=[0.]*3,step=identity.copy(),step_gain=[0.]*3,count=1,inner=identity.copy(),translation_term=None)])


def projection(view):return (view.near,(view.raw_zoom[0],d.F(view.raw_zoom[1]*view.source_aspect)),view.center)


def fixed_controls(bank,view,points):
 require(bank.duration==DURATION and same(bank.clock,dict(numerator=1,denominator=1,remainder=0,offset=0,span=1<<21)), 'fixed neutral clock')
 require(len(bank.positions)==len(bank.turns)==3 and not bank.jump and bank.gain==0. and bank.cycles==0 and bank.rows==2 and len(bank.models)==1,'fixed two-row pose only')
 for t,x in zip((*bank.positions,*bank.turns),(*view.position,*view.rotation_turns),strict=True):
  require(same(t.keys,((0.,x),(1.,x))),'six exact constant tracks');finite_controls(t.keys)
 model=bank.models[0];require(same(model,pose.Model(pose.IDENTITY_SRT,(0.,)*3,pose.IDENTITY_SRT,(0.,)*3,1,pose.IDENTITY_SRT,0,0.,0.)),'exact identity model')
 finite_controls(asdict(model));finite_controls(bank.projection)
 require(same(bank.projection,projection(view)),'projection near/effective zoom/center mismatch')
 require(all(math.isfinite(x) and not signed_zero(x) for x in (*view.raw_zoom,view.source_aspect,view.stored_far,view.near)) and view.stored_far>view.near,'source/table far/raw camera policy')
 # Independent actual fixed quarter-turn source law. Only this rotation is
 # claimed by this bounded original-source proof; no arbitrary camera admission.
 require(view.rotation_turns==(0.,.75,0.) and len(points)==104,'original fixed camera and complete source corners')
 depths=[];residual=0.
 for point in points:
  staged=d.staged_clip(view,point,view.conditional_aperture)[0]
  ref=d.source_reference(view,point,view.conditional_aperture)[0]
  require(all(math.isfinite(v) for v in staged) and view.near<=staged[2]<=view.stored_far,'fixed view outside near/far hull')
  residual=max(residual,max(abs(a-b) for a,b in zip(staged,ref,strict=True)));depths.append(staged[2])
 # Fixed tracks and identity model establish all ticks; boundary/interior controls.
 rows=tuple(pose.evaluate(bank,0));require(len(rows)==2,'two evaluated rows')
 for tick in (1,DURATION//2,DURATION-1,DURATION):require(same(tuple(pose.evaluate(bank,tick)),rows),'constant pose evaluation')
 require(rows[0].translation==view.position and rows[1].translation==(0.,0.,0.) and rows[1].rows==((1.,0.,0.),(0.,1.,0.),(0.,0.,1.)),'evaluated camera and identity model values')
 row_error=0.
 for point in points:
  relative=tuple(a-b for a,b in zip(point,rows[0].translation,strict=True));actual=tuple(sum(x*y for x,y in zip(relative,r,strict=True)) for r in rows[0].rows)
  reference=d.source_reference(view,point,view.conditional_aperture)[0];row_error=max(row_error,max(abs(x-y) for x,y in zip(actual,reference,strict=True)))
 require(residual<1e-5 and row_error<1e-5,'source fixed independent camera residual')
 return dict(pose_row_corner_residual=row_error,depth_range=[min(depths),max(depths)],corner_residual=residual,ticks=[0,1,DURATION//2,DURATION-1,DURATION],camera_position=list(view.position))


def preimages():
 # Conservative transitive static local imports of the actual stock generators,
 # including function-local imports. This fingerprints source, not a compiler.
 root=Path(pose.__file__).resolve().parent;todo=['nw06_retained_pose_bank','nw06_retained_image_program','nw06_static_group_shader','nw06_static_group','nw06_retained_geometry_recipe','nwp_retained_geometry_recipe'];seen={}
 while todo:
  name=todo.pop()
  if name in seen:continue
  path=root/(name+'.py')
  if not path.is_file():continue
  raw=path.read_bytes();seen[name]=H(raw)
  for node in ast.walk(ast.parse(raw)):
   names=[x.name for x in node.names] if isinstance(node,ast.Import) else [node.module] if isinstance(node,ast.ImportFrom) else []
   todo.extend(x for x in names if x and x.startswith(('nw','nwp')) and '.' not in x and x not in seen)
  require(len(seen)<512,'transitive Python source fingerprint bound')
 return tuple(sorted(seen.items()))


def pinned_preimages():
 stock=preimages();require(H(canonical(stock))==STOCK_PREIMAGES,'unpinned stock generator/reader preimages')
 helpers={Path(x.__file__).name:H(Path(x.__file__).read_bytes()) for x in (d,d.m,d.g,d.m.source)}
 require(helpers==HELPER_PINS,'unpinned previously approved source helpers')
 return tuple(sorted((*stock,*helpers.items())))

def authored(project):
 auth=d.authentic(project);plan=d.build(auth);d._validate(plan,plan,'private-proof')
 prior=d.load_pin(HERE.parent/'direct_owner'/'source.receipt.json',PREVIOUS)
 require(prior['source_plan_sha256']==d.m.digest(asdict(plan)),'prior direct owner identity')
 data=auth[0];wall=deepcopy(data['wall']);wall['version']=3
 cooked=d.g.group.assembly(wall);proto=cooked['prototypes'][0];placement=cooked['placements'][0];points=[]
 for i,k in enumerate(d.g.group.topology(proto)):
  pts,_,_=d.g.group.evaluate_face(proto,i,k,placement['steps'],cooked['transform']);points.extend(pts)
 original_image=image.read(data['image']);original_pose=pose.read(pose_raw(plan.view),DURATION,projection(plan.view))
 geometry=d.g.group.payload(cooked,0,LOCAL[0]);require(H(geometry)==d.GEOMETRY_PACKET,'source geometry packet')
 require(H(image.payload(original_image,1,0))==d.IMAGE_PACKET,'source image packet')
 require(H(pose.payload(original_pose,LOCAL[0],LOCAL[4]))==POSE_SHA,'source pose packet')
 return data,plan,cooked,tuple(points),geometry,original_image,original_pose


def contract(plan,bank,program,points):
 require(program.extent==(1024,1024) and len(program.glows)==10 and program.repeat and program.repeat.count==2 and program.repeat.fade==0xffffffff and program.final_affine is None and all(x.wrap==0 for x in program.glows),'narrow exact first image shape')
 finite_controls(asdict(program))
 return fixed_controls(bank,plan.view,points)


def roles(bank,program):
 # Prospective source specialization only; no new family/roots/descriptors.
 schedule=tuple(image.schedule(program));roster=tuple(image.stage_roles(program));require(len(schedule)==len(roster)==15,'15 image stages')
 out=[Role(0,'geometry','RetainedStaticGroupCS',64,3,156,('stock RGR1 t0','stock table t1','vertices u0','indices u1'),geom_shader.kernel())]
 for i,(stage,((op,a,b),(entry,live))) in enumerate(zip(image.stages(program),zip(schedule,roster,strict=True),strict=True)):
  require(stage.entry==entry and stage.threads==live and stage.slots==(6,7,8),'stock image stage roster')
  out.append(Role(i+1,op,entry,64,(live+63)//64,live,('root u6/u7/u8',str(a),str(b)),stage.source))
 out.append(Role(16,'pose',pose.ENTRY,1,1,1,('clock cbv0','pose recipe t0','pose result u0'),pose.shader(bank)))
 require(sum(len(x.source.encode()) for x in out)<LIMIT and all(len(x.source.encode())<LIMIT for x in out),'bounded private source transcript')
 require(sum(x.groups for x in out[1:-1])==87384 and sum(x.groups*x.group for x in out[1:-1])==5592576 and sum(x.live for x in out[1:-1])==5592405,'exact padded image launch budget')
 return tuple(out)


def packets(ids,geometry,program,bank):
 owner,g,i,p,result=ids
 return (Packet('geometry',g,d.g.wire.TYPE,d.geometry_recipe.relocate(geometry,{LOCAL[0]:owner})),Packet('image',i,image.TYPE,image.payload(program,owner,0)),Packet('pose',p,pose.TYPE,pose.payload(bank,owner,result)))


def decode(records,ids):
 require(type(ids)is tuple and len(ids)==5 and all(type(x)is int and 0<x<=0xffffffff for x in ids) and len(set(ids))==5,'strict owner/resource bijection')
 owner,g,i,p,result=ids
 require(type(records)is tuple and len(records)==3 and all(type(x)is Packet and type(x.data)is bytes for x in records),'strict immutable packet roster')
 expected=(('geometry',g,d.g.wire.TYPE,3424),('image',i,image.TYPE,524),('pose',p,pose.TYPE,356))
 require(same(tuple((x.role,x.resource,x.kind,len(x.data)) for x in records),expected),'exact packet shape')
 geo=records[0];record=d.m.nwp.ParameterRecord(g,f'nw.buffer.init.{g}',geo.kind,'initialization',len(geo.data)//4,geo.data)
 decoded=d.g.reader.decode(record,static_group=True,composition_owner=d.g.reader.CompositionOwner(owner,1))
 require((decoded.owner,decoded.resource,decoded.ordinal,decoded.role)==(owner,g,0,d.g.wire.STATIC_GROUP),'geometry association')
 require(d.geometry_recipe.pack(decoded.role,decoded.ordinal,decoded.owner,{k:tuple(v) for k,v in decoded.tables.items()})==geo.data,'geometry independent canonical recode')
 io,ordinal,program=image.decode(records[1].data);po,pr,bank=pose.decode(records[2].data)
 require((io,ordinal,po,pr)==(owner,0,owner,result),'image/pose association')
 require(image.payload(program,io,ordinal)==records[1].data and pose.payload(bank,po,pr)==records[2].data,'image/pose canonical recode')
 return decoded,program,bank


def build(project,ids=LOCAL):
 require(ids in (LOCAL,RELOCATED) and same(ids,LOCAL if ids==LOCAL else RELOCATED),'known private association')
 pins=pinned_preimages();data,plan,_,points,geo,program,bank=authored(project);contract(plan,bank,program,points)
 p=packets(ids,geo,program,bank);_,decoded_program,decoded_bank=decode(p,ids)
 require(same(program,decoded_program) and same(bank,decoded_bank),'decoded controls differ from actual authored source')
 contract(plan,decoded_bank,decoded_program,points)
 original=roles(bank,program);rebuilt=roles(decoded_bank,decoded_program)
 require(same(original,rebuilt),'source vs packet-derived specialization bytes')
 controls=canonical(dict(view=asdict(plan.view),material=asdict(plan.material),light=asdict(plan.light),clock=bank.clock,projection=bank.projection))
 return Seal('private-uncompiled-stock-specialization',canonical(data),ids,controls,pins,p,rebuilt)


def receipt(seal):
 r=dict(scope=seal.scope,design_sha256=DESIGN,source_project_sha256=d.PIN,source_snapshot_sha256=H(seal.source),source_table_controls_sha256=H(seal.controls),ids=list(seal.ids),generator_preimages=list(map(list,seal.preimages)),packets=[dict(role=x.role,resource=x.resource,type=x.kind,bytes=len(x.data),sha256=H(x.data)) for x in seal.packets],roles=[dict(ordinal=x.ordinal,name=x.name,entry=x.entry,group=x.group,groups=x.groups,live=x.live,bindings=list(x.bindings),source_bytes=len(x.source.encode()),source_sha256=H(x.source.encode())) for x in seal.roles],compiled_provenance='REFUSED: no trusted actual compiler artifact',public_execution='REFUSED: no trusted compiled artifact or public runtime/custody qualification',history='REFUSED',whole_phase='REFUSED')
 r['seal_sha256']=H(canonical(r));return r


def _consume(expected):
 # Pure, terminal detached evidence only. No compiler, export, package or GPU.
 return deepcopy(receipt(expected))


def verify(project,candidate,supplied_data,supplied_receipt,*,request='private-proof'):
 require(type(request)is str and request=='private-proof','REFUSED: only private uncompiled proof is admitted')
 # Validate authentic data before stock source generation; then rebuild the
 # trusted producer transcript and compare supplied immutable bytes exactly.
 pinned_preimages();data=d.authentic(project)[0];require(same(supplied_data,data) and canonical(supplied_data)==canonical(data),'changed/noncanonical supplied source')
 require(type(candidate)is Seal and same(candidate.ids,LOCAL),'unknown local candidate')
 fresh=build(project);require(same(candidate,fresh),'stale/mismatched packet/source specialization pair')
 expected=receipt(fresh);require(same(supplied_receipt,expected) and canonical(supplied_receipt)==canonical(expected),'stale/forged private receipt')
 return _consume(fresh)


def relocate(project,candidate,supplied_data,supplied_receipt):
 verify(project,candidate,supplied_data,supplied_receipt)
 # Fresh source-owned destination, not a caller-supplied relocation/receipt.
 original=build(project);dest=build(project,RELOCATED);mapping=dict(zip(LOCAL,RELOCATED,strict=True));inv={v:k for k,v in mapping.items()}
 for a,b,fn in zip(original.packets,dest.packets,(d.geometry_recipe.relocate,image.relocate,pose.relocate),strict=True):
  require(fn(a.data,mapping)==b.data and fn(b.data,inv)==a.data,'numeric payload changed by relocation')
 require(same(original.roles,dest.roles),'source specialization changed under exact private association')
 return deepcopy(receipt(dest))


def independent_witness(project):
 data,plan,_,points,_,program,bank=authored(project);source=contract(plan,bank,program,points)
 # Actual first original Glow is a white rectangle over black/opaque base;
 # pixel (256,256) lies in its zero-distance half-size rectangle. This is
 # the first Glow operation only, not the entire final image or GPU image.
 first=program.glows[0];raw=data['image']['glows'][0]
 require(raw['rgba8']==[255]*4 and first.color==0xffffffff and first.alpha==1. and raw['wrap']==0 and program.base==0xff000000,'source first Glow original control')
 for x,c,h in zip((256,256),raw['center'],raw['half_size'],strict=True):require(abs(x-c*1024)<h*1024,'actual first glow center sample')
 def zero_distance(word):
  target=tuple((((word>>(8*i))&255)<<7)|(((word>>(8*i))&255)>>1) for i in range(4));before=(0,0,0,32767);t=32767;inv=1
  return tuple(2*((s*inv>>16)+(q*t>>16)) for s,q in zip(before,target,strict=True))
 white=zero_distance(first.color);red=zero_distance(0xff0000ff)
 require(white==(32766,32766,32766,32766) and red==(32766,0,0,32766),'independent first Glow source pixel')
 changed_pose=pose.read(pose_raw(replace(plan.view,position=(61.,2.5,0.))),DURATION,projection(plan.view));edited_image=replace(program,glows=(replace(first,color=0xff0000ff),*program.glows[1:]))
 old_pose=pose.shader(bank);new_pose=pose.shader(changed_pose);old_img=tuple(image.stages(program));new_img=tuple(image.stages(edited_image))
 edited_view=replace(plan.view,position=(61.,2.5,0.)); require(fixed_controls(changed_pose,edited_view,points)['depth_range']==[33.,65.],'edited pose has distinct actual hull, not original')
 require(len(pose.payload(changed_pose,10,170))==356 and old_pose!=new_pose and len(image.payload(edited_image,10,0))==524 and len(old_img)==len(new_img)==15 and old_img[0].source!=new_img[0].source and all(a.source==b.source for a,b in zip(old_img[1:],new_img[1:],strict=True)),'authentic same-shape changed specialized source')
 require('return asfloat(0x42780000u);' in old_pose and 'return asfloat(0x42740000u);' in new_pose and 'uint4(32767u,32767u,32767u,32767u)' in old_img[0].source and 'uint4(32767u,0u,0u,32767u)' in new_img[0].source,'actual specialized literals')
 source.update(raw_zoom=list(plan.view.raw_zoom),source_aspect=plan.view.source_aspect,stored_far=plan.view.stored_far,pose_projection=[bank.projection[0],list(bank.projection[1]),list(bank.projection[2])],first_glow_pixel=[256,256],original_first_glow_rgba15=list(white),edited_first_glow_rgba15=list(red),edited_camera_x=61.,edited_pose_source_sha256=H(new_pose.encode()),edited_first_glow_source_sha256=H(new_img[0].source.encode()))
 return source


def prove(project):
 data=d.authentic(project)[0];seal=build(project);original=verify(project,seal,data,receipt(seal));destination=relocate(project,seal,data,receipt(seal))
 return dict(original=original,relocated=destination,independent=independent_witness(project))

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('project',type=Path);p.add_argument('--write',type=Path);a=p.parse_args();result=prove(a.project);raw=json.dumps(result,sort_keys=True,indent=2)+'\n'
 if a.write:
  with a.write.open('x') as out:out.write(raw)
 else:require(raw==(HERE/'source.receipt.json').read_text(),'exact private specialization receipt changed')
 print(H(raw.encode()),result['original']['seal_sha256'],result['relocated']['seal_sha256'])
