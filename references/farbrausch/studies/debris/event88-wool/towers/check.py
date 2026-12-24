"""Actual Event88 source towers: exact weighted rigid world poses and FHD witnesses."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import math,json,sys,tempfile,copy,itertools,struct
import towers

def run(repo,inputs,path,prior):
    sys.path.insert(0,str(repo/'tools'))
    import nw03_compiler as c,nw13_film as f,nw13_scene as s,nw20_composition as comp,nw20_whole_film as whole,nw08_editor as studio
    raw=path.read_text();assert towers.make(repo,inputs,prior)==raw
    oldraw=prior.read_text();assert sha256(oldraw.encode()).hexdigest()==towers.BASE
    def load(text):
        doc,diag=c.parse_graph_text(text,source_name=path.name);assert not diag
        root,=c._reachable_shader_roots(doc);return f.FrameOracle(doc,root)
    base,old=load(raw),load(oldraw);assert len(base.scene.objects)==47
    sc,pr=towers.read(raw,'scene'),towers.read(raw,'production');oldsc,oldpr=towers.read(oldraw,'scene'),towers.read(oldraw,'production')
    assert sc['objects'][:17]==oldsc['objects'] and sc['lights']==oldsc['lights'] and sc['cameras']==oldsc['cameras'] and sc['materials'][:-1]==oldsc['materials']
    assert all(pr[k]==oldpr[k] for k in oldpr if k!='point_shadow_casters') and pr['point_shadow_casters']['lights']==oldpr['point_shadow_casters']['lights'] and pr['point_shadow_casters']['exclude'][:17]==oldpr['point_shadow_casters']['exclude']
    w,F=towers.authority(repo,inputs);frow=lambda k:tuple(map(F,w[k]))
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
    C,D,A=towers.C,towers.D,towers.A;fp=lambda q:struct.unpack('<f',struct.pack('<f',q))[0]
    def qtrue(t):
        orig=(A+t)*147//160*65536//13496-(620<<16)
        return fp(fp(orig/(20<<16))*0.675000011920929)
    def world(p,q):
        p=source_srt(p,(1,1,1),(0,-.05000000074505806,0),(0,-64,72))
        p=source_srt(p,(1,1,1),(0,0,fp(q*.5)),(0,0,0))
        t0=.492177277803421;v0=2.289421558380127
        if q<t0:ta,tb,ya,yb,ma,mb=0,t0,0,v0,v0,64*t0
        else:ta,tb,ya,yb,ma,mb=t0,1,v0,64,64*(1-t0),64-v0
        u=(q-ta)/(tb-ta);h00=2*u**3-3*u*u+1;h10=u**3-2*u*u+u;h01=-2*u**3+3*u*u;h11=u**3-u*u
        oy=h00*ya+h10*ma+h01*yb+h11*mb
        p=(p[0],p[1]+oy,p[2]+fp(-96*q))
        return -p[0]/32,p[1]/32,p[2]/32
    maximum=0.
    for t in (0,D//4,D//2,D*3//4,D-1):
        for obj in sc['objects'][17:]:
            _,parent,n,i=obj['id'].split('_');parent,n,i=map(int,(parent,n,i));expected=[]
            for a,b,c0 in itertools.product((-1,1),(0,1),(-1,1)):
                p=(a*8,(b+i)*6.5,c0*1.75);p=mesh(p,13633)
                for _ in range(n):p=sc_op(p,2308 if parent==2348 else 2326)
                p=sc_op(sc_op(p,parent),2379);expected.append(world(p,qtrue(t)))
            mat=s.world_matrix(base.scene,obj['id'],t);gain=.9900000095367432**n
            h=[16*1.25*gain/64,6.5*1.25*gain/64,3.5*1.25*gain/64]
            actual=[s.transform_point(mat,tuple(v*q for v,q in zip(h,sign))) for sign in itertools.product((-1,1),repeat=3)]
            maximum=max(maximum,max(min(math.dist(p,q) for q in actual) for p in expected))
    assert maximum<.003
    caster=[]
    for t in (0,D//2,D-1):
        base.sample(t,(960,540,961,541))
        for obj in sc['objects'][17:]:
            name=obj['id'];n=int(name.split('_')[2]);mat=s.world_matrix(base.scene,name,t)
            pos=tuple(mat[k][3] for k in range(3));normal=tuple(mat[k][0] for k in range(3));hx=16*1.25*.9900000095367432**n/64
            start=tuple(q+d*(hx+.125) for q,d in zip(pos,normal));ray=tuple(-d for d in normal)
            visible=base.renderer.trace(start,ray,max_distance=.25)
            shadow=base.renderer.trace(start,ray,max_distance=.25,point_occlusion=True)
            assert visible and visible.object_id==name and shadow is None
            caster.append(dict(tick=t,owner=name,primary_hit=True,point_occlusion_miss=True))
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
    for t,x,y,k in [(0,1155,65,'tower88_2348_2_3'),(0,805,515,'tower88_2374_1_5'),(D//4,1055,65,'tower88_2348_2_1'),(D//4,1005,465,'tower88_2374_1_5'),(D//2,955,65,'tower88_2348_2_2'),(D//2,1355,565,'tower88_2374_1_5'),(D*3//4,55,65,'tower88_2348_2_5'),(D*3//4,1555,415,'tower88_2374_1_5'),(D-1,1855,65,'tower88_2374_1_5')]:
        owner,rgb,z=primary(base,t,x,y);oldowner,_,dep=primary(old,t,x,y)
        assert owner==k and oldowner!=owner and (math.isinf(dep) or dep-z>.01)
        samples.append(dict(tick=t,pixel=[x,y],owner=owner,depth=z,rgb=rgb,prior_owner=oldowner,prior_depth=dep if math.isfinite(dep) else None))
    unchanged=[];occluded=[]
    previous=json.loads((repo/towers.ROOT/'event88-wool/bridge/receipt.json').read_text())
    for row in previous['bridge_cpu_samples']+previous['unchanged_road_cpu']:
        t=row['tick'];x,y=row['pixel'];a=primary(base,t,x,y);b=primary(old,t,x,y)
        if a==b:unchanged.append(dict(tick=t,pixel=[x,y],owner=a[0],depth=a[2],rgb=a[1]))
        else:
            assert a[0].startswith('tower88') and a[2]<b[2]
            occluded.append(dict(tick=t,pixel=[x,y],new_owner=a[0],new_depth=a[2],previous_owner=b[0],previous_depth=b[2]))
    edited=copy.deepcopy(sc);next(o for o in edited['objects'] if o['id']=='tower88_2374_1_5')['transform']['position'][1]+=.125
    session=studio.GraphEditorSession.open(path);original=session.semantic_digest
    result=session.set_parameter('film','scene',[json.dumps(edited)]);assert result.valid and session.semantic_digest!=original
    with tempfile.TemporaryDirectory() as td:
        digest=session.semantic_digest;saved=session.save(Path(td)/'wool88-towers-edit.nwgraph')
        session.undo();assert session.semantic_digest==original
        reopened=studio.GraphEditorSession.open(saved);assert reopened.semantic_digest==digest and towers.read(reopened.source_text,'scene')==edited
    role={}
    for width,height in [(1920,1080),(2560,1440),(3840,2160)]:
        _,_,dur,src=comp._linked_graph(lambda *unused:raw.encode(),path.name,1920,1080);assert dur==C
        clip=comp.Clip('event88towers','Event88 genuine source towers plus road and bridge',path.name,0,D,0,raw,src)
        _,scratch,generated,frame=whole.scene_program(clip,0,16,1,render_extent=(width,height),portable_scene=True)
        select=[o for o in frame if o.opcode=='frame.select_cue'];assert len(select)==1 and [v.value for v in select[0].operands]==[0,D,0]
        assert '#define NW_FINITE_PATCHES_V1 1' in next(x for x in generated if x.entry_point=='CSMain').hlsl
        role[str(width)]=dict(scratch=scratch,frame_operations=len(frame),roles={s.entry_point:s.hlsl_sha256 for s in generated})
    return dict(graph=sha256(raw.encode()).hexdigest(),previous_graph=sha256(oldraw.encode()).hexdigest(),source_window=[A,towers.Z],selected_local=[0,D],world_tower_corner_error=maximum,prior_authored_camera_lights_17_objects_unchanged=True,studio_edit_undo_save_reopen=True,receiver_only_controls=caster,new_viewport_cpu=samples,prior_cpu_unchanged=unchanged,prior_cpu_source_occluded=occluded,linked_source_profiles=role)
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','graph','prior'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();print(json.dumps(run(a.repo,a.inputs,a.graph,a.prior),indent=2))
