"""Independent numerical FHD landmark controls; no archived or hardware image is inferred."""
import math
import nw06_retained_motion as movement
import nw06_retained_mesh as mesh
from nw06_raster import rotation


def check(s, tick, require):
    # Ray from the retained camera; geometric intersection with its actual six editable faces.
    cam=s.camera['keys'][0]; axes=rotation(cam['rotation_turns']); eye=cam['position']
    faces=[f for _,_,f in mesh.assembly_faces(s.assembly)]
    require(s.viewport==(0,60,1920,960),'unexpected active FHD region')
    def probe(px,py,t,*,still=False,mask=None):
        uv=((2*(px+.5)/1920-1)/cam['zoom'],(1-2*(py+.5-60)/960)/(2*cam['zoom']))
        ray=tuple(axes[2][k]+uv[0]*axes[0][k]+uv[1]*axes[1][k] for k in range(3))
        dy=0 if still else movement.evaluate(s.model_transform,t,s.duration)[2][0][2][1]
        e=(eye[0],eye[1]-dy,eye[2])
        hits=[]
        for f in faces:
            pts=f.positions
            axis=next(i for i in range(3) if max(p[i] for p in pts)==min(p[i] for p in pts))
            if abs(ray[axis])<1e-12:continue
            depth=(pts[0][axis]-e[axis])/ray[axis];point=tuple(e[i]+depth*ray[i] for i in range(3))
            if not s.camera['near']<depth<s.camera['far'] or any(not min(p[i] for p in pts)-1e-9<=point[i]<=max(p[i] for p in pts)+1e-9 for i in range(3)):continue
            # Interpolate this rectangular face's actual emitted UV from two adjacent edges.
            q=tuple(a-b for a,b in zip(point,pts[0]))
            dot=lambda a,b: sum(x*y for x,y in zip(a,b))
            basis=[tuple(p-a for p,a in zip(pts[i],pts[0])) for i in (1,3)]
            u,v=(dot(q,b)/dot(b,b) for b in basis)
            st=tuple((a+u*(b-a)+v*(c-a))%1 for a,b,c in zip(f.uv[0][:2],f.uv[1][:2],f.uv[3][:2]))
            # Pixels selected well inside/outside brush supports, not at a filtering boundary.
            rects=s.image['branches'][0][0]
            is_white=any(all(abs(st[i]-brush[i])<brush[i+4] for i in (0,1))
                         for j,brush in enumerate(rects) if mask is None or j==mask)
            hits.append((depth,depth*math.hypot(*ray),is_white,st))
        return min(hits) if hits else None
    white=probe(960,520,tick);black=probe(960,440,tick)
    require(white and black and white[2] and not black[2] and 1.79<white[0]<1.80 and
            1.78<black[0]<1.80 and max(white[1],black[1])<2 and
            all(abs(a-b)<.002 for a,b in zip(white[3],(.761,.750))),
            'original checked tower has no lit-range two-color geometric witness')
    require(not probe(960,520,tick,mask=1)[2], 'wrong quadrant still white after omitting its source brush')
    require(probe(960,520,156522) is None and probe(960,520,156522,still=True) is not None,
            'omitting towerstomp must change the geometric hit, not just metadata')
    require(probe(1340,520,tick) is None,'empty exterior ray acquired a hit')
