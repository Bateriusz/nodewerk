"""One source-linked, editable opaque study of Debris Event 27."""
from argparse import ArgumentParser
from collections import defaultdict
from hashlib import sha1,sha256
import json
import math
from pathlib import Path
import struct

NAMES={'debris_9241.k':('c325456c7fd64acc471aae210107ad9aaa168f01',1),
       'debris_9241_c.k':('8d1b57b9aa7469464fd70a02102df126871fd39a',0)}
BEG='references/farbrausch/studies/debris'
RANGE=(9988877,10341425)
SPLINE='a9acc5c448282bb0e81ef7701f04220178c6b9a2a71b37f5982d141a11d3b094'
F=lambda x:struct.unpack('<f',struct.pack('<I',x))[0]


def need(value,message):
    if not value:
        raise ValueError(message)


def authority(b,name):
    oid,buzz=NAMES[name]
    need(sha1(f'blob {len(b)}\0'.encode()+b).hexdigest()==oid,'source blob')
    pos=24
    def read(n):
        nonlocal pos
        value=struct.unpack_from('<'+'I'*n,b,pos)
        pos+=4*n
        return value
    def text():
        nonlocal pos
        n,=read(1)
        need(n<=16384 and pos+n<=len(b),'invalid author string')
        value=b[pos:pos+n].decode('latin1')
        pos+=((n+3)//4)*4
        return value
    ec,pc,oc,_=read(4)
    read(4)
    for _ in range(pc):
        read(8)
        text();text();text()
    ops=[]
    by=defaultdict(list)
    names=defaultdict(list)
    for i in range(oc):
        h=read(13)
        n=text()
        v=h[6]
        links=[text() for _ in range(v>>12&15)]
        raw=read(v&255)
        for _ in range(h[9]+(v>>20&7)):
            text()
        for _ in range(h[10]):
            a=read(8)
            k=a[5]
            if k==4:text()
            else:read({0:0,1:4,2:1,3:1,5:0,6:2,7:2}[k])
        ops.append((h,n,links,raw))
        if not h[11]:
            by[h[5],h[7],h[3]].append(i)
            if n:names[n].append(i)
    rows=[]
    for _ in range(ec):
        row=read(12);a=text();read(9);text();end=read(3)
        rows.append((row,a,end))
    for _ in range(pc):
        for _ in range(read(1)[0]):
            _,n,_,_=read(4)
            text()
            for _ in range(n):
                k,_=read(2);read(k*2)
    need(read(1)==(0xdeadbeef,),'section payload start')
    for i,(h,*_) in enumerate(ops):
        if i==7196:data=b[pos:pos+h[12]]
        pos+=4*((h[12]+3)//4)
    need(read(1)==(0xdeadbeef,),'section payload end')
    md=read(16)
    need(F(md[4])==196 and md[9]==buzz,'v14 SoundBPM and BuzzTiming')
    def child(i):
        h,n,l,r=ops[i]
        out=[]
        for j in by[h[5],h[7],h[3]-1]:
            o=ops[j][0]
            if o[2]>=h[2]+h[4] or o[2]+o[4]<=h[2]:continue
            if o[8]:
                c=child(j)
                if not c:continue
                j=c[0]
            out.append(j)
        return sorted(out,key=lambda j:ops[j][0][2])+[j for x in l if x for j in names[x]]
    live=set();walk=[666]
    while walk:
        x=walk.pop()
        if x not in live:
            live.add(x)
            walk.extend(child(x))
    active=[(i,r[0]) for i,(r,_,_) in enumerate(rows)
            if r[0] in live and not r[10] and r[1]<(704<<16) and r[2]>(680<<16)]
    r,n,e=rows[27]
    need(active==[(27,7214),(132,10474)] and n=='cam.tower.towers.01'
         and r[:3]==(7214,680<<16,704<<16) and e==(0,0x3f800000,0),
         'camera Event27 and separately active Post Event132')
    need(child(7212)==[7210,7204] and child(7204)==[7196] and ops[7196][0][0]==0x18,
         'actual one Shaker-driven spline')
    fixed=((7214,7212,7210,7206,7177,7174),
           (7210,7205,7195,7188),(7195,7189),
           (7174,7172,7163,15950,15949,15948,15943,15939),
           (15949,15947,16353,16352),(7174,7173,7168,7162,16157,16156),
           (16156,16155,16152,16138,16118,16095),
           (16156,16153,16149,16134,16112),(16152,16143,16106,16083,16056,16029))
    # Every admitted part has an active path from its *selected* tower
    # occurrence, rather than a globally found material name.
    routes=((15939,15933,15922,15911,15889,15873),
            (15939,15932,15921,15910,15893,15874),
            (16352,16347,16339,16313,16293,16252,16217,16202,16173),
            (16352,16347,16340,16312,16292,16266,16216),
            (16352,16346,16335,16317,16297,16267,16225),
            (16352,16348,16342,16319,16284,16263,16229),
            (16352,16348,16341,16320,16282,16264,16231),
            (16153,16149,16134,16112,16089),
            (16095,16067,16041,16012,15996,15963),
            (16095,16066,16042,16014,15997,15964),
            (16029,15998,15962,15957))
    for route in (*fixed,*routes):
        for i,j in zip(route,route[1:]):
            need(j in child(i),'actual active edge '+str((i,j)))
    rows_used=set().union(*fixed,*routes,{15891,15892,15986,15987,15974,16174,16111,
                         16011,16013,15999,15908,15909,16195,16133})
    need(all(ops[k][0][10]==0 for k in rows_used),'only selected static subtrees and clock')
    need(sha256(data).hexdigest()==SPLINE and struct.unpack_from('<4I',data)==(5,3,1,0),
         'five active keys; terminal editing sentinel is not another key')
    f=lambda i:tuple(map(F,ops[i][3]))
    w=lambda i:ops[i][3]
    for a,b,holder in ((15963,15987,16011),(15964,15986,16013),(15957,15974,15999),
                       (15873,15891,15908),(15874,15892,15909),(16173,16174,16195),
                       (16089,16111,16133)):
        need(b in child(holder) and w(a)[:3]==w(b)[:3] and w(a)[3]==15 and w(b)[3]==5
             and w(a)[4:]==w(b)[4:],'exact coplanar secondary geometry, not an independent shell')
    identity=(1.,1.,1.,0.,0.,0.)
    need(w(7212)[:3]==(4,3,0xff303840) and f(7212)[9:15]==(4096,.125,0,0,1,1)
         and f(7212)[20:24]==(0,0,1,1),'literal viewport field source')
    need(w(7204)[0]==35 and f(7204)[4:7]==(F(0x3c03126e),F(0x3c03126e),0)
         and f(7204)[10:13]==(11.875,11.875,0),'one original active sine layer')
    need(f(7172)==(1,1,1,0,-.25,0,-75,6,6) and f(7173)==identity+(-12,28.125,40)
         and f(7168)==(0,1.25,1.25,1.25,0,0,0,0,0,0),'distinct original tower placement')
    need(f(7205)==identity+(-24,0,0) and w(7188)[6]==2 and f(7188)[9:11]==(1,192),
         'real offset point caster')
    need(w(16339)==(0,1) and w(16138)==(0,5) and w(16106)==(0,1),'raw typed Center masks')
    need(f(16313)[:9]==identity+(43.5,0,0) and w(16313)[9:]==(2,0,0,0,0,0,0,0),
         'Clothing01 side-wall repeats')
    need(f(16083)[:9]==identity+(47.75,0,0) and w(16083)[9:]==(2,0,0,0,0,0,0,0),
         'Clothing02 lower side-wall repeats')
    need(f(16118)[:9]==(1,1,1,0,.5,0,0,0,0) and w(16118)[9:]==(2,0,0,0,0,0,0,0)
         and child(16095)==[16067,16066] and child(16041)==[16012,16011]
         and child(16042)==[16014,16013],'complete upper-wall Center cohort')
    need(child(16252)==[16217,16195] and child(16029)==[15998,15999]
         and child(16149)==[16134,16133],'complete side-wall centers and top box')
    need(all(w(x)[-2:]==(5,5) for x in
             (15911,15910,16217,16292,16297,16284,16282,16134,16012,16014,15998)),
         'UV-only transforms never move the original geometry')
    for route,mat in zip(routes,(31580,31613,12050,12050,12050,12048,12048,31613,12262,12262,12260),strict=True):
        need(mat in child(route[-2]),'actual independent preview material identity')
        raw=w(route[-1]);need(ops[route[-1]][0][0]==0x81 and raw[3]==15 and len(raw)==13
                          and f(route[-1])[7:]==(0,0,0,0,0,0),'literal whole opaque source cube')
    return data,{i:w(i) for i in rows_used|{7212,7204}},tuple(tuple(r) for r in routes)


def read_param(text,key):
    p='  param '+key+' '
    return json.loads(json.loads(next(v[len(p):] for v in text.splitlines() if v.startswith(p))))


def make(repo,picked):
    b,rows,routes=picked
    chart=lambda p:(-p[0]/32,p[1]/32,p[2]/32)
    rgb=lambda w:[((w>>s)&255)/255 for s in (16,8,0)]
    f=lambda i:tuple(map(F,rows[i]))
    keys=[]
    for i in range(5):
        _,t,x,y,z,rx,ry,rz,lens=struct.unpack_from('<I8f',b,64+36*i)
        keys.append([t,chart((x,y,z)),[rx,ry,rz],lens])
    clock=lambda beat:-(-(beat*8*1687*48000)//44100)
    need(tuple(map(clock,(680,704)))==RANGE,'absolute principal Buzz transport')
    D=RANGE[1]-RANGE[0]
    eye=keys[0][1]
    objects=[]
    half={}
    mats=(31580,31613,12050,12050,12050,12048,12048,31613,12262,12262,12260)
    palette={31580:(.37,.354,.336),31613:(.42,.402,.38),12050:(.34,.283,.257),
             12048:(.396,.34,.312),12262:(.48,.41,.38),12260:(.428,.367,.337)}
    for index,(route,mat) in enumerate(zip(routes,mats,strict=True)):
        box=route[-1]
        dims=f(box)[4:7]
        # Bit4 is set for these original cubes: bottoms at local y=0.
        center=(0.,dims[1]/2,0.)
        gain=1. if index<7 else 1.25
        size=tuple(x*gain/64 for x in dims)
        if index in (0,1,3,4,5,6,7,8,9):
            trans=next(f(i)[7:10] for i in route if i in (15933,15932,16340,16335,
                                                  16342,16341,16153,16067,16066))
            center=tuple(v+a for v,a in zip(center,trans,strict=True))
        if index==2:
            raw=f(16293)[7:10]
            spec=f(16313)[6:9]
            center=(0.,center[1]+raw[1],raw[2])
            # Complete first/second cohorts have matching flag5 overlays.
            # X Center midpoint of raw centers x=21.875 and +43.5 is 43.625.
            need(raw[0]==21.875 and spec==(43.5,0.,0.),'closed first side-wall midpoint')
            copies=[(x,center[1],center[2]) for x in (-spec[0]/2,spec[0]/2)]
        elif index==10:
            trans=f(16056)[7:10]
            spec=f(16083)[6:9]
            need(spec==(47.75,0.,0.),'closed low side-wall midpoint')
            copies=[(x,center[1]+trans[1],center[2]+trans[2]) for x in (-23.875,23.875)]
        elif index in (8,9):
            # Identity then Y half-turn. Both complete paired AABBs are
            # symmetric about X=Z=0, so Mesh_Center(0,5) leaves them unshifted.
            need(f(16067)[7:10]==(0,20,11.875) and f(16066)[7:10]==(23.875,20,0)
                 and f(15963)[4:7]==(48,20.25,.25)
                 and f(15964)[4:7]==(.25,20.25,23.5),'complete XZ midpoint')
            x,y,z=center
            copies=[center,(-x,y,-z)]
        else:
            copies=[center]
        name=f'box_{box}'
        half[name]=size
        for ordinal,p in enumerate(copies):
            x,y,z=p
            if index<7:
                # Source InitEuler at raw -1/4 Y maps (x,z)->(-z,x);
                # reflected-X chart converts its yaw to +90deg.
                anchor=(-z-75,y+6,x+6)
                rotation=[0,90,0]
            else:
                anchor=(x*gain-12,y*gain+28.125,z*gain+40)
                rotation=[0,0,0]
            objects.append(dict(id=f'box_{box}_{ordinal}',geometry=name,material=f'm_{mat}',
                                transform=dict(position=chart(anchor),rotation=rotation)))
    mats_rgb=[dict(id=f'm_{k}',base_color=[*v,1],roughness=1.,specular=0.,metallic=0.,
                   emission=[a*c for a,c in zip(rgb(rows[7189][0]),v,strict=True)])
              for k,v in palette.items()]
    lamp=f(7188)
    light=dict(id='point_7188',type='point',color=rgb(rows[7188][8]),range=lamp[10]/32,
               intensity=lamp[9],position=chart((lamp[3]-24,lamp[4],lamp[5])))
    scene=dict(format='nw13.scene',version=1,tick_rate_hz=48000,duration_ticks=D,cuts=[0],
               bounds=dict(minimum=[-4,-1,-5],maximum=[6,4,6]),objects=objects,lights=[light],
               materials=mats_rgb,cameras=[dict(id='camera_7196',shots=[dict(
                   id='source_event27_towers',start_tick=0,end_tick=D,position=eye,
                   target=[eye[0],eye[1],eye[2]+1],up=[0,1,0],projection=dict(aspect=2,
                   far=128,near=.125/32,fov_degrees=math.degrees(2*math.atan(.5))))])])
    zero=[0,0,0]
    prod=dict(geometry_budget={},rendering=dict(epsilon=.0005,height=1080,width=1920,max_distance=224,
                    max_steps=96,miss_radiance=rgb(rows[7212][2]),reflection_bounces=0,samples=1,
                    shadows=True,work_profile='production-v1'),
              camera_optics=dict(version=3,mode='layered_zoom',content_aspect=[2,1],phase=[0,1,D],keys=keys,
                  layers=[dict(mode=35,frequency=f(7204)[10:13],amplitude=f(7204)[4:7]),
                          dict(mode=1,frequency=zero,amplitude=zero)]),
              point_shadow_casters=dict(version=2,exclude=[],lights=['point_7188']))
    sample=repo/BEG/'bridge-opnv'/'bridge-opnv.nwgraph'
    raw=sample.read_bytes()
    need(sha256(raw).hexdigest()=='a1456bd828dc8120b83f2907e6724baff71ce0b4fdf31424487d7c3720ede2d0', 'stable stock authoring preamble')
    prefix=raw.decode().split('node film ')[0]
    param=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
    graph=prefix+'node film nw.shader.film@1.0.0 frequency=frame residency=logical\n'
    graph+='  param production '+param(prod)+'\n  param scene '+param(scene)+f'\n  input geometry geom_bank_{len(half)-2:02d}.out\n'
    for k,h in half.items():
        graph+=f'node {k} nw.geom.box@1.0.0 frequency=initialization residency=logical\n'
        graph+='  param half_extents '+' '.join(str(v) for v in h)+'\n'
    owners=list(half)
    for i,k in enumerate(owners[1:]):
        left=owners[0] if not i else f'geom_bank_{i-1:02d}'
        graph+=f'node geom_bank_{i:02d} nw.geom.library@1.0.0 frequency=initialization residency=logical\n'
        graph+=f'  input a {left}.out\n  input b {k}.out\n'
    graph+='''node image nw.render.film@1.0.0 frequency=frame residency=gpu
  input shader film.out
node present nw.render.present@1.0.0 frequency=frame residency=gpu
  input image image.image
layout film 490 170
layout image 680 170
layout present 890 170
'''
    for i,name in enumerate(owners):
        graph+=f'layout {name} 20 {120+i*105}\n'
    graph+=''.join(f'layout geom_bank_{i:02d} {180+i*28} {130+i*77}\n' for i in range(len(owners)-1))
    return graph


def entry(repo,inputs):
    result=[authority((inputs/name).read_bytes(),name) for name in NAMES]
    need(result[0]==result[1],'author twins disagree on selected active structure')
    return make(repo,result[0])


if __name__=='__main__':
    a=ArgumentParser()
    for arg in ('repo','inputs'):a.add_argument('--'+arg,type=Path,required=True)
    opt=a.parse_args()
    print(entry(opt.repo,opt.inputs),end='')
