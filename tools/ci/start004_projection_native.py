"""Finite NW44 source/Windows-role and stock presented-output witness.

The fixed v2 white late layer isolates the room's material motion. A separate
actual-color pair binds the current v3 child to its unchanged full master.
This is not a full-shot parity, raw-UV GPU or physical GPU claim. All packages
use ordinary compilation; the existing Bunt reader owns capture.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw05_optimizer as optimizer
import nw06_raster as raster
import nw06_raster_projection as projection
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp
import nwp_raster
import bunt_film_native as capture
import bunt_raster_native as host
import native_phase_progress as progress
from nw55_phase_budget import PhaseBudget, publish_candidate_receipt, lane_mode, window
from release_sample_delivery import raster_program_rows
from theta_raster_witness import eligible_reader

FIXTURE = ROOT / "fixtures/whole_film/candytron-start004-raster"
NEUTRAL = ROOT / "fixtures/whole_film/projection-translation"
NAME = "start004-projection.nwgraph"
MASTER, STOCK = "candytron.nwgraph", "start004.nwgraph"
SOURCE_COMMIT = "36c29016f85bb150cdd8e0b1576df3211851ca7e"
SOURCE_TREE = "bd8472120bdc6277427c98033891ba1f74a2e1eb"
LEGACY_REFERENCE = ROOT / "fixtures/nw06/raster-lighting/source-room-linked.nwgraph"
LEGACY_CHILD_BYTES = 228651
LEGACY_CHILD_SHA256 = "c60926656921fc80d2e819bbb79e34fc5c106e07cff4b736eb1c30d315d045f1"
LIVE_REFERENCE = ROOT / "fixtures/nw06/raster-spatial/source-filter.nwgraph"
LIVE_REFERENCE_BYTES = 229132
LIVE_REFERENCE_SHA256 = "c2f42ac2d87b3310d156be065af23f122b3bba30c62d837f4244d61b2074fa9d"
LIVE_CHILD_BYTES = 229136
LIVE_CHILD_SHA256 = "168adfbb4a36140a6b7a5280df357a7a38ed7e74a41a1398f0b50d644b8f7617"
PEERS = frozenset((
    "blau_raum_fx0.nwgraph", "blau_raum_fx8.nwgraph", "blau_raum_fx8_2.nwgraph", "blau_raum_fx9.nwgraph",
    "blau_raum_fxs.nwgraph", "bunt.nwgraph", "neutral-clock.song.json", "rotate_josie_fx.nwgraph",
    "start.nwgraph", "start003.nwgraph", "start01.nwgraph", "start02.nwgraph",
    "walk_scene_fx1.nwgraph", "walk_scene_fx2.nwgraph"))
CUTS = ((174542, 523625, 0, 0x080000, 0x180000),
        (1858595, 1876322, 349083, 0x553000, 0x560000),
        (1907685, 1919957, 366810, 0x577000, 0x580000))
TARGETS = frozenset(("clip_02", "clip_08", "clip_11"))
DIRECT = (87270, 174541, 353514, 357946, 369877, 372946)
LINKED = (261812, 349083, 1863026, 1867458, 1910752, 1913821)
NEUTRAL_TICK = 10000
ROLES = {"direct": DIRECT, "disabled": DIRECT, "linked": (*LINKED, LINKED[0]),
         "neutral": (NEUTRAL_TICK,), "neutral-edited": (NEUTRAL_TICK,),
         "actual-color": (DIRECT[0],), "actual-color-linked": (LINKED[0],)}
FRAME_LIMIT, WORK_SECONDS, FENCE_MS = 23, 360, 5000
FHD, SMALL = (1920, 1080), (64, 48)


def need(condition, reason):
    if not condition:
        raise ValueError("start004 projection: " + reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def values(op):
    return tuple(arg.value for arg in op.operands)


def parse(raw, name):
    doc, diagnostics = compiler.parse_graph_text(raw.decode("utf-8"), source_name=str(name))
    need(doc is not None and not diagnostics, "invalid authored graph: " + str(name))
    return doc


def descriptor(doc, node="text_material"):
    return json.loads(doc.nodes[node].params[projection.FIELD][0])


def store_track(doc, row, node="text_material"):
    doc.nodes[node].params[projection.FIELD] = [json.dumps(row, separators=(",", ":"))]


def authenticated_sources():
    """The current manifest cannot reseal changed peers or their Git authority."""
    def git(*args):
        return subprocess.check_output(["git", "--no-replace-objects", "-C", str(ROOT), *args],
                                       timeout=host.remaining(15))
    need(git("rev-parse", "--verify", SOURCE_COMMIT + "^{tree}").strip() == SOURCE_TREE.encode(),
         "authenticated historical tree is unavailable or changed")
    requested = {"samples/candytron/" + name for name in PEERS | {MASTER, STOCK}}
    records = git("ls-tree", "-z", "-l", SOURCE_TREE, "--", *sorted(requested))
    authority, originals, seen = {}, {}, set()
    for row in records.rstrip(b"\0").split(b"\0"):
        info, path = row.split(b"\t", 1)
        path = path.decode("ascii")
        mode, kind, blob, length = info.decode("ascii").split()
        need(path in requested and path not in seen and (mode, kind) == ("100644", "blob"),
             "unexpected historical source entry")
        seen.add(path)
        length = int(length)
        need(0 < length <= 224600 and re.fullmatch("[0-9a-f]{40}", blob), "invalid historical blob extent")
        raw = git("cat-file", "blob", blob)
        need(len(raw) == length and hashlib.sha1(f"blob {length}\0".encode() + raw).hexdigest() == blob,
             "historical blob bytes differ")
        name = path.rsplit("/", 1)[1]
        authority[name] = dict(bytes=length, blob=blob, sha256=sha(raw))
        originals[name] = raw
    need(seen == requested and sum(len(originals[name]) for name in PEERS) == 590826,
         "historical source inventory differs")
    with (FIXTURE / "source-authority.json").open("rb") as stream:
        manifest = stream.read(4097)
    need(len(manifest) <= 4096 and json.loads(manifest) ==
         dict(main=SOURCE_COMMIT, tree=SOURCE_TREE, inputs=authority),
         "staging manifest differs from independently pinned Git source")
    current_sources(originals)
    return originals


def pinned_reference(path, size, digest, reason):
    need(path.is_file() and not path.is_symlink() and path.resolve().parent == path.parent.resolve(),
         "reviewed fixture is not an ordinary confined file")
    with path.open("rb") as stream:
        raw = stream.read(size + 1)
    need(len(raw) == size and sha(raw) == digest, reason)
    return raw


def legacy_source():
    return pinned_reference(LEGACY_REFERENCE, LEGACY_CHILD_BYTES, LEGACY_CHILD_SHA256,
                            "mixed v2 reference differs from the admitted legacy source")


def current_sources(originals):
    """The one admitted live replacement does not rewrite historical authority."""
    need(set(originals) == PEERS | {MASTER, STOCK}, "historical input inventory differs")
    folder, current = ROOT / "samples/candytron", {}
    for name, original in originals.items():
        path = folder / name
        need(path.is_file() and not path.is_symlink() and path.resolve().parent == folder.resolve(),
             "checkout peer is not an ordinary confined file")
        size = LIVE_CHILD_BYTES if name == STOCK else len(original)
        with path.open("rb") as stream:
            raw = stream.read(size + 1)
        if name == STOCK:
            need(len(raw) == LIVE_CHILD_BYTES and sha(raw) == LIVE_CHILD_SHA256,
                 "live child differs from the admitted source")
        else:
            need(raw == original, "checkout peer differs from historical source: " + name)
        current[name] = raw
    reference = pinned_reference(LIVE_REFERENCE, LIVE_REFERENCE_BYTES, LIVE_REFERENCE_SHA256,
                                 "live child differs from reviewed fixture")
    projected = reference.replace(b"setting nw06_output_height 48\n", b"setting nw06_output_height 1080\n")
    projected = projected.replace(b"setting nw06_output_width 64\n", b"setting nw06_output_width 1920\n")
    need(projected == current[STOCK], "live child differs from reviewed fixture")
    legacy_source()
    return current


def independent_x(tick):
    for begin, end, local, lo, hi in CUTS:
        if local <= tick < local + end - begin:
            sample = (begin + tick - local) * 147 // 160
            beat = sample * 65536 // 20045
            phase = (beat - lo) * 65536 // (hi - lo)
            return round(Fraction(32750) - Fraction(100097 * phase, 65536))
    return 32750


def check_source(doc, originals):
    donor = parse(originals["bunt.nwgraph"], "bunt.nwgraph")
    stock = parse(originals[STOCK], STOCK)
    for name in ("box", "smooth", "mesh_gpu", "glow", "glow_gpu", "digits", "digits_gpu",
                 "camera", "glow_material"):
        need(doc.nodes[name].params == donor.nodes[name].params and doc.nodes[name].inputs == donor.nodes[name].inputs,
             "source-selected room recipe differs: " + name)
    need({k: v for k, v in doc.nodes["text_material"].params.items() if k != projection.FIELD} ==
         donor.nodes["text_material"].params, "untracked material fields differ")
    expected = dict(version=2, **{"pass": 1}, stage=0,
                    clock=dict(numerator=147, denominator=160, samples_per_beat=20045),
                    start_q16=32750, end_q16=-67347,
                    windows=[dict(local_begin=local, local_end=local + end - begin, master_begin=begin,
                                  cut_begin_q16=lo, cut_end_q16=hi) for begin, end, local, lo, hi in CUTS])
    need(descriptor(doc) == expected, "source-selected projection clock, sign, endpoints or windows differ")
    need(json.loads(doc.nodes["render"].params["screen_layers"][0]) ==
         json.loads(stock.nodes["film"].params["production"][0])["screen_layers"],
         "actual-color late layer differs from original source")
    scene = raster.read(doc)
    need((scene.width, scene.height) == FHD and scene.viewport == (240, 0, 1440, 1080)
         and scene.duration == 379082 and len(scene.stages) == 3
         and not any("x_scale_track" in row for row in scene.stages), "room geometry or effective clock differs")
    xs = tuple(independent_x(tick) for tick in DIRECT)
    need(tuple(xs[i] - xs[i + 1] for i in (0, 2, 4)) == (25025, 25027, 25035),
         "independent selected material spreads differ")
    need(tuple(begin + tick - local for tick in DIRECT for begin, end, local, _lo, _hi in CUTS
               if local <= tick < local + end - begin) == LINKED, "direct/linked effective tick mapping differs")
    need((DIRECT[0], LINKED[0]) == (87270, 261812) and scene.layers[0].codes(DIRECT[0]) == (248, 248, 249),
         "selected actual-color tick or source multiplier differs")
    return xs


def white_scene(doc):
    result = deepcopy(doc)
    descriptor = json.loads(result.nodes["render"].params["screen_layers"][0])
    layers = descriptor["layers"]
    need(len(layers) == 1 and "offset_track" in layers[0], "unexpected late RGB layer inventory")
    del layers[0]["offset_track"]
    layers[0].update(offset_q16=[0, 0, 0], base_rgb_q16=[65536, 65536, 65536])
    result.nodes["render"].params["screen_layers"] = [json.dumps(descriptor, separators=(",", ":"))]
    return result


def only_changed_role(before, after, entry, *, compiled=False):
    """No changed allocation, root, instruction or unaffected role is hidden."""
    fields = ("resources", "parameters", "root_signatures", "initialization", "frame") if compiled else (
        "resources", "parameters", "roots", "initialization", "frame_body", "duration", "projection_windows")
    for field in fields:
        need(getattr(before, field) == getattr(after, field), "witness changed " + field)
    need(len(before.shaders) == len(after.shaders), "witness changed role count")
    changed = []
    for left, right in zip(before.shaders, after.shaders, strict=True):
        if compiled:
            need(replace(right, blob=left.blob) == left, "witness changed shader binding metadata")
            if left.blob != right.blob:
                changed.append(left.entry_point)
        else:
            need((left.shader_id, left.root_signature_id) == (right.shader_id, right.root_signature_id),
                 "witness changed source role binding")
            if left.generated != right.generated:
                need(replace(right.generated, hlsl=left.generated.hlsl) == left.generated,
                     "witness changed non-HLSL role fields")
                changed.append(left.generated.entry_point)
    need(changed == [entry], "witness must change exactly " + entry)


def check_white_scene(actual, white):
    need(replace(raster.read(white), layers=raster.read(actual).layers) == raster.read(actual),
         "white witness changed geometry, materials or projection windows")
    only_changed_role(raster.lower_program(actual), raster.lower_program(white), "RasterOutputCS")


def stage(folder, originals, white):
    folder.mkdir()
    candidate = compiler.emit_semantic_graph_text(white).encode()
    need(len(candidate) <= 1 << 20, "candidate source exceeds bounded staging extent")
    master, count = re.subn(rb'(?m)^  param production "start004\.nwgraph"$',
                            ('  param production "' + NAME + '"').encode(), originals[MASTER])
    need(count == 3 and len(master) <= 8192, "original master does not have exactly three substitutions")
    rows = {**{name: originals[name] for name in PEERS}, NAME: candidate, MASTER: master}
    need(len(rows) == 16 and sum(map(len, rows.values())) <= 1647594, "bounded staging inventory differs")
    for name, raw in rows.items():
        with (folder / name).open("xb") as stream:
            stream.write(raw)
    return folder / MASTER


def stage_current(folder, originals):
    """Copy the checked product with its real child name and unchanged master."""
    rows = current_sources(originals)
    need(len(rows) == 16 and sum(map(len, rows.values())) == 826302,
         "current product staging inventory differs")
    folder.mkdir()
    for name, raw in rows.items():
        with (folder / name).open("xb") as stream:
            stream.write(raw)
    return folder / MASTER


def neutral_documents():
    original = compiler.load_graph(NEUTRAL / "neutral.nwgraph")
    row = descriptor(original, "marker_material")
    need(row == dict(version=2, **{"pass": 1}, stage=0,
        clock=dict(numerator=3, denominator=2, samples_per_beat=30000), start_q16=-8192, end_q16=24576,
        windows=[dict(local_begin=0, local_end=40000, master_begin=0, cut_begin_q16=0, cut_end_q16=131072)]),
        "independent neutral source controls differ")
    baseline = deepcopy(original)
    baseline.settings.update(nw06_output_width="64", nw06_output_height="48")
    edited = deepcopy(baseline)
    row["end_q16"] = 139264
    store_track(edited, row, "marker_material")
    only_changed_role(raster.lower_program(baseline), raster.lower_program(edited), "RasterVS")
    return baseline, edited


def binding(roots, init, frame, generated, *, linked=False):
    ids = [i for i, shader in enumerate(generated, 1)
           if shader.entry_point == "RasterVS" and "ProjectionTranslationX" in shader.hlsl]
    need(len(ids) == 1, "expected one source-selected tracked vertex role")
    vs_id, = ids
    pipelines = [values(op) for op in init if op.opcode == "init.create_graphics_pipeline_state"
                 and values(op)[0] == vs_id]
    need(len(pipelines) == 1, "tracked vertex pipeline is missing or ambiguous")
    _, ps_id, root_id, *_ = pipelines[0]
    vs, ps = generated[vs_id - 1], generated[ps_id - 1]
    need("cbuffer RasterTime:register(b0){uint Tick;};" in vs.hlsl
         and "float2 uv1:TEXCOORD1;" in vs.hlsl
         and "float3(ProjectionTranslationX(Tick)," in vs.hlsl
         and "ProjectionTranslationX(tick)" not in vs.hlsl
         and "Buffer<uint> Image:register(t1);" in ps.hlsl and "uv=input.uv1;" in ps.hlsl
         and "wrapped=uv-floor(uv)" in ps.hlsl, "Tick/TEXCOORD1 material role binding differs")
    root = next(r for r in roots if r.root_signature_id == root_id)
    need([(b.usage, b.slot) for b in root.bindings if b.name == "time"] == [("cbv", 0)],
         "tracked vertex time root differs")
    cues = [(i, values(op)) for i, op in enumerate(frame) if op.opcode == "frame.select_cue"]
    if linked:
        need(len(cues) == 20, "full authenticated companion cue inventory differs")
    else:
        need(not cues, "direct package unexpectedly selects cues")
        cues = [(-1, None)]
    observed = []
    for j, (index, cue) in enumerate(cues):
        end = cues[j + 1][0] if j + 1 < len(cues) else len(frame)
        body = frame[index + 1:end]
        selected = [k for k, op in enumerate(body) if op.opcode == "frame.set_graphics_pipeline" and values(op) == (vs_id,)]
        expected = not linked or cue in [row[:3] for row in CUTS]
        need(bool(selected) == expected and len(selected) <= 1, "tracked vertex selected for the wrong cue")
        if not selected:
            continue
        at, = selected
        need(body[0].opcode == "frame.set_timeline" and values(body[0]) == (1, 0)
             and any(op.opcode == "frame.set_graphics_root_signature" and values(op) == (root_id,) for op in body[:at])
             and any(op.opcode == "frame.set_graphics_root_constants" and values(op) == (0, 1, 1) for op in body[:at]),
             "effective child Tick is not bound to the selected material")
        if linked:
            boundary = next(k for k, op in enumerate(body) if op.opcode == "frame.global_clock")
            need(boundary > at, "master clock restored before tracked draw")
            observed.append(cue)
    if linked:
        need(observed == [row[:3] for row in CUTS], "linked origins differ from authenticated cuts")
    return vs_id, ps_id


def direct_model(doc, actual):
    optimized = optimizer.optimize_graph(doc)
    materialized = optimized.materialize_document(apply_accepted_fusions=False)
    leaf = raster.lower_program(materialized)
    need(len(actual.shaders) == len(leaf.shaders), "ordinary package source role count differs")
    rows = [dict(shader_id=role.shader_id, entry_point=role.generated.entry_point, target=role.generated.target,
                 family=role.generated.family, hlsl_sha256=role.generated.hlsl_sha256, blob=record.blob,
                 measured_dxc_version=actual.capability.toolchain_dxc_version)
            for role, record in zip(leaf.shaders, actual.shaders, strict=True)]
    expected = raster.build_package(materialized, rows, (raster.read(doc).width, raster.read(doc).height),
                                    semantic_digest=optimized.ir_sha256(), allow_test_payloads=False)
    need(expected == actual and actual.flags == 1, "ordinary direct package differs from canonical source program")
    return leaf


def linked_model(doc, child, originals, actual, *, current=False):
    name = STOCK if current else NAME
    if current:
        expected = current_sources(originals)
        folder = Path(doc.source_name).parent
        need(Path(doc.source_name).name == MASTER and doc.source_text.encode("utf-8") == originals[MASTER],
             "current linked master differs from historical source")
        need({path.name for path in folder.iterdir()} == set(expected), "current staged source inventory differs")
        for peer, raw in expected.items():
            path = folder / peer
            need(path.is_file() and not path.is_symlink() and path.resolve().parent == folder.resolve(),
                 "current staged source is not an ordinary confined file")
            with path.open("rb") as stream:
                need(stream.read(len(raw) + 1) == raw, "current staged source differs: " + peer)
        expected_child = expected[STOCK]
    else:
        expected_child = compiler.emit_semantic_graph_text(child).encode()
    sources = []
    film = composition.read(doc, observe_source=sources.append)
    baseline = composition.read(parse(originals[MASTER], ROOT / "samples/candytron" / MASTER))
    need(film.score == baseline.score and film.end == film.score_end == 4712621
         and not film.titles and film.credit is None, "authenticated companion score or duration changed")
    need(len(sources) == 15 and {s.name for s in sources} == PEERS | {name}, "linked source closure differs")
    for source in sources:
        raw = expected_child if source.name == name else originals[source.name]
        need((source.size, source.sha256) == (len(raw), sha(raw)),
             "linked peer differs from authenticated source")
    need(tuple(c for c in film.clips if c.node not in TARGETS) == tuple(c for c in baseline.clips if c.node not in TARGETS)
         and [(c.start, c.end, c.local_start) for c in film.clips if c.node in TARGETS] == [r[:3] for r in CUTS],
         "companion changed unrelated clips or selected origins")
    atlas = whole.overlay_atlas(film, FHD)
    lowered = whole.lower_program(doc, film, atlas, FHD)
    resources, params, init, frame, selected, generated, _ = lowered
    roots = whole.program_roots(selected)
    root_ids = whole.shader_root_ids(init)
    need((actual.resources, actual.parameters, actual.initialization, actual.frame, actual.root_signatures,
          actual.audio_song, actual.flags) == (list(resources), list(params), list(init), list(frame), roots,
                                             film.score, 1 | nwp.AUDIO_EXTENSION_FLAG),
         "linked package resources, roots, clock, score or instructions differ")
    need(len(actual.shaders) == len(generated), "linked package role inventory differs")
    for i, (role, record) in enumerate(zip(generated, actual.shaders, strict=True), 1):
        need(record == nwp.ShaderRecord(i, role.entry_point, role.target, record.blob, root_ids[i],
                                       role.family, *role.thread_group), "linked source role binding differs")
    keys = [(s.hlsl_sha256, s.entry_point, s.target) for s in generated]
    fingerprint = dict(graph=doc.semantic_identity().digest, dxil=actual.capability.toolchain_dxc_version,
                       optimization="O2", scenes=[c.sources for c in film.clips], shaders=keys,
                       overlay_sha256=sha(atlas), score_sha256=sha(film.score))
    need(actual.capability.compiler_fingerprint == "sha256:v1:" + sha(nwp.canonical_json_bytes(fingerprint)),
         "linked source fingerprint differs")
    ids = binding(roots, init, frame, generated, linked=True)
    direct = raster.lower_program(child)
    need(generated[ids[0] - 1].hlsl == next(r.generated.hlsl for r in direct.shaders
         if "ProjectionTranslationX" in r.generated.hlsl), "linking changed tracked vertex source")
    rows = raster_program_rows(doc, film, actual, lowered)
    return generated, ids, {row["slot"]: "shader-" + str(row["ordinal"]) for row in rows}, rows


def spatial_roles(actual, rows=None):
    """Select the source-checked bank's complete filter/output suffix."""
    proof = nwp_raster.parse_ownership(actual)
    banks = [bank for bank in proof.banks
             if any(actual.shaders[slot - 1].family == nwp_raster.SPATIAL for slot in bank.shaders)]
    need(len(banks) == 1, "current source must own exactly one spatial bank")
    bank, = banks
    ids = tuple(values(op)[-1] for op in bank.body if op.opcode == "frame.dispatch")
    need(tuple(actual.shaders[slot - 1].entry_point for slot in ids) ==
         ("RasterSpatialSeedCS", *("RasterSpatialTapCS",) * 5, "RasterOutputCS")
         and set(ids) <= bank.shaders, "current spatial source role order or ownership differs")
    scratch = [resource for resource in actual.resources
               if resource.resource_id in bank.resources and resource.pass_family == nwp_raster.SPATIAL]
    need(len(scratch) == 2 and all((r.width, r.height, r.format) == (128, 64, nwp_raster.RGBA8)
                                 for r in scratch), "current source spatial scratch differs")
    expected_ids = tuple(range(28, 35)) if rows is None else tuple(range(56, 63))
    need(ids == expected_ids, "current source spatial role trace differs")
    if rows is not None:
        expected = [[ordinal, LIVE_CHILD_SHA256] for ordinal in (1, 7, 10)]
        need(all(rows[slot - 1]["slot"] == slot and rows[slot - 1]["occurrences"] == expected
                 for slot in bank.shaders), "current spatial bank source occurrences differ")
        need([rows[slot - 1]["ordinal"] for slot in ids] == list(range(29, 36)),
             "current linked spatial source ordinals differ")
    return ids


