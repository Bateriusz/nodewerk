"""Disposable full-source edits, ordinary profiles and linked clock custody.

Uses the first arm's bounded owner, not another workflow/scheduler. The reader
is the ordinary Studio overlay plus read-only allocation receipts. Full FHD
frames are preserved losslessly; QHD/UHD profile sessions observe actual INIT
and allocations without claiming a raster observation at those resolutions.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager, redirect_stdout, redirect_stderr
from dataclasses import replace
from functools import partial
import gzip
from hashlib import sha256
import json
import math
import os
from pathlib import Path, PureWindowsPath
import shutil
import struct
import sys
from tempfile import mkdtemp
from threading import Lock
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'tools/ci'), str(Path(__file__).parent)]
import bunt_raster_native as native
import focused_native_setup as focused
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_surface_layout as layout
import nw20_whole_film as whole
import nwp_package as nwp
import nwp_retained
import ordered_surfaces_compile_memo as memo
import ordered_surfaces_links_geometry as geometry
import ordered_surfaces_links_overlay as overlay
import ordered_surfaces_links_source as source
import ordered_surfaces_source_native as first
import ordered_surfaces_native as neutral
import ordered_surfaces_validation_memo as validation
import payload
import runner_budget
from linux_owned import Command, LinuxOwner
from raster_shader_verify import RasterShaderReplay
from screen_layer_subtract_native import owned_environment, verify_reader_inputs
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive

SELECTOR = 'tests/pr_focused/test_ordered_surfaces_source_native.py::test_ordered_surfaces_source_links_windows'
ROLE = 'focused-full-ordered-surfaces-links.v1'
EVIDENCE = 'ordered-surfaces-source-links'
SOURCE_SECONDS, NATIVE_SECONDS, EVIDENCE_SECONDS, RECEIVE_SECONDS = 360, 300, 30, 900
EXTENT = source.EXTENTS['1080p']
ACCEPTED_DIRECT_SHA = 'aed1cc8a318f18641eb43f9ef689bbf76001dbed098f56a0c66f4738b292d2f7'
FRAME_COUNT = 35
# 35 FHD RGBA32F frames plus 17 complete bounded INIT inventories, packages,
# and query/transcript metadata fit even without useful lossless compression.
STOPPED_BYTES = 1536*1024**2
_SCENES, _VERTICES = {}, {}


def need(condition, reason):
    if not condition:
        raise ValueError('ordered source links: '+reason)


@contextmanager
def shared_owner():
    # One reviewed disposable owner with explicit static arm data. All child
    # processes re-enter this module; the first arm retains its own defaults.
    with patch.multiple(first, SELECTOR=SELECTOR, ROLE=ROLE, EVIDENCE=EVIDENCE,
                        SOURCE_SECONDS=SOURCE_SECONDS, NATIVE_SECONDS=NATIVE_SECONDS,
                        EVIDENCE_SECONDS=EVIDENCE_SECONDS, STOPPED_BYTES=STOPPED_BYTES, STOPPED_MEMBERS=4096,
                        __file__=__file__, overlay=overlay):
        yield


def cases():
    rows = [('direct-1080p','base/counterorbit.nwgraph','1080p',False,source.DIRECT_TICKS),
            ('master-1080p','master/theta.nwgraph','1080p',True,source.LINKED_TICKS),
            ('subtract-disabled','base/subtract-disabled.nwgraph','1080p',False,source.SUBTRACT_TICKS),
            ('background-disabled','base/background-disabled.nwgraph','1080p',False,(source.EDIT_TICK,))]
    rows += [('edit-'+name,'edits/'+name+'.nwgraph','1080p',False,(source.EDIT_TICK,))
             for name, *_ in source.controls.edit_cases()]
    rows += [('reentry','reentry/sequence.nwgraph','1080p',True,source.REENTRY),
             ('direct-1440p','base/direct-1440p.nwgraph','1440p',False,()),
             ('master-1440p','master/theta.nwgraph','1440p',True,()),
             ('master-2160p','master/theta.nwgraph','2160p',True,()),
             ('wrong-endpoint','base/counterorbit.nwgraph','1080p',False,())]
    need(len(rows) == 17 and sum(len(r[-1]) for r in rows) == FRAME_COUNT, 'changed closed case inventory')
    return {name:dict(name=name, graph=graph, profile=profile, linked=linked, ticks=ticks,
                      extent=source.EXTENTS[profile]) for name, graph, profile, linked, ticks in rows}


def post_seed_cases():
    # These linked exports previously reached the tail with almost no work
    # allowance. Only compile priority changes; native cases retain their order.
    priority = ('master-1440p', 'master-2160p', 'reentry')
    return (*priority, *(name for name in cases()
        if name not in (*priority, 'master-1080p', 'wrong-endpoint')))


@contextmanager
def operation(name):
    """Live, non-gating timing inside the existing command/deadline owner."""
    began = time.monotonic()
    print('START source-links operation '+name, flush=True)
    try:
        yield
    except BaseException:
        print(f'FAIL source-links operation {name} elapsed={time.monotonic()-began:.3f}s', flush=True)
        raise
    else:
        print(f'END source-links operation {name} elapsed={time.monotonic()-began:.3f}s', flush=True)


@contextmanager
def authenticated_runtime(scratch, context, cutoff):
    """Transfer the retired helper through the compiler's existing stock path."""
    prepared = focused.read(scratch/'runtime.json')
    need(prepared['identity'] == context, 'foreign immutable runtime preparation')
    tools = neutral.prepared_tools(prepared)
    original_tools = json.loads(json.dumps(tools))
    work = focused.guard.Deadline(cutoff, 'authenticated runtime prerequisite')
    with operation('verify runtime prerequisite'):
        focused.guard.verify_tools(tools, work)
    helper = tools['nw02']
    environment = {'NW_CI_SHARED_DIGEST_HELPER': helper['path'],
        'NW_CI_SHARED_DIGEST_SHA256': helper['sha256'],
        'NW_CI_SHARED_DIGEST_SOURCE': context['source_sha']}
    first_error = None
    with patch.dict(os.environ, environment):
        try:
            yield tools
        except BaseException as error:
            first_error = error
            raise
        finally:
            try:
                # This is exit custody within the existing cleanup allowance,
                # never a reset or extension of useful source work.
                cleanup = focused.guard.Deadline(min(cutoff+EVIDENCE_SECONDS,
                    time.monotonic()+EVIDENCE_SECONDS), 'runtime prerequisite exit custody')
                with operation('recheck runtime prerequisite'):
                    need(tools == original_tools and focused.read(scratch/'runtime.json') == prepared,
                         'runtime prerequisite receipt changed')
                    focused.guard.verify_tools(original_tools, cleanup)
            except BaseException as error:
                if first_error is None:
                    raise
                first_error.add_note('runtime prerequisite exit custody: '+str(error))


def atomic_compile_owners(scratch, context, commands):
    """Commit one bounded observed snapshot; callers serialize concurrent writes."""
    need(len(commands) <= len(cases()), 'compiler progress inventory exceeds case bound')
    temporary = scratch/'.compile-owners-next.json'
    native.save(temporary, dict(identity=context, commands=commands))
    os.replace(temporary, scratch/'evidence/compile-owners.json')


