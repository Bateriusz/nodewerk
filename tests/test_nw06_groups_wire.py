"""Neutral source7 closure, independent RDL6 reader round trips and relocation."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import nw03_compiler as compiler
import nw05_schedule as schedule
import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_geometry_recipe as recipe
import nw08_editor as editor
import nwp_package as wire
import nwp_retained
import raster_shader_verify as replay
import production_distribution as distribution
import release_sample_delivery as delivery
from test_nw06_raster_package import encode_invalid
from test_nw06_retained_film import structural_program
from test_nw06_retained_two_light_source_native import native_helper, native, save_source
from test_nw06_retained_two_light_wire import roundtrip
from test_nw06_retained_wire import standalone, retained_public_reader

GRAPHS = ROOT / "fixtures/graphs/channels15"


@pytest.fixture(autouse=True)
def require_canonical_identity(monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)


def document(mask=None, name="neutral-two-group"):
    doc = compiler.load_graph(GRAPHS / (name + ".nwgraph"))
    if mask is not None:
        params = doc.nodes["render"].params
        data = json.loads(params["receiver_materials"][0])
        for i, row in enumerate(data["rows"]):
            row["casts_shadow"] = bool(mask & (1 << i))
        params["receiver_materials"] = [json.dumps(data)]
    return doc


def test_source7_studio_reopens_auxiliary_edit_and_rejects_legacy_edges(native_helper, tmp_path, monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    initial = GRAPHS / "neutral-two-group.nwgraph"
    expected = GRAPHS / "neutral-two-group-edited.nwgraph"
    session = editor.GraphEditorSession.open(initial)
    digest = native(native_helper, "digest", expected)
    assert session.semantic_digest_canonical and digest.returncode == 0
    assert session.semantic_digest != digest.stdout.strip()
    edit = document(name=expected.stem)
    changed, = [name for name, node in document().nodes.items() if node.params != edit.nodes[name].params]
    assert session.set_parameter(changed, "recipe", edit.nodes[changed].params["recipe"]).valid
    saved = session.save(tmp_path / "edit.nwgraph")
    assert editor.GraphEditorSession.open(saved).semantic_digest == digest.stdout.strip()
    for port in ("mesh", "mesh_aux", "texture", "texture_aux", "model_transform", "model_transform_aux"):
        doc = document()
        target, _ = doc.nodes["render"].inputs[port]
        doc.nodes[target].version = "2.0.0" if port.startswith("mesh") else "1.0.0"
        assert compiler.validate_graph_document(doc)
        assert native(native_helper, "validate", save_source(tmp_path, doc)).returncode == 1
        doc = document()
        del doc.nodes["render"].inputs[port], doc.nodes[target]
        assert compiler.validate_graph_document(doc)
        assert native(native_helper, "validate", save_source(tmp_path, doc)).returncode == 1
    for port in ("mesh", "texture", "model_transform"):
        doc = document()
        edges = doc.nodes["render"].inputs
        del doc.nodes[edges[port+"_aux"][0]]
        edges[port+"_aux"] = edges[port]
        assert compiler.validate_graph_document(doc)
        assert native(native_helper, "validate", save_source(tmp_path, doc)).returncode == 1
    doc = document()
    del doc.nodes["render"].inputs["scene_translation"], doc.nodes["common"]
    assert not compiler.validate_graph_document(doc)
    assert native(native_helper, "validate", save_source(tmp_path, doc)).returncode == 0


def test_source7_closed_material_clock_and_raw_spelling(native_helper, tmp_path):
    for key, value in (("id", 1), ("id", True), ("casts_shadow", 1), ("model_input", "model_transform_aux"),
                       ("mesh_input", "mesh_aux"), ("texture_input", None), ("ambient", [1, 0, 1.1]), ("extra", 1)):
        doc = document()
        params = doc.nodes["render"].params
        rows = json.loads(params["receiver_materials"][0])
        rows["rows"][0][key] = value
        params["receiver_materials"] = [json.dumps(rows)]
        with pytest.raises(ValueError):
            retained.read(doc)
    doc = document()
    packed = doc.nodes["motion_aux"].params["transforms"]
    track = json.loads(packed[0])
    track["clock"]["remainder"] += 1
    packed[0] = json.dumps(track)
    with pytest.raises(ValueError, match="clocks differ"):
        retained.read(doc)
    original = (GRAPHS / "neutral-two-group.nwgraph").read_text()
    for raw, valid in (("0x1p0 1", True), ("1,1", True), ('"1 1"', False), ("1\u00a01", False),
                       ('1 1"bad"', False), ("1 1 1", False)):
        target = tmp_path / "spell.nwgraph"
        target.write_text(original.replace("content_aspect 1 1", "content_aspect " + raw), encoding="utf-8")
        assert (native(native_helper, "validate", target).returncode == 0) == valid, raw
        try:
            ok = not compiler.validate_graph_document(compiler.load_graph(target))
        except (ValueError, compiler.CompilerError):
            ok = False
        assert ok == valid, raw


@pytest.mark.parametrize("mask", range(4))
def test_dense_paired_schedule_and_private_resources(mask):
    source = document(mask)
    model = standalone(document=source)
    bank, = nwp_retained.parse_ownership(model).banks
    draws = 8+12*mask.bit_count()
    assert bank.version == 6 and len(bank.rows) == draws
    assert len(bank.resources) == 27+draws and len(bank.roots) == (12 if mask else 11)
    assert [(r.first_index, r.index_count, r.vertex_count) for r in bank.rows[-8:-6]] == [(0,384,456), (384,72,456)]
    assert [r.role for r in bank.rows] == [1]*(draws-8)+[2]*2+[3]*4+[4]*2
    assert [r.reserved[0] for r in bank.rows[:-8]] == [i for i in range(2) if mask & 1 << i]*12
    assert len({r.retained for r in bank.rows[-2:]}) == 2
    assert sum(op.opcode == "frame.set_render_targets" for op in model.frame) == 13
    assert sum(op.opcode == "init.dispatch" for op in model.initialization) == draws+17
    entries = recipe.fingerprint_entries(model.parameters, model.root_signatures, model.initialization)
    assert entries == distribution._verified_retained_fingerprint(model.parameters, model.initialization, model.root_signatures)
    assert [(e["role"], e["ordinal"], e["resource_id"], e["shader_id"]) for e in entries] == [
        (3, 0, 150, 601), (3, 1, 151, 604)]
    assert [len(p.value) for p in model.parameters if p.type == recipe.TYPE] == [10520,1984]
    plan = schedule.build_logical_schedule(model, frames_in_flight=2)
    assert all(not any(a.phase == "frame" for a in r.access) for r in plan.resources
               if r.name.startswith("image_work_") or r.name == "geometry_recipe")
    raw = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(raw, allow_dev=True)) == raw
    for shader in model.shaders:
        group = (shader.thread_group_x, shader.thread_group_y, shader.thread_group_z)
        replay.role_contract(shader.entry_point, shader.target, group, shader.family)
    for entry, family in (("RetainedStaticGroupCS", abi.V5_INIT), ("RetainedStaticCS", abi.V6_INIT)):
        with pytest.raises(ValueError):
            replay.role_contract(entry, "cs_6_0", (64,1,1), family)


def mutate(model):
    table = next(p for p in model.parameters if p.type == abi.V6_TABLE_TYPE)
    first, second = [p for p in model.parameters if p.type == recipe.TYPE][:2]
    bank = nwp_retained.parse_ownership(model).banks[0]
    count = len(bank.rows)

    def word(parameter, offset, value):
        raw = bytearray(parameter.value)
        struct.pack_into("<I", raw, 4*offset, value)
        return replace(model, parameters=[replace(p, value=bytes(raw)) if p == parameter else p for p in model.parameters])

    for field in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 15):
        yield "header " + str(field), word(table, field, 0xffffffff)
    for field, value in ((abi.ROLE, 3), (abi.ORDER, 0xffff), (abi.GROUP, 1), (abi.SOURCE_PASS, 65536),
                         (abi.FACE, 1), (abi.FIRST_INDEX, 3), (abi.INDEX_COUNT, 0),
                         (abi.VERTEX_COUNT, 384), (abi.MATERIAL, 65536), (31, 1)):
        yield "range " + str(field), word(table, 16+32*(count-8)+field, value)
    for field, value in ((abi.IMAGE, bank.rows[-2].retained), (abi.ROOT, bank.rows[-2].root),
                         (abi.ARGUMENT, bank.rows[-2].arguments), (abi.IMAGE_INDEX, 0)):
        yield "post " + str(field), word(table, 16+32*(count-1)+field, value)
    # RGR1 directory offsets are byte addresses. Keep lengths, counts, owners
    # and the entire schedule intact while replacing only one generated basis.
    for parameter, section, skip in ((first, 12, 12), (second, 1, 0)):
        base, = struct.unpack_from("<I", parameter.value, 32 + 8*section)
        for label, matrix in (
            ("zero", (0.,)*9),
            ("repeated unit row", (1.,0.,0., 1.,0.,0., 0.,0.,1.)),
            ("reflection", (1.,0.,0., 0.,1.,0., 0.,0.,-1.)),
            ("scaled", (1.,0.,0., 0.,1.,0., 0.,0.,.5)),
            ("negative zero", (1.,-0.,0., 0.,1.,0., 0.,0.,1.)),
            ("nonfinite", (1.,0.,0., 0.,1.,0., 0.,0.,float("inf"))),
        ):
            body = bytearray(parameter.value)
            struct.pack_into("<9f", body, base + skip, *matrix)
            changed = replace(parameter, value=bytes(body))
            yield f"rotation {section} {label}", replace(
                model, parameters=[changed if row is parameter else row for row in model.parameters])
    assembly, = struct.unpack_from("<I", first.value, 32 + 8*12)
    tiny = bytearray(first.value)
    struct.pack_into("<3f", tiny, assembly, *([2**-16]*3))
    yield "collapsed cap", replace(model, parameters=[
        replace(row, value=bytes(tiny)) if row is first else row for row in model.parameters])
    yield "position out of bounds", word(first, assembly//4 + 12, 0x43800000)  # +256
    translation, = struct.unpack_from("<I", first.value, 32 + 8*2)
    yield "projected UV out of bounds", word(first, translation//4 + 3, 0x45800000)  # +4096 plus x
    yield "role", word(first, 2, 1)
    yield "ordinal", word(second, 3, 0)
    yield "owner", word(first, 4, 1)
    yield "missing raw", replace(model, parameters=[p for p in model.parameters if p != first])
    init = list(model.initialization)
    upload = next(op for op in init if op.opcode == "init.upload_resource" and op.operands[0].value == second.parameter_id)
    yield "late upload", replace(model, initialization=[op for op in init if op != upload]+[upload])
    yield "duplicate upload", replace(model, initialization=init+[upload])
    yield "missing upload", replace(model, initialization=[op for op in init if op != upload])
    i, j = [i for i, op in enumerate(init) if op.opcode == "init.set_descriptor_table" and
            op.operands[2].value in (first.parameter_id, second.parameter_id)]
    yield "absent geometry", replace(model, initialization=init[:i-4]+init[i+2:])
    yield "duplicate geometry", replace(model, initialization=init[:j+2]+init[j-4:])
    init[i], init[j] = init[j], init[i]
    yield "swapped ordinals", replace(model, initialization=init)
    frame = list(model.frame)
    first_target = next(i for i, op in enumerate(frame) if op.opcode == "frame.set_render_targets")
    yield "missing shadow clear", replace(model, frame=frame[:first_target]+frame[first_target+3:])
    frame[first_target] = next(op for op in frame[first_target+1:] if op.opcode == "frame.set_render_targets")
    yield "duplicate shadow clear", replace(model, frame=frame)


def test_same_resealed_bytes_through_both_readers(retained_public_reader, tmp_path, monkeypatch):
    def reject(label, bad):
        raw = encode_invalid(bad, monkeypatch)
        ok, diagnostics = wire.validate_package_bytes(raw)
        assert not ok and diagnostics, label
        source = tmp_path / "invalid.nwp"
        source.write_bytes(raw)
        check = subprocess.run([str(retained_public_reader), str(source), str(tmp_path / "unexpected.nwp"), "roundtrip"],
                               capture_output=True, timeout=20)
        assert check.returncode == 3, (label, check.stderr)

    for mask in range(4):
        model = standalone(document=document(mask))
        roundtrip(retained_public_reader, model, tmp_path)
        for label, bad in mutate(model):
            reject((mask, label), bad)

    # Keep a legal zero/negative UV mapping and a final projection. Changing
    # one scale to +4096 overflows the intermediate before projection resets
    # the UV. A check of final values alone cannot detect this mutation.
    doc = document()
    assembly = json.loads(doc.nodes["mesh"].params["recipe"][0])
    steps = assembly["placements"][0]["steps"]
    uv = {"op": "uv_srt", "mask": 0, "srt": [-1., 0., 1., 0., 0., 0., 0., 0., 0.]}
    steps[:0] = [uv]*12
    doc.nodes["mesh"].params["recipe"] = [json.dumps(assembly)]
    model = standalone(document=doc)
    roundtrip(retained_public_reader, model, tmp_path)
    first = next(p for p in model.parameters if p.type == recipe.TYPE)
    body = bytearray(first.value)
    steps_offset, = struct.unpack_from("<I", body, 32 + 8*8)
    scale_offset, = struct.unpack_from("<I", body, 32)
    reference, = struct.unpack_from("<I", body, steps_offset + 8)
    struct.pack_into("<f", body, scale_offset + 12*reference, 4096.)
    reject("overflow before projection", replace(model, parameters=[
        replace(row, value=bytes(body)) if row is first else row for row in model.parameters]))


def test_group_fingerprint_binds_raw_owner_even_when_kernel_is_shared():
    source = document()
    before = retained.lower_program(source)
    raw = json.loads(source.nodes["mesh"].params["recipe"][0])
    raw["transform"][-1] += .125
    source.nodes["mesh"].params["recipe"] = [json.dumps(raw)]
    after = retained.lower_program(source)
    assert [r.generated.hlsl for r in before.shaders] == [r.generated.hlsl for r in after.shaders]
    def identities(leaf):
        return distribution._verified_retained_fingerprint(leaf.parameters, leaf.initialization, leaf.roots)
    original, edited = identities(before), identities(after)
    assert original[0]["recipe_sha256"] != edited[0]["recipe_sha256"] and original[1] == edited[1]
    model = standalone(document=source)
    for label, bad in mutate(model):
        if label in ("owner", "role", "ordinal", "swapped ordinals", "missing raw", "absent geometry"):
            with pytest.raises(ValueError):
                distribution._verified_retained_fingerprint(bad.parameters, bad.initialization, bad.root_signatures)


def linked(tmp_path, middle, extent, *, first=None, edited=None):
    folder = ROOT / "fixtures/whole_film/projection-translation"
    master = compiler.load_graph(folder / "neutral-film.nwgraph")
    shutil.copyfile(folder / "neutral-clock.song.json", tmp_path / "neutral-clock.song.json")
    template = master.nodes.pop("plate")
    previous = "clips"
    first = document() if first is None else first
    edited = document(name="neutral-two-group-edited") if edited is None else edited
    for name, child, tick, duration, path in (("first", first, 6000, 1000, "a"),
                                             ("second", middle, 0, 1000, "b"),
                                             ("edit", edited, 0, 37000, "c"),
                                             ("again", None, 21000, 1000, "a")):
        filename = path + ".nwgraph"
        if child is not None:
            child.settings.update(nw06_output_width="1920", nw06_output_height="1080")
            save_source(tmp_path, child, path)
        clip = deepcopy(template)
        clip.node_id = name
        clip.params = dict(production=[filename], duration=[str(duration)], local_start=[str(tick)], label=[name])
        clip.inputs = {"previous": (previous, "out")}
        master.nodes[name] = clip
        previous = name
    master.nodes["sequence"].inputs["clips"] = (previous, "out")
    return structural_program(compiler.load_graph(save_source(tmp_path, master, "master")), extent)


@pytest.mark.parametrize("extent", [(1920,1080), (2560,1440), (3840,2160)])
def test_linker_keeps_private_group_owners_and_reuses_return_body(tmp_path, extent):
    source, film, lowered, model = linked(tmp_path, document(name="neutral-two-point"), extent)
    proof = nwp_retained.parse_ownership(model)
    assert [b.version for b in proof.banks] == [6, 5, 6]
    first, _, edited, again = [model.frame[a:b] for a,b in proof.body_spans]
    assert first == again and first != edited
    before = [p.value for p in retained.lower_program(document()).parameters if p.type == recipe.TYPE]
    after = [p.value for p in model.parameters if p.type == recipe.TYPE]
    assert len(after) == 4
    for i, raw in enumerate(after):
        target = proof.banks[2*(i//2)].table
        assert target != 10 and raw == before[i%2][:16]+struct.pack("<I",target)+before[i%2][20:]
    delivery.check_raster_program(source, film, model, lowered)
    encoded = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(encoded, allow_dev=True)) == encoded

def test_group_and_source8_banks_relocate_in_distinct_contexts(retained_public_reader, tmp_path):
    middle = compiler.load_graph(ROOT / "fixtures/nw06/retained-clothing/dual-receiver-fhd.nwgraph")
    middle.nodes["render"].version = "8.0.0"
    source, film, lowered, model = linked(tmp_path, middle, (1920,1080))
    proof = nwp_retained.parse_ownership(model)
    assert [b.version for b in proof.banks] == [6, 2, 6]
    entries = distribution._verified_retained_fingerprint(model.parameters, model.initialization, model.root_signatures)
    assert sorted(e["role"] for e in entries) == [1,1,2,3,3,3,3]
    assert entries == recipe.fingerprint_entries(model.parameters, model.root_signatures, model.initialization)
    delivery.check_raster_program(source, film, model, lowered)
    roundtrip(retained_public_reader, model, tmp_path)


def test_group_and_sampled_recipe_owners_cannot_cross_banks(retained_public_reader, tmp_path, monkeypatch):
    middle = compiler.load_graph(ROOT / "fixtures/nw06/retained-sampled-recipe/neutral-raw.nwgraph")
    source, film, lowered, model = linked(tmp_path, middle, (1920, 1080))
    proof = nwp_retained.parse_ownership(model)
    assert [b.version for b in proof.banks] == [6, 4, 6]
    groups, sampled, edited = proof.banks
    assert groups.resources.isdisjoint(sampled.resources) and sampled.resources.isdisjoint(edited.resources)
    entries = distribution._verified_retained_fingerprint(model.parameters, model.initialization, model.root_signatures)
    assert sorted(e["role"] for e in entries) == [1, 1, 2, 3, 3, 3, 3]
    assert entries == recipe.fingerprint_entries(model.parameters, model.root_signatures, model.initialization)
    delivery.check_raster_program(source, film, model, lowered)
    roundtrip(retained_public_reader, model, tmp_path)

    for original, foreign in ((groups, sampled), (sampled, groups)):
        param = next(p for p in model.parameters if p.type == recipe.TYPE and p.parameter_id in original.resources)
        value = bytearray(param.value)
        struct.pack_into("<I", value, 16, foreign.table)
        bad = replace(model, parameters=[replace(p, value=bytes(value)) if p is param else p for p in model.parameters])
        raw = encode_invalid(bad, monkeypatch)
        assert not wire.validate_package_bytes(raw)[0]
        path = tmp_path / "foreign.nwp"
        path.write_bytes(raw)
        result = subprocess.run([str(retained_public_reader), str(path), str(tmp_path / "unexpected.nwp"),
                                 "roundtrip"], capture_output=True, timeout=20)
        assert result.returncode == 3 and b"checksum" not in result.stderr.lower()


@pytest.fixture(scope="module")
def deformed_linked(tmp_path_factory):
    first = document(name="neutral-group-deformation")
    first.nodes["render"].params["duration_ticks"] = ["40000"]
    edited = deepcopy(first)
    value = json.loads(edited.nodes["mesh"].params["recipe"][0])
    value["placements"][0]["steps"][0]["srt"][0] = 9 / 8
    edited.nodes["mesh"].params["recipe"] = [json.dumps(value)]
    return linked(tmp_path_factory.mktemp("deformed-linked"), document(), (1920, 1080),
                  first=first, edited=edited)


def test_production_reconstructs_deformed_fingerprints_across_ordinary_linked_banks(deformed_linked):
    import nw06_retained_geometry_wire as geometry

    source, film, lowered, model = deformed_linked
    proof = nwp_retained.parse_ownership(model)
    assert [bank.version for bank in proof.banks] == [6, 6, 6]
    parameters = [p for p in model.parameters if p.type in geometry.TYPES]
    assert [p.type for p in parameters] == [geometry.DEFORMED_TYPE] * 2 + [geometry.TYPE] * 2 + [geometry.DEFORMED_TYPE] * 2
    groups, prototypes = distribution._verified_retained_fingerprints(
        model.parameters, model.initialization, model.root_signatures)
    assert not prototypes and len(groups) == 6
    assert groups == recipe.fingerprint_entries(model.parameters, model.root_signatures, model.initialization)
    # RGR2 retains the established fingerprint serialization. The recipe hash
    # binds its magic/version; the separate shader descriptor binds its entry.
    assert recipe.FINGERPRINT_KEY == "retained_geometry_recipes_v1"
    shaders = {s.shader_id: s for s in model.shaders}
    for entry, parameter in zip(groups, parameters, strict=True):
        role, ordinal, owner = struct.unpack_from("<3I", parameter.value, 8)
        assert (entry["role"], entry["ordinal"], entry["owner_table_id"], entry["resource_id"]) == (
            role, ordinal, owner, parameter.parameter_id)
        assert role == 3 and owner != abi.TABLE
        shader = shaders[entry["shader_id"]]
        assert (shader.entry_point, shader.family, shader.root_signature_id) == (
            geometry.DEFORMED_ENTRY if parameter.type == geometry.DEFORMED_TYPE else "RetainedStaticGroupCS",
            abi.V6_INIT, entry["root_id"])
        assert set(entry) == {"owner_table_id", "role", "ordinal", "resource_id", "recipe_sha256", "shader_id",
                              "root_id", "root_sha256", "root_bindings"}
    first, _, changed, again = [model.frame[a:b] for a, b in proof.body_spans]
    assert first == again and first != changed
    delivery.check_raster_program(source, film, model, lowered)
    raw = wire.encode_package(model)
    assert wire.encode_package(wire.decode_package(raw, allow_dev=True)) == raw


@pytest.mark.parametrize("case", [
    "foreign-type", "v2-as-v1", "v1-header-as-v2", "producer-role", "foreign-ordinal", "foreign-owner",
    "short-header", "missing", "mixed-bank", "duplicate-dispatch", "root-family", "pipeline", "draw-binding", "dispatch",
])
def test_production_rejects_deformed_type_owner_and_init_confusion(deformed_linked, case):
    import nw06_retained_geometry_wire as geometry

    model = deformed_linked[-1]
    parameters, init, roots = list(model.parameters), list(model.initialization), list(model.root_signatures)
    p = next(p for p in parameters if p.type == geometry.DEFORMED_TYPE)
    entries = recipe.fingerprint_entries(parameters, roots, init)
    entry = next(e for e in entries if e["resource_id"] == p.parameter_id)
    dispatch = next(i for i, op in enumerate(init)
                    if op.opcode == "init.dispatch" and op.operands[-1].value == entry["shader_id"])
    changed = p
    message = "range, root or pipeline differs"
    if case == "foreign-type":
        changed, message = replace(p, type="uint"), "inventory"
    elif case == "v2-as-v1":
        changed, message = replace(p, type=geometry.TYPE), "geometry recipe header"
    elif case in ("v1-header-as-v2", "producer-role", "foreign-ordinal", "foreign-owner"):
        data = bytearray(p.value)
        if case == "v1-header-as-v2":
            struct.pack_into("<2I", data, 0, geometry.MAGIC, geometry.VERSION)
        else:
            offset, value = {"producer-role": (8, 1), "foreign-ordinal": (12, 2), "foreign-owner": (16, 0xFFFF)}[case]
            struct.pack_into("<I", data, offset, value)
        changed = replace(p, value=bytes(data))
        message = r"\Adeformed geometry requires an RDL6, RDL8, RDL9 or RDL10 owner\Z" if case == "foreign-owner" else "geometry recipe header"
    elif case == "short-header":
        changed, message = replace(p, value=p.value[:16], component_count=4), "truncated geometry recipe header"
    elif case == "missing":
        parameters.remove(p)
        message = "inventory"
    elif case == "mixed-bank":
        # The donor is individually valid RGR1. A distinct legacy owner is
        # allowed, while one RDL6 owner's two ordinals must share a version.
        p = next(p for p in parameters if p.type == geometry.DEFORMED_TYPE and struct.unpack_from("<I", p.value, 12)[0] == 1)
        donor = next(p for p in parameters if p.type == geometry.TYPE and struct.unpack_from("<I", p.value, 12)[0] == 1)
        data = recipe.relocate(donor.value, {struct.unpack_from("<I", donor.value, 16)[0]: struct.unpack_from("<I", p.value, 16)[0]})
        changed, message = replace(p, type=geometry.TYPE, value=data, component_count=len(data) // 4), "mixed static recipe versions"
    elif case == "duplicate-dispatch":
        init.insert(dispatch, init[dispatch])
        message = "more than one dispatch"
    elif case == "root-family":
        roots = [replace(root, family=abi.V7_INIT) if root.root_signature_id == entry["root_id"] else root for root in roots]
    elif case == "pipeline":
        init = [replace(op, operands=(op.operands[0], replace(op.operands[1], value=0xFFFF)))
                if op.opcode == "init.create_pipeline" and op.operands[0].value == entry["shader_id"] else op for op in init]
    else:
        index = dispatch - 2 if case == "draw-binding" else dispatch
        args = list(init[index].operands)
        position = -1 if case == "draw-binding" else 0
        args[position] = replace(args[position], value=args[position].value + 1)
        init[index] = replace(init[index], operands=tuple(args))
    parameters = [changed if row == p else row for row in parameters]
    with pytest.raises(ValueError, match=message):
        distribution._verified_retained_fingerprints(parameters, init, roots)


@pytest.mark.parametrize("mislabeled", [False, True])
def test_production_rejects_deformed_payload_for_rdl7_owner(deformed_linked, mislabeled):
    import nw06_retained_geometry_wire as geometry

    model = standalone(document=document(name="neutral-ordered-surfaces"))
    original = next(p for p in model.parameters if p.type == geometry.TYPE)
    donor = next(p for p in deformed_linked[-1].parameters if p.type == geometry.DEFORMED_TYPE)
    raw = recipe.relocate(donor.value, {struct.unpack_from("<I", donor.value, 16)[0]: abi.TABLE})
    changed = replace(original, type=geometry.DEFORMED_TYPE, value=raw, component_count=len(raw) // 4)
    parameters = [changed if p == original else p for p in model.parameters]
    if mislabeled:
        parameters = [replace(p, type=abi.V6_TABLE_TYPE) if p.type == abi.V7_TABLE_TYPE else p for p in parameters]
    with pytest.raises(ValueError, match="grouped draw type/version differs" if mislabeled else r"\Adeformed geometry requires an RDL6, RDL8, RDL9 or RDL10 owner\Z"):
        distribution._verified_retained_fingerprints(parameters, model.initialization, model.root_signatures)


def test_deformed_init_entry_is_bound_by_public_reader(deformed_linked):
    import nw06_retained_geometry_wire as geometry

    model = deformed_linked[-1]
    shader = next(s for s in model.shaders if s.entry_point == geometry.DEFORMED_ENTRY)
    changed = replace(model, shaders=[replace(s, entry_point="RetainedStaticGroupCS") if s == shader else s for s in model.shaders])
    with pytest.raises(ValueError, match="shader|entry"):
        nwp_retained.parse_ownership(changed)
