"""Explicit focused Common proof for the authored clip and isolated controls."""
from copy import deepcopy
from functools import partial
from hashlib import sha256
import argparse
import json
from math import isfinite
import os
from pathlib import Path
import shutil
from struct import pack
import sys
from tempfile import mkdtemp
import time

import bunt_film_native as capture
import bunt_raster_native as stock
import focused_native_setup as setup
import native_wait_observation as waits
import nw03_compiler as compiler
import nw06_raster as raster
import nw20_whole_film as whole
import nwp_package as wire
import nwp_raster as ownership
from production_distribution import read_film, stage_sources, verify_sources
from raster_shader_verify import RasterShaderReplay
from release_sample_delivery import check_raster_program
import runner_budget
from screen_layer_subtract_native import owned_environment, verify_reader_inputs
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive
from start004_actor_native import current_target
from start004_focused import digest_environment, evidence_root, verify_session
from start004_projection_native import direct_model

ROOT = stock.ROOT
SELECTOR = 'tests/focused_candy_clip06_native.py::test_clip06_generated_common'
ROLE = 'focused-candy-clip06-generated-v1'
EVIDENCE = 'candy-clip06-generated'
NEUTRAL = 'fixtures/nw06/raster-generated/repeated-box.nwgraph'
INPUTS = ('samples/candytron', NEUTRAL, 'tests/focused_candy_clip06_native.py')
PIN = '1.8.2407.7'
SETUP_SECONDS = 180
PREPARE_SECONDS = 170
CAPTURE_SMALL_SECONDS = 120
FHD_EXPORT_SECONDS = 190
CAPTURE_FHD_SECONDS = 200
EVIDENCE_SECONDS = 45
RETENTION_CLEANUP_SECONDS = 8
CLEANUP_SECONDS = 30
INNER_RETIREMENT_SECONDS = setup.CLEANUP_SECONDS
CHILD_EXIT_SECONDS = 2
WAIT_MS = 5000
FHD, SMALL = (1920, 1080), (96, 96)
BEGIN, END = 1570874, 1843596
DIRECT_TICKS = (0, 136361, END-BEGIN-1)
LIGHTS = {'no-directional': 'light_direction', 'no-point-a': 'light_point_1', 'no-point-b': 'light_point_2'}
SMALL_TICKS = dict.fromkeys(('small', *LIGHTS, 'prefilter-clamp'), (0,))
FHD_TICKS = {'direct': DIRECT_TICKS, 'linked': tuple(BEGIN + tick for tick in DIRECT_TICKS)}
TICKS = {**SMALL_TICKS, **FHD_TICKS}
LIMIT = sum(map(len, TICKS.values()))
# Frozen from the independent source ray/triangle, texture and light controls.
# Bounds include up to two output codes for interpolator/rounding variation.
LIGHT_SITES = {
    'no-directional': ((47,75), 2, (58,63)),
    'no-point-a': ((46,76), 2, (52,56)),
    'no-point-b': ((23,74), 0, (2,8)),
}
ROLE_COUNTS = {**dict.fromkeys(('small', *LIGHTS),48),'prefilter-clamp':32,'direct':54,'linked':335}
CLAMP_SITE = (48,48)
CLAMP_CODES = (232,137,53)


def need(ok, reason):
    if not ok:
        raise ValueError('Candytron clip 06 Common: ' + reason)


def context():
    actual = setup.focused_context(SELECTOR)
    need(setup.development.selectors(os.environ['FOCUSED_TESTS_JSON']) == [SELECTOR],
         'select exactly the clip 06 proof')
    return actual


def extent(role):
    return FHD if role in ('direct', 'linked') else SMALL


