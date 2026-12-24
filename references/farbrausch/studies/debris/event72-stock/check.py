"""Exact prior source CPU versus ordinary stock crop, focused source/Studio evidence."""
from pathlib import Path
from argparse import ArgumentParser
from hashlib import sha256
import math,itertools,sys,tempfile,json,copy
import stock

def check(repo,inputs,path):
    raw=path.read_text();assert stock.make(repo,inputs)==raw
    import source_cpu,road_first,nw13_film as f,nw03_compiler as c,nw13_scene as s,nw20_composition as comp,nw20_whole_film as whole,nw08_editor as studio
    historic=repo/stock.root/'event72-source-cpu/event72-full-source-cpu.nwgraph'
    def load(path):
        doc,diag=c.parse_graph_text(path.read_text(),source_name=path.name);assert not diag
        root,=c._reachable_shader_roots(doc);return f.FrameOracle(doc,root)
    old=load(historic);new=load(path);D=source_cpu.DURATION;C=new.scene.duration_ticks;S=C-D
    assert (D,C,S)==(235033,254090,19057)
    assert new.scene.film_source_pose is None and old.scene.film_source_pose is not None
    maxima=dict(q=0.,cube=0.,light=0.,road=0.,eye=0.,forward=0.,up=0.,fov=0.)
    for t in range(D):
        q=old.scene.film_source_pose.clock.phase(t);maxima['q']=max(maxima['q'],abs((S+t)/C-q))
    for t in sorted({round((D-1)*i/128) for i in range(129)}):
        now=S+t
        m=old.renderer._objects_at(t);a={x.object_id:x for x in m}
        b={x.object_id:x for x in new.renderer._objects_at(now)}
        for v in itertools.product((-.1875,.1875),repeat=3):
            maxima['cube']=max(maxima['cube'],math.dist(s.transform_point(a['cube_7676'].world,v),s.transform_point(b['cube_7676'].world,v)))
        for k in a:
            if k!='cube_7676':maxima['road']=max(maxima['road'],math.dist([x[3] for x in a[k].world[:3]],[x[3] for x in b[k].world[:3]]))
        sf=old.renderer._source_frame(t)
        for k in ('point_7706','point_7707'):
            previous=sf.point(old.scene.lights[k].position);actual=new.scene.lights[k].position_track.value_at(now)
            maxima['light']=max(maxima['light'],math.dist(previous,actual))
        ca=s.camera_state(old.scene,t);cb=s.camera_state(new.scene,now)
        for key in ('position','forward','up'):
            k='eye' if key=='position' else key
            maxima[k]=max(maxima[k],math.dist(getattr(ca,key),getattr(cb,key)))
        maxima['fov']=max(maxima['fov'],abs(ca.fov_degrees-cb.fov_degrees))
    assert maxima["q"]<.000006 and maxima["cube"]<.000018 and maxima["light"]<.000017 and maxima["road"]<.000009 and maxima["eye"]<.000001 and maxima["forward"]<.000009 and maxima["up"]<.000007 and maxima["fov"]<.00047
    def prim(v,t,x,y):
        cam=s.camera_state(v.scene,t); l,tp,w,hh=v.scene.film_camera_optics.rectangle(1920,1080)
        right=s._normalize(s._cross(cam.forward,cam.up));up=s._normalize(s._cross(right,cam.forward))
        a=(2*(x-l+.5)/w-1)*cam.vertical_tangent*cam.aspect;b=(1-2*(y-tp+.5)/hh)*cam.vertical_tangent
        ray=s._normalize(tuple(p+a*q+b*r for p,q,r in zip(cam.forward,right,up,strict=True)))
        projection=s._dot(ray,cam.forward);near=cam.near/projection
        origin=tuple(p+q*near for p,q in zip(cam.position,ray,strict=True))
        hit=v.renderer.trace(origin,ray,max_distance=min(cam.far/projection,v.renderer.max_distance)-near)
        return hit.object_id if hit else None, (hit.distance+near)*projection if hit else math.inf
    grid=[]
    for t in (0,D//4,D//2,D*3//4,D-1):
        for v,z in ((old,t),(new,S+t)):v.sample(z,(960,540,961,541))
        hits={};diff=0;worst=0
        for y in range(65,1020,50):
          for x in range(5,1920,50):
           k,d=prim(new,S+t,x,y);q,z=prim(old,t,x,y)
           if k!=q:diff+=1
           elif k:worst=max(worst,abs(d-z))
           if k and k==q and k not in hits:
            hits[k]=(x,y,k,d,z)
        assert diff==0 and worst<.0022
        grid.append(dict(tick=t,selected_local=S+t,matched_owner_rays=780,max_depth_delta=worst,representative_hits=hits))
    # Actual stock finite top face, shifting source seam, no back or caster.
    seam=[]
    for t in (0,D//2,D-1):
        now=S+t;new.sample(now,(960,540,961,541));old.sample(t,(960,540,961,541))
        detector=(4.125,1.,1.);ray=(0,-1,0)
        h=new.renderer.trace(detector,ray,max_distance=1.5);o=old.renderer.trace(detector,ray,max_distance=1.5)
        assert h and o and h.object_id==o.object_id
        assert h.object_id.endswith('_1_1' if t==0 else '_1_0')
        assert new.renderer.trace((detector[0],-1.,detector[2]),(0,1,0),max_distance=1.5) is None
        assert new.renderer.trace(detector,ray,max_distance=1.5,point_occlusion=True) is None
        seam.append(dict(tick=t,owner=h.object_id,backface_miss=True,point_occlusion_miss=True,legacy_uv=list(o.uv),stock_uv=None if h.uv is None else list(h.uv)))
    # These are genuine stock identity/source scope checks, not bit-identical
    # source clock or UV/material parity. Edit actual actor track key.
    sc=road_first.param(raw,'scene');edited=copy.deepcopy(sc);edited['objects'][0]['tracks'][0]['keys'][1]['value'][1]+=.01
    session=studio.GraphEditorSession.open(path);original=session.semantic_digest
    result=session.set_parameter('film','scene',[json.dumps(edited)]);assert result.valid and session.semantic_digest!=original
    with tempfile.TemporaryDirectory() as td:
        digest=session.semantic_digest;saved=session.save(Path(td)/'event72-edit.nwgraph')
        session.undo();assert session.semantic_digest==original
        reopened=studio.GraphEditorSession.open(saved);assert reopened.semantic_digest==digest and road_first.param(reopened.source_text,'scene')==edited
    role={}
    _,_,dur,src=comp._linked_graph(lambda *unused:raw.encode(),path.name,1920,1080);assert dur==C
    clip=comp.Clip('event72stock','Event72 source crop',path.name,0,D,S,raw,src)
    for width,height in [(1920,1080),(2560,1440),(3840,2160)]:
        _,scratch,generated,frame=whole.scene_program(clip,0,16,1,render_extent=(width,height),portable_scene=True)
        select=[o for o in frame if o.opcode=='frame.select_cue'];assert len(select)==1 and [v.value for v in select[0].operands]==[0,D,S]
        assert '#define NW_FINITE_PATCHES_V1 1' in next(x for x in generated if x.entry_point=='CSMain').hlsl
        role[str(width)]=dict(scratch=scratch,frame_operations=len(frame),roles={s.entry_point:s.hlsl_sha256 for s in generated})
    return dict(graph=sha256(raw.encode()).hexdigest(),historical_cpu_graph=sha256(historic.read_bytes()).hexdigest(),source_window=[2350324,2585357],carrier=C,selected_local=[S,C],clock_ticks=D,pose_samples=129,source_reference_residual=maxima,actual_viewport_grids=grid,stock_source_road_seam=seam,studio_edit_undo_save_reopen=True,linked_source_profiles=role)
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','graph'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();print(json.dumps(check(a.repo,a.inputs,a.graph),indent=2,allow_nan=False))
