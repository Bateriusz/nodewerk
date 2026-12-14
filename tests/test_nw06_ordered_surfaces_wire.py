"""Neutral source10/RDL7 ownership through both ordinary package readers.

Structural DXIL isolates wire and scheduling predicates; these tests make no
GPU or source-production claim. Parametrized cases own private mutable paths
and share the existing authenticated, controller-owned public C++ reader.
"""

from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_prototype as prototype
import nw06_retained_surface_layout as surface
import nw13_audio
import nwp_package as wire
import nwp_retained
import release_sample_delivery as delivery
from test_nw06_raster_package import encode_invalid, op
from test_nw06_retained_film import structural_program
from test_nw06_retained_wire import assert_public_roundtrip, retained_public_reader, standalone


SOURCE = ROOT / "fixtures/graphs/channels15/neutral-ordered-surfaces.nwgraph"
FILM = ROOT / "fixtures/whole_film/projection-translation"


def document():
    return compiler.load_graph(SOURCE)


def edit_json(doc, node, key, change):
    value = json.loads(doc.nodes[node].params[key][0])
    change(value)
    doc.nodes[node].params[key] = [json.dumps(value)]
    return doc


def shadow_document(mode):
    doc = document()
    if mode == "ordinary":
        return doc
    lights = json.loads(doc.nodes["render"].params["lights"][0])
    template = lights["rows"][0]
    lights["rows"] = [dict(template, id=100 + i, shadow=(mode != "no-shadows" and i in (1, 3)),
                           position=[i - 2, 3, -4]) for i in range(4)]
    doc.nodes["render"].params["lights"] = [json.dumps(lights)]
    if mode == "empty-casters":
        edit_json(doc, "render", "receiver_materials",
                  lambda value: [row.update(casts_shadow=False) for row in value["rows"][:2]])
    return doc


@pytest.fixture(scope="module")
def direct_models():
    return {name: standalone(document=shadow_document(name))
            for name in ("ordinary", "sparse", "empty-casters", "no-shadows")}


def linked_program(folder):
    """Ordinary neutral A/B/A composition, without an authored-demo template."""
    folder.mkdir(parents=True, exist_ok=True)
    first, sibling = document(), document()
    edit_json(sibling, "shell", "recipe", lambda value: value.update(uv_offset=[.25, .125, .125]))
    for name, child in (("first.nwgraph", first), ("sibling.nwgraph", sibling)):
        # The editable composition contract owns an FHD source canvas. This
        # structural package has no native render or production image capture.
        child.settings.update(nw06_output_width="1920", nw06_output_height="1080")
        (folder / name).write_text(compiler.emit_semantic_graph_text(child), encoding="utf-8")
    master = compiler.load_graph(FILM / "neutral-film.nwgraph")
    template = master.nodes.pop("plate")
    previous = "clips"
    for name, target, local in (("first", "first.nwgraph", 0), ("sibling", "sibling.nwgraph", 1000),
                                ("return", "first.nwgraph", 2000)):
        clip = deepcopy(template)
        clip.node_id = name
        clip.params = {"production": [target], "duration": ["1000"], "local_start": [str(local)], "label": [name]}
        clip.inputs = {"previous": (previous, "out")}
        master.nodes[name] = clip
        previous = name
    master.nodes["sequence"].inputs["clips"] = (previous, "out")
    song = json.loads((FILM / "neutral-clock.song.json").read_bytes())
    song["duration_ticks"] = 3000
    score = nw13_audio.compile_to_nwas(song)
    (folder / "neutral-clock.song.json").write_text(json.dumps(song), encoding="utf-8")
    master.nodes["score"].params["sha256"] = [sha256(score).hexdigest()]
    path = folder / "neutral-film.nwgraph"
    path.write_text(compiler.emit_semantic_graph_text(master), encoding="utf-8")
    return structural_program(compiler.load_graph(path), (1920, 1080))


@pytest.fixture(scope="module")
def linked(tmp_path_factory):
    return linked_program(tmp_path_factory.mktemp("ordered-surfaces-linked"))


def change_parameter(model, parameter, value):
    return replace(model, parameters=[replace(p, value=value) if p == parameter else p for p in model.parameters])


def change_word(model, parameter, word, value):
    data = bytearray(parameter.value)
    struct.pack_into("<I", data, 4 * word, value)
    return change_parameter(model, parameter, bytes(data))


