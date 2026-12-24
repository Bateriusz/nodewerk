"""Portable Stage-A WorldFrame source-token contract; no product execution."""
from dataclasses import FrozenInstanceError, replace
from fractions import Fraction
import hashlib
import json
import random
import struct

import pytest

import nw06_world_frame_source as source
from nw06_world_frame import WorkBudget, WorldCoordinate, WorldFrameError, parse_exact_decimal


Q = 1 << 24
MAX = (1 << 96) - 1


def decimal(q):
    """Exact dyadic test literal, without float."""
    sign = "-" if q < 0 else ""
    digits = str(abs(q) * 5**24).zfill(25)
    return sign + digits[:-24] + "." + digits[-24:]


def triplet(x, y="0", z="0"):
    return "[" + ",".join((x, y, z)) + "]"


def tokens(anchor="255.75", second="256.25", end="256.25"):
    camera = ('{"interpolation":"hermite_time","keys":['
              '{"time":0e+000,"position":' + triplet(anchor, "0", "-2") +
              ',"rotation_turns":[0,0,0],"zoom":2},'
              '{"time":1,"position":' + triplet(second, "0", "-2") +
              ',"rotation_turns":[0,0,0],"zoom":2.00e+0}],'
              '"near":0.125,"far":64,"time_scale":1}')
    lights = ('{"rows":[{"id":1,"kind":"directional","rotation_turns":[0,-0.25,0],'
              '"position":' + triplet(anchor, "0", "-2") +
              ',"rgb":[1,1,1],"gain":4,"range":1},'
              '{"id":2,"kind":"point","rotation_turns":[0,0,0],'
              '"position":' + triplet(second, "0", "-2") +
              ',"rgb":[1,1,1],"gain":4,"range":4}],'
              '"shadow_size":512,"shadow_near":0.125,"shadow_bias":0.001}')
    mesh = ('{"version":2,"prototypes":[{"id":1,"kind":"box","tessellation":[1,1,1],'
            '"flags":15,"srt":[0.125,0.125,0.125,0,0,0.125,0,0,0]}],'
            '"placements":[{"prototype":1,"material":1,"source_pass":0,"steps":[]}],'
            '"transform":[1,1,1,0,0,0,' + end + ',0,0]}')
    return source.SourceTokens("pattern", "mesh", "render", "present",
        '{"width":128,"height":128,"branches":[],"meta":"Å🎄"}', mesh, camera, lights,
        '{"c0":[1,1,1],"c1":[1,1,1],"gain":1.00e0}',
        '{"version":1,"rows":[{"id":1,"ambient":[0,0,0],"mesh_input":"mesh","texture_input":"texture"}]}')


def budgets(s):
    texts = tuple(getattr(s, key) for key in s.__dataclass_fields__)
    return source.SourceBudget(sum(map(len, texts)), sum(len(t.encode("utf-8")) for t in texts)), WorkBudget(100000, 200000)


def admit(s=None):
    if s is None:
        s = tokens()
    b, w = budgets(s)
    r = source.admit_source_tokens(s, b, w)
    assert (b.scan_chars, b.materialization_bytes) == (0, 0)
    return r, w


def field(obj, key):
    return dict(obj.fields)[key]


def oracle(bits):
    exponent = (bits >> 23) & 255
    mantissa = bits & 0x7fffff
    if exponent:
        mantissa |= 1 << 23
        power = exponent - 150
    else:
        power = -149
    return Fraction(mantissa << power) if power >= 0 else Fraction(mantissa, 1 << -power)


def nearest(q):
    """Independent exact rational binary search of finite IEEE patterns."""
    if not q:
        return 0
    x = Fraction(abs(q), Q)
    lo, hi = 0, 0x7f7fffff
    while lo < hi:
        mid = (lo + hi) // 2
        if oracle(mid) < x:
            lo = mid + 1
        else:
            hi = mid
    up = lo
    down = max(0, up - 1)
    chosen = min((up, down), key=lambda b: (abs(oracle(b) - x), b & 1))
    return chosen | (0x80000000 if q < 0 else 0)


