"""The bound stock cue and isolated bank tail are distinct proof boundaries.

Only shader binary production is a test double. The saved source, CPU
lowering, NFS, Common dispatch, portable NWP checks and role binding are real.
No test enables bank-bearing v5 in the existing player.
"""
from dataclasses import replace
import json
from pathlib import Path
import re
import shutil
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]

import film_camera_bank as bank
import film_camera_bank_source as source
import film_camera_bank_wire as wire
import film_role_demand as roles
import film_scene_table as stock_wire
import nw03_compiler as compiler
import nw08_editor as editor
import nw13_film as film
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp

from test_nw03_compiler_fixture import make_dxil_container

FIXTURES = ROOT / "fixtures/release-samples"
PROJECTED = FIXTURES / "projected-material"
EXPECTED_JOINT = (
    (1, "FilmPrepare", 5), (1, "FilmRefit", 6), (1, "CSMain", 4), (2, "CSMain", 7),
    (3, "FilmPrepare", 11), (3, "FilmRefit", 12), (3, "CSMain", 10),
    (5, "FilmPrepare", 17), (5, "FilmRefit", 18), (5, "CSMain", 16),
)


def lower(path):
    document = compiler.load_graph(path)
    authored = composition.read(document)
    size = authored.width, authored.height
    return document, authored, whole.lower_program(document, authored, whole.overlay_atlas(authored, size), size)


def stock_project(folder):
    # Reuse the stock moving emitter-free child and a real Studio edit. Use
    # only two distinct stock views across six short occurrences so the
    # unchanged exact 12,000-tick score still spans the whole parent.
    for name in ("step.song.json", "moving-stock.nwgraph"):
        shutil.copyfile(PROJECTED / name, folder / name)
    session = editor.GraphEditorSession.open(folder / "moving-stock.nwgraph")
    authored = json.loads(session.node("film").params["scene"][0])
    authored["cameras"][0]["shots"][0]["projection"]["fov_degrees"] = 46
    updated = session.set_parameter("film", "scene", [json.dumps(authored, sort_keys=True)])
    assert updated.valid
    alternate = folder / "second-stock.nwgraph"
    session.save(alternate)
    assert editor.GraphEditorSession.open(alternate).semantic_digest == updated.semantic_digest

    text = (PROJECTED / "projected-material.nwgraph").read_text(encoding="utf-8")
    children = iter(("moving-stock.nwgraph", "second-stock.nwgraph") * 3)
    text, count = re.subn(r'^  param production "[^"\n]+"$',
                          lambda _: f'  param production "{next(children)}"', text, flags=re.M)
    assert count == 6
    text = text.replace("param local_start 0\n", "param local_start 200\n")
    parent = folder / "neutral.nwgraph"
    parent.write_text(text, encoding="utf-8")
    return parent


def cue_bindings(frame):
    result = []
    for op in frame:
        fields = tuple(a.value for a in op.operands)
        if op.opcode == "frame.select_cue":
            result.append((fields, []))
        elif op.opcode == "frame.set_descriptor_table" and fields[0] == 2 and fields[2] != 8:
            result[-1][1].append(fields[2])
    return result


def portable_package(doc, authored, stage, monkeypatch):
    # The existing development DXIL test container exercises the real
    # compiler and checksummed reader without native DXC or shader execution.
    monkeypatch.setattr(compiler, "resolve_dxc", lambda _: Path(__file__))
    monkeypatch.setattr(compiler, "query_dxc_version", lambda _: "portable bank route test")
    monkeypatch.setattr(compiler, "compile_generated_shader",
                        lambda *args, **kwargs: {"blob": make_dxil_container()})
    raw, *_ = whole.compile_whole(
        doc, authored, whole.overlay_atlas(authored), dxc=None, cache_dir=None,
        optimization="O2", allow_unpinned_dxc=True, stage=stage)
    return raw, nwp.decode_package(raw, allow_dev=True)


def test_stock_camera_swap_is_structurally_valid_but_fails_existing_source_authority(
        tmp_path, monkeypatch):
    parent = stock_project(tmp_path)
    doc, authored, (resources, params, init, frame, root, shaders, _) = lower(parent)
    cues = tuple(roles.authored_cues(authored))
    markers = roles.known_material_markers()
    assert all(not cue.features for cue in cues)
    assert not roles.resolve(frame, shaders, cues, known_markers=markers)
    assert cue_bindings(frame) == [((2000*i, 2000*(i+1), 200), [16+i]) for i in range(6)]
    assert cues[0].child_digest != cues[1].child_digest

    raw, package = portable_package(doc, authored, tmp_path, monkeypatch)
    assert not package.flags & 1
    assert (package.resources, package.parameters, package.initialization, package.frame) == (
        resources, params, init, frame)
    assert package.root_signatures == [root] and package.audio_song == authored.score
    scene = {p.parameter_id: p.value for p in package.parameters if p.type == "film_scene_v1"}
    assert scene[16] != scene[17] and all(stock_wire.validate(scene[i]) for i in (16, 17))
    assert stock_wire.prepared_layout_from_blob(scene[16], False) == (
        stock_wire.prepared_layout_from_blob(scene[17], False)) == (432, (1, 1, 1))
    assert stock_wire.refit_groups_from_blob(scene[16], False) == (
        stock_wire.refit_groups_from_blob(scene[17], False)) == (3, 1, 1)

    def wrong_binding(op):
        args = op.operands
        if op.opcode == "frame.set_descriptor_table" and args[0].value == 2 and args[2].value in (16, 17):
            return replace(op, operands=(*args[:2], replace(args[2], value=33 - args[2].value)))
        return op

    rebound = replace(package, frame=[wrong_binding(op) for op in package.frame])
    assert sum(a != b for a, b in zip(rebound.frame, package.frame, strict=True)) == 2
    assert cue_bindings(rebound.frame)[:2] == [((0, 2000, 200), [17]), ((2000, 4000, 200), [16])]
    altered = nwp.encode_package(rebound)
    assert altered != raw and nwp.decode_package(altered, allow_dev=True) == rebound
    with pytest.raises(ValueError, match="cue 0 has wrong scene resource"):
        roles.resolve(rebound.frame, shaders, cues, known_markers=markers)


