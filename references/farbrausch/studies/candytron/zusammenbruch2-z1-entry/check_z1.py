"""Independent same-camera z1 entry visibility; one focused Render11 lower."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import math,sys
import numpy as np


def need(ok,msg):
    if not ok: raise ValueError(msg)


def main(root, candidate):
    ref=root/'references/farbrausch/studies/candytron'
    sys.path[:0]=[str(root/'tools'),str(ref/'blau-raum-fx1-entry-object'),str(ref/'real-end-original-actor')]
    from check_object import compiler,read_scene,ray,triangles
    from derive_original import node, recipe
    from nw06_raster_hierarchy_program import lower
    before=(ref/'zusammenbruch2'/'room-and-pillow.nwgraph').read_text();after=candidate.read_text()
    old,diag=compiler.parse_graph_text(before,source_name='<stock sampler>',_defer_source_admission=True)
    doc,errors=compiler.parse_graph_text(after,source_name=str(candidate),_defer_source_admission=True)
    need(not diag and not errors,'candidate structure')
    for key in old.nodes:
        if key not in ('viewport','camera'):
            need(node(before,key)==node(after,key),'changed existing room/pillow/light node '+key)
    for key in ('rgb_filter','screen_layers'):
        need(recipe(node(before,'viewport'),key)==recipe(node(after,'viewport'),key),'changed original ordered post')
    for key in ('position','euler_radians','projection_scale','near','far','clock'):
        need(recipe(node(before,'camera'),'recipe')[key]==recipe(node(after,'camera'),'recipe')[key],'changed original camera '+key)
    scene=read_scene(doc)
    need(scene.duration==1 and [[x.source_id for x in scene.path(g.scene)] for g in scene.groups]==
         [['z1_scene_source','common'],['pillow_motion','common'],['room_motion','room_outer','common']],
         'source actor-first draw order and inherited actual transforms')
    view=scene.camera['source_euler'];win,=view.windows
    need((win.local_begin,win.local_end,win.master_begin,win.cut_begin_q16,win.cut_end_q16)==(0,1,5410787,248*65536,248*65536+1),'lost actual entry sample')
    need([r['blend'] for r in scene.materials[0]]==['replace','smooth'] and [r['coordinates'] for r in scene.materials[0]]==['camera_normal','uv0'],
         'did not preserve independently authored same source material')
    source=[triangles(replace(scene,prototypes=(scene.prototypes[g.prototype],),groups=(g,))) for g in scene.groups]
    projection=scene.camera['projection_scale']
    probe=(368.5,657.5)
    observed=tuple(float(ray(g,probe,projection)[0]) for g in source)
    expected=(.9712749820745269,math.inf,9.990143177530143)
    need(all(math.isclose(a,b,abs_tol=1e-5,rel_tol=0) for a,b in zip(observed,expected,strict=True)),
         'actual same-camera geometry membership/depth for z1, pillow and room changed')
    program=lower(scene,doc,(1920,1080))
    profile={'bytes_hlsl':sum(len(role.generated.hlsl.encode()) for role in program.shaders),
             'roles':len(program.shaders),'duration':program.duration,
             'vertices_indices':[(p.vertices,p.index_count) for p in scene.prototypes]}
    print('admitted actual source bank:',profile)
    need(profile==dict(bytes_hlsl=184033,roles=77,duration=1,vertices_indices=[(3710,22260),(674,4032),(1190,6144)]),
         'focused source-bound FHD structural proof changed')
    print('actual entry ray actor / pillow / room:',probe,observed)

if __name__=='__main__':main(*(Path(p).resolve() for p in sys.argv[1:]))
