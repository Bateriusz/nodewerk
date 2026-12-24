"""Event31 actual source corner/caster/visibility, editable and selected-link proof."""
from pathlib import Path
from argparse import ArgumentParser
from hashlib import sha256
import math,json,sys,itertools,tempfile,copy
import joints

def run(repo,inputs,path,prior):
    sys.path.insert(0,str(repo/'tools'))
    import nw03_compiler as c,nw13_film as f,nw13_scene as s,nw20_composition as comp,nw20_whole_film as whole,nw08_editor as studio
    raw=path.read_text();oldraw=prior.read_text()
    assert joints.make(repo,inputs,prior)==raw and sha256(oldraw.encode()).hexdigest()==joints.BASE
    def load(text):
        doc,diag=c.parse_graph_text(text,source_name=path.name);assert not diag
        root,=c._reachable_shader_roots(doc);return f.FrameOracle(doc,root)
    base,old=load(raw),load(oldraw);assert len(base.scene.objects)==27
    sc,pr=joints.read(raw,'scene'),joints.read(raw,'production');oldsc,oldpr=joints.read(oldraw,'scene'),joints.read(oldraw,'production')
    assert sc['objects'][:7]==oldsc['objects'] and sc['lights']==oldsc['lights'] and sc['cameras']==oldsc['cameras'] and sc['materials'][:-1]==oldsc['materials'] and pr==oldpr
    D=C=235033;w,F=joints.authority(repo,inputs);row=lambda k:tuple(map(F,w[k]))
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
    maximum=0.
    for obj in sc['objects'][7:]:
        _,k,i,j=obj['id'].split('_');k,i,j=map(int,(k,i,j));expected=[]
        for a,b,z in itertools.product((-1,1),(0,1),(-1,1)):
            p=mesh((a*.25,b,z*.125),k)
            for _ in range(i):p=scene(p,32585)
            p=mesh(mesh(p,32604),32634)
            for _ in range(j):p=scene(p,32646)
            p=scene(mesh(p,13517),13520);expected.append((-p[0]/32,p[1]/32,p[2]/32))
        # Recover actual stock primitive half-extents instead of repeating
        # the generator's axis permutation math.
        geo=base.renderer.geometry_index[obj['geometry']]
        half=geo['parameters']['half_extents']
        world=s.world_matrix(base.scene,obj['id'],0)
        actual=[s.transform_point(world,tuple(v*q for v,q in zip(half,sign))) for sign in itertools.product((-1,1),repeat=3)]
        maximum=max(maximum,max(min(math.dist(p,q) for q in actual) for p in expected))
    assert maximum<1e-8
    def primary(v,t,x,y):
        cam=s.camera_state(v.scene,t); l,tp,w,h=v.scene.film_camera_optics.rectangle(1920,1080)
        sample=v.sample(t,(x,y,x+1,y+1));rgb,z=sample[0][:3],sample[1][0]
        if not (l<=x<l+w and tp<=y<tp+h):
            assert math.isinf(z);return None,rgb,z
        right=s._normalize(s._cross(cam.forward,cam.up));up=s._normalize(s._cross(right,cam.forward))
        a=(2*(x-l+.5)/w-1)*cam.vertical_tangent*cam.aspect;b=(1-2*(y-tp+.5)/h)*cam.vertical_tangent
        ray=s._normalize(tuple(p+a*q+b*r for p,q,r in zip(cam.forward,right,up,strict=True)))
        projection=s._dot(ray,cam.forward);near=cam.near/projection
        origin=tuple(p+q*near for p,q in zip(cam.position,ray,strict=True))
        hit=v.renderer.trace(origin,ray,max_distance=min(cam.far/projection,v.renderer.max_distance)-near)
        assert (hit is None and math.isinf(z)) or (hit is not None and abs((hit.distance+near)*projection-z)<1e-10)
        return hit.object_id if hit else None,rgb,z
    samples=[]
    for t,x,y,k in [(0,1005,165,'joint31_32552_1_0'),(0,1205,165,'joint31_32555_1_1'),(D//4,755,165,'joint31_32555_0_0'),(D//4,955,165,'joint31_32554_0_1'),(D//2,555,165,'joint31_32552_0_0'),(D//2,955,165,'joint31_32552_1_1'),(D*3//4,405,165,'joint31_32554_0_0'),(D*3//4,755,165,'joint31_32555_1_1'),(D-1,355,115,'joint31_32552_1_0'),(D-1,505,165,'joint31_32555_0_1')]:
        owner,rgb,z=primary(base,t,x,y);oldowner,_,dep=primary(old,t,x,y)
        assert owner==k and oldowner is None and math.isinf(dep)
        samples.append(dict(tick=t,pixel=[x,y],owner=owner,depth=z,rgb=rgb,prior_owner=None))
    unchanged=[];occluded=[]
    for t,x,y in [(0,951,62),(0,1020,62),(0,1227,62),(58758,882,62),(117516,698,62),(176275,537,62),(D-1,399,62),(D-1,445,62),(0,1000,900),(D-1,1000,900),(0,951,59),(D-1,445,59)]:
        a=primary(base,t,x,y);b=primary(old,t,x,y)
        if a==b:unchanged.append(dict(tick=t,pixel=[x,y],owner=a[0],depth=a[2] if math.isfinite(a[2]) else None,rgb=a[1]))
        else:
            assert a[0].startswith('joint31') and a[2]<b[2]
            occluded.append(dict(tick=t,pixel=[x,y],new_owner=a[0],new_depth=a[2],previous_owner=b[0],previous_depth=b[2] if math.isfinite(b[2]) else None))
    # Actual source base metal is not under ShadowEnable(false). The
    # separately omitted original flipped .99 pass is not used as a solid.
    # Preserve the selected original caster policy from the prior leaf.
    caster=[]
    base.sample(0,(960,540,961,541));old.sample(0,(960,540,961,541))
    for obj in sc['objects'][7:]:
        name=obj['id'];geo=base.renderer.geometry_index[obj['geometry']];half=geo['parameters']['half_extents']
        p=obj['transform']['position']
        for k in range(3):
            start=tuple(q+(half[k]+.025 if i==k else 0) for i,q in enumerate(p));ray=tuple(-1. if i==k else 0. for i in range(3));dist=half[k]*.5+.03
            visible=base.renderer.trace(start,ray,max_distance=dist)
            if visible and visible.object_id==name:
                shadow=base.renderer.trace(start,ray,max_distance=dist,point_occlusion=True)
                previous=old.renderer.trace(start,ray,max_distance=dist,point_occlusion=True)
                if previous is None:
                    assert shadow and shadow.object_id==name
                    caster.append(dict(owner=name,axis=k,primary=True,point_occlusion=True,prior_point_occlusion=False))
                    break
    assert len(caster)>=12
    edited=copy.deepcopy(sc);next(o for o in edited['objects'] if o['id']=='joint31_32552_0_0')['transform']['position'][1]+=.125
    session=studio.GraphEditorSession.open(path);original=session.semantic_digest
    result=session.set_parameter('film','scene',[json.dumps(edited)]);assert result.valid and session.semantic_digest!=original
    with tempfile.TemporaryDirectory() as td:
        digest=session.semantic_digest;saved=session.save(Path(td)/'event31-joints-edit.nwgraph')
        session.undo();assert session.semantic_digest==original
        reopened=studio.GraphEditorSession.open(saved);assert reopened.semantic_digest==digest and joints.read(reopened.source_text,'scene')==edited
    role={}
    for width,height in [(1920,1080),(2560,1440),(3840,2160)]:
        _,_,dur,src=comp._linked_graph(lambda *unused:raw.encode(),path.name,1920,1080);assert dur==C
        clip=comp.Clip('event31joints','Event31 genuine closed metal joints',path.name,0,D,0,raw,src)
        _,scratch,generated,frame=whole.scene_program(clip,0,16,1,render_extent=(width,height),portable_scene=True)
        select=[o for o in frame if o.opcode=='frame.select_cue'];assert len(select)==1 and [v.value for v in select[0].operands]==[0,D,0]
        assert '#define NW_FINITE_PATCHES_V1 1' in next(x for x in generated if x.entry_point=='CSMain').hlsl
        role[str(width)]=dict(scratch=scratch,frame_operations=len(frame),roles={s.entry_point:s.hlsl_sha256 for s in generated})
    return dict(graph=sha256(raw.encode()).hexdigest(),previous_graph=joints.BASE,source_window=[3055421,3290454],selected_local=[0,D],world_corner_error=maximum,world_corners=160,prior_objects_lights_camera_controls_unchanged=True,studio_edit_undo_save_reopen=True,actual_source_caster_controls=caster,new_viewport_cpu=samples,prior_cpu_unchanged=unchanged,prior_cpu_source_occluded=occluded,linked_source_profiles=role)
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','graph','prior'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();print(json.dumps(run(a.repo,a.inputs,a.graph,a.prior),indent=2,allow_nan=False))
