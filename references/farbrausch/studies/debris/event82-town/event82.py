"""One source-linked, editable opaque study of Debris Event 82."""
from argparse import ArgumentParser
from collections import defaultdict
from hashlib import sha1,sha256
import json
import math
from pathlib import Path
import struct
import sys

NAMES={'debris_9241.k':('c325456c7fd64acc471aae210107ad9aaa168f01',1),
       'debris_9241_c.k':('8d1b57b9aa7469464fd70a02102df126871fd39a',0)}
BEG='references/farbrausch/studies/debris'
RANGE=(7873585,8226134)
SPLINE='dce3cf9808d903bddc707634af30dac833591a035bc22c9c74d6641b11d6e3f1'
PATHS=((5460,5451,5443),(5451,5442,5423,5748,5747,5740,5730,13497),
       (13497,13496,13495,13492,13479,13472,13471,13468,13465),
       (5451,5442,5410,5388,5361,19724,19717,19707,19691,19678),
       (19678,19665,19651,19632),(19678,19667,19641,19633),
       (19678,19666,19650,19634),(5442,5424,5401,5379),(5401,5385),(5401,5380))
# (scene transform, source mesh scale, load of the same original house).
TOWN_INSTANCES=((5741,5731,5721),(5744,5734,5723),(5745,5735,5724),(5746,5736,5725))
PATHS+=tuple((5747,parent,mesh,load,19724) for parent,mesh,load in TOWN_INSTANCES)
# Riser/roof band of a different building: all eight are direct source
# cuboids. The fourth wall has one extra UV-only transform (20202).
STAIR_ROOFS=(20195,20196,20197,20198)
STAIR_WALLS=(20199,20200,20201,20184)
STAIR_MATERIAL={**dict.fromkeys(STAIR_ROOFS,31501),**dict.fromkeys(STAIR_WALLS,12048)}
PATHS+=((5747,5743,5733,5722,19995,19980,19967,20285,20276),
        (20276,20261,20246,20225),(20276,20262,20247,20226),
        (20246,31501),(20247,12048),(20226,20202,20184))
# Direct source primitives of o.house.more01 (not its separate overlay
# and window draw groups). Group filtering is part of the proof.
MORE_DRAW_ORDER=(19361,19362,19364,19365,19366,19368,19367,19363)
MORE_MAT={**dict.fromkeys((19254,19255,19256,19257,19258,19259),12269),
          **dict.fromkeys((19293,19291,19292,19294,19295,19324),12051),
          **dict.fromkeys((19285,19287,19323,19284),31613),
          **dict.fromkeys((19289,19290),31580),
          **dict.fromkeys((19260,19261,19262,19263),12141)}
PATHS+=((5747,5742,5732,5719,19382,19380),)
# MS03 under the original 5726 street cluster: retain the full chosen
# opaque group, including two distinct two-copy source repeats.
MS03_MAT={18695:12050,18691:12050,18693:12050,18710:31501,18712:12050,
          18670:12050,18671:12050}
MS03_UV=(18737,18738,18739,18740)
MS03_REPEATS={18670:18692,18671:18694}
PATHS+=((5747,5726,5720,5718,5614,5610,5600,5592,18752,18751,18747),
        (18747,18737,18727,18709,18692,18670),
        (18747,18738,18724,18710),(18747,18739,18725,18711,18694,18671),
        (18747,18740,18726,18712),(18727,12050),(18724,31501),(18725,12050),(18726,12050))
# Two other authentic 5726 descendants; selected complete opaque groups.
# Primitive, material, repeat owner (zero means no repeat), inner offset.
MS01_SHAPE=((18133,12269,18159,0),(18132,12269,18159,0),(18158,31501,0,0))
MS05_SHAPE=((18154,12051,18198,0),(18153,12051,18198,0),
            (18138,12051,18174,18197),(18137,12051,18174,18197),
            (18196,31512,0,0),(18155,31501,0,18176))
MS_CLUSTERS=((5603,0,MS01_SHAPE),(5602,1,MS05_SHAPE))
MS_EXTRA_PATHS=((5610,5603,5594,18292,18273,18244),
                (18244,18210,18179,18159,18144,18133),
                (18144,18132),(18244,18211,18180,18158),
                (5610,5602,5593,18318,18305,18294),
                (18294,18279,18258,18223,18198,18175,18154),(18175,18153),
                (18223,18197,18174,18152,18138),(18152,18137),
                (18294,18280,18254,18224,18196),
                (18254,18225,18199,18176,18155),
                (18179,12269),(18180,31501),(18258,12051),(18224,31512),(18225,31501))
