"""Disposable, process-owned reuse of three unchanged numeric validators.

Public admission and packet construction are never cached. The independent
receiver does not enter this context. This module owns only exact byte keys
and packed immutable numeric results; it never retains an input graph/table.
"""
from __future__ import annotations

import builtins
from hashlib import sha256
import inspect
import json
import math
import os
from pathlib import Path
import struct
import sys
import threading
import types

import nw06_static_group as group
import nw06_retained_prototype as prototype
import nwp_retained_geometry_recipe as recipe

MAX_ENTRIES, MAX_BYTES = 32, 32*1024*1024
BOUNDARIES = ('checked_radius', 'prototype_evaluate', 'static_group')
CLOSURE = tuple('tools/'+name+'.py' for name in (
    'nw06_static_group', 'nw06_static_retained', 'nw06_retained_prototype',
    'nw06_retained_geometry_recipe', 'nw06_retained_geometry_wire',
    'nw06_retained_mesh', 'nw06_raster_mesh', 'nw06_raster', 'nw06_retained',
    'nw06_retained_contract', 'nw06_retained_layout', 'nwp_retained_geometry_recipe',
    'nwp_raster')) + ('tools/ci/pr_focused/ordered_surfaces_validation_memo.py',)
_ACTIVE = None
_LOCK = threading.Lock()
_D, _Q, _F, _I = (struct.Struct(x) for x in ('<d', '<Q', '<f', '<I'))
_SPEC, _ROWS = prototype.PrototypeSpec, recipe.Rows


def need(condition, reason):
    if not condition:
        raise ValueError('ordered numeric reuse: '+reason)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def expected_arithmetic():
    return dict(binary64_addsub=[0x3ff0000000000000, 0x3ff0000000000001,
        0xbff0000000000000, 0xbff0000000000001, 0x3ff0000000000000, 0xbff0000000000000],
        binary64_multiply=[0x3ff0000000000002, 0x0008000000000000, 0x8008000000000000],
        binary64_input=[0x0010000000000000, 0x8010000000000000],
        binary32_narrow=[0x3f800000, 0x3f800001, 0xbf800000, 0xbf800001,
                         0x3f800000, 0x3f800002, 1, 0x80000001, 0x80000000],
        binary32_widen=[0x36a0000000000000, 0xb6a0000000000000, 0x8000000000000000])


def arithmetic():
    """Use runtime values, not constant-foldable expressions or mode writes."""
    f = lambda word: _D.unpack(_Q.pack(word))[0]
    bits = lambda value: _Q.unpack(_D.pack(value))[0]
    one, minus, quarter, three, adjacent = map(f, (0x3ff0000000000000,
        0xbff0000000000000, 0x3c90000000000000, 0x3ca8000000000000, 0x3ff0000000000001))
    normal, negative, half, sub, nsub, two = map(f, (0x0010000000000000,
        0x8010000000000000, 0x3fe0000000000000, 0x0008000000000000,
        0x8008000000000000, 0x4000000000000000))
    narrow = (0x3ff0000008000000, 0x3ff0000018000000, 0xbff0000008000000,
        0xbff0000018000000, 0x3ff0000010000000, 0x3ff0000030000000,
        0x36a0000000000000, 0xb6a0000000000000, 0x8000000000000000)
    return dict(binary64_addsub=list(map(bits, (one+quarter, one+three, minus-quarter,
        minus-three, one-quarter, minus+quarter))),
        binary64_multiply=list(map(bits, (adjacent*adjacent, normal*half, negative*half))),
        binary64_input=list(map(bits, (sub*two, nsub*two))),
        binary32_narrow=[_I.unpack(_F.pack(f(word)))[0] for word in narrow],
        binary32_widen=[bits(_F.unpack(_I.pack(word))[0]) for word in (1, 0x80000001, 0x80000000)])


class Unsupported(Exception):
    pass


