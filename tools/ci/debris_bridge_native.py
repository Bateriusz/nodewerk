"""Disposable Windows WARP proof for the neutral Debris Common bridge controls."""
from copy import deepcopy
from dataclasses import replace
from functools import partial
from hashlib import sha256
from pathlib import Path
from struct import unpack
from tempfile import mkdtemp
import argparse
import json
from math import isfinite
import os
import shutil
import sys
import time

import bunt_film_native as capture
import bunt_raster_native as stock
import focused_native_setup as setup
import native_wait_observation as waits
import nw03_compiler as compiler
import nw13_film as film
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as wire
import runner_budget
from film_role_demand import SharedCommonReplay, authored_cues, known_material_markers, resolve
from screen_layer_subtract_native import owned_environment, verify_reader_inputs
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive
from start004_focused import digest_environment, evidence_root, verify_session

ROOT = stock.ROOT
SELECTOR = 'tests/focused_debris_bridge_native.py::test_bridge_common_contracts'
ROLE = 'focused-debris-bridge-common-v1'
EVIDENCE = 'debris-bridge-common'
FIXTURE = 'fixtures/nw13/quad-fracture/bridge-common-native.nwgraph'
INPUTS = (FIXTURE, 'tests/focused_debris_bridge_native.py', 'tools/ci/debris_bridge_native.py')
PIN = '1.8.2407.7'
SETUP_SECONDS = 180
EXPORT_SECONDS = 145
CAPTURE_SECONDS = 120
EVIDENCE_SECONDS = 30
RETENTION_CLEANUP_SECONDS = 8
CLEANUP_SECONDS = 30
INNER_RETIREMENT_SECONDS = setup.CLEANUP_SECONDS
CHILD_EXIT_SECONDS = 2
WAIT_MS = 5000
SMALL = (64,48)
FHD = (1920,1080)
START, MOVED, SHAKE, DURATION = 0,2000,2300,2400
SEED_SHA256 = 'c0f868bd79c085d6e068eea3c5665ab544ce5a04dd36fdb473ab82a03d6a2096'
TICKS = {
    'prepared': (START,MOVED),
    'immutable': (MOVED,),
    'other-light': (MOVED,),
    'exclude-rank-0': (MOVED,),
    'exclude-rank-1': (MOVED,),
    'optics': (SHAKE,),
    'no-roll': (SHAKE,),
}
LIMIT = sum(map(len,TICKS.values()))
ROLE_COUNTS = {**dict.fromkeys(TICKS,3),'linked':4}
SITES = (
    ('motion',('prepared',START),('prepared',MOVED),(36,18),0,(.58,.63)),
    ('selected-light',('prepared',MOVED),('other-light',MOVED),(31,12),0,(-.48,-.42)),
    ('rank-0',('prepared',MOVED),('exclude-rank-0',MOVED),(36,29),2,(.17,.21)),
    ('rank-1',('prepared',MOVED),('exclude-rank-1',MOVED),(44,35),0,(.077,.102)),
    ('rank-0-cross',('prepared',MOVED),('exclude-rank-1',MOVED),(36,29),2,(-.0005,.0005)),
    ('rank-1-cross',('prepared',MOVED),('exclude-rank-0',MOVED),(44,35),0,(-.0005,.0005)),
    ('roll',('optics',SHAKE),('no-roll',SHAKE),(46,9),2,(-6.07,-5.78)),
)


def need(ok,reason):
    if not ok:
        raise ValueError('Debris bridge Common: '+reason)


def context():
    identity = setup.focused_context(SELECTOR)
    need(setup.development.selectors(os.environ['FOCUSED_TESTS_JSON'])==[SELECTOR],
         'select exactly the Debris bridge proof')
    return identity


def digest(raw):
    return sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'))


def variant(source,role):
    need(role in {*TICKS,'linked-child'},'unexpected neutral source role')
    document=deepcopy(source)
    root=document.nodes['film']
    scene=json.loads(root.params['scene'][0])
    controls=json.loads(root.params['production'][0])
    if role not in ('optics','no-roll','linked-child'):
        del controls['camera_optics']
        scene['cameras'][0]['shots'][0]['projection']['aspect']=4/3
    if role=='immutable':
        sample=scene['objects'][1]
        far=dict(sample,id='offscreen_stock_extent',transform=dict(sample['transform'],position=[300000,.8,.8]))
        scene['objects'].append(far)
        scene['bounds']['maximum'][0]=400000
    if role=='other-light':
        controls['point_shadow_casters']['lights']=['other']
    if role.startswith('exclude-rank-'):
        controls['point_shadow_casters']['exclude'].append('cells:'+role[-1])
    if role=='no-roll':
        controls['camera_optics']['amplitude'][2]=0
    if role=='linked-child':
        controls['rendering'].update(width=FHD[0],height=FHD[1])
        document.settings.update(nw05_output_width=str(FHD[0]),nw05_output_height=str(FHD[1]))
    root.params['scene']=[canonical(scene)]
    root.params['production']=[canonical(controls)]
    return document