def stage(folder, identity):
    folder.mkdir(parents=True, exist_ok=True)
    target = current_target(identity['source_sha'], identity['tree'])
    staged = folder/'staged'
    stage_sources(ROOT, target, staged)
    verify_sources(ROOT, target, staged)
    master, film = read_film(target, staged)
    cue = film.clips[5]
    need((cue.start, cue.end, cue.local_start, cue.target) == (BEGIN, END, 0, 'start.nwgraph')
         and len(film.clips) == 20 and film.end == film.score_end == 4712621, 'source cue and score differ')
    inputs = {'direct': staged/'source/start.nwgraph', 'linked': staged/'source/candytron.nwgraph'}
    source = compiler.load_graph(inputs['direct'])
    need(len(raster.read(source).generated_groups) == 3, 'source does not use three generated draw owners')
    for name in SMALL_TICKS:
        if name == 'prefilter-clamp':
            edited = clamp_control()
        else:
            edited = deepcopy(source)
            edited.settings.update(nw06_output_width='96', nw06_output_height='96')
            node = edited.nodes['render']
            del node.params['rgb_filter'], node.params['screen_layers']
            if name in LIGHTS:
                edited.nodes[LIGHTS[name]].params['amplitude'] = ['0']
        inputs[name] = folder/(name+'.nwgraph')
        inputs[name].write_text(compiler.emit_semantic_graph_text(edited), encoding='utf-8')
    return inputs, master, film


def clamp_control():
    document = compiler.load_graph(ROOT/NEUTRAL)
    def edit(node, field, value):
        document.nodes[node].params[field] = [json.dumps(value,separators=(',',':'))]
    document.nodes['render'].params['content_aspect'] = ['1','1']
    for node in LIGHTS.values():
        document.nodes[node].params['amplitude'] = ['0']
    for name,x in (('carrier_a_motion',-48),('carrier_b_motion',48),('room_motion',0)):
        values = json.loads(document.nodes[name].params['transforms'][0])
        values['stages'][0]['translation'] = [x,0,4]
        if not x:
            values['stages'][0]['scale'] = [6,6,1]
        edit(name,'transforms',values)
    for name,rgb in (('room_glow',[200,120,40]),('room_digits',[0,0,0])):
        data = json.loads(document.nodes[name].params['recipe'][0])
        data['base']['rgba8'] = [*rgb,255]
        data['layers'][0].update(center=[.125,.125],radius=[.125,.125])
        edit(name,'recipe',data)
    for name in ('room_base','room_projected'):
        document.nodes[name].params['emissive'] = ['1','1','1'] if name=='room_base' else ['0','0','0']
    edit('render','rgb_filter',dict(version=2,pool_extent=[16,16],input_gain_code=127,input_add_rgb8=[128,17,61],
         passes=[dict(offsets_q2=[[0,0]]*4,weight_code=64)],subtract_rgb8=[0,0,0],output_gain_code=64))
    return document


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
    cache = ['--cache-dir',scratch/'linked-cache'] if role == 'linked' else []
    setup.setup_command(owner, retirement, [*entry,*args,'--dxc',tools['dxc']['path'],*cache], cwd=Path.cwd(), env=env,
        log=scratch/'evidence/logs'/(role+'.log'), timeout=owner.remaining('compile launch'))
    package = output/'film.nwp' if role == 'linked' else output
    model = wire.decode_package(package.read_bytes(), allow_dev=False)
    need(model.capability.toolchain_identity == 'dxc:'+PIN, 'unbound native DXC release')
    owner.call('retain original native package', shutil.copyfile, package, scratch/'evidence/packages'/(role+'.nwp'))


