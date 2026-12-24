"""Actual Event88 source towers under the previously reviewed moving road world."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import math,json
ROOT='references/farbrausch/studies/debris'
BASE='5b7becfe78c702266f7b1fe3cf1dfbc4f72a330b9a639b4d04a80cd1a65c791a'
A,Z,D,C=9107505,9401296,293791,435246
def authority(repo,inputs):
    src=(repo/ROOT/'event82-town/event82.py').read_bytes()
    assert sha256(src).hexdigest()=='46ca9d231fb28606221f1fff1d83346415a51e3822cafa1dc349af2ee692539a'
    s=src.decode();s=s[:s.index('    active=[(i,r[0])')];ns={};exec(s+'    return ops,rows,child,live\n',ns)
    F=ns['F'];out=[]
    route=(1936,1929,1916,1915,1898,1886,1861,1852,1846,2383,2381,2379,2377)
    inner=(13635,13633,13629,13623,13600,13588,13574)
    paths=[(*route,2348,2308,2285,*inner),(*route,2374,2326,2309,*inner),(13588,30319),(1936,1929,1916,1915,1898,1886,1861,1852,1847,1837)]
    ids=set().union(*paths)
    for name in ns['NAMES']:
        ops,rows,child,live=ns['authority']((inputs/name).read_bytes(),name)
        assert [i for i,(r,_,_) in enumerate(rows) if r[0] in live and not r[10] and r[1]<640<<16 and r[2]>620<<16]==[88]
        assert all(y in child(x) and (not ops[x][0][10] or x in (1915,1898,1886)) for path in paths for x,y in zip(path,path[1:]))
        f=lambda k:tuple(map(F,ops[k][3]))
        assert f(2379)==(1,1,1,0,0,0,9,0,0)
        assert f(2348)==(1,1,1,0,.09999998658895493,0,16,-40,-24) and f(2374)==(1,1,1,0,0,0,-8,-56,0)
        assert f(2308)[:9]==f(2326)[:9]==(.9900000095367432,.9900000095367432,.9900000095367432,0,0,0,0,48.75,0) and ops[2308][3][9:]==(3,) and ops[2326][3][9:]==(2,)
        assert f(13633)==(0,1.25,1.25,1.25,0,0,0,0,0,0)
        assert f(13623)[:9]==(1,1,1,0,0,0,0,6.5,0) and ops[13623][3][9:]==(6,0,0,0,0,0,0,0)
        assert ops[13574][0][0]==0x81 and ops[13574][3][:4]==(1,1,1,5) and f(13574)[4:]==(16,6.5,3.5,0,0,0,0,0,0)
        assert ops[13600][3][-2:]==(5,5) and child(13588)==[13574,30319]
        out.append({k:ops[k][3] for k in ids})
    assert out[0]==out[1]
    return out[0],F

def read(raw,key):
    p='  param '+key+' ';return json.loads(json.loads(next(v[len(p):] for v in raw.splitlines() if v.startswith(p))))
def make(repo,inputs,base):
    w,F=authority(repo,inputs);raw=base.read_text();assert sha256(raw.encode()).hexdigest()==BASE
    sc,pr=read(raw,'scene'),read(raw,'production');assert len(sc['objects'])==17 and sc['duration_ticks']==C
    anchor=next(o for o in sc['objects'] if o['id']=='road_0_0')
    assert anchor['tracks'][0]['channel']=='transform.position' and anchor['tracks'][1]['channel']=='transform.rotation'
    # Actual road anchor carries original 1861 yaw + rotating Z and all
    # parent translation. Children authored relative to its pre-owner
    # source center (-512,0,-512), in reflected X /32 chart.
    ap=(16,0,-16);added=[];half={}
    f=lambda k:tuple(map(F,w[k]))
    for parent,repeat in ((2348,2308),(2374,2326)):
        d=f(parent);yaw=d[4]*math.tau;s0=f(repeat)[0]
        for n in range(3 if parent==2348 else 2):
            gain=s0**n
            shape=f'tower88_panel_{n}'
            half[shape]=[16*1.25*gain/64,6.5*1.25*gain/64,3.5*1.25*gain/64]
            displace=48.75*sum(s0**k for k in range(n))
            for i in range(6):
                y=(6.5*i+3.25)*1.25*gain+displace+d[7]
                p=(-(d[6]+9)/32,y/32,d[8]/32)
                name=f'tower88_{parent}_{n}_{i}'
                added.append(dict(id=name,geometry=shape,material='panel_matte_30319',parent='road_0_0',transform=dict(position=[u-v for u,v in zip(p,ap)],rotation=[0,-360*d[4],0])))
    assert len(added)==30
    sc['objects']+=added
    rgb=lambda v:[(v>>s&255)/255 for s in (16,8,0)];ambient=rgb(w[1837][0]);clr=(.335,.306,.283)
    sc['materials'].append(dict(id='panel_matte_30319',base_color=[*clr,1],roughness=1.,specular=0.,metallic=0.,emission=[v*a for v,a in zip(clr,ambient,strict=True)]))
    # Preserve the reviewed receiver-only matte policy of donor 30319.
    pr['point_shadow_casters']['exclude']+=[o['id'] for o in added]
    enc=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
    text='\n'.join('  param scene '+enc(sc) if x.startswith('  param scene ') else '  param production '+enc(pr) if x.startswith('  param production ') else '  input geometry tower88_bank_02.out' if x=='  input geometry geom_bank_03.out' else x for x in raw.split('\n'))
    extra=''
    for i,(name,h) in enumerate(half.items()):
        extra+=f'node {name} nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+' '.join(map(str,h))+'\n'
        left='geom_bank_03' if not i else f'tower88_bank_{i-1:02d}'
        extra+=f'node tower88_bank_{i:02d} nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a {left}.out\n  input b {name}.out\n'
    return text.replace('node image ',extra+'node image ',1)
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','base','out'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();a.out.write_text(make(a.repo,a.inputs,a.base))
