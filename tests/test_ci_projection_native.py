"""Finite projection-witness controls; protocol fixtures never claim GPU evidence."""

import json
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import struct
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/ci"), str(ROOT / "tools")]

import bunt_film_native as native
import start004_projection_native as projection


def protocol_reader(folder, monkeypatch):
    script = folder / "unit_protocol.py"
    script.write_text('''import hashlib,json,struct,sys
from pathlib import Path
def arg(key):return sys.argv[sys.argv.index(key)+1]
assert arg("--offline-frame-wait-ms")=="5000"
w,h=int(arg("--width")),int(arg("--height"))
assert (w,h)==(64,48)
package=Path(arg("--package"));output=Path(arg("--capture-dir"));stats=Path(arg("--stats-json"))
digest=hashlib.sha256(package.read_bytes()).hexdigest()
adapter=dict(adapter_identity_queried=True,adapter_vendor_id=1,adapter_device_id=1,adapter_subsystem_id=0,
 adapter_luid_low=1,adapter_luid_high=0,adapter_is_software=True,driver_version="unit-protocol",windows_build_number=1)
def emit(**row):print(json.dumps(row),flush=True)
emit(event="ready",package_sha256=digest,**adapter)
count=0
for line in sys.stdin:
 if line.startswith("render "):
  tick=int(line.split()[1]);count+=1
  print("UNIT render "+str(tick),file=sys.stderr,flush=True)
  (output/("tick_"+str(tick)+".rgba32f")).write_bytes(struct.pack("<4f",tick/4,0,0,1)*w*h)
  stats.write_text(json.dumps(dict(**adapter,fence_retired=True,package_sha256=digest,session_renders=count,
   width=w,height=h,post_initialization_allocation_violation=False,offline_frame_wait_ms=5000)))
  emit(event="rendered",ok=True,tick=tick,capture=True,stats=True,exit_code=0)
 elif line.strip()=="quit":
  emit(event="shutdown",ok=True,fence_retired=True,session_renders=count);break
''', encoding="utf-8")
    package = folder / "unit-package.txt"
    package.write_text("protocol only; no package or native renderer", encoding="utf-8")
    popen = subprocess.Popen
    monkeypatch.setattr(native.subprocess, "Popen", lambda argv, **kwargs: popen([sys.executable, *argv], **kwargs))
    return script, package


def test_shared_capture_accepts_finite_roles_small_extent_and_stock_fence(tmp_path, monkeypatch):
    reader, package = protocol_reader(tmp_path, monkeypatch)
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
    roles = {"neutral": (1, 2)}
    original_roles = dict(native.OBSERVATION_ROLES)
    session = native._capture_session(reader, package, (1, 2), tmp_path / "captures", receipt,
        lambda tick, path, elapsed, stats: native.scan_frame(path, width=64, height=48),
        frame_limit=2, extent=(64, 48), deadline=time.monotonic() + 10,
        offline_frame_wait_ms=5000, observation_role="neutral", observation_roles=roles)
    assert receipt["frames_submitted"] == receipt["frames_captured"] == 2
    assert session["stats"]["offline_frame_wait_ms"] == 5000
    assert (session["stats"]["width"], session["stats"]["height"]) == (64, 48)
    assert len({row["sha256"] for row in session["captures"]}) == 2
    assert native.OBSERVATION_ROLES == original_roles
    journal = [json.loads(row) for row in (tmp_path / "captures/commands.jsonl").read_text().splitlines()]
    assert journal[0]["role"] == "neutral"
    assert [row["tick"] for row in journal if row["event"] == "submit"] == [1, 2]
    assert journal[-1] == {"event": "quit", "kind": "normal"}


@pytest.mark.parametrize("roles", [{}, {"neutral": ()}, {"neutral": (True,)}, {"neutral": (-1,)},
                                    {"neutral": (1, 2, 3)}, {"neutral": (2,)}, {"bad role": (1,)}])
def test_shared_capture_rejects_unbounded_or_mismatched_caller_roles_before_launch(tmp_path, monkeypatch, roles):
    monkeypatch.setattr(native.subprocess, "Popen", lambda *a, **k: pytest.fail("invalid role map launched a reader"))
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
    with pytest.raises(ValueError, match="role"):
        native._capture_session(tmp_path / "missing", tmp_path / "missing", (1,), tmp_path / "capture", receipt,
            lambda *a: pytest.fail("invalid role map reached comparison"), frame_limit=2,
            offline_frame_wait_ms=5000, observation_role="neutral", observation_roles=roles)
    assert receipt["frames_submitted"] == 0 and not (tmp_path / "capture").exists()