@pytest.mark.parametrize("q", [0, 1, -1, 2**24+1, 2**24+3, -2**24-1, -2**24-3,
    2**25-1, -(2**25-1), 2**60+2**36-1, 2**60+2**36, 2**60+2**36+1,
    2**60+3*2**36-1, 2**60+3*2**36+1, -2**60-2**36-1, MAX, -MAX])
def test_single_round_exact(q):
    assert source.relative_f32_bits(q) == nearest(q)


def test_round_many_and_contrast_double_rounding():
    rng = random.Random(412417)
    for _ in range(512):
        q = rng.randrange(-MAX, MAX+1)
        assert source.relative_f32_bits(q) == nearest(q)
    q = 2**60 + 2**36 + 1
    old = struct.unpack("<I", struct.pack("<f", float(q)/Q))[0]
    assert source.relative_f32_bits(q) == old + 1


@pytest.mark.parametrize("q", [True, None, 1.0, MAX+1, -MAX-1])
def test_invalid_relative(q):
    with pytest.raises(WorldFrameError):
        source.relative_f32_bits(q)


@pytest.mark.parametrize("a,b", [("255.75","256.25"),
    ("-256.25","-255.75"), ("-0.25","0.25"),
    ("72057594037927936","72057594037927936.5")])
def test_cross_cell_and_above_double_resolution(a,b):
    s=tokens(a,b,b)
    r,w=admit(s)
    origin=r.origin[0]
    assert r.camera_positions[0].axes[0].relative_quanta == 0
    for p in (r.camera_positions[1],r.light_positions[1],r.assembly_translation):
        assert p.axes[0].relative_quanta == Q//2
        assert p.axes[0].binary32_bits == 0x3f000000
        assert p.axes[0].value == .5
        assert p.axes[0].token.text == b
        assert WorldCoordinate(*p.axes[0].absolute).relative_quanta(WorldCoordinate(*origin)) == Q//2
    assert r.assembly_translation.path == ("transform",6)
    assert r.camera_positions[1].path == ("keys",1,"position")


@pytest.mark.parametrize("first,second", [( -(1<<95), (1<<95)-1), ((1<<95)-1,-(1<<95))])
def test_opposite_cell_extrema(first,second):
    r,_=admit(tokens(decimal(first),decimal(second),decimal(second)))
    p=r.camera_positions[1].axes[0]
    assert r.origin[0] == source.CoordinateSnapshot(*divmod(first, 1 << 32))
    assert p.absolute == source.CoordinateSnapshot(*divmod(second, 1 << 32))
    assert p.relative_quanta == second-first
    assert p.binary32_bits == nearest(second-first)


def test_frozen_complete_owner_and_number_receipt():
    s=tokens()
    r,_=admit(s)
    assert r.owners == ("pattern","mesh","render","present")
    assert len(r.payloads)==6
    fields=(("pattern","recipe",s.texture_recipe),("mesh","recipe",s.mesh_recipe),
            ("render","camera",s.camera),("render","lights",s.lights),
            ("render","grade",s.grade),("render","receiver_materials",s.receiver_materials))
    for payload,(owner,param,text) in zip(r.payloads, fields, strict=True):
        assert (payload.owner,payload.parameter,payload.sha256)==(owner,param,hashlib.sha256(text.encode()).hexdigest())
    cam=r.payloads[2].tree
    assert field(field(cam,"keys").items[0],"time")==source.NumberToken("0e+000",False)
    assert field(field(cam,"keys").items[0],"zoom")==source.NumberToken("2",True)
    assert field(field(cam,"keys").items[1],"zoom")==source.NumberToken("2.00e+0",False)
    assert field(r.payloads[0].tree,"meta")=="Å🎄"
    assert field(r.payloads[4].tree,"gain")==source.NumberToken("1.00e0",False)
    assert admit(s)[0]==r
    for obj,attr in [(r,"owner_seal"),(r.camera_positions[1],"path"),
                     (r.camera_positions[1].axes[0],"value"),
                     (field(cam,"keys").items[0],"fields"),
                     (field(cam,"keys"),"items"),(field(field(cam,"keys").items[0],"time"),"text")]:
        with pytest.raises((FrozenInstanceError,AttributeError)):
            setattr(obj,attr,None)
    assert admit(replace(s,mesh_recipe=s.mesh_recipe+" "))[0].owner_seal!=r.owner_seal
    assert admit(replace(s,mesh_owner="renamed"))[0].owner_seal!=r.owner_seal


