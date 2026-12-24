"""Small FHD geometric/primary-texel controls. Not a hardware image test."""
import math
import sys
import inspect_grid as study
from inspect_grid import mesh,require

sys.path.append(str(study.HERE.parents[2]/'gen5'))
import source_inputs as bwrect

def minus(a,b):return tuple(x-y for x,y in zip(a,b))
def dot(a,b):return sum(x*y for x,y in zip(a,b))
def cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def unit(a):return tuple(x/math.sqrt(dot(a,a)) for x in a)

def rays(scene):
    eye=scene.camera['keys'][0]['position']; pitch,yaw,roll=scene.camera['keys'][0]['rotation_turns']
    require(roll==0 and scene.viewport==(0,0,1920,1080),'unexpected viewport')
    p,y=pitch*math.tau,yaw*math.tau; cp,sp,cy,sy=math.cos(p),math.sin(p),math.cos(y),math.sin(y)
    right=(cy,0,-sy);up=(sp*sy,cp,sp*cy);forward=(cp*sy,-sp,cp*cy)
    fs=[]
    for _,i,f in mesh.assembly_faces(scene.assembly):
        pts=f.positions
        a,b=minus(pts[1],pts[0]),minus(pts[3],pts[0]); n=unit(cross(a,b))
        # Recover geometric exterior without assuming the mesh's front-face convention.
        # All six unit-cube faces remain orthogonal under position-only uniform scale/rigid SRT.
        fs.append((i,f.source_face,pts[0],a,b,n,f.uv))
    centers={i:tuple(sum(x[2][k]+.5*(x[3][k]+x[4][k]) for x in fs if x[0]==i)/6
                     for k in range(3)) for i in range(85)}
    zoom=scene.camera['keys'][0]['zoom']
    def probe(px,py,omit=None):
        d=tuple(w+(px+.5-960)/(960*zoom)*r-(py+.5-540)/(960*zoom)*u for w,r,u in zip(forward,right,up))
        hit=None
        for i,j,base,a,b,n,uv in fs:
            if i==omit:continue
            den=dot(n,d)
            if abs(den)<1e-10:continue
            z=dot(n,minus(base,eye))/den
            if z<=scene.camera['near'] or z>=scene.camera['far'] or (hit and z>=hit[0]):continue
            h=tuple(e+z*v for e,v in zip(eye,d)); rel=minus(h,base)
            u,v=dot(rel,a)/dot(a,a),dot(rel,b)/dot(b,b)
            if not (0<u<1 and 0<v<1):continue
            chart=tuple((uv[0][k]+u*(uv[1][k]-uv[0][k])+v*(uv[3][k]-uv[0][k]))%1 for k in (0,1))
            sign=1 if dot(n,minus(h,centers[i]))>0 else -1
            normal=tuple(sign*q for q in n)
            lights=[]
            for l in scene.lights['rows']:
                to=minus(l['position'],h)
                # Positive range and normal incidence only; this does not assert an unoccluded shadow ray.
                lights.append((math.sqrt(dot(to,to))<l['range'],round(dot(unit(to),normal),5)))
            hit=z,i,j,chart,lights
        return hit
    return probe

def check(scene,recipe):
    probe=rays(scene); tex=bwrect.texture.read(recipe)
    reversed_tex=bwrect.texture.read(dict(recipe,glows=recipe['glows'][::-1]))
    for x,y,i,z,color,lamp in (
            (204,574,79,82.128794048,0xff000000,1),(205,574,79,82.240066165,0xffffffff,1),
            (426,576,2,74.300901818,0xffffffff,0),(427,576,2,74.388338841,0xff000000,0)):
        q=probe(x,y)
        require(q and q[1:3]==(i,4) and abs(q[0]-z)<1e-5,'wrong visible face or depth')
        t=[math.floor(v*1024) for v in q[3]]
        require(bwrect.saturated_probe(tex,*t)==color,'wrong ordered primary or UV chart')
        require(q[4][lamp][0] and q[4][lamp][1]>.2,'no active original point at witness')
        require(not probe(x,y,i) or probe(x,y,i)[0]>q[0]+.01,'nearest source geometric owner')
        if color==0xff000000: require(bwrect.saturated_probe(reversed_tex,*t)!=color,'brush order not discriminated')
    require(probe(960,540) is None,'unwanted central geometry')
