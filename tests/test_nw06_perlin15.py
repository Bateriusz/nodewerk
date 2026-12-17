"""Neutral fixed-row and signed transfer controls; no source demo inputs."""
import hashlib
import json
import re
import struct
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from nw06_perlin15 import (ADD15, FIELDS, MAX_PERLIN_WORDS, PERLIN15, f32, octave_weights,
                           packed_tables, quintic, read, reference_texel, saturated_add,
                           signed_scale)
from test_nw06_ramp15 import cli, cli_call, image_roles, operator, parsed
from test_nw06_work_chain15 import graph as left_graph, max_rows, replay as left_replay
import nw03_compiler as compiler
import nw08_editor as editor
import nwp_package as nwp


def perlin_node(**overrides):
    values = {"width": 16, "height": 8, "frequency": 1, "octaves": 2, "seed": 7,
              "fadeoff": ".625", "amplitude": ".75", "gamma": ".75",
              **dict(zip(("low_r", "low_g", "low_b", "low_a"), (200, 64, 4, 192), strict=True)),
              **dict(zip(("high_r", "high_g", "high_b", "high_a"), (28, 16, 240, 64), strict=True))}
    values.update(overrides)
    return SimpleNamespace(operator_id=PERLIN15, version="1.0.0", frequency="initialization",
                           residency="logical", inputs={}, history=None,
                           params={k: (str(v),) for k,v in values.items()})


def test_packed_neutral_vectors_and_join_before_quantization():
    recipe = read(perlin_node())
    assert octave_weights(recipe) == (16384,10240)
    assert reference_texel(recipe,1,1) == ((15522,5382,14476,17096),11652,(-14586,-17036))
    assert reference_texel(recipe,15,7) == ((10516,3986,21342,13372),19860,(14586,6327))
    right, index, rows = reference_texel(recipe,5,7)
    assert (right,index,rows) == ((14306,5042,16144,16192),13544,(-20086,7910))
    left = (12976,28140,21844,21972)
    joined = saturated_add(left,right)
    assert joined == (27282,32767,32767,32767)
    assert tuple(lane>>7 for lane in joined) == (213,255,255,255)
    assert tuple(min(255,(a>>7)+(b>>7)) for a,b in zip(left,right,strict=True)) == (212,255,255,255)


@pytest.mark.parametrize("value,amp", [
    (-376000,16384),(-65537,16383),(-65536,1),(-1,1),(0,1),(65535,16384),
    (376000,16384),(-375999,16384),(-17,0),
])
def test_signed_floor_split(value,amp):
    assert signed_scale(value,amp) == value*amp//65536


def test_maximum_finite_table_shape_and_grid_bound():
    recipe = read(perlin_node(width=1024,height=1024,frequency=0,octaves=4,fadeoff=1))
    perm,pairs,poly,gamma = packed_tables(recipe)
    assert tuple(map(len,(perm,pairs,poly,gamma))) == (128,256,512,513)
    assert sum(map(len,(perm,pairs,poly,gamma))) == MAX_PERLIN_WORDS
    assert tuple((perm[0]>>(8*i))&255 for i in range(4)) == (114,190,240,252)
    assert tuple((pairs[0]>>n)&65535 for n in (0,16)) == ((-11910)&65535,26806)
    assert gamma[0]&65535 == 0 and gamma[-1] == 65534
    rows = (i/1024 for i in range(1025))
    for t in rows:
        q = quintic(t)
        assert 0 <= q <= 1
        assert f32(t*f32(1-q)) + abs(f32(f32(t-1)*q)) <= .5
    with pytest.raises(ValueError,match="outside its lattice"):
        reference_texel(recipe,1024,0)


@pytest.mark.parametrize("field,value", [
    ("width", 15),("height", 4096),("width","1e1"),("frequency",8),("octaves",5),("seed",256),
    ("amplitude","1e-500"),("amplitude","1e-41"),("gamma","0,75"),("fadeoff","inf"),
    ("fadeoff", "0x1"),("low_a",256),("high_r",True),
])
def test_rejects_malformed_and_unsupported_perlin_fields(field,value):
    with pytest.raises(ValueError,match="perlin15"):
        read(perlin_node(**{field:value}))


