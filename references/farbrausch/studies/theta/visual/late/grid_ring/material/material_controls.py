"""Source-visible light exclusion, true primitive coordinates and draw-order controls."""
import math
import material as m
from material import study,abi,require
import nw06_static_group as group

def check(doc,source,omitted):
    s=study.retained.read(doc);prim,=s.assembly[0]['prototypes'];g=s.assembly[0]
    canonical=study.grid_ring.assembly(study.grid_ring.source(source.read_bytes()),study.gen12_camera.sample(512))
    # Different stock evaluator: RGR1/assembly3 computes binary32 SRT normals and corners;
    # the original ring recipe is evaluated in its source 1:16 domain.
    source_faces=study.mesh.assembly_faces(study.retained.assembly(canonical,version=2));controls_by_id={}
    for _,i,face in source_faces:
        controls_by_id[i,face.source_face]={tuple(uv):p for p,uv in zip(face.positions,face.uv)}
    maxerr=0.;nn=[]
    for i,pl in enumerate(g['placements']):
        for j,k in enumerate(group.topology(prim)):
            ps,uvs,normals=group.evaluate_face(prim,j,k,pl['steps'],g['transform'])
            # Primitive local face key, not list lane (the stock corner starting orders can differ).
            reference=controls_by_id[i,j]
            for p,uv,n in zip(ps,uvs,normals):
                req=reference[tuple(uv)];err=math.dist(p,[u*16 for u in req]);maxerr=max(err,maxerr)
                require(err<.00005 and abs(math.hypot(*n)-1)<1e-5,'wrong world-space corner or normal')
            nn.append(len(ps))
    require(nn==[4]*510,'not all source faces')
    require(min(omitted.values())>10.1,'missing frustum clearance')
    roles=tuple(q[abi.ROLE] for q in s.plan.draws)
    require(roles==(abi.SHADOW_ROLE,)*18+(abi.AMBIENT_ROLE,)+(abi.LIGHT_ROLE,)*6+(abi.POST_ROLE,),
            'material phases not in original dependency order')
    return maxerr
