"""Pin original Gen10 gated torus/tetra authored visual animation, not audio."""
from hashlib import sha256
from pathlib import Path
import argparse,math,json,struct,sys
from bisect import bisect_right
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"late"))
import numpy as np
from floor_torus import PIN,parameters,floats,require
from nw13_scene import _parse_track

F=lambda x:struct.unpack('<f',struct.pack('<f',x))[0]
B=lambda beat:(beat*480000+22)//23
BEATS=(381,415,416,448,449)
BEGIN=B(381);END=B(449)
PROGRAMS=(68152,147108,161928,160156,160428)


def load(path):
 raw=path.read_bytes();require(sha256(raw).hexdigest()==PIN,'original visual source pin')
 def h(o):return struct.unpack_from('<13I',raw,o)
 def edge(a,b):
  x,y,w,p=h(a)[2:6];u,v,z,q=h(b)[2:6];require(p==q and v==y+1 and max(x,u)<min(x+w,u+z),('source edge',a,b))
 for chain in ((68096,68152,68272),(160156,161728,161928,162532,162704,162760),(160428,161728,161928,162532,162704,162760),
              (137080,137880,139028,139764,139948),(137164,138136,139572,139820,140392),
              (142076,142484,143208,143532,143744),(142316,143300,143532,143744),(145776,146684,147016,147556,148108,148580),(146868,147108,147484,148032),(143532,144464,146272,146740,147108)):
  for a,b in zip(chain,chain[1:]):edge(a,b)
 require(parameters(raw,68272,0xd)[0]=='root' and parameters(raw,162532,6)[0]=='g10tetras','root/gate identity')
 for p in (137080,137164,142076,142316,145776):require(parameters(raw,p,1)[1]==['scene.generationcanal'],'named source canal load')
 require(parameters(raw,146868,1)[1]==[parameters(raw,148580,2)[0]]==['scene.g10rtback'] and parameters(raw,148032,2)[0]=='scene.g10rttfinale','actual nested source writer scope')
 def program(o,end):
  head=h(o);size=head[6]&255;p=o+56+size*4;rows=[]
  for _ in range(head[10]):
   x,y,w,c,arg,k,auto,z=struct.unpack_from('<8I',raw,p);p+=32;require(z==0 and k in (0,1,3,4,5),'unknown source VM operand');v=None
   if k in (1,3):n={1:4,3:1}[k];v=list(struct.unpack_from('<%df'%n,raw,p));p+=4*n
   elif k==4:n,=struct.unpack_from('<I',raw,p);p+=4;v=raw[p:p+n].decode('ascii');p+=(n+3)&~3
   rows.append([x,y,w,c,arg,k,auto,v])
  require(p==end,'source program extent');return rows
 programs={str(o):program(o,e) for o,e in ((68152,68272),(147108,147332),(161928,162276),(160156,160428),(160428,160948))}
 # WerkDoc::Read v13: word3=runtime Select, word6=editor Line.
 # KEvent::Init zeroes Flags; serialized only in v14+.
 version,=struct.unpack_from('<I',raw,8);require(version==13,'event format')
 event_rows=[]
 for p,root,a,b,sel,line,name,interval in ((238476,1175,352,416,0,5,'generation10',(0.,1.)),(242880,1176,416,448,0,5,'generation10b',(0.,1.)),(243880,1203,448,449,0,12,'g10rttfinale',(0.,1.)),(247284,1364,381,415,0,6,'g10tetras',(415.,415.)),(247396,1364,415,448,1,6,'g10tetras',(0.,0.)),(243768,1364,448,449,1,13,'g10tetras',(0.,1.))):
  w=struct.unpack_from('<12I',raw,p);n,=struct.unpack_from('<I',raw,p+48);s=p+52+((n+3)&~3)
  require(w==(root,a<<16,b<<16,sel,0x3f800000,0,line,0,0,0xffffffff,0,0) and raw[p+52:p+52+n]==name.encode() and struct.unpack_from('<9f',raw,s)==(1,1,1,0,0,0,0,0,0),'event clock/source SRT')
  spline_size,=struct.unpack_from('<I',raw,s+36);require(spline_size==0 and struct.unpack_from('<2f',raw,s+40)==interval,'v13 event interval after empty spline')
  event_rows.append(dict(root=root,begin=a,end=b,flags=0,select=sel,ui_line=line,name=name,start_interval=interval[0],end_interval=interval[1]))
 # Only authored visual spline keys from the visual project. No audio sample,
 # audio analysis or soundtrack input is read or generated.
 p=249860;tag,dims,mode,res,n=struct.unpack_from('<5I',raw,p);require((tag,dims,mode,res,n)==(0,3,1,0,9) and raw[p+20:p+29]==b'basspound','visual spline header');p+=20+((n+3)&~3);lanes=[]
 for _ in range(dims):
  count,z=struct.unpack_from('<II',raw,p);p+=8;require(count==6 and z==0,'visual curve count');lanes.append([list(v) for v in struct.iter_unpack('<ff',raw[p:p+count*8])]);p+=count*8
 require(p==250060,'visual spline extent')
 return dict(source_format_version=version,programs=programs,events=event_rows,visual_spline=lanes,clock=dict(numerator=5888,denominator=1875,beat_q=65536),active_interval=[BEGIN,END])