def source_model(directory, case, *, bind=True):
    path = directory/'source'/case['graph']
    document = compiler.load_graph(path)
    raw = (directory/'packages'/case['name']/'scene.nwp').read_bytes()
    model = nwp.decode_package(raw, allow_dev=False)
    need(nwp.encode_package(model) == raw, 'public Python reader did not byte-roundtrip')
    if not bind:
        banks = [b for b in nwp_retained.parse_ownership(model).banks if b.version == 7]
        if case['name'] == 'reentry':
            starts = [i for i,op in enumerate(model.frame) if op.opcode == 'frame.select_cue']
            need(len(starts) == 3,'A/B/A cue count changed')
            bank_sources = {}
            for ordinal,(start,end) in enumerate(zip(starts,(*starts[1:],len(model.frame)),strict=True)):
                body = tuple(model.frame[start+1:end-8])
                bank, = [b for b in banks if b.body == body]
                name = 'b.nwgraph' if ordinal == 1 else 'a.nwgraph'
                child = compiler.load_graph(directory/'source/reentry'/name)
                prior = bank_sources.setdefault(bank.table,child)
                need(prior.source_text == child.source_text,'re-entry bank differs')
        else:
            bank, = banks
            child = compiler.load_graph(directory/'source/base/counterorbit.nwgraph') if case['linked'] else document
            bank_sources = {bank.table:child}
        generated,origins,plan = None,None,None
    elif case['linked']:
        plan, generated, origins = source.linked_program(path, model, case['extent'])
        children = whole.raster_inputs(plan)
        bank_sources = {}
        for bank in nwp_retained.parse_ownership(model).banks:
            if bank.version != 7: continue
            occurrences = origins[min(bank.shaders)]
            documents = [children[ordinal] for ordinal, _ in occurrences]
            need(documents and len({d.source_text for d in documents}) == 1, 'RDL7 bank has ambiguous source')
            bank_sources[bank.table] = documents[0]
    else:
        leaf, bank = first.direct(document, model, case['extent'])
        generated, origins, plan = [r.generated for r in leaf.shaders], None, None
        bank_sources = {bank.table: document}
    return document, model, generated, bank_sources, plan, origins


def scene_and_vertices(document):
    identity = sha256(document.source_text.encode()).digest()
    if identity not in _SCENES:
        _SCENES[identity] = retained.read(document)
    scene = _SCENES[identity]
    key = json.dumps(scene.assembly,sort_keys=True),tuple(packet.spec for packet in scene.prototypes)
    if key not in _VERTICES:
        _VERTICES[key] = neutral.reference_vertices(scene)
    return scene,_VERTICES[key]


def all_init(folder, model, bank_sources, package_sha):
    """Reconstruct all relocated RDL7 buffers from their actual source owners."""
    record = focused.read(folder/'surface-init.json')
    need(set(record) == {'package_sha256','all_readbacks_completed','buffers'} and
         record['package_sha256'] == package_sha and record['all_readbacks_completed'] is True,
         'foreign or incomplete INIT report')
    banks = [b for b in nwp_retained.parse_ownership(model).banks if b.version == 7]
    need({b.table for b in banks} == set(bank_sources), 'missing source for initialized bank')
    resources = {r.resource_id:r for r in model.resources}
    expected, numeric, observed = {}, {}, {}
    for bank in banks:
        document = bank_sources[bank.table]
        scene,vertices = scene_and_vertices(document)
        exact = {'vertices':(bank.rows[0].vertex,b''.join(struct.pack('<8f',*v) for v in vertices)),
                 'indices':(bank.rows[0].index,struct.pack('<'+'I'*len(vertices),*range(len(vertices))))}
        exact.update({f'arguments_{i}':(row.arguments,struct.pack('<5I',row.index_count,row.instance_count,
                      row.first_index,0,row.first_instance)) for i,row in enumerate(bank.rows)})
        for role,(rid,raw) in exact.items():
            expected[(bank.table,role)] = (rid,len(raw),raw)
        for index in range(4):
            ids = {row.retained for row in bank.rows if row.image == index}
            rid, = ids
            expected[(bank.table,f'image_{index}')] = (rid,resources[rid].size_bytes,None)
    need(type(record['buffers']) is list and len(record['buffers']) == len(expected), 'missing INIT role')
    for row in record['buffers']:
        need(type(row) is dict and set(row) == {'owner','resource','bytes','role','file'}, 'foreign INIT fields')
        key = row['owner'],row['role']
        need(key in expected and key not in observed, 'duplicate or foreign INIT ownership')
        rid,size,exact = expected[key]
        filename = f'surface_{key[0]}_{key[1]}.bin'
        need(row == dict(owner=key[0],resource=rid,bytes=size,role=key[1],file=filename), 'relocated INIT descriptor differs')
        path = folder/filename
        need(path.is_file() and not path.is_symlink() and path.stat().st_size == size, 'incomplete initialized buffer')
        raw = path.read_bytes()
        if key[1] == 'vertices':
            need(all(raw[i:i+12] == exact[i:i+12] for i in range(0,size,32)), 'initialized position words differ')
            numeric[str(key[0])] = neutral.numeric_differences(raw,exact)
        elif exact is not None:
            need(raw == exact, 'initialized index or draw argument bytes differ')
        observed[key] = dict(**row,sha256=sha256(raw).hexdigest())
    return dict(package_sha256=package_sha, buffers=sorted(observed.values(),key=lambda r:(r['owner'],r['role'])),
                numeric=numeric, source_banks={str(k):sha256(d.source_text.encode()).hexdigest() for k,d in bank_sources.items()},
                image_scope='all adapter-produced packed mip bytes; independent program reconstruction and cross-bank equality')


def frame_bytes(folder,index,extent):
    """One gzip member, exact bounded output, no trailing or concatenated data."""
    import zlib
    path = folder/f'frame_{index:03d}.rgba32f.gz'
    need(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= 64*1024**2,
         'missing bounded compressed frame')
    limit = extent[0]*extent[1]*16
    decoder = zlib.decompressobj(wbits=31)
    raw = decoder.decompress(path.read_bytes(),limit+1)
    need(len(raw) == limit and decoder.eof and not decoder.unconsumed_tail and not decoder.unused_data,
         'incomplete, excessive or concatenated raw frame')
    return raw


def observe(directory,case,reader,receipt,cutoff):
    from ordered_surfaces_links_allocation import verify as allocation_verify
    _,model,_,sources,_,_ = source_model(directory,case,bind=False)
    package = directory/'packages'/case['name']/'scene.nwp'
    package_sha = native.digest(package)
    folder = directory/'frames'/case['name']
    def initial(path):
        value = all_init(path,model,sources,package_sha)
        allocation = focused.read(path/'allocation.json')
        value['allocation'] = allocation_verify(allocation,model,value,package_sha=package_sha,
            adapter=receipt['adapter'],extent=case['extent'],frames=0,tick=None)
        shutil.copyfile(path/'allocation.json',path/'init-allocation.json')
        return value
    def observed(tick,path):
        session = receipt['sessions'][-1]
        index = len(session['captures'])-1
        prefix = f'frame_{index:03d}'
        raw = path.read_bytes()
        compressed = folder/(prefix+'.rgba32f.gz')
        compressed.write_bytes(gzip.compress(raw,compresslevel=1,mtime=0))
        need(frame_bytes(folder,index,case['extent']) == raw,'lossless frame retention failed')
        path.unlink()
        shutil.copyfile(folder/'stats.json',folder/(prefix+'.stats.json'))
        shutil.copyfile(folder/'allocation.json',folder/(prefix+'.allocation.json'))
        allocation = allocation_verify(focused.read(folder/'allocation.json'),model,session['surface_init'],
            package_sha=package_sha,adapter=receipt['adapter'],extent=case['extent'],frames=index+1,tick=tick)
        session.setdefault('retained_frames',[]).append(dict(index=index,tick=tick,raw_sha256=sha256(raw).hexdigest(),
            file=compressed.name,compressed_sha256=native.digest(compressed),compressed_bytes=compressed.stat().st_size,
            stats_sha256=native.digest(folder/(prefix+'.stats.json')),
            allocation_sha256=native.digest(folder/(prefix+'.allocation.json')),allocation=allocation))
    # This arm reuses the first arm's standard-library normalized-RGBA scanner.
    # It checks every word and preserves the same raw file/hash before compression.
    def scan(path,*,source_tick=None,extent=EXTENT,linear_rgb=False):
        need(source_tick is None and not linear_rgb,'wrong full-source scanner mode')
        return first.scan_rgba(path,extent)
    with patch.object(native,'scan_capture',scan):
        session = native.capture_session(reader,package,case['ticks'],folder,receipt,cutoff,
            validation=True,extent=case['extent'],frame_budget=FRAME_COUNT,warp_only=True,record_stdout=True,
            observe_retained_surfaces=True,on_init=initial,on_frame=observed)
    session.update(case=case['name'],allocation_sha256=native.digest(folder/'allocation.json'))
    session.setdefault('retained_frames',[])


