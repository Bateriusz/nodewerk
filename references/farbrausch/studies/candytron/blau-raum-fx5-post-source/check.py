"""Verify the actual Global44 varying-extent RGB branch on the unchanged VEP1 CPU interpreter."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
PARENT=HERE.parent
sys.path[:0]=[str(PARENT/'zusammenbruch1'),str(PARENT/'blau-raum-fx1-varying-extent-cpu')]
from check_collapsed_room import Q, node, parameters, recipe, require, source_bytes, tick, words
import vep1

FX='64c0cfdb3cf809b1f204a6e71e1d7fe88896abef73b2a0e3d97e7335f92e35c9'
EXPECTED_LEAF='f65772944515e41fafb1b281530f3e5a86720647f952003f173d51f466112b76'


def pin_fx(path):
    data=path.read_bytes()
    require(sha256(data).hexdigest()==FX,'pinned GenThree render states and pool dimensions')
    file=data.decode('latin1')
    r=re.search(r'static sInt size\[4\*2\] = \{ ([^}]+) \};',file)
    wh=tuple(map(int,re.findall(r'\d+',r[1])))
    return dict(enumerate(zip(wh[::2],wh[1::2],strict=True)))


def derive(csl,genfx):
    src=source_bytes(csl,'CSL').decode('latin1')
    extents=pin_fx(genfx)
    shot=src.split('  store blau_raum_fx1;',1)[1].split('  store blau_raum_fx5;',1)[0]
    cut=re.search(r't0=(0x0118\.0000);t1=(0x0158\.0000);[^\n]*\n  \{([^}]+)}',src)
    clock=[tick(v) for v in words(cut[1]+','+cut[2])]
    require(clock==[6108953,7505285] and 'load blau_raum_fx5; RenderChain();' in cut[3],'exact released callback and interval')
    body=shot.split('  store _temp0062;',1)[1].split('  load blend_black;',1)[0]
    require(body.count('load _temp0062;')==2 and body.count('FXNop();')==4,'original root and branch split')
    calls=[(a,b) for a,b in re.findall(r'(?m)^  (FX\w+)\(([^;]*)\);',body) if a!='FXNop']
    require([a for a,_ in calls]==['FXColor','FXBlur8','FXChaosBlur','FXColor','FXMerge'],'actual source pass order')
    start, directional, chaos, tint, end=[b for _,b in calls]
    def split(row):
        return [v.strip() for v in row.split(',')]
    def color(row):
        f=split(row)
        require(f[0]=='3' and f[3]=='1' and words(row)[:5]==[Q,Q,0,Q//2,Q//2],'modulate4x subtract, one reader, neutral transform')
        rgb=tuple(bytes.fromhex(f[1][3:]))
        return extents[int(f[2])],rgb,4*min(255,max(0,(words(row)[-1]+Q)>>10))
    seed,mid,final=color(start),int(split(chaos)[2]),color(tint)
    blur=split(directional); radius,lighten=words(chaos); shape=split(chaos)
    require(seed[0]==final[0]==extents[int(blur[0])] and blur[1]=='1' and shape[3]=='1' and int(shape[1])==3 and shape[-1]=='1',
            'two fixed source grids and three square iterations')
    require(end.startswith('4,0x0000.baeb,') and end.endswith(',0,-1') and
            words(end)[1:]==[Q,Q,0,Q//2,Q//2] and extents[0]==(1024,1024),
            'smooth-add root mode 4 with no opacity mixing')
    # FXBlur8 exact ordered coordinates (quarter input texel); genfx.cpp
    # Blend4x derives all paired tap weights from amplify >> 10.
    blur_code=words(directional)[0]>>10
    q5_tail=[-80,-16,48,112]
    pool=sorted([extents[mid],seed[0]])
    small,large=pool.index(extents[mid]),pool.index(seed[0])
    rows=[dict(op='subtract_q8',pool=large,gain=seed[2],rgb8=seed[1]),
          dict(op='twopair_q5',pool=large,gain=64,offset_q5=[[v,0] for v in q5_tail]),
          dict(op='twopair_q5',pool=large,gain=blur_code,offset_q5=[[0,v] for v in q5_tail])]
    for i in range(3):
        div=Q*2**(3-i)//32
        require(radius%div==0,'source tap offsets are represented without quantization')
        q=radius//div
        rows.append(dict(op='twopair_q5',pool=small,gain=lighten>>10,offset_q5=[[-q,-q],[q,-q],[-q,q],[q,q]]))
    rows.append(dict(op='subtract_q8',pool=large,gain=final[2],rgb8=final[1]))
    return dict(profile=vep1.PROFILE,pools=pool,stores=rows,merge='smooth'),clock


def run(r,root,clock):
    recipe=vep1.read(json.dumps(r).encode())
    p=vep1.plan(recipe,('Global44/synthetic',clock[0],0))
    require(p.logical_bytes==589824 and [x.output.slot for x in p.dispatches]==[2,3,2,0,1,0,2],
            'actual stage lifetimes and reserved logical bytes')
    f=vep1.execute(p,root)
    try:
        require(vep1.inspect(f,p.scope).terminal_generation==6,'original terminal producer after seven ordered stores')
        return [vep1.presentation(f,p.scope,(1920,1080),(4,3),xy) for xy in ((726,197),(959,539),(240,0),(0,539))]
    finally:
        vep1.release(f,p.scope)


def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('csl',type=Path);a.add_argument('genfx',type=Path);a.add_argument('--emit',action='store_true'); p=a.parse_args()
    table,clock=derive(p.csl,p.genfx)
    encoded=json.dumps(table,indent=2)+'\n'
    if p.emit:
        print(encoded,end='');return
    require(encoded==(HERE/'global44.vep.json').read_text(),'exact source-derived recipe')
    # Keep authored room's terminal layering without duplicating its evaluation.
    leaf_path=PARENT/'blau-raum-fx5-room/room.nwgraph'
    leaf=leaf_path.read_text()
    require(sha256(leaf.encode()).hexdigest()==EXPECTED_LEAF,'pin existing Global44 real camera and terminal layer owner')
    require([row['blend'] for row in recipe(node(leaf,'viewport'),'screen_layers')['layers']]==['add','multiply'],
            'the two distinct terminal draws remain downstream of this recipe')
    root=bytes(c for y in range(1024) for x in range(1024)
               for c in ((13*x+5*y+x*y//23)%201+27,(x+29*y+x*y//31)%223+10,
                         (11*x+17*y+x*y//19)%59+26+(x//97)%14,3))
    right=run(table,root,clock)
    other=deepcopy(table)
    other['stores'][0]['rgb8']=[144,0,0];other['stores'][-1]['rgb8']=[55,214,55]
    wrong_neighbor=run(other,root,clock)
    other=deepcopy(table);other['stores'][3]['offset_q5']=[[x*2,y*4] for x,y in other['stores'][3]['offset_q5']]
    wrong_lattice=run(other,root,clock)
    print(json.dumps(dict(clock=clock,correct=right,wrong_neighbor=wrong_neighbor,wrong_destination_offsets=wrong_lattice)))
    require(right==[(255,48,176,255),(255,129,181,255),(255,10,152,255),(0,0,0,255)] and
            wrong_neighbor[0]==(147,48,138,255) and wrong_lattice[0]==(255,48,174,255),
            'checked source occurrence and actual-input-lattice control')


if __name__=='__main__':
    main()