def linear(rows,x):
 if x<=rows[0][0]:return rows[0][1]
 if x>=rows[-1][0]:return rows[-1][1]
 j=bisect_right(rows,x,key=lambda row:row[0]);a,av=rows[j-1];b,bv=rows[j];u=F(F(x-a)/F(b-a));return F(av+F(u*F(bv-av)))


def execute_grid(rows,variables,params,visual_keys):
 # Independent connected editor graph evaluation: immediate-above overlapping
 # inputs sorted left->right. Zero-input node with one connected predecessor
 # emits its recorded automatic arithmetic op; unknown topology is rejected.
 stores=[];memo={};used=set()
 def calc(i):
  if i in memo:return memo[i]
  used.add(i);x,y,w,code,arg,k,auto,v=rows[i]
  predecessors=sorted((j for j,(a,b,c,*_) in enumerate(rows) if b+1==y and max(a,x)<min(a+c,x+w)),key=lambda j:rows[j][0]);ops=[calc(j) for j in predecessors]
  def arith(a,b,op):return tuple(F((x*y if op==0 else x+y if op==1 else x-y if op==2 else x/y)) for x,y in zip(a,b,strict=True))
  if code in (2,5,0x16,0x18):
   if code==2:r=variables[arg]
   elif code==5:r=(*params[arg:arg+3],0.)
   elif code==0x16:r=tuple(v)
   else:r=(v[0],)*4
   require(len(ops)<=1 and auto in (0,1,2,3),'source automatic op')
   if ops:r=arith(ops[0],r,auto)
  elif code in (0xb,0xc,0xd):
   require(len(ops)==2,'binary op input');r=arith(*ops,{0xb:1,0xc:2,0xd:0}[code])
  elif code==0x10:require(len(ops)==1,'invert input');r=tuple(F(1-x) for x in ops[0])
  elif code==0x15:
   require(len(ops)==1,'ramp input');x=ops[0][0];r=(F(x-math.floor(x)),)*4
  elif code==0x19:
   require(len(ops)==1 and v=='basspound','visual spline input');r=tuple(linear(l,ops[0][0]) for l in visual_keys)+(0.,)
  elif code&0xf0 in (0x80,0x90):
   require(len(ops)==1,'store input');r=ops[0];stores.append((code,arg,r))
  else:raise ValueError(('unknown source VM op',code))
  memo[i]=r;return r
 for i,row in enumerate(rows):
  if row[3]&0xf0 in (0x80,0x90):calc(i)
 require(len(used)==len(rows),'unconsumed source animation rows')
 for code,arg,v in stores:
  if code&0xf0==0x80:
   before=variables.get(arg,(0.,)*4);variables[arg]=tuple(v[i] if code&(1<<i) else before[i] for i in range(4))
  else:
   for i in range(4):
    if code&(1<<i):params[arg+i]=v[i]
 return variables,params


