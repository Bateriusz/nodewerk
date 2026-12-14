"""Disposable NW-43 fixed FHD Common proof using existing focused owners."""
from collections import Counter
from functools import partial
from hashlib import file_digest
import json
from math import atan2, degrees, hypot, isfinite
from pathlib import Path, PureWindowsPath
import shutil
import struct
import sys
import tempfile
import time

import bunt_raster_native as native
import debris_retained_geometry as guard
import focused_native_setup as focused
import nw03_compiler as compiler
import nw05_optimizer
import nw06_retained as retained
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as wire
import nwp_retained
import payload
from production_distribution import _verified_composition_fingerprints, _verified_retained_fingerprints
import retained_composition_proof_reference as reference
import retained_composition_proof_source as source
from retained_geometry_native import bounded_file
import retained_sampling_native as sampled
from retained_sampling_shader_verify import compare_role, demands
from ci import runner_budget

ROOT = native.ROOT
SELECTOR = 'tests/focused_retained_composition.py::test_fixed_retained_composition'
ROLE = 'explicit-retained-composition-r3.v1'
ARMS = {'a': (0, 800), 'b': (800,), 'linked': (800, 2400, 4000)}
TICKS = {(arm,tick): ('a0' if tick == 0 else 'b800' if arm == 'b' or tick == 2400 else 'a800')
         for arm, ticks in ARMS.items() for tick in ticks}
WIDTH, HEIGHT = source.EXTENT
FRAME_BYTES = WIDTH * HEIGHT * 16
FRAME_COUNT = 6
OWNER_COUNT = 4
NATIVE_BYTES = FRAME_BYTES * FRAME_COUNT
ASSET_BYTES = 256 * 1024**2
SCRATCH_BYTES = 1024**3
EVENT_BYTES = 128 * 1024
SETUP, SOURCE, NATIVE, TERMINAL, RETIRE = 460, 180, 120, 20, 20
TOTAL = SETUP + SOURCE + NATIVE + TERMINAL
TABLE_BYTES, VERTEX_BYTES, INDEX_BYTES = 7648, 43392, 5424
INPUTS = (
    'fixtures/graphs/channels15/neutral-group-deformation.nwgraph',
    'fixtures/whole_film/projection-translation/neutral-film.nwgraph',
    'fixtures/whole_film/projection-translation/neutral-clock.song.json',
    'tests/retained_composition_cases.py',
    'tests/focused_retained_composition.py',
)
EXPECTED_SOURCES = {
    'a': '4cffd6029f579b44310de1b4303271498c4a969565e182670f2d4a30bc7fcbb3',
    'b': '4da9d10339725f30bfba604f88a9307397734a4b8f6a66be17b9dfb1d5054030',
    'linked': 'def844b388f4313d2db1eb3daa7d802e28f486a2a546151e2d10c929191a0da7',
}


def need(ok, message):
    if not ok:
        raise ValueError('fixed retained composition: ' + message)


