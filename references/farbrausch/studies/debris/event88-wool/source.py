"""Event88 actual moving one-sided road surfaces; stock finite patches route."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import struct,json,math
ROOT='references/farbrausch/studies/debris'
A,Z,D,C=9107505,9401296,293791,435246
def authority(repo,inputs):
    src=(repo/ROOT/'event82-town/event82.py').read_bytes()
    assert sha256(src).hexdigest()=='46ca9d231fb28606221f1fff1d83346415a51e3822cafa1dc349af2ee692539a'
    s=src.decode();s=s[:s.index('    active=[(i,r[0])')];s=s.replace('    ops=[]','    ops=[]\n    arows={}\n    spl=[]').replace('            if k==4:text()\n            else:read({0:0,1:4,2:1,3:1,5:0,6:2,7:2}[k])','            if k==4: arg=text()\n            else: arg=read({0:0,1:4,2:1,3:1,5:0,6:2,7:2}[k])\n            if i in (1915,1898,1886,1926):arows.setdefault(i,[]).append((a,arg))').replace('            _,n,_,_=read(4)\n            text()\n            for _ in range(n):\n                k,_=read(2);read(k*2)','            h=read(4);n=h[1]\n            nm=text();keys=[]\n            for _ in range(n):\n                k,z=read(2);keys.append((k,z,read(k*2)))\n            if nm=="rotbridge":spl.append((h,nm,keys))').replace('if i==5443:data=','if i==1899:data=')
    ns={};exec(s+'    return ops,rows,child,live,arows,spl,data\n',ns)
    F=ns['F'];out=[]
    route=(1936,1929,1916,1915,1898,1886,1861,1852)
    paths=[(1936,1929,1926,1899),(*route,1846,2383,2381,2378,2369,2363,13497,13496,13495,13492,13479,13472,13471,13468,13465),(13468,24162),(*route,1847,1835),(*route,1847,1838),(*route,1847,1837)]
    ids=set().union(*paths)
    for name in ns['NAMES']:
        ops,rows,child,live,an,spl,data=ns['authority']((inputs/name).read_bytes(),name)
        assert [i for i,(r,_,_) in enumerate(rows) if r[0] in live and not r[10] and r[1]<640<<16 and r[2]>620<<16]==[88]
        assert rows[88][0][:6]==(1936,620<<16,640<<16,0,0x3f800000,0) and rows[88][1:]==('cam.wool.04',(0,1059900621,0))
        assert struct.unpack_from('<4I',data)==(2,3,1,0) and struct.unpack_from('<3I',data,32)==(0,0,0)
        assert all(y in child(x) and (not ops[x][0][10] or x in (1915,1898,1886)) for path in paths for x,y in zip(path,path[1:]))
        assert an=={1886:[((1,1,3,2,0,0,0,0),()),((1,2,3,24,0,3,0,0),(1056964608,)),((1,3,3,148,3,5,0,0),())],1898:[((1,1,3,2,0,0,0,0),()),((1,2,3,24,0,3,0,0),(3267362816,)),((1,3,3,148,6,5,0,0),())],1915:[((1,1,3,2,0,0,0,0),()),((1,2,3,25,0,4,0,0),'rotbridge'),((1,3,3,151,6,5,0,0),())]}
        assert spl==[((3,3,0,0),'rotbridge',[(2,0,(0,0,1065353216,0)),(3,0,(0,0,1056702121,1074955746,1065353216,1115684864)),(2,0,(0,0,1065353216,0))])]
        f=lambda k:tuple(map(F,ops[k][3]))
        assert f(1861)==(1,1,1,0,-0.05000000074505806,0,0,-64,72) and f(2369)==(0,4,4,4,0,0,0,0,0,0)
        assert ops[13465][3]==(2,16,16) and f(13472)==(0,256,256,256,.5,0,0,0,0,0) and f(13479)[:9]==(1,1,1,0,0,0,256,0,0) and ops[13479][3][9]==2 and f(13492)[:9]==(1,1,1,0,0,0,0,0,256) and ops[13492][3][9]==2 and ops[13495][3]==(0,7)
        assert ops[1835][3][6]==2 and ops[1838][3][6]==0 and ops[1926][3][0]==35 and ops[1929][3][:2]==(4,3)
        out.append((data,{k:ops[k][3] for k in ids}))
    assert out[0]==out[1]
    return out[0],F

# Pinned kdoc.cpp KSplineChannel::Eval cubic spline: end segment slopes
# equal the local delta; neighboring slopes use actual nonuniform key times.
def spline(q):
    keys=((0.,0.),(.492177277803421,2.289421558380127),(1.,64.))
    if q<=0:return 0.
    if q>=1:return 64.
    k=0 if q<keys[1][0] else 1
    ta,a=keys[k];tb,b=keys[k+1];dt=tb-ta;dif=b-a;t=(q-ta)/dt
    d0=dif if not k else dt*(b-keys[k-1][1])/(tb-keys[k-1][0])
    d1=dif if k==1 else dt*(keys[k+2][1]-a)/(keys[k+2][0]-ta)
    return (((d0+d1-2*dif)*t+3*dif-2*d0-d1)*t+d0)*t+a

def source_point(p,q):
    # Original 1861 yaw before animated Z rotate then Z translation, Y spline.
    x,y,z=p;a=-.05000000074505806*math.tau
    x,z=math.cos(a)*x+math.sin(a)*z,-math.sin(a)*x+math.cos(a)*z+72
    y-=64;b=.5*q*math.tau
    x,y=math.cos(b)*x-math.sin(b)*y,math.sin(b)*x+math.cos(b)*y
    return [-x/32,(y+spline(q))/32,(z-96*q)/32]

def make(repo,inputs):
    (cam,w),F=authority(repo,inputs)
    clock=lambda beat:-(-(beat*8*1687*48000)//44100)
    assert (clock(620),clock(640))==(A,Z) and D==Z-A and round(D/0.675000011920929)==C
    chart=lambda p:(-p[0]/32,p[1]/32,p[2]/32);rgb=lambda v:[(v>>s&255)/255 for s in (16,8,0)]
    keys=[]
    for i in range(2):
        _,t,x,y,z,rx,ry,rz,zoo=struct.unpack_from('<I8f',cam,64+36*i)
        keys.append([t,chart((x,y,z)),[rx,ry,rz],zoo])
    ticks=sorted({round(C*i/256) for i in range(257)}|{D,round(C*.492177277803421)})
    curve=lambda point:[dict(tick=t,value=source_point(point,t/C),interpolation='linear') for t in ticks]
    rot=lambda q:[0,18.0000002682209,-180*q]
    objects=[]
    for i,z in enumerate((-512,512)):
        for j,x in enumerate((-512,512)):
            p=(x,0,z);name=f'road_{i}_{j}'
            objects.append(dict(id=name,geometry='street_patch',material='m_24162',transform=dict(position=source_point(p,0),rotation=rot(0)),tracks=[
                dict(channel='transform.position',keys=curve(p)),dict(channel='transform.rotation',keys=[dict(tick=0,value=rot(0)),dict(tick=C,value=rot(1),interpolation='linear')])]))
    ambient=rgb(w[1837][0]);clr=(.32,.32,.32)
    mats=[dict(id='m_24162',base_color=[*clr,1],roughness=1.,specular=0.,metallic=0.,emission=[v*a for v,a in zip(clr,ambient,strict=True)])]
    lights=[]
    for k in (1835,1838):
        d=tuple(map(F,w[k]));loc=d[3:6]
        lights.append(dict(id=f'point_{k}',type='point',color=rgb(w[k][8]),range=d[10]/32,intensity=d[9],position=source_point(loc,0),position_track=dict(keys=curve(loc))))
    pos=keys[0][1]
    scene=dict(format='nw13.scene',version=1,tick_rate_hz=48000,duration_ticks=C,cuts=[0],bounds=dict(minimum=[-60,-60,-60],maximum=[60,60,60]),objects=objects,lights=lights,materials=mats,cameras=[dict(id='camera_1899',shots=[dict(id='wool_88_carrier',start_tick=0,end_tick=C,position=pos,target=[*pos[:2],pos[2]+1],up=[0,1,0],projection=dict(aspect=2,far=128,near=.125/32,fov_degrees=math.degrees(2*math.atan(.5))))])])
    zero=[0,0,0];shake=tuple(map(F,w[1926]))
    prod=dict(geometry_budget={},rendering=dict(epsilon=.0005,height=1080,width=1920,max_distance=224,max_steps=96,miss_radiance=rgb(w[1929][2]),reflection_bounces=0,samples=1,shadows=True,work_profile='production-v1'),
            camera_optics=dict(version=3,mode='layered_zoom',content_aspect=[2,1],phase=[0,1,C],keys=keys,layers=[dict(mode=35,frequency=shake[10:13],amplitude=shake[4:7]),dict(mode=1,frequency=zero,amplitude=zero)]),
            finite_patches=dict(version=1,prototypes=[dict(geometry='street_patch',faces=[dict(origin=[-16,0,16],u=[32,0,0],v=[0,0,-32],corners=4,corner2=[1,1],sides='front')])]),
            point_shadow_casters=dict(version=2,exclude=[o['id'] for o in objects],lights=['point_1835']))
    param=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
    text=(repo/ROOT/'bridge-opnv/bridge-opnv.nwgraph').read_text().split('node film ')[0]
    return text+f'node film nw.shader.film@1.0.0 frequency=frame residency=logical\n  param production {param(prod)}\n  param scene {param(scene)}\n  input geometry street_patch.out\nnode street_patch nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents 16.001 0.001 16.001\nnode image nw.render.film@1.0.0 frequency=frame residency=gpu\n  input shader film.out\nnode present nw.render.present@1.0.0 frequency=frame residency=gpu\n  input image image.image\nlayout film 490 170\nlayout image 680 170\nlayout present 890 170\n'
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','out'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();a.out.write_text(make(a.repo,a.inputs))
