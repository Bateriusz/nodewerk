"""Actual source tower cohorts and hidden road, preserved existing leaf."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import math,json,sys,tempfile,copy,itertools,struct
import road,extra_towers

def run(repo,inputs,path,prior):
    sys.path.insert(0,str(repo/'tools'))
    import nw03_compiler as c,nw13_film as f,nw13_scene as s,nw20_composition as comp,nw20_whole_film as whole,nw08_editor as studio
    raw=path.read_text();assert extra_towers.make(repo,inputs,prior)==raw
    oldraw=prior.read_text();assert sha256(oldraw.encode()).hexdigest()==road.BASE
    def load(text):
        doc,diag=c.parse_graph_text(text,source_name=path.name);assert not diag
        root,=c._reachable_shader_roots(doc);return f.FrameOracle(doc,root)
    base,old=load(raw),load(oldraw);assert len(base.scene.objects)==160 and base.scene.duration_ticks==road.D
    sc,pr=road.read(raw,'scene'),road.read(raw,'production');oldsc,oldpr=road.read(oldraw,'scene'),road.read(oldraw,'production')
    assert sc['objects'][:60]==oldsc['objects'] and sc['lights']==oldsc['lights'] and sc['cameras']==oldsc['cameras'] and sc['materials'][:-1]==oldsc['materials']
    assert all(pr[k]==oldpr[k] for k in oldpr if k!='point_shadow_casters') and pr['point_shadow_casters']['lights']==oldpr['point_shadow_casters']['lights'] and pr['point_shadow_casters']['exclude'][:36]==oldpr['point_shadow_casters']['exclude']
    w,F=extra_towers.authority(repo,inputs);frow=lambda k:tuple(map(F,w[k]))
    def source_srt(p,scale,turn,move):
        x,y,z=(p[i]*scale[i] for i in range(3));rx,ry,rz=(q*math.tau for q in turn)
        y,z=y*math.cos(rx)-z*math.sin(rx),y*math.sin(rx)+z*math.cos(rx)
        x,z=x*math.cos(ry)+z*math.sin(ry),-x*math.sin(ry)+z*math.cos(ry)
        x,y=x*math.cos(rz)-y*math.sin(rz),x*math.sin(rz)+y*math.cos(rz)
        return tuple(v+k for v,k in zip((x,y,z),move))
    def mesh(p,k):
        d=frow(k);return source_srt(p,d[1:4],d[4:7],d[7:10])
    def scene(p,k):
        d=frow(k);return source_srt(p,d[:3],d[3:6],d[6:9])
    maximum=0.;road_max=0.;sides=[]
    for t in (0,road.D//4,road.D//2,road.D*3//4,road.D-1):
        base.sample(t,(960,540,961,541));old.sample(t,(960,540,961,541));q=t/road.D
        for obj in sc['objects'][64:]:
            _,_,parent,n,j,i=obj['id'].split('_');parent,n,j,i=map(int,(parent,n,j,i))
            expected=[]
            for a,b,c0 in itertools.product((-1,1),(0,1),(-1,1)):
                p=(a*8,(b+i)*6.5,c0*1.75)
                p=mesh(mesh(p,13633),2071)
                for _ in range(j):p=scene(p,2073)
                for _ in range(n):p=scene(p,2074)
                p=scene(scene(scene(p,2077),parent),2234);p=(p[0]+48-128*q,p[1],p[2])
                expected.append((-p[0]/32,p[1]/32,p[2]/32))
            mat=s.world_matrix(base.scene,obj['id'],t);gain=1.125**n
            h=[16*1.25*1.5*gain/64,6.5*1.25*1.5*gain/64,3.5*1.25*1.5/64]
            actual=[s.transform_point(mat,tuple(v*q for v,q in zip(h,sign))) for sign in itertools.product((-1,1),repeat=3)]
            maximum=max(maximum,max(min(math.dist(p,q) for q in actual) for p in expected))
        for i,z in enumerate((-512,512)):
            for j,x in enumerate((-512,512)):
                name=f'wooler_road_{i}_{j}';mat=s.world_matrix(base.scene,name,t)
                p=tuple(mat[k][3] for k in range(3))
                road_max=max(road_max,math.dist(p,(-(x+48-128*q)/32,0,z/32)))
                front=base.renderer.trace((p[0],p[1]+.5,p[2]),(0,-1,0),max_distance=1)
                back=base.renderer.trace((p[0],p[1]-.5,p[2]),(0,1,0),max_distance=1)
                caster=base.renderer.trace((p[0],p[1]+.5,p[2]),(0,-1,0),max_distance=1,point_occlusion=True)
                pre=old.renderer.trace((p[0],p[1]+.5,p[2]),(0,-1,0),max_distance=1)
                assert front and front.object_id==name and abs(front.distance-.5)<1e-4 and back is None and caster is None and pre is None
                sides.append(dict(tick=t,owner=name,depth=front.distance,back_miss=True,noncaster=True,previous_miss=True))
    assert maximum<1e-8 and road_max<1e-8
    # Compare true integer source phase independently; bound chart shift error.
    fp=lambda q:struct.unpack('<f',struct.pack('<f',q))[0]
    A=8461166;phase_error=max(abs(fp(t/road.D)-fp(((A+t)*147//160*65536//13496-(576<<16))/(24<<16))) for t in range(road.D))
    assert phase_error<7e-6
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
    # Sample actual source viewport at five witnesses. This is a grid
    # census, not a proof of absent road pixels over every frame.
    grid=[]
    for t in (0,road.D//4,road.D//2,road.D*3//4,road.D-1):
        base.sample(t,(960,540,961,541))
        cam=s.camera_state(base.scene,t); l,tp,w,h=base.scene.film_camera_optics.rectangle(1920,1080)
        right=s._normalize(s._cross(cam.forward,cam.up));up=s._normalize(s._cross(right,cam.forward))
        count=road_hits=0
        for y in range(tp+5,tp+h,50):
            for x in range(l+5,l+w,50):
                a=(2*(x-l+.5)/w-1)*cam.vertical_tangent*cam.aspect;b=(1-2*(y-tp+.5)/h)*cam.vertical_tangent
                ray=s._normalize(tuple(p+a*q+b*r for p,q,r in zip(cam.forward,right,up,strict=True)))
                projection=s._dot(ray,cam.forward);near=cam.near/projection
                origin=tuple(p+q*near for p,q in zip(cam.position,ray,strict=True))
                hit=base.renderer.trace(origin,ray,max_distance=min(cam.far/projection,base.renderer.max_distance)-near)
                count+=1;road_hits+=bool(hit and hit.object_id.startswith('wooler_road'))
        assert road_hits==0
        grid.append(dict(tick=t,rays=count,road_hits=road_hits))
    samples=[];D=road.D
    for t,x,y,k in [(D//4,5,565,'tower_alt_2222_0_0_5'),(D//4,205,715,'tower_alt_2222_1_0_5'),(D//4,1705,715,'tower_alt_2223_0_0_5'),(D//2,1755,815,'tower_alt_2223_0_1_5'),(D//2,5,915,'tower_alt_2222_0_0_5'),(D*3//4,1655,565,'tower_alt_2223_0_2_5'),(D-1,1605,65,'tower_alt_2223_0_3_5'),(D-1,1905,815,'tower_alt_2223_1_1_4')]:
        owner,rgb,z=primary(base,t,x,y);oldowner,_,dep=primary(old,t,x,y)
        assert owner==k and oldowner!=owner and (math.isinf(dep) or dep-z>.01)
        samples.append(dict(tick=t,pixel=[x,y],owner=owner,depth=z,rgb=rgb,prior_owner=oldowner,prior_depth=dep if math.isfinite(dep) else None))
    unchanged=[]
    for row in json.loads((repo/road.ROOT/'event115-wooler/tower-receipt.json').read_text())['camera_positive_vs_old']:
        t=row['tick'];x,y=row['pixel'];a=primary(base,t,x,y);b=primary(old,t,x,y)
        if a==b:unchanged.append(dict(tick=t,pixel=[x,y],owner=a[0],depth=a[2],rgb=a[1]))
    assert len(unchanged)>=2
    edited=copy.deepcopy(sc);next(o for o in edited['objects'] if o['id']=='tower_alt_2223_0_0_5')['transform']['position'][1]+=.125
    session=studio.GraphEditorSession.open(path);original=session.semantic_digest
    result=session.set_parameter('film','scene',[json.dumps(edited)]);assert result.valid and session.semantic_digest!=original
    with tempfile.TemporaryDirectory() as td:
        digest=session.semantic_digest;saved=session.save(Path(td)/'wooler-road-tower-edit.nwgraph')
        session.undo();assert session.semantic_digest==original
        reopened=studio.GraphEditorSession.open(saved);assert reopened.semantic_digest==digest and road.read(reopened.source_text,'scene')==edited
    role={}
    for width,height in [(1920,1080),(2560,1440),(3840,2160)]:
        _,_,dur,src=comp._linked_graph(lambda *unused:raw.encode(),path.name,1920,1080);assert dur==D
        clip=comp.Clip('event115extra','Event115 genuine additional tower cohorts and road',path.name,0,D,0,raw,src)
        _,scratch,generated,frame=whole.scene_program(clip,0,16,1,render_extent=(width,height),portable_scene=True)
        select=[o for o in frame if o.opcode=='frame.select_cue'];assert len(select)==1 and [v.value for v in select[0].operands]==[0,D,0]
        assert '#define NW_FINITE_PATCHES_V1 1' in next(x for x in generated if x.entry_point=='CSMain').hlsl
        role[str(width)]=dict(scratch=scratch,frame_operations=len(frame),roles={s.entry_point:s.hlsl_sha256 for s in generated})
    return dict(graph=sha256(raw.encode()).hexdigest(),previous_graph=sha256(oldraw.encode()).hexdigest(),source_window=[A,8813715],selected_local=[0,D],world_corner_error=maximum,road_center_error=road_max,source_phase_error=phase_error,prior_authored_camera_lights_60_objects_unchanged=True,studio_edit_undo_save_reopen=True,road_direct_side_caster=sides,viewport_sampled_hidden_road=grid,tower_cpu_samples=samples,prior_tower_witnesses_unchanged=unchanged,linked_source_profiles=role)
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','graph','prior'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();print(json.dumps(run(a.repo,a.inputs,a.graph,a.prior),indent=2))
