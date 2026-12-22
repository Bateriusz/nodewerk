"""Independent ray controls for the ordinary editable Global42 third object (NumPy)."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys
import numpy as np

from derive import HERE, ROOT, Q, build, face_draws, node, recipe, require, surface
import nw03_compiler as compiler
import nw06_indexed_cage as cage
import nw06_raster_generated as geo
from nw06_raster_hierarchy_scene import read_scene
from nw06_source_tcb import evaluate_q16


def triangles(scene, *, skip_parent=False):
    payload = scene.prototypes[0]
    points = np.frombuffer(payload.vertex_bytes, '<f4').reshape((-1,8))[:,:3].astype(float)
    path=tuple(scene.path(scene.groups[0].scene))
    for link in path[:1] if skip_parent else path:
        for stage in link.transform.stages:
            a=np.array(geo.matrix(stage))
            points = points@a[:3,:3]+a[3,:3]
    view=scene.camera['source_euler']
    angle=np.array(evaluate_q16(view.angles,0))/Q
    basis=np.array(geo.rotation(angle,turns=False))
    points=(points-np.array(evaluate_q16(view.position,0))/Q)@basis.T/4
    indices=np.frombuffer(payload.index_bytes,'<u4').reshape((-1,3))
    return points[indices]


def ray(tris, probe, projection):
    x,y=probe
    d=np.array([(2*x/1024-1)/projection[0],(1-2*y/1024)/projection[1],1])
    a,b,c=np.moveaxis(tris,1,0); ab=b-a; ac=c-a
    cross=np.cross(d,ac); det=np.einsum('ij,ij->i',ab,cross)
    # Front/back and nearest legal triangle are separate from projected bounds.
    # Reflected world and reflected camera basis cancel in view coordinates.
    ids=np.flatnonzero(abs(det)>1e-10)
    ab, ac, det, cross, t=ab[ids], ac[ids], det[ids], cross[ids], -a[ids]
    u=np.einsum('ij,ij->i',t,cross)/det; q=np.cross(t,ab)
    v=(q@d)/det; z=np.einsum('ij,ij->i',ac,q)/det
    inside=(u>1e-5)&(v>1e-5)&(u+v<1-1e-5)&(z>=.03125)&(z<=64)
    return tuple(min(z[inside & (det*sign>0)], default=float('inf')) for sign in (1,-1))


def cases(src):
    text,selected,skip=build(src); graph=HERE/'object.nwgraph'
    require(text==graph.read_text(),'source reconstruction changed')
    require(skip==1586 and selected==[11,62,70,115,297,319,353,512,514], 'original seeded face IDs')
    for s,k in ((122,skip),(123,skip-1)):
        require([i for i,v in enumerate(face_draws(s,k,528)) if v<=5]!=selected,'seed/skip controls')
    scene=read_scene(compiler.load_graph(graph))
    require([a.source_id for a in scene.path(scene.groups[0].scene)]==['object_pose','common'],'source attachment and common parent')
    win,=scene.camera['source_euler'].windows
    require((win.master_begin,win.local_end,win.cut_begin_q16,win.cut_end_q16)==(5777597,331356,17354752,18350080),'true source window')
    require([(r['coordinates'],r['blend'],r['light_mask']) for r in scene.materials[0]]==
            [('camera_reflection','replace',1),('uv0','smooth',65535)],'original ordered material passes')
    geom=recipe(node(text,'object_cage'),'recipe')
    require(len(geom['positions'])==674 and len(geom['faces'])==672 and len(geom['twins'])==2688 and
            len(set(geom['source_halfedges']))==2688,'closed topology after four facewise steps')
    # No selected caps: compare the full original cube after one stock subdivision,
    # keeping its UV owner, real object transforms, camera and two material passes.
    plain=surface((9,6,14),123,-1,4,0,(1,1,1),(0,0,0))[0]
    base=cage.bake(json.dumps(plain,separators=(',',':')),version=2)
    full=triangles(scene); none=triangles(replace(scene,prototypes=(base,))); wrong=triangles(scene,skip_parent=True)
    return scene,full,none,wrong


if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('source',type=Path);args=a.parse_args()
    scene,full,none,wrong=cases(args.source)
    p=(161.5,778.5); pr=scene.camera['projection_scale']
    front,back=ray(full,p,pr)
    require(abs(front-.63188090)<.00001 and abs(back-.70727989)<.00001,
            'interior near/far intersections on original exposed solid')
    require(all(np.isinf(ray(none,p,pr))) and all(np.isinf(ray(wrong,p,pr))),
            'unextruded cube or detached parent must miss both windings')
    print('PASS: nine caps, two materials, source placement and clock;',
          '1024-grid probe', p, 'depths',round(float(front),6),round(float(back),6))
