"""RDL5 wire/link/replay controls; structural DXIL is not native GPU proof."""
from copy import deepcopy
from dataclasses import astuple, replace
from hashlib import sha256
import json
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
import nw13_audio
import nwp_package as wire
import nwp_retained
import release_sample_delivery as delivery
from test_nw06_raster_package import encode_invalid, op
from test_nw06_retained_film import FOLDER, structural_program
from test_nw06_retained_wire import standalone, static_document
from test_nw06_retained_sampled_wire import sampled_document


def motion_document(name="neutral-motion-lit"):
    return compiler.load_graph(ROOT / "fixtures/graphs/channels15" / (name + ".nwgraph"))


def maximum_image_document():
    document = motion_document()
    recipe = json.loads(document.nodes["pattern"].params["recipe"][0])
    recipe.update(width=1024, height=512, blur=[.01, .01], transforms=[[0, 1, 1, .5, .5, 0]] * 4)
    recipe["branches"] *= 2
    for branch in recipe["branches"]:
        branch["transforms"] = [[0, 1, 1, .5, .5, 0]] * 4
    document.nodes["pattern"].params["recipe"] = [json.dumps(recipe)]
    return document


def alter_table(model, offset, value):
    table = next(p for p in model.parameters if p.type == abi.V5_TABLE_TYPE)
    payload = bytearray(table.value); struct.pack_into("<I", payload, offset, value)
    return replace(model, parameters=[replace(p, value=bytes(payload)) if p == table else p for p in model.parameters])


def rdl5_mutations(model):
    """The actual Python and C++ readers receive the same complete byte cases."""
    proof = nwp_retained.parse_ownership(model)
    bank = next(b for b in proof.banks if b.version == 5)
    table = next(p for p in model.parameters if p.type == abi.V5_TABLE_TYPE)
    for name, word, value in (("v3-magic", 0, abi.V3_DRAW_MAGIC), ("v3-version", 1, 3),
        ("draw-count", 2, 17), ("foreign-table", 3, 2), ("nonpower-width", 4, 3),
        ("oversized-width", 4, 2048), ("zero-height", 5, 0), ("zero-branches", 6, 0),
        ("excess-branches", 6, 3), ("header-reserved", 7, 1)):
        yield name, alter_table(model, 4 * word, value)
    for name, row, field, value in (("init-phase", 0, abi.PHASE, 0), ("pose", 0, abi.POSE, 2),
        ("first-instance", 0, abi.FIRST_INSTANCE, 1), ("instance-count", 0, abi.INSTANCE_COUNT, 2),
        ("source-pass-overflow", 12, abi.SOURCE_PASS, 65536), ("shadow-source-pass", 0, abi.SOURCE_PASS, 1),
        ("reserved-row", 15, 29, 1), ("nonzero-range", 12, abi.FIRST_INDEX, 3),
        ("vertex-capacity", 12, abi.VERTEX_COUNT, 0xfffffff0),
        ("shared-arguments", 12, abi.ARGUMENT, bank.rows[0].arguments),
        ("shared-pixel-shader", 15, abi.PS, bank.rows[0].ps),
        ("foreign-clock", 12, abi.CLOCK_REF, 2), ("post-image", 15, abi.IMAGE, 2),
        ("camera-material", 15, abi.MATERIAL, (bank.rows[12].material + 1) % 65536)):
        yield name, alter_table(model, 32 + 128 * row + 4 * field, value)
    yield "v3-table-type", replace(model, parameters=[replace(p, type=abi.V3_TABLE_TYPE) if p == table else p
                                                      for p in model.parameters])
    for family in (abi.V5_INIT, abi.V5_SURFACE, abi.V5_OUTPUT):
        old = family.removesuffix(".v5") + ".v3"
        for field, role in (("root_signatures", "family"), ("shaders", "family"), ("resources", "pass_family")):
            record = next((r for r in getattr(model, field) if getattr(r, role) == family), None)
            if record is not None:
                yield "v3-" + field + "-" + family, replace(model, **{field: [
                    replace(r, **{role: old}) if r == record else r for r in getattr(model, field)]})
    root = next(r for r in model.root_signatures if r.root_signature_id in bank.roots and
                any(b.name == "image_work_b" for b in r.bindings))
    bindings = (*root.bindings[:1], replace(root.bindings[1], slot=6), *root.bindings[2:])
    yield "root-register-alias", replace(model, root_signatures=[replace(r, bindings=bindings) if r == root else r
                                                                 for r in model.root_signatures])
    init = list(model.initialization)
    at = init.index(op("init.set_root_signature", ("root_signature_ref", root.root_signature_id)))
    aliased = list(init); aliased[at + 2] = replace(aliased[at + 2], operands=(
        *aliased[at + 2].operands[:2], aliased[at + 1].operands[-1]))
    yield "work-resource-alias", replace(model, initialization=aliased)
    shader = next(s for s in model.shaders if s.shader_id in bank.shaders and s.entry_point == "RetainedImageMip15CS")
    site = next(i for i, inst in enumerate(init) if inst.opcode == "init.dispatch" and inst.operands[-1].value == shader.shader_id)
    yield "missing-image-stage", replace(model, initialization=init[:site - 4] + init[site + 1:])
    yield "duplicate-image-stage", replace(model, initialization=init[:site + 1] + init[site - 4:site + 1] + init[site + 1:])
    wrong = list(init); wrong[site] = replace(wrong[site], operands=(replace(wrong[site].operands[0], value=0xffffffff), *wrong[site].operands[1:]))
    yield "mip-work-count", replace(model, initialization=wrong)
    upload = op("init.upload_resource", ("resource_ref", bank.table))
    yield "late-table-upload", replace(model, initialization=[inst for inst in init if inst != upload] + [upload])
    frame = list(model.frame)
    site = frame.index(op("frame.execute_indirect", ("resource_ref", bank.rows[0].arguments), ("u32", 1)))
    yield "missing-shadow-draw", replace(model, frame=frame[:site] + frame[site + 1:])
    work = next(r for r in model.resources if r.resource_id in bank.resources and r.name == "image_work_b")
    yield "frame-init-work-reference", replace(model, frame=frame[:site] + [
        op("frame.barrier", ("u32", 8), ("resource_ref", work.resource_id))] + frame[site:])
    other = next((b for b in proof.banks if b.version != 5), None)
    if other:
        yield "foreign-bank-image", alter_table(model, 32 + 128 * 15 + 4 * abi.IMAGE, other.rows[-1].retained)


