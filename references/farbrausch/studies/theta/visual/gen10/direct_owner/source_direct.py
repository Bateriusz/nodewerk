"""Private prospective DirectOwner: source projection, role and two stock wires only."""
from dataclasses import dataclass,asdict,replace
from copy import deepcopy
from pathlib import Path
from hashlib import sha256
import argparse,json,math,struct,sys

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/'owner_manifest'),str(HERE.parent/'checker_group')]
import source_manifest as m
import source_group as g
from floor_torus import PIN,parameters,floats,require
import nw06_retained_composition_layout as layout
import nw06_retained_layout as abi
import nw06_retained_geometry_recipe as geometry_recipe
from nw06_raster import rotation

BASE=m.BASE
DESIGN='fd5cde7885e87f605aad489dd62f0016bae54bf64195bcb3af0349634c104fe8'
UPSTREAM='8c8f82c2ae01133370e649bbc05916e7aceecadd'
SCOPE='private-isolated-direct-owner-not-renderable'
GEOMETRY_RECEIPT='e242ae2f9832b500166d4b6ffc5e6242c65882c568512656e29ccbb0e27c75df'
MANIFEST_RECEIPT='59b355406b2cb70d64a7f22ca36d84c4c8dc2864e9458d1472c78984f0c2ccda'
MANIFEST_CANON='aa3a26acb43a03dc992b74d782675548e3d48c6cf751a8394dbe76c8196bd21d'
GEOMETRY_PACKET='e9329350361ffd3bb8a5542146a641c0e18f48f5e4897964679ab9b3e0ed5870'
IMAGE_PACKET='10acd61b774d378b8fb1461ca4b0b7df0c688751b53410aae4588ef6cc9f5581'
LOCAL_OWNER=10
LOCAL_GEOMETRY=150
LOCAL_IMAGE=160

@dataclass(frozen=True)
class Sidecar:
 role:str
 owner:int
 resource:int
 ordinal:int
 payload_type:str
 source_control_sha256:str
 prior_packet_sha256:str
 bytes:int

@dataclass(frozen=True)
class View:
 occurrence:int
 source_event:tuple
 position:tuple
 rotation_turns:tuple
 raw_zoom:tuple
 source_aspect:float
 center:tuple
 near:float
 stored_far:float
 perspective_q:float
 conditional_aperture:tuple
 alternate_neutral_aperture:tuple
 source_constant_shift:bool
 d3d12_pixel_center_correction:bool
 target_configuration:str

@dataclass(frozen=True)
class Material:
 ident:int
 pass_number:int
 source_offset:int
 base_flags:int
 multi_flags:int
 sampler_flags:int
 source_tex0_combiner:int
 ambient_rgb:tuple
 diffuse_rgb:tuple
 post_rgb:tuple
 role_order:tuple
 source_alpha_operands:tuple
 historical_target_alpha:str

@dataclass(frozen=True)
class Point:
 source_offset:int
 position:tuple
 rgb:tuple
 gain:float
 distance:float
 shadow:bool

@dataclass(frozen=True)
class DirectOwner:
 scope:str
 source_sha256:str
 upstream_source:str
 base_sha:str
 design_sha256:str
 source_manifest_sha256:str
 manifest_receipt_sha256:str
 geometry_receipt_sha256:str
 owner:int
 components:tuple
 view:View
 material:Material
 light:Point
 geometry_triangles:int
 geometry_corners:int
 image_stages:int
 image_pixel_visits:int
 known_component_bytes:tuple
 unresolved:tuple


def load_pin(path,sha):
 raw=path.read_bytes();require(sha256(raw).hexdigest()==sha,'prior approved source receipt changed');return json.loads(raw)


