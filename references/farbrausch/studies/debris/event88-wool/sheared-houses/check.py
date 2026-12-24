"""Second authentic nonorthogonal Event88 source cohort, field and visibility proof."""
from pathlib import Path
from argparse import ArgumentParser
from hashlib import sha256
import math,json,sys,itertools,struct,tempfile,copy
import sheared
from sheared import houses

def run(repo,inputs,path,prior):
    sys.path.insert(0,str(repo/'tools'))
    import nw03_compiler as c,nw13_film as f,nw13_scene as s,nw20_composition as comp,nw20_whole_film as whole,nw08_editor as studio
    raw=path.read_text();oldraw=prior.read_text()
    assert sheared.make(repo,inputs,prior)==raw and sha256(oldraw.encode()).hexdigest()==sheared.BASE
    def load(text):
        doc,diag=c.parse_graph_text(text,source_name=path.name);assert not diag
        root,=c._reachable_shader_roots(doc);return f.FrameOracle(doc,root)
    base,old=load(raw),load(oldraw);o=base;assert len(base.scene.objects)==147
    sc,pr=houses.towers.read(raw,'scene'),houses.towers.read(raw,'production')
    oldsc,oldpr=houses.towers.read(oldraw,'scene'),houses.towers.read(oldraw,'production')
    assert sc['objects'][:99]==oldsc['objects'] and sc['lights']==oldsc['lights'] and sc['cameras']==oldsc['cameras'] and sc['materials']==oldsc['materials']
    assert all(pr[k]==oldpr[k] for k in oldpr if k!='point_shadow_casters') and pr['point_shadow_casters']['lights']==oldpr['point_shadow_casters']['lights'] and pr['point_shadow_casters']['exclude'][:99]==oldpr['point_shadow_casters']['exclude']
    D,C,A=houses.towers.D,houses.towers.C,houses.towers.A
    w,F=houses.authority(repo,inputs); row=lambda k:tuple(map(F,w[k]))
    def mat(p,scale,turn,move):
        x,y,z=(p[i]*scale[i] for i in range(3));rx,ry,rz=(q*math.tau for q in turn)
        y,z=y*math.cos(rx)-z*math.sin(rx),y*math.sin(rx)+z*math.cos(rx)
        x,z=x*math.cos(ry)+z*math.sin(ry),-x*math.sin(ry)+z*math.cos(ry)
        x,y=x*math.cos(rz)-y*math.sin(rz),x*math.sin(rz)+y*math.cos(rz)
        return tuple(v+k for v,k in zip((x,y,z),move))
    def mesh(p,k):
        r=row(k);return mat(p,r[1:4],r[4:7],r[7:10])
    def scene(p,k):
        r=row(k);return mat(p,r[:3],r[3:6],r[6:9])
    fp=lambda q:struct.unpack('<f',struct.pack('<f',q))[0]
    def qtrue(t):
        orig=(houses.towers.A+t)*147//160*65536//13496-(620<<16)
        return fp(fp(orig/(20<<16))*0.675000011920929)
    def world(p,q):
        p=scene(p,1861) if 1861 in w else mat(p,(1,1,1),(0,-.05000000074505806,0),(0,-64,72))
        p=mat(p,(1,1,1),(0,0,fp(q*.5)),(0,0,0))
        t0=.492177277803421;v0=2.289421558380127
        if q<t0:ta,tb,ya,yb,ma,mb=0,t0,0,v0,v0,64*t0
        else:ta,tb,ya,yb,ma,mb=t0,1,v0,64,64*(1-t0),64-v0
        u=(q-ta)/(tb-ta);oy=(2*u**3-3*u*u+1)*ya+(u**3-2*u*u+u)*ma+(-2*u**3+3*u*u)*yb+(u**3-u*u)*mb
        p=(p[0],p[1]+oy,p[2]+fp(-96*q));return -p[0]/32,p[1]/32,p[2]/32
    import nw13_geometry as g
    maxerr=0;worst=None;minsign=math.inf
    q=row(2392)[4]*math.tau
    ex=(1.125*math.cos(q),0,-math.sin(q));ez=(1.125*math.sin(q),0,math.cos(q))
    nonorthogonal=abs(sum(x*y for x,y in zip(ex,ez))/(math.hypot(*ex)*math.hypot(*ez)))
    assert .1<nonorthogonal<.2  # cannot be represented by an oriented box
    for t in (0,D//4,D//2,D*3//4,D-1):
     for obj in sc['objects'][99:]:
        _,branch,i,j,k,r=obj['id'].split('_');branch,i,j,k,r=map(int,(branch,i,j,k,r))
        assert branch==2401
        dx,dy,dz=row(k)[4:7]
        def source(p):
            if k==10289:
                p=mesh(p,10300)
                for _ in range(r):p=scene(p,10312)
            p=mesh(p,2390);p=scene(p,2392)
            for _ in range(j):p=scene(p,2393)
            for _ in range(i):p=scene(p,2395)
            p=scene(scene(p,2397),2401)
            p=scene(scene(p,2372),2379);return world(p,qtrue(t))
        matrix=s.world_matrix(o.scene,obj['id'],t);geo=o.renderer.geometry_index[obj['geometry']]
        local=lambda x:tuple(sum(matrix[k][i]*(x[k]-matrix[k][3]) for k in range(3)) for i in range(3))
        field=lambda p:g.evaluate_node(geo,local(source(p)))
        err=max(abs(field((a*dx/2,b*dy,z*dz/2))) for a,b,z in itertools.product((-1,1),(0,1),(-1,1)))
        if err>maxerr:maxerr=err;worst=(t,obj['id'])
        inside=field((.4*dx,.5*dy,0));outside=field((.6*dx,.5*dy,0))
        assert inside<0 and outside>0
        minsign=min(minsign,-inside,outside)
    assert maxerr<.0005 and minsign>.005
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
    for t,x,y,k in [(0,5,65,'sheared88_2401_0_1_10289_1'),(0,105,165,'sheared88_2401_0_0_10289_0'),(D//4,605,65,'sheared88_2401_2_1_10289_0'),(D//4,355,165,'sheared88_2401_1_1_10289_0'),(D//2,805,65,'sheared88_2401_3_1_10289_0'),(D//2,755,315,'sheared88_2401_2_1_10313_0'),(D*3//4,855,265,'sheared88_2401_3_1_10289_0'),(D*3//4,1105,515,'sheared88_2401_2_0_10313_0'),(D-1,1355,215,'sheared88_2401_2_0_10289_0'),(D-1,855,515,'sheared88_2401_2_1_10311_0')]:
        owner,rgb,z=primary(base,t,x,y);oldowner,_,dep=primary(old,t,x,y)
        assert owner==k and oldowner!=owner and (math.isinf(dep) or dep-z>.01)
        samples.append(dict(tick=t,pixel=[x,y],owner=owner,depth=z,rgb=rgb,prior_owner=oldowner,prior_depth=dep if math.isfinite(dep) else None))
    unchanged=[];occluded=[]
    previous=json.loads((repo/houses.root/'event88-wool/houses/receipt.json').read_text())
    rows=previous['new_viewport_cpu']+previous['prior_cpu_unchanged']+previous['prior_cpu_source_occluded']
    for prevrow in rows:
        t=prevrow['tick'];x,y=prevrow['pixel'];a=primary(base,t,x,y);b=primary(old,t,x,y)
        if a==b:unchanged.append(dict(tick=t,pixel=[x,y],owner=a[0],depth=a[2],rgb=a[1]))
        else:
            assert a[0].startswith('sheared88') and a[2]<b[2]
            occluded.append(dict(tick=t,pixel=[x,y],new_owner=a[0],new_depth=a[2],previous_owner=b[0],previous_depth=b[2]))
    # Verify new owners all excluded explicitly, and paired rays on exposed
    # source-house faces cannot become shadow-only casters. Overlapping source
    # components make a per-object direct first-hit test inappropriate.
    owners={r['id'] for r in sc['objects'][99:]};assert owners.issubset(pr['point_shadow_casters']['exclude'])
    controls=[]
    for t in (0,D//2,D-1):
        base.sample(t,(960,540,961,541))
        for obj in sc['objects'][99:]:
            name=obj['id'];_,branch,i,j,k,r=name.split('_');branch,i,j,k,r=map(int,(branch,i,j,k,r))
            gain=row(2393)[0]**j if branch==2401 else 1.;scales=(gain*1.125,gain*1.125,gain)
            half=[v*1.25*g/64 for v,g in zip(row(k)[4:7],scales)]
            m=s.world_matrix(base.scene,name,t);pos=tuple(m[k][3] for k in range(3));axis=tuple(m[k][1] for k in range(3))
            start=tuple(q+d*(half[1]+.125) for q,d in zip(pos,axis));ray=tuple(-d for d in axis)
            actual=base.renderer.trace(start,ray,max_distance=.25)
            shadow=base.renderer.trace(start,ray,max_distance=.25,point_occlusion=True)
            if actual and actual.object_id==name:
                assert shadow is None
                controls.append(dict(tick=t,owner=name,primary_hit=True,point_occlusion_miss=True))
    assert len(controls)>=30
    edited=copy.deepcopy(sc);next(o for o in edited['objects'] if o['id']=='sheared88_2401_0_0_10311_0')['transform']['position'][1]+=.125
    session=studio.GraphEditorSession.open(path);original=session.semantic_digest
    result=session.set_parameter('film','scene',[json.dumps(edited)]);assert result.valid and session.semantic_digest!=original
    with tempfile.TemporaryDirectory() as td:
        digest=session.semantic_digest;saved=session.save(Path(td)/'wool88-sheared-edit.nwgraph')
        session.undo();assert session.semantic_digest==original
        reopened=studio.GraphEditorSession.open(saved);assert reopened.semantic_digest==digest and houses.towers.read(reopened.source_text,'scene')==edited
    role={}
    for width,height in [(1920,1080),(2560,1440),(3840,2160)]:
        _,_,dur,src=comp._linked_graph(lambda *unused:raw.encode(),path.name,1920,1080);assert dur==C
        clip=comp.Clip('event88sheared','Event88 genuine nonorthogonal source geometry',path.name,0,D,0,raw,src)
        _,scratch,generated,frame=whole.scene_program(clip,0,16,1,render_extent=(width,height),portable_scene=True)
        select=[o for o in frame if o.opcode=='frame.select_cue'];assert len(select)==1 and [v.value for v in select[0].operands]==[0,D,0]
        assert '#define NW_FINITE_PATCHES_V1 1' in next(x for x in generated if x.entry_point=='CSMain').hlsl
        role[str(width)]=dict(scratch=scratch,frame_operations=len(frame),roles={s.entry_point:s.hlsl_sha256 for s in generated})
    return dict(graph=sha256(raw.encode()).hexdigest(),previous_graph=sheared.BASE,source_window=[A,houses.towers.Z],selected_local=[0,D],world_corner_field_residual=maxerr,world_corners=1920,source_nonorthogonal_axis_cosine=nonorthogonal,inside_outside_controls=480,min_signed_field_margin=minsign,prior_authored_camera_lights_99_objects_unchanged=True,studio_edit_undo_save_reopen=True,receiver_only_controls=controls,new_viewport_cpu=samples,prior_cpu_unchanged=unchanged,prior_cpu_source_occluded=occluded,linked_source_profiles=role)
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','graph','prior'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();print(json.dumps(run(a.repo,a.inputs,a.graph,a.prior),indent=2))
