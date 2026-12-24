"""Recover the live Gen12 additive floor material and evaluate its unwrapped UV0/tint."""
from pathlib import Path
import argparse
import hashlib
import json
import math
import struct
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from floor_torus import ASSET,PIN,ROOT,derive,floats,parameters,require,string,geometry
from gen12_camera import F,sample

MATERIAL=HERE/'gen12-floor.material.json'
# Actual original argument class/destination, not the nearby disconnected boxes.
G=(2,15,0,None,())
COLOR=(0xbf,28,0,None,((24,0,0,F(.3),((21,0,0,None,((24,0,0,1.,(G,)),)),)),))
UV=(0x91,40,0,None,(G,))


def source(project):
    raw=Path(project).read_bytes()
    require(hashlib.sha256(raw).hexdigest()==PIN,'expected final 1.01')
    name,links,w=parameters(raw,217472,0xd0)
    require(name=='mat.BWSquareWaveFB2' and links==['tex.BWSquareWave']+['']*6 and
            (w[0],w[4],w[9],w[11],w[23],w[28],w[48])==(0x2200,0x2003,0x10,0x40,0,0xff270700,1)
            and floats(w[34:43])==[1,1,1,0,0,0,0,0,0],'changed direct material')
    require(parameters(raw,210540,0x96)[1:]==([name],(0,0)) and parameters(raw,213488,0xd2)[1:]==([name],())
            and parameters(raw,213324,6)[0]=='floortorus' and struct.unpack_from('<3I',raw,249620)==(1806,448<<16,512<<16),
            'wrong mesh/MatHack/event owner')
    def edge(c,p):
        x,y,w,k=struct.unpack_from('<4I',raw,c+8);a,b,v,l=struct.unpack_from('<4I',raw,p+8)
        return k==l==24 and y+1==b and max(x,a)<min(x+w,a+v)
    require(all(edge(c,p) for c,p in ((210540,212760),(212760,212864),(212864,213324),(213324,214364),
                    (213488,214364),(214364,214420),(214420,216080),(216080,218336),(218336,218784))),
            'disconnected renderer animation branch')
    h=struct.unpack_from('<13I',raw,217472);require(h[10]==9,'wrong material expression count')
    p=217472+52
    for _ in range(1+len(links)):_,p=string(raw,p)
    p+=len(w)*4
    boxes={}
    for _ in range(h[10]):
        x,y,width,op,arg,kind,auto,zero=struct.unpack_from('<8I',raw,p);p+=32
        require(zero==0 and kind in (0,3,5) and (x,y) not in boxes,'unknown VM box')
        v=None
        if kind==3:v,=struct.unpack_from('<f',raw,p);p+=4
        boxes[x,y]=width,op,arg,auto,v
    def tree(x,y):
        width,op,arg,auto,v=boxes[x,y]
        return op,arg,auto,v,tuple(tree(a,b) for a,b in sorted(boxes) if b+1==y and max(x,a)<min(x+width,a+boxes[a,b][0]))
    require(tree(15,3)==UV and tree(9,9)==COLOR,'wrong source clock/channel/input ancestry')
    return dict(format='theta.floor-material/1',source_material=name,beat_interval=[448,512],tick_rate=48000,
        beat_q16_ratio=[5888,1875],uv0=dict(matrix='SRT1',translate_u='global_beat_f32',wrap=True,sampling='anisotropic'),
        rgba=dict(phase='frac(global_beat_f32)',gain=COLOR[4][0][3],quantizer='clamp_trunc_byte_255'),
        rgb='tex0_times_color0',depth='test_no_write',blend='one_plus_one')


def at(model,tick):
    require(type(tick)==int and sample(448)<=tick<sample(512),'motion outside source event')
    n,d=model['beat_q16_ratio']
    g=F((tick*n//d)/65536);tint=int(F(F(F(g%1)*model['rgba']['gain'])*255))
    return dict(uv0_srt=[1,1,1,0,0,0,g,0,0],color0_rgba8=[tint]*4)


def check(project,model):
    g,img=derive(Path(project))
    require(g==json.loads(ASSET.read_text()),'previous floor asset mismatch')
    cooked=geometry.read(g);mesh,_=geometry.prepare_part(cooked.parts[0])
    # Post-vertex UV transformation (before wrapping) at triangle 0's 0..2
    # diagonal. The sample is well inside plateaux, not a reconstruction of
    # aniso screen filtering, derivatives, a render, or the framebuffer.
    row=mesh.faces[0]; require(len(row.corners)==4,'wrong first torus quad')
    def chart(t,frequency=0.75):
        v=at(model,t);u0,v0,_=row.uv[0];u1,v1,_=row.uv[2]
        s=v['uv0_srt'][6]; xa,xb=F(u0+s),F(u1+s)
        u=F(xa+F(frequency*F(xb-xa)));y=F(v0+F(frequency*F(v1-v0)))
        x0,y0=math.floor((u%1)*512),math.floor((y%1)*512)
        inside=lambda x,y:any(all(abs(v-512*c)<=512*h for v,c,h in zip((x,y),r[:2],r[4:6])) for r in img['branches'][0]['rectangles'])
        footprint={inside(x0+i,y0+j) for i in (-2,0,2) for j in (-2,0,2)}
        require(len(footprint)==1,'selected texture witness touches uncertain filter edge')
        return v['color0_rgba8'][0],x0,y0,footprint.pop()
    actual=[chart(i) for i in (9396522,9401739,9406956,9412173)]
    require(actual==[(19,25,411,True),(38,153,411,False),(57,281,411,True),(76,409,411,False)],
        'source colour or unwrapped square wave differs')
    require(at(model,9412174)['color0_rgba8']==[0]*4,'wrong per-beat reset')
    return actual


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('--tick',type=int)
    p.add_argument('--write',type=Path);o=p.parse_args();m=source(o.source);controls=check(o.source,m)
    if o.write:
        with o.write.open('x') as out: json.dump(m,out,indent=2,allow_nan=False);out.write('\n')
    else: require(json.loads(MATERIAL.read_text())==m,'editable material differs')
    print(json.dumps(at(m,o.tick) if o.tick is not None else controls))
