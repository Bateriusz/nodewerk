"""PR275 disposable one-frame source proof. No work occurs on import."""
from __future__ import annotations

from array import array
from contextlib import contextmanager
from dataclasses import asdict, replace
from hashlib import sha1, sha256
import json
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
REFERENCE = HERE / 'candy_rotate_native_reference.json'
REFERENCE_SHA = 'ce884c097866b0431123a9b94cbeab331dc03f7bc9f2c7e9879add1eede4cd18'
SELECTOR = 'tests/pr_focused/focused_candy_rotate_native.py::test_rotate_josie_fhd'
ROLE = 'candy-rotate-source'
ENGINE = '71c245129bf387d887a2b897332b2904834c36e6'
BASE = '2b0242adada3d1266625b496919391e3e514a97b'
MASTER = ROOT / 'samples/candytron/candytron.nwgraph'
MIB = 1024 * 1024
CAPTURE = HERE / 'candy_rotate_capture.cpp'
PATHS = (SELECTOR.split('::')[0], *(p.relative_to(ROOT).as_posix() for p in (Path(__file__).resolve(),REFERENCE,CAPTURE)))
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tools/ci')]


def need(condition, message):
    if not condition:
        raise ValueError('Candytron focused proof: ' + message)


def read(path, cap=32*MIB):
    path = Path(path)
    need(path.is_file() and not path.is_symlink() and path.stat().st_size <= cap,
         'missing, linked or oversized evidence file: ' + path.name)
    return path.read_bytes()


def sha(data):
    return sha256(data).hexdigest()


def identity(path, cap=32*MIB):
    data = read(path, cap)
    return {'bytes':len(data), 'sha256':sha(data)}


def save(path, value):
    path = Path(path)
    payload = json.dumps(value, sort_keys=True, indent=2, allow_nan=False).encode() + b'\n'
    need(len(payload) <= 8*MIB, 'oversized receipt')
    path.parent.mkdir(exist_ok=True,parents=True)
    temporary = path.with_suffix(path.suffix + '.pending')
    with temporary.open('xb') as stream:
        stream.write(payload)
    temporary.replace(path)


def load(path, cap=8*MIB):
    return json.loads(read(path, cap))


def git(*args):
    return subprocess.check_output(['git',*args],cwd=ROOT,timeout=20).decode().strip()


def reference():
    data = read(REFERENCE).replace(b'\r\n',b'\n')
    need(sha(data) == REFERENCE_SHA, 'reviewed reference bytes')
    value = json.loads(data)
    need(value['schema'] == 'candy-rotate-native-v1' and value['authority']['engine_head'] == ENGINE,
         'reviewed reference authority')
    return value


def git_blob(data):
    return sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()


def tree_entries(revision, *paths):
    rows = git('ls-tree','-rz','--full-tree',revision,'--',*paths).split('\0')
    return {path:meta for meta,path in (row.split('\t',1) for row in rows if row) if path not in PATHS}


def source_binding():
    ref = reference()
    head = git('rev-parse','HEAD')
    authority = ref['authority']
    carry = authority['carry_head']
    need(authority['base_head'] == BASE and git('rev-parse',BASE+'^{tree}') == authority['base_tree'],
         'exact actual main tree')
    need(git('rev-parse',ENGINE+'^{tree}') == authority['engine_tree'], 'exact historical shipping tree')
    need(git('rev-parse',carry+'^{tree}') == authority['carry_tree'] and
         git('show','-s','--format=%P',carry).split() == authority['carry_parents'] ==
         [authority['prior_proof_head'],BASE], 'exact reviewed current-main carry and ordered parents')
    early = git('diff','--name-status',ENGINE,authority['prior_proof_head']).splitlines()
    need(set(early) == {'A\t'+name for name in PATHS}, 'original proof-only increment')
    need(git('rev-parse','HEAD^') == carry, 'proof descends directly from the reviewed carry')
    need(not git('status','--porcelain','--untracked-files=no'), 'clean tracked source checkout')
    change = git('diff','--name-status',carry,head).splitlines()
    need(bool(change) and set(change) <= {'M\t'+name for name in PATHS}, 'disposable proof paths only')
    source_tree = tree_entries(head)
    encoded_tree = ''.join(f'{meta}\t{name}\0' for name,meta in sorted(source_tree.items())).encode()
    need({'count':len(source_tree),'sha256':sha(encoded_tree)} == authority['nonproof_inventory'],
         'complete source matches the received shipping union')
    entries = tree_entries(head,*ref['producer_source_paths'])
    rows,canonical = {},[]
    for name,meta in sorted(entries.items()):
        mode,kind,blob = meta.split()
        need(kind == 'blob' and mode in ('100644','100755'), 'regular source Git object: '+name)
        raw = read(ROOT/name)
        content = raw if git_blob(raw) == blob else raw.replace(b'\r\n',b'\n')
        need(git_blob(content) == blob, 'source Git object: '+name)
        rows[name] = {'git_blob':blob,'sha256':sha(content),'working_sha256':sha(raw)}
        canonical.append((name,sha(content)))
    encoded = json.dumps(canonical,separators=(',',':')).encode()
    need({'count':len(rows),'sha256':sha(encoded)} == ref['source_inventory'], 'closed source inventory')
    need(all(rows[name]['sha256'] == digest for name,digest in ref['source_sample'].items()), 'exact Candytron sample')
    return {'head':head,'tree':git('rev-parse','HEAD^{tree}'),'engine':ENGINE,'base':BASE,
            'authority':authority,'sources':rows,
            'proof':{p:identity(ROOT/p) for p in PATHS}}


def header_text(ref):
    rows = ref['memory']['resources']
    need(len(rows) == 160 and len({r['resource_id'] for r in rows}) == len(rows), 'closed resource census')
    lines = ['#pragma once','#include <array>','#include <cstdint>',
             'struct ExpectedResource { std::uint32_t id,width,height; std::uint64_t logical_bytes,max_bytes;',
             '    const char *kind,*format,*usage,*name; };',
             f'inline constexpr std::array<ExpectedResource,{len(rows)}> expected_resources{{{{']
    for row in rows:
        integers = (row[k] for k in ('resource_id','width','height','logical_bytes','max_queried_bytes'))
        strings = (row[k] for k in ('kind','format','usage','name'))
        lines.append('    {' + ','.join([*(f'{n}u' for n in integers),*(json.dumps(s) for s in strings)]) + '},')
    return '\n'.join([*lines,'}};',''])


def semantic_key(role):
    return (role.hlsl_sha256,role.entry_point,role.target,tuple(role.thread_group),role.family)


def scan_raw(raw, matrix):
    width,height = matrix['output_extent']
    left,top,viewport_width,viewport_height = matrix['active_viewport']
    need(len(raw) == matrix['frame_present_bytes'] == width*height*16, 'exact one RGBA32F output length')
    values = array('f')
    values.frombytes(raw)
    if sys.byteorder != 'little':
        values.byteswap()
    black = struct.pack('<4f',0.,0.,0.,1.)*left
    need(top == 0 and viewport_height == height and width-left-viewport_width == left, 'exact centered aperture')
    for y in range(height):
        row = y*width*16
        need(raw[row:row+16*left] == black and raw[row+16*(left+viewport_width):row+16*width] == black,
             f'nonopaque or nonblack border on row {y}')
    for i in range(0,len(values),4):
        r,g,b,a = values[i:i+4]
        need(0. <= r <= 1. and 0. <= g <= 1. and 0. <= b <= 1. and a == 1.,
             'nonfinite or out-of-range pre-display RGB or nonopaque alpha')
    sites = {}
    scale = struct.unpack('<f',struct.pack('<f',1/255))[0]
    for row in matrix['sites']:
        pos = (row['y']*width+row['x'])*4+row['channel']
        code = int(round(values[pos]*255))
        word = bytes(raw[4*pos:4*(pos+1)])
        need(word in (struct.pack('<f',code/255),struct.pack('<f',code*scale)), 'selected site is not RGB8-expanded')
        need(row['accepted'][0] <= code <= row['accepted'][1], row['name']+f' outside predeclared interval: {code}')
        sites[row['name']] = {'x':row['x'],'y':row['y'],'channel':row['channel'],'code':code,'word':word.hex()}
    return {'bytes':len(raw),'sha256':sha(raw),'pixels':width*height,'sites':sites}