def check_session(directory,case,session,model,sources,reader,adapter,scratch):
    from ordered_surfaces_links_allocation import verify as allocation_verify
    folder = directory/'frames'/case['name']; package = directory/'packages'/case['name']/'scene.nwp'
    package_sha = native.digest(package)
    initial = all_init(folder,model,sources,package_sha)
    initial['allocation'] = allocation_verify(focused.read(folder/'init-allocation.json'),model,initial,
        package_sha=package_sha,adapter=adapter,extent=case['extent'],frames=0,tick=None)
    need(session['case'] == case['name'] and session['package_sha256'] == package_sha and
         session['reader_sha256'] == reader['sha256'] and session['surface_init'] == initial and
         session['return_code'] == 0 and session['d3d12_debug_layer_requested'] is True,
         'foreign package, launched reader or complete INIT identity')
    command = session['command']; extent = case['extent']
    need(len(command) == 16 and command[0] == reader['path'] and command[1:] == [
        '--package',command[2],'--session','--allow-software-adapter','--width',str(extent[0]),'--height',str(extent[1]),
        '--stats-json',command[10],'--capture-dir',command[12],'--validation','--software-adapter-only','--observe-retained-surfaces'],
        'different ordinary reader command or observation mode')
    package_path,folder_path = PureWindowsPath(command[2]),PureWindowsPath(command[12])
    need(folder_path.is_absolute() and folder_path.name == case['name'] and folder_path.parent.name == 'frames' and
         package_path == folder_path.parent.parent/'packages'/case['name']/'scene.nwp' and
         PureWindowsPath(command[10]) == folder_path/'stats.json','foreign reader package/output custody')
    names = {r['file'] for r in initial['buffers']} | {'surface-init.json','allocation.json','init-allocation.json',
        'stats.json','stderr.log','stdout.jsonl','events.json','commands.jsonl'}
    names |= {f'frame_{i:03d}'+suffix for i in range(len(case['ticks'])) for suffix in
              ('.rgba32f.gz','.stats.json','.allocation.json')}
    need({p.name for p in folder.iterdir()} == names,'missing, overwritten or foreign native file')
    events = [json.loads(line) for line in (folder/'stdout.jsonl').read_bytes().splitlines()]
    need(events == focused.read(folder/'events.json') == session['events'] and len(events) == 3+len(case['ticks']) and
         focused.guard.adapter_identity(events[0],package_sha,'ready') == adapter and
         events[1] == {'event':'surface-init','ok':True} and events[-1] == dict(event='shutdown',ok=True,
         fence_retired=True,session_renders=len(case['ticks'])),'foreign native stdout, adapter or retirement')
    commands = [json.loads(line) for line in (folder/'commands.jsonl').read_bytes().splitlines()]
    need([r['command'] for r in commands] == ['surface-init',*(f'render {t}' for t in case['ticks']),'quit'] and
         all(set(r) == {'command','at'} and type(r['at']) in (float,int) and math.isfinite(r['at']) for r in commands) and
         all(a['at'] <= b['at'] for a,b in zip(commands,commands[1:])),'native command inventory differs')
    need(len(session['captures']) == len(session['retained_frames']) == len(case['ticks']),'incomplete frame inventory')
    for i,tick in enumerate(case['ticks']):
        native.check_rendered(events[2+i],tick)
        prefix = f'frame_{i:03d}'
        raw = frame_bytes(folder,i,extent)
        staged = scratch/'frame.rgba32f'; staged.write_bytes(raw)
        measured = first.scan_rgba(staged,extent); measured.pop('file')
        recorded = dict(session['captures'][i]); original_file = PureWindowsPath(recorded.pop('file'))
        need(original_file == folder_path/f'tick_{tick}.rgba32f' and recorded == dict(tick=tick,**measured),
             'lossless bytes differ from actual capture measurement')
        stats = focused.read(folder/(prefix+'.stats.json'))
        need(focused.guard.adapter_identity(stats,package_sha,None) == adapter and stats['fence_retired'] is True and
             stats['session_renders'] == stats['frames_rendered'] == i+1 and (stats['width'],stats['height']) == extent and
             stats['post_initialization_allocation_violation'] is False,'foreign frame/adapter/fence statistics')
        allocation = allocation_verify(focused.read(folder/(prefix+'.allocation.json')),model,initial,
            package_sha=package_sha,adapter=adapter,extent=extent,frames=i+1,tick=tick)
        compressed = folder/(prefix+'.rgba32f.gz')
        want = dict(index=i,tick=tick,raw_sha256=sha256(raw).hexdigest(),file=compressed.name,
            compressed_sha256=native.digest(compressed),compressed_bytes=compressed.stat().st_size,
            stats_sha256=native.digest(folder/(prefix+'.stats.json')),
            allocation_sha256=native.digest(folder/(prefix+'.allocation.json')),allocation=allocation)
        need(session['retained_frames'][i] == want,'foreign retained-frame or allocation receipt')
    last = case['ticks'][-1] if case['ticks'] else None
    final = allocation_verify(focused.read(folder/'allocation.json'),model,initial,package_sha=package_sha,
        adapter=adapter,extent=extent,frames=len(case['ticks']),tick=last)
    stats = focused.read(folder/'stats.json')
    need(focused.guard.adapter_identity(stats,package_sha,None) == adapter and stats['fence_retired'] is True and
         stats['session_renders'] == stats['frames_rendered'] == len(case['ticks']) and
         stats['post_initialization_allocation_violation'] is False and (stats['width'],stats['height']) == extent and
         native.digest(folder/'stats.json') == session['stats_sha256'] and
         native.digest(folder/'allocation.json') == session['allocation_sha256'],'final native retirement differs')
    return dict(initial=initial,allocation=final)


def frame_difference(first_raw,second_raw):
    need(len(first_raw) == len(second_raw) and len(first_raw)%16 == 0,'partial comparison frame')
    if first_raw == second_raw:return dict(changed_pixels=0,maximum_difference=0.0)
    changed,maximum = 0,0.0
    for a,b in zip(struct.iter_unpack('<4f',first_raw),struct.iter_unpack('<4f',second_raw),strict=True):
        if a != b:
            changed += 1
            maximum = max(maximum,*(abs(x-y) for x,y in zip(a,b)))
    return dict(changed_pixels=changed,maximum_difference=maximum)


def frame_reference_error(before_raw,actual_raw,factor,*,title=False):
    # The independent reference uses the exact rational UNORM factor in
    # binary64. Eight binary32 unit-roundoffs enclose the few post-color
    # subtract/lerp operations; this is not a scene/raster tolerance.
    maximum,actual_maximum = 0.0,0.0
    for before,actual in zip(struct.iter_unpack('<4f',before_raw),struct.iter_unpack('<4f',actual_raw),strict=True):
        need(before[3] == actual[3] == 1,'post-color alpha differs')
        for a,b in zip(before[:3],actual[:3]):
            reference = a+(1-a)*factor if title else max(0.,a-factor)
            maximum = max(maximum,abs(b-reference)); actual_maximum = max(actual_maximum,b)
    return maximum,actual_maximum


