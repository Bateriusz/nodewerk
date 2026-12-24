"""Event31 actual source closed joint supports, with prior opaque deck untouched."""
from pathlib import Path
import math,json,sys
from hashlib import sha256
root='references/farbrausch/studies/debris'
BASE='a1456bd828dc8120b83f2907e6724baff71ce0b4fdf31424487d7c3720ede2d0'
def read(raw,key):
 p='  param '+key+' ';return json.loads(json.loads(next(v[len(p):] for v in raw.splitlines() if v.startswith(p))))
def authority(repo,inputs):
 src=(repo/root/'event82-town/event82.py').read_bytes();assert sha256(src).hexdigest()=='46ca9d231fb28606221f1fff1d83346415a51e3822cafa1dc349af2ee692539a'
 s=src.decode();ns={};exec(s[:s.index('    active=[(i,r[0])')]+'    return ops,rows,child,live\n',ns);F=ns['F'];out=[]
 prefix=(7711,7702,7691,7666,8110,8100,8096,8111,8101,8095,13525,13524,13520,13517,13511,32356,32341,32311,32679,32674,32672,32667,32663,32655,32646,32634,32620,32604,32585,32571)
 tail=(32272,32267,32261,32214,32193,32184,32173,32162,32148,32139)
 routes=[(*prefix,32552+i,32533+i,32521+i,*tail) for i in range(5)]+[(32148,32513),(7711,7702,7691,7664),(7711,7702,7691,7665)]
 ids=set().union(*routes)
 for name in ns['NAMES']:
  ops,rows,child,live=ns['authority']((inputs/name).read_bytes(),name)
  assert [i for i,(r,_,_) in enumerate(rows) if r[0] in live and not r[10] and r[1]<224<<16 and r[2]>208<<16]==[31,117,127]
  assert all(y in child(x) and not ops[x][0][10] for path in routes for x,y in zip(path,path[1:]))
  f=lambda k:tuple(map(F,ops[k][3]))
  assert ops[32139][0][0]==0x81 and ops[32139][3][:4]==(1,1,1,7) and f(32139)[4:]==(.5,1,.25,0,0,0,0,0,0)
  assert all(ops[k][0][0]==0x89 and ops[k][3][-2:]==(5,5) for k in (32193,32184,32173,32162,*range(32533,32538)))
  assert all(ops[k][0][0]==0x1 for k in range(32521,32526))
  # 32533...32537 are the source references of 32272; 32521...32525
  # must be checked rather than assuming separate shapes.
  assert ops[32585][3][9:]==ops[32646][3][9:]==(2,0,0,0,0,0,0,0)
  assert f(32585)[:9]==(1,1,1,0,.5,0,0,0,0) and f(32646)[:9]==(1,1,1,0,0,0,0,0,12)
  assert f(32604)==(0,1,1,1,0,0,0,-9.375,0,0) and f(32634)==(0,1,1,1,0,0,0,0,0,-6)
  assert f(13517)==(0,1.25,1.25,1.25,0,0,0,0,0,0) and f(13520)==(1,1,1,0,0,0,54,-.125,-100)
  assert ops[7664][3][6]==2 and ops[32513][0][0]==0xd3
  out.append({k:ops[k][3] for k in ids})
 assert out[0]==out[1]
 return out[0],F

def make(repo,inputs,base):
 w,F=authority(repo,inputs);raw=base.read_text();assert sha256(raw.encode()).hexdigest()==BASE
 sc,pr=read(raw,'scene'),read(raw,'production');assert len(sc['objects'])==7
 f=lambda k:tuple(map(F,w[k]));added=[];shapes={}
 # Actual quarter-turn and half-turn source supports are axial permutations.
 # Compare true source corners in the checker, no fitted proxy.
 for k in range(32552,32557):
  scale=f(k)[1:4];turn=f(k)[4:7];trans=f(k)[7:10]
  assert turn[0] in (0,.25) and turn[1]==.25 and turn[2]==0
  center=(0,.5*scale[1],0);half=(.25*scale[0],.5*scale[1],.125*scale[2])
  if turn[0]:center=(center[0],-center[2],center[1]);half=(half[0],half[2],half[1])
  center=(center[2],center[1],-center[0]);half=(half[2],half[1],half[0])
  center=tuple(v+a for v,a in zip(center,trans));shapes[f'joint31_{k}']=[v*1.25/32 for v in half]
  for i in range(2):
   for j in range(2):
    x,y,z=center
    if i:x,z=-x,-z
    x-=9.375;z+=-6+12*j
    p=(-(1.25*x+54)/32,(1.25*y-.125)/32,(1.25*z-100)/32)
    added.append(dict(id=f'joint31_{k}_{i}_{j}',geometry=f'joint31_{k}',material='metal_32513',transform=dict(position=p)))
 assert len(added)==20;sc['objects']+=added
 rgb=lambda w:[(w>>s&255)/255 for s in (16,8,0)];ambient=rgb(w[7665][0]);clr=(.53,.50,.46)
 sc['materials'].append(dict(id='metal_32513',base_color=[*clr,1],roughness=.8,specular=.06,metallic=.2,emission=[v*a for v,a in zip(clr,ambient)]))
 enc=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
 text='\n'.join('  param scene '+enc(sc) if x.startswith('  param scene ') else '  input geometry joint31_bank_04.out' if x=='  input geometry shapes.out' else x for x in raw.split('\n'))
 extra=''
 for i,(name,h) in enumerate(shapes.items()):
  extra+=f'node {name} nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+' '.join(map(str,h))+'\n'
  left='shapes' if not i else f'joint31_bank_{i-1:02d}'
  extra+=f'node joint31_bank_{i:02d} nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a {left}.out\n  input b {name}.out\n'
 return text.replace('node image ',extra+'node image ',1)
if __name__=='__main__':
 from argparse import ArgumentParser
 p=ArgumentParser()
 for arg in ('repo','inputs','base','out'):p.add_argument('--'+arg,type=Path,required=True)
 a=p.parse_args();a.out.write_text(make(a.repo,a.inputs,a.base))