def sha(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def tree_bytes(directory):
    count = 0
    for p in directory.rglob('*'):
        need(not p.is_symlink(), 'linked evidence or scratch member')
        if p.is_file():
            count += p.stat().st_size
    return count


def limit(directory, filename, length):
    p = directory / filename
    need(p.is_file() and not p.is_symlink() and p.stat().st_size == length,
         'missing, linked or wrong-sized ' + filename)
    return p


def local_roles(document):
    materialized = nw05_optimizer.optimize_graph(document).materialize_document(apply_accepted_fusions=False)
    return retained.lower_program(materialized, source.EXTENT).shaders


def admit(arm, package, document):
    raw = package.read_bytes()
    model = wire.decode_package(raw, allow_dev=False)
    need(wire.encode_package(model) == raw and model.capability.toolchain_identity == 'dxc:1.8.2407.7',
         'package identity or pinned Windows compiler differs')
    owner = nwp_retained.parse_ownership(model)
    owner_count = 2 if arm == 'linked' else 1
    need([b.version for b in owner.banks] == [8] * owner_count, 'owned RDL8 bank count differs')
    recipes, prototypes = _verified_retained_fingerprints(model.parameters, model.initialization, model.root_signatures)
    tables = _verified_composition_fingerprints(model.parameters)
    need(not prototypes and len(recipes) == owner_count * 4 and len(tables) == owner_count,
         'missing exact owned assembly recipe/table fingerprints')
    if arm == 'linked':
        film = composition.read(document)
        lowered = whole.lower_program(document, film, whole.overlay_atlas(film, source.EXTENT), source.EXTENT)
        expected = [(code, row) for *_, code, row in demands(document, film, model, lowered, source.EXTENT)]
        bodies = [model.frame[a:b] for a,b in owner.body_spans]
        need(bodies[0] == bodies[2] != bodies[1] and not owner.banks[0].resources & owner.banks[1].resources,
             'linked role isolation and exact return body differs')
        wrapper = (lowered[5][-1], model.shaders[-1])
        need(wrapper[0].entry_point == wrapper[1].entry_point == 'FilmCompose', 'missing ordinary global compositor')
    else:
        leaf = retained.lower_program(document, source.EXTENT)
        typed = [p for p in model.parameters if p.type != 'uint']
        expected_typed = [p for p in leaf.parameters if p.type != 'uint']
        need(tuple(model.resources) == leaf.resources and typed == expected_typed
             and tuple(model.root_signatures) == leaf.roots and tuple(model.initialization) == leaf.initialization
             and tuple(model.frame[:-1]) == leaf.frame_body and model.frame[-1].opcode == 'frame.present',
             'ordinary direct package differs from source-derived owned roles')
        roles = local_roles(document)
        expected = []
        for role, row in zip(roles, model.shaders, strict=True):
            need((role.shader_id, role.root_signature_id) == (row.shader_id, row.root_signature_id),
                 'direct source role/slot differs')
            expected.append((role.generated, row))
        wrapper = None
    emitted = len(expected) + (wrapper is not None)
    need(emitted == len(model.shaders) == (371 if arm == 'linked' else 185), 'unsealed shader occurrences')
    return model, owner, expected, wrapper


def prepare_arm(request, arm):
    need(arm in ARMS, 'unexpected source arm')
    request = focused.read(request)
    deadline = guard.Deadline(request['deadline'], arm + ' fixed ordinary export')
    tools = request['tools']
    sampled.verify_active(tools, deadline)
    out = Path(request['output'])
    graph = out / 'source' / f'{arm}.nwgraph'
    package = out / 'packages' / f'{arm}.nwp'
    need(sha(graph) == EXPECTED_SOURCES[arm], 'authored proof projection differs')
    helper = Path(tools['nw02']['path'])
    began = time.monotonic()
    with compiler._verified_nw02_executable(helper, helper.parent, expected_hash=tools['nw02']['sha256']):
        doc = compiler.load_graph(graph)
        semantic = doc.semantic_identity()
        need(not semantic.is_test, 'ordinary exact NW-02 identity required')
        compiler.compile_package(graph, package, report_path=package.with_suffix('.build.json'),
                                          dxc_executable=tools['dxc']['path'], optimization='O2')
        model, owners, expected, wrapper = admit(arm, package, doc)
    roles = [*expected, *([wrapper] if wrapper else [])]
    keys = {(code.hlsl_sha256, code.entry_point, code.target) for code, _ in roles}
    need(len(keys) == (160 if arm == 'linked' else 118), 'distinct ordinary shader source count differs')
    data = dict(source=sha(graph), package=sha(package), bytes=package.stat().st_size, semantic=semantic.digest,
                emitted=len(roles), unique=len(keys), source_report_sha256=sha(package.with_suffix('.build.json')),
                pso_requests=dict(Counter(op.opcode for op in model.initialization if op.opcode in
                    {'init.create_pipeline','init.create_graphics_pipeline_state'})),
                init_dispatches=sum(op.opcode == 'init.dispatch' for op in model.initialization),
                init_owners=len(owners.banks), seconds=time.monotonic()-began)
    guard.seal(package.with_suffix('.json'), data, deadline)
    sampled.verify_active(tools, deadline)


def stage_sources(out, scratch, deadline):
    deadline.call('stage neutral source A/B/linked', source.stage, out/'source')
    oracle = deadline.call('derive independent geometry and samples', reference.derive, out/'source', scratch/'oracle')
    need(oracle['source'] == EXPECTED_SOURCES, 'unreviewed neutral source digest')
    lit = [tuple(row['palette'][0]['pixel']) for row in oracle['arms']]
    need(lit == [(677,395),(677,371),(677,371)], 'fixed native alpha ROI differs from the independent lit interiors')
    (out/'packages').mkdir()


def compile_sources(out, scratch, tools, deadline):
    available = deadline.remaining('admit ordinary package arms')
    owners = runner_budget.OwnedBuilds(available, available, available, RETIRE,
                                       hard_end=deadline.expires+RETIRE)
    request = scratch / 'source-request.json'
    deadline.write(request, guard.encoded({'deadline': owners.work_end, 'output': str(out), 'tools': tools}))
    def run_arm(arm, slots, family):
        tmp = scratch / ('compile-'+arm)
        tmp.mkdir()
        env = runner_budget.child_environment(slots)
        env['TMPDIR'] = str(tmp)
        return owners.call(arm+'/ordinary', family, [sys.executable, __file__, '--prepare-arm', str(request), arm],
                           cwd=tmp, env=env, phase='build')
    runner_budget.run_independent_owned([
        (arm,'fixed-composition-source',partial(run_arm, arm)) for arm in ARMS
    ], owner=owners, total=min(2,runner_budget.hosted_build_slots())).require_success()
    deadline.remaining('seal complete isolated source arm collection')


def windows_phase(name, request, cutoff):
    context = focused.focused_context(SELECTOR)
    proof = focused.read(request)
    need(proof['identity']==context,'foreign private Windows phase request')
    out,scratch = Path(proof['output']),request.parent
    reader = out/'reader'
    deadline = guard.Deadline(cutoff, 'fixed composition '+name)
    cleanup = guard.Deadline(cutoff+RETIRE, 'fixed composition phase retirement')
    native._command_deadline = cutoff
    if name == 'inputs':
        stage_sources(out,scratch,deadline)
    elif name == 'runtime':
        started=time.monotonic()
        tools=focused.prepare_reader_runtime(reader,scratch,context,deadline,cleanup,minimal=True)
        helper=scratch/'runtime/nw_graph_cli.exe'
        identity={'path':str(helper),'sha256':sha(helper)}
        with compiler._verified_nw02_executable(helper,helper.parent,expected_hash=identity['sha256']):
            deadline.remaining('authenticate common graph helper before sharing')
        guard.seal(scratch/'runtime.json',dict(identity=context,started=started,tools=tools,nw02=identity),deadline)
    elif name == 'graphics':
        focused.prepare_graphics_tools(reader,deadline,cleanup)
    else:
        runtime=focused.read(scratch/'runtime.json')
        need(runtime['identity']==context,'foreign common graph/runtime predecessor')
        if name == 'reader':
            focused.build_reader(reader,scratch,context,extra_inputs=INPUTS,setup_seconds=SETUP+RETIRE,
                expires=cleanup.expires,prepared_runtime=(runtime['started'],runtime['tools'],runtime['nw02']))
        else:
            need(name=='source','unknown Windows phase')
            pinned={key:runtime['tools']['files'][file] for key,file in zip(
                ('dxc','dxcompiler.dll','dxil.dll'),focused.DXC_FILES,strict=True)}
            compile_sources(out,scratch,{**pinned,'nw02':runtime['nw02']},deadline)


def geometry_check(folder, oracle_dir, model, ownership):
    expected_i = limit(oracle_dir, 'indices.bin', INDEX_BYTES).read_bytes()
    expected_v = limit(oracle_dir, 'vertices.bin', VERTEX_BYTES).read_bytes()
    results = []
    for ordinal, bank in enumerate(ownership.banks):
        prefix = f'owner_{ordinal}_'
        table = limit(folder, prefix+'table.bin', TABLE_BYTES).read_bytes()
        need(table == next(p.value for p in model.parameters if p.parameter_id == bank.table),
             'actual GPU table does not match the relocated owned typed table')
        actual_i = limit(folder, prefix+'indices.bin', INDEX_BYTES).read_bytes()
        need(actual_i == expected_i, 'GPU emitted index or shared alias sequence differs')
        actual_v = limit(folder, prefix+'vertices.bin', VERTEX_BYTES).read_bytes()
        peak = [0.,0.,0.,0.]
        for vertex, (actual, expected) in enumerate(zip(struct.iter_unpack('<8f', actual_v),
                struct.iter_unpack('<8f', expected_v), strict=True)):
            need(all(isfinite(v) for v in actual), 'nonfinite GPU vertex')
            if vertex >= 300 + 984:
                need(actual == expected, 'exact regular quarter-grid/cube result differs')
                continue
            position = max(abs(a-b) for a,b in zip(actual[:3],expected[:3],strict=True))
            uv = max(abs(a-b) for a,b in zip(actual[6:],expected[6:],strict=True))
            a,b = actual[3:6],expected[3:6]
            cross = (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])
            angle = degrees(atan2(hypot(*cross), sum(x*y for x,y in zip(a,b,strict=True))))
            length = abs(hypot(*a)-1)
            observed = (position, uv, angle, length)
            need(all(x<=y for x,y in zip(observed,(6e-5,4e-6,.01,2e-6),strict=True)),
                 'RGR2 absolute position/UV or normal predicates differ')
            peak = [max(x,y) for x,y in zip(peak,observed,strict=True)]
        results.append(dict(table=bank.table, input_bytes=len(table), vertices=len(actual_v)//32,
                            indices=len(actual_i)//4, max_position_uv_angle_length=peak,
                            hashes={name:sha(folder/(prefix+name+'.bin')) for name in ('table','indices','vertices')}))
    return results