def compare(directory,source_receipt,overlap,sessions):
    rows = cases()
    def frame(name,index):
        return frame_bytes(directory/'frames'/name,index,rows[name]['extent'])
    joined = []
    for index,local in enumerate(source.DIRECT_TICKS):
        a,b = frame('direct-1080p',index),frame('master-1080p',index)
        title = source_receipt['flash_codes'].get(str(source.MASTER_START+local))
        if title:
            error,_ = frame_reference_error(a,b,title['code']/255,title=True)
            need(error <= 8*2**-24,'whole-master title blend differs')
            if title['code'] == 255:
                need(b == struct.pack('<4f',1,1,1,1)*(1920*1080),'unit-white title is not exactly white')
            joined.append(dict(local=local,global_tick=source.MASTER_START+local,title=title,
                maximum_error=error,absolute_bound=8*2**-24,compared_pixels=1920*1080))
        else:
            need(a == b,'untitled direct/linked clock or output differs at '+str(local))
            joined.append(dict(local=local,global_tick=source.MASTER_START+local,exact=True,
                               sha256=sha256(a).hexdigest(),compared_pixels=1920*1080))
    subtraction = []
    for index,tick in enumerate(source.SUBTRACT_TICKS):
        before = frame('subtract-disabled',index)
        actual = frame('direct-1080p',source.DIRECT_TICKS.index(tick))
        code = source_receipt['subtract_codes'][str(tick)]
        error,maximum = frame_reference_error(before,actual,code/255)
        need(error <= 8*2**-24,'authored subtract codes differ from the actual control frame')
        if code == 0: need(before == actual,'zero subtract changed the frame')
        if code == 63: need(maximum > 0,'interior subtract point vacuously black')
        if code == 254: need(maximum <= 1/255+8*2**-24,'final authored subtract endpoint differs')
        subtraction.append(dict(tick=tick,code=code,maximum_error=error,absolute_bound=8*2**-24,
                                compared_pixels=1920*1080,**frame_difference(before,actual)))
    original_raw = frame('direct-1080p',source.DIRECT_TICKS.index(source.EDIT_TICK))
    edited = {}
    for name,*_ in source.controls.edit_cases():
        changed = frame('edit-'+name,0)
        measured = frame_difference(original_raw,changed)
        need(measured['changed_pixels'] > 0,'valid '+name+' edit has no observed frame response at the selected point')
        edited[name] = measured
    black = frame('background-disabled',0)
    x,y = overlap['pixel']; offset = 16*(1920*y+x)
    original_pixel,black_pixel = struct.unpack_from('<4f',original_raw,offset),struct.unpack_from('<4f',black,offset)
    need(overlap['tick'] == source.EDIT_TICK and len(overlap['layers']) >= 2 and
         all(a >= b for a,b in zip(original_pixel[:3],black_pixel[:3])) and
         any(a > b for a,b in zip(original_pixel[:3],black_pixel[:3])),
         'preregistered overlapping shells have no observed additive contribution')
    shell = dict(pixel=[x,y],tick=source.EDIT_TICK,layers=overlap['layers'],
                 ordinary=list(original_pixel),black_image_control=list(black_pixel))
    first_raw,middle_raw = frame('reentry',0),frame('reentry',1)
    last_raw,returned_raw = frame('reentry',2),frame('reentry',3)
    edited_uv = frame('edit-uv',0)
    need(first_raw == last_raw == returned_raw == original_raw and middle_raw == edited_uv and middle_raw != first_raw,
         'distinct full-source sibling A/B/A or direct-linked local clock differs')
    by_name = {s['case']:s for s in sessions}
    baseline = by_name['direct-1080p']['surface_init']
    def bank_words(initial,source_sha):
        owners = [int(owner) for owner,value in initial['source_banks'].items() if value == source_sha]
        need(len(owners) == 1,'missing or duplicate source bank')
        return {r['role']:(r['bytes'],r['sha256']) for r in initial['buffers'] if r['owner'] == owners[0]}
    canonical = bank_words(baseline,source.controls.SOURCE_SHA)
    for name in ('master-1080p','master-1440p','master-2160p','reentry'):
        need(bank_words(by_name[name]['surface_init'],source.controls.SOURCE_SHA) == canonical,
             'source INIT bytes changed after relocation or profile composition')
    # QHD direct changes only output extent, so its graph hash differs while
    # every initialized geometry/image/argument byte remains unchanged.
    qhd = by_name['direct-1440p']['surface_init']; qhd_sha, = qhd['source_banks'].values()
    need(bank_words(qhd,qhd_sha) == canonical,'direct QHD INIT differs')
    uv_sha = source_receipt['edits']['uv']
    need(bank_words(by_name['reentry']['surface_init'],uv_sha) == bank_words(by_name['edit-uv']['surface_init'],uv_sha),
         'edited sibling INIT changed after relocation')
    for name,*_ in source.controls.edit_cases():
        words = bank_words(by_name['edit-'+name]['surface_init'],source_receipt['edits'][name])
        need((words['vertices'] != canonical['vertices']) == (name in ('uv','body-level')),
             'edit changed unexpected initialized geometry data')
        for i in range(4):
            need((words[f'image_{i}'] != canonical[f'image_{i}']) == (name == 'image' and i == 2),
                 'edit changed unexpected source image bytes')
    return dict(joins=joined,subtract=subtraction,edits=edited,shell_overlap=shell,
                reentry=dict(ticks=list(source.REENTRY),original_sha256=sha256(first_raw).hexdigest(),
                    edited_sha256=sha256(middle_raw).hexdigest(),exact_direct_linked=True),
                initialization='exact image/geometry/arguments across ordinary profiles and relocated siblings')


def capture(scratch,cutoff):
    context = focused.focused_context(SELECTOR)
    out = scratch/'evidence'; bound = focused.read(out/'reader/setup.json')
    need(bound['identity'] == context,'foreign native reader')
    work = focused.guard.Deadline(cutoff,'exclusive full-source links capture')
    focused.guard.verify_tools(bound['tools'],work)
    inputs = out/'reader-inputs'; inputs.mkdir()
    for role in ('reader','nw02'):
        path = Path(bound['tools'][role]['path']); shutil.copyfile(path,inputs/path.name)
    for header in focused.RUNTIME_HEADERS:
        shutil.copyfile(scratch/'runtime/shaders/generated'/header,inputs/header)
    verify_reader_inputs(inputs,bound)
    (out/'frames').mkdir()
    receipt = dict(identity=context,sessions=[],frames_submitted=0,frames_captured=0,reader=bound['tools']['reader'],
        source_sha256=source.controls.SOURCE_SHA,packages={name:native.digest(out/'packages'/name/'scene.nwp') for name in cases()})
    try:
        for case in cases().values():
            print('START ordinary native '+case['name'],flush=True)
            work.call('observe complete source '+case['name'],observe,out,case,Path(receipt['reader']['path']),receipt,cutoff)
            print('DONE ordinary native '+case['name'],flush=True)
        need(receipt['frames_submitted'] == receipt['frames_captured'] == FRAME_COUNT,'native frame inventory differs')
        receipt['comparison'] = work.call('compare every selected source frame',compare,out,
            focused.read(out/'source-receipt.json'),focused.read(out/'shell-overlap.json'),receipt['sessions'])
        focused.guard.verify_tools(bound['tools'],work)
    finally:
        native.save(out/'receipt.json',receipt)


def compile_case(name,scratch,cache,tools,context,work):
    """Ordinary CLI entry inside one owned, disjoint Python compiler process."""
    import nodewerkc
    import traceback
    out=scratch/'evidence';case=cases()[name];destination=out/'packages'/name
    destination.mkdir()
    graph=out/'source'/case['graph'];working=Path.cwd()/name;working.mkdir()
    args=(['export',str(graph),str(working/'export'),'--render-profile',case['profile'],
           '--cache-dir',str(working/'ordinary-cache')] if case['linked'] else
          ['compile-package',str(graph),str(working/'scene.nwp')])
    args += ['--dxc',tools['dxc']['path'],'--report',str(destination/'build-report.json')]
    reuse=memo.Memo(cache,context,tools,compiler.compile_generated_shader)
    began=time.monotonic();success=False
    try:
        with operation('ordinary CLI '+name):
            with (destination/'compile.log').open('w',encoding='utf-8',newline='\n') as log:
                log.write(json.dumps([sys.executable,'-B',str(ROOT/'tools/nodewerkc.py'),*args])+'\n');log.flush()
                with redirect_stdout(log),redirect_stderr(log),patch.object(compiler,'compile_generated_shader',reuse):
                    try:
                        need(nodewerkc.main(args)==0,'ordinary CLI failed: '+name)
                    except BaseException:
                        traceback.print_exc();raise
        work.remaining('finish ordinary '+name)
        if case['linked']:
            report=focused.read(destination/'build-report.json')
            package_path=working/'export'/report['package_file']
            shutil.copyfile(working/'export/composition.json',destination/'composition.json')
        else:
            package_path=working/'scene.nwp'
        raw=package_path.read_bytes()
        with operation('public decode '+name):
            model=nwp.decode_package(raw,allow_dev=False)
        with operation('public encode '+name):
            need(nwp.encode_package(model)==raw,'ordinary exported package does not roundtrip')
        if name == 'direct-1080p':
            need(sha256(raw).hexdigest() == ACCEPTED_DIRECT_SHA,
                 'same-source pinned Windows package differs from the accepted first arm')
        # Ordinary CLI temporary directories stay in the private owner root.
        # Only a complete, validated package enters transferable evidence.
        with operation('transfer validated package '+name):
            shutil.copyfile(package_path,destination/'scene.nwp')
        native.save(destination/'receipt.json',dict(case=name,source_sha256=native.digest(graph),
            package_sha256=sha256(raw).hexdigest(),package_bytes=len(raw),elapsed_seconds=time.monotonic()-began,
            ordinary_cli=True,pinned_windows=True,standalone_executable=False,cold_cli_timing=False,
            exact_program_reuse=True))
        success=True
    finally:
        native.save(destination/'compile-reuse.json',dict(status='complete' if success else 'stopped',**reuse.receipt()))


