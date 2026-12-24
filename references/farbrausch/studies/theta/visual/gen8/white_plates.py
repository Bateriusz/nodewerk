"""The selected Generation 8 Mat.White thin plates, with nested source repeats."""
from hashlib import sha256
import itertools
import json
from pathlib import Path
import struct
import sys

if __package__:
    from . import highway, highway_light
else:
    import highway, highway_light
from floor_torus import floats,parameters

PRIOR='eb09ac45944681e1f9908e18351f63313a43044fde076aa25df44b4ebff991e7'
NAME='source_highway_white_111928'


def definition(raw):
    highway_light.check_source(raw)
    chain=((111928,0x81),(112344,0x88),(112768,0x96),(113508,0x95),(114776,0x92),(115660,0x95),(115960,0xc1))
    prev=None
    for off,code in chain:
        h=struct.unpack_from('<13I',raw,off)
        highway.need(h[0]==code and h[10]==0,'changed white plate operator')
        if prev is not None:
            x,y,w,p=h[2:6];a,b,c,q=prev[2:6]
            highway.need(p==q and b+1==y and max(a,x)<min(a+c,x+w),'disconnected white plate owner')
        prev=h
    cube=parameters(raw,111928,0x81)[2];tr=parameters(raw,112344,0x88)[2]
    highway.need(cube[:4]==(1,1,1,11) and floats(cube[4:])==[1,1,1,0,0,0,0,0,0],'not a unit cube')
    highway.need(tr[0]==0 and floats(tr[1:])==[16,8,0.030000004917383194,0,0,.5,13.625,11.375,-19.875],'changed plate SRT')
    highway.need(parameters(raw,112768,0x96)[1:]==(['mat.White'],(0,0)),'changed plate material')
    m1=parameters(raw,113508,0x95)[2];m2=parameters(raw,115660,0x95)[2]
    for m in (m1,m2):
        highway.need(floats(m[:6])==[1,1,1,0,0,0] and m[10:]==(0,)*7,'unexpected multiply transform')
    highway.need(m1[9]==3 and m2[9]==6 and floats(m1[6:9])==[-1,9,0] and floats(m2[6:9])==[0,0,121.67900085449219],'changed repeat')
    return dict(size=floats(tr[1:4]),center=floats(tr[7:10]),inner_step=floats(m1[6:9]),outer_step=floats(m2[6:9]),inner=m1[9],outer=m2[9])

# Compact source-authored controls; source check above independently regenerates.
SOURCE=dict(size=[16,8,.030000004917383194],center=[13.625,11.375,-19.875],inner_step=[-1,9,0],outer_step=[0,0,121.67900085449219],inner=3,outer=6)


def plate_bank(d):
    half=[v/32 for v in d['size']]
    # The source unit cube is centered, then scaled and rotated by half a Z
    # turn. The reflected-X solid is algebraically the same axis-aligned box.
    # Keep real thin faces, never thicken the plate to the sphere marcher epsilon.
    faces=[]
    for axis in range(3):
        b,c=(axis+1)%3,(axis+2)%3
        for sign in (-1,1):
            origin=[-v for v in half];origin[axis]=sign*half[axis]
            u=[0.,0.,0.];v=[0.,0.,0.]
            u[b]=2*half[b];v[c]=2*half[c]
            if sign<0:u,v=v,u
            faces.append(dict(origin=origin,u=u,v=v,corners=4,corner2=[1,1],sides='front'))
    objects=[]
    for j,k in itertools.product(range(d['outer']),range(d['inner'])):
        pos=[(d['center'][i]+k*d['inner_step'][i]+j*d['outer_step'][i])/16 for i in range(3)];pos[0]*=-1
        objects.append(dict(id=f'{NAME}_{j}_{k}',geometry=NAME+'_enclosure',material=highway.NAME+'_white',transform=dict(position=pos,rotation=[0,0,0],scale=[1,1,1])))
    return half,faces,objects


def apply(text):
    highway.need(sha256(text.encode()).hexdigest()==PRIOR,'unexpected source-light Highway peer')
    half,faces,objects=plate_bank(SOURCE)
    def edit(key,fn):
        nonlocal text
        prefix='  param '+key+' ';row,=(s for s in text.splitlines() if s.startswith(prefix))
        value=json.loads(json.loads(row[len(prefix):]));fn(value)
        new=prefix+json.dumps(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False))
        text=text.replace(row+'\n',new+'\n',1)
    def scene(s):
        s['objects'].extend(objects)
    def prod(s):
        highway.need('finite_patches' not in s and not s['rendering']['shadows'] and s['rendering']['reflection_bounces']==0,'scope changed')
        s['finite_patches']=dict(version=1,prototypes=[dict(geometry=NAME+'_enclosure',faces=faces)])
    edit('scene',scene);edit('production',prod)
    box='node '+NAME+'_enclosure nw.geom.box@1.0.0 frequency=initialization residency=logical\n  param half_extents '+' '.join(str(v+.01) for v in half)+'\n'
    lib='node '+NAME+'_lib nw.geom.library@1.0.0 frequency=initialization residency=logical\n  input a '+highway.NAME+'_library.out\n  input b '+NAME+'_enclosure.out\n'
    needle='  input geometry '+highway.NAME+'_library.out\n'
    highway.need(text.count(needle)==1,'wrong prior geometry library')
    return text.replace('node film ',box+lib+'node film ',1).replace(needle,'  input geometry '+NAME+'_lib.out\n',1)+'layout '+NAME+'_enclosure 960 1500\nlayout '+NAME+'_lib 1200 1500\n'

if __name__=='__main__':
    highway.need(definition(Path(sys.argv[1]).read_bytes())==SOURCE,'authored data does not equal source')
    print('Pinned unit cube, reflected source SRT, and both ordered repeats checked')