def event_at(src,q,child):
 rows=src['events'][3:] if child else src['events'][:3]
 active=[e for e in rows if e['begin']<<16<=q<e['end']<<16];require(len(active)==1,'unique source event')
 return active[0]


def event_phase(q,e):
 u=F(F(q-(e['begin']<<16))/F((e['end']-e['begin'])<<16));u=max(0.,min(1.,u))
 return F(e['start_interval']+F(u*F(e['end_interval']-e['start_interval'])))


def vm_pose(src,t,*,apply_nested_select=True,legacy_wrong_child=False):
 q=t*5888//1875;b=F(q/65536);parent=event_at(src,q,False);child=event_at(src,q,True);var={0:(b,)*4};params=[1.,1.,1.,0.,0.,0.,0.,0.,0.]
 var,_=execute_grid(src['programs']['68152'],var,[],src['visual_spline']);var[0]=(event_phase(q,parent),)*4;var[3]=(float(parent['select']),)*4
 # Nested Event49 Select changes parent var0 for writer camera/effect.
 if q>=448<<16 and apply_nested_select:var,_=execute_grid(src['programs']['147108'],var,[],src['visual_spline'])
 if legacy_wrong_child:
  # Prior incorrect v14-like interpretation, retained only as a negative.
  if child['select']==0:var[0]=(F(F(q-(child['begin']<<16))/F((child['end']-child['begin'])<<16)),)*4
  var[3]=(float(child['ui_line']),)*4
 else:
  require(child['flags']==0,'unexpected NOTIME source');var[0]=(event_phase(q,child),)*4;var[3]=(float(child['select']),)*4
 var,_=execute_grid(src['programs']['161928'],var,[],src['visual_spline']);local=var[15][0]
 _,tor=execute_grid(src['programs']['160156'],dict(var),params[:],src['visual_spline']);_,tet=execute_grid(src['programs']['160428'],dict(var),params[:],src['visual_spline'])
 return (local,tor[4],tet[4],tet[0],tet[2])


def full_source(src):
 ticks=np.arange(BEGIN,END,dtype=np.int64);q=ticks*5888//1875;b=(q/65536).astype(np.float32)
 phase=np.empty(len(q),np.float32);sel=np.empty_like(phase)
 for e in src['events'][3:]:
  lo,hi=e['begin'],e['end'];mask=(q>=lo<<16)&(q<hi<<16);u=(q[mask]-(lo<<16)).astype(np.float32)/np.float32((hi-lo)<<16);phase[mask]=np.float32(e['start_interval'])+u*np.float32(e['end_interval']-e['start_interval']);sel[mask]=e['select']
 reg=(b-phase)*sel+phase*(np.float32(1)-sel)
 u=reg*np.float32(.0625);tor=(np.float32(1)-u)*np.float32(.4);tet=u*np.float32(-.4)
 p=reg*np.float32(.5);p=p-np.floor(p)
 def scales(lane):
  keys=np.asarray(src['visual_spline'][lane],np.float32);idx=np.clip(np.searchsorted(keys[:,0],p,side='right')-1,0,len(keys)-2);a=keys[idx];b=keys[idx+1]
  z=a[:,1]+((p-a[:,0])/(b[:,0]-a[:,0]))*(b[:,1]-a[:,1]);z=np.where(p<=keys[0,0],keys[0,1],np.where(p>=keys[-1,0],keys[-1,1],z))
  return np.float32(1)-z*np.float32(.1)
 return np.stack((reg,tor,tet,scales(0),scales(2)),axis=1)