def stage(seed,folder):
    import nw13_audio as audio

    need(stock.digest(seed)==SEED_SHA256,'unexpected neutral fixture bytes')
    folder.mkdir()
    document=compiler.load_graph(seed)
    graphs={}
    for arm in (*TICKS,'linked-child'):
        path=folder/(arm+'.nwgraph')
        path.write_text(compiler.emit_semantic_graph_text(variant(document,arm)),encoding='utf-8',newline='\n')
        graphs[arm]=path
    score=dict(format='nw13.instrument-sequence',version=2,tick_rate_hz=48000,duration_ticks=DURATION,
               instruments=[dict(id='tone',waveform='sine',gain=.4,pan=0,seed=4,
                                 envelope=dict(attack_ticks=24,decay_ticks=0,sustain=1,release_ticks=48),
                                 filter=dict(type='one_pole_lowpass',cutoff_hz=8000))],
               tracks=[dict(id='tone',bus='music',notes=[dict(instrument='tone',tick=0,
                           frequency_millihz=261626,duration=100,velocity=0)])])
    (folder/'marker.song.json').write_text(canonical(score)+'\n',encoding='utf-8',newline='\n')
    header='\n'.join(seed.read_text(encoding='utf-8').splitlines()[:2])
    master=folder/'linked.nwgraph'
    master.write_text(header+f'''

node clock nw.film.clock@1.0.0 frequency=initialization residency=logical
node clips nw.film.clip_begin@1.0.0 frequency=initialization residency=logical
node cue nw.film.clip@1.0.0 frequency=initialization residency=logical
  param production "linked-child.nwgraph"
  param label "Neutral mixed Common fixture"
  param local_start 0
  param duration {DURATION}
  input previous clips.out
node titles nw.film.title_begin@1.0.0 frequency=initialization residency=logical
node score nw.film.score@1.0.0 frequency=initialization residency=logical
  param source "marker.song.json"
  param sha256 "{digest(audio.compile_to_nwas(score))}"
node sequence nw.film.compose@1.0.0 frequency=initialization residency=logical
  input clips cue.out
  input titles titles.out
  input clock clock.out
  input score score.out
''',encoding='utf-8',newline='\n')
    return {**graphs,'linked':master,'score':folder/'marker.song.json'}


def read_frame(path):
    raw=path.read_bytes()
    lanes=SMALL[0]*SMALL[1]*4
    need(len(raw)==lanes*4,'wrong RGBA32F extent')
    values=unpack(f'<{lanes}f',raw)
    need(all(map(isfinite,values)) and all(alpha==1 for alpha in values[3::4]),'nonfinite or transparent capture')
    need(any(any(values[i:i+3]) for i in range(0,lanes,4)),'empty neutral capture')
    return values


def observations(folder):
    images={(arm,tick):read_frame(folder/arm/f'tick_{tick}.rgba32f') for arm,ticks in TICKS.items() for tick in ticks}

    def pixel(frame,site):
        x,y=site
        offset=4*(y*SMALL[0]+x)
        return list(images[frame][offset:offset+3])

    signed={}
    for name,before,after,site,channel,interval in SITES:
        old,new=pixel(before,site),pixel(after,site)
        delta=new[channel]-old[channel]
        need(interval[0]<=delta<=interval[1],'wrong signed control at '+name)
        signed[name]=dict(site=list(site),channel=channel,old=old,new=new,delta=delta)
    front,back=(pixel(('prepared',MOVED),site) for site in ((10,39),(53,39)))
    need(8<=front[0]<8.08 and max(front[1:])<.08 and .36<back[0]<.46,'finite positive-front and negative-front owners differ')
    need(signed['roll']['old'][2]>=8 and 2.0<signed['roll']['new'][2]<2.26,'roll edge did not cross the fixed blue receiver')
    for arm in ('optics','no-roll'):
        image=images[arm,SHAKE]
        for start,end in ((0,8),(40,48)):
            need(image[start*256:end*256]==(0.,0.,0.,1.)*(end-start)*64,'wrong 64x32 opaque aperture')
        need(any(pixel((arm,SHAKE),site)[0]>.4 for site in ((31,8),(31,39))),'aperture has no owned boundary-row content')
    reference=images['prepared',MOVED]
    swept=images['immutable',MOVED]
    error=max(abs(a-b) for a,b in zip(reference,swept,strict=True))
    need(error<=.0005,'different color from prepared and immutable BVHs')
    return dict(signed=signed,front=front,back=back,aperture=[0,8,64,32],bvh_max_abs=error,frames=len(images))


