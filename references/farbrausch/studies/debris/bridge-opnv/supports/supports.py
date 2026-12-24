"""Event31 actual source additional static bridge support components."""
from pathlib import Path
import math,json,sys
from hashlib import sha256
root='references/farbrausch/studies/debris'
BASE='7fbeecf12174f21d741495b4b65471224aee2f575561ac6bcac429715b6e5d14'
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'joints'));import joints
def authority(repo,inputs):
 src=(repo/root/'event82-town/event82.py').read_bytes();assert sha256(src).hexdigest()=='46ca9d231fb28606221f1fff1d83346415a51e3822cafa1dc349af2ee692539a'
 s=src.decode();ns={};exec(s[:s.index('    active=[(i,r[0])')]+'    return ops,rows,child,live\n',ns);F=ns['F'];out=[]
 prefix=(7711,7702,7691,7666,8110,8100,8096,8111,8101,8095,13525,13524,13520,13517,13511,32356,32341,32311,32679,32674,32672,32667,32663,32655,32647,32635)
 tail=(32272,32267,32261,32214,32193,32184,32173,32162,32148,32139)
 routes=[(*prefix,32623,32608,32591,*tail),(*prefix,32622,32607,32590,*tail),(*prefix,32624,32609,32269,32263,32255,32241,32233,32226,*tail),(32148,32513),(32233,32514)]
 ids=set().union(*routes)
 for name in ns['NAMES']:
  ops,rows,child,live=ns['authority']((inputs/name).read_bytes(),name)
  assert [i for i,(r,_,_) in enumerate(rows) if r[0] in live and not r[10] and r[1]<224<<16 and r[2]>208<<16]==[31,117,127]
  assert all(y in child(x) and not ops[x][0][10] for path in routes for x,y in zip(path,path[1:]))
  assert all(ops[k][0][0]==0x89 and ops[k][3][-2:]==(5,5) for k in (32193,32184,32173,32162,32608,32607,32241))
  assert ops[32139][0][0]==0x81 and ops[32139][3][:4]==(1,1,1,7)
  out.append({k:ops[k][3] for k in ids})
 assert out[0]==out[1]
 return out[0],F

def make(repo,inputs,base):
 w,F=authority(repo,inputs);raw=base.read_text();assert sha256(raw.encode()).hexdigest()==BASE
 sc,pr=joints.read(raw,'scene'),joints.read(raw,'production');f=lambda k:tuple(map(F,w[k]));added=[];shapes={}
 for k in (32623,32622,32255):
  scale,turn,move=f(k)[1:4],f(k)[4:7],f(k)[7:10];assert turn[0]==.25 and turn[1]==0 and turn[2] in (0,.25)
  center=(0,.5*scale[1],0);half=(.25*scale[0],.5*scale[1],.125*scale[2])
  center=(center[0],-center[2],center[1]);half=(half[0],half[2],half[1])
  if turn[2]:center=(-center[1],center[0],center[2]);half=(half[1],half[0],half[2])
  center=tuple(v+a for v,a in zip(center,move))
  if k==32255:center=tuple(v+a for v,a in zip(center,f(32624)[7:10]))
  p=(-(1.25*center[0]+54)/32,(1.25*center[1]-.125)/32,(1.25*center[2]-100)/32)
  name=f'joint31more_{k}';shapes[name]=[v*1.25/32 for v in half]
  added.append(dict(id=name,geometry=name,material='metal_32514' if k==32255 else 'metal_32513',transform=dict(position=p)))
 sc['objects']+=added
 enc=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
 text='\n'.join('  param scene '+enc(sc) if x.startswith('  param scene ') else '  input geometry joint31more_bank_02.out' if x=='  input geometry joint31_bank_04.out' else x for x in raw.split('\n'))
 extra=''
 for i,(name,h) in enumerate(shapes.items()):
  extra+=f'node {name} nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+' '.join(map(str,h))+'\n'
  left='joint31_bank_04' if not i else f'joint31more_bank_{i-1:02d}'
  extra+=f'node joint31more_bank_{i:02d} nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a {left}.out\n  input b {name}.out\n'
 return text.replace('node image ',extra+'node image ',1)
if __name__=='__main__':
 from argparse import ArgumentParser
 p=ArgumentParser()
 for arg in ('repo','inputs','base','out'):p.add_argument('--'+arg,type=Path,required=True)
 a=p.parse_args();a.out.write_text(make(a.repo,a.inputs,a.base))