@pytest.mark.parametrize("case", ["neutral-motion-lit", "bwsquare-motion-source", "maximum-image"])
def test_rdl5_python_reader_keeps_static_bank_shape_and_rejects_malformed_ownership(monkeypatch, case):
    document = maximum_image_document() if case == "maximum-image" else motion_document(case)
    model = standalone(document=document)
    bank, = nwp_retained.parse_ownership(model).banks
    assert bank.version == 5 and (len(bank.rows), len(bank.resources), len(bank.roots)) == (16, 38, 10)
    table = next(p for p in model.parameters if p.type == abi.V5_TABLE_TYPE)
    assert len(table.value) == 2080 and struct.unpack_from("<4I", table.value) == (abi.V5_DRAW_MAGIC, 5, 16, bank.table)
    raw = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(raw, allow_dev=True)) == raw
    plan = schedule.build_logical_schedule(model, frames_in_flight=2)
    assert all(not any(a.phase == "frame" for a in r.access) for r in plan.resources if r.name.startswith("image_work_"))
    for name, malformed in rdl5_mutations(model):
        with pytest.raises(ValueError):
            nwp_retained.parse_ownership(malformed)
        valid, diagnostics = wire.validate_package_bytes(encode_invalid(malformed, monkeypatch))
        assert not valid and diagnostics, (name, diagnostics)


