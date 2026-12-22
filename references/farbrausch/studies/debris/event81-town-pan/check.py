"""Portable Event81 exposure check; at no point bake, clip or decimate the nine-key camera."""
import argparse, json, math, sys, subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import event81 as e

def check(repo,inputs):
    sys.path.insert(0,str(repo/'tools'))
    import nw03_compiler as c, nw13_film as f
    import nw20_composition as comp, nw20_whole_film as whole
    here=Path(__file__).parent
    graph=here/'noise-81-town.nwgraph'
    raw=e.entry(repo,inputs)
    e.need(graph.read_bytes()==raw.encode(),'checked-in editable exposure is stale')
    def validation(path):
        p=subprocess.run([sys.executable,'-B',str(repo/'tools/nodewerkc.py'),'validate',str(path)],capture_output=True,check=True)
        return json.loads(p.stdout)
    ok=validation(graph)
    e.need(ok['valid'] and not ok['lowering']['diagnostics'] and ok['lowering']['specialization_count']==1,'no usable stock shader')
    with TemporaryDirectory() as td:
        path=Path(td)/'full-source-pan.nwgraph'
        path.write_text(e.entry(repo,inputs,full=True),encoding='utf-8')
        full=validation(path)
    errors=full['lowering']['diagnostics']
    reason='camera_optics: layered optics requires two to eight bounded Hermite keys'
    e.need(full['lowering']['specialization_count']==0 and any(d['message']==reason for d in errors),'full-camera gate changed; reassess')
    def oracle(text):
        graph,errors=c.parse_graph_text(text,source_name='event81.nwgraph')
        e.need(graph is not None and not errors,'graph parse failed')
        root,=c._reachable_shader_roots(graph)
        return f.FrameOracle(graph,root)
    base=oracle(raw)
    scene=e.read_param(raw,'scene')
    # Negative: transplanting the 82 house into 81 is not the selected occurrence.
    for obj in scene['objects']:
        x,y,z=obj['transform']['position']
        # inverse of 81 placement then forward to the separate 82 placement
        ux=(-32*z-132)/1.375;uz=(-32*x+56)/1.375
        obj['transform'].update(position=[-(ux*1.25+154)/32,y*1.25/1.375,(uz*1.25-12)/32],rotation=[0,0,0],scale=[1.25/1.375]*3)
    enc=json.dumps(json.dumps(scene,sort_keys=True,separators=(',',':'),allow_nan=False))
    wrong=oracle('\n'.join('  param scene '+enc if l.startswith('  param scene ') else l for l in raw.split('\n')))
    evidence=[]
    for x,y,z in [(1172,796,5.58701366),(703,793,5.48887236),(944,787,5.54472440),(724,603,5.64171589)]:
        a=base.sample(0,(x,y,x+1,y+1));b=wrong.sample(0,(x,y,x+1,y+1))
        e.need(math.isclose(a[1][0],z,abs_tol=1e-6) and math.isinf(b[1][0]) and a[0][:3]!=b[0][:3],'house placement not distinguished')
        evidence.append(dict(pixel=[x,y],depth=a[1][0],rgb=a[0][:3],alternate='miss'))
    _,_,duration,authority=comp._linked_graph(lambda *unused:raw.encode(),graph.name,1920,1080)
    e.need(duration==1,'one selected source exposure only')
    clip=comp.Clip('shot','Source Event81 beat 506',graph.name,0,duration,0,raw,authority)
    _,scratch,programs,frame=whole.scene_program(clip,0,16,1,portable_scene=True)
    return dict(absolute_tick=7432900,master_ticks_added=0,scene_nodes=ok['node_count'],
                semantic_digest=ok['semantic_digest'],fhd_programs=[p.entry_point for p in programs],
                fhd_scratch_bytes=scratch,actual_exposure=evidence,whole_event_uncompiled=reason)

if __name__=='__main__':
    a=argparse.ArgumentParser()
    for arg in ('repo','inputs'):a.add_argument('--'+arg,type=Path,required=True)
    n=a.parse_args();print(json.dumps(check(n.repo,n.inputs),indent=2))