def test_typed_parameters_are_closed():
    node = perlin_node()
    assert set(node.params) == set(FIELDS)
    for name,value in (("operator_id",ADD15),("version","2.0.0"),("inputs",{"noise": ("source","out")}),
                       ("frequency","frame"),("residency","gpu"),("history",0)):
        node = perlin_node()
        setattr(node,name,value)
        with pytest.raises(ValueError,match="input-free"):
            read(node)
    for params in ({"mode": ("0",)},{"amplitude": (".5",".7")}):
        node=perlin_node()
        node.params.update(params)
        with pytest.raises(ValueError,match="perlin15"):
            read(node)
    node=perlin_node()
    del node.params["seed"]
    with pytest.raises(ValueError,match="exactly"):
        read(node)


def work_graph(*, rows=None, width=16, height=8, **right_changes):
    colors = {f"{end}_{c}":v for end in ("low","high") for c,v in zip("rgba",(101,219,170,171),strict=True)}
    # Active elsewhere; its exact cull at the join-control pixel leaves the
    # left ramp untouched. Alpha=0 would NOT be a no-op on an active texel.
    if rows is None:
        rows = (("glow_rect15",dict(cx=.75,cy=.75,rx=.125,ry=.125,sx=0,sy=0,
                                  r=200,g=55,b=0,a=255,alpha=1,power=1)),)
    rows = tuple(rows)
    source = left_graph(rows,width=width,height=height,origin_q15=0,step_x_q15=0,step_y_q15=0,**colors)
    fields = "".join(f"  param {key} {raw[0]}\n" for key,raw in
                     perlin_node(**({"width":width,"height":height} | right_changes)).params.items())
    left = f"work{len(rows)-1}"
    nodes = (f"node noise {PERLIN15}@1.0.0 frequency=initialization residency=logical\n{fields}"
             f"node join {ADD15}@1.0.0 frequency=initialization residency=logical\n"
             f"  input left {left}.out\n  input right noise.out\n")
    return (source.replace("node mesh ",nodes+"node mesh ",1)
                 .replace(f"  input texture {left}.out", "  input texture join.out",1))


# Freeze source operations after extracting just the complete data/shape
# operands. An ordinary test oracle does not interpret arbitrary HLSL.
_PERLIN_TOKENS = re.compile(
    r"[A-Za-z_][A-Za-z_0-9]*|(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?[A-Za-z_0-9]*"
    r"|>>|<<|\+\+|!=|==|>=|<=|[{}()\[\];:?,.=+*\-/%&|<>^]")
_HELPER_SHA = "8c23623e49a16aa0a6c65c4053153e6a9eb5766ed9c3ec186c6a6adb2e3691cd"
_ARRAY = re.compile(r"static const uint Perlin15(Order|Pairs|Poly|Curve)\[(\d+)\]=\{([0-9,u]+)\};\n")


def evidence_tokens(source):
    seq,at=[],0
    while at<len(source):
        if source[at].isspace():
            at+=1
            continue
        token=_PERLIN_TOKENS.match(source,at)
        assert token,f"unrecognized emitted token at {at}"
        seq.append(token[0])
        at=token.end()
    return tuple(seq)