def motion_mixed_program(tmp_path):
    source = compiler.load_graph(FOLDER / "debris-village-study.nwgraph")
    children = {"motion.nwgraph": motion_document(), "static.nwgraph": static_document(),
                "sampled.nwgraph": sampled_document()}
    for name, child in children.items():
        child.settings.update(nw06_output_width="1920", nw06_output_height="1080")
        child.nodes["render"].params["output_view"] = ["receiver"]
        if name != "motion.nwgraph":
            child.nodes["render"].params["duration_ticks"] = ["5000"]
        (tmp_path / name).write_text(compiler.emit_semantic_graph_text(child), encoding="utf-8")
    template = source.nodes["shot"]
    source.nodes = {key: node for key, node in source.nodes.items() if node.operator_id != "nw.film.clip"}
    previous = "clips"
    for name, target, local in (("motion", "motion.nwgraph", 6000), ("static", "static.nwgraph", 300),
                               ("sampled", "sampled.nwgraph", 400), ("return", "motion.nwgraph", 21000)):
        clip = deepcopy(template); clip.node_id = name
        clip.params = {"duration": ["1000"], "local_start": [str(local)], "label": [name], "production": [target]}
        clip.inputs = {"previous": (previous, "out")}; source.nodes[name] = clip; previous = name
    source.nodes["sequence"].inputs["clips"] = (previous, "out")
    song = json.loads((FOLDER / "silent-clock.song.json").read_bytes()); song["duration_ticks"] = 4000
    (tmp_path / "silent-clock.song.json").write_text(json.dumps(song), encoding="utf-8")
    source.nodes["score"].params["sha256"] = [sha256(nw13_audio.compile_to_nwas(song)).hexdigest()]
    path = tmp_path / "mixed.nwgraph"; path.write_text(compiler.emit_semantic_graph_text(source), encoding="utf-8")
    return structural_program(compiler.load_graph(path))


def test_v5_v3_v4_v5_link_relocates_typed_fields_and_reconstructs_source(tmp_path, monkeypatch):
    document, film, lowered, model = motion_mixed_program(tmp_path)
    proof = nwp_retained.parse_ownership(model)
    assert [b.version for b in proof.banks] == [5, 3, 4] and len(proof.body_spans) == 4
    first, static, sampled, last = (tuple(model.frame[a:b]) for a, b in proof.body_spans)
    assert first == last and len({first, static, sampled}) == 3
    for index, bank in enumerate(proof.banks):
        for other in proof.banks[index + 1:]:
            assert bank.resources.isdisjoint(other.resources)
            assert bank.roots.isdisjoint(other.roots) and bank.shaders.isdisjoint(other.shaders)
    raw = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(raw, allow_dev=True)) == raw
    leaf = retained.lower_program(compiler.load_graph(tmp_path / "motion.nwgraph"))
    before = next(p for p in leaf.parameters if p.type == abi.V5_TABLE_TYPE)
    after = next(p for p in model.parameters if p.type == abi.V5_TABLE_TYPE)
    old_table, old_rows = nwp_retained.decode(before.value)
    new_table, new_rows = nwp_retained.decode(after.value)
    assert old_table != new_table == proof.banks[0].table
    old_header, new_header = struct.unpack_from("<8I", before.value), struct.unpack_from("<8I", after.value)
    assert old_header[:3] + old_header[4:] == new_header[:3] + new_header[4:]
    references = {*abi.RESOURCE_WORDS, *abi.SHADER_WORDS, *abi.ROOT_WORDS}
    for old, new in zip(old_rows, new_rows, strict=True):
        previous, current = astuple(old)[:27] + old.reserved, astuple(new)[:27] + new.reserved
        assert all(previous[i] == current[i] for i in range(32) if i not in references)
    delivery.check_raster_program(document, film, model, lowered)
    roles = delivery.raster_program_rows(document, film, model, lowered)
    for bank, occurrences in zip(proof.banks, ([0, 3], [1], [2]), strict=True):
        assert all([o[0] for o in row["occurrences"]] == occurrences for row in roles if row["slot"] in bank.shaders)
    for name, malformed in rdl5_mutations(model):
        with pytest.raises(ValueError):
            nwp_retained.parse_ownership(malformed)
        valid, diagnostics = wire.validate_package_bytes(encode_invalid(malformed, monkeypatch))
        assert not valid and diagnostics, (name, diagnostics)
    forged = model
    for row in range(12, 16):
        forged = alter_table(forged, 32 + 128 * row + 4 * abi.MATERIAL, 65535)
    wire.encode_package(forged)
    with pytest.raises(ValueError, match="schedule disagrees with source"):
        delivery.check_raster_program(document, film, forged, lowered)