def test_ledgers_match_actual_coordinate_tokens_and_zero_reuse():
    s=tokens()
    b,w=budgets(s)
    r=source.admit_source_tokens(s,b,w)
    raw=[a.token.text for p in r.camera_positions+r.light_positions+(r.assembly_translation,) for a in p.axes]
    expected=WorkBudget(100000,200000)
    for t in raw:
        parse_exact_decimal(t.encode("ascii"),expected)
    assert w==expected
    assert 100000-w.lexical_bytes==sum(map(len,raw))


@pytest.mark.parametrize("bad", ['true','null','"255.75"','[255.75]','{"value":255.75}','0.1',
    '0.00000000000000000000001','2361183241434822606848','-2361183241434822606849'])
def test_unquoted_number_exact_grid_and_range(bad):
    s=tokens()
    with pytest.raises(ValueError):
        admit(replace(s,camera=s.camera.replace("255.75",bad,1)))


@pytest.mark.parametrize("replacement", ['1e-1000000000','-1e-1000000000',
    '0.000000000000000000000000000000000001','false','"0"'])
def test_anchor_time_exact_not_rounded_zero(replacement):
    s=tokens()
    with pytest.raises(ValueError):
        admit(replace(s,camera=s.camera.replace("0e+000",replacement,1)))


def test_lexical_zero_with_long_exponent():
    s=tokens()
    v=replace(s,camera=s.camera.replace("0e+000","-0e+"+"9"*4000,1))
    r,_=admit(v)
    assert r.origin[0]==source.CoordinateSnapshot(*divmod(int(255.75*Q), 1 << 32))


@pytest.mark.parametrize("field_name,text", [
    ("grade",'{"gain":1,"g\\u0061in":2}'),
    ("texture_recipe",'{"x":{"a":1,"\\u0061":2}}'),
    ("receiver_materials",'{"x":"\\ud800"}'),
    ("grade",'{"\\udfff":0}'),("grade",'{"x":NaN}'),("grade",'{"x":Infinity}'),
    ("grade",'{"x":1,}'),("grade",'{"x":01}'),("grade",'[1,2]'),("grade",'null')])
def test_malformed_nested_decoded_keys_and_surrogates(field_name,text):
    with pytest.raises(ValueError):
        admit(replace(tokens(),**{field_name:text}))


def test_valid_escaped_unicode_pair_is_not_lone_surrogate():
    r,_=admit(replace(tokens(),grade='{"text":"\\ud83d\\ude00"}'))
    assert field(r.payloads[4].tree,"text")=="😀"


@pytest.mark.parametrize("kwargs", [
    {"mesh_owner":"pattern"},{"render_owner":""},{"texture_owner":None},
    {"mesh_recipe":b"{}"},{"grade":{}},{"present_owner":"mesh"}])
def test_bad_owner_or_nonimmutable_text(kwargs):
    s=replace(tokens(),**kwargs)
    with pytest.raises(WorldFrameError):
        source.admit_source_tokens(s,source.SourceBudget(100000,100000),WorkBudget(10000,10000))


def test_surrogate_direct_text_fails_before_parse(monkeypatch):
    s=replace(tokens(),grade='{"x":"\ud800"}')
    calls=[]
    monkeypatch.setattr(source,"strict_json",lambda *a,**kw:calls.append(1))
    w=WorkBudget(100000,100000)
    b=source.SourceBudget(100000,100000)
    with pytest.raises(WorldFrameError):
        source.admit_source_tokens(s,b,w)
    assert not calls and b.scan_chars<100000 and b.materialization_bytes==100000
    assert w==WorkBudget(100000,100000)