def authentic(project):
 data=m.source_data(project)
 prior=m.build(data,m.load_tube_witness());prior_expected=m.build(m.source_data(project),m.load_tube_witness())
 previous=m.preflight(prior,prior_expected)
 require(previous['manifest_sha256']==MANIFEST_CANON,'previous approved source-manifest identity')
 im=load_pin(HERE.parent/'owner_manifest'/'source.receipt.json',MANIFEST_RECEIPT)
 geo=load_pin(HERE.parent/'checker_group'/'source.receipt.json',GEOMETRY_RECEIPT)
 require(im['manifest_sha256']==MANIFEST_CANON and im['checker_packet_sha256']==IMAGE_PACKET and geo['parent_manifest_sha256']==MANIFEST_CANON and geo['stock_packet_sha256']==GEOMETRY_PACKET and not im['full_phase_admitted'] and not geo['complete_view_admitted'],'exact independent scoped prior component evidence')
 raw=project.read_bytes();require(sha256(raw).hexdigest()==PIN,'original visual source identity')
 return data,prior,previous,im,geo,raw


def build(auth):
 data,prior,previous,im,geo,raw=auth
 counts,geo_bytes=g.row_budget(prior);require(geo_bytes==geo['stock_packet_bytes']==3424 and previous['checker_packet_bytes']==524,'prior source prospective component costs')
 # Material source fields are not inferred from generic stock layout.
 words=data['material'][2]
 require(words[0:8]==(0,0,0,0,3,0,0,0) and words[8:21]==(0,0,0,16,0,0,0,0,0,0,0,0,0) and words[48:54]==(15,0,0,1107296256,0xffffffff,0xff000000),'source material11 flags, sampler, combiner, diffuse/ambient')
 v=parameters(raw,139820,0xf0)[2];require(v[:3]==(0,3,0xff000000) and v[11:13]==(0,0) and v[13]==v[14] and not v[1]&0x1000,'actual source fixed viewport controls')
 cam=data['camera'];light=cam['default_light'];src=data['light'][2]
 require(src[:3]==(0,0,0) and src[6:8]==(0,0) and parameters(raw,162472,0xb0)[2]==(0,),'actual unshadowed source light/wall')
 # Aspect2 and perspective q1 are pinned upstream source semantics, not
 # inferred from target dimensions. Tool-class0 aperture is conditional.
 view=View(139820,prior.event,tuple(cam['position']),tuple(cam['rotation_turns']),tuple(floats(v[13:15])),2.0,tuple(floats(v[11:13])),cam['near'],cam['far'],1.0,(1024,512),(640,480),True,True,'unknown historical setup; neutral conditional source-tool aperture only')
 require(view.near==.125 and view.stored_far==4096. and tuple(x*f for x,f in zip(view.raw_zoom,(1.,view.source_aspect),strict=True))==tuple(cam['projection_scale']),'independent source camera operands')
 material=Material(433,0,54136,words[0],words[48],words[4],words[11],tuple(c/255 for c in m.source.rgba(words[53])[:3]),tuple(c/255 for c in m.source.rgba(words[52])[:3]),(1.,1.,1.),('ambient_depth_test_write','one_unshadowed_additive_equal_depth_light','texture_postlight_mul2_equal_depth'),('ZERO','ZERO','HALF'),'unknown actual target format/copy/blend alpha; no RGB output or historical alpha claim')
 pt=Point(162604,tuple(light['position']),tuple(light['rgb']),light['gain'],light['range'],False)
 components=(Sidecar('geometry',LOCAL_OWNER,LOCAL_GEOMETRY,0,g.wire.TYPE,geo['source_group_sha256'],GEOMETRY_PACKET,geo_bytes),Sidecar('image',LOCAL_OWNER,LOCAL_IMAGE,0,m.texture.TYPE,m.digest(data['image']),IMAGE_PACKET,prior.image_recipe_bytes))
 # Count known isolated component sizes before packet materialization or
 # inert layout plan. Old existing draw shape is NOT a new view ABI.
 words_old=m.add(32,12,8,16,8,1,m.mul(3,32));require(words_old==173,'old layout shape arithmetic')
 costs=(('RGR1 local geometry packet',geo_bytes),('RPI1 local image packet',prior.image_recipe_bytes),('old-layout vertex shape',m.mul(52,3,32)),('old-layout index shape',m.mul(52,3,4)),('known image scratch plus mips',previous['known_resource_peak_bytes']),('old-layout attenuation shape',m.mul(32,32,32,4)),('old-layout inert table shape',m.mul(words_old,4)),('old-layout argument shape',m.mul(3,20)))
 missing=prior.unknown_obligations+('actual source-view historical alpha/target format and copy behavior','actual full light/attenuation/sampler/fog/culling and D3D9/D3D12 raster equivalence','new direct-view public wire/owner/actual descriptor/root metadata and source-emission budget')
 return DirectOwner(SCOPE,PIN,UPSTREAM,BASE,DESIGN,MANIFEST_CANON,MANIFEST_RECEIPT,GEOMETRY_RECEIPT,LOCAL_OWNER,components,view,material,pt,prior.geometry_triangles,prior.geometry_corners,15,prior.image_pixel_visits,costs,missing)


