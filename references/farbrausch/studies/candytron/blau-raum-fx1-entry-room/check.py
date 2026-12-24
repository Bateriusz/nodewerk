"""Reproduce the exact Global42 study, stock lowering and source-negative controls."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

from derive_room import derive


def need(v, message):
    if not v:
        raise ValueError(message)


def main():
    a=argparse.ArgumentParser()
    a.add_argument('source',type=Path);a.add_argument('repo',type=Path)
    p=a.parse_args();path=Path(__file__).with_name('room.nwgraph')
    text=derive(p.source,p.repo)
    need(path.read_bytes()==text.encode(),'same editable graph')
    cp=subprocess.run([sys.executable,str(p.repo/'tools/nodewerkc.py'),'validate',str(path)],check=True,capture_output=True)
    cli=json.loads(cp.stdout)
    need(cli['valid'] and not cli['diagnostics'] and not cli['lowering']['diagnostics'],'stock CLI')
    from nw03_compiler import load_graph
    from nw06_raster_hierarchy_scene import read_scene,plan_scene
    from nw06_raster_hierarchy_program import lower
    from nw06_source_tcb import read_curve
    from check_layers import evaluate
    d=load_graph(path);s=read_scene(d);view=s.camera['source_euler']
    win,=view.windows
    need((win.local_begin,win.local_end,win.master_begin,win.cut_begin_q16,win.cut_end_q16)==
         (0,331356,5777597,17354752,18350080),'absolute and local source interval')
    need(view.position.base==(-55126/65536,-39426/65536,145152/65536)
         and view.angles.base==(-3295/65536,177664/65536,0.),'real distinct Euler viewport')
    group,=s.groups
    room,outer,parent=s.path(group.scene)
    need((room.source_id,outer.source_id,parent.source_id)==('room_motion','room_outer','common'),'original path ordering')
    common=parent.transform.stages[-1]
    need(common['rotation_turns'][1]==(-166913+26624)/65536 and
         common['translation']==(0.,61570/65536,0.) and parent.transform.translation is None and
         parent.transform.rotation is None,'actual source exposure plus explicit nonanimated scope')
    need(len(s.lights)==2 and all(t=='point' for t,_ in s.lights),'point-only rig')
    good=[(-1.08827507496,.939483642578,.453387022018),(8.41671466827,.939483642578,1.70406889915)]
    for (_,light),xyz in zip(s.lights,good,strict=True):
        need(max(abs(a-b) for a,b in zip(light['position'],xyz))<1e-6 and light['range']==201 and
             light['attenuation']==(1.,0.,0.),'point position follows source common parent once')
    need(s.lights[0][1]['diffuse']==(26/256,42/256,220/256) and
         s.lights[1][1]['ambient']==(176/256,0,0),'actual intro color swizzles')
    need(s.post.tint_gain_code==0 and s.post.merge=='add','no false historical pre-layer post')
    pixel=(40,90,160)
    need(evaluate(s.layers,0,pixel)==pixel and evaluate(s.layers,0xc300,pixel)==(201,245,250) and
         evaluate(s.layers,65535,pixel)==(3,0,8),'correct independently timed color draws')
    for alt in (s.layers[::-1],s.layers[:1],s.layers[1:]):
        need(evaluate(alt,0xc300,pixel)!=(201,245,250),'negative layer order/identity')
    # Negative control: original third Spline108 key participates as the
    # right neighbor, but cannot be installed in this stock motion reader.
    curve=dict(version=1,keys=[[0,[0,0,0]],[65536,[0xdf00,0,-0x11601]],
                   [68608,[0,0,0]]],base_q16=[0,61570,0],tension_q16=0,continuity_q16=0)
    try: read_curve(curve,'source Spline108')
    except ValueError as exc: need('phase' in str(exc),'specific Spline108 boundary')
    else: raise ValueError('Spline108 must not silently truncate its third key')
    for extent in ((1920,1080),(2560,1440),(3840,2160)):
        c=plan_scene(d,extent)
        need((c['placements'],c['draws'],c['roles'])==(1,2,28),'stock profile plan')
    render=lower(s,d,(1920,1080))
    need(len(render.shaders)==28 and sum(q.generated.entry_point=='RasterPS' for q in render.shaders)==2,
         'two real driver-independent material draw sources')
    output=[x.generated.hlsl for x in render.shaders if x.generated.entry_point=='RasterOutputCS']
    need(len(output)==1 and output[0].index('code=min(255u,code+layer)')<
         output[0].index('code=(code*layer+127u)/255u'),'actual emitted late ADD -> MUL')
    print(json.dumps(dict(graph_sha256=sha256(text.encode()).hexdigest(),semantic=cli['semantic_digest'],
                          roles=len(render.shaders),hlsl_bytes=sum(len(x.generated.hlsl.encode()) for x in render.shaders),
                          clock=[win.master_begin,win.master_begin+win.local_end])))
    print('PASS: Global42 entry room, two true lamps, source clock, real material draws and later ADD/MUL emitted; no animated actor or historical intermediate post.')

if __name__=='__main__':main()
