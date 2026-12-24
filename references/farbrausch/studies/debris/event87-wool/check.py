"""Event87 bounded actual source crop, animated owner/light and negative controls."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import math,json,struct,sys,tempfile,copy
import source

def run(repo,inputs,path):
    sys.path.insert(0,str(repo/'tools'))
    import nw03_compiler as c, nw13_film as f,nw13_scene as s, nw20_composition as comp, nw20_whole_film as whole, nw08_editor as studio
    raw=path.read_text();assert source.make(repo,inputs)==raw
    def load(text):
        doc,diag=c.parse_graph_text(text,source_name=path.name);assert not diag
        root,=c._reachable_shader_roots(doc);return f.FrameOracle(doc,root)
    base=load(raw);assert len(base.scene.objects)==24 and base.scene.duration_ticks==source.C
    C,L,D=source.C,source.L,source.D
    A,B=8813715,9107505
    assert C==326433 and L==32643 and D==B-A and L+D==C
    fp=lambda q:struct.unpack('<f',struct.pack('<f',q))[0]
    def qtrue(t):
        origin=(A+t-L)*147//160*65536//13496-(600<<16)
        phase=fp(origin/(20<<16))
        return fp(fp(.10000000149011612)+fp(fp(1-.10000000149011612)*phase))
    def truepoint(position,q):
        # Source row-vector transform, independent of the graph's reflected
        # chart and the composed parent anchor.  First undo the chart.
        x,y,z=(-position[0]*32,position[1]*32,position[2]*32)
        a=math.tau*(fp(fp(q)*fp(.19999998807907104))-.07000000774860382)
        return (-(math.cos(a)*x+math.sin(a)*z)/32,
                (y-56+fp(120*q))/32,(-math.sin(a)*x+math.cos(a)*z)/32)
    # Each source point has a specific original center, not a held pose.
    (_,rows),cubes,F=source.authority(repo,inputs)
    locs=[(.5,10/32,-52/32)]+[(-F(rows[k][3])/32,F(rows[k][4])/32,F(rows[k][5])/32) for k in (1863,1864)]
    tracks=[base.scene.objects['post_00'].tracks['transform.position']]+[base.scene.lights[f'point_{k}'].position_track for k in (1863,1864)]
    phase_error=0.;pos_error=[0.]*3; rotational_error=0.
    rot=base.scene.objects['post_00'].tracks['transform.rotation']
    for t in range(L,C):
        q=qtrue(t);phase_error=max(phase_error,abs(fp(t/C)-q))
        rotational_error=max(rotational_error,abs(rot.value_at(t)[1]+360*(fp(q*.19999998807907104)-.07000000774860382)))
        for i,(loc,track) in enumerate(zip(locs,tracks,strict=True)):
            pos_error[i]=max(pos_error[i],math.dist(track.value_at(t),truepoint(loc,q)))
    assert phase_error<7e-6 and rotational_error<.001 and max(pos_error)<.001
    # Independently rederive world owner centers from source local primitive
    # rows, then compare actual editor/runtime world matrices at each witness.
    loc={}
    for i in cubes:
        d=tuple(map(F,rows[i]))
        loc[f'house_{i}']=(-(18.5+(d[12]+39)*1.5)/32,(d[11]+d[5]/2)*1.5/32,(129.375-(d[10]+50)*1.5)/32)
    for i in range(16):loc[f'post_{i:02d}']=(-(-16+16*i)/32,10/32,-52/32)
    world_error=0.
    for t in (L,L+D//2,C-1):
        for name,position in loc.items():
            mat=s.world_matrix(base.scene,name,t)
            pos=tuple(mat[k][3] for k in range(3));world_error=max(world_error,math.dist(pos,truepoint(position,qtrue(t))))
    assert world_error<.001
    def primary(v,t,x,y):
        veh=s.camera_state(v.scene,t); l,tp,w,h=v.scene.film_camera_optics.rectangle(1920,1080)
        sample=v.sample(t,(x,y,x+1,y+1));rgb,z=sample[0][:3],sample[1][0]
        right=s._normalize(s._cross(veh.forward,veh.up));up=s._normalize(s._cross(right,veh.forward))
        a=(2*(x-l+.5)/w-1)*veh.vertical_tangent*veh.aspect
        b=(1-2*(y-tp+.5)/h)*veh.vertical_tangent
        ray=s._normalize(tuple(p+a*q+b*r for p,q,r in zip(veh.forward,right,up,strict=True)))
        projection=s._dot(ray,veh.forward);near=veh.near/projection
        origin=tuple(p+q*near for p,q in zip(veh.position,ray,strict=True))
        hit=v.renderer.trace(origin,ray,max_distance=min(veh.far/projection,v.renderer.max_distance)-near)
        assert (hit is None and math.isinf(z)) or (hit is not None and abs((hit.distance+near)*projection-z)<1e-10)
        return hit.object_id if hit else None,rgb,z
    p='  param scene '; sc=json.loads(json.loads(next(v[len(p):] for v in raw.splitlines() if v.startswith(p))))
    authored_edit=copy.deepcopy(sc)
    edited_owner=next(o for o in authored_edit['objects'] if o['id']=='post_00')
    edited_owner['tracks'][0]['keys'][-1]['value'][1]+=.125
    session=studio.GraphEditorSession.open(path)
    original_digest=session.semantic_digest
    result=session.set_parameter('film','scene',[json.dumps(authored_edit)])
    assert result.valid and session.semantic_digest!=original_digest
    with tempfile.TemporaryDirectory() as td:
        edited_digest=session.semantic_digest; saved=session.save(Path(td)/'wool87-edit.nwgraph')
        session.undo();assert session.semantic_digest==original_digest
        reopened=studio.GraphEditorSession.open(saved)
        assert reopened.semantic_digest==edited_digest
        assert json.loads(json.loads(next(v[len(p):] for v in reopened.source_text.splitlines() if v.startswith(p))))==authored_edit
    owner=next(o for o in sc['objects'] if o['id']=='post_00')
    actual=base.scene.objects['post_00']; owner.pop('tracks')
    owner['transform']['position']=actual.tracks['transform.position'].value_at(L)
    owner['transform']['rotation']=actual.tracks['transform.rotation'].value_at(L)
    for o in sc['lights']:
        o.pop('position_track')
        o['position']=base.scene.lights[o['id']].position_track.value_at(L)
    edit=json.dumps(json.dumps(sc,sort_keys=True,separators=(',',':'),allow_nan=False))
    wrong=load('\n'.join(p+edit if v.startswith(p) else v for v in raw.split('\n')))
    samples=[]
    for t,x,y in [(L,800,280),(179538,880,340),(C-1,1360,460),(C-1,1360,520)]:
        hit,rgb,z=primary(base,t,x,y);old,_,dep=primary(wrong,t,x,y)
        print(t,x,y,hit,z,old,dep,file=sys.stderr)
        assert hit is not None
        if t!=L:assert old!=hit or abs(dep-z)>.01
        samples.append(dict(tick=t,pixel=[x,y],owner=hit,depth=z,rgb=rgb,frozen_owner=old,frozen_depth=dep if math.isfinite(dep) else None))
    role={}
    for width,height in [(1920,1080),(2560,1440),(3840,2160)]:
        _,_,dur,src=comp._linked_graph(lambda *unused:raw.encode(),path.name,1920,1080)
        assert dur==C
        clip=comp.Clip('event87','Selected source Event87 crop',path.name,0,D,L,raw,src)
        _,scratch,generated,frame=whole.scene_program(clip,0,16,1,render_extent=(width,height),portable_scene=True)
        select=[o for o in frame if o.opcode=='frame.select_cue'];assert len(select)==1 and [v.value for v in select[0].operands]==[0,D,L]
        assert tuple(s.entry_point for s in generated)==('CSMain','FilmPrepare','FilmRefit')
        role[str(width)]=dict(scratch=scratch,frame_operations=len(frame),roles={s.entry_point:s.hlsl_sha256 for s in generated})
    return dict(graph=sha256(raw.encode()).hexdigest(),source_window=[A,B],selected_local=[L,C],carrier=C,
                phase_error=phase_error,rotational_error_degrees=rotational_error,position_error_anchor_then_lights=pos_error,
                world_center_error_sampled=world_error,studio_motion_edit_undo_save_reopen=True,
                cpu_samples=samples,linked_source_profiles=role)
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','graph'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();print(json.dumps(run(a.repo,a.inputs,a.graph),indent=2))