class Snapshot:
    """Typed, ordered, length-delimited full inputs; no digest-only key."""
    def __init__(self, *, prototype_tables=None):
        self.data = bytearray()
        self.active = set()
        self.prototype_tables = prototype_tables

    def add(self, raw):
        if len(self.data)+len(raw) > MAX_BYTES:
            raise Unsupported()
        self.data.extend(raw)

    def size(self, count):
        if not 0 <= count <= MAX_BYTES:
            raise Unsupported()
        self.add(_Q.pack(count))

    def prototype_rows(self, rows, depth):
        # A table row and its words consume two levels in the generic encoding.
        if (depth > 62 or type(rows) is not tuple or not 0 < len(rows) <= 16_384
                or type(rows[0]) is not tuple or not 1 <= len(rows[0]) <= 4):
            return False
        width = len(rows[0])
        words = []
        for row in rows:
            if (type(row) is not tuple or len(row) != width
                    or any(type(word) is not int or not 0 <= word <= 0xffffffff for word in row)):
                return False
            words.extend(row)
        self.add(b'w')
        self.size(len(rows))
        self.size(width)
        if len(self.data) + _I.size*len(words) > MAX_BYTES:
            raise Unsupported()
        self.add(struct.pack(f'<{len(words)}I', *words))
        return True

    def value(self, value, depth=0):
        if depth > 64:
            raise Unsupported()
        kind = type(value)
        if value is None:
            self.add(b'n')
        elif kind is bool:
            self.add(b't' if value else b'f')
        elif kind is int:
            width = max(1, (value.bit_length()+8)//8)
            if width > 64:
                raise Unsupported()
            self.add(b'i'); self.size(width); self.add(value.to_bytes(width, 'little', signed=True))
        elif kind is float:
            self.add(b'd'); self.add(_D.pack(value))
        elif kind in (bytes, str):
            raw = value if kind is bytes else value.encode('utf-8')
            self.add(b'b' if kind is bytes else b's'); self.size(len(raw)); self.add(raw)
        elif kind is _SPEC:
            self.add(b'p')
            self.value((value.kind, value.levels, value.sectors, value.stacks,
                        value.uv_scale, value.uv_offset), depth+1)
        elif kind is _ROWS:
            data, count, layout = value.data, value.count, value.layout
            if (type(data) is not memoryview or type(data.obj) is not bytes or not data.readonly
                    or not data.c_contiguous or data.ndim != 1 or data.itemsize != 1 or data.format != 'B'
                    or type(count) is not int or count < 0 or type(layout) is not struct.Struct
                    or layout.size <= 0 or data.nbytes != count*layout.size
                    or data.shape != (data.nbytes,) or data.strides != (1,)):
                raise Unsupported()
            self.add(b'r'); self.value((count, layout.format, layout.size), depth+1)
            self.size(data.nbytes); self.add(data)
        elif kind in (tuple, list, dict):
            ident = id(value)
            if ident in self.active:
                raise Unsupported()
            self.active.add(ident)
            try:
                self.add({tuple:b'(', list:b'[', dict:b'{'}[kind]); self.size(len(value))
                for item in (value.items() if kind is dict else value):
                    if kind is dict:
                        self.value(item[0], depth+1)
                        if value is not self.prototype_tables or not self.prototype_rows(item[1], depth+1):
                            self.value(item[1], depth+1)
                    else:
                        self.value(item, depth+1)
            finally:
                self.active.remove(ident)
        else:
            raise Unsupported()


def snapshot(value, *, prototype_tables=None):
    try:
        builder = Snapshot(prototype_tables=prototype_tables); builder.value(value)
        return bytes(builder.data)
    except (Unsupported, UnicodeError, RecursionError, OverflowError, ValueError, TypeError, AttributeError, struct.error):
        return None


def pack_result(name, result):
    if name == 'static_group':
        return b'' if result is None else None
    if name == 'checked_radius':
        return _D.pack(result) if type(result) is float and math.isfinite(result) else None
    if (type(result) is not tuple or len(result) > (MAX_BYTES-8)//64
            or any(type(row) is not tuple or len(row) != 8 or
                   any(type(x) is not float or not math.isfinite(x) for x in row) for row in result)):
        return None
    return _Q.pack(len(result))+b''.join(struct.pack('<8d', *row) for row in result)


def unpack_result(name, data):
    if name == 'static_group':
        return None
    if name == 'checked_radius':
        return _D.unpack(data)[0]
    count = _Q.unpack_from(data)[0]
    return tuple(struct.unpack_from('<8d', data, 8+64*i) for i in range(count))


def storage(cache):
    seen = set(); result = sys.getsizeof(cache)
    for pair in cache.items():
        for value in pair:
            if id(value) not in seen:
                seen.add(id(value)); result += sys.getsizeof(value)
    return result


def files(root):
    result = {}
    for name in CLOSURE:
        path = root/name
        need(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root),
             'source/helper closure is missing or aliased: '+name)
        result[name] = sha256(path.read_bytes()).hexdigest()
    return result


def loaded_sources(root):
    result = []
    for path in CLOSURE:
        name = Path(path).stem
        module = sys.modules.get(name)
        need(module is not None and Path(module.__file__).resolve() == root/path,
             'loaded helper belongs to a different source tree: '+name)
        result.append((name, module, module.__file__))
    return result


