"""Re-derive one full-duration silent Crossing study; source phase from CANONICAL Buzz file only."""
from pathlib import Path
import struct,hashlib,sys,json,argparse
from collections import defaultdict
NAMES={'debris_9241.k':('c325456c7fd64acc471aae210107ad9aaa168f01',1),'debris_9241_c.k':('8d1b57b9aa7469464fd70a02102df126871fd39a',0)}
F=lambda x:struct.unpack('<f',struct.pack('<I',x))[0]
def need(v,s):
 if not v:raise ValueError(s)
def source(b,name):
 sha,buzz=NAMES[name];need(hashlib.sha1(f'blob {len(b)}\0'.encode()+b).hexdigest()==sha,'source')
 pos=24
 def read(n):
  nonlocal pos
  v=struct.unpack_from('<'+'I'*n,b,pos);pos+=4*n;return v
 def st():
  nonlocal pos
  n,=read(1);need(n<=16384,'text size');s=b[pos:pos+n].decode('latin1');pos+=4*((n+3)//4);return s
 ec,pc,oc,_=read(4);read(4);by=defaultdict(list);names=defaultdict(list);ops=[]
 for _ in range(pc):read(8);st();st();st()
 for i in range(oc):
  h=read(13);nm=st();conv=h[6];links=[st() for _ in range(conv>>12&15)];raw=read(conv&255)
  for _ in range(h[9]+(conv>>20&7)):st()
  for _ in range(h[10]):
   a=read(8);k=a[5];v=st() if k==4 else read({0:0,1:4,2:1,3:1,5:0,6:2,7:2}[k])
  ops.append((h,nm,links,raw))
  if not h[11]:by[h[5],h[7],h[3]].append(i);names[nm].append(i)
 rows=[]
 for _ in range(ec):row=read(12);a=st();read(9);st();e=read(3);rows.append((row,a,e))
 for _ in range(pc):
  for _ in range(read(1)[0]):
   _,n,_,_=read(4);st()
   for _ in range(n):k,_=read(2);read(k*2)
 need(read(1)==(0xdeadbeef,),'begin payloads')
 for i,(h,*_) in enumerate(ops):
  if i==7308:blob=b[pos:pos+h[12]]
  pos+=4*((h[12]+3)//4)
 need(read(1)==(0xdeadbeef,),'end payloads');md=read(16);need(F(md[4])==196 and md[9]==buzz,'source clock metadata')
 def children(i):
  h=ops[i][0];res=[]
  for j in by[h[5],h[7],h[3]-1]:
   o=ops[j][0]
   if o[2]>=h[2]+h[4] or o[2]+o[4]<=h[2]:continue
   if o[8]:
    c=children(j)
    if not c:continue
    j=c[0]
   res.append(j)
  return sorted(res,key=lambda j:ops[j][0][2])+[j for z in ops[i][2] if z for j in names[z]]
 live=set();todo=[666]
 while todo:
  n=todo.pop()
  if n not in live:live.add(n);todo+=children(n)
 need([(i,r[0][0]) for i,r in enumerate(rows) if not r[0][10] and r[0][1]<240*65536 and r[0][2]>224*65536 and r[0][0] in live]==[(99,7339),(134,10452)],'active root')
 row,nm,end=rows[99];need(row[:3]==(7339,224<<16,240<<16) and nm=='cam.crossing.01' and end==(0,1065353216,0),'event 99')
 for path in ([7339,7335,7328,7310,7595,7594,7576,7563,7549,7586,7577,7567,7541,32679,32674,32672,32668,32662,32654,32642,32630,32618,32601,32584,32569,32550,32532],[7335,7314,7308],[7594,7584,13497],[7594,7582],[7328,7312],[7328,7313]):
  for i,j in zip(path,path[1:]):need(j in children(i),'edge '+str((i,j)))
 return blob,{k:ops[k][3] for k in (7576,7563,7567,7314,7312,7582,7335,7313)}
def construct(ph,repo):
 blob,data=ph;fl=lambda i:[F(x) for x in data[i]];rgb=lambda w:[((w>>s)&255)/255 for s in (16,8,0)];chart=lambda v:[-v[0]/32,v[1]/32,v[2]/32]
 need(fl(7576)==[1,1,1,0,0,0,158,0,0] and fl(7563)[1:]==[1.5,1.5,1.5,0,0,0,0,0,0] and data[7567][9]==2 and fl(7567)[:9]==[1,1,1,0,0,0,-70.75,0,0],'outer geometry')
 need(data[7314][0]==35 and len(blob)==172 and struct.unpack_from('<4I',blob)==(3,3,1,0),'spline')
 keys=[]
 for j in range(3):
  _,t,x,y,z,rx,ry,rz,lens=struct.unpack_from('<I8f',blob,64+j*36);keys.append([t,chart((x,y,z)),[rx,ry,rz],lens])
 tm=repo/'references/farbrausch/studies/debris/bridge-opnv/bridge-opnv.nwgraph';text=tm.read_text()
 get=lambda k:json.loads(json.loads(next(v[len('  param '+k+' '):] for v in text.splitlines() if v.startswith('  param '+k+' '))))
 s,pr=get('scene'),get('production');tick=lambda beat:-(-(beat*8*1687*48000)//44100);td=tick(240)-tick(224)
 s['duration_ticks']=td;s['cameras'][0]['id']='camera_7335';shot=s['cameras'][0]['shots'][0];shot.update(id='source_event99',position=keys[0][1],target=[keys[0][1][0],keys[0][1][1],keys[0][1][2]+1],end_tick=td)
 pr['camera_optics'].update(keys=keys,phase=[0,1,td],layers=[dict(mode=35,frequency=fl(7314)[10:13],amplitude=fl(7314)[4:7]),dict(mode=1,frequency=[0,0,0],amplitude=[0,0,0])])
 proto=next(x for x in s['objects'] if x['id']=='deck_32532_0');selected=[]
 for repeat in range(2):
  for strip in range(3):
   center=(-9.375-70.75*repeat,17.375,5.625*(strip-1));world=(158+1.5*center[0],1.5*center[1],1.5*center[2])
   selected.append(dict(id=f'crossing_deck_{repeat}_{strip}',geometry=proto['geometry'],material=proto['material'],transform=dict(position=chart(world),scale=[1.5]*3)))
 s['objects']=selected+[x for x in s['objects'] if x['id'].startswith('road_')];s['lights']=[]
 for i in [7312,7582]:
  fs=fl(i);w=data[i];s['lights'].append(dict(id=f'point_{i}',type='point',color=rgb(w[8]),range=fs[10]/32,intensity=fs[9],position=chart(fs[3:6])))
 pr['point_shadow_casters']['lights']=['point_7312'];pr['rendering']['miss_radiance']=rgb(data[7335][2]);ambient=rgb(data[7313][0])
 for mat in s['materials']:mat['emission']=[a*c for a,c in zip(ambient,mat['base_color'])]
 def setv(text,key,v):return '\n'.join('  param '+key+' '+json.dumps(json.dumps(v,sort_keys=True,separators=(',',':'))) if x.startswith('  param '+key+' ') else x for x in text.split('\n'))
 return setv(setv(text,'scene',s),'production',pr)
if __name__=='__main__':
 a=argparse.ArgumentParser();a.add_argument('source',type=Path);a.add_argument('repo',type=Path);ns=a.parse_args();a,b=(source((ns.source/n).read_bytes(),n) for n in NAMES);need(a==b,'source subset');print(construct(a,ns.repo),end='')
