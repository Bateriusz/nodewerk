"""Actual stock finite-patch motion and one-sided support, no shared changes."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import math,json,sys,tempfile,copy,struct
import source

def run(repo,inputs,path):
    sys.path.insert(0,str(repo/'tools'))
    import nw03_compiler as c,nw13_film as f,nw13_scene as s,nw20_composition as comp,nw20_whole_film as whole,nw08_editor as studio
    raw=path.read_text();assert source.make(repo,inputs)==raw
    def load(text):
        doc,diag=c.parse_graph_text(text,source_name=path.name);assert not diag
        root,=c._reachable_shader_roots(doc);return f.FrameOracle(doc,root)
    base=load(raw);assert len(base.scene.objects)==4 and base.scene.duration_ticks==source.C
    A,Z,C,D=source.A,source.Z,source.C,source.D
    fp=lambda q:struct.unpack('<f',struct.pack('<f',q))[0]
    def qtrue(t):
        orig=(A+t)*147//160*65536//13496-(620<<16)
        return fp(fp(orig/(20<<16))*0.675000011920929)
    def truepoint(point,q):
        # Independent three source owner matrices, explicit scalar Hermite
        # basis derived from the exact authored interpolation words.
        a=math.tau*(-.05000000074505806);b=math.tau*fp(q*.5)
        x,y,z=point;gx=x*math.cos(a)+z*math.sin(a);gy=y-64;gz=-x*math.sin(a)+z*math.cos(a)+72
        t0=.492177277803421;v0=2.289421558380127
        if q<t0:ta,tb,ya,yb,ma,mb=0,t0,0,v0,v0,64*t0
        else:ta,tb,ya,yb,ma,mb=t0,1,v0,64,64*(1-t0),64-v0
        u=(q-ta)/(tb-ta)
        h00=2*u**3-3*u*u+1;h10=u**3-2*u*u+u;h01=-2*u**3+3*u*u;h11=u**3-u*u
        oy=h00*ya+h10*ma+h01*yb+h11*mb
        return (-(gx*math.cos(b)-gy*math.sin(b))/32,(gx*math.sin(b)+gy*math.cos(b)+oy)/32,(gz+fp(-96*q))/32)
    (_,w),F=source.authority(repo,inputs)
    points={f'road_{i}_{j}':(x,0,z) for i,z in enumerate((-512,512)) for j,x in enumerate((-512,512))}
    phase_error=0.;pos_error=[0.]*6;rot_error=0.
    tracks=[base.scene.objects[k].tracks['transform.position'] for k in points]+[base.scene.lights[f'point_{k}'].position_track for k in (1835,1838)]
    rawpoints=[*points.values(),*(tuple(map(F,w[k][3:6])) for k in (1835,1838))]
    rot=base.scene.objects['road_0_0'].tracks['transform.rotation']
    for t in range(D):
        q=qtrue(t);phase_error=max(phase_error,abs(fp(t/C)-q))
        rot_error=max(rot_error,abs(rot.value_at(t)[2]+360*fp(q*.5)))
        for i,(p,tr) in enumerate(zip(rawpoints,tracks,strict=True)):
            pos_error[i]=max(pos_error[i],math.dist(tr.value_at(t),truepoint(p,q)))
    assert phase_error<7e-6 and rot_error<.002 and max(pos_error)<.003
    corners=[(-16,0,16),(16,0,16),(16,0,-16),(-16,0,-16)]
    maxcorner=0.;side=[]
    for t in (0,D//2,D-1):
        base.sample(t,(960,540,961,541))
        for name,(x,_,z) in points.items():
            mat=s.world_matrix(base.scene,name,t)
            pos=tuple(mat[k][3] for k in range(3));n=tuple(mat[k][1] for k in range(3))
            for u,_,v in corners:
                true=truepoint((x-32*u,0,z+32*v),qtrue(t));got=s.transform_point(mat,(u,0,v))
                maxcorner=max(maxcorner,math.dist(got,true))
            front=base.renderer.trace(tuple(p+.5*d for p,d in zip(pos,n)),tuple(-d for d in n),max_distance=1)
            back=base.renderer.trace(tuple(p-.5*d for p,d in zip(pos,n)),n,max_distance=1)
            assert front and front.object_id==name and abs(front.distance-.5)<1e-4 and back is None
            beyond=s.transform_point(mat,(17,0,17))
            out=base.renderer.trace(tuple(p+.5*d for p,d in zip(beyond,n)),tuple(-d for d in n),max_distance=1)
            # A reflected-side offset may enter a neighboring actual tile;
            # it must never hit this selected face outside its own support.
            assert out is None or out.object_id!=name
            side.append(dict(tick=t,owner=name,front_distance=front.distance,back_miss=True,outside_owner=out.object_id if out else None))
    assert maxcorner<.003
    def primary(v,t,x,y):
        cam=s.camera_state(v.scene,t); l,tp,w,h=v.scene.film_camera_optics.rectangle(1920,1080)
        sample=v.sample(t,(x,y,x+1,y+1));rgb,z=sample[0][:3],sample[1][0]
        right=s._normalize(s._cross(cam.forward,cam.up));up=s._normalize(s._cross(right,cam.forward))
        a=(2*(x-l+.5)/w-1)*cam.vertical_tangent*cam.aspect;b=(1-2*(y-tp+.5)/h)*cam.vertical_tangent
        ray=s._normalize(tuple(p+a*q+b*r for p,q,r in zip(cam.forward,right,up,strict=True)))
        projection=s._dot(ray,cam.forward);near=cam.near/projection
        origin=tuple(p+q*near for p,q in zip(cam.position,ray,strict=True))
        hit=v.renderer.trace(origin,ray,max_distance=min(cam.far/projection,v.renderer.max_distance)-near)
        assert (hit is None and math.isinf(z)) or (hit is not None and abs((hit.distance+near)*projection-z)<1e-10)
        return hit.object_id if hit else None,rgb,z
    p='  param scene '; sc=json.loads(json.loads(next(v[len(p):] for v in raw.splitlines() if v.startswith(p))))
    edited=copy.deepcopy(sc);owner=next(o for o in edited['objects'] if o['id']=='road_0_0')
    owner['tracks'][0]['keys'][-1]['value'][1]+=.125
    session=studio.GraphEditorSession.open(path);original=session.semantic_digest
    result=session.set_parameter('film','scene',[json.dumps(edited)]);assert result.valid and session.semantic_digest!=original
    with tempfile.TemporaryDirectory() as td:
        digest=session.semantic_digest;saved=session.save(Path(td)/'wool88-edit.nwgraph')
        session.undo();assert session.semantic_digest==original
        reopened=studio.GraphEditorSession.open(saved);assert reopened.semantic_digest==digest and json.loads(json.loads(next(v[len(p):] for v in reopened.source_text.splitlines() if v.startswith(p))))==edited
    for o in sc['objects']:o.pop('tracks')
    for o in sc['lights']:o.pop('position_track')
    altered=json.dumps(json.dumps(sc,sort_keys=True,separators=(',',':'),allow_nan=False))
    wrong=load('\n'.join(p+altered if v.startswith(p) else v for v in raw.split('\n')))
    samples=[]
    for t,x,y in [(0,810,870),(D//2,1910,620),(D//2,1760,920),(D-1,1060,70),(D-1,1860,70)]:
        k,rgb,z=primary(base,t,x,y);old,_,dep=primary(wrong,t,x,y)
        assert k is not None
        if t:assert old!=k or abs(dep-z)>.01
        samples.append(dict(tick=t,pixel=[x,y],owner=k,depth=z,rgb=rgb,frozen_owner=old,frozen_depth=dep if math.isfinite(dep) else None))
    role={}
    for width,height in [(1920,1080),(2560,1440),(3840,2160)]:
        _,_,dur,src=comp._linked_graph(lambda *unused:raw.encode(),path.name,1920,1080);assert dur==C
        clip=comp.Clip('event88','Event88 selected original crop',path.name,0,D,0,raw,src)
        _,scratch,generated,frame=whole.scene_program(clip,0,16,1,render_extent=(width,height),portable_scene=True)
        select=[o for o in frame if o.opcode=='frame.select_cue'];assert len(select)==1 and [v.value for v in select[0].operands]==[0,D,0]
        assert '#define NW_FINITE_PATCHES_V1 1' in next(x for x in generated if x.entry_point=='CSMain').hlsl
        role[str(width)]=dict(scratch=scratch,frame_operations=len(frame),roles={s.entry_point:s.hlsl_sha256 for s in generated})
    return dict(graph=sha256(raw.encode()).hexdigest(),source_window=[A,Z],selected_local=[0,D],carrier=C,phase_error=phase_error,rotation_error_degrees=rot_error,position_error=pos_error,corner_error=maxcorner,studio_edit_undo_save_reopen=True,front_back=side,cpu_samples=samples,linked_source_profiles=role)
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','graph'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();print(json.dumps(run(a.repo,a.inputs,a.graph),indent=2))
