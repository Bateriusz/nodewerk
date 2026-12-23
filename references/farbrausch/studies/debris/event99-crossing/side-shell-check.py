"""Perimeter increment: actual earlier public leaf versus new private leaf and stock role linkage."""
"""FHD crop controls and full one-cue source link; never a player/package run."""
from pathlib import Path
from hashlib import sha256
import json, math, sys, tempfile

import nw03_compiler as cc
import nw13_film as film
import nw13_render as rend
import nw13_scene as sc
import nw20_composition as composition
import nw20_whole_film as whole
import nw13_audio
from film_glare_wire import STAGES

D=235032
W,H=1920,1080
p=Path(sys.argv[1])
raw=p.read_text()
def parsed(s,name):
    doc,errors=cc.parse_graph_text(s,source_name=str(name)); assert doc is not None and not errors,errors
    return doc

def oracle(s,name):
    doc=parsed(s,name); root,=cc._reachable_shader_roots(doc)
    return film.FrameOracle(doc,root)

def param(s,k):
    r=next(l for l in s.splitlines() if l.startswith('  param '+k+' '))
    return r,json.loads(json.loads(r.split(' ',4)[4]))

def depth_ray(camera,optics,x,y,renderer):
    forward=rend._normalize(camera.forward)
    right=rend._normalize(rend._cross(forward,camera.up)); up=rend._normalize(rend._cross(right,forward))
    l,t,w,h=optics.rectangle(W,H)
    nx=(2*(x-l+.5)/w-1)*camera.vertical_tangent*camera.aspect
    ny=(1-2*(y-t+.5)/h)*camera.vertical_tangent
    d=rend._normalize(tuple(forward[i]+right[i]*nx+up[i]*ny for i in range(3)))
    v=rend._dot(d,forward); n=camera.near/v
    o=tuple(camera.position[i]+d[i]*n for i in range(3))
    return renderer.trace(o,d,max_distance=min(camera.far/v,renderer.max_distance)-n)

a=oracle(raw,p)
_,value=param(raw,'scene')
prior=Path(sys.argv[2]).read_text()
assert sha256(prior.encode()).hexdigest()=='a5296e39663e15c9bd5686a2d4e07d9f123c9fa7ea243aeb5b1be25a1a674398'
_,baseline=param(prior,'scene')
assert param(prior,'production')==param(raw,'production')
brown=[o for o in value['objects'] if o['id'].startswith('side_shell_')]
assert len(brown)==5 and len(value['objects'])==50
assert [o for o in value['objects'] if o not in brown]==baseline['objects']
assert [m for m in value['materials'] if m['id']!='m_11884']==baseline['materials']
assert all(value[k]==v for k,v in baseline.items() if k not in ('objects','materials'))
b=oracle(prior,sys.argv[2])
found=[]
for tick in (0,40000,80000,117516,145000,180000,D-1):
    camera=sc.camera_state(a.scene,tick)
    fw=rend._normalize(camera.forward); right=rend._normalize(rend._cross(fw,camera.up)); up=rend._normalize(rend._cross(right,fw))
    left,top,w,h=a.scene.film_camera_optics.rectangle(W,H)
    ray_pixels=[]
    for actor in brown:
        v=tuple(x-y for x,y in zip(actor['transform']['position'],camera.position,strict=True)); z=rend._dot(v,fw)
        if z<=camera.near: continue
        x=left+(1+rend._dot(v,right)/(z*camera.vertical_tangent*camera.aspect))*w/2-.5
        y=top+(1-rend._dot(v,up)/(z*camera.vertical_tangent))*h/2-.5
        for dy in (0,-8,8,-24,24,-64,64):
            for dx in (0,-8,8,-24,24,-64,64):
                xx,yy=round(x)+dx,round(y)+dy
                if left<=xx<left+w and top<=yy<top+h: ray_pixels.append((xx,yy))
    a.sample(tick,(W//2,H//2,W//2+1,H//2+1)); b.sample(tick,(W//2,H//2,W//2+1,H//2+1))
    for x,y in dict.fromkeys(ray_pixels):
        d=depth_ray(camera,a.scene.film_camera_optics,x,y,a.renderer)
        if d is None or not d.object_id.startswith('side_shell_'):continue
        base=depth_ray(camera,b.scene.film_camera_optics,x,y,b.renderer)
        rgba,depth,_=a.sample(tick,(x,y,x+1,y+1)); old,olddepth,_=b.sample(tick,(x,y,x+1,y+1))
        if rgba==old: continue
        finite=lambda z:z if math.isfinite(z) else None
        found.append(dict(tick=tick,pixel=[x,y],source_owner=d.object_id,rgba=rgba,view_depth=finite(depth[0]),
                          prior_owner=None if base is None else base.object_id,prior_rgba=old,prior_view_depth=finite(olddepth[0])))
        break
    else: continue
assert found,'side shell is not visibly selected by actual camera over prior geometry'
name,txt,duration,hashes=composition._linked_graph(lambda *_:raw.encode(),p.name,W,H)
assert duration==D
clip=composition.Clip('event99','Event 99, side shell selective increment',name,0,duration,0,txt,hashes)
_,scratch,generated,_=whole.scene_program(clip,0,16,1,portable_scene=True)
roles={s.entry_point:sha256(s.hlsl.encode()).hexdigest() for s in generated}
assert list(roles)==['CSMain','FilmPrepare','FilmRefit']
print(json.dumps(dict(prior_leaf=sha256(prior.encode()).hexdigest(),leaf=sha256(raw.encode()).hexdigest(),
                      selected_objects=50,added_closed_pieces=5,active_timeline_ticks=0,
                      role_source=roles,scratch=scratch,actual_fhd_camera_witness=found),indent=2))