class Dependencies:
    """Bind reachable functions, code/defaults, globals, module attributes and methods."""
    def __init__(self, targets):
        self.bindings, self.functions, self.values, self.seen = [], [], [], set()
        self.labels = set()
        for owner, name in targets:
            self.bind(owner.__dict__, name, owner.__name__+'.'+name)
        for cls in (_ROWS, _SPEC, Snapshot, Reuse):
            self.visit(cls)
        for name in ('arithmetic', 'snapshot', 'pack_result', 'unpack_result', 'storage', 'files', 'loaded_sources'):
            self.bind(globals(), name, __name__+'.'+name)

    def bind(self, owner, name, label):
        if name not in owner:
            return
        value = owner[name]
        if (id(owner), name) not in self.seen:
            self.seen.add((id(owner), name)); self.bindings.append([owner, name, value])
            self.labels.add(label)
            self.visit(value)

    def visit(self, value):
        token = ('value', id(value))
        if token in self.seen:
            return
        self.seen.add(token)
        if type(value) is types.FunctionType:
            closure = tuple((cell, cell.cell_contents, snapshot(cell.cell_contents))
                            for cell in (value.__closure__ or ()))
            self.functions.append((value, value.__code__, value.__defaults__, value.__kwdefaults__,
                snapshot(value.__defaults__), snapshot(value.__kwdefaults__), closure))
            for _, item, _ in closure:
                self.visit(item)
            codes = [value.__code__]; names = set()
            while codes:
                code = codes.pop(); names.update(code.co_names)
                codes.extend(x for x in code.co_consts if type(x) is types.CodeType)
            for name in names:
                owner = value.__globals__ if name in value.__globals__ else builtins.__dict__
                if name in owner:
                    item = owner[name]
                    self.bind(owner, name, value.__module__+':'+name)
                    if type(item) is types.ModuleType:
                        for attribute in names:
                            if attribute in item.__dict__:
                                self.bind(item.__dict__, attribute, item.__name__+'.'+attribute)
        elif isinstance(value, type) and value.__module__.startswith(('nw', 'ordered_surfaces_validation')):
            for name, item in value.__dict__.items():
                if type(item) is types.FunctionType:
                    # A mappingproxy remains live and detects replacement of class methods.
                    self.bind(value.__dict__, name, value.__module__+'.'+value.__name__+'.'+name)
        elif hasattr(value, '__wrapped__') and callable(value):
            self.bind(value.__dict__, '__wrapped__', type(value).__name__+'.__wrapped__')
        elif type(value) is struct.Struct:
            self.values.append((value, ('struct', value.format, value.size)))
        elif type(value) in (dict, list):
            raw = snapshot(value)
            if raw is not None:
                self.values.append((value, ('value', raw)))

    def redirected(self, owner, name, wrapper):
        for binding in self.bindings:
            if binding[0] is owner.__dict__ and binding[1] == name:
                binding[2] = wrapper
        self.visit(wrapper)

    def check(self):
        need(all(owner.get(name) is value for owner, name, value in self.bindings), 'callable/arithmetic dependency changed')
        need(all(fn.__code__ is code and fn.__defaults__ is defaults and fn.__kwdefaults__ is kw and
                 snapshot(defaults) == default_raw and snapshot(kw) == kw_raw and
                 all(cell.cell_contents is item and snapshot(item) == raw for cell,item,raw in closure)
                 for fn, code, defaults, kw, default_raw, kw_raw, closure in self.functions),
             'function code/defaults/closure changed')
        for value, expected in self.values:
            actual = ('struct', value.format, value.size) if type(value) is struct.Struct else ('value', snapshot(value))
            need(actual == expected, 'arithmetic data dependency changed')


