"""Reconstruct the original 85-cube rig; no invented display material or frames."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from floor_torus import PIN, floats, parameters, require, string
from gen12_camera import F, sample, spline
import nw06_retained as retained
import nw06_retained_mesh as mesh
import nw06_retained_scalar_curve as curve

RIG=HERE/'gen12-grid-ring.rig.json'
IDENT=[1,1,1,0,0,0,0,0,0]
GEOMETRY=((207972,0x81),(208136,0x88),(208736,0x96),(209220,0xc3),(210340,0xc1),
          (211688,0xc3),(213228,0xc2),(214140,0xc3),(214364,0xc1),(215036,0xf0))


def ancestry(raw,off,root):
    h=struct.unpack_from('<13I',raw,off)
    _,_,w=parameters(raw,off,0xc3); p=off+56+len(w)*4
    boxes={}
    for _ in range(h[10]):
        x,y,width,opcode,arg,kind,auto,zero=struct.unpack_from('<8I',raw,p);p+=32
        require(zero==0 and kind in (0,3,4,5),'unknown expression payload')
        val=None
        if kind==3: val,=struct.unpack_from('<f',raw,p);p+=4
        if kind==4: val,p=string(raw,p)
        require((x,y) not in boxes,'duplicate expression coordinate')
        boxes[x,y]=width,opcode,arg,auto,val
    def tree(x,y):
        width,opcode,arg,auto,val=boxes[x,y]
        return (opcode,arg,auto,val,tuple(tree(a,b) for a,b in sorted(boxes)
                if b+1==y and max(x,a)<min(x+width,a+boxes[a,b][0])))
    return tree(*root)


def source(raw):
    require(len(raw)==1276504 and hashlib.sha256(raw).hexdigest()==PIN,'wrong source revision')
    headers=[struct.unpack_from('<13I',raw,o) for o,code in GEOMETRY]
    require(all(h[0]==code and h[5]==24 and not h[8] for h,(_,code) in zip(headers,GEOMETRY)),
            'changed scene operator')
    require(all(a[3]+1==b[3] and max(a[2],b[2])<min(a[2]+a[4],b[2]+b[4]) for a,b in zip(headers,headers[1:])),
            'disconnected grid/1815 direct scene')
    require(struct.unpack_from('<3I',raw,243652)==(1830,512<<16,592<<16) and
            parameters(raw,218856,6)[0]=='generation12ende','wrong direct viewport interval')
    edge=(215036,217284,218392,218856)
    for a,b in zip(edge,edge[1:]):
        x,y,w,q=struct.unpack_from('<4I',raw,a+8);i,j,m,s=struct.unpack_from('<4I',raw,b+8)
        require(q==s==24 and j==y+1 and max(x,i)<min(x+w,i+m),'wrong 1815 output')
    _,_,cube=parameters(raw,207972,0x81); _,_,scale=parameters(raw,208136,0x88)
    require(cube[:4]==(1,1,1,11) and floats(cube[4:])==IDENT and
            scale[0]==0 and floats(scale[1:])==[2,2,2,0,0,0,0,0,0],'unexpected source unit cube')
    name,targets,mat=parameters(raw,181816,0xd0)
    require(name=='mat.grid' and parameters(raw,208736,0x96)[1:]==([name],(0,0)) and
            targets==['tex.grid','','','','','','tex.griddark'] and
            parameters(raw,181388,2)[0]==targets[0] and parameters(raw,175660,2)[0]==targets[-1] and
            mat[0]==0 and mat[4]==0x1002 and mat[11]==0x10 and mat[28]==0xff6d6d6d and mat[48]==15,
            'do not flatten the original multi-pass receiver into a gray or emissive cube')

    def op(code,*kids,arg=0,auto=0,val=None): return (code,arg,auto,val,kids)
    B=op(2,arg=15)   # frame/global beat; detached input registered on each page is NOT connected
    def times(v,a):return op(24,v,val=F(a))
    def plus(v,b):return op(24,v,val=F(b),auto=1)
    r=ancestry(raw,209220,(1,3)); y=ancestry(raw,211688,(10,11)); a=ancestry(raw,214140,(1,3))
    require(r==op(0x94,times(B,.25),arg=3) and a==op(0x92,times(B,.004),arg=3),'wrong turn clocks/lane')
    expected=op(0x19,op(0x15,plus(times(B,1),1)),val='cubehuepf')
    require(y==op(0x92,plus(times(expected,.707106),.5),arg=6),'changed cubehuepf source')
    inner,anchor,outer=(floats(parameters(raw,o,0xc3)[2]) for o in (209220,211688,214140))
    m=parameters(raw,213228,0xc2)[2]; mul=floats(m[:9])
    require(inner==[1,1,1,0,0,F(-.002),0,0,0] and anchor==[1,1,1,0,0,0,0,0,F(-75.295)]
            and mul==[1,1,1,0,0.011999998241662979,0,0,0,0] and m[9:]==(85,)
            and outer==[1,1,1,0,0,0,0,F(-11.11),0],'unexpected source placement')
    xyz=spline(raw,259200,'cubehuepf',0,3)
    require(xyz[0]==xyz[2]==[[0,0],[1,0]] and xyz[1]==[[0,0],[.693359375,F(.9000000953674316)],[1,0]],
            'wrong source spline')
    return dict(format='theta-direct-grid-ring/1',source_material=name,source_pass=0,
                camera='viewport_1815',interval=[512,592],cube_flags=cube[3],source_scale=2,
                copy_count=m[9],copy_y_turn=mul[4],radial_z=anchor[8],group_y=outer[7],
                spin_z_turn_per_beat=r[4][0][3],orbit_y_turn_per_beat=a[4][0][3],
                jump_y=dict(keys=xyz[1],gain=y[4][0][4][0][3],bias=y[4][0][3],phase_offset=1))


def channels(r,tick):
    require(type(tick) is int and sample(512)<=tick<sample(592),'only direct Gen12')
    beat=F((tick*5888//1875)/65536); j=r['jump_y']; phase=F(beat+j['phase_offset'])%1
    jump=F(j['bias']+F(j['gain']*curve.evaluate(curve.read(j['keys'],-1,1,'cubehuepf'),phase)))
    return F(beat*r['spin_z_turn_per_beat']),jump,F(beat*r['orbit_y_turn_per_beat'])


def assembly(r,tick):
    """Ordinary assembly@2 in 1:16 source axes; mirror X only at Common projection."""
    roll,jump,yaw=channels(r,tick)
    def step(v):return dict(op='position_srt',mask=0,srt=v)
    p=[dict(prototype=1,material=1,source_pass=0,steps=[
        step([1,1,1,0,0,roll%1,0,jump/16,r['radial_z']/16]),
        step([1,1,1,0,F(i*r['copy_y_turn'])%1,0,0,0,0]),
        step([1,1,1,0,yaw%1,0,0,r['group_y']/16,0])]) for i in range(r['copy_count'])]
    # An additional position scale must not inadvertently rescale the source UV0 charts.
    return dict(version=2,prototypes=[dict(id=1,kind='box',flags=r['cube_flags'],tessellation=[1,1,1],srt=IDENT)],
                placements=[dict(row,steps=[step([r['source_scale']/16]*3+[0]*6),*row['steps']]) for row in p],transform=IDENT)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path)
    p.add_argument('--snapshot',type=int,metavar='ABSOLUTE_TICK');p.add_argument('--out',type=Path)
    a=p.parse_args();r=source(a.source.read_bytes())
    require(json.loads(RIG.read_text())==r,'checked-in authored rig drifted')
    if a.snapshot is not None:
        require(a.out is not None,'--snapshot needs --out');asset=assembly(r,a.snapshot)
        require(len(mesh.assembly_faces(retained.assembly(asset,version=2)))==510,'wrong real recipe closure')
        with a.out.open('x') as out: json.dump(asset,out,separators=(',',':'),allow_nan=False);out.write('\n')
    else:
        require(a.out is None,'--out only with --snapshot')
        from landmarks import check
        print(json.dumps(check(r),sort_keys=True))

if __name__=='__main__':main()