def hostile_cases(model):
    """Focused same-size role, typed-owner, resource and schedule violations."""
    bank, = nwp_retained.parse_ownership(model).banks
    table = next(p for p in model.parameters if p.type == abi.V7_TABLE_TYPE)
    rows = bank.rows
    opaque = next(i for i, row in enumerate(rows) if row.role == surface.OPAQUE_ROLE)
    additive = [i for i, row in enumerate(rows) if row.role == surface.ADDITIVE_ROLE]
    for name, word, value in (
        ("charged-work-overflow", 27, 262145),
        ("stored-count-disagrees", 26, struct.unpack_from("<I", table.value, 104)[0] + 1),
        ("shadow-outside-light-set", 7, 1 << struct.unpack_from("<I", table.value, 24)[0]),
        ("reserved-header", 28, 1),
    ):
        yield name, change_word(model, table, word, value)
    for name, row, field, value in (
        ("opaque-role", opaque, abi.ROLE, surface.ADDITIVE_ROLE),
        ("partial-prototype-span", additive[0], abi.FIRST_INDEX, rows[additive[0]].first_index + 3),
        ("opaque-instance-count", opaque, abi.INSTANCE_COUNT, 2),
        ("shell-instance-limit", additive[0], abi.INSTANCE_COUNT, 33),
        ("batch-ordinal-alias", additive[1], surface.BATCH, rows[additive[0]].reserved[2]),
        ("wrong-prototype-role", additive[0], surface.PROTOTYPE, 2),
        ("reserved-row", additive[0], 30, 1),
        ("shared-arguments", additive[0], abi.ARGUMENT, rows[opaque].arguments),
        ("same-sized-image-donor", additive[0], abi.IMAGE, rows[additive[1]].retained),
    ):
        yield name, change_word(model, table, 32 + 32 * row + field, value)
    parameter = next(p for p in model.parameters if p.type == prototype.TYPE)
    yield "foreign-prototype-owner", change_word(model, parameter, 2, rows[opaque].color)
    resource = next(r for r in model.resources if r.resource_id == parameter.parameter_id)
    yield "prototype-descriptor-role", replace(model, resources=[
        replace(r, binding_slot=14) if r == resource else r for r in model.resources])
    root = next(r for r in model.root_signatures if r.root_signature_id == surface.PROTOTYPE_ROOT)
    bindings = (*root.bindings[:-1], replace(root.bindings[-1], slot=1))
    yield "prototype-root-register-alias", replace(model, root_signatures=[
        replace(r, bindings=bindings) if r == root else r for r in model.root_signatures])
    init = list(model.initialization)
    sphere_dispatch = next(i for i, instruction in enumerate(init)
                           if instruction.opcode == "init.dispatch" and instruction.operands[-1].value == 606)
    assert init[sphere_dispatch - 1].opcode == "init.set_descriptor_table"
    wrong = list(init)
    previous = wrong[sphere_dispatch - 1]
    wrong[sphere_dispatch - 1] = replace(previous, operands=(
        *previous.operands[:-1], replace(previous.operands[-1], value=parameter.parameter_id)))
    yield "same-typed-init-owner-donor", replace(model, initialization=wrong)
    upload = op("init.upload_resource", ("resource_ref", parameter.parameter_id))
    yield "late-prototype-upload", replace(model, initialization=[instruction for instruction in init if instruction != upload] + [upload])
    frame = list(model.frame)
    main = next(instruction for instruction in frame if instruction.opcode == "frame.set_render_targets"
                and instruction.operands[0].value == rows[opaque].color)
    additive_root = op("frame.set_graphics_root_signature", ("root_signature_ref", rows[additive[0]].root))
    position = frame.index(additive_root)
    yield "repeated-main-clear", replace(model, frame=frame[:position] + [main] + frame[position:])
    first_shadow = next(i for i, instruction in enumerate(frame)
                        if instruction.opcode == "frame.set_graphics_descriptor_table"
                        and instruction.operands[-1].value == rows[0].depth)
    wrong = list(frame)
    previous = wrong[first_shadow]
    wrong[first_shadow] = replace(previous, operands=(
        *previous.operands[:-1], replace(previous.operands[-1], value=rows[1].depth)))
    yield "same-sized-shadow-face-donor", replace(model, frame=wrong)


