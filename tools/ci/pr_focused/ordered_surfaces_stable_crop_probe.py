"""Freeze source-order 3x3 crop coordinates before native pixel comparisons.

This is geometry-only preregistration. The final bounded post-VS/clip/snap
interval certificate must be regenerated against the integrated shader and
the observed native buffers; these nominal coordinates are not GPU evidence.
"""
from pathlib import Path
from hashlib import sha256
import json
import math
import struct
import sys

root, graph, output = (Path(x).resolve() for x in sys.argv[1:])
sys.path.insert(0,str(root/'tools'))
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_motion as motion
import nw06_retained_prototype as prototype

def f32(x):return struct.unpack('<f',struct.pack('<f',x))[0]
def add(a,b):return tuple(x+y for x,y in zip(a,b))
def scale(a,s):return tuple(x*s for x in a)
def rotate(p,m):return tuple(sum(p[k]*m[k][j] for k in range(3)) for j in range(3))
def euler(t):
    sx,sy,sz=[math.sin(x*math.tau) for x in t]
    cx,cy,cz=[math.cos(x*math.tau) for x in t]
    return ((cy*cz,cy*sz,-sy),(-cx*sz+sx*sy*cz,cx*cz+sx*sy*sz,sx*cy),
            (sx*sz+cx*sy*cz,-sx*cz+cx*sy*sz,cx*cy))
def multiply(a,b):return tuple(rotate(row,b) for row in a)

