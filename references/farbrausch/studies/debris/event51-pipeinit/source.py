"""Source-pinned Event 51: original cropped camera and bounded static house/road scene."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import struct,json,math
ROOT='references/farbrausch/studies/debris'
D=352548
C=470064
A=5640778
Z=5993326
CLOSED={15124:11956,15127:11956,15128:11956,15129:11956,15126:11956,15163:31501,15081:11956,15082:11956,15083:11956,15084:11956,15085:11956,15105:11956}
TRIOS=((15178,15158,15124),(15180,15159,15127),(15181,15160,15128),(15182,15161,15129),(15183,15162,15126))

def authority(repo,inputs):
    src=(repo/ROOT/'event82-town/event82.py').read_bytes()
    assert sha256(src).hexdigest()=='46ca9d231fb28606221f1fff1d83346415a51e3822cafa1dc349af2ee692539a'
    s=src.decode();s=s[:s.index('    active=[(i,r[0])')].replace('if i==5443:data=','if i==8810:data=')
    ns={};exec(s+'    return ops,rows,child,live,data\n',ns)
    F=ns['F'];head=(8828,8823,8812,8801,8764,8758,8751,8745,8738)
    brown=(14405,14404,14397,14393,15230,15220)
    routes=[(8828,8823,8813,8810),(8828,8823,8812,8801,8764,8758,8754,8746),
            (8828,8823,8812,8801,8764,8758,8752),
            (*head,8729,13497,13496,13495,13492,13479,13472,13471,13468,13465),
            (13468,24162)]
    for mother,load in ((8727,8720),(8730,8721)):
        prefix=(*head,mother,load,*brown)
        routes.extend([(*prefix,15212,*t) for t in TRIOS])
        routes.extend([(*prefix,15212,*t[:2],11956) for t in TRIOS])
        routes.extend([(*prefix,15208,15184,15163),(*prefix,15208,15184,31501)])
        # Same exact closed structure as prior reviewed Event99 donor, distinct occurrences.
        for trio in ((15111,15093,15081),(15110,15094,15082),(15109,15095,15083),(15108,15096,15084)):
            routes.extend([(*prefix,15209,15179,15156,15125,*trio),(*prefix,15209,15179,15156,15125,*trio[:2],11956)])
        routes.extend([(*prefix,15210,15175,15166,15132,15105),(*prefix,15210,15175,15166,15132,11956),
                       (*prefix,15209,15179,15157,15131,15107,15097,15085),(*prefix,15209,15179,15157,15131,15107,15097,11956)])
    ids=set().union(*routes)
    out=[]
    for name in ns['NAMES']:
        ops,rows,kids,live,cam=ns['authority']((inputs/name).read_bytes(),name)
        assert [i for i,(r,_,_) in enumerate(rows) if r[0] in live and not r[10] and r[1]<408<<16 and r[2]>384<<16]==[51]
        assert rows[51][0][:6]==(8828,384<<16,408<<16,0,0x3f800000,0) and rows[51][1:]==('cam.pipeinit.01',(0,1061158912,0))
        assert struct.unpack_from('<4I',cam)==(5,3,1,0) and struct.unpack_from('<3I',cam,32)==(0,0,0)
        assert all(y in kids(x) and not ops[x][0][10] for path in routes for x,y in zip(path,path[1:]))
        assert kids(15212)==[15178,15180,15181,15182,15183] and kids(15125)==[15111,15110,15109,15108]
        assert ops[15156][3][9:]==(4,1,1068498944,1059061760,0,0,0,0) and ops[15157][3][9:]==(3,0,0,0,0,0,0,0)
        assert tuple(map(F,ops[15156][3][:9]))==(1,1,1,0,0,0,0,9.25,0) and ops[15156][3][:9]==ops[15157][3][:9]
        assert tuple(map(F,ops[15209][3]))==(0,1,1,1,0,0,0,0,4.25,0) and tuple(map(F,ops[15210][3]))==(0,1,1,1,0,0,0,-4,42,1)
        assert all(ops[k][0][0]==0x89 and ops[k][3][-2:]==(5,5) for k in (15178,15180,15181,15182,15183,15111,15110,15109,15108,15107,15166))
        assert all(ops[k][0][0]==0x81 and ops[k][3][:4]==(1,1,1,15) for k in CLOSED)
        f=lambda k:tuple(map(F,ops[k][3]))
        assert f(8727)==(1,1,1,0,0,0,109,0,132.5) and f(8730)==(1,1,1,0,.75,0,-32.625,24,24)
        assert f(14397)==(1,1,1,0,0,0,46.5,0,-32) and ops[8746][3][6]==2 and ops[8813][3][0]==35 and ops[8823][3][:2]==(4,3)
        assert ops[13465][3]==(2,16,16) and f(13472)==(0,256,256,256,.5,0,0,0,0,0) and f(13479)[:9]==(1,1,1,0,0,0,256,0,0) and ops[13479][3][9]==2 and f(13492)[:9]==(1,1,1,0,0,0,0,0,256) and ops[13492][3][9]==2 and ops[13495][3]==(0,7)
        out.append((cam,{k:ops[k][3] for k in ids}))
    assert out[0]==out[1]
    return out[0],F

def make(repo,inputs):
    (cam,w),F=authority(repo,inputs)
    clock=lambda beat:-(-(beat*8*1687*48000)//44100)
    assert (clock(384),clock(408))==(A,Z) and D==Z-A and round(D/.75)==C
    chart=lambda p:(-p[0]/32,p[1]/32,p[2]/32)
    rgb=lambda v:[(v>>s&255)/255 for s in (16,8,0)]
    keys=[]
    for i in range(5):
        _,t,x,y,z,rx,ry,rz,zoo=struct.unpack_from('<I8f',cam,64+36*i)
        keys.append([t,chart((x,y,z)),[rx,ry,rz],zoo])
    objects=[];half={}
    for parent in (8727,8730):
        d=tuple(map(F,w[parent]));gain=d[4]
        for k,mat in CLOSED.items():
            sx,sy,sz,*_=map(F,w[k][4:]);tx,ty,tz=tuple(map(F,w[k][10:13]));yaw=F(w[k][8])
            offset=(0,4.25,0) if k in (15081,15082,15083,15084,15085) else (-4,42,1) if k==15105 else (0,0,0)
            copies=4 if k in (15081,15082,15083,15084) else 3 if k==15085 else 1
            name=f'brown_{k}'
            half[name]=[sx/64,sy/64,sz/64]
            for n in range(copies):
                x,y,z=tx+46.5+offset[0],ty+sy/2+n*9.25+offset[1],tz-32+offset[2]
                if gain==.75: xx,zz=-z,x
                else:xx,zz=x,z
                center=chart((xx+d[6],y+d[7],zz+d[8]))
                objects.append(dict(id=f'brown_{parent}_{k}_{n}',geometry=name,material=f'm_{mat}',transform=dict(position=center,rotation=[0,-360*(gain+yaw),0])))
    road=[]
    for i,z in enumerate((-128,128)):
        for j,x in enumerate((-128,128)):
            name=f'road_{i}_{j}';objects.append(dict(id=name,geometry='street_top',material='m_24162',transform=dict(position=chart((x,0,z)))))
            road.append(dict(object=name,axis='y',front=1,uv_min=[99,0],uv_max=[3,96]))
    half['street_top']=[4,.001953125,4]
    ambient=rgb(w[8752][0]);palette={11956:(.325,.285,.269),31501:(.351,.328,.315),24162:(.32,.32,.32)}
    mats=[dict(id=f'm_{k}',base_color=[*clr,1],roughness=1.,specular=0.,metallic=0.,emission=[v*a for v,a in zip(clr,ambient,strict=True)]) for k,clr in palette.items()]
    lamp=tuple(map(F,w[8746]));lights=[dict(id='point_8746',type='point',color=rgb(w[8746][8]),range=lamp[10]/32,intensity=lamp[9],position=chart(lamp[3:6]))]
    pos=keys[0][1]
    scene=dict(format='nw13.scene',version=1,tick_rate_hz=48000,duration_ticks=C,cuts=[0],bounds=dict(minimum=[-9,-1,-9],maximum=[9,4,9]),objects=objects,lights=lights,materials=mats,cameras=[dict(id='camera_8810',shots=[dict(id='pipeinit_51_carrier',start_tick=0,end_tick=C,position=pos,target=[*pos[:2],pos[2]+1],up=[0,1,0],projection=dict(aspect=2,far=128,near=.125/32,fov_degrees=math.degrees(2*math.atan(.5))))])])
    zero=[0,0,0];shake=tuple(map(F,w[8813]))
    prod=dict(geometry_budget={},rendering=dict(epsilon=.0005,height=1080,width=1920,max_distance=224,max_steps=96,miss_radiance=rgb(w[8823][2]),reflection_bounces=0,samples=1,shadows=True,work_profile='production-v1'),camera_optics=dict(version=3,mode='layered_zoom',content_aspect=[2,1],phase=[0,1,C],keys=keys,layers=[dict(mode=35,frequency=shake[10:13],amplitude=shake[4:7]),dict(mode=1,frequency=zero,amplitude=zero)]),finite_receivers=dict(version=1,objects=road),point_shadow_casters=dict(version=2,exclude=[o['object'] for o in road],lights=['point_8746']))
    param=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
    text=(repo/ROOT/'bridge-opnv/bridge-opnv.nwgraph').read_text().split('node film ')[0]
    text+=f'node film nw.shader.film@1.0.0 frequency=frame residency=logical\n  param production {param(prod)}\n  param scene {param(scene)}\n  input geometry wire_{len(half)-2:02d}.out\n'
    for k,h in half.items():text+=f'node {k} nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+' '.join(map(str,h))+'\n'
    names=list(half)
    for i,k in enumerate(names[1:]):
        left=names[0] if not i else f'wire_{i-1:02d}'
        text+=f'node wire_{i:02d} nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a {left}.out\n  input b {k}.out\n'
    return text+'node image nw.render.film@1.0.0 frequency=frame residency=gpu\n  input shader film.out\nnode present nw.render.present@1.0.0 frequency=frame residency=gpu\n  input image image.image\nlayout film 490 170\nlayout image 680 170\nlayout present 890 170\n'
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','out'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();a.out.write_text(make(a.repo,a.inputs))
