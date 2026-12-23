"""Derive selected actual Event115 source environment, never a post/sky substitute."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import json,struct,math
p=ArgumentParser();p.add_argument('--repo',type=Path,required=True);p.add_argument('--inputs',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
B='references/farbrausch/studies/debris'
reader=a.repo/B/'event82-town/event82.py';src=reader.read_bytes()
assert sha256(src).hexdigest()=='46ca9d231fb28606221f1fff1d83346415a51e3822cafa1dc349af2ee692539a'
s=src.decode()
s=s.replace('    ops=[]','    ops=[]\n    animation={}',1).replace('            if k==4:text()\n            else:read({0:0,1:4,2:1,3:1,5:0,6:2,7:2}[k])','            if k==4: arg=text()\n            else: arg=read({0:0,1:4,2:1,3:1,5:0,6:2,7:2}[k])\n            if i in (2493,2488):animation.setdefault(i,[]).append((a,arg))',1)
needle='    for i,(h,*_) in enumerate(ops):'; s=s.replace(needle,'    cam_blob=None\n'+needle,1).replace('        if i==5443:data=b[pos:pos+h[12]]','        if i==2490:cam_blob=b[pos:pos+h[12]]\n        if i==5443:data=b[pos:pos+h[12]]',1);i=s.index('    live=set();walk=[666]');e={'__name__':'event115_source'};exec(compile(s[:i]+'''    live=set(); todo=[666]
    while todo:
        i=todo.pop()
        if i not in live:
            live.add(i); todo.extend(child(i))
    return ops,child,rows,cam_blob,live,animation
'''+s[i:],str(reader),'exec'),e)
F=e['F'];need=e['need'];cuboids=e['CUBES']; start,end=( -(-(q*13496*160)//147) for q in (576,600));D=end-start
root=(2496,2494,2493,2491,2489)
paths=((2496,2494,2492,2490),(*root,2486,2239,2238,2231,2226,2208,13497,13496,13495,13492,13479,13472,13471,13468,13465),
       (*root,2486,2239,2238,2233,2229,2219),(*root,2486,2239,2238,2236,2230,2221,19724,19717,19707,19691,19678),
       *tuple(x for x in e['PATHS'] if x[0]==19678),(*root,2487,2482,2477),(*root,2487,2482,2478),(*root,2487,2482,2476),
       (*root,2484,2481,2475,10692),(*root,2488,2483,2479,2474,2472), (2474,15718))
requested=set(cuboids)|set(cuboids.values())|set().union(*paths)
authority=[]
for name in e['NAMES']:
 o,c,s,cam,live,animation=e['authority']((a.inputs/name).read_bytes(),name)
 active=[j for j,(row,_,_) in enumerate(s) if row[0] in live and not row[10] and row[1]<(600<<16) and row[2]>(576<<16)]
 need(active==[115] and s[115][0][:6]==(2496,576<<16,600<<16,0,0x3f800000,0) and s[115][1:] == ('cam.wooler.01',(0,0x3f800000,0)), 'source Event115 is the sole enabled full-phase viewport; no independent post')
 need(len(cam)==280 and sha256(cam).hexdigest()=='62651311455f6d6875b3a9fcc07db14d5bcdb325bff22115c6d38f51be8ef6d5','six original camera keys')
 for chain in paths:need(all(y in c(x) and (not o[x][0][10] or x in (2493,2488)) for x,y in zip(chain,chain[1:])),'wrong parent/slot in original source')
 all_copy=c(19678);need(len(all_copy)==3 and c(19691)==[19678,19679,19677] and o[19707][0][0]==0xa6 and o[19707][3]==(0,5),'shape XZ centre owner')
 # Source animation VM: KA_LOADVAR 0 = event phase, implicit AutoOp 0 = mul, 1 = add;
 # low write mask 1 at offset6 stores translation X. Grid scale mask7 at offset0 is constant.
 need(animation.get(2493)==[((1,1,3,2,0,0,0,0),()),((1,2,3,24,0,3,0,0),(3271557120,)),((1,3,3,145,6,5,0,0),())], 'unexpected animated parent program')
 need(animation.get(2488)==[((1,2,3,2,0,0,0,0),()),((1,3,3,24,0,3,0,0),(0,)),((1,4,3,24,0,3,1,0),(1067450368,)),((1,5,3,151,0,5,0,0),())], 'unexpected independent Grid scale program')
 duplicates={19632:19663,19623:19645,19624:19646,19625:19647,19626:19648,19627:19642,19628:19643,19629:19644}
 need(c(19633)==[19623,19624,19625,19626] and c(19634)==[19627,19629,19628] and c(19679)[0]==19663 and c(19677)[0]==19664 and set(c(19664))==set(duplicates.values())-{19663},'chosen complete opaque subcohort and the full source center cohort')
 need(all(o[k][3][4:]==o[v][3][4:] and o[v][3][:4]==(1,1,1,5) for k,v in duplicates.items()), 'overlaid source shapes may not expand centered bounds')
 need(all(m in c(k) for k,m in ((19651,31512),(19641,12050),(19650,31580))),'exact source material owners')
 need(all(o[k][0][0]==0x81 and o[k][3][:4]==(1,1,1,15) for k in cuboids),'all eight selected original box solids')
 need(all(o[k][0][0]==0x89 and o[k][3][-2:]==(5,5) for k in (19665,19667,19666)), 'house UV-only branches')
 authority.append((cam,{k:o[k][3] for k in requested},s[115]))
need(authority[0]==authority[1],'pinned two source revisions differ on actual selected work')
cam,w,_=authority[0]; f=lambda k:tuple(map(F,w[k])); rgb=lambda v:[(v>>s&255)/255 for s in (16,8,0)]; chart=lambda p:(-p[0]/32,p[1]/32,p[2]/32)
need(f(2491)==(1,1,1,0,0,0,48,0,0) and f(2493)==(1,1,1,0,0,0,0,0,0),'actual parent chart offset only')
need(f(2487)==(1,1,1,0,0,0,-24,0,0) and w[2478][6]==2 and w[2476][6]==0,'one real point caster and exact light chart')
need(f(2226)[1:4]==(4,4,4) and f(2226)[4:]==(0,0,0,0,0,0),'real road cohort scale')
need(f(2230)[1:4]==(1.5,1.5,1.5) and f(2230)[4:]==(0,0,0,0,0,0) and f(2236)==(1,1,1,0,.25,0,18.5,0,129.375),'exact independent Event115 house placement and yaw')
need(w[2229][9:]==(16,0,0,0,0,0,0,0) and f(2229)[:9]==(1,1,1,0,0,0,16,0,0) and w[2219][:4]==(1,1,1,15),'exact sixteen closed posts')
need(f(2233)==(1,1,1,0,0,0,-16,0,-52),'exact post placement')
keys=[]
for i in range(6):
 _,t,x,y,z,rx,ry,rz,zoo=struct.unpack_from('<I8f',cam,64+36*i); keys.append([t,chart((x,y,z)),[rx,ry,rz],zoo])
objects=[]; half={}
source_boxes=[f(i) for i in cuboids]
center_x=.5*(min(m[10]-.5*m[4] for m in source_boxes)+max(m[10]+.5*m[4] for m in source_boxes))
center_z=.5*(min(m[12]-.5*m[6] for m in source_boxes)+max(m[12]+.5*m[6] for m in source_boxes))
need((center_x,center_z)==(-50.,-39.),'actual complete source House center')
for i,material in cuboids.items():
 sx,sy,sz,*_=f(i)[4:];tx,ty,tz=f(i)[10:13];need(f(i)[7:10]==(0,0,0),'no hidden selected local box rotation')
 name=f'wooler_house_{i}';half[name]=[v*1.5/64 for v in (sx,sy,sz)]
 center=chart((66.5+(tz-center_z)*1.5,(ty+sy/2)*1.5,129.375-(tx-center_x)*1.5))
 objects.append(dict(id=name,geometry=name,material=f'm_{material}',transform=dict(position=center,rotation=[0,-90,0])))
half['post_2219']=[.25/64,20/64,.25/64]
for i in range(16):objects.append(dict(id=f'wooler_post_{i:02d}',geometry='post_2219',material='m_default_2219',transform=dict(position=chart((32+16*i,10,-52)))))
# Retain a true visible source post as graph anchor, avoiding a dummy geometry.
# Parent transform reproduces the source X graph row: reflected X turns −128*q into +4*q.
anchor=next(o for o in objects if o['id']=='wooler_post_00'); ap=anchor['transform']['position']
def keys_for(position):
 return [dict(tick=0,value=position),dict(tick=D,value=[position[0]+4,*position[1:]],interpolation='linear')]
anchor['tracks']=[dict(channel='transform.position',keys=keys_for(ap))]
for obj in objects:
 if obj is not anchor:
  obj['parent']=anchor['id']; obj['transform']['position']=[u-v for u,v in zip(obj['transform']['position'],ap,strict=True)]
ambient=rgb(w[2477][0]); palette={12050:(.325,.285,.269),31512:(.351,.328,.315),31580:(.395,.369,.346),'default_2219':(.65,.65,.65)}
materials=[dict(id=f'm_{k}',base_color=[*clr,1],roughness=1.,specular=0.,metallic=0.,emission=[x*y for x,y in zip(clr,ambient,strict=True)]) for k,clr in palette.items()]
lamps=[]
for k in (2478,2476):
 d=f(k);x,y,z=d[3:6];p0=chart((x+24,y,z));lamps.append(dict(id=f'point_{k}',type='point',color=rgb(w[k][8]),range=d[10]/32,intensity=d[9],position=p0,position_track=dict(keys=keys_for(p0))))
position=keys[0][1];scene=dict(format='nw13.scene',version=1,tick_rate_hz=48000,duration_ticks=D,cuts=[0],bounds=dict(minimum=[-12,-1,-4],maximum=[7,5,8]),objects=objects,lights=lamps,materials=materials,cameras=[dict(id='camera_2490',shots=[dict(id='wooler_camera',start_tick=0,end_tick=D,position=position,target=[*position[:2],position[2]+1],up=[0,1,0],projection=dict(aspect=2,far=128,near=.125/32,fov_degrees=math.degrees(2*math.atan(.5))))])]); zero=[0,0,0]; shake=f(2492)
need(w[2492][0]==35 and w[2494][0:2]==(4,3),'actual aperture and Mode35')
prod=dict(geometry_budget={},rendering=dict(epsilon=.0005,height=1080,width=1920,max_distance=224,max_steps=96,miss_radiance=rgb(w[2494][2]),reflection_bounces=0,samples=1,shadows=True,work_profile='production-v1'),camera_optics=dict(version=3,mode='layered_zoom',content_aspect=[2,1],phase=[0,1,D],keys=keys,layers=[dict(mode=35,frequency=shake[10:13],amplitude=shake[4:7]),dict(mode=1,frequency=zero,amplitude=zero)]),point_shadow_casters=dict(version=2,exclude=[],lights=['point_2478']))
header=(a.repo/B/'bridge-opnv/bridge-opnv.nwgraph').read_text().split('node film ')[0]; param=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
text=header+f'node film nw.shader.film@1.0.0 frequency=frame residency=logical\n  param production {param(prod)}\n  param scene {param(scene)}\n  input geometry wire_{len(half)-2:02d}.out\n'
for k,h in half.items():text+=f'node {k} nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+' '.join(map(str,h))+'\n'
names=list(half)
for i,k in enumerate(names[1:]):
 prev=names[0] if not i else f'wire_{i-1:02d}'
 text+=f'node wire_{i:02d} nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a {prev}.out\n  input b {k}.out\n'
text+='node image nw.render.film@1.0.0 frequency=frame residency=gpu\n  input shader film.out\nnode present nw.render.present@1.0.0 frequency=frame residency=gpu\n  input image image.image\nlayout film 490 170\nlayout image 680 170\nlayout present 890 170\n'
a.out.write_text(text); print(sha256(text.encode()).hexdigest(),len(objects),(start,end),D)