def whole_model(data, *, release=True):
    """Reconstruct the complete typed current model using opaque original DXIL leaves."""
    import nw03_compiler as compiler
    import nw06_retained_geometry_recipe as recipe
    import nw06_raster
    from nw06_raster_affine import Affine
    import nw20_composition as composition
    import nw20_whole_film as whole
    import nwp_package as wire
    import nwp_raster as raster
    from release_sample_delivery import check_raster_program, raster_role_sources

    ref = reference()
    matrix = ref['matrix']
    model = wire.decode_package(data,allow_dev=not release)
    expected_flags = wire.AUDIO_EXTENSION_FLAG | int(release)
    need(model.flags == expected_flags, 'exact release and audio flags')
    doc = compiler.load_graph(MASTER)
    film = composition.read(doc)
    need(len(film.clips) == 20 and not film.titles and film.credit is None, 'ordinary twenty-cue master')
    active, = (clip for clip in film.clips if clip.start <= matrix['master_tick'] < clip.end)
    need((active.start,active.end,active.local_start) == (3316289,3914912,0) and
         Path(active.target).name == 'rotate_josie_fx.nwgraph' and
         matrix['master_tick'] - active.start + active.local_start == matrix['local_tick'], 'exact active child and clock')
    child, issues = compiler.parse_graph_text(active.graph,source_name=active.target)
    need(child is not None and not issues, 'exact selected source graph parses')
    scene = nw06_raster.read(child)
    view,layers,local = scene.camera['source_euler'],scene.layers,matrix['local_tick']
    need(Affine(view.clock,view.windows,()).phase(local) == matrix['camera_phase_q16'] and
         len(layers) == 1 and layers[0].blend == 'multiply' and layers[0].interpolation == 'step' and
         list(layers[0].codes(local)[:3]) == matrix['late_multiplier_rgb8'], 'exact source camera phase and late multiplier')
    extent = tuple(matrix['output_extent'])
    need(list(replace(scene,width=extent[0],height=extent[1]).viewport) == matrix['active_viewport'],
         'exact authored FHD viewport')
    atlas = whole.overlay_atlas(film,extent)
    lowered = whole.lower_program(doc,film,atlas,extent)
    resources,parameters,init,frames,selected,roles,_ = lowered
    roots = whole.program_roots(selected)
    need(tuple(check_raster_program(doc,film,model,lowered)) == tuple(roles), 'complete source program')
    origins = raster_role_sources(film,model)
    cue = film.clips.index(active)
    bank, = (b for b in raster.parse_ownership(model).banks if len(b.parts) == 16 and
             (b.width,b.height) == (1920,1080))
    need(len(roles) == matrix['positive_shader_slots'] and
         len({semantic_key(role) for role in roles}) == matrix['positive_semantic_keys'], 'closed actual shader-role census')
    keys = [semantic_key(role)[:3] for role in roles]
    need(len(set(keys)) == matrix['positive_semantic_keys'], 'ordinary cache-key closure')
    version = model.capability.toolchain_dxc_version
    if release:
        need(version == '1.8.2407.7', 'pinned Windows production DXC')
    fingerprint = dict(graph=doc.semantic_identity().digest,dxil=version,optimization='O2',
        scenes=[c.sources for c in film.clips],shaders=keys,overlay_sha256=sha(atlas),score_sha256=sha(film.score))
    geometry = recipe.fingerprint_entries(parameters,roots,init)
    if geometry:
        fingerprint[recipe.FINGERPRINT_KEY] = geometry
    if any(p.type == 'retained_prototype_v1' for p in parameters):
        from nw06_retained_surface_program import fingerprint_entries
        fingerprint['retained_prototypes_v1'] = fingerprint_entries(parameters,roots,init)
    if any(p.type in ('retained_draws_v8','retained_draws_v9') for p in parameters):
        from nw06_retained_composition_program import FINGERPRINT_KEY,fingerprint_entries
        fingerprint[FINGERPRINT_KEY] = fingerprint_entries(parameters)
    shaders = model.shaders  # check_raster_program authenticated all typed shader owners.
    cap = wire.CapabilityRecord(**wire.derive_capability_requirements(resources,init,frames,shaders,roots),
        toolchain_dxc_version=version,toolchain_identity='dxc:'+version,
        compiler_fingerprint='sha256:v1:'+sha(wire.canonical_json_bytes(fingerprint)),
        emitted_shader_targets=tuple(sorted({s.target for s in roles})),
        required_init_instructions=tuple(sorted({r.opcode for r in init})),
        required_frame_instructions=tuple(sorted({r.opcode for r in frames})))
    cap = replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())
    expected = wire.NwpPackage(cap,resources,init,frames,parameters,shaders,roots,audio_song=film.score,flags=expected_flags)
    need(expected == model and wire.encode_package(expected) == data, 'complete independent model and canonical bytes')
    measured = [{'resource_id':r.resource_id,'name':r.name,'kind':r.kind,'format':r.format,'usage':r.usage,
        'logical_bytes':r.size_bytes,'width':r.width,'height':r.height} for r in resources]
    need(measured == [{k:v for k,v in r.items() if k != 'max_queried_bytes'} for r in ref['memory']['resources']],
         'complete literal native resource descriptor envelope')
    return model,roles,bank,origins,cue


def donors(roles, bank, origins, cue):
    draw = bank.parts[9]
    need((draw.draw_id,draw.group,draw.first_instance) == (9,0,2), 'actor third repeat pass-1 draw')
    output, = (slot for slot in bank.shaders if roles[slot-1].entry_point == 'RasterOutputCS')
    pairs = (('forced-unit',draw.vs,'    normal*=Reflection;',
              '    normal=FiniteUnit(normal);\n    normal*=Reflection;'),
             ('swapped-post-channel',output,'uint2(branch.lo[channel],branch.hi[channel])',
              'uint2(branch.lo[(channel+1u)%3u],branch.hi[(channel+1u)%3u])'))
    result = []
    keys = {semantic_key(r) for r in roles}
    for name,slot,original,mutation in pairs:
        role = roles[slot-1]
        need({row[0] for row in origins[slot]} == {cue} and role.hlsl.count(original) == 1, 'exact donor source owner')
        if name == 'forced-unit':
            need(role.entry_point == 'RasterVS' and '\n    normal=FiniteUnit(normal);' not in role.hlsl,
                 'source actor magnitude path is already unit normalized')
        changed = replace(role,hlsl=role.hlsl.replace(original,mutation))
        need(semantic_key(changed) not in keys, 'donor did not change the actual source-selected program')
        result.append((name,slot,changed))
    return result


def capture_times(start, capture_start, owner_work_end, owner_hard_end):
    hard = min(capture_start+150,owner_work_end-30)
    work = min(start+120,hard-30,owner_hard_end-30)
    need(capture_start <= start < work, 'nonpositive capture work admission')
    return {'start':start,'work_end':work,'cleanup_end':work+20,'parent_end':work+22,
            'forced_end':work+30,'capture_hard_end':hard}


def capture_intake(out, model_frame):
    """Authenticate raw floating-point and actual stock counter evidence."""
    out = Path(out)
    matrix,memory = (reference()[k] for k in ('matrix','memory'))
    session = load(out/'capture/session.json')
    timing = load(out/'capture/deadlines.json')
    log = read(out/'logs/capture.log',MIB)
    raw_stats = {k:session[k] for k in ('after_init','after_render','after_readback')}
    a,b,c = raw_stats.values()
    lane = ('resource_bytes','upload_bytes','descriptors','heaps','plan_bytes','descriptor_allocations','resize_calls')
    need(all(a[k] == b[k] == c[k] for k in lane) and
         b['allocations'] == a['allocations'] and c['allocations'] == b['allocations']+1 and
         a['cumulative_resource_bytes'] == b['cumulative_resource_bytes'] and
         c['cumulative_resource_bytes']-b['cumulative_resource_bytes'] == memory['readback_committed_bytes'] and
         all(r['post_initialization_violation'] is False for r in (a,b,c)), 'separated render/readback allocation accounting')
    need(a['rendered'] == 0 and b['rendered'] == c['rendered'] == 1 and
         a['presented'] == b['presented'] == c['presented'] == a['resize_calls'] == 0, 'one headless render')
    need(a['resource_bytes'] == a['plan_bytes'] and a['upload_bytes'] == memory['upload_ring_bytes'] and
         a['descriptors'] == memory['descriptors']['headless_descriptors'], 'engine initialization totals')
    plan = load(out/'capture/resource-plan.json')
    for row,expected in zip(plan,memory['resources'],strict=True):
        need(all(row[k] == v for k,v in expected.items() if k != 'max_queried_bytes') and
             0 < row['alignment'] and not row['alignment'] & (row['alignment']-1) and
             row['allocation_bytes']%row['alignment'] == row['heap_offset'] == row['frame_slot'] == 0 and
             row['logical_bytes'] <= row['allocation_bytes'] <= expected['max_queried_bytes'], 'exact committed native resource plan')
    need(sum(x['allocation_bytes'] for x in plan) == a['resource_bytes'] <= memory['resource_bytes_ceiling'], 'native committed sum')
    init = a['resource_bytes']+a['upload_bytes']+memory['init_player_reserve']
    peak = b['resource_bytes']+b['upload_bytes']+64*b['descriptors']+memory['readback_committed_bytes']
    need(init <= memory['preflight_max'] and peak <= memory['readback_peak_max'] and
         session['memory_budget'] == memory['memory_budget_bytes'], 'actual native memory admission')
    need((session['width'],session['height']) == tuple(matrix['output_extent']) and
         session['master_tick'] == matrix['master_tick'] and
         (session['initializations'],session['renders'],session['readbacks'],session['shutdowns']) == (1,1,1,1) and
         session['validation'] is True and session['diagnostics'] == [] and
         session['fence_retired'] is True and session['frame_order'] == list(model_frame), 'one exact validated frame lifetime')
    selected = session['selected_adapter']
    emitted = [json.loads(line) for line in re.findall(rb'^CANDY_ROTATE_ACTUAL_ADAPTER=(\{.*\})\r?$',log,re.M)]
    need(emitted == [selected] and selected == session['enumerated_warp'] and
         selected['available'] is True and selected['software'] is True and
         session['adapter_description'] and session['driver_version'] and session['windows_build'] > 0 and
         session['feature_level_queried'] and session['feature_level'] >= 0xc000 and
         session['shader_model_queried'] and session['shader_model'] >= 0x60, 'actual software WARP identity and capabilities')
    need(not re.search(rb'NW_D3D12_(?:VALIDATION_ERROR|MESSAGE=[^\n]*severity=[01]\b)|\bdevice_removed\b',log,re.I),
         'raw error, corruption or removal diagnostics')
    boundaries = [(stage.decode(),float(value)) for value,stage in
                  re.findall(rb'^BOUNDARY candy-rotate ([0-9.]+) ([-a-z]+)\r?$',log,re.M)]
    order = ['initialize-start','initialize-end','render-start','render-end','readback-start','readback-end','shutdown-start','shutdown-end']
    need([x[0] for x in boundaries] == order and
         all(x[1] <= y[1] for x,y in zip(boundaries,boundaries[1:])) and
         timing['start'] <= boundaries[0][1] and boundaries[1][1]-timing['start'] < 90 and
         boundaries[5][1]-boundaries[2][1] < 45 and boundaries[7][1]-boundaries[6][1] < 15 and
         boundaries[7][1] < timing['work_end'] and
         all(session[k] == timing[k] for k in ('start','work_end','cleanup_end')), 'actual serial capture phase boundaries')
    raw = scan_raw(read(out/'capture/frame.rgba32f'),matrix)
    need(raw['sha256'] == session['raw_sha256'] and raw['bytes'] == session['raw_bytes'] and
         session['package_sha256'] == identity(out/'film.nwp')['sha256'], 'actual package/tick/raw custody')
    return {'status':'PASS','raw':raw,'snapshots':raw_stats,'initialization_bytes':init,'peak_bytes':peak,
            'actual_adapter':selected,'boundaries':boundaries,'warnings':len(re.findall(rb'severity=2\b',log))}