def raw_present(model):
    owners=[op.operands[0].value for op in model.frame if op.opcode=='frame.present']
    need(len(owners)==1,'native direct must have one package present owner')
    output,=(r for r in model.resources if r.resource_id==owners[0])
    need((output.kind,output.format,output.usage,output.size_bytes)==
         ('buffer','DXGI_FORMAT_R32_UINT','uav',SMALL[0]*SMALL[1]*16),'expected a raw packed four-float image')
    return output.resource_id


def export_one(role, scratch, cutoff, retirement_cutoff):
    identity = context()
    prepared = setup.read(scratch/'runtime.json')
    need(prepared['identity'] == identity, 'foreign minimal runtime predecessor')
    files = prepared['tools']['files']
    tools = {name:files[path] for name,path in zip(('dxc','dxcompiler.dll','dxil.dll'),setup.DXC_FILES,strict=True)}
    tools['nw02'] = prepared['nw02']
    source = Path(prepared['sources'][role])
    owner = setup.guard.Deadline(cutoff, role+' compile')
    retirement = setup.guard.Deadline(retirement_cutoff, role+' compiler retirement')
    setup.guard.verify_tools(tools, owner)
    output = Path.cwd()/('linked' if role == 'linked' else role+'.nwp')
    entry = [sys.executable, '-B', ROOT/'tools/nodewerkc.py']
    args = (['export',source,output,'--render-profile','1080p'] if role == 'linked' else
            ['compile-package',source,output])
    env = digest_environment(identity, Path(tools['nw02']['path']), tools['nw02']['sha256'])
    setup.setup_command(owner, retirement, [*entry,*args,'--dxc',tools['dxc']['path']], cwd=Path.cwd(), env=env,
        log=scratch/'evidence/logs'/(role+'.log'), timeout=owner.remaining('compile launch'))
    package = output/'film.nwp' if role == 'linked' else output
    model = wire.decode_package(package.read_bytes(), allow_dev=False)
    need(model.capability.toolchain_identity=='dxc:'+PIN and len(model.shaders)==ROLE_COUNTS[role],
         'unbound native release or unexpected role count')
    owner.call('retain original native package', shutil.copyfile, package, scratch/'evidence/packages'/(role+'.nwp'))