HOSTILE_NAMES = (
    "charged-work-overflow", "stored-count-disagrees", "shadow-outside-light-set", "reserved-header",
    "opaque-role", "partial-prototype-span", "opaque-instance-count", "shell-instance-limit",
    "batch-ordinal-alias", "wrong-prototype-role", "reserved-row", "shared-arguments", "same-sized-image-donor",
    "foreign-prototype-owner", "prototype-descriptor-role", "prototype-root-register-alias",
    "same-typed-init-owner-donor", "late-prototype-upload", "repeated-main-clear", "same-sized-shadow-face-donor",
)


@pytest.fixture(scope="module")
def hostile(direct_models):
    cases = dict(hostile_cases(direct_models["ordinary"]))
    assert tuple(cases) == HOSTILE_NAMES
    return cases


@pytest.mark.parametrize("mode,mask,casters", [
    ("ordinary", 1, 1), ("sparse", 10, 1), ("empty-casters", 10, 0), ("no-shadows", 0, 1),
])
def test_source10_rdl7_round_trip_preserves_sparse_and_empty_shadow_sets(direct_models, mode, mask, casters):
    model = direct_models[mode]
    bank, = nwp_retained.parse_ownership(model).banks
    assert bank.version == 7
    table = next(p for p in model.parameters if p.type == abi.V7_TABLE_TYPE)
    header = struct.unpack_from("<32I", table.value)
    assert (header[7], header[24]) == (mask, casters)
    expected_lights = 2 if mode == "ordinary" else 4
    assert len(bank.rows) == 6 * mask.bit_count() * casters.bit_count() + 2 * expected_lights + 7
    shadows = [row for row in bank.rows if row.role == abi.SHADOW_ROLE]
    assert {row.light for row in shadows} == ({i + 1 for i in range(expected_lights) if mask & (1 << i)} if casters else set())
    depths = [r for r in model.resources if r.name == "shadow_depth"]
    assert len(depths) == 6 * mask.bit_count()
    clears = [instruction for instruction in model.frame if instruction.opcode == "frame.set_render_targets"]
    assert len(clears) == 1 + len(depths)
    assert {instruction.operands[1].value for instruction in clears[:-1]} == {r.resource_id for r in depths}
    if not casters:
        assert not shadows and not any(root.root_signature_id == abi.SHADOW_ROOT for root in model.root_signatures)
    if mode == "sparse":
        assert {row.depth for row in shadows if row.light == 2} == set(range(40, 46))
        assert {row.depth for row in shadows if row.light == 4} == set(range(46, 52))
    raw = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(raw, allow_dev=True)) == raw
    from production_distribution import _verified_retained_fingerprints

    geometry, prototypes = _verified_retained_fingerprints(model.parameters, model.initialization, model.root_signatures)
    assert [(entry["owner_table_id"], entry["ordinal"]) for entry in geometry] == [(bank.table, 0), (bank.table, 1)]
    assert [(entry["owner_table_id"], entry["ordinal"]) for entry in prototypes] == [(bank.table, 2), (bank.table, 3)]


@pytest.mark.parametrize("name", HOSTILE_NAMES)
def test_python_reader_rejects_hostile_rdl7_ownership_and_commands(hostile, name, monkeypatch):
    model = hostile[name]
    with pytest.raises(ValueError):
        nwp_retained.parse_ownership(model)
    valid, diagnostics = wire.validate_package_bytes(encode_invalid(model, monkeypatch))
    assert not valid and diagnostics, name


@pytest.mark.parametrize("mode", ("ordinary", "sparse", "empty-casters", "no-shadows"))
def test_public_cpp_reader_round_trips_rdl7(direct_models, mode, retained_public_reader, tmp_path):
    raw = wire.encode_package(direct_models[mode])
    assert_public_roundtrip(retained_public_reader, tmp_path / "input.nwp", tmp_path / "output.nwp", mode, raw)


@pytest.mark.parametrize("name", HOSTILE_NAMES)
def test_public_cpp_reader_rejects_same_hostile_rdl7_bytes(hostile, name, retained_public_reader, tmp_path, monkeypatch):
    source, output = tmp_path / "input.nwp", tmp_path / "output.nwp"
    source.write_bytes(encode_invalid(hostile[name], monkeypatch))
    run = subprocess.run([str(retained_public_reader), str(source), str(output), "roundtrip"],
                         capture_output=True, text=True, timeout=20)
    assert run.returncode == 3, (name, run.stdout, run.stderr)