def test_rdl5_native_reader_roundtrip_and_malformed_ownership(tmp_path, monkeypatch):
    cxx = shutil.which("c++") or shutil.which("clang++")
    if not cxx or sys.platform == "win32":
        pytest.skip("portable C++20 reader; native Windows runs its separate player")
    reader = tmp_path / "reader"
    subprocess.run([cxx, "-std=c++20", "-O1", "-Werror=shadow", "-I", str(ROOT / "src"),
        str(ROOT / "tests/nw06_raster_package_contract.cpp"), str(ROOT / "src/package/nwp_format.cpp"),
        str(ROOT / "src/player/resource_plan.cpp"), "-o", str(reader)], check=True, timeout=120)
    mixed = tmp_path / "mixed"; mixed.mkdir()
    models = [standalone(document=motion_document()), standalone(document=motion_document("bwsquare-motion-source")),
              standalone(document=maximum_image_document()), motion_mixed_program(mixed)[-1]]
    package, output = tmp_path / "source.nwp", tmp_path / "roundtrip.nwp"
    for model in models:
        raw = wire.encode_package(model); package.write_bytes(raw)
        run = subprocess.run([str(reader), str(package), str(output), "roundtrip"], capture_output=True, text=True, timeout=20)
        assert run.returncode == 0, run.stderr
        assert output.read_bytes() == raw
        for name, malformed in rdl5_mutations(model):
            package.write_bytes(encode_invalid(malformed, monkeypatch))
            run = subprocess.run([str(reader), str(package), str(output), "roundtrip"], capture_output=True, text=True, timeout=20)
            assert run.returncode == 3, (name, run.stderr)


def test_ordinary_export_rejects_stale_motion_roles(tmp_path):
    optimized = optimizer.optimize_graph(motion_document())
    document = optimized.materialize_document(apply_accepted_fusions=False)
    rows = export._compile_raster_shaders(document, (96, 96), dxc_executable=None, optimization="O2",
        allow_unpinned_dxc=False, allow_test_payloads=True, working_directory=tmp_path)
    model = export.build_package(optimized, document=document, shader_rows=rows, width=96, height=96, allow_test_payloads=True)
    assert {row["family"] for row in rows} == abi.V5_FAMILIES and not model.flags
    for node in ("motion", "common"):
        edited = deepcopy(document)
        recipe = json.loads(edited.nodes[node].params["transforms"][0]); recipe["stages"][0]["translation"][1] += .125
        edited.nodes[node].params["transforms"] = [json.dumps(recipe)]
        with pytest.raises(ValueError, match="compiled role does not match the saved graph"):
            export.build_package(optimized, document=edited, shader_rows=rows, width=96, height=96, allow_test_payloads=True)


@pytest.mark.parametrize("delivery", ["nw11", "nw13"])
def test_extracted_shipping_helpers_read_rdl5_without_source_compiler(tmp_path, delivery):
    # These are the real, deliberately small package-reader closures. Source
    # re-export uses the SDK; motion compilation must not become a dependency
    # of a physical bundle's independent immutable-package reader.
    from nw11_build_bundle import TOOL_FILES
    from nw13_physical_film import HELPERS
    helpers = TOOL_FILES if delivery == "nw11" else HELPERS
    models = [("motion.nwp", standalone(document=motion_document()), [5])]
    if delivery == "nw13":
        source = tmp_path / "mixed-source"; source.mkdir()
        models.append(("mixed.nwp", motion_mixed_program(source)[-1], [5, 3, 4]))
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
    assert [b.version for b in nwp_retained.parse_ownership(model).banks] == versions
"""
    args = [sys.executable, "-I", "-B", "-S", "-c", script,
            json.dumps([(name, versions) for name, _, versions in models])]
    checked = subprocess.run(args, cwd=extracted, capture_output=True, text=True, timeout=30)
    assert checked.returncode == 0, checked.stderr
    # The positive run really exercised the shared v3/v5 ownership module.
    # An incomplete delivered reader must fail instead of using the checkout.
    (extracted / "tools/nwp_retained_v3.py").unlink()
    missing = subprocess.run(args, cwd=extracted, capture_output=True, text=True, timeout=30)
    assert missing.returncode != 0 and "nwp_retained_v3" in missing.stderr
