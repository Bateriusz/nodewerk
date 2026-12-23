"""Re-evaluate every receiver tick independently against original three-axis Euler basis."""
import argparse
import json
import math
from pathlib import Path
import tempfile
import numpy as np
from runway_camera import D,START,apply,need,source_controls,SOURCE
import nw13_film as film
import nw03_compiler as cc

def rows(track):
    return np.array([k.tick for k in track.keys]),np.array([k.value for k in track.keys],dtype=np.float32)
def values(bank,t):
    ts,v=bank;k=np.clip(np.searchsorted(ts,t,side='right')-1,0,len(ts)-2)
    u=((t-ts[k])/(ts[k+1]-ts[k])).astype(np.float32)[:,None]
    return v[k]+(v[k+1]-v[k])*u
def unit(v):
    return v/np.linalg.norm(v,axis=-1)[:,None]
def angle(x,y):
    return np.degrees(2*np.arcsin(np.linalg.norm(x-y,axis=-1)/2))
def check(original,old):
    a=source_controls(original.read_bytes())
    need(a==json.loads(SOURCE.read_bytes()),'source binding')
    with tempfile.TemporaryDirectory() as td:
        new=Path(td)/'long_runway.nwgraph';new.write_bytes(apply(old.read_text()).encode())
        def reader(p):
            doc=cc.load_graph(p);root,=cc._reachable_shader_roots(doc);data,dispatch,usage=film.admit_film(doc,root)
            return data[3],film.FrameOracle(doc,root)
        historical,before=reader(old);scene,after=reader(new)
        shot,=scene.shots;need(len(historical.shots)==8 and shot.start_tick==0 and shot.end_tick==D,'wrong camera')
        t=np.arange(D+1,dtype=np.int64);q=(t+START)*5888//1875;phase=np.clip((q-(208<<16))/(16<<16),0,1)
        def spline(lane,x):return np.interp(x,*np.array(lane).T)
        xyz=np.stack([spline(l,phase) for l in a['campos7']],axis=-1);xyz*=np.array([-1/16,1/16,1/16])
        beat=(q/65536).astype(np.float32);pulse=spline(a['rumble'][0],(beat*2)%1)
        rx,ry,unused=[math.tau*spline(l,phase) for l in a['camrot7']]
        rx=rx+math.tau*pulse*a['rumble_gain'];rz=np.full_like(rx,a['roll']*math.tau)
        sx,cx,sy,cy,sz,cz=np.sin(rx),np.cos(rx),np.sin(ry),np.cos(ry),np.sin(rz),np.cos(rz)
        # Three rows of original InitEulerPI2, reflected once across Common X.
        i=np.stack([-cy*cz,cy*sz,-sy],axis=-1)
        j=np.stack([cx*sz-sx*sy*cz,cx*cz+sx*sy*sz,sx*cy],axis=-1)
        k=np.stack([-sx*sz-cx*sy*cz,-sx*cz+cx*sy*sz,cx*cy],axis=-1)
        p=values(rows(shot.position_track),t);z=values(rows(shot.target_track),t)
        fw=unit((z-p).astype(float));right=unit(np.cross(fw,np.array(shot.up)[None,:]));up=np.cross(right,fw)
        e=float(np.max(np.linalg.norm(xyz-p,axis=-1)));ang=[float(np.max(angle(v,w))) for v,w in ((i,right),(j,up),(k,fw))]
        need(e<.00002 and max(ang)<.022,'stock ray and source Euler camera disagree')
        need(max(abs(unused))>.008 and np.max(np.abs(pulse))>.88,'lost negative controls')
        need(np.max(angle(up,unit(np.cross(unit(np.cross(fw,[[0.,1.,0.]])),fw))))>28,'world-up impostor matches true rolled frame')
        samples=[]
        for t,x,y,pre,post in ((123456,880,640,4.5261036,2.12653),(247000,1060,640,3.0992148,5.22989),(50000,960,25,math.inf,math.inf)):
            box=(x,y,x+1,y+1);pc,dp,_=before.sample(t,box);nc,dn,_=after.sample(t,box)
            need((dp[0]==pre or abs(dp[0]-pre)<.00001) and (dn[0]==post or abs(dn[0]-post)<.001),'different CPU depth')
            if y==25:need(pc==nc==[0.,0.,0.,1.],'matte changed')
            else:need(np.linalg.norm(np.array(pc[:3])-nc[:3])>.008,'scoped camera made no observable change')
            samples.append([t,x,y,dp[0] if math.isfinite(dp[0]) else None,dn[0] if math.isfinite(dn[0]) else None])
        return dict(all_ticks=D+1,source_camera_shots=1,prior_proxy_shots=8,position_keys=len(shot.position_track.keys),
                    target_keys=len(shot.target_track.keys),max_eye_error=e,max_basis_errors_degrees=ang,fhd_cpu_depth=samples,
                    stage="camera geometry and numeric renderer controls; original complete-scene pixel parity not established")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('original',type=Path);p.add_argument('prior',type=Path);a=p.parse_args()
    print(json.dumps(check(a.original,a.prior),sort_keys=True,allow_nan=False))
