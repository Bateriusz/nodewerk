"""Generate Global42's editable fixed-entry room and genuine timed late draws."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import sys


def derive(csl, repo):
    studies=repo/'references/farbrausch/studies/candytron'
    for folder in ('sprung-room','blau-raum-fx1-layers'):
        sys.path.insert(0,str(studies/folder))
    sys.path.insert(0,str(repo/'tools'))
    from check_room import Q,ROOM,encode,field,matrix,mul,node,parameter,parameters,require,source_bytes,tick,transform,words
    from check_layers import original
    src=source_bytes(csl,'CSL').decode('latin1')
    shot=src.split('  store water;',1)[1].split('  store blau_raum_fx1;',1)[0].split('  FXResetAlloc();',1)[1]
    cut=re.search(r't0=(0x0108\.d000);t1=(0x0118\.0000);[^\n]*\n  \{([^}]+)}',src)
    lo,hi=words(cut[1]+','+cut[2]);start,stop=tick(lo),tick(hi)
    require((start,stop)==(5777597,6108953) and 'load blau_raum_fx1; RenderChain();' in cut[3],'source cut')
    first_q=((start*147//160)*Q//20045-lo)*Q//(hi-lo)
    require(first_q==0,'first exposed authored phase')
    owner='blau_raum_fx1_schwimm'
    common=transform(re.search(r'TransScene\(([^;]+)\);\s*LabelScene\(39\);\s*Viewport',shot)[1])
    require(f'load blau_raum_fx1; FindLabel(39); store {owner};' in src,'common source owner')
    def prop(name,spline):
        require(f'load Spline_{spline}; {owner}.{name} = {owner}.{name} + SplineCalc3(time);' in cut[3],'source property')
        return field(src,spline,3,words(re.search(rf'^  {owner}\.{name} = (.*);$',src,re.M)[1]))
    rotation=prop('rotate',107);position=prop('translate',108)
    require(rotation['keys'][0][0]==position['keys'][0][0]==0 and position['keys'][-1][0]==68608,'exact source knots')
    require([x/Q for x in rotation['base_q16']]==common['rotation_turns'] and
            [x/Q for x in position['base_q16']]==common['translation'],'callback resets transform base')
    common.update(rotation_turns=[(a+b)/Q for a,b in zip(rotation['base_q16'],rotation['keys'][0][1])],
                  translation=[(a+b)/Q for a,b in zip(position['base_q16'],position['keys'][0][1])])
    inner=transform(re.search(r'TransScene\(([^;]+)\);\s*LabelScene\(3\);\s*store walk_scene_room;',src)[1])
    outer=transform(re.search(r'load walk_scene_room;\s*TransScene\(([^;]+)\);',shot)[1])
    view,=parameters('Viewport',shot)
    require(',0,2,#ff000000,' in view,'original fixed Euler basis')
    cam=words(view);zoom=cam[-1]/Q
    const=lambda v:dict(version=1,keys=[[0,[0,0,0]]],base_q16=v,tension_q16=0,continuity_q16=0)
    camera=dict(clock=dict(numerator=147,denominator=160,samples_per_beat=20045),
                windows=[dict(local_begin=0,local_end=stop-start,master_begin=start,cut_begin_q16=lo,cut_end_q16=hi)],
                position=const(cam[:3]),euler_radians=const(cam[3:6]),
                projection_scale=[zoom,zoom*struct.unpack('<f',struct.pack('<f',1.333))[0]/(cam[6]/Q)],
                near=.03125,far=64)
    g=(studies/'blau-raum-fx5-room/room.nwgraph').read_text()
    n={k:node(g,k) for k in ('camera','common','screen','viewport',*ROOM)}
    n['camera']=parameter(n['camera'],'recipe',encode(camera))
    for k,data in (('room_motion',dict(stages=[inner])),('room_outer',dict(stages=[outer])),('common',dict(stages=[common]))):
        n[k]=parameter(n[k],'transforms',encode(data))
    basis=matrix(common['rotation_turns'])
    lamps=[]
    for i,row in enumerate(parameters('LightScene',shot)):
        fields=[words(v) for v in re.findall(r'\[([^\]]+)\]',row)]
        tail=row.split('],')[-1];kind=int(tail.split(',',1)[0]);gains=words(tail)
        colors=[[int(c[k:k+2],16)/256 for k in (7,5,3)] for c in re.findall(r'#[\da-f]{8}',tail)]
        require(kind==0 and len(colors)==3,'two original local point lights')
        color,amb,spec=colors
        pos=mul([x/Q for x in fields[2]],basis)
        light=dict(diffuse=color,position=[a+b for a,b in zip(pos,common['translation'],strict=True)],
                   range=gains[0]/Q,attenuation=[1,0,0],ambient=amb,amplitude=gains[2]/Q,mask=1,specular=spec)
        k=f'light_{i}'
        n[k]=f'node {k} nw.light.point@3.0.0 frequency=frame residency=cpu\n'+'\n'.join(
             f'  param {key} '+(' '.join(map(str,value)) if isinstance(value,list) else str(value)) for key,value in sorted(light.items()))
        lamps.append(k)
    require(lamps==['light_0','light_1'] and shot.index('LightScene(')<shot.index('load walk_scene_room;'),'lamp owners before room')
    layers=original(csl)
    require(layers==json.loads((studies/'blau-raum-fx1-layers/screen-layers.json').read_bytes()),'reviewed Global42 screen owner')
    # No substitute for source FXColor/ChaosBlur/FXMerge. The zero-gain
    # adapter only keeps the existing raster chain callable for the room.
    viewport=parameter(n['viewport'],'duration_ticks',str(stop-start))
    n['viewport']=parameter(viewport,'screen_layers',encode(layers))
    order=sorted(n)
    out=g.split('node camera ',1)[0]+'\n\n'.join(n[k] for k in order)+'\n\n'+'\n'.join(
        f'layout {k} {20+(i%4)*280} {80+(i//4)*170}' for i,k in enumerate(order))+'\n'
    return out


if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('source',type=Path);a.add_argument('repo',type=Path)
    a.add_argument('--emit',action='store_true')
    ns=a.parse_args();out=derive(ns.source,ns.repo)
    if ns.emit:print(out,end='')
    elif Path(__file__).with_name('room.nwgraph').read_text()!=out:raise SystemExit('editable room differs from author-derived graph')
    else:print(sha256(out.encode()).hexdigest())
