"""Source6 uses unchanged RDL5: ordinary export, ownership, replay and readers.

Structural fixtures exercise malformed ownership without a GPU. The separately
named real-DXC tests execute the ordinary CLI and inspect real compiled roles;
developer Linux packages do not establish Windows release or physical proof.
"""
from copy import deepcopy
from dataclasses import astuple, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import nw03_compiler as compiler
import nw05_optimizer as optimizer
import nw05_schedule as schedule
import nw06_export as export
import nw06_retained as retained
import nw06_retained_layout as abi
import nwp_package as wire
import nwp_retained
import raster_shader_verify as shader_replay
import release_sample_delivery as delivery
import test_nw06_retained_motion_wire as motion_wire
from test_nw06_raster_package import encode_invalid
from test_nw06_retained_wire import standalone

SOURCES = ROOT / "fixtures/graphs/channels15"
NAMES = ("neutral-two-point", "neutral-two-point-edited", "bwsquare-two-point-source")
OLD_MOTION = motion_wire.motion_document


def document(name=NAMES[0]):
    return compiler.load_graph(SOURCES / (name + ".nwgraph"))


def mixed_program(tmp_path):
    # Reuse the existing ordinary four-cue fixture constructor, changing only
    # its explicit child sources: source6 -> source5 -> source4 -> source6.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(motion_wire, "motion_document", document)
        patch.setattr(motion_wire, "static_document", OLD_MOTION)
        return motion_wire.motion_mixed_program(tmp_path)


def mutations(model):
    yield "unsupported-wire6", motion_wire.alter_table(model, 4, 6)
    yield "unsupported-rdl6-magic", motion_wire.alter_table(model, 0, 0x364C4452)
    yield from motion_wire.rdl5_mutations(model)


@pytest.mark.parametrize("name", NAMES)
def test_source6_keeps_exact_rdl5_shape_and_rejects_wire6(monkeypatch, name):
    model = standalone(document=document(name))
    bank, = nwp_retained.parse_ownership(model).banks
    assert bank.version == 5 and len(bank.rows) == 16
    assert len(model.resources) == 40 and len(model.root_signatures) == 10
    table = next(row for row in model.parameters if row.type == abi.V5_TABLE_TYPE)
    assert len(table.value) == 2080
    assert struct.unpack_from("<4I", table.value) == (abi.V5_DRAW_MAGIC, 5, 16, bank.table)
    assert sum(row.role == abi.SHADOW_ROLE for row in bank.rows) == 12
    raw = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(raw, allow_dev=True)) == raw
    plan = schedule.build_logical_schedule(model, frames_in_flight=2)
    assert all(not any(access.phase == "frame" for access in row.access)
               for row in plan.resources if row.name.startswith("image_work_"))
    for label, invalid in mutations(model):
        with pytest.raises(ValueError):
            nwp_retained.parse_ownership(invalid)
        valid, diagnostics = wire.validate_package_bytes(encode_invalid(invalid, monkeypatch))
        assert not valid and diagnostics, label


def test_source6_v5_v4_source6_relocates_owned_fields_and_reuses_return_bank(tmp_path, monkeypatch):
    source, film, lowered, model = mixed_program(tmp_path)
    proof = nwp_retained.parse_ownership(model)
    assert [bank.version for bank in proof.banks] == [5, 5, 4]
    assert len(proof.body_spans) == 4
    first, previous, sampled, returned = (tuple(model.frame[a:b]) for a, b in proof.body_spans)
    assert first == returned and len({first, previous, sampled}) == 3
    for i, bank in enumerate(proof.banks):
        for peer in proof.banks[i + 1:]:
            assert bank.resources.isdisjoint(peer.resources)
            assert bank.roots.isdisjoint(peer.roots) and bank.shaders.isdisjoint(peer.shaders)
    leaf = retained.lower_program(compiler.load_graph(tmp_path / "motion.nwgraph"))
    before = next(row for row in leaf.parameters if row.type == abi.V5_TABLE_TYPE)
    after = next(row for row in model.parameters if row.type == abi.V5_TABLE_TYPE)
    before_table, before_rows = nwp_retained.decode(before.value)
    after_table, after_rows = nwp_retained.decode(after.value)
    assert before_table != after_table == proof.banks[0].table
    old_header, new_header = struct.unpack_from("<8I", before.value), struct.unpack_from("<8I", after.value)
    assert old_header[:3] + old_header[4:] == new_header[:3] + new_header[4:]
    references = {*abi.RESOURCE_WORDS, *abi.SHADER_WORDS, *abi.ROOT_WORDS}
    for old, new in zip(before_rows, after_rows, strict=True):
        a, b = astuple(old)[:27] + old.reserved, astuple(new)[:27] + new.reserved
        assert all(a[i] == b[i] for i in range(32) if i not in references)
    delivery.check_raster_program(source, film, model, lowered)
    roles = delivery.raster_program_rows(source, film, model, lowered)
    for bank, expected in zip(proof.banks, ([0, 3], [1], [2]), strict=True):
        assert all([item[0] for item in row["occurrences"]] == expected
                   for row in roles if row["slot"] in bank.shaders)
    raw = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(raw, allow_dev=True)) == raw
    for label, invalid in mutations(model):
        valid, diagnostics = wire.validate_package_bytes(encode_invalid(invalid, monkeypatch))
        assert not valid and diagnostics, label


