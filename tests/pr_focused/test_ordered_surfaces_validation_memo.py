"""Disposable numeric custody controls; no native pixel or timing assertions."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import ctypes
import json
import math
import os
import platform
import select
import shutil
import signal
import struct
import sys
import threading

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'tools'), str(ROOT/'tools/ci'), str(ROOT/'tools/ci/pr_focused'), str(ROOT/'tests')]
import nw06_static_group as group
import nw06_retained_prototype as prototype
import nwp_retained_geometry_recipe as recipe
import ordered_surfaces_validation_memo as memo
from test_nw06_retained_groups import assembly, packed
from test_nw06_retained_prototype import sphere, encoded
from test_nw06_retained_static_group_wire import payload, parameter

IDENTITY = dict(repository='Bateriusz/nodewerk', source_sha='a'*40, run_id='synthetic-control')


def vertex_bytes(rows):
    return b''.join(struct.pack('<8d', *row) for row in rows)


def test_real_three_boundaries_return_fresh_exact_objects_and_owned_bytes():
    g = group.assembly(assembly())
    spec = sphere(); blob = encoded(spec)
    expected_radius = group.checked_radius(g)
    packet = prototype.decode(blob)
    expected_vertices = vertex_bytes(prototype.evaluate(packet))
    with memo.Reuse(ROOT, IDENTITY) as reuse:
        a = group.checked_radius(g); b = group.checked_radius(deepcopy(g))
        assert struct.pack('<d', a) == struct.pack('<d', b) == struct.pack('<d', expected_radius) and a is not b
        first = prototype.evaluate(prototype.decode(blob))
        second = prototype.evaluate(prototype.decode(blob))
        assert vertex_bytes(first) == vertex_bytes(second) == expected_vertices
        assert first is not second and all(a is not b for a,b in zip(first,second))
        x, y = packed(g), packed(g)
        assert x is not y and all(x[k] is not y[k] for k in x)
        assert all(type(k) is type(v) is bytes for k,v in reuse.cache.items())
        receipt = reuse.receipt()
        receipt['arithmetic']['values']['binary64_input'][0] = 0
        receipt['closure'].clear(); receipt['boundaries'].clear()
        assert group.checked_radius(g) == expected_radius
        assert reuse.cache_record()['retained_bytes'] == memo.storage(reuse.cache)
    record = reuse.receipt()
    assert record['status'] == 'closed' and record['cache']['released'] and not reuse.cache
    assert all(value['hits'] > 0 for value in record['boundaries'].values())
    memo.check_receipt(record, IDENTITY, memo.files(ROOT))


def test_current_group_mutation_and_signed_zero_cannot_hit_old_key():
    g = group.assembly(assembly())
    with memo.Reuse(ROOT, IDENTITY) as reuse:
        a = group.checked_radius(g)
        g['transform'] = (*g['transform'][:6], -0.0, *g['transform'][7:])
        assert group.checked_radius(g) == a
        g['transform'] = (*g['transform'][:6], .25, *g['transform'][7:])
        assert group.checked_radius(g) > a
        group.checked_radius(g)
    assert reuse.receipt()['boundaries']['checked_radius'] == dict(
        calls=4, computations=3, hits=1, failures=0, bypasses=0, stored=3)


def test_raw_table_words_and_cap_ring_order_are_complete_inputs():
    spec = sphere(); tables, _, rings = prototype._tables(spec)
    changed = deepcopy(tables)
    changed['Control'] = ((changed['Control'][0][0], 0x80000001, *changed['Control'][0][2:]),)
    reversed_rings = tuple(tuple(reversed(ring)) for ring in rings)
    expected = vertex_bytes(prototype._evaluate(spec, tables, reversed_rings))
    with memo.Reuse(ROOT, IDENTITY) as reuse:
        original = prototype._evaluate(spec, tables, rings)
        assert vertex_bytes(prototype._evaluate(spec, changed, rings)) == vertex_bytes(original)
        assert vertex_bytes(prototype._evaluate(spec, tables, reversed_rings)) == expected
        prototype._evaluate(spec, tables, rings)
    assert reuse.receipt()['boundaries']['prototype_evaluate'] == dict(
        calls=4, computations=3, hits=1, failures=0, bypasses=0, stored=3)


def test_packed_prototype_rows_retain_word_shape_order_and_table_scope():
    rows = ((0, 0xffffffff), (1, 0x80000000))
    packed = memo.Snapshot()
    assert packed.prototype_rows(rows, 62)
    assert packed.data == b'w' + struct.pack('<QQ4I', 2, 2, 0, 0xffffffff, 1, 0x80000000)
    tables = {'A': rows, 'B': ((0,),)}
    values = (tables, rows)
    key = memo.snapshot(values, prototype_tables=tables)
    assert key.endswith(memo.snapshot(rows))
    assert key != memo.snapshot(values)
    copied = deepcopy(tables)
    assert key == memo.snapshot((copied, rows), prototype_tables=copied)
    variants = [dict(reversed(list(tables.items()))),
                dict(tables, A=((0, 0xffffffff, 1, 0x80000000),)),
                dict(tables, A=tuple(reversed(rows))), dict(tables, A=rows[:-1]),
                dict(tables, A=((0, 0xffffffff), (1, 0x7fffffff)))]
    keys = [memo.snapshot((variant, rows), prototype_tables=variant) for variant in variants]
    assert len(set(keys + [key])) == len(keys)+1


def test_nonpacked_rows_use_exact_generic_snapshot():
    class IntegerSubclass(int):
        pass

    class TupleSubclass(tuple):
        pass

    for rows in ((), ((-1,),), ((0x100000000,),), ((True,),), ((1.,),),
                 ((IntegerSubclass(1),),), (TupleSubclass((1,)),), TupleSubclass(((1,),)),
                 ((1,), (2, 3)), ((1, 2, 3, 4, 5),), ((1,),)*16_385,
                 [[1]], ([1],), (memoryview(bytearray(4)).toreadonly(),)):
        builder = memo.Snapshot()
        assert not builder.prototype_rows(rows, 0) and builder.data == b''
        tables = {'A': rows}
        assert memo.snapshot(tables, prototype_tables=tables) == memo.snapshot(tables)
    assert not memo.Snapshot().prototype_rows(((1,),), 63)


def test_packed_rows_obey_byte_limit_before_packing(monkeypatch):
    monkeypatch.setattr(memo, 'MAX_BYTES', 45)
    original = struct.pack

    def bounded(format_, *values):
        assert format_ != '<4I', 'packing must not allocate a row that exceeds the byte bound'
        return original(format_, *values)

    monkeypatch.setattr(struct, 'pack', bounded)
    tables = {'A': ((1, 2, 3, 4),)}
    assert memo.snapshot(tables, prototype_tables=tables) is None
    tables['A'] = ((1,),)
    assert memo.snapshot(tables, prototype_tables=tables) is not None


@pytest.mark.parametrize('mutable_row', [False, True])
def test_prototype_table_mutation_cannot_populate_a_prior_key(monkeypatch, mutable_row):
    spec = sphere(); tables, _, rings = prototype._tables(spec)
    original = prototype._evaluate

    def mutating(spec, tables, rings):
        result = original(spec, tables, rings)
        row, = tables['Control']
        if mutable_row:
            row[1] ^= 1
        else:
            tables['Control'] = ((row[0], row[1]^1, *row[2:]),)
        return result

    monkeypatch.setattr(prototype, '_evaluate', mutating)
    if mutable_row:
        shared = list(tables['Control'][0])
        tables['Control'] = (shared,)
    with memo.Reuse(ROOT, IDENTITY) as reuse:
        first = prototype._evaluate(spec, tables, rings)
        if mutable_row:
            assert tables['Control'][0] is shared
        assert prototype._evaluate(spec, tables, rings) == first
    assert reuse.receipt()['boundaries']['prototype_evaluate'] == dict(
        calls=2, computations=2, hits=0, failures=0, bypasses=2, stored=0)


def test_raw_signed_subnormal_uv_and_public_owner_canonical_checks_remain_live():
    negative = sphere(27,20,uv_scale=4,uv_offset=(-math.ldexp(1.,-149),.125,-.125))
    positive = replace(negative,uv_offset=(math.ldexp(1.,-149),.125,-.125))
    raw_negative, raw_positive = encoded(negative), encoded(positive)
    reference = prototype.evaluate(prototype.decode(raw_negative))
    assert reference[1][6] == 1
    with memo.Reuse(ROOT, IDENTITY) as reuse:
        a = prototype.decode(raw_negative,owner=10,ordinal=3)
        assert a.tables['Control'][0][1] == 0x80000001
        assert vertex_bytes(prototype.evaluate(a)) == vertex_bytes(reference)
        b = prototype.decode(raw_positive,owner=10,ordinal=3)
        assert b.tables['Control'][0][1] == 1
        assert prototype.evaluate(b)[1][6] == 0
        before = reuse.receipt()['boundaries']['prototype_evaluate']['hits']
        with pytest.raises(ValueError,match='foreign owner'):
            prototype.decode(encoded(negative,350),owner=10,ordinal=3)
        with pytest.raises(ValueError,match='foreign ordinal'):
            prototype.decode(raw_negative,owner=10,ordinal=2)
        bad = bytearray(raw_negative); bad[prototype.DATA_OFFSET+16] ^= 1
        with pytest.raises(ValueError,match='noncanonical'):
            prototype.decode(bytes(bad))
        # payload(negative,350) above legitimately evaluated once; public rejects never evaluate.
        assert reuse.receipt()['boundaries']['prototype_evaluate']['hits'] == before+1


def test_mutable_backing_and_malformed_rows_use_ordinary_uncached_behavior():
    tables = recipe.decode(parameter(payload(8)),static_group=True).tables
    mutable = {k:recipe.Rows(memoryview(bytearray(v.data)).toreadonly(),v.count,v.layout) for k,v in tables.items()}
    malformed = dict(tables)
    row = malformed['Scale']; malformed['Scale'] = replace(row,count=row.count+1)
    with pytest.raises(ValueError) as ordinary:
        recipe._validate_static_group(malformed)
    with memo.Reuse(ROOT, IDENTITY) as reuse:
        recipe._validate_static_group(tables); recipe._validate_static_group(tables)
        recipe._validate_static_group(mutable); recipe._validate_static_group(mutable)
        for _ in range(2):
            with pytest.raises(ValueError) as cached:
                recipe._validate_static_group(malformed)
            assert str(cached.value) == str(ordinary.value)
    counts = reuse.receipt()['boundaries']['static_group']
    assert counts == dict(calls=6,computations=3,hits=1,failures=2,bypasses=4,stored=1)


def test_nonordinary_row_layout_and_order_use_original_validation():
    tables = recipe.decode(parameter(payload(8)),static_group=True).tables
    changed = dict(tables); row=changed['Scale']
    changed['Scale']=replace(row,layout=struct.Struct('<03I'))
    reversed_tables=dict(reversed(list(tables.items())))
    # Both representations are valid inputs to the private arithmetic function,
    # but neither is the exact public Rows/directory construction admitted for reuse.
    recipe._validate_static_group(changed);recipe._validate_static_group(reversed_tables)
    with memo.Reuse(ROOT, IDENTITY) as reuse:
        for value in (changed,reversed_tables,changed,reversed_tables):
            recipe._validate_static_group(value)
    assert reuse.receipt()['boundaries']['static_group'] == dict(
        calls=4,computations=4,hits=0,failures=0,bypasses=4,stored=0)


def test_public_static_header_directory_and_fresh_owner_are_not_cached():
    raw = payload(8)
    with memo.Reuse(ROOT, IDENTITY) as reuse:
        a = recipe.decode(parameter(raw),static_group=True)
        b = recipe.decode(parameter(raw),static_group=True)
        assert a is not b and a.tables is not b.tables
        hits = reuse.receipt()['boundaries']['static_group']['hits']
        for offset, word, reason in ((16,0,'header'),(32,0,'directory bounds')):
            bad = bytearray(raw);struct.pack_into('<I',bad,offset,word)
            with pytest.raises(ValueError,match=reason):
                recipe.decode(parameter(bytes(bad)),static_group=True)
        assert reuse.receipt()['boundaries']['static_group']['hits'] == hits


def test_failed_calls_and_changed_successful_misses_are_not_stored(monkeypatch):
    g = group.assembly(assembly()); bad = deepcopy(g)
    bad['transform'] = (0.,0.,0.,*bad['transform'][3:])
    with pytest.raises(ValueError) as expected:
        group.checked_radius(bad)
    with memo.Reuse(ROOT, IDENTITY) as reuse:
        for _ in range(2):
            with pytest.raises(ValueError) as observed:
                group.checked_radius(bad)
            assert str(observed.value) == str(expected.value)
    assert reuse.receipt()['cache']['entries'] == 0
    assert reuse.receipt()['boundaries']['checked_radius']['failures'] == 2
    original = group.checked_radius
    def mutating(value):
        result = original(value)
        value['transform'] = (*value['transform'][:6],value['transform'][6]+.125,*value['transform'][7:])
        return result
    monkeypatch.setattr(group,'checked_radius',mutating)
    with memo.Reuse(ROOT, IDENTITY) as changed:
        group.checked_radius(g); group.checked_radius(g)
    assert changed.receipt()['boundaries']['checked_radius'] == dict(
        calls=2,computations=2,hits=0,failures=0,bypasses=2,stored=0)


def test_mutable_result_is_returned_unchanged_and_never_retained(monkeypatch):
    original=group.checked_radius
    def unsupported(value):
        return [original(value)]
    monkeypatch.setattr(group,'checked_radius',unsupported)
    g=group.assembly(assembly())
    with memo.Reuse(ROOT, IDENTITY) as reuse:
        first=group.checked_radius(g);second=group.checked_radius(g)
        assert type(first) is list and first == second and first is not second
    assert reuse.receipt()['boundaries']['checked_radius'] == dict(
        calls=2,computations=2,hits=0,failures=0,bypasses=2,stored=0)


def test_shared_entry_limit_and_oversize_inputs_bypass_without_changing_results():
    base = group.assembly(assembly())
    with memo.Reuse(ROOT, IDENTITY) as reuse:
        for i in range(33):
            g = deepcopy(base);g['transform'] = (*g['transform'][:6],i/128,*g['transform'][7:])
            group.checked_radius(g)
        # A hit is still allowed after the bounded cache is full.
        group.checked_radius(base)
        packet = prototype.decode(encoded(sphere()))
        prototype.evaluate(packet)
        assert len(reuse.cache) == 32 and memo.storage(reuse.cache) <= 32*1024*1024
    counts = reuse.receipt()['boundaries']
    assert counts['checked_radius']['stored'] == 32 and counts['checked_radius']['hits'] == 1
    assert counts['prototype_evaluate']['stored'] == 0 and counts['prototype_evaluate']['bypasses'] > 0
    large = dict(base,ignored=b'x'*(memo.MAX_BYTES+1))
    with memo.Reuse(ROOT, IDENTITY) as reuse:
        assert group.checked_radius(large) == group.checked_radius(base)
    assert reuse.receipt()['boundaries']['checked_radius']['bypasses'] == 1


def test_isolated_contexts_and_nonnesting_restore_original_callables():
    original = group.checked_radius; g=group.assembly(assembly())
    with memo.Reuse(ROOT, IDENTITY) as first:
        group.checked_radius(g)
        with pytest.raises(ValueError,match='nested'):
            with memo.Reuse(ROOT, IDENTITY):
                pass
        group.checked_radius(g)
    assert group.checked_radius is original
    with memo.Reuse(ROOT, IDENTITY) as second:
        group.checked_radius(g)
    assert first.receipt()['boundaries']['checked_radius']['hits'] == 1
    assert second.receipt()['boundaries']['checked_radius']['hits'] == 0
    assert group.checked_radius is original


@pytest.mark.parametrize('which',['wrapper-code','unsupported-default','dependency'])
def test_same_object_code_default_and_arithmetic_dependency_drift_are_faults(which,monkeypatch):
    g=group.assembly(assembly()); original=group.checked_radius
    defaults=original.__defaults__
    try:
        if which == 'unsupported-default':
            original.__defaults__=(object(),)
        with pytest.raises(ValueError,match='changed') as first:
            with memo.Reuse(ROOT, IDENTITY) as reuse:
                group.checked_radius(g)
                if which == 'wrapper-code':
                    wrapper=group.checked_radius
                    wrapper.__code__=wrapper.__code__.replace(co_name='tampered')
                elif which == 'unsupported-default':
                    original.__defaults__=(object(),)
                else:
                    monkeypatch.setattr(recipe,'_stage',lambda x:x)
                # Exit must detect even a wrapper mutated without another callback.
        assert reuse.receipt()['reason'] == str(first.value)
        assert 'inactive' not in reuse.receipt()['reason']
        assert group.checked_radius is original
    finally:
        original.__defaults__=defaults


def test_foreign_thread_cannot_hit_and_primary_fault_survives_exit():
    g=group.assembly(assembly()); failures=[]
    def foreign():
        try: group.checked_radius(g)
        except ValueError as exc: failures.append(str(exc))
    with pytest.raises(ValueError,match='foreign process/thread') as first:
        with memo.Reuse(ROOT, IDENTITY) as reuse:
            group.checked_radius(g)
            thread=threading.Thread(target=foreign);thread.start();thread.join(2)
            assert not thread.is_alive() and len(failures)==1
    assert reuse.receipt()['reason'] == failures[0] == str(first.value)
    assert reuse.receipt()['boundaries']['checked_radius']['hits'] == 0


@pytest.mark.skipif(not hasattr(os,'fork'),reason='actual fork custody is a Linux boundary')
def test_inherited_cache_in_foreign_process_cannot_hit():
    g=group.assembly(assembly())
    with memo.Reuse(ROOT, IDENTITY) as reuse:
        group.checked_radius(g);read,write=os.pipe();child=os.fork()
        if child == 0:
            os.close(read)
            try: group.checked_radius(g);text=b'UNEXPECTED HIT'
            except ValueError as exc: text=str(exc).encode()
            os.write(write,text);os.close(write);os._exit(0)
        os.close(write)
        try:
            ready,_,_=select.select([read],[],[],3)
            assert ready,'owned fork custody control exceeded 3 seconds'
            assert b'foreign process/thread' in os.read(read,4096)
        finally:
            os.close(read)
            if not ready:os.kill(child,signal.SIGKILL)
            os.waitpid(child,0)
        group.checked_radius(g)
    assert reuse.receipt()['boundaries']['checked_radius']['hits'] == 1


def test_file_closure_and_receipt_poison_reject(tmp_path,monkeypatch):
    original=Path.read_bytes; target=(ROOT/memo.CLOSURE[0]).resolve()
    with pytest.raises(ValueError,match='file closure changed'):
        with memo.Reuse(ROOT, IDENTITY) as changed:
            def poisoned(path):
                data=original(path)
                return data+b'\n' if path.resolve()==target else data
            monkeypatch.setattr(Path,'read_bytes',poisoned)
    monkeypatch.undo()
    with memo.Reuse(ROOT, IDENTITY) as good:
        group.checked_radius(group.assembly(assembly()))
    original_record=good.receipt(); sources=memo.files(ROOT)
    for mode in ('identity','closure','count','arithmetic','bytes','active'):
        row=deepcopy(original_record)
        if mode=='identity':row['identity']['source_sha']='b'*40
        elif mode=='closure':row['closure'][memo.CLOSURE[0]]='0'*64
        elif mode=='count':row['boundaries']['checked_radius']['hits']+=1
        elif mode=='arithmetic':row['arithmetic']['values']['binary32_narrow'][0]=0
        elif mode=='bytes':row['cache']['peak_bytes']=memo.MAX_BYTES+1
        else:row['status']='active'
        with pytest.raises(ValueError):memo.check_receipt(row,IDENTITY,sources)


@pytest.fixture(scope='module')
def modes(tmp_path_factory):
    if platform.machine().lower() not in ('amd64','x86_64','x64','i386','i686'):
        pytest.skip('MXCSR controls require x86')
    folder=tmp_path_factory.mktemp('numeric-mode'); source=folder/'mode.cpp'
    source.write_text('''#include <xmmintrin.h>
#if defined(_WIN32)
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C"
#endif
API unsigned get_mode() { return _mm_getcsr(); }
API void set_mode(unsigned value) { _mm_setcsr(value); }
''')
    if os.name=='nt':
        compiler=shutil.which('clang-cl') or shutil.which('cl');assert compiler
        library=folder/'mode.dll';args=[compiler,'/nologo','/LD',str(source),'/Fe:'+str(library)]
        import runner_budget
        owner=runner_budget.OwnedBuilds(30,30,30,5); family=owner.family()
        owner.call('numeric-mode-control',family,args,cwd=folder,env=dict(os.environ),phase='build')
    else:
        compiler=shutil.which('c++') or shutil.which('g++') or shutil.which('clang++');assert compiler
        library=folder/'mode.so';args=[compiler,'-shared','-fPIC',str(source),'-o',str(library)]
        from linux_owned import LinuxOwner,Command
        LinuxOwner(30,5).run([Command('numeric-mode-control',args,folder,dict(os.environ),30)],workers=1)
    control=ctypes.CDLL(str(library));control.get_mode.restype=ctypes.c_uint
    control.set_mode.argtypes=[ctypes.c_uint]
    return control


@pytest.mark.parametrize('mode',[0x2000,0x4000,0x6000,0x40,0x8000,0x8040])
def test_actual_rounding_ftz_and_daz_drift_reject_before_a_hit_and_preserve_fault(modes,mode):
    baseline=modes.get_mode(); g=group.assembly(assembly())
    try:
        modes.set_mode(baseline & ~0xe040)
        assert memo.arithmetic()==memo.expected_arithmetic()
        with pytest.raises(ValueError,match='runtime arithmetic mode changed') as first:
            with memo.Reuse(ROOT, IDENTITY) as reuse:
                group.checked_radius(g)
                try:
                    modes.set_mode((baseline & ~0xe040)|mode)
                    group.checked_radius(g)
                finally:
                    modes.set_mode(baseline & ~0xe040)
        assert reuse.receipt()['reason'] == str(first.value)
        assert reuse.receipt()['boundaries']['checked_radius']['hits'] == 0
    finally:
        modes.set_mode(baseline)


def test_nondefault_arithmetic_is_rejected_on_entry_before_patching(modes):
    baseline=modes.get_mode();original=group.checked_radius
    try:
        modes.set_mode((baseline & ~0xe040)|0x2000)
        with pytest.raises(ValueError,match='runtime arithmetic mode changed'):
            with memo.Reuse(ROOT, IDENTITY):
                pytest.fail('nondefault arithmetic entered the cache context')
        assert group.checked_radius is original and memo._ACTIVE is None
    finally:
        modes.set_mode(baseline)


def test_arithmetic_drift_during_original_miss_never_populates(modes,monkeypatch):
    baseline=modes.get_mode();original=group.checked_radius
    def changing(value):
        result=original(value)
        modes.set_mode((baseline & ~0xe040)|0x8000)
        return result
    monkeypatch.setattr(group,'checked_radius',changing)
    g=group.assembly(assembly())
    try:
        modes.set_mode(baseline & ~0xe040)
        with pytest.raises(ValueError,match='runtime arithmetic mode changed') as fault:
            with memo.Reuse(ROOT, IDENTITY) as reuse:
                try:group.checked_radius(g)
                finally:modes.set_mode(baseline & ~0xe040)
        assert reuse.receipt()['reason'] == str(fault.value)
        assert reuse.receipt()['cache']['entries'] == 0
        assert reuse.receipt()['boundaries']['checked_radius']['computations'] == 1
    finally:
        modes.set_mode(baseline)