def verify_upload_ring(model, stats):
    resources = {resource.resource_id:resource for resource in model.resources}
    uploads = [resources[op.operands[0].value] for op in model.initialization if op.opcode=='init.upload_resource']
    need(uploads and not model.history and all(resource.kind=='buffer' for resource in uploads), 'foreign upload ABI')
    alignment = 65536
    per_slot = alignment*((max(item.size_bytes for item in uploads)+alignment-1)//alignment)
    need(stats['engine_upload_bytes']==2*per_slot,'engine upload ring differs from actual aligned buffer envelope')


def frames(folder, measured, hashes):
    need(measured['frames_submitted'] == measured['frames_captured'] == LIMIT and
         measured['adapter']['adapter_is_software'], 'incomplete software capture')
    per_role = {}
    for (role,ticks), session in zip(TICKS.items(),measured['sessions'],strict=True):
        directory = folder/role
        verify_session(directory, session, ticks, measured['adapter'], hashes[role], extent(role))
        expected = {'stats.json','stderr.log','commands.jsonl'} | {
            name for tick in ticks for name in (f'tick_{tick}.rgba32f',f'tick_{tick}.stats.json')}
        need({p.name for p in directory.iterdir()} == expected, 'capture custody differs for '+role)
        journal = (directory/'commands.jsonl').read_bytes()
        pending, acks, submitted = waits._command_state(journal,{role:ticks},hashes[role],(directory/'stderr.log').stat().st_size)
        need(pending is None and tuple(acks) == ticks and submitted == len(ticks)
             and len(journal.splitlines()) == 2*len(ticks)+2, 'invalid capture command journal')
        for count,(tick,row) in enumerate(zip(ticks,session['captures'],strict=True),1):
            frame = directory/f'tick_{tick}.rgba32f'
            stats = directory/f'tick_{tick}.stats.json'
            capture.readback_stats(stats,measured['adapter'],hashes[role],count,offline_frame_wait_ms=WAIT_MS,extent=extent(role))
            need(row['tick'] == tick and row['sha256'] == stock.digest(frame)
                 and row['stats_sha256'] == stock.digest(stats), 'changed original frame/statistics bytes')
        per_role[role] = len(session['captures'])
    return per_role


def image_observations(folder):
    def raw(role,tick):
        data = (folder/role/f'tick_{tick}.rgba32f').read_bytes()
        width,height = extent(role)
        need(len(data) == width*height*16,'wrong RGBA32F extent')
        return data

    bars = pack('<4f',0,0,0,1)*240
    full = []
    for direct,linked in zip(DIRECT_TICKS,TICKS['linked'],strict=True):
        data = raw('direct',direct)
        need(data == raw('linked',linked),'authored standalone and linked frame differ')
        for line in range(1080):
            offset = line*1920*16
            need(data[offset:offset+len(bars)] == bars and data[offset+1680*16:offset+1920*16] == bars,
                 '4:3 pillarbox changed')
        scan = stock.scan_capture(folder/'direct'/f'tick_{direct}.rgba32f',extent=FHD,linear_rgb=True)
        need(scan['nonblack_pixels'] > 0,'authored cue frame is unlit')
        full.append(scan['sha256'])
    need(len(set(full)) == 3,'source boundary timeline did not move')

    return {'authored_matching_frames': full, 'control_sites': small_observations(folder)}


def small_observations(folder):
    from struct import unpack_from

    def pixel(role,xy):
        raw = (folder/role/'tick_0.rgba32f').read_bytes()
        need(len(raw)==96*96*16,'wrong small control extent')
        x,y = xy
        rgba = unpack_from('<4f',raw,16*(x+96*y))
        need(all(map(isfinite,rgba)) and rgba[3]==1,'nonfinite control pixel or alpha')
        codes = [round(channel*255) for channel in rgba[:3]]
        need(all(abs(v-c/255)<=2**-20 for v,c in zip(rgba,codes)), 'control site is not RGB8')
        return codes

    controls = {}
    for role,(xy,lane,(low,high)) in LIGHT_SITES.items():
        before,after = pixel('small',xy),pixel(role,xy)
        delta = before[lane]-after[lane]
        need(low<=delta<=high,'signed frozen light site differs for '+role)
        controls[role] = dict(tick=0,xy=list(xy),channel=lane,baseline=before,toggled=after,delta=delta)
    actual = pixel('prefilter-clamp',CLAMP_SITE)
    need(actual == list(CLAMP_CODES),'neutral pre-add saturated before-gain codes differ')
    controls['prefilter-clamp'] = dict(tick=0,xy=list(CLAMP_SITE),rgb8=actual)
    return controls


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
            graphs, _, _ = work.call('stage exact Candytron and controls',stage,scratch/'source',identity)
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
    need(phase in ('small','fhd'), 'foreign capture phase')
    capture_phase(phase,scratch,work,retirement)


def capture_phase(phase,scratch,work,retirement):
    identity = context()
    evidence = scratch/'evidence'
    bound = setup.read(evidence/'setup/setup.json')
    tools = bound['tools']
    need(bound['identity']==identity,'foreign focused reader')
    setup.guard.verify_tools(tools,work)
    progress = evidence/'capture-progress.json'
    if phase == 'small':
        inputs = evidence/'reader-inputs'
        inputs.mkdir()
        for name in ('reader','nw02'):
            path = Path(tools[name]['path'])
            work.call('retain '+name,shutil.copyfile,path,inputs/path.name)
        for name in setup.RUNTIME_HEADERS:
            work.call('retain '+name,shutil.copyfile,scratch/'runtime/shaders/generated'/name,inputs/name)
        verify_reader_inputs(inputs,bound)
        result = dict(identity=identity,packages={},sessions=[],frames_submitted=0,frames_captured=0)
        active = SMALL_TICKS
    else:
        result = setup.read(progress)
        need(result['identity'] == identity and result['frames_captured'] == len(SMALL_TICKS), 'foreign small eligibility')
        active = FHD_TICKS
    for role,ticks in active.items():
        package = evidence/'packages'/(role+'.nwp')
        result['packages'][role] = stock.digest(package)
        def record(tick,path,elapsed,stats):
            snapshot = path.with_suffix('.stats.json')
            shutil.copyfile(path.parent/'stats.json',snapshot)
            return dict(sha256=stock.digest(path),stats_sha256=stock.digest(snapshot),elapsed_ms=elapsed)
        print(f'START Candytron Common {role} ticks={ticks}',flush=True)
        try:
            capture._capture_session(Path(tools['reader']['path']),package,ticks,evidence/'frames'/role,result,record,
                frame_limit=LIMIT,observation_role=role,observation_roles=TICKS,deadline=retirement.expires,
                extent=extent(role),validation=True,warp_only=True,offline_frame_wait_ms=WAIT_MS,
                startup_seconds=25 if phase=='small' else 90,frame_seconds=20 if phase=='small' else 45,
                shutdown_seconds=15,cleanup_seconds=INNER_RETIREMENT_SECONDS,
                graceful_quit_seconds=10)
        except BaseException as first:
            try:
                retention = setup.guard.Deadline(retirement.expires+CHILD_EXIT_SECONDS-.5, 'first native cause retention')
                files, details = capture._failure_diagnostics(scratch,first,result)
                folder = evidence/'native-first-failure'
                folder.mkdir()
                for name,raw in files.items():
                    retention.call('retain bounded '+name,(folder/name).write_bytes,raw)
                retention.call('save first native cause',setup.guard.save_failure,folder/'failure.json',
                    dict(identity=identity,role=role,ticks=ticks,
                    frames_submitted=result['frames_submitted'],frames_captured=result['frames_captured'],details=details))
            except Exception as second:
                first.add_note('failed to retain original native cause: '+str(second))
            raise
        print(f'END Candytron Common {role}',flush=True)
        setup.guard.seal(progress,result,work)
    if phase == 'small':
        result['eligibility'] = work.call('verify frozen small light and clamp sites',small_observations,evidence/'frames')
        setup.guard.seal(progress,result,work)
    else:
        work.call('bind retired original frames',frames,evidence/'frames',result,result['packages'])
        result['observations'] = work.call('compare authored and control frames',image_observations,evidence/'frames')
        need(result['observations']['control_sites']==result['eligibility'],'small eligibility changed after FHD')
        setup.guard.verify_tools(tools,work)
        result['status'] = 'passed'
        setup.guard.seal(evidence/'receipt.json',result,work)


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


def produce():
    identity = context()
    out = evidence_root(EVIDENCE)
    scratch = Path(mkdtemp(prefix=EVIDENCE+'-',dir=os.environ['RUNNER_TEMP'])).resolve()
    need(not scratch.is_relative_to(ROOT),'private evidence lies in checkout')
    for member in ('setup','frames','packages','logs'):
        (scratch/'evidence'/member).mkdir(parents=True,exist_ok=True)
    (scratch/'linked-cache').mkdir()
    total = SETUP_SECONDS+PREPARE_SECONDS+CAPTURE_SMALL_SECONDS+FHD_EXPORT_SECONDS+CAPTURE_FHD_SECONDS+EVIDENCE_SECONDS
    owner = runner_budget.OwnedBuilds(total,SETUP_SECONDS,max(PREPARE_SECONDS,FHD_EXPORT_SECONDS),CLEANUP_SECONDS)
    phase = 'minimal runtime'

    def command(name, slots, family, cutoff, *, mode='_windows'):
        directory = scratch/(name+mode+'-child')
        directory.mkdir()
        owned,work_end,retired = phase_owner(owner,cutoff)
        owned.call(EVIDENCE+'/'+name,family,[sys.executable,'-B',__file__,mode,name,scratch,str(work_end),str(retired)],
            cwd=directory,env=owned_environment(directory,slots),phase='build')

    try:
        setup_end = time.monotonic()+SETUP_SECONDS-setup.CLEANUP_SECONDS
        command('runtime',runner_budget.hosted_build_slots(),owner.family(),setup_end)
        phase = 'one reader and small exports'
        first_end = time.monotonic()+PREPARE_SECONDS
        tasks = [(EVIDENCE+'/'+name,ROLE,partial(command,name,cutoff=setup_end)) for name in ('reader','graphics')]
        tasks.extend((EVIDENCE+'/'+role,ROLE,partial(command,role,cutoff=first_end,mode='_export')) for role in SMALL_TICKS)
        runner_budget.run_independent_owned(tasks,owner=owner).require_success()
        phase = 'small eligibility'
        command('small',1,owner.family(),time.monotonic()+CAPTURE_SMALL_SECONDS)
        phase = 'ordinary FHD direct and linked exports'
        export_end = time.monotonic()+FHD_EXPORT_SECONDS
        tasks = [(EVIDENCE+'/'+role,ROLE,partial(command,role,cutoff=export_end,mode='_export')) for role in FHD_TICKS]
        runner_budget.run_independent_owned(tasks,owner=owner).require_success()
        phase = 'authored FHD native'
        command('fhd',1,owner.family(),min(owner.work_end-EVIDENCE_SECONDS,time.monotonic()+CAPTURE_FHD_SECONDS))
        phase = 'retired evidence transfer'
        retain_evidence(scratch,out,owner.hard_end-RETENTION_CLEANUP_SECONDS,complete=True)
        done = setup.guard.Deadline(owner.hard_end,'seal closed clip 06 proof')
        setup.seal(out,ROLE,identity,done)
    except BaseException as first:
        describe = dict(identity=identity,status='stopped',phase=phase,reason=str(first),scratch=scratch.name)
        try:
            setup.guard.save_failure(out/'receipt.json',describe)
            if (scratch/'evidence').is_dir():
                retain_evidence(scratch,out,owner.hard_end,complete=False)
        except Exception as second:
            first.add_note('failed to retain first failure: '+str(second))
        raise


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


def receive(evidence, focused_receipt, expected, scratch, archive, cutoff, helper):
    metadata = setup.read(helper/'graph-helper.json')
    pinned = {'src/graph/nw_graph.h',*(Path(path).relative_to(ROOT).as_posix() for path in compiler._nw02_digest_sources())}
    need(set(metadata['source_sha256']) == pinned,'foreign Linux NW-02 source inventory')
    for name,digest in metadata['source_sha256'].items():
        need(stock.digest(ROOT/name) == digest,'Linux NW-02 helper source differs: '+name)
    with compiler._verified_nw02_executable(helper/'nw_graph_cli',helper,expected_hash=metadata['sha256']):
        return receive_owned(evidence,focused_receipt,expected,scratch,archive,cutoff)


def receive_owned(evidence, focused_receipt, expected, scratch, archive, cutoff):
    import payload

    work = setup.guard.Deadline(cutoff, 'independent generated Common replay')
    identity = setup.receive(evidence,focused_receipt,ROLE,SELECTOR,expected)
    need({p.name for p in evidence.iterdir()} == {payload.FILE,'setup','reader-inputs','packages','frames',
         'logs','capture-progress.json','receipt.json'}, 'foreign proof membership')
    need({p.name for p in (evidence/'packages').iterdir()} == {role+'.nwp' for role in TICKS}
         and {p.name for p in (evidence/'frames').iterdir()} == set(TICKS), 'foreign original package or frame roles')
    bound, _ = setup.verify_setup(evidence/'setup',identity,extra_inputs=INPUTS,setup_seconds=SETUP_SECONDS)
    verify_reader_inputs(evidence/'reader-inputs',bound)
    result = setup.read(evidence/'receipt.json')
    need(result['identity'] == identity and result['status'] == 'passed', 'wrong native result')
    observed = work.call('recheck captured frames', image_observations, evidence/'frames')
    need(result['observations'] == observed, 'changed recorded image observations')
    work.call('bind original frame custody',frames,evidence/'frames',result,result['packages'])
    graph_inputs, master, film = work.call('stage verified source',stage,scratch/'sources',identity)
    roles = {}
    with shared_replay_archive(scratch/'replay.tar.gz'), SolidSurfaceReplay(archive=archive,expires=cutoff) as engine:
        verifier = RasterShaderReplay(engine)
        for role in TICKS:
            path = evidence/'packages'/(role+'.nwp')
            raw = work.call('read '+role,path.read_bytes)
            model = wire.decode_package(raw,allow_dev=False)
            need(wire.encode_package(model) == raw and sha256(raw).hexdigest() == result['packages'][role]
                 and model.capability.toolchain_identity == 'dxc:'+PIN,'changed exact package '+role)
            if role == 'linked':
                atlas = whole.overlay_atlas(film,FHD)
                lowered = whole.lower_program(master,film,atlas,FHD)
                generated = check_raster_program(master,film,model,lowered)
                graph = master.semantic_identity()
                fingerprint = dict(graph=graph.digest,dxil=model.capability.toolchain_dxc_version,optimization='O2',
                    scenes=[cue.sources for cue in film.clips],shaders=[(s.hlsl_sha256,s.entry_point,s.target) for s in generated],
                    overlay_sha256=sha256(atlas).hexdigest(),score_sha256=sha256(film.score).hexdigest())
                need(not graph.is_test and model.capability.compiler_fingerprint ==
                     'sha256:v1:'+sha256(wire.canonical_json_bytes(fingerprint)).hexdigest(),'foreign linked compiler fingerprint')
            else:
                leaf = direct_model(compiler.load_graph(graph_inputs[role]),model)
                generated = [row.generated for row in leaf.shaders]
            need(len(generated) == ROLE_COUNTS[role], 'wrong exact source role count: '+role)
            verify_upload_ring(model, setup.read(evidence/'frames'/role/'stats.json'))
            matching = [bank for bank in ownership.parse_ownership(model).banks
                        if len(bank.parts) == 4 and bank.parts[0].instance_count == (6 if role=='prefilter-clamp' else 72)]
            need(len(matching)==1,'wrong generated draw ownership')
            for source,binary in zip(generated,model.shaders,strict=True):
                work.remaining('verify '+role+' shader')
                key = source.hlsl_sha256,source.entry_point,source.target,source.family,tuple(source.thread_group)
                verifier.verify(hlsl=source.hlsl,slot=roles.setdefault(key,len(roles)),actual_dxil=binary.blob,
                    entry_point=source.entry_point,target=source.target,family=source.family,thread_group=source.thread_group)
        metrics = engine.metrics()
        need(metrics['matched_slots']==sum(ROLE_COUNTS.values()) and metrics['distinct_compiles']==len(roles),
             'source replay counts disagree with the exact role inventory')
    return dict(identity=identity,observations=observed,distinct_roles=len(roles),frames=LIMIT,replay=metrics)


def main():
    parser=argparse.ArgumentParser()
    subs=parser.add_subparsers(dest='command',required=True)
    phase=subs.add_parser('_windows'); phase.add_argument('phase'); phase.add_argument('scratch',type=Path); phase.add_argument('cutoff',type=float); phase.add_argument('retirement',type=float)
    job=subs.add_parser('_export'); job.add_argument('role'); job.add_argument('scratch',type=Path); job.add_argument('cutoff',type=float); job.add_argument('retirement',type=float)
    transfer=subs.add_parser('_transfer'); transfer.add_argument('mode',choices=('complete','first-failure'))
    transfer.add_argument('scratch',type=Path); transfer.add_argument('output',type=Path); transfer.add_argument('cutoff',type=float)
    args=parser.parse_args()
    if args.command=='_windows':
        windows_phase(args.phase,args.scratch,args.cutoff,args.retirement)
    elif args.command=='_export':
        export_one(args.role,args.scratch,args.cutoff,args.retirement)
    else:
        transfer_evidence(args.mode,args.scratch,args.output,args.cutoff)


if __name__ == '__main__':
    main()