@pytest.mark.parametrize("change", ["shadow", "kind", "origin", "order", "foreign-role"])
def test_ordinary_source_replay_rejects_stale_two_light_roles(tmp_path, change):
    optimized = optimizer.optimize_graph(document())
    source = optimized.materialize_document(apply_accepted_fusions=False)
    rows = export._compile_raster_shaders(source, (96, 96), dxc_executable=None,
        optimization="O2", allow_unpinned_dxc=False, allow_test_payloads=True,
        working_directory=tmp_path)
    model = export.build_package(optimized, document=source, shader_rows=rows,
                                width=96, height=96, allow_test_payloads=True)
    assert [bank.version for bank in nwp_retained.parse_ownership(model).banks] == [5]
    edited = deepcopy(source)
    lights = json.loads(edited.nodes["render"].params["lights"][0])
    if change == "shadow":
        lights["rows"][0]["shadow"] = False
    elif change == "kind":
        lights["rows"][0]["kind"] = "directional"
    elif change == "origin":
        lights["rows"][0]["position"][0] += .125
    elif change == "order":
        lights["rows"].reverse()
    else:
        foreign = export._compile_raster_shaders(document(NAMES[1]), (96, 96),
            dxc_executable=None, optimization="O2", allow_unpinned_dxc=False,
            allow_test_payloads=True, working_directory=tmp_path)
        replacement = next(row for row in foreign if row["shader_id"] == 2027)
        rows = [replacement if row["shader_id"] == 2027 else row for row in rows]
    edited.nodes["render"].params["lights"] = [json.dumps(lights)]
    with pytest.raises(ValueError, match="compiled role does not match the saved graph"):
        export.build_package(optimized, document=edited, shader_rows=rows,
                             width=96, height=96, allow_test_payloads=True)


@pytest.fixture(scope="module")
def native_reader(tmp_path_factory):
    cxx = shutil.which("c++") or shutil.which("clang++")
    if not cxx or sys.platform == "win32":
        pytest.skip("portable C++20 reader; native Windows runs its separate player")
    path = tmp_path_factory.mktemp("source6-reader") / "reader"
    subprocess.run([cxx, "-std=c++20", "-O1", "-Werror=shadow", "-I", str(ROOT / "src"),
        str(ROOT / "tests/nw06_raster_package_contract.cpp"), str(ROOT / "src/package/nwp_format.cpp"),
        str(ROOT / "src/player/resource_plan.cpp"), "-o", str(path)], check=True, timeout=120)
    return path