def relocation(plan,pairs):
 require(type(pairs)is tuple and all(type(p)is tuple and len(p)==2 and all(type(x)is int and 0<x<=0xffffffff for x in p) for p in pairs),'strict local relocation pairs')
 d=dict(pairs);ids={plan.owner,*(o.resource for o in plan.components)}
 require(len(d)==len(pairs)==len(ids) and set(d)==ids and len(set(d.values()))==len(ids),'exact live local owner/resource bijection')
 return d


def _validate(candidate,expected,request):
 require(m.same_typed(candidate,expected) and m.canonical(asdict(candidate))==m.canonical(asdict(expected)),'changed/noncanonical DirectOwner source plan')
 plan=expected
 require(type(request)is str and request in ('private-proof','complete-phase','public-emission','history'), 'unknown authority request')
 require(plan.scope==SCOPE and plan.unresolved,'source scope and missing obligations')
 if request!='private-proof':raise ValueError('REFUSED_'+request.upper()+': '+ '; '.join(plan.unresolved))
 require(plan.owner==LOCAL_OWNER and len(plan.components)==2 and {c.role for c in plan.components}=={'geometry','image'} and all(c.owner==plan.owner and c.ordinal==0 for c in plan.components) and len({c.resource for c in plan.components})==2,'local source component ownership')
 require(plan.geometry_triangles==52 and plan.geometry_corners==104 and plan.image_stages==15 and plan.image_pixel_visits==5592405,'actual known source component scope')
 require(m.add(*(v for _,v in plan.known_component_bytes))==22511008,'known sum only; no complete live memory reservation')
 old_words=m.add(32,12,8,16,8,1,m.mul(3,32));require(old_words==173 and old_words<=layout.MAX_WORDS,'old inert shape budget')
 require(plan.material.historical_target_alpha.startswith('unknown') and plan.view.target_configuration.startswith('unknown') and not plan.light.shadow,'unresolved historical target and real no-shadow source')
 return dict(private_proof_allowed=True,public_emission_admitted=False,full_phase_admitted=False,history_admitted=False,source_plan_sha256=m.digest(asdict(plan)),source_geometry_triangles=52,source_geometry_corners=104,source_draw_triangle_upper=156,old_shape_words=old_words,known_sizes=dict(plan.known_component_bytes),known_component_sum_not_liveness=m.add(*(v for _,v in plan.known_component_bytes)),unresolved=list(plan.unresolved),source_alpha_operands=list(plan.material.source_alpha_operands),historical_target_alpha=plan.material.historical_target_alpha)


def preflight(candidate,project,*,request='private-proof'):
 return _validate(candidate,build(authentic(project)),request)


def F(x):return struct.unpack('<f',struct.pack('<f',x))[0]


