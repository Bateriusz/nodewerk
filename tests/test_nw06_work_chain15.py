"""Neutral, portable RDL3 Work-chain checks. No FR data or real shader execution."""
import hashlib
import json
import re
import struct

import pytest

from test_nw06_ramp15 import (cli, cli_call, operator, ramp_graph, parsed, image_roles, half,
                              canonical_shader, _WORK, _PACK_HELPERS, _COMMON)
import nw03_compiler as compiler
import nw08_editor as editor
import nwp_package as nwp


GLOW = dict(cx=3, cy=.25, rx=4, ry=.5, sx=2.9375, sy=0,
            r=250, g=40, b=130, a=17, alpha=.75, power=8)
TONE = dict(saturation=.5, contrast=1.5, brightness=2.125)
TAIL = dict(cx=.5, cy=.5, rx=0, ry=.5, sx=0, sy=0,
            r=20, g=200, b=245, a=30, alpha=.5, power=.5)
RAMP = dict(high_a=127)


def graph(rows=(("glow_rect15", GLOW), ("tone15", TONE), ("glow_rect15", TAIL)), **ramp_params):
    source = ramp_graph(**(RAMP | ramp_params)).replace("nw.texture.ramp15@1.", "nw.texture.ramp15@2.")
    nodes, previous = [], "pattern"
    for index, (op, params) in enumerate(rows):
        node = f"work{index}"
        fields = "".join(f"  param {key} {value}\n" for key, value in params.items())
        nodes.append(f"node {node} nw.texture.{op}@1.0.0 frequency=initialization residency=logical\n"
                     f"  input source {previous}.out\n{fields}")
        previous = node
    return (source.replace("node mesh ", "".join(nodes) + "node mesh ", 1)
            .replace("  input texture pattern.out", f"  input texture {previous}.out", 1))


# Replay only the frozen emitted subset. The exact ordered helper token streams
# seal the HLSL operation/precision rules, independently of generated operands.
# A changed rule requires updating and independently rechecking the oracle.
_HELPER_DIGEST = {
    "glow": "a114e7793da232935872ea6a5907b8bb22fb1c60debfb176e3df0159c1147193",
    "tone": "c2caa76b9c72993701fd249fdec166b1e6cc6e6f5818db5115f6c5e92373a900",
}
_TOKEN = re.compile(r"[A-Za-z_][A-Za-z_0-9]*|(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?[A-Za-z_0-9]*"
                    r"|>>|<<|\+\+|!=|==|>=|<=|[{}()\[\];:?,.=+*\-/%&|<>]")


def tokens(source):
    found, pos = [], 0
    while pos < len(source):
        if source[pos] in " \t\r\n":
            pos += 1
            continue
        token = _TOKEN.match(source, pos)
        assert token, f"unrecognized Work helper token at {pos}"
        found.append(token[0])
        pos = token.end()
    return tuple(found)


def rgb(values):
    return tuple(int(x.removesuffix("u")) for x in values.split(","))


def bits(values):
    return tuple(struct.unpack("!f", int(x.removesuffix("u"), 16).to_bytes(4, "big"))[0]
                 for x in values.split(","))


def f32(n):
    return struct.unpack("!f", struct.pack("!f", n))[0]