def roundtrip(reader, model, folder):
    source, target = folder / "source.nwp", folder / "roundtrip.nwp"
    raw = wire.encode_package(model)
    source.write_bytes(raw)
    result = subprocess.run([str(reader), str(source), str(target), "roundtrip"],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert target.read_bytes() == raw


def test_actual_cpp_reader_accepts_source6_rdl5_and_rejects_same_wire_mutations(native_reader, tmp_path, monkeypatch):
    mixed = tmp_path / "mixed"; mixed.mkdir()
    models = [standalone(document=document(name)) for name in NAMES] + [mixed_program(mixed)[-1]]
    for model in models:
        roundtrip(native_reader, model, tmp_path)
        for label, invalid in mutations(model):
            source = tmp_path / "source.nwp"
            source.write_bytes(encode_invalid(invalid, monkeypatch))
            result = subprocess.run([str(native_reader), str(source), str(tmp_path / "bad.nwp"), "roundtrip"],
                                    capture_output=True, text=True, timeout=20)
            assert result.returncode == 3, (label, result.stderr)


def compile_real_packages(folder, dxc):
    """Actual normal SDK CLI; the same helper can retain a local evidence run."""
    folder.mkdir(parents=True, exist_ok=True)
    result = {}
    env = os.environ.copy(); env.pop("NODEWERK_NW03_TEST_DIGEST", None)
    for name in NAMES:
        output, report_path = folder / (name + ".nwp"), folder / (name + "-compile.json")
        argv = [sys.executable, str(ROOT / "tools/nodewerkc.py"), "compile-package",
                str(SOURCES / (name + ".nwgraph")), str(output), "--dxc", str(dxc), "--report", str(report_path)]
        if sys.platform != "win32":
            argv.append("--allow-unpinned-dxc")
        checked = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=180)
        assert checked.returncode == 0, checked.stdout + checked.stderr
        report = json.loads(report_path.read_bytes())
        raw = output.read_bytes()
        model = wire.decode_package(raw, allow_dev=True)
        assert report["source_graph"]["semantic_digest_test_identity"] is False
        assert report["package"]["sha256"] == sha256(raw).hexdigest()
        result[name] = (document(name), model, report)
    return result


@pytest.fixture(scope="module")
def real_packages(tmp_path_factory):
    dxc = shutil.which("dxc") or shutil.which("dxc.exe")
    if not dxc:
        pytest.skip("real DXC is required for source6 ordinary package and shader replay")
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
        packages = compile_real_packages(tmp_path_factory.mktemp("source6-dxc"), dxc)
    return dxc, packages


def test_real_dxc_ordinary_packages_keep_rdl5_and_only_two_changed_light_ps(real_packages):
    _, packages = real_packages
    for name, count in zip(NAMES, (58, 58, 64), strict=True):
        source, model, report = packages[name]
        assert len(model.shaders) == count
        assert [bank.version for bank in nwp_retained.parse_ownership(model).banks] == [5]
        rows = [dict(row, blob=shader.blob) for row, shader in zip(report["fixture"]["shaders"], model.shaders, strict=True)]
        rebuilt = retained.build_package(source, rows, (96, 96) if name != NAMES[2] else (256, 192),
            semantic_digest=report["source_graph"]["semantic_digest"], allow_test_payloads=False)
        assert wire.encode_package(rebuilt) == wire.encode_package(model)
        for shader in model.shaders:
            checked = compiler.validate_dxil_container(shader.blob, allow_test_container=False, reject_debug_reflection=True)
            assert checked["shader_model"] == shader.target
    before, after = packages[NAMES[0]][1], packages[NAMES[1]][1]
    a, b = retained.lower_program(packages[NAMES[0]][0]), retained.lower_program(packages[NAMES[1]][0])
    for field in ("resources", "parameters", "root_signatures", "initialization", "frame"):
        assert getattr(before, field) == getattr(after, field)
    assert sum(row.opcode == "init.dispatch" for row in before.initialization) == 25
    assert [x.shader_id for x, y in zip(a.shaders, b.shaders, strict=True) if x.generated.hlsl != y.generated.hlsl] == [2027, 2029]
    assert [x.shader_id for x, y in zip(before.shaders, after.shaders, strict=True) if x.blob != y.blob] == [2027, 2029]