def test_prototype_edits_change_owned_data_but_keep_fixed_init_kernels():
    original = document()
    body = edit_json(deepcopy(original), "body", "recipe", lambda value: value.update(levels=2))
    uv = edit_json(deepcopy(original), "shell", "recipe", lambda value: value.update(uv_offset=[.25, .125, .125]))
    leaves = [retained.lower_program(doc) for doc in (original, body, uv)]
    kernels = [{role.shader_id: role.generated for role in leaf.shaders if role.shader_id in (605, 606)}
               for leaf in leaves]
    assert len(kernels[0]) == 2 and kernels[0] == kernels[1] == kernels[2]
    packets = [{p.parameter_id: p.value for p in leaf.parameters if p.type == prototype.TYPE} for leaf in leaves]
    assert packets[0][152] != packets[1][152] and packets[0][153] == packets[1][153]
    assert packets[0][152] == packets[2][152] and packets[0][153] != packets[2][153]
    assert len(packets[0][153]) == len(packets[2][153])
    assert len(prototype.evaluate(prototype.decode(packets[1][152]))) > len(prototype.evaluate(prototype.decode(packets[0][152])))
    old_uv = prototype.evaluate(prototype.decode(packets[0][153]))
    new_uv = prototype.evaluate(prototype.decode(packets[2][153]))
    assert [vertex[:6] for vertex in old_uv] == [vertex[:6] for vertex in new_uv]
    assert any(a[6:] != b[6:] for a, b in zip(old_uv, new_uv, strict=True))
    for leaf in leaves:
        dispatches = [instruction for instruction in leaf.initialization if instruction.opcode == "init.dispatch"
                      and instruction.operands[-1].value in (605, 606)]
        assert len(dispatches) == 2 and all(tuple(a.value for a in instruction.operands[:3]) == (1, 1, 1)
                                          for instruction in dispatches)


@pytest.mark.parametrize("near,range_", ((.125, 1/16), (.125, .125), (.5, .5)))
def test_unshadowed_light_range_is_independent_of_shadow_near(near, range_):
    doc = document()
    data = json.loads(doc.nodes["render"].params["lights"][0])
    data["shadow_near"] = near
    data["rows"][0].update(shadow=False, range=range_)
    doc.nodes["render"].params["lights"] = [json.dumps(data)]
    leaf = retained.lower_program(doc)
    light = next(role.generated.hlsl for role in leaf.shaders
                 if role.generated.entry_point == "RetainedLightPS")
    assert "ShadowLoad" not in light and "Texture2D<float> Shadow" not in light
    assert "*1.0),0)" in light
    wire.encode_package(standalone(document=doc))
    data["rows"][0]["shadow"] = True
    doc.nodes["render"].params["lights"] = [json.dumps(data)]
    with pytest.raises(ValueError, match="shadowed light range"):
        retained.lower_program(doc)


def test_frozen_player_ignores_typed_prototypes_when_packing_scalar_constants(tmp_path, direct_models):
    from test_nw20_whole_player import SOURCES
    cxx = shutil.which("c++") or shutil.which("clang++")
    if os.name == "nt" or not cxx:
        pytest.skip("portable planner; Windows execution has its own native target")
    package = tmp_path / "neutral.nwp"
    package.write_bytes(wire.encode_package(direct_models["ordinary"]))
    binary = tmp_path / "ordered-surface-planner"
    # One private compilation owns the actual frozen planner for all three
    # orders; it cannot share the reader-only binary or a mutable object tree.
    subprocess.run([cxx, "-std=c++20", "-O1", "-DNW_PROFILE_DEV=1",
                    "-DNW05_FROZEN_EMBEDDED_SPECIALIZATION=1",
                    "-DNW06_COMPILE_INDEXED_INSTANCED_INDIRECT=1",
                    "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                    "-I", "src", "-I", "src/player", "-I", "src/package",
                    "-I", "src/platform", "tests/nw06_ordered_surfaces_plan.cpp",
                    *SOURCES[1:-1], "-o", str(binary)], cwd=ROOT, check=True, timeout=180)
    subprocess.run([str(binary), str(package)], cwd=ROOT, check=True, timeout=20)


