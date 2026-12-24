"""Independent ordinary stock Event72 camera and moving geometry candidate."""
from pathlib import Path
import math,json,sys
root='references/farbrausch/studies/debris'
def make(repo,inputs):
    sys.path[:0]=[str(repo/root/'event72-source-cpu'),str(repo/'tools')]
    import source_cpu
    from film_camera_layered import basis
    from film_source_pose import SourceRigidFrame
    from nw13_scene import transform_matrix,transform_point
    raw,physical,verified=source_cpu.source(repo,inputs)
    assert raw.encode()==(repo/root/'event72-source-cpu/event72-full-source-cpu.nwgraph').read_bytes()
    import road_first
    from derive import F
    sc,pr=(road_first.param(raw,key) for key in ('scene','production'))
    D=source_cpu.DURATION;C=round(D/(1-F(physical[0][72][2])));S=C-D
    assert (C,S,D)==(254090,19057,235033)
    sc['duration_ticks']=C;shot=sc['cameras'][0]['shots'][0];shot['end_tick']=C;shot['id']='event72_stock_crop'
    motion=pr.pop('source_pose')['motion'];pr.pop('source_sample_phase')
    optics=pr['camera_optics'];optics.update(version=3,mode='layered_zoom',phase=[0,1,C]);optics['layers'].append(dict(mode=1,frequency=[0,0,0],amplitude=[0,0,0]))
    def pose(q):
        return SourceRigidFrame(basis([math.tau*q*r for r in motion['turns_per_phase']]),basis([0,math.tau*motion['outer_y_turn'],0]),motion['source_origin'],motion['bob'][0]*math.sin(math.tau*motion['bob'][1]*q),motion['source_z_per_phase']*q,q)
    def srt(q):
        p=pose(q);m=p.matrix();c=tuple(m[k][3] for k in range(3));axes=tuple(tuple(m[k][i] for k in range(3)) for i in range(3));scale=tuple(math.hypot(*a) for a in axes);mx=tuple(tuple(v/z for v,z in zip(row,scale)) for row in m[:3])
        ry=math.atan2(-mx[2][0],math.hypot(mx[0][0],mx[1][0]))
        rotation=[math.degrees(x) for x in (math.atan2(mx[2][1],mx[2][2]),ry,math.atan2(mx[1][0],mx[0][0]))]
        mm=transform_matrix(c,rotation,scale)
        assert max(math.dist(transform_point(mm,a),p.point(a)) for a in ((.1875,.1875,.1875),(-.1875,-.1875,-.1875)))<1e-6
        return c,rotation,scale
    ticks=sorted({round(C*i/256) for i in range(257)}|{S});values=[srt(t/C) for t in ticks]
    for i in range(1,len(values)):
        for j in range(3):
            while values[i][1][j]-values[i-1][1][j]>180: values[i][1][j]-=360
            while values[i][1][j]-values[i-1][1][j]<-180: values[i][1][j]+=360
    def track(channel,values):
        return dict(channel=channel,keys=[dict(tick=t,value=v,interpolation='linear') for t,v in zip(ticks,values)])
    cube=sc['objects'][0];cube['transform']=dict(position=values[0][0],rotation=values[0][1],scale=values[0][2]);cube['tracks']=[track('transform.'+k,[a[j] for a in values]) for j,k in enumerate(('position','rotation','scale'))]
    for obj in sc['objects'][1:]:
        p=obj['transform']['position'];obj['tracks']=[dict(channel='transform.position',keys=[dict(tick=0,value=p,interpolation='linear'),dict(tick=C,value=[p[0],p[1],p[2]+2],interpolation='linear')])]
    for light in sc['lights'][1:]:
        p=light['position'];vv=[pose(t/C).point(p) for t in ticks];light['position']=vv[0];light['position_track']=dict(keys=[dict(tick=t,value=v,interpolation='linear') for t,v in zip(ticks,vv)])
    old=pr.pop('finite_receivers');assert len(old['objects'])==4 and all(r['uv_min']==[99,0] and r['uv_max']==[3,96] for r in old['objects'])
    # Source local chart retains actual top-side support; source UV scaling
    # is not carried by this stock finite patch declaration.
    g=sc['objects'][1]['geometry'];pr['finite_patches']=dict(version=1,prototypes=[dict(geometry=g,faces=[dict(origin=[-4,0,4],u=[8,0,0],v=[0,0,-8],corners=4,corner2=[1,1],sides='front')])])
    graph=road_first.set_param(road_first.set_param(raw,'production',pr),'scene',sc)
    assert g=='event72_road_carrier'
    return graph.replace('param half_extents 4 0.001953125 4','param half_extents 4.001 0.001953125 4.001')
if __name__=='__main__':
    from argparse import ArgumentParser
    p=ArgumentParser()
    for arg in ('repo','inputs','out'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args();a.out.write_text(make(a.repo,a.inputs))
