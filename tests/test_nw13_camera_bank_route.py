"""The bound stock cue and isolated bank tail are distinct proof boundaries.

Only shader binary production is a test double. The saved source, CPU
lowering, NFS, Common dispatch, portable NWP checks and role binding are real.
No test enables bank-bearing v7 in the existing player.
"""
from dataclasses import replace
from hashlib import sha256
import json
import math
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
import film_camera_bank_tangent as tangent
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
    diagnostic_v7 = core[:4] + struct.pack("<I", wire.BANK_VERSION) + core[8:] + tail
    assert len(diagnostic_v7) == 1032 and diagnostic_v7[8:len(core)] == core[8:]
    assert wire.decode_bank(diagnostic_v7) == tracks
    assert not stock_wire.validate(diagnostic_v7)

    # Even with coherent resource/parameter extents and the unchanged stock
    # frame, the existing NWP writer must not serialize that diagnostic v7.
    _raw, stock_package = portable_package(doc, authored, tmp_path, monkeypatch)
    pending = replace(stock_package,
        resources=[replace(r, size_bytes=len(diagnostic_v7)) if r.resource_id == 16 else r
                   for r in stock_package.resources],
        parameters=[replace(p, value=diagnostic_v7, component_count=len(diagnostic_v7)//4)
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


# B1.1 fixture. Source pins are independent of the private codec, which is not
# allowed to supply its own expected source, tail or observation intervals.
JOINT = FIXTURES / "joint-material-layers"
CHILDREN = ("stock.nwgraph", "bank-a.nwgraph", "bank-b.nwgraph",
            "stock.nwgraph", "bank-b.nwgraph", "bank-a.nwgraph")
BANK_PAIR = {
    "bank-a.nwgraph": (361, "da2e38d1cfe338def9ee34c27f98648dc864d4b0167047e13ba3ea72ddfe0a55",
                      "43f8dd2d8b0ebb3e5e1604176a6e60c733385accaf2d9cfec076ab7cb6b5b7fb"),
    "bank-b.nwgraph": (362, "5609bbc5571d5b15243a20ef90201f154fd944aae04d9a253e3f918b85484956",
                      "2006c08843c2f9b3bd1f5cea16f42dee9fb4626607631dbe248483c2fef590cb"),
}
STOCK_SHA = "a43b5fc2779a6ac8b05bda5d8117322708c7403d5aa25dbdbb34e5b99a6b6e74"


def lower_stock_witness(tmp_path):
    tmp_path.mkdir()
    parent = tmp_path / "neutral.nwgraph"
    text = (JOINT / "joint-material-layers.nwgraph").read_text(encoding="utf-8")
    for field, names in (("production", CHILDREN), ("label", [f"bank witness {i}" for i in range(6)])):
        names = iter(names)
        text, count = re.subn(rf'^  param {field} "[^"\n]+"$',
                              lambda _: f'  param {field} "{next(names)}"', text, flags=re.M)
        assert count == 6
    parent.write_bytes(text.encode("utf-8"))
    assert sha256(parent.read_bytes()).hexdigest() == "a7846aedc628aa98577348b9907aba2694ddc0f6da8ca71514e85d25941d5aa9"
    song = (JOINT / "step.song.json").read_text(encoding="utf-8").encode("utf-8")
    assert sha256(song).hexdigest() == "e670f97cdc33d28b283d72ad3047e026775f6886d3378d141dc762d4370ea36b"
    (tmp_path / "step.song.json").write_bytes(song)
    stock = (JOINT / "stock.nwgraph").read_text(encoding="utf-8")
    assert sha256(stock.encode("utf-8")).hexdigest() == STOCK_SHA
    # Lower the real six occurrences with all peers stock first, not with a
    # stripped v2 scene or a patched importer. Keep all filenames and clocks.
    for name in set(CHILDREN):
        (tmp_path / name).write_bytes(stock.encode("utf-8"))
    doc, authored, (resources, params, init, frame, _root, _shaders, _) = lower(parent)
    assert tuple(c.target for c in authored.clips) == CHILDREN
    assert (authored.width, authored.height, authored.end) == (1920, 1080, 12000)
    assert not authored.titles and not authored.credit
    assert sha256(authored.score).hexdigest() == "bf44bd3a2c13f93e7068c71c48b1ac47c88cd4cc27169f689421a7c12b834c9e"
    bindings = cue_bindings(frame)
    assert bindings == [((2000*i, 2000*(i+1), 400 if i == 5 else 200), [16+i]) for i in range(6)]
    return parent, doc, stock, bindings, resources, params, init


def initialized_stock_cores(bindings, resources, params, init):
    ids = [rid for _, (rid,) in bindings]
    assert ids == list(range(16, 22))
    cores = {}
    for rid in ids:
        rows = [r for r in resources if r.resource_id == rid]
        assert len(rows) == 1, f"scene resource {rid}"
        r, = rows
        assert (r.kind, r.name, r.format, r.usage, r.binding_slot, r.binding_space, r.size_bytes, r.pass_family, r.flags) == (
            "buffer", "input", "DXGI_FORMAT_R32_UINT", "srv", 0, 0, 972, "compute.math_noise", 0), f"scene resource {rid}"
        name = f"nw.buffer.init.{rid}"
        rows = [p for p in params if p.parameter_id == rid or p.name == name]
        assert len(rows) == 1, f"scene payload {rid}"
        p, = rows
        assert (p.parameter_id, p.name, p.type, p.phase, p.component_count, len(p.value)) == (
            rid, name, "film_scene_v1", "initialization", 243, 972), f"scene payload {rid}"
        assert stock_wire.validate(p.value) and sha256(p.value).hexdigest() == (
            "aa1fc78527cfd219b751e8d70f967d440ce8d348588ff2996745545f2aaa7c64"), f"scene payload {rid}"
        # Check order and exact operand type/arity, not just which IDs occur.
        ops = [(op.opcode, tuple((a.type, a.value) for a in op.operands)) for op in init
               if op.opcode in ("init.create_resource", "init.upload_resource")
               and any(a.value == rid for a in op.operands)]
        ref = (("resource_ref", rid),)
        assert ops == [("init.create_resource", ref), ("init.upload_resource", ref)], f"scene init {rid}"
        cores[rid] = p.value
    return cores


def test_stock_control_requires_each_bound_payload_and_upload(tmp_path):
    _, _, _, bindings, resources, params, init = lower_stock_witness(tmp_path / "stock")
    cores = initialized_stock_cores(bindings, resources, params, init)
    assert cores[20] == cores[21]  # Removing only the final occurrence leaves five identical values.
    last, = (p for p in params if p.parameter_id == 21)
    for replacement in ([], [last, last], [replace(last, name="nw.buffer.init.20")],
                        [replace(last, component_count=242)], [replace(last, phase="frame")]):
        altered = [p for p in params if p is not last] + replacement
        with pytest.raises(AssertionError, match="scene payload"):
            initialized_stock_cores(bindings, resources, altered, init)
    create, upload = [op for op in init if op.opcode in ("init.create_resource", "init.upload_resource")
                      and op.operands == (nwp.InstructionOperand("resource_ref", 21),)]
    # Remove *only* its original upload; all other operations keep their
    # position relative to one another and the six payloads stay intact.
    with pytest.raises(AssertionError, match="scene init 21"):
        initialized_stock_cores(bindings, resources, params, [op for op in init if op is not upload])
    without = [op for op in init if op not in (create, upload)]
    for suffix in ([upload], [upload, create], [create, upload, upload],
                   [create, replace(upload, operands=(nwp.InstructionOperand("resource_ref", 20),))]):
        with pytest.raises(AssertionError, match="scene init"):
            initialized_stock_cores(bindings, resources, params, [*without, *suffix])
    bad_size = [replace(r, size_bytes=968) if r.resource_id == 21 else r for r in resources]
    with pytest.raises(AssertionError, match="scene resource 21"):
        initialized_stock_cores(bindings, bad_size, params, init)


def build_bank_witness(tmp_path):
    parent, doc, stock, bindings, resources, params, init = lower_stock_witness(tmp_path)
    cores = initialized_stock_cores(bindings, resources, params, init)
    lines = stock.splitlines(keepends=True)
    prefix = "  param scene "
    row, = (i for i, line in enumerate(lines) if line.startswith(prefix))
    scene = json.loads(lines[row][len(prefix):])
    assert scene.endswith('"version":1}') and scene.count('"end_tick":2400') == 1
    raw = {}
    for name, (degrees, expected, _) in BANK_PAIR.items():
        keys = {"keys": [dict(tick=t, degrees=d) for t, d in zip(
            (0, 200, 600, 2400), (359, 360, degrees, degrees), strict=True)]}
        member = '"bank_track":' + json.dumps(keys, separators=(",", ":")) + ','
        v2 = scene[:-len('"version":1}')] + '"version":2}'
        lines[row] = prefix + json.dumps(v2.replace('"end_tick":2400', member + '"end_tick":2400')) + "\n"
        child = parent.with_name(name)
        child.write_bytes("".join(lines).encode("utf-8"))
        assert len(child.read_bytes()) == 3042 and sha256(child.read_bytes()).hexdigest() == expected
        saved = compiler.load_graph(child)
        root, = compiler._reachable_shader_roots(saved)
        track = source.read(root.params["scene"][0]).banks[0].track
        # For this peer take its own first selected and verified payload.
        # All six per-occurrence resources (including both returns) were
        # authenticated above before reducing the frozen stock cores to one.
        rid, = bindings[CHILDREN.index(name)][1]
        core = cores[rid]
        tail = wire.encode_tail(core, {0: track})
        assert len(tail) == 60 and sha256(tail).hexdigest() == BANK_PAIR[name][2]
        raw[name] = core[:4] + struct.pack("<I", wire.BANK_VERSION) + core[8:] + tail
        assert wire.decode_bank(raw[name]) == {0: track}
    return parent, doc, bindings, cores[16], raw


def test_linked_source_pair_and_coherent_substitution_stay_fail_closed(tmp_path):
    parent, document, _bindings, core, scenes = build_bank_witness(tmp_path / "source")
    stock_peer = ("stock.nwgraph", STOCK_SHA)
    for name in BANK_PAIR:
        saved = compiler.load_graph(parent.with_name(name))
        leaf, = compiler._reachable_shader_roots(saved)
        with pytest.raises(ValueError, match="nw13.scene version 1"):
            film.admit_film(saved, leaf, portable_scene=True)
        assert not stock_wire.validate(scenes[name])

    def observed_failure():
        reads = []
        with pytest.raises((ValueError, compiler.CompilerError), match="nw13.scene version 1"):
            composition.read(document, observe_source=reads.append)
        return [(peer.name, peer.sha256) for peer in reads]

    a, b = CHILDREN[1:3]
    assert observed_failure() == [stock_peer, (a, BANK_PAIR[a][1])]
    # Same parent/path; substitute both the child and its *matching* valid
    # tail. An inner codec round trip or equality of the stripped cores alone
    # would accept this. The saved A pins must reject each half independently.
    parent.with_name(a).write_bytes(parent.with_name(b).read_bytes())
    reads = observed_failure()
    assert reads == [stock_peer, (a, BANK_PAIR[b][1])]
    assert scenes[a][:len(core)] == scenes[b][:len(core)]
    observed_pair = (reads[-1][1], sha256(scenes[b][len(core):]).hexdigest())
    assert observed_pair == BANK_PAIR[b][1:]
    assert all(observed != expected for observed, expected in zip(observed_pair, BANK_PAIR[a][1:], strict=True))


# Three disjoint predeclared windows for raw linear RGBA at (32,90) in the
# bounded neutral scene. These model tests do not consume native captures.
SKY_BANDS = {
    0: ((.03902, .03908), (.04883, .04890), (.07346, .07355)),
    46603: ((.03998, .04005), (.05018, .05027), (.07559, .07569)),
    93207: ((.04094, .04102), (.05153, .05161), (.07770, .07781)),
}


def test_packed_clock_and_miss_landmark_separate_every_a_from_zero(tmp_path):
    ordinary = build_bank_witness(tmp_path / "ordinary")
    cold = build_bank_witness(tmp_path / "fresh")
    # Independent saved peers, document/lowering and clock selection on a
    # fresh load. No one claims either production route accepts v2 yet.
    def at(witness, tick):
        _, _, bindings, _, scenes = witness
        (start, _end, offset), (resource,) = next(pair for pair in bindings if pair[0][0] <= tick < pair[0][1])
        local = tick - start + offset
        child = CHILDREN[resource - 16]
        return local, wire.decode_bank(scenes[child])[0].phase_at(local) if child in scenes else 0

    assert (at(ordinary, 1999), at(ordinary, 2000)) == ((2199, 0), (200, 0))
    clocks = tuple(at(ordinary, t) for t in (2400, 4400, 10200)) + (at(cold, 10200),)
    assert clocks == ((600, 46603), (600, 93207), (600, 46603), (600, 46603))
    # A clock error tracking global time instead of the selected clip-local
    # offset is observable *inside* the rising bank, before it saturates.
    assert at(ordinary, 2200) == (400, 23302)
    assert at(ordinary, 4200) == (400, 46604)
    assert at(cold, 10000) == (400, 23302)

    def nominal(witness, phase, x):
        parent, _, _, core, _ = witness
        saved = compiler.load_graph(parent.with_name(CHILDREN[0]))
        leaf, = compiler._reachable_shader_roots(saved)
        oracle = film.FrameOracle(saved, leaf)
        _, _, camera = oracle.sample(600, (32, 90, 33, 91))
        assert camera.position == (0, 0, 3.01953125) and camera.forward == (0, 0, -1) and camera.up == (0, 1, 0)
        _, shot, count = wire._core(memoryview(core), wire.NFS_CORE_VERSION)
        assert count == 1
        fov, aspect, near, far = stock_wire.SHOT.unpack_from(core, shot)[13:17]
        scale = tangent.nominal_bank_tangent(fov)
        sine, cosine = bank.phase_sin_cos(phase)
        qx = (2 * (x + .5) / oracle.width - 1) * scale * aspect
        qy = (1 - 2 * 90.5 / oracle.height) * scale
        vector = (qx*cosine + qy*sine, -qx*sine + qy*cosine, -1)
        ray = tuple(v/math.hypot(*vector) for v in vector)
        if x == 32:
            # The actual emitted swept root (not an object-only bound):
            # x has already exited before z enters. No march/leaf value
            # is needed to explain this selected direction's miss.
            root_offset, = struct.unpack_from("<I", core, 40)
            limits = struct.unpack_from("<3fI3fI", core, root_offset)
            x_exit = (limits[0] - camera.position[0]) / ray[0]
            z_enter = (limits[6] - camera.position[2]) / ray[2]
            assert ray[0] < 0 and ray[2] < 0 and 0 < x_exit < 2.451 < 3.253 < z_enter
        near_t = near/-ray[2]
        origin = tuple(c + r*near_t for c, r in zip(camera.position, ray, strict=True))
        renderer = oracle.renderer
        hit = renderer.trace(origin, ray, max_distance=min(far/-ray[2], renderer.max_distance) - near_t)
        rgb = renderer._miss(ray) if hit is None else renderer.shade(hit, ray)
        return hit.object_id if hit else None, (*rgb, 1.)

    def matches(rgba, phase):
        return (len(rgba) == 4 and rgba[3] == 1 and
                all(lo <= value <= hi for value, (lo, hi) in zip(rgba[:3], SKY_BANDS[phase], strict=True)))

    sky = {}
    for phase in SKY_BANDS:
        hit, sky[phase] = nominal(ordinary, phase, 32)
        assert hit is None and matches(sky[phase], phase)
    # A companion comparison uses the actual stock CPU marcher, not a
    # bare triangle/plane-intersection surrogate. This is not a GPU proof.
    assert [nominal(ordinary, phase, 338)[0] for phase in (0, 46603, 93207)] == [None, None, "tile"]
    expected = [phase for _, phase in clocks]
    def accepts(rows):
        return len(rows) == len(expected) and all(matches(r, p) for r, p in zip(rows, expected, strict=True))
    reference = [sky[phase] for phase in expected[:-1]] + [nominal(cold, expected[-1], 32)[1]]
    assert accepts(reference)
    for i, phase in enumerate(expected):  # original A, B, returning A, independent fresh A
        for substitute in (sky[0], sky[93207 if phase == 46603 else 46603], (math.nan, *sky[phase][1:]),
                           (*sky[phase][:3], .5)):
            assert not accepts([*reference[:i], substitute, *reference[i+1:]])
    assert not accepts(reference[:-1])