def remaining(end, stage):
    left = end - time.monotonic()
    need(0 < left, 'expired absolute work cutoff: '+stage)
    return left


def publish_first(out, info):
    """Install a complete first record without replacing a competing record."""
    with tempfile.NamedTemporaryFile(mode='wb',dir=out,prefix='cause-',suffix='.pending',delete=False) as stream:
        pending = Path(stream.name)
        stream.write(json.dumps(info,sort_keys=True,allow_nan=False).encode()+b'\n')
    try:
        os.link(pending,out/'first-cause.json')
    except FileExistsError:
        pass
    finally:
        pending.unlink()


def live(message):
    try:
        print(message,flush=True)
    except (OSError,UnicodeError):
        # An observer console failure must never replace the owned command status.
        pass


@contextmanager
def pulse(label, start):
    done = threading.Event()
    def watch():
        while not done.wait(15):
            live(f'PROGRESS CI Candy {label} elapsed={time.monotonic()-start:.3f}s')
    heartbeat = threading.Thread(target=watch,daemon=True)
    heartbeat.start()
    try:
        yield
    finally:
        done.set()
        heartbeat.join(1)


def command(owner, family, out, label, args, *, end, cap, slots, phase='build', fault=None):
    import runner_budget
    from ci import bounded_build

    start = time.monotonic()
    work = min(end,owner.work_end,start+cap)
    stream_limit = 16*1024
    line_limit = 128
    argv = list(map(str,args))
    executable = Path(argv[0]).name
    live(f'START CI Candy {label} command={executable} phase={phase} slots={slots} work={max(0,work-start):.3f}s')
    seen = streamed = lines = 0
    tail = bytearray()
    signalled = False
    try:
        remaining(work,label)
        with (out/'logs'/f'{label}.log').open('xb') as log:
            def emit(chunk):
                nonlocal seen,streamed,lines,signalled
                chunk = chunk if isinstance(chunk,bytes) else chunk.encode()
                keep = min(max(MIB-seen,0),len(chunk))
                log.write(chunk[:keep]); log.flush()
                seen += len(chunk)
                tail.extend(chunk[-4096:]); del tail[:-4096]
                if seen > MIB:
                    family.fail(label,'evidence','bounded command log overflow')
                if fault is not None and not signalled and b'CANDY_ROTATE_FAILURE ' in tail:
                    signalled = True
                    first = load(out/'capture/first-cause.json',MIB)
                    now = time.monotonic()
                    need(first['package_sha256'] == fault and start <= first['observed'] <= now and
                         type(first['exit']) is int and first['exit'] != 0, 'actual first native fault identity')
                    publish_first(out,{'stage':'capture','native':first})
                    family.fail(label,'native',first['stage'])
                sample = chunk[:stream_limit-streamed].splitlines(keepends=True)
                for line in sample[:line_limit-lines]:
                    live(f'[Candy {label}] '+line.rstrip(b'\r\n').decode('utf-8',errors='backslashreplace'))
                    streamed += len(line)
                    lines += 1
            env = runner_budget.child_environment(slots)
            window = bounded_build.Window(work,work+owner.cleanup,owner.hard_end,owner.cleanup)
            with pulse(label,start):
                result = bounded_build.run_command(label,argv,cwd=ROOT,env=env,
                                                   family=family,window=window,emit=emit)
        record = {'started':start,'finished':time.monotonic(),'work_end':work,'retirement_end':window.effective_hard_end,
                  'status':result.status,'exit':result.returncode,'tree_empty':result.tree_empty,'output_retired':result.output_retired,
                  'cleanup_faults':list(result.cleanup_faults),'log_bytes':seen,'live_log_bytes':streamed,
                  'live_log_lines':lines,'argv':argv,'slots':slots,'phase':phase,
                  'first_fault':asdict(result.primary) if result.primary is not None else None}
        save(out/'commands'/f'{label}.json',record)
        if result.status != 'succeeded' or not result.safe_to_release or seen > MIB:
            if seen > streamed:
                last = bytes(tail[-2048:]).decode('utf-8',errors='backslashreplace').strip()
                live(f'[Candy {label} last child output] {last!r}')
            first = result.primary
            cause = f' first_fault={first.command}/{first.phase} {first.detail}' if first is not None else ''
            raise ValueError(f'failed or unretired {label}: status={result.status} exit={result.returncode} '
                             f'tree_empty={result.tree_empty} output_retired={result.output_retired}{cause}')
        live(f'RETIRED CI Candy {label} status={result.status} exit={result.returncode} '
             f'elapsed={record["finished"]-start:.3f}s tree_empty={result.tree_empty} output_retired={result.output_retired} '
             f'omitted_console_bytes={seen-streamed}')
        return record
    except BaseException as exc:
        live(f'FAIL CI Candy {label} command={executable} elapsed={time.monotonic()-start:.3f}s '
             f'{type(exc).__name__}: {str(exc)[:1024]!r}')
        raise


def bootstrap_tools(out, end):
    import bunt_raster_native as native
    dxc = shutil.which('dxc.exe')
    need(dxc is not None, 'pinned Windows DXC missing')
    stamp = Path(os.environ['RUNNER_TEMP'])/'nw01-bootstrap-provenance.json'
    binding = source_binding()
    tools = native.toolchain(ROOT,stamp,Path(dxc),binding['head'],probe=lambda _label,args,**kw:
        subprocess.run(args,cwd=kw['cwd'],capture_output=True,text=True,check=True,
                       timeout=min(kw['timeout'],remaining(end,'DXC version'))))
    shutil.copyfile(stamp,out/'bootstrap-provenance.json')
    save(out/'toolchain.json',tools)
    save(out/'source-binding.json',binding)


def build_files(scratch):
    header = scratch/'candy_rotate_resources.h'
    header.write_text(header_text(reference()),encoding='utf-8',newline='\n')
    targets = scratch/'candy-rotate-targets.cmake'
    targets.write_text(f'''add_executable(candy_capture "{CAPTURE.as_posix()}")
add_executable(candy_reader "{(ROOT/'tests/nw06_raster_package_contract.cpp').as_posix()}")
foreach(t IN ITEMS candy_capture candy_reader)
  target_link_libraries(${{t}} PRIVATE nw08_player_bootstrap nw08_package_player gdi32)
  target_compile_definitions(${{t}} PRIVATE NW08_AUTHORING_RUNTIME=1)
  target_include_directories(${{t}} PRIVATE "{scratch.as_posix()}")
  nw_apply_player_profile(${{t}})
endforeach()
''',encoding='utf-8',newline='\n')
    hook = scratch/'candy-rotate-hook.cmake'
    hook.write_text(f'''if(PROJECT_NAME STREQUAL "nodewerk_studio")
  cmake_language(DEFER DIRECTORY "${{CMAKE_SOURCE_DIR}}" CALL include "{targets.as_posix()}")
endif()
''',encoding='utf-8',newline='\n')
    return header,targets,hook


