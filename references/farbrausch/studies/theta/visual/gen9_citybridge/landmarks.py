"""Small geometric inspection-view probes, independent of any GPU renderer."""
import math


def probe(faces, camera, px, py):
    eye=camera['position']; zoom=camera['zoom']
    ray=((2*(px+.5)/1920-1)/zoom,(1-2*(py+.5-60)/960)/(2*zoom),1)
    def sub(a,b):return tuple(x-y for x,y in zip(a,b))
    def dot(a,b):return sum(x*y for x,y in zip(a,b))
    def cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
    hits=[]
    for _,i,f in faces:
        p=f.positions
        a,b=sub(p[1],p[0]),sub(p[3],p[0]); n=cross(a,b); den=dot(ray,n)
        if abs(den)<1e-12:continue
        z=dot(sub(p[0],eye),n)/den
        if not .125<z<256:continue
        h=tuple(e+z*d-s for e,d,s in zip(eye,ray,p[0]))
        u,v=dot(h,a)/dot(a,a),dot(h,b)/dot(b,b)
        if not (0<u<1 and 0<v<1): continue
        uv=tuple((f.uv[0][j]+u*(f.uv[1][j]-f.uv[0][j])+v*(f.uv[3][j]-f.uv[0][j]))%1 for j in (0,1))
        hits.append((z,i,uv))
    return min(hits) if hits else None


def check(scene, faces, program, texture_probe, require):
    cam=scene.camera['keys'][0]
    require(cam['rotation_turns']==(0,0,0) and scene.viewport==(0,60,1920,960),'changed inspection projection')
    # Colors below refer to the unfiltered source level-zero texel, not an image
    # readback nor a promise about historical anisotropic filtering at this pixel.
    for x,y,segment,depth,color in (
            (1515,490,3,19.457460428,0xffffffff),(1531,490,3,19.457460428,0xff000000),
            (708,499,12,33.561624470,0xffffffff),(714,509,12,33.829387141,0xff000000)):
        hit=probe(faces,cam,x,y)
        require(hit and hit[1]==segment and abs(hit[0]-depth)<1e-6,'wrong nearest geometry')
        u,v=(math.floor(1024*q) for q in hit[2])
        require(texture_probe(program,u,v)==color, 'source rim/interior texel disagrees')
        require(probe([f for f in faces if f[1]//9!=segment//9],cam,x,y) is None,'unrelated branch owns ray')
    require(probe(faces,cam,960,525) is None,'inter-arch gap filled')
