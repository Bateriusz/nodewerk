"""Independent Event72 source/CPU motion, ownership, range and export proof."""
from argparse import ArgumentParser
from bisect import bisect_right
from copy import deepcopy
from hashlib import sha256
from itertools import product
from pathlib import Path
import json
import math
import tempfile

from source_cpu import BEGIN, END, DURATION, need, source


def refused(action, expected):
    try:
        action()
    except (ValueError, RuntimeError) as error:
        if expected in str(error) or any(expected in str(d) for d in getattr(error,'diagnostics',())):
            return
        raise ValueError(f'wrong refusal for {expected}: {error}') from error
    raise ValueError(f'missing refusal: {expected}')


def check(repo, inputs, path):
    raw, physical, road = source(repo, inputs)
    need(raw.encode()==path.read_bytes(),'graph does not reproduce from either source twin')
    import derive
    import road_first
    import film_camera_optics as optics
    import nw03_compiler as compiler
    import nw13_film as film
    import nw13_scene as scene
    import nw20_composition as comp
    import nw20_whole_film as whole

    def document(text, name):
        doc, problems=compiler.parse_graph_text(text,source_name=str(name))
        need(doc is not None and not problems,'ordinary graph did not pass syntax/typing')
        root,=compiler._reachable_shader_roots(doc)
        return doc,root

    original,root=document(raw,path)
    cpu=film.FrameOracle(original,root)
    pose=cpu.scene.film_source_pose
    f32=road_first.f32
    anchor=160<<16
    span=16<<16
    lo=derive.F(physical[0][72][2]); hi=derive.F(physical[0][72][3])
    keys=[key[1] for key in physical[1]]
    cuts=(0,198380,340079,481779,765178,906877,1048576)
    need(tuple(cpu.scene.film_camera_optics.thresholds)==cuts,'unexpected admitted source crossings')
    previous=-1
    for i in range(DURATION):
        # Independent arithmetic uses multiply-then-divide and unbounded
        # integer Q16, instead of the implementation's quotient decomposition.
        expected_d=((147*(BEGIN+i)//160)<<16)//13496-anchor
        q=f32(lo+f32(f32(hi-lo)*f32(expected_d/span)))
        d,phase=pose.clock.sample(i)
        need(d==expected_d and phase==q and d>=previous and
             bisect_right(cuts,d)==bisect_right(keys,q),'source clock, quantization or key address mismatch')
        previous=d
    for i,k in enumerate(cuts[1:-1],1):
        need(pose.clock.phase_for_delta(k-1)<keys[i]<=pose.clock.phase_for_delta(k),
             'first integer crossing failed key-neighbor bounds')

    scene_value=road_first.param(raw,'scene')
    captures=[]
    detector=(4.125,1.0,1.0)
    region=(959,995,960,996)
    for i in (0,117516,DURATION-1):
        q=pose.clock.phase(i)
        donor=derive.build(physical,repo,**({'late_phase':q} if i else {}))
        doc_j,root_j=document(donor,'independent-static-author-source.nwgraph')
        fixed=film.FrameOracle(doc_j,root_j).scene
        # Existing static extraction has a separate rigid decomposition and
        # raw original operator transform. Compare 8 true cube corners.
        fixed_world=scene.world_matrix(fixed,'cube_7676',0)
        _,depth,cam=cpu.sample(i,region)
        real_objects={o.object_id:o for o in cpu.renderer._objects_at(i)}
        actor=real_objects['cube_7676']
        error=max(math.dist(scene.transform_point(actor.world,v),scene.transform_point(fixed_world,v))
                  for v in product((-.1875,.1875),repeat=3))
        need(error<1e-6,'source CPU actor corner disagrees with direct operator extraction')
        frame=cpu.renderer._source_frame(i)
        lights={name:frame.point(cpu.scene.lights[name].position) for name in pose.points}
        need(all(math.dist(position,fixed.lights[name].position)<1e-10 for name,position in lights.items()) and
             fixed.lights['point_7653'].position==cpu.scene.lights['point_7653'].position,
             'fixed or jointly moving point owner differs')
        standard=scene.camera_state(fixed,0)
        need(math.dist(cam.position,standard.position)<1e-9 and
             math.dist(cam.forward,standard.forward)<1e-6 and abs(cam.fov_degrees-standard.fov_degrees)<3e-6,
             'real camera differs from independent source clock/corner sample')
        road_centers={name:tuple(line[3] for line in real_objects[name].world[:3]) for name in pose.receivers}
        for name,center in road_centers.items():
            x,z=map(int,name.rsplit('_',2)[-2:])
            need(center==(-(256*x-128-260)/32,0,f32(256*z-128+f32(64*q))/32),
                 'finite receiver pose deviates from actual translated source tile')
        hit=cpu.renderer.trace(detector,(0,-1,0))
        need(hit is not None and hit.object_id.endswith('_1_1' if i==0 else '_1_0'),'real shifted Z seam selected the wrong owner')
        need(cpu.renderer.trace((detector[0],-1.,detector[2]),(0,1,0),max_distance=1.5) is None and
             cpu.renderer.trace(detector,(0,-1,0),point_occlusion=True,max_distance=1.5) is None,
             'real source CPU receiver cannot shade reverse faces or cast point shadows')
        cam_ray=scene._normalize(cam.forward)
        evidence={'tick':i,'absolute':BEGIN+i,'phase':q,'fov_degrees':cam.fov_degrees,
                  'forward':cam_ray,'corners_max_delta':error,'lights':lights,'receivers':road_centers,
                  'world_seam':{'owner':hit.object_id,'uv':hit.uv},'fhd_pixel':list(region[:2]),
                  'fhd_depth':depth[0] if math.isfinite(depth[0]) else None}
        captures.append(evidence)
    need(abs(captures[-1]['world_seam']['uv'][1]-captures[0]['world_seam']['uv'][1])>70 and
         abs(captures[-1]['fhd_depth']-1.9077466214714263)<1e-5,
         'genuine late source ray or moved finite seam not recovered')
    for i in (-1,0.0,1.0,True,DURATION,DURATION+1):
        refused(lambda:scene.camera_state(cpu.scene,i),'half-open local integer tick')
        refused(lambda:cpu.sample(i,region),'half-open local integer tick')
        refused(lambda:cpu.render_crop(i,region),'half-open local integer tick')
    refused(lambda:cpu.renderer.render_region(0,region,action_tick=1),'shared presentation/action/optical tick')
    refused(lambda:scene.camera_state(cpu.scene,0,action_tick=1),'shared presentation/action tick')

    badcases=[]
    original_prod=road_first.param(raw,'production')
    for label, change, reason in (
        ('shifted absolute source clock',lambda x:x['source_sample_phase']['absolute'].__setitem__(0,BEGIN+1),'absolute cue'),
        ('detached phase',lambda x:x.pop('source_sample_phase'),'complete independent leaf'),
        ('wrong role type',lambda x:x['camera_optics'].__setitem__('version',3),'complete independent leaf'),
        ('duplicate point ownership',lambda x:x['source_pose']['point_lights'].__setitem__(1,'point_7706'),'ownership'),
        ('unbound moving receiver',lambda x:x['source_pose']['receivers'].pop(),'exactly its finite receivers'),
        ('second Shaker',lambda x:x['camera_optics']['layers'].append(x['camera_optics']['layers'][0]),'one original Mode35'),
        ('alternate legacy light motion',lambda x:x.update(source_point_lights={}),'cannot also own'),
    ):
        payload=deepcopy(original_prod); change(payload)
        parsed,rp=document(road_first.set_param(raw,'production',payload),f'{label}.nwgraph')
        refused(lambda:film.FrameOracle(parsed,rp),reason);badcases.append(label)

    for label, parent in (('actor descendant',pose.actor),('receiver descendant',pose.receivers[0])):
        value=deepcopy(scene_value)
        leaf=next(x for x in value['objects'] if x['id']==pose.actor)
        child=deepcopy(leaf); child.update(id='source_descendant_control',parent=parent)
        value['objects'].append(child)
        parsed,rp=document(road_first.set_param(raw,'scene',value),f'{label}.nwgraph')
        refused(lambda:film.FrameOracle(parsed,rp),'cannot have object descendants')
        badcases.append(label)

    source_only='sample-clock crop is source/CPU-only'
    refused(lambda:film.admit_film(original,root),source_only)
    refused(lambda:film.emit(original,root,entry_point='CSMain'),source_only)
    refused(lambda:optics.specialize('',cpu.scene.film_camera_optics,'CSMain',(1920,1080),film.TEMPLATE.parent),
            'source/CPU-only')
    refused(lambda:comp._linked_graph(lambda *unused:raw.encode(),path.name,1920,1080),source_only)
    geometry=dict(id='bank',operator='nw.geom.union',version='1.0.0',children=[
        dict(id='cube_7676_geom',operator='nw.geom.box',version='1.0.0',parameters=dict(half_extents=[.1875]*3)),
        dict(id='event72_road_carrier',operator='nw.geom.box',version='1.0.0',parameters=dict(half_extents=[4,.001953125,4]))])
    import_spec={**original_prod,'format':'nw13.production','version':1,'id':'debris.source',
                 'graph':'source.nwgraph','scene':'source.scene.json','geometry':'source.geometry.json','song':'source.song.json'}
    peers={'source.production.json':json.dumps(import_spec).encode(),
           'source.geometry.json':json.dumps(dict(format='nw13.geometry',schema_version=1,root=geometry)).encode(),
           'source.scene.json':json.dumps(scene_value).encode()}
    refused(lambda:comp._source_graph(lambda name,*unused:peers[name],'source.production.json',1920,1080),source_only)
    clip=comp.Clip('shot','Source CPU only',path.name,0,DURATION,0,raw,{'graph':sha256(raw.encode()).hexdigest()})
    refused(lambda:whole.scene_program(clip,0,16,1,portable_scene=True),source_only)
    with tempfile.TemporaryDirectory(prefix='nw72-source-refusal-') as name:
        out=Path(name)/'forbidden.nwp'
        lookup=compiler.resolve_dxc
        def no_lookup(*args,**kwargs):
            raise AssertionError('attempted DXC despite source-only approval')
        compiler.resolve_dxc=no_lookup
        try:
            refused(lambda:compiler.compile_package(path,out,allow_unpinned_dxc=True),source_only)
            need(not out.exists(),'refused source wrote an executable package')
        finally:
            compiler.resolve_dxc=lookup

    return dict(graph=sha256(raw.encode()).hexdigest(),absolute_window=[BEGIN,END],ticks_audited=DURATION,
                exact_thresholds=list(cuts),frame_controls=captures,typed_invalid_inputs=badcases,
                invalid_tick_paths=18,refused_consumers=['ordinary admission','emit','direct specialization',
                'saved link','imported link','direct scene program','compile-package before DXC'],
                scope='actual source/CPU-only; no package, CI, linked time, native or visual acceptance')


if __name__=='__main__':
    p=ArgumentParser()
    for arg in ('repo','inputs','graph'):p.add_argument('--'+arg,type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(check(a.repo,a.inputs,a.graph),indent=2))
