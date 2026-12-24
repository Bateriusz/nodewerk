"""One stock authored control at the final *presented* Event72 source tick."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import json
import math
import struct
import sys

BEGIN=2350324
END=2585357
TICK=END-1


def qb(tick):
    if type(tick) is not int or not BEGIN<=tick<END:
        raise ValueError('Event72 exposure requires a half-open Buzz tick')
    return (147*tick//160)*65536//13496-(160<<16)


def f32(value):
    return struct.unpack('<f',struct.pack('<f',value))[0]


def q(tick, low, high):
    return f32(low+f32(f32(high-low)*f32(qb(tick)/(16<<16))))


def emit(repo, inputs):
    base=Path(__file__).parent.parent
    sys.path[:0]=[str(base/'event72-first-exposure'),str(base/'event72-road-first'),str(repo/'tools')]
    import derive
    import road_first
    first, corroborating=[derive.inspect((inputs/name).read_bytes(),name) for name in derive.NAMES]
    derive.need(first==corroborating,'selected Event72 source twins disagree')
    prior=repo/road_first.BEG/'event72-first-exposure'/'event72-first.nwgraph'
    derive.need(derive.build(first,repo).encode()==prior.read_bytes(),'previous first exposure changed')
    one,two=[road_first.read_road((inputs/name).read_bytes(),name,derive) for name in derive.NAMES]
    derive.need(one==two,'selected road source twins disagree')
    row=first[0][72]
    derive.need(row==(160,176,0x3d99999a,0x3f800000),'wrong source phase crop')
    low,high=map(derive.F,row[2:]); phase=q(TICK,low,high)
    bits=struct.unpack('<I',struct.pack('<f',phase))[0]
    derive.need(bits==0x3f7fffb6 and qb(TICK)==1048571,'wrong last presentation phase')
    shape=derive.build(first,repo,late_phase=phase)
    graph,positions=road_first.construct(repo,{**one,'phase_bits':bits},source_exposure=shape)
    return graph,positions,phase


def check(repo, inputs, graph_path):
    graph,positions,phase=emit(repo,inputs)
    if graph.encode()!=graph_path.read_bytes():
        raise ValueError('frozen final exposure differs')
    import road_first
    import film_finite_receivers
    import nw03_compiler as compiler
    import nw13_film as film
    import nw13_scene as scene
    import nw20_composition as comp
    import nw20_whole_film as whole

    def need(ok,why):
        if not ok:
            raise ValueError(why)

    def oracle(source,label):
        doc,errors=compiler.parse_graph_text(source,source_name=label)
        need(doc is not None and not errors,'invalid typed source')
        root,=compiler._reachable_shader_roots(doc)
        return film.FrameOracle(doc,root)

    last=oracle(graph,graph_path.name)
    first_file=repo/road_first.BEG/'event72-road-first'/'event72-road-first.nwgraph'
    first=oracle(first_file.read_text(),first_file.name)
    last_cam=scene.camera_state(last.scene,0)
    first_cam=scene.camera_state(first.scene,0)
    need(last_cam.aspect==first_cam.aspect==2 and last_cam.near==first_cam.near==.125/32
         and last_cam.far==first_cam.far==128 and abs(last_cam.fov_degrees-34.20545793810475)<1e-8
         and abs(first_cam.fov_degrees-math.degrees(2*math.atan(1/(2*1.0191249847))))<2e-8,'wrong source zoom endpoint or viewport')
    l0,l1=map(lambda x:road_first.param(x,'scene'),(first_file.read_text(),graph))
    need(l0['lights'][0]==l1['lights'][0] and all(x['position']!=y['position']
         for x,y in zip(l0['lights'][1:],l1['lights'][1:],strict=True))
         and l0['objects'][0]['transform']!=l1['objects'][0]['transform'],
         'source fixed vs jointly animated ownership changed')

    # The actual renderer uses ray normalization and the near-plane origin;
    # test one pixel against this separate analytic finite-plane intersection.
    x,y=959,995
    L,T,W,H=last.scene.film_camera_optics.rectangle(*((1920,1080)))
    right=scene._normalize(scene._cross(last_cam.forward,last_cam.up))
    up=scene._normalize(scene._cross(right,last_cam.forward))
    tan=math.tan(math.radians(last_cam.fov_degrees)*.5)
    a=(2*(x-L+.5)/W-1)*tan*last_cam.aspect
    b=(1-2*(y-T+.5)/H)*tan
    v=scene._normalize(tuple(p+a*q+b*r for p,q,r in zip(last_cam.forward,right,up,strict=True)))
    dot=scene._dot(v,last_cam.forward)
    near=last_cam.near/dot
    point=tuple(p+q*near for p,q in zip(last_cam.position,v,strict=True))
    rgb,z,_=last.sample(0,(x,y,x+1,y+1))
    hit=last.renderer.trace(point,v)
    need(hit is not None and hit.object_id=='event72_street_13497_1_0'
         and abs(z[0]-(-last_cam.position[1]/v[1])*dot)<1e-10,'late camera/road analytic witness disagrees')
    first.sample(0,(x,y,x+1,y+1))
    detector=(4.125,1.,1.)
    late=last.renderer.trace(detector,(0,-1,0));early=first.renderer.trace(detector,(0,-1,0))
    need(late is not None and early is not None and late.object_id.endswith('_1_0')
         and early.object_id.endswith('_1_1') and abs(late.uv[1]-early.uv[1])>70,
         'seam probe must distinguish actual translated finite world surface')
    for invalid in (BEGIN-1,END,0.0,True):
        try: qb(invalid)
        except ValueError: continue
        raise ValueError('exclusive or ill-typed source tick accepted')
    identity=sha256(graph.encode()).hexdigest()
    name=graph_path.name
    _,_,duration,source=comp._linked_graph(lambda *unused:graph.encode(),name,1920,1080)
    need(duration==1 and source=={'graph':identity},'ordinary typed last-exposure source admission failed')
    cue=comp.Clip('shot','Event72 final exposure only',name,0,1,0,graph,source)
    _,scratch,shaders,_=whole.scene_program(cue,0,16,1,portable_scene=True)
    need([sh.entry_point for sh in shaders]==['CSMain','FilmPrepare','FilmRefit']
         and [sh.hlsl.count(film_finite_receivers.MARKER) for sh in shaders]==[1,0,0],
         'finite road left its actual primary role')
    return dict(graph=identity,source_window=[BEGIN,END],source_tick=TICK,
        independent_clock_q16=qb(TICK),phase=phase,road_centers=positions,
        camera_fov_degrees=last_cam.fov_degrees,
        source_cube=l1['objects'][0]['transform'],source_lights=l1['lights'],
        fhd_road_pixel=dict(pixel=[x,y],owner=hit.object_id,depth=z[0],uv=hit.uv,rgb=rgb[:3]),
        world_seam=dict(point=detector,final=dict(owner=late.object_id,uv=late.uv),
                        first=dict(owner=early.object_id,uv=early.uv)),
        roles={sh.entry_point:{'bytes':len(sh.hlsl.encode()),'sha256':sh.hlsl_sha256} for sh in shaders},
        prepared_scratch_bytes=scratch,scope='one detached final exposure, 0 master ticks, no package or device')


if __name__=='__main__':
    a=ArgumentParser()
    for arg in ('repo','inputs'):a.add_argument('--'+arg,type=Path,required=True)
    a.add_argument('--check',type=Path)
    c=a.parse_args()
    if c.check:
        print(json.dumps(check(c.repo,c.inputs,c.check),indent=2))
    else:
        graph,_,_=emit(c.repo,c.inputs)
        print(graph,end='')