def test_shared_deadline_stops_before_second_frame_and_keeps_first_operation(tmp_path, monkeypatch):
    reader, package = protocol_reader(tmp_path, monkeypatch)
    clock = [0.0]
    monkeypatch.setattr(native.time, "monotonic", lambda: clock[0])
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
    def first(tick, path, elapsed, stats):
        observed = native.scan_frame(path, width=64, height=48)
        clock[0] = 2.0
        return observed
    with pytest.raises(native.wait_observation.OuterDeadlineExpired):
        native._capture_session(reader, package, (1, 2), tmp_path / "captures", receipt, first,
            frame_limit=2, extent=(64, 48), deadline=1.0, offline_frame_wait_ms=5000,
            observation_role="neutral", observation_roles={"neutral": (1, 2)})
    assert receipt["frames_submitted"] == 1 and receipt["frames_captured"] == 0
    assert (tmp_path / "captures/tick_1.rgba32f").is_file()
    assert not (tmp_path / "captures/tick_2.rgba32f").exists()
    assert (tmp_path / "captures/stderr.log").read_text().splitlines() == ["UNIT render 1"]
    assert receipt["first_pending"][0] == tmp_path / "captures/tick_1.rgba32f"
    journal = [json.loads(row) for row in (tmp_path / "captures/commands.jsonl").read_text().splitlines()]
    assert [row["tick"] for row in journal if row["event"] == "submit"] == [1]
    assert journal[-1] == {"event": "quit", "kind": "cleanup"}
    assert receipt["failure_session"]["outer_deadline"]["wait_result"] == "unavailable"


def test_source_white_witness_preserves_every_other_role_and_rejects_spatial_change():
    originals = projection.authenticated_sources()
    actual = projection.compiler.load_graph(projection.FIXTURE / projection.NAME)
    assert projection.check_source(actual, originals) == (7727, -17298, 7729, -17298, 7732, -17303)
    white = projection.white_scene(actual)
    projection.check_white_scene(actual, white)
    before = json.loads(actual.nodes["render"].params["screen_layers"][0])["layers"][0]
    after = json.loads(white.nodes["render"].params["screen_layers"][0])["layers"][0]
    assert after == {**{k: v for k, v in before.items() if k != "offset_track"},
                     "offset_q16": [0, 0, 0], "base_rgb_q16": [65536, 65536, 65536]}
    changed = deepcopy(white)
    changed.nodes["camera"].params["position"][0] = "-.1"
    with pytest.raises(ValueError, match="geometry, materials or projection windows"):
        projection.check_white_scene(actual, changed)
    # Keep the historical point-only proof above. The nineteen native room
    # controls now remain on their independently pinned mixed-v2 source.
    legacy = projection.parse(projection.legacy_source(), projection.LEGACY_REFERENCE)
    current = projection.parse(projection.historical_v3_sources(originals)[projection.STOCK], projection.STOCK)
    assert legacy.nodes["render"].version == "2.0.0" and current.nodes["render"].version == "3.0.0"
    assert projection.check_source(legacy, originals) == projection.check_source(current, originals)
    projection.check_white_scene(legacy, projection.white_scene(legacy))
    old, new = projection.raster.lower_program(legacy), projection.raster.lower_program(current)
    assert old.shaders[:27] == new.shaders[:27]
    assert (len(old.shaders), len(new.shaders), len(old.resources), len(new.resources)) == (28, 34, 13, 15)
    assert [row.generated.entry_point for row in new.shaders[27:]] == [
        "RasterSpatialSeedCS", *("RasterSpatialTapCS",) * 5, "RasterOutputCS"]
    with pytest.raises(ValueError, match="witness changed resources"):
        projection.only_changed_role(old, new, "RasterOutputCS")


def test_source_whole_period_clock_and_wrong_compiled_role_controls():
    originals = projection.authenticated_sources()
    actual = projection.compiler.load_graph(projection.FIXTURE / projection.NAME)
    leaf = projection.raster.lower_program(actual)
    generated = tuple(row.generated for row in leaf.shaders)
    ids = projection.binding(leaf.roots, leaf.initialization, leaf.frame_body, generated)
    assert ids == (26, 27)
    controls, mutations = projection.source_role_negatives(actual, originals, generated[25].hlsl)
    assert [(row["mutation"], row["rejected"]) for row in controls] == [("whole-period", True), ("clock", True)]
    assert len({shader.hlsl_sha256 for _, shader in mutations} | {generated[25].hlsl_sha256}) == 3
    # Bytes here are deliberately CPU fixtures. No shader compiler is invoked.
    projection.require_role_bytes(b"checked tracked role", b"checked tracked role")
    projection.reject_role_mutation(b"checked tracked role", b"untracked pass-zero role")
    with pytest.raises(ValueError, match="wrong compiled material role was admitted"):
        projection.reject_role_mutation(b"same", b"same")
    bad = list(generated)
    bad[25] = replace(bad[25], hlsl=bad[25].hlsl.replace("ProjectionTranslationX(Tick)", "ProjectionTranslationX(tick)"))
    with pytest.raises(ValueError, match="Tick/TEXCOORD1"):
        projection.binding(leaf.roots, leaf.initialization, leaf.frame_body, bad)
    bad[25] = replace(generated[25], hlsl=generated[25].hlsl.replace("float2 uv1:TEXCOORD1;", "float2 uv1:TEXCOORD2;"))
    with pytest.raises(ValueError, match="Tick/TEXCOORD1"):
        projection.binding(leaf.roots, leaf.initialization, leaf.frame_body, bad)


