"""Actual stock camera, moving opaque owner's visibility and one focused FHD source link."""
from bisect import bisect_right
from pathlib import Path
from hashlib import sha256
from math import dist,isfinite
from struct import pack,unpack
import json,sys
import nw03_compiler as cc,nw13_film as film,nw13_scene as sc,nw13_render as rend
import nw20_composition as cp,nw20_whole_film as wh
from film_camera_layered import add,divide,multiply
BEG,END=8461166,8813715
D=END-BEG
W,H=1920,1080
p=Path(sys.argv[1]);raw=p.read_text()
def parsed(s,f):
    g,issues=cc.parse_graph_text(s,source_name=str(f));assert g is not None and not issues,issues
    return g

def oracle(s,f):
    g=parsed(s,f); root,=cc._reachable_shader_roots(g)
    return film.FrameOracle(g,root)

def param(s,k):
    prefix='  param '+k+' '
    r=next(l for l in s.splitlines() if l.startswith(prefix))
    return r,json.loads(json.loads(r[len(prefix):]))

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

orig=oracle(raw,p)
r,value=param(raw,'scene')
selected=[o for o in value['objects'] if o['id'].startswith('wooler_house_')]
assert len(selected)==8 and len(value['objects'])==24
v=orig.scene; assert len(v.shots)==1 and len(v.lights)==2 and len(v.objects)==24
opts=v.film_camera_optics
assert opts.duration==D and [seg.last for seg in opts.segments]==[.25,.375,.5,.625,1.]
assert v.film_point_shadow_casters.lights==('point_2478',)
max_phase=(0.,0)
knots=[.25,.375,.5,.625]; mismatches=[]
for t in range(D):
    q=(((BEG+t)*147//160)<<16)//13496-(576<<16)
    expected=q/(24<<16)
    actual=divide(float(t),float(D))
    delta=abs(expected-actual)
    if delta>max_phase[0]:max_phase=delta,t
    if bisect_right(knots,expected)!=bisect_right(knots,actual):mismatches.append(t)
assert max_phase[0]<3.2e-6
A='wooler_post_00'; anchor=next(o for o in value['objects'] if o['id']==A)
assert len(anchor['tracks'])==1 and all(o['parent']==A and 'tracks' not in o for o in value['objects'] if o['id']!=A)
without=json.loads(json.dumps(value));without['objects']=[o for o in without['objects'] if not o['id'].startswith('wooler_house_')]
nt=lambda rows:raw.replace(r,'  param scene '+json.dumps(json.dumps(rows,sort_keys=True,separators=(',',':'))))
comparison=oracle(nt(without),p)
frame_times=(0,60000,100000,D//2,220000,290000,D-1)
witnesses=[]; pose=[]
finite=lambda z:z if isfinite(z) else None
by_id={o['id']:o for o in value['objects']}
ap=tuple(anchor['transform']['position'])
for t in frame_times:
    cam=sc.camera_state(v,t); fw=rend._normalize(cam.forward)
    rt=rend._normalize(rend._cross(fw,cam.up)); up=rend._normalize(rend._cross(rt,fw)); l,top,w,h=opts.rectangle(W,H)
    a=4*t/D
    for obj in by_id.values():
        expected=tuple(obj['transform']['position'][j]+(ap[j] if obj['id']!=A else 0)+(a if j==0 else 0) for j in range(3))
        transform=sc.world_matrix(v,obj['id'],t); actual=tuple(q[3] for q in transform[:3]);assert dist(actual,expected)<1e-12,(obj['id'],actual,expected)
    moved={key:list(light.position_track.value_at(t)) for key,light in v.lights.items()}
    for key,actual in moved.items():
        x,y,z=v.lights[key].position;assert dist(actual,(x+a,y,z))<1e-12
    pose.append(dict(tick=t,x_translation=a,points=moved))
    pix=[]
    for obj in by_id.values():
        m=sc.world_matrix(v,obj['id'],t);delta=tuple(q[3]-p for q,p in zip(m[:3],cam.position)); z=rend._dot(delta,fw)
        if z<=cam.near:continue
        x=l+w/2*(1+rend._dot(delta,rt)/(z*cam.vertical_tangent*cam.aspect))-.5
        y=top+h/2*(1-rend._dot(delta,up)/(z*cam.vertical_tangent))-.5
        for dy in (0,-3,3,-12,12,-24,24,-48,48):
            for dx in (0,-3,3,-12,12,-24,24,-48,48):
                xx,yy=round(x)+dx,round(y)+dy
                if l<=xx<l+w and top<=yy<top+h:pix.append((xx,yy))
    orig.sample(t,(W//2,H//2,W//2+1,H//2+1));comparison.sample(t,(W//2,H//2,W//2+1,H//2+1))
    by_kind={}
    for x,y in dict.fromkeys(pix):
        hit=depth_ray(cam,opts,x,y,orig.renderer)
        if hit is None:continue
        kind='house' if '_house_' in hit.object_id else 'post'
        if kind in by_kind:continue
        rgba,depth,_=orig.sample(t,(x,y,x+1,y+1));old,olddepth,_=comparison.sample(t,(x,y,x+1,y+1))
        before=depth_ray(cam,opts,x,y,comparison.renderer)
        by_kind[kind]=dict(pixel=[x,y],selected=hit.object_id,depth=finite(depth[0]),rgba=rgba,
                           without_house_owner=before.object_id if before else None,
                           without_house_depth=finite(olddepth[0]),without_house_rgba=old)
        if len(by_kind)==2:break
    if by_kind:witnesses.append(dict(tick=t,**by_kind))
print('real CPU witnesses',json.dumps(witnesses),file=sys.stderr)
assert any(w.get('house',{}).get('without_house_rgba')!=w.get('house',{}).get('rgba') for w in witnesses if 'house' in w),'no actual visible source house after motion'
name,txt,dur,hashes=cp._linked_graph(lambda *_:raw.encode(),p.name,W,H)
assert dur==D
clip=cp.Clip('event115','Wooler, original moving opaque environment',name,0,dur,0,txt,hashes)
scene_table,scratch,generated,frame=wh.scene_program(clip,0,16,1,portable_scene=True)
roles={s.entry_point:sha256(s.hlsl.encode()).hexdigest() for s in generated}
assert list(roles)==['CSMain','FilmPrepare','FilmRefit']
print(json.dumps(dict(author_source_window=[BEG,END],stock_graph=sha256(raw.encode()).hexdigest(),
                      source_clock=dict(audited_ticks=D,max_normalized_phase_error=max_phase,
                                        max_world_x_error=4*max_phase[0],segment_clock_quantization=mismatches),
                      exact_source_scene=['one selected complete opaque house shell','16 actual closed posts','two tracked Points'],
                      master_delta_ticks=0,local_pose=pose,actual_fhd_witnesses=witnesses,
                      role_source=roles,scratch=scratch),indent=2))
