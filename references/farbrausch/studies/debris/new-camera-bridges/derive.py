"""Derive an editable subset of Event 156 from the two pinned author projects."""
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
  if i==745:blob=b[pos:pos+h[12]]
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
 active=[(i,r[0][0]) for i,r in enumerate(rows)
         if not r[0][10] and r[0][1] < (360<<16) and r[0][2] > (336<<16) and r[0][0] in live]
 need(active==[(156,749),(157,10453),(160,7718)],'bare root timeline')
 row,name,end=rows[156]
 need(row[:3]==(749,336<<16,360<<16) and name=='cam.new.01' and end==(0,0x3f800000,0),'event 156')
 paths=((749,748,747,745),
        (748,746,744,742,729),(742,730),
        (746,743,737,13497),
        (743,740,726,325,324,320,301,19116,19079,19063,19236,19234),
        (19234,19214,19182,19927),(19234,19213,19181,19961),
        (743,735,724,721,719,32356,32341,32311,32679,32674,32672,32668,
         32662,32654,32642,32630,32618,32601,32584,32569,32550,32532))
 for path in paths:
  for i,j in zip(path,path[1:]):need(j in children(i),'effective edge '+str((i,j)))
 expected=((19214,(19853,19860,19856,19859,19857,19858)),
           (19213,(19945,19935,19937,19936,19934)))
 for root,primitives in expected:
  todo=[root]; selected=set()
  while todo:
   i=todo.pop()
   if i not in selected:selected.add(i);todo.extend(children(i))
  need(all(i in selected for i in primitives),'selected house primitives')
 return blob,{i:ops[i][3] for i in (748,747,744,729,730,740,320,19214,19213,735,724,721,32532,32630)}

def construct(physical,repo):
 blob,data=physical
 fl=lambda i:tuple(map(F,data[i]))
 chart=lambda p:(-p[0]/32,p[1]/32,p[2]/32)
 rgb=lambda w:[((w>>s)&255)/255 for s in (16,8,0)]
 identity=(1,1,1,0,0,0)
 need(fl(740)==identity+(0,0,72) and fl(320)==identity+(12,.125,0),'Southcentral placement')
 need(fl(19214)==identity+(-5,0,3) and fl(19213)==identity+(-7,0,0),'house occurrences')
 need(fl(735)==identity+(330,-.125,-100) and data[724][0]==0 and fl(724)[1:]==(1.5,1.25,1.25,0,0,0,0,0,0),'bridge transform')
 need(fl(721)[:9]==identity+(-122.75,0,0) and data[721][9:]==(2,0,0,0,0,0,0,0),'bridge instancing')
 need(data[747][0]==35 and fl(747)[4:7]==(F(0x3c03126d),0,0) and fl(747)[10:13]==(8.75,0,0),'active shaker')
 need(len(blob)==136 and struct.unpack_from('<4I',blob)==(2,3,1,0),'Euler camera spline')
 need(fl(748)[9:11]==(4096,.125) and data[748][0:2]==(0,3),'viewport fields')
 keys=[]
 for j in range(2):
  _,t,x,y,z,rx,ry,rz,lens=struct.unpack_from('<I8f',blob,64+j*36)
  keys.append([t,chart((x,y,z)),[rx,ry,rz],lens])
 tick=lambda beat:-(-(beat*8*1687*48000)//44100)
 start,stop=tick(336),tick(360);duration=stop-start
 root=repo/'references/farbrausch/studies/debris'
 base=root/'sound-07-tail/sound-07-tail.nwgraph';old=(root/'bridge-opnv/bridge-opnv.nwgraph').read_bytes()
 body=base.read_bytes()
 need(hashlib.sha256(body).hexdigest()=='1d64b867faa063553549ee2c7412069537a163c5c24a53a32ce7f2f1321793eb','two proven house recipes')
 need(hashlib.sha256(old).hexdigest()=='a1456bd828dc8120b83f2907e6724baff71ce0b4fdf31424487d7c3720ede2d0','proven bridge recipe')
 text=body.decode();old=old.decode()
 def param(t,k):
  return json.loads(json.loads(next(v[len('  param '+k+' '):] for v in t.splitlines() if v.startswith('  param '+k+' '))))
 s,pr=param(text,'scene'),param(text,'production')
 s['duration_ticks']=duration
 s['bounds']['minimum'][0]=-11
 s['bounds']['maximum'][1]=3
 s['cameras'][0]['id']='camera_748'
 eye=keys[0][1];shot=s['cameras'][0]['shots'][0]
 shot.update(id='source_event156',position=eye,target=[eye[0],eye[1],eye[2]+1],end_tick=duration)
 pr['camera_optics'].update(keys=keys,phase=[0,1,duration],
     layers=[dict(mode=35,frequency=fl(747)[10:13],amplitude=fl(747)[4:7]),
             dict(mode=1,frequency=[0,0,0],amplitude=[0,0,0])])
 need(fl(744)==identity+(-24,0,0) and data[729][6]==2,'original light placement and caster')
 lx,ly,lz=fl(729)[3:6]
 s['lights']=[dict(id='point_729',type='point',color=rgb(data[729][8]),range=fl(729)[10]/32,
                   intensity=fl(729)[9],position=chart((lx+fl(744)[6],ly,lz)))]
 pr['point_shadow_casters']['lights']=['point_729']
 pr['rendering']['miss_radiance']=rgb(data[748][2])
 s['materials'].extend(x for x in param(old,'scene')['materials'] if x['id']=='metal_32514')
 for m in s['materials']:m['emission']=[a*c for a,c in zip(rgb(data[730][0]),m['base_color'])]
 for repeat in range(2):
  for strip in range(3):
   center=(-9.375-122.75*repeat,17.375,5.625*(strip-1));scale=fl(724)[1:4]
   offset=fl(735)[6:9]
   pos=chart(tuple(x*k+c for x,k,c in zip(center,scale,offset)))
   s['objects'].append(dict(id=f'deck_32532_{repeat}_{strip}',geometry='plate_32532',
                            material='metal_32514',transform=dict(position=pos,scale=scale)))
 def setv(text,key,v):
  encoded=json.dumps(json.dumps(v,sort_keys=True,separators=(',',':')))
  return '\n'.join('  param '+key+' '+encoded if x.startswith('  param '+key+' ') else x for x in text.split('\n'))
 graph=setv(setv(text,'scene',s),'production',pr)
 graph=graph.replace('  input geometry tail_bank_04.out','  input geometry event156_bank.out',1)
 extra='''node plate_32532 nw.geom.box@1.0.0 frequency=initialization residency=logical
  param half_extents 0.29296875 0.015625 0.07421875
node event156_bank nw.geom.library@1.0.0 frequency=initialization residency=logical
  input a tail_bank_04.out
  input b plate_32532.out
'''
 need('  input geometry event156_bank.out' in graph,'local bank')
 return (graph.replace('node image ',extra+'node image ',1)+
         'layout plate_32532 40 1360\nlayout event156_bank 520 1260\n')

if __name__=='__main__':
 a=argparse.ArgumentParser()
 a.add_argument('source',type=Path);a.add_argument('repo',type=Path)
 ns=a.parse_args()
 x,y=(source((ns.source/n).read_bytes(),n) for n in NAMES)
 need(x==y,'selected scene and authored phase corroboration')
 print(construct(x,ns.repo),end='')
