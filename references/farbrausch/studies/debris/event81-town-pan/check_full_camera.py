"""Bounded standalone Event81 V4 checks, using the exact saved and imported inputs."""
from argparse import ArgumentParser
from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys
import tempfile

import event81 as author

def need(ok, message):
    if not ok:
        raise ValueError(message)


def refused(action, fragment):
    try:
        action()
    except Exception as exc:
        need(fragment in str(exc) or any(fragment in str(x) for x in getattr(exc, 'diagnostics', ())),
             f'wrong refusal: {exc}')
        return
    raise ValueError(f'expected refusal: {fragment}')


def run(repo, inputs, graph):
    sys.path.insert(0,str(repo/'tools'))
    import film_camera_layered as layered
    import film_camera_optics as optics
    import nw03_compiler as compiler
    import nw13_film as film
    import nw20_composition as comp
    import nw20_whole_film as whole

    text=author.entry(repo,inputs,full=True)
    need(text.encode()==graph.read_bytes(),'unexpected rebuilt source leaf')
    doc,diag=compiler.parse_graph_text(text,source_name=str(graph))
    need(doc is not None and not diag,'ordinary parse failed')
    root,=compiler._reachable_shader_roots(doc)
    admitted,_,_=film.admit_film(doc,root)
    camera=admitted[3].film_camera_optics
    need(optics.is_standalone_source_camera_v4(camera) and len(camera.segments)==8 and not camera.layers,
         'wrong typed no-Shaker arm')
    packed=author.read_param(text,'production')['camera_optics']['keys']
    first,last=author.RANGE
    expected=[7286004,7359452,7432900,7506347,7579795,7653242,7726690,7800138,7873585]
    fp=lambda x:struct.unpack('<f',struct.pack('<f',x))[0]
    observed=[]
    for i,absolute in enumerate(expected):
        for delta in (-1,0,1):
            t=absolute+delta
            local=t-first
            q=(147*t//160)*65536//13496
            if not first<=t<last:
                refused(lambda: camera.pose(local),'in-range integer tick')
                observed.append(dict(knot=i,absolute=t,accepted=False))
                continue
            d,j,k=camera.phase_address(local)
            need(d==q-(496<<16) and d==j*327680+k and 0<=k<327680,
                 'whole-integer rational phase or segment mismatch')
            eye,_,zoom=camera.pose(local)
            need(math.isfinite(zoom) and all(math.isfinite(x) for x in eye),'invalid interpolation')
            if delta==0:
                need(j==i and k==0 and tuple(packed[i][1])==eye and zoom==packed[i][3],
                     'authored knot not returned exactly')
            if i==7:
                need(abs(zoom-(1.9999752044677734,2.,2.0000200271606445)[delta+1])<2e-6,
                     'nonuniform cubic mismatch around .875 knot')
            observed.append(dict(knot=i,absolute=t,d=d,segment=j,within=k,zoom=zoom,eye=eye))
    need(camera.terminal_knot()[6]==5.,'exclusive terminal inspection unavailable')
    need(fp((7432900-first)/(last-first))!=.25 and camera.phase_address(7432900-first)[0]==655360,
         'wrong linear clock indistinguishable')
    refused(lambda: camera.phase_address(.5),'in-range integer tick')
    refused(lambda: camera.phase_address(last-first),'in-range integer tick')
    cpu=film.FrameOracle(doc,root)
    one_pixel=(96,96,97,97)
    controls=(-1,0.,1.,True,last-first,last-first+1)
    for invalid in controls:
        refused(lambda:film.scenes.camera_state(admitted[3],invalid),'in-range integer tick')
        refused(lambda:cpu.sample(invalid,one_pixel),'in-range integer tick')
        refused(lambda:cpu.render_crop(invalid,one_pixel),'in-range integer tick')
    for valid in (0,last-first-1):
        a=film.scenes.camera_state(admitted[3],valid)
        _,_,b=cpu.sample(valid,one_pixel)
        need(a==b and a.vertical_tangent>0,'standalone CPU camera or tangent disagree')
    # Whole interval: make sure the integer threshold formula matches the
    # selected branch; Float32 radius cannot change this result.
    for i in range(last-first):
        d,j,_=camera.phase_address(i)
        need(j==sum(d>=k*327680 for k in range(1,8)),'integer branch crossed source knot')
    # Fail closed on a plausible edit with valid stock geometry.
    bad=text.replace('7286004','7286003',1)
    need(bad!=text,'could not create stale source anchor control')
    bad_doc,bad_diag=compiler.parse_graph_text(bad,source_name='wrong-anchor.nwgraph')
    need(bad_doc is not None and not bad_diag,'wrong-anchor control did not reach typed admission')
    bad_root,=compiler._reachable_shader_roots(bad_doc)
    refused(lambda:film.admit_film(bad_doc,bad_root),'closed standalone Event81 Buzz transport')

    source=graph.read_bytes()
    target=graph.name
    prod=author.read_param(text,'production')
    scene=author.read_param(text,'scene')
    union=None
    for cube in sorted({o['geometry'] for o in scene['objects']}):
        line=text.split('node '+cube+' ',1)[1].splitlines()[1].removeprefix('  param half_extents ')
        node=dict(id=cube,operator='nw.geom.box',version='1.0.0',parameters=dict(half_extents=list(map(float,line.split()))))
        union=node if union is None else dict(id=f'geometry_{cube}',operator='nw.geom.union',
                                               version='1.0.0',children=[union,node])
    imported=dict(prod,format='nw13.production',version=1,id='event81.camera',
                  graph='camera.nwgraph',geometry='camera.geometry.json',
                  scene='camera.scene.json',song='camera.song.json')
    assets={'camera.production.json':json.dumps(imported).encode(),
            'camera.geometry.json':json.dumps(dict(format='nw13.geometry',schema_version=1,root=union)).encode(),
            'camera.scene.json':json.dumps(scene).encode()}
    refusal='source-clock zoom v4 is standalone only'
    refused(lambda:comp._linked_graph(lambda *unused:source,target,1920,1080),refusal)
    refused(lambda:comp._source_graph(lambda name,*unused:assets[name],'camera.production.json',1920,1080),refusal)
    with tempfile.TemporaryDirectory(prefix='nodewerk-event81-v4-') as name:
        work=Path(name)
        (work/target).write_bytes(source)
        header=text.split('\nnode ',1)[0]
        for local in (0,1):
            # In range in both cases; need a genuine comp.read refusal, not
            # duration out-of-range or inferred from the source filename.
            length=last-first-local
            saved=header+f'''
node clock nw.film.clock@1.0.0 frequency=initialization residency=logical
node clips nw.film.clip_begin@1.0.0 frequency=initialization residency=logical
node titles nw.film.title_begin@1.0.0 frequency=initialization residency=logical
node shot nw.film.clip@1.0.0 frequency=initialization residency=logical
  param duration {length}
  param local_start {local}
  param label "Standalone camera refused"
  param production {target}
  input previous clips.out
node score nw.film.score@1.0.0 frequency=initialization residency=logical
  param sha256 {'0'*64}
  param source score.song.json
node sequence nw.film.compose@1.0.0 frequency=initialization residency=logical
  input clips shot.out
  input clock clock.out
  input score score.out
  input titles titles.out
'''
            loc=work/f'clip-{local}.nwgraph'
            loc.write_text(saved)
            sd,ds=compiler.parse_graph_text(saved,source_name=str(loc))
            need(sd is not None and not ds,'saved link control did not parse')
            refused(lambda:comp.read(sd),refusal)
            clip=comp.Clip('shot','Standalone camera refused',target,0,length,local,text,
                           {'graph':sha256(source).hexdigest()})
            refused(lambda:whole.scene_program(clip,0,16,1,portable_scene=True),refusal)

        # Actual compiler path: hold DXC and package writing behind sentinels.
        # A deliberate post-specialization change retains plausible markers;
        # the helper must authenticate complete sources and typed role owner.
        legacy=repo/author.BEG/'event82-town/noise-82-town.nwgraph'
        need(legacy.is_file(),'V3 swap control requires the prior authored Event82 leaf')
        old_specialize=film.specialize_common_role
        old_verify=optics.require_prepared_camera_roles
        lookup=compiler.resolve_dxc
        atomic_write=compiler._atomic_write
        roles={}
        role_rows={}
        hit=[]
        checked=[]

        def observe(shaders, *args, **kwargs):
            old_verify(shaders, *args, **kwargs)
            if optics.is_standalone_source_camera_v4(args[0]):
                for row in shaders:
                    role_rows[row.entry_point]=row
                    roles[row.entry_point]=dict(sha256=row.hlsl_sha256,bytes=len(row.hlsl.encode()),
                                                owner=row.specialization_id,order=row.execution_order)

        def fail_write(*args, **kwargs):
            raise RuntimeError('unexpected executable output was reached')

        def before_dxc(*args, **kwargs):
            hit.append('dxclookup')
            raise LookupError('legitimate legacy pair reached DXC boundary')

        def attempt(inp, label, fragment, *, legacy_ok=False):
            out=work/(label+'.nwp')
            prior=len(hit)
            refused(lambda:compiler.compile_package(inp,out),fragment)
            need(not out.exists() and len(hit)==prior+int(legacy_ok),label+' crossed refusal boundary')
            checked.append(label)

        def corrupt(entry, old, new):
            def rewritten(primary, scene, role, extent):
                body=old_specialize(primary,scene,role,extent)
                if role==entry:
                    need(body.count(old)==1,'mutation control was not bound to exact source')
                    body=body.replace(old,new,1)
                return body
            return rewritten

        try:
            optics.require_prepared_camera_roles=observe
            compiler.resolve_dxc=before_dxc
            compiler._atomic_write=fail_write
            attempt(graph,'v4-good-source-only','source-clock zoom v4 is source/CPU-only')
            need(set(roles)=={'CSMain','FilmPrepare','FilmRefit'},'missing actual V4 compiler source role')
            film.specialize_common_role=corrupt('CSMain',optics.BUZZ_MARKER,'// stripped expected V4 discriminator')
            attempt(graph,'expected-v4-with-stale-v3-role','stale or mixed V3/V4 prepared camera pair')
            film.specialize_common_role=corrupt('FilmPrepare','#define NW_BUZZ_START 7286004u',
                                              '#define NW_BUZZ_START 7286003u')
            attempt(graph,'same-marker-wrong-clock','FilmPrepare role source differs')
            film.specialize_common_role=corrupt('CSMain','float2 uv=(float2(localPixel)+jitter)/float2(',
                                              'float2 uv=2*(float2(localPixel)+jitter)/float2(')
            attempt(graph,'same-marker-wrong-aperture','CSMain role source differs')
            film.specialize_common_role=old_specialize
            def wrong_owner(shaders, *args, **kwargs):
                altered=[replace(row,specialization_id='different.owner') if row.entry_point=='CSMain' else row
                         for row in shaders]
                observe(altered,*args,**kwargs)
            optics.require_prepared_camera_roles=wrong_owner
            attempt(graph,'wrong-role-owner','CSMain role owner or order differs')
            optics.require_prepared_camera_roles=observe
            def swapped(primary, scene, entry, extent):
                return role_rows[entry].hlsl if entry!='FilmRefit' else old_specialize(primary,scene,entry,extent)
            film.specialize_common_role=swapped
            attempt(legacy,'expected-v3-with-actual-v4-pair','stale or mixed V3/V4 prepared camera pair')
            film.specialize_common_role=old_specialize
            attempt(legacy,'unchanged-v3-accepted','legitimate legacy pair reached DXC boundary',legacy_ok=True)
        finally:
            film.specialize_common_role=old_specialize
            optics.require_prepared_camera_roles=old_verify
            compiler.resolve_dxc=lookup
            compiler._atomic_write=atomic_write
    return dict(graph=sha256(source).hexdigest(),node_count=len(doc.nodes),source_window=[first,last],
                coefficient_bytes=8*32*4,prepare_work=camera.prepare_work,numeric_witnesses=observed,
                checked_link_controls=['saved leaf','imported production','normal full','normal crop',
                                       'direct full','direct crop'],
                compile_controls=checked, roles=roles,
                cpu_controls=dict(in_range=[0,last-first-1],invalid_public_paths=len(controls)*3),
                limits='Source/CPU only. No package or DXIL produced, no hardware, visual parity or activation.')


if __name__=='__main__':
    a=ArgumentParser()
    for arg in ('repo','inputs','graph'):a.add_argument('--'+arg,type=Path,required=True)
    opt=a.parse_args()
    print(json.dumps(run(opt.repo,opt.inputs,opt.graph),indent=2))
