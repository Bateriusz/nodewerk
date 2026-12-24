"""Actual Event87 animated road and separate two tilted bridge donor repeats."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import struct,json,math,sys
ROOT='references/farbrausch/studies/debris'
BASE='6d352131ca649bbeb5894946ce11152fbc0b675e8c9d8ed1f3c7653329e4899f'
C,L,D=326433,32643,293790
CUBES=(32804,32805,32823,32923)
def authority(repo,inputs):
    src=(repo/ROOT/'event82-town/event82.py').read_bytes()
    assert sha256(src).hexdigest()=='46ca9d231fb28606221f1fff1d83346415a51e3822cafa1dc349af2ee692539a'
    s=src.decode();s=s[:s.index('    active=[(i,r[0])')];s=s.replace('    ops=[]','    ops=[]\n    arows={}').replace('            if k==4:text()\n            else:read({0:0,1:4,2:1,3:1,5:0,6:2,7:2}[k])','            if k==4: arg=text()\n            else: arg=read({0:0,1:4,2:1,3:1,5:0,6:2,7:2}[k])\n            if i==1909:arows.setdefault(i,[]).append((a,arg))')
    ns={};exec(s+'    return ops,rows,child,live,arows\n',ns)
    F=ns['F'];out=[]
    route=(1940,1933,1923,1910,1896,1883,33101,33100,33099,33098,33095,32931,32920)
    road=(1940,1933,1923,1909,1895,1879,1877,2239,2238,2231,2226,2208,13497,13496,13495,13492,13479,13472,13471,13468,13465)
    routes=[(*route,32901,32877,32859,32840,32824,32812,32804),(*route,32900,32876,32860,32841,32825,32813,32805),(*route,32904,32854,32836,32823),(*route,32902,32881,32858,32839,32965,32957,32951,32943,32933,32923),(32812,32514),(32813,32514),(32836,32514),(32943,32514),road,(13468,24162),(1940,1933,1923,1909,1895,1879,1878,1862),(1940,1933,1923,1909,1895,1879,1877,2239,2238,2233,2229,2219)]
    ids=set().union(*routes)
    for name in ns['NAMES']:
        ops,rows,child,live,an=ns['authority']((inputs/name).read_bytes(),name)
        assert [i for i,(r,_,_) in enumerate(rows) if r[0] in live and not r[10] and r[1]<620<<16 and r[2]>600<<16]==[87]
        assert rows[87][0][:6]==(1940,600<<16,620<<16,0,0x3f800000,0) and rows[87][1:]==('cam.wool.03',(1036831949,1065353216,0))
        assert all(y in child(x) and (not ops[x][0][10] or x==1909) for path in routes for x,y in zip(path,path[1:]))
        assert an[1909]==[((1,1,3,2,0,0,0,0),()),((7,1,3,2,0,0,0,0),()),((1,2,3,24,0,3,0,0),(1045220556,)),((7,2,3,24,0,3,0,0),(1123024896,)),((7,3,3,146,6,5,0,0),()),((1,3,3,146,3,5,0,0),())]
        f=lambda k:tuple(map(F,ops[k][3]))
        assert f(1909)==(1,1,1,0,0,0,0,0,0) and f(1895)==(1,1,1,0,-0.07000000774860382,0,0,-56,0)
        assert f(2226)==(0,4,4,4,0,0,0,0,0,0) and ops[13496][3]==(0,)
        assert ops[13465][0][0]==0x9d and ops[13465][3]==(2,16,16) and f(13472)==(0,256,256,256,.5,0,0,0,0,0) and f(13479)[:9]==(1,1,1,0,0,0,256,0,0) and ops[13479][3][9]==2 and f(13492)[:9]==(1,1,1,0,0,0,0,0,256) and ops[13492][3][9]==2 and ops[13495][3]==(0,7)
        assert all(ops[k][0][0]==0x81 and ops[k][3][3]==5 for k in CUBES)
        assert all(ops[k][0][0]==0x89 and ops[k][3][-2:]==(5,5) for k in (32859,32840,32824,32860,32841,32825,32904,32854,32951))
        assert f(1910)==(1.125,1.125,1.125,0,0,.125,84,140.375,-46.5) and f(1896)[:9]==(1,1,1,0,0,0,0,0,-32) and ops[1896][3][9:]==(3,0,0,0,0,0,0,0)
        assert f(33100)==(0,1,1,1,0,0,0,0,0,16) and ops[33098][3]==(0,)
        assert f(32877)==(0,1,1,1,0,0,0,7.375,1,0)==f(32876)
        assert all(ops[k][3][:9]==(1065353216,1065353216,1065353216,0,1056964608,0,0,0,0) and ops[k][3][9:]==(2,0,0,0,0,0,0,0) for k in (32901,32900,32858))
        assert f(32957)==(0,1,1.125,1,0,0,0,8.25,-.125,0)
        assert f(32881)[:9]==(1,1,1,0,0,0,0,0,8) and ops[32881][3][9:]==(4,0,0,0,0,0,0,0)
        assert f(32902)==(0,1,1,1,0,0,0,0,0,-12)
        out.append({k:ops[k][3] for k in ids})
    assert out[0]==out[1]
    return out[0],F

def read(raw,key):
    p='  param '+key+' ';return json.loads(json.loads(next(v[len(p):] for v in raw.splitlines() if v.startswith(p))))
def make(repo,inputs,base):
    w,F=authority(repo,inputs);raw=base.read_text();assert sha256(raw.encode()).hexdigest()==BASE
    sc,pr=read(raw,'scene'),read(raw,'production');assert len(sc['objects'])==24 and sc['duration_ticks']==C
    anchor=next(o for o in sc['objects'] if o['id']=='post_00')
    ap=(.5,10/32,-52/32)
    added=[];sizes={}
    for i,z in enumerate((-512,512)):
        for j,x in enumerate((-512,512)):
            p=(-x/32,0,z/32);name=f'wool_road_{i}_{j}'
            added.append(dict(id=name,geometry='wool_street_patch',material='m_24162',parent='post_00',transform=dict(position=[u-v for u,v in zip(p,ap)])))
    sizes['wool_street_patch']=[16.001,.001,16.001]
    f=lambda k:tuple(map(F,w[k]));g=1.125;a=math.tau*f(1910)[5]
    for k in CUBES:
        sx,sy,sz=f(k)[4:7];x,y,z=f(k)[10:13];y+=sy*.5
        if k in (32804,32805):x+=7.375;y+=1
        if k==32923:x+=8.25;y=y*1.125-.125;sy*=1.125
        sizes[f'bridge87_{k}']=[v*g/64 for v in (sx,sy,sz)]
        pairs=range(1) if k==32823 else range(2);along=range(4) if k==32923 else range(1)
        for rep in range(3):
            for i in pairs:
                for n in along:
                    xx,zz=((x,z) if not i else (-x,-z))
                    if k==32923:zz+=-12+n*8
                    zz+=16-rep*32
                    center=[-(g*(math.cos(a)*xx-math.sin(a)*y)+84)/32,(g*(math.sin(a)*xx+math.cos(a)*y)+140.375)/32,(g*zz-46.5)/32]
                    name=f'bridge87_{rep}_{k}_{i}_{n}'
                    added.append(dict(id=name,geometry=f'bridge87_{k}',material='m_32514',transform=dict(position=center,rotation=[0,-180*i,-45])))
    assert len(added)==43
    sc['objects']+=added
    rgb=lambda v:[(v>>s&255)/255 for s in (16,8,0)];ambient=rgb(w[1862][0])
    for k,clr in ((24162,(.32,.32,.32)),(32514,(.22,.25,.26))):
        sc['materials'].append(dict(id=f'm_{k}',base_color=[*clr,1],roughness=1.,specular=0.,metallic=0.,emission=[v*a for v,a in zip(clr,ambient,strict=True)]))
    sc['bounds']=dict(minimum=[-60,-60,-60],maximum=[60,60,60])
    pr['finite_patches']=dict(version=1,prototypes=[dict(geometry='wool_street_patch',faces=[dict(origin=[-16,0,16],u=[32,0,0],v=[0,0,-32],corners=4,corner2=[1,1],sides='front')])])
    pr['point_shadow_casters']['exclude']+=[o['id'] for o in added]
    enc=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
    text='\n'.join('  param scene '+enc(sc) if x.startswith('  param scene ') else '  param production '+enc(pr) if x.startswith('  param production ') else '  input geometry wool87_new_bank_04.out' if x=='  input geometry wire_07.out' else x for x in raw.split('\n'))
    extra=''
    for i,(name,h) in enumerate(sizes.items()):
        extra+=f'node {name} nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+' '.join(map(str,h))+'\n'
        left='wire_07' if not i else f'wool87_new_bank_{i-1:02d}'
        extra+=f'node wool87_new_bank_{i:02d} nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a {left}.out\n  input b {name}.out\n'
    return text.replace('node image ',extra+'node image ',1)
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','base','out'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();a.out.write_text(make(a.repo,a.inputs,a.base))