def test_precharge_huge_source_before_any_scan_or_decode(monkeypatch):
    s=replace(tokens(),grade='{"x":"'+'a'*100000+'"}')
    monkeypatch.setattr(source,"_utf8_size",lambda *_:pytest.fail("traversed before scan debit"))
    b=source.SourceBudget(10,1000000)
    with pytest.raises(WorldFrameError,match="scan allowance"):
        source.admit_source_tokens(s,b,WorkBudget(100000,100000))
    assert b==source.SourceBudget(10,1000000)


def test_precharge_whole_utf8_not_per_parameter(monkeypatch):
    s=replace(tokens(),grade='{"x":"'+'é'*100000+'"}')
    b,w=budgets(s)
    needed=b.materialization_bytes
    b.materialization_bytes=needed-1
    monkeypatch.setattr(source,"strict_json",lambda *a,**kw:pytest.fail("parsed before aggregate debit"))
    with pytest.raises(WorldFrameError,match="materialization allowance"):
        source.admit_source_tokens(s,b,w)
    assert b.scan_chars==0 and b.materialization_bytes==needed-1 and w==WorkBudget(100000,200000)


def test_full_precharge_observed_at_first_hook_and_exact_charging(monkeypatch):
    s=tokens()
    b,w=budgets(s)
    original=source.strict_json
    calls=[]
    def spy(text,label,**kwargs):
        assert (b.scan_chars,b.materialization_bytes)==(0,0)
        calls.append(label)
        return original(text,label,**kwargs)
    monkeypatch.setattr(source,"strict_json",spy)
    source.admit_source_tokens(s,b,w)
    assert calls==["recipe","recipe","camera","lights","grade","receiver_materials"]


def test_large_noncoordinate_integer_preserves_lexeme_without_int():
    s=replace(tokens(),grade='{"gain":'+'9'*8000+'}')
    r,_=admit(s)
    assert field(r.payloads[4].tree,"gain")==source.NumberToken("9"*8000,True)


def test_huge_coordinate_rejects_without_exponent_materialization():
    s=tokens()
    v=replace(s,camera=s.camera.replace("255.75","1e"+"9"*8000,1))
    b,w=budgets(v)
    with pytest.raises(WorldFrameError):
        source.admit_source_tokens(v,b,w)
    assert b.scan_chars==b.materialization_bytes==0
    assert w.lexical_bytes==100000-8002


@pytest.mark.parametrize("lexical,comparisons", [(0,200000),(100000,0),(100000,48)])
def test_coordinate_failure_charged_independently(lexical,comparisons):
    s=tokens()
    b,_=budgets(s)
    w=WorkBudget(lexical,comparisons)
    with pytest.raises(WorldFrameError):
        source.admit_source_tokens(s,b,w)
    assert b.scan_chars==b.materialization_bytes==0
    if lexical:
        assert w.lexical_bytes<lexical
    if comparisons==48:
        assert w.comparison_digits==0


@pytest.mark.parametrize("mutate", [
 lambda s:replace(s,mesh_recipe=s.mesh_recipe.replace('"version":2','"version":2.0')),
 lambda s:replace(s,mesh_recipe=s.mesh_recipe.replace('256.25,0,0]','256.25,0]')),
 lambda s:replace(s,camera=s.camera.replace('"interpolation":"hermite_time"','"interpolation":"linear"')),
 lambda s:replace(s,camera=s.camera.replace('"time":1','"time":0')),
 lambda s:replace(s,camera=s.camera.replace('"position":[255.75,0,-2]','"position":[255.75,0]')),
 lambda s:replace(s,lights=s.lights.replace('"kind":"point"','"kind":"directional"')),
 lambda s:replace(s,lights=s.lights.replace('"id":2','"id":1')),
 lambda s:replace(s,lights=s.lights.replace('"id":2','"id":2.0')),
 lambda s:replace(s,lights=s.lights.replace('"id":2','"id":'+'9'*6000)),
 lambda s:replace(s,lights=s.lights.replace('"range":4','"range":4,"unknown":0'))])
def test_owned_world_shape_denials(mutate):
    with pytest.raises(ValueError):
        admit(mutate(tokens()))