PATHS+=MS_EXTRA_PATHS
# MS02 opaque group: three direct closed boxes and four pairs after
# Mesh_Center. The source opcode table identifies 0xA6 as Mesh_Center
# and 0x93 as Mesh_DeleteFaces; the former never deletes faces.
MS02_MAT={18852:12256,18855:12256,18857:31512}
# (geometry branch center, multiply, cube, material, overlay center,
# overlay multiply, overlay cube, original X stride).
MS02_CENTERED=((18853,18840,18821,12256,18863,18848,18836,12.),
               (18854,18841,18822,12256,18864,18849,18837,36.25),
               (18851,18839,18820,12256,18861,18847,18835,60.5),
               (18856,18842,18823,31512,18866,18850,18838,36.25))
PATHS+=((5610,5604,5590,18912,18909,18901,18885,18881,18879,18876,18872,18867,18852),
        (18867,18855),(18879,18877,18873,18868,18857),(18872,12256),(18873,31512),
        (18881,18878,18875,18870),(18878,18874,18871))
PATHS+=tuple((18868 if mat==31512 else 18867,m,mul,k)
             for m,mul,k,mat,_,_,_,_ in MS02_CENTERED)
PATHS+=tuple((18871 if mat==31512 else 18870,m,mul,k)
             for _,_,_,mat,m,mul,k,_ in MS02_CENTERED)
# Literal closed wall/roof branches of the separate size01 19969 donor.
# primitive, source material, optional world translate/yaw, Z-repeat and Center.
ANNEX=((20647,12050,0,0,0),(20648,12046,0,0,0),
       (20574,12046,0,20589,20606),(20590,12046,20607,0,0),
       (20575,12050,0,20591,20604),(20592,12050,20603,0,0),
       (20593,31501,20602,0,0),(20594,31501,20601,0,0),
       (20600,31512,20620,0,0))
ANNEX_TRANSLATE={20607:(.25,-36.,0.,0.),20603:(.25,-32.,62.,0.),
                 20602:(0.,0.,62.,0.),20601:(0.,0.,66.,0.),20620:(0.,8.,0.,1.5)}
ANNEX_REPEAT={20589:40.,20591:36.}
PATHS+=((19980,19969,20670,20668,20660,20651,20647),(20651,12050),
        (20668,20659,20653,20648),(20653,12046),
        (20668,20661,20652,20645,20636,20623,20606,20589,20574),(20636,12046),
        (20623,20607,20590),(20652,20646,20635,20622,20604,20591,20575),
        (20635,12050),(20622,20603,20592),
        (20652,20644,20634,20621,20602,20593),(20634,31501),(20621,20601,20594),
        (20652,20642,20632,20620,20600),(20632,31512))