def extract_work(source):
    begin=source.index("static const uint Perlin15Order")
    end=source.index("[numthreads",begin)
    before,head,tail=source[:begin],source[begin:end],source[end:]
    add="c=min(32767u,c+Perlin15Work(uint2(pixel)));"
    assert tail.count(add)==1
    assert evidence_tokens(tail[tail.index(add):])==evidence_tokens(
        add+"uint2 packed=Pack15(c);Out[2u*i]=packed.x;Out[2u*i+1u]=packed.y;\n}")
    arrays={}
    for role in ("Order","Pairs","Poly","Curve"):
        match=_ARRAY.match(head)
        assert match and match[1]==role
        values=tuple(int(x.removesuffix("u")) for x in match[3].split(","))
        assert len(values)==int(match[2])
        arrays[role]=values
        head=head[match.end():]
    terms={}

    def operand(key,pattern,render):
        nonlocal head
        match=re.search(pattern,head)
        assert match, key
        terms[key]=match.groups()
        head=head[:match.start()]+render+head[match.end():]

    operand("octaves",r"k<(\d+)u","k<OCTAVES")
    operand("frequency",r"uint i=(\d+)u\+k;","uint i=FREQUENCY+k;")
    operand("shifts",r"p<<uint2\((\d+)u\+i,(\d+)u\+i\)","p<<uint2(SHIFT_X+i,SHIFT_Y+i)")
    operand("seed0",r"cell.y\^(\d+)u","cell.y^SEED")
    operand("seed1",r"next.y\^(\d+)u","next.y^SEED")
    operand("dtx",r"1<<\((\d+)u\+i\)","1<<(SHIFT_X+i)")
    operand("width",r"\(\((\d+)u>>i\)-1u\)","((WIDTH>>i)-1u)")
    operand("fadeoff",r"weight\*asfloat\(0x([0-9a-f]{8})u\)","weight*FADEOFF")
    operand("amplitude",r"Perlin15SignedScale\(sum,(\d+)u\)","Perlin15SignedScale(sum,AMPLITUDE)")
    operand("low",r"uint4\((\d+)u,(\d+)u,(\d+)u,(\d+)u\)\*inv","LOW*inv")
    operand("high",r"uint4\((\d+)u,(\d+)u,(\d+)u,(\d+)u\)\*t","HIGH*t")
    assert terms["seed0"]==terms["seed1"] and terms["shifts"][:1]==terms["dtx"]
    stamp=hashlib.sha256("\n".join(evidence_tokens(head)).encode()).hexdigest()
    assert stamp==_HELPER_SHA,stamp
    left=before+tail.replace(add,"")
    return left,arrays,terms


