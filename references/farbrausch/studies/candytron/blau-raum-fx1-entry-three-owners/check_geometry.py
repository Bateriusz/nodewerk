"""One interior-ray control of the three original scene owners, without playback."""
from dataclasses import replace
from pathlib import Path
import math
import re
import sys
import numpy as np


def need(x,message):
    if not x:
        raise ValueError(message)


def verify(root,graph_path):
    study=root/'references/farbrausch/studies/candytron'
    sys.path.insert(0,str(study/'blau-raum-fx1-entry-object'))
    sys.path.insert(1,str(root/'tools'))
    # This is the existing independent projector, not generated Render11 HLSL.
    from check_object import compiler,read_scene,triangles,ray
    prior_path=study/'blau-raum-fx1-entry-ensemble'/'entry.nwgraph'
    raw=graph_path.read_text();prior=prior_path.read_text()
    node=lambda s,k: re.search(rf'(?m)^node {k} .*\n(?:  .*\n)*',s)[0]
    old=compiler.load_graph(prior_path); new=compiler.load_graph(graph_path)
    for k in old.nodes:
        i=getattr(k,'node_id',None) or k
        if i!='viewport':
            need(node(raw,i)==node(prior,i),'previously accepted node bytes changed: '+i)
    scene=read_scene(new)
    need([[x.source_id for x in scene.path(g.scene)] for g in scene.groups]==[
         ['actor_pose','common'],['room_motion','room_outer','common'],['object_pose','common']],
         'actor must precede both retained owners under their same common parent')
    need(scene.materials[0]==scene.materials[2] and scene.images[0]==scene.images[2],
         'source actor and solid share the same ordered material and texture owners')
    win,=scene.camera['source_euler'].windows
    need((win.master_begin,win.local_end,win.cut_begin_q16,win.cut_end_q16)==
         (5777597,331356,17354752,18350080),'preserve actual non-retimed source window')
    geom=[triangles(replace(scene,prototypes=(scene.prototypes[g.prototype],),groups=(g,))) for g in scene.groups]
    eye=scene.camera['projection_scale']
    for xy,expected in (((161.5,778.5),(math.inf,2.105758,.631881)),
                        ((511.5,511.5),(.697169,3.553196,math.inf))):
        front=tuple(float(ray(t,xy,eye)[0]) for t in geom)
        need(all(math.isclose(a,b,abs_tol=1e-5,rel_tol=0) for a,b in zip(front,expected,strict=True)),
             'actual interior geometry ownership at exact same sample')
        print('raster entry front depths actor / room / solid:',xy,front)
    print('one structural admission:',{k:scene.forecast[k] for k in ('placements','draws','roles','source_bytes')})


if __name__=='__main__':
    verify(Path(sys.argv[1]),Path(__file__).with_name('entry.nwgraph'))