def test_separate_bank_tail_binds_selected_stock_clock_but_old_routes_refuse_it(tmp_path, monkeypatch):
    parent = stock_project(tmp_path)
    doc, authored, (_res, params, _init, frame, _root, _shaders, _) = lower(parent)
    clip = authored.clips[0]
    assert cue_bindings(frame)[0] == ((clip.start, clip.end, clip.local_start), [16])
    core = next(p.value for p in params if p.type == "film_scene_v1" and p.parameter_id == 16)
    assert len(core) == 972 and stock_wire.validate(core)

    child = parent.with_name(clip.target)
    saved = compiler.load_graph(child)
    root, = compiler._reachable_shader_roots(saved)
    (_, _, _, typed, _, particles), dispatch, _ = film.admit_film(saved, root, portable_scene=True)
    assert dispatch.profile == "production-v1" and particles is None
    ordinary_raw = root.params["scene"][0]
    declaration = json.loads(ordinary_raw)
    declaration["version"] = 2
    shot = declaration["cameras"][0]["shots"][0]
    dates = (0, 200, 600, 2400)
    angles = (359, 360, 361, 361)
    shot["bank_track"] = {"keys": [{"tick": t, "degrees": a} for t, a in zip(dates, angles, strict=True)]}
    bank_source = source.read(json.dumps(declaration))
    # Isolated leaf witness only: associate the intact v2 document with
    # existing typed shot data. Neither renderer nor v1 admission sees it.
    with pytest.raises(bank.CameraBankError, match="retain its authored source"):
        bank_source.bind(typed)
    tracks = bank_source.bind(replace(typed, source=bank_source.document))
    assert tuple(tracks) == (0,)
    track = tracks[0]
    assert track.phase_at(clip.local_start) == 0
    # Independent integer goldens: 2**24/360 RNE -> 46603, midway
    # from 0 to 46603 is 23302 (tie-even). A signed -1° wraps once.
    assert track.phase_at(clip.local_start + 200) == 23_302
    assert track.phase_at(clip.local_start + clip.end - clip.start - 1) == 46_603
    tail = wire.encode_tail(core, tracks)
    phases = (16_730_613, 0, 46_603, 46_603)
    fields = tuple(y for pair in zip(dates, phases, strict=True) for y in pair)
    assert tail == struct.pack("<4s14I", b"BKN1", 1, 4, 0, 0, 0, 4, *fields)
    diagnostic_v5 = core[:4] + struct.pack("<I", 5) + core[8:] + tail
    assert len(diagnostic_v5) == 1032 and diagnostic_v5[8:len(core)] == core[8:]
    assert wire.decode_bank(diagnostic_v5) == tracks
    assert not stock_wire.validate(diagnostic_v5)

    # Even with coherent resource/parameter extents and the unchanged stock
    # frame, the existing NWP writer must not serialize that diagnostic v5.
    _raw, stock_package = portable_package(doc, authored, tmp_path, monkeypatch)
    pending = replace(stock_package,
        resources=[replace(r, size_bytes=len(diagnostic_v5)) if r.resource_id == 16 else r
                   for r in stock_package.resources],
        parameters=[replace(p, value=diagnostic_v5, component_count=len(diagnostic_v5)//4)
                    if p.parameter_id == 16 and p.type == "film_scene_v1" else p
                    for p in stock_package.parameters])
    with pytest.raises(nwp.PackageValidationError) as rejected:
        nwp.encode_package(pending)
    assert {d["code"] for d in rejected.value.diagnostics} == {"package_film_scene_table"}

    # Real unpatched source route: attempt the same bank in the saved child
    # and load both the ordinary compiled-child entry and its linked parent.
    data = child.read_text(encoding="utf-8")
    lines = data.splitlines(keepends=True)
    i, = [i for i, line in enumerate(lines) if line.startswith("  param scene ")]
    lines[i] = "  param scene " + json.dumps(json.dumps(declaration)) + "\n"
    child.write_text("".join(lines), encoding="utf-8")
    opted = compiler.load_graph(child)
    leaf, = compiler._reachable_shader_roots(opted)
    with pytest.raises(ValueError, match="nw13.scene version 1"):
        film.admit_film(opted, leaf, portable_scene=True)
    with pytest.raises((ValueError, compiler.CompilerError), match="nw13.scene version 1"):
        lower(parent)


def test_existing_joint_material_layer_source_and_bound_roles_are_unchanged():
    parent = FIXTURES / "joint-material-layers/joint-material-layers.nwgraph"
    _doc, authored, (_res, params, _init, frame, _root, shaders, _) = lower(parent)
    all_cues = tuple(roles.authored_cues(authored))
    bound = roles.resolve(frame, shaders, all_cues, known_markers=roles.known_material_markers())
    assert tuple((role.cue, role.entry, role.slot) for role in bound) == EXPECTED_JOINT
    assert tuple(f.name for f in all_cues[3].features) == ("projected_surface", "screen_layers")
    assert all(stock_wire.validate(p.value) for p in params if p.type == "film_scene_v1")