def package_worker(name,scratch,cutoff):
    context=focused.focused_context(SELECTOR)
    work=focused.guard.Deadline(cutoff,'source package '+name)
    reuse=validation.Reuse(ROOT,{**context,'validation_owner':name})
    try:
        with authenticated_runtime(scratch,context,cutoff) as tools, reuse:
            cache=Path.cwd()/'program-cache'
            if name != 'seed':
                with operation('clone immutable program seed '+name):
                    memo.clone(scratch/'immutable-program-cache',cache,context,tools)
            for case in ('master-1080p',) if name=='seed' else (name,):
                compile_case(case,scratch,cache,tools,context,work)
            if name=='seed':memo.seal(cache,context,tools)
    finally:
        native.save(scratch/'evidence/validation'/(name+'.json'),reuse.receipt())


def direct_uhd_negative(document,tools,working):
    from nw06_export import _compile_raster_shaders
    # Count API entries themselves: a cache hit must not disguise a premature
    # compiler call. No tool discovery, version query or subprocess is allowed.
    with patch.object(compiler,'resolve_dxc',side_effect=AssertionError('DXC admission was reached')) as resolve, \
         patch.object(compiler,'compile_generated_shader',side_effect=AssertionError('compiler API was reached')) as compile_api, \
         patch.object(compiler,'query_dxc_version',side_effect=AssertionError('DXC version was queried')) as version, \
         patch.object(compiler,'_run_dxc',side_effect=AssertionError('DXC subprocess was reached')) as execute:
        try:
            _compile_raster_shaders(document,source.EXTENTS['2160p'],dxc_executable=tools['dxc']['path'],
                optimization='O2',allow_unpinned_dxc=False,allow_test_payloads=False,working_directory=working)
        except compiler.CompilerError as error:
            need(str(error)=='RDL7 direct output exceeds the existing 64 MiB buffer limit','wrong direct-UHD rejection')
        else:raise ValueError('direct UHD unexpectedly admitted')
        need(resolve.call_count==compile_api.call_count==version.call_count==execute.call_count==0,
             'direct UHD reached a compiler API')
        return dict(before_dxc=True,reason='RDL7 direct output exceeds the existing 64 MiB buffer limit',
            bytes=3840*2160*16,resolve_calls=0,compiler_api_calls=0,version_calls=0,dxc_subprocess_calls=0)


def promote_seed(scratch,context,tools,result):
    need(result.status=='succeeded' and result.safe_to_release is True,'seed writer has not retired successfully')
    source_cache=scratch/'export-seed/program-cache'
    stamp=memo.clone(source_cache,scratch/'immutable-program-cache',context,tools)
    need(memo.clone(source_cache,scratch/'evidence/program-seed',context,tools)==stamp,'different published seed')
    return stamp


def prepare_packages(scratch,cutoff):
    out=scratch/'evidence';work=focused.guard.Deadline(cutoff,'full source package preparation')
    context=focused.focused_context(SELECTOR);prepared=focused.read(scratch/'runtime.json')
    need(prepared['identity']==context,'foreign immutable runtime preparation')
    tools=neutral.prepared_tools(prepared);focused.guard.verify_tools(tools,work)
    original=scratch/'original.k'
    with operation('download authenticated original'):
        work.call('download authenticated original',first.download_original,original)
    with operation('stage full sources and eight admitted edits'):
        receipt=work.call('stage full sources and eight admitted edits',source.stage,original,out/'source')
    original.unlink();native.save(out/'source-receipt.json',receipt)
    with operation('preregister shell overlap before pixels'):
        sample=work.call('preregister shell overlap before pixels',geometry.preregister,
            compiler.load_graph(out/'source/base/counterorbit.nwgraph'),source.EDIT_TICK)
    native.save(out/'shell-overlap.json',sample)
    with operation('reject direct UHD before compiler APIs'):
        negative=work.call('reject direct UHD before compiler APIs',direct_uhd_negative,
            compiler.load_graph(out/'source/base/direct-2160p.nwgraph'),tools,scratch/'rejected-uhd')
    native.save(out/'direct-uhd-rejection.json',negative)
    (out/'packages').mkdir()
    focused.guard.verify_tools(tools,work)


def packages(scratch,cutoff):
    out=scratch/'evidence';work=focused.guard.Deadline(cutoff,'full source package compilation')
    context=focused.focused_context(SELECTOR);prepared=focused.read(scratch/'runtime.json')
    need(prepared['identity']==context,'foreign immutable runtime preparation')
    tools=neutral.prepared_tools(prepared);focused.guard.verify_tools(tools,work)
    need((out/'source-receipt.json').is_file() and (out/'direct-uhd-rejection.json').is_file()
         and (out/'packages').is_dir(),'source preparation has not retired before compilation')
    owner=runner_budget.OwnedBuilds(cutoff-time.monotonic(),cutoff-time.monotonic(),
        cutoff-time.monotonic(),EVIDENCE_SECONDS,hard_end=cutoff+EVIDENCE_SECONDS)
    commands=[]; progress_lock=Lock()
    atomic_compile_owners(scratch,context,commands)
    def run(name,slots,family):
        directory=scratch/('export-'+name);directory.mkdir()
        command=dict(case=name,slots=slots,safe_to_release=False,status='running',
                     start_remaining_seconds=cutoff-time.monotonic())
        with progress_lock:
            commands.append(command)
            atomic_compile_owners(scratch,context,commands)
        try:
            result=owner.call('source-links/'+name,family,[sys.executable,'-B',__file__,'_package',name,
                str(scratch),str(cutoff)],cwd=directory,env=owned_environment(directory,slots),phase='build')
            with progress_lock:
                command.update(safe_to_release=result.safe_to_release,status=result.status,returncode=result.returncode,
                               end_remaining_seconds=cutoff-time.monotonic())
                atomic_compile_owners(scratch,context,commands)
            return result
        except runner_budget.BoundedCommandFailure as error:
            with progress_lock:
                command.update(safe_to_release=error.result.safe_to_release,status=error.result.status,
                               returncode=error.result.returncode,failure=str(error),
                               end_remaining_seconds=cutoff-time.monotonic())
                try:
                    atomic_compile_owners(scratch,context,commands)
                except BaseException as secondary:
                    error.add_note('compiler retirement snapshot: '+str(secondary))
            raise
    slots=runner_budget.build_slots()
    result=run('seed',slots,owner.family())
    stamp=work.call('promote complete retired seed',promote_seed,scratch,context,tools,result)
    tasks=[(name,ROLE,partial(run,name)) for name in post_seed_cases()]
    runner_budget.run_independent_owned(tasks,owner=owner,total=slots).require_success()
    need(memo.verify_seed(scratch/'immutable-program-cache',context,tools)==stamp,'shared seed mutated')
    # The donor changes exactly one executable program in an otherwise valid
    # full package. It intentionally cannot inherit authored-source acceptance.
    donor=out/'packages/wrong-endpoint';donor.mkdir()
    model=nwp.decode_package((out/'packages/direct-1080p/scene.nwp').read_bytes(),allow_dev=False)
    authored=compiler.load_graph(out/'source/base/wrong-endpoint.nwgraph')
    generated,=[r.generated for r in retained.lower_program(authored).shaders if r.shader_id==607]
    result=work.call('compile executable wrong-endpoint donor',compiler.compile_generated_shader,generated,
        donor/'output.dxil',dxc_executable=tools['dxc']['path'])
    changed=replace(model,shaders=tuple(replace(s,blob=result['blob']) if s.shader_id==607 else s for s in model.shaders))
    raw=nwp.encode_package(changed)
    need(nwp.decode_package(raw,allow_dev=False)==changed,'structurally invalid executable donor')
    (donor/'scene.nwp').write_bytes(raw)
    native.save(donor/'receipt.json',dict(case='wrong-endpoint',program=607,
        ordinary_public_reader_accepts=True,source_sha256=native.digest(out/'source/base/wrong-endpoint.nwgraph'),
        program_sha256=sha256(result['blob']).hexdigest(),package_sha256=sha256(raw).hexdigest()))
    focused.guard.verify_tools(tools,work)