def test_authenticated_full_companion_retains_peers_and_exact_three_local_origins(tmp_path):
    originals = projection.authenticated_sources()
    actual = projection.compiler.load_graph(projection.FIXTURE / projection.NAME)
    white = projection.white_scene(actual)
    path = projection.stage(tmp_path / "linked", originals, white)
    assert {p.name for p in path.parent.iterdir()} == projection.PEERS | {projection.MASTER, projection.NAME}
    for name in projection.PEERS:
        assert (path.parent / name).read_bytes() == originals[name]
    assert path.read_bytes().replace(projection.NAME.encode(), projection.STOCK.encode()) == originals[projection.MASTER]
    doc = projection.compiler.load_graph(path)
    film = projection.composition.read(doc)
    assert len(film.clips) == 20 and film.end == film.score_end == 4712621
    assert [(c.start, c.end, c.local_start) for c in film.clips if c.node in projection.TARGETS] == [r[:3] for r in projection.CUTS]
    program = projection.whole.lower_program(doc, film, projection.whole.overlay_atlas(film, projection.FHD), projection.FHD)
    _, _, init, frame, roots, generated, _ = program
    ids = projection.binding(projection.whole.program_roots(roots), init, frame, generated, linked=True)
    assert generated[ids[0] - 1].hlsl == projection.raster.lower_program(white).shaders[25].generated.hlsl
    wrong = list(frame)
    selected = next(i for i, op in enumerate(wrong) if op.opcode == "frame.select_cue" and projection.values(op) == projection.CUTS[0][:3])
    wrong[selected] = replace(wrong[selected], operands=(*wrong[selected].operands[:2], replace(wrong[selected].operands[2], value=1)))
    with pytest.raises(ValueError, match="wrong cue"):
        projection.binding(projection.whole.program_roots(roots), init, wrong, generated, linked=True)


def test_current_companion_stages_real_names_and_preserves_historical_authority(tmp_path):
    originals = projection.authenticated_sources()
    before = dict(originals)
    import start004_actor_native as actor

    current = projection.historical_v3_sources(originals)
    frozen = actor.historical_v4_sources(originals)
    assert frozen[projection.STOCK] != current[projection.STOCK]
    assert all(frozen[name] == current[name] for name in projection.PEERS | {projection.MASTER})
    frozen_path = projection.stage_snapshot(tmp_path / "frozen-v4", frozen)
    projection.check_staged_master(projection.compiler.load_graph(frozen_path), frozen)
    expected_names = projection.PEERS | {projection.MASTER, projection.STOCK}
    assert set(current) == expected_names
    assert sha256(originals[projection.STOCK]).hexdigest() == "48864d448e0d44cf677b56dce2016ace6df8e614b4d45198616d20e39eda60e4"
    assert sha256(current[projection.STOCK]).hexdigest() == "168adfbb4a36140a6b7a5280df357a7a38ed7e74a41a1398f0b50d644b8f7617"
    small = projection.HISTORICAL_V3_REFERENCE.read_bytes()
    assert (len(small), sha256(small).hexdigest()) == (
        229132, "c2f42ac2d87b3310d156be065af23f122b3bba30c62d837f4244d61b2074fa9d")
    assert current[projection.STOCK] == small.replace(b"setting nw06_output_height 48\n", b"setting nw06_output_height 1080\n").replace(
        b"setting nw06_output_width 64\n", b"setting nw06_output_width 1920\n")
    assert (len(projection.legacy_source()), sha256(projection.legacy_source()).hexdigest()) == (
        228651, "c60926656921fc80d2e819bbb79e34fc5c106e07cff4b736eb1c30d315d045f1")
    for name in expected_names - {projection.STOCK}:
        assert current[name] == originals[name]
    path = projection.stage_historical_v3(tmp_path / "current", originals)
    staged = {p.name: p.read_bytes() for p in path.parent.iterdir()}
    assert staged == current and len(staged) == 16 and sum(map(len, staged.values())) == 826302
    assert path.name == projection.MASTER and path.read_bytes() == originals[projection.MASTER]
    assert projection.NAME not in staged
    assert path.read_bytes().count(b'param production "start004.nwgraph"') == 3
    sources = []
    film = projection.composition.read(projection.compiler.load_graph(path), observe_source=sources.append)
    assert {source.name for source in sources} == projection.PEERS | {projection.STOCK}
    assert len(film.clips) == 20 and film.end == film.score_end == 4712621
    assert [(c.start, c.end, c.local_start) for c in film.clips if c.node in projection.TARGETS] == [r[:3] for r in projection.CUTS]
    assert originals == before


