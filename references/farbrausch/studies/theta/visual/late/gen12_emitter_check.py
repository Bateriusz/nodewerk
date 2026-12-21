"""Offline stock camera-ray controls and a separate per-sample source replay (optional NumPy)."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import numpy as np
from gen12_camera import PIN,compiler,require,sample,spline
import nw13_film as film

def replay(raw,doc):
    require(hashlib.sha256(raw).hexdigest()==PIN,"wrong original")
    scene=json.loads(doc.nodes["film"].params["scene"][0])
    rows=scene["objects"];duration=sample(513)-sample(512)
    require(len(rows)==178 and scene["duration_ticks"]==duration,"wrong reconstructed extent")
    def channel(keys,t):
        # Original scalar source's written grouping. Deliberately do not use
        # the generator's pregathered Horner coefficients or its saved offsets.
        a=np.array(keys,dtype=np.float32);ix=np.clip(np.searchsorted(a[:,0],t,side="right")-1,0,len(a)-2)
        u=a[ix];v=a[ix+1];before=a[np.maximum(0,ix-1)];after=a[np.minimum(len(a)-1,ix+2)]
        w=v[:,0]-u[:,0];frac=(np.clip(t,a[0,0],a[-1,0])-u[:,0])/w
        diff=v[:,1]-u[:,1]
        d0=np.where(ix==0,diff,w*(v[:,1]-before[:,1])/(v[:,0]-before[:,0]))
        d1=np.where(ix==len(a)-2,diff,w*(after[:,1]-u[:,1])/(after[:,0]-u[:,0]))
        out=(((d0+d1-2*diff)*frac+3*diff-2*d0-d1)*frac+d0)*frac+u[:,1]
        return np.where(t>=a[-1,0],a[-1,1],np.where(t<=a[0,0],a[0,1],out))
    t=np.arange(duration);clock=((t+sample(512))*5888//1875).astype(np.float32)/np.float32(65536)
    lane=spline(raw,259660,"juggle",0,3)[0]
    anim=np.remainder(clock*np.float32(.01)+channel(lane,np.remainder(clock,1)),1)
    path=spline(raw,259472,"arrowparticles",0,3)
    # Independent advance: generate a single stream of 32-bit LCG words,
    # combine low halves, then consume windows from the sequence, not from
    # mutable emitter objects.
    words=[];v=0
    for _ in range(16000):
        v=(214013*v+2531011)&0xffffffff
        words.append(v)
    rnd=np.array([(((a>>10 & 0x3fff)<<16)|(b>>10&65535)) / 2**30
                  for a,b in zip(words[::2],words[1::2])],dtype=np.float32)
    ptr=4;maxpos=maxyaw=maxmove=maxduplicate=0
    max_entry=None
    for i,row in enumerate(rows):
        shift=(rnd[ptr:ptr+3]*2-1)*np.array([.5,4.025,.5],dtype=np.float32);ptr+=3
        while True:
            speed=rnd[ptr:ptr+3]*2-1;ptr+=3
            if np.dot(speed,speed)<=1:break
        ptr+=7
        f=np.remainder(anim+np.float32(i/178),1)
        p=np.column_stack([channel(k,f) for k in path])
        d=np.column_stack([channel(k,f+np.float32(.01)) for k in path])-p
        tiny=np.sum(d*d,axis=1)<=np.float32(1e-20);d[tiny]=[1,0,0]
        yaw=-np.degrees(np.arctan2(d[:,0].astype(float),d[:,2].astype(float)))
        world=(p+shift+shift)*np.array([-1/16,1/16,1/16],dtype=np.float32)
        def interp(lane):
            times=[k["tick"] for k in lane["keys"]];val=np.array([k["value"] for k in lane["keys"]])
            return np.column_stack([np.interp(t,times,x) for x in val.T])
        require(row["id"]==f"arrow_{i:03d}" and [q["channel"] for q in row["tracks"]]==["transform.position","transform.rotation"],"owner/order")
        pos,rot=map(interp,row["tracks"])
        maxpos=max(maxpos,float(np.linalg.norm(pos-world,axis=1).max()))
        turn=np.abs((rot[:,1]-yaw+180)%360-180)
        if turn.max()>maxyaw:max_entry=(i,int(turn.argmax()))
        maxyaw=max(maxyaw,float(turn.max()))
        maxmove=max(maxmove,float(np.linalg.norm(world-world[0,:],axis=1).max()))
        maxduplicate=max(maxduplicate,float(np.linalg.norm(shift)/16))
    print("poses",len(rows)*duration,"max_world",maxpos,"max_yaw_degrees",maxyaw,max_entry,
          "frozen_error",maxmove,"single_jitter_error",maxduplicate)
    require(maxpos<.00035 and maxyaw<.75 and maxmove>.39 and maxduplicate>.25,"motion error or negative controls")
    return maxpos,maxyaw,maxmove,maxduplicate


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("project",type=Path);cli.add_argument("graph",type=Path)
    args=cli.parse_args()
    data=args.graph.read_bytes()
    require(len(data)==687494 and hashlib.sha256(data).hexdigest()=="3073afae27739a1ef4433d6f62469a3a217389788442cdb89767be8dd5ab9f8a",
            "expected the exact generated first-beat graph")
    doc=compiler.load_graph(args.graph)
    replay(args.project.read_bytes(),doc)
    root,=compiler._reachable_shader_roots(doc);oracle=film.FrameOracle(doc,root)
    for x,y in [(27,542),(29,501),(83,505),(82,471),(106,443)]:
        rgba,depth,_=oracle.sample(0,(x,y,x+1,y+1));require(rgba[0]>1 and 5<depth[0]<6,"missing original Arrow coverage")
    rgba,depth,_=oracle.sample(0,(960,16,961,17));require(max(rgba[:3])<.15 and math.isinf(depth[0]),"background control")
