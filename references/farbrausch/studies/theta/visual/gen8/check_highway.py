"""Original 3-axis viewport/clock, source rotated slabs, receiver image and lighting bounds."""
import argparse
import json
import math
from pathlib import Path
import tempfile
import numpy as np
from highway import HERE,NAME,START,D,authored,load_source,need
import nw13_film as film
import nw13_scene
import nw03_compiler as cc

def curve(l,t):
    # Direct time-weighted Hermite interpolation, independent of the authoring
    # cubic polynomial and its adaptive camera sampler.
    x,y=np.array(l).T;i=np.clip(np.searchsorted(x,t,side='right')-1,0,len(x)-2)
    lo,hi=np.maximum(i-1,0),np.minimum(i+2,len(x)-1)
    w=x[i+1]-x[i];q=np.clip((t-x[i])/w,0,1)
    d0=w*(y[i+1]-y[lo])/(x[i+1]-x[lo]);d1=w*(y[hi]-y[i])/(x[hi]-x[i])
    return ((2*q-3)*q*q+1)*y[i]+((q-2)*q+1)*q*d0+(3-2*q)*q*q*y[i+1]+(q-1)*q*q*d1
def track(bank,t):
    ts,v=bank;i=np.clip(np.searchsorted(ts,t,side='right')-1,0,len(ts)-2)
    h=((t-ts[i])/(ts[i+1]-ts[i])).astype(np.float32)[:,None]
    return v[i]+(v[i+1]-v[i])*h
def unit(x):
    return x/np.linalg.norm(x,axis=1)[:,None]
def all_ticks(source,shot):
    ks=[(np.array([k.tick for k in a.keys]),np.array([k.value for k in a.keys],dtype=np.float32)) for a in (shot.position_track,shot.target_track)]
    maxdist=0.;maxangle=0.;maxshake=0.
    for a in range(0,D+1,32768):
        t=np.arange(a,min(D+1,a+32768),dtype=np.int64);q=(t+START)*5888//1875;phase=np.clip((q-(224<<16))/(64<<16),0,1)
        x,y,z,p,yaw,roll=(curve(row,phase) for row in source['posrot']);need(np.all(roll==0),'unrepresented optical roll')
        eye=np.stack((-x,y,z),axis=-1)/16
        b=((q/65536).astype(np.float32)*2)%1;s=np.interp(b,*np.array(source['rumble']).T)*source['gain']
        maxshake=max(maxshake,float(np.max(abs(s)*360)));p=(p+s)*math.tau;yaw*=math.tau
        ray=np.stack((-np.sin(yaw)*np.cos(p),-np.sin(p),np.cos(yaw)*np.cos(p)),axis=-1)
        eye2,at=[track(b,t) for b in ks];f=unit((at-eye2).astype(float))
        maxdist=max(maxdist,float(np.max(np.linalg.norm(eye-eye2,axis=-1))))
        maxangle=max(maxangle,float(np.max(2*np.arcsin(np.linalg.norm(f-ray,axis=1)/2)*180/math.pi)))
    need(maxdist<.00014 and maxangle<.022 and maxshake>.955,'camera phase/rumble or reconstructed path not in tolerance')
    return maxdist,maxangle,maxshake
def ray(c,x,y):
    f=np.array(c.forward);i=np.cross(f,c.up);i/=np.linalg.norm(i);j=np.cross(i,f)
    ty=math.tan(.5*math.radians(c.fov_degrees))
    return np.array(c.position),f+i*((2*(x+.5)/1920-1)*ty*c.aspect)+j*((1-2*(y+.5)/1080)*ty)
def slab(e,d,cube,sign):
    e=e*np.array([-16.,16.,16.])-cube[6:9];d=d*np.array([-16.,16.,16.]);a=sign*cube[5]*math.tau
    # Independent inverse original Z transformation, no graph transform use.
    c,s=math.cos(a),math.sin(a);m=np.array([[c,s,0],[-s,c,0],[0,0,1]])
    e=m@e;d=m@d;h=np.array(cube[:3])*.5
    p,q=(-h-e)/d,(h-e)/d;lo,hi=np.min((p,q),axis=0).max(),np.max((p,q),axis=0).min()
    return float(lo) if 0<lo<=hi else math.inf
def run(original,prior):
    s=load_source(original.read_bytes())
    need(json.loads(json.dumps(s))==json.loads((HERE/'source-view-and-cube.json').read_text()),'unbound source')
    with tempfile.TemporaryDirectory() as td:
        arms=[]
        for enabled in (False,True):
            p=Path(td)/('on' if enabled else 'off');p=p.with_suffix('.nwgraph')
            p.write_bytes(authored(prior.read_text(),marker=enabled).encode())
            d=cc.load_graph(p);root,=cc._reachable_shader_roots(d);data,dispatch,usage=film.admit_film(d,root)
            arms.append((film.FrameOracle(d,root),data[3],data[2],data[4]))
        off,oldscene,_,_=arms[0];on,scene,bounds,settings=arms[1]
        shot,=scene.shots;need(shot.end_tick==D and len(scene.objects)==len(oldscene.objects)+1==82,'wrong source window/geometry count')
        e,angle,shake=all_ticks(s,shot);ids=list(scene.objects)
        box=list(film._swept_candidate_bounds(scene,bounds,settings['rendering']['epsilon']))[ids.index(NAME)]
        margins=[]
        for l in scene.lights.values():
            need(l.position_track is None and l.type=='point','receiver lighting no longer static and equal')
            margin=math.sqrt(sum(max(0,a-x,x-b)**2 for (a,b),x in zip(zip(*box),l.position)))-l.range
            margins.append(margin)
        need(len(margins)==3 and min(margins)>25,'box can alter current light/shadow paths')
        probes=[]
        for t,x,y in ((600000,995,589),(1230000,1015,574),(1230000,1028,550),(1230000,1045,574),(1290000,983,531),(600000,995,25)):
            crop=(x,y,x+1,y+1);priorpix,z0,_=off.sample(t,crop);pix,z1,c=on.sample(t,crop);eye,direction=ray(c,x,y)
            want=slab(eye,direction,s['cube'],1);actual=z1[0]
            if math.isfinite(want):
                # The stock signed-distance runtime is not an exact triangle
                # rasterizer: keep measured error and a silhouette sign control.
                need(z0[0]==math.inf and pix[:3]==[1.,1.,1.] and abs(want-actual)<.004,'converted box or depth response is wrong')
                if (x,y)==(1028,550):need(math.isinf(slab(eye,direction,s['cube'],-1)),'reflected Z rotation sign does not discriminate')
            else:need(pix==priorpix and z0==z1,'ray missing real box changed')
            probes.append([t,x,y,want if math.isfinite(want) else None,actual if math.isfinite(actual) else None])
        return dict(all_ticks=D+1,position_keys=len(shot.position_track.keys),target_keys=len(shot.target_track.keys),max_eye_error=e,max_ray_angle_deg=angle,
                    peak_original_global_pitch_degrees=shake,min_emitter_range_gap=min(margins),probes=probes,status="current structural graph + FHD CPU only")
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('original',type=Path);p.add_argument('prior',type=Path);a=p.parse_args()
    print(json.dumps(run(a.original,a.prior),sort_keys=True,allow_nan=False))
