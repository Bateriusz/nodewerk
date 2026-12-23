"""One editable exposure; use only the principal author's Buzz clock for sampling."""
import argparse, hashlib, itertools, json, math, struct, sys
from pathlib import Path
NAMES={'debris_9241.k':('c325456c7fd64acc471aae210107ad9aaa168f01',1),'debris_9241_c.k':('8d1b57b9aa7469464fd70a02102df126871fd39a',0)}
F=lambda x:struct.unpack('<f',struct.pack('<I',x))[0]
def need(v,what):
 if not v:raise ValueError(what)
def unpack(b,p,n):return struct.unpack_from('<'+'I'*n,b,p)
def string(b,p):
 n,=unpack(b,p,1);need(n<=16384,'author string');return b[p+4:p+4+n].decode('latin1'),p+4+(n+3)//4*4
def inspect(b,name):
 h,buzz=NAMES[name];need(hashlib.sha1(f'blob {len(b)}\0'.encode()+b).hexdigest()==h,name)
 # Original v14 demo metadata follows second blob boundary. Fixed offset valid only for these pinned blobs.
 meta=0x47a184;need(unpack(b,meta,2)==(0xdeadbeef,23),'v14 metadata boundary')
 w=unpack(b,meta+4,16);need(F(w[4])==196 and w[8]==0 and w[9]==buzz,'v14 SoundBPM/PlayerType/BuzzTiming')
 ec,pc,oc,_=unpack(b,24,4);pos=56
 for i in range(pc):
  pos+=32
  for _ in range(3):_,pos=string(b,pos)
 ops=[]
 for i in range(8463):
  o=unpack(b,pos,13);pos+=52;label,pos=string(b,pos);conv=o[6];links=[]
  for _ in range(conv>>12&15):v,pos=string(b,pos);links.append(v)
  raw=unpack(b,pos,conv&255);pos+=4*len(raw)
  for _ in range(o[9]+(conv>>20&7)):_,pos=string(b,pos)
  anim=[]
  for _ in range(o[10]):
   a=unpack(b,pos,8);pos+=32;k=a[5]
   if k==4:v,pos=string(b,pos)
   else:v=unpack(b,pos,{0:0,1:4,2:1,3:1,5:0,6:2,7:2}[k]);pos+=len(v)*4
   anim.append((a,v))
  ops.append((o,label,links,raw,anim))
 def children(i):
  n=ops[i][0];res=[]
  for j,(o,*_) in enumerate(ops):
   if o[11] or o[5]!=n[5] or o[7]!=n[7] or o[3]+1!=n[3] or o[2]>=n[2]+n[4] or o[2]+o[4]<=n[2]:continue
   if o[8]:
    ch=children(j)
    if not ch:continue
    j=ch[0]
   res.append(j)
  return sorted(res,key=lambda j:ops[j][0][2])
 for k,v in {7713:[7704],7704:[7694,7693],7694:[7651,7654,7671,7653],7693:[7672],7747:[7743],7743:[7737],7737:[7732],7732:[7723,7728],7728:[7722],7722:[7720],7720:[7705,7717],7717:[7706,7707],7705:[7695],7695:[7676]}.items():need(children(k)==v,'source input '+str(k))
 need(ops[7654][2]==[ops[7747][1]] and ops[7705][2]==[ops[8462][1]] and ops[8462][1]=='m.txt.01','source stores')
 need(ops[7660][0][11]==1 and ops[7652][0][8]==ops[7716][0][8]==1,'hidden/bypass')
 def controls(i):return [(a[3],a[4],F(v[0]) if v else None) for a,v in sorted(ops[i][4],key=lambda t:t[0][:2])]
 need(controls(7722)==[(2,0,None),(24,0,.25),(151,3,None),(2,0,None),(24,0,1.75),(18,0,None),(24,0,1.5),(146,6,None)] and controls(7743)==[(2,0,None),(24,0,64.),(148,6,None)],'live animation')
 # Source blob is content-pinned, not inferred from number of keys.
 digest='9bfe18c97592a5ea79522fd6c1bd267ea3ce4006a096eb48e35a33929d00f5c9';sig=struct.pack('<4I',7,3,1,0);at=0;hits=[]
 while (j:=b.find(sig,at))>=0:
  at=j+1
  if hashlib.sha256(b[j:j+316]).hexdigest()==digest:hits.append(j)
 need(len(hits)==1,'spline7672');rows={}
 for i,(idx,op,l,r,lo,hi) in enumerate([(72,7713,160,176,0x3d99999a,0x3f800000),(37,8432,176,192,0,0x3f800000),(105,8430,192,208,0,0x3f19999a),(31,7711,208,224,0,0x3f800000),(126,10452,160,208,0,0x3f800000)]):
  sig=struct.pack('<3I',op,l<<16,r<<16);at=b.find(sig);need(at>=0 and b.find(sig,at+1)==-1,'row uniqueness');_,pos=string(b,at+48);_,pos=string(b,pos+36);need(unpack(b,pos,3)==(lo,hi,0),'interval');rows[idx]=(l,r,lo,hi)
 need(ops[7676][3][:4]==(12,12,12,11) and ops[7693][3][0]==35,'cube/shaker')
 return rows,[struct.unpack_from('<I8f',b,hits[0]+64+36*k) for k in range(7)],{i:ops[i][3] for i in (7693,7728,7653,7706,7707,7671,8462,7704)}
