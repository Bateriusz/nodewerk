"""Actual Event87 animated road and separate static bridge witnesses."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import math,json,sys,tempfile,copy,itertools,struct
import scene

def run(repo,inputs,path,prior):
    sys.path.insert(0,str(repo/'tools'))
    import nw03_compiler as c,nw13_film as f,nw13_scene as s,nw20_composition as comp,nw20_whole_film as whole,nw08_editor as studio
    raw=path.read_text();assert scene.make(repo,inputs,prior)==raw
    oldraw=prior.read_text();assert sha256(oldraw.encode()).hexdigest()==scene.BASE
    def load(text):
        doc,diag=c.parse_graph_text(text,source_name=path.name);assert not diag
        root,=c._reachable_shader_roots(doc);return f.FrameOracle(doc,root)
    base,old=load(raw),load(oldraw);assert len(base.scene.objects)==67
    sc,pr=scene.read(raw,'scene'),scene.read(raw,'production');oldsc,oldpr=scene.read(oldraw,'scene'),scene.read(oldraw,'production')
    assert sc['objects'][:24]==oldsc['objects'] and sc['lights']==oldsc['lights'] and sc['cameras']==oldsc['cameras'] and sc['materials'][:-2]==oldsc['materials']
    assert all(pr[k]==oldpr[k] for k in oldpr if k!='point_shadow_casters') and pr['point_shadow_casters']['lights']==oldpr['point_shadow_casters']['lights']
    w,F=scene.authority(repo,inputs);frow=lambda k:tuple(map(F,w[k]))
    def source_srt(p,scale,turn,move):
        x,y,z=(p[i]*scale[i] for i in range(3));rx,ry,rz=(q*math.tau for q in turn)
        y,z=y*math.cos(rx)-z*math.sin(rx),y*math.sin(rx)+z*math.cos(rx)
        x,z=x*math.cos(ry)+z*math.sin(ry),-x*math.sin(ry)+z*math.cos(ry)
        x,y=x*math.cos(rz)-y*math.sin(rz),x*math.sin(rz)+y*math.cos(rz)
        return tuple(v+k for v,k in zip((x,y,z),move))
    def mesh(p,k):
        d=frow(k);return source_srt(p,d[1:4],d[4:7],d[7:10])
    def sc_op(p,k):
        d=frow(k);return source_srt(p,d[:3],d[3:6],d[6:9])
    maximum=0.
    for obj in sc['objects'][28:]:
        _,rep,k,i,n=obj['id'].split('_');rep,k,i,n=map(int,(rep,k,i,n));d=frow(k);sx,sy,sz=d[4:7];expected=[]
        for a,b,c0 in itertools.product((-1,1),(0,1),(-1,1)):
            p=(d[10]+a*sx/2,d[11]+b*sy,d[12]+c0*sz/2)
            if k in (32804,32805):p=mesh(p,32877 if k==32804 else 32876)
            if k==32923:p=mesh(p,32957)
            if i:p=source_srt(p,(1,1,1),(0,.5,0),(0,0,0))
            if k==32923:p=(p[0],p[1],p[2]+8*n);p=mesh(p,32902)
            p=mesh(p,33100);p=(p[0],p[1],p[2]-32*rep);p=sc_op(p,1910)
            expected.append((-p[0]/32,p[1]/32,p[2]/32))
        mat=s.world_matrix(base.scene,obj['id'],scene.L)
        h=[v*1.125/64 for v in (sx,sy*(1.125 if k==32923 else 1),sz)]
        actual=[s.transform_point(mat,tuple(v*q for v,q in zip(h,sign))) for sign in itertools.product((-1,1),repeat=3)]
        maximum=max(maximum,max(min(math.dist(p,q) for q in actual) for p in expected))
    assert maximum<1e-8
    C,L,D=scene.C,scene.L,scene.D;A=8813715;fp=lambda q:struct.unpack('<f',struct.pack('<f',q))[0]
    def qtrue(t):
        orig=(A+t-L)*147//160*65536//13496-(600<<16)
        phase=fp(orig/(20<<16))
        return fp(fp(.10000000149011612)+fp(fp(1-.10000000149011612)*phase))
    def truepoint(point,q):
        p=sc_op(point,1895)
        p=source_srt(p,(1,1,1),(0,fp(q*.19999998807907104),0),(0,fp(q*120),0))
        return -p[0]/32,p[1]/32,p[2]/32
    road_max=0.;sides=[]
    for t in (L,L+D//4,L+D//2,L+D*3//4,C-1):
        base.sample(t,(960,540,961,541));old.sample(t,(960,540,961,541));q=qtrue(t)
        for i,z in enumerate((-512,512)):
            for j,x in enumerate((-512,512)):
                name=f'wool_road_{i}_{j}';mat=s.world_matrix(base.scene,name,t)
                p=tuple(mat[k][3] for k in range(3));n=tuple(mat[k][1] for k in range(3))
                for u,v in itertools.product((-16,16),repeat=2):
                    got=s.transform_point(mat,(u,0,v));ptrue=truepoint((x-32*u,0,z+32*v),q)
                    road_max=max(road_max,math.dist(got,ptrue))
                front=base.renderer.trace(tuple(x+.5*d for x,d in zip(p,n)),tuple(-d for d in n),max_distance=1)
                back=base.renderer.trace(tuple(x-.5*d for x,d in zip(p,n)),n,max_distance=1)
                caster=base.renderer.trace(tuple(x+.5*d for x,d in zip(p,n)),tuple(-d for d in n),max_distance=1,point_occlusion=True)
                pre=old.renderer.trace(tuple(x+.5*d for x,d in zip(p,n)),tuple(-d for d in n),max_distance=1)
                assert front and front.object_id==name and abs(front.distance-.5)<1e-4 and back is None and caster is None and pre is None
                sides.append(dict(tick=t,owner=name,depth=front.distance,back_miss=True,noncaster=True,previous_miss=True))
    assert road_max<.003
    phase_error=max(abs(fp(t/C)-qtrue(t)) for t in range(L,C));assert phase_error<7e-6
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
    samples=[]
    for t,x,y,k in [(L,705,715,'bridge87_0_32804_1_0'),(L,755,715,'bridge87_0_32805_1_0'),(L,805,815,'bridge87_0_32823_0_0'),(L+D//4,455,715,'bridge87_0_32804_1_0'),(L+D//2,455,915,'bridge87_0_32804_1_0'),(L+D*3//4,5,915,'bridge87_0_32804_1_0'),
            (L,5,65,'wool_road_1_0'),(L+D//4,905,65,'wool_road_1_1'),(L+D//2,5,65,'wool_road_1_0'),(L+D*3//4,5,65,'wool_road_1_0'),(C-1,5,65,'wool_road_1_0')]:
        owner,rgb,z=primary(base,t,x,y);oldowner,_,dep=primary(old,t,x,y)
        assert owner==k and oldowner!=owner and (math.isinf(dep) or dep-z>.01)
        samples.append(dict(tick=t,pixel=[x,y],owner=owner,depth=z,rgb=rgb,prior_owner=oldowner,prior_depth=dep if math.isfinite(dep) else None))
    unchanged=[];occluded=[]
    for row in json.loads((repo/scene.ROOT/'event87-wool/receipt.json').read_text())['cpu_samples']:
        t=row['tick'];x,y=row['pixel'];a=primary(base,t,x,y);b=primary(old,t,x,y)
        if a==b:unchanged.append(dict(tick=t,pixel=[x,y],owner=a[0],depth=a[2],rgb=a[1]))
        else:
            assert a[0].startswith(('wool_road','bridge87')) and a[2]<b[2]
            occluded.append(dict(tick=t,pixel=[x,y],new_owner=a[0],new_depth=a[2],previous_owner=b[0],previous_depth=b[2]))
    edited=copy.deepcopy(sc);next(o for o in edited['objects'] if o['id']=='bridge87_0_32823_0_0')['transform']['position'][1]+=.125
    session=studio.GraphEditorSession.open(path);original=session.semantic_digest
    result=session.set_parameter('film','scene',[json.dumps(edited)]);assert result.valid and session.semantic_digest!=original
    with tempfile.TemporaryDirectory() as td:
        digest=session.semantic_digest;saved=session.save(Path(td)/'wool87-road-bridge-edit.nwgraph')
        session.undo();assert session.semantic_digest==original
        reopened=studio.GraphEditorSession.open(saved);assert reopened.semantic_digest==digest and scene.read(reopened.source_text,'scene')==edited
    role={}
    for width,height in [(1920,1080),(2560,1440),(3840,2160)]:
        _,_,dur,src=comp._linked_graph(lambda *unused:raw.encode(),path.name,1920,1080);assert dur==C
        clip=comp.Clip('event87more','Event87 genuine road and tilted bridge',path.name,0,D,L,raw,src)
        _,scratch,generated,frame=whole.scene_program(clip,0,16,1,render_extent=(width,height),portable_scene=True)
        select=[o for o in frame if o.opcode=='frame.select_cue'];assert len(select)==1 and [v.value for v in select[0].operands]==[0,D,L]
        assert '#define NW_FINITE_PATCHES_V1 1' in next(x for x in generated if x.entry_point=='CSMain').hlsl
        role[str(width)]=dict(scratch=scratch,frame_operations=len(frame),roles={s.entry_point:s.hlsl_sha256 for s in generated})
    return dict(graph=sha256(raw.encode()).hexdigest(),previous_graph=sha256(oldraw.encode()).hexdigest(),source_window=[A,9107505],selected_local=[L,C],source_phase_error=phase_error,world_bridge_corner_error=maximum,road_corner_error=road_max,prior_authored_camera_lights_24_objects_unchanged=True,studio_edit_undo_save_reopen=True,road_direct_side_caster=sides,new_viewport_cpu=samples,prior_cpu_unchanged=unchanged,prior_cpu_source_occluded=occluded,linked_source_profiles=role)
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','graph','prior'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();print(json.dumps(run(a.repo,a.inputs,a.graph,a.prior),indent=2))
