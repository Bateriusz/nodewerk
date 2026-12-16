"""Source-derived RGR1 geometry and unchanged historical HLSL."""

from dataclasses import replace
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import struct
import shutil
import subprocess
import sys
from types import SimpleNamespace
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
from debris_material_source import historical_projection
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_geometry_recipe as recipe
import nw06_retained_mesh as mesh
import nw06_retained_shaders as shaders
from test_nw06_retained_wire import retained_public_reader

DEBRIS = ROOT / "samples/debris-village-study/retained-facades.nwgraph"
NEUTRAL = ROOT / "fixtures/nw06/retained-clothing/dual-receiver-fhd.nwgraph"


def rows(payload, ordinal, width):
    start, count = struct.unpack_from("<2I", payload, 32+8*ordinal)
    return list(struct.iter_unpack(f"<{width}I", payload[start:start+4*width*count]))


def test_source_recipe_shares_producer_kernel_while_preserving_literal_hlsl():
    raw = historical_projection(DEBRIS.read_bytes())
    doc, errors = compiler.parse_graph_text(raw.decode())
    assert not errors
    scene = retained.read(doc)
    assert scene.geometry_recipes
    marked = b"nw.render.retained_passes@8.0.0"
    assert raw.count(marked) == 1
    legacy_bytes = raw.replace(marked, b"nw.render.retained_passes@2.0.0")
    assert sha256(legacy_bytes).hexdigest() == "a1552ea83399fc43c5516ceedc8945fdc60dba86e1fe2ec0932193961980de23"
    legacy, diagnostics = compiler.parse_graph_text(legacy_bytes.decode("utf-8"))
    assert not diagnostics
    assert retained.read(legacy) == replace(scene, geometry_recipes=False)
    a, b = [shaders.recipe_producer(bank, index) for index, bank in enumerate(scene.producers)]
    assert a[0] == b[0]
    assert a[1] != b[1]
    assert "ByteAddressBuffer Recipe:register(t0)" in a[0]
    assert "uint k=fi.z+" in a[0]
    for i, (_, payload) in enumerate((a, b)):
        assert struct.unpack_from("<8I", payload) == (0x31524752, 1, 1, i, 10, len(payload), 13, 0)
        assert len(rows(payload, 10, 2)) == len(scene.producers[i].triangles)
        assert rows(payload, 11, 3) == [corners for _, _, corners in scene.producers[i].triangles]
    rx, receiver = shaders.recipe_receiver(scene)
    assert struct.unpack_from("<8I", receiver) == (0x31524752, 1, 2, 0, 10, len(receiver), 21, 0)
    assert rows(receiver, 13, 1) == [(0,), (632,)]
    assert [word[0] for word in rows(receiver, 18, 46)] == [7, 7, 4, 4, 15]
    assert len(rows(receiver, 12, 1)) == 17_948
    assert "local_face=fid-LoadReceiverFirst(receiver)" in rx
    assert "static const uint2 FragmentFace" not in rx
    assert [sha256(shaders.producer(p).encode()).hexdigest() for p in scene.producers] == [
        "8b3a2186c43b0e12213b5b32ceb5e710b45a3ab131c7346e245a7524a21aeb41",
        "af9f5ad947f766790f4c168a30d6189f6504355d264ef22f8404a6a7f4efd3cd",
    ]
    assert sha256(shaders.receiver_v2(scene).encode()).hexdigest() == \
        "df9460ba2a436eec6eb70c43b1e986aab1fb30c2dcf96bf47c77b4058b7ebfa5"


