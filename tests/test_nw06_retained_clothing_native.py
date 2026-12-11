"""Frozen R3 predicates and protocol controls; no simulated native GPU evidence.

Synthetic RGBA32F images only exercise the comparator. Structural shader bytes
are explicitly non-DXIL and never encoded, compiled or submitted to a reader.
The pipe reader exercises sequencing, deadlines and first-failure custody only.
"""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/ci"), str(ROOT / "tools")]
import debris_clothing_native as native
from test_nw06_raster_package import with_capability


def pixel(raw, width, x, y, rgba):
    struct.pack_into("<4f", raw, 16 * (y * width + x), *(c / 255 for c in rgba))


def synthetic_frame(role, tick):
    width, height = native.EXTENTS[role]
    receiver = role in ("mixed", "wrong-clock")
    raw = bytearray(struct.pack("<4f", 0., 0., 0., float(receiver)) * (width * height))
    if not receiver:
        (left, top, right, bottom), rgba = native.PRODUCER_ROIS[role]
        for y in range(top, bottom):
            for x in range(left, right):
                pixel(raw, width, x, y, rgba)
        return bytes(raw)
    local = 0 if tick in (705097, 705098) else tick
    counts = {(0, "red"): 956, (0, "clothing"): 447, (634587, "red"): 1013,
              (634587, "clothing"): 447, (705096, "red"): 458, (705096, "clothing"): 359}
    for name in (("red",) if tick == 705097 else ("red", "clothing")):
        control = role == "wrong-clock" and name == "clothing"
        centre, bounds, _ = native.WRONG_CLOCK if control else native.GEOMETRY[local, name]
        left, top, right, bottom = bounds
        cx, cy = centre
        count = 412 if control else counts[local, name]
        # A finite artificial silhouette satisfies the frozen centroid/box
        # envelope without claiming to reproduce source triangle coverage.
        required = {(left, top), (right - 1, top), (left, bottom - 1), (right - 1, bottom - 1)}
        if local in (0, 634587):
            x, y = ((1297, 177) if local == 0 else (1299, 683)) if name == "red" else ((696, 78) if control else (695, 32))
            required.update((x + dx, y + dy) for dx in (0, 1) for dy in (0, 1))
        candidates = sorted(((x, y) for y in range(top, bottom) for x in range(left, right)
                             if (x, y) not in required),
                            key=lambda p: ((p[0] + .5 - cx) ** 2 + (p[1] + .5 - cy) ** 2, p))
        selected = required | set(candidates[:count - len(required)])
        rgba = (29, 47, 53, 255) if name == "red" else (112, 139, 134, 255)
        for x, y in selected:
            pixel(raw, width, x, y, rgba)
    return bytes(raw)


@pytest.fixture(scope="module")
def frames():
    result = {(role, tick): synthetic_frame(role, tick) for role, tick in native.CAPTURES if tick != 705098}
    result["mixed", 705098] = result["mixed", 0]
    return result


@pytest.fixture(scope="module")
def programs():
    return native.source_programs()


def structural_models(programs):
    documents, leaves, film, lowered = programs
    models = {}
    def shader(identifier, source, root):
        return native.nwp.ShaderRecord(identifier, source.entry_point, source.target,
            b"STRUCTURAL-ONLY-NOT-DXIL:" + source.hlsl_sha256.encode(), root, source.family, *source.thread_group)
    for role in native.SOURCES:
        if role == "mixed":
            resources, params, init, frame, selected, generated, _ = lowered
            roots = native.whole.program_roots(selected)
            root_ids = native.whole.shader_root_ids(init)
            shaders = [shader(i, source, root_ids[i]) for i, source in enumerate(generated, 1)]
            models[role] = native.nwp.NwpPackage(resources=resources, parameters=params, initialization=init,
                frame=frame, root_signatures=roots, shaders=shaders, audio_song=film.score, flags=1 | native.nwp.AUDIO_EXTENSION_FLAG)
        else:
            leaf = leaves[role]
            present = native.nwp.Instruction("frame.present", (native.nwp.InstructionOperand("resource_ref", 2),))
            models[role] = native.nwp.NwpPackage(resources=leaf.resources, parameters=leaf.parameters,
                initialization=leaf.initialization, frame=(*leaf.frame_body, present), root_signatures=leaf.roots,
                shaders=[shader(r.shader_id, r.generated, r.root_signature_id) for r in leaf.shaders], flags=1)
    return {role: with_capability(model) for role, model in models.items()}


