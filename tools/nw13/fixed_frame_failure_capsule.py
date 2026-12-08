"""Portable codec for the NW-155 later-comparison failure. No producer or transport.

The caller supplies separately authenticated original observations and their exact
failed comparator row. Verifying a capsule is conditional on those inputs; hashes
in a capsule never authorize the source, execution, or custody. No native launch,
collect-on-failure wiring, dashboard, or CI behavior is implemented here.
"""
import hashlib
import io
import json
import math
import re
import struct
import sys
import zipfile

NAMES = (b'later/common', b'later/dxr-a', b'later/meta.json')
FRAME_BYTES = 48*27*4*4
META_LIMIT = 8192
# Three local headers, three central headers, each name twice, and EOCD.
ZIP_OVERHEAD = 3*(30+46) + 2*sum(map(len, NAMES)) + 22
MAX_TOTAL = 2*FRAME_BYTES + META_LIMIT + ZIP_OVERHEAD
CAUSE = 'nw155.later.matched-common-gpu.tolerance.v1'
# Windows-film uses CPython 3.12. Its built-in float sum must not silently
# be exchanged for older CPython or another runtime's accumulation algorithm.
COMPARATOR = 'nw13.stock-rgba32f.cpython-3.12.sum.v1'
ORIGINAL_ROLES = ('later/common', 'later/dxr-a')

def require(p, message):
    if not p:
        raise ValueError(message)

def sha(b):
    return hashlib.sha256(b).hexdigest()

def canon(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode('ascii')

def seal_members(a,b,receipt):
    """Fixed framing only. Semantic packing below is the intended public entry."""
    require(type(a) is type(b) is type(receipt) is bytes,'bytes required')
    require(len(a)==len(b)==FRAME_BYTES and 0 < len(receipt)<=META_LIMIT, 'member bound')
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_STORED,allowZip64=False) as z:
        for name,value in zip(NAMES,(a,b,receipt),strict=True):
            info=zipfile.ZipInfo(name.decode('ascii'), date_time=(1980,1,1,0,0,0))
            info.create_system=0
            info.create_version=info.extract_version=20
            info.external_attr=0x20
            z.writestr(info,value)
    raw=buf.getvalue()
    require(len(raw)==2*FRAME_BYTES+len(receipt)+ZIP_OVERHEAD and len(raw)<=50000,'unexpected ZIP envelope')
    return raw

def open_members(raw):
    # No ZIP lookup/decompression on input. In the only admitted representation,
    # these variable-free offsets and the overall length give all three boundaries.
    require(type(raw) is bytes and 0<len(raw)-ZIP_OVERHEAD-2*FRAME_BYTES<=META_LIMIT,'envelope bound')
    p=0; members=[]
    for name,length in zip(NAMES, (FRAME_BYTES,FRAME_BYTES,len(raw)-ZIP_OVERHEAD-2*FRAME_BYTES), strict=True):
        p+=30+len(name);members.append(raw[p:p+length]);p+=length
    require(raw==seal_members(*members), 'noncanonical archive')
    return members

def words(frame):
    require(type(frame) is bytes and len(frame)==FRAME_BYTES,'wrong frame extent')
    v=struct.unpack('<5184f',frame)
    require(all(map(math.isfinite,v)) and all(alpha==1. for alpha in v[3::4]), 'invalid RGBA')
    return v

def _runtime_supported():
    return sys.implementation.name == 'cpython' and sys.version_info[:2] == (3, 12)


def _within_tolerance(maximum, rms):
    return maximum <= .02 and rms <= .01


def metric(a,b):
    require(_runtime_supported(), 'stock replay requires CPython 3.12')
    # Match the stock Python implementation: same ordered binary64 sum over all
    # RGBA words, including opaque alpha, not fsum, RGB-only, or byte identity.
    differences = [abs(x-y) for x,y in zip(words(a),words(b),strict=True)]
    maximum = max(differences)
    rms = math.sqrt(sum(x*x for x in differences)/len(differences))
    return {'max_abs':maximum,'rms':rms,'max_limit':.02,'rms_limit':.01,'pass':_within_tolerance(maximum, rms)}

def keys(d, fields):
    require(type(d) is dict and set(d)==set(fields.split()),'unexpected fields')

def hexstr(x,n):
    return type(x) is str and re.fullmatch('[a-f0-9]{'+str(n)+'}',x) is not None

