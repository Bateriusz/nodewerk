"""Separately scoped Event83 cluster after the first reviewed graph."""
import argparse, copy, json, math, sys, tempfile
from pathlib import Path
from hashlib import sha256
import source

def run(repo, inputs, graph):
    sys.path.insert(0,str(repo/'tools'))
    import nw03_compiler as c, nw13_film as f, nw13_scene as s, nw20_composition as comp, nw20_whole_film as whole
    import nw08_editor as studio
    raw=graph.read_text(); prior=source.make(repo,inputs,False)
    assert source.make(repo,inputs)==raw
    assert sha256(prior.encode()).hexdigest()=='eec1c8c931352f0c7afd3511fc2299fa247951fc9287aff57ecf49ef4e0f84fc'
    def param(raw,key):
        p='  param '+key+' '
        return json.loads(json.loads(next(v[len(p):] for v in raw.splitlines() if v.startswith(p))))
    prev=param(prior,'scene'); current=param(raw,'scene')
    assert current['objects'][:12]==prev['objects'] and len(current['objects'])==47
    assert {k:v for k,v in current.items() if k not in ('objects','materials')}=={k:v for k,v in prev.items() if k not in ('objects','materials')}
    assert param(raw,'production')==param(prior,'production')
    def oracle(text):
        doc,diag=c.parse_graph_text(text,source_name=graph.name)
        assert not diag and doc is not None
        root,=c._reachable_shader_roots(doc)
        return f.FrameOracle(doc,root)
    base=oracle(prior); candidate=oracle(raw)
    def primary(v,t,x,y):
        veh=s.camera_state(v.scene,t); l,tp,w,h=v.scene.film_camera_optics.rectangle(1920,1080)
        sample=v.sample(t,(x,y,x+1,y+1)); rgb,z=sample[0][:3],sample[1][0]
        right=s._normalize(s._cross(veh.forward,veh.up)); up=s._normalize(s._cross(right,veh.forward))
        a=(2*(x-l+.5)/w-1)*veh.vertical_tangent*veh.aspect
        b=(1-2*(y-tp+.5)/h)*veh.vertical_tangent
        ray=s._normalize(tuple(p+a*q+b*r for p,q,r in zip(veh.forward,right,up,strict=True)))
        projection=s._dot(ray,veh.forward); near=veh.near/projection
        origin=tuple(p+q*near for p,q in zip(veh.position,ray,strict=True))
        hit=v.renderer.trace(origin,ray,max_distance=min(veh.far/projection,v.renderer.max_distance)-near)
        assert (hit is None and math.isinf(z)) or (hit is not None and abs((hit.distance+near)*projection-z)<1e-10)
        return hit.object_id if hit else None,rgb,z
    samples=[]
    for t,x,y in [(0,0,160),(60000,560,400),(117516,160,100),(175000,480,220),(235031,400,100),(235031,880,100)]:
        owner,rgb,z=primary(candidate,t,x,y)
        prev,_,old=primary(base,t,x,y)
        print(t,x,y,owner,z,prev,old,file=sys.stderr)
        assert owner.startswith('cluster_') and prev is None and math.isinf(old)
        samples.append(dict(tick=t,pixel=[x,y],owner=owner,depth=z,rgb=rgb,negative='miss'))
    # Actual stock authoring session on the new cluster owner, not a generic
    # layout-only edit. Keep the saved candidate separate from the published leaf.
    edit=copy.deepcopy(current)
    member=edit['objects'][12]; member['transform']['position'][0]+=.125
    changed_owner=member['id']
    session=studio.GraphEditorSession.open(graph)
    digest=session.semantic_digest
    result=session.set_parameter('film','scene',[json.dumps(edit)])
    assert result.valid and session.semantic_digest!=digest
    with tempfile.TemporaryDirectory() as td:
        saved=session.save(Path(td)/'cluster-edit.nwgraph')
        edit_digest=session.semantic_digest
        session.undo(); assert session.semantic_digest==digest
        reopened=studio.GraphEditorSession.open(saved)
        assert reopened.semantic_digest==edit_digest
        assert param(reopened.source_text,'scene')==edit
    roles={}
    for width,height in [(1920,1080),(2560,1440),(3840,2160)]:
        _,_,dur,src=comp._linked_graph(lambda *unused:raw.encode(),graph.name,1920,1080)
        assert dur==470064
        clip=comp.Clip('shot','Source Event83 selected first-half carrier',graph.name,0,235032,0,raw,src)
        _,scratch,generated,frame=whole.scene_program(clip,0,16,1,render_extent=(width,height),portable_scene=True)
        assert tuple(s.entry_point for s in generated)==('CSMain','FilmPrepare','FilmRefit')
        roles[str(width)]=dict(scratch=scratch,frame_operations=len(frame),roles={s.entry_point:s.hlsl_sha256 for s in generated})
    return dict(graph=sha256(raw.encode()).hexdigest(),parent_graph=sha256(prior.encode()).hexdigest(),objects=47,
                new_owners=35,delta_source=[-11.25,0,-12.375],cpu_samples=samples,studio_changed_owner=changed_owner,
                studio_undo_save_reopen=True,linked_source_profiles=roles)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    for arg in ('repo','inputs','graph'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(run(a.repo,a.inputs,a.graph),indent=2))
