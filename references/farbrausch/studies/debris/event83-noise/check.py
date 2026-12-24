"""Portable actual viewport/linked first-half carrier controls."""
import argparse, json, math, struct, sys
from pathlib import Path
from hashlib import sha256
import source

def run(repo, inputs, graph):
    sys.path.insert(0,str(repo/'tools'))
    import nw03_compiler as compiler, nw13_film as film, nw13_scene as scenes
    import nw20_composition as comp, nw20_whole_film as whole
    text=source.make(repo,inputs,False)
    assert graph.read_text()==text
    assert sha256(text.encode()).hexdigest()=='eec1c8c931352f0c7afd3511fc2299fa247951fc9287aff57ecf49ef4e0f84fc'
    def oracle(raw):
        doc,diag=compiler.parse_graph_text(raw,source_name=graph.name)
        assert not diag and doc is not None
        root,=compiler._reachable_shader_roots(doc)
        return film.FrameOracle(doc,root)
    base=oracle(text)
    assert len(base.scene.objects)==12 and base.scene.duration_ticks==470064
    def change(raw,key,fn):
        prefix='  param '+key+' '
        val=json.loads(json.loads(next(v[len(prefix):] for v in raw.splitlines() if v.startswith(prefix))))
        fn(val)
        token=json.dumps(json.dumps(val,sort_keys=True,separators=(',',':'),allow_nan=False))
        return '\n'.join(prefix+token if v.startswith(prefix) else v for v in raw.split('\n'))
    nohouse=oracle(change(text,'scene',lambda val:val.update(objects=[o for o in val['objects'] if not o['id'].startswith('house_')])))
    def primary(v,t,x,y):
        cam=scenes.camera_state(v.scene,t)
        l,tp,w,h=v.scene.film_camera_optics.rectangle(1920,1080)
        sample=v.sample(t,(x,y,x+1,y+1)); rgb,z=sample[0][:3],sample[1][0]
        if not (l<=x<l+w and tp<=y<tp+h):return None,rgb,z
        right=scenes._normalize(scenes._cross(cam.forward,cam.up))
        up=scenes._normalize(scenes._cross(right,cam.forward))
        a=(2*(x-l+.5)/w-1)*cam.vertical_tangent*cam.aspect
        b=(1-2*(y-tp+.5)/h)*cam.vertical_tangent
        ray=scenes._normalize(tuple(p+a*q+b*r for p,q,r in zip(cam.forward,right,up,strict=True)))
        projection=scenes._dot(ray,cam.forward); near=cam.near/projection
        origin=tuple(p+q*near for p,q in zip(cam.position,ray,strict=True))
        hit=v.renderer.trace(origin,ray,max_distance=min(cam.far/projection,v.renderer.max_distance)-near)
        assert (hit is None and math.isinf(z)) or (hit is not None and abs((hit.distance+near)*projection-z)<1e-10)
        return hit.object_id if hit else None,rgb,z
    samples=[]
    for t,x,y in [(0,960,600),(117516,1280,600)]:
        owner,rgb,z=primary(base,t,x,y); prev,_,old=primary(nohouse,t,x,y)
        print('probe',t,x,y,owner,z,prev,old,file=sys.stderr)
        assert owner and owner.startswith('house_') and (prev is None or old-z>.001)
        samples.append(dict(tick=t,pixel=[x,y],owner=owner,depth=z,rgb=rgb,negative_owner=prev,
                            negative_depth=old if math.isfinite(old) else None))
    row=primary(base,235031,960,700)
    assert row[0]=='road_1_1' and row==primary(nohouse,235031,960,700)
    samples.append(dict(tick=235031,pixel=[960,700],owner=row[0],depth=row[2],rgb=row[1],negative_owner=row[0],negative_depth=row[2]))
    early=scenes.camera_state(base.scene,235031); wrong=scenes.camera_state(base.scene,470062)
    assert math.dist(early.forward,wrong.forward)>.05
    assert primary(base,0,960,22)==(None,[0,0,0],math.inf)
    fp=lambda q:struct.unpack('<f',struct.pack('<f',q))[0]
    A,B=8226134,8461166
    D=B-A; largest=max((abs(fp(((A+i)*147//160*65536//13496-(560<<16))/(32<<16))-fp(i/(D*2))),i) for i in range(D))
    assert largest[0]<4e-6
    role={}
    for width,height in [(1920,1080),(2560,1440),(3840,2160)]:
        _,_,duration,src=comp._linked_graph(lambda *unused:text.encode(),graph.name,1920,1080)
        assert duration==D*2 and src=={'graph':sha256(text.encode()).hexdigest()}
        clip=comp.Clip('shot','Source Event83 selected first-half carrier',graph.name,0,D,0,text,src)
        _,scratch,generated,frame=whole.scene_program(clip,0,16,1,render_extent=(width,height),portable_scene=True)
        assert tuple(s.entry_point for s in generated)==('CSMain','FilmPrepare','FilmRefit')
        role[str(width)]=dict(scratch=scratch,frame_operations=len(frame),roles={s.entry_point:s.hlsl_sha256 for s in generated})
    return dict(graph=sha256(text.encode()).hexdigest(),source_window=[A,B],selected_local=[0,D],carrier_duration=D*2,
                phase_error=largest[0],phase_error_tick=largest[1],cpu_samples=samples,linked_source_profiles=role)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    for arg in ('repo','inputs','graph'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(run(a.repo,a.inputs,a.graph),indent=2))
