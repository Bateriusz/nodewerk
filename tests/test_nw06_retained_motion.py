"""Finite affine source/lowering controls against the approved independent data."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_raster as raster
import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_motion as motion

FIXTURES = ROOT / "fixtures/graphs/channels15"
SPEC = json.loads((FIXTURES / "motion-lit-spec.json").read_text())


def graph(name="bwsquare-motion-source"):
    return compiler.load_graph(FIXTURES / (name + ".nwgraph"))


def raw(document, node="motion", parameter="transforms"):
    return json.loads(document.nodes[node].params[parameter][0])


def write(document, value, node="motion", parameter="transforms"):
    document.nodes[node].params[parameter] = [json.dumps(value)]


def test_frozen_motion_fixtures_and_numeric_authority_remain_exact():
    expected = {
        "neutral-motion-lit.nwgraph": "2f8eb2bc50e38ee9970caa4d89c4d035e66b19f582334209981884e73fb3dce8",
        "bwsquare-motion-source.nwgraph": "b39234c0345b56870ff5abdea8cd039879708ab8aa992f3a8a712f80c43238a7",
        "motion-lit-spec.json": "2f4a3ef56543da7ad9221541cd8b97938f6914587e50f57de2849e50d1dae648",
    }
    assert {name: hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest() for name in expected} == expected
    assert len(SPEC["motion_controls"]) == 66


@pytest.mark.parametrize("name,roles", [("neutral-motion-lit", 58), ("bwsquare-motion-source", 64)])
def test_motion_version_changes_only_vertex_arithmetic_and_explicit_wire_identity(name, roles):
    document = graph(name)
    reopened, diagnostics = compiler.parse_graph_text(compiler.emit_semantic_graph_text(document))
    assert not diagnostics and not compiler.validate_graph_document(reopened)
    assert retained.read(reopened) == retained.read(document)
    older = deepcopy(document)
    for port in ("model_transform", "scene_translation"):
        source, _ = older.nodes["render"].inputs.pop(port)
        del older.nodes[source]
    older.nodes["render"].version = "3.0.0"
    v5, v3 = retained.lower_program(document), retained.lower_program(older)
    assert (len(v5.resources), len(v5.roots), len(v5.shaders)) == (40, 10, roles)
    families = {abi.V5_INIT: abi.V3_INIT, abi.V5_SURFACE: abi.V3_SURFACE, abi.V5_OUTPUT: abi.V3_OUTPUT}
    assert tuple(replace(r, pass_family=families.get(r.pass_family, r.pass_family)) for r in v5.resources) == v3.resources
    assert tuple(replace(r, family=families[r.family], convention=families[r.family]+".v1") for r in v5.roots) == v3.roots
    assert (v5.initialization, v5.frame_body) == (v3.initialization, v3.frame_body)
    table5 = next(p for p in v5.parameters if p.type == abi.V5_TABLE_TYPE)
    table3 = next(p for p in v3.parameters if p.type == abi.V3_TABLE_TYPE)
    assert len(table5.value) == 2080 and struct.unpack_from("<2I", table5.value) == (abi.V5_DRAW_MAGIC, 5)
    assert replace(table5, type=table3.type, value=table3.value) == table3
    assert table5.value[8:] == table3.value[8:]
    changed = []
    for a, b in zip(v5.shaders, v3.shaders, strict=True):
        assert (a.shader_id, a.root_signature_id, a.generated.entry_point, a.generated.target) == (
            b.shader_id, b.root_signature_id, b.generated.entry_point, b.generated.target)
        if a.generated.hlsl != b.generated.hlsl:
            changed.append(a.generated.entry_point)
    assert changed.count("RetainedCameraVS") == 4 and changed.count("RetainedShadowVS") == 12
    assert len(changed) == 16


def test_source_tracks_match_all_independent_fixed_beat_and_wrap_controls():
    scene = retained.read(graph())
    for row in SPEC["motion_controls"]:
        q, u, model = motion.evaluate(scene.model_transform, row["tick"], scene.duration)
        cq, cu, common = motion.evaluate(scene.scene_translation, row["tick"], scene.duration)
        # Independent absolute 16.16 source beat clock, including local event
        # remainder, first/end ticks and both sides of all seven frac resets.
        absolute = ((1001740 + min(row["tick"], 333913)) * 5888) // 1875 - 48 * 65536
        assert q == cq == min(1048576, absolute)
        assert u == cu == row["u"]
        assert (model[0][1][1], model[0][2][1], common[0][2][1]) == (
            row["rotation_y"], row["translation_y"], row["common_y"])


@pytest.mark.parametrize("case", [
    "duplicate-json", "unknown-json", "missing-json", "nan", "inf", "subnormal", "overflow", "boolean",
    "clock-zero", "clock-unreduced", "clock-span", "clock-remainder", "clock-overflow", "clock-sum-overflow",
    "stages", "terms", "keys", "zero-scale", "negative-scale", "channel", "interpolation",
    "repeat", "phase", "one-key", "missing-key", "duplicate-key", "unsorted-key", "close-key", "channel-bound",
    "sphere-bound", "common-rotation", "common-scale", "common-sum", "different-clock", "camera-hull",
])
def test_motion_source_rejects_outside_the_approved_finite_domain(case):
    document = graph()
    recipe = raw(document)
    stage, term = recipe["stages"][0], recipe["stages"][0]["terms"][0]
    if case == "duplicate-json":
        document.nodes["motion"].params["transforms"][0] = document.nodes["motion"].params["transforms"][0].replace('"version":2', '"version":2,"version":2')
    elif case == "unknown-json": recipe["unknown"] = 0
    elif case == "missing-json": del term["phase"]["multiply"]
    elif case in ("nan", "inf", "subnormal", "overflow", "boolean"):
        stage["translation"][0] = {"nan": float("nan"), "inf": float("inf"), "subnormal": 1e-40,
                                   "overflow": 1e100, "boolean": True}[case]
    elif case == "clock-zero": recipe["clock"]["denominator"] = 0
    elif case == "clock-unreduced": recipe["clock"].update(numerator=2, denominator=4, remainder=0)
    elif case == "clock-span": recipe["clock"]["span"] = 3
    elif case == "clock-remainder": recipe["clock"]["remainder"] = 1875
    elif case == "clock-overflow": recipe["clock"].update(numerator=65535, denominator=1, remainder=0)
    elif case == "clock-sum-overflow":
        document.nodes["render"].params["duration_ticks"] = [str(0xfffffffe)]
        recipe["clock"].update(numerator=1, denominator=1, remainder=0, offset=1048576)
    elif case == "stages": recipe["stages"] *= 4
    elif case == "terms":
        stage["terms"] = [deepcopy(term)] * 4
        recipe["stages"].append(deepcopy(stage))
    elif case == "keys":
        term["keys"] = [[i/31, [0, 0, 0]] for i in range(32)]
    elif case == "zero-scale": stage["scale"][0] = 0
    elif case == "negative-scale": stage["scale"][0] = -1
    elif case == "channel": term["channel"] = "transform.scale"
    elif case == "interpolation": term["interpolation"] = "hermite"
    elif case == "repeat": term["phase"]["repeat"] = 1
    elif case == "phase": term["phase"]["multiply"] = 17
    elif case == "one-key": term["keys"] = term["keys"][:1]
    elif case == "missing-key": term["keys"][1] = [term["keys"][1][1]]
    elif case == "duplicate-key": term["keys"][1][0] = 0
    elif case == "unsorted-key": term["keys"][1], term["keys"][2] = term["keys"][2], term["keys"][1]
    elif case == "close-key": term["keys"][1][0] = 2**-17
    elif case == "channel-bound": stage["rotation_turns"][1] = 16
    elif case == "sphere-bound": stage["scale"] = [32, 32, 32]
    elif case.startswith("common-") or case == "different-clock":
        common = raw(document, "common")
        if case == "common-rotation": common["stages"][0]["rotation_turns"][1] = .125
        elif case == "common-scale": common["stages"][0]["scale"][0] = 2
        elif case == "common-sum":
            common["stages"] = [dict(scale=[1, 1, 1], rotation_turns=[0, 0, 0], translation=[40, 0, 0], terms=[])] * 2
        else: common["clock"]["offset"] = 3
        write(document, common, "common")
    elif case == "camera-hull":
        camera = raw(document, "render", "camera")
        camera["keys"] = [dict(camera["keys"][0], time=t, position=[p, 0, 0])
                          for t, p in ((0, -127), (.25, 127), (.75, 127), (1, -127))]
        write(document, camera, "render", "camera")
    else: raise AssertionError(case)
    if case != "duplicate-json": write(document, recipe)
    assert compiler.validate_graph_document(document), case
    with pytest.raises((ValueError, TypeError, OverflowError)):
        retained.read(document)


def test_affine_v2_cannot_enter_the_old_raster_consumer_even_with_v1_json():
    document = compiler.load_graph(ROOT / "fixtures/nw06/raster-lighting/neutral-stock-point.nwgraph")
    node = next(n for n in document.nodes.values() if n.operator_id == "nw.scene.affine")
    node.version = "2.0.0"
    assert compiler.validate_graph_document(document)
    with pytest.raises(ValueError, match="requires affine v1"):
        raster.read(document)


def test_real_dxc_preserves_separate_finite_track_arithmetic(tmp_path):
    dxc = shutil.which("dxc") or shutil.which("dxc.exe")
    if not dxc:
        pytest.skip("real DXC is required to inspect affine track arithmetic")
    scene = retained.read(graph())
    prefix = "cbuffer Time:register(b0){uint Tick;}\nRWStructuredBuffer<float4> Result:register(u0);\n"
    prefix += motion._clock_hlsl(scene)
    for i, term in enumerate(scene.model_transform["stages"][0]["terms"]):
        prefix += motion._track_hlsl(term, "Track"+str(i))
    prefix += motion._recipe_hlsl(scene.scene_translation, "Common", common=True)
    source = prefix + "[numthreads(1,1,1)]void ProbeCS(uint3 id:SV_DispatchThreadID){precise float u=MotionPhase();Result[id.x]=float4(Track0(u).y,Track1(u).y,CommonTranslation(u).y,u);}\n"
    def compile_ir(label, text):
        path, blob = tmp_path / (label+".hlsl"), tmp_path / (label+".dxil")
        path.write_text(text, encoding="utf-8")
        subprocess.run([dxc, "-T", "cs_6_0", "-E", "ProbeCS", "-Ges", "-WX", "-O2", "-Fo", str(blob), str(path)],
                       check=True, capture_output=True, text=True, timeout=60)
        return subprocess.run([dxc, "-dumpbin", str(blob)], check=True, capture_output=True, text=True, timeout=60).stdout
    def check(ir):
        body = ir.split("define void @ProbeCS()", 1)[1].split("\n}", 1)[0]
        arithmetic = [line for line in body.splitlines() if re.search(r"\b(fadd|fsub|fmul|fdiv)\b", line)]
        assert len(arithmetic) > 20
        assert not any(re.search(r"\b(fast|nnan|ninf)\b", line) for line in arithmetic)
        assert "@dx.op.tertiary.f32" not in body  # no fused multiply-add
        assert "udiv i32" in body and "1875" in body
    check(compile_ir("precise", source))
    with pytest.raises(AssertionError):
        check(compile_ir("fusion-negative", source.replace("precise ", "")))
