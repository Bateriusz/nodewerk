"""Actual Event88 source low-house placements in the reviewed moving world."""
from pathlib import Path
import math,json,sys
from hashlib import sha256
root='references/farbrausch/studies/debris'
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'towers'));import towers
BASE='ef530c21b7d615775879d9549a0e3aca18420ae63aa724c581575edffc86b665'
def authority(repo,inputs):
    src=(repo/root/'event82-town/event82.py').read_bytes();assert sha256(src).hexdigest()=='46ca9d231fb28606221f1fff1d83346415a51e3822cafa1dc349af2ee692539a'
    s=src.decode(); ns={};exec(s[:s.index('    active=[(i,r[0])')]+'    return ops,rows,child,live\n',ns)
    F=ns['F'];out=[]
    route=(1936,1929,1916,1915,1898,1886,1861,1852,1846,2383,2381,2379,2377,2372,2358,2405,2404)
    branch=(10410,10391,10387,10376,10367,10356,10344,10328)
    prefixes=((*route,2401,2397,2395,2393,2392,2390,2384,*branch),(*route,2402,2391,2385,*branch))
    routes=[(*p,*b) for p in prefixes for b in ((10311,),(10312,10300,10289),(10313,))]+[(10344,10399),(1936,1929,1916,1915,1898,1886,1861,1852,1847,1837)]
    ids=set().union(*routes)
    for name in ns['NAMES']:
        ops,rows,child,live=ns['authority']((inputs/name).read_bytes(),name)
        assert [i for i,(r,_,_) in enumerate(rows) if r[0] in live and not r[10] and r[1]<640<<16 and r[2]>620<<16]==[88]
        assert all(y in child(x) and (not ops[x][0][10] or x in (1915,1898,1886)) for path in routes for x,y in zip(path,path[1:]))
        f=lambda k:tuple(map(F,ops[k][3]))
        assert all(ops[k][0][0]==0x89 and ops[k][3][-2:]==(5,5) for k in (10387,10376,10367))
        assert ops[10356][0][0]==0xa5 and ops[10356][3][-1]==0
        assert ops[10399][0][0]==0xd0 and ops[10399][3][:4]==(0,0,0,0)
        assert all(ops[k][0][0]==0x81 and ops[k][3][:4]==(1,1,1,15) for k in (10311,10289,10313))
        assert f(10300)==(0,1,1,1,0,0,0,0,0,6.25) and ops[10312][3][9:]==(2,0,0,0,0,0,0,0) and f(10312)[:9]==(1,1,1,0,.5,0,0,0,0)
        assert ops[2397][3][9:]==(2,) and ops[2395][3][9:]==(6,) and ops[2393][3][9:]==(2,)
        assert f(2390)==f(2391)==(0,1.25,1.25,1.25,0,0,0,0,0,0)
        assert f(2393)[:9]==(.949999988079071,)*3+(0,0,0,0,56.25,0)
        assert f(2395)[:9]==(1,1,1,0,0,0,48,0,16)
        assert f(2392)==(1,1,1,0,.14800000190734863,0,0,0,0)
        assert f(2402)==(.875,1,1,0,.375,0,-37.625,96,11)
        out.append({k:ops[k][3] for k in ids})
    assert out[0]==out[1]
    return out[0],F

def make(repo,inputs,base):
    w,F=authority(repo,inputs);raw=base.read_text();assert sha256(raw.encode()).hexdigest()==BASE
    f=lambda k:tuple(map(F,w[k]));sc,pr=towers.read(raw,'scene'),towers.read(raw,'production');assert len(sc['objects'])==47
    # The first outer 2397 repeat is identity; second, rotated anisotropic
    # placement may be sheared and deliberately excluded.
    added=[]; dims={}
    def yaw(p,a):
        x,y,z=p;return (x*math.cos(a)+z*math.sin(a),y,-x*math.sin(a)+z*math.cos(a))
    for branch in (2401,2402):
      for i in range(6 if branch==2401 else 1):
       for j in range(2 if branch==2401 else 1):
        for k,r in ((10311,0),(10289,0),(10289,1),(10313,0)):
          dx,dy,dz=f(k)[4:7];p=(0,dy*.5,(6.25 if r==0 else -6.25) if k==10289 else 0);p=tuple(x*1.25 for x in p)
          if branch==2401:
            turn=f(2392)[4];p=yaw(p,turn*math.tau);gain=f(2393)[0]**j;scale=(gain,)*3
            p=tuple(x*gain for x in p);p=(p[0]+48*i-96,p[1]+56.25*j,p[2]+16*i-32)
          else:
            turn=f(2402)[4];scale=tuple(f(2402)[:3]);p=yaw(tuple(a*b for a,b in zip(p,scale)),turn*math.tau);p=tuple(a+b for a,b in zip(p,f(2402)[6:9]))
          p=tuple(a+b+c for a,b,c in zip(p,f(2372)[6:9],f(2379)[6:9]))
          shape=f'house88_{branch}_{j}_{k}';dims[shape]=[v*1.25*g/64 for v,g in zip((dx,dy,dz),scale)]
          name=f'house88_{branch}_{i}_{j}_{k}_{r}';center=(-p[0]/32-16,p[1]/32,p[2]/32+16)
          added.append(dict(id=name,geometry=shape,material='house_matte_10399',parent='road_0_0',transform=dict(position=center,rotation=[0,-360*turn,0])))
    assert len(added)==52
    sc['objects']+=added
    clr=(.36,.35,.33);ambient=[(w[1837][0]>>s&255)/255 for s in (16,8,0)]
    sc['materials'].append(dict(id='house_matte_10399',base_color=[*clr,1],roughness=1.,specular=0.,metallic=0.,emission=[v*a for v,a in zip(clr,ambient,strict=True)]))
    pr['point_shadow_casters']['exclude']+=[o['id'] for o in added]
    enc=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
    text='\n'.join('  param scene '+enc(sc) if x.startswith('  param scene ') else '  param production '+enc(pr) if x.startswith('  param production ') else '  input geometry house88_bank_08.out' if x=='  input geometry tower88_bank_02.out' else x for x in raw.split('\n'))
    extra=''
    for i,(name,h) in enumerate(dims.items()):
        extra+=f'node {name} nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+' '.join(map(str,h))+'\n'
        left='tower88_bank_02' if not i else f'house88_bank_{i-1:02d}'
        extra+=f'node house88_bank_{i:02d} nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a {left}.out\n  input b {name}.out\n'
    assert len(dims)==9
    return text.replace('node image ',extra+'node image ',1)
if __name__=='__main__':
    from argparse import ArgumentParser
    p=ArgumentParser()
    for arg in ('repo','inputs','base','out'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();a.out.write_text(make(a.repo,a.inputs,a.base))