def unchanged_source_roles(before, after, baseline, actual, new_ids, count):
    """Compare ordinary DXIL for every exact source key retained from v2."""
    need(len(before) == len(baseline.shaders) and len(after) == len(actual.shaders),
         "source correspondence role inventory differs")
    key = lambda shader: (shader.hlsl_sha256, shader.entry_point, shader.target)
    reference = {}
    for shader, record in zip(before, baseline.shaders, strict=True):
        previous = reference.setdefault(key(shader), record.blob)
        require_role_bytes(previous, record.blob)
    common = tuple(slot for slot, shader in enumerate(after, 1) if key(shader) in reference)
    need(len(common) == count and tuple(slot for slot in range(1, len(after) + 1)
                                       if slot not in common) == tuple(new_ids),
         "current source correspondence changed an unapproved role")
    for slot in common:
        require_role_bytes(reference[key(after[slot - 1])], actual.shaders[slot - 1].blob)
    return common


def reject_compiled_donor(actual, target, donor, verify, *, allow_dev=False):
    """Admit an ordinary wrong-body package, then use the positive comparator."""
    records = list(actual.shaders)
    need(records[target - 1].blob != records[donor - 1].blob, "compiled donor did not change role bytes")
    records[target - 1] = replace(records[target - 1], blob=records[donor - 1].blob)
    stale = nwp.decode_package(nwp.encode_package(replace(actual, shaders=records)), allow_dev=allow_dev)
    try:
        verify(stale)
    except ValueError as exc:
        need("source-selected material role bytes differ" in str(exc), "compiled donor failed an unrelated predicate")
    else:
        raise ValueError("start004 projection: structurally valid foreign source role was admitted")
    return dict(target_slot=target, donor_slot=donor, structural_admission=True, source_replay_rejected=True,
                actual_sha256=sha(stale.shaders[target - 1].blob), expected_sha256=sha(actual.shaders[target - 1].blob))


