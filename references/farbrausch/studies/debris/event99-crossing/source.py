"""Rebuild the selected source-owned scene from two locally held original revisions."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import json,struct,math,sys
a=ArgumentParser(description='Rebuild selected original Debris Event99 geometry and camera')
a.add_argument('--repo', type=Path, required=True)
a.add_argument('--inputs', type=Path, required=True)
a.add_argument('--out', type=Path, required=True)
a.add_argument('--perimeter',action='store_true',help='include the 15 selected closed perimeter walls')
a.add_argument("--side-shell",action="store_true",help="add selected original side-shell solids to the perimeter study")
opts=a.parse_args()
if opts.side_shell and not opts.perimeter:a.error("--side-shell requires --perimeter")
r=opts.repo
p=r/'references/farbrausch/studies/debris/event82-town/event82.py'
# Reuse the pinned independent Event82 binary container reader, not its scene.
source_bytes=p.read_bytes()
if sha256(source_bytes).hexdigest()!='46ca9d231fb28606221f1fff1d83346415a51e3822cafa1dc349af2ee692539a':
 raise ValueError('unexpected pinned source reader')
src=source_bytes.decode();i=src.index('    live=set();walk=[666]');needle='    for i,(h,*_) in enumerate(ops):';src=src.replace(needle,'    cam_blob=None\n'+needle,1).replace('        if i==5443:data=b[pos:pos+h[12]]','        if i==7308:cam_blob=b[pos:pos+h[12]]\n        if i==5443:data=b[pos:pos+h[12]]',1);i=src.index('    live=set();walk=[666]');e={'__name__':'peek_events'};exec(compile(src[:i]+'''    live=set(); todo=[666]
    while todo:
        i=todo.pop()
        if i not in live:
            live.add(i); todo.extend(child(i))
    return ops,child,rows,cam_blob,live
'''+src[i:],str(p),'exec'),e)
F=e['F']; raw=opts.inputs; start,end=(3290454,3525486); D=end-start;
root_path=[7339,7335,7328,7310,7595,7594]; brown=[*root_path,7585,7575,7562,14405,14404,14397,14393,15230,15220]; routes=[(*root_path,7584,13497,13496,13495,13492,13479,13472,13471,13468,13465),(*root_path,7582), (7339,7335,7314,7308),(7339,7335,7328,7312),(7339,7335,7328,7313),(10452,10448,10444,10441)]
for trio in [(15178,15158,15124),(15180,15159,15127),(15181,15160,15128),(15182,15161,15129),(15183,15162,15126)]:routes.extend([(*brown,15212,*trio),(*brown,15212,*trio[:2],11956)])
for trio in [(15111,15093,15081),(15110,15094,15082),(15109,15095,15083),(15108,15096,15084)]:routes.extend([(*brown,15209,15179,15156,15125,*trio),(*brown,15209,15179,15156,15125,*trio[:2],11956)])
routes.extend([(*brown,15208,15184,15163),(*brown,15208,15184,31501),(*brown,15210,15175,15166,15132,15105),(*brown,15210,15175,15166,15132,11956),(*brown,15209,15179,15157,15131,15107,15097,15085),(*brown,15209,15179,15157,15131,15107,15097,11956)])
need=e['need']; picked=[]
closed_faces=(15385,15386,15387,15388,15389,15390,15391,15392,15393,15394,15383,15382,15381,15380,15379)
shell_path=(*root_path,7588,7574,7561,14315,14314,14275,14274,14250,15242,15240)
perimeter=(*root_path,7585,7575,7562,14405,14404,14401,14394,14376,15403,15402,15401)
for name in e['NAMES']:
 o,c,s,cam,live=e['authority']((raw/name).read_bytes(),name)
 need([(i,q[0]) for i,(q,_,_) in enumerate(s) if q[0] in live and not q[10] and q[1]<(240<<16) and q[2]>(224<<16)]==[(99,7339),(134,10452)],'actual camera and independent post root ownership')
 need(s[99][1]=='cam.crossing.01' and s[99][0][1:3]==(224<<16,240<<16) and s[99][2]==(0,0x3f800000,0),'actual full uncropped phase')
 need(s[134][1]=='e.ipp.01' and s[134][0][1:3]==s[99][0][1:3] and s[134][2]==(0,0x3f800000,0),'independent original Post134 covers exactly the camera interval')
 need(o[10441][0][0]==116 and o[10441][3]==(31,0,4286611584,4288733439,4294967295,1008981772,1000593160,1068498944,1068498944,0,1061158912),'wrong source Glare recipe')
 need(sha256(cam).hexdigest()=='aaa9a70c34558954b85be3203390cb236d15c9317e8c03f6aae3185dd57a8a6b','original three measured keys')
 need(all(b in c(a) and not o[a][0][10] for path in routes for a,b in zip(path,path[1:])),'actual authored selected static route')
 need(all(o[k][0][0]==0x89 and o[k][3][-2:]==(5,5) for k in (15178,15180,15181,15182,15183,15111,15110,15109,15108,15208,15107,15166)),'all selected transforms are UV only')
 need(all(o[k][0][0]==0x81 and o[k][3][:4]==(1,1,1,15) for k in (15124,15127,15128,15129,15126,15081,15082,15083,15084,15163,15105,15085)), 'authored closed cuboids only')
 need(c(15212)==[15178,15180,15181,15182,15183] and c(15125)==[15111,15110,15109,15108], 'whole selected opaque groups only')
 need(o[15156][3][9:]==(4,1,1068498944,1059061760,0,0,0,0) and o[15157][3][9:]==(3,0,0,0,0,0,0,0),'four wall/three plate source vertical repeats')
 need(tuple(map(F,o[15156][3][:9]))==(1,1,1,0,0,0,0,9.25,0) and o[15156][3][:9]==o[15157][3][:9],'actual source 9.25 pitch and no spatial UV offset')
 extra=[]
 if opts.perimeter:
  need(tuple(c(15401)[:15])==closed_faces,'unexpected closed perimeter occurrence order')
 for face in (closed_faces if opts.perimeter else ()):
  mslot,=c(face); object_id,mat=c(mslot)
  need(o[face][0][0]==0x89 and o[face][3][-2:]==(5,5) and
       o[mslot][0][0]==0x96 and o[mslot][3]==(0,0) and mat==12050 and
       o[object_id][0][0]==0x81 and o[object_id][3][:4]==(1,1,1,15),'not an exact original closed perimeter wall')
  extra.append((face,mslot,object_id))
  route=(*perimeter,face,mslot,object_id)
  need(all(b in c(a) for a,b in zip(route,route[1:])),'perimeter used a wrong source parent')
 shell_routes=( (15229,15226,15217),(15236,15221,15207),(15237,15222,15205), (15232,15228,15204,15200,15170) )
 for link in shell_routes:
  route=(*shell_path,*link)
  need(all(b in c(a) for a,b in zip(route,route[1:])) and o[link[-1]][0][0]==0x81 and o[link[-1]][3][:4]==(1,1,1,15) and
       all(o[i][0][0]!=0x89 or o[i][3][-2:]==(5,5) for i in link),'not an exact closed side shell, or mesh-local UV typed differently')
 need(o[15228][0][0]==0x95 and o[15228][3][:9]==(1065353216,1065353216,1065353216,0,0,0,1111490560,0,0) and o[15228][3][9:]==(2,0,0,0,0,0,0,0), 'wrong axis of repeated original side wall')
 used=set().union(*routes,{*shell_path,11884},*(set(row) for row in shell_routes),{7326,7590,7591,7592,7576,7589,12050,*perimeter},*(set(row) for row in extra));picked.append(({i:o[i][3] for i in used},cam,tuple(extra)))
need(picked[0]==picked[1],'actual source-v14 selected values differ')
w,cam,perimeter_geometry=picked[0];chart=lambda p:(-p[0]/32,p[1]/32,p[2]/32);f=lambda i:tuple(map(F,w[i])); rgb=lambda v:[(v>>s&255)/255 for s in (16,8,0)]; keys=[]
for i in range(3):
 _,t,x,y,z,rx,ry,rz,zoo=struct.unpack_from('<I8f',cam,64+36*i); keys.append([t,chart((x,y,z)),[rx,ry,rz],zoo])
objects=[];half={}; outer=tuple(sum(v) for v in zip(f(7585)[6:9],f(7575)[6:9],f(14397)[6:9],strict=True)); need(outer==(160.,.125,19.),'actual brown house has three separate source translations')
closed=dict.fromkeys((15124,15127,15128,15129,15126,15081,15082,15083,15084,15085,15105),11956);closed[15163]=31501
for k,material in closed.items():
 sx,sy,sz,*_=f(k)[4:];tx,ty,tz=f(k)[10:13];yaw=f(k)[8];need(yaw in (0.,.25),'actual exact local quarter')
 half[f'brown_{k}']=[sx/64,sy/64,sz/64]; copies=4 if k in (15081,15082,15083,15084) else 3 if k==15085 else 1
 for n in range(copies):
  dx,dy,dz=(f(15209)[7:10] if k in (15081,15082,15083,15084,15085) else f(15210)[7:10] if k==15105 else (0,0,0))
  center=chart((outer[0]+tx+dx,outer[1]+ty+dy+sy/2+n*9.25,outer[2]+tz+dz));transform=dict(position=center)
  if yaw:transform['rotation']=[0,-90,0]
  objects.append(dict(id=f'brown_{k}_{n}',geometry=f'brown_{k}',material=f'm_{material}',transform=transform))
if opts.perimeter:
 wall_origin=tuple(sum(v) for v in zip(f(7585)[6:9],f(7575)[6:9],f(15402)[6:9],strict=True))
 need(wall_origin==(113.5,.125,30.),'original perimeter chart placement identity')
 for _,_,k in perimeter_geometry:
  sx,sy,sz,*_=f(k)[4:];tx,ty,tz=f(k)[10:13];yaw=f(k)[8]
  need(f(k)[7]==f(k)[9]==0 and yaw in (0.,.25),'unexpected perimeter primitive angle')
  name=f'perimeter_{k}';half[name]=[sx/64,sy/64,sz/64]
  position=chart((wall_origin[0]+tx,wall_origin[1]+ty+sy/2,wall_origin[2]+tz))
  transform=dict(position=position)
  if yaw:transform['rotation']=[0,-90,0]
  objects.append(dict(id=name,geometry=name,material='m_12050',transform=transform))
if opts.side_shell:
 shell_origin=tuple(sum(v) for v in zip(*(f(i)[6:9] for i in (7588,7574,14314,14274)),strict=True))
 need(shell_origin==(122.,.125,-62.),'scene-local source shell translation chain')
 need(f(14274)[:6]==(1,1,1,0,.25,0),'expected exact shell parent quarter rotation')
 for k in (15217,15207,15205,15170):
  sx,sy,sz,*_=f(k)[4:];tx,ty,tz=f(k)[10:13];qy=f(k)[8]
  need(f(k)[7]==f(k)[9]==0 and qy==.25,'wrong exact side shell box-local quarter')
  name=f'side_shell_{k}';half[name]=[sx/64,sy/64,sz/64]
  for copy in range(2 if k==15170 else 1):
   x_s,y_s,z_s=shell_origin
   center=chart((x_s+tz,y_s+ty+sy/2,z_s-tx-copy*48))
   objects.append(dict(id=f'{name}_{copy}',geometry=name,material='m_31501' if k==15217 else 'm_11884',transform=dict(position=center,rotation=[0,-180,0])))
road=[]
for i,z in enumerate((-128,128)):
 for j,x in enumerate((-128,128)):
  name=f'crossing_13497_{i}_{j}';objects.append(dict(id=name,geometry='street_top',material='m_24162',transform=dict(position=chart((x,0,z)))));road.append(dict(object=name,axis='y',front=1,uv_min=[99,0],uv_max=[3,96]))
half['street_top']=[4,.001953125,4]; matmap={11956:(.325,.285,.269),31501:(.351,.328,.315),24162:(.32,.32,.32)}
if opts.side_shell:matmap[11884]=(.266,.246,.222)
if opts.perimeter:matmap[12050]=(.325,.285,.269)
# Preserve both frozen material orders, including the original default graph.
if opts.perimeter:matmap={12050:matmap.pop(12050),**matmap}
ambient=rgb(w[7313][0]); materials=[dict(id=f'm_{k}',base_color=[*clr,1],roughness=1.,specular=0.,metallic=0.,emission=[v*a for v,a in zip(clr,ambient,strict=True)]) for k,clr in matmap.items()]
lamps=[]
for k in (7312,7582):
 a=f(k);lamps.append(dict(id=f'point_{k}',type='point',color=rgb(w[k][8]),range=a[10]/32,intensity=a[9],position=chart(a[3:6])))
position=keys[0][1];scene=dict(format='nw13.scene',version=1,tick_rate_hz=48000,duration_ticks=D,cuts=[0],bounds=dict(minimum=[-9,-1,-9],maximum=[9,4,9]),objects=objects,lights=lamps,materials=materials,cameras=[dict(id='camera_7308',shots=[dict(id='crossing_camera',start_tick=0,end_tick=D,position=position,target=[*position[:2],position[2]+1],up=[0,1,0],projection=dict(aspect=2,far=128,near=.125/32,fov_degrees=math.degrees(2*math.atan(.5))))])]); zero=[0,0,0]; shake=f(7314)
prod=dict(geometry_budget={},rendering=dict(epsilon=.0005,height=1080,width=1920,max_distance=224,max_steps=96,miss_radiance=rgb(w[7335][2]),reflection_bounces=0,samples=1,shadows=True,work_profile='production-v1'),camera_optics=dict(version=3,mode='layered_zoom',content_aspect=[2,1],phase=[0,1,D],keys=keys,layers=[dict(mode=35,frequency=shake[10:13],amplitude=shake[4:7]),dict(mode=1,frequency=zero,amplitude=zero)]),finite_receivers=dict(version=1,objects=road),point_shadow_casters=dict(version=2,exclude=[o['object'] for o in road],lights=['point_7312']))
B='references/farbrausch/studies/debris'
header=(r/B/'bridge-opnv'/'bridge-opnv.nwgraph').read_text().split('node film ')[0]; param=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
text=header+f'node film nw.shader.film@1.0.0 frequency=frame residency=logical\n  param production {param(prod)}\n  param scene {param(scene)}\n  input geometry wire_{len(half)-2:02d}.out\n'
for k,s in half.items():text+=f'node {k} nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+ ' '.join(map(str,s))+'\n'
names=list(half)
for i,k in enumerate(names[1:]):
 a=names[0] if not i else f'wire_{i-1:02d}'
 text+=f'node wire_{i:02d} nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a {a}.out\n  input b {k}.out\n'
text+='node image nw.render.film@1.0.0 frequency=frame residency=gpu\n  input shader film.out\nnode present nw.render.present@1.0.0 frequency=frame residency=gpu\n  input image image.image\nlayout film 490 170\nlayout image 680 170\nlayout present 890 170\n'
path=opts.out;path.write_text(text);print(str(path),sha256(text.encode()).hexdigest(),len(objects),'source window',start,end)