def make_keys(target,tol):
 # Integer source sample clock only. Keep both sides of every known event
 # discontinuity, fit every integer sample, never infer display cadence.
 duration=len(target);keys=set();parts=[]
 for a,b in zip(BEATS,BEATS[1:]):
  lo=B(a)-BEGIN;hi=B(b)-BEGIN-1;parts.append((lo,hi));stack=[(lo,hi)]
  while stack:
   start,end=stack.pop();keys.update((start,end))
   if end-start<=1:continue
   u=np.arange(end-start+1,dtype=np.float64)/(end-start);interp=target[start]+(target[end]-target[start])*u[:,None]
   err=np.max(abs(interp-target[start:end+1]),axis=1);k=int(err.argmax())
   if err[k]>tol:stack.extend(((start,start+k),(start+k,end)))
 keys=sorted(keys);out=[dict(tick=int(i),value=target[i].tolist(),interpolation='linear') for i in keys]
 # Guard closes interpolation only; it is not an active added frame.
 out.append(dict(tick=duration,value=target[-1].tolist(),interpolation='linear'))
 return out


def tracks(src):
 v=full_source(src);target=[];offsets=[]
 # Per interval integer-turn rebases preserve source local orientation while
 # staying within stock Common ±3600° bounds, without interpolation across
 # actual historical event discontinuities at any integer sample.
 for col in (1,2):
  a=np.zeros((len(v),3),np.float64);offset=[]
  for lo,hi in zip(BEATS,BEATS[1:]):
   st=B(lo)-BEGIN;end=B(hi)-BEGIN;turn=int(round(float(v[st,col])));offset.append(turn);a[st:end,1]=(v[st:end,col].astype(np.float64)-turn)*360
  target.append(a);offsets.append(offset)
 target.append(np.stack((v[:,3],np.ones(len(v)),v[:,4]),axis=1).astype(np.float64));result=[];maxerr=[]
 for channel,vals,tol in zip(('transform.rotation','transform.rotation','transform.scale'),target,(.01,.01,.0005),strict=True):
  keys=make_keys(vals,tol);ticks={k['tick'] for k in keys};require(all(B(b)-BEGIN-1 in ticks and B(b)-BEGIN in ticks for b in BEATS[1:-1]),'lost actual source event boundary keys')
  track=_parse_track(channel,dict(keys=keys),len(vals));times=np.array([k.tick for k in track.keys]);values=np.array([k.value for k in track.keys]);err=max(float(np.max(abs(np.interp(np.arange(len(vals)),times,values[:,d])-vals[:,d]))) for d in range(3));require(err<=tol+1e-10,'stock track all-tick bound')
  require(all(abs(q)<=3600 for k in track.keys for q in k.value) if channel.endswith('rotation') else all(0<q<1000 for k in track.keys for q in k.value),'stock Common track range')
  for t in (0,1,*[B(x)-BEGIN-1 for x in BEATS[1:]],*[B(x)-BEGIN for x in BEATS[1:-1]],len(vals)//2):
   require(max(abs(x-y) for x,y in zip(track.value_at(t),vals[t],strict=True))<=tol+1e-10,'stock evaluator control')
  result.append(dict(channel=channel,keys=keys));maxerr.append(err)
 # Independent parsed editor grid at boundaries and broad deterministic controls.
 # Add every wrap and visual-curve knot interval change, including both
 # neighboring source integer ticks. The stock source-binary32 ramp is not
 # smoothed across a skipped branch.
 ramp=(v[:,0]*np.float32(.5));integer=np.floor(ramp);p=ramp-integer
 changes=set(int(i) for i in np.flatnonzero(np.diff(integer)!=0))
 for lane in (0,2):
  knots=np.asarray(src['visual_spline'][lane],np.float32)[:,0]
  changes.update(int(i) for i in np.flatnonzero(np.diff(np.searchsorted(knots,p,side='right'))!=0))
 neighbors={BEGIN+i+j for i in changes for j in (0,1)}
 checks=sorted(set([BEGIN,END-1,*[B(x)-1 for x in BEATS[1:]],*[B(x) for x in BEATS[1:-1]],*range(BEGIN,END,7919)])|neighbors)
 for t in checks:
  actual=vm_pose(src,t);expect=v[t-BEGIN];require(all(float(a)==float(b) for a,b in zip(actual,expect,strict=True)),('VM versus vectorized source',t,actual,expect.tolist()))
 counterfactual=[]
 for t in (BEGIN,B(415)-1,B(415),B(416),B(448)-1,B(448),B(448)+1,B(449)-1):
  real=vm_pose(src,t);wrong=vm_pose(src,t,legacy_wrong_child=True);without=vm_pose(src,t,apply_nested_select=False)
  require(real!=wrong and real==without,'v13 child reset and UI-line negative')
  counterfactual.append(dict(tick=t,source_vm=list(real),wrong_ui_line_as_select=list(wrong),without_parent_select_147108=list(without)))
 require(vm_pose(src,BEGIN)[0]==vm_pose(src,B(415)-1)[0]==415.,'constant child interval')
 require(vm_pose(src,B(415))[0]==F((B(415)*5888//1875)/65536),'zero phase child uses global beat')
 require(abs(vm_pose(src,B(448))[0]-448)<.0001,'explicit final child reset')
 return dict(v13_child_reset_controls=counterfactual,torus_rotation=result[0],tetra_rotation=result[1],tetra_scale=result[2],interval_turn_rebases=offsets,bounds=maxerr,verified_integer_samples=len(v),independent_vm_controls=len(checks),visual_interval_changes=len(changes),boundary_controls=[dict(tick=t,source_vm=list(vm_pose(src,t))) for t in checks if any(abs(t-B(x))<=1 for x in BEATS)])


def summarize(src,result):
    import nw06_retained_procedural as geom
    # Source-local actual stock geometry radii, not an arbitrary scene box.
    radii=[]
    for path in (HERE.parent/'canal_torus'/'gated_torus.assembly.json',HERE.parent/'canal_tetra'/'gated_tetra.assembly.json'):
        bank=geom.read(json.loads(path.read_text(encoding='utf-8')));r=0.
        for part in bank.parts:
            seed,steps=geom.prepare_part(part)
            for shape in geom._static_geometries(seed,steps):r=max(r,max(math.hypot(x,z) for x,_,z in shape.points))
        radii.append(r)
    maxscale=max(1.,*(1.-.1*y for lane in (src['visual_spline'][0],src['visual_spline'][2]) for _,y in lane))+.00001
    bounds=result['bounds']
    source_motion_bound=[radii[0]*math.radians(bounds[0]),radii[1]*(bounds[2]+maxscale*math.radians(bounds[1]))]
    summary={k:v for k,v in result.items() if k not in ('torus_rotation','tetra_rotation','tetra_scale')}
    summary.update(source_geometry_radial_bounds=radii,source_local_motion_bound=source_motion_bound,common_1_over_16_motion_bound=[v/16 for v in source_motion_bound])
    summary['track_bytes']=len(json.dumps(result,sort_keys=True,separators=(',',':')).encode());summary['track_sha256']=sha256(json.dumps(result,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    summary['track_key_counts']={k:len(result[k]['keys']) for k in ('torus_rotation','tetra_rotation','tetra_scale')}
    return summary

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('project',type=Path);parser.add_argument('--write-tracks',type=Path);parser.add_argument('--write-receipt',type=Path);args=parser.parse_args()
 src=load(args.project);require(src==json.loads((HERE/'source.json').read_text(encoding='utf-8')),'checked-in authored visual source operands changed');result=tracks(src);summary=summarize(src,result)
 if args.write_tracks:
  with args.write_tracks.open('x',encoding='utf-8') as out:out.write(json.dumps(result,sort_keys=True,separators=(',',':'))+'\n')
 if args.write_receipt:
  with args.write_receipt.open('x',encoding='utf-8') as out:out.write(json.dumps(summary,sort_keys=True,indent=2)+'\n')
 else:require(summary==json.loads((HERE/'motion.receipt.json').read_text(encoding='utf-8')),'source motion proof differs')
 print(json.dumps({k:summary[k] for k in ('track_key_counts','track_bytes','bounds','independent_vm_controls','visual_interval_changes','verified_integer_samples','common_1_over_16_motion_bound')},sort_keys=True))
