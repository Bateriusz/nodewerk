"""Actual checker wall stock assembly3/RGR1 geometry component, not view admission."""
from pathlib import Path
from hashlib import sha256
from copy import deepcopy
import argparse,json,math,struct,sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'owner_manifest'))
import source_manifest as manifest
from floor_torus import require
import nw06_static_group as group
import nw06_retained_geometry_wire as wire
import nw06_retained as retained
import nw06_retained_mesh as mesh
import nwp_retained_geometry_recipe as reader
import nwp_package as nwp

OWNER=10;RESOURCE=150;ORDINAL=0


def row_budget(plan):
 # Proven single source 6x1x1 box with one unique geometric SRT and one
 # UV-projection SRT. Exact current STATIC_GROUP directory schema only.
 require(plan.geometry_triangles==52 and plan.geometry_corners==104,'isolated source topology')
 counts=dict(Scale=2,Rotation=2,Translation=2,Extra=1,Primitive=1,Tessellation=1,FaceIndex=26,Corner=104,Step=1,Placement=1,TriangleFace=52,TriangleCorners=52,Assembly=1,RingIndex=1,Ring=0)
 budget=manifest.add(32,manifest.mul(8,len(counts)),*(manifest.mul(4,width,counts[name]) for name,_,width in wire.SECTIONS[wire.STATIC_GROUP]))
 require(set(counts)=={name for name,_,_ in wire.SECTIONS[wire.STATIC_GROUP]} and budget<=wire.MAX_BYTES,'exact isolated RGR1 preflight')
 return counts,budget


def parameter(packet):return nwp.ParameterRecord(RESOURCE,f'nw.buffer.init.{RESOURCE}',wire.TYPE,'initialization',len(packet)//4,packet)


def proof(project):
 data=manifest.source_data(project);plan=manifest.build(data,manifest.load_tube_witness());prior=manifest.preflight(plan,manifest.build(manifest.source_data(project),manifest.load_tube_witness()))
 # Budget before emitting packet/materializing local geometry. Existing
 # assembly3 accepts the exact same source topology/UV as assembly2.
 counts,budget=row_budget(plan)
 src=deepcopy(data['wall']);src['version']=3
 cooked=group.assembly(src);require(cooked['triangles']==52 and cooked['material']==433 and cooked['source_pass']==0 and len(cooked['prototypes'])==len(cooked['placements'])==1,'actual source static group')
 packet=group.payload(cooked,ORDINAL,OWNER);require(len(packet)==budget,'known RGR1 prospective byte cost mismatch')
 decoded=reader.decode(parameter(packet),static_group=True)
 require((decoded.owner,decoded.role,decoded.ordinal,decoded.resource)==(OWNER,wire.STATIC_GROUP,ORDINAL,RESOURCE) and {k:len(v) for k,v in decoded.tables.items()}==counts,'stock independent static group packet directory')
 raw2=retained.assembly(data['wall'],version=2);faces=mesh.assembly_faces(raw2,triangle_limit=52);_,triangles=mesh.assembly_ranges(raw2,(433,),faces)
 require(len(faces)==26 and len(triangles)==52 and list(decoded.tables['TriangleFace'])==[(a,b) for a,b,_ in triangles] and list(decoded.tables['TriangleCorners'])==[lanes for _,_,lanes in triangles],'exact source fan face/lane order')
 p=cooked['prototypes'][0];placement=cooked['placements'][0];allpts=[];position_error=uv_error=normal_error=0.
 # Independent original world-space geometric outward normal from original
 # assembly2 polygon cross, not static-group returned normal itself.
 def sub(a,b):return tuple(x-y for x,y in zip(a,b,strict=True))
 def cross(a,b):return tuple(a[j]*b[k]-a[k]*b[j] for j,k in ((1,2),(2,0),(0,1)))
 for index,(keys,(_,_,old)) in enumerate(zip(group.topology(p),faces,strict=True)):
  require(old.source_face==index and tuple(keys[0])==tuple(decoded.tables['Corner'][4*index+i] for i in range(4)),'stock lattice corner identity')
  pts,uvs,normals=group.evaluate_face(p,index,keys,placement['steps'],cooked['transform']);reference=[mesh.srt(v,raw2['transform']) for v in old.positions];allpts.extend(pts)
  n=cross(sub(reference[1],reference[0]),sub(reference[2],reference[0]));length=math.hypot(*n);n=tuple(x/length for x in n)
  for a,b,u,v,normal in zip(pts,reference,uvs,old.uv,normals,strict=True):
   position_error=max(position_error,max(abs(x-y) for x,y in zip(a,b,strict=True)))
   uv_error=max(uv_error,max(abs(x-y) for x,y in zip(u,v,strict=True)))
   normal_error=max(normal_error,max(abs(x-y) for x,y in zip(normal,n,strict=True)))
 require(position_error<.00001 and uv_error<.00001 and normal_error<.00001,'source position/normal/UV mismatch')
 radius=group.checked_radius(cooked);closed=max(math.hypot(*p) for p in allpts);require(radius==math.nextafter(closed,math.inf),'exact finite source-local radius')
 # Decoder rejects corrupted directory, lane, owner or nonfinite word.
 negative=[]
 for label,offset,value in (('zero owner',16,0),('bad directory',32,0),('wrong triangle lane',struct.unpack_from('<I',packet,32+8*11)[0]+4,4),('nonfinite SRT',struct.unpack_from('<I',packet,32)[0],0x7f800000)):
  bad=bytearray(packet);struct.pack_into('<I',bad,offset,value)
  try:reader.decode(parameter(bytes(bad)),static_group=True)
  except ValueError:negative.append(label)
  else:raise ValueError('reader accepted '+label)
 require(len(negative)==4,'all reader negatives')
 return dict(scope='isolated stock assembly3/RGR1 geometry component only',parent_manifest_sha256=prior['manifest_sha256'],source_group_sha256=manifest.digest(src),local_owner=OWNER,local_resource=RESOURCE,local_role=wire.STATIC_GROUP,local_ordinal=ORDINAL,stock_packet_bytes=budget,stock_packet_sha256=sha256(packet).hexdigest(),directory_rows=counts,source_triangles=52,source_corners=104,source_geometry_range=[433,0],source_local_radius=radius,position_residual=position_error,uv_residual=uv_error,normal_residual=normal_error,stock_reader_negatives=negative,component_parameter_cost=nwp.parameter_section_bytes([parameter(packet)]),complete_view_admitted=False)

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('project',type=Path);p.add_argument('--write-receipt',type=Path);a=p.parse_args();result=proof(a.project);text=json.dumps(result,sort_keys=True,indent=2)+'\n'
 if a.write_receipt:
  with a.write_receipt.open('x',encoding='utf-8') as out:out.write(text)
 else:require(text==(HERE/'source.receipt.json').read_text(encoding='utf-8'),'source group evidence mismatch')
 print(text)