def build_custody(out, scratch, helper, end):
    import dependency_check
    runtime = scratch/'runtime'
    studio = scratch/'studio'
    tools = load(out/'toolchain.json')['files']
    headers = sorted((runtime/'shaders/generated').glob('*.h'))
    need(len(headers) == reference()['matrix']['windows_bootstrap_compiles'], 'eleven stock offline headers')
    destination = out/'build'
    destination.mkdir()
    overlay = studio/'generated/nw08-authoring-runtime'
    files = [*headers,*(scratch/name for name in ('candy_rotate_resources.h','candy-rotate-hook.cmake','candy-rotate-targets.cmake')),
             *(overlay/name for name in ('package_player.h','package_player.cpp'))]
    rows = {}
    for tag,project in (('runtime',runtime),('studio',studio)):
        compilers = list((project/'CMakeFiles').glob('*/CMakeCXXCompiler.cmake'))
        need(len(compilers) == 1,'exact CMake compiler record')
        compiler = re.findall(r'^set\(CMAKE_CXX_COMPILER "([^";]+)"\)$',compilers[0].read_text(encoding='utf-8'),re.M)
        need(len(compiler) == 1 and Path(compiler[0]).resolve() == Path(tools['clang-cl.exe']['path']).resolve(), 'actual pinned compiler')
        cache = (project/'CMakeCache.txt').read_text(encoding='utf-8')
        need(re.search(r'^NW_BUILD_PROFILE:[^=]+\=dev$',cache,re.M) and
             re.search(r'^CMAKE_BUILD_TYPE:[^=]+\=Debug$',cache,re.M), 'actual dev diagnostic build')
        for name in ('CMakeCache.txt','compile_commands.json'):
            target = destination/(tag+'-'+name)
            shutil.copyfile(project/name,target)
            rows[target.name] = identity(target)
        target = destination/(tag+'-CMakeCXXCompiler.cmake')
        shutil.copyfile(compilers[0],target)
        rows[target.name] = identity(target)
    for file in files:
        shutil.copyfile(file,destination/file.name)
        rows[file.name] = identity(destination/file.name)
    binaries = {}
    for name in ('candy_capture.exe','candy_reader.exe'):
        actual = studio/name
        data = read(actual)
        pe = dependency_check.parse_pe64_sections_and_imports(data)
        imports = {n.lower() for n in (*pe['imports_by_dll'],*pe['delay_imports_by_dll'])}
        need(not any('compiler' in name or 'slang' in name or name == 'dxil.dll' for name in imports),
             'standalone runtime imports a shader compiler')
        (destination/name).write_bytes(data)
        binaries[name] = {'identity':identity(actual),'pe':pe}
    save(destination/'receipt.json',{'files':rows,'binaries':binaries,'helper':identity(helper),
         'source_capture':identity(CAPTURE),'offline_shader_compiles':len(headers),
         'source_binding':identity(out/'source-binding.json'),'toolchain':identity(out/'toolchain.json')})
    remaining(end,'build custody')


def role_record(slot, record, role, occurrences):
    return {'slot':slot,'root':record.root_signature_id,'entry':role.entry_point,'target':role.target,
            'family':role.family,'group':list(role.thread_group),'hlsl_sha256':role.hlsl_sha256,
            'windows_dxil_sha256':sha(record.blob),'occurrences':occurrences}


def role_rows(model, roles, origins):
    return [role_record(slot,record,role,origins[slot])
            for slot,(record,role) in enumerate(zip(model.shaders,roles,strict=True),1)]


def export_worker(out, scratch, helper, dxc, end):
    import nw03_compiler as compiler
    import nw20_composition as composition
    import nw20_whole_film as whole

    need(sys.platform == 'win32', 'only authenticated Windows can produce the package')
    tools = load(out/'toolchain.json')['files']
    need(Path(dxc).resolve() == Path(tools['dxc.exe']['path']).resolve() and
         identity(dxc)['sha256'] == tools['dxc.exe']['sha256'], 'actual pinned export DXC')
    expected_helper = load(out/'helper.json')
    need(identity(helper) == expected_helper,'exact originally authenticated graph helper')
    journal = []
    lock = threading.Lock()
    original_run = compiler._run_dxc
    def observed(binary,hlsl_path,output_path,**options):
        remaining(end,'offline shader compile')
        row = {'entry':options['entry_point'],'target':options['target'],'optimization':options['optimization'],
               'hlsl_sha256':sha(hlsl_path.read_text(encoding='utf-8').encode()),'source':hlsl_path.name,'output':output_path.name}
        with lock:
            journal.append(row)
        result = original_run(binary,hlsl_path,output_path,**options)
        row['exit'] = result.returncode
        if output_path.is_file():
            row['dxil'] = identity(output_path)
        return result
    with compiler._verified_nw02_executable(helper,helper.parent,expected_hash=expected_helper['sha256']):
        compiler._run_dxc = observed
        try:
            graph = compiler.load_graph(MASTER)
            film = composition.read(graph)
            extent = tuple(reference()['matrix']['output_extent'])
            stage = scratch/'ordinary-dxc'
            stage.mkdir()
            stats = {}
            data,keys,slots,_ = whole.compile_whole(graph,film,whole.overlay_atlas(film,extent),dxc=str(dxc),
                cache_dir=scratch/'empty-candy-cache',optimization='O2',allow_unpinned_dxc=False,
                stage=stage,render_extent=extent,stats=stats)
            (out/'film.nwp').write_bytes(data)
            need((keys,slots,stats['shader_dxil_compiles'],stats['shader_cache_hits']) == (237,451,237,0),
                 'one original whole-master package and exact ordinary shader compilation')
            model,roles,bank,origins,cue = whole_model(data)
            records = role_rows(model,roles,origins)
            donor_rows = []
            for name,slot,role in donors(roles,bank,origins,cue):
                target = stage/(name+'.dxil')
                printed = compiler.compile_generated_shader(role,target,dxc_executable=str(dxc),optimization='O2',
                    pinned_dxc_version=compiler.load_pinned_dxc_version(ROOT))
                blob = printed['blob']
                need(blob != model.shaders[slot-1].blob, 'actual donor bytes differ from untouched parent')
                (out/(name+'.dxil')).write_bytes(blob)
                donor_rows.append({'name':name,'parent_slot':slot,'hlsl_sha256':role.hlsl_sha256,'windows_dxil_sha256':sha(blob)})
            need(len(journal) == 239 and len(donor_rows) == 2 and all(row.get('exit') == 0 for row in journal),
                 'one actual compile per reviewed program')
            save(out/'structure.json',{'original':identity(out/'film.nwp'),'flags':model.flags,'roles':records,'donors':donor_rows,
                'cue':cue,'complete_model':True,'compiler_fingerprint':model.capability.compiler_fingerprint,
                'frame_order':[op.opcode for op in model.frame]})
        finally:
            compiler._run_dxc = original_run
            save(out/'compile-journal.json',{'ordinary_compiles':237,'rows':journal})
    remaining(end,'one package and two donors')


def worker_args(mode, out, scratch, end, *extra):
    return [sys.executable,'-B',str(Path(__file__).resolve()),mode,str(out),str(scratch),str(end),*map(str,extra)]


def evidence_bounds(out):
    all_paths = list(out.rglob('*'))
    files = [p for p in all_paths if p.is_file()]
    need(all(not p.is_symlink() for p in all_paths) and 0 < len(files) <= 250 and
         max(p.stat().st_size for p in files) <= 32*MIB and sum(p.stat().st_size for p in files) <= 95*MIB,
         'bounded producer upload shape')