@pytest.mark.parametrize("change", ("legacy-renderer", "mixed-assembly-version", "shared-image-owner",
                                    "sparse-model-prefix", "unused-model", "fractional-instances", "pass-order"))
def test_source10_rejects_mixed_versions_and_nonowned_or_unbounded_inputs(change):
    doc = document()
    render = doc.nodes["render"]
    if change == "legacy-renderer":
        render.version = "7.0.0"
    elif change == "mixed-assembly-version":
        doc.nodes["body"].version = "3.0.0"
    elif change == "shared-image-owner":
        render.inputs["texture_add_aux"] = render.inputs["texture_add"]
    elif change == "sparse-model-prefix":
        render.inputs["model_1"] = render.inputs.pop("model_0")
    elif change == "unused-model":
        extra = deepcopy(doc.nodes["surface_motion"])
        extra.node_id = "unused_motion"
        doc.nodes[extra.node_id] = extra
        render.inputs["model_1"] = (extra.node_id, "out")
    elif change == "fractional-instances":
        edit_json(doc, "render", "instances", lambda value: value["batches"][1].update(count=2.5))
    else:
        edit_json(doc, "render", "instances", lambda value: value["batches"].reverse())
    with pytest.raises(ValueError):
        retained.read(doc)


def test_ordinary_linked_relocation_reentry_and_source_packet_donor(linked, monkeypatch):
    source, film, lowered, model = linked
    proof = nwp_retained.parse_ownership(model)
    assert [bank.version for bank in proof.banks] == [7, 7] and len(proof.body_spans) == 3
    first, sibling = proof.banks
    assert first.resources.isdisjoint(sibling.resources)
    assert first.roots.isdisjoint(sibling.roots) and first.shaders.isdisjoint(sibling.shaders)
    bodies = [tuple(model.frame[a:b]) for a, b in proof.body_spans]
    assert bodies[0] == bodies[2] and bodies[0] != bodies[1]
    parameters = [p for p in model.parameters if p.type == prototype.TYPE]
    assert len(parameters) == 4
    decoded = {p.parameter_id: prototype.decode(p.value) for p in parameters}
    assert {(p.owner, p.ordinal) for p in decoded.values()} == {(bank.table, ordinal) for bank in proof.banks for ordinal in (2, 3)}
    assert all(p.parameter_id in next(bank.resources for bank in proof.banks if bank.table == decoded[p.parameter_id].owner)
               for p in parameters)
    raw = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(raw, allow_dev=True)) == raw
    delivery.check_raster_program(source, film, model, lowered)
    check_publisher_geometry(model)
    # A canonical UV packet from the sibling remains valid after explicit
    # relocation; source comparison, rather than header shape, rejects it.
    target = next(p for p in parameters if decoded[p.parameter_id].owner == first.table and decoded[p.parameter_id].ordinal == 3)
    donor = next(p for p in parameters if decoded[p.parameter_id].owner == sibling.table and decoded[p.parameter_id].ordinal == 3)
    data = bytearray(donor.value)
    struct.pack_into("<I", data, 8, first.table)
    changed = change_parameter(model, target, bytes(data))
    assert len(target.value) == len(data) and target.value != bytes(data)
    wire.encode_package(changed)
    with pytest.raises(ValueError, match="disagrees with source"):
        delivery.check_raster_program(source, film, changed, lowered)
    start, stop = proof.body_spans[-1]
    frame = list(model.frame)
    index = next(i for i in range(start, stop) if frame[i].opcode == "frame.execute_indirect")
    frame[index] = op("frame.execute_indirect", ("resource_ref", first.rows[-1].arguments), ("u32", 1))
    malformed = replace(model, frame=frame)
    with pytest.raises(ValueError, match="re-entry"):
        nwp_retained.parse_ownership(malformed)
    valid, diagnostics = wire.validate_package_bytes(encode_invalid(malformed, monkeypatch))
    assert not valid and diagnostics