def pixel_check(path, alpha_path, oracle, name):
    selected, = (x for x in oracle['arms'] if x['arm'] == name)
    tolerance = oracle['color_absolute_code_tolerance']
    with path.open('rb') as stream:
        for witness in (*selected['palette'],oracle['shell']):
            x,y = witness['pixel']
            stream.seek(16*(y*WIDTH+x))
            actual = struct.unpack('<4f',stream.read(16))
            need(actual[3] == 1 and all(isfinite(a) and abs(a*255-b)<=tolerance
                 for a,b in zip(actual[:3],witness['expected_rgb8'],strict=True)),
                 f'{name} stable sample {(x,y)} differs from independent source/color oracle')
    alpha = alpha_path.read_bytes()
    need(len(alpha)==4 and alpha[3]==255 and all(abs(x-y)<=tolerance
         for x,y in zip(alpha[:3],selected['palette'][0]['expected_rgb8'],strict=True)),
         'actual pre-output RGBA8 alpha/blend sample differs from expected opaque destination')
    return list(alpha)


def equality(receipt):
    digests = {f"{session['arm']}:{row['tick']}":row['sha256']
               for session in receipt['sessions'] for row in session['captures']}
    expected={f'{arm}:{tick}' for arm,ticks in ARMS.items() for tick in ticks}
    need(set(digests)==expected and len(digests)==FRAME_COUNT, 'wrong exact frame inventory')
    need(digests['a:800']==digests['linked:800']==digests['linked:4000'] and
         digests['b:800']==digests['linked:2400'] and
         digests['a:800']!=digests['b:800'] and digests['a:0']!=digests['a:800'],
         'ordinary direct/linked byte equality, motion or exact A/B/A restoration differs')


