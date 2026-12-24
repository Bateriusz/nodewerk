"""Exact second Event88 anisotropic low-house source repeat via stock rotate/scale."""
from pathlib import Path
import math,json,sys
root='references/farbrausch/studies/debris'
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'houses'));import houses
from hashlib import sha256
BASE='fdbe55615e62a483a6ee6c48865b90c2eda76c9662a624eac6c2ba8ac3505241'
def make(repo,inputs,base):
    w,F=houses.authority(repo,inputs);f=lambda k:tuple(map(F,w[k]))
    raw=base.read_text();assert sha256(raw.encode()).hexdigest()==BASE
    sc,pr=houses.towers.read(raw,'scene'),houses.towers.read(raw,'production');assert len(sc['objects'])==99
    assert f(2397)[:9]==(1.125,1.125,1,0,0,0,8,0,80)
    # Derive second actual outer cohort from verified preceding first cohort
    # centers; remove original parent chart before applying exact outer step,
    # then reinstate same actual parent. Geometry is a nested rotate then
    # positive anisotropic scale, not a rotated fitted box.
    added=[];shapes={}
    for o in sc['objects'][47:]:
        _,br,i,j,k,r=o['id'].split('_');br,i,j,k,r=map(int,(br,i,j,k,r))
        if br!=2401:continue
        pos=o['transform']['position'];turn=o['transform']['rotation'][1]
        parent=tuple(a+b+c for a,b,c in zip(f(2401)[6:9],f(2372)[6:9],f(2379)[6:9]))
        p=(-32*(pos[0]+16)-parent[0],32*pos[1]-parent[1],32*(pos[2]-16)-parent[2])
        p=tuple(p[q]*f(2397)[q]+f(2397)[6+q]+parent[q] for q in range(3))
        name=o['id'].replace('house88_','sheared88_');shape=o['geometry'].replace('house88_','sheared88_')
        added.append(dict(id=name,geometry=shape,material=o['material'],parent=o['parent'],transform=dict(position=[-p[0]/32-16,p[1]/32,p[2]/32+16],rotation=[0,0,0])))
        shapes[shape]=(o['geometry'],turn)
    assert len(added)==48 and len(shapes)==6
    sc['objects']+=added;pr['point_shadow_casters']['exclude']+=[o['id'] for o in added]
    enc=lambda p:json.dumps(json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False))
    text='\n'.join('  param scene '+enc(sc) if x.startswith('  param scene ') else '  param production '+enc(pr) if x.startswith('  param production ') else '  input geometry shear88_bank_05.out' if x=='  input geometry house88_bank_08.out' else x for x in raw.split('\n'))
    extra=''
    for i,(name,(source,turn)) in enumerate(shapes.items()):
        extra+=f'node {name}_rotation nw.geom.rotate@1.0.0 frequency=initialization residency=logical\n  input child {source}.out\n  param axis y\n  param degrees {turn}\n'
        extra+=f'node {name} nw.geom.scale@1.0.0 frequency=initialization residency=logical\n  input child {name}_rotation.out\n  param scale 1.125 1.125 1\n'
        left='house88_bank_08' if not i else f'shear88_bank_{i-1:02d}'
        extra+=f'node shear88_bank_{i:02d} nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a {left}.out\n  input b {name}.out\n'
    return text.replace('node image ',extra+'node image ',1)
if __name__=='__main__':
    from argparse import ArgumentParser
    p=ArgumentParser()
    for arg in ('repo','inputs','base','out'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();a.out.write_text(make(a.repo,a.inputs,a.base))