def replay_hlsl(source,x,y):
    left,tables_,terms=extract_work(source)
    octaves=int(terms["octaves"][0])
    frequency=int(terms["frequency"][0])
    sx,sy=map(int,terms["shifts"])
    width=int(terms["width"][0])
    seed=int(terms["seed0"][0])
    scale=struct.unpack("!f",bytes.fromhex(terms["fadeoff"][0]))[0]
    amp=int(terms["amplitude"][0])
    low,high=map(lambda k:tuple(map(int,terms[k])),("low","high"))
    F=lambda a:struct.unpack("!f",struct.pack("!f",a))[0]

    def word(table,i,shift,bits):
        return (tables_[table][i>>shift] >> ((i&((1<<shift)-1))*bits))&((1<<bits)-1)

    def gradient(ox,oy):
        perm=lambda idx:word("Order",idx,2,8)
        pair=tables_["Pairs"][perm(ox+perm(oy^seed))]
        return tuple(v/32768 for v in struct.unpack("<hh",pair.to_bytes(4,"little")))

    carry,weight=0,1.0
    for octave in range(octaves):
        i=frequency+octave
        mask=(1<<i)-1
        Y=y*(2**(sy+i))
        X=x*(2**(sx+i))
        t=Y%65536/65536
        q=F(F(F(t*t)*t)*F(10+F(t*F(F(6*t)-15))))
        y0,y1=F(t*F(1-q)),F(F(t-1)*q)
        ox,oy=(X//65536)&mask,(Y//65536)&mask
        xg=x%(width>>i)

        def endpoint(offset):
            xo=(ox+offset)&mask
            a,b=gradient(xo,oy),gradient(xo,(oy+1)&mask)
            h=F(a[0]+F(F(b[0]-a[0])*q))
            v=F(F(a[1]*y0)+F(b[1]*y1))
            intercept=round(F((F(v-h) if offset else v)*65536))
            velocity=round(F(h*(2**(sx+i))))
            return intercept+xg*velocity

        a,b=endpoint(0),endpoint(1)
        n=a+(b-a)*word("Poly",xg<<octave,1,16)//16384
        carry+=n*round(F(weight*16384))//16384
        weight=F(weight*scale)
    # The independent oracle uses unbounded signed multiplication and floor.
    index=min(32767,max(0,carry*amp//65536+16384))
    g,r=divmod(index,32)
    a,b=word("Curve",g,1,16),word("Curve",g+1,1,16)
    mix=(a+(b-a)*r//32)//2
    inv=min(32767,32768-mix)
    right=tuple(2*(c*inv//65536+d*mix//65536) for c,d in zip(low,high,strict=True))
    previous=left_replay(left,x,y)
    final=tuple(min(32767,l+r) for l,r in zip(previous,right,strict=True))
    return right,index,final


def test_emitted_fixed_row_and_add_are_ordered_and_source_sensitive():
    _, roles = image_roles(parsed(work_graph()))
    shader=roles[0].hlsl
    assert len(roles)==5
    assert replay_hlsl(shader,5,7) == ((14306,5042,16144,16192),13544,(27282,32767,32767,32767))
    assert replay_hlsl(shader,1,1)[:2] == ((15522,5382,14476,17096),11652)
    # Last X and Y cells wrap on the noise mask, independently of renderer UV.
    assert replay_hlsl(shader,15,7)[:2] == ((10516,3986,21342,13372),19860)
    for old,new in (("xg*ra.y","xg+ra.y"),("((b-a)*qi)>>14","((b-a)*qi)/16384"),
                    ("cell.y^7u","cell.x^7u"),("min(32767u,c+","min(255u,c+")):
        assert old in shader
        with pytest.raises(AssertionError):
            replay_hlsl(shader.replace(old,new,1),5,7)


def test_largest_join_reuses_stock_roles_and_old_work_hashes():
    left_text=left_graph(tuple(max_rows()),width=1024,height=1024,
                         origin_q15=-8192,step_x_q15=48,step_y_q15=24)
    old,_old=image_roles(parsed(left_text))
    assert _old[0].hlsl_sha256 == "56b1d73a8ce1f90a2fe730fe1ff7b9d9dc3b619d487618f758a46bbb02fd7e03"
    assert image_roles(parsed(left_graph()))[1][0].hlsl_sha256 == "fd4264e5ec55fb40c899cb09f3d8463311d97eb6a7c8ceb488494baeb779fca6"
    full,roles=image_roles(parsed(work_graph(rows=tuple(max_rows()),width=1024,height=1024,
                             frequency=0,octaves=4,fadeoff=1)))
    assert roles[0].entry_point=="RetainedImageWorkCS" and len(roles)==12
    assert len(roles[0].hlsl.encode())<256*1024
    assert [(r.entry_point,r.hlsl_sha256,r.target,r.family) for r in roles[1:]] == [
        (r.entry_point,r.hlsl_sha256,r.target,r.family) for r in _old[1:]]
    assert full.initialization==old.initialization


@pytest.mark.parametrize("old,new,detail",[
    ("input left work0.out\n  input right noise.out","input left noise.out\n  input right work0.out","closed"),
    ("  input right noise.out\n","", "right"),
    ("input right noise.out","input right noise.bad","right"),
    ("input left work0.out","input left work0.out\n  input left work0.out","left"),
    ("input texture join.out","input texture noise.out","closed"),
    ("input texture join.out","input texture work0.out","closed"),
    ("input texture join.out","input texture join.bad","texture"),
    ("input right noise.out","input right noise.out\n  param mode 0","mode"),
    ("param seed 7","param seed 7\n  param seed 7","seed"),
    ("param gamma .75","param gamma 0,75","gamma"),
    ("param fadeoff .625","param fadeoff 1e-40","fadeoff"),
    ("param octaves 2","param octaves 0","octaves"),
    ("param octaves 2","param octaves 4","closed"),
    ("nw.texture.perlin15@1.0.0","nw.texture.perlin15@2.0.0","perlin15"),
    ("nw.texture.add15@1.0.0","nw.texture.add15@2.0.0","closed"),
    ("nw.texture.perlin15@1.0.0 frequency=initialization","nw.texture.perlin15@1.0.0 frequency=frame","perlin15"),
    ("input left work0.out","input left pattern.out","closed"),
    ("input left work0.out","input left join.out","closed"),
    ("nw.render.retained_passes@3.0.0","nw.render.retained_passes@2.0.0","closed"),
    ("node noise ","node orphan nw.control.seed@1.0.0 frequency=frame\n  seed explicit 42\nnode noise ","closed"),
])
def test_both_readers_reject_wrong_join_and_scalar(cli,tmp_path,old,new,detail):
    source=work_graph()
    assert old in source
    bad=source.replace(old,new,1)
    if new == "nw.render.retained_passes@2.0.0":
        # Remove the v3-only setting so the negative is about ownership, not
        # an unknown parameter detected before ordinary graph admission.
        bad=bad.replace("  param sampling uv0_wrap_aniso4_v1\n","")
    target=tmp_path/"invalid.nwgraph"
    target.write_text(bad,encoding="utf-8")
    for defer in (False,True):
        _,errors=compiler.parse_graph_text(bad,_defer_source_admission=defer)
        assert errors and any(detail in d["message"] or detail==d.get("port_id") for d in errors),errors
    result=cli_call(cli,"validate",target)
    assert result.returncode!=0 and detail in result.stdout+result.stderr


def test_equal_extent_and_foreign_consumers_fail_before_lowering(cli,tmp_path):
    source=work_graph(width=16,height=8)
    noise=source.index("node noise ")
    different=source[:noise]+source[noise:].replace("param width 16","param width 32",1)
    foreign=source+"\nnode bridge nw.residency.generate_texture@1.0.0 frequency=initialization residency=gpu\n  input texture noise.out\n"
    for bad in (different,foreign):
        target=tmp_path/"invalid.nwgraph"
        target.write_text(bad,encoding="utf-8")
        for defer in (False,True):
            _,errors=compiler.parse_graph_text(bad,_defer_source_admission=defer)
            assert any("extent" in d["message"] or "closed" in d["message"] for d in errors),errors
        assert cli_call(cli,"validate",target).returncode!=0


def test_authoring_save_and_ordinary_package_without_new_abi(cli,tmp_path,monkeypatch):
    from test_nw06_export import _export_graph

    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST",raising=False)
    initial=tmp_path/"joined.nwgraph"
    initial.write_text(work_graph(),encoding="utf-8")
    with compiler._verified_nw02_executable(cli,cli.parent):
        session=editor.GraphEditorSession.open(initial)
        assert session.semantic_digest_canonical
        assert set(session.parameter_names("noise"))==set(FIELDS)
        assert not session.parameter_names("join")
        assert session.set_parameter("noise","gamma",["+.875"]).valid
        saved=session.save(tmp_path/"edited.nwgraph")
        reopened=editor.GraphEditorSession.open(saved)
        assert reopened.semantic_digest==session.semantic_digest
        assert "param gamma +.875" in saved.read_text(encoding="utf-8")
        canonical=cli_call(cli,"canonical",saved)
        assert canonical.returncode==0 and "param gamma 0.875" in canonical.stdout
        for path in (initial,saved):
            for verb in ("validate","canonical","eval"):
                result=cli_call(cli,verb,path)
                assert result.returncode==0,result.stdout+result.stderr
        result=cli_call(cli,"session-eval",initial,saved)
        assert result.returncode==0,result.stdout+result.stderr
        report=json.loads(result.stdout)
        before,prior,after=(report[k]["values"] for k in ("initial","old_after_edit","after_update"))
        assert before==prior
        assert operator(before,"nw.mesh.assembly@2.0.0")==operator(after,"nw.mesh.assembly@2.0.0")
        for key in (PERLIN15,ADD15):
            assert operator(before,key+"@1.0.0")["structural_hash"]!=operator(after,key+"@1.0.0")["structural_hash"]
        before_pkg,after_pkg=(_export_graph(tmp_path,path,prefix).artifacts[nwp.COMMON_PROFILE_ID].package
                             for path,prefix in ((initial,"initial"),(saved,"edited")))
        for key in ("root_signatures","resources","initialization","frame"):
            assert getattr(before_pkg,key)==getattr(after_pkg,key)
        _,original=image_roles(compiler.load_graph(initial))
        _,edited=image_roles(reopened.document)
        assert [x.entry_point for x,y in zip(original,edited,strict=True) if x.hlsl!=y.hlsl]==["RetainedImageWorkCS"]


def test_version_and_parameter_catalog_parity():
    from schema_validator import SchemaValidationError, validate_instance

    root=Path(__file__).resolve().parents[1]
    definition=json.loads((root/"schemas/nw06-operator-contracts.schema.json").read_text())
    contract=json.loads((root/"schemas/nw06-operator-contracts.v1.json").read_text())
    validate_instance(contract,definition)
    selected = [r for r in contract["operators"] if r["operator_id"] in (PERLIN15, ADD15)]
    rows = {(r["operator_id"], r["operator_version"]): r for r in selected}
    perlin_v1, add_v1, add_v2 = (PERLIN15, "1.0.0"), (ADD15, "1.0.0"), (ADD15, "2.0.0")
    assert len(selected) == len(rows) == 3
    assert set(rows) == {perlin_v1, add_v1, add_v2}
    assert [r["port"] for r in rows[add_v1]["inputs"]] == ["left", "right"]
    assert rows[add_v2] == rows[add_v1] | {"operator_version": "2.0.0"}
    assert {r["name"]:(r["type"],r["minimum"],r["maximum"]) for r in rows[perlin_v1]["parameters"]} == FIELDS
    for key, invalid in ((perlin_v1, "2.0.0"), (add_v1, "2.0.1"), (add_v2, "3.0.0")):
        changed = {**contract, "operators": [
            r | {"operator_version": invalid} if (r["operator_id"], r["operator_version"]) == key else r
            for r in contract["operators"]
        ]}
        with pytest.raises(SchemaValidationError, match="operator_version"):
            validate_instance(changed, definition)


def test_add15_suffix_native_and_python_agree_at_both_admission_paths(cli, tmp_path):
    from test_nw06_work_suffix15 import graph

    direct = graph()
    direct.nodes["render"].inputs["texture"] = ("join", "out")
    old_in_suffix = graph()
    old_in_suffix.nodes["join"].version = "1.0.0"
    foreign_port = graph()
    foreign_port.nodes["glow"].inputs["source"] = ("join", "other")
    unequal = graph()
    unequal.nodes["noise"].params["width"] = ["8"]
    # Omit the prefix Tone so the first illegal Glow count still fits in
    # the 24-node envelope and exercises the independent whole-Work limit.
    extra_glow = graph(pre=None, glows=16)
    assert len(extra_glow.nodes) == 24
    for title, document, allowed in (
            ("v1-terminal", graph(version="1.0.0"), True),
            ("v2-exact-suffix", graph(), True),
            ("v2-sixteen-glows", graph(glows=15), True),
            ("v2-sixteen-glows-no-prefix-tone", graph(pre=None, glows=15), True),
            ("v2-seventeen-glows", extra_glow, False),
            ("v2-over-node-budget", graph(glows=16), False),
            ("v2-no-prefix", graph(pre=None), False),
            ("v2-direct", direct, False), ("v1-suffix", old_in_suffix, False),
            ("v2-foreign-port", foreign_port, False), ("v2-unequal-extents", unequal, False)):
        text = compiler.emit_semantic_graph_text(document)
        path = tmp_path / (title + ".nwgraph")
        path.write_text(text, encoding="utf-8")
        for deferred in (False, True):
            parsed, diagnostics = compiler.parse_graph_text(text, _defer_source_admission=deferred)
            assert bool(parsed and not diagnostics) == allowed, (title, deferred, diagnostics)
        native = cli_call(cli, "validate", path)
        assert (native.returncode == 0) == allowed, (title, native.stdout, native.stderr)
