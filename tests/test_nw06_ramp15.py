"""Neutral RDL3 ramp tests through ordinary authoring, compilation and package readers."""

import json
from pathlib import Path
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
    work, store, mip_a, mip_b = (role.hlsl for role in roles)
    assert "int q=-8192+(16384)*pixel.x+(8192)*pixel.y;" in work
    assert "uint t=uint(clamp(q,0,32767));" in work
    assert "min(32768u-t,32767u)" in work and "*inv)>>16u)" in work and "*t)>>16u)" in work
    assert "uint4(2184u,3983u,8095u,32767u)" in work
    assert "RWBuffer<uint> Out:register(u6);" in work and "Out[2u*i+1u]=packed.y;" in work
    assert "Src:register(u6)" in store and "Dst:register(u7)" in store and "Image[i]=Pack8(c>>7)" in store
    assert "Src:register(u7)" in mip_a and "Dst:register(u6)" in mip_a and "Image[16u+i]" in mip_a
    assert "Src:register(u6)" in mip_b and "Dst:register(u7)" in mip_b and "Image[20u+i]" in mip_b
    assert all("uint4 c=(sum+2u)>>2;" in role for role in (mip_a, mip_b))
    resource = {r.name: r.size_bytes for r in leaf.resources}
    assert resource["image_work_a"] == resource["image_work_b"] == 128 and resource["image"] == 84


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
