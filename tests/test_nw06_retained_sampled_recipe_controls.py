"""Portable #211 controls. Only the opt-in Linux replay uses actual DXIL."""
from dataclasses import replace
from hashlib import blake2s, sha256
import os
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]

import nwp_package as nwp
import nwp_retained
import retained_sampled_recipe_controls as control
from offline_shader_pack import validate_dxil_container
from raster_shader_verify import RasterShaderReplay, layout
from solid_surface_shader_verify import SolidSurfaceReplay
from test_nw03_package_contract import make_dxil_container


def source_blob(hlsl, target):
    stage, major, minor = target.split("_")
    raw = bytearray(make_dxil_container(shader_type={"cs": 5, "vs": 1, "ps": 0}[stage],
                                       major=int(major), minor=int(minor)))
    raw[-4:] = sha256(hlsl.encode()).digest()[:4]
    raw[4:20] = blake2s(b"dxc-retail-sig:" + raw[44:], digest_size=16).digest()
    return bytes(raw)


def compile_arms(folder, dxc, *, developer=False):
    compiled = {}
    for arm in control.DIGESTS:
        path = folder / (arm + ".nwp")
        control.compiler.compile_package(control.FIXTURES / (arm + ".nwgraph"), path,
                                         dxc_executable=dxc, allow_unpinned_dxc=developer)
        compiled[arm] = path.read_bytes()
    return compiled


def test_literal_stock_program_inventory_and_raw_projection():
    literal_doc, scene = control.source("neutral")
    literal = control.retained.lower_program(literal_doc)
    assert scene.viewport == (0, 0, 48, 48)
    assert len(literal.shaders) == 102
    assert not [p for p in literal.parameters if p.type == control.wire.TYPE]
    bright, black = (control.raw_projection(arm) for arm in control.DIGESTS)
    assert (len(bright.resources), len(bright.initialization), len(bright.frame_body),
            len(bright.shaders), len(bright.roots)) == (65, 407, 198, 102, 21)
    assert sum(op.opcode == "init.dispatch" for op in bright.initialization) == 52
    expected_raw = control.check_raw_ownership(bright, "neutral")
    assert [row[3] for row in expected_raw] == [440, 1364, 3392]
    assert control.check_raw_ownership(black, "neutral-black") == expected_raw
    assert all(not control.geometry.descriptor_shape(r) for r in bright.resources if r.binding_slot == 14)
    changed = [a.shader_id for a, b in zip(bright.shaders, black.shaders, strict=True)
               if a.generated.hlsl != b.generated.hlsl]
    assert changed == [828]
    # The source gate must not silently reinterpret the probe as a new
    # supported selector. None of the three raw V4 descriptors is admitted.
    literal_doc.nodes["render"].version = "9.0.0"
    with pytest.raises(ValueError):
        control.retained.read(literal_doc)


@pytest.mark.parametrize("defect, expected", [
    ("missing", "incomplete"),
    ("duplicate", "duplicate raw role"),
    ("foreign-owner", "foreign RGR1 owner"),
    ("cross-family", "owning family"),
    ("valid-same-size-donor", "exact selected source/owner"),
    ("missing-upload", "create/upload/use order"),
    ("frame-alias", "FRAME alias"),
    ("wrong-dense-binding", "dense raw"),
    ("wrong-consumer", "source-selected root or consumer"),
    ("extra-map-bit", "single sampled map"),
])
def test_raw_projection_rejects_resealed_independent_ownership_controls(defect, expected):
    leaf = control.raw_projection("neutral")
    params, resources, init, frame = map(list, (leaf.parameters, leaf.resources, leaf.initialization, leaf.frame_body))
    index = next(i for i, p in enumerate(params) if p.type == control.wire.TYPE)
    donor = params[index]
    rid = donor.parameter_id
    raw = bytearray(donor.value)
    creation, upload, bind = [at for at, _ in control.raw_operations(init, rid)]
    if defect == "missing":
        params.pop(index)
    elif defect == "duplicate":
        params.append(donor)
    elif defect == "foreign-owner":
        struct.pack_into("<I", raw, 16, 11)
        params[index] = replace(donor, value=bytes(raw))
    elif defect == "cross-family":
        at = next(i for i, resource in enumerate(resources) if resource.resource_id == rid)
        resources[at] = replace(resources[at], pass_family=control.abi.V2_INIT)
    elif defect == "valid-same-size-donor":
        names = [name for name, _, _ in control.wire.SECTIONS[control.wire.PRODUCER]]
        translation_directory = control.wire.HEADER.size + names.index("Translation") * control.wire.DIRECTORY_ENTRY.size
        offset, count = control.wire.DIRECTORY_ENTRY.unpack_from(raw, translation_directory)
        assert count
        struct.pack_into("<f", raw, offset, 0.125)
        changed = replace(donor, value=bytes(raw))
        decoded = control.geometry.decode(changed)
        assert decoded.size == len(donor.value)
        assert control.geometry.validate_producer(decoded, len(decoded.tables["TriangleFace"])) > 0
        assert changed.value != donor.value
        params[index] = changed
    elif defect == "missing-upload":
        init.pop(upload)
    elif defect == "frame-alias":
        frame.append(nwp.Instruction("frame.barrier", (nwp.InstructionOperand("resource_ref", rid),)))
    elif defect == "wrong-dense-binding":
        init[bind] = replace(init[bind], operands=(nwp.InstructionOperand("u32", 1), *init[bind].operands[1:]))
    elif defect == "wrong-consumer":
        init[bind+1] = replace(init[bind+1], operands=(*init[bind+1].operands[:3],
                                                       nwp.InstructionOperand("shader_ref", 116)))
    elif defect == "extra-map-bit":
        at = next(i for i, p in enumerate(params) if p.type == control.abi.V4_TABLE_TYPE)
        altered = bytearray(params[at].value)
        struct.pack_into("<I", altered, 5*4, 3)
        params[at] = replace(params[at], value=bytes(altered))
    changed = replace(leaf, parameters=params, resources=resources, initialization=init, frame_body=frame)
    with pytest.raises(ValueError, match=expected):
        control.check_raw_ownership(changed, "neutral")


