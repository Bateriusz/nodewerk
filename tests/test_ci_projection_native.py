"""Finite projection-witness controls; protocol fixtures never claim GPU evidence."""

import json
from copy import deepcopy
from dataclasses import replace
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
        assert options == dict(frame_limit=21, extent=(64, 48), deadline=deadline, offline_frame_wait_ms=5000,
                               observation_role=role, observation_roles=projection.ROLES)
        assert ticks == projection.ROLES[role] and package == packages[role]
        folder.mkdir()
        for ordinal, tick in enumerate(ticks):
            calls.append((role, ordinal, tick))
            report["frames_submitted"] += 1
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
            else:
                rgb = (0., 0., 96 / 255) if role == "neutral" else (192 / 255, 0., 0.)
                if mutation == "neutral" and role == "neutral-edited":
                    rgb = (0., 0., 96 / 255)
            path = folder / ("tick_" + str(tick) + ".rgba32f")
            path.write_bytes(struct.pack("<4f", *rgb, 1) * (64 * 48))
            report["first_pending"] = (path, None)
            data = callback(tick, path, ordinal, {"unit_protocol": True})
            report["frames_captured"] += 1
            report.setdefault("unit_captures", []).append(data)
            report.pop("first_pending", None)
    monkeypatch.setattr(projection.capture, "_capture_session", session)
    return packages, receipt, calls, deadline


def test_finite_caller_uses_21_serial_frames_exact_pairs_and_retained_backward_repeat(tmp_path, monkeypatch):
    packages, receipt, calls, deadline = finite_capture_fixture(tmp_path, monkeypatch)
    projection.collect(tmp_path / "unit-reader", packages, tmp_path, receipt, deadline)
    assert receipt["frames_submitted"] == receipt["frames_captured"] == 21
    assert [row[0] for row in calls] == ["direct"] * 6 + ["disabled"] * 6 + ["linked"] * 7 + ["neutral", "neutral-edited"]
    assert [(r["mutation"], r["occurrence"]) for r in receipt["negative_controls"]] == [("frozen-Tick", i) for i in range(3)]
    assert len(receipt["comparisons"]) == 21
    retained = tmp_path / "linked/first-linked.rgba32f"
    repeated = tmp_path / ("linked/tick_" + str(projection.LINKED[0]) + ".rgba32f")
    assert retained.is_file() and repeated.is_file() and retained.read_bytes() == repeated.read_bytes()
    assert receipt["eligibility"]["checked_before_next_render"] is True


@pytest.mark.parametrize("mutation,submitted,reason", [
    ("frozen-0", 2, "missing material motion"), ("frozen-1", 4, "missing material motion"),
    ("frozen-2", 6, "missing material motion"), ("disabled-pair", 8, "bytes differ"),
    ("disabled-equal", 7, "missing material motion"), ("linked", 13, "bytes differ"),
    ("repeat", 19, "bytes differ"), ("neutral", 21, "authored endpoint color"),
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
