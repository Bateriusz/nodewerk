"""Pin actual three-branch Gen10 tetra texture demand; not a merged image."""
from hashlib import sha256
from pathlib import Path
import argparse,struct,json,sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"late"))
from floor_torus import PIN,parameters,floats,require
import nw06_retained_image_program as texture
import nw06_multipart as multipart


def derive(path):
 raw=path.read_bytes();require(sha256(raw).hexdigest()==PIN,'original pin')
 def h(o):return struct.unpack_from('<13I',raw,o)
 def op(o,c):require(h(o)[0]==c and not h(o)[10],('source operand',o));return parameters(raw,o,c)
 def edge(a,b):
  x,y,w,p=h(a)[2:6];u,v,z,q=h(b)[2:6];require(p==q and v==y+1 and max(x,u)<min(x+w,u+z),('source edge',a,b));return x
 def rgba(w):return [(w>>k)&255 for k in (16,8,0,24)]
 require(op(22016,0x24)[2]==(0,) and op(22776,2)[0]=='tex.BWTetra','exact source saturated ADD/store');edge(22016,22776)
 name,links,_=op(25856,0xd0);require(name=='mat.BWTetra' and links==['tex.BWTetra']+['']*6 and op(154964,0x96)[1:]==([name],(0,0)),'material binding')
 branches=[];order=[]
 for base,glow,affine in ((17816,19688,20788),(17884,19788,20876),(19620,20688,None)):
  edge(base,glow);end=glow
  width,height,color=op(base,0x21)[2];require((width,height,color)==(10,10,0xff000000),'3 independent black base1024')
  v=op(glow,0x39)[2];require(v[10]==0,'source glow mode');g=dict(center=floats(v[:2]),radius=floats(v[2:4]),half_size=floats(v[4:6]),rgba8=rgba(v[6]),alpha=floats(v[7:8])[0],power=floats(v[8:9])[0],wrap=v[9])
  a=None
  if affine:
   edge(glow,affine);end=affine;w=op(affine,0x2c)[2];require(w[-1]==0,'source affine extent mode');a=[*floats(w[:5]),w[5]]
  order.append(edge(end,22016));branches.append(dict(width=1<<width,height=1<<height,base_rgba8=rgba(color),glows=[g],transform_mul=None,final_affine=a))
 require(order==sorted(order) and [a['glows'][0]['wrap'] for a in branches]==[0,0,1],'exact branch order and wrap')
 return dict(source_material='mat.BWTetra',source_store='tex.BWTetra',merge_mode=0,branches=branches)


def prove(asset):
 receipt=[]
 for i,b in enumerate(asset['branches']):
  prog=texture.read(b);packed=texture.payload(prog,1,i);require(texture.decode(packed)==(1,i,prog),'individual RPI1 round trip')
  roles=list(texture.stage_roles(prog));stages=list(texture.stages(prog));require([(s.entry,s.threads) for s in stages]==roles,'stock branch stage/role mismatch')
  require([r[0] for r in roles]==['RetainedImageProgramGlowCS']+(['RetainedImageProgramAffineCS'] if i<2 else [])+['RetainedImageProgramStoreCS']+['RetainedImageProgramMipCS']*10,'exact individual stock branch schedule')
  receipt.append(dict(branch=i,rpi1_bytes=len(packed),sha256=sha256(packed).hexdigest(),stages=len(stages),wrap_centers=len(tuple(texture._glow_centers(prog.glows[0])))))
  if i<2:
   control=texture.read(dict(b,final_affine=None));require(not any('AffineCS' in role for role,_ in texture.stage_roles(control)) and len(stages)==len(list(texture.stages(control)))+1,'affine negative did not remove actual source stage')
  else:
   g=dict(b['glows'][0],wrap=0);control=texture.read(dict(b,glows=[g]));require(len(tuple(texture._glow_centers(control.glows[0])))==1 and stages[0].source!=list(texture.stages(control))[0].source,'wrapped glow removal must change actual generated brush')
 # Actual historical merge is three full 1024² branches in packed15 BEFORE
 # storage/mip. The per-branch stock recipes do not implement that merge.
 # Existing multipart v2 lacks wrap fields and allows at most two branches;
 # even the two ordinary rotated source branches exceed its scratch limit.
 old=[]
 for b in asset['branches']:
  g=dict(b['glows'][0]);g.pop('wrap')
  old.append(dict(base_rgba8=b['base_rgba8'],rectangles=[g],transforms=[b['final_affine']] if b['final_affine'] is not None else []))
 negatives=[]
 for branches in (old,old[:2]):
  candidate=dict(width=1024,height=1024,branches=branches,blur=[0,0],transforms=[])
  try:multipart.image_recipe(candidate,'2.0.0')
  except ValueError as ex:negatives.append(str(ex))
  else:raise ValueError('unsupported combined source recipe unexpectedly admitted')
 require('image branches' in negatives[0] and 'parallel scratch' in negatives[1],('unexpected stock merge refusals',negatives))
 # RPI1 has no merge operation, and its strict reader will reject it.
 try:texture.read(dict(asset['branches'][0],merge=asset['branches']))
 except ValueError as ex:negatives.append(str(ex))
 else:raise ValueError('unexpected image bank merge acceptance')
 return dict(branch_receipts=receipt,combined_merge_status='not admitted',stock_refusals=negatives,source_input_pixels=3*1024**2,source_packed15_logical_bytes=3*1024**2*8)

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('project',type=Path);parser.add_argument('--write',type=Path);a=parser.parse_args()
 asset=derive(a.project);result=prove(asset)
 if a.write:
  with a.write.open('x',encoding='utf-8') as out:out.write(json.dumps(asset,sort_keys=True,indent=2)+'\n')
 else:require(json.loads((HERE/'bw_tetra.source.json').read_text(encoding='utf-8'))==asset,'checked-in source branch operands changed')
 print(json.dumps(result,sort_keys=True))