def observed_dxc(observer, phase, *, role, unit):
    """Use the original command and deadline; observe a closed child identity."""
    def run(args, **kwargs):
        with progress.span(observer, phase, role=role, unit=unit):
            return host.command(args, observer=observer, **kwargs)
    return run


def dxc_kwargs(observer, phase, *, role, unit):
    return {} if observer is None else {
        "run": observed_dxc(observer, phase, role=role, unit=unit)}


def dxc_replay_kwargs(observer, compile_phase, dump_phase, *, role, unit):
    return {} if observer is None else {
        "run": observed_dxc(observer, compile_phase, role=role, unit=unit),
        "dump_run": observed_dxc(observer, dump_phase, role=role, unit=unit)}


def compile_windows_source(shader, stem, folder, dxc, *, measurement=None, run=None):
    folder.mkdir()
    source, expected = folder / (stem + ".hlsl"), folder / (stem + ".dxil")
    source.write_text(shader.hlsl, encoding="utf-8")
    started = time.monotonic_ns()
    (run or host.command)([dxc, "-T", shader.target, "-E", shader.entry_point, "-HV", "2021", "-O2",
                  "-Qstrip_reflect", "-Qstrip_debug", "-Fo", expected.name, source.name],
                 cwd=folder, log=folder / "compile.log")
    if measurement is not None:
        measurement["dxc_compile_wall_ms"] = (time.monotonic_ns() - started) / 1_000_000
    return expected.read_bytes()