@pytest.mark.parametrize("mutation,reason", [
    ("master-alias", "linked master differs from historical source"),
    ("child", "historical staged source differs: start004"),
    ("peer", "historical staged source differs: start003"),
    ("extra", "historical staged source inventory differs"),
    ("missing", "historical staged source inventory differs"),
])
def test_current_linked_source_guard_rejects_stage_tampering_before_model_use(tmp_path, mutation, reason):
    originals = projection.authenticated_sources()
    child = projection.parse(projection.historical_v3_sources(originals)[projection.STOCK], projection.STOCK)
    path = projection.stage_historical_v3(tmp_path / "current", originals)
    if mutation == "master-alias":
        path.write_bytes(path.read_bytes().replace(projection.STOCK.encode(), projection.NAME.encode()))
    elif mutation in {"child", "peer"}:
        changed = path.parent / (projection.STOCK if mutation == "child" else "start003.nwgraph")
        raw = changed.read_bytes()
        replacement = raw.replace(b"node ", b"node\t", 1)
        assert replacement != raw and len(replacement) == len(raw)
        changed.write_bytes(replacement)
    elif mutation == "extra":
        (path.parent / "extra.nwgraph").write_text("unapproved extra source")
    else:
        (path.parent / "neutral-clock.song.json").unlink()
    doc = projection.compiler.load_graph(path)
    # No package or shader bytes are fabricated: the source guard must fail first.
    with pytest.raises(ValueError, match=reason):
        projection.linked_model(doc, child, originals, None, current=True)


@pytest.mark.parametrize("mutation,reason", [
    ("live", None),
    ("live-and-fixture", "historical v3 differs from reviewed fixture"),
    ("fixture", "historical v3 differs from reviewed fixture"),
    ("master", None),
    ("peer", None),
])
def test_historical_source_ignores_live_edits_and_rejects_resealed_fixtures(tmp_path, monkeypatch, mutation, reason):
    originals = projection.authenticated_sources()
    current = projection.historical_v3_sources(originals)
    sample = tmp_path / "samples/candytron"
    fixture = tmp_path / "fixture"
    sample.mkdir(parents=True)
    fixture.mkdir()
    for name, raw in current.items():
        (sample / name).write_bytes(raw)
    reference = fixture / projection.HISTORICAL_V3_REFERENCE.name
    reference.write_bytes(projection.HISTORICAL_V3_REFERENCE.read_bytes())
    legacy = fixture / projection.LEGACY_REFERENCE.name
    legacy.write_bytes(projection.legacy_source())
    monkeypatch.setattr(projection, "ROOT", tmp_path)
    monkeypatch.setattr(projection, "HISTORICAL_V3_REFERENCE", reference)
    monkeypatch.setattr(projection, "LEGACY_REFERENCE", legacy)
    assert projection.historical_v3_sources(originals) == current
    name = projection.MASTER if mutation == "master" else "start003.nwgraph" if mutation == "peer" else projection.STOCK
    raw = current[name]
    changed = raw.replace(b"node ", b"node\t", 1)
    assert changed != raw and len(changed) == len(raw)
    assert projection.compiler.parse_graph_text(changed.decode())[0] is not None
    if mutation != "fixture":
        (sample / name).write_bytes(changed)
    if mutation in {"fixture", "live-and-fixture"}:
        raw_reference = reference.read_bytes()
        reference.write_bytes(raw_reference.replace(b"node ", b"node\t", 1))
    if reason is None:
        assert projection.historical_v3_sources(originals) == current
        return
    with pytest.raises(ValueError, match=reason):
        projection.historical_v3_sources(originals)
    assert sha256(originals[projection.STOCK]).hexdigest() == "48864d448e0d44cf677b56dce2016ace6df8e614b4d45198616d20e39eda60e4"
    if mutation == "fixture":
        reference.write_bytes(raw_reference)
        assert projection.historical_v3_sources(originals) == current
        old_legacy = legacy.read_bytes()
        legacy.write_bytes(old_legacy.replace(b"node ", b"node\t", 1))
        with pytest.raises(ValueError, match="mixed v2 reference differs from the admitted legacy source"):
            projection.historical_v3_sources(originals)
        legacy.write_bytes(old_legacy)
        score = sample / "neutral-clock.song.json"
        score.write_bytes(score.read_bytes() + b"\n")
        assert projection.historical_v3_sources(originals) == current


