"""Partial Event87 source carrier. Retain the genuine animated row and selected geometry."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import json,struct,math

ROOT='references/farbrausch/studies/debris'
def authority(repo,inputs):
    p=repo/ROOT/'event82-town/event82.py';src=p.read_bytes()
    assert sha256(src).hexdigest()=='46ca9d231fb28606221f1fff1d83346415a51e3822cafa1dc349af2ee692539a'
    s=src.decode();s=s[:s.index('    active=[(i,r[0])')].replace('    ops=[]','    ops=[]\n    animation={}').replace(
        '            if k==4:text()\n            else:read({0:0,1:4,2:1,3:1,5:0,6:2,7:2}[k])',
        '            if k==4: arg=text()\n            else: arg=read({0:0,1:4,2:1,3:1,5:0,6:2,7:2}[k])\n            if i==1909:animation.setdefault(i,[]).append((a,arg))')
    s=s.replace('    for i,(h,*_) in enumerate(ops):','    camera=None\n    for i,(h,*_) in enumerate(ops):\n        if i==1914:camera=b[pos:pos+h[12]]')
    ns={};exec(s+'    return ops,rows,child,live,animation,camera\n',ns)
    F=ns['F'];cube=ns['CUBES']
    route=(1940,1933,1923,1909,1895,1879)
    paths=[(1940,1933,1927,1914),(*route,1877,2239,2238,2236,2230,2221,19724,19717,19707,19691,19678),
         (*route,1877,2239,2238,2233,2229,2219),(*route,1878,1862),(*route,1878,1864),(*route,1878,1863)]
    paths.extend(x for x in ns['PATHS'] if x[0]==19678)
    ids=set().union(*paths,cube)
    out=[]
    for name in ns['NAMES']:
        ops,rows,child,live,an,cam=ns['authority']((inputs/name).read_bytes(),name)
        active=[i for i,(row,_,_) in enumerate(rows) if row[0] in live and not row[10] and row[1]<(620<<16) and row[2]>(600<<16)]
        assert active==[87] and rows[87][0][:6]==(1940,600<<16,620<<16,0,0x3f800000,0) and rows[87][1:]==('cam.wool.03',(1036831949,1065353216,0))
        assert struct.unpack_from('<4I',cam)==(6,3,0,0) and struct.unpack_from('<3I',cam,32)==(0,0,0)
        for path in paths:
            assert all(y in child(x) and (not ops[x][0][10] or x==1909) for x,y in zip(path,path[1:])),path
        assert an[1909]==[((1,1,3,2,0,0,0,0),()),((7,1,3,2,0,0,0,0),()),((1,2,3,24,0,3,0,0),(1045220556,)),((7,2,3,24,0,3,0,0),(1123024896,)),((7,3,3,146,6,5,0,0),()),((1,3,3,146,3,5,0,0),())]
        d=lambda k:tuple(map(F,ops[k][3]))
        assert d(1909)==(1,1,1,0,0,0,0,0,0) and d(1895)==(1,1,1,0,-0.07000000774860382,0,0,-56,0)
        assert d(2236)==(1,1,1,0,.25,0,18.5,0,129.375) and d(2230)==(0,1.5,1.5,1.5,0,0,0,0,0,0)
        assert d(2233)==(1,1,1,0,0,0,-16,0,-52) and d(2229)[:9]==(1,1,1,0,0,0,16,0,0) and ops[2229][3][9:]==(16,0,0,0,0,0,0,0)
        assert ops[2219][3][:4]==(1,1,1,15) and d(2219)[4:7]==(.25,20,.25)
        assert ops[19707][3]==(0,5) and child(19691)==[19678,19679,19677]
        twins={19632:19663,19623:19645,19624:19646,19625:19647,19626:19648,19627:19642,19628:19643,19629:19644}
        assert child(19679)[0]==19663 and child(19677)[0]==19664 and set(child(19664))==set(twins.values())-{19663}
        assert all(ops[k][3][4:]==ops[v][3][4:] and ops[v][3][:4]==(1,1,1,5) for k,v in twins.items())
        assert child(19633)==[19623,19624,19625,19626] and child(19634)==[19627,19629,19628]
        assert all(m in child(k) for k,m in ((19651,31512),(19641,12050),(19650,31580)))
        assert all(ops[k][0][0]==0x81 and ops[k][3][:4]==(1,1,1,15) and d(k)[7:10]==(0,0,0) for k in cube)
        assert ops[1863][3][6]==2 and ops[1864][3][6]==0 and ops[1927][3][0]==35 and ops[1933][3][:2]==(4,3)
        out.append((cam,{k:ops[k][3] for k in ids}))
    assert out[0]==out[1]
    return out[0],cube,F

C=326433
L=32643
D=293790
def make(repo,inputs):
    (cam,w),cube,F=authority(repo,inputs)
    fp=lambda q:struct.unpack('<f',struct.pack('<f',q))[0]
    chart=lambda p:(-p[0]/32,p[1]/32,p[2]/32)
    rgb=lambda v:[(v>>s&255)/255 for s in (16,8,0)]
    keys=[]
    for i in range(6):
        _,t,x,y,z,rx,ry,rz,zoo=struct.unpack_from('<I8f',cam,64+36*i)
        keys.append([t,chart((x,y,z)),[rx,ry,rz],zoo])
    objects=[]; half={}
    raw=[tuple(map(F,w[i])) for i in cube]
    cx=.5*(min(m[10]-.5*m[4] for m in raw)+max(m[10]+.5*m[4] for m in raw))
    cz=.5*(min(m[12]-.5*m[6] for m in raw)+max(m[12]+.5*m[6] for m in raw))
    assert (cx,cz)==(-50.,-39.)
    for i,material in cube.items():
        d=tuple(map(F,w[i])); sx,sy,sz=d[4:7];x,y,z=d[10:13]
        name=f'house_{i}';half[name]=[v*1.5/64 for v in (sx,sy,sz)]
        center=chart((18.5+(z-cz)*1.5,(y+sy/2)*1.5,129.375-(x-cx)*1.5))
        objects.append(dict(id=name,geometry=name,material=f'm_{material}',transform=dict(position=center,rotation=[0,-90,0])))
    half['post_2219']=[.25/64,20/64,.25/64]
    for i in range(16):
        objects.append(dict(id=f'post_{i:02d}',geometry='post_2219',material='m_default_2219',transform=dict(position=chart((-16+16*i,10,-52)))))
    anchor=objects[8];assert anchor['id']=='post_00'
    ap=anchor['transform']['position']
    # Nodewerk row-vector Y angle is reflected from the source chart.
    # Rotation and parent Y have linear controls; the true anchor path is
    # curved because its actual source local center is not the origin.
    yaw=lambda q:-(fp(q*0.19999998807907104)-0.07000000774860382)*360
    def transform(pos,q):
        angle=math.radians(yaw(q));x,y,z=pos
        return [x*math.cos(angle)+z*math.sin(angle),y+(-56+120*q)/32,-x*math.sin(angle)+z*math.cos(angle)]
    ticks=sorted({round(C*i/64) for i in range(65)}|{L})
    def curve(position):return [dict(tick=t,value=transform(position,t/C),interpolation='linear') for t in ticks]
    anchor['transform']['position']=transform(ap,0);anchor['transform']['rotation']=[0,yaw(0),0]
    anchor['tracks']=[dict(channel='transform.position',keys=curve(ap)),dict(channel='transform.rotation',keys=[dict(tick=0,value=[0,yaw(0),0]),dict(tick=C,value=[0,yaw(1),0],interpolation='linear')])]
    for obj in objects:
        if obj is not anchor:
            obj['parent']=anchor['id'];obj['transform']['position']=[u-v for u,v in zip(obj['transform']['position'],ap,strict=True)]
    ambient=rgb(w[1862][0]);palette={12050:(.325,.285,.269),31512:(.351,.328,.315),31580:(.395,.369,.346),'default_2219':(.65,.65,.65)}
    materials=[dict(id=f'm_{k}',base_color=[*clr,1],roughness=1.,specular=0.,metallic=0.,emission=[x*y for x,y in zip(clr,ambient,strict=True)]) for k,clr in palette.items()]
    lamps=[]
    for k in (1863,1864):
        d=tuple(map(F,w[k]));loc=chart(d[3:6]);lamps.append(dict(id=f'point_{k}',type='point',color=rgb(w[k][8]),range=d[10]/32,intensity=d[9],position=transform(loc,0),position_track=dict(keys=curve(loc))))
    pos=keys[0][1]
    scene=dict(format='nw13.scene',version=1,tick_rate_hz=48000,duration_ticks=C,cuts=[0],bounds=dict(minimum=[-12,-12,-12],maximum=[12,12,12]),
         objects=objects,lights=lamps,materials=materials,cameras=[dict(id='camera_1914',shots=[dict(id='wool_87_carrier',start_tick=0,end_tick=C,
         position=pos,target=[*pos[:2],pos[2]+1],up=[0,1,0],projection=dict(aspect=2,far=128,near=.125/32,fov_degrees=math.degrees(2*math.atan(.5))))])])
    zero=[0,0,0];shake=tuple(map(F,w[1927]))
    prod=dict(geometry_budget={},rendering=dict(epsilon=.0005,height=1080,width=1920,max_distance=224,max_steps=96,
              miss_radiance=rgb(w[1933][2]),reflection_bounces=0,samples=1,shadows=True,work_profile='production-v1'),
              camera_optics=dict(version=3,mode='layered_zoom',content_aspect=[2,1],phase=[0,1,C],keys=keys,layers=[
                  dict(mode=35,frequency=shake[10:13],amplitude=shake[4:7]),dict(mode=1,frequency=zero,amplitude=zero)]),
              point_shadow_casters=dict(version=2,exclude=[],lights=['point_1863']))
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