def replay(source, x, y):
    pack = "RWBuffer<uint> Out:register(u6);\n" + _PACK_HELPERS.strip() + "\n"
    assert tokens(source[:source.index("static const")]) == tokens(pack)
    head, body = source[source.index("static const"):].split("[numthreads", 1)
    tone, glow = (), ()
    for role, name in (("tone", "ToneCurve"), ("glow", "Coverage")):
        if not head.startswith(f"static const {'int' if role == 'tone' else 'uint'} {name}["):
            continue
        m = re.match(r"static const (?:uint|int) \w+\[(\d+)\]=\{([0-9,u]+)\};", head)
        assert m
        values = rgb(m[2])
        assert len(values) == int(m[1])
        rest = head[m.end():]
        helper, new_head = rest.split("static const", 1) if "static const" in rest else (rest, "")
        digest = hashlib.sha256("\n".join(tokens(helper)).encode("ascii")).hexdigest()
        assert digest == _HELPER_DIGEST[role], f"unexpected {role} helper operations"
        if role == "tone":
            tone = values
        else:
            glow = tuple(v for w in values for v in (w & 65535, w >> 16))
        head = "static const" + new_head if new_head else ""
    assert head == ""
    canonical = canonical_shader("[numthreads" + body)
    ops = re.compile(r"c=(?:GlowWork|ToneWork)\(c,.*?\);")
    ramp = re.fullmatch(_COMMON.replace("ENTRY", "RetainedImageWorkCS") + _WORK, ops.sub("", canonical))
    assert ramp, "unexpected seed operands or packing"
    width, cells = int(ramp["width"]), int(ramp["count"])
    assert width > x >= 0 and cells//width > y >= 0
    n = lambda key: int(ramp[key])
    t = min(n("max"), max(n("min"), n("origin") + x*n("dx") + y*n("dy")))
    inv = min(n("cap"), n("top") - t)
    weights = {"t": t, "inv": inv}

    def term(k):
        return tuple(v * weights[ramp[f"weight_{k}"]] // (1 << n(f"shift_{k}"))
                     for v in rgb(ramp[f"color_{k}"]))

    color = tuple(int(ramp["scale"] or 1) * (a + b) for a, b in zip(term("a"), term("b"), strict=True))
    for op in ops.findall(canonical):
        if op.startswith("c=GlowWork"):
            m = re.fullmatch(r"c=GlowWork\(c,uint4\(([^)]+)\),pixel,"
                             r"asfloat\(uint2\(([^)]+)\)\),asfloat\(uint2\(([^)]+)\)\),"
                             r"asfloat\(uint2\(([^)]+)\)\),(\d+)u\);", op)
            assert m
            target, center, sizes, recip = rgb(m[1]), bits(m[2]), bits(m[3]), bits(m[4])
            dx, dy = [max(0, f32(abs(f32(i-a))-b)) for i, a, b in zip((x,y), center,sizes,strict=True)]
            distance = f32(f32(f32(dx**2)*recip[0]) + f32(dy*f32(dy*recip[1])))
            if distance >= 1-2**-15:
                continue
            index = round(f32(distance*32768))
            offset = int(m[5])
            if index < 32:
                fade = glow[offset+index]
            else:
                lo, rem = divmod(index, 32)
                a, b = glow[offset+32+lo:offset+34+lo]
                fade = a+(b-a)*rem//32
            t = fade//2
            color = tuple(2*(before*min(32768-t,32767)//65536+after*t//65536)
                          for before, after in zip(color,target,strict=True))
        else:
            m = re.fullmatch(r"c=ToneWork\(c,(\d+)u\);", op)
            assert m

            def apply(v):
                q, r = divmod(v, 32)
                return tone[q]+(tone[q+1]-tone[q])*r//32

            r, g, b = map(apply, color[:3])
            sat = int(m[1])
            if sat != 65536:
                maximum, minimum = max(r,g,b), min(r,g,b)
                span = maximum-minimum
                # C/C++ signed division truncates toward zero.
                h = 0 if not span else (
                    65536+int((g-b)*65536/span) if r == maximum else
                    196608+int((b-r)*65536/span) if g == maximum else
                    327680+int((r-g)*65536/span))
                span = span*sat//65536
                lo = maximum-span
                phase = h % 131072
                a = lo+max(0,phase-65536)*span//65536
                b = lo+max(0,65536-phase)*span//65536
                r,g,b = (maximum,a,b) if h < 131072 else (b,maximum,a) if h < 262144 else (a,b,maximum)
            color = (*[max(0,min(i,32767)) for i in (r,g,b)],color[3])
    return color


def test_neutral_emitted_order_and_stock_mip_tail():
    _, roles = image_roles(parsed(graph()))
    src = roles[0].hlsl
    assert roles[0].entry_point == "RetainedImageWorkCS"
    rows = tuple(tuple(replay(src,x,y) for x in range(4)) for y in range(4))
    assert rows[0][0] == (2042,2043,3457,30862)
    assert rows[1][0] == (6325,3529,5974,23466)
    assert rows[1][2] == (21440,30114,32282,5016)
    assert half(rows)[0][0] == (11733,9146,11761,22276)
    assert half(half(rows))[0][0] == (22306,22677,23319,17172)
    assert [a.hlsl for a in roles[1:]] == [a.hlsl for a in image_roles(parsed(ramp_graph()))[1][1:]]
    first, second = re.findall(r"^    (c=(?:GlowWork|ToneWork)\(c,.*\);)$", src, re.M)[:2]
    exchanged = src.replace(first, "SWAP", 1).replace(second, first, 1).replace("SWAP", second, 1)
    assert replay(exchanged,0,1) != rows[1][0]
    with pytest.raises(AssertionError, match="helper"):
        replay(src.replace("d.y*ys","d.y*d.y*inverseSquared.y",1),0,1)


def test_precisely_rounded_square_reciprocal_discriminates_emitted_work():
    params = GLOW | dict(cx=.9925674200057983, rx=1.0440316200256348,
                         sx=.02774740755558014, cy=0, sy=0,
                         r=255,g=0,b=64,a=127,alpha=1,power=.5)
    _, roles = image_roles(parsed(graph((("glow_rect15",params),), width=512, height=2,
                                        low_r=0,low_g=255,low_b=162,low_a=200,
                                        high_r=0,high_g=255,high_b=162,high_a=200,
                                        origin_q15=0,step_x_q15=0,step_y_q15=0)))
    src = roles[0].hlsl
    assert src.count("0x366adca8") == 1
    assert replay(src,245,0) == (25658,7108,10954,18352)
    assert replay(src.replace("0x366adca8","0x366adca9"),245,0) == (25656,7108,10954,18352)


def test_native_studio_edit_and_ordinary_package(cli,tmp_path,monkeypatch):
    from test_nw06_export import _export_graph

    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    initial = tmp_path / "initial.nwgraph"
    initial.write_text(graph(),encoding="utf-8")
    with compiler._verified_nw02_executable(cli, cli.parent):
        session = editor.GraphEditorSession.open(initial)
        assert session.semantic_digest_canonical
        assert set(session.parameter_names("work1")) == set(TONE)
        assert session.set_parameter("work1","brightness",["1.5"]).valid
        saved = session.save(tmp_path / "edited.nwgraph")
        reopened = editor.GraphEditorSession.open(saved)
        assert reopened.semantic_digest == session.semantic_digest
        for path in (initial,saved):
            for verb in ("validate","canonical","eval"):
                result = cli_call(cli,verb,path)
                assert result.returncode == 0,result.stdout+result.stderr
        result = cli_call(cli,"session-eval",initial,saved)
        assert result.returncode == 0,result.stdout+result.stderr
        response = json.loads(result.stdout)
        before, prior, after = (response[k]["values"] for k in ("initial","old_after_edit","after_update"))
        assert before == prior
        assert operator(before,"nw.mesh.assembly@2.0.0") == operator(after,"nw.mesh.assembly@2.0.0")
        assert operator(before,"nw.texture.tone15@1.0.0")["structural_hash"] != operator(after,"nw.texture.tone15@1.0.0")["structural_hash"]
        before_pkg, after_pkg = (_export_graph(tmp_path, path, prefix).artifacts[nwp.COMMON_PROFILE_ID].package
                                 for path, prefix in ((initial,"initial"), (saved,"edited")))
        for key in ("root_signatures", "resources", "initialization", "frame"):
            assert getattr(before_pkg, key) == getattr(after_pkg, key)
        # Portable export uses synthetic DXIL, while the actual emitted HLSL
        # below must differ only in the Work role.
        _, original = image_roles(compiler.load_graph(initial))
        _, modified = image_roles(reopened.document)
        assert [x.entry_point for x,y in zip(original,modified,strict=True) if x.hlsl != y.hlsl] == ["RetainedImageWorkCS"]


@pytest.mark.parametrize("old,new",[
    ("input source pattern.out","input source pattern.bad"),
    ("input source pattern.out","input source pattern.out\n  input source pattern.out"),
    ("input source pattern.out","input source work2.out"),
    ("nw.texture.ramp15@2.0.0","nw.texture.ramp15@1.0.0"),
    ("nw.texture.tone15@1.0.0","nw.texture.tone15@2.0.0"),
    ("nw.render.retained_passes@3.0.0","nw.render.retained_passes@2.0.0"),
    ("param cx 3","param cx 4.000000000000001"),
    ("param cx 3","param cx 0x1p0"),
    ("param cx 3","param cx 1e-9999"),
    ("param cy 0.25","param cy 1e-40"),
    ("param r 250","param r true"),
    ("param r 250","param r 250\n  param r 251"),
    ("param saturation 0.5","param saturation nan"),
    ("param contrast 1.5","param contrast 1.5 junk"),
    ("param width 4","param width 3"),
    ("input texture work2.out","input texture pattern.out"),
    ("input image render.image","input image pattern.out"),
])
def test_both_readers_reject_wrong_chain_or_scalar(cli,tmp_path,old,new):
    source=graph()
    assert old in source
    changed=source.replace(old,new,1)
    target=tmp_path/"invalid.nwgraph"
    target.write_text(changed,encoding="utf-8")
    for defer in (False,True):
        _, error=compiler.parse_graph_text(changed,_defer_source_admission=defer)
        assert error,old
    result=cli_call(cli,"validate",target)
    assert result.returncode != 0,result.stdout


def max_rows():
    for j in range(16):
        u,v=j%4,j//4
        yield "glow_rect15",dict(cx=(u+.5)/4,cy=(v+.5)/4,rx=.5+u/16,ry=.5+v/16,
                                sx=u/32,sy=v/32,r=(37*j+17)%256,g=(59*j+31)%256,
                                b=(83*j+63)%256,a=(103*j+23)%256,alpha=(16-j)/16,power=j+1)
        if j==7:
            yield "tone15",TONE


def test_max_topology_has_finite_tables_and_stock_work_roles():
    leaf,roles=image_roles(parsed(graph(tuple(max_rows()),width=1024,height=1024,
                                        origin_q15=-8192,step_x_q15=48,step_y_q15=24)))
    assert len(roles)==12
    hlsl=roles[0].hlsl
    assert "Coverage[8464]" in hlsl and "ToneCurve[1025]" in hlsl
    assert len(hlsl.encode("utf-8"))<=256*1024
    sizes={r.name:r.size_bytes for r in leaf.resources}
    assert sizes["image_work_a"]==sizes["image_work_b"]==8*1024**2
    assert sum(sizes[n] for n in ("image_work_a","image_work_b","image"))==22369620
    # Extra pointwise operators are a separate future contract, not ignored.
    for extra in (("glow_rect15",GLOW),("tone15",TONE)):
        _,err=compiler.parse_graph_text(graph((*max_rows(),extra)),_defer_source_admission=True)
        assert err


@pytest.mark.parametrize("x,cx,expected",[
    (4,1/8192,(8670,8670,8670,32764)),  # low-table entry 31
    (4,0,(8638,8638,8638,32764)),       # first regular entry 32
    (128,1/262144,(32766,32766,32766,32766)),  # exactly at cull
    (128,.00196075439453125/512,(32764,32764,32764,32764)),  # below cull; Fade64 at zero
])
def test_low_table_transition_and_exact_cull(x,cx,expected):
    color = 255 if x == 128 else 0
    params = GLOW | dict(cx=cx,cy=0,rx=.25,ry=1,sx=0,sy=0,r=255,g=255,b=255,a=255)
    ramp = {f"{end}_{c}":color for end in ("low","high") for c in "rgb"}
    _, roles=image_roles(parsed(graph((("glow_rect15",params),),width=512,height=2,
                                      high_a=255,**ramp,origin_q15=0,step_x_q15=0,step_y_q15=0)))
    assert replay(roles[0].hlsl,x,0) == expected


@pytest.mark.parametrize("rgb,expected",[
    ((64,64,64),(3102,3102,3102,16318)),
    ((200,100,200),(32767,24386,32767,16318)),
    ((100,200,200),(24386,32767,32767,16318)),
])
def test_tone_gray_ties_and_alpha(rgb,expected):
    ramp = {f"{end}_{c}":v for end in ("low","high") for c,v in zip("rgb",rgb,strict=True)}
    _,roles=image_roles(parsed(graph((("tone15",TONE),),low_a=127,
                                     **ramp,origin_q15=0,step_x_q15=0,step_y_q15=0)))
    assert replay(roles[0].hlsl,0,0) == expected


@pytest.mark.parametrize("extra",[
    "node alien nw.control.seed@1.0.0 frequency=frame\n  seed explicit 42\n",
    "node foreign nw.residency.generate_texture@1.0.0 frequency=initialization residency=gpu\n  input texture work2.out\n",
])
def test_both_readers_reject_foreign_owner(cli,tmp_path,extra):
    changed=graph()+"\n"+extra
    _,errors=compiler.parse_graph_text(changed,_defer_source_admission=True)
    assert any("sole closed" in d["message"] for d in errors)
    path=tmp_path/"foreign.nwgraph"
    path.write_text(changed,encoding="utf-8")
    result=cli_call(cli,"validate",path)
    assert result.returncode != 0 and "sole closed" in result.stdout+result.stderr


def test_catalog_versions_match_native_and_compiler_boundary():
    from pathlib import Path
    from schema_validator import SchemaValidationError, validate_instance

    root = Path(__file__).resolve().parents[1]
    definition = json.loads((root / "schemas/nw06-operator-contracts.schema.json").read_text())
    contract = json.loads((root / "schemas/nw06-operator-contracts.v1.json").read_text())
    validate_instance(contract, definition)
    for name, admitted in (("ramp15", ("1.0.0", "2.0.0")),
                           ("glow_rect15", ("1.0.0",)), ("tone15", ("1.0.0",))):
        rows = [r for r in contract["operators"] if r["operator_id"] == f"nw.texture.{name}"]
        assert tuple(r["operator_version"] for r in rows) == admitted
        for rejected in sorted({"2.0.0", "3.0.0", "16.0.0"} - set(admitted)):
            sample = {"operators": [r | {"operator_version": rejected} if r is rows[0] else r
                                    for r in contract["operators"]]}
            with pytest.raises(SchemaValidationError, match="operator_(?:id|version)"):
                validate_instance(contract | sample, definition)

def test_work_decimal_admission_and_save_reopen_in_comma_locale(cli, tmp_path, record_property):
    import locale
    import os
    from pathlib import Path
    import subprocess

    root = Path(__file__).resolve().parents[1]
    core = root / "src/graph/nw_graph.cpp"
    driver = tmp_path / "work_locale.cpp"
    driver.write_text("#include " + json.dumps(core.with_suffix(".h").as_posix()) + "\n" + r'''
#include <clocale>
#include <fstream>
#include <iostream>
#include <iterator>
#include <string>
#include <string_view>

static std::string read(const char* path) {
    std::ifstream in(path, std::ios::binary);
    return {std::istreambuf_iterator<char>(in), {}};
}

int main(int argc, char** argv) {
    if (argc != 4) return 2;
    using namespace nw::graph;
    const auto registry = OperatorRegistry::CreateDefault();
    const auto text = read(argv[1]);
    std::setlocale(LC_NUMERIC, "C");
    const auto baseline = AuthoringSession(registry).ApplyEdit(text);
    if (!baseline.ok()) return 3;

    std::string numeric_locale;
    for (const char* candidate : {"de_DE.utf8", "de_DE.UTF-8", "de_DE", "German_Germany.1252",
                                  "German_Germany", "fr_FR.UTF-8"}) {
        const char* actual = std::setlocale(LC_NUMERIC, candidate);
        if (actual && std::string_view(std::localeconv()->decimal_point) == ",") {
            numeric_locale = candidate;
            break;
        }
    }
    if (numeric_locale.empty()) {
        std::setlocale(LC_NUMERIC, "C");
        std::cout << "numeric=UNSUPPORTED point=.\n";
    } else {
        std::cout << "numeric=" << numeric_locale << " point=" << std::localeconv()->decimal_point << '\n';
    }

    auto parsed = ParseGraphText(text, registry);
    if (!parsed.ok()) return 4;
    const auto admitted = ValidateGraphDocument(*parsed.document, registry);
    if (!admitted.ok() || admitted.snapshot->semantic_digest() != baseline.snapshot->semantic_digest() ||
        admitted.snapshot->canonical_text() != baseline.snapshot->canonical_text()) return 5;

    const auto invalid = ParseGraphText(read(argv[2]), registry);
    bool rejected_cy = false;
    for (const auto& diagnostic : invalid.diagnostics) {
        if (diagnostic.source.port_id == "cy" && diagnostic.source.operator_id == "nw.texture.glow_rect15")
            rejected_cy = true;
    }
    if (invalid.ok() || !rejected_cy) return 6;

    const auto saved = EmitDocumentText(*parsed.document);
    if (saved.find("  param cy 0.25\n") == std::string::npos) return 7;
    std::ofstream out(argv[3], std::ios::binary);
    out << saved;
    if (!out) return 8;
    AuthoringSession reopen(registry);
    const auto reloaded = reopen.ApplyEdit(saved);
    if (!reloaded.ok() || reloaded.snapshot->semantic_digest() != admitted.snapshot->semantic_digest() ||
        reloaded.snapshot->canonical_text() != admitted.snapshot->canonical_text()) return 9;
    std::cout << "digest=" << reloaded.snapshot->semantic_digest() << '\n';
}
''', encoding="utf-8")
    cl = compiler._active_windows_digest_tools() if os.name == "nt" else None
    cxx = str(cl[0]) if cl else compiler._nw02_digest_compiler() if os.name != "nt" else None
    binary = tmp_path / ("work_locale.exe" if os.name == "nt" else "work_locale")
    # The ordinary CLI does not activate a process locale; this private driver
    # links the same graph implementation once and owns all locale test arms.
    assert cxx and compiler._compile_nw02_digest_binary(cxx,[core,driver],binary,cwd=tmp_path)
    good, bad, saved = (tmp_path / f"{n}.nwgraph" for n in ("dot", "comma", "native-saved"))
    source = graph().replace("  param cy 0.25\n", "  param cy +2.5e-1\n", 1)
    good.write_text(source, encoding="utf-8")
    bad.write_text(source.replace("+2.5e-1","0,25",1), encoding="utf-8")
    result = subprocess.run([binary,good,bad,saved], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, (result.returncode, result.stdout, result.stderr)
    observation, digest = result.stdout.splitlines()
    matched = re.fullmatch(r"numeric=(.+) point=([.,])", observation)
    assert matched
    name, point = matched.groups()
    assert (name == "UNSUPPORTED") == (point == ".")
    record_property("work15_numeric_locale", observation)
    print(observation, flush=True)

    original = locale.setlocale(locale.LC_NUMERIC)
    try:
        locale.setlocale(locale.LC_NUMERIC, "C" if name == "UNSUPPORTED" else name)
        assert locale.localeconv()["decimal_point"] == point
        for defer in (False, True):
            document, errors = compiler.parse_graph_text(source, _defer_source_admission=defer)
            assert document is not None and not errors
            _, errors = compiler.parse_graph_text(bad.read_text(encoding="utf-8"),
                                                  _defer_source_admission=defer)
            assert any("cy" in d["message"] for d in errors)
        with compiler._verified_nw02_executable(cli, cli.parent):
            session = editor.GraphEditorSession.open(good)
            edited = session.save(tmp_path / "python-saved.nwgraph")
            assert editor.GraphEditorSession.open(edited).semantic_digest == session.semantic_digest
            assert digest == "digest=" + session.semantic_digest
    finally:
        locale.setlocale(locale.LC_NUMERIC, original)
