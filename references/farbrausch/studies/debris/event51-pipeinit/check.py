"""Portable actual crop/geometry/Studio/link witnesses, not whole-scene fidelity."""
from argparse import ArgumentParser
from pathlib import Path
from hashlib import sha256
import math,json,sys,tempfile,copy,struct
import source

def run(repo,inputs,path):
    sys.path.insert(0,str(repo/'tools'))
    import nw03_compiler as c, nw13_film as f,nw13_scene as s,nw20_composition as comp,nw20_whole_film as whole,nw08_editor as studio
    raw=path.read_text();assert source.make(repo,inputs)==raw
    def load(text):
        doc,diag=c.parse_graph_text(text,source_name=path.name);assert not diag
        root,=c._reachable_shader_roots(doc);return f.FrameOracle(doc,root)
    base=load(raw);assert len(base.scene.objects)==56 and base.scene.duration_ticks==source.C
    A,Z,C,D=source.A,source.Z,source.C,source.D
    fp=lambda q:struct.unpack('<f',struct.pack('<f',q))[0]
    def qtrue(t):
        orig=(A+t)*147//160*65536//13496-(384<<16)
        return fp(fp(orig/(24<<16))*.75)
    delta=max(abs(fp(t/C)-qtrue(t)) for t in range(D));assert delta<7e-6
    (_,w),F=source.authority(repo,inputs)
    err=0.
    for parent,yaw in ((8727,0),(8730,.75)):
        for k in source.CLOSED:
            d=tuple(map(F,w[k]));v=tuple(map(F,w[parent]))
            dx,dy,dz=(0,4.25,0) if k in (15081,15082,15083,15084,15085) else (-4,42,1) if k==15105 else (0,0,0)
            ncopy=4 if k in (15081,15082,15083,15084) else 3 if k==15085 else 1
            for n in range(ncopy):
                x,y,z=d[10]+dx+46.5,d[11]+d[5]/2+n*9.25+dy,d[12]+dz-32
                angle=2*math.pi*yaw
                p=(-(math.cos(angle)*x+math.sin(angle)*z+v[6])/32,(y+v[7])/32,(-math.sin(angle)*x+math.cos(angle)*z+v[8])/32)
                mat=s.world_matrix(base.scene,f'brown_{parent}_{k}_{n}',0)
                err=max(err,math.dist(p,tuple(mat[i][3] for i in range(3))))
    assert err<1e-8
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
    edited=copy.deepcopy(sc);owner=next(o for o in edited['objects'] if o['id']=='brown_8727_15105_0')
    owner['transform']['position'][1]+=.125
    session=studio.GraphEditorSession.open(path);original=session.semantic_digest
    result=session.set_parameter('film','scene',[json.dumps(edited)]);assert result.valid and session.semantic_digest!=original
    with tempfile.TemporaryDirectory() as td:
        digest=session.semantic_digest;saved=session.save(Path(td)/'pipeinit-edit.nwgraph')
        session.undo();assert session.semantic_digest==original
        reopened=studio.GraphEditorSession.open(saved);assert reopened.semantic_digest==digest and json.loads(json.loads(next(v[len(p):] for v in reopened.source_text.splitlines() if v.startswith(p))))==edited
    sc['objects']=[o for o in sc['objects'] if not o['id'].startswith('brown_')]
    altered=json.dumps(json.dumps(sc,sort_keys=True,separators=(',',':'),allow_nan=False))
    wrong=load('\n'.join(p+altered if v.startswith(p) else v for v in raw.split('\n')))
    samples=[]
    for t,x,y,expect in [(0,1860,570,'brown_8727_15105_0'),(0,1910,670,'brown_8727_15081_3'),(0,1810,770,'brown_8727_15083_3'),(D-1,10,720,'brown_8730_15105_0'),(D-1,10,820,'brown_8730_15081_3'),(D-1,10,920,'brown_8730_15081_2')]:
        k,rgb,z=primary(base,t,x,y);old,_,dep=primary(wrong,t,x,y)
        assert k==expect and old is None and math.isinf(dep)
        samples.append(dict(tick=t,pixel=[x,y],owner=k,depth=z,rgb=rgb,without_brown_owner=old))
    mid,_,z=primary(base,D//2,960,540);assert mid is None and math.isinf(z)
    role={}
    for width,height in [(1920,1080),(2560,1440),(3840,2160)]:
        _,_,dur,src=comp._linked_graph(lambda *unused:raw.encode(),path.name,1920,1080);assert dur==C
        clip=comp.Clip('event51','Event51 selected original crop',path.name,0,D,0,raw,src)
        _,scratch,generated,frame=whole.scene_program(clip,0,16,1,render_extent=(width,height),portable_scene=True)
        select=[o for o in frame if o.opcode=='frame.select_cue'];assert len(select)==1 and [v.value for v in select[0].operands]==[0,D,0]
        role[str(width)]=dict(scratch=scratch,frame_operations=len(frame),roles={s.entry_point:s.hlsl_sha256 for s in generated})
    return dict(graph=sha256(raw.encode()).hexdigest(),source_window=[A,Z],selected_local=[0,D],carrier=C,phase_error=delta,world_center_error_sampled=err,studio_edit_undo_save_reopen=True,cpu_samples=samples,midpoint_center='miss (crawler and deeper geometry omitted)',linked_source_profiles=role)
if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','graph'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();print(json.dumps(run(a.repo,a.inputs,a.graph),indent=2))