def test_r3_eight_frozen_captures_keep_exact_windows_and_full_return(tmp_path, frames):
    state = {}
    for role, tick in native.CAPTURES:
        folder = tmp_path / role
        folder.mkdir(exist_ok=True)
        path = folder / f"tick_{tick}.rgba32f"
        path.write_bytes(frames[role, tick])
        result = native.check_frame(role, tick, path, state)
        assert result["bytes"] == 16 * native.EXTENTS[role][0] * native.EXTENTS[role][1]
        assert path.with_suffix(".png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    records = state["records"]
    assert len(records) == 8 and sum(r["measurement"]["bytes"] for r in records.values()) == 207454208
    assert records["mixed", 634587]["measurement"]["clothing_window_identical_to_tick0"]
    assert records["mixed", 705098]["measurement"]["full_return_bytes_compared"] == 33177600
    assert records["mixed", 705097]["measurement"]["middle_overwrite"]
    assert records["wrong-clock", 634587]["measurement"]["wrong_clock_gold_separation_y"] >= 30
    assert records["wrong-clock", 634587]["measurement"]["wrong_clock_rejects_gold"]
    assert sum(p.stat().st_size for p in tmp_path.glob("*/*.rgba32f")) == native.RAW_BYTES


@pytest.mark.parametrize("mutation,reason", [
    ("nonfinite", "nonfinite"), ("range", "out-of-range"), ("unorm", "UNORM8"),
    ("alpha", "alpha"), ("pillarbox", "outside"), ("bounds", "bounding box"),
    ("occupancy", "occupancy"), ("red-ambient", "colour ROI"), ("wrong-image", "occupancy"),
    ("oversized", "extent"),
])
def test_r3_pixel_predicates_reject_finite_discriminating_controls(frames, mutation, reason):
    raw = bytearray(frames["mixed", 0])
    if mutation == "nonfinite":
        struct.pack_into("<f", raw, 0, float("nan"))
    elif mutation == "range":
        struct.pack_into("<f", raw, 0, -1.)
    elif mutation == "unorm":
        struct.pack_into("<f", raw, 0, .5)
    elif mutation == "alpha":
        struct.pack_into("<f", raw, 12, 0.)
    elif mutation == "pillarbox":
        pixel(raw, 1920, 0, 0, (3, 0, 0, 255))  # Below the >8 geometry threshold, still prohibited.
    elif mutation == "bounds":
        pixel(raw, 1920, 1330, 180, (29, 47, 53, 255))
    elif mutation == "occupancy":
        for y in range(18, 47):
            for x in range(681, 704):
                pixel(raw, 1920, x, y, (112, 139, 134, 255))
    elif mutation in ("red-ambient", "wrong-image"):
        for y in range(18, 47):
            for x in range(681, 704):
                at = 16 * (1920 * y + x)
                if max(struct.unpack_from("<3f", raw, at)) > 8 / 255:
                    pixel(raw, 1920, x, y, (48, 77, 80, 255) if mutation == "red-ambient" else (0, 0, 0, 255))
    else:
        raw += b"\0"
    with pytest.raises(ValueError, match=reason):
        native.measure(raw, "mixed", 0)


def test_r3_wrong_clock_and_late_motion_controls_cannot_be_gold(frames):
    with pytest.raises(ValueError, match="clothing centroid"):
        native.measure(frames["wrong-clock", 634587], "mixed", 634587)
    # These independently frozen counterexamples pass occupancy, but fail
    # the clock/location comparison even before a silhouette is considered.
    ref = native.GEOMETRY[705096, "clothing"]
    for centroid in ((694.488858, 52.938662), (695.484340, 32.714765)):
        with pytest.raises(ValueError, match="clothing centroid"):
            native._geometry({"count": 359, "centroid": centroid, "bounds": ref[1]}, ref, "clothing")
    raw = bytearray(frames["image1", 0])
    pixel(raw, 512, 472, 368, (153, 151, 142, 255))
    with pytest.raises(ValueError, match="colour ROI"):
        native.measure(raw, "image1", 0)
    pixel(raw, 512, 472, 368, (254, 246, 213, 0))
    with pytest.raises(ValueError, match="colour ROI"):
        native.measure(raw, "image1", 0)
    # An image's unused background alpha is deliberately unrestricted.
    pixel(raw, 512, 472, 368, (254, 246, 213, 255))
    pixel(raw, 512, 8, 8, (0, 0, 0, 123))
    native.measure(raw, "image1", 0)


@pytest.mark.parametrize("tick,reason", [(634587, "stationary clothing window"), (705098, "return bytes differ")])
def test_r3_exact_raw_comparisons_reject_changes_below_colour_tolerance(tmp_path, frames, tick, reason):
    initial = tmp_path / "initial.rgba32f"
    initial.write_bytes(frames["mixed", 0])
    state = {"records": {key: {} for key in native.CAPTURES[:native.CAPTURES.index(("mixed", tick))]}}
    state["records"]["mixed", 0] = {"path": initial, "measurement": {"sha256": native.sha(initial.read_bytes())}}
    raw = bytearray(frames["mixed", tick])
    # Smallest positive float32 still reconstructs UNORM8 zero exactly within
    # the admitted error. The raw comparison must reject it nevertheless.
    at = 16 * 660 if tick == 634587 else 0
    struct.pack_into("<I", raw, at, 1)
    native.measure(raw, "mixed", tick)
    changed = tmp_path / f"tick_{tick}.rgba32f"
    changed.write_bytes(raw)
    with pytest.raises(ValueError, match=reason):
        native.check_frame("mixed", tick, changed, state)
    assert ("mixed", tick) not in state["records"] and not changed.with_suffix(".png").exists()


def test_r3_source_and_compiled_roles_close_the_two_extent_inventory(programs):
    models = structural_models(programs)
    inventory = native.check_packages(models, programs)
    assert {role: len(rows) for role, rows in inventory.items()} == {"image0": 92, "image1": 92, "mixed": 159, "wrong-clock": 92}
    assert native.EXTENTS == {"image0": (512, 512), "image1": (512, 512), "mixed": (1920, 1080), "wrong-clock": (1920, 1080)}
    assert native.CAPTURES == (("image0", 0), ("image1", 0), ("mixed", 0), ("mixed", 634587),
                              ("mixed", 705096), ("mixed", 705097), ("mixed", 705098), ("wrong-clock", 634587))
    for role in ("image1", "wrong-clock"):
        changed = dict(models)
        model = models[role]
        shaders = list(model.shaders)
        index = next(i for i, shader in enumerate(shaders) if shader.entry_point == "RetainedPackCS")
        shaders[index] = replace(shaders[index], blob=b"STRUCTURAL-ONLY: stale uncorrected work")
        changed[role] = replace(model, shaders=shaders)
        with pytest.raises(ValueError, match="identical source role"):
            native.check_packages(changed, programs)
    changed = dict(models)
    changed["image0"] = replace(models["image0"], flags=0)
    with pytest.raises(ValueError, match="ordinary release"):
        native.check_packages(changed, programs)
    wrong = models["wrong-clock"]
    gold_pose = next(row for row in inventory["mixed"] if row["entry"] == "RetainedPoseCS" and row["family"].endswith(".v2"))
    gold_blob = next(s.blob for s in models["mixed"].shaders if s.shader_id == gold_pose["shader_id"])
    changed = dict(models)
    changed["wrong-clock"] = replace(wrong, shaders=[replace(s, blob=gold_blob) if s.entry_point == "RetainedPoseCS" else s for s in wrong.shaders])
    with pytest.raises(ValueError, match="wrong-clock control"):
        native.check_packages(changed, programs)


def test_r3_fixture_changes_cannot_silently_change_the_frozen_camera_or_inputs(tmp_path):
    target = tmp_path / native.FIXTURES
    shutil.copytree(ROOT / native.FIXTURES, target)
    for name in ("dual-image0.nwgraph", "dual-image1.nwgraph", "dual-receiver-fhd.nwgraph", "wrong-clothing-clock-fhd.nwgraph"):
        path = target / name
        text = path.read_text()
        assert "5.760000228881836" in text
        path.write_text(text.replace("5.760000228881836", "5.75"))
    with pytest.raises(ValueError, match="frozen camera"):
        native.source_programs(tmp_path)


def protocol_reader(tmp_path, monkeypatch, *, ignore_quit=False, failed_wait=False):
    """Real pipes and a finite protocol; the file contains no native image."""
    reader = tmp_path / "protocol_only.py"
    reader.write_text('''import hashlib,json,sys,time
from pathlib import Path
assert "--validation" in sys.argv and "--offline-frame-wait-ms" not in sys.argv
assert sys.argv[sys.argv.index("--width")+1]=="512" and sys.argv[sys.argv.index("--height")+1]=="512"
package=Path(sys.argv[sys.argv.index("--package")+1])
stats=Path(sys.argv[sys.argv.index("--stats-json")+1])
folder=Path(sys.argv[sys.argv.index("--capture-dir")+1])
adapter=dict(adapter_identity_queried=True,adapter_vendor_id=1,adapter_device_id=1,adapter_subsystem_id=0,
 adapter_luid_low=1,adapter_luid_high=0,adapter_is_software=True,driver_version="protocol-only",windows_build_number=1)
sha=hashlib.sha256(package.read_bytes()).hexdigest()
print(json.dumps(dict(event="ready",package_sha256=sha,**adapter)),flush=True)
count=0
for line in sys.stdin:
 print(line.strip(),file=sys.stderr,flush=True)
 if line.startswith("render "):
  tick=int(line.split()[1]);count+=1
  (folder/f"tick_{tick}.rgba32f").write_bytes(b"protocol-only first bytes")
  stats.write_text(json.dumps(dict(**adapter,fence_retired=True,package_sha256=sha,session_renders=count,
   frames_rendered=count,width=512,height=512,post_initialization_allocation_violation=False)))
  print(json.dumps(dict(event="rendered",ok=True,tick=tick,capture=True,stats=True,exit_code=0)),flush=True)
 elif line.strip()=="quit":
  if IGNORE_QUIT:
   while True:time.sleep(10)
  print(json.dumps(dict(event="shutdown",ok=True,fence_retired=True,session_renders=count)),flush=True)
  break
'''.replace("IGNORE_QUIT", repr(ignore_quit)))
    package = tmp_path / "protocol_only.txt"
    package.write_text("Not a native package")
    real_popen = subprocess.Popen
    processes = []
    def launch(argv, **kwargs):
        process = real_popen([sys.executable, *argv], **kwargs)
        processes.append(process)
        if failed_wait:
            wait = process.wait
            def wait_then_error(timeout=None):
                result = wait(timeout=timeout)
                if result != 0:
                    raise OSError("protocol cleanup wait failed after actual child retirement")
                return result
            process.wait = wait_then_error
        return process
    monkeypatch.setattr(native.session.subprocess, "Popen", launch)
    return reader, package, processes


def bounded_session(reader, package, folder, receipt, on_frame, **kwargs):
    return native.session._capture_session(reader, package, (0, 1), folder, receipt, on_frame,
        frame_limit=8, extent=(512, 512), validation=True, deadline=300,
        startup_seconds=30, frame_seconds=10, shutdown_seconds=10,
        cleanup_seconds=.2, graceful_quit_seconds=.1, **kwargs)


def test_r3_shared_session_caps_preserve_success_and_default_fence_policy(tmp_path, monkeypatch):
    reader, package, processes = protocol_reader(tmp_path, monkeypatch)
    monkeypatch.setattr(native.session.time, "monotonic", lambda: 0.)
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
    seen = []
    def compare(tick, path, elapsed, stats):
        assert path.read_bytes() == b"protocol-only first bytes" and stats["session_renders"] == tick + 1
        seen.append(tick)
        return {"protocol_only": True}
    body = bounded_session(reader, package, tmp_path / "capture", receipt, compare)
    assert seen == [0, 1] and receipt["frames_submitted"] == receipt["frames_captured"] == 2
    assert "offline_frame_wait_ms" not in body["stats"] and "failure_session" not in receipt
    assert not (tmp_path / "capture/commands.jsonl").exists() and processes[0].returncode == 0


@pytest.mark.parametrize("operation", ["startup", "render/readback/comparison", "comparison", "shutdown"])
def test_r3_operation_deadline_stops_at_first_expiry_with_original_bytes(tmp_path, monkeypatch, operation):
    reader, package, processes = protocol_reader(tmp_path, monkeypatch)
    clock = [0.]
    monkeypatch.setattr(native.session.time, "monotonic", lambda: clock[0])
    real_queue = native.session.queue.Queue
    class ControlledClockQueue(real_queue):
        def get(self, *args, **kwargs):
            result = super().get(*args, **kwargs)
            if isinstance(result, str):
                event = json.loads(result)["event"]
                if (operation, event) in (("startup", "ready"), ("render/readback/comparison", "rendered"), ("shutdown", "shutdown")):
                    clock[0] += 31 if event == "ready" else 11
            return result
    monkeypatch.setattr(native.session.queue, "Queue", ControlledClockQueue)
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
    def compare(*args):
        if operation == "comparison":
            clock[0] += 11
        return {"protocol_only": True}
    folder = tmp_path / "capture"
    with pytest.raises(ValueError, match="deadline expired"):
        bounded_session(reader, package, folder, receipt, compare)
    expected = "render/readback/comparison" if operation == "comparison" else operation
    assert receipt["failure_session"]["deadline_operation"] == expected
    assert processes[0].returncode == 0
    if operation == "startup":
        assert receipt["frames_submitted"] == receipt["frames_captured"] == 0
    elif operation == "shutdown":
        assert receipt["frames_submitted"] == receipt["frames_captured"] == 2
    else:
        assert receipt["frames_submitted"] == 1 and receipt["frames_captured"] == 0
        assert (folder / "tick_0.rgba32f").read_bytes() == b"protocol-only first bytes"
        assert "render 1" not in (folder / "stderr.log").read_text()


def test_r3_comparator_failure_survives_bounded_cleanup_failure(tmp_path, monkeypatch):
    reader, package, processes = protocol_reader(tmp_path, monkeypatch, ignore_quit=True, failed_wait=True)
    monkeypatch.setattr(native.session.time, "monotonic", lambda: 0.)
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
    folder = tmp_path / "capture"
    def compare(*args):
        raise ValueError("first comparator failure")
    with pytest.raises(ValueError, match="first comparator failure"):
        bounded_session(reader, package, folder, receipt, compare)
    assert receipt["frames_submitted"] == 1 and receipt["frames_captured"] == 0
    assert receipt["failure_session"]["cleanup_failure"] == "OSError"
    assert processes[0].returncode is not None
    assert receipt["first_pending"][0].read_bytes() == b"protocol-only first bytes"
    assert [row["event"] for row in receipt["sessions"][0]["events"]] == ["ready", "rendered"]
    assert (folder / "stderr.log").read_text().splitlines() == ["render 0", "quit"]


def test_r3_run_rejects_non_windows_before_compile_or_reader(tmp_path, monkeypatch):
    monkeypatch.setattr(native.sys, "platform", "linux")
    monkeypatch.setattr(native, "prepare", lambda *a: pytest.fail("platform rejection must precede preparation"))
    with pytest.raises(ValueError, match="real Windows"):
        native.run(SimpleNamespace(out=tmp_path), {})


def test_r3_checkout_authentication_binds_all_tracked_fixtures_and_rejects_edits(tmp_path, monkeypatch, subtests):
    folder = tmp_path / native.FIXTURES
    folder.mkdir(parents=True)
    names = {*native.SOURCES.values(), "dual-receiver-fhd.nwgraph", "v1-red-receiver-fhd.nwgraph", "silent-clock.song.json",
             "tracked-control.txt"}
    for name in names:
        (folder / name).write_text("authentication unit input")
    sampled_folder = tmp_path / native.sampled.FIXTURES
    sampled_folder.mkdir(parents=True)
    sampled_names = {*native.sampled.SOURCES.values(), native.sampled.CONTROL}
    for name in sampled_names:
        (sampled_folder / name).write_text("authentication unit input")
    helper = tmp_path / "tools/ci/debris_clothing_native.py"
    helper.parent.mkdir(parents=True)
    helper.write_text("# authentication unit input, not an executable caller\n")
    sampled_helper = helper.with_name("debris_sampled_init.py")
    sampled_helper.write_text("# authentication unit input, not an executable helper\n")
    workflow = tmp_path / ".github/workflows/ci.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text("# authentication unit input, not an executable workflow\n")
    manifest = tmp_path / native.MANIFEST
    manifest.parent.mkdir(parents=True)
    source = (ROOT / native.MANIFEST).read_bytes()
    manifest.write_bytes(source)
    def git(*args):
        return subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    git("add", ".")
    git("-c", "user.name=Unit Test", "-c", "user.email=unit@example.invalid", "commit", "-qm", "authentication fixture")
    monkeypatch.setattr(native, "ROOT", tmp_path)
    revision = git("rev-parse", "HEAD")
    actual = native.checkout_identity(revision)
    assert actual["revision"] == revision and actual["tree"] == git("rev-parse", "HEAD^{tree}")
    assert set(actual["fixtures"]) == ({native.FIXTURES + "/" + name for name in names} |
                                      {native.sampled.FIXTURES + "/" + name for name in sampled_names})
    assert set(actual["fixtures"].values()) == {native.sha(b"authentication unit input")}
    with pytest.raises(ValueError, match="revision differs"):
        native.checkout_identity("0" * 40)
    for changed in (folder / "tracked-control.txt", helper, sampled_helper,
                    sampled_folder / native.sampled.CONTROL, workflow):
        with subtests.test(authored_path=str(changed.relative_to(tmp_path))):
            before = changed.read_bytes()
            try:
                changed.write_bytes(before + b"changed authored input")
                with pytest.raises(ValueError, match="source changed"):
                    native.checkout_identity(revision)
            finally:
                changed.write_bytes(before)

    measured = json.loads(source)
    measured["evaluated_toolchains"][0]["empty_player_bytes"] = 156160
    measured["evaluated_toolchains"][1]["compute_fixture_bytes"] = 172032
    measured["selected_toolchain"]["selection_rationale"] = "measured byte sizes; qualification remains unverified"
    measured["unavailable_measurements"] = []
    # The real producer rewrites JSON with native line endings; neither key
    # order nor measurement formatting is part of the source-owned pin value.
    updated = (json.dumps(measured, sort_keys=True, indent=3) + "\n").replace("\n", "\r\n").encode()
    manifest.write_bytes(updated)
    assert git("diff", "--name-only", "HEAD", "--", *native.SOURCE_ROOTS) == native.MANIFEST
    assert native.checkout_identity(revision) == actual

    mutations = [
        (("selected_toolchain", "compiler_version"), "0.0.0"),
        (("selected_toolchain", "linker_version"), "0.0.0"),
        (("evaluated_toolchains", 0, "compiler_version"), "0.0.0"),
        (("evaluated_toolchains", 1, "linker_version"), "0.0.0"),
        (("pinned_dependencies", "dxc_version"), "0.0.0"),
        (("build_profiles", "release", "compiler_flags"), []),
        (("reproducibility_policy", "require_two_clean_dir_hash_match"), False),
        (("intended_minimum_windows_build",), "10.0.0.0"),
        (("schema_version",), "0"),
        (("manifest_version",), "0"),
        (("required_feature_manifest_ref",), "changed.json"),
        (("evaluated_toolchains", 0, "toolchain_id"), "msvc-ltcg"),
        (("evaluated_toolchains",), measured["evaluated_toolchains"][:1]),
        (("reproducibility_policy", "require_brepro_flag"), 1),
        (("reproducibility_policy", "require_brepro_flag"), 1.0),
        (("build_profiles", "release", "player_exceptions_enabled"), 0),
        (("build_profiles", "release", "player_exceptions_enabled"), 0.0),
    ]
    for path, value in mutations:
        with subtests.test(pin_path=path, value=value):
            mutated = deepcopy(measured)
            target = mutated
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            manifest.write_text(json.dumps(mutated))
            with pytest.raises(ValueError, match="source-owned toolchain pins|toolchain identity"):
                native.checkout_identity(revision)

    bad_json = [
        b"{", b"[]",
        source.replace(b'"schema_version": "1.0.0",',
                       b'"schema_version": "wrong", "schema_version": "1.0.0",', 1),
        source.replace(b'"require_brepro_flag": true,',
                       b'"require_brepro_flag": false, "require_brepro_flag": true,', 1),
        source.replace(b'"require_brepro_flag": true,', b'"require_brepro_flag": NaN,', 1),
    ]
    for index, raw in enumerate(bad_json):
        with subtests.test(malformed_case=index):
            assert raw != source
            manifest.write_bytes(raw)
            with pytest.raises(ValueError):
                native.checkout_identity(revision)
    manifest.unlink()
    with pytest.raises(ValueError, match="missing ordinary source-owned toolchain manifest"):
        native.checkout_identity(revision)
    manifest.write_bytes(source)
    monkeypatch.setattr(native.time, "monotonic", lambda: 21.)
    with pytest.raises(ValueError, match="setup deadline"):
        native.checkout_identity(revision, deadline=20.)


def test_r3_workflow_binding_requires_selected_plan_and_current_attempt(monkeypatch):
    import product_plan
    plan = {"id": "d" * 64, "revision": "a" * 40, "tree": "b" * 40,
            "jobs": {"windows-native-proofs": True}, "groups": {"core": True},
            "release_samples": {"debris-village-study": {"unit": "selected"}}}
    checked = []
    monkeypatch.setattr(product_plan, "check", lambda value: checked.append(deepcopy(value)))
    monkeypatch.setenv("PLAN", json.dumps(plan))
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    identity = {key: plan[key] for key in ("revision", "tree")}
    assert native.workflow_identity(identity) == {"plan": "d" * 64, "run": "42", "attempt": "2"}
    assert checked == [plan]
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "0")
    with pytest.raises(ValueError, match="run or attempt"):
        native.workflow_identity(identity)
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    plan["release_samples"].clear()
    monkeypatch.setenv("PLAN", json.dumps(plan))
    with pytest.raises(ValueError, match="did not select"):
        native.workflow_identity(identity)


