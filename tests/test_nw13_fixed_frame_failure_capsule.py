"""Portable-only controls for the later fixed-frame failure capsule."""
import copy
import io
import json
import random
import struct
import sys
import warnings
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from nw13 import fixed_frame_failure_capsule as c
import nw13_artifact_measure as producer
from nw13_artifact_measure import _compare_pixels as stock

N=48*27
def solid(rgb):
    return struct.pack('<4f',*rgb,1.)*N
def delta(raw,idx,val):
    return raw[:4*idx]+struct.pack('<f',val)+raw[4*idx+4:]
def ext(a,b):
    s=lambda name:c.sha(name.encode())
    arms=[dict(role=r,frame=c.sha(f),pe=s(r+'-pe'),nwp=s('nwp'),dxil=s(r+'-dxil'),
               launch=s(r+'-launch'),fence=4,retired=True,adapter='unknown',driver='unknown')
          for r,f in zip(c.ORIGINAL_ROLES,[a,b])]
    return dict(repo='Bateriusz/nodewerk',event='pull_request',comparator=c.COMPARATOR,
                tolerance={'max_abs_channel_error': .02, 'rmse': .01},revision='1'*40,tree='2'*40,
                plan=s('plan'),toolchain=s('toolchain'),graph=s('graph'),run=1,attempt=1,job=8,step=23,
                cue=0,tick=148800,local_tick=4800,extent=[48,27],cause=c.CAUSE,exit=1,arms=arms)
def stock_row(a, b):
    # Small synthetic row. The end-to-end control below consumes an unchanged stock row.
    stats = stock(c.words(b), c.words(a), {'max_abs_channel_error': .02, 'rmse': .01})
    return dict(tick=148800, action_tick=4800, direction=1, frozen=False, generation=0,
                reference='matched_common_gpu', file='tick-148800.rgba32f',
                sha256=producer._sha256(b), shot='rings', **stats)


def rejects(label,fn,*args):
    try:fn(*args)
    except ValueError:return
    else:raise AssertionError(label+' accepted')
def archive(entries,compression=zipfile.ZIP_STORED,comment=b''):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',compression=compression) as z:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            for name,data in entries:z.writestr(name.decode(),data)
        z.comment=comment
    return buf.getvalue()

zero=solid([0,0,0]);one=delta(zero,0,.03);A=zero;B=one
E=ext(A,B);R=stock_row(A,B)


@pytest.fixture
def raw():
    if not c._runtime_supported():
        pytest.skip('stock comparator replay is defined for CPython 3.12')
    return c.seal(A, B, E, R)


def test_canonical_max_envelope_and_zip_reader(raw):
    assert c.verify(raw,E,R)==c.metric(A,B) and c.open_members(raw)[:2]==[A,B]
    assert R['image_max_abs_error']>.02 and R['image_rmse']<.01 and not R['image_within_tolerance']
    Z=c.seal_members(A,B,b'x'*8192)
    assert len(Z)==49990 and c.ZIP_OVERHEAD==326
    assert len(Z)==c.MAX_TOTAL<=50000 and c.open_members(Z)==[A,B,b'x'*8192]
    rejects('maximum raw framing is not semantic metadata',c.verify,Z,E,R)
    rejects('metadata 8193',c.seal_members,A,B,b'x'*8193)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert z.testzip() is None and [x.filename.encode() for x in z.infolist()]==list(c.NAMES)
        assert all(not x.flag_bits and not x.extra and not x.comment and x.compress_type==zipfile.ZIP_STORED for x in z.infolist())


