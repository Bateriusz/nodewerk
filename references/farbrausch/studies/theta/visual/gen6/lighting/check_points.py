"""Re-evaluate complete source motion, real receiver exclusion, and ordinary FHD CPU pixels."""
from pathlib import Path
import argparse
import json
import math
import tempfile
from unittest.mock import patch
import orbital_lights
import numpy as np
from orbital_lights import START,DURATION,SOURCE,apply,curves,derive,need,floats,parameters
import nw13_film as film
import nw03_compiler as cc

def admission(p):
    d=cc.load_graph(p);root,=cc._reachable_shader_roots(d)
    return d,root,film.admit_film(d,root)
def sphere_gap(box,lo,hi):
    return math.sqrt(sum(max(0,a-h,l-b)**2 for a,b,l,h in zip(*box,lo,hi,strict=True)))
def check_checkout(receiver):
    # Exercise the actual staged receiver, without a renderer or private originals.
    raw=SOURCE.read_text(encoding="utf-8").encode("utf-8");need(raw.count(b"\n")==1 and raw.endswith(b"\n"),"wrong canonical record")
    text=receiver.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as td:
        asset=Path(td)/"checkout.json"
        with patch.object(orbital_lights,"SOURCE",asset):
            out=[]
            for record in (raw,raw[:-1]+b"\r\n"):
                asset.write_bytes(record);out.append(apply(text))
            need(out[0]==out[1],"Windows checkout changes staged receiver")
            for bad in (raw[:-1],raw+b"\n",raw[:-1]+b"\r\r\n",raw[:10]+b"\r\n"+raw[10:],raw.replace(b"1.0",b"1.1",1)):
                asset.write_bytes(bad)
                try:apply(text)
                except ValueError:pass
                else:raise ValueError("altered or mixed record accepted")
    return "two checkout forms identical, five altered records refused"


def check(original,receiver):
    check_checkout(receiver)
    actual=json.loads(SOURCE.read_bytes());need(actual==derive(original),'detached from actual source')
    raw=original.read_bytes();pt=actual['points'];echo=curves(original)['echo2']
    ticks=np.asarray([r[0] for r in actual['y_offset_keys']]);need(ticks[0]==0 and ticks[-1]==DURATION and min(np.diff(ticks))==1,'key domain')
    source_t=np.arange(DURATION+1,dtype=np.int64)
    outer=((source_t+START)*5888//1875/65536).astype(np.float32)
    xs,ys=np.array(echo).T
    e1=np.interp((outer*.5)%1,xs,ys);e2=np.interp((outer*.5+.5)%1,xs,ys)
    delta=-(e1+.3*e2)*.3/16
    # A different evaluation: compose original parent homogeneous matrices and
    # local translations in double, independently of the scalar writer above.
    angle=math.tau*floats(parameters(raw,103980,0xc3)[2])[4];c,s=math.cos(angle),math.sin(angle)
    rot=np.array([[c,0,s],[0,1,0],[-s,0,c]])
    t=np.array(floats(parameters(raw,103980,0xc3)[2])[6:])
    inner=np.array(floats(parameters(raw,102888,0xc3)[2])[6:])
    with tempfile.TemporaryDirectory() as td:
        old=receiver.read_text();new=apply(old);p=Path(td)/'orbital_transit.nwgraph';p.write_text(new)
        d,root,(data,dispatch,usage)=admission(p);_,_,bounds,scene,settings,_=data
        old_d,old_root,_=admission(receiver)
        old_player=film.FrameOracle(old_d,old_root);player=film.FrameOracle(d,root)
        max_err=0.; light_ids=[r['id'] for r in pt]
        need(set(scene.lights)==set(light_ids) and usage['peak_lights']==5,'actual point roster')
        for r in pt:
            o=r['occurrence'];lamp=scene.lights[r['id']];q=np.asarray(floats(parameters(raw,o,0xc4)[2][3:6]))
            if o==99348:q=q+inner
            if o in (99348,102728):q=t+rot@q
            q=q*np.array([-1,1,1])/16
            ks=lamp.position_track.keys;need(len(ks)==len(ticks) and all(k.tick==u for k,u in zip(ks,ticks,strict=True)),'actual key domain')
            ey=np.interp(source_t,ticks,[k.value[1] for k in ks])
            max_err=max(max_err,float(np.max(abs(ey-q[1]-delta))),max(abs(k.value[0]-q[0]) for k in ks),max(abs(k.value[2]-q[2]) for k in ks))
        need(max_err<.000005 and -min(delta)>.0035,'motion differs from source or was removed')
        shadow,=[z for z in pt if z['shadow']];lamp=scene.lights[shadow['id']]
        ks=np.array([k.value for k in lamp.position_track.keys]);box=(ks.min(axis=0)-1e-5,ks.max(axis=0)+1e-5)
        objects=list(scene.objects);swept=list(film._swept_candidate_bounds(scene,bounds,settings['rendering']['epsilon']))
        margin,name=min((sphere_gap(box,lo,hi)-lamp.range,n) for n,(lo,hi) in zip(objects,swept,strict=True))
        need(name=='platform' and margin>1.55,'shadowed light can reach a current receiver')
        need(sphere_gap(box,*box)==0 and sphere_gap(box,*box)-lamp.range<0,'intersection negative inactive')
        for t,x,y,pre,post in ((265000,960,540,.05007145,.02939127),(800000,500,800,.08277836,.02937922),(265000,800,90,0,0)):
            for oracle,want in [(old_player,pre),(player,post)]:
                rgba=oracle.render_crop(t,(x,y,x+1,y+1));need(abs(rgba[0]-want)<1e-7 and rgba[3]==1,'unexpected FHD control')
        try:apply(new)
        except ValueError:pass
        else:raise ValueError('accepted changed receiver')
        return dict(authored_lights=light_ids,per_point_keys=len(ticks),ticks_including_guard=DURATION+1,source_max_world_error=max_err,
                    swept_receiver_count=len(objects),nonparticipating_shadow_owner=shadow['id'],minimum_range_margin=margin,
                    fhd_receiver_nearest=name,working_graph_bytes=len(new.encode()),source_stage='ordinary Common FHD input only')
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('original',type=Path);p.add_argument('camera_peer',type=Path);a=p.parse_args()
    print(json.dumps(check(a.original,a.camera_peer),sort_keys=True))