def windows_phase(name,scratch,cutoff):
    with shared_owner():
        if name in ('runtime','graphics','reader'):
            first.windows_phase(name,scratch,cutoff)
            return
    native._command_deadline = cutoff
    need(name in ('source-preparation','packages','capture'),'unknown owned phase')
    context=focused.focused_context(SELECTOR)
    directory=scratch/'evidence/validation';directory.mkdir(exist_ok=True)
    reuse=validation.Reuse(ROOT,{**context,'validation_owner':name})
    try:
        with authenticated_runtime(scratch,context,cutoff), reuse:
            {'source-preparation':prepare_packages,'packages':packages,'capture':capture}[name](scratch,cutoff)
    finally:
        native.save(directory/(name+'.json'),reuse.receipt())


def prepare_owned(run,owner,total,setup,started):
    """Retire the setup/preparation owners before reassigning their real slots."""
    source_window={}
    source_cutoff=None
    def runtime_tree(slots,family):
        run('runtime',slots,family,min(time.monotonic()+setup,owner.work_end-NATIVE_SECONDS))
        def reader(allocated,_local_family):
            run('reader',allocated,family,min(time.monotonic()+setup,owner.work_end-NATIVE_SECONDS))
        def prepare(allocated,_local_family):
            nonlocal source_cutoff
            began=time.monotonic()
            # Round the absolute deadline inward so serialization/subtraction
            # cannot claim even one binary64 ULP beyond the unchanged cap.
            cutoff=min(math.nextafter(began+SOURCE_SECONDS,-math.inf),owner.work_end-NATIVE_SECONDS)
            source_cutoff=cutoff
            source_window.update(start_seconds=began-started,cutoff_seconds=cutoff-started,
                                 seconds_limit=SOURCE_SECONDS)
            run('source-preparation',allocated,family,cutoff)
        runner_budget.run_independent_owned([
            ('source-links/reader',ROLE,reader),('source-links/source-preparation',ROLE,prepare),
        ],owner=owner,total=slots).require_success()
    runner_budget.run_independent_owned([
        ('source-links/runtime-tree',ROLE,runtime_tree),
        ('source-links/graphics',ROLE,partial(run,'graphics',
            cutoff=min(time.monotonic()+setup,owner.work_end-NATIVE_SECONDS))),
    ],owner=owner,total=total).require_success()
    need(source_window and source_cutoff is not None,'source preparation did not run')
    # All prior commands and their families have retired. This is a new
    # admitted phase with the genuinely free total, never an inner override.
    run('packages',total,owner.family(),source_cutoff)
    source_window['end_seconds']=time.monotonic()-started
    return dict(source_window=source_window)


def check_preparation(receipt):
    timing,total,window=receipt['timing'],receipt['cpu_slots'],receipt['source_window']
    need(set(timing)=={'runtime','reader','graphics','source-preparation','packages','capture'}
         and type(total) is int and total>0,'missing bounded work ownership')
    for name,row in timing.items():
        limit=SOURCE_SECONDS if name in ('source-preparation','packages') else NATIVE_SECONDS if name=='capture' else focused.SETUP_SECONDS
        need(set(row)=={'start_seconds','elapsed_seconds','slots'} and
             all(type(row[k]) in (float,int) and math.isfinite(row[k]) and row[k]>=0
                 for k in ('start_seconds','elapsed_seconds')) and
             0<row['elapsed_seconds']<=limit and type(row['slots']) is int and 1<=row['slots']<=total,
             'invalid owned phase timing '+name)
    need(set(window)=={'start_seconds','cutoff_seconds','end_seconds','seconds_limit'} and
         window['seconds_limit']==SOURCE_SECONDS and all(type(window[k]) in (float,int)
             and math.isfinite(window[k]) and window[k]>=0 for k in window),
         'missing single source deadline')
    end=lambda name:timing[name]['start_seconds']+timing[name]['elapsed_seconds']
    need(window['start_seconds']<=timing['source-preparation']['start_seconds'] and
         0<window['cutoff_seconds']-window['start_seconds']<=SOURCE_SECONDS and
         end('packages')<=window['end_seconds']<=window['cutoff_seconds'] and
         timing['reader']['start_seconds']>=end('runtime') and
         timing['source-preparation']['start_seconds']>=end('runtime') and
         timing['packages']['start_seconds']>=max(end(name) for name in ('runtime','reader','graphics','source-preparation')) and
         timing['packages']['slots']==total and timing['capture']['start_seconds']>=end('packages'),
         'source deadline reset or compiler allocation preceded retirement')
    check_slot_intervals(timing.values(),total,'top-level owned phases')
    check_slot_intervals((timing[name] for name in ('reader','source-preparation')),
                         timing['runtime']['slots'],'runtime-tree child phases')


def check_slot_intervals(rows,total,label):
    events=sorted((point,delta) for row in rows for point,delta in (
        (row['start_seconds'],row['slots']),
        (row['start_seconds']+row['elapsed_seconds'],-row['slots'])))
    claimed=0
    for _,delta in events:
        claimed+=delta
        need(0<=claimed<=total,label+' overclaim admitted CPU slots')
    need(claimed==0,'unretired phase interval')


def check_compile_owners(owners,context,receipt):
    expected={'seed',*post_seed_cases()}
    need(set(owners)=={'identity','commands'} and owners['identity']==context and
         len(owners['commands'])==len(expected) and {r['case'] for r in owners['commands']}==expected,
         'missing bounded compiler-owner inventory')
    parent=receipt['timing']['packages']; cutoff=receipt['source_window']['cutoff_seconds']
    intervals={}
    for row in owners['commands']:
        need(set(row)=={'case','slots','safe_to_release','status','returncode',
                        'start_remaining_seconds','end_remaining_seconds'} and
             row['safe_to_release'] is True and row['status']=='succeeded' and row['returncode']==0 and
             type(row['slots']) is int and 1<=row['slots']<=parent['slots'] and
             all(type(row[k]) in (float,int) and math.isfinite(row[k]) for k in
                 ('start_remaining_seconds','end_remaining_seconds')) and
             0<row['end_remaining_seconds']<row['start_remaining_seconds']<=SOURCE_SECONDS,
             'unsuccessful, expired or unretired compiler owner')
        start,end=(cutoff-row[key] for key in ('start_remaining_seconds','end_remaining_seconds'))
        need(parent['start_seconds']<=start<end<=parent['start_seconds']+parent['elapsed_seconds'],
             'compiler child escaped its admitted parent phase')
        intervals[row['case']]=dict(start_seconds=start,elapsed_seconds=end-start,slots=row['slots'])
    seed=intervals['seed']; seed_end=seed['start_seconds']+seed['elapsed_seconds']
    need(seed['slots']==parent['slots'] and all(row['start_seconds']>=seed_end
         for name,row in intervals.items() if name!='seed'),'compiler child preceded seed retirement')
    check_slot_intervals(intervals.values(),parent['slots'],'compiler children')
    return expected


