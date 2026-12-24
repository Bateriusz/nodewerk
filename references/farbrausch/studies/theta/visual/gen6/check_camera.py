"""Optional exhaustive check against independent cubic and rotated-basis evaluation."""
from pathlib import Path
import argparse
import json
import math
import struct
import numpy as np
from orbital_camera import ASSET, START, DURATION, controls, need
def all_ticks(raw, fields):
    controls(raw)  # pin the genuine direct viewport and all connected stores
    def load_lanes(pos):
        n=struct.unpack_from('<I',raw,pos+16)[0];p=pos+20+((n+3)&~3);out=[]
        for _ in range(3):
            n,zero=struct.unpack_from('<II',raw,p);need(zero==0,'bad key header')
            a=np.array(list(struct.iter_unpack('<ff',raw[p+8:p+8+8*n])))
            out.append((a[:,0],a[:,1]));p+=8+8*n
        return out
    def cubic(keys,t):
        x,y=keys;k=np.clip(np.searchsorted(x,t,side='right')-1,0,len(x)-2)
        lo=np.maximum(k-1,0);hi=np.minimum(k+2,len(x)-1)
        w=x[k+1]-x[k];u=np.clip((t-x[k])/w,0,1)
        m0=w*(y[k+1]-y[lo])/(x[k+1]-x[lo]);m1=w*(y[hi]-y[k])/(x[hi]-x[k])
        return (2*u**3-3*u*u+1)*y[k]+(u**3-2*u*u+u)*m0+(-2*u**3+3*u*u)*y[k+1]+(u**3-u*u)*m1
    pos=load_lanes(253296);rot=load_lanes(253124)
    lanes=[fields[name]['keys'] for name in ('position_track','target_track')]
    knots=np.array([k['tick'] for k in lanes[0]])
    need(np.array_equal(knots,np.array([k['tick'] for k in lanes[1]])) and
         knots[0]==0 and knots[-1]==DURATION and np.all(knots[1:]>knots[:-1]),'bad key span')
    data=[np.array([k['value'] for k in z],dtype=np.float32) for z in lanes]
    wp=wa=0.; count=0
    for start in range(0,DURATION+1,32768):
        tick=np.arange(start,min(start+32768,DURATION+1),dtype=np.int64)
        phase=np.clip((((tick+START)*5888//1875)-(160<<16))/(48<<16),0,1)
        x,y,z=(cubic(c,phase) for c in pos);rx,ry,rz=(math.tau*cubic(c,phase) for c in rot)
        need(np.all(rz==0),'unrepresentable optical roll')
        eye=np.column_stack((-x,y,z))/16
        ray=np.column_stack((-np.sin(ry)*np.cos(rx),-np.sin(rx),np.cos(ry)*np.cos(rx)))
        k=np.clip(np.searchsorted(knots,tick,side='right')-1,0,len(knots)-2)
        u=((tick-knots[k])/(knots[k+1]-knots[k])).astype(np.float32)[:,None]
        e,a=[v[k]+(v[k+1]-v[k])*u for v in data]
        d=(a-e).astype(float);d/=np.linalg.norm(d,axis=1)[:,None]
        wp=max(wp,float(np.max(np.linalg.norm(e-eye,axis=1))))
        chords=np.linalg.norm(ray-d,axis=1);wa=max(wa,math.degrees(2*math.asin(float(np.max(chords))/2)))
        count+=len(tick)
    need(count==DURATION+1 and wp<1/1024 and wa<.022,'outside pose tolerance')
    return {'samples_including_guard':count,'paired_knots':len(knots),'max_eye_world':wp,'max_angle_deg':wa}
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);a=p.parse_args()
    print(json.dumps(all_ticks(a.source.read_bytes(),json.loads(ASSET.read_text())),sort_keys=True))
