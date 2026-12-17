"""Portable Add v2 owner/Work tests; no DXC or device claims.

The owner is exercised on typed graph records until the public registry and
Studio can admit the version. Tests replay the simple neutral texel from the
actual emitted Work text and table bytes, not a pre-computed left/Add image.
"""
from dataclasses import replace
import hashlib
from pathlib import Path
import re
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from nw03_compiler import GraphNode, emit_semantic_graph_text, parse_graph_text
from nw06_retained_contract import ADD15, GLOW15, PERLIN15, RAMP15, TONE15
from nw06_work_chain15 import owned_source, owned_suffix_source, work_stage

GLOW = dict(cx=.75, cy=.003999962471425533, rx=2.243000030517578, ry=.2369999885559082,
            sx=0, sy=0, r=6, g=13, b=18, a=255, alpha=1, power=.5)
TONE = dict(saturation=1, contrast=1)
PERLIN = dict(frequency=1, octaves=1, seed=3, amplitude=1, gamma=1, fadeoff=.5)
DONOR = ROOT / "fixtures/graphs/channels15/neutral-static-lit.nwgraph"


def channel_fields(low, high):
    return {f"{end}_{channel}": value
            for end, channels in (("low", low), ("high", high))
            for channel, value in zip("rgba", channels, strict=True)}


def graph(*, pre=.5, post=1.25, glows=0, version="2.0.0", size=16, perlin=None, prefix_glow=GLOW):
    doc, diagnostics = parse_graph_text(DONOR.read_text(encoding="utf-8"))
    assert not diagnostics, diagnostics
    assert doc is not None
    nodes = doc.nodes

    def add(name, operator, arguments, inputs=(), version="1.0.0"):
        nodes[name] = GraphNode(name, operator, version, "initialization", "logical",
                                {k: [str(v)] for k, v in arguments.items()}, dict(inputs))

    extent = dict(width=size, height=size)
    add("pattern", RAMP15, {
        **extent, **channel_fields((80, 100, 120, 255), (1, 2, 3, 10)),
        "origin_q15": 0, "step_x_q15": 0, "step_y_q15": 0,
    }, version="2.0.0")
    previous = "pattern"
    if pre is not None:
        add("pre", TONE15, TONE | {"brightness": pre}, [("source", (previous, "out"))])
        previous = "pre"
    for j in range(glows):
        name = f"prefix_{j}"
        add(name, GLOW15, prefix_glow, [("source", (previous, "out"))])
        previous = name
    add("noise", PERLIN15, {**extent, **(PERLIN if perlin is None else perlin),
                            **channel_fields((16, 32, 8, 255), (32, 48, 24, 255))})
    add("join", ADD15, {}, [("left", (previous, "out")), ("right", ("noise", "out"))], version)
    terminal = "join"
    if version != "1.0.0":
        add("glow", GLOW15, GLOW, [("source", ("join", "out"))])
        add("post", TONE15, TONE | {"brightness": post}, [("source", ("glow", "out"))])
        terminal = "post"
    nodes["render"].inputs["texture"] = (terminal, "out")
    return doc


def integers(value):
    return tuple(int(v.rstrip("u")) for v in value.split(","))


def numbers(value):
    return tuple(struct.unpack(">f", bytes.fromhex(v.removeprefix("0x").removesuffix("u")))[0]
                 for v in value.split(","))


def table(source, name):
    hits = re.findall(rf"static const (?:int|uint) {name}\[(\d+)\]=\{{([0-9,u]+)\}};", source)
    assert len(hits) == 1, name
    size, body = hits[0]
    values = integers(body)
    assert int(size) == len(values)
    return values