def staged_clip(view,world,aperture,*,finite=False,wrong_aspect=None,omit_source=False,omit_pixel=False):
 # CPU scalar control of source law and existing D3D12 source-window
 # compensation, NOT GPU/HLSL generation or a historical frame.
 w,h=aperture;rows=rotation(view.rotation_turns);relative=tuple(F(x-y) for x,y in zip(world,view.position,strict=True))
 def dot(a,b):
  p=[F(x*y) for x,y in zip(a,b,strict=True)];return F(F(p[0]+p[1])+p[2])
 x,y,z=(dot(relative,row) for row in rows);sx,sy=view.raw_zoom;aspect=view.source_aspect if wrong_aspect is None else wrong_aspect
 scaled=(F(x*sx),F(y*F(sy*aspect)));center=(F(z*view.center[0]),F(z*view.center[1]));shifted=tuple(F(a+b) for a,b in zip(scaled,center,strict=True))
 source_shift=(0.,0.) if omit_source or not view.source_constant_shift else (-1/w,1/h);source_xy=tuple(F(a+F(b)) for a,b in zip(shifted,source_shift,strict=True))
 q=F(view.stored_far/(view.stored_far-view.near)) if finite else view.perspective_q;depth=F(F(q*z)-F(q*view.near))
 pixel=(0.,0.) if omit_pixel or not view.d3d12_pixel_center_correction else (F(z/w),F(-z/h));adjusted=tuple(F(a+b) for a,b in zip(source_xy,pixel,strict=True))
 return (x,y,z),(*source_xy,depth,z),(*adjusted,depth,z)


def source_reference(view,world,aperture):
 # Independent exact quarter-turn camera law and double source algebra.
 w,h=aperture;a,b,c=world;ex,ey,ez=view.position;x,y,z=c-ez,b-ey,ex-a
 xx=x*view.raw_zoom[0]+z*view.center[0]-1/w;yy=y*view.raw_zoom[1]*view.source_aspect+z*view.center[1]+1/h
 return (x,y,z),(xx,yy,z-view.near,z),(xx+z/w,yy-z/h,z-view.near,z)


def to_pixel(clip,extent):
 x,y,_,w=clip;return ((x/w+1)*extent[0]/2,(1-y/w)*extent[1]/2)


def project_controls(view,points):
 require(len(points)==104,'actual original wall corners')
 clip_error=0.;shift_error=0.;depths=[]
 for extent in (view.conditional_aperture,view.alternate_neutral_aperture):
  for p in points:
   staged=staged_clip(view,p,extent);reference=source_reference(view,p,extent);depths.append(staged[0][2]);require(staged[0][2]>view.near,'actual source wall corners forward')
   clip_error=max(clip_error,max(abs(x-y) for a,b in zip(staged,reference,strict=True) for x,y in zip(a,b,strict=True)))
   old=to_pixel(staged[1],extent);new=to_pixel(staged[2],extent);shift_error=max(shift_error,max(abs(n-o-.5) for n,o in zip(new,old,strict=True)))
 require(clip_error<1e-5 and shift_error<.0001,'explicit source clip/pixel-center comparison')
 eye=view.position;probe=(eye[0]-8.,eye[1]+2.,eye[2]+2.);extent=view.alternate_neutral_aperture
 normal=staged_clip(view,probe,extent);negative={}
 for key,args in (('finite_depth',dict(finite=True)),('viewport_ratio_as_source_aspect',dict(wrong_aspect=extent[0]/extent[1])),('omitted_source_shift',dict(omit_source=True)),('omitted_d3d12_pixel_shift',dict(omit_pixel=True))):
  wrong=staged_clip(view,probe,extent,**args);difference=max(abs(x-y) for a,b in zip(normal,wrong,strict=True) for x,y in zip(a,b,strict=True));require(difference>0.00001,'inactive projection negative');negative[key]=difference
 edge=[]
 for z in (.0625,.125,1.,2048.,4096.,-1.):
  p=(eye[0]-z,eye[1],eye[2]);actual=staged_clip(view,p,extent)[1];require(actual[2]==F(z-view.near) and actual[3]==z,'source near/depth law');edge.append(dict(view_depth=z,clip_depth=actual[2],clip_w=actual[3]))
 require(edge[0]['clip_depth']<0 and edge[1]['clip_depth']==0 and edge[-1]['clip_w']<0,'near/behind controls')
 return dict(actual_source_corners=len(points),apertures=[list(view.conditional_aperture),list(view.alternate_neutral_aperture)],independent_max_clip_residual=clip_error,d3d12_pixel_offset_residual=shift_error,source_forward_depth_range=[min(depths),max(depths)],projection_negatives=negative,synthetic_depth_controls=edge)


