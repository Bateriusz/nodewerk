"""Actual Event115 source moving four one-sided street patches."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import json
ROOT='references/farbrausch/studies/debris'
BASE='c2ae1d306a54b7c5dc9279fc8dc2ff312d11313eb20a5bb53e5cf7c020c41c64'
D=352549
def authority(repo,inputs):
    src=(repo/ROOT/'event82-town/event82.py').read_bytes()
    assert sha256(src).hexdigest()=='46ca9d231fb28606221f1fff1d83346415a51e3822cafa1dc349af2ee692539a'
    s=src.decode();s=s[:s.index('    active=[(i,r[0])')];s=s.replace('    ops=[]','    ops=[]\n    arows={}').replace('            if k==4:text()\n            else:read({0:0,1:4,2:1,3:1,5:0,6:2,7:2}[k])','            if k==4: arg=text()\n            else: arg=read({0:0,1:4,2:1,3:1,5:0,6:2,7:2}[k])\n            if i==2493:arows.setdefault(i,[]).append((a,arg))')
    ns={};exec(s+'    return ops,rows,child,live,arows\n',ns)
    F=ns['F'];out=[]
    route=(2496,2494,2493,2491,2489,2486,2239,2238,2231,2226,2208,13497,13496,13495,13492,13479,13472,13471,13468,13465)
    paths=[route,(13468,24162),(2496,2494,2493,2491,2489,2487,2482,2477)]
    ids=set().union(*paths)
    for name in ns['NAMES']:
        ops,rows,child,live,an=ns['authority']((inputs/name).read_bytes(),name)
        assert [i for i,(r,_,_) in enumerate(rows) if r[0] in live and not r[10] and r[1]<600<<16 and r[2]>576<<16]==[115]
        assert rows[115][0][:6]==(2496,576<<16,600<<16,0,0x3f800000,0) and rows[115][1:]==('cam.wooler.01',(0,0x3f800000,0))
        assert all(y in child(x) and (not ops[x][0][10] or x==2493) for path in paths for x,y in zip(path,path[1:]))
        assert an=={2493:[((1,1,3,2,0,0,0,0),()),((1,2,3,24,0,3,0,0),(3271557120,)),((1,3,3,145,6,5,0,0),())]}
        f=lambda k:tuple(map(F,ops[k][3]))
        assert f(2491)==(1,1,1,0,0,0,48,0,0) and f(2493)==(1,1,1,0,0,0,0,0,0)
        assert f(2226)==(0,4,4,4,0,0,0,0,0,0) and ops[13496][3]==(0,)
        assert ops[13465][0][0]==0x9d and ops[13465][3]==(2,16,16) and f(13472)==(0,256,256,256,.5,0,0,0,0,0) and f(13479)[:9]==(1,1,1,0,0,0,256,0,0) and ops[13479][3][9]==2 and f(13492)[:9]==(1,1,1,0,0,0,0,0,256) and ops[13492][3][9]==2 and ops[13495][3]==(0,7)
        out.append({k:ops[k][3] for k in ids})
    assert out[0]==out[1]
    return out[0],F

def read(raw,key):
    p='  param '+key+' ';return json.loads(json.loads(next(v[len(p):] for v in raw.splitlines() if v.startswith(p))))
def make(repo,inputs,base):
    w,F=authority(repo,inputs);raw=base.read_text();assert sha256(raw.encode()).hexdigest()==BASE
    sc,prod=read(raw,'scene'),read(raw,'production');assert len(sc['objects'])==60 and sc['duration_ticks']==D
    anchor=next(o for o in sc['objects'] if o['id']=='wooler_post_00');ap=anchor['transform']['position']
    assert anchor['tracks'][0]['keys']==[dict(tick=0,value=ap),dict(tick=D,value=[ap[0]+4,*ap[1:]],interpolation='linear')]
    names=[]
    for i,z in enumerate((-512,512)):
        for j,x in enumerate((-512,512)):
            name=f'wooler_road_{i}_{j}';names.append(name)
            p=(-(x+48)/32,0,z/32)
            sc['objects'].append(dict(id=name,geometry='wooler_street_patch',material='m_24162',parent='wooler_post_00',transform=dict(position=[u-v for u,v in zip(p,ap)])))
    rgb=lambda v:[(v>>s&255)/255 for s in (16,8,0)];ambient=rgb(w[2477][0]);clr=(.32,.32,.32)
    sc['materials'].append(dict(id='m_24162',base_color=[*clr,1],roughness=1.,specular=0.,metallic=0.,emission=[v*a for v,a in zip(clr,ambient,strict=True)]))
    sc['bounds']=dict(minimum=[-36,-1,-36],maximum=[36,5,36])
    prod['finite_patches']=dict(version=1,prototypes=[dict(geometry='wooler_street_patch',faces=[dict(origin=[-16,0,16],u=[32,0,0],v=[0,0,-32],corners=4,corner2=[1,1],sides='front')])])
    prod['point_shadow_casters']['exclude']+=names
    enc=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
    text='\n'.join('  param scene '+enc(sc) if x.startswith('  param scene ') else '  param production '+enc(prod) if x.startswith('  param production ') else '  input geometry wooler_road_bank.out' if x=='  input geometry wooler_tower_library_2.out' else x for x in raw.split('\n'))
    extra='node wooler_street_patch nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents 16.001 0.001 16.001\nnode wooler_road_bank nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a wooler_tower_library_2.out\n  input b wooler_street_patch.out\n'
    return text.replace('node image ',extra+'node image ',1)
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','base','out'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();a.out.write_text(make(a.repo,a.inputs,a.base))
