"""Generated prototype ownership, source typing and independent group motion."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_raster as raster
import nw08_editor as editor
import nwp_package as nwp
import nwp_raster as ownership
import nwp_raster_grouped as wire
import nwp_raster_mesh_topology as topology
from test_nw03_package_contract import make_dxil_container
from test_nw06_raster_spatial_package import STAGES, native_reader, op, reject, roundtrip, with_capability

SOURCE = ROOT / "fixtures/nw06/raster-generated/repeated-box.nwgraph"


def recipe(document, node, key):
    return json.loads(document.nodes[node].params[key][0])


def edit_recipe(document, node, key, value):
    document.nodes[node].params[key] = [json.dumps(value, separators=(",", ":"))]


def structural_model(document):
    leaf = raster.lower_program(document, (96, 96))
    shaders = [nwp.ShaderRecord(row.shader_id, row.generated.entry_point, row.generated.target,
        make_dxil_container(shader_type=STAGES[row.generated.target]), row.root_signature_id,
        row.generated.family, *row.generated.thread_group) for row in leaf.shaders]
    return with_capability(nwp.NwpPackage(
        capability=nwp.CapabilityRecord(compiler_fingerprint="sha256:v1:" + sha256(b"RPT5 fixture").hexdigest()),
        resources=list(leaf.resources), parameters=list(leaf.parameters), root_signatures=list(leaf.roots),
        initialization=list(leaf.initialization), frame=[*leaf.frame_body, op("frame.present", ("resource_ref", 2))],
        shaders=shaders))


def draw_table(model):
    return next(row for row in model.parameters if row.type == wire.GENERATED_TYPE)


def test_generated_shared_prototypes_and_independent_draw_owners(native_reader, tmp_path):
    document = compiler.load_graph(SOURCE)
    scene = raster.read(document)
    first, second, room = scene.generated_groups
    assert first.box is second.box and first.bank is second.bank
    assert first.box.normals == "zero" and room.box.normals == "smooth_sine"
    assert first.bank.count == 6 and room.bank.count == 1
    assert len(set(first.bank.matrices())) == 6
    assert [len(row.faces) for row in room.box.levels] == [16, 64, 256, 1024]
    assert [len(row.positions) for row in room.box.levels] == [18, 66, 258, 1026]
    assert len(room.box.vertices) == 1184 and len(room.box.indices) == 6144
    assert tuple(kind for kind, _ in scene.ordered_lights) == ("directional", "point", "point")
    assert scene.viewport == (0, 12, 96, 72)

    model = structural_model(document)
    placements = roundtrip(native_reader, tmp_path, model)
    stencil, = (p for p in model.parameters if p.type == wire.STENCIL_TYPE)
    assert stencil.parameter_id == 116 and len(stencil.value) == 96300
    assert sha256(stencil.value[:-16]).hexdigest() == "ac3dd542de7a7cc3152da7e93f55f95af40db0627110157ff3c88d17d107393a"
    assert wire.STENCIL_OWNER.unpack(stencil.value[-16:]) == (wire.STENCIL_MAGIC, 116, 112, 113)
    stage, = (role for role in raster.lower_program(document, (96, 96)).shaders
              if role.generated.entry_point == wire.STENCIL_ENTRY)
    assert "ByteAddressBuffer Stencils : register(t0);" in stage.generated.hlsl
    assert "4108u+8u*q" in stage.generated.hlsl and "static const" not in stage.generated.hlsl
    assert placements[116][2] == 0  # INIT payload never aliases frame scratch.
    mesh, = (p for p in model.parameters if p.type == topology.TYPE)
    assert mesh.parameter_id == 117 and len(mesh.value) == 75660 + 24
    assert topology.owner(mesh.value) == (117, 113, 114, 115, 0)
    # Independent reference, traversing authored face order rather than the writer's
    # table generator or decoder. All table bytes, including UV words, must match.
    level = room.box.levels[-1]
    normal_rows = [[] for _ in level.positions]
    for face in level.faces:
        for i, position in enumerate(face):
            normal_rows[position].append((face[(i+1) % 4], face[(i+3) % 4]))
    offsets = [0]
    for neighbors in normal_rows:
        offsets.append(offsets[-1] + len(neighbors))
    source_bytes = (struct.pack("<1027I", *offsets) + struct.pack("<6144I", *room.box.indices)
                    + b"".join(struct.pack("<II", *pair) for row in normal_rows for pair in row)
                    + b"".join(struct.pack("<Iff", position, u, v) for position,u,v in room.box.vertices))
    assert mesh.value[:-24] == source_bytes
    assert placements[117][2] == 0
    shader, = (s.generated for s in raster.lower_program(document, (96, 96)).shaders if s.generated.entry_point == topology.ENTRY)
    assert "ByteAddressBuffer Topology : register(t0);" in shader.hlsl and "static const" not in shader.hlsl
    assert shader.hlsl.index("if(i<6144u)Indices") < shader.hlsl.index("if(i>=1184u)return")
    # Dispatch guard witnesses: 6144 is a unit negative, not run by the 96 shipping groups.
    assert [(i < 6144, i < 1184) for i in (1183, 1184, 6143, 6144)] == [
        (True, True), (True, False), (True, False), (False, False)]
    record, = topology.fingerprints(model.parameters, model.root_signatures, model.initialization)
    assert record["groups"] == 96
    assert not topology.uses_table(65536) and topology.uses_table(65537)
    table = draw_table(model)
    bank, = ownership.parse_ownership(model).banks
    _, rows = wire.decode(table.value, table.type)
    assert bank.parts == rows
    assert tuple(row.group for row in rows) == (0, 1, 2, 2)
    assert rows[0].instance == rows[1].instance != rows[2].instance
    assert rows[0].material == rows[1].material
    assert len({row.root for row in rows}) == 4
    assert len({row.arguments for row in rows}) == 3

    base = raster.lower_program(document, (96, 96))
    for node, draw in (("carrier_a_motion", rows[0]), ("carrier_b_motion", rows[1])):
        changed = deepcopy(document)
        transforms = recipe(changed, node, "transforms")
        transforms["translation_track"]["position"][1][1][0] += .125
        edit_recipe(changed, node, "transforms", transforms)
        edited = raster.lower_program(changed, (96, 96))
        assert edited.initialization == base.initialization and edited.frame_body == base.frame_body
        assert edited.resources == base.resources and edited.parameters == base.parameters
        assert [row.shader_id for new, row in zip(edited.shaders, base.shaders, strict=True)
                if new.generated.hlsl != row.generated.hlsl] == [draw.vs]


def test_generated_reader_rejects_foreign_roles_and_ranges(native_reader, tmp_path, monkeypatch):
    model = structural_model(compiler.load_graph(SOURCE))
    table = draw_table(model)
    _, rows = wire.decode(table.value, table.type)
    for case, row, field, value in (
        ("shared argument", 1, 1, rows[0].arguments),
        ("room prototype on carrier", 1, 2, rows[2].vertex),
        ("out-of-bank instance", 0, 10, 7),
        ("foreign root", 1, 13, rows[0].root),
        ("different immutable texture", 1, 14, rows[2].material),
        ("out-of-bank index count", 2, 5, rows[2].index_count + 6),
    ):
        blob = bytearray(table.value)
        struct.pack_into("<I", blob, wire.HEADER.size + row * wire.ROW.size + 4 * field, value)
        parameters = [replace(p, value=bytes(blob)) if p == table else p for p in model.parameters]
        reject(native_reader, tmp_path, replace(model, parameters=parameters), monkeypatch, case)

    stencil, = (p for p in model.parameters if p.type == wire.STENCIL_TYPE)
    shader, = (s for s in model.shaders if s.entry_point == wire.STENCIL_ENTRY)
    upload, = (i for i in model.initialization if i == op("init.upload_resource", ("resource_ref", stencil.parameter_id)))
    at = model.initialization.index(upload)
    for reason, offset, word in (
        ("wrong stencil owner", len(stencil.value) - 8, 113),
        ("nonzero first stencil offset", 0, 1),
        ("decreasing stencil offset", 4, 0),
        ("out-of-range stencil source index", 4108, 258),
        ("non-finite stencil weight", 4112, 0x7f800000),
    ):
        changed = bytearray(stencil.value)
        struct.pack_into("<I", changed, offset, word)
        changed_model = replace(model, parameters=[
            replace(p, value=bytes(changed)) if p == stencil else p for p in model.parameters])
        reject(native_reader, tmp_path, changed_model, monkeypatch, reason)
    reject(native_reader, tmp_path, replace(model, initialization=model.initialization[:at] + model.initialization[at+1:]),
           monkeypatch, "missing immutable stencil upload")
    reject(native_reader, tmp_path, replace(model, initialization=model.initialization[:at] + model.initialization[at+1:] + [upload]),
           monkeypatch, "late immutable stencil upload")
    reject(native_reader, tmp_path, replace(model, shaders=[
        replace(s, entry_point="RasterSubdivideCS") if s == shader else s for s in model.shaders]),
        monkeypatch, "legacy role cannot claim the new descriptor")

    root = next(r for r in model.root_signatures if r.root_signature_id == shader.root_signature_id)
    # A true v1.1 range has an extra flags word before OffsetInDescriptorsFromTableStart.
    # All flags zero fool a reader of only the first five words.
    params, data = [], bytearray()
    for i, (kind, slot) in enumerate(((1, 2), (1, 7), (0, 0))):
        offset = 24 + 3 * 12 + len(data)
        params.append(struct.pack("<III", 0, 0, offset))
        data += struct.pack("<II6I", 1, offset + 8, kind, 1, slot, 0, 0, int(i == 2))
    rts = struct.pack("<6I", 2, 3, 24, 0, 0, 0) + b"".join(params) + data
    blob = root.blob[:24] + struct.pack("<III", 44 + len(rts), 1, 36) + b"RTS0" + struct.pack("<I", len(rts)) + rts
    assert nwp._decode_root_signature_blob(blob, []) == nwp._decode_root_signature_blob(root.blob, [])
    reject(native_reader, tmp_path, replace(model, root_signatures=[
        replace(r, blob=blob) if r == root else r for r in model.root_signatures]),
        monkeypatch, "RS 1.1 flags cannot hide a nonzero stencil descriptor offset")

    two = compiler.load_graph(SOURCE)
    two.nodes["carrier_surface"].params["iterations"] = ["3"]
    two.nodes["carrier_box"].params["tessellation"] = ["1", "2", "2"]
    two_model = structural_model(two)
    both = [s for s in two_model.shaders if s.entry_point == wire.STENCIL_ENTRY]
    assert len(both) == 2 and both[0].root_signature_id != both[1].root_signature_id
    roundtrip(native_reader, tmp_path, two_model)
    root_a, root_b = (s.root_signature_id for s in both)
    assert next(r.blob for r in two_model.root_signatures if r.root_signature_id == root_a) == next(
        r.blob for r in two_model.root_signatures if r.root_signature_id == root_b)
    alias_init = [replace(opcode, operands=tuple(
        replace(arg, value=root_a) if arg.type == "root_signature_ref" and arg.value == root_b else arg
        for arg in opcode.operands))
        for opcode in two_model.initialization if opcode != op("init.create_root_signature", ("root_signature_ref", root_b))]
    alias = replace(two_model, initialization=alias_init,
                    root_signatures=[r for r in two_model.root_signatures if r.root_signature_id != root_b],
                    shaders=[replace(s, root_signature_id=root_a) if s == both[1] else s for s in two_model.shaders])
    reject(native_reader, tmp_path, alias, monkeypatch, "equal-layout L3 owners cannot share a root")

    mesh, = (p for p in model.parameters if p.type == topology.TYPE)
    mesh_shader, = (s for s in model.shaders if s.entry_point == topology.ENTRY)
    where = model.initialization.index(op("init.upload_resource", ("resource_ref", mesh.parameter_id)))
    for reason, offset, word in (
        ("wrong mesh topology owner", len(mesh.value) - 16, 110),
        ("invalid mesh topology mode", len(mesh.value) - 4, 2),
        ("invalid mesh topology first offset", 0, 1),
        ("out-of-range mesh topology fan element", 4108, 1184),
        ("out-of-range mesh topology pair source", 4108 + 24576, 1026),
        ("out-of-range mesh topology corner source", 4108 + 24576 + 32768, 1026),
        ("nonfinite mesh topology corner UV", 4108 + 24576 + 32768 + 4, 0x7f800000),
    ):
        changed = bytearray(mesh.value)
        struct.pack_into("<I", changed, offset, word)
        changed_model = replace(model, parameters=[
            replace(p, value=bytes(changed)) if p == mesh else p for p in model.parameters])
        reject(native_reader, tmp_path, changed_model, monkeypatch, reason)
    reject(native_reader, tmp_path, replace(model, initialization=model.initialization[:where] + model.initialization[where+1:]),
           monkeypatch, "missing immutable mesh topology upload")
    reject(native_reader, tmp_path, replace(model, initialization=model.initialization[:where] + model.initialization[where+1:] + [model.initialization[where]]),
           monkeypatch, "late immutable mesh topology upload")
    reject(native_reader, tmp_path, replace(model, shaders=[
        replace(s, entry_point="RasterMeshCS") if s == mesh_shader else s for s in model.shaders]),
        monkeypatch, "legacy final mesh cannot claim a raw topology descriptor")

    frame = list(model.frame)
    index = next(i for i, row in enumerate(frame) if row.opcode == "frame.set_indexed_mesh" and i > 3)
    frame[index] = frame[3]
    reject(native_reader, tmp_path, replace(model, frame=frame), monkeypatch, "wrong-owner indexed mesh switch")

    for tess, selected in ((("11","12","14"), False), (("11","13","13"), True)):
        boundary = compiler.load_graph(SOURCE)
        boundary.nodes["room_surface"].params["iterations"] = ["0"]
        boundary.nodes["room_box"].params["tessellation"] = list(tess)
        boundary.nodes["room_box"].params["uv_layout"] = ["position"]
        bank = structural_model(boundary)
        assert not any(p.type == wire.STENCIL_TYPE for p in bank.parameters)
        assert any(p.type == topology.TYPE for p in bank.parameters) == selected
        assert any(s.entry_point == topology.ENTRY for s in bank.shaders) == selected
        roundtrip(native_reader, tmp_path, bank)

    same_shape = compiler.load_graph(SOURCE)
    same_shape.nodes["carrier_box"].params["tessellation"] = ["1","2","2"]
    same_shape.nodes["carrier_box"].params["uv_layout"] = ["cube_faces"]
    same_shape.nodes["carrier_surface"].params["iterations"] = ["3"]
    same_shape.nodes["carrier_surface"].params["normals"] = ["smooth_sine"]
    bank = structural_model(same_shape)
    a,b = (p for p in bank.parameters if p.type == topology.TYPE)
    assert len(a.value) == len(b.value)
    roundtrip(native_reader, tmp_path, bank)
    swapped = replace(bank,parameters=[replace(p,value=b.value) if p == a else replace(p,value=a.value) if p == b
                                      else p for p in bank.parameters])
    reject(native_reader, tmp_path, swapped, monkeypatch, "equal-shape mesh topology owners cannot swap payloads")


def test_generated_linked_profiles_relocate_owned_shader_and_resource_rows(native_reader, tmp_path):
    import nw13_audio
    import nw20_composition as composition
    import nw20_whole_film as whole

    document = compiler.load_graph(SOURCE)
    cue = composition.Clip("first", "Generated pair", SOURCE.name, 0, 4800, 0, document.source_text, {})
    score = json.loads((ROOT / "fixtures/nw06/raster-lighting/room-clock.song.json").read_bytes())
    score["duration_ticks"] = 4800
    audio = nw13_audio.compile_to_nwas(score, max_encoded_bytes=nwp.MAX_SECTION_BYTES)
    film = composition.Composition("", 48000, 1920, 1080, (cue,), (), audio, 4800, 4800, None)
    for extent in ((1920, 1080), (2560, 1440), (3840, 2160)):
        resources, params, init, frame, roots, generated, _ = whole.lower_program(
            document, film, whole.overlay_atlas(film, extent), extent)
        shader_roots = whole.shader_root_ids(init)
        shaders = [nwp.ShaderRecord(i, shader.entry_point, shader.target,
            make_dxil_container(shader_type=STAGES[shader.target]), shader_roots[i],
            shader.family, *shader.thread_group) for i, shader in enumerate(generated, 1)]
        model = with_capability(nwp.NwpPackage(
            capability=nwp.CapabilityRecord(compiler_fingerprint="sha256:v1:" + sha256(b"RPT5 linked fixture").hexdigest()),
            resources=resources, parameters=params, initialization=init, frame=frame, shaders=shaders,
            root_signatures=whole.program_roots(roots), audio_song=audio, flags=nwp.AUDIO_EXTENSION_FLAG))
        roundtrip(native_reader, tmp_path, model)
        bank, = ownership.parse_ownership(model).banks
        assert (bank.width, bank.height) == extent
        row = draw_table(model)
        assert row.parameter_id != 24
        stencil, = (p for p in model.parameters if p.type == wire.STENCIL_TYPE)
        magic, rid, previous, current = wire.STENCIL_OWNER.unpack(stencil.value[-16:])
        assert magic == wire.STENCIL_MAGIC and rid == stencil.parameter_id
        assert rid != 116 and {rid, previous, current} <= bank.resources
        assert stencil.name == f"nw.buffer.init.{rid}"
        assert sha256(stencil.value[:-16]).hexdigest() == "ac3dd542de7a7cc3152da7e93f55f95af40db0627110157ff3c88d17d107393a"
        mesh, = (p for p in model.parameters if p.type == topology.TYPE)
        rid, pos, ver, ind, mode = topology.owner(mesh.value)
        assert mode == 0 and rid == mesh.parameter_id and rid != 117 and {rid, pos, ver, ind} <= bank.resources
        original, = (p for p in structural_model(document).parameters if p.type == topology.TYPE)
        assert mesh.value[:-24] == original.value[:-24]
        assert bank.parts[0].vs != bank.parts[1].vs and bank.parts[0].instance == bank.parts[1].instance


def test_generated_source_rejects_invalid_bank_lights_curves_and_linked_origin():
    def baseline():
        return compiler.load_graph(SOURCE)

    document = baseline()
    document.nodes["render"].inputs["light_extra"] = document.nodes["render"].inputs["light_aux"]
    with pytest.raises(ValueError, match="distinct light"):
        raster.read(document)

    document = baseline()
    bank = recipe(document, "carrier_repeat", "recipe")
    bank["steps"][0]["copies"] = 65
    edit_recipe(document, "carrier_repeat", "recipe", bank)
    with pytest.raises(ValueError, match="integer in"):
        raster.read(document)

    document = baseline()
    camera = recipe(document, "camera", "recipe")
    camera["position"] = [[0, [0, 0, 0]]]
    camera["position_base"] = camera["target"]
    edit_recipe(document, "camera", "recipe", camera)
    with pytest.raises(ValueError, match="world-up axis or the target"):
        raster.read(document)

    import nw20_composition as composition
    import nw20_whole_film as whole

    document = baseline()
    cue = composition.Clip("shifted", "Shifted clock", SOURCE.name, 1, 4801, 0, document.source_text, {})
    film = composition.Composition("", 48000, 1920, 1080, (cue,), (), b"", 4801, 4801, None)
    extent = (1920, 1080)
    with pytest.raises(ValueError, match="origin"):
        whole.lower_program(document, film, whole.overlay_atlas(film, extent), extent)


def test_generated_source_save_reopen_keeps_editable_bank(tmp_path):
    session = editor.GraphEditorSession.open(SOURCE)
    assert session.semantic_digest_canonical
    original = session.semantic_digest
    data = json.loads(session.parameter("carrier_repeat", "recipe")[0])
    data["steps"][0]["copies"] = 1
    session.set_parameter("carrier_repeat", "recipe", [json.dumps(data, separators=(",", ":"))])
    changed = editor.GraphEditorSession.open(session.save(tmp_path / "changed.nwgraph"))
    bank = raster.read(compiler.load_graph(changed.source_path)).generated_groups[0].bank
    assert bank.count == 3 and changed.semantic_digest != original
    session.undo()
    restored = editor.GraphEditorSession.open(session.save(tmp_path / "restored.nwgraph"))
    assert restored.semantic_digest == original