def test_reject_noncanonical_archive_and_arm_swaps(raw):
    entries=list(zip(c.NAMES,c.open_members(raw)))
    for label,zipbytes in [('duplicate',archive(entries+[entries[0]])),('trailing',raw+b'q'),('truncated',raw[:-1]),
        ('unexpected',archive(entries[:-1]+[(b'elsewhere',entries[-1][1])])),('wrong order',archive(entries[::-1])),
        ('deflate',archive(entries,zipfile.ZIP_DEFLATED)),('archive comment',archive(entries,comment=b'x')),
        ('cross namespace',archive([(n.replace(b'later/',b'first/'),v) for n,v in entries])),
        ('unexpected prefix',b'zip'+raw),('cross arm bytes transplant',c.seal_members(B,A,entries[-1][1])),
        ('wrong external arm/row but internally consistent',c.seal(B,A,ext(B,A),stock_row(B,A)))]:
        rejects(label,c.verify,zipbytes,E,R)
    for label,offset in [('local flags',6),('local CRC',14),('central flags',raw.index(b'PK\x01\x02')+8),
     ('central member offset',raw.index(b'PK\x01\x02')+42),('EOCD count',len(raw)-12),('data byte',45)]:
        wrong=bytearray(raw);wrong[offset]^=1
        rejects(label,c.verify,bytes(wrong),E,R)


def test_reject_wrong_external_identity_and_original_row(raw):
    for k,val in [('run',2),('attempt',2),('step',25),('job',9),('tree','a'*40),('revision','b'*40),
     ('graph','c'*64),('tick',148801),('local_tick',2),('cue',3),('extent',[27,48]),('cause','nw156.first-independent-A/B'),
     ('exit',0),('plan','0'*64)]:
        other=copy.deepcopy(E);other[k]=val
        rejects('wrong external '+k,c.verify,raw,other,R)
    for k,val in [('role','first/b'),('frame','1'*64),('pe','0'*64),('nwp','e'*64),('dxil','c'*64),
      ('retired',False),('fence',7),('launch','7'*64),('adapter','f'*64),('driver','e'*64)]:
        other=copy.deepcopy(E);other['arms'][1][k]=val
        rejects('wrong external optional arm '+k,c.verify,raw,other,R)
    for k,val in [('image_max_abs_error',.03),('image_rmse',0.0),('image_within_tolerance',True),
        ('reference','graph_cpu_oracle'),('tick',148801),('file','tick-1.rgba32f'),('sha256','0'*64),
        ('shot','different'),('action_tick',11),('frozen',True),('direction',-1)]:
        other=dict(R);other[k]=val;rejects('wrong external row '+k,c.verify,raw,E,other)


def test_role_namespace_finite_opaque_and_non_failure(raw):
    # Metadata bytes cannot specify what to authenticate, even if equivalent JSON.
    entries=list(zip(c.NAMES,c.open_members(raw)))
    for label,m in [('extra JSON whitespace',entries[-1][1]+b' '),('duplicate key',b'{"binding":null,'+entries[-1][1][1:]),
     ('first predicate mislabeled',entries[-1][1].replace(b'nw155.later',b'nw156.first'))]:
        rejects(label,c.verify,c.seal_members(A,B,m),E,R)
    for label,altered in [('finite ULP',delta(A,0,2**-149)),('signed zero',delta(A,0,-0.)),('equal',A)]:
        assert A!=altered if label!='equal' else A==altered
        assert c.metric(A,altered)['pass']
        rejects('no later failure for '+label,c.seal,A,altered,ext(A,altered),stock_row(A,altered))
    for label,field in [('nonfinite',float('nan')),('infinity',float('inf'))]:
        rejects(label,c.metric,A,delta(A,0,field))
    rejects('invalid alpha',c.metric,A,delta(A,3,.75))
    rejects('wrong frame extent',c.metric,A,B[:-4])