def produce():
    import focused_native_setup as setup
    import payload
    import runner_budget

    need(sys.platform == 'win32','actual focused Windows only')
    context = setup.focused_context(SELECTOR)
    need(setup.development.selectors(os.environ['FOCUSED_TESTS_JSON']) == [SELECTOR] and
         context['base_sha'] == BASE,'exact reviewed one-selector dispatch and current proof base')
    started = os.environ.get('NW_CI_FOCUSED_STARTED_MS','')
    need(re.fullmatch(r'[0-9]{13}',started) is not None,'authenticated focused job start')
    elapsed = time.time()-int(started)/1000
    need(0 <= elapsed < 1020-30,'Windows job/upload window')
    out = ROOT/'build/pr-focused/evidence'/ROLE
    scratch = Path(os.environ['RUNNER_TEMP'])/f"candy-rotate-{context['run_id']}-{context['run_attempt']}"
    need(not out.exists() and not scratch.exists(),'single distinct proof attempt')
    (out/'logs').mkdir(parents=True); scratch.mkdir()
    began = time.monotonic()
    owner = runner_budget.OwnedBuilds(900,420,420,30,hard_end=began+1020-elapsed)
    setup_end = min(began+420,owner.work_end-30)
    total = runner_budget.hosted_build_slots()
    save(out/'allocation.json',{'capacity':runner_budget.allocation(),'build_slots':total})
    family = owner.family()
    try:
        command(owner,family,out,'bootstrap',worker_args('bootstrap',out,scratch,setup_end-5),end=setup_end,cap=45,slots=1)
        runtime,studio = scratch/'runtime',scratch/'studio'
        _,_,hook = build_files(scratch)
        command(owner,family,out,'root-configure',['cmake','--preset','clang-cl-dev','-B',runtime,
            '-DCMAKE_EXPORT_COMPILE_COMMANDS=ON','-DNW_ENABLE_DLSS=OFF'],end=setup_end,cap=45,slots=total,phase='configure')
        command(owner,family,out,'root-headers-helper',['cmake','--build',runtime,'--target','nw_graph_cli',
            'nw_offline_shaders','nw_offline_display_shader','--parallel',str(total)],end=setup_end,cap=220,slots=total)
        helper = runtime/'nw_graph_cli.exe'
        save(out/'helper.json',identity(helper))
        command(owner,family,out,'helper-golden',worker_args('helper',out,scratch,setup_end-5,helper),end=setup_end,cap=30,slots=1)
        dxc = Path(load(out/'toolchain.json')['files']['dxc.exe']['path'])
        prepare_start = time.monotonic()
        export_end = min(prepare_start+300,owner.work_end-30)
        def native(slots, cancel):
            command(owner,cancel,out,'probe-configure',['cmake','-S',ROOT/'src/studio','-B',studio,'-G','Ninja',
                '-DCMAKE_BUILD_TYPE=Debug','-DNW_BUILD_PROFILE=dev','-DNW_ENABLE_DLSS=OFF',
                '-DCMAKE_EXPORT_COMPILE_COMMANDS=ON','-DNW_STUDIO_ROOT='+str(ROOT),
                '-DNW_STUDIO_RUNTIME_BUILD_DIR='+str(runtime),'-DCMAKE_PROJECT_INCLUDE='+str(hook),
                '-DCMAKE_TOOLCHAIN_FILE='+str(ROOT/'cmake/toolchains/clang-cl-x64.cmake')],
                end=setup_end,cap=45,slots=slots,phase='configure')
            command(owner,cancel,out,'probe-reader-build',['cmake','--build',studio,'--target','candy_capture','candy_reader',
                '--parallel',str(slots)],end=setup_end,cap=220,slots=slots)
            build_custody(out,scratch,helper,setup_end)
        def graphics(slots, cancel):
            text = ("$ErrorActionPreference='Stop'; $c=Get-WindowsCapability -Online | "
                    "Where-Object {$_.Name -like 'Tools.Graphics.DirectX*'} | Select-Object -First 1; "
                    "if($null -eq $c){throw 'Windows Graphics Tools unavailable'}; "
                    "if($c.State -ne 'Installed'){Add-WindowsCapability -Online -Name $c.Name}")
            command(owner,cancel,out,'graphics-tools',['powershell.exe','-NoProfile','-NonInteractive','-Command',text],
                    end=setup_end,cap=150,slots=slots)
        def export(slots,cancel):
            command(owner,cancel,out,'source-export',worker_args('export',out,scratch,export_end-5,helper,dxc),
                    end=export_end,cap=300,slots=slots)
        tasks = [('native','prepare',native),('graphics','prepare',graphics),('export','prepare',export)]
        runner_budget.run_independent_owned(tasks,owner=owner,total=total,max_workers=3).require_success()
        command(owner,family,out,'reader',[studio/'candy_reader.exe',out/'film.nwp',scratch/'roundtrip.nwp','roundtrip'],
                end=min(export_end,owner.work_end-30),cap=30,slots=1)
        need(identity(scratch/'roundtrip.nwp') == identity(out/'film.nwp'),'actual stock C++ reader roundtrip')
        capture_start = time.monotonic()
        times = capture_times(time.monotonic(),capture_start,owner.work_end,owner.hard_end)
        (out/'capture').mkdir()
        save(out/'capture/deadlines.json',times)
        # A separate actual Job owner preserves the inner and outer retirement windows.
        session_owner = runner_budget.OwnedBuilds(150,30,150,8,hard_end=times['forced_end'])
        seal_sha = identity(out/'film.nwp')['sha256']
        command(session_owner,session_owner.family(),out,'capture',[studio/'candy_capture.exe',out/'film.nwp',out/'capture',
            seal_sha,repr(times['start']),repr(times['work_end']),repr(times['cleanup_end'])],
            end=times['parent_end'],cap=150,slots=1,fault=seal_sha)
        seal_end = min(time.monotonic()+30,owner.work_end)
        command(owner,family,out,'seal',worker_args('seal',out,scratch,seal_end-5),end=seal_end,cap=25,slots=1)
        save(out/'receipt.json',{'status':'PASS','identity':context,'reference':identity(REFERENCE),
             'started':began,'setup_end':setup_end,'export_end':export_end,'capture_started':capture_start,
             'owner_work_end':owner.work_end,'owner_hard_end':owner.hard_end,'elapsed':time.monotonic()-began,
             'retirement_confirmed':True,'seal_end':seal_end,'positive_packages':1,'native_frames':1,'raw_bytes':33177600})
        evidence_bounds(out)
        save(out/payload.FILE,{'role':ROLE,'identity':context,'files':payload.inventory(out)})
        remaining(seal_end,'bounded successful attempt seal')
    except BaseException as error:
        publish_first(out,{'stage':'producer','type':type(error).__name__,'cause':str(error),'observed':time.monotonic()})
        raise


def main():
    args = sys.argv[1:]
    if not args:
        raise SystemExit('Explicit producer worker or Linux receiving mode required')
    mode = args[0]
    if mode in ('bootstrap','helper','export','seal'):
        out,scratch = map(Path,args[1:3]); end=float(args[3]); extra=args[4:]
        remaining(end,mode)
        if mode == 'bootstrap':
            bootstrap_tools(out,end)
        elif mode == 'helper':
            import nw03_compiler as compiler
            helper = Path(extra[0])
            with compiler._verified_nw02_executable(helper,helper.parent,expected_hash=load(out/'helper.json')['sha256']):
                remaining(end,'authenticated and golden-verified Windows NW02')
        elif mode == 'export':
            export_worker(out,scratch,*map(Path,extra),end)
        else:
            save(out/'pixels-and-runtime.json',capture_intake(out,load(out/'structure.json')['frame_order']))
            need(source_binding() == load(out/'source-binding.json'),'unchanged producer source identities')
        remaining(end,mode+' result')
    else:
        receive_cli(args)




def expected_attempt(path):
    expected = load(path)
    need(set(expected) == {'repository','pr_number','head_sha','tree','base_sha','source_ref','selector',
         'run_id','run_attempt','job_id','artifact_id'} and expected['repository'] == 'Bateriusz/nodewerk' and
         str(expected['pr_number']) == '275' and expected['selector'] == SELECTOR and expected['base_sha'] == BASE and
         re.fullmatch(r'refs/heads/[a-zA-Z0-9/_\-]+',expected['source_ref']) and
         all(re.fullmatch(r'[1-9][0-9]{0,19}',str(expected[k])) for k in ('run_id','run_attempt','job_id','artifact_id')) and
         all(re.fullmatch(r'[0-9a-f]{40}',expected[k]) for k in ('tree','head_sha')), 'exact reviewed artifact scope')
    need((expected['head_sha'],expected['tree']) == (git('rev-parse','HEAD'),git('rev-parse','HEAD^{tree}')),
         'receiver checkout must be the exact proof')
    return expected


def zip_members(original, into=None, *, end):
    import stat
    import zipfile

    need(not original.is_symlink() and 0 < original.stat().st_size <= 96*MIB,'original ZIP byte cap')
    from pathlib import PurePosixPath
    seen,rows,total = set(),{},0
    with zipfile.ZipFile(original) as archive:
        entries = archive.infolist()
        need(0 < len(entries) <= 512,'bounded archive entry count')
        for item in entries:
            remaining(end,'ZIP name and member admission')
            name = item.filename.rstrip('/')
            path = PurePosixPath(name)
            need(re.fullmatch(r'[A-Za-z0-9_.\-/]+',name) and not path.is_absolute() and path.as_posix() == name and
                 all(p not in ('.','..','') for p in path.parts) and name.casefold() not in seen and
                 not item.flag_bits&1, 'unsafe, aliased or encrypted ZIP member')
            seen.add(name.casefold())
            mode = stat.S_IFMT(item.external_attr>>16)
            if item.is_dir():
                need(mode in (0,stat.S_IFDIR),'nonordinary directory entry')
                continue
            total += item.file_size
            need(mode in (0,stat.S_IFREG) and len(rows) < 256 and 0 <= item.file_size <= 32*MIB and total <= 96*MIB,
                 'ZIP member size/count or aggregate stop')
            destination = into.joinpath(*path.parts) if into is not None else None
            if destination is not None:
                destination.parent.mkdir(parents=True,exist_ok=True)
            from contextlib import nullcontext
            digest,size = sha256(),0
            with archive.open(item) as stream, (destination.open('xb') if destination else nullcontext()) as target:
                while chunk := stream.read(MIB):
                    remaining(end,'actual ZIP CRC and hash')
                    size += len(chunk)
                    need(size <= item.file_size,'excess decompressed data')
                    digest.update(chunk)
                    if target is not None:
                        target.write(chunk)
            need(size == item.file_size,'complete ZIP member')
            if destination is not None:
                destination.chmod(0o444)
            rows[name] = {'bytes':size,'sha256':digest.hexdigest(),'crc32':item.CRC}
    need(rows,'at least one actual ordinary artifact member')
    return rows