ROOF={19632:31512,19627:31580,19628:31580,19629:31580}
WALLS={19623:12050,19624:12050,19625:12050,19626:12050}
CUBES={**WALLS,**ROOF}
FIX=(1.,1.,1.,0.,0.,0.)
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
        if i==5443:data=b[pos:pos+h[12]]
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
            if r[0] in live and not r[10] and r[1]<(560<<16) and r[2]>(536<<16)]
    r,n,e=rows[82]
    need(active==[(82,5460)] and n=='cam.noise.01n' and r[:3]==(5460,536<<16,560<<16)
         and e==(0,0x3f800000,0),'actual Event82 sole selected viewport and closed full phase')
    for route in PATHS:
        for i,j in zip(route,route[1:]):
            need(j in child(i),'actual path '+str((i,j)))
    need(child(5451)==[5442,5443] and ops[5443][0][0]==0x18,
         'no Shaker or alternate driver')
    need(child(19633)==[19623,19624,19625,19626] and
         child(19634)==[19627,19629,19628],'literal opaque coverage')
    for node,material in ((19651,31512),(19641,12050),(19650,31580),(13468,24162)):
        need(material in child(node),'actual material owner')
    need(all(ops[k][0][10]==0 for k in set().union(*PATHS,CUBES.keys())),
         'selected static geometry, light and camera closure')
    fl=lambda i:tuple(map(F,ops[i][3]))
    need(fl(5410)==FIX+(154,0,-12) and fl(5388)==(0,1.25,1.25,1.25,0,0,0,0,0,0)
         and ops[19707][3]==(0,5),'actual X/Z Mesh_Center and parent house transform')
    # The full Center input includes a secondary textured pass, not a
    # shape omitted from the bounds. All eight overlay copies are exact
    # in geometry (their difference is only the UV option).
    need(child(19691)==[19678,19679,19677] and child(19679)[0]==19663
         and child(19677)[0]==19664 and
         set(child(19664))=={19645,19646,19647,19648,19642,19644,19643},
         'complete actual Center shape cohort')
    twins={19632:19663,19623:19645,19624:19646,19625:19647,19626:19648,
           19627:19642,19628:19643,19629:19644}
    need(all(ops[k][3][4:]==ops[v][3][4:] and ops[v][3][:4]==(1,1,1,5)
             for k,v in twins.items()),'secondary geometry changes centered bounds')
    need(fl(5740)==FIX+(0,-.125,0) and fl(5424)==FIX+(-24,0,0),'distinct road/lighting placement')
    need(all(ops[n][3][-2:]==(5,5) for n in (19665,19667,19666,13471)),
         'UV-only operations are not world transforms')
    need(ops[13465][3]==(2,16,16) and
         fl(13472)==(0,256,256,256,.5,0,0,0,0,0) and
         fl(13479)[:9]==FIX+(256,0,0) and ops[13479][3][9]==2 and
         fl(13492)[:9]==FIX+(0,0,256) and ops[13492][3][9]==2 and ops[13495][3]==(0,7),
         'original grid/repeat and XYZ-center')
    need(sha256(data).hexdigest()==SPLINE and struct.unpack_from('<4I',data)==(6,3,1,0),
         'exact six active Euler/zoom keys')
    need(ops[5451][3][:2]==(4,3) and fl(5451)[9:11]==(4096,.125),'actual source aperture/range')
    need(ops[5379][3][6]==2 and ops[5385][3][6]==0,
         'only the first closed point owns source shadows')
    for parent,mesh,load in TOWN_INSTANCES:
        need(ops[parent][0][0]==0xc3 and child(parent)==[mesh] and ops[mesh][0][0]==0x88
             and child(mesh)==[load] and child(load)==[19724] and ops[load][2]==['w1dsfef'],
             'distinct town instance lost its source or static SRT stack')
        place=fl(parent); scaled=fl(mesh)
        need(place[:4]==(1,1,1,0) and place[4] in (-.25,.25) and place[5]==0
             and scaled[:1]==(0,) and scaled[1]==scaled[2]==scaled[3]
             and scaled[1] in (1.25,1.375) and scaled[4:]==(0,0,0,0,0,0),
             'only the exact rigid quarter-turn and uniform source scaling are lowered')
    need(child(5743)==[5733] and ops[5743][0][0]==0xc3 and fl(5743)==FIX+(-72,0,182)
         and child(5733)==[5722] and ops[5733][0][0]==0x88
         and fl(5733)==(0,1,1.125,1,0,0,0,0,0,0),'second building placement and mesh scale')
    need(tuple(child(20225))==STAIR_ROOFS and tuple(child(20226))==STAIR_WALLS[:3]+(20202,)
         and all(ops[k][0][0]==0x89 and ops[k][3][-2:]==(5,5) for k in (20261,20262,20202)),
         'complete stepped roof/wall material groups, all transforms UV-only')
    need(all(ops[k][0][0]==0x81 and ops[k][0][10]==0 and ops[k][3][:4]==(1,1,1,15)
             and fl(k)[7:10]==(0,0,0) for k in STAIR_MATERIAL),'static bottom-Y axis-aligned cubes')
    need(child(5742)==[5732] and ops[5742][0][0]==0xc3
         and fl(5742)==(1,1,1,0,.75,0,-116,0,-72)
         and child(5732)==[5719] and ops[5732][0][0]==0x88
         and fl(5732)==(0,1.375,1.375,1.375,0,0,0,0,0,0),
         'distinct more01 occurrence, -quarter placement and source gain')
    need(tuple(child(19380))==MORE_DRAW_ORDER+(19359,19379),
         'more01 material group ordering or exclusion changed')
    more={}
    def opaque(i,material=None):
        op=ops[i][0][0]
        need(ops[i][0][10]==0,'more01 selected path is animated')
        kids=child(i)
        if op==0x92:
            for k in kids:
                opaque(k,material)
        elif op==0x89:
            need(len(kids)==1 and ops[i][3][-2:]==(5,5),'more01 transform is not UV-only')
            opaque(kids[0],material)
        elif op==0x96:
            need(material is None and len(kids)==2 and ops[kids[1]][0][0]==0xd3,
                 'more01 material ownership changed')
            opaque(kids[0],kids[1])
        else:
            need(op==0x81 and i not in more and ops[i][3][:4]==(1,1,1,15) and not kids
                 and fl(i)[7:10] in ((0,0,0),(0,.25,0)),'more01 primitive is not a bottom-Y cuboid')
            more[i]=material
    for i in MORE_DRAW_ORDER:
        opaque(i)
    need(more==MORE_MAT,'more01 exact 22 opaque primitives and owners')
    need(all(ops[k][0][0]==0xc3 for k in (5726,5600)) and fl(5726)==FIX+(12,0,56)
         and fl(5600)==FIX+(5,0,-18) and ops[5592][2]==['o.house.ms03'],
         'two actual placements for the separate MS03 cluster member')
    need(child(18751)==[18747,18749] and child(18747)==list(MS03_UV)
         and child(18709)==[18695,18692,18691,18693]
         and all(ops[k][0][0]==0x89 and ops[k][3][-2:]==(5,5) for k in MS03_UV),
         'full selected MS03 opaque group and UV-only transforms')
    need(ops[18711][0][0]==0x88 and fl(18711)==(0,1,1,1,0,0,0,0,0,-6),
         'outer MS03 crown translation follows its repeat')
    need(all(ops[m][0][0]==0x95 and ops[m][3][9:]==(2,0,0,0,0,0,0,0)
             and fl(m)[:9]==(1,1,1,0,.5,0,0,0,0) and child(m)==[k]
             for k,m in MS03_REPEATS.items()),
         'each MS03 repeat is two rigid instances; no random, UV-step or extrude')
    need(all(ops[k][0][0]==0x81 and ops[k][3][:4]==(1,1,1,15) and fl(k)[7:10]==(0,0,0)
             for k in MS03_MAT),'complete bottom-Y cube set for MS03')
    need(all(ops[k][0][0]==0xc3 for k in (5603,5602)) and fl(5603)==FIX+(-1,0,16)
         and fl(5602)==(1,1,1,0,.25,0,-31.375,0,26)
         and ops[5594][2]==['o.house.ms01'] and ops[5593][2]==['o.house.ms05'],
         'separate MS01/MS05 occurrence charts')
    need(child(18244)==[18210,18211] and child(18144)==[18133,18132]
         and child(18294)==[18279,18280] and child(18223)==[18198,18197]
         and child(18175)==[18154,18153] and child(18152)==[18138,18137]
         and child(18254)==[18224,18225],
         'complete selected MS01/MS05 opaque groups')
    need(all(ops[k][0][0]==0x89 and ops[k][3][-2:]==(5,5)
             for k in (18210,18211,18279,18280,18199)),
         'MS01/MS05 selected texture operations must not alter positions')
    need(all(ops[k][0][0]==0x95 and ops[k][3][9:]==(2,0,0,0,0,0,0,0)
             and fl(k)[:9]==(1,1,1,0,.5,0,0,0,0) for k in (18159,18198,18174))
         and all(ops[k][0][0]==0x88 and fl(k)==(0,1,1,1,0,0,0,9,0,-2) for k in (18197,18176)),
         'MS01/MS05 retain origin-half-turn pairs and post-repeat offsets')
    need(all(ops[k][0][0]==0x81 and ops[k][3][:4]==(1,1,1,15) and fl(k)[7:10]==(0,0,0)
             for k,_,_,_ in MS01_SHAPE+MS05_SHAPE),
         'selected MS01/MS05 complete bottom-Y cubes')
    need(ops[5604][0][0]==0xc3 and fl(5604)==(1,1,1,0,.25,0,30,0,0)
         and ops[5590][2]==['o.house.ms02'], 'separate MS02 source placement')
    need(child(18867)==[18853,18852,18854,18851,18855] and child(18868)==[18856,18857]
         and child(18870)==[18863,18862,18864,18861,18865] and child(18871)==[18866,18860],
         'exact MS02 diffuse and separate matte-excluded overlay closure')
    need(all(ops[k][0][0]==0x89 and ops[k][3][-2:]==(5,5) for k in (18876,18877))
         and all(ops[k][0][0]==0x81 and ops[k][3][:4]==(1,1,1,15) and fl(k)[7:10]==(0,0,0)
                 for k in MS02_MAT), 'distinct MS02 closed cuboids and UV-only transforms')
    for center,repeat,cube,_,overlay,orepeat,ocube,step in MS02_CENTERED:
        need(all(ops[k][0][0]==0xa6 and ops[k][3]==(0,1) for k in (center,overlay))
             and all(ops[k][0][0]==0x95 and fl(k)[:9]==FIX+(step,0,0)
                     and ops[k][3][9:]==(2,0,0,0,0,0,0,0) for k in (repeat,orepeat))
             and ops[cube][0][0]==ops[ocube][0][0]==0x81
             and ops[cube][3][:4]==(1,1,1,15) and ops[ocube][3][:4]==(1,1,1,5)
             and ops[cube][3][4:]==ops[ocube][3][4:] and fl(cube)[7:10]==(0,0,0),
             'Mesh_Center X mask, source repeat/translation and equivalent overlay geometry')
    need(child(20668)==[20661,20660,20659,20658,20666,20667]
         and child(20652)==[20645,20646,20644,20642,20643]
         and child(20623)==[20606,20607] and child(20622)==[20604,20603]
         and child(20621)==[20602,20601],
         'size01 selected annex closure and separately omitted groups')
    need(ops[20661][0][0]==0x88 and fl(20661)==(0,1,1,1,0,0,0,-16.125,0,0)
         and all(ops[k][0][0]==0x89 and ops[k][3][-2:]==(5,5)
                 for k in (20660,20659,20645,20646,20644,20642)),
         'annex X translation, UV-only transforms and prior placement')
    need(all(ops[k][0][0]==0x96 and ops[k][3]==(0,8)
             for k in (20651,20653,20636,20635,20634,20632))
         and all(ops[k][0][0]==0xd3 for k in (12046,12050,31501,31512)),
         'size01 annex actual brick and roof material owners')
    need(all(ops[k][0][0]==0x88 and fl(k)==(0,1,1,1,0,q,0,x,y,z)
             for k,(q,x,y,z) in ANNEX_TRANSLATE.items())
         and all(ops[k][0][0]==0x95 and fl(k)[:9]==FIX+(0,0,step)
                 and ops[k][3][9:]==(2,0,0,0,0,0,0,0) for k,step in ANNEX_REPEAT.items())
         and all(not pair or (ops[c][0][0]==0xa6 and ops[c][3]==(0,4)) for _,_,_,pair,c in ANNEX),
         'size01 original translated quarters and two whole-pair Z centers')
    need(all(ops[k][0][0]==0x81 and ops[k][3][:4]==(1,1,1,15) and fl(k)[7:10]==(0,0,0)
             for k,*_ in ANNEX), 'all selected size01 annex donors are closed unrotated bottom-Y cubes')
    ids=(5451,5379,5385,5380,*CUBES,5743,5733,*STAIR_MATERIAL,5742,5732,*MORE_MAT,5726,5600,18711,*MS03_MAT,5603,5602,18197,18176,
         *(k for k,_,_,_ in MS01_SHAPE+MS05_SHAPE),5604,*MS02_MAT,*(k for _,_,k,_,_,_,_,_ in MS02_CENTERED),*(n for p,m,_ in TOWN_INSTANCES for n in (p,m)))
    ids+=tuple(k for k,*_ in ANNEX)+tuple(ANNEX_TRANSLATE)+tuple(ANNEX_REPEAT)+(20661,)
    return data,{i:ops[i][3] for i in ids}