def check_publisher_geometry(model):
    from nw06_retained_geometry_recipe import fingerprint_entries
    from nw06_retained_surface_program import fingerprint_entries as prototype_fingerprint
    from production_distribution import _verified_retained_fingerprints

    params, init, roots = model.parameters, model.initialization, model.root_signatures
    ordinary = _verified_retained_fingerprints(params, init, roots)
    assert ordinary == (fingerprint_entries(params, roots, init), prototype_fingerprint(params, roots, init))
    assert all(len(entries) == 4 for entries in ordinary)

    # The publisher runs after public packet admission. Directly challenge its
    # independent reconstruction with same-shape mutations of the transcript.
    for entries in ordinary:
        entry = entries[0]
        parameter = next(p for p in params if p.parameter_id == entry["resource_id"])
        dispatch = next(i for i, inst in enumerate(init)
                        if inst.opcode == "init.dispatch" and inst.operands[-1].value == entry["shader_id"])
        with pytest.raises(ValueError, match="inventory"):
            _verified_retained_fingerprints([p for p in params if p != parameter], init, roots)
        with pytest.raises(ValueError, match="duplicate retained geometry parameter"):
            _verified_retained_fingerprints([*params, parameter], init, roots)
        with pytest.raises(ValueError, match="more than one dispatch"):
            _verified_retained_fingerprints(params, [*init[:dispatch], init[dispatch], *init[dispatch:]], roots)
        owner = 8 if "role" not in entry else 16
        changed = bytearray(parameter.value)
        struct.pack_into("<I", changed, owner, 0xFFFF)
        with pytest.raises(ValueError, match="owner"):
            _verified_retained_fingerprints(
                [replace(p, value=bytes(changed)) if p == parameter else p for p in params], init, roots)
        changed = bytearray(parameter.value)
        struct.pack_into("<I", changed, 12, 0xFFFF)
        with pytest.raises(ValueError, match="ordinal|geometry recipe"):
            _verified_retained_fingerprints(
                [replace(p, value=bytes(changed)) if p == parameter else p for p in params], init, roots)
        invalid_pipeline = [
            replace(inst, operands=(inst.operands[0], replace(inst.operands[1], value=0xFFFF)))
            if inst.opcode == "init.create_pipeline" and inst.operands[0].value == entry["shader_id"] else inst
            for inst in init
        ]
        with pytest.raises(ValueError, match="range, root or pipeline differs"):
            _verified_retained_fingerprints(params, invalid_pipeline, roots)
        bad_range = list(init)
        args = list(bad_range[dispatch].operands)
        args[0] = replace(args[0], value=args[0].value+1)
        bad_range[dispatch] = replace(bad_range[dispatch], operands=tuple(args))
        with pytest.raises(ValueError, match="range, root or pipeline differs"):
            _verified_retained_fingerprints(params, bad_range, roots)
        bad_binding = list(init)
        args = list(bad_binding[dispatch-2].operands)
        args[-1] = replace(args[-1], value=0xFFFF)
        bad_binding[dispatch-2] = replace(bad_binding[dispatch-2], operands=tuple(args))
        with pytest.raises(ValueError, match="range, root or pipeline differs"):
            _verified_retained_fingerprints(params, bad_binding, roots)

    for opcode in ("init.create_root_signature", "init.create_pipeline"):
        duplicate = next(inst for inst in init if inst.opcode == opcode)
        with pytest.raises(ValueError, match="duplicate retained root or pipeline identity"):
            _verified_retained_fingerprints(params, [duplicate, *init], roots)
    with pytest.raises(ValueError, match="duplicate retained root or pipeline identity"):
        _verified_retained_fingerprints(params, init, [*roots, roots[0]])


def test_public_cpp_reader_binds_relocated_prototypes_and_reentry(linked, retained_public_reader, tmp_path, monkeypatch):
    model = linked[-1]
    assert_public_roundtrip(retained_public_reader, tmp_path / "input.nwp", tmp_path / "output.nwp", "linked A/B/A", wire.encode_package(model))
    proof = nwp_retained.parse_ownership(model)
    start, stop = proof.body_spans[-1]
    frame = list(model.frame)
    index = next(i for i in range(start, stop) if frame[i].opcode == "frame.execute_indirect")
    frame[index] = op("frame.execute_indirect", ("resource_ref", proof.banks[0].rows[-1].arguments), ("u32", 1))
    source = tmp_path / "changed-body.nwp"
    source.write_bytes(encode_invalid(replace(model, frame=frame), monkeypatch))
    run = subprocess.run([str(retained_public_reader), str(source), str(tmp_path / "bad.nwp"), "roundtrip"],
                         capture_output=True, text=True, timeout=20)
    assert run.returncode == 3, run.stderr
