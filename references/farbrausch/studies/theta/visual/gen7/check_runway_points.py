"""Independent original-source and numerical checks for seven Gen7 light jobs (CPU only)."""
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
import numpy as np
VIS=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(VIS),str(VIS.parents[4]/'tools')]
from gen7 import runway_camera as cam, runway_points
import nw03_compiler as cc
import nw13_film as film

PIN='abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48'
PAGES='d21e4f79e9d9dd381502228ef04c0d3a819194b42ac00db7be820c18910df06f'
SPLINE='495462f7ad1a64da9b328bc2b9dfa58dc65f72830e70ccdb2ef7ae9fb957f224'
def need(b,why):
    if not b: raise ValueError(why)
def check(page,curve,prior,current):
    need(sha256(page).hexdigest()==PAGES and sha256(curve).hexdigest()==SPLINE,'wrong original visual blocks')
    off=lambda i:i-103000
    hd=lambda i:struct.unpack_from('<13I',page,off(i))
    words=lambda i:struct.unpack_from('<%dI'%(hd(i)[6]&255),page,off(i)+56)
    floats=lambda a:np.asarray(struct.unpack('<%df'%len(a),struct.pack('<%dI'%len(a),*a)))
    scene_ops=(105776,105848,105956,106040,106136,106244,106328,106452,106520,106592,106716,106796,
               106904,106968,107068,107128,107320,108068,108168,108292,108348,108448,108544,108752,
               108812,108904,108960,109576,110176)
    need(hd(109576)[0]==0xf0 and hd(110176)[0]==6 and page[off(110232):off(110243)]==b'generation7','not the original active viewport')
    def children(actor):
        x,y,w,p=hd(actor)[2:6]
        inputs=[i for i in scene_ops if (lambda a,b,c,q:q==p and b+1==y and max(x,a)<min(x+w,a+c))(*hd(i)[2:6])]
        return sorted(inputs,key=lambda i:hd(i)[2])
    def walk(i):
        code=hd(i)[0]
        if code==0xc4:return [i]
        if code==0xc2:
            need(i==108448 and words(i)[9]==4,'wrong source light copy count')
            return [q for _ in range(4) for child in children(i) for q in walk(child)]
        if code in (0xc1,0xc3,0xf0,6):return [q for child in children(i) for q in walk(child)]
        need(0x80<=code<=0xbc,'unexpected source scene leaf')
        return []
    order=walk(110176);need(order==[108068,106968,108544,108348,108348,108348,108348],'wrong connected source order')
    need(hd(108960)[10]==15 and hd(108544)[10]==3 and hd(108812)[10]==hd(108448)[10]==0,'wrong animation owner')
    # The two visual VM expressions are bound by the exact original block hash.
    # Root Y: KV_TRANS -. (echo2(beat/2) + .3*echo2(beat/2+.5)) (multiplying 1).
    # At light 108544 the three-lane position is set by campos7(local phase).
    p=28
    for axis in range(3):
        n,res=struct.unpack_from('<2I',curve,p);p+=8
        arr=np.array(list(struct.iter_unpack('<ff',curve[p:p+8*n])));p+=8*n
        if axis==1: echo=arr
    need(p==len(curve),'wrong spline length')
    ts=np.arange(cam.D+1);q=(ts+cam.START)*5888//1875
    half=(q/65536).astype(np.float32)*.5
    xs,ys=echo.T;dy=-(np.interp(half%1,xs,ys)+.3*np.interp((half+.5)%1,xs,ys))/16
    phase=np.clip((q-(208<<16))/(16<<16),0,1)
    campos=json.loads(cam.SOURCE.read_text())['campos7']
    camera=np.stack([np.interp(phase,*np.array(lane).T) for lane in campos],axis=1)
    def admit(path):
        d=cc.load_graph(path);root,=cc._reachable_shader_roots(d)
        return root,film.FrameOracle(d,root)
    base,old=admit(prior);head,new=admit(current)
    need(len(new.scene.objects)==40 and len(new.scene.lights)==7 and new.settings['rendering']['shadows'] is True,'wrong actual receiver policy')
    bounds=film.admit_film(cc.load_graph(current),head)[0][2]
    halfturn=floats(words(108812));step=floats(words(108448)[:9])
    need(np.array_equal(halfturn[:6],[1,1,1,.25,0,0]) and np.array_equal(step[:8],[1,1,1,0,0,0,0,0]),'unexpected nested transform')
    selected=[];max_error=0.;closest=(float('inf'),None,None)
    for j,(offset,(name,lamp)) in enumerate(zip(order,new.scene.lights.items(),strict=True)):
        word=words(offset);pos=np.broadcast_to(floats(word[3:6]),(len(ts),3)).copy()
        if j<2:pos=pos[:,(0,2,1)]*[1,-1,1]+halfturn[6:]
        if j==2:pos=camera.copy()
        if j>=3:pos[:,2]+=(j-3)*step[8]
        pos=pos*[-1,1,1]/16;pos[:,1]+=dy
        keys=lamp.position_track.keys
        obs=np.stack([np.interp(ts,[k.tick for k in keys],[k.value[c] for k in keys]) for c in range(3)],axis=1)
        err=float(np.max(np.abs(obs-pos)));max_error=max(max_error,err)
        gain,radius=floats(word[9:]);rgb=tuple((word[8]>>k&255)/255 for k in (16,8,0))
        need(np.allclose(lamp.color,rgb,rtol=0,atol=5e-8) and lamp.range==radius/16 and lamp.intensity==gain,'wrong source color, radius, or gain')
        need((word[6],word[7])==((0 if j==2 else 2),0),'unknown source shadow or light type')
        if j!=2:continue
        for n,(lo,hi) in zip(new.scene.objects,film._swept_candidate_bounds(new.scene,bounds,new.settings['rendering']['epsilon']),strict=True):
            ds=np.linalg.norm(np.maximum(0,np.maximum(lo-obs,obs-hi)),axis=1)
            t=int(ds.argmin());cand=(float(ds[t]),n,t)
            if cand[0]<closest[0]:closest=cand
        need(closest[0]-lamp.range>.05 and closest[1]=='bracket_1_01','unshadowed light can reach a current receiver')
    need(max_error<.000008,'source position drift including complete root and local clock')
    for t,x,y in [(123456,880,640),(220000,960,750),(123456,960,540),(80000,100,10)]:
        aa,ad,_=old.sample(t,(x,y,x+1,y+1));bb,bd,_=new.sample(t,(x,y,x+1,y+1))
        need(ad==bd,'lights changed depth')
        if (x,y) in ((880,640),(960,750)):need(max(abs(v-w) for v,w in zip(aa,bb))>.025,'no illuminated positive')
        else:need(aa==bb,'sky or matte changed')
        selected.append([t,x,y,list(aa[:3]),list(bb[:3])])
    return dict(sources=order,ticks=len(ts),lights=len(new.scene.lights),max_error=max_error,
                nearest_unshadowed_receiver=closest,shadowless_radius=4.125/16,controls=selected)
if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prior',type=Path);parser.add_argument('candidate',type=Path)
    g=parser.add_mutually_exclusive_group(required=True)
    g.add_argument('--original',type=Path);g.add_argument('--visual-blocks',nargs=2,type=Path,metavar=('PAGE','ECHO'))
    args=parser.parse_args()
    if args.original:
        # Only read geometry/spline slices from the caller's own source.
        fp=args.original.open('rb')
        with fp:
            fp.seek(103000);page=fp.read(7301);fp.seek(251388);curve=fp.read(196)
    else:page,curve=(p.read_bytes() for p in args.visual_blocks)
    print(json.dumps(check(page,curve,args.prior,args.candidate),sort_keys=True,allow_nan=False))