def run_api(route, target, cap, size, end):
    import resource
    remaining(end,'API before launch')
    old = resource.getrlimit(resource.RLIMIT_FSIZE)
    need(old[1] == resource.RLIM_INFINITY or old[1] >= size,'existing file-size owner ceiling rejects API size')
    resource.setrlimit(resource.RLIMIT_FSIZE,(size,old[1]))
    try:
        with target.open('xb') as stream, target.with_suffix(target.suffix+'.stderr').open('xb') as error:
            result = subprocess.run(['gh','api',route],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=stream,stderr=error,
                                    timeout=min(cap,remaining(end,'API '+target.name)))
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE,old)
    need(result.returncode == 0 and target.stat().st_size <= size and
         target.with_suffix(target.suffix+'.stderr').stat().st_size == 0,'failed or oversized API transfer: '+target.name)


def download_worker(out, path, end):
    expected = expected_attempt(path)
    base = 'repos/Bateriusz/nodewerk/actions/'
    attempt = f"runs/{expected['run_id']}/attempts/{expected['run_attempt']}"
    artifact_route = f"artifacts/{expected['artifact_id']}"
    for name,route in (('run',attempt),('jobs',attempt+'/jobs?per_page=100'),('artifact',artifact_route)):
        run_api(base+route,out/(name+'.json'),15,MIB,end)
    run = load(out/'run.json',MIB)
    job, = (item for item in load(out/'jobs.json',MIB)['jobs'] if str(item['id']) == str(expected['job_id']))
    artifact = load(out/'artifact.json',MIB)
    need(str(run['id']) == str(expected['run_id']) and str(run['run_attempt']) == str(expected['run_attempt']) and
         run['head_sha'] == expected['head_sha'] and run['event'] == 'workflow_dispatch' and
         run['path'] == '.github/workflows/pr-focused-tests.yml' and run['status'] == 'completed' and
         run['head_branch'] == expected['source_ref'].removeprefix('refs/heads/'),'actual exact settled focused attempt')
    need(job['name'] == 'focused-tests' and job['status'] == 'completed' and
         any('windows' in name.lower() for name in job['labels']),'actual settled Windows job')
    name = f"focused-tests-275-{expected['head_sha']}-{expected['run_attempt']}"
    need(str(artifact['id']) == str(expected['artifact_id']) and artifact['name'] == name and not artifact['expired'] and
         str(artifact['workflow_run']['id']) == str(expected['run_id']) and
         artifact['workflow_run']['head_sha'] == expected['head_sha'] and
         re.fullmatch(r'sha256:[0-9a-f]{64}',artifact['digest']) and
         type(artifact['size_in_bytes']) is int and 0 < artifact['size_in_bytes'] <= 96*MIB and
         run['run_started_at'] <= artifact['created_at'] <= run['updated_at'],'actual artifact identity and admissible bytes')
    run_api(base+f"jobs/{expected['job_id']}/logs",out/'raw-job.log',15,8*MIB,end)
    run_api(base+artifact_route+'/zip',out/'original.zip',60,96*MIB,end-10)
    archive = identity(out/'original.zip',96*MIB)
    need(archive == {'bytes':artifact['size_in_bytes'],'sha256':artifact['digest'][7:]},'original ZIP length and service digest')
    members = zip_members(out/'original.zip',end=end)
    save(out/'custody.json',{'original':archive,'expected':expected,'members':members,
        'api':{name:identity(out/(name+'.json')) for name in ('run','jobs','artifact')},
        'job_log':identity(out/'raw-job.log',8*MIB),'run_conclusion':run['conclusion'],'job_conclusion':job['conclusion']})
    for p in out.iterdir():
        p.chmod(0o444)
    remaining(end,'original transferred/hash/CRC/custody sealed')
    need(run['conclusion'] == job['conclusion'] == 'success','failed original preserved in its own attempt')


def receive_setup(original, scratch, manifest, end):
    import payload

    expected = expected_attempt(manifest)
    record = load(original/'custody.json')
    need(record['expected'] == expected and record['original'] == identity(original/'original.zip',96*MIB) and
         record['run_conclusion'] == record['job_conclusion'] == 'success' and
         all(identity(original/(name+'.json')) == value for name,value in record['api'].items()) and
         identity(original/'raw-job.log',8*MIB) == record['job_log'],'same sole original custody')
    extract = scratch/'original'
    extract.mkdir()
    need(zip_members(original/'original.zip',extract,end=end) == record['members'],'complete original extracted member identities')
    out = extract/'evidence'/ROLE
    captured = load(out/'source-binding.json')
    current = source_binding()
    for key in ('head','tree','engine','base','authority'):
        need(current[key] == captured[key], 'exact Windows/Linux source authority')
    need(set(current['sources']) == set(captured['sources']), 'exact source roster')
    for name,row in current['sources'].items():
        win = captured['sources'][name]
        need((row['git_blob'],row['sha256']) == (win['git_blob'],win['sha256']) and
             win['working_sha256'] in (row['sha256'],sha(read(ROOT/name).replace(b'\n',b'\r\n'))),
             'actual Windows source bytes: '+name)
    need(set(captured['proof']) == set(PATHS), 'exact disposable proof roster')
    for path,value in captured['proof'].items():
        raw = read(ROOT/path)
        need(value in (current['proof'][path],{'bytes':len(raw.replace(b'\n',b'\r\n')),
             'sha256':sha(raw.replace(b'\n',b'\r\n'))}),'exact proof source bytes')
    bundle = load(out/payload.FILE)
    receipt = load(out/'receipt.json')
    focused = load(extract/'focused-receipt.json')
    context = bundle['identity']
    need(bundle['role'] == ROLE and bundle['files'] == payload.inventory(out) and
         context == receipt['identity'] == {**focused['identity'],'selector':SELECTOR} and
         focused['requested'] == focused['collected'] == [SELECTOR] and
         focused['results'] == {SELECTOR:{'setup':'passed','call':'passed','teardown':'passed'}} and
         focused['exit_code'] == 0 and receipt['status'] == 'PASS' and receipt['retirement_confirmed'],
         'one actual selected successful focused payload')
    need(context['head_sha'] == expected['head_sha'] and context['base_sha'] == expected['base_sha'] and
         context['tree'] == expected['tree'] and context['source_ref'] == expected['source_ref'] and
         str(context['run_id']) == str(expected['run_id']) and str(context['run_attempt']) == str(expected['run_attempt']),
         'producer actual dispatch identity')
    save(scratch/'auth.json',{'custody':identity(original/'custody.json'),'original':record['original'],'identity':expected})
    remaining(end,'sealed local-only source and attempt authentication')


VALIDATOR_RECEIPT_SHA = '6e3c0e041b518729860ea2ac648b1345c3037ab371f1c3a3e102c824e1a119be'


def linux_source_tools(helper, reader):
    pins = reference()['linux_build']
    measured = {}
    for key,executable in (('graph',helper),('reader',reader)):
        tool = pins[key]
        measured[key] = identity(executable)
        need(measured[key] == tool['identity'], 'existing exact source-applicable Linux '+key)
        for name,value in tool['source'].items():
            raw = read(ROOT/name)
            need({'git_blob':git_blob(raw),'sha256':sha(raw)} == value, 'measured Linux build input: '+name)
    return measured


