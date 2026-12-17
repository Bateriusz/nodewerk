"""Neutral RDL3 ramp tests through ordinary authoring, compilation and package readers."""

from dataclasses import replace
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_ramp15 as ramp15
import nw06_retained as retained
import nw08_editor as editor
import nwp_package as nwp

DONOR = ROOT / "fixtures/graphs/channels15/neutral-static-lit.nwgraph"
PARAMS = dict(width=4, height=4, low_r=17, low_g=31, low_b=63, low_a=255,
              high_r=235, high_g=200, high_b=145, high_a=255,
              origin_q15=-8192, step_x_q15=16384, step_y_q15=8192)


def ramp_graph(**changes):
    base = DONOR.read_text(encoding="utf-8")
    _, marker, tail = base.partition("node pattern nw.texture.channels15@2.0.0")
    assert marker and "\nnode mesh " in tail
    begin = base.partition(marker)[0]
    rest = tail[tail.index("\nnode mesh "):]
    fields = "\n".join(f"  param {key} {value}" for key, value in {**PARAMS, **changes}.items())
    return (begin + "node pattern nw.texture.ramp15@1.0.0 frequency=initialization "
            + "residency=logical\n" + fields + rest)


def parsed(text):
    document, diagnostics = compiler.parse_graph_text(text)
    assert not diagnostics, diagnostics
    return document


def image_roles(document):
    leaf = retained.lower_program(document)
    return leaf, [role.generated for role in leaf.shaders if role.generated.entry_point.startswith("RetainedImage")]


def expand(code):
    return code * 128 + code // 2