def validate_timings(session, owners, frames, model):
    sample = session['composition_init']
    expected = {'event','ok','owners','startup_ms','init_ms','compute_creations','graphics_creations',
                'compute_creation_ms','graphics_creation_ms','retired_init_dispatches'}
    times = (sample['startup_ms'],sample['init_ms'],sample['compute_creation_ms'],sample['graphics_creation_ms'])
    ops=Counter(op.opcode for op in model.initialization)
    need(set(sample)==expected and sample['owners']==owners and all(type(x) in (float,int) and isfinite(x) and x>0 for x in times)
         and times[0]>=times[1]>=times[2]+times[3] and
         type(sample['compute_creations']) is int and 0<sample['compute_creations']<=ops['init.create_pipeline'] and
         type(sample['graphics_creations']) is int and sample['graphics_creations']==ops['init.create_graphics_pipeline_state'] and
         type(sample['retired_init_dispatches']) is int and sample['retired_init_dispatches']==ops['init.dispatch'],
         'missing measured ordinary startup/INIT/PSO costs')
    values=session['frame_readback_seconds']
    need(len(values)==frames and all(0<x<=NATIVE for x in values),'missing measured frame retirement/readback costs')


def measure(out, scratch, bound, oracle, receipt, expires):
    deadline = guard.Deadline(min(time.monotonic()+NATIVE,expires), 'fixed serial WARP capture')
    native._command_deadline = deadline.expires
    reader = Path(bound['tools']['reader']['path'])
    init_bytes = OWNER_COUNT*(TABLE_BYTES+VERTEX_BYTES+INDEX_BYTES)
    needed = NATIVE_BYTES+init_bytes+4*FRAME_COUNT+16*1024**2+reader.stat().st_size+tree_bytes(out)
    need(needed <= ASSET_BYTES and needed+tree_bytes(scratch) <= SCRATCH_BYTES,
         'computed packages, binary, geometry, raw capture, log allowance or scratch exceeds R3')
    shutil.copyfile(reader,out/'reader.exe')
    need(sha(out/'reader.exe') == bound['tools']['reader']['sha256'], 'sealed reader differs')
    receipt['budget'] = dict(projected_bytes=needed, raw_bytes=NATIVE_BYTES, init_bytes=init_bytes, reader_bytes=reader.stat().st_size)
    (out/'frames').mkdir()
    for arm,ticks in ARMS.items():
        began = time.monotonic()
        package = out/'packages'/f'{arm}.nwp'
        model, owners, _, _ = admit(arm,package,compiler.load_graph(out/'source'/f'{arm}.nwgraph'))
        folder = out/'frames'/arm
        observations = {}
        def on_frame(tick, path):
            name = TICKS[(arm,tick)]
            observations[tick] = pixel_check(path,limit(path.parent,f'pre_output_{tick}.rgba8',4),oracle,name)
        print('START fixed RDL8 WARP session '+arm,flush=True)
        body = native.capture_session(reader,package,ticks,folder,receipt,deadline.expires,validation=True,
            extent=source.EXTENT,frame_budget=FRAME_COUNT,warp_only=True,record_stdout=True,on_frame=on_frame,
            retained_composition_proof=True)
        validate_timings(body,len(owners.banks),len(ticks),model)
        body.update(arm=arm,pre_output_rgba8=observations,
                    geometry=geometry_check(folder,scratch/'oracle',model,owners),seconds=time.monotonic()-began)
        deadline.remaining('verify successful session '+arm)
        print(f'END fixed RDL8 WARP session {arm} ({body["seconds"]:.3f}s)',flush=True)
    need(receipt['frames_submitted'] == receipt['frames_captured'] == FRAME_COUNT and
         sum(len(row['geometry']) for row in receipt['sessions']) == OWNER_COUNT, 'unexpected proof frame or owner count')
    equality(receipt)
    need(tree_bytes(out)<=ASSET_BYTES and tree_bytes(out)+tree_bytes(scratch)<=SCRATCH_BYTES,
         'actual native evidence or scratch exceeds R3')


