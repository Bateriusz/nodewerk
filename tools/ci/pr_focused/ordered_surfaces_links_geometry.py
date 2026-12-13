"""Revalidate a frozen source-only shell-overlap sample before native capture.

The fixed point was selected by a geometry-only 16-pixel grid before receiving
native images at its tick. This is not a portable raster/depth certificate.
Native ordinary/black-background-image comparison remains mandatory.
"""
from __future__ import annotations

from hashlib import sha256
import math
import nw06_retained as retained
import nw06_retained_motion as motion
import nw06_retained_prototype as prototype

PIXEL = (752,272)
LAYERS = ((0,570),(2,486))


def euler(turns):
    sx, sy, sz = [math.sin(x*math.tau) for x in turns]
    cx, cy, cz = [math.cos(x*math.tau) for x in turns]
    return ((cy*cz,cy*sz,-sy),(-cx*sz+sx*sy*cz,cx*cz+sx*sy*sz,sx*cy),
            (sx*sz+cx*sy*cz,-sx*cz+cx*sy*sz,cx*cy))


def rotate(p,matrix):
    return tuple(sum(p[k]*matrix[k][j] for k in range(3)) for j in range(3))


def preregister(document,tick):
    assert tick == 250434
    scene = retained.read(document)
    assert scene.viewport == (240,0,1440,1080) and scene.aspect == (4,3)
    _,phase = motion.phase_value(scene.surface_models[0]['clock'],tick,scene.duration)
    a,b = scene.camera['keys']
    assert (a['time'],b['time'],a['zoom'],b['zoom']) == (0,1,1,1)
    eye = tuple(x+phase*(y-x) for x,y in zip(a['position'],b['position']))
    for _,_,translation in motion.evaluate(scene.scene_translation,tick,scene.duration)[2]:
        eye = tuple(x-y for x,y in zip(eye,translation))
    view = tuple(zip(*euler(tuple(x+phase*(y-x) for x,y in zip(a['rotation_turns'],b['rotation_turns'])))))
    vertices = [prototype.evaluate(packet) for packet in scene.prototypes]
    models = {i: [(scale,euler(turns),translation) for scale,turns,translation in
              motion.evaluate(model,tick,scene.duration)[2]] for i,model in enumerate(scene.surface_models)}
    near,far = scene.camera['near'],scene.camera['far']
    def triangle(batch,instance,index):
        repeat = ((1.,0.,0.),(0.,1.,0.),(0.,0.,1.))
        step = euler(batch['rotation_step_turns'])
        for _ in range(instance): repeat = tuple(rotate(row,step) for row in repeat)
        result = []
        for vertex in vertices[batch['prototype']-2][3*index:3*index+3]:
            p = tuple(x+n*(instance*batch['normal_step']) for x,n in zip(vertex[:3],vertex[3:6]))
            p = tuple(x*batch['inner_scale']*batch['batch_scale'] for x in rotate(p,repeat))
            for scale,rotation,translation in models[batch['model']]:
                p = tuple(x+y for x,y in zip(rotate(tuple(x*s for x,s in zip(p,scale)),rotation),translation))
            p = rotate(tuple(x-y for x,y in zip(p,eye)),view)
            if not near < p[2] < far: return None
            result.append((240+720*(1+p[0]/p[2]),540*(1-p[1]*4/3/p[2]),p[2],*vertex[6:8]))
        return result
    def barycentric(points):
        if points is None:return None
        q0,q1,q2 = points
        aa,bb=q0[0]-q2[0],q1[0]-q2[0]
        cc,dd=q0[1]-q2[1],q1[1]-q2[1]
        determinant=aa*dd-bb*cc
        if abs(determinant)<=1e-8:return None
        x,y=PIXEL[0]+.5-q2[0],PIXEL[1]+.5-q2[1]
        b0,b1=(dd*x-bb*y)/determinant,(-cc*x+aa*y)/determinant
        return b0,b1,1-b0-b1
    for batch in scene.surfaces:
        if batch['prototype'] != 2:continue
        for index in range(len(vertices[0])//3):
            bary=barycentric(triangle(batch,0,index))
            assert bary is None or min(bary)<=-.01, 'frozen sample now intersects an opaque body'
    background, = [b for b in scene.surfaces if b['prototype']==3 and b['source_pass']==0]
    assert background['count']==7
    for instance,index in LAYERS:
        points=triangle(background,instance,index)
        bary=barycentric(points)
        assert bary is not None and min(bary)>.025
        weights=[b/p[2] for b,p in zip(bary,points)]
        uv=tuple(sum(w*p[j] for w,p in zip(weights,points))/sum(weights) for j in (3,4))
        assert math.hypot(*(v-math.floor(v)-.5 for v in uv))<.16
    return dict(graph_sha256=sha256(document.source_text.encode()).hexdigest(),tick=tick,pixel=list(PIXEL),
        extent=[1920,1080],viewport=list(scene.viewport),layers=[dict(instance=i,triangle=t) for i,t in LAYERS],
        minimum_nominal_barycentric=.025,maximum_nominal_spot_radius=.16,
        selection='frozen source-only grid preselection; revalidated at the fixed point, outside opaque bodies',
        claim='preregistered sample; native ordinary/black-background-image difference remains required')
