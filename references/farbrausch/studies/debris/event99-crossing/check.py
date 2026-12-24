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
r,value=param(raw,'scene')
brown=[o for o in value['objects'] if o['id'].startswith('brown_')]
value['objects']=[o for o in value['objects'] if not o['id'].startswith('brown_')]
roadonly=raw.replace(r,'  param scene '+json.dumps(json.dumps(value,sort_keys=True,separators=(',',':'))))
b=oracle(roadonly,p)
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
        if d is None or not d.object_id.startswith('brown_'):continue
        base=depth_ray(camera,b.scene.film_camera_optics,x,y,b.renderer)
        rgba,depth,_=a.sample(tick,(x,y,x+1,y+1)); old,olddepth,_=b.sample(tick,(x,y,x+1,y+1))
        if rgba==old: continue
        finite=lambda z:z if math.isfinite(z) else None
        found.append(dict(tick=tick,pixel=[x,y],source_owner=d.object_id,rgba=rgba,view_depth=finite(depth[0]),
                          road_only_owner=None if base is None else base.object_id,road_only_rgba=old,road_only_view_depth=finite(olddepth[0])))
        break
    else: continue
assert len(found)==7,'one or more genuine source camera exposures are missing'
master=Path('samples/debris-village-study/debris-village-study.nwgraph')
source_clock=json.loads(master.with_name('silent-clock.song.json').read_text());source_clock['duration_ticks']=D
clock_bytes=nw13_audio.compile_to_nwas(source_clock)
glare=dict(version=1,owner=10441,**{'pass':31},flags=0,threshold=128,tint=[160,224,255],radii=[.010000001639127731,.004999998956918716],gains=[1.375,1.375],smooth=.75,interval=[0,D])
header=raw.split('node film ')[0]
detached=header+f'''node clips nw.film.clip_begin@1.0.0 frequency=initialization residency=logical
node clock nw.film.clock@1.0.0 frequency=initialization residency=logical
node titles nw.film.title_begin@1.0.0 frequency=initialization residency=logical
node event99 nw.film.clip@1.0.0 frequency=initialization residency=logical
  param duration {D}
  param label "Event 99, selected Brown House and road layers"
  param local_start 0
  param production crossing.nwgraph
  input previous clips.out
node score nw.film.score@1.0.0 frequency=initialization residency=logical
  param sha256 {sha256(clock_bytes).hexdigest()}
  param source silent.song.json
node sequence nw.film.compose@2.0.0 frequency=initialization residency=logical
  param glare {json.dumps(json.dumps(glare,separators=(',',':'),sort_keys=True))}
  input clips event99.out
  input clock clock.out
  input score score.out
  input titles titles.out
'''
with tempfile.TemporaryDirectory(prefix='nodewerk-event99-glare-') as tmp:
    here=Path(tmp); (here/'crossing.nwgraph').write_text(raw); (here/'silent.song.json').write_text(json.dumps(source_clock))
    doc=parsed(detached,here/'sequence.nwgraph'); linked=composition.read(doc)
    assert linked.score==clock_bytes and linked.score_end==D and linked.glare.active_in(0,D)
    assert not linked.glare.active_in(D,D+1)
    program=whole.lower_program(doc,linked,whole.overlay_atlas(linked,(W,H)),(W,H)); roles=[s.entry_point for s in program[5]]
    assert tuple(role for role in roles if role in STAGES)==STAGES,roles
print(json.dumps(dict(graph_sha=sha256(raw.encode()).hexdigest(),source_window=[3290454,3525486],stock_fhd_roles=roles,
                      camera_witnesses=found,master_delta=0,post_scope='detached complete interval only; second independent master interval unsupported'),indent=2))
