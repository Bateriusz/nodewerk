"""Recover the actual silent Gen12 credit-layer mover, not rasterized substitute text."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent/'grid_ring')]
from floor_torus import PIN, floats, parameters, require, string
from gen12_camera import F, sample
from grid_ring import ancestry
import nw06_retained_motion as motion

FIRST, LAST = 512, 592
SEGMENTS = ((512,544),(544,576),(576,592))
OUT = HERE/'endscroll.affine.json'


def inspect(raw):
    require(len(raw)==1276504 and hashlib.sha256(raw).hexdigest()==PIN,'expected Theta final 1.01')
    require(struct.unpack_from('<6I',raw,240568)==(1789,FIRST<<16,LAST<<16,0,0x3f800000,0)
            and string(raw,240616)[0]=='endscroller','wrong static event or interval')
    chain=((208232,0x61),(208812,0xc3),(209444,0xf0),(210468,6),(212692,2))
    for j,(at,op) in enumerate(chain):
        require(struct.unpack_from('<6I',raw,at)==(op,0,65,10+j,3,24),'disconnected print branch')
    require(parameters(raw,210468,6)==('endscroller',[],(0,)) and
            parameters(raw,212692,2)[0]=='scene.ends' and
            parameters(raw,67304,1)[1]==['scene.ends'],'wrong named gate or root input')
    require(parameters(raw,208232,0x61)[1:]==(['font_mat'],(19,0x3f800000,0x3f800000,0,0)),
            'changed font page, row spacing, or literal print')
    text=string(raw,208320)[0]
    require(hashlib.sha256(text.encode('latin1')).hexdigest()=='eb9711a9d324be94934a3e949e43941fd910edeb1b2ee4eb8b77390d591b005f'
            and '%' not in text,'wrong original credit text or active format directive')
    _,names,mat=parameters(raw,207376,0xd0)
    require(names==['font_bitmap','','','','','',''] and (mat[0],mat[4],mat[9],mat[23],mat[28],mat[48])==
            (0x1000,2,16,4,0xffffffff,0x201),'wrong alpha/material owner')
    require(parameters(raw,206948,2)[0]=='font_bitmap' and parameters(raw,206804,0x24)[2]==(4,) and
            parameters(raw,206452,0x21)[2]==(9,9,0xffffffff) and parameters(raw,206188,0x21)[2]==(9,9,0xff000000)
            and parameters(raw,206340,0x31)[2]==(0,0,0x3e000000,0,0xffffffff,16,2,0)
            and struct.unpack_from('<I',raw,206340+48)[0]==0 and string(raw,206428)==(' a-zA-Z0-9,.;:!?',206448)
            and string(raw,206448)[0]=='','wrong glyph page input or embedded data')
    v=parameters(raw,209444,0xf0)[2]
    require(v[:3]==(4,16,0xff000000) and floats(v[3:15])==[0,0,0,0,0,0,4096,.125,0,0,1,1],
            'expected fixed uncleared Simple viewport')
    t=floats(parameters(raw,208812,0xc3)[2])
    node=ancestry(raw,208812,(1,4))
    a,b=F(26.16),F(-8.52)
    require(t==[1,1,1,0,0,0,0,1.6899999380111694,12.75] and
        node==(0x92,6,0,None,((24,0,1,b,((24,0,0,a,((2,0,0,None,()),)),)),)),
        'wrong event-time expression or coordinate lane')
    return text.split('\n'),a,b,t[8]


def segment(a,b,z,first,last):
    start=sample(first)
    c=dict(numerator=5888,denominator=1875,remainder=start*5888%1875,
           offset=start*5888//1875-(FIRST<<16),span=128<<16)
    # A power-of-two admitted clock, followed by division by the exactly
    # representable key time 5/8; do NOT multiply time by binary32(1.6).
    term=dict(channel='transform.position',interpolation='linear',gain=1,
              phase=dict(multiply=1,add=0,repeat=False),keys=[[0,[0,0,0]],[.625,[0,a,0]]])
    recipe=dict(version=2,clock=c,stages=[dict(scale=[1,1,1],rotation_turns=[0,0,0],
                                                translation=[0,b,z],terms=[term])])
    return dict(beats=[first,last],absolute_ticks=[start,sample(last)],recipe=recipe)


def original(t,a,b):
    require(sample(FIRST)<=t<sample(LAST),'outside source Event 19')
    delta=t*5888//1875-(FIRST<<16)
    return F(b+F(F(delta/((LAST-FIRST)<<16))*a))


def first_true(pred):
    lo,hi=sample(FIRST),sample(LAST)
    while lo<hi:
        mid=(lo+hi)//2
        if pred(mid): hi=mid
        else: lo=mid+1
    return lo


def build(raw):
    lines,a,b,z=inspect(raw)
    assets=[segment(a,b,z,*s) for s in SEGMENTS]
    checked=[motion.recipe(seg['recipe'],seg['absolute_ticks'][1]-seg['absolute_ticks'][0]) for seg in assets]
    def stock(t):
        for seg,r in zip(assets,checked):
            l,h=seg['absolute_ticks']
            if l<=t<h: return motion.evaluate(r,t-l,h-l)[2][0][2]
        raise ValueError('outside admitted source segments')
    # A vertical quad-band test, not glyph coverage: positive Z, zoomX=1,
    # zoomY=16/9 in this test's viewport, line i goes from Y+.5-i to Y-.5-i.
    half=z*9/16
    windows=[]
    for i,line in enumerate(lines):
        if line:
            lo=first_true(lambda t:original(t,a,b)+.5-i > -half)
            hi=first_true(lambda t:original(t,a,b)-.5-i >= half)
            windows.append((i,lo,hi))
    probes={t+adj for _,lo,hi in windows for t in (lo,hi) for adj in (-1,0)}
    probes.update(t+k for row in assets for t in row['absolute_ticks'] for k in (-1,0,1))
    for t in sorted(t for t in probes if sample(FIRST)<=t<sample(LAST)):
        p=stock(t);require(p==(0,original(t,a,b),z),'stock affine moved from the source')
        for i,lo,hi in windows:
            require((lo<=t<hi)==(p[1]+.5-i>-half and p[1]-.5-i<half),'row visibility edge drift')
    # Missing glyph-page entries consume no width; don't substitute an ampersand
    # or hyphen in the stored text. Atlas packing may drop further characters.
    missing=sorted(set(''.join(lines))-set(' abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789,.;:!?'))
    require(missing==['&','-'],'unexpected glyph-page coverage')
    return assets,dict(event=19,rows=list(map(len,lines)),requested_unsupported=missing,
        viewport=[1920,1080],vertical_quad_intersection=windows,
        model_positions={str(t):stock(t) for t in (sample(512),sample(544),sample(576),sample(592)-1)})


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('--write',type=Path)
    opt=p.parse_args();rows,result=build(opt.source.read_bytes())
    if opt.write:
        with opt.write.open('x') as out: json.dump(rows,out,indent=2,allow_nan=False);out.write('\n')
    else:
        require(json.loads(OUT.read_text())==rows,'editable stock-affine asset drifted')
    print(json.dumps(result,sort_keys=True))


if __name__=='__main__':main()