def read_param(text,key):
    p='  param '+key+' '
    return json.loads(json.loads(next(v[len(p):] for v in text.splitlines() if v.startswith(p))))


def make(repo,picked):
    data,rows=picked
    chart=lambda p:(-p[0]/32,p[1]/32,p[2]/32)
    rgb=lambda w:[((w>>s)&255)/255 for s in (16,8,0)]
    keys=[]
    for i in range(6):
        _,t,x,y,z,rx,ry,rz,lens=struct.unpack_from('<I8f',data,64+36*i)
        keys.append([t,chart((x,y,z)),[rx,ry,rz],lens])
    clock=lambda beat:-(-(beat*8*1687*48000)//44100)
    need(tuple(map(clock,(536,560)))==RANGE,'absolute principal Buzz transport')
    D=RANGE[1]-RANGE[0]
    position=keys[0][1]
    lamps=[]
    for i in (5379,5385):
        d=tuple(map(F,rows[i]))
        lamps.append(dict(id=f'point_{i}',type='point',color=rgb(rows[i][8]),range=d[10]/32,
                          intensity=d[9],position=chart((d[3]-24,d[4],d[5]))))
    palette={24162:(.32,.32,.32),12050:(.325,.285,.269),31512:(.351,.328,.315),31580:(.395,.369,.346),
             31501:(.351,.328,.315),12046:(.325,.285,.269),12048:(.325,.285,.269),12269:(.325,.285,.269),
             12051:(.325,.285,.269),12256:(.325,.285,.269),31613:(.351,.328,.315),12141:(.395,.369,.346)}
    ambient=rgb(rows[5380][0])
    materials=[dict(id=f'm_{k}',base_color=[*v,1],roughness=1.,specular=0.,metallic=0.,
                    emission=[a*c for a,c in zip(ambient,v,strict=True)]) for k,v in palette.items()]
    objects=[]
    half={}
    raw_bounds=[tuple(map(F,rows[i])) for i in CUBES]
    cx=.5*(min(d[10]-.5*d[4] for d in raw_bounds)+max(d[10]+.5*d[4] for d in raw_bounds))
    cz=.5*(min(d[12]-.5*d[6] for d in raw_bounds)+max(d[12]+.5*d[6] for d in raw_bounds))
    need((cx,cz)==(-50.,-39.),'whole author shape XZ midpoint')
    for i,k in CUBES.items():
        w=rows[i];d=tuple(map(F,w))
        need(w[:4]==(1,1,1,15) and d[7:10]==(0,0,0),'original centered-XZ, ground-Y source box flags')
        sx,sy,sz=d[4:7]
        x,y,z=d[10:13]
        # Bit4 gives bottom-Y. Center opcode uses the full shape X/Z
        # midpoint before the actual scaled outer placement at its origin.
        center=((x-cx)*1.25+154,(y+.5*sy)*1.25,(z-cz)*1.25-12)
        name=f'box_{i}'
        objects.append(dict(id=f'face_{i}',geometry=name,material=f'm_{k}',transform=dict(position=chart(center))))
        half[name]=[v*1.25/64 for v in (sx,sy,sz)]
    # The source Repeat is *not* implicit: these are four independent,
    # selected scene rows. Mesh scale precedes rigid scene rotation/offset.
    for parent,mesh,_ in TOWN_INSTANCES:
        d=tuple(map(F,rows[parent]))
        sign=1 if d[4]>0 else -1
        dx,dy,dz=d[6:9]
        gain=F(rows[mesh][1])
        for i,k in CUBES.items():
            src=tuple(map(F,rows[i]))
            x,y,z=src[10:13];sy=src[5]
            center=(dx+sign*(z-cz)*gain,dy+(y+sy/2)*gain,dz-sign*(x-cx)*gain)
            # chart reflects X, so the authored signed 90-degree yaw flips.
            objects.append(dict(id=f'town_{parent}_{i}',geometry=f'box_{i}',material=f'm_{k}',
                                transform=dict(position=chart(center),rotation=[0,-sign*90,0],
                                               scale=[gain/1.25]*3)))
    # No Mesh_Center in this occurrence. The stepped roof and risers use
    # their original local coordinates, then the Y-only gain, then the
    # scene offset. The positive half-size belongs above the bottom-Y anchor.
    gains=tuple(map(F,rows[5733][1:4]))
    offset=tuple(map(F,rows[5743][6:9]))
    for i,material in STAIR_MATERIAL.items():
        d=tuple(map(F,rows[i]))
        sx,sy,sz=d[4:7]
        x,y,z=d[10:13]
        center=tuple(v*g+off for v,g,off in zip((x,y+sy/2,z),gains,offset,strict=True))
        name=f'box_{i}'
        half[name]=[v*g/64 for v,g in zip((sx,sy,sz),gains,strict=True)]
        objects.append(dict(id=f'stepped_{i}',geometry=name,material=f'm_{material}',
                            transform=dict(position=chart(center))))
    # Apply each primitive's box-local yaw followed by the independent
    # rigid scene yaw. Mesh_Transform scales about the origin. Express the
    # exact composed chart yaw without fitting axis-aligned world bounds.
    more_gain=F(rows[5732][1])
    dx,dy,dz=tuple(map(F,rows[5742][6:9]))
    for i,material in MORE_MAT.items():
        sx,sy,sz,_,q,_,x,y,z=tuple(map(F,rows[i][4:]))
        center=(dx-z*more_gain,dy+(y+sy/2)*more_gain,dz+x*more_gain)
        name=f'box_{i}'
        half[name]=[v*more_gain/64 for v in (sx,sy,sz)]
        transform=dict(position=chart(center))
        if q==0:
            transform['rotation']=[0,90,0]
        objects.append(dict(id=f'more_{i}',geometry=name,material=f'm_{material}',transform=transform))
    # Draw MS03 independently of the adjacent houses and clothes-line
    # roots. The second repeat copy rotates about the mesh origin, not
    # the center of the primitive, before the inherited Z translation.
    offset=tuple(F(a)+F(b) for a,b in zip(rows[5726][6:9],rows[5600][6:9],strict=True))
    for k,material in MS03_MAT.items():
        sx,sy,sz,_,_,_,x,y,z=tuple(map(F,rows[k][4:]))
        yz=F(rows[18711][9]) if k==18671 else 0
        name=f'box_{k}'
        half[name]=[v/64 for v in (sx,sy,sz)]
        for instance,sign in enumerate((1,-1) if k in MS03_REPEATS else (1,)):
            pos=(offset[0]+x*sign,offset[1]+y+sy/2,offset[2]+z*sign+yz)
            transform=dict(position=chart(pos))
            if instance:
                transform['rotation']=[0,-180,0]
            objects.append(dict(id=f'ms03_{k}_{instance}',geometry=name,material=f'm_{material}',
                                transform=transform))
    for owner,quarter,group in MS_CLUSTERS:
        world_offset=tuple(F(a)+F(b) for a,b in zip(rows[5726][6:9],rows[owner][6:9],strict=True))
        for k,material,repeat,inner in group:
            sx,sy,sz,_,_,_,x,y,z=tuple(map(F,rows[k][4:]))
            ix,iy,iz=tuple(map(F,rows[inner][7:10])) if inner else (0,0,0)
            name=f'box_{k}'
            half[name]=[v/64 for v in (sx,sy,sz)]
            for instance,sign in enumerate((1,-1) if repeat else (1,)):
                xx,zz=x*sign+ix,z*sign+iz
                if quarter:
                    xx,zz=zz,-xx
                center=(world_offset[0]+xx,world_offset[1]+y+sy/2+iy,world_offset[2]+zz)
                transform=dict(position=chart(center))
                yaw=-(quarter+2*instance)*90
                if yaw:
                    transform['rotation']=[0,yaw,0]
                objects.append(dict(id=f'village_{owner}_{k}_{instance}',geometry=name,material=f'm_{material}',
                                    transform=transform))
    ms02_offset=tuple(F(a)+F(b) for a,b in zip(rows[5726][6:9],rows[5604][6:9],strict=True))
    for k,material in MS02_MAT.items():
        sx,sy,sz,_,_,_,x,y,z=tuple(map(F,rows[k][4:]))
        center=(ms02_offset[0]+z,ms02_offset[1]+y+sy/2,ms02_offset[2]-x)
        name=f'box_{k}'
        half[name]=[v/64 for v in (sx,sy,sz)]
        objects.append(dict(id=f'ms02_{k}',geometry=name,material=f'm_{material}',
                            transform=dict(position=chart(center),rotation=[0,-90,0])))
    for center_id,_,k,material,_,_,_,step in MS02_CENTERED:
        sx,sy,sz,_,_,_,x,y,z=tuple(map(F,rows[k][4:]))
        # Source box is bottom-Y. Multiply first in mesh X, and then
        # subtract the X midpoint of the two-copy bounding box, not the
        # midpoint of each primitive. Preserve Y and Z exactly.
        midpoint=.5*((x-sx/2)+(x+step+sx/2))
        name=f'box_{k}'
        half[name]=[v/64 for v in (sx,sy,sz)]
        for occurrence in (0,1):
            cx=x+occurrence*step-midpoint
            center=(ms02_offset[0]+z,ms02_offset[1]+y+sy/2,ms02_offset[2]-cx)
            objects.append(dict(id=f'ms02_pair_{center_id}_{occurrence}',geometry=name,material=f'm_{material}',
                                transform=dict(position=chart(center),rotation=[0,-90,0])))
    annex_origin=tuple(map(F,rows[5743][6:9]))
    for k,material,placement,pair,_ in ANNEX:
        sx,sy,sz,_,_,_,x,y,z=tuple(map(F,rows[k][4:]))
        half[f'box_{k}']=[sx/64,sy*gains[1]/64,sz/64]
        yaw,tx,ty,tz=ANNEX_TRANSLATE[placement] if placement else (0.,0.,0.,0.)
        if yaw:
            x,z=z,-x
        z_offsets=(0.,)
        if pair:
            dz=ANNEX_REPEAT[pair]
            midpoint=.5*((z-sz/2)+(z+dz+sz/2))
            z_offsets=(-midpoint,dz-midpoint)
        input_x=0. if k in (20647,20648) else F(rows[20661][7])
        for occurrence,delta in enumerate(z_offsets):
            point=(x+tx+input_x,y+sy/2+ty,z+tz+delta)
            center=tuple(v*g+off for v,g,off in zip(point,gains,annex_origin,strict=True))
            shape=dict(position=chart(center))
            if yaw:
                shape['rotation']=[0,-90,0]
            objects.append(dict(id=f'annex_{k}_{occurrence}',geometry=f'box_{k}',material=f'm_{material}',
                                transform=shape))
    uv=[]
    for i,x in enumerate((-128,128)):
        for j,z in enumerate((-128,128)):
            name=f'road_{i}_{j}'
            objects.append(dict(id=name,geometry='road_13497',material='m_24162',
                                transform=dict(position=chart((x,-.125,z)))))
            uv.append(dict(object=name,axis='y',front=1,uv_min=[99,0],uv_max=[3,96]))
    half['road_13497']=[4,.001953125,4]
    scene=dict(format='nw13.scene',version=1,tick_rate_hz=48000,duration_ticks=D,cuts=[0],
               bounds=dict(minimum=[-9,-1,-9],maximum=[9,4,9]),objects=objects,
               lights=lamps,materials=materials,cameras=[dict(id='camera_5443',shots=[dict(
                   id='noise_82_camera',start_tick=0,end_tick=D,position=position,
                   target=[position[0],position[1],position[2]+1],up=[0,1,0],
                   projection=dict(aspect=2,far=128,near=.125/32,fov_degrees=math.degrees(2*math.atan(.5))))])])
    zero=[0,0,0]
    prod=dict(geometry_budget={},rendering=dict(epsilon=.0005,height=1080,width=1920,max_distance=224,
                    max_steps=96,miss_radiance=rgb(rows[5451][2]),reflection_bounces=0,samples=1,
                    shadows=True,work_profile='production-v1'),
              camera_optics=dict(version=3,mode='layered_zoom',content_aspect=[2,1],phase=[0,1,D],keys=keys,
                  layers=[dict(mode=35,frequency=zero,amplitude=zero),dict(mode=1,frequency=zero,amplitude=zero)]),
              finite_receivers=dict(version=1,objects=uv),
              point_shadow_casters=dict(version=2,exclude=[o['object'] for o in uv],lights=['point_5379']))
    sample=repo/BEG/'bridge-opnv'/'bridge-opnv.nwgraph'
    prefix=sample.read_text().split('node film ')[0]
    param=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
    graph=prefix+'node film nw.shader.film@1.0.0 frequency=frame residency=logical\n'
    graph+='  param production '+param(prod)+'\n  param scene '+param(scene)+'\n  input geometry geom_scene_bank.out\n'
    for k,h in half.items():
        graph+=f'node {k} nw.geom.box@1.0.0 frequency=initialization residency=logical\n'
        graph+='  param half_extents '+' '.join(str(v) for v in h)+'\n'
    # Isolate the annex bank. Keep the existing bank's complete graph and
    # traversal order, then add one root rather than extending its old chain
    # beyond the standard geometry-library depth budget.
    annexe={f'box_{k}' for k,*_ in ANNEX}
    owners=[k for k in half if k not in annexe]
    annex_owners=[k for k in half if k in annexe]
    for bank,members in (('geom_bank',owners),('annex_bank',annex_owners)):
        for i,k in enumerate(members[1:]):
            left=members[0] if not i else f'{bank}_{i-1:02d}'
            graph+=f'node {bank}_{i:02d} nw.geom.library@1.0.0 frequency=initialization residency=logical\n'
            graph+=f'  input a {left}.out\n  input b {k}.out\n'
    graph+='node geom_scene_bank nw.geom.library@1.0.0 frequency=initialization residency=logical\n'
    graph+=f'  input a geom_bank_{len(owners)-2:02d}.out\n  input b annex_bank_{len(annex_owners)-2:02d}.out\n'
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
    graph+=''.join(f'layout {name} 2300 {120+i*105}\n' for i,name in enumerate(annex_owners))
    graph+=''.join(f'layout annex_bank_{i:02d} {2460+i*28} {130+i*77}\n' for i in range(len(annex_owners)-1))
    graph+='layout geom_scene_bank 300 82\n'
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