class SyntheticReplay:
    def verify(self, *, hlsl, slot, actual_dxil, entry_point, target, thread_group, family):
        if source_blob(hlsl, target) != actual_dxil:
            raise ValueError(f"{slot}: same-entry program differs from expected source")
        return sha256(actual_dxil).hexdigest()


def resealed_donor(compiled):
    ordinary = {arm: nwp.decode_package(raw, allow_dev=True) for arm, raw in compiled.items()}
    roots = {arm: nwp_retained.parse_ownership(model).banks for arm, model in ordinary.items()}
    assert all(len(banks) == 1 and banks[0].version == 4 for banks in roots.values())
    original, black = ordinary.values()
    donor, = (shader for shader in black.shaders if shader.shader_id == 828)
    expected, = (shader for shader in original.shaders if shader.shader_id == 828)
    assert donor.blob != expected.blob and replace(donor, blob=expected.blob) == expected
    model = replace(original, shaders=[donor if row.shader_id == donor.shader_id else row for row in original.shaders])
    sealed = nwp.encode_package(model)
    assert nwp.decode_package(sealed, allow_dev=True) == model
    assert replace(model, shaders=original.shaders) == original
    return sealed


def test_all_selected_slots_and_same_type_resealed_donor(tmp_path, monkeypatch):
    compiler = control.compiler

    def synthetic_compile(shader, destination, **_):
        raw = source_blob(shader.hlsl, shader.target)
        Path(destination).write_bytes(raw)
        return {"blob": raw, "is_test_container": False, "hlsl_sha256": shader.hlsl_sha256,
                "validation": validate_dxil_container(raw, allow_test_container=True),
                "measured_dxc_version": "1.8.2407.7"}

    with monkeypatch.context() as isolated:
        isolated.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
        isolated.setattr(compiler, "resolve_dxc", lambda *_: "synthetic-codec-test")
        isolated.setattr(compiler, "query_dxc_version", lambda *_: "1.8.2407.7")
        isolated.setattr(compiler, "compile_generated_shader", synthetic_compile)
        compiled = compile_arms(tmp_path, "synthetic-codec-test")
    replay = SyntheticReplay()
    reports = {arm: control.compare_stock_programs(raw, arm, replay) for arm, raw in compiled.items()}
    assert [key for key, one in reports["neutral"].items() if reports["neutral-black"][key] != one] == [828]
    assert all(len(report) == 102 for report in reports.values())
    with pytest.raises(ValueError, match="828: same-entry"):
        control.compare_stock_programs(resealed_donor(compiled), "neutral", replay)


class ExplicitLinuxReplay:
    """Optional Linux-to-Linux control only; never used by release CI."""

    def __init__(self, tool):
        self.tool = tool
        self.comparator = RasterShaderReplay(tool)
        self.expected = {}

    def verify(self, *, hlsl, slot, actual_dxil, entry_point, target, thread_group, family):
        role = dict(entry=entry_point, target=target, group=thread_group, family=family)
        if hlsl not in self.expected:
            source = self.tool.work / "expected-source.hlsl"
            code = self.tool.work / "expected-code.dxil"
            source.write_bytes(hlsl.encode())
            assert self.tool._run([self.tool.dxc, "-T", target, "-E", entry_point, "-HV", "2021", "-O2",
                                   "-Qstrip_reflect", "-Qstrip_debug", "-Fo", code.name, source.name]) == b""
            binary = code.read_bytes()
            self.expected[hlsl] = self.comparator.signature(binary, code, "linux", layout(binary, target), role)
        current = self.comparator.signature(actual_dxil, self.tool.work / "actual-code.dxil", "linux",
                                            layout(actual_dxil, target), role)
        if current != self.expected[hlsl]:
            raise ValueError(f"{slot}: real Linux same-entry program differs")
        return sha256(actual_dxil).hexdigest()


@pytest.mark.skipif(not os.environ.get("NW211_LINUX_DXC_ARCHIVE"), reason="explicit local pinned DXC control")
def test_real_local_linux_comparator_accepts_each_arm_and_rejects_donor(tmp_path, monkeypatch):
    with SolidSurfaceReplay(archive=Path(os.environ["NW211_LINUX_DXC_ARCHIVE"])) as tools:
        tools._setup()
        monkeypatch.setenv("LD_LIBRARY_PATH", str(tools.root / "lib"))
        compiled = compile_arms(tmp_path, str(tools.dxc), developer=True)
        replay = ExplicitLinuxReplay(tools)
        for arm, raw in compiled.items():
            assert set(control.compare_stock_programs(raw, arm, replay, slot=828)) == {828}
        with pytest.raises(ValueError, match="828: real Linux same-entry"):
            control.compare_stock_programs(resealed_donor(compiled), "neutral", replay, slot=828)