def integer(x,bits=64):
    return type(x) is int and 0<=x<1<<bits

def identity(d):
    # These are typed assertions from an EXTERNAL authoritative observation.
    # This codec neither creates that observation nor proves it trustworthy.
    keys(d,'repo event comparator tolerance revision tree plan run attempt job step toolchain graph cue tick local_tick extent cause exit arms')
    require(type(d['extent']) is list and all(type(x) is int for x in d['extent']), 'integer extent required')
    require(d['comparator'] == COMPARATOR, 'unsupported producer comparator')
    tolerance = d['tolerance']
    keys(tolerance, 'max_abs_channel_error rmse')
    require(type(tolerance['max_abs_channel_error']) is type(tolerance['rmse']) is float
            and tolerance['max_abs_channel_error'] == .02 and tolerance['rmse'] == .01,
            'unsupported stock producer tolerances')
    require(d['repo']=='Bateriusz/nodewerk' and d['event'] in ('pull_request','push')
            and d['extent']==[48,27] and d['cause']==CAUSE and type(d['exit']) is int and d['exit']==1,'wrong failure route')
    require(all(hexstr(d[k],40) for k in ('revision','tree')) and all(hexstr(d[k],64) for k in ('plan','graph','toolchain')),'unexpected source identity')
    require(all(integer(d[k]) and d[k]>0 for k in ('run','attempt','job','step')) and all(integer(d[k]) for k in ('cue','tick','local_tick')),'invalid clock or producer')
    require(type(d['arms']) is list and len(d['arms'])==2,'expected two observations')
    for role,arm in zip(ORIGINAL_ROLES,d['arms'],strict=True):
        keys(arm,'role frame pe nwp dxil launch fence retired adapter driver')
        require(arm['role']==role and all(hexstr(arm[k],64) for k in ('frame','pe','nwp','dxil','launch')), 'wrong arm identity')
        require(integer(arm['fence']) and arm['retired'] is True,'unproven completion')
        require(all(arm[k]=='unknown' or hexstr(arm[k],64) for k in ('adapter','driver')),'unrecognized observation')
    return d

def _validate_original_row(row, external, observed):
    # _native_frame_set records these fields after _compare_pixels; it compares
    # specialized A (whose raw hash is in the row) against the later Common.
    keys(row, 'tick action_tick direction frozen generation reference file sha256 shot '
              'image_max_abs_error image_rmse image_within_tolerance')
    require(integer(row['tick']) and row['tick'] == external['tick']
            and row['reference'] == 'matched_common_gpu'
            and row['file'] == f"tick-{external['tick']:06d}.rgba32f"
            # Stock _capture writes a typed digest; the external arm schema uses bare hex.
            and row['sha256'] == 'sha256:' + external['arms'][1]['frame'], 'wrong original comparison row')
    require(integer(row['action_tick']) and type(row['direction']) is int
            and row['direction'] in (-1, 0, 1) and type(row['frozen']) is bool
            and integer(row['generation']) and row['generation'] == 0,
            'invalid stock timeline fields')
    require(type(row['shot']) is str and re.fullmatch(r'[A-Za-z0-9._-]{1,128}', row['shot']),
            'invalid or unbounded shot identifier')
    require(observed['pass'] is False and row['image_within_tolerance'] is False
            and type(row['image_max_abs_error']) is type(row['image_rmse']) is float
            and row['image_max_abs_error'].hex() == observed['max_abs'].hex()
            and row['image_rmse'].hex() == observed['rms'].hex(),
            'not the original failed all-RGBA comparison')


def seal(a,b,external,original_row):
    """Seal only against independently obtained producer identity and original stock row.

    The caller must attest the producer comparator as CPython 3.12 stock and bind
    this row to its actual terminal failure. A stand-alone capsule cannot establish
    where the data came from, which program ran, or the failed-job custody chain.
    """
    identity(external)
    observed = metric(a,b)
    require([sha(a),sha(b)]==[arm['frame'] for arm in external['arms']], 'original role frame hash')
    _validate_original_row(original_row, external, observed)
    return seal_members(a,b,canon({'binding':external,'comparison':observed,'original_row':original_row}))


def verify(raw,external,original_row):
    # Exact canonical bytes generated from the external identity and recomputed
    # row; JSON never controls the external expectation and is not deserialized.
    a,b,_=open_members(raw)
    require(seal(a,b,external,original_row)==raw, 'external binding or metric row mismatch')
    return metric(a,b)