def fade(a, b, weight):
    return tuple(2 * (u * min(32767, 32768 - weight) // 65536 + v * weight // 65536)
                 for u, v in zip(a, b, strict=True))


def glow_texel(line, coverage, before, x, y):
    glow = re.fullmatch(r"c=GlowWork\(c,uint4\(([^)]+)\),pixel,"
                        r"asfloat\(uint2\(([^)]+)\)\),asfloat\(uint2\(([^)]+)\)\),"
                        r"asfloat\(uint2\(([^)]+)\)\),(\d+)u\);", line)
    assert glow, line
    color, center, half, inverse = integers(glow[1]), numbers(glow[2]), numbers(glow[3]), numbers(glow[4])
    offset = int(glow[5])

    def f32(v):
        return struct.unpack(">f", struct.pack(">f", v))[0]

    dx, dy = [max(0, f32(abs(f32(i - c)) - h)) for i, c, h in zip((x, y), center, half, strict=True)]
    d = f32(f32(f32(dx * dx) * inverse[0]) + f32(dy * f32(dy * inverse[1])))
    if d >= 1 - 2**-15:
        return before, None, None
    index = round(f32(d * 32768))
    if index < 32:
        fade_value = coverage[offset + index]
    else:
        j, fraction = divmod(index, 32)
        a, b = coverage[offset + 32 + j:offset + 34 + j]
        fade_value = a + (b - a) * fraction // 32
    return fade(before, color, fade_value // 2), index, fade_value


def work_at_neutral_origin(source):
    """Match only the emitted neutral operations; an unknown operation fails."""
    head, body = source.split("[numthreads", 1)
    tone_table = table(head, "ToneCurveSuffix")
    offsets = {name: int(i) for name, i in re.findall(
        r"uint4 (ToneWork(?:Pre|Post))\(uint4 c,uint sat\)\{return ToneWorkSuffix\(c,sat,(\d+)u\);\}",
        head)}
    assert len(offsets) == 2 and max(offsets.values()) + 1025 == len(tone_table)
    for first, last, expected in (
            ("int ToneGammaSuffix", "uint4 ToneWorkPre", "e5f2cc4a43942b0266ab46401c7fdd667d5e24460660a7c0cce3523dd0861909"),
            ("uint CoverageWord", "static const uint Perlin15Order", "fa6ad30c9e5e618704913cc27db28164b6446c1def5503885cd006526cb78f52")):
        helper = head[head.index(first):head.index(last)]
        assert hashlib.sha256(helper.encode()).hexdigest() == expected
    raw_coverage = table(head, "Coverage")
    coverage = tuple(value for word in raw_coverage for value in (word & 65535, word >> 16))

    # The validated fixed-row expression at (0,0) computes zero contribution
    # because both fractions and Poly[0] are zero. Read its actual operands and
    # ensure this is the pinned fixed-row helper as emitted for the fixture.
    perlin_text = head[head.index("static const uint Perlin15Order"):]
    assert hashlib.sha256(perlin_text.encode()).hexdigest() == "6fa95c43e1e2188cc8fcc8a9c34fd9425d6234e398573efebdc80b0558d2234e"
    per_low, per_high = map(integers, re.search(
        r"return 2u\*\(\(\(uint4\(([^)]+)\)\*inv\)>>16u\)\+\(\(uint4\(([^)]+)\)\*t\)>>16u\)\);",
        perlin_text).groups())
    assert table(perlin_text, "Perlin15Poly")[0] & 65535 == 0
    per_weight = table(perlin_text, "Perlin15Curve")[256] & 65535
    right = fade(per_low, per_high, per_weight // 2)

    match = re.fullmatch(
        r"^\(64,1,1\)\]\s*void RetainedImageWorkCS\(uint3 thread:SV_DispatchThreadID\)\{\s*"
        r"uint i=thread\.x;if\(i>=256u\)return;\s*int2 pixel=int2\(i%16u,i/16u\);\s*"
        r"int q=0\+\(0\)\*pixel\.x\+\(0\)\*pixel\.y;\s*"
        r"uint t=uint\(clamp\(q,0,32767\)\);\s*uint inv=min\(32768u-t,32767u\);\s*"
        r"uint4 c=2u\*\(\(\(uint4\(([^)]+)\)\*inv\)>>16u\)\+\(\(uint4\(([^)]+)\)\*t\)>>16u\)\);\s*"
        r"(.*?)uint2 packed=Pack15\(c\);Out\[2u\*i\]=packed\.x;Out\[2u\*i\+1u\]=packed\.y;\s*\}\s*$",
        body, re.DOTALL)
    assert match, "unexpected seed, coordinates or output packing"
    current = fade(integers(match[1]), integers(match[2]), 0)
    stage, distance_index = 0, None
    joined = False
    prefix_glow = False

    for line in match[3].strip().splitlines():
        line = line.strip()
        if tone := re.fullmatch(r"c=(ToneWork(?:Pre|Post))\(c,65536u\);", line):
            assert stage in (0, 2)
            offset = offsets[tone[1]]

            def gamma(v):
                q, fraction = divmod(v, 32)
                a, b = tone_table[offset + q:offset + q + 2]
                return min(32767, max(0, a + (b - a) * fraction // 32))

            current = tuple(gamma(v) for v in current[:3]) + current[3:]
            stage += 1
        elif line == "c=min(32767u,c+Perlin15Work(uint2(pixel)));":
            assert stage in (0, 1) and not joined
            joined = True
            current = tuple(min(32767, v + r) for v, r in zip(current, right, strict=True))
            stage = 1
        else:
            assert stage == 1 and (joined or not prefix_glow)
            current, distance_index, _ = glow_texel(line, coverage, current, 0, 0)
            if joined:
                stage = 2
            else:
                prefix_glow = True
    assert stage >= 2
    return current, distance_index


def bgra(rgba):
    r, g, b, a = rgba
    return b, g, r, a


class AddSuffixTest(unittest.TestCase):
    def shader(self, **args):
        return work_stage(owned_suffix_source(graph(**args))).source

    def test_independent_emitted_tone_tables_and_operations(self):
        base = self.shader()
        self.assertEqual(bgra(work_at_neutral_origin(base)[0]), (3932, 3472, 2005, 32766))
        self.assertEqual(work_at_neutral_origin(base)[1], 3673)
        table0 = table(base, "ToneCurveSuffix")
        self.assertEqual(table0[:1025], tuple(16 * j for j in range(1025)))
        self.assertEqual(table0[1025:], tuple(40 * j for j in range(1025)))

        pre, post = self.shader(pre=.75), self.shader(post=1.5)
        self.assertEqual(table(pre, "ToneCurveSuffix"), tuple(24 * j for j in range(1025)) + table0[1025:])
        self.assertEqual(table(post, "ToneCurveSuffix"), table0[:1025] + tuple(48 * j for j in range(1025)))
        self.assertEqual(bgra(work_at_neutral_origin(pre)[0]), (4472, 3922, 2365, 32766))
        self.assertEqual(bgra(work_at_neutral_origin(post)[0]), (4719, 4167, 2406, 32766))

        for old, new, expected in (
                ("c=ToneWorkPre(c,65536u);", "c=ToneWorkPost(c,65536u);", (5552, 4822, 3085, 32766)),
                ("c=ToneWorkPost(c,65536u);", "c=ToneWorkPre(c,65536u);", (1573, 1389, 802, 32766)),
                ("c=ToneWorkPre(c,65536u);", "", (5012, 4372, 2725, 32766)),
                ("c=ToneWorkPost(c,65536u);", "", (3146, 2778, 1604, 32766))):
            with self.subTest(expected=expected):
                self.assertEqual(base.count(old), 1)
                self.assertEqual(bgra(work_at_neutral_origin(base.replace(old, new))[0]), expected)

    def test_emitted_glow_offsets_are_not_interchangeable(self):
        # Both Glows affect the same texel, but use distinct color and
        # coverage. Substituting either emitted offset must change that texel.
        prefix = GLOW | dict(cx=.5, cy=.5, rx=1, ry=1, r=200, g=32, b=64, a=192, alpha=.5)
        shader = self.shader(glows=1, prefix_glow=prefix)
        coverage = table(shader, "Coverage")
        self.assertEqual(len(coverage), 1058)
        self.assertNotEqual(coverage[:529], coverage[529:])
        self.assertEqual(bgra(work_at_neutral_origin(shader)[0]), (3950, 3390, 2725, 32766))
        prefix_call, suffix_call = re.findall(r"^\s*(c=GlowWork\(.*?\);)$", shader, re.MULTILINE)
        self.assertTrue(prefix_call.endswith(",0u);"))
        self.assertTrue(suffix_call.endswith(",1058u);"))
        for original, wrong, expected in (
                (prefix_call, prefix_call.removesuffix(",0u);") + ",1058u);", (3967, 3310, 3445, 32766)),
                (suffix_call, suffix_call.removesuffix(",1058u);") + ",0u);", (8157, 8560, 9715, 32766))):
            with self.subTest(wrong=wrong):
                self.assertEqual(shader.count(original), 1)
                self.assertEqual(bgra(work_at_neutral_origin(shader.replace(original, wrong))[0]), expected)

    def test_optional_prefix_tone_and_exact_maximum_table_budget(self):
        one = self.shader(pre=None, glows=1)
        self.assertEqual(table(one, "ToneCurveSuffix"), tuple(40 * j for j in range(1025)))
        self.assertNotIn("ToneWorkPre(", one)
        self.assertIn("return ToneWorkSuffix(c,sat,0u);", one)
        widest = self.shader(glows=15, size=1024, perlin=(PERLIN | {"frequency": 0, "octaves": 4}))
        symbols = ("Coverage", "ToneCurveSuffix", "Perlin15Order", "Perlin15Pairs", "Perlin15Poly", "Perlin15Curve")
        self.assertEqual(tuple(len(table(widest, k)) for k in symbols), (8464, 2050, 128, 256, 512, 513))
        self.assertEqual(4 * sum(len(table(widest, k)) for k in symbols), 47692)
        self.assertLessEqual(len(widest.encode("utf-8")), 262144)
        with self.assertRaises(ValueError):
            owned_suffix_source(graph(glows=16))
        admitted = owned_suffix_source(graph(glows=15))
        with self.assertRaisesRegex(ValueError, "whole-Work filter budget"):
            work_stage(replace(admitted, filters=admitted.filters + (admitted.suffix[0],)))

    def test_rejects_nonreciprocal_or_unversioned_owner(self):
        for name, edits in (
                ("join", {"version": "1.0.0"}),
                ("join", {"version": "2.0.1"}),
                ("join", {"params": {"flag": ["1"]}}),
                ("join", {"inputs": {"left": ("noise", "out"), "right": ("pre", "out")}}),
                ("join", {"inputs": {"left": ("pattern", "out"), "right": ("noise", "out")}}),
                ("join", {"inputs": {"left": ("post", "out"), "right": ("noise", "out")}}),
                ("post", {"history": object()}),
                ("post", {"inputs": {"source": ("join", "out")}}),
                ("post", {"inputs": {"source": ("pre", "out")}}),
                ("glow", {"inputs": {"source": ("join", "other")}}),
                ("glow", {"frequency": "frame"}),
                ("render", {"inputs": {"texture": ("join", "out"), "mesh": ("mesh", "out")}}),
                ("mesh", {"inputs": {"foreign": ("glow", "out")}})):
            with self.subTest(name=name, edits=edits):
                doc = graph()
                doc.nodes[name] = replace(doc.nodes[name], **edits)
                with self.assertRaises(ValueError):
                    owned_suffix_source(doc)
        doc = graph()
        doc.nodes["noise"].params["width"] = ["8"]
        with self.assertRaisesRegex(ValueError, "equal packed-15 extents"):
            owned_suffix_source(doc)

    def test_source_suffix_cull_zero_gain_and_low_index_discriminators(self):
        def probe(alpha, point, before):
            d = graph(size=512)
            d.nodes["glow"].params["alpha"] = [str(alpha)]
            work = work_stage(owned_source(d)).source
            call, = re.findall(r"^\s*(c=GlowWork\(.*?\);)$", work, re.MULTILINE)
            coverage = tuple(v for w in table(work, "Coverage") for v in (w & 65535, w >> 16))
            rgba = before[2], before[1], before[0], before[3]
            out, index, amount = glow_texel(call, coverage, rgba, *point)
            return bgra(out), index, amount

        join = (2468, 1682, 800, 32767)
        self.assertEqual(probe(1, (0, 0), join), ((2328, 1670, 772, 32766), 3673, 58190))
        self.assertEqual(probe(0, (0, 0), join), ((2466, 1680, 798, 32766), 3673, 0))
        self.assertEqual(probe(1, (256, 256), (8666, 5486, 3148, 32767)),
                         ((8666, 5486, 3148, 32767), None, None))
        self.assertEqual(probe(1, (384, 2), join), ((2312, 1668, 770, 32766), 0, 65534))

    def test_public_parser_and_static_roles_use_the_same_owner(self):
        from nw06_retained import lower_program

        stock = graph(version="1.0.0")
        edited = graph()
        for source in (stock, edited):
            text = emit_semantic_graph_text(source)
            for deferred in (False, True):
                document, diagnostics = parse_graph_text(text, _defer_source_admission=deferred)
                self.assertIsNotNone(document)
                self.assertEqual(diagnostics, [])
        before, after = lower_program(stock), lower_program(edited)
        self.assertEqual(before, replace(after, shaders=before.shaders))
        for old_role, new_role in zip(before.shaders, after.shaders, strict=True):
            old, new = old_role.generated, new_role.generated
            self.assertEqual(set(new.root_node_ids) - set(old.root_node_ids), {"glow", "post"})
            self.assertEqual(old_role, replace(new_role, generated=old))
            if old.entry_point == "RetainedImageWorkCS":
                new = replace(new, hlsl=old.hlsl)
            self.assertEqual(old, replace(new, root_node_ids=old.root_node_ids))
        after = [role.generated for role in after.shaders
                 if role.generated.entry_point.startswith("RetainedImage")]
        self.assertEqual([r.entry_point for r in after],
                         ["RetainedImageWorkCS", "RetainedImageStore15CS"] + ["RetainedImageMip15CS"] * 4)
        self.assertEqual(bgra(work_at_neutral_origin(after[0].hlsl)[0]), (3932, 3472, 2005, 32766))
        self.assertEqual((sum((127, 127, 127, 129)) + 2) // 4 >> 7, 1)
        self.assertEqual((sum(v >> 7 for v in (127, 127, 127, 129)) + 2) // 4, 0)
        self.assertIn("uint4 c=(sum+2u)>>2;", after[2].hlsl)
        self.assertIn("Pack8(c>>7)", after[2].hlsl)

    def test_old_work_text_is_byte_identical(self):
        m4 = owned_source(graph(version="1.0.0"))
        m3_doc = graph(version="1.0.0")
        for name in ("noise", "join"):
            del m3_doc.nodes[name]
        m3_doc.nodes["render"].inputs["texture"] = ("pre", "out")
        m3 = owned_source(m3_doc)
        self.assertEqual(hashlib.sha256(work_stage(m3).source.encode()).hexdigest(), "b3817838645938f0e64cd4e4be829f98823515894a58a3811ea55dd027be2dfd")
        self.assertEqual(hashlib.sha256(work_stage(m4).source.encode()).hexdigest(), "d781b41f563317aa597c9f4bbdfd652a6d09c1bc0a6f988c49549f7b8eb07dc3")


if __name__ == "__main__":
    unittest.main()