def receive_structure(scratch, helper, reader, end):
    import nw03_compiler as compiler
    from raster_shader_verify import layout,role_contract

    tools = linux_source_tools(helper,reader)
    out = scratch/'original/evidence'/ROLE
    original = (out/'film.nwp')
    data = read(original)
    with compiler._verified_nw02_executable(helper,helper.parent,expected_hash=tools['graph']['sha256']):
        model,roles,bank,origins,cue = whole_model(data)
    rows = role_rows(model,roles,origins)
    sources = list(roles)
    originals = [s.blob for s in model.shaders]
    producer = load(out/'structure.json')
    need(producer['original'] == identity(original) and producer['flags'] == model.flags and
         producer['compiler_fingerprint'] == model.capability.compiler_fingerprint and
         producer['roles'] == rows and producer['complete_model'] is True and producer['cue'] == cue,
         'independent source roles and complete model corroborate actual Windows records')
    donor_rows = []
    for name,slot,role in donors(roles,bank,origins,cue):
        blob = read(out/(name+'.dxil'))
        need(blob != originals[slot-1],'different untouched parent and donor bytes')
        sources.append(role); originals.append(blob)
        donor_rows.append({'name':name,'parent_slot':slot,'hlsl_sha256':role.hlsl_sha256,'windows_dxil_sha256':sha(blob)})
        records = model.shaders[slot-1]
        rows.append({**role_record(len(rows)+1,replace(records,blob=blob),role,origins[slot]),
                     'donor':name,'parent_slot':slot})
    need(producer['donors'] == donor_rows and len(rows) == len(sources) == len(originals) == 453,'actual compiled donor records')
    keys = {}
    private = scratch/'hlsl'
    private.mkdir()
    for row,role,actual in zip(rows,sources,originals,strict=True):
        remaining(end,'typed shader custody')
        role_contract(role.entry_point,role.target,role.thread_group,role.family)
        layout(actual,role.target)
        key = semantic_key(role)
        number = keys.setdefault(key,len(keys))
        row['key'] = number
        path = private/f'{number}.hlsl'
        if not path.exists():
            path.write_bytes(role.hlsl.encode())
        need(identity(path)['sha256'] == row['hlsl_sha256'],'expected independently derived HLSL identity')
    need(len(keys) == 239,'shared compiler key count')
    journal = load(out/'compile-journal.json')['rows']
    actual_triples = {(r['hlsl_sha256'],r['entry'],r['target'],r['windows_dxil_sha256']) for r in rows}
    recorded_triples = {(r['hlsl_sha256'],r['entry'],r['target'],r['dxil']['sha256']) for r in journal}
    need(actual_triples == recorded_triples and len(journal) == len(actual_triples) == 239 and
         all(row['exit'] == 0 and row['optimization'] == 'O2' for row in journal),'actual producer offline tool journal')
    actual_roundtrip = scratch/'reader-roundtrip.nwp'
    with (scratch/'reader.log').open('xb') as log:
        subprocess.run([reader,original,actual_roundtrip,'roundtrip'],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
                       check=True,timeout=min(15,remaining(end,'exact C++ reader roundtrip')))
    need(read(actual_roundtrip) == data,'real unmodified C++ and Python canonical bytes')
    frame = [op.opcode for op in model.frame]
    need(frame == producer['frame_order'],'full source-owned frame plan')
    save(scratch/'structure.json',{'status':'PASS','rows':rows,'package':identity(original),
         'complete_models':1,'both_roundtrips':True,'frame_order':frame,'cue':cue,'keys':len(keys),
         'helper':tools['graph'],'reader':tools['reader'],'linux_build':reference()['linux_build']['receipt_sha256']})
    remaining(end,'independent structure seal')


def replay_tools(toolroot, archive, validator, receipt_path):
    from solid_surface_shader_verify import ARCHIVE_SHA256,ARCHIVE_SIZE,MEMBERS

    need(identity(archive,16*MIB) == {'bytes':ARCHIVE_SIZE,'sha256':ARCHIVE_SHA256},'shared pinned official DXC ZIP')
    need(identity(receipt_path)['sha256'] == VALIDATOR_RECEIPT_SHA,'sealed validator build receipt')
    receipt = load(receipt_path)
    need(receipt['status'] == 'PASS' and identity(validator) == receipt['binary'] and
         identity(ROOT/'tools/ci/solid_surface_dxil_validator.cc') == receipt['inputs']['source'], 'source-applicable existing DXIL validator')
    for name,(size,digest) in MEMBERS.items():
        want = {'bytes':size,'sha256':digest}
        need(identity(toolroot/name) == want == receipt['inputs']['dxc_payloads'][name], 'authentic official DXC file '+name)
    tool = Path(receipt['command']['argv'][0])
    need(identity(tool) == receipt['inputs']['compiler'],'validator compiler from audited prior build')
    return {'archive':identity(archive,16*MIB),'validator':identity(validator),'validator_receipt':identity(receipt_path),
            'payloads':receipt['inputs']['dxc_payloads']}


def replay_actual(scratch, toolroot, archive, validator, receipt, end):
    from raster_shader_verify import RasterShaderReplay
    from solid_surface_shader_verify import SolidSurfaceReplay,VERSION,shared_replay_archive
    import nwp_package as wire

    tools = replay_tools(toolroot,archive,validator,receipt)
    out = scratch/'original/evidence'/ROLE
    structure = load(scratch/'structure.json')
    model = wire.decode_package(read(out/'film.nwp'),allow_dev=False)
    work = scratch/'comparison-work'; work.mkdir()
    shared = scratch/'comparison'; shared.mkdir()
    pairs = {'linux':0,'windows':0}
    class ReceivedReplay(SolidSurfaceReplay):
        def _setup(self):
            if not self.tool_ready:
                self.started = time.monotonic()
                self.root,self.work = toolroot,work
                self.dxc,self.validator = toolroot/'bin/dxc',validator
                need(self._run([self.dxc,'--version']) == VERSION,'actual pinned Linux DXC version')
                self.tool_ready = True
        def _run(self,argv):
            expiration = self.expires
            self.expires = min(expiration,time.monotonic()+15)
            try:
                return super()._run(argv)
            finally:
                self.expires = expiration
    results = []
    with shared_replay_archive(archive,owned_group=True), ReceivedReplay(expires=end) as tooling:
        replay = RasterShaderReplay(tooling)
        original_signature = replay.signature
        def measured(raw,path,platform,checked,role):
            signature = original_signature(raw,path,platform,checked,role)
            pairs[platform] += 1
            if platform == 'linux':
                target = shared/path.name
                with target.open('xb') as stream:
                    stream.write(raw)
                target.chmod(0o444)
            return signature
        replay.signature = measured
        for row in structure['rows']:
            remaining(end,'one actual shader slot')
            hlsl = read(scratch/'hlsl'/f"{row['key']}.hlsl").decode()
            actual = (read(out/(row['donor']+'.dxil')) if 'donor' in row else model.shaders[row['slot']-1].blob)
            need(sha(hlsl.encode()) == row['hlsl_sha256'] and sha(actual) == row['windows_dxil_sha256'],'original raw role')
            compared = replay.verify(hlsl=hlsl,slot=row['key'],actual_dxil=actual,entry_point=row['entry'],
                target=row['target'],thread_group=row['group'],family=row['family'])
            if 'donor' in row:
                parent = results[row['parent_slot']-1]
                need(compared['canonical_ir_sha256'] != parent['canonical_ir_sha256'],
                     'untouched source program must reject the real same-entry changed donor')
            results.append({**row,**compared})
            if len(results)%25 == 0:
                print(f'CANDY DXIL {len(results)}/453 actual roles; {tooling.compile_count}/239 keys',flush=True)
        metrics = tooling.metrics()
    need(pairs == {'linux':239,'windows':453} and metrics['distinct_compiles'] == 239 and
         metrics['matched_slots'] == 453 and len(list(shared.glob('*.dxil'))) == 239,'actual exclusive replay counts')
    save(shared/'receipt.json',{'status':'PASS','rows':results,'tools':tools,'pairs':pairs,'metrics':metrics,
        'original':load(scratch/'auth.json')['original'],'proof':load(scratch/'auth.json')['identity']})
    remaining(end,'one complete comparison seal')


def rebind_comparison(scratch, shared, toolroot, archive, validator, receipt, end):
    """Independent source/role and artifact rebind, with no duplicate DXC calls."""
    from raster_shader_verify import layout

    checked = load(shared/'receipt.json')
    auth = load(scratch/'auth.json')
    need(checked['status'] == 'PASS' and checked['original'] == auth['original'] and checked['proof'] == auth['identity'] and
         checked['tools'] == replay_tools(toolroot,archive,validator,receipt) and checked['pairs'] == {'linux':239,'windows':453} and
         checked['metrics']['distinct_compiles'] == 239 and checked['metrics']['matched_slots'] == 453,
         'exact shared comparison and toolchain identity')
    expected = load(scratch/'structure.json')['rows']
    bindings = {}
    for row,received in zip(expected,checked['rows'],strict=True):
        remaining(end,'independent source, original slot and compiled-program binding')
        need(all(received[k] == v for k,v in row.items()) and re.fullmatch(r'[0-9a-f]{64}',received['canonical_ir_sha256']),
             'typed shared comparison row identity')
        key = received['key']
        if key not in bindings:
            raw = read(shared/f'raster-{key}.dxil')
            layout(raw,received['target'])
            bindings[key] = sha(raw)
        need(received['linux_dxil_sha256'] == bindings[key], 'expected Linux compiled byte custody')
        if 'donor' in row:
            preserve = checked['rows'][row['parent_slot']-1]
            need((row['entry'],row['target'],row['group'],row['family']) ==
                 (preserve['entry'],preserve['target'],preserve['group'],preserve['family']) and
                 all(received[k] != preserve[k] for k in ('hlsl_sha256','windows_dxil_sha256','canonical_ir_sha256')),
                 'two actual paired donor relationships')
    need(len(bindings) == 239 and len(expected) == 453, 'all comparison source/slot bindings')
    save(scratch/'comparison-rebind.json',{'status':'PASS','slots':len(expected),'keys':len(bindings),
        'compiled_receipt':identity(shared/'receipt.json'),'new_compiler_calls':0})
    remaining(end,'independent comparison binding seal')