class Reuse:
    def __init__(self, root, identity):
        need(type(identity) is dict, 'focused identity must be a dict')
        self.root = Path(root).resolve()
        self.identity = canonical(identity)
        self.pid, self.thread = os.getpid(), threading.get_ident()
        self.status, self.reason, self.secondary = 'new', None, []
        self.cache, self.peak, self.final_cache = {}, sys.getsizeof({}), None
        self.counts = {name:dict(calls=0, computations=0, hits=0, failures=0, bypasses=0, stored=0)
                       for name in BOUNDARIES}
        self.probes, self.source, self.dependencies, self.originals = 0, {}, None, []
        self.loaded = []
        self.probe_value = expected_arithmetic()
        self.targets = ((group, 'checked_radius'), (prototype, '_evaluate'), (recipe, '_validate_static_group'))

    def failed(self, exc):
        reason = str(exc)
        if self.reason is None:
            self.reason = reason
        elif self.reason != reason:
            self.secondary.append(reason)
        self.status = 'failed'

    def check(self):
        need(os.getpid() == self.pid and threading.get_ident() == self.thread, 'foreign process/thread')
        need(_ACTIVE is self, 'foreign active scope')
        need(all(sys.modules.get(name) is module and module.__file__ == filename
                 for name,module,filename in self.loaded), 'loaded source module changed')
        if self.dependencies is not None:
            self.dependencies.check()
        self.probes += 1
        need(arithmetic() == self.probe_value, 'runtime arithmetic mode changed')

    def guard(self):
        try:
            need(self.status == 'active', self.reason or 'inactive scope')
            self.check()
        except BaseException as exc:
            self.failed(exc)
            raise

    def __enter__(self):
        global _ACTIVE
        with _LOCK:
            need(self.status == 'new' and _ACTIVE is None, 'nested or reused scope')
            need(os.getpid() == self.pid and threading.get_ident() == self.thread, 'foreign creator')
            _ACTIVE = self; self.status = 'active'
            try:
                self.source = files(self.root)
                self.loaded = loaded_sources(self.root)
                self.guard()
                self.dependencies = Dependencies(self.targets)
                for name, (module, attribute) in zip(BOUNDARIES, self.targets, strict=True):
                    original = getattr(module, attribute)
                    wrapper = self.wrapper(name, original)
                    self.originals.append((module, attribute, original))
                    setattr(module, attribute, wrapper)
                    self.dependencies.redirected(module, attribute, wrapper)
                self.guard()
                return self
            except BaseException:
                self.restore(); self.status = 'failed'; _ACTIVE = None
                raise

    def wrapper(self, name, original):
        signature = inspect.signature(original)
        def call(*args, **kwargs):
            count = self.counts[name]; count['calls'] += 1
            self.guard()
            try:
                bound = signature.bind(*args, **kwargs)
                values = tuple(bound.arguments.values())
                prototype_tables = values[1] if name == 'prototype_evaluate' and len(values) == 3 else None
                key = snapshot((name, values), prototype_tables=prototype_tables)
                if key is not None and name == 'static_group':
                    tables, = values
                    sections = recipe.wire.SECTIONS[recipe.wire.STATIC_GROUP]
                    if (type(tables) is not dict or tuple(tables) != tuple(x[0] for x in sections) or
                            any(type(tables[k]) is not _ROWS or type(tables[k].layout) is not struct.Struct or
                                tables[k].layout.format != f'<{width}I' for k,_,width in sections)):
                        key = None
            except TypeError:
                key = None
            if key is not None and key in self.cache:
                count['hits'] += 1
                return unpack_result(name, self.cache[key])
            try:
                result = original(*args, **kwargs)
            except BaseException:
                count['failures'] += 1
                if key is None:
                    count['bypasses'] += 1
                self.guard()
                raise
            count['computations'] += 1
            self.guard()
            current = snapshot((name, values), prototype_tables=prototype_tables) if key is not None else None
            packed = pack_result(name, result) if key is not None and current == key else None
            if key is not None and current == key and packed is not None and len(self.cache) < MAX_ENTRIES:
                candidate = dict(self.cache); candidate[key] = packed
                used = storage(candidate)
                if used <= MAX_BYTES:
                    self.cache = candidate; self.peak = max(self.peak, used); count['stored'] += 1
                    return result
            count['bypasses'] += 1
            return result
        return call

    def restore(self):
        for module, attribute, original in reversed(self.originals):
            setattr(module, attribute, original)

    def cache_record(self):
        charged = {name:0 for name in BOUNDARIES}; seen = set()
        for key, value in self.cache.items():
            length = _Q.unpack_from(key, 10)[0]
            name = key[18:18+length].decode()
            for item in (key, value):
                if id(item) not in seen:
                    seen.add(id(item)); charged[name] += sys.getsizeof(item)
        return dict(entries=len(self.cache), retained_bytes=storage(self.cache), peak_bytes=self.peak,
                    dictionary_bytes=sys.getsizeof(self.cache), boundary_bytes=charged)

    def __exit__(self, kind, value, traceback):
        global _ACTIVE
        first_body = self.reason is None and kind is not None
        if kind is not None:
            self.failed(value)
        try:
            for check in (self.check, lambda: need(files(self.root) == self.source,
                                                 'source/helper file closure changed')):
                try:
                    check()
                except BaseException as exc:
                    self.failed(exc)
            if self.reason is None:
                self.status = 'closed'
        finally:
            self.final_cache = self.cache_record()
            self.cache.clear()
            self.restore()
            if _ACTIVE is self:
                _ACTIVE = None
        if self.reason is not None and not first_body:
            if kind is None or str(value) != self.reason:
                raise ValueError(self.reason) from value
        return False

    def receipt(self):
        if self.status == 'active':
            self.guard()
        return dict(version=1, status=self.status, reason=self.reason, secondary_errors=list(self.secondary),
            identity=json.loads(self.identity),
            creator=dict(pid=self.pid, thread=self.thread), limits=dict(entries=MAX_ENTRIES, bytes=MAX_BYTES),
            cache=dict(self.final_cache or self.cache_record(), released=self.status in ('closed', 'failed')),
            boundaries=json.loads(canonical(self.counts)), arithmetic=dict(checks=self.probes,
                values=json.loads(canonical(self.probe_value)), probe_sha256=sha256(canonical(self.probe_value)).hexdigest()),
            closure=dict(self.source), closure_sha256=sha256(canonical(self.source)).hexdigest(),
            dependency_sha256=sha256(canonical(sorted(self.dependencies.labels) if self.dependencies else [])).hexdigest())