@pytest.mark.parametrize("scan,material", [(True,1),(-1,1),(1,False),(1,-1)])
def test_invalid_source_budget(scan,material):
    with pytest.raises(WorldFrameError):
        source.admit_source_tokens(tokens(),source.SourceBudget(scan,material),WorkBudget(100000,200000))


def test_escaped_key_spelling_keeps_exact_payload_hash():
    s=tokens()
    a=admit(s)[0]
    b=admit(replace(s,grade=s.grade.replace('"gain"','"g\\u0061in"')))[0]
    assert a.payloads[4].tree==b.payloads[4].tree
    assert a.payloads[4].sha256!=b.payloads[4].sha256
    assert a.owner_seal!=b.owner_seal



def test_decoded_graph_string_payload_exact_and_escaped_duplicate():
    # Use the stock native-compatible lexer entry for the already-decoded
    # Stage-A source token, not a second outer graph parser.
    from nw03_compiler import _nw06_setting_tokens, _tokenize_line
    for inner,valid in [('{"gain":1.00e+00}',True),('{"gain":1,"g\\u0061in":2}',False)]:
        line="  param grade "+json.dumps(inner,ensure_ascii=False)
        row,error=_nw06_setting_tokens(line,_tokenize_line(line),parameter_label="retained v17 test")
        assert not error and row==["param","grade",inner]
        s=replace(tokens(),grade=row[2])
        if valid:
            r,_=admit(s)
            assert field(r.payloads[4].tree,"gain")==source.NumberToken("1.00e+00",False)
        else:
            with pytest.raises(ValueError,match="duplicate key"):
                admit(s)


@pytest.mark.parametrize("kind", [False,-1,1.0,None])
def test_bad_public_debit_does_not_inflate_ledger(kind):
    b=source.SourceBudget(1,1)
    with pytest.raises(WorldFrameError):
        b.reserve_scan(kind)
    with pytest.raises(WorldFrameError):
        b.reserve_materialization(kind)
    assert b==source.SourceBudget(1,1)


def test_receipt_coordinate_snapshots_defend_against_retained_scalar_aliases(monkeypatch):
    s=tokens("-256.25", "-255.75", "-255.75")
    escaped=[]
    original=source.parse_exact_decimal
    def capture(*args, **kwargs):
        coord=original(*args, **kwargs)
        escaped.append(coord)
        return coord
    monkeypatch.setattr(source,"parse_exact_decimal",capture)
    r,_=admit(s)
    owners=r.camera_positions+r.light_positions+(r.assembly_translation,)
    all_coords=r.origin+tuple(axis.absolute for p in owners for axis in p.axes)
    assert len(escaped)==15 and len(all_coords)==18
    for snap in all_coords:
        assert type(snap) is source.CoordinateSnapshot
        assert type(snap.cell) is int and type(snap.remainder) is int
        # A1's vars(mapping) mutation is impossible. The immutable tuples
        # cannot even be changed via object.__setattr__, nor do they alias the
        # mutable instance mapping of an internal scalar.
        with pytest.raises(TypeError):
            vars(snap)["cell"]=1
        with pytest.raises(AttributeError):
            object.__setattr__(snap,"cell",1)
        with pytest.raises(TypeError):
            snap[0]=1
    seal=r.owner_seal
    before=tuple(all_coords)
    # Simulate a caller obtaining every internal scalar from an instrumented
    # landed parser. Mutating those original objects cannot corrupt our return.
    for scalar in escaped:
        vars(scalar)["cell"]=0
        vars(scalar)["remainder"]=1
    assert tuple(all_coords)==before
    assert r.owner_seal==seal
    for p in owners:
        for i,axis in enumerate(p.axes):
            absolute=WorldCoordinate(*axis.absolute)
            anchor=WorldCoordinate(*r.origin[i])
            q=absolute.relative_quanta(anchor)
            assert q==axis.relative_quanta
            assert nearest(q)==axis.binary32_bits
            assert struct.unpack("<I",struct.pack("<f",axis.value))[0]==axis.binary32_bits
    monkeypatch.setattr(source,"parse_exact_decimal",original)
    assert admit(s)[0]==r