def require_role_bytes(expected, actual):
    need(expected == actual, "Windows source-selected material role bytes differ")


def dumped_role(shader, blob, folder, dxc, *, run=None):
    from raster_shader_verify import layout, program

    actual = folder / "actual.dxil"
    actual.write_bytes(blob)
    _, digest = layout(blob, shader.target)
    (run or host.command)([dxc, "-dumpbin", actual], cwd=folder, log=folder / "dump.txt")
    dump = (folder / "dump.txt").read_bytes().replace(b"\r\n", b"\n").split(b"\n", 1)[1]
    return program(dump, "windows", digest, entry=shader.entry_point, target=shader.target,
                   group=shader.thread_group, family=shader.family)


def windows_role(shader, blob, stem, folder, dxc, *, run=None, dump_run=None):
    """Same pinned Windows compiler, fresh source replay; no Linux tool setup."""
    expected = compile_windows_source(shader, stem, folder, dxc, run=run)
    (folder / "actual.dxil").write_bytes(blob)
    require_role_bytes(expected, blob)
    ir = dumped_role(shader, blob, folder, dxc, run=run if dump_run is None else dump_run)
    return dict(hlsl_sha256=shader.hlsl_sha256, windows_dxil_sha256=sha(blob), checked_ir_sha256=sha(ir),
                entry=shader.entry_point, target=shader.target)


def bounded_output_latch(instructions, text):
    """Check the pinned compiler's actual single-block rolled lookup (not dead SSA)."""
    blocks = {"": []}
    block = ""
    for line in instructions.splitlines():
        # DXC prints unnamed basic blocks as comments in the LLVM disassembly.
        label = re.match(r"^; <label>:(\d+)\s*;|^([A-Za-z_.$][-A-Za-z_.$0-9]*):", line)
        if label:
            block = next(value for value in label.groups() if value is not None)
            need(block not in blocks, "output shader repeats a basic block")
            blocks[block] = []
        elif line.strip() and not line.startswith(";"):
            blocks[block].append(line.split(";", 1)[0].strip())

    # Reject anything outside this closed branch/return control-flow shape.
    edges = []
    for name, body in blocks.items():
        need(bool(body) and re.match(r"^(?:br\b|ret void$)", body[-1]) is not None,
             "output shader has an unexpected block terminator")
        for target in re.findall(r"label %([-A-Za-z_.$0-9]+)", body[-1]):
            need(target in blocks, "output shader jumps to an undefined block")
            edges.append((name, target))
    order = {name: n for n, name in enumerate(blocks)}
    backward = [(a, b) for a, b in edges if order[a] >= order[b]]
    need(len(backward) == 1 and backward[0][0] == backward[0][1] and bool(backward[0][0]),
         "output shader does not have one self-loop latch")
    latch, _ = backward[0]
    need(sum("!llvm.loop " in row for body in blocks.values() for row in body) == 1,
         "output shader has missing or repeated loop attachment")
    br = re.fullmatch(r"br i1 (%\d+), label %([-A-Za-z_.$0-9]+), label %([-A-Za-z_.$0-9]+), !llvm\.loop (!\d+)",
                      blocks[latch][-1])
    need(br is not None and br[2] == latch and br[3] != latch,
         "output shader latch does not attach loop metadata to the true backedge")
    inputs = [a for a, b in edges if b == latch and a != latch]
    need(len(inputs) == 1 and bool(inputs[0]), "output shader lacks one explicit loop preheader")

    defs = {}
    for row in blocks[latch][:-1]:
        match = re.fullmatch(r"(%\d+) = (.+)", row)
        if match:
            need(match[1] not in defs, "output shader repeats a latch SSA definition")
            defs[match[1]] = match[2]
    conjunction = re.fullmatch(r"and i1 (%\d+), (%\d+)", defs.get(br[1], ""))
    predicate_ids = [br[1]] if conjunction is None else list(conjunction.groups())
    matches = [re.fullmatch(r"icmp ult i32 (%\d+), 12", defs.get(pred, "")) for pred in predicate_ids]
    counted = [m[1] for m in matches if m is not None]
    need(len(counted) == 1, "output shader backedge is not gated by its twelve-probe counter")
    inc, = counted
    counter = re.fullmatch(r"add(?: nuw)?(?: nsw)? i32 (%\d+), 1", defs.get(inc, ""))
    need(counter is not None, "output shader latch counter does not increment by one")
    phi = re.fullmatch(r"phi i32 \[ (0|%\d+), %([-A-Za-z_.$0-9]+) \], \[ (0|%\d+), %([-A-Za-z_.$0-9]+) \]",
                       defs.get(counter[1], ""))
    need(phi is not None and {(phi[1], phi[2]), (phi[3], phi[4])} == {("0", inputs[0]), (inc, latch)},
         "output shader counter does not start at zero and recur on this latch")

    # The unroll-disable option must belong to this loop ID, not another loop
    # or an unused metadata node. Check both the self reference and option.
    loop = re.findall(r"^" + re.escape(br[4]) + r" = distinct !\{([^\n{}]+)\}$", text, re.M)
    refs = loop[0].split(", ") if len(loop) == 1 else []
    need(len(refs) >= 2 and refs[0] == br[4] and len(refs) == len(set(refs))
         and all(re.fullmatch(r"!\d+", ref) for ref in refs), "output shader loop metadata is unresolved")
    options = [re.findall(r"^" + re.escape(ref) + r" = !\{([^\n{}]+)\}$", text, re.M) for ref in refs[1:]]
    need(all(len(option) == 1 for option in options)
         and sum(option == ['!"llvm.loop.unroll.disable"'] for option in options) == 1,
         "output shader backedge is missing its attached unroll-disable metadata")