scene=retained.read(compiler.load_graph(graph))
viewport_x,viewport_y,viewport_w,viewport_h=scene.viewport
assert (scene.width,scene.height)==(1920,1080)
assert scene.viewport==(240,0,1440,1080)
assert len(scene.camera['keys'])==2 and all(k['zoom']==1 for k in scene.camera['keys'])
vertices=[prototype.evaluate(p) for p in scene.prototypes]
ticks=(0,38260,250434,292174,302608,333912)
report=[]
for tick in ticks:
    _,u=motion.phase_value(scene.model_transform[0]['clock'],tick,scene.duration)
    k0,k1=scene.camera['keys']
    eye=tuple(a+u*(b-a) for a,b in zip(k0['position'],k1['position']))
    turns=tuple(a+u*(b-a) for a,b in zip(k0['rotation_turns'],k1['rotation_turns']))
    common=motion.evaluate(scene.scene_translation,tick,scene.duration)[2]
    for _,_,translation in common:eye=tuple(x-y for x,y in zip(eye,translation))
    camera=euler(turns)
    camera=tuple(zip(*camera))
    near,far=scene.camera['near'],scene.camera['far']
    a,b=far/(far-near),near*far/(far-near)
    def project(p):
        v=rotate(tuple(x-y for x,y in zip(p,eye)),camera)
        if not near<v[2]<far:return None
        depth=a-b/v[2]
        if not 0<depth<1:return None
        return (viewport_x+viewport_w*.5*(1+v[0]/v[2]),
                viewport_y+viewport_h*.5*(1-v[1]*scene.aspect[0]/scene.aspect[1]/v[2]),depth)
    def model(p,index):
        for s,t,d in motion.evaluate(scene.surface_models[index],tick,scene.duration)[2]:
            p=add(rotate(tuple(x*y for x,y in zip(p,s)),euler(t)),d)
        return p
    def triangles(batch,instance):
        step=euler(batch['rotation_step_turns'])
        repeat=((1.,0.,0.),(0.,1.,0.),(0.,0.,1.))
        for _ in range(instance):repeat=multiply(repeat,step)
        xyz=[]
        for v in vertices[batch['prototype']-2]:
            p=add(v[:3],scale(v[3:6],instance*batch['normal_step']))
            p=scale(rotate(p,repeat),batch['inner_scale']*batch['batch_scale'])
            xyz.append(project(model(p,batch['model'])))
        out=[]
        for index in range(len(xyz)//3):
            tri=xyz[3*index:3*index+3]
            if any(p is None for p in tri):continue
            if any(p[0]<viewport_x or p[0]>viewport_x+viewport_w or
                   p[1]<viewport_y or p[1]>viewport_y+viewport_h for p in tri):continue
            q0,q1,q2=tri
            m00,m01=q0[0]-q2[0],q1[0]-q2[0]
            m10,m11=q0[1]-q2[1],q1[1]-q2[1]
            determinant=m00*m11-m01*m10
            if not determinant:continue
            inv=((m11/determinant,-m01/determinant),(-m10/determinant,m00/determinant))
            norm=max(sum(abs(x) for x in row) for row in inv)
            out.append((index,tri,determinant,inv,norm))
        return out
    body=triangles(scene.surfaces[0],0)
    background=next(b for b in scene.surfaces if b['prototype']==3 and b['source_pass']==0)
    backgrounds=[triangles(background,j) for j in range(background['count'])]
    def bary(t,x,y):
        _,q,_,inv,_=t
        r=(x+.5-q[2][0],y+.5-q[2][1])
        b0,b1=(row[0]*r[0]+row[1]*r[1] for row in inv)
        return b0,b1,1-b0-b1
    def admit(t,x,y):
        # Preregistered screen-coordinate enclosure allowance. The final
        # proof must show actual post-VS arithmetic + half-grid snap fits
        # this <=1/128 pixel allowance; it cannot inflate this after capture.
        delta=1/128
        beta=t[4]*4*delta
        if beta>=1:return None
        perturb=t[4]*3*delta/(1-beta)
        lam=[bary(t,x+dx,y+dy) for dy in (-1,0,1) for dx in (-1,0,1)]
        if min(v for row in lam for v in row)<=2*perturb:return None
        depth_span=sum(abs(t[1][k][2]-t[1][2][2]) for k in (0,1))
        # An independently closed arithmetic certificate must include the
        # actual interpolation sequence/observed depth, not this nominal
        # geometry estimate alone. Reserve its remainder explicitly.
        geometric_depth=depth_span*perturb
        if geometric_depth>2e-6:return None
        z=sum(v*q[2] for v,q in zip(lam[4],t[1]))
        return dict(triangle=t[0],inverse_norm=t[4],beta=beta,
                    barycentric_perturbation=perturb,
                    minimum_nominal_barycentric=min(v for row in lam for v in row),
                    geometric_depth_error=geometric_depth,nominal_depth=z)
    candidates=[]
    for t in body:
        if t[2]<=0:continue
        x=int(sum(p[0] for p in t[1])/3)
        y=int(sum(p[1] for p in t[1])/3)
        receipt=admit(t,x,y)
        if receipt:
            candidates.append((receipt['minimum_nominal_barycentric'],x,y,t,receipt))
    candidates.sort(key=lambda r:(-r[0],r[2],r[1],r[3][0]))
    chosen=None
    for _,x,y,t,body_receipt in candidates:
        bg=[]
        for group in backgrounds:
            hits=[admit(tri,x,y) for tri in group]
            hits=[r for r in hits if r]
            if not hits:break
            bg.append(min(hits,key=lambda r:r['nominal_depth']))
        if len(bg)!=len(backgrounds):continue
        if min(r['nominal_depth'] for r in bg)-body_receipt['nominal_depth']<=.001:continue
        chosen=dict(tick=tick,center=[x,y],crop=[x-1,y-1,x+2,y+2],body=body_receipt,background=bg,
                    nominal_depth_gap=min(r['nominal_depth'] for r in bg)-body_receipt['nominal_depth'])
        break
    assert chosen is not None, ('no nonvacuous preregistered crop',tick)
    report.append(chosen)
result=dict(design_only=True,graph_sha256=sha256(graph.read_bytes()).hexdigest(),
            extent=[1920,1080],viewport=scene.viewport,coordinate_uncertainty_max=1/128,
            minimum_required_samples=6*9,background_layers=7,rows=report,
            claim='Geometry-only preregistration. Actual post-VS/clip/snap and native stable-depth <=3e-6 plus full complementary edge/order witness remain required.')
output.write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
print(json.dumps({k:v for k,v in result.items() if k!='rows'},indent=2))
print([(r['tick'],r['crop'],r['nominal_depth_gap']) for r in report])
