"""Actual two original distinct tower cohorts, alongside exact hidden street."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import math,json
import road

def authority(repo,inputs):
    src=(repo/road.ROOT/'event82-town/event82.py').read_bytes()
    assert sha256(src).hexdigest()=='46ca9d231fb28606221f1fff1d83346415a51e3822cafa1dc349af2ee692539a'
    s=src.decode();s=s[:s.index('    active=[(i,r[0])')];ns={};exec(s+'    return ops,rows,child,live\n',ns)
    F=ns['F'];out=[]
    route=(2496,2494,2493,2491,2489,2486,2239,2238,2234,2232)
    inner=(2081,2079,2077,2074,2073,2071,2069,13635,13633,13629,13623,13600,13588,13574)
    paths=[(*route,2222,2204,*inner),(*route,2223,2205,*inner),(13588,30319)]
    ids=set().union(*paths)
    for name in ns['NAMES']:
        ops,rows,child,live=ns['authority']((inputs/name).read_bytes(),name)
        assert all(y in child(x) and (not ops[x][0][10] or x==2493) for path in paths for x,y in zip(path,path[1:]))
        f=lambda k:tuple(map(F,ops[k][3]))
        assert f(2234)==(1,1,1,0,0,0,9,0,0)
        assert f(2222)==(1,1,1,0,-.25,0,-160,.125,16) and f(2223)==(1,1,1,0,.20000000298023224,0,100,.125,116)
        assert f(2077)==(1,1,1,0,0,0,-56,0,-32) and f(2074)[:9]==(1.125,1.125,1,0,0,0,32,0,80) and ops[2074][3][9:]==(2,)
        assert f(2073)[:9]==(1,1,1,0,0,0,64,0,16) and ops[2073][3][9:]==(4,)
        assert f(2071)==(0,1.5,1.5,1.5,0,0,0,0,0,0) and f(13633)==(0,1.25,1.25,1.25,0,0,0,0,0,0)
        assert f(13623)[:9]==(1,1,1,0,0,0,0,6.5,0) and ops[13623][3][9:]==(6,0,0,0,0,0,0,0)
        assert ops[13574][0][0]==0x81 and ops[13574][3][:4]==(1,1,1,5) and f(13574)[4:]==(16,6.5,3.5,0,0,0,0,0,0)
        assert ops[13600][3][-2:]==(5,5) and child(13588)==[13574,30319]
        out.append({k:ops[k][3] for k in ids})
    assert out[0]==out[1]
    return out[0],F

def make(repo,inputs,base):
    w,F=authority(repo,inputs);raw=road.make(repo,inputs,base)
    sc,pr=road.read(raw,'scene'),road.read(raw,'production');anchor=next(o for o in sc['objects'] if o['id']=='wooler_post_00');ap=anchor['transform']['position']
    added=[];half={}
    for parent in (2222,2223):
        d=tuple(map(F,w[parent]));ay=d[4]*math.tau
        for n in range(2):
            gain=1.125**n
            shape=f'tower_alt_shape_{n}'
            half[shape]=[16*1.25*1.5*gain/64,6.5*1.25*1.5*gain/64,3.5*1.25*1.5/64]
            for j in range(4):
                for i in range(6):
                    x=(j*64)*gain+n*32-56
                    y=(i*6.5+3.25)*1.25*1.5*gain
                    z=j*16+n*80-32
                    xx=math.cos(ay)*x+math.sin(ay)*z+d[6]+9+48
                    yy=y+d[7]
                    zz=-math.sin(ay)*x+math.cos(ay)*z+d[8]
                    pos=[-xx/32,yy/32,zz/32]
                    name=f'tower_alt_{parent}_{n}_{j}_{i}';added.append(dict(id=name,geometry=shape,material='panel_matte_30319',parent='wooler_post_00',transform=dict(position=[u-v for u,v in zip(pos,ap)],rotation=[0,-360*d[4],0])))
    assert len(added)==96
    sc['objects']+=added;pr['point_shadow_casters']['exclude']+=[o['id'] for o in added]
    enc=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
    text='\n'.join('  param scene '+enc(sc) if x.startswith('  param scene ') else '  param production '+enc(pr) if x.startswith('  param production ') else '  input geometry tower_alt_bank_1.out' if x=='  input geometry wooler_road_bank.out' else x for x in raw.split('\n'))
    extra=''
    for i,(name,h) in enumerate(half.items()):
        extra+=f'node {name} nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+' '.join(map(str,h))+'\n'
        left='wooler_road_bank' if not i else f'tower_alt_bank_{i-1}'
        extra+=f'node tower_alt_bank_{i} nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a {left}.out\n  input b {name}.out\n'
    return text.replace('node image ',extra+'node image ',1)
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','base','out'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();a.out.write_text(make(a.repo,a.inputs,a.base))