@pytest.mark.parametrize("first_failure", [None, "image1"])
def test_r3_caller_passes_only_the_finite_r3_sessions_and_shared_caps(tmp_path, monkeypatch, first_failure):
    args = SimpleNamespace(out=tmp_path, revision="a" * 40)
    reader = tmp_path / "unit-reader"
    packages = {role: tmp_path / (role + ".nwp") for role in native.SOURCES}
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0,
               "revision": args.revision, "tree": "b" * 40, "fixtures": {"unit": "c" * 64}}
    clock = [0.]
    monkeypatch.setattr(native.time, "monotonic", lambda: clock[0])
    def authenticate(*values):
        assert values[-1] == 20. and receipt["phase"] == "native input authentication"
        clock[0] += 1
        return reader
    monkeypatch.setattr(native, "authenticate_native", authenticate)
    monkeypatch.setattr(native, "checkout_identity", lambda *a, **k: {key: receipt[key] for key in ("revision", "tree", "fixtures")})
    seen = []
    def frame(role, tick, path, state):
        if role == first_failure:
            raise ValueError("first caller comparison failure")
        width, height = native.EXTENTS[role]
        # Protocol inventory only; these bytes are not a native frame.
        result = {"bytes": width * height * 16, "sha256": native.host.digest(path)}
        state.setdefault("records", {})[role, tick] = {"path": path, "measurement": result}
        return result
    monkeypatch.setattr(native, "check_frame", frame)
    def capture(actual_reader, package, ticks, folder, actual_receipt, callback, **options):
        role = tuple(native.TICKS)[len(seen)]
        assert actual_reader == reader and package == packages[role] and tuple(ticks) == native.TICKS[role]
        assert actual_receipt is receipt and folder == tmp_path / role
        assert options == {"frame_limit": 8, "deadline": 300., "extent": native.EXTENTS[role], "validation": True,
                           "startup_seconds": 30, "frame_seconds": 10, "shutdown_seconds": 10,
                           "cleanup_seconds": 15, "graceful_quit_seconds": 5}
        seen.append(role)
        folder.mkdir()
        body = {"events": [], "captures": []}
        receipt["sessions"].append(body)
        for count, tick in enumerate(ticks, 1):
            receipt["frames_submitted"] += 1
            path = folder / f"tick_{tick}.rgba32f"
            path.write_bytes(b"not a native image")
            (folder / "stats.json").write_text(json.dumps({"frames_rendered": count}))
            result = callback(tick, path, count, {})
            body["captures"].append(result)
            receipt["frames_captured"] += 1
            clock[0] += 1
        return body
    monkeypatch.setattr(native.session, "_capture_session", capture)
    if first_failure:
        with pytest.raises(ValueError, match="first caller comparison failure"):
            native.observe(args, receipt, reader, packages, None)
        assert seen == ["image0", "image1"] and receipt["frames_submitted"] == 2 and receipt["frames_captured"] == 1
    else:
        native.observe(args, receipt, reader, packages, None)
        assert seen == list(native.TICKS) and receipt["frames_submitted"] == receipt["frames_captured"] == 8
        assert receipt["native"]["raw_capture_bytes"] == native.RAW_BYTES and receipt["phase"] == "complete"
    assert receipt["native"]["setup_seconds"] == 1 and receipt["native"]["setup_started_before_authentication"]


def test_r3_native_error_precedes_evidence_write_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(native.sys, "platform", "win32")
    monkeypatch.setattr(native, "prepare", lambda *a: (None, None, None))
    monkeypatch.setattr(native.sampled, "prepare", lambda *a: {})
    receipt = {}
    def observe(*args):
        receipt["native"] = {}
        raise ValueError("first native failure")
    def save(*args):
        raise OSError("evidence file unavailable")
    monkeypatch.setattr(native, "observe", observe)
    monkeypatch.setattr(native, "save_evidence", save)
    with pytest.raises(ValueError, match="first native failure"):
        native.run(SimpleNamespace(out=tmp_path), receipt)
    assert receipt["evidence_save_error"] == {"type": "OSError", "message": "evidence file unavailable"}