def test_neutral_reduction_and_edit_change_only_authored_extent_and_endpoint(tmp_path):
    original = projection.compiler.load_graph(projection.NEUTRAL / "neutral.nwgraph")
    baseline, edited = projection.neutral_documents()
    expected = deepcopy(original)
    expected.settings.update(nw06_output_width="64", nw06_output_height="48")
    assert baseline == expected
    row = projection.descriptor(edited, "marker_material")
    assert row.pop("end_q16") == 139264
    before = projection.descriptor(baseline, "marker_material")
    assert before.pop("end_q16") == 24576 and row == before
    for name, rgb, changed in (("baseline", (0, 0, 96), False), ("edited", (192, 0, 0), True)):
        path = tmp_path / (name + ".rgba32f")
        path.write_bytes(struct.pack("<4f", *(c / 255 for c in rgb), 1) * (64 * 48))
        assert projection.neutral_pixels(path, changed)["expected_rgb8"] == list(rgb)
        with pytest.raises(ValueError, match="authored endpoint color"):
            projection.neutral_pixels(path, not changed)


def finite_capture_fixture(tmp_path, monkeypatch, mutation=None):
    """Exercise the caller's real callbacks with CPU bytes, not a GPU reader."""
    monkeypatch.setattr(projection, "FHD", (64, 48))
    packages = {}
    for role in projection.ROLES:
        path = tmp_path / (role + ".nwp")
        path.write_bytes(("unit protocol package " + role).encode())
        packages[role] = path
    receipt = dict(sessions=[], frames_submitted=0, frames_captured=0)
    calls = []
    deadline = 123456.0
    def session(reader, package, ticks, folder, report, callback, **options):
        role = options["observation_role"]
        assert options == dict(frame_limit=23, extent=(64, 48), deadline=deadline, offline_frame_wait_ms=5000,
                               observation_role=role, observation_roles=projection.ROLES)
        assert ticks == projection.ROLES[role] and package == packages[role]
        folder.mkdir()
        if mutation == "missing-actual-frame" and role == "actual-color":
            return
        if mutation == "extra-actual-frame" and role == "actual-color":
            ticks = (*ticks, ticks[0])
        for ordinal, tick in enumerate(ticks):
            calls.append((role, ordinal, tick))
            report["frames_submitted"] += 1
            alpha = 1
            if role == "direct":
                index = ordinal - 1 if mutation == "frozen-" + str(ordinal // 2) and ordinal % 2 else ordinal
                rgb = ((index + 1) / 16, 0., 0.)
            elif role == "disabled":
                rgb = (.75, 0., 0.)
                if mutation == "disabled-pair" and ordinal == 1:
                    rgb = (.5, 0., 0.)
                if mutation == "disabled-equal" and ordinal == 0:
                    rgb = (1 / 16, 0., 0.)
            elif role == "linked":
                rgb = ((ordinal + 1) / 16 if ordinal < 6 else 1 / 16, 0., 0.)
                if (mutation == "linked" and ordinal == 0) or (mutation == "repeat" and ordinal == 6):
                    rgb = (.5, 0., 0.)
            elif role.startswith("neutral"):
                rgb = (0., 0., 96 / 255) if role == "neutral" else (192 / 255, 0., 0.)
                if mutation == "neutral" and role == "neutral-edited":
                    rgb = (0., 0., 96 / 255)
            else:
                assert role in {"actual-color", "actual-color-linked"}
                rgb = (248 / (255 * 16), 0., 0.)
                prefix = "actual" if role == "actual-color" else "actual-linked"
                if mutation == prefix + "-black":
                    rgb = (0., 0., 0.)
                elif mutation == prefix + "-transparent":
                    alpha = 0
                elif mutation == prefix + "-nonfinite":
                    rgb = (float("nan"), 0., 0.)
                elif mutation == "actual-white" and role == "actual-color":
                    rgb = (1 / 16, 0., 0.)
                elif mutation == "actual-linked-mismatch" and role == "actual-color-linked":
                    rgb = (.5, 0., 0.)
            path = folder / ("tick_" + str(tick) + ".rgba32f")
            path.write_bytes(struct.pack("<4f", *rgb, alpha) * (64 * 48))
            report["first_pending"] = (path, None)
            wrong_tick = ((mutation == "actual-tick" and role == "actual-color") or
                          (mutation == "actual-linked-tick" and role == "actual-color-linked"))
            data = callback(tick + int(wrong_tick), path, ordinal, {"unit_protocol": True})
            report["frames_captured"] += 1
            report.setdefault("unit_captures", []).append(data)
            report.pop("first_pending", None)
        if mutation == "reported-count" and role == "actual-color-linked":
            report["frames_captured"] -= 1
    monkeypatch.setattr(projection.capture, "_capture_session", session)
    return packages, receipt, calls, deadline


def test_finite_caller_uses_23_serial_frames_exact_pairs_and_retained_backward_repeat(tmp_path, monkeypatch):
    packages, receipt, calls, deadline = finite_capture_fixture(tmp_path, monkeypatch)
    projection.collect(tmp_path / "unit-reader", packages, tmp_path, receipt, deadline)
    assert receipt["frames_submitted"] == receipt["frames_captured"] == 23
    assert [row[0] for row in calls] == ["direct"] * 6 + ["disabled"] * 6 + ["linked"] * 7 + [
        "neutral", "neutral-edited", "actual-color", "actual-color-linked"]
    assert calls[-2:] == [("actual-color", 0, 87270), ("actual-color-linked", 0, 261812)]
    assert [(r["mutation"], r["occurrence"]) for r in receipt["negative_controls"]] == [("frozen-Tick", i) for i in range(3)]
    assert len(receipt["comparisons"]) == 23
    retained = tmp_path / "linked/first-linked.rgba32f"
    repeated = tmp_path / ("linked/tick_" + str(projection.LINKED[0]) + ".rgba32f")
    assert retained.is_file() and repeated.is_file() and retained.read_bytes() == repeated.read_bytes()
    actual = tmp_path / "actual-color/tick_87270.rgba32f"
    linked = tmp_path / "actual-color-linked/tick_261812.rgba32f"
    assert actual.read_bytes() == linked.read_bytes()
    assert actual.read_bytes() != (tmp_path / "direct/tick_87270.rgba32f").read_bytes()
    assert receipt["eligibility"]["checked_before_next_render"] is True


@pytest.mark.parametrize("mutation,submitted,reason", [
    ("frozen-0", 2, "missing material motion"), ("frozen-1", 4, "missing material motion"),
    ("frozen-2", 6, "missing material motion"), ("disabled-pair", 8, "bytes differ"),
    ("disabled-equal", 7, "missing material motion"), ("linked", 13, "bytes differ"),
    ("repeat", 19, "bytes differ"), ("neutral", 21, "authored endpoint color"),
    ("actual-black", 22, "frame is black"), ("actual-linked-black", 23, "frame is black"),
    ("actual-transparent", 22, "nonfinite or transparent"), ("actual-linked-transparent", 23, "nonfinite or transparent"),
    ("actual-nonfinite", 22, "nonfinite or transparent"), ("actual-linked-nonfinite", 23, "nonfinite or transparent"),
    ("actual-linked-mismatch", 23, "bytes differ"), ("actual-white", 22, "missing material motion"),
    ("actual-tick", 22, "tick|ordinal"), ("actual-linked-tick", 23, "tick|ordinal"),
    ("extra-actual-frame", 23, "tick|ordinal"),
])
def test_finite_caller_stops_at_first_failed_predicate_without_next_submission(tmp_path, monkeypatch, mutation, submitted, reason):
    packages, receipt, calls, deadline = finite_capture_fixture(tmp_path, monkeypatch, mutation)
    with pytest.raises(ValueError, match=reason):
        projection.collect(tmp_path / "unit-reader", packages, tmp_path, receipt, deadline)
    assert len(calls) == receipt["frames_submitted"] == submitted
    assert receipt["frames_captured"] == submitted - 1
    assert receipt["first_pending"][0].is_file()
    if mutation == "repeat":
        retained = tmp_path / "linked/first-linked.rgba32f"
        assert retained.is_file() and retained.read_bytes() != receipt["first_pending"][0].read_bytes()


@pytest.mark.parametrize("mutation", ["missing-direct", "missing-linked", "extra-role", "renamed-role", "frame-limit"])
def test_finite_caller_rejects_changed_actual_color_inventory_before_submission(tmp_path, monkeypatch, mutation):
    packages, receipt, calls, deadline = finite_capture_fixture(tmp_path, monkeypatch)
    if mutation.startswith("missing"):
        del packages["actual-color" if mutation == "missing-direct" else "actual-color-linked"]
    elif mutation == "extra-role":
        packages["extra"] = packages["actual-color"]
    elif mutation == "renamed-role":
        packages["actual-colour"] = packages.pop("actual-color")
    else:
        monkeypatch.setattr(projection, "FRAME_LIMIT", 22)
    with pytest.raises(ValueError, match="finite native session inventory"):
        projection.collect(tmp_path / "unit-reader", packages, tmp_path, receipt, deadline)
    assert calls == [] and receipt["frames_submitted"] == receipt["frames_captured"] == 0


@pytest.mark.parametrize("mutation,submitted,captured", [("missing-actual-frame", 21, 21), ("reported-count", 23, 22)])
def test_finite_caller_rejects_incomplete_actual_color_observation_counts(tmp_path, monkeypatch, mutation, submitted, captured):
    packages, receipt, calls, deadline = finite_capture_fixture(tmp_path, monkeypatch, mutation)
    with pytest.raises(ValueError, match="incomplete|count"):
        projection.collect(tmp_path / "unit-reader", packages, tmp_path, receipt, deadline)
    assert len(calls) == receipt["frames_submitted"] == submitted
    assert receipt["frames_captured"] == captured
    if mutation == "missing-actual-frame":
        assert not (tmp_path / "actual-color-linked").exists()


def _packed_lookup(hlsl, tick):
    import re

    def values(name):
        match = re.search(r"^static const uint " + name + r"\[(\d+)\]=\{([\d,u]+)\};$", hlsl, re.M)
        assert match
        data = tuple(int(v.rstrip("u")) for v in match[2].split(","))
        assert len(data) == int(match[1])
        return data

    return _table_lookup(values("nwSLTicks0"), values("nwSLPacked0"), tick)


def _table_lookup(ticks, packed, tick):
    lo, hi = 0, len(ticks)
    for probes in range(13):
        if hi - lo == 1:
            rgb = packed[lo]
            return tuple((rgb >> channel) & 255 for channel in (0, 8, 16)), probes
        mid = (lo + hi) // 2
        if tick < ticks[mid]:
            hi = mid
        else:
            lo = mid
    raise AssertionError("bounded table did not select a key")


def test_raster_step_table_selection_and_unsigned_boundaries():
    from film_screen_layers import Layer
    from film_screen_layers_hlsl import shader_source

    # Synthetic keys at both bounds include a nonzero first key, a large gap,
    # high-bit timestamps, saturation in opposite directions and mixed RGB.
    for count, compact in ((2048, False), (2049, True), (4096, True), (4097, False)):
        ticks = tuple(0x80000000 + i * 307 for i in range(count))
        offsets = tuple((-2**31, i * 256, 2**31 - 1) if i % 2 else (1, -257, 513) for i in range(count))
        layer = Layer("multiply", (0, 0, 65536, 65536), (12345, 256, 512), "step", ticks, offsets)
        common = shader_source((layer,), 1920, 1080)
        raster = shader_source((layer,), 1920, 1080, raster_step_tables=True)
        assert (raster != common) is compact
        assert "nwSLTicks0" not in common
        if compact:
            assert "[loop]" in raster and "probe<12u && hi-lo>1u" in raster
            assert "register(" not in raster and "groupshared" not in raster
            checks = (0, ticks[0] - 1, ticks[0], ticks[0] + 1, ticks[count // 2] - 1,
                      ticks[count // 2], ticks[count // 2] + 1, ticks[-1] - 1, ticks[-1], 0xffffffff)
            for tick in checks:
                got, probes = _packed_lookup(raster, tick)
                assert got == layer.codes(tick) and probes <= 12
            for other in (replace(layer, blend="add"), replace(layer, interpolation="linear"),
                          replace(layer, ticks=(0,), offsets=((0, 0, 0),))):
                assert shader_source((other,), 1920, 1080, raster_step_tables=True) == shader_source((other,), 1920, 1080)


def test_actual_raster_step_table_preserves_every_source_tick():
    import re

    from nw06_raster_shaders import output

    scene = projection.raster.read(projection.compiler.load_graph(projection.FIXTURE / projection.NAME))
    layer, = scene.layers
    text = output(scene)
    data = {}
    for name in ("nwSLTicks0", "nwSLPacked0"):
        match = re.search(r"^static const uint " + name + r"\[4073\]=\{([\d,u]+)\};$", text, re.M)
        assert match
        data[name] = tuple(int(v[:-1]) for v in match[1].split(","))
    ticks, packed = data["nwSLTicks0"], data["nwSLPacked0"]
    assert ticks == layer.ticks and len(packed) == len(ticks) == 4073
    for tick in range(scene.duration + 1):
        lookup, probes = _table_lookup(ticks, packed, tick)
        assert lookup == layer.codes(tick) and probes <= 12
    assert _table_lookup(ticks, packed, 87270)[0] == (248, 248, 249)
    assert "min(Tick,379082u)" in text and "Output.Store4((pixel.x+1920u*pixel.y)*16u" in text


def test_output_dxil_schema_rejects_noncanonical_shape():
    # Parser controls only: the integration caller supplies actual pinned DXIL.
    from film_screen_layers import Layer

    layer = Layer("multiply", (0, 0, 65536, 65536), (0, 0, 0), "step",
                  tuple(range(2049)), ((256, 512, 768),) * 2049)
    ticks = ", ".join(f"i32 {i}" for i in layer.ticks)
    codes = ", ".join(["i32 197121"] * 2049)
    ir = f"""; DXIL fixture
; Resource Bindings:
; RasterTime cbuffer NA NA CB0 cb0 1
; Color texture f32 2d T0 t0 1
; Output UAV byte r/w U0 u0 1
target datalayout = ""
@nwSLTicks0 = internal unnamed_addr constant [2049 x i32] [{ticks}]
@nwSLPacked0 = internal unnamed_addr constant [2049 x i32] [{codes}]
define void @RasterOutputCS() {{
  %2 = call %dx.types.ResRet.f32 @dx.op.textureLoad.f32()
  br label %pre
pre:
  br label %loop
loop:
  %3 = phi i32 [ 0, %pre ], [ %8, %loop ]
  %4 = getelementptr inbounds [2049 x i32], [2049 x i32]* @nwSLTicks0, i32 0, i32 %1
  %5 = load i32, i32* %4, align 4
  %8 = add nuw nsw i32 %3, 1
  %9 = icmp ult i32 %8, 12
  %10 = icmp ugt i32 %5, 1
  %11 = and i1 %9, %10
  br i1 %11, label %loop, label %out, !llvm.loop !19
out:
  %6 = getelementptr inbounds [2049 x i32], [2049 x i32]* @nwSLPacked0, i32 0, i32 %1
  %7 = load i32, i32* %6, align 4
  call void @dx.op.bufferStore.i32(i32 %1, i32 1065353216, i8 15)
  ret void
}}
!19 = distinct !{{!19, !20}}
!20 = !{{!"llvm.loop.unroll.disable"}}
"""
    assert projection.output_ir(ir.encode(), layer)["table_bytes"] == 2 * 4 * len(layer.ticks)
    for before, after in (("T0 t0 1", "T0 t1 1"), ("i32 197121", "i32 197120"),
                          (" = load i32, i32* %4", " = alloca i32, i32* %4"),
                          ("load i32, i32* %6", "load i32, i32* %4"),
                          ("%8, 12", "%8, 13"), ("1065353216", "0")):
        with pytest.raises(ValueError, match="output shader"):
            projection.output_ir(ir.replace(before, after, 1).encode(), layer)

    # A dead comparison with 12 does not authorize an actual latch bound of 13.
    wrong_bound = ir.replace("%9 = icmp ult i32 %8, 12",
                             "%9 = icmp ult i32 %8, 13\n  %12 = icmp ult i32 %8, 12")
    for wrong, reason in (
        (wrong_bound, "backedge is not gated"),
        (ir.replace("br i1 %11", "br i1 %10"), "backedge is not gated"),
        (ir.replace("[ 0, %pre ]", "[ %5, %pre ]"), "counter does not start at zero"),
        (ir.replace("add nuw nsw i32 %3, 1", "add nuw nsw i32 %3, 2"), "counter does not increment"),
        (ir.replace("label %loop, label %out", "label %out, label %loop"), "true backedge"),
        (ir.replace("!llvm.loop !19", "!llvm.loop !21"), "metadata is unresolved"),
        (ir.replace("!19 = distinct !{!19, !20}", "!19 = distinct !{!19, !21}"),
         "missing its attached unroll-disable"),
        (ir.replace("!19 = distinct !{!19, !20}", '!19 = distinct !{!19, !21}\n!21 = !{!"llvm.loop.unroll.enable"}'),
         "missing its attached unroll-disable"),
        (ir.replace("!19 = distinct !{!19, !20}", "!19 = distinct !{!20, !19}"), "metadata is unresolved"),
    ):
        with pytest.raises(ValueError, match=reason):
            projection.output_ir(wrong.encode(), layer)


def test_pinned_output_compiler_records_actual_command_duration(tmp_path, monkeypatch):
    from types import SimpleNamespace

    clock = [1_000_000_000]

    def command(args, *, cwd, log):
        assert args[1:5] == ["-T", "cs_6_0", "-E", "RasterOutputCS"]
        assert (cwd / "compact.hlsl").read_text() == "test source"
        clock[0] += 941_200_000
        (cwd / "compact.dxil").write_bytes(b"synthetic DXIL bytes")

    monkeypatch.setattr(projection.time, "monotonic_ns", lambda: clock[0])
    monkeypatch.setattr(projection.host, "command", command)
    measurement = {}
    shader = SimpleNamespace(hlsl="test source", target="cs_6_0", entry_point="RasterOutputCS")
    assert projection.compile_windows_source(shader, "compact", tmp_path / "measure", "pinned-dxc",
                                             measurement=measurement) == b"synthetic DXIL bytes"
    assert measurement == {"dxc_compile_wall_ms": 941.2}