def verify_upload_ring(model, stats):
    resources = {resource.resource_id:resource for resource in model.resources}
    uploads = [resources[op.operands[0].value] for op in model.initialization if op.opcode=='init.upload_resource']
    need(uploads and not model.history and all(resource.kind=='buffer' for resource in uploads), 'foreign upload ABI')
    alignment = 65536
    per_slot = alignment*((max(item.size_bytes for item in uploads)+alignment-1)//alignment)
    uploaded=stats.get('engine_upload_bytes')
    need(type(uploaded) is int and uploaded==2*per_slot,'engine upload ring differs from actual aligned buffer envelope')
    return uploaded


def capture_upload_ring(path,adapter,package_sha,ordinal,model):
    # The stock verifier normalizes the reader fields and does not return upload telemetry.
    raw=path.read_bytes()
    capture.readback_stats_bytes(raw,adapter,package_sha,ordinal,offline_frame_wait_ms=WAIT_MS,extent=SMALL)
    return verify_upload_ring(model,capture.rs.load(raw))


def frames(folder,measured,models):
    hashes=measured['packages']
    need(measured['frames_submitted'] == measured['frames_captured'] == LIMIT and
         measured['adapter']['adapter_is_software'], 'incomplete software capture')
    per_role = {}
    for (role,ticks), session in zip(TICKS.items(),measured['sessions'],strict=True):
        directory = folder/role
        verify_session(directory, session, ticks, measured['adapter'], hashes[role], SMALL)
        expected = {'stats.json','stderr.log','commands.jsonl'} | {
            name for tick in ticks for name in (f'tick_{tick}.rgba32f',f'tick_{tick}.stats.json')}
        need({p.name for p in directory.iterdir()} == expected, 'capture custody differs for '+role)
        journal = (directory/'commands.jsonl').read_bytes()
        pending, acks, submitted = waits._command_state(journal,{role:ticks},hashes[role],(directory/'stderr.log').stat().st_size)
        need(pending is None and tuple(acks) == ticks and submitted == len(ticks)
             and len(journal.splitlines()) == 2*len(ticks)+2, 'invalid capture command journal')
        model=models[role]
        uploaded=capture_upload_ring(directory/'stats.json',measured['adapter'],hashes[role],len(ticks),model)
        for count,(tick,row) in enumerate(zip(ticks,session['captures'],strict=True),1):
            frame = directory/f'tick_{tick}.rgba32f'
            stats = directory/f'tick_{tick}.stats.json'
            need(capture_upload_ring(stats,measured['adapter'],hashes[role],count,model)==uploaded,
                 'readback upload ring differs from retired session: '+role)
            need(row['tick'] == tick and row['sha256'] == stock.digest(frame)
                 and row['stats_sha256'] == stock.digest(stats), 'changed original frame/statistics bytes')
        per_role[role]=dict(frames=len(session['captures']),raw_present_id=raw_present(models[role]),
                            engine_upload_bytes=uploaded)
    return per_role


def windows_phase(phase, scratch, cutoff, retirement_cutoff):
    identity = context()
    evidence = scratch/'evidence'
    work = setup.guard.Deadline(cutoff, phase)
    retirement = setup.guard.Deadline(retirement_cutoff, phase+' retirement')
    stock._command_deadline = cutoff
    if phase == 'runtime':
        started = time.monotonic()
        tools = setup.prepare_reader_runtime(evidence/'setup',scratch,identity,work,retirement,minimal=True)
        helper = scratch/'runtime/nw_graph_cli.exe'
        authenticated = dict(path=str(helper),sha256=stock.digest(helper))
        with compiler._verified_nw02_executable(helper,helper.parent,expected_hash=authenticated['sha256']):
            graphs = work.call('stage exact neutral sources',stage,ROOT/FIXTURE,scratch/'source')
        work.call('retain verified runtime authority',stock.save,scratch/'runtime.json',dict(identity=identity,
            tools=tools,nw02=authenticated,started=started,sources={role:str(path) for role,path in graphs.items()}))
        return
    prepared = setup.read(scratch/'runtime.json')
    need(prepared['identity'] == identity,'foreign focused runtime')
    if phase == 'reader':
        setup.build_reader(evidence/'setup',scratch,identity,extra_inputs=INPUTS,setup_seconds=SETUP_SECONDS,
            expires=retirement_cutoff,
            prepared_runtime=(prepared['started'],prepared['tools'],prepared['nw02']))
        return
    if phase == 'graphics':
        setup.prepare_graphics_tools(evidence/'setup',work,retirement)
        return
    need(phase=='capture','foreign capture phase')
    capture_phase(scratch,work,retirement)


def phase_owner(envelope, cutoff):
    now = time.monotonic()
    work_end = min(cutoff,envelope.work_end,envelope.hard_end-CLEANUP_SECONDS)
    need(work_end>now,'phase expired before launch')
    retired = work_end+INNER_RETIREMENT_SECONDS
    outer_ends = retired+CHILD_EXIT_SECONDS
    outer_cleanup = CLEANUP_SECONDS-INNER_RETIREMENT_SECONDS-CHILD_EXIT_SECONDS
    outer_work = outer_ends-now
    owner = runner_budget.OwnedBuilds(outer_work,outer_work,outer_work,outer_cleanup,
                                     hard_end=work_end+CLEANUP_SECONDS)
    return owner,work_end,retired


def retain_evidence(scratch,out,hard_end,*,complete):
    now = time.monotonic()
    end = min(hard_end,now+EVIDENCE_SECONDS)
    work = end-now-RETENTION_CLEANUP_SECONDS
    need(work>0,'evidence transfer reserve expired; original scratch preserved')
    owner = runner_budget.OwnedBuilds(work,work,work,RETENTION_CLEANUP_SECONDS,hard_end=end)
    transfer = Path(mkdtemp(prefix=EVIDENCE+'-transfer-',dir=os.environ['RUNNER_TEMP'])).resolve()
    mode = 'complete' if complete else 'first-failure'
    owner.call(EVIDENCE+'/'+mode+'-evidence',owner.family(),[sys.executable,'-B',__file__,
        '_transfer',mode,scratch,out,str(owner.work_end)],cwd=transfer,env=owned_environment(transfer,1),phase='build')


def transfer_evidence(mode,scratch,out,cutoff):
    context()
    need(scratch.resolve().is_relative_to(Path(os.environ['RUNNER_TEMP']).resolve())
         and not scratch.is_relative_to(ROOT) and out.resolve() == ROOT/'build/pr-focused/evidence'/EVIDENCE,
         'unconfined focused evidence transfer')
    work = setup.guard.Deadline(cutoff,'bounded original proof retention')
    source = scratch/'evidence'
    skipped = set()
    if mode=='first-failure':
        skipped.add('receipt.json')
        critical = source/'native-first-failure'
        if critical.is_dir():
            work.call('retain the first native role and bounded journal before bulk files',shutil.copytree,
                      critical,out/critical.name,dirs_exist_ok=True)
            skipped.add(critical.name)
        progress = source/'capture-progress.json'
        if progress.is_file():
            work.call('retain last retired native progress',shutil.copyfile,progress,out/progress.name)
            skipped.add(progress.name)
    def ignore(path,names):
        return skipped if Path(path)==source else set()
    work.call('copy retired evidence',shutil.copytree,source,out,dirs_exist_ok=True,ignore=ignore)
    if mode=='complete':
        work.call('retire private proof path',shutil.rmtree,scratch)


def packages(folder):
    need({p.name for p in folder.iterdir()}=={name+'.nwp' for name in ROLE_COUNTS},'foreign package inventory')
    models={}
    for name,count in ROLE_COUNTS.items():
        raw=(folder/(name+'.nwp')).read_bytes()
        model=wire.decode_package(raw,allow_dev=False)
        need(wire.encode_package(model)==raw and len(model.shaders)==count and
             model.capability.toolchain_identity=='dxc:'+PIN,'wrong native package or shader roster: '+name)
        models[name]=model
    return models


def capture_phase(scratch,work,retirement):
    identity=context()
    evidence=scratch/'evidence'
    runtime=setup.read(scratch/'runtime.json')
    bound=setup.read(evidence/'setup/setup.json')
    need(bound['identity']==runtime['identity']==identity,'foreign prepared runtime or reader')
    tools=bound['tools']
    setup.guard.verify_tools(tools,work)
    models=work.call('read exact native packages',packages,evidence/'packages')
    retained=evidence/'reader-inputs'
    retained.mkdir()
    for name in ('reader','nw02'):
        path=Path(tools[name]['path'])
        work.call('retain '+name,shutil.copyfile,path,retained/path.name)
    for name in setup.RUNTIME_HEADERS:
        work.call('retain '+name,shutil.copyfile,scratch/'runtime/shaders/generated'/name,retained/name)
    verify_reader_inputs(retained,bound)
    result=dict(identity=identity,packages={name:stock.digest(evidence/'packages'/(name+'.nwp')) for name in models},
                sources={name:stock.digest(Path(path)) for name,path in runtime['sources'].items()},
                sessions=[],frames_submitted=0,frames_captured=0)
    for role,ticks in TICKS.items():
        package=evidence/'packages'/(role+'.nwp')

        def record(tick,path,elapsed,stats):
            snapshot=path.with_suffix('.stats.json')
            shutil.copyfile(path.parent/'stats.json',snapshot)
            return dict(sha256=stock.digest(path),stats_sha256=stock.digest(snapshot),elapsed_ms=elapsed)

        print(f'START Debris bridge Common {role} ticks={ticks}',flush=True)
        try:
            capture._capture_session(Path(tools['reader']['path']),package,ticks,evidence/'frames'/role,result,record,
                frame_limit=LIMIT,observation_role=role,observation_roles=TICKS,deadline=retirement.expires,
                extent=SMALL,validation=True,warp_only=True,offline_frame_wait_ms=WAIT_MS,
                startup_seconds=25,frame_seconds=20,shutdown_seconds=15,cleanup_seconds=INNER_RETIREMENT_SECONDS,
                graceful_quit_seconds=10)
        except BaseException as first:
            try:
                keep=setup.guard.Deadline(retirement.expires+CHILD_EXIT_SECONDS-.5,'first native cause retention')
                files,details=capture._failure_diagnostics(scratch,first,result)
                folder=evidence/'native-first-failure'
                folder.mkdir()
                for name,raw in files.items():
                    keep.call('retain bounded '+name,(folder/name).write_bytes,raw)
                keep.call('retain first native cause',setup.guard.save_failure,folder/'failure.json',
                          dict(identity=identity,role=role,ticks=ticks,submitted=result['frames_submitted'],
                               captured=result['frames_captured'],details=details))
            except Exception as second:
                first.add_note('failed to retain first native cause: '+str(second))
            raise
        print(f'END Debris bridge Common {role}',flush=True)
        setup.guard.seal(evidence/'capture-progress.json',result,work)
    result['frame_stats']=work.call('authenticate retired commands and frame bytes',frames,evidence/'frames',result,models)
    result['observations']=work.call('check frozen signed observations',observations,evidence/'frames')
    result['status']='passed'
    setup.guard.verify_tools(tools,work)
    setup.guard.seal(evidence/'receipt.json',result,work)


def produce():
    identity=context()
    out=evidence_root(EVIDENCE)
    scratch=Path(mkdtemp(prefix=EVIDENCE+'-',dir=os.environ['RUNNER_TEMP'])).resolve()
    need(not scratch.is_relative_to(ROOT),'private evidence lies in checkout')
    for member in ('setup','frames','packages','logs'):
        (scratch/'evidence'/member).mkdir(parents=True,exist_ok=True)
    total=SETUP_SECONDS+EXPORT_SECONDS+CAPTURE_SECONDS+EVIDENCE_SECONDS
    owner=runner_budget.OwnedBuilds(total,SETUP_SECONDS,max(EXPORT_SECONDS,CAPTURE_SECONDS),CLEANUP_SECONDS)
    phase='shared minimal runtime'

    def command(name,slots,family,cutoff,*,mode='_windows'):
        directory=scratch/(name+'-child')
        directory.mkdir()
        child,work_end,retired=phase_owner(owner,cutoff)
        child.call(EVIDENCE+'/'+name,family,[sys.executable,'-B',__file__,mode,name,scratch,str(work_end),str(retired)],
                   cwd=directory,env=owned_environment(directory,slots),phase='build')

    try:
        setup_end=time.monotonic()+SETUP_SECONDS-setup.CLEANUP_SECONDS
        command('runtime',runner_budget.hosted_build_slots(),owner.family(),setup_end)
        phase='stock reader, Graphics Tools and eight ordinary exports'
        export_end=time.monotonic()+EXPORT_SECONDS
        tasks=[(EVIDENCE+'/'+name,ROLE,partial(command,name,cutoff=setup_end)) for name in ('reader','graphics')]
        tasks.extend((EVIDENCE+'/'+arm,ROLE,partial(command,arm,cutoff=export_end,mode='_export')) for arm in ROLE_COUNTS)
        runner_budget.run_independent_owned(tasks,owner=owner).require_success()
        phase='eight serial WARP observations'
        command('capture',1,owner.family(),min(owner.work_end-EVIDENCE_SECONDS,time.monotonic()+CAPTURE_SECONDS))
        phase='retired evidence transfer'
        retain_evidence(scratch,out,owner.hard_end-RETENTION_CLEANUP_SECONDS,complete=True)
        setup.seal(out,ROLE,identity,setup.guard.Deadline(owner.hard_end,'seal original native proof'))
    except BaseException as first:
        describe=dict(identity=identity,status='stopped',phase=phase,reason=str(first),scratch=scratch.name)
        try:
            setup.guard.save_failure(out/'receipt.json',describe)
            if (scratch/'evidence').is_dir():
                retain_evidence(scratch,out,owner.hard_end,complete=False)
        except Exception as second:
            first.add_note('failed to retain first failure: '+str(second))
        raise


def direct_roles(document):
    root,=compiler._reachable_shader_roots(document)
    data,dispatch,_=film.admit_film(document,root)
    initial,issues=compiler.lower_to_fused_hlsl(document,point_shadow_primary=False)
    need(len(initial)==1 and not issues and dispatch.extent==SMALL,'unexpected ordinary direct model')
    sample=replace(initial[0],execution_order=2)
    roles=(sample,replace(sample,specialization_id=sample.specialization_id+'.prepare',entry_point='FilmPrepare',execution_order=0),
           replace(sample,specialization_id=sample.specialization_id+'.refit',entry_point='FilmRefit',execution_order=1))
    roles=[replace(row,hlsl=film.specialize_common_role(row.hlsl,data[3],row.entry_point,dispatch.extent)) for row in roles]
    hlsl=roles[0].hlsl
    need('#define TONEMAP_ENABLED 0' in hlsl.splitlines() and '#define FILM_CAPTURE_DEPTH 0' in hlsl.splitlines()
         and 'asuint(float4(color,1))' in hlsl,'native proof needs linear opaque float output')
    return roles,dispatch


def direct_model(document,model,raw):
    roles,dispatch=direct_roles(document)
    actual={role.specialization_key:dict(blob=shader.blob) for role,shader in zip(roles,model.shaders,strict=True)}
    expected=compiler._build_package(document,roles,actual,semantic_digest=document.semantic_identity().digest,
        dxc_identity='dxc:'+PIN,dxc_version=PIN,optimization='O2',release=True,film_dispatch=dispatch)
    need(expected==model and wire.encode_package(expected)==raw,'wrong exact typed direct model')
    raw_present(model)
    return roles


def linked_model(document,model,raw):
    program=composition.read(document)
    cue,=program.clips
    need((cue.start,cue.end,cue.local_start,program.end,program.score_end)==(0,DURATION,0,DURATION,DURATION),
         'wrong linked cue and score clocks')
    atlas=whole.overlay_atlas(program,FHD)
    resources,params,init,instructions,selected,roles,_=whole.lower_program(document,program,atlas,FHD)
    roots=whole.program_roots(selected)
    root_ids=whole.shader_root_ids(init)
    shaders=[wire.ShaderRecord(i,s.entry_point,s.target,a.blob,root_ids[i],s.family,*s.thread_group)
             for i,(s,a) in enumerate(zip(roles,model.shaders,strict=True),1)]
    fingerprint=dict(graph=document.semantic_identity().digest,dxil=PIN,optimization='O2',
        scenes=[cue.sources],shaders=[(s.hlsl_sha256,s.entry_point,s.target) for s in roles],
        overlay_sha256=digest(atlas),score_sha256=digest(program.score))
    capability=wire.CapabilityRecord(**wire.derive_capability_requirements(resources,init,instructions,shaders,roots),
        toolchain_dxc_version=PIN,toolchain_identity='dxc:'+PIN,
        compiler_fingerprint='sha256:v1:'+digest(wire.canonical_json_bytes(fingerprint)),
        emitted_shader_targets=tuple(sorted({s.target for s in roles})),
        required_init_instructions=tuple(sorted({op.opcode for op in init})),
        required_frame_instructions=tuple(sorted({op.opcode for op in instructions})))
    capability=replace(capability,profile_fingerprint=capability.computed_profile_fingerprint())
    expected=wire.NwpPackage(capability,resources,init,instructions,params,shaders,roots,
                             audio_song=program.score,flags=wire.AUDIO_EXTENSION_FLAG)
    need(expected==model and wire.encode_package(expected)==raw,'wrong exact typed linked model')
    demands=resolve(instructions,roles,tuple(authored_cues(program)),known_markers=known_material_markers())
    need({(d.slot,d.entry) for d in demands}=={(1,'CSMain'),(2,'FilmPrepare'),(3,'FilmRefit')} and
         roles[3].entry_point=='FilmCompose','overlapping source owners lost or duplicated a linked role')
    return roles


def role_key(role):
    return role.hlsl_sha256,role.entry_point,role.target,role.family,role.thread_group


def replay_control(engine,replay,expected,donor,baseline):
    need(replace(donor,blob=baseline.blob)==baseline and donor.blob!=baseline.blob,
         'control must preserve entry/target/binding and change actual DXIL')
    try:
        engine.verify(hlsl=expected.hlsl,slot=replay.ordinals[role_key(expected)],actual_dxil=donor.blob,
                      entry_point=expected.entry_point)
    except ValueError as rejected:
        need('differs from independently compiled program' in str(rejected),
             'donor rejected before exact independently compiled program comparison')
        return dict(entry=expected.entry_point,actual_donor_sha256=digest(donor.blob),diagnostic=str(rejected))
    raise ValueError('same-entry wrong Common shader accepted')


def replay_programs(scratch,folder,graphs,models,work,archive):
    report,generated={},{}
    with shared_replay_archive(scratch/'replay.tar.gz',owned_group=True), SolidSurfaceReplay(archive=archive,expires=work.expires) as engine:
        replay=SharedCommonReplay(engine)
        slot=0
        for arm,model in models.items():
            raw=work.call('read '+arm,(folder/(arm+'.nwp')).read_bytes)
            document=work.call('parse '+arm,compiler.load_graph,graphs[arm])
            reconstruct=linked_model if arm=='linked' else direct_model
            roles=work.call('bind complete typed '+arm,reconstruct,document,model,raw)
            report[arm]=[]
            generated[arm]=roles
            for role,binary in zip(roles,model.shaders,strict=True):
                work.remaining('bind '+arm+' actual role '+role.entry_point)
                match,_,_=replay.verify(slot,role,binary,compositor=role.entry_point=='FilmCompose')
                slot+=1
                report[arm].append(dict(entry=role.entry_point,hlsl_sha256=role.hlsl_sha256,**match))
        metrics=engine.metrics()
        need(slot==sum(ROLE_COUNTS.values())==metrics['matched_slots'] and metrics['distinct_compiles']==16,
             'wrong authenticated Common role and semantic compile counts')
        controls={}
        for name,expected_arm,donor_arm,ordinal in (
            ('foreign-light-selector','prepared','other-light',0),
            ('camera-roll-removed','optics','no-roll',1),
            ('wrong-aperture','optics','prepared',0),
        ):
            controls[name]=replay_control(engine,replay,generated[expected_arm][ordinal],models[donor_arm].shaders[ordinal],
                                          models[expected_arm].shaders[ordinal])
        need(engine.metrics()['matched_slots']==metrics['matched_slots'] and
             engine.metrics()['distinct_compiles']==metrics['distinct_compiles'],'same-entry donors changed replay counts')
    return dict(roles=report,metrics=metrics,rejected_actual_windows_donors=controls)


def receive(evidence,focused_receipt,expected,scratch,archive,cutoff,helper):
    work=setup.guard.Deadline(cutoff,'independent Debris Common reception')
    metadata=setup.read(helper/'graph-helper.json')
    pinned={'src/graph/nw_graph.h',*(Path(path).relative_to(ROOT).as_posix() for path in compiler._nw02_digest_sources())}
    need(set(metadata['source_sha256'])==pinned,'foreign authenticated Linux NW-02 source inventory')
    for name,value in metadata['source_sha256'].items():
        need(stock.digest(ROOT/name)==value,'Linux graph helper source differs: '+name)
    identity=work.call('authenticate exact native attempt and original archive',setup.receive,
                       evidence,focused_receipt,ROLE,SELECTOR,expected)
    need({p.name for p in evidence.iterdir()}=={setup.payload.FILE,'setup','reader-inputs','packages','frames',
         'logs','capture-progress.json','receipt.json'},'foreign native evidence membership')
    bound,_=work.call('bind actual stock reader and compiler',setup.verify_setup,evidence/'setup',identity,
                      extra_inputs=INPUTS,setup_seconds=SETUP_SECONDS)
    work.call('bind consumable Windows reader inputs',verify_reader_inputs,evidence/'reader-inputs',bound)
    result=setup.read(evidence/'receipt.json')
    need(result['identity']==identity and result['status']=='passed','wrong native outcome identity')
    models=work.call('receive complete typed packages',packages,evidence/'packages')
    need(result['packages']=={arm:stock.digest(evidence/'packages'/(arm+'.nwp')) for arm in models},'wrong package hashes')
    stats=work.call('recheck original frame evidence',frames,evidence/'frames',result,models)
    observed=work.call('recheck signed frozen observations',observations,evidence/'frames')
    need(stats==result['frame_stats'] and observed==result['observations'],'recorded native observations differ')
    with compiler._verified_nw02_executable(helper/'nw_graph_cli',helper,expected_hash=metadata['sha256']):
        graphs=work.call('regenerate exact source arms',stage,ROOT/FIXTURE,scratch/'sources')
        need({role:stock.digest(path) for role,path in graphs.items()}==result['sources'],'authored native proof inputs differ')
        replay=work.call('bind exact current sources and actual Common programs',
                         replay_programs,scratch,evidence/'packages',graphs,models,work,archive)
    return dict(identity=identity,status='passed',frame_stats=stats,observations=observed,replay=replay,
                helper_sha256=metadata['sha256'])


def main():
    parser=argparse.ArgumentParser()
    commands=parser.add_subparsers(dest='command',required=True)
    for mode in ('_windows','_export'):
        phase=commands.add_parser(mode)
        phase.add_argument('role')
        phase.add_argument('scratch',type=Path)
        phase.add_argument('cutoff',type=float)
        phase.add_argument('retirement',type=float)
    transfer=commands.add_parser('_transfer')
    transfer.add_argument('mode',choices=('complete','first-failure'))
    transfer.add_argument('scratch',type=Path)
    transfer.add_argument('output',type=Path)
    transfer.add_argument('cutoff',type=float)
    args=parser.parse_args()
    if args.command=='_transfer':
        transfer_evidence(args.mode,args.scratch,args.output,args.cutoff)
    else:
        run=windows_phase if args.command=='_windows' else export_one
        run(args.role,args.scratch,args.cutoff,args.retirement)


if __name__=='__main__':
    main()
