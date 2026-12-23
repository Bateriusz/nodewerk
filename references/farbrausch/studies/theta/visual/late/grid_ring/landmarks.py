"""Independent direct-view bounds and corner/order checks. No color/occlusion claims."""
import json
import math
from grid_ring import HERE, F, assembly, mesh, retained, require, sample
from gen12_emitter import value

def check(r):
    # Re-evaluate the original cubic using free nonuniform Hermite tangents,
    # independent of the product stock assembly and curve evaluators.
    def jump(beat):
        # cubehuepf original is spline interpolation style zero, not linear.
        k=[(0.,0.),(.693359375,.9000000953674316),(1.,0.)]
        t=F(F(beat)+1)%1; i=int(t>=k[1][0]); t0,a=k[i];t1,b=k[i+1]
        s=(t-t0)/(t1-t0);m0=(b-a) if i==0 else 0.;m1=(b-a) if i==1 else 0.
        return .5+.7071059942245483*((2*s**3-3*s*s+1)*a+(s**3-2*s*s+s)*m0+
                                      (-2*s**3+3*s*s)*b+(s**3-s*s)*m1)
    def xyz(v,beat,i):
        x,y,z=v;roll=math.tau*(F(.25*beat)%1);c,s=math.cos(roll),math.sin(roll)
        x,y=2*(x*c-y*s),2*(x*s+y*c)+jump(beat);z=z*2-75.29499816894531
        angle=math.tau*(i*0.011999998241662979+F(0.004000000189989805*beat))
        c,s=math.cos(angle),math.sin(angle)
        return ((x*c+z*s)/16,(y-11.109999656677246)/16,(z*c-x*s)/16)
    shot=json.loads((HERE.parent/'gen12-cameras.json').read_text())[1]
    require(shot['id']=='viewport_1815','wrong direct camera')
    def camera(t):
        local=t-sample(512)
        eye=value(shot['position_track'],local);target=value(shot['target_track'],local)
        unit=lambda v:[x/math.hypot(*v) for x in v]
        f=unit([x-y for x,y in zip(target,eye)]);right=unit([-f[2],0,f[0]])
        up=(right[1]*f[2]-right[2]*f[1],right[2]*f[0]-right[0]*f[2],right[0]*f[1]-right[1]*f[0])
        def project(p):
            d=[a-b for a,b in zip((-p[0],p[1],p[2]),eye)];dot=lambda a,b:sum(x*y for x,y in zip(a,b))
            z=dot(d,f);proj=shot['projection'];ny=math.tan(math.radians(proj['fov_degrees'])/2)
            return (960*(1+dot(d,right)/(z*ny*proj['aspect'])),540*(1-dot(d,up)/(z*ny)),z)
        return project
    worst=0.;coverage=[];tested=0;peak=0.
    for t in (sample(512),sample(512)+14470,sample(531)+9300,sample(591)+8000):
        beat=F((t*5888//1875)/65536); g=retained.assembly(assembly(r,t),version=2)
        faces=mesh.assembly_faces(g);proto=mesh.primitive_faces(g['prototypes'][0])
        require(len(faces)==510 and sum(len(f.positions)-2 for _,_,f in faces)==1020,'wrong cube topology')
        for side,(_,owner,f) in enumerate(faces):
            v=proto[side%6]
            require(side//6==owner and f.uv==v.uv,'owner order/UV drift')
            for pos,src in zip(f.positions,v.positions):
                e=math.dist(pos,xyz(src,beat,owner));worst=max(worst,e); tested+=1
        project=camera(t); vis=[]
        for i in range(85):
            x,y,z=project(xyz((0,0,0),beat,i))
            if shot['projection']['near']<z<shot['projection']['far'] and 0<=x<1920 and 160<=y<920:
                vis.append(i)
        coverage.append([t,len(vis),vis[:3]])
        peak=max(peak,jump(beat))
    require(worst<2e-5 and tested==8160 and peak>1.09,'source transform outside tolerance')
    require(all(row[1]>0 for row in coverage),'no in-view geometric contribution')
    return dict(corners=tested,worst_error=worst,direct_view_center_counts=coverage)
