"""Actual independent static closed opaque lowshadow bridge branch, Event88."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import struct,json,math,sys
ROOT='references/farbrausch/studies/debris';sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import source
CUBES=(32804,32805,32823,32923)
def authority(repo,inputs):
    src=(repo/ROOT/'event82-town/event82.py').read_bytes()
    assert sha256(src).hexdigest()=='46ca9d231fb28606221f1fff1d83346415a51e3822cafa1dc349af2ee692539a'
    s=src.decode();s=s[:s.index('    active=[(i,r[0])')];ns={};exec(s+'    return ops,rows,child,live\n',ns)
    F=ns['F'];out=[]
    route=(1936,1929,1916,1900,1885,1874,33101,33100,33099,33098,33095,32931,32920)
    routes=[(*route,32901,32877,32859,32840,32824,32812,32804),(*route,32900,32876,32860,32841,32825,32813,32805),(*route,32904,32854,32836,32823),(*route,32902,32881,32858,32839,32965,32957,32951,32943,32933,32923),(32812,32514),(32813,32514),(32836,32514),(32943,32514)]
    ids=set().union(*routes)
    for name in ns['NAMES']:
        ops,rows,child,live=ns['authority']((inputs/name).read_bytes(),name)
        assert [i for i,(r,_,_) in enumerate(rows) if r[0] in live and not r[10] and r[1]<640<<16 and r[2]>620<<16]==[88]
        assert all(y in child(x) and not ops[x][0][10] for path in routes for x,y in zip(path,path[1:]))
        assert all(ops[k][0][0]==0x81 and ops[k][3][3]==5 for k in CUBES)
        assert all(ops[k][0][0]==0x89 and ops[k][3][-2:]==(5,5) for k in (32859,32840,32824,32860,32841,32825,32904,32854,32951))
        assert all(ops[k][0][0] in (0x81,0x2,0x1,0x88,0x89,0x92,0xb0,0x95,0x96,0xc3,0xc1,0xf0,0x6,0xd3) for k in ids)
        f=lambda k:tuple(map(F,ops[k][3]))
        assert f(1900)==(1.125,1.125,1.125,0,0,0.01600000075995922,.5,17,-68) and f(1885)==(0,.625,.625,.625,0,0,0,0,.5,13) and f(33100)==(0,1,1,1,0,0,0,0,0,16) and ops[33098][3]==(0,)
        assert f(32877)==(0,1,1,1,0,0,0,7.375,1,0)==f(32876)
        assert all(ops[k][3][:9]==(1065353216,1065353216,1065353216,0,1056964608,0,0,0,0) and ops[k][3][9:]==(2,0,0,0,0,0,0,0) for k in (32901,32900,32858))
        assert f(32957)==(0,1,1.125,1,0,0,0,8.25,-.125,0)
        assert f(32881)[:9]==(1,1,1,0,0,0,0,0,8) and ops[32881][3][9:]==(4,0,0,0,0,0,0,0)
        assert f(32902)==(0,1,1,1,0,0,0,0,0,-12)
        out.append({k:ops[k][3] for k in ids})
    assert out[0]==out[1]
    return out[0],F

def make(repo,inputs):
    w,F=authority(repo,inputs);raw=source.make(repo,inputs)
    assert sha256(raw.encode()).hexdigest()=='bf558f69fb5ffe42a6d0304b7eda48dc83e95cea6409871b9f81fc8fee07a20c'
    def read(key):
        p='  param '+key+' ';return json.loads(json.loads(next(v[len(p):] for v in raw.splitlines() if v.startswith(p))))
    sc,prod=read('scene'),read('production')
    f=lambda k:tuple(map(F,w[k]));g=.625*1.125;a=math.tau*f(1900)[5]
    sizes={};added=[]
    for k in CUBES:
        sx,sy,sz=f(k)[4:7];x,y,z=f(k)[10:13];y+=sy*.5
        if k in (32804,32805):x+=7.375;y+=1
        if k==32923:x+=8.25;y=y*1.125-.125;sy*=1.125
        sizes[f'bridge_{k}']=[v*g/64 for v in (sx,sy,sz)]
        pairs=range(1) if k==32823 else range(2)
        along=range(4) if k==32923 else range(1)
        for i in pairs:
            for n in along:
                xx,zz=((x,z) if not i else (-x,-z))
                if k==32923:zz+=-12+n*8
                zz+=16
                xx*=.625;yy=y*.625+.5;zz=zz*.625+13
                center=[-(1.125*(math.cos(a)*xx-math.sin(a)*yy)+.5)/32,(1.125*(math.sin(a)*xx+math.cos(a)*yy)+17)/32,(1.125*zz-68)/32]
                name=f'bridge_{k}_{i}_{n}'
                added.append(dict(id=name,geometry=f'bridge_{k}',material='m_32514',transform=dict(position=center,rotation=[0,-180*i,-f(1900)[5]*360])))
    assert len(added)==13
    sc['objects']+=added
    rgb=lambda v:[(v>>s&255)/255 for s in (16,8,0)]
    ambient=rgb(3162192);clr=(.22,.25,.26)
    sc['materials'].append(dict(id='m_32514',base_color=[*clr,1],roughness=1.,specular=0.,metallic=0.,emission=[v*a for v,a in zip(clr,ambient,strict=True)]))
    prod['point_shadow_casters']['exclude']+=[o['id'] for o in added]
    enc=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
    text='\n'.join('  param scene '+enc(sc) if x.startswith('  param scene ') else '  param production '+enc(prod) if x.startswith('  param production ') else '  input geometry geom_bank_03.out' if x=='  input geometry street_patch.out' else x for x in raw.split('\n'))
    extra=''
    for i,(name,h) in enumerate(sizes.items()):
        extra+=f'node {name} nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+' '.join(map(str,h))+'\n'
        left='street_patch' if not i else f'geom_bank_{i-1:02d}'
        extra+=f'node geom_bank_{i:02d} nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a {left}.out\n  input b {name}.out\n'
    return text.replace('node image ',extra+'node image ',1)
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','out'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();a.out.write_text(make(a.repo,a.inputs))