def run_focused(out):
    context = focused.focused_context(SELECTOR)
    need(context['pr_number']==257 and out.resolve()==out and not out.exists(), 'exact PR #257 proof required')
    out.mkdir(parents=True)
    started=time.monotonic()
    work_end=started+TOTAL
    scratch=Path(tempfile.mkdtemp(prefix='fixed-rdl8-')).resolve()
    receipt=dict(status='failed',role=ROLE,identity=context,phase_seconds={},frames_submitted=0,frames_captured=0,sessions=[])
    saved_deadline=native._command_deadline
    phase='common runtime and independent source inputs'
    try:
        (out/'reader').mkdir()
        request=scratch/'windows-request.json'
        guard.seal(request,dict(identity=context,output=str(out)),guard.Deadline(started+SETUP,phase))
        owner=runner_budget.OwnedBuilds(TOTAL,SETUP,SETUP,RETIRE)
        slots=min(2,runner_budget.hosted_build_slots())
        setup_end=started+SETUP
        def run(name, slots, family, cutoff):
            before=time.monotonic()
            work=scratch/(name+'-phase')
            work.mkdir()
            env=runner_budget.child_environment(slots)
            env['TMPDIR']=str(work)
            window=runner_budget.OwnedBuilds(cutoff-before,SETUP,SETUP,RETIRE,hard_end=cutoff+RETIRE)
            result=window.call(name,family,[sys.executable,__file__,'--windows-phase',name,str(request),str(window.work_end)],
                              cwd=work,env=env,phase='build')
            return dict(exit_code=result.returncode,seconds=time.monotonic()-before)
        first=('runtime','inputs')
        completed=runner_budget.run_independent_owned([
            (name,ROLE,partial(run,name,cutoff=setup_end)) for name in first
        ],owner=owner,total=slots).require_success()
        receipt['phase_seconds'].update({name:item['seconds'] for name,item in zip(first,completed,strict=True)})
        phase='authored package export, reader build and graphics capability'
        source_end=min(time.monotonic()+SOURCE,work_end-NATIVE-TERMINAL)
        second=(('reader',setup_end),('source',source_end),('graphics',setup_end))
        completed=runner_budget.run_independent_owned([
            (name,ROLE,partial(run,name,cutoff=cutoff)) for name,cutoff in second
        ],owner=owner,total=slots).require_success()
        receipt['phase_seconds'].update({name:item['seconds'] for (name,_),item in zip(second,completed,strict=True)})
        bound=focused.read(out/'reader/setup.json')
        need(bound['identity']==context,'foreign exact native reader')
        oracle=focused.read(scratch/'oracle/reference.json')
        phase='capture'
        began=time.monotonic()
        measure(out,scratch,bound,oracle,receipt,work_end-TERMINAL)
        receipt['phase_seconds'][phase]=time.monotonic()-began
        phase='terminal'
        terminal=guard.Deadline(min(time.monotonic()+TERMINAL,work_end),'fixed RDL8 cleanup and evidence seal')
        native._command_deadline=terminal.expires
        terminal.call('retire private scratch after all owned commands returned',shutil.rmtree,scratch)
        receipt['status']='passed'
        guard.seal(out/'receipt.json',receipt,terminal)
        focused.seal(out,ROLE,context,terminal)
    except Exception as error:
        receipt.update(status='failed',first_phase=phase,failure=str(error),seconds=time.monotonic()-started)
        (out/payload.FILE).unlink(missing_ok=True)
        guard.save_failure(out/'receipt.json',receipt)
        print(f'FAIL fixed retained composition {phase}: {error}',flush=True)
        raise
    finally:
        native._command_deadline=saved_deadline
        if receipt['status'] != 'passed' and scratch.exists():
            print('Retained private failed scratch pending owner retirement: ' + str(scratch),flush=True)