def produce():
    with shared_owner():
        first.produce(final_fields=dict(stable_depth='separate first-arm receipt',
            remaining_scope='independent links receiving; full-source adoption and exact final-head review/CI'),
            prepare=prepare_owned)


def check_reuse(record,case,model,generated,context,tools,seed_sha,seed_records,seed_expected):
    fields={'status','identity','tools','seed_sha256','api_calls','hits','compiler_calls','calls','final_entries','final_bytes'}
    need(set(record)==fields and record['status']=='complete' and record['identity']==context and
         record['tools']==memo.tools_identity(tools),'foreign compiler reuse receipt')
    expected={};bindings={}
    # These are the ordinary compiler's existing per-package unique role keys.
    selected={}
    for shader,actual in zip(generated,model.shaders,strict=True):
        key=(shader.hlsl_sha256,shader.entry_point,shader.target)
        if case['linked'] or key not in selected:selected[key]=(shader,actual)
    for shader,actual in selected.values():
        key=memo.key_for(shader,tools)
        expected[key]=dict(key=key,entry=shader.entry_point,target=shader.target,hlsl_sha256=shader.hlsl_sha256,
            blob_sha256=sha256(actual.blob).hexdigest(),blob_bytes=len(actual.blob))
        bindings[key]=memo.binding_for(shader,tools)
    name=case['name']
    if name=='master-1080p':available=set();stamp=None
    else:available=set(seed_records);stamp=seed_sha
    if name=='direct-1080p':
        need(set(expected)<=available,'ordinary direct programs are not a subset of the master seed')
    need(record['seed_sha256']==stamp and type(record['calls']) is list and
         len(record['calls'])==len(expected),'foreign seed or missing compiler API entry')
    seen=set()
    for row in record['calls']:
        key=row.get('key');need(key in expected and key not in seen,'foreign or repeated compiler API entry')
        need(row==dict(mode='hit' if key in available else 'compile',**expected[key]),
             'compiler hit/miss/source/blob/options differ')
        if key in available:
            seed=seed_records[key]
            need(seed['binding']==bindings[key] and seed['sha256']==expected[key]['blob_sha256'] and
                 seed['bytes']==expected[key]['blob_bytes'],
                 'reported compiler hit differs from its sealed seed program')
        seen.add(key)
    count=len(expected);hits=len(set(expected)&available)
    need(record['api_calls']==count and record['hits']==hits and record['compiler_calls']==count-hits and
         type(record['final_entries']) is int and record['final_entries']==len(available|set(expected)) and
         type(record['final_bytes']) is int and 0<record['final_bytes']<=memo.MAX_BYTES,
         'compiler reuse accounting differs')
    if name=='master-1080p':
        for key,(shader,actual) in ((memo.key_for(s,tools),(s,a)) for s,a in selected.values()):
            need(key in seed_records and seed_records[key]['binding']==memo.binding_for(shader,tools) and
                 seed_records[key]['sha256']==sha256(actual.blob).hexdigest() and seed_records[key]['bytes']==len(actual.blob),
                 'published seed contains a foreign actual program')
        seed_expected.update(expected)
    return record