def test_compaction_uses_original_cylinder_face_and_srt_bits_even_if_first_use_is_dead():
    negative_zero = (1, 1, 1, 0, 0, 0, -0.0, 0, 0)
    identity = (1, 1, 1, 0, 0, 0, 0.0, 0, 0)
    geometry = SimpleNamespace(assembly={
        "prototypes": (
            dict(id=1, kind="box", tessellation=(32, 32, 32), flags=0, srt=negative_zero),
            dict(id=2, kind="cylinder8", tessellation=(8, 1, 1), flags=0, srt=identity),
        ),
        "placements": (dict(prototype=1, steps=(dict(op="drop_faces", mask=63),)),
                       dict(prototype=2, steps=())),
        "transform": identity,
    }, triangles=((1, 7, (0, 1, 2)), (1, 7, (0, 2, 3))))
    tables = recipe.producer_tables(geometry)
    assert tables["Primitive"] == [(2, 0, 0, 0)]
    assert tables["FaceIndex"] == [(0, 4, 7)]
    assert tables["Translation"] == [(0x80000000, 0, 0)]
    assert tables["Placement"] == [(0, 0, 0)]
    assert tables["Step"] == [(3, 0, 0, 0)]
    assert tables["TriangleFace"] == [(0, 0), (0, 0)]


def test_receiver_keeps_an_explicit_empty_source_branch_without_neighbors():
    scene = retained.read(compiler.load_graph(NEUTRAL))
    first, second = scene.receivers
    old = first.recipe["branches"][0]
    empty = dict(old, id=old["id"]+1, steps=(*old["steps"], {"op": "drop_faces", "mask": 3}))
    raw = dict(first.recipe, branches=(empty, old))
    first = replace(first, recipe=raw, faces=mesh.receiver_faces(raw))
    tables = recipe.receiver_tables(replace(scene, receivers=(first, second)))
    assert [p[0] for p in tables["Placement"]] == [0, 1, 2]
    assert [p[1] for p in tables["Primitive"]] == [0, 0, 1]
    assert tables["FragmentFace"] == [(1, 0), (2, 1)]
    assert tables["NormalStart"] == [(i,) for i in range(9)]
    assert tables["NormalFace"] == [(0,)]*4 + [(1,)]*4



def recipe_source(path):
    if path == DEBRIS:
        return historical_projection(path.read_bytes()).decode()
    return path.read_text().replace("nw.render.retained_passes@2.0.0", "nw.render.retained_passes@8.0.0")


def test_ordinary_recipe_package_uses_only_the_explicit_source_renderer():
    import nwp_package as nwp
    import nwp_retained
    from test_nw06_retained_wire import standalone

    legacy = standalone(document=compiler.load_graph(NEUTRAL))
    source, diagnostics = compiler.parse_graph_text(recipe_source(NEUTRAL))
    assert not diagnostics
    assert retained.read(source).geometry_recipes
    new = standalone(document=source)
    assert nwp.encode_package(nwp.decode_package(nwp.encode_package(new), allow_dev=True)) == nwp.encode_package(new)
    assert not any(p.type == recipe.TYPE for p in legacy.parameters)
    assert [p.parameter_id for p in new.parameters if p.type == recipe.TYPE] == [150, 151, 152]
    assert new.frame == legacy.frame
    assert len(new.initialization) == len(legacy.initialization)+9
    assert len(nwp_retained.parse_ownership(new).banks) == 1
    assert [(op.operands[-1].value, *(a.value for a in op.operands[:3])) for op in new.initialization
            if op.opcode == "init.dispatch" and op.operands[-1].value in (100, 116, 601)] == [
                (100, 1, 1, 1), (116, 5, 1, 1), (601, 2, 1, 1),
            ]
    _, problems = compiler.parse_graph_text(recipe_source(NEUTRAL).replace("nw.mesh.assembly@2.0.0", "nw.mesh.assembly@8.0.0", 1))
    assert any(p["code"] == "unknown_operator_version" for p in problems)