def build(physical,repo,*,late_phase=None):
 from film_camera_layered import segments, basis, matrix_product, ZoomLayer, TAU, multiply
 from nw13_scene import transform_point,transform_matrix
 rows,keys,words=physical;chart=lambda p:(-p[0]/32,p[1]/32,p[2]/32);fvals=lambda i:list(map(F,words[i]));rgb=lambda w:[((w>>s)&255)/255 for s in (16,8,0)]
 q=F(rows[72][2]) if late_phase is None else late_phase
 need(type(q) is float and F(rows[72][2])<=q<F(rows[72][3]),'presentation exposure must lie inside the authored crop')
 keys=[(t,-x/32,y/32,z/32,rx,ry,rz,lens) for _,t,x,y,z,rx,ry,rz,lens in keys];seg=next(s for s in segments(keys) if s.first<=q<=s.last);v=seg.at(q)
 m=matrix_product(basis(ZoomLayer(35,fvals(7693)[4:7],fvals(7693)[10:13]).angles(q)),basis(tuple(multiply(a,TAU) for a in v[3:6])))
 eye=list(v[:3]);up=[-m[1][0],*m[1][1:]];fw=[-m[2][0],*m[2][1:]]
 def mult(v,m):return [sum(a*b for a,b in zip(v,col)) for col in zip(*m)]
 wave=1.5*math.sin(math.tau*1.75*q);local=basis([math.tau*q*.25]*3);yaw=basis([0,math.tau*fvals(7728)[4],0])
 need(fvals(7728)==[1,1,1,0,F(0x3f19999a),0,-108,12,-144],'outer')
 def pos(v):
  a=mult(v,local);a[1]+=wave;u=mult(a,yaw);return chart((u[0]-108,u[1]+12,u[2]-144+64*q))
 ctr=pos([0,0,0]);sign=(-1,1,1);axes=tuple(tuple((p-c)*32*sign[j] for p,c in zip(pos([int(k==j) for k in range(3)]),ctr)) for j in range(3));mx=tuple(zip(*axes));ry=math.asin(max(-1,min(1,-mx[2][0])))
 scale=(1,1,1)
 if late_phase is not None:
  # A near-quarter source matrix is only approximately orthonormal. Preserve
  # its column lengths rather than forcing each to the unit first-tick chart.
  scale=tuple(math.hypot(*axis) for axis in axes)
  mx=tuple(tuple(value/length for value,length in zip(row,scale,strict=True)) for row in mx)
  ry=math.atan2(-mx[2][0],math.hypot(mx[0][0],mx[1][0]))
 rotation=[math.degrees(x) for x in (math.atan2(mx[2][1],mx[2][2]),ry,math.atan2(mx[1][0],mx[0][0]))];cm=transform_matrix(ctr,rotation,scale)
 for corner in itertools.product((-6,6),repeat=3):need(math.dist(transform_point(cm,chart(corner)),pos(corner))<1e-6,'cube chart')
 lights=[]
 for i in (7653,7706,7707):
  w=words[i];d=fvals(i);lights.append(dict(id=f'point_{i}',type='point',color=rgb(w[8]),range=d[10]/32,intensity=d[9],position=chart(d[3:6]) if i==7653 else pos(d[3:6])))
 color=rgb(words[8462][1]);ambient=rgb(words[7671][0])
 scene=dict(format='nw13.scene',version=1,tick_rate_hz=48000,duration_ticks=1,cuts=[0],bounds={'minimum':[-12,-5,-12],'maximum':[12,8,12]},cameras=[dict(id='camera_7704',shots=[dict(id='source_event72_first_tick',start_tick=0,end_tick=1,position=eye,target=[a+c for a,c in zip(eye,fw)],up=up,projection=dict(aspect=2,far=128,near=.125/32,fov_degrees=math.degrees(2*math.atan(1/(2*v[-1])))))])],lights=lights,materials=[dict(id='diffuse_8462',base_color=color+[1],roughness=1.,specular=0.,metallic=0.,emission=[c*a for c,a in zip(color,ambient)])],objects=[dict(id='cube_7676',geometry='cube_7676_geom',material='diffuse_8462',transform=dict(position=ctr,rotation=rotation))])
 if late_phase is not None:
  scene['objects'][0]['transform']['scale']=scale
  scene['cameras'][0]['shots'][0]['id']='source_event72_last_tick'
 prod=dict(geometry_budget={},rendering=dict(epsilon=.0005,height=1080,width=1920,max_distance=224,max_steps=96,miss_radiance=rgb(words[7704][2]),reflection_bounces=0,samples=1,shadows=False,work_profile='production-v1'),camera_optics=dict(version=1,mode='reverse_sine_squared',content_aspect=[2,1],phase=[0,1,1],amplitude=[0,0,0],frequency=[0,0,0]))
 head=(repo/'references/farbrausch/studies/debris/cube-greetings-parking/cube-greetings-parking.nwgraph').read_text().split('node film ')[0]
 enc=lambda x:json.dumps(json.dumps(x,sort_keys=True,separators=(',',':')))
 return head+'node film nw.shader.film@1.0.0 frequency=frame residency=logical\n  param production '+enc(prod)+'\n  param scene '+enc(scene)+'''
  input geometry cube_7676_geom.out
node cube_7676_geom nw.geom.box@1.0.0 frequency=initialization residency=logical
  param half_extents 0.1875 0.1875 0.1875
node image nw.render.film@1.0.0 frequency=frame residency=gpu
  input shader film.out
node present nw.render.present@1.0.0 frequency=frame residency=gpu
  input image image.image
layout film 310 160
layout cube_7676_geom 40 100
layout image 510 160
layout present 710 160
'''
def main():
 a=argparse.ArgumentParser();a.add_argument('source',type=Path);a.add_argument('repo',type=Path);ns=a.parse_args();sys.path.insert(0,str(ns.repo/'tools'))
 canonical,corroborating=[inspect((ns.source/name).read_bytes(),name) for name in NAMES]
 need(canonical==corroborating,'selected event/geometry differs')
 # Canonical transport only: 196 BPM -> floor(44100*60/(196*8))=1687 samples.
 left=canonical[0][72][0];tick=-(-(left*8*1687*48000)//44100)
 beat=(tick*44100//48000)*65536//(1687*8)
 need(tick==2350324 and beat==left<<16 and F(canonical[0][72][2])==F(0x3d99999a),'canonical first tick')
 print(build(canonical,ns.repo),end='')
if __name__=='__main__':main()