def component_association(plan,records,resource_pairs=None):
 roles={o.role:o for o in plan.components};require(set(roles)=={'geometry','image'},'expected two live typed source roles')
 geometry,image=roles['geometry'],roles['image']
 ids={plan.owner:plan.owner,geometry.resource:geometry.resource,image.resource:image.resource}
 if resource_pairs is not None:ids=relocation(plan,resource_pairs)
 geo_resource=ids[geometry.resource];image_resource=ids[image.resource];owner=ids[plan.owner]
 require(type(records)is dict and all(type(k)is int for k in records) and set(records)=={geo_resource,image_resource},'exact typed local resource roster')
 for rid,component in ((geo_resource,geometry),(image_resource,image)):
  row=records[rid];require(type(row)is tuple and len(row)==2 and type(row[0])is str and row[0]==component.payload_type and type(row[1])is bytes and len(row[1])==component.bytes,'wrong typed local sidecar record')
 geo_packet=records[geo_resource][1];img_packet=records[image_resource][1]
 param=m.nwp.ParameterRecord(geo_resource,f'nw.buffer.init.{geo_resource}',g.wire.TYPE,'initialization',len(geo_packet)//4,geo_packet)
 geo=g.reader.decode(param,static_group=True,composition_owner=g.reader.CompositionOwner(owner,1));img_owner,ordinal,program=m.texture.decode(img_packet)
 require((geo.owner,geo.resource,geo.ordinal,geo.role)==(owner,geo_resource,geometry.ordinal,g.wire.STATIC_GROUP) and (img_owner,ordinal)==(owner,image.ordinal) and geo_resource!=image_resource and geo_resource!=owner and image_resource!=owner,'wrong component association')
 require(len(geo.tables['TriangleFace'])==plan.geometry_triangles and len(geo.tables['Corner'])==plan.geometry_corners and program.extent==(1024,1024),'actual component extent/cardinality')
 return geo,program


def verify_known(project,candidate,supplied_data,receipt):
 auth=authentic(project);expected=build(auth)
 require(m.same_typed(supplied_data,auth[0]) and m.canonical(supplied_data)==m.canonical(auth[0]),'changed/noncanonical source data at stock entry')
 _validate(candidate,expected,'private-proof');fresh=_validate(expected,expected,'private-proof')
 require(m.same_typed(receipt,fresh) and m.canonical(receipt)==m.canonical(fresh) and fresh['source_plan_sha256']==m.digest(asdict(expected)),'stale/changed DirectOwner preflight receipt')
 # Use rederived authentic objects, no caller alias or ambient registry.
 plan=expected;data=auth[0];receipt=fresh
 # First local packet materialization only after complete private preflight.
 independent=g.proof(project);require(m.canonical(independent)==m.canonical(auth[4]),'prior checker-group receipt readback mismatch')
 src=deepcopy(data['wall']);src['version']=3;cooked=g.group.assembly(src);geom=g.group.payload(cooked,0,LOCAL_OWNER)
 program=m.texture.read(data['image']);original_image=m.texture.payload(program,1,0)
 require(sha256(geom).hexdigest()==GEOMETRY_PACKET and sha256(original_image).hexdigest()==IMAGE_PACKET,'exact source sidecar prior packet mismatch')
 image=m.texture.relocate(original_image,{1:LOCAL_OWNER});decoded,decoded_image=component_association(plan,{LOCAL_GEOMETRY:(g.wire.TYPE,geom),LOCAL_IMAGE:(m.texture.TYPE,image)})
 require(decoded_image==program and len(geom)==plan.components[0].bytes and len(image)==plan.components[1].bytes,'exact local geometry/image bytes')
 pairs=((LOCAL_OWNER,20),(LOCAL_GEOMETRY,250),(LOCAL_IMAGE,260));mapping=relocation(plan,pairs)
 geom2=geometry_recipe.relocate(geom,mapping);image2=m.texture.relocate(image,mapping);decoded2,program2=component_association(plan,{mapping[LOCAL_GEOMETRY]:(g.wire.TYPE,geom2),mapping[LOCAL_IMAGE]:(m.texture.TYPE,image2)},pairs)
 require(program2==program and {k:list(v) for k,v in decoded.tables.items()}=={k:list(v) for k,v in decoded2.tables.items()},'local component relocation changed payload semantics')
 inverse={v:k for k,v in mapping.items()};require(geometry_recipe.relocate(geom2,inverse)==geom and m.texture.relocate(image2,inverse)==image,'local component roundtrip relocation')
 # Independent actual source corner evaluator after prior reader validation.
 p=cooked['prototypes'][0];placement=cooked['placements'][0];points=[]
 for index,keys in enumerate(g.group.topology(p)):
  pts,_,_=g.group.evaluate_face(p,index,keys,placement['steps'],cooked['transform']);points.extend(pts)
 projection=project_controls(plan.view,points)
 # This existing inert planner understands roles/counts only; its source
 # reader still denies RPI1, so do not encode, lower, emit roots/descriptors.
 material=layout.Material(433,layout.LIT,0,layout.ANISO4,layout.BACK,plan.material.ambient_rgb,plan.material.post_rgb)
 old=layout.plan((layout.Geometry(52,433,0,1,1,1),),((1024,1024,1),),(material,),(layout.Batch(0,0,(0,),False),),1,1,0)
 roles=[row[abi.ROLE] for row in old.draws];require(old.header[2]==receipt['old_shape_words'] and old.header[14:18]==(52,1,52,156) and roles==[abi.AMBIENT_ROLE,abi.LIGHT_ROLE,abi.POST_ROLE] and old.header[12:14]==(0,0),'stock inert planner differs from independent source roles')
 receipt.update(local_association=dict(owner=LOCAL_OWNER,geometry_resource=LOCAL_GEOMETRY,image_resource=LOCAL_IMAGE,ordinal=0,geometry_sha256=sha256(geom).hexdigest(),image_reassociated_sha256=sha256(image).hexdigest(),image_original_sha256=IMAGE_PACKET,relocation_pairs=pairs,relocated_geometry_sha256=sha256(geom2).hexdigest(),relocated_image_sha256=sha256(image2).hexdigest()),source_projection=projection,old_inert_shape_header=list(old.header),old_inert_roles=roles)
 return deepcopy(receipt)


def prove(project):
 auth=authentic(project);plan=build(auth);receipt=preflight(plan,project);result=verify_known(project,plan,auth[0],receipt)
 refusals={}
 for request in ('complete-phase','public-emission','history'):
  try:preflight(plan,project,request=request)
  except ValueError as ex:require(str(ex).startswith('REFUSED_'+request.upper()),'incorrect authority refusal');refusals[request]=str(ex)
  else:raise ValueError('missing refusal')
 result['authority_refusals']=refusals
 return asdict(plan),result

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('project',type=Path);p.add_argument('--write-plan',type=Path);p.add_argument('--write-receipt',type=Path);a=p.parse_args();plan,receipt=prove(a.project)
 for out,name,value in ((a.write_plan,'plan.json',plan),(a.write_receipt,'source.receipt.json',receipt)):
  text=json.dumps(value,sort_keys=True,indent=2)+'\n'
  if out:
   with out.open('x',encoding='utf-8') as f:f.write(text)
  else:require(text==(HERE/name).read_text(encoding='utf-8'),'source DirectOwner exact evidence mismatch')
 print(json.dumps({k:v for k,v in receipt.items() if k not in ('authority_refusals','unresolved')},sort_keys=True))