def timing_intake(out):
    receipt = load(out/'receipt.json')
    load_command = lambda label:load(out/'commands'/(label+'.json'))
    setup_trace = ('bootstrap','root-configure','root-headers-helper','helper-golden','probe-configure',
                   'probe-reader-build','graphics-tools')
    inventory = (*setup_trace,'source-export','reader','capture','seal')
    records = {key:load_command(key) for key in inventory}
    need(set(p.stem for p in (out/'commands').glob('*.json')) == set(inventory) and
         all(r['status'] == 'succeeded' and r['exit'] == 0 and r['tree_empty'] is True and r['output_retired'] is True and
             not r['cleanup_faults'] and r['first_fault'] is None and 0 <= r['live_log_bytes'] <= min(16*1024,r['log_bytes']) and
             r['log_bytes'] <= MIB and 0 <= r['live_log_lines'] <= 128 for r in records.values()),
         'all actual Windows ownership/retirement and bounded command diagnostics records')
    need(all((out/'logs'/f'{label}.log').stat().st_size == r['log_bytes'] for label,r in records.items()),
         'bounded logs match recorded byte counts')
    need(0 < receipt['elapsed'] <= 900 and 0 < receipt['owner_work_end']-receipt['started'] <= 900 and
         receipt['owner_hard_end'] == receipt['owner_work_end']+30 and
         receipt['setup_end'] <= receipt['started']+420 and
         all(records[k]['finished'] < receipt['setup_end'] for k in setup_trace), 'bounded Windows setup and owner')
    need(records['source-export']['finished'] < receipt['export_end'] and
         records['source-export']['finished']-records['source-export']['started'] < 300 and
         records['reader']['finished'] < receipt['export_end'],'one bounded export and stock reader')
    actual = load(out/'capture/deadlines.json')
    need(actual == capture_times(actual['start'],receipt['capture_started'],receipt['owner_work_end'],receipt['owner_hard_end']) and
         records['capture']['started'] >= actual['start'] and records['capture']['work_end'] == actual['parent_end'] and
         records['capture']['retirement_end'] == actual['forced_end'] and records['capture']['finished'] < actual['parent_end'] and
         records['capture']['finished'] <= records['seal']['started'] < receipt['seal_end'] and
         records['seal']['finished'] < receipt['seal_end'] <= min(receipt['owner_work_end'],records['capture']['finished']+30.1),
         'actual disjoint capture/child/parent/retirement windows and final seal')
    return {'status':'PASS','commands':list(records),'capture_deadlines':actual,'elapsed':receipt['elapsed']}


def raw_worker(scratch, end):
    from nw08_authoring_runtime_overlay import generate

    out = scratch/'original/evidence'/ROLE
    actual = capture_intake(out,load(scratch/'structure.json')['frame_order'])
    need(actual == load(out/'pixels-and-runtime.json'),'independent raw law and receipt reproduction')
    build = load(out/'build/receipt.json')
    need(build['offline_shader_compiles'] == 11 and build['helper'] == load(out/'helper.json') and
         build['source_binding'] == identity(out/'source-binding.json') and
         build['source_capture'] == load(out/'source-binding.json')['proof'][CAPTURE.relative_to(ROOT).as_posix()] and
         build['toolchain'] == identity(out/'toolchain.json'),'actual one-build/bootstrap source and tool inventory')
    need(all(identity(out/'build'/name) == measure for name,measure in build['files'].items()),'retained exact build inputs')
    local_overlay = scratch/'source-overlay'
    generate(ROOT,local_overlay)
    for name in ('package_player.h','package_player.cpp'):
        need(identity(local_overlay/name) == build['files'][name], 'regenerated actual Studio build input: '+name)
    need(read(out/'build/candy_rotate_resources.h') == header_text(reference()).encode(),
         'independently regenerated native resource header')
    for name,row in build['binaries'].items():
        need(identity(out/'build'/name) == row['identity'],'actual built Windows executable bytes')
    save(scratch/'raw.json',{'status':'PASS','observation':actual,'timing':timing_intake(out)})
    remaining(end,'independent native raw receipt')


def receive_cli(args):
    from ci.linux_owned import Command,LinuxOwner
    from ci import portable_cpu,runner_budget

    need(sys.platform == 'linux','private owned original/receiving worker is Linux only')
    mode = args[0]
    if mode.startswith('linux-'):
        scratch,original,manifest = (Path(x).resolve() for x in args[1:4])
        end = float(args[4]); extra = [Path(x).resolve() for x in args[5:]]
        try:
            if mode == 'linux-download':
                download_worker(scratch,manifest,end)
            elif mode == 'linux-auth':
                receive_setup(original,scratch,manifest,end)
            elif mode == 'linux-structure':
                receive_structure(scratch,*extra,end)
            elif mode == 'linux-compile':
                replay_actual(scratch,*extra,end)
            elif mode == 'linux-rebind':
                rebind_comparison(scratch,*extra,end)
            elif mode == 'linux-raw':
                raw_worker(scratch,end)
            else:
                raise ValueError('Unknown private owned receiving worker')
        except BaseException as error:
            publish_first(scratch,{'stage':mode,'type':type(error).__name__,'cause':str(error),'observed':time.monotonic()})
            raise
        return
    from argparse import ArgumentParser

    parser = ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('download','receive'))
    parser.add_argument('--manifest',type=Path,required=True)
    parser.add_argument('--scratch',type=Path,required=True)
    for flag in ('original','helper','reader','toolroot','archive','validator','validator-receipt','shared-comparison'):
        parser.add_argument('--'+flag,type=Path)
    parser.add_argument('--private-one-slot',action='store_true')
    opts = parser.parse_args(args)
    scratch = opts.scratch.resolve()
    scratch.mkdir(parents=True,exist_ok=False)
    manifest = opts.manifest.resolve()
    if mode == 'download':
        owner = LinuxOwner(90,10)
        command_args = [sys.executable,'-B',str(Path(__file__).resolve()),'linux-download',str(scratch),str(scratch),
                        str(manifest),str(owner.work_end-5)]
        try:
            owner.run([Command('sole original transfer',command_args,ROOT,runner_budget.child_environment(1),90,
                               deadline=owner.work_end)],workers=1)
        except BaseException as error:
            publish_first(scratch,{'stage':'transfer-owner','type':type(error).__name__,'cause':str(error)})
            for member in scratch.iterdir():
                if member.is_file(): member.chmod(0o444)
            raise
        return
    need(all((opts.original,opts.helper,opts.reader,opts.toolroot,opts.archive,opts.validator,opts.validator_receipt)),
         'exact same original and already authenticated private tools required')
    started = time.monotonic()
    owner = LinuxOwner(180,20)
    try:
        try:
            details = runner_budget.allocation()
        except portable_cpu.UnsupportedCPU as failure:
            need(opts.private_one_slot and os.environ.get('GITHUB_ACTIONS') != 'true','observable runner CPU allocation required')
            details = {'typed_private_conservative_slot':1,'unobservable':str(failure)}
        save(scratch/'allocation.json',{'selected_slots':1,'capacity':details})
        tool_args = (opts.toolroot,opts.archive,opts.validator,opts.validator_receipt)
        private = (('linux-auth',20,5,()),('linux-structure',40,5,(opts.helper,opts.reader)),
                   ('linux-rebind',100,10,(opts.shared_comparison,*tool_args)) if opts.shared_comparison else
                   ('linux-compile',100,10,tool_args),('linux-raw',10,5,()))
        for phase,cap,reserve,extra in private:
            cutoff = min(time.monotonic()+cap,owner.work_end-10)
            remaining(cutoff-reserve,phase+' owned verifier admission')
            argv = [sys.executable,'-B',str(Path(__file__).resolve()),phase,str(scratch),str(opts.original.resolve()),
                    str(manifest),str(cutoff-reserve),*map(str,extra)]
            owner.run([Command(phase,argv,ROOT,runner_budget.child_environment(1),cap,deadline=cutoff)],workers=1)
        comparison = scratch/('comparison-rebind.json' if opts.shared_comparison else 'comparison/receipt.json')
        files = [scratch/name for name in ('auth.json','structure.json','raw.json')]+[comparison]
        need(identity(opts.original/'original.zip',96*MIB) == load(scratch/'auth.json')['original'], 'original ZIP remains immutable')
        save(scratch/'NATIVE-reception.json',{'status':'PASS','elapsed':time.monotonic()-started,'all_owned_groups_retired':True,
            'identity':load(scratch/'auth.json')['identity'],'native_frames':1,'raw_readbacks':1,
            'shared_compiler_invocation':not bool(opts.shared_comparison),'receipts':{str(p.relative_to(scratch)):identity(p) for p in files}})
        remaining(owner.work_end,'independent bounded receiving seal')
    except BaseException as error:
        publish_first(scratch,{'stage':'receiving-owner','type':type(error).__name__,'cause':str(error)})
        raise


if __name__ == '__main__':
    main()