def test_stock_ordered_rgba_comparator_agrees(raw):
    rng=random.Random(155);frames=[A,B,solid([.013]*3),solid([.01]*3),solid([.01999999955,0,0]),solid([.0200000014,0,0])]
    for i in range(10):frames.append(b''.join(struct.pack('<4f',*(rng.uniform(-.021,.021) for _ in range(3)),1) for _ in range(N)))
    for f in frames:
        m=c.metric(A,f);old=stock(c.words(A),c.words(f),{'max_abs_channel_error':.02,'rmse':.01})
        assert (m['rms'],m['max_abs'],m['pass'])==(old['image_rmse'],old['image_max_abs_error'],old['image_within_tolerance'])
    assert c.metric(A,frames[2])['max_abs']<.02 and c.metric(A,frames[2])['rms']>.01
    assert c.metric(A,frames[4])['pass'] and not c.metric(A,frames[5])['pass']


def test_exact_type_boundaries(raw):
    for key,value in [('extent',[48.,27]),('extent',(48,27)),('run',True),('step',2**64),('tick',-1),('exit',True)]:
        altered=copy.deepcopy(E);altered[key]=value
        rejects(key,c.seal,A,B,altered,R)


def test_stock_numeric_runtime_and_inclusive_boundaries(monkeypatch):
    import math
    assert c._within_tolerance(.02, .01)
    assert not c._within_tolerance(math.nextafter(.02, math.inf), .01)
    assert not c._within_tolerance(.02, math.nextafter(.01, math.inf))
    if not c._runtime_supported():
        rejects('unsupported real runtime', c.seal, A, B, E, R)
        return
    raw = c.seal(A, B, E, R)
    for wrong in [{'max_abs_channel_error': .03, 'rmse': .01}, {'max_abs_channel_error': .02, 'rmse': .02}]:
        rejects('unsupported tolerance', c.seal, A, B, {**E, 'tolerance': wrong}, R)
    other = {**E, 'comparator': 'nw13.stock-rgba32f.cpython-3.11.sum.v1'}
    rejects('unsupported producer', c.seal, A, B, other, R)
    monkeypatch.setattr(c, '_runtime_supported', lambda: False)
    rejects('unsupported local replay', c.verify, raw, E, R)

def test_accept_unmodified_stock_report_row_and_only_its_hash_form(tmp_path, monkeypatch):
    """Only native process invocation is faked; the stock report writer is not."""
    if not c._runtime_supported():
        pytest.skip('stock comparator replay is defined for CPython 3.12')
    repo = Path(__file__).resolve().parents[1]
    fixture = json.loads((repo / 'fixtures/nw13/hotel_corridor.production.json').read_text())
    graph = producer.nw03_compiler.load_graph(repo / fixture['graph'])
    common, specialized = tmp_path / 'common', tmp_path / 'specialized'
    common.mkdir()

    def fixture_process(_exe, argv, **_kwargs):
        tick = int(argv[argv.index('--tick') + 1])
        capture = Path(argv[argv.index('--film-capture') + 1])
        (common / capture.name).write_bytes(A)
        capture.write_bytes(B if tick == E['tick'] else A)
        return {'status': 'pass'}

    monkeypatch.setattr(producer.evidence, 'smoke_observation', fixture_process)
    with pytest.raises(producer.evidence.EvidenceError, match=r'matched_common_gpu tolerance failed for native film ticks \[148800\]'):
        producer._native_frame_set(fixture, graph, tmp_path, specialized, None, common_frames=common)

    report = json.loads((specialized / 'native-frames.json').read_text())
    row, = [r for r in report['frames'] if not r['image_within_tolerance']]
    assert row['tick'] == E['tick'] and row['sha256'] == producer._sha256(B)
    archive = c.seal(A, B, E, row)
    assert c.verify(archive, E, row) == c.metric(A, B)
    assert json.loads(c.open_members(archive)[2])['original_row'] == row
    for invalid in [E['arms'][1]['frame'], producer._sha256(A), 'sha256:' + row['sha256']]:
        with pytest.raises(ValueError, match='wrong original comparison row'):
            c.seal(A, B, E, {**row, 'sha256': invalid})
    external = copy.deepcopy(E)
    external['arms'][1]['frame'] = row['sha256']
    with pytest.raises(ValueError, match='wrong arm identity'):
        c.seal(A, B, external, row)