@pytest.mark.parametrize("owner", ["nw11", "nw13"])
def test_extracted_reader_accepts_legacy_and_recipe_packages(tmp_path, owner, monkeypatch):
    from test_nw06_raster_package import encode_invalid
    import nwp_package as nwp
    from nw11_build_bundle import TOOL_FILES
    from nw13_physical_film import HELPERS
    from test_nw06_retained_wire import standalone

    marked, diagnostics = compiler.parse_graph_text(recipe_source(NEUTRAL))
    assert not diagnostics
    models = {
        "literal.nwp": standalone(document=compiler.load_graph(NEUTRAL)),
        "recipe.nwp": standalone(document=marked),
        "sampled-raw.nwp": standalone(document=compiler.load_graph(
            ROOT / "fixtures/nw06/retained-sampled-recipe/neutral-raw.nwgraph")),
    }
    helpers = TOOL_FILES if owner == "nw11" else HELPERS
    archive_path = tmp_path / "reader.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        for name in helpers:
            archive.write(ROOT / "tools" / name, "tools/" + name)
        for name, model in models.items():
            archive.writestr(name, nwp.encode_package(model))
        raw_bank = models["sampled-raw.nwp"]
        wrong_family = replace(raw_bank, resources=[
            replace(r, pass_family="compute.nw06.retained_init.v2") if r.resource_id == 150 else r
            for r in raw_bank.resources])
        archive.writestr("wrong-family.nwp", encode_invalid(wrong_family, monkeypatch))
        missing = replace(raw_bank, parameters=[p for p in raw_bank.parameters if p.parameter_id != 151])
        archive.writestr("missing.nwp", encode_invalid(missing, monkeypatch))
    extracted = tmp_path / "extracted"
    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(extracted)

    script = """import importlib.util, pathlib, sys
root = pathlib.Path.cwd()
sys.path.insert(0, str(root / 'tools'))
for name in ('nw03_compiler', 'nw06_raster_shaders', 'nw06_multipart_images', 'nw06_retained_composition_v12'):
    assert importlib.util.find_spec(name) is None
shared = ('nw06_raster', 'nw06_retained_mesh', 'nw06_retained_geometry_recipe')
for name in shared:
    assert pathlib.Path(importlib.util.find_spec(name).origin).resolve() == root/'tools'/(name+'.py')
    assert name not in sys.modules
import nwp_package, nwp_retained, nw06_retained_geometry_wire, nwp_retained_geometry_recipe
for module in (nwp_package, nwp_retained, nw06_retained_geometry_wire, nwp_retained_geometry_recipe):
    assert pathlib.Path(module.__file__).resolve().is_relative_to(root)
for name, version, recipe_ids in (('literal.nwp', 2, []), ('recipe.nwp', 2, [150, 151, 152]),
                                  ('sampled-raw.nwp', 4, [150, 151, 152])):
    raw = (root / name).read_bytes()
    model = nwp_package.decode_package(raw, allow_dev=True)
    assert nwp_package.encode_package(model) == raw
    bank, = nwp_retained.parse_ownership(model).banks
    assert bank.version == version
    assert [p.parameter_id for p in model.parameters if p.type == nwp_retained.RECIPE_TYPE] == recipe_ids
    assert set(recipe_ids) <= bank.resources
for name in ("wrong-family.nwp", "missing.nwp"):
    assert not nwp_package.validate_package_bytes((root / name).read_bytes())[0]
assert all(name not in sys.modules for name in shared)
"""
    command = [sys.executable, "-I", "-B", "-S", "-c", script]
    result = subprocess.run(command, cwd=extracted, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr

    (extracted / "tools/nw06_retained_geometry_wire.py").unlink()
    incomplete = subprocess.run(command, cwd=extracted, capture_output=True, text=True, timeout=30)
    assert incomplete.returncode != 0 and "No module named 'nw06_retained_geometry_wire'" in incomplete.stderr


def _section_offset(parameter, ordinal):
    return struct.unpack_from("<I", parameter.value, 32+8*ordinal)[0]


def _replace_payload(model, old, updated):
    return replace(model, parameters=[updated if p == old else p for p in model.parameters])


def _neutral_wire_mutations(model):
    producer, _, receiver = (p for p in model.parameters if p.type == recipe.TYPE)
    for label, param, offset, word in (
        ("magic", producer, 0, 0), ("version", producer, 4, 2), ("role", producer, 8, 3),
        ("ordinal", producer, 12, 2), ("owner", producer, 16, 1),
        ("length", producer, 20, len(producer.value)-4), ("sections", producer, 24, 21),
        ("header reserved", producer, 28, 1), ("directory gap", producer, 32, _section_offset(producer, 0)+4),
        ("directory overflow", producer, 36, 0xffffffff), ("nonfinite", producer, _section_offset(producer, 0), 0x7fc00000),
        ("subnormal", producer, _section_offset(producer, 1), 1), ("singular scale", producer, _section_offset(producer, 0), 0),
        ("tessellation", producer, _section_offset(producer, 5), 33),
        ("face", producer, _section_offset(producer, 10)+4, 0xffffffff),
        ("triangle lane", producer, _section_offset(producer, 11), 4),
        ("receiver primitive", receiver, _section_offset(receiver, 9), 1),
        ("receiver owner", receiver, _section_offset(receiver, 10), 1),
        ("adjacency tail", receiver, _section_offset(receiver, 11)+4, 0xffffffff),
        ("adjacency neighbor", receiver, _section_offset(receiver, 12), 1),
        ("branch translation", receiver, _section_offset(receiver, 18)+28*4, 0x80000000),
        ("gradient", receiver, _section_offset(receiver, 20), 0),
    ):
        changed = bytearray(param.value)
        struct.pack_into("<I", changed, offset, word)
        yield label, _replace_payload(model, param, replace(param, value=bytes(changed)))
    for label, fields in (
        ("parameter name", {"name": f"nw.buffer.init.0{producer.parameter_id}"}),
        ("parameter phase", {"phase": "frame"}), ("parameter count", {"component_count": producer.component_count-1}),
        ("parameter timeline", {"timeline_start_frame": 1, "timeline_end_frame": 1}),
        ("parameter type", {"type": "retained_geometry_recipe_v2"}),
    ):
        yield label, _replace_payload(model, producer, replace(producer, **fields))
    init, rid = model.initialization, producer.parameter_id
    upload, = (i for i, op in enumerate(init) if op.opcode == "init.upload_resource" and op.operands[0].value == rid)
    bind, = (i for i, op in enumerate(init) if op.opcode == "init.set_descriptor_table" and op.operands[2].value == rid)
    creation, = (op for op in init if op.opcode == "init.create_resource" and op.operands[0].value == rid)
    foreign = replace(init[bind], operands=(*init[bind].operands[:2], replace(init[bind].operands[2], value=receiver.parameter_id)))
    without = init[:upload]+init[upload+1:]
    for label, altered in (
        ("missing upload", without), ("late upload", [*without, init[upload]]), ("duplicate upload", [*init, init[upload]]),
        ("duplicate creation", [creation, *init]), ("foreign bind", [*init[:bind], foreign, *init[bind+1:]]),
    ):
        yield label, replace(model, initialization=altered)
    for label, fields in (
        ("wrong resource family", {"pass_family": "compute.nw06.retained_init.v4"}),
        ("wrong resource slot", {"binding_slot": 13}), ("wrong resource width", {"width": 1}),
    ):
        yield label, replace(model, resources=[replace(r, **fields) if r.resource_id == rid else r for r in model.resources])


@pytest.mark.parametrize("authored", [False, True], ids=["neutral", "debris-master"])
def test_receiver_primitive_swap_and_malformed_recipe_reject_in_public_readers(monkeypatch, tmp_path, request, authored):
    import subprocess
    import nwp_package as nwp
    from test_nw06_raster_package import encode_invalid
    from test_nw06_retained_wire import standalone

    source, diagnostics = compiler.parse_graph_text(recipe_source(DEBRIS if authored else NEUTRAL))
    assert not diagnostics
    left, right = 2, 3
    if not authored:
        fragments = source.nodes["fragments"]
        controls = json.loads(fragments.params["recipe"][0])
        first, = controls["branches"]
        second = deepcopy(first)
        second["id"] += 1
        second["primitive"]["id"] += 1
        second["primitive"]["srt"][6] = 0.125
        controls["branches"].append(second)
        fragments.params["recipe"] = [json.dumps(controls, separators=(",", ":"))]
        left, right = 0, 1
    model = standalone(document=source)
    receiver = next(p for p in model.parameters if p.type == recipe.TYPE and p.parameter_id == 152)
    assert rows(receiver.value, 5, 3)[left] == rows(receiver.value, 5, 3)[right]
    primitive = rows(receiver.value, 4, 4)
    assert primitive[left][3] != primitive[right][3]
    placement_offset = _section_offset(receiver, 9)
    swapped = bytearray(receiver.value)
    struct.pack_into("<I", swapped, placement_offset+3*4*left, right)
    struct.pack_into("<I", swapped, placement_offset+3*4*right, left)
    source, diagnostics = compiler.parse_graph_text(recipe_source(NEUTRAL))
    assert not diagnostics
    neutral = standalone(document=source)
    cases = [("same-tessellation receiver primitive swap", _replace_payload(model, receiver, replace(receiver, value=bytes(swapped)))),
             *_neutral_wire_mutations(neutral)]
    encoded = [(label, encode_invalid(altered, monkeypatch)) for label, altered in cases]
    for label, raw in encoded:
        valid, errors = nwp.validate_package_bytes(raw, allow_dev=True)
        assert not valid and not any("checksum" in e["code"] for e in errors), (label, errors)
    cxx = shutil.which("c++") or shutil.which("clang++")
    if cxx is None or sys.platform == "win32":
        return  # The existing native C++ validation suite owns this platform.
    reader = request.getfixturevalue(retained_public_reader.__name__)
    path, result = tmp_path / "input.nwp", tmp_path / "result.nwp"
    for valid_model in (model, neutral):
        path.write_bytes(nwp.encode_package(valid_model))
        subprocess.run([reader, path, result, "roundtrip"], check=True, timeout=20)
        assert path.read_bytes() == result.read_bytes()
    for label, raw in encoded:
        path.write_bytes(raw)
        invalid = subprocess.run([reader, path, result, "roundtrip"], capture_output=True, timeout=20)
        assert invalid.returncode == 3 and b"checksum" not in invalid.stderr.lower(), (label, invalid.stderr)


def test_linked_recipe_owner_relocates_and_survives_legacy_return(tmp_path):
    import nw20_whole_film as whole
    import nwp_package as nwp
    import nwp_retained
    from test_nw06_retained_film import structural_program

    workspace = tmp_path / "authored"
    shutil.copytree(NEUTRAL.parent, workspace)
    child = workspace / NEUTRAL.name
    child.write_text(recipe_source(NEUTRAL))
    master = workspace / "mixed-return-fhd.nwgraph"
    _, _, _, model = structural_program(compiler.load_graph(master))
    payload = nwp.encode_package(model)
    assert nwp.encode_package(nwp.decode_package(payload, allow_dev=True)) == payload
    proof = nwp_retained.parse_ownership(model)
    raw, = [b for b in proof.banks if b.version == 2]
    sidecars = [p for p in model.parameters if p.type == recipe.TYPE]
    assert len(sidecars) == 3 and raw.table != 10
    assert {struct.unpack_from("<I", p.value, 16)[0] for p in sidecars} == {raw.table}
    bound = recipe.fingerprint_entries(model.parameters, model.root_signatures, model.initialization)
    assert [v["resource_id"] for v in bound] == [p.parameter_id for p in sidecars]
    assert len(proof.body_spans) == 3
    first, middle, last = (tuple(model.frame[a:b]) for a,b in proof.body_spans)
    assert first == last and first != middle
    other = workspace / "second.nwgraph"
    alternate = compiler.load_graph(child)
    aux = alternate.nodes["fragments_aux"]
    controls = json.loads(aux.params["recipe"][0])
    controls["branches"][0]["uv_source"] = "uv"
    aux.params["recipe"] = [json.dumps(controls, separators=(",", ":"))]
    other.write_text(compiler.emit_semantic_graph_text(alternate))
    master.write_text(master.read_text().replace("param production v1-red-receiver-fhd.nwgraph", "param production second.nwgraph"))
    _, film, _, two = structural_program(compiler.load_graph(master))
    assert len(whole.raster_inputs(film)) == 3
    two_proof = nwp_retained.parse_ownership(nwp.decode_package(nwp.encode_package(two), allow_dev=True))
    assert len(two_proof.banks) == 2
    assert two_proof.banks[0].resources.isdisjoint(two_proof.banks[1].resources)
    owners = {struct.unpack_from("<I", p.value, 16)[0] for p in two.parameters if p.type == recipe.TYPE}
    assert owners == {b.table for b in two_proof.banks}
