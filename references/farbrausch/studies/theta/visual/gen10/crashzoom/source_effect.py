"""Pin actual visual Crashzoom source view and conditional lifetime demand."""
from hashlib import sha256
from pathlib import Path
import argparse,struct,math,json,sys
import numpy as np
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parents[1]),str(HERE.parents[1]/"late")]
from floor_torus import PIN,parameters,floats,require
from source_camera import f32,linear
import nw06_retained_scalar_curve as curve


SELECT_SHA='d70eb3b2c205cb8e257e167e86a3e56e4f515f1111b77acee9e0e7ed33b76f89'

def derive(path):
 raw=path.read_bytes();require(sha256(raw).hexdigest()==PIN,'original visual source pin')
 def h(o):return struct.unpack_from('<13I',raw,o)
 def edge(a,b):
  x,y,w,p=h(a)[2:6];u,v,z,q=h(b)[2:6];require(p==q and v==y+1 and max(x,u)<min(x+w,u+z),('source edge',a,b));return x
 for chain in ((142076,142484,143208,143532,143744,145860,146812,147332),(142316,143300,143532,144464,146272,146740,147108,147484,148032),(145776,146684,147016,147556,148108,148580),(146868,147108)):
  for a,b in zip(chain,chain[1:]):edge(a,b)
 require(edge(146868,147108)<edge(146740,147108) and edge(145280,146812)<edge(145860,146812),'target producer before direct/1024 view')
 # The shared direct scene has the two actual source canal loads and its
 # own panel in the first of those Add inputs; 1024 writer recurs this scene.
 require(parameters(raw,146868,1)[1]==[parameters(raw,148580,2)[0]]==['scene.g10rtback'] and parameters(raw,146740,0xeb)[1]==['rt.g10finale'],'actual final target')
 a=parameters(raw,143744,0xf0)[2];b=parameters(raw,144464,0xf0)[2];require(a[0]==3 and b[0]==1 and a[1:]==b[1:] and raw[143872:144464]==raw[144592:145184],'same scene, exact equal camera VM with distinct extent selector')
 c=parameters(raw,145860,0xe4)[2];d=parameters(raw,146272,0xe4)[2];require(c==d==(5,3,1065353216,1065353216,1056964608,1056964608) and raw[145940:146272]==raw[146352:146684],'exact equal visual effect VM')
 # Verify all 9 exact connected visual controls. Both zoom and amplify use
 # the same local authored spline, independently stored; center XY separate.
 at=145860+56+6*4;ops=[]
 for _ in range(9):
  x,y,w,code,arg,k,auto,z=struct.unpack_from('<8I',raw,at);at+=32;require(z==0 and auto==0,'unexpected effect auto-op');v=None
  if k==4:n,=struct.unpack_from('<I',raw,at);at+=4;v=raw[at:at+n].decode('ascii');at+=(n+3)&~3
  else:require(k in (0,5),'unknown effect VM operand')
  ops.append((x,y,w,code,arg,k,v))
 require(at==146272 and ops==[(1,1,3,2,0,0,None),(6,1,3,2,0,0,None),(13,1,3,2,0,0,None),(1,2,3,25,0,4,'g10crashzoom'),(6,2,3,25,0,4,'g10crashzoom'),(13,2,3,25,0,4,'g10czpos'),(1,3,3,145,2,5,None),(6,3,3,145,3,5,None),(13,3,3,147,4,5,None)],'source crashzoom VM')
 # Exact scoped Select147108 Event49 parent phase override. Child gate
 # resets its own variables under v13 ExecEvent then restores the parent.
 require(h(147108)[10]==5 and sha256(raw[147108:147332]).hexdigest()==SELECT_SHA,'actual nested source phase')
 require(struct.unpack_from('<I',raw,8)==(13,),'v13 event format; Flags not stored')
 for o,root,a,b,line,name in ((242880,1176,416,448,5,b'generation10b'),(243880,1203,448,449,12,b'g10rttfinale')):
  require(struct.unpack_from('<12I',raw,o)==(root,a<<16,b<<16,0,1065353216,0,line,0,0,0xffffffff,0,0),'parent event header, runtime Select0/editor line')
  n,=struct.unpack_from('<I',raw,o+48);s=o+52+((n+3)&~3)
  require(raw[o+52:o+52+n]==name and struct.unpack_from('<9fI2f',raw,s)==(1.,1.,1.,0.,0.,0.,0.,0.,0.,0,0.,1.),'parent event interval and identity SRT')
 def spline(p,end,name,dim,mode):
  tag,d,m,z,n=struct.unpack_from('<5I',raw,p);require((tag,d,m,z,n)==(0,dim,mode,0,len(name)) and raw[p+20:p+20+n]==name.encode(),'visual spline name');p+=20+((n+3)&~3);lanes=[]
  for _ in range(dim):
   count,z=struct.unpack_from('<II',raw,p);p+=8;require(z==0 and 2<=count<=32,'visual curve count');lanes.append([list(v) for v in struct.iter_unpack('<ff',raw[p:p+count*8])]);p+=count*8
  require(p==end,'visual curve extent');return lanes
 return dict(source_effect='Crashzoom',size_selector=5,steps=3,zoom=spline(256760,256832,'g10crashzoom',1,1)[0],center=spline(256832,256916,'g10czpos',2,0),direct_view_size=3,final_view_size=1)


def phase(t):
 q=t*5888//1875
 if q<448<<16:return f32(f32(q-(416<<16))/f32(32<<16))
 b=f32(q/65536);return f32(f32(f32(b-math.floor(b))*f32(.05))+f32(.95))


