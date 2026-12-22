"""Generate an isolated editable camera operand for Theta Event50/viewport979."""
from bisect import bisect_right
from functools import lru_cache
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys

from framecolor_contract import need, pinned

BEGIN,END=288,320
START,STOP=((n*480000+22)//23 for n in (BEGIN,END))
DURATION=STOP-START
POSITION_LIMIT=1/1024
ANGLE_LIMIT=math.radians(.022)


def inputs(directory):
    refs={'nw13_scene.py':'e382e12ffc61a8ec63b38173219423e1660f5ff21db43b7c16afca65558f5fb3',
          'source_camera.py':'4af1f644661a037d0b20552d2f884316083b595590c10b4b766347c45c566e70',
          'source_pose.py':'cd976f479f8856dc5600031d39457c5765676a536fa124ad4ae5cbdc6dc604a9',
          'nw06_retained_scalar_curve.py':'6c320c4a55f2ff884b178929a0bd9c0e778209ea1815bab4441baede3c6614d6'}
    for n,h in refs.items(): pinned(directory/n,h)
    sys.path.insert(0,str(directory.resolve()))
    import source_camera
    import source_pose
    import nw13_scene
    for m in (source_camera,source_pose,source_pose.curve,nw13_scene):
        need(Path(m.__file__).resolve().parent==directory.resolve(),'unexpected import')
    project=directory/'theta_final.k'
    raw=pinned(project,'abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48')
    need(struct.unpack_from('<I',raw,raw.index(b'<<<<')+8)==(13,),'project version')
    need(sha256(raw[243992:244108]).hexdigest()=='85f67ff43b254774c917a5416bf0a5f62c53f8afe02b26e64bd7f21738d34878',
         'event row including interval/enable; no stored v14 flags')
    interval=struct.unpack_from('<2f',raw,244100)
    need(interval==(.5,0),'wrong interval')
    need(struct.unpack_from('<2I',raw,122052)==(1,3),'viewport configuration')
    program=raw[122124:123060]
    need(program==raw[123188:124124] and sha256(program).hexdigest()==
         'cd0b6d4dca204fcdffa1f560da8d1a15ac122f40b8b856bacf1ef37bb234e6b0','viewport program changed')
    far,near,cx,cy,zx,zy=struct.unpack_from('<6f',raw,122088)
    need((far,near,cx,cy)==(4096,.125,0,0) and zx==zy,'source lens')
    return source_camera,source_pose,source_camera.curves(project),source_pose.load(raw),(far,near,zx,zy)


def phase_and_beat(sc,t):
    b=(START+t)*5888//1875
    k=sc.f32((b-(BEGIN<<16))/((END-BEGIN)<<16))
    return sc.f32(.5+sc.f32(-.5*k)),sc.f32(b/65536)


def lift(sc,p,beat,curves):
    f=sc.f32
    # Saved editor auto-ops: scalar auto0 multiplies, auto1 adds.
    ramp=lambda x:x-math.floor(x)
    even=sc.linear(curves['echo2'],ramp(f(beat*.5)))
    odd=f(f(.3)*sc.linear(curves['echo2'],ramp(f(f(beat*.5)+.5))))
    swell=f(p*f(8*sc.linear(curves['stompecho'],ramp(f(beat*.125)))))
    return f(even+f(odd+swell))  # campos9c minus [0,-sum,0]; stage before units conversion


def exact(t,src):
    sc,sp,curves,controls,_=src
    p,b=phase_and_beat(sc,t)
    pos,d=sp.exact(controls,p)
    y=sc.f32(pos[1]*16+lift(sc,p,b,curves))/16
    return (pos[0],y,pos[2]),d


def build(src):
    sc,sp,curves,controls,(far,near,zx,zy)=src
    # Preserve each tick adjacent to the source wrap/linear breakpoints and
    # the reconstructed cubic knots. The terminal guard repeats last pose.
    keys={0,DURATION-1,DURATION}
    for whole in range(BEGIN//2-1,END//2+2):
        for name,cycle,offsets in [('echo2',2,(0,.5)),('stompecho',8,(0,))]:
            if name=='stompecho' and whole%4: continue
            j=whole if name=='echo2' else whole//4
            for offset in offsets:
                for p in (0.,*(x for x,v in curves[name]),1.):
                    at=math.floor((j+p-offset)*cycle*480000/23)-START
                    keys.update(k for k in range(at-3,at+5) if 0<=k<DURATION)
    for c in controls:
        for p,v in c.keys:
            at=math.floor((BEGIN+(1-2*p)*(END-BEGIN))*480000/23)-START
            keys.update(k for k in range(at-2,at+4) if 0<=k<DURATION)
    # Anchor the full curve, subdivide based on camera error, then qualify
    # every integer tick independently of the subdivision probes.
    keys.update(range(0,DURATION,8192))
    state=lru_cache(None)(lambda t:exact(min(t,DURATION-1),src))
    def split(a,b):
        if b-a<=2: return
        x,dx=state(a); y,dy=state(b)
        for t in (a+(b-a)*i//4 for i in (1,2,3)):
            pos,d=state(t); u=(t-a)/(b-a)
            if (math.dist(sp.mix(x,y,u),pos)>POSITION_LIMIT*.45 or
                    sp.angle(sp.mix(dx,dy,u),d)>ANGLE_LIMIT*.45):
                mid=(a+b)//2; keys.add(mid); split(a,mid); split(mid,b)
                return
    initial=sorted(keys)
    for a,b in zip(initial,initial[1:]): split(a,b)
    def row(t,v): return {'tick':t,'value':[round(n,9) for n in v],'interpolation':'linear'}
    pos,aim=[],[]
    for t in sorted(keys):
        p,d=state(t)
        pos.append(row(t,p)); aim.append(row(t,tuple(x+y for x,y in zip(p,d,strict=True))))
    polar=math.degrees(2*math.atan(1/(2*zy)))  # selected 2:1 offscreen tool context
    return {'event':50,'source_viewport':979,'event_beats':[BEGIN,END],
            'source_phase':[.5,0],'source_plot':'sidecar-only','extent':[512,256],
            'source_projection':{'zoom':[zx,zy],'clear_flags':3,'clear_argb':'ff808080',
                                 'near':near,'far':far,'selected_aspect':2},
            'sample_ticks':[START,STOP],
            'camera':{'id':'event50_camera_979','shots':[{
                'id':'viewport979_event50','start_tick':0,'end_tick':DURATION,
                'position':pos[0]['value'],'target':aim[0]['value'],'up':[0,1,0],
                'projection':{'aspect':2,'fov_degrees':polar,'near':near/16,'far':far/16},
                'position_track':{'keys':pos},'target_track':{'keys':aim}}]}}


def verify(src,asset):
    # Separate interpolation oracle: direct Hermite basis from original
    # keys, not the compiled cubic coefficients used to build the tracks.
    sc,sp,curves,controls,_=src
    def interp(c):
        rows=c.keys
        times=[r[0] for r in rows]
        def at(p):
            lo=bisect_right(times,p)-1
            if lo<0: return rows[0][1]
            if lo==len(rows)-1:return rows[-1][1]
            a,x=rows[lo]; b,y=rows[lo+1]; u=(p-a)/(b-a)
            prior=rows[max(0,lo-1)]; nxt=rows[min(lo+2,len(rows)-1)]
            m0=(b-a)*(y-prior[1])/(b-prior[0]); m1=(b-a)*(nxt[1]-x)/(nxt[0]-a)
            return ((2*u**3-3*u*u+1)*x+(u**3-2*u*u+u)*m0
                    +(-2*u**3+3*u*u)*y+(u**3-u*u)*m1)
        return at
    axes=[interp(c) for c in controls[:5]]
    shot=asset['camera']['shots'][0]
    pos=shot['position_track']['keys']; aim=shot['target_track']['keys']
    from nw13_scene import _parse_track
    typed_pos=_parse_track('transform.position',shot['position_track'],DURATION)
    typed_aim=_parse_track('transform.position',shot['target_track'],DURATION)
    worst=[(0,-1),(0,-1)]
    for i,(l,r) in enumerate(zip(pos,pos[1:])):
        for t in range(l['tick'],r['tick']+(i==len(pos)-2)):
            sample=min(t,DURATION-1)
            p,beat=phase_and_beat(sc,sample)
            x,y,z,pitch,yaw=(at(p) for at in axes)
            ep=(-x/16,sc.f32(y+lift(sc,p,beat,curves))/16,z/16)
            a,b=math.tau*pitch,math.tau*yaw
            d=(-math.cos(a)*math.sin(b),-math.sin(a),math.cos(a)*math.cos(b))
            ip=typed_pos.value_at(t); ia=typed_aim.value_at(t)
            v=tuple(y-x for x,y in zip(ip,ia,strict=True))
            for j,e in enumerate((math.dist(ep,ip),sp.angle(v,d))):
                worst[j]=max(worst[j],(e,t))
    need(worst[0][0]<POSITION_LIMIT and worst[1][0]<ANGLE_LIMIT, f'track error: {worst}')
    # Bad controls: treating the first frame as unremapped or full reverse
    # cannot produce the correct source camera origin.
    e=exact(0,src)[0]; error0=math.dist(sp.exact(controls,0)[0],e); error1=math.dist(sp.exact(controls,1)[0],e)
    need(min(error0,error1)>10*POSITION_LIMIT,'camera discriminant')
    need(phase_and_beat(sc,0)[0]==.5 and 0<phase_and_beat(sc,DURATION-1)[0]<.0001,'phase endpoints')
    return dict(samples=DURATION+1,keys_per_track=len(pos),worst_position=worst[0],
                worst_angle_degrees=[math.degrees(worst[1][0]),worst[1][1]],
                wrong_unremapped_start_error=error0,wrong_full_reverse_start_error=error1)


if __name__=='__main__':
    data=inputs(Path(sys.argv[1]).resolve()); asset=build(data)
    print(json.dumps(verify(data,asset),sort_keys=True))
    with Path(sys.argv[2]).open('x') as out:
        json.dump(asset,out,sort_keys=True,separators=(',',':'),allow_nan=False);out.write('\n')