def verify_session(out, arm, ticks, session, model, owners, oracle, scratch, deadline):
    folder = out/'frames'/arm
    windows = (out/'packages'/f'{arm}.nwp')
    digest = sha(windows)
    frames = {f'tick_{tick}.rgba32f' for tick in ticks}
    alpha = {f'pre_output_{tick}.rgba8' for tick in ticks}
    init = {f'owner_{i}_{name}.bin' for i in range(len(owners.banks)) for name in ('table','vertices','indices')}
    need({p.name for p in folder.iterdir()} == frames|alpha|init|{'stdout.jsonl','events.json','stderr.log','stats.json'},
         'missing, extra or wrong-tick native attachment or INIT evidence')
    need(session['arm'] == arm and session['package_sha256'] == digest and session['return_code'] == 0
         and session['d3d12_debug_layer_requested'] is True and session['stats_sha256'] == sha(folder/'stats.json'),
         'wrong package, role or retirement transcript')
    events = [json.loads(line) for line in bounded_file(folder/'stdout.jsonl', EVENT_BYTES).splitlines()]
    recorded_events = json.loads(bounded_file(folder/'events.json', EVENT_BYTES))
    need(guard.encoded(events) == guard.encoded(recorded_events) == guard.encoded(session['events']),
         'native event evidence differs between stdout, events.json and the session receipt')
    need(len(events) == len(ticks)+3 and
         events[-1] == {'event':'shutdown','ok':True,'fence_retired':True,'session_renders':len(ticks)}
         and events[1] == session['composition_init'], 'incomplete or altered stdout event sequence')
    validate_timings(session,len(owners.banks),len(ticks),model)
    stats = focused.read(folder/'stats.json')
    adapter = guard.adapter_identity(events[0],digest,'ready')
    need(guard.adapter_identity(stats,digest,None)==adapter and stats['fence_retired'] is True and
         (stats['width'],stats['height'])==source.EXTENT and stats['session_renders']==stats['frames_rendered']==len(ticks)
         and stats['post_initialization_allocation_violation'] is False, 'retired native stats differ')
    need(geometry_check(folder,scratch/'oracle',model,owners)==session['geometry'], 'wrong actual INIT receipt')
    observed = {}
    for i, (tick, capture) in enumerate(zip(ticks,session['captures'],strict=True)):
        deadline.remaining('independent selected pixel and raw capture verification')
        native.check_rendered(events[2+i],tick)
        frame = limit(folder,f'tick_{tick}.rgba32f',FRAME_BYTES)
        actual = native.scan_capture(frame,extent=source.EXTENT)
        need(capture['tick']==tick and all(capture[k]==value for k,value in actual.items() if k!='file'),
             'native presented frame or its complete pixel scan differs')
        observed[str(tick)] = pixel_check(frame,limit(folder,f'pre_output_{tick}.rgba8',4),oracle,TICKS[(arm,tick)])
    need(observed==session['pre_output_rgba8'], 'actual pre-output pixels differ from the separately recorded witness')
    return adapter


def verify_focused_selection(receipt):
    passed = {'setup': 'passed', 'call': 'passed', 'teardown': 'passed'}
    need(receipt.get('requested') == receipt.get('collected') == [SELECTOR]
         and receipt.get('results') == {SELECTOR: passed} and receipt.get('collection_skips') == [],
         'expected the single completed fixed composition selector')