def output_ir(ir, layer=None):
    """Check the closed role, resource surface and compiler-selected lookup shape."""
    text = ir.decode("ascii")
    bindings, sep, body = text.partition("; Resource Bindings:\n")
    resource_table, end, _ = body.partition('\ntarget datalayout = ')
    rows = [tuple(row.split()[-2:]) for row in resource_table.splitlines()
            if re.fullmatch(r";\s*[A-Za-z_][A-Za-z_0-9]*\s+.+\s+\d+", row)
            and "HLSL Bind" not in row]
    need(bool(bindings and sep and end) and rows == [("cb0", "1"), ("t0", "1"), ("u0", "1")],
         "output shader resource bindings differ")
    entry = re.findall(r"^define void @RasterOutputCS\(\) \{\n(.*?)^\}$", text, re.M | re.S)
    need(len(entry) == 1, "output shader entry extent differs")
    instructions = entry[0]
    stores = [row for row in instructions.splitlines() if re.search(r"\bcall void @dx\.op\.bufferStore", row)]
    loads = [row for row in instructions.splitlines() if re.search(r"\bcall .+ @dx\.op\.textureLoad", row)]
    need(len(stores) == len(loads) == 1 and ", i32 1065353216, i8 15)" in stores[0],
         "output shader no longer has one load and one opaque four-channel store")
    metrics = dict(static_branches=len(re.findall(r"^\s*br\b", instructions, re.M)),
                   static_ir_instructions=len(re.findall(r"^  [^\n;]+", instructions, re.M)))
    if layer is None:
        need("@nwSLTicks0" not in text and "@nwSLPacked0" not in text,
             "tree reference unexpectedly has a lookup table")
        return metrics
    count = len(layer.ticks)
    need(layer.interpolation == "step" and 2049 <= count <= 4096,
         "unexpected actual-color output track")
    packed = []
    for tick in layer.ticks:
        r, g, b = layer.codes(tick)
        packed.append(r | (g << 8) | (b << 16))
    globals_found = re.findall(r"^@[^\n]*", text, re.M)
    need(len(globals_found) == 2 and not re.search(
         r"\b(?:alloca|addrspacecast|atomicrmw|cmpxchg)\b|\bstore\s+[^;]", instructions),
         "output shader has unexpected global, private or shared writable storage")
    for name, expected in (("nwSLTicks0", layer.ticks), ("nwSLPacked0", packed)):
        pair = re.findall(rf"^@{name} = internal (?:unnamed_addr )?constant \[{count} x i32\] "
                          r"\[([^\n]*)\](?:, align 4)?$", text, re.M)
        values = tuple(f"i32 {v}" for v in expected)
        need(len(pair) == 1 and tuple(pair[0].split(", ")) == values,
             "output shader constants differ from authored " + name)
        uses = re.findall(rf"^  (%\d+) = getelementptr inbounds \[{count} x i32\], "
                          rf"\[{count} x i32\]\* @{name}, i32 0, i32 %\d+$", instructions, re.M)
        need(len(uses) == 1 and len(re.findall(r"^  %\d+ = load i32, i32\* " + re.escape(uses[0])
                                             + r"(?:,|$)", instructions, re.M)) == 1,
             "output shader lacks an indexed read of " + name)
    bounded_output_latch(instructions, text)
    return dict(metrics, table_keys=count, table_bytes=8 * count, max_probes=12)


def windows_output_role(shader, record, shader_id, scene, folder, dxc, *, observer=None, role=None):
    """Bind the ordinary-package output to exact fresh pinned-source replay."""
    from film_screen_layers_hlsl import shader_source

    need(record.shader_id == shader_id and record.entry_point == shader.entry_point == "RasterOutputCS"
         and record.target == shader.target == "cs_6_0" and shader.thread_group == (8, 8, 1),
         "actual-color output role identity differs")
    compact_timing = {}
    replay = compile_windows_source(shader, "compact", folder, dxc, measurement=compact_timing,
                                    **dxc_kwargs(observer, "dxc-compact-compile", role=role, unit=shader_id))
    (folder / "actual.dxil").write_bytes(record.blob)
    need(replay == record.blob, "ordinary actual-color output differs from pinned source replay")
    current = dumped_role(shader, record.blob, folder, dxc,
                          **dxc_kwargs(observer, "dxc-compact-dump", role=role, unit=shader_id))
    layer, = scene.layers
    compact = output_ir(current, layer)
    w, h = scene.viewport[-2:]
    selected = shader_source(scene.layers, w, h, raster_step_tables=True)
    legacy = shader_source(scene.layers, w, h)
    need(selected != legacy and shader.hlsl.count(selected) == 1,
         "actual-color source does not use one indexed output layer")
    before = replace(shader, hlsl=shader.hlsl.replace(selected, legacy, 1))
    before_dir = folder / "tree-reference"
    tree_timing = {}
    before_blob = compile_windows_source(before, "tree", before_dir, dxc, measurement=tree_timing,
                                         **dxc_kwargs(observer, "dxc-tree-compile", role=role, unit=shader_id))
    before_ir = dumped_role(before, before_blob, before_dir, dxc,
                            **dxc_kwargs(observer, "dxc-tree-dump", role=role, unit=shader_id))
    tree = output_ir(before_ir)

    def measured(metrics, source, blob, ir):
        return dict(metrics, hlsl_sha256=source.hlsl_sha256, windows_dxil_sha256=sha(blob),
                    checked_ir_sha256=sha(ir), dxil_bytes=len(blob))

    return dict(shader_id=shader_id, entry_point=shader.entry_point, target=shader.target,
                compact=measured(compact | compact_timing, shader, record.blob, current),
                tree_reference=measured(tree | tree_timing, before, before_blob, before_ir))