def pose(src,t):
 p=phase(t);zoom=linear(src['zoom'],p);cs=[curve.read(l,-2,2,'source visual center') for l in src['center']];center=[curve.evaluate(v,p) for v in cs]
 # Source Exec_IPP_Crashzoom uses original zoom/amplify and 3 sequential
 # four-sample rectangles; don't collapse to 64 taps across quantization.
 z=zoom if zoom>=1 else f32(2-zoom);passes=[]
 for n in (3,2,1):
  zf=f32(z**f32(-4.**-n));factor=1.;rect=[]
  for _ in range(4):
   x,y=[f32(v*f32(1-factor)) for v in center];rect.append([x,y,f32(x+factor),f32(y+factor)]);factor=f32(factor*zf)
  amplify=zoom if n==1 else 1.
  passes.append(dict(rectangles=rect,amplify=amplify,packed_color_alpha=max(0,min(255,int(f32(amplify*64))))))
 return dict(phase=p,zoom=zoom,center=center,passes=passes)


def check(src):
 B=lambda b:(b*480000+22)//23
 rows=[dict(tick=t,**pose(src,t)) for t in (B(416),B(436),B(442),B(448)-1,B(448),B(448)+1,B(449)-1)]
 require(rows[0]['zoom']==1 and rows[0]['passes'][0]['rectangles']==[[0,0,1,1]]*4,'neutral zoom source')
 require(rows[3]['zoom']>2 and .94999<rows[4]['phase']<.95001 and rows[4]['zoom']>1.7,'actual nested boundary not reset')
 for row in rows:
  require(len(row['passes'])==3 and all(len(p['rectangles'])==4 and p['rectangles'][0]==[0,0,1,1] for p in row['passes']),'source rectangle/pass order')
 # Every integer authored source sample; independent nonuniform Hermite
 # basis vs binary32 stock scalar-coefficient Horner. No rendered pixels.
 begin,end=B(416),B(449);ticks=np.arange(begin,end,dtype=np.int64);q=ticks*5888//1875
 phase_vector=(q-(416<<16)).astype(np.float32)/np.float32(32<<16)
 mask=q>=448<<16;beat=(q[mask]/65536).astype(np.float32);phase_vector[mask]=(beat-np.floor(beat))*np.float32(.05)+np.float32(.95)
 error=[]
 for lane in src['center']:
  c=curve.read(lane,-2,2,'source visual center');keys=np.array(c.keys,np.float64);k=np.clip(np.searchsorted(keys[:,0],phase_vector,side='right')-1,0,len(keys)-2);a=keys[k];b=keys[k+1];before=keys[np.maximum(0,k-1)];after=keys[np.minimum(len(keys)-1,k+2)];u=(phase_vector.astype(np.float64)-a[:,0])/(b[:,0]-a[:,0]);m=(b[:,0]-a[:,0])*(b[:,1]-before[:,1])/(b[:,0]-before[:,0]);n=(b[:,0]-a[:,0])*(after[:,1]-a[:,1])/(after[:,0]-a[:,0]);expected=(2*u**3-3*u*u+1)*a[:,1]+(u**3-2*u*u+u)*m+(-2*u**3+3*u*u)*b[:,1]+(u**3-u*u)*n
  keys32=keys.astype(np.float32);u32=(phase_vector-keys32[k,0])/(keys32[k+1,0]-keys32[k,0]);c3,c2,c1,c0=np.asarray(c.coefficients,np.float32)[k].T;actual=((c3*u32+c2)*u32+c1)*u32+c0
  err=float(np.max(abs(actual-expected)));require(err<.0000003,'stock source center error');error.append(err)
  for row in rows:require(abs(curve.evaluate(c,row['phase'])-expected[row['tick']-begin])<.0000003,'source center sampled proof')
 # Independent double closed-form z^j compared to sequential binary32
 # rectangles at actual chosen event probes, not a D3D9 sampling bound.
 rect_error=0.
 for row in rows:
  zoom=row['zoom'];cx,cy=row['center']
  for step,p in zip((3,2,1),row['passes'],strict=True):
   for tap,rect in enumerate(p['rectangles']):
    z=zoom**(-tap*4.**-step);xy=(cx*(1-z),cy*(1-z));ref=(*xy,xy[0]+z,xy[1]+z)
    rect_error=max(rect_error,max(abs(a-b) for a,b in zip(rect,ref,strict=True)))
 require(rect_error<.000001,'source rectangle error')
 return dict(probes=rows,verified_center_samples=len(ticks),stock_center_residual=error,source_rect_residual=rect_error,
             omitted_final_select_negative=dict(actual_zoom=rows[4]['zoom'],wrong_raw_phase_zoom=linear(src['zoom'],0.0)),
             tool_color_slots=dict(direct_1024x512_two_slot_bytes=2*1024*512*4,final_512x256_two_slot_bytes=2*512*256*4),
             scope='authored visual controls and conditional source pool demand; no effect output')

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('project',type=Path);parser.add_argument('--write-receipt',type=Path);a=parser.parse_args();s=derive(a.project);require(s==json.loads((HERE/'source.json').read_text(encoding='utf-8')),'source effect operands changed');result=check(s)
 if a.write_receipt:
  with a.write_receipt.open('x',encoding='utf-8') as out:out.write(json.dumps(result,sort_keys=True,indent=2)+'\n')
 else:require(result==json.loads((HERE/'source.receipt.json').read_text(encoding='utf-8')),'source effect receipt differs')
 print(json.dumps({k:v for k,v in result.items() if k!='probes'},sort_keys=True))
