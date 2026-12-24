"""Seven original Gen7 light occurrences on the unchanged, source-camera Long Runway peer."""
from fractions import Fraction
from hashlib import sha256
import json
from . import runway_camera as cam

PRIOR = "6b6fd85547d33404f158be200fd2003583ce8c0eed19c6ebaa5b9b20efe0f86f"
# Y component of the visual echo2 spline; original Gen7 root stores only Y.
ECHO = ((0.,0.),(.046875,.1909814029932022),(.05859375,-.0023578107357025146),
        (.10546875,.08278753608465195),(.1953125,0.),(.998046875,0.))

def points(shot):
    f = cam.f32
    ticks = {0, cam.D}
    for b in range(207, 225):
        for x,_ in ECHO:
            q = Fraction(480000,23)*(b+2*Fraction(x))-cam.START
            k = q.numerator//q.denominator
            ticks.update(t for t in (k,k+1) if 0<=t<=cam.D)
    # Exact original X quarter-turn about the nested scene group:
    # (x,y,z) -> (x,-z,y); original-to-Common reverses X and divides by 16.
    tr = (-12.819999694824219,-.48000001907348633,18.200000762939453)
    def inner(x,y,z):
        return (-f(tr[0]+x)/16,f(tr[1]-z)/16,f(tr[2]+y)/16)
    def motion(t):
        half=f(f(((cam.START+t)*5888//1875)/65536)*.5)
        return -f(cam.linear(ECHO,half%1)+f(f(.3)*cam.linear(ECHO,f(half+.5)%1)))/16
    eye=shot['position_track']['keys']
    def eye_at(t):
        return [cam.linear([(k['tick'],k['value'][i]) for k in eye],t) for i in range(3)]
    def emit(name,base,rgb,gain,radius):
        ts=ticks if base is not None else ticks|{k['tick'] for k in eye}
        keys=[]
        for t in sorted(ts):
            x,y,z=base if base is not None else eye_at(t)
            keys.append(dict(tick=t,value=[x,f(y+motion(t)),z],interpolation='linear'))
        return dict(id=name,type='point',color=[v/255 for v in rgb],intensity=gain,range=radius/16,
                    position=keys[0]['value'],position_track=dict(keys=keys))
    # Scene_Add input order is horizontal source order, not file offset.
    result=[emit('runway_white_108068',inner(0,-1.8149999380111694,0),(255,255,255),1,6.25),
            emit('runway_warm_106968',inner(14.135000228881836,.3799999952316284,-13.25),(185,228,255),1,57.625),
            emit('runway_eye_108544',None,(71,0,0),1,4.125)]
    # Scene_Multiply executes its unshifted child before accumulating each step.
    for i in range(4):
        result.append(emit(f'runway_violet_108348_{i}',(13.375/16,0,(-11+i*7.375)/16),(97,0,255),.875,4.375))
    return result

def apply(text):
    # The sole unshadowed source has no receiver inside its swept sphere on
    # these specific forty receivers; no per-light shadow override is needed.
    cam.need(sha256(text.encode()).hexdigest()==PRIOR,'Runway lights need the exact qualified receivers and camera')
    prefix='  param scene '
    row,=(r for r in text.splitlines() if r.startswith(prefix))
    scene=json.loads(json.loads(row[len(prefix):]))
    shot,=scene['cameras'][0]['shots']
    scene['lights']=points(shot)
    return text.replace(row+'\n',prefix+json.dumps(json.dumps(scene,sort_keys=True,separators=(',',':'),allow_nan=False))+'\n',1)