def recorded_windows_output(setup_dir):
    # The reader is configured with -S <checkout>/src/studio. The sealed cache
    # binds that Windows checkout independently of the session's claimed paths.
    prefix = 'CMAKE_HOME_DIRECTORY:INTERNAL='
    cache = bounded_file(setup_dir/'reader-CMakeCache.txt', 4*1024**2).decode('utf-8')
    homes = [line.removeprefix(prefix) for line in cache.splitlines() if line.startswith(prefix)]
    need(len(homes) == 1, 'expected one recorded Windows Studio configure directory')
    studio = PureWindowsPath(homes[0])
    need(studio.is_absolute() and '..' not in studio.parts and studio.parts[-2:] == ('src', 'studio'),
         'recorded configure directory is outside the Windows Studio source tree')
    return studio.parent.parent/'build'/'pr-focused'/'evidence'/'retained-composition-r3'


def verify_recorded_session(session, arm, ticks, reader, windows_output):
    folder = windows_output/'frames'/arm
    expected = [reader, '--package', windows_output/'packages'/f'{arm}.nwp', '--session',
                '--allow-software-adapter', '--width', str(WIDTH), '--height', str(HEIGHT),
                '--stats-json', folder/'stats.json', '--capture-dir', folder,
                '--validation', '--software-adapter-only', '--observe-retained-geometry']
    command = session.get('command')
    need(session.get('arm') == arm and isinstance(command, list) and len(command) == len(expected)
         and all(isinstance(actual, str) and
                 (PureWindowsPath(actual) == want if isinstance(want, PureWindowsPath) else actual == want)
                 for actual, want in zip(command, expected, strict=True)),
         'recorded Windows command differs from the fixed reader and source arm')
    captures = session.get('captures')
    need(isinstance(captures, list) and len(captures) == len(ticks)
         and all(isinstance(row, dict) and type(row.get('tick')) is int and row['tick'] == tick
                 and isinstance(row.get('file'), str)
                 and PureWindowsPath(row['file']) == folder/f'tick_{tick}.rgba32f'
                 for tick, row in zip(ticks, captures, strict=True)),
         'recorded Windows capture path or tick differs from the fixed source arm')