def test_real_dxc_light_source_replay_and_unused_shadow_bindings(real_packages, tmp_path):
    dxc, packages = real_packages
    signatures = {}
    platform = "windows" if sys.platform == "win32" else "linux"
    for name in NAMES:
        source, model, _ = packages[name]
        leaf = retained.lower_program(source)
        lights = json.loads(source.nodes["render"].params["lights"][0])["rows"]
        roles = [role for role in leaf.shaders if role.generated.entry_point == "RetainedLightPS"]
        assert len(roles) == 2
        for light, role in zip(lights, roles, strict=True):
            actual = next(shader for shader in model.shaders if shader.shader_id == role.shader_id)
            target = tmp_path / f"{name}-{role.shader_id}.dxil"
            target.write_bytes(actual.blob)
            parts, digest = shader_replay.layout(actual.blob, actual.target)
            dumped = subprocess.run([dxc, "-dumpbin", str(target)], check=True, capture_output=True, timeout=30).stdout
            normalized = shader_replay.program(dumped, platform, digest, entry=actual.entry_point,
                target=actual.target, group=(actual.thread_group_x, actual.thread_group_y, actual.thread_group_z), family=actual.family)
            assert (b"@dx.op.textureLoad.f32" in dumped) is light["shadow"]
            assert b"@dx.op.bufferLoad.i32" in dumped  # attenuation remains active
            root = next(root for root in model.root_signatures if root.root_signature_id == actual.root_signature_id)
            assert [binding.slot for binding in root.bindings] == [0, 1, 2, 3, 4, 5, 6, 7]
            fresh = compiler.compile_generated_shader(role.generated, tmp_path / f"fresh-{name}-{role.shader_id}.dxil",
                dxc_executable=dxc, allow_unpinned_dxc=sys.platform != "win32")
            assert fresh["blob"] == actual.blob
            signatures[name, role.shader_id] = parts, normalized
    # Both foreign pixel programs retain the same stage/root/wire shape yet
    # fail the existing strict source-selected IR comparison.
    for shader_id in (2027, 2029):
        assert signatures[NAMES[0], shader_id] != signatures[NAMES[1], shader_id]


def test_real_dxc_packages_roundtrip_in_actual_cpp_reader(request, tmp_path):
    # One node has one inventory reason even when both prerequisites are absent.
    if (not (shutil.which("dxc") or shutil.which("dxc.exe"))
            or not (shutil.which("c++") or shutil.which("clang++"))
            or sys.platform == "win32"):
        pytest.skip("real DXC and a portable C++20 reader are required for source6 package roundtrip")
    real_packages = request.getfixturevalue("real_packages")
    native_reader = request.getfixturevalue("native_reader")
    for _, model, _ in real_packages[1].values():
        roundtrip(native_reader, model, tmp_path)


@pytest.mark.parametrize("owner", ["nw11", "nw13"])
def test_extracted_shipping_reader_closure_accepts_source6_as_rdl5(tmp_path, owner):
    from nw11_build_bundle import TOOL_FILES
    from nw13_physical_film import HELPERS
    helpers = TOOL_FILES if owner == "nw11" else HELPERS
    models = [(name + ".nwp", standalone(document=document(name)), [5]) for name in NAMES]
    if owner == "nw13":
        mixed = tmp_path / "mixed"; mixed.mkdir()
        models.append(("mixed.nwp", mixed_program(mixed)[-1], [5, 5, 4]))
    archive_path = tmp_path / "shipping.zip"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_STORED) as archive:
        for name in helpers:
            archive.write(ROOT / "tools" / name, "tools/" + name)
        for name, model, _ in models:
            archive.writestr(name, wire.encode_package(model))
    extracted = tmp_path / "extracted"
    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(extracted)
    script = """import importlib.util, json, pathlib, sys
root = pathlib.Path.cwd()
sys.path.insert(0, str(root / 'tools'))
assert importlib.util.find_spec('nw03_compiler') is None
assert importlib.util.find_spec('nw06_retained_motion') is None
import nwp_package, nwp_retained
assert pathlib.Path(nwp_package.__file__).resolve().is_relative_to(root)
for name, versions in json.loads(sys.argv[1]):
    raw = pathlib.Path(name).read_bytes()
    model = nwp_package.decode_package(raw, allow_dev=True)
    assert nwp_package.encode_package(model) == raw
    assert [bank.version for bank in nwp_retained.parse_ownership(model).banks] == versions
"""
    argv = [sys.executable, "-I", "-B", "-S", "-c", script,
            json.dumps([(name, versions) for name, _, versions in models])]
    result = subprocess.run(argv, cwd=extracted, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    (extracted / "tools/nwp_retained_v3.py").unlink()
    missing = subprocess.run(argv, cwd=extracted, capture_output=True, text=True, timeout=30)
    assert missing.returncode != 0 and "nwp_retained_v3" in missing.stderr