def source_role_negatives(doc, originals, expected_hlsl):
    controls, shaders = [], []
    for name in ("whole-period", "clock"):
        changed = deepcopy(doc)
        row = descriptor(changed)
        if name == "whole-period":
            row["start_q16"] += 65536
            row["end_q16"] += 65536
        else:
            row["clock"]["numerator"] = 149
            first = lambda beat: (((beat * 20045 + 65535) // 65536) * 160 + 148) // 149
            for window in row["windows"]:
                begin, end = first(window["cut_begin_q16"]), first(window["cut_end_q16"])
                window.update(master_begin=begin, local_end=window["local_begin"] + end - begin)
        store_track(changed, row)
        mutated = next(r.generated for r in raster.lower_program(changed).shaders
                       if "ProjectionTranslationX" in r.generated.hlsl)
        need(mutated.hlsl != expected_hlsl, "source mutation did not change tracked role")
        try:
            check_source(changed, originals)
        except ValueError as exc:
            need("projection clock, sign, endpoints or windows" in str(exc), "mutation failed an unrelated predicate")
        else:
            raise ValueError("start004 projection: wrong " + name + " source was admitted")
        controls.append(dict(mutation=name, rejected=True, hlsl_sha256=mutated.hlsl_sha256))
        shaders.append((name, mutated))
    return controls, shaders


def reject_role_mutation(expected, mutated):
    try:
        require_role_bytes(expected, mutated)
    except ValueError as exc:
        need("source-selected material role bytes differ" in str(exc), "role mutation failed an unrelated predicate")
    else:
        raise ValueError("start004 projection: wrong compiled material role was admitted")


def compare_bytes(actual, expected, *, equal, label):
    need(actual.stat().st_size == expected.stat().st_size, label + " capture extents differ")
    offset = 0
    with actual.open("rb") as left, expected.open("rb") as right:
        while True:
            a, b = left.read(1 << 20), right.read(1 << 20)
            if a != b:
                first = offset + next(i for i, pair in enumerate(zip(a, b)) if pair[0] != pair[1])
                need(not equal, label + " bytes differ at " + str(first))
                return first
            if not a:
                break
            offset += len(a)
    need(equal, label + " missing material motion (identical bytes)")
    return None


def neutral_pixels(path, edited):
    raw = path.read_bytes()
    need(len(raw) == SMALL[0] * SMALL[1] * 16, "neutral frame extent differs")
    wanted = (192, 0, 0) if edited else (0, 0, 96)
    count = 0
    for i, rgba in enumerate(struct.iter_unpack("<4f", raw)):
        rgb = rgba[:3]
        if any(rgb):
            need(all(abs(value - code / 255) <= 2 ** -20 for value, code in zip(rgb, wanted)),
                 "neutral authored endpoint color differs at pixel " + str(i))
            count += 1
        x, y = i % SMALL[0], i // SMALL[0]
        if 28 <= x < 36 and 20 <= y < 28:
            need(any(rgb), "neutral plate center was not rendered")
    need(count >= 64, "neutral plate is empty")
    return dict(expected_rgb8=list(wanted), checked_plate_pixels=count)


def collect(reader, packages, folder, receipt, deadline, *, observer=None):
    need(set(packages) == set(ROLES) and sum(map(len, ROLES.values())) == FRAME_LIMIT,
         "finite native session inventory differs")
    paths = {}
    receipt.setdefault("comparisons", [])
    receipt.setdefault("negative_controls", [])
    for role, ticks in ROLES.items():
        ordinal = 0
        def observed(tick, path, elapsed, stats):
            nonlocal ordinal
            at = ordinal
            need(at < len(ticks) and tick == ticks[at], role + " capture tick or ordinal differs")
            ordinal += 1
            extent = SMALL if role.startswith("neutral") else FHD
            data = capture.scan_frame(path, width=extent[0], height=extent[1])
            need(data["nonblack_pixels"] > 0, role + " frame is black")
            def compare(reference, equal, label):
                receipt["first_pending"] = (path, reference)
                first = compare_bytes(path, reference, equal=equal, label=label)
                receipt["comparisons"].append(dict(role=role, ordinal=at, tick=tick, predicate=label,
                    equal=equal, first_difference=first, bytes=data["bytes"], reference_sha256=capture.filehash(reference)))
            if role in ("direct", "disabled"):
                if at % 2:
                    label = role + " occurrence " + str(at // 2)
                    compare(paths[role, at - 1], role == "disabled", label)
                    if role == "direct":
                        # Substitute the first actual observed bytes at both ordinals.
                        try:
                            compare_bytes(paths[role, at - 1], paths[role, at - 1], equal=False, label=label)
                        except ValueError as exc:
                            need("missing material motion" in str(exc), "stale-Tick control failed an unrelated predicate")
                        else:
                            raise ValueError("start004 projection: frozen Tick was accepted")
                        receipt["negative_controls"].append(dict(mutation="frozen-Tick", occurrence=at // 2, rejected=True))
                if role == "disabled":
                    compare(paths["direct", at], False, "dynamic versus disabled")
            elif role == "linked":
                compare(paths["direct", at if at < 6 else 0], True, "direct versus linked")
                if at == 6:
                    compare(paths["linked", 0], True, "backward repeat")
                elif at == 0:
                    # The stock reader names by tick. Keep the first bytes before
                    # the last command can overwrite that filename.
                    retained = path.with_name("first-linked.rgba32f")
                    path.rename(retained)
                    path = retained
                    receipt["first_pending"] = (path, paths["direct", 0])
            elif role.startswith("neutral"):
                data.update(neutral_pixels(path, role == "neutral-edited"))
                if role == "neutral-edited":
                    compare(paths["neutral", 0], False, "neutral endpoint edit")
            elif role == "actual-color":
                compare(paths["direct", 0], False, "actual color versus white (v3/v2 cross-version sanity)")
            elif role == "actual-color-linked":
                compare(paths["actual-color", 0], True, "actual-color direct versus current linked")
            paths[role, at] = path
            if role == "direct" and at == 0:
                receipt["eligibility"] = dict(package_sha256=host.digest(packages[role]),
                    observer="PackagePlayer.readbackPresentedOutput", stats=stats,
                    checked_before_next_render=True, **data)
            return {**data, "path": str(path.relative_to(folder)), "ordinal": at}
        receipt["phase"] = "capture " + role
        with progress.span(observer, "capture-role", role=role, deadline=deadline):
            capture._capture_session(reader, packages[role], ticks, folder / role, receipt, observed,
                frame_limit=FRAME_LIMIT, extent=SMALL if role.startswith("neutral") else FHD,
                deadline=deadline, offline_frame_wait_ms=FENCE_MS, observation_role=role, observation_roles=ROLES,
                **({} if observer is None else {"observer": observer}))
        need(ordinal == len(ticks), role + " incomplete session capture count")
    need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAME_LIMIT, "incomplete 23-frame witness")


@contextmanager
def measurement_window(budget, name, stock_deadline, observer):
    with window(budget, name, stock_deadline, observer, host, progress) as deadline:
        yield deadline


def run(args, receipt, *, observer=None):
    need(sys.platform == "win32", "requires actual Windows D3D12 execution")
    started = time.monotonic()
    stock_deadline = started + WORK_SECONDS
    budget = (PhaseBudget(started, WORK_SECONDS, clock=time.monotonic)
              if (getattr(args, "measurement_phase_budgets", False) or
                  getattr(args, "phase_budgets", False) or getattr(args, "qualification_phase_budgets", False)) else None)
    if getattr(args, "phase_budgets", False) or getattr(args, "qualification_phase_budgets", False):
        args._phase_budget = budget
    if observer is not None:
        observer.begin_work(started, budget.deadline if budget is not None else stock_deadline,
                            native_fence_ms=FENCE_MS)
    old_deadline, host._command_deadline = host._command_deadline, stock_deadline
    try:
        with measurement_window(budget, "measurement-prepare", stock_deadline, observer) as deadline:
            with progress.span(observer, "reader-eligibility", deadline=deadline):
                revision, tree = host.git(ROOT, "rev-parse", "HEAD"), host.git(ROOT, "rev-parse", "HEAD^{tree}")
                need(args.revision == revision, "requested revision differs from checkout")
                need(not host.git(ROOT, "diff", "--name-only", "HEAD", "--", "tools", "src", "samples/candytron",
                                  "fixtures/whole_film/candytron-start004-raster", "fixtures/whole_film/projection-translation",
                                  "fixtures/nw06/raster-lighting/source-room-linked.nwgraph",
                                  "fixtures/nw06/raster-spatial/source-filter.nwgraph"),
                     "worktree differs from the qualified source")
                if getattr(args, "phase_budgets", False):
                    from nw55_parallel import transferred_reader
                    reader, info = transferred_reader(args.reader_receipt, revision, tree, args.dxc)
                    receipt["producer_adapter"] = info.get("producer_adapter")
                    receipt["reader_bundle_sha256"] = os.environ["NW55_READER_DIGEST"]
                else:
                    reader, info = eligible_reader(args.reader_receipt, revision, tree, args.dxc)
                receipt.update(revision=revision, tree=tree, reader_sha256=host.digest(reader), dxc_sha256=host.digest(args.dxc),
                               shared_reader_receipt_sha256=host.digest(args.reader_receipt), shared_raster_status=info["status"])
                if "adapter" in info:
                    receipt["adapter"] = info["adapter"]
            receipt["phase"] = "authenticated source and white witness"
            with progress.span(observer, "source-authority", deadline=deadline):
                originals = authenticated_sources()
                current = current_sources(originals)
                actual = parse(current[STOCK], ROOT / "samples/candytron" / STOCK)
                legacy = parse(legacy_source(), LEGACY_REFERENCE)
                receipt["current_source_sha256"] = {name: sha(raw) for name, raw in current.items()}
                receipt["independent_selected_x_q16"] = check_source(actual, originals)
                need(check_source(legacy, originals) == receipt["independent_selected_x_q16"],
                     "legacy and current material clocks differ")
                receipt["source_authorities"] = dict(historical_commit=SOURCE_COMMIT, historical_tree=SOURCE_TREE,
                    historical_sdf_sha256=sha(originals[STOCK]), legacy_v2_sha256=LEGACY_CHILD_SHA256,
                    small_v3_sha256=LIVE_REFERENCE_SHA256, current_v3_sha256=LIVE_CHILD_SHA256)
                receipt["actual_color"] = dict(direct_tick=DIRECT[0], linked_tick=LINKED[0], rgb8=[248, 248, 249],
                                              rgb8_meaning="inherited late source multiplier after the v3 filter")
                white = white_scene(legacy)
                check_white_scene(legacy, white)
                disabled = deepcopy(white)
                del disabled.nodes["text_material"].params[projection.FIELD]
                neutral, edited = neutral_documents()
            with progress.span(observer, "source-staging", deadline=deadline):
                source_dir = args.out / "source"
                source_dir.mkdir()
                sources = {}
                for role, doc in (("legacy-color", legacy), ("direct", white), ("disabled", disabled),
                                  ("neutral", neutral), ("neutral-edited", edited)):
                    path = source_dir / (role + ".nwgraph")
                    path.write_text(compiler.emit_semantic_graph_text(doc), encoding="utf-8")
                    sources[role] = path
                sources["linked"] = stage(source_dir / "linked", originals, white)
                sources["legacy-color-linked"] = stage(source_dir / "legacy-color-linked", originals, legacy)
                sources["actual-color"] = source_dir / "actual-color.nwgraph"
                sources["actual-color"].write_bytes(current[STOCK])
                sources["actual-color-linked"] = stage_current(source_dir / "actual-color-linked", originals)
                receipt["source_sha256"] = {role: host.digest(path) for role, path in sources.items()}
            packages, models, leaves = {}, {}, {}
            for role, source in sources.items():
                receipt["phase"] = "ordinary compile " + role
                with progress.span(observer, "package-build", role=role, deadline=deadline):
                    output = args.out / (role + ".nwp")
                    with progress.span(observer, "package-compile", role=role, deadline=deadline):
                        host.command([sys.executable, ROOT / "tools/nodewerkc.py", "compile-package", source, output,
                                      "--dxc", args.dxc, "--report", args.out / (role + "-compile.json"),
                                      "--cache-dir", args.out / "shader-cache"], cwd=ROOT, log=args.out / (role + "-compile.log"),
                                     **({} if observer is None else {"observer": observer}))
                    with progress.span(observer, "package-verify", role=role, deadline=deadline):
                        packages[role] = output
                        models[role] = nwp.decode_package(output.read_bytes(), allow_dev=False)
                        if role not in ("linked", "legacy-color-linked", "actual-color-linked"):
                            leaves[role] = direct_model(actual if role == "actual-color" else compiler.load_graph(source), models[role])
        with measurement_window(budget, "measurement-verify", stock_deadline, observer) as deadline:
            with progress.span(observer, "shader-inspection", deadline=deadline):
                only_changed_role(models["legacy-color"], models["direct"], "RasterOutputCS", compiled=True)
                only_changed_role(models["direct"], models["disabled"], "RasterVS", compiled=True)
                only_changed_role(models["neutral"], models["neutral-edited"], "RasterVS", compiled=True)
                receipt["package_sha256"] = {role: host.digest(path) for role, path in packages.items()}
            receipt["phase"] = "Windows generated material role inspection"
            with progress.span(observer, "shader-inspection", deadline=deadline):
                generated = tuple(r.generated for r in leaves["direct"].shaders)
                direct_ids = binding(leaves["direct"].roots, leaves["direct"].initialization,
                                     leaves["direct"].frame_body, generated)
                linked, linked_ids, linked_stems, _ = linked_model(compiler.load_graph(sources["linked"]), white,
                                                                  originals, models["linked"])
                legacy_linked, legacy_ids, _, _ = linked_model(compiler.load_graph(sources["legacy-color-linked"]), legacy,
                                                               originals, models["legacy-color-linked"])
                current_linked, current_ids, current_stems, current_rows = linked_model(
                    compiler.load_graph(sources["actual-color-linked"]), actual,
                    originals, models["actual-color-linked"], current=True)
                need(current_ids == linked_ids, "actual-color linking changed material role selection")
                need(legacy_ids == linked_ids, "legacy-color linking changed material role selection")
                changed = [(left, right) for left, right in zip(legacy_linked, linked, strict=True) if left != right]
                need(len(changed) == 1 and changed[0][0].entry_point == "RasterOutputCS"
                     and replace(changed[0][1], hlsl=changed[0][0].hlsl) == changed[0][0],
                     "actual-color linking changed a source role other than RasterOutputCS")
                only_changed_role(models["legacy-color-linked"], models["linked"], "RasterOutputCS", compiled=True)
            receipt["phase"] = "Windows generated output role inspection"
            receipt["windows_output_roles"] = {}
            scene = raster.read(legacy)
            for role, source, shader_id in (
                    ("legacy-color", tuple(r.generated for r in leaves["legacy-color"].shaders), 28),
                    ("legacy-color-linked", legacy_linked, 56)):
                with progress.span(observer, "dxc-output-role", role=role, unit=shader_id, deadline=deadline):
                    receipt["windows_output_roles"][role] = windows_output_role(
                        source[shader_id - 1], models[role].shaders[shader_id - 1], shader_id, scene,
                        args.out / (role + "-output-role-" + str(shader_id)), args.dxc,
                        **({} if observer is None else {"observer": observer, "role": role}))
            receipt["phase"] = "Windows generated material role inspection"
            with progress.span(observer, "source-negatives", deadline=deadline):
                negatives, mutations = source_role_negatives(legacy, originals, generated[direct_ids[0] - 1].hlsl)
                receipt["negative_controls"] = negatives
            receipt["windows_roles"] = []
            for role, shaders, ids, stems in (("direct", generated, direct_ids, {i: "raster-" + str(i) for i in direct_ids}),
                                             ("linked", linked, linked_ids, linked_stems)):
                for i in ids:
                    with progress.span(observer, "dxc-material-replay", role=role, unit=i, deadline=deadline):
                        result = windows_role(shaders[i - 1], models[role].shaders[i - 1].blob, stems[i],
                                              args.out / (role + "-role-" + str(i)), args.dxc,
                                              **dxc_replay_kwargs(observer, "dxc-material-compile", "dxc-material-dump",
                                                                  role=role, unit=i))
                        receipt["windows_roles"].append(dict(role=role, shader_id=i, **result))
            tracked = models["direct"].shaders[direct_ids[0] - 1].blob
            for control, (name, shader) in zip(negatives, mutations, strict=True):
                with progress.span(observer, "dxc-negative-replay", role="direct", deadline=deadline):
                    operation = {"whole-period": "dxc-negative-period-compile",
                                 "clock": "dxc-negative-clock-compile"}.get(name, "dxc-negative-compile")
                    mutated = compile_windows_source(shader, "raster-" + str(direct_ids[0]), args.out / ("negative-" + name),
                                                     args.dxc, **dxc_kwargs(observer, operation, role="direct", unit=direct_ids[0]))
                    reject_role_mutation(tracked, mutated)
                    control.update(windows_dxil_sha256=sha(mutated), compiled_role_rejected=True)
            # Select the actual pass-0 role independently of its bytes, then use
            # exactly the comparator used for the replayed tracked Windows role.
            with progress.span(observer, "source-negatives", role="direct", deadline=deadline):
                static_id = next(i for i, shader in enumerate(generated, 1)
                                 if shader.entry_point == "RasterVS" and "ProjectionTranslationX" not in shader.hlsl)
                static = models["direct"].shaders[static_id - 1].blob
                reject_role_mutation(tracked, static)
                receipt["negative_controls"].append(dict(mutation="source-role", rejected=True,
                                                        actual_sha256=sha(static), expected_sha256=sha(tracked)))
            receipt["phase"] = "current v3 source correspondence and Windows spatial role replay"
            receipt["unchanged_source_roles"] = {}
            receipt["windows_spatial_roles"] = []
            for before, role, previous, shaders, rows, stems, count, vs, static in (
                    ("legacy-color", "actual-color", tuple(r.generated for r in leaves["legacy-color"].shaders),
                     tuple(r.generated for r in leaves["actual-color"].shaders), None,
                     {i: "raster-" + str(i) for i in range(1, len(models["actual-color"].shaders) + 1)}, 27, 26, 24),
                    ("legacy-color-linked", "actual-color-linked", legacy_linked, current_linked,
                     current_rows, current_stems, 104, 54, 52)):
                with progress.span(observer, "source-correspondence", role=role, deadline=deadline):
                    model = models[role]
                    ids = spatial_roles(model, rows)
                    def verify_common(candidate):
                        return unchanged_source_roles(previous, shaders, models[before], candidate, ids, count)
                    common = verify_common(model)
                    receipt["unchanged_source_roles"][role] = dict(reference=before, compared_roles=len(common),
                                                                   new_role_slots=list(ids))
                    receipt["negative_controls"].append(dict(mutation="current-unchanged-source-role", role=role,
                        **reject_compiled_donor(model, vs, static, verify_common)))
                replayed = {}
                for slot in ids:
                    with progress.span(observer, "dxc-spatial-replay", role=role, unit=slot, deadline=deadline):
                        result = windows_role(shaders[slot - 1], model.shaders[slot - 1].blob, stems[slot],
                                              args.out / (role + "-spatial-role-" + str(slot)), args.dxc,
                                              **dxc_replay_kwargs(observer, "dxc-spatial-compile", "dxc-spatial-dump",
                                                                  role=role, unit=slot))
                        replayed[slot] = model.shaders[slot - 1].blob
                        receipt["windows_spatial_roles"].append(dict(role=role, shader_id=slot, stem=stems[slot], **result))
                with progress.span(observer, "source-negatives", role=role, deadline=deadline):
                    target, donor = ids[1:3]
                    left, right = model.shaders[target - 1], model.shaders[donor - 1]
                    need(replace(right, shader_id=left.shader_id, blob=left.blob) == left,
                         "wrong-tap donor must retain the same stage, root, family and group")
                    receipt["negative_controls"].append(dict(mutation="current-wrong-tap", role=role,
                        **reject_compiled_donor(model, target, donor,
                            lambda candidate: require_role_bytes(replayed[target], candidate.shaders[target - 1].blob))))
            need(len(receipt["windows_spatial_roles"]) == 14, "current spatial replay inventory differs")
        with measurement_window(budget, "measurement-capture", stock_deadline, observer) as deadline:
            collect(reader, {role: packages[role] for role in ROLES}, args.out, receipt, deadline,
                    **({} if observer is None else {"observer": observer}))
            host.remaining(1)
            if getattr(args, "phase_budgets", False):
                from nw55_parallel import same_adapter_class
                need(same_adapter_class(receipt.get("producer_adapter"), receipt["adapter"]),
                     "consumer adapter class differs from reader producer")
        receipt["phase"] = "complete"
    finally:
        receipt["elapsed_work_seconds"] = round(time.monotonic() - started, 6)
        if getattr(args, "phase_budgets", False):
            receipt["phase_elapsed_seconds"] = dict(budget.spent)
        host._command_deadline = old_deadline
    return budget


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader-receipt", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--dxc", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--native-phase-progress", action="store_true",
                        help="opt in to parent-only NW-55 console and sidecar observations")
    parser.add_argument("--measurement-phase-budgets", action="store_true",
                        help="scoped NW-55 diagnostic only; not a production proof budget")
    parser.add_argument("--phase-budgets", action="store_true",
                        help="selected parallel integration or diagnostic lane")
    parser.add_argument("--qualification-phase-budgets", action="store_true",
                        help="explicit same-host full qualification; distinct from ordinary integration")
    args = parser.parse_args()
    if sum((args.phase_budgets, args.measurement_phase_budgets, args.qualification_phase_budgets)) > 1:
        parser.error("choose one phase-budget protocol")
    qualification = None
    if args.qualification_phase_budgets:
        from start004_full_qualification import scope_from_environment
        qualification = scope_from_environment()
        if qualification["head"] != args.revision or not args.native_phase_progress:
            parser.error("require exact authenticated full qualification source and progress")
    mode = lane_mode("start004", args) if args.phase_budgets else None
    if args.measurement_phase_budgets and not (
            args.native_phase_progress and os.environ.get("NW55_PHASE_MEASUREMENT") == "1"
            and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and os.environ.get("GITHUB_REF") == "refs/heads/nw-55/native-deadline-progress"
            and os.environ.get("GITHUB_SHA") == args.revision):
        parser.error("phase measurement requires the explicit authenticated NW-55 route")
    args.out.mkdir(parents=True, exist_ok=False)
    receipt = dict(format="nodewerk.start004-projection-native.v1", status="stopped", phase="reader eligibility",
                   frame_budget=FRAME_LIMIT, work_seconds=WORK_SECONDS, cleanup_seconds=30,
                   offline_frame_wait_ms=FENCE_MS, sessions=[], frames_submitted=0, frames_captured=0)
    if args.measurement_phase_budgets:
        # Never present the relaxed experimental envelope as a stock receipt.
        receipt.update(format="nodewerk.start004-projection-native.measurement.v1",
                       work_seconds=3 * WORK_SECONDS,
                       measurement_phase_seconds=WORK_SECONDS,
                       integration_qualification=False, run_id=os.environ.get("GITHUB_RUN_ID"),
                       run_attempt=os.environ.get("GITHUB_RUN_ATTEMPT"))
    if mode is not None:
        receipt.update(format="nodewerk.start004-projection-native.phase-budgets.v2",
                       lane_mode=mode, integration_qualification=False,
                       work_seconds=3 * WORK_SECONDS, measurement_phase_seconds=WORK_SECONDS,
                       plan_id=json.loads(os.environ["PLAN"])["id"],
                       run_id=os.environ.get("GITHUB_RUN_ID"), run_attempt=os.environ.get("GITHUB_RUN_ATTEMPT"))
    if qualification is not None:
        receipt.update(format="nodewerk.start004-projection-native.full-qualification.v1",
                       work_seconds=3 * WORK_SECONDS, measurement_phase_seconds=WORK_SECONDS,
                       integration_qualification=False, qualification_scope=qualification,
                       run_id=qualification["run"], run_attempt=qualification["attempt"])
    observer = None
    if args.native_phase_progress:
        sink = None
        try:
            sink = progress.ConsoleSidecar(sys.stderr, args.out / "native-phase-progress.jsonl")
            observer = progress.Observer(sink)
        except (OSError, RuntimeError):
            if sink is not None:
                try:
                    sink.close()
                except OSError:
                    pass
            # No trustworthy diagnostic trace is available. The stock proof
            # never gains or loses qualification based on its availability.
            pass
    try:
        with progress.span(observer, "work"):
            budget = run(args, receipt, **({} if observer is None else {"observer": observer}))
            if budget is not None:
                receipt["phase"] = "final work completion"
                completed = budget.complete()
                receipt["elapsed_work_seconds"] = completed["elapsed_work_seconds"]
                if mode is not None or qualification is not None:
                    receipt.update(completed)
                receipt["phase"] = "complete"
            receipt["status"] = "passed"
    except Exception as exc:
        receipt.update(reason=str(exc), failure_type=type(exc).__name__)
    finally:
        def write_receipt():
            (args.out / "receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True, default=str) + "\n",
                                                   encoding="utf-8")
        if (mode is not None or qualification is not None) and getattr(args, "_phase_budget", None) is not None:
            publish_candidate_receipt(args._phase_budget, receipt, 30, write_receipt)
        else:
            write_receipt()
    print(json.dumps({key: receipt.get(key) for key in ("status", "phase", "reason", "frames_submitted", "frames_captured")}))
    if observer is not None:
        observer.finish()
    return int(receipt["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
