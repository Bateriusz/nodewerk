"""Independent closed 19-gon ray interval, all-tick poses and scoped shadow proof."""
from pathlib import Path
import argparse
import json
import math
import tempfile
import numpy as np
from cylinder import START,DURATION,HERE,NAME,admitted,definition,authored,need
from check_points import admission,sphere_gap
import nw13_film as film
def shifts(echo,bass,t):
    b=((t+START)*5888//1875/65536).astype(np.float32);h=b*.5
    def at(l,q):
        x,y=np.array(l).T;return np.interp(q%1,x,y)
    s=np.stack([1-.01*(at(b,h)+.3*at(e,h+.5)) for b,e in zip(bass,echo)],axis=-1)
    y=-.3*(at(echo[1],h)+.3*at(echo[1],h+.5))/16
    return s,y
def base_mats(steps):
    first,second=(t['srt'] for t in steps)
    ax=math.tau*first[3];ay=math.tau*second[4]
    # Original row SRT expressed as independent column matrices.
    cx,sx,cy,sy=math.cos(ax),math.sin(ax),math.cos(ay),math.sin(ay)
    rx=np.array([[1.,0,0],[0,cx,-sx],[0,sx,cx]])
    ry=np.array([[cy,0,sy],[0,1,0],[-sy,0,cy]])
    basis=np.diag([-1/16,1/16,1/16])
    return basis@ry@rx@np.diag(first[:3]),basis@(ry@np.asarray(first[6:])+second[6:])
def ray(cam,x,y):
    fw=np.asarray(cam.forward);fw/=np.linalg.norm(fw)
    right=np.cross(fw,cam.up);right/=np.linalg.norm(right);up=np.cross(right,fw)
    slope=math.tan(.5*math.radians(cam.fov_degrees))
    d=fw+right*((2*(x+.5)/1920-1)*slope*cam.aspect)+up*((1-2*(y+.5)/1080)*slope)
    return np.asarray(cam.position),d  # d.forward = 1, interval parameter is view depth
def hull_depth(eye,ray,origin,matrix,smooth=False):
    a,d=np.linalg.solve(matrix,eye-origin),np.linalg.solve(matrix,ray)
    n=19;lo,hi=-math.inf,math.inf
    # In the independent source local system, cap slabs are y=+-.5;
    # each side is between two neighboring radius-.5 polar vertices.
    constraints=[(np.array([0.,1.,0.]),.5),(np.array([0.,-1.,0.]),.5)]
    if not smooth:
        for i in range(n):
            angle=math.tau*(i+.5)/n
            constraints.append((np.array([math.sin(angle),0.,-math.cos(angle)]),.5*math.cos(math.pi/n)))
    else:
        ia=a[[0,2]];id_=d[[0,2]];u=id_@id_;v=ia@id_;w=ia@ia-.25;disc=v*v-u*w
        if disc<0:return math.inf
        lo,hi=(-v-math.sqrt(disc))/u,(-v+math.sqrt(disc))/u
    for normal,k in constraints:
        off=k-normal@a;speed=normal@d
        if abs(speed)<1e-14:
            if off<0:return math.inf
        elif speed<0:lo=max(lo,off/speed)
        else:hi=min(hi,off/speed)
    return lo if .0078125<lo<=hi else math.inf
def check(project,prior):
    raw=project.read_bytes();base=definition(raw);serialized=(HERE/'source-shape.json').read_text()
    need(json.loads(serialized)==json.loads(json.dumps(base)),'source recipe changed')
    steps,echo,bass=admitted(raw);M,C=base_mats(steps)
    with tempfile.TemporaryDirectory() as td:
        p=Path(td)/'orbital_transit.nwgraph';p.write_text(authored(prior.read_text()))
        d,r,(data,dispatch,usage)=admission(p);_,_,bounds,scene,settings,_=data
        old,q,_=admission(prior);before=film.FrameOracle(old,q);after=film.FrameOracle(d,r)
        obj=scene.objects[NAME];doc=json.loads(d.nodes['film'].params['scene'][0]);row,=[o for o in doc['objects'] if o['id']==NAME]
        pos,sc=[t['keys'] for t in row['tracks']];ts=np.array([k['tick'] for k in pos])
        need(len(ts)==1393 and np.array_equal(ts,[k['tick'] for k in sc]) and ts[0]==0 and ts[-1]==DURATION,'actual source motion key domain')
        local=np.array([[.5*math.sin(math.tau*i/19),y,-.5*math.cos(math.tau*i/19)] for y in (-.5,.5) for i in range(19)])
        rel=(M@local.T).T
        corners=[]
        for face in scene.film_finite_patches.prototypes[NAME+'_enclosure'].faces:
            corners.extend(face.points)
        corners=np.array(corners);corner_err=max(float(np.min(np.linalg.norm(corners-v,axis=1))) for v in rel)
        need(corner_err<2e-6,'historical transformed hull does not match stored exterior')
        maxerr=0.;mindiff=1.;worst_missed=0.
        for start in range(0,DURATION+1,32768):
            t=np.arange(start,min(start+32768,DURATION+1),dtype=np.int64);s,y=shifts(echo,bass,t)
            o=C*s;o[:,1]+=y
            wa=np.stack([np.interp(t,ts,[k['value'][i] for k in pos]) for i in range(3)],axis=-1)
            sa=np.stack([np.interp(t,ts,[k['value'][i] for k in sc]) for i in range(3)],axis=-1)
            maxerr=max(maxerr,float(np.max(abs(wa-o)+abs(sa-s)*np.max(abs(rel),axis=0)))+corner_err)
            mindiff=min(mindiff,s.min());worst_missed=max(worst_missed,float(np.max(abs(o-C))))
        need(maxerr<.00003 and .9<mindiff<.995 and worst_missed>.005,'wrong arrangement/clock or frozen source root')
        light=scene.lights['orbital_point_1'];cent=np.asarray([k.value for k in light.position_track.keys]);box=(cent.min(0)-.00001,cent.max(0)+.00001)
        swept=film._swept_candidate_bounds(scene,bounds,settings['rendering']['epsilon'])
        margins={n:sphere_gap(box,lo,hi)-light.range for n,(lo,hi) in zip(scene.objects,swept,strict=True)}
        need(len(margins)==99 and min(margins.values())>1.55 and margins[NAME]>1.55,'new receiver invalidates shadow proof')
        checks=[]
        for t,x,y in [(160000,934,505),(800000,965,564),(880000,991,559),(920000,995,563),(800000,1200,680),(880000,902,449)]:
            region=(x,y,x+1,y+1)
            oldpix,oldz,cam=before.sample(t,region);pix,newz,_=after.sample(t,region)
            s,yshift=shifts(echo,bass,np.int64(t));origin=C*s;origin[1]+=yshift
            eye,dir_=ray(cam,x,y);depth=hull_depth(eye,dir_,origin,np.diag(s)@M)
            want=min(depth,oldz[0]);got=newz[0]
            if (t,x,y)==(880000,902,449):
                smooth=hull_depth(eye,dir_,origin,np.diag(s)@M,True)
                need(math.isinf(depth) and .7188<smooth<.7190 and got>2.57 and pix==oldpix,
                     'a smooth impostor covers the true polygon silhouette miss')
            need(want==got or math.isfinite(want) and abs(got-want)<4e-5,'source ray and ordinary closest-hit differ')
            if depth<oldz[0]:need(pix[:3]==[1.,1.,1.],'opaque white face did not win depth')
            else:need(pix==oldpix,'nonreceiver was replaced')
            checks.append((t,x,y,depth if math.isfinite(depth) else None,got if math.isfinite(got) else None))
        return dict(hull_faces=57,source_vertices=38,checked_ticks=DURATION+1,max_corner_coord_bound=maxerr,closest_static_corner_error=corner_err,
            source_positive_scale_min=float(mindiff),fixed_pose_negative_delta=worst_missed,shadow_gap_new_receiver=margins[NAME],
            shadow_gap_all_receivers=min(margins.values()),cpu_source_depths=checks)
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('prior',type=Path);a=p.parse_args()
    print(json.dumps(check(a.source,a.prior),sort_keys=True))