def oracle(recipe):
    def texel(x, y):
        t = max(0, min(32767, recipe.origin + x * recipe.step_x + y * recipe.step_y))
        c0 = min(32767, 32768 - t)
        return tuple(2 * (expand(low) * c0 // 65536 + expand(high) * t // 65536)
                     for low, high in zip(recipe.low, recipe.high, strict=True))

    base = tuple(tuple(texel(x, y) for x in range(recipe.width)) for y in range(recipe.height))
    return base


def half(rows):
    return tuple(tuple(tuple(
        (sum(rows[y + dy][x + dx][c] for dx in range(2) for dy in range(2)) + 2) // 4
        for c in range(4)) for x in range(0, len(rows[0]), 2)) for y in range(0, len(rows), 2))


def packed(row):
    return bytes(c >> 7 for c in row).hex()



# Decode only the emitted image kernels of the neutral graph, not arbitrary HLSL.
# Complete matches make unsupported shader syntax a test failure. The layout
# helpers below are frozen shader semantics, not imported compiler constants.
_PACK_HELPERS = """
uint4 Decode15(uint2 p){return uint4(p.x&65535u,p.x>>16,p.y&65535u,p.y>>16);}
uint2 Pack15(uint4 c){return uint2(c.x|(c.y<<16),c.z|(c.w<<16));}
uint4 Decode8(uint p){return (p >> uint4(0,8,16,24)) & 255;}
uint Pack8(uint4 c){return c.x|(c.y<<8)|(c.z<<16)|(c.w<<24);}
"""
_COMMON = (r"\[numthreads\(64,1,1\)\]void ENTRY\(uint3 thread:SV_DispatchThreadID\)\{"
           r"uint i=thread\.x;if\(i>=(?P<count>[0-9]+)u\)return;"
           r"int2 pixel=int2\(i%(?P<width>[0-9]+)u,i/(?P=width)u\);")
_WRITE_SCRATCH = r"uint2 packed=Pack15\(c\);Dst\[2u\*i\]=packed\.x;Dst\[2u\*i\+1u\]=packed\.y;"
_READ_SCRATCH = r"Decode15\(uint2\(Src\[j\],Src\[j\+1u\]\)\)"
_RGBA = r"[0-9]+u,[0-9]+u,[0-9]+u,[0-9]+u"


def weighted(name):
    return (rf"\(\(uint4\((?P<color_{name}>{_RGBA})\)\*(?P<weight_{name}>inv|t)\)"
            rf">>(?P<shift_{name}>[0-9]+)u\)")


_WORK = (
    r"int q=(?P<origin>-?[0-9]+)\+\((?P<dx>-?[0-9]+)\)\*pixel\.x\+\((?P<dy>-?[0-9]+)\)\*pixel\.y;"
    r"uint t=uint\(clamp\(q,(?P<min>[0-9]+),(?P<max>[0-9]+)\)\);"
    r"uint inv=min\((?P<top>[0-9]+)u-t,(?P<cap>[0-9]+)u\);"
    r"uint4 c=(?:(?P<scale>[0-9]+)u\*)?\(" +
    weighted("a") + r"\+" + weighted("b") + r"\);"
    r"uint2 packed=Pack15\(c\);Out\[2u\*i\]=packed\.x;Out\[2u\*i\+1u\]=packed\.y;\}"
)
_STORE = (r"uint j=2u\*i;uint4 c=" + _READ_SCRATCH + ";" + _WRITE_SCRATCH +
          r"Image\[i\]=Pack8\(c>>(?P<pack>[0-9]+)\);\}")
_MIP = (
    r"uint2 p=uint2\(pixel\)\*2u;uint4 sum=0u;"
    r"\[unroll\]for\(uint y=0;y<2u;\+\+y\)\[unroll\]for\(uint x=0;x<2u;\+\+x\)\{"
    r"uint j=2u\*\(p\.x\+x\+\(p\.y\+y\)\*(?P<previous_width>[0-9]+)u\);"
    r"sum\+=(?:\(" + _READ_SCRATCH + r">>(?P<discard>[0-9]+)u\)|" + _READ_SCRATCH + r");\}"
    r"uint4 c=(?P<rescale>\()?\(sum\+(?P<bias>[0-9]+)u\)>>(?P<reduce>[0-9]+)"
    r"(?(rescale)\)<<(?P<restore>[0-9]+)u);" + _WRITE_SCRATCH +
    r"Image\[(?P<offset>[0-9]+)u\+i\]=Pack8\(c>>(?P<pack>[0-9]+)\);\}"
)


# This small lexer preserves lexical identity, not HLSL syntax. Capture whole
# words/numeric spellings and compound punctuation before the closed recognizer;
# a split identifier, numeral, or operator must never be joined by whitespace
# normalization. Comments and tokens outside this small surface are rejected.
_LEXEME = re.compile(
    r"[A-Za-z_][A-Za-z_0-9]*|(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?[A-Za-z_0-9]*"
    r"|>>=|<<=|>>|<<|\+\+|--|[+\-*/%&|^<>=!]=|&&|\|\||//|/\*|\*/"
    r"|[{}()\[\];:.,=+*\-/%&|<>]"
)


def shader_tokens(source):
    pos = 0
    while pos < len(source):
        if source[pos] in " \t\r\n":
            pos += 1
            continue
        token = _LEXEME.match(source, pos)
        assert token and token[0] not in ("//", "/*", "*/"), f"unsupported neutral kernel token at {pos}"
        yield token[0]
        pos = token.end()


def canonical_shader(source):
    tokens = tuple(shader_tokens(source))
    result = []
    previous = ""
    for token in tokens:
        if previous and _LEXEME.match(previous + token).end() > len(previous):
            result.append(" ")
        result.append(token)
        previous = token
    canonical = "".join(result)
    assert tuple(shader_tokens(canonical)) == tokens, "neutral kernel token boundaries changed"
    return canonical


def replay_neutral_kernels(roles):
    """Evaluate the closed Work/Store/Mip source subset on CPU, not actual DXIL."""
    assert 3 <= len(roles) <= 6
    banks, image, levels = {}, {}, []

    def pack15(rgba):
        assert len(rgba) == 4 and all(0 <= c <= 65535 for c in rgba)
        r, g, b, a = rgba
        return r | (g << 16), b | (a << 16)

    def unpack15(words):
        a, b = words
        return a & 65535, a >> 16, b & 65535, b >> 16

    for index, shader in enumerate(roles):
        work, store = index == 0, index == 1
        entry = "RetainedImage" + ("WorkCS" if work else "Store15CS" if store else "Mip15CS")
        assert shader.entry_point == entry and shader.target == "cs_6_0"
        declarations = (r"RWBuffer<uint>Out:register\(u(?P<dst>[67])\);" if work else
                        r"RWBuffer<uint>Src:register\(u(?P<src>[67])\);"
                        r"RWBuffer<uint>Dst:register\(u(?P<dst>[67])\);"
                        r"RWBuffer<uint>Image:register\(u8\);")
        match = re.fullmatch(
            declarations + re.escape(canonical_shader(_PACK_HELPERS)) +
            _COMMON.replace("ENTRY", entry) + (_WORK if work else _STORE if store else _MIP),
            canonical_shader(shader.hlsl),
        )
        assert match, f"unrecognized neutral kernel {index}: {entry}"
        n, w, dst = (int(match[k]) for k in ("count", "width", "dst"))
        assert 1 <= w <= n <= 16 and n % w == 0  # This adapter never sizes product buffers.
        old = []
        if not work:
            src = int(match["src"])
            assert src != dst and src == previous_dst
            old = banks[src]
        if work:
            assert dst == 6
        if store:
            assert (n, w) == (previous_n, previous_w)
        if not work and not store:
            assert int(match["previous_width"]) == previous_w == 2 * w
            assert n * 4 == previous_n and int(match["offset"]) == len(image)

        def number(key, default=0):
            return int(match[key]) if match[key] is not None else default

        result = []
        for i in range(n):
            x, y = i % w, i // w
            if work:
                q = number("origin") + number("dx") * x + number("dy") * y
                t = max(number("min"), min(number("max"), q))
                weights = {"t": t, "inv": min(number("cap"), number("top") - t)}

                def term(name):
                    c = [int(v[:-1]) for v in match["color_" + name].split(",")]
                    return [(v * weights[match["weight_" + name]]) >> number("shift_" + name) for v in c]

                rgba = tuple(number("scale", 1) * (a + b) for a, b in zip(term("a"), term("b"), strict=True))
            elif store:
                rgba = unpack15(old[i])
            else:
                taps = [unpack15(old[2 * x + dx + (2 * y + dy) * previous_w])
                        for dy in range(2) for dx in range(2)]
                rgba = tuple(((sum(p[c] >> number("discard") for p in taps) + number("bias"))
                              >> number("reduce")) << number("restore") for c in range(4))
            result.append(pack15(rgba))
            if not work:
                offset = 0 if store else number("offset")
                assert offset + i not in image
                image[offset + i] = bytes(c >> number("pack") for c in rgba)
        banks[dst] = result
        levels.append(tuple(unpack15(p) for p in result))
        previous_n, previous_w, previous_dst = n, w, dst
    return tuple(levels), tuple(image[i] for i in range(len(image)))


def assert_neutral_replay(observed, base):
    def flatten(rows):
        return tuple(pixel for row in rows for pixel in row)

    flat_base, mip1, mip2 = flatten(base), flatten(half(base)), flatten(half(half(base)))
    levels, packed_image = observed
    assert levels == (flat_base, flat_base, mip1, mip2), "emitted packed-15 levels differ from neutral oracle"
    expected_packed = tuple(bytes.fromhex(packed(pixel)) for pixel in (*flat_base, *mip1, *mip2))
    assert packed_image == expected_packed, "emitted packed-8 image differs from neutral oracle"



def test_neutral_integer_codes_and_real_work_store_mips():
    document = parsed(ramp_graph())
    r = ramp15.read(document.nodes["pattern"])
    base = oracle(r)
    for x, y, expected, octets in (
            (0, 0, (2182, 3982, 8094, 32766), "111f3fff"),
            (1, 0, (9186, 9410, 10728, 32764), "474953ff"),
            (1, 1, (16190, 14840, 13362, 32764), "7e7368ff"),
            (3, 0, (30196, 25698, 18630, 32766), "ebc891ff")):
        assert base[y][x] == expected and packed(expected) == octets
    mip = half(base)
    assert mip[0][0] == (7435, 8054, 10070, 32765) and packed(mip[0][0]) == "3a3e4eff"
    early_pack = tuple(tuple(tuple(c >> 7 for c in v) for v in row) for row in base)
    assert bytes(half(early_pack)[0][0]).hex() == "3a3f4eff"
    assert packed(half(mip)[0][0]) == "a79377ff"

    # Distinguishing neutral controls: transpose slopes, reverse a slope, swap
    # endpoints or red/blue, preserve the clamped low alpha rather than force 1.
    for change in (dict(step_x_q15=8192, step_y_q15=16384), dict(step_x_q15=-16384),
                   dict(low_r=63, low_b=17), dict(low_r=235, high_r=17), dict(high_a=0)):
        changed = oracle(ramp15.read(parsed(ramp_graph(**change)).nodes["pattern"]))
        assert changed != base
    assert base[0][0][3] != 32767 and base[0][1][3] != base[0][0][3]

    leaf, roles = image_roles(document)
    assert [r.entry_point for r in roles] == ["RetainedImageWorkCS", "RetainedImageStore15CS",
                                        "RetainedImageMip15CS", "RetainedImageMip15CS"]
    assert_neutral_replay(replay_neutral_kernels(roles), base)
    resource = {r.name: r.size_bytes for r in leaf.resources}
    assert resource["image_work_a"] == resource["image_work_b"] == 128 and resource["image"] == 84



@pytest.mark.parametrize("mutation", ["same-endpoint", "missing-double", "premature-pack", "wrong-output-shift"])
def test_generated_arithmetic_mutations_fail_the_neutral_oracle(mutation):
    document = parsed(ramp_graph())
    base = oracle(ramp15.read(document.nodes["pattern"]))
    _, roles = image_roles(document)
    if mutation == "same-endpoint":
        # Both terms use a valid vector; checking only for the low literal
        # and for the presence of t does not distinguish this wrong shader.
        source = roles[0].hlsl
        low = re.search(r"uint4\([0-9u,]+\)(?=\*inv)", source)
        high = re.search(r"uint4\([0-9u,]+\)(?=\*t)", source)
        assert low and high and low.group() != high.group()
        roles[0] = replace(roles[0], hlsl=source[:high.start()] + low.group() + source[high.end():])
    elif mutation == "missing-double":
        source = roles[0].hlsl
        assert source.count("uint4 c=2u*") == 1
        roles[0] = replace(roles[0], hlsl=source.replace("uint4 c=2u*", "uint4 c="))
    elif mutation == "wrong-output-shift":
        assert roles[1].hlsl.count("Image[i]=Pack8(c>>7);") == 1
        roles[1] = replace(roles[1], hlsl=roles[1].hlsl.replace("Image[i]=Pack8(c>>7);", "Image[i]=Pack8(c>>8);"))
    else:
        # Average 8-bit input and expand again instead of reducing 15-bit
        # source channels. This leaves level zero untouched.
        source = roles[2].hlsl
        assert source.count("sum+=Decode15(uint2(Src[j],Src[j+1u]));") == 1
        assert source.count("uint4 c=(sum+2u)>>2;") == 1
        roles[2] = replace(roles[2], hlsl=source
                           .replace("sum+=Decode15(uint2(Src[j],Src[j+1u]));",
                                    "sum+=(Decode15(uint2(Src[j],Src[j+1u]))>>7u);")
                           .replace("uint4 c=(sum+2u)>>2;", "uint4 c=((sum+2u)>>2)<<7u;"))
    # The changed shader must still parse. A grammar rejection is not counted
    # as catching a semantic mutation.
    observed = replay_neutral_kernels(roles)
    if mutation == "premature-pack":
        assert observed[1][16].hex() == "3a3f4eff"
    mismatch = "packed-8 image differs" if mutation == "wrong-output-shift" else "packed-15 levels differ"
    with pytest.raises(AssertionError, match=mismatch):
        assert_neutral_replay(observed, base)



@pytest.mark.parametrize("token,split", [
    ("uint4 c=", "uint 4 c="),
    ("(8192)*pixel.y", "(81 92)*pixel.y"),
    ("*inv)>>16u)", "*inv)> >16u)"),
])
def test_generated_kernel_rejects_split_tokens(token, split):
    _, roles = image_roles(parsed(ramp_graph()))
    source = roles[0].hlsl
    assert source.count(token) == 1
    roles[0] = replace(roles[0], hlsl=source.replace(token, split))
    with pytest.raises(AssertionError, match="unrecognized neutral kernel"):
        replay_neutral_kernels(roles)


def test_generated_kernel_allows_intertoken_formatting():
    doc = parsed(ramp_graph())
    _, roles = image_roles(doc)
    formatted = [replace(role, hlsl=" \n\t".join(shader_tokens(role.hlsl))) for role in roles]
    assert any(a.hlsl != b.hlsl for a, b in zip(roles, formatted, strict=True))
    assert_neutral_replay(replay_neutral_kernels(formatted), oracle(ramp15.read(doc.nodes["pattern"])))


@pytest.mark.parametrize("width,height,mip_count", [(2, 2, 1), (8, 2, 1), (1_024, 1_024, 10)])
def test_admitted_extent_and_rectangular_tail(width, height, mip_count):
    d = parsed(ramp_graph(width=width, height=height, origin_q15="+000", step_x_q15=1048576, step_y_q15=-1048576))
    r = ramp15.read(d.nodes["pattern"])
    leaf, roles = image_roles(d)
    assert [role.entry_point for role in roles[2:]] == ["RetainedImageMip15CS"] * mip_count
    assert r.origin == 0 and (r.step_x, r.step_y) == (1048576, -1048576)
    assert (abs(r.origin) + abs(r.step_x) * (width - 1) + abs(r.step_y) * (height - 1)) < (1 << 31)
    sizes = {row.name: row.size_bytes for row in leaf.resources}
    assert sizes["image_work_a"] == sizes["image_work_b"] == 8 * width * height
    assert sizes["image"] == 4 * sum((width >> i) * (height >> i) for i in range(mip_count + 1))


@pytest.fixture(scope="module")
def cli():
    path = compiler._ensure_nw02_digest_binary()
    assert path is not None, "real C++20 NW02 graph helper must build"
    return path.resolve()


def cli_call(cli, *args):
    return subprocess.run([str(cli), *map(str, args)], check=False,
                          capture_output=True, text=True, timeout=30)


def operator(rows, identifier):
    return next(row for row in rows if row["operator"] == identifier)


def test_native_eval_studio_save_reopen_and_ordinary_package(cli, tmp_path, monkeypatch):
    from test_nw06_export import _export_graph

    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    source = tmp_path / "ramp.nwgraph"
    source.write_text(ramp_graph(), encoding="utf-8")
    legacy = DONOR.read_text(encoding="utf-8")
    assert source.read_text(encoding="utf-8").split("\nnode mesh ", 1)[1] == legacy.split("\nnode mesh ", 1)[1]
    with compiler._verified_nw02_executable(cli, cli.parent):
        session = editor.GraphEditorSession.open(source)
        initial = session.semantic_digest
        assert session.semantic_digest_canonical
        assert set(session.parameter_names("pattern")) == set(PARAMS)
        assert session.set_parameter("pattern", "step_y_q15", ["-8192"]).valid
        edited = session.save(tmp_path / "ramp-edited.nwgraph")
        reopened = editor.GraphEditorSession.open(edited)
        assert reopened.semantic_digest_canonical and reopened.semantic_digest == session.semantic_digest != initial
        for file, digest in ((source, initial), (edited, reopened.semantic_digest)):
            assert cli_call(cli, "validate", file).returncode == 0
            assert cli_call(cli, "digest", file).stdout.strip() == digest
            assert cli_call(cli, "canonical", file).returncode == 0
            e = cli_call(cli, "eval", file)
            assert e.returncode == 0 and json.loads(e.stdout)["semantic_digest"] == digest

        s = cli_call(cli, "session-eval", source, edited)
        assert s.returncode == 0, s.stdout + s.stderr
        activity = json.loads(s.stdout)
        assert activity["old_snapshot_after_edit"] == activity["initial_digest"] == initial
        pre, old, post = (activity[k]["values"] for k in ("initial", "old_after_edit", "after_update"))
        assert pre == old
        prior, after = (operator(values, "nw.texture.ramp15@1.0.0") for values in (pre, post))
        assert after["port"] == prior["port"] == "out"
        assert after["residency"] == prior["residency"] == "logical"
        assert after["type"] == prior["type"] == "texture_recipe"
        assert prior["structural_hash"] != after["structural_hash"]
        assert "nw.texture.ramp15:" + after["structural_hash"] in after["value"]
        assert operator(pre, "nw.mesh.assembly@2.0.0") == operator(post, "nw.mesh.assembly@2.0.0")

        before, after = (_export_graph(tmp_path, file, prefix).artifacts[nwp.COMMON_PROFILE_ID].package
                         for file, prefix in ((source, "initial"), (edited, "edited")))
        # _export_graph supplies synthetic DXIL/PE, not a WARP or GPU result.
        assert before.flags == after.flags == 0
        assert before.resources == after.resources and before.root_signatures == after.root_signatures
        assert before.initialization == after.initialization and before.frame == after.frame
        assert before.shaders == after.shaders  # The synthetic DXC returns the same container.
        original_roles = retained.lower_program(compiler.load_graph(source)).shaders
        edited_roles = retained.lower_program(reopened.document).shaders
        changed = [a.generated.entry_point for a, b in zip(original_roles, edited_roles, strict=True)
                   if a.generated.hlsl != b.generated.hlsl]
        assert changed == ["RetainedImageWorkCS"]
        decoded = nwp.decode_package(nwp.encode_package(after), allow_dev=True)
        leaf = retained.lower_program(reopened.document)
        assert decoded.resources == list(leaf.resources) and decoded.initialization == list(leaf.initialization)
        assert decoded.frame[:-1] == list(leaf.frame_body)


@pytest.mark.parametrize("before,after", [
    ("input texture pattern.out", "input texture pattern.wrong"),
    ("input texture pattern.out", "input texture mesh.out"),
    ("input texture pattern.out", "input texture pattern.out\n  input texture pattern.out"),
    ("input mesh mesh.out", "input mesh pattern.out"),
    ("input image render.image", "input image mesh.out"),
    ("nw.render.retained_passes@3.0.0", "nw.render.retained_passes@2.0.0"),
    ("nw.mesh.assembly@2.0.0", "nw.mesh.assembly@1.0.0"),
    ("nw.texture.ramp15@1.0.0", "nw.texture.ramp15@2.0.0"),
    ("frequency=initialization residency=logical\n  param width",
     "frequency=frame residency=logical\n  param width"),
    ("param width 4", "param width 3"),
    ("param low_r 17", "param low_r 256"),
    ("param low_r 17", "param low_r 17.0"),
    ("param low_r 17", "param low_r false"),
    ("param low_r 17", 'param low_r "17 0"'),
    ("param low_r 17", "param low_r 17\n  param low_r 18"),
    ("param low_r 17", "param alien 17"),
    ("  param low_r 17\n", ""),
    ("param step_x_q15 16384", "param step_x_q15 1048577"),
    ("param step_x_q15 16384", "param step_x_q15 9223372036854775808"),
])
def test_native_and_both_python_admissions_reject_mutations(cli, tmp_path, before, after):
    source = ramp_graph()
    assert source.count(before) == 1
    changed = source.replace(before, after)
    path = tmp_path / "invalid.nwgraph"
    path.write_text(changed, encoding="utf-8")
    for deferred in (False, True):
        _, errors = compiler.parse_graph_text(changed, _defer_source_admission=deferred)
        assert errors, before
    for verb in ("validate", "digest", "canonical", "eval"):
        result = cli_call(cli, verb, path)
        assert result.returncode != 0, result.stdout


@pytest.mark.parametrize("case", ["foreign-use", "second-use", "second-ramp", "dead-node", "unowned",
                                  "legacy-with-v3-sidecar", "missing-present"])
def test_reciprocal_ownership_survives_deferred_source_admission(cli, tmp_path, case):
    s = ramp_graph()
    pattern = "node pattern " + s.split("\nnode pattern ", 1)[1].split("\nnode mesh ", 1)[0]
    render = "node render " + s.split("\nnode render ", 1)[1].split("\nnode present ", 1)[0]
    if case == "foreign-use":
        s += ("\nnode generated nw.residency.generate_texture@1.0.0 frequency=initialization residency=gpu\n"
              "  input texture pattern.out\n")
    elif case == "second-use":
        s += "\n" + render.replace("node render ", "node second ", 1) + "\n"
    elif case == "second-ramp":
        s += "\n" + pattern.replace("node pattern ", "node second ", 1) + "\n"
    elif case == "dead-node":
        s += "\nnode scalar nw.control.seed@1.0.0 frequency=frame\n  seed explicit 42\n"
    elif case == "unowned":
        s = s.replace("  input texture pattern.out\n", "")
    elif case == "legacy-with-v3-sidecar":
        s = s.replace("nw.render.retained_passes@3.0.0", "nw.render.retained_passes@2.0.0").replace(
            "  param sampling uv0_wrap_aniso4_v1\n", "")
        s += "\n" + render.replace("node render ", "node second ", 1).replace(
            "  input texture pattern.out\n", "") + "\n"
    else:
        s = s.split("\nnode present ", 1)[0] + "\n"
    path = tmp_path / "invalid-ownership.nwgraph"
    path.write_text(s, encoding="utf-8")
    _, errors = compiler.parse_graph_text(s, _defer_source_admission=True)
    assert any("ramp15 requires a sole closed" in d["message"] for d in errors), errors
    result = cli_call(cli, "validate", path)
    assert result.returncode != 0
    assert "ramp15 requires a sole closed" in result.stdout + result.stderr