def check_receipt(record, identity, sources):
    """Pure receipt check against independently admitted Windows source hashes."""
    need(type(record) is dict and set(record) == {'version','status','reason','secondary_errors','identity','creator','limits',
        'cache','boundaries','arithmetic','closure','closure_sha256','dependency_sha256'}, 'receipt fields')
    need(record['version'] == 1 and record['status'] == 'closed' and record['reason'] is None and record['secondary_errors'] == []
         and record['identity'] == identity, 'unclosed or foreign receipt')
    need(record['limits'] == dict(entries=MAX_ENTRIES, bytes=MAX_BYTES), 'receipt limits')
    creator = record['creator']; cache = record['cache']
    need(type(creator) is dict and set(creator) == {'pid','thread'} and
         all(type(x) is int and x > 0 for x in creator.values()), 'creator custody')
    need(type(cache) is dict and set(cache) == {'entries','retained_bytes','peak_bytes','released',
                                             'dictionary_bytes','boundary_bytes'} and
         cache['released'] is True and type(cache['entries']) is int and 0 <= cache['entries'] <= MAX_ENTRIES and
         all(type(cache[k]) is int for k in ('retained_bytes','peak_bytes')) and
         0 <= cache['retained_bytes'] <= cache['peak_bytes'] <= MAX_BYTES, 'retained storage')
    need(type(cache['dictionary_bytes']) is int and cache['dictionary_bytes'] > 0 and
         type(cache['boundary_bytes']) is dict and set(cache['boundary_bytes']) == set(BOUNDARIES) and
         all(type(x) is int and x >= 0 for x in cache['boundary_bytes'].values()) and
         cache['dictionary_bytes']+sum(cache['boundary_bytes'].values()) == cache['retained_bytes'],
         'per-boundary retained storage')
    rows = record['boundaries']
    need(type(rows) is dict and set(rows) == set(BOUNDARIES), 'boundary inventory')
    stored = calls = 0
    for value in rows.values():
        need(type(value) is dict and set(value) == {'calls','computations','hits','failures','bypasses','stored'}
             and all(type(x) is int and x >= 0 for x in value.values()) and
             value['calls'] == value['computations']+value['hits']+value['failures'] and
             value['stored'] <= value['computations'] and value['bypasses'] <= value['computations']+value['failures'],
             'boundary counters')
        stored += value['stored']; calls += value['calls']
    need(stored == cache['entries'], 'stored entry inventory')
    expected = expected_arithmetic(); arithmetic_record = record['arithmetic']
    need(type(arithmetic_record) is dict and set(arithmetic_record) == {'checks','values','probe_sha256'} and
         arithmetic_record['values'] == expected and type(arithmetic_record['checks']) is int and
         arithmetic_record['checks'] >= calls+3 and
         arithmetic_record['probe_sha256'] == sha256(canonical(expected)).hexdigest(), 'arithmetic probes')
    closure = record['closure']
    need(type(closure) is dict and set(closure) == set(CLOSURE) and
         all(type(v) is str and len(v) == 64 and all(c in '0123456789abcdef' for c in v) and sources.get(k) == v
             for k,v in closure.items()) and record['closure_sha256'] == sha256(canonical(closure)).hexdigest(),
         'source/helper closure does not match native source custody')
    need(type(record['dependency_sha256']) is str and len(record['dependency_sha256']) == 64 and
         all(c in '0123456789abcdef' for c in record['dependency_sha256']), 'dependency identity')
    return record
