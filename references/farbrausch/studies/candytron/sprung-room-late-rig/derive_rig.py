"""Generate one source-clock Sprung room tick using the actual late light rig."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'tools/nw06_source_tcb.py').is_file())
BASE = HERE.parent/'sprung-room'
sys.path[:0] = [str(BASE), str(ROOT/'tools')]
from check_room import generate, Q, encode, matrix, mul, node, parameter, parameters, require, source_bytes, tick, words
from nw06_source_tcb import read_curve, evaluate_q16


def field(text, key):
    return json.loads(json.loads(re.search(rf"(?m)^  param {key} (.*)$",text)[1]))


def constant(q):
    return dict(version=1,keys=[[0,[0,0,0]]],base_q16=q,tension_q16=0,continuity_q16=0)


def build(csl):
    old=(BASE/'room.nwgraph').read_text()
    require(sha256(old.encode()).hexdigest()=="47ee5d83db2799baf3c5dda601eaf860706c7eadae5314968450ffde43db0218"
            and generate(csl)==old, 'authenticated original editable Sprung room')
    src=source_bytes(csl,'CSL').decode('latin1')
    shot=src.split('  store walk_scene_room;',1)[1].split('  store babe_sprung_scene_fx1;',1)[0]
    target=8911503
    camera=field(node(old,'camera'),'recipe')
    full,=camera['windows']
    a,b=full['cut_begin_q16'],full['cut_end_q16']
    beat=(target*147//160)*Q//20045
    phase=(beat-a)*Q//(b-a)
    require(a<beat<beat+1<b and phase==64000 and (tick(beat),tick(beat+1))==(target,target+1),
            'exact single-tick source span inside Sprung')
    # Evaluate the full source phase before emitting the one-tick leaf. Do not
    # feed the cropped clock (local phase zero) into the original cut curves.
    camera['windows']=[dict(local_begin=0, local_end=1,master_begin=target,cut_begin_q16=beat,cut_end_q16=beat+1)]
    common=field(node(old,'common'),'transforms')
    rot=evaluate_q16(read_curve(common.pop('rotation_curve'),'common',result_bound=32),phase)
    stage,=common['stages']
    require(stage['scale']==[1,1,1] and stage['translation']==[0,0,0], 'pure source common rotation')
    stage['rotation_turns']=[v/Q for v in rot]
    basis=matrix(stage['rotation_turns'])
    layers=field(node(old,'viewport'),'screen_layers')
    late,=layers['layers']
    color=evaluate_q16(read_curve(late['color'],'terminal ADD'),phase)
    late['color']=constant(color)
    edits={'camera': parameter(node(old,'camera'),'recipe',encode(camera)),
           'common': parameter(node(old,'common'),'transforms',encode(common)),
           'viewport': parameter(parameter(node(old,'viewport'),'duration_ticks','1'),'screen_layers',encode(layers))}
    roles=[]
    for i,light in enumerate(parameters('LightScene',shot)):
        angles,pos=[words(v) for v in re.findall(r'\[([^\]]+)\]',light)][1:]
        kind=int(light.split('],')[-1].split(',')[0])
        key=f'light_{i}'
        role,value=('direction',matrix([v/Q for v in angles])[2]) if kind==2 else ('position',[v/Q for v in pos])
        roles.append((kind,role))
        edits[key]=parameter(node(old,key),role,' '.join(map(str,mul(value,basis))))
    require(roles==[(2,'direction'),(2,'direction'),(0,'position'),(0,'position')],'original four rigid siblings')
    for key,value in edits.items():
        old=old.replace(node(old,key),value)
    return old,dict(master_tick=target,phase_q16=phase,rotation_q16=rot,late_rgb_q16=color)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source',type=Path); cli.add_argument('--emit',action='store_true'); a=cli.parse_args()
    graph,receipt=build(a.source)
    if a.emit:
        print(graph,end='')
    else:
        require(graph==(HERE/'late-rig.nwgraph').read_text(),'derived graph mismatch')
        print(receipt)