def receive_worker(out, original_receipt, archive, head, base, run, attempt):
    from raster_shader_verify import RasterShaderReplay
    import rebind_package
    from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive

    started = time.monotonic()
    deadline = guard.Deadline(started+580,'fixed independent RDL8 receiver')
    verify_focused_selection(focused.read(original_receipt))
    context = focused.receive(out,original_receipt,ROLE,SELECTOR,
        {'source_sha':head,'base_sha':base,'run_id':run,'run_attempt':attempt,'pr_number':257})
    bound,_ = focused.verify_setup(out/'reader',context,extra_inputs=INPUTS,setup_seconds=SETUP+RETIRE)
    need(sha(out/'reader.exe')==bound['tools']['reader']['sha256'] and tree_bytes(out)<=ASSET_BYTES,
         'reader custody or sealed R3 evidence bound differs')
    need({p.name for p in out.iterdir()}=={'reader','reader.exe','source','packages','frames','receipt.json',payload.FILE},
         'proof top-level member inventory differs')
    need({p.name for p in (out/'source').iterdir()}=={f'{arm}.nwgraph' for arm in ARMS}|{'neutral-clock.song.json'} and
         {p.name for p in (out/'packages').iterdir()}=={f'{arm}{suffix}' for arm in ARMS for suffix in ('.nwp','.json','.build.json')} and
         {p.name for p in (out/'frames').iterdir()}==set(ARMS),'closed source, package or frame roles differ')
    receipt=focused.read(out/'receipt.json')
    need(receipt['status']=='passed' and receipt['identity']==context and receipt['role']==ROLE and
         receipt['frames_submitted']==receipt['frames_captured']==FRAME_COUNT and len(receipt['sessions'])==len(ARMS),
         'missing passed producer source/results/frames')
    windows_output = recorded_windows_output(out/'reader')
    reader = PureWindowsPath(bound['tools']['reader']['path'])
    need(reader.is_absolute() and '..' not in reader.parts, 'missing absolute bound Windows reader')
    for (arm, ticks), session in zip(ARMS.items(), receipt['sessions'], strict=True):
        verify_recorded_session(session, arm, ticks, reader, windows_output)
    with tempfile.TemporaryDirectory(prefix='fixed-rdl8-receive-') as name:
        scratch = Path(name)
        source.stage(scratch/'source')
        need(all(p.read_bytes()==(out/'source'/p.name).read_bytes() for p in (scratch/'source').iterdir()),
             'delivered graph or neutral score differs from independent editable source')
        oracle = reference.derive(scratch/'source',scratch/'oracle')
        need(oracle['source']==EXPECTED_SOURCES,'independent fixture source drifted')
        # The real package SHA, Win32 compiler identity, role metadata, and
        # exact re-lowering bind before consuming any sealed platform DXIL.
        expected_keys=set()
        checked=0
        replay_rows=[]
        adapter=None
        with shared_replay_archive(archive,owned_group=True), SolidSurfaceReplay(archive=archive,expires=deadline.expires) as tools:
            replay=RasterShaderReplay(tools)
            for i,(arm,ticks) in enumerate(ARMS.items()):
                began=time.monotonic()
                document_path=scratch/'source'/f'{arm}.nwgraph'
                document=compiler.load_graph(document_path)
                package=out/'packages'/f'{arm}.nwp'
                claims=focused.read(package.with_suffix('.json'))
                need(sha(package)==claims['package'] and sha(document_path)==claims['source'] and
                     sha(package.with_suffix('.build.json'))==claims['source_report_sha256'], 'source and package inventories differ')
                model,owners,expected,wrapper=admit(arm,package,document)
                if arm!='linked':
                    # No producer tool or generated source is reused. This
                    # existing rebind independently reassembles every byte.
                    result=rebind_package.rebind_raster(document_path,package.read_bytes(),scratch/f'{arm}.nwp')
                    need(result['canonical_semantic_digest']==claims['semantic'] and
                         not result['semantic_digest_test_identity'],'direct canonical semantic identity differs')
                for code,row in expected:
                    deadline.remaining('check actual source-derived DXIL slot')
                    expected_keys.add((code.hlsl_sha256,code.entry_point,code.target,code.thread_group,code.family))
                    compared=compare_role(replay,code,row)
                    replay_rows.append(dict(arm=arm,slot=row.shader_id,root=row.root_signature_id,entry=code.entry_point,
                                            hlsl_sha256=code.hlsl_sha256,**compared))
                    checked+=1
                if wrapper is not None:
                    code,row=wrapper
                    expected_keys.add((code.hlsl_sha256,code.entry_point,code.target,code.thread_group,code.family))
                    compared=tools.verify_layered_compositor(hlsl=code.hlsl,slot=row.shader_id,actual_dxil=row.blob)
                    replay_rows.append(dict(arm=arm,slot=row.shader_id,root=row.root_signature_id,entry=code.entry_point,
                                            hlsl_sha256=code.hlsl_sha256,**compared))
                    checked+=1
                observed=verify_session(out,arm,ticks,receipt['sessions'][i],model,owners,oracle,scratch,deadline)
                need(adapter is None or observed==adapter,'WARP identity changed across proof phases')
                adapter=observed
                print(f'END independent RDL8 receive {arm} ({time.monotonic()-began:.3f}s)',flush=True)
            metrics=tools.metrics()
        need(checked==metrics['matched_slots']==741 and len(expected_keys)==metrics['distinct_compiles']==160,
             'wrong complete independent shader replay inventory')
        equality(receipt)
    guard.seal(Path.cwd()/'retained-composition-received.json',dict(status='passed',identity=context,
        slots=checked, unique=len(expected_keys), adapter=adapter, metrics=metrics, replay=replay_rows,
        elapsed_seconds=time.monotonic()-started),deadline)


def receive(args):
    from ci.linux_owned import Command, LinuxOwner
    need(sys.platform=='linux' and len(args)==7,'independent Linux bundle, receipt, archive, head, base, run and attempt required')
    work=Path.cwd()
    env=runner_budget.child_environment(1)
    env['TMPDIR']=str(work)
    argv=[sys.executable,__file__,'--receive-worker',*(str(Path(p).resolve()) for p in args[:3]),*args[3:]]
    LinuxOwner(600,RETIRE).run([Command('retained-composition-receive',argv,work,env,590)],workers=1)


if __name__ == '__main__':
    mode, *args = sys.argv[1:]
    if mode=='--prepare-arm' and len(args)==2:
        prepare_arm(Path(args[0]),args[1])
    elif mode=='--windows-phase' and len(args)==3:
        windows_phase(args[0],Path(args[1]),float(args[2]))
    elif mode=='--receive':
        receive(args)
    elif mode=='--receive-worker' and len(args)==7:
        receive_worker(*(Path(p) for p in args[:3]),*args[3:])
    else:
        raise ValueError('unknown fixed proof operation')