def receive_worker(evidence,focused_receipt,expected,scratch,archive,original,cutoff):
    work = focused.guard.Deadline(cutoff,'independent full-source links receiver')
    context = focused.receive(evidence,focused_receipt,ROLE,SELECTOR,expected)
    run = focused.read(focused_receipt)
    need(run['requested'] == run['collected'] == [SELECTOR],'foreign focused singleton')
    bound,_ = focused.verify_setup(evidence/'reader',context,extra_inputs=first.EXTRA_INPUTS)
    verify_reader_inputs(evidence/'reader-inputs',bound)
    first.verify_observer_build(evidence/'reader',bound)
    need({p.name for p in evidence.iterdir()} == {'reader','reader-inputs','observer','source','source-receipt.json',
        'shell-overlap.json','packages','frames','direct-uhd-rejection.json','receipt.json','program-seed','compile-owners.json','validation',payload.FILE},
        'foreign top-level source-links evidence')
    generated = scratch/'generated'; overlay.generate(ROOT,generated)
    overlay.stage_cmake(ROOT,scratch/'cmake')
    need({p.name for p in (evidence/'observer').iterdir()} == set(first.GENERATED),'incomplete observer input set')
    for name in first.GENERATED:
        local = (scratch/'cmake' if name == 'CMakeLists.txt' else generated)/name
        need(local.read_bytes() == (evidence/'observer'/name).read_bytes(),'allocation observer does not regenerate: '+name)
    if not original:
        original = scratch/'original.k'
        work.call('retrieve immutable original independently',first.download_original,original)
    source_receipt = work.call('regenerate ordinary source/master/edits independently',source.stage,Path(original),scratch/'source')
    need(source_receipt == focused.read(evidence/'source-receipt.json'),'source/master/edit receipt differs')
    actual_files = {p.relative_to(evidence/'source').as_posix() for p in (evidence/'source').rglob('*') if p.is_file()}
    expected_files = {p.relative_to(scratch/'source').as_posix() for p in (scratch/'source').rglob('*') if p.is_file()}
    need(actual_files == expected_files,'source closure has missing or foreign members')
    for name in sorted(expected_files):
        need((scratch/'source'/name).read_bytes() == (evidence/'source'/name).read_bytes(),'source bytes differ: '+name)
    source.check_master(evidence/'source/master',focused.read(evidence/'source/source-kit.json'))
    overlap = work.call('regenerate geometry-only overlap selection',geometry.preregister,
        compiler.load_graph(evidence/'source/base/counterorbit.nwgraph'),source.EDIT_TICK)
    need(overlap == focused.read(evidence/'shell-overlap.json'),'shell sample was narrowed or reselected')
    receipt = focused.read(evidence/'receipt.json')
    need(receipt['status'] == 'observed' and receipt['identity'] == context and receipt['reader'] == bound['tools']['reader'] and
         receipt['source_sha256'] == source.controls.SOURCE_SHA and receipt['frames_submitted'] == receipt['frames_captured'] == FRAME_COUNT and
         len(receipt['sessions']) == len(cases()),'incomplete actual source/frame/reader identity')
    check_preparation(receipt)
    need(native.digest(evidence/'packages/direct-1080p/scene.nwp')==ACCEPTED_DIRECT_SHA,
         'ordinary direct package differs from accepted first-arm bytes')
    need({p.name for p in (evidence/'packages').iterdir()} == set(cases()) and
         {p.name for p in (evidence/'frames').iterdir()} == set(cases()),'missing or foreign profile/session')
    seed_sha=work.call('authenticate closed compiler seed',memo.verify_seed,evidence/'program-seed',context,bound['tools'])
    seed_records=work.call('validate exact seed programs',memo.records,evidence/'program-seed',context,bound['tools'])
    owners=focused.read(evidence/'compile-owners.json')
    expected_owners=check_compile_owners(owners,context,receipt)
    validation_names={'source-preparation','packages','capture',*expected_owners}
    need({p.name for p in (evidence/'validation').iterdir()}=={name+'.json' for name in validation_names},
         'missing or foreign process-local validation custody')
    reader_sources=focused.read(evidence/'reader/source-files.json')
    validation_records={name:focused.read(evidence/'validation'/(name+'.json')) for name in sorted(validation_names)}
    for name,record in validation_records.items():
        validation.check_receipt(record,{**context,'validation_owner':name},reader_sources)
    measured,programs,pairs,reuse,seed_expected = {},{},{},{},{}
    with shared_replay_archive(scratch/'dxc.tar.gz',owned_group=True), SolidSurfaceReplay(
            archive=Path(archive) if archive else None,expires=cutoff) as tooling:
        replay = RasterShaderReplay(tooling)
        def verify_program(shader,blob):
            key = (shader.hlsl,shader.entry_point,shader.target,tuple(shader.thread_group),shader.family,blob)
            if key not in pairs:
                slot = len(pairs)
                value = work.call('recompile source program '+str(slot),replay.verify,hlsl=shader.hlsl,slot=slot,
                    actual_dxil=blob,entry_point=shader.entry_point,target=shader.target,
                    thread_group=shader.thread_group,family=shader.family)
                pairs[key] = dict(pair=slot,entry=shader.entry_point,target=shader.target,family=shader.family,
                    hlsl_sha256=sha256(shader.hlsl.encode()).hexdigest(),**value)
            return pairs[key]
        for case,session in zip(cases().values(),receipt['sessions'],strict=True):
            name = case['name']; folder = evidence/'packages'/name
            names = {'scene.nwp','receipt.json','output.dxil','output.hlsl'} if name == 'wrong-endpoint' else {
                'scene.nwp','receipt.json','build-report.json','compile.log','compile-reuse.json',*(['composition.json'] if case['linked'] else [])}
            need({p.name for p in folder.iterdir()} == names,'foreign package/export files: '+name)
            work.remaining('bind full source package '+name)
            document,model,generated,banks,plan,origins = source_model(evidence,case)
            package_sha = native.digest(folder/'scene.nwp')
            need(receipt['packages'][name] == package_sha,'foreign native package bytes')
            package_receipt = focused.read(folder/'receipt.json')
            need(package_receipt['case'] == name and package_receipt['package_sha256'] == package_sha,
                 'foreign compiler package receipt')
            if name != 'wrong-endpoint':
                need(package_receipt['source_sha256'] == native.digest(evidence/'source'/case['graph']) and
                     package_receipt['package_bytes'] == (folder/'scene.nwp').stat().st_size and
                     package_receipt['ordinary_cli'] is True and package_receipt['pinned_windows'] is True and
                     package_receipt['standalone_executable'] is False and package_receipt['cold_cli_timing'] is False and
                     package_receipt['exact_program_reuse'] is True,'ordinary pinned export claim differs')
                reuse[name]=check_reuse(focused.read(folder/'compile-reuse.json'),case,model,generated,context,
                    bound['tools'],seed_sha,seed_records,seed_expected)
            measured[name] = work.call('verify actual session '+name,check_session,evidence,case,session,model,banks,
                                      receipt['reader'],receipt['adapter'],scratch)
            roles = []
            if name == 'wrong-endpoint':
                wrong = compiler.load_graph(evidence/'source/base/wrong-endpoint.nwgraph')
                wrong_shader, = [r.generated for r in retained.lower_program(wrong).shaders if r.shader_id == 607]
                actual, = [s for s in model.shaders if s.shader_id == 607]
                positive = verify_program(wrong_shader,actual.blob)
                expected_shader, = [s for s in generated if s.entry_point == 'RetainedOutputCS']
                need((folder/'output.dxil').read_bytes() == actual.blob and
                     (folder/'output.hlsl').read_text(encoding='utf-8') == wrong_shader.hlsl,
                     'executable donor is not its declared wrong-endpoint source')
                try:
                    verify_program(expected_shader,actual.blob)
                except ValueError as error:
                    need('sealed RetainedOutputCS differs from independently compiled program' in str(error),
                         'wrong executable donor rejection: '+str(error))
                    donor = dict(package_sha256=package_sha,valid_native_load=True,wrong_program=positive,
                                 baseline_source_rejection=str(error))
                else:
                    raise ValueError('executable wrong endpoint inherited baseline source approval')
                baseline = nwp.decode_package((evidence/'packages/direct-1080p/scene.nwp').read_bytes(),allow_dev=False)
                need(replace(model,shaders=tuple(replace(s,blob=b.blob) if s.shader_id == 607 else s
                    for s,b in zip(model.shaders,baseline.shaders,strict=True))) == baseline,'donor changed additional package fields')
            else:
                for actual,want in zip(model.shaders,generated,strict=True):
                    verified = verify_program(want,actual.blob)
                    roles.append(dict(shader=actual.shader_id,pair=verified['pair']))
            programs[name] = dict(package_sha256=package_sha,roles=roles,origins=origins,
                six_arrays=list(map(len,(model.resources,model.parameters,model.initialization,model.frame,
                                         model.root_signatures,model.shaders))))
        metrics = tooling.metrics()
    need(set(seed_expected)==set(seed_records),'closed seed has missing or unbound program entries')
    comparison = work.call('compare complete native frames independently',compare,evidence,source_receipt,overlap,receipt['sessions'])
    need(comparison == receipt['comparison'],'producer comparison differs')
    negative = focused.read(evidence/'direct-uhd-rejection.json')
    expected_negative=work.call('independently reject UHD before every compiler API',direct_uhd_negative,
        compiler.load_graph(evidence/'source/base/direct-2160p.nwgraph'),bound['tools'],scratch/'rejected-uhd')
    need(negative==expected_negative,'foreign direct-UHD negative receipt')
    native.save(scratch/'result.json',dict(identity=context,status='received',reader=receipt['reader'],adapter=receipt['adapter'],
        packages=receipt['packages'],source=source_receipt,shell_overlap=overlap,comparison=comparison,
        sessions=measured,programs=programs,distinct_program_pairs=list(pairs.values()),replay=metrics,
        wrong_endpoint=donor,direct_uhd=negative,timing=receipt['timing'],source_window=receipt['source_window'],
        compile_reuse=reuse,compile_owners=owners,validation_reuse=validation_records,
        seed_sha256=seed_sha,
        scope='ordinary Common WARP FHD source/edits/master; all five valid profile INIT/allocations; no standalone PE, original pixels or physical GPU claim'))


def receive(evidence,focused_receipt,expected,archive=None,original=None):
    scratch = Path(mkdtemp(prefix=EVIDENCE+'-receive-')).resolve()
    owner = LinuxOwner(RECEIVE_SECONDS,EVIDENCE_SECONDS)
    argv = [sys.executable,'-B',__file__,'_receive',str(evidence.resolve(strict=True)),
        str(focused_receipt.resolve(strict=True)),json.dumps(expected),str(scratch),
        str(archive.resolve(strict=True)) if archive else '',str(original.resolve(strict=True)) if original else '',str(owner.work_end)]
    owner.run([Command(ROLE,argv,scratch,owned_environment(scratch,1),RECEIVE_SECONDS)],workers=1)
    result = json.loads((scratch/'result.json').read_bytes())
    shutil.rmtree(scratch)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode',required=True)
    windows = modes.add_parser('_windows'); windows.add_argument('phase',choices=('runtime','graphics','reader','source-preparation','packages','capture'))
    windows.add_argument('scratch',type=Path); windows.add_argument('cutoff',type=float)
    package = modes.add_parser('_package'); package.add_argument('name',choices=('seed',*cases()))
    package.add_argument('scratch',type=Path); package.add_argument('cutoff',type=float)
    worker = modes.add_parser('_receive'); worker.add_argument('evidence',type=Path); worker.add_argument('receipt',type=Path)
    worker.add_argument('expected',type=json.loads); worker.add_argument('scratch',type=Path)
    worker.add_argument('archive'); worker.add_argument('original'); worker.add_argument('cutoff',type=float)
    verify = modes.add_parser('verify'); verify.add_argument('evidence',type=Path); verify.add_argument('receipt',type=Path)
    verify.add_argument('--archive',type=Path); verify.add_argument('--original',type=Path)
    for key in ('repository','run','attempt','source','base','ref'): verify.add_argument('--'+key,required=True)
    verify.add_argument('--pr',type=int,required=True)
    args = parser.parse_args()
    if args.mode == '_windows': windows_phase(args.phase,args.scratch,args.cutoff)
    elif args.mode == '_package': package_worker(args.name,args.scratch,args.cutoff)
    elif args.mode == '_receive': receive_worker(args.evidence,args.receipt,args.expected,args.scratch,args.archive,args.original,args.cutoff)
    else:
        expected = dict(repository=args.repository,run_id=args.run,run_attempt=args.attempt,source_sha=args.source,
            base_sha=args.base,source_ref=args.ref,pr_number=args.pr)
        print(json.dumps(receive(args.evidence,args.receipt,expected,args.archive,args.original),indent=2,sort_keys=True))


if __name__ == '__main__':
    main()
