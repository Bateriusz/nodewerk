"""Historical six-box Counterorbit direct/linked FHD execution and receiving.

Run from the source revision recorded by its original receipt. Its packed-pose
and pixel oracles do not qualify the later complete RDL7 Counterorbit sample.
"""

import argparse
from contextlib import contextmanager
from dataclasses import replace
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import tempfile
import time
from unittest.mock import patch

import bunt_film_native as capture
import debris_retained_geometry as guard
import film_pe
import focused_native_setup as focused
import nw03_compiler as compiler
import nw13_film as film
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp
import payload
import production_distribution as distribution
from raster_shader_verify import RasterShaderReplay
from retained_sampling_artifact import extract
from solid_surface_shader_verify import SolidSurfaceReplay
import theta_counterorbit_pose as pose


ROOT = focused.ROOT
SAMPLE = ROOT / "samples/theta"
ROLE = "explicit-theta-counterorbit-motion.v1"
SELECTOR = "tests/test_ci_theta_counterorbit_native.py::test_counterorbit_motion_windows"
EVIDENCE = "theta-counterorbit-motion"
EXTRA_INPUTS = ("samples/theta",)
EXTENT = (1920, 1080)
TICKS = {"direct": (85434, 114782, 125216, 125217, 333912),
         "linked": (1087174, 1116522, 1126956, 1126957, 1335652)}
LIMITS = {"setup": 360, "packages": 220, "capture": 300, "seal": 20}
CAPTURE_SECONDS = {"authentication": 20, "startup": 30, "frame": 10, "shutdown": 10, "cleanup": 15, "graceful_quit": 5}
TOTAL = sum(LIMITS.values())
FRAME_COUNT = 10
RAW_BYTES = FRAME_COUNT * EXTENT[0] * EXTENT[1] * 16
MAX_BUNDLE_BYTES = 512 * 1024**2
STOCK = "2d47e79c054aa886158f59f47f54b16e7efde9619c876f228128e6b3697ba071"
PIN = "1.8.2407.7"
CLOCK_SCORE = "dc6d09cac99ea6036560b0eef42fe58217ee93662b0045d9a93de3eaf57d2620"
PROTECTED = {
    "generation11.nwgraph": "cbcce56620b50be86b236e49af2f1507e54ed6c5fa4668af4b2af65d4bf6823a",
    "grid_cascade.nwgraph": "72322b85d78db4ad65b79803865c52ee8754b50db1a7e615b63da78962178f73",
    "highway_lattice.nwgraph": "e35b6852ebc085de41683f24afef8115cc1609cac705387809bd560bc8a6bc8c",
    "interlock.nwgraph": "089ae89dc733ca1b247d3f57e3ae082cffdf3bc048ebfa462d927b5b54a51b2d",
    "long_runway.nwgraph": "c963333cd128c80979d1a5d3f0d963286697a3a454acb70b1ea4654191122291",
    "orbital_transit.nwgraph": "259a4345843c35e510968582cfa8f2e654f5e678a9f2316f7d4c75e121289059",
    "red_wells.nwgraph": "52358c3f9c18f703099cf807b62898f1339989556c152fd2e60c0feb189a0b5e",
    "theta.nwgraph": "12bbee5bc0d8bf049ef6ccbcba60a220ec314c120731e82e423e2737f9d8de79",
    "tripod_array.nwgraph": "d99fdc29fb542ad69a187508b5e7eea6f7d2c75ee1e319b1ee3cf3677af7ac1f",
    "wormhole.nwgraph": "701cc5674e4f5ceba2f91a4568f92eace72d4a69887152be8bb47d3b6994c49f",
    "theta_marker_clock.song.json": "9cc32fc6ab3f4e603b5c23aab5391f91572d9e4009cb7440afadbb7870056b6d",
    "delivery.json": "c3a777154db6e8bc184542f2ad394aabcfd18b98ea6f9248d193382f17588cbb",
    "white_flash.json": "887e76c5f3f4b51bb3c33c2b2430c49be7d526077e89f9288e89b75a5ba03ec1",
}
RGB_TOLERANCE = .015
SEAM_TICKS = (125216, 125217)
SEAM_SITE = (218, 420)
# Frozen from 3x3 interior first-hit neighborhoods. The first and last probes
# are timing controls. The 114782 static donor misses all three new surfaces.
PIXELS = {
    85434: ((1615, 732, "outer_0", "outer_2", (.107339, .166624, .159855)),),
    114782: ((1892, 308, "outer_1", None, (.190966, .068410, .037068)),
             (1207, 315, "outer_2", None, (.141687, .211510, .207879)),
             (589, 314, "outer_3", None, (.220828, .077204, .042330))),
    125216: ((1513, 420, "outer_5", "outer_2", (.756397, .219636, .074552)),
             (*SEAM_SITE, "outer_3", "outer_0", (.284114, .128268, .067908))),
    125217: ((1513, 420, "outer_5", "outer_2", (.756398, .219636, .074552)),
             (*SEAM_SITE, "outer_3", "outer_0", (.205273, .077616, .043021))),
    333912: ((294, 856, "outer_0", "outer_2", (.108344, .167673, .160632)),),
}


def need(condition, reason):
    if not condition:
        raise ValueError("Counterorbit observation: " + reason)


@contextmanager
def stage(name, limit, total):
    started = time.monotonic()
    deadline = guard.Deadline(min(started + limit, total.expires), name)
    focused.command_notice(f"START Counterorbit {name} ({limit}s)")
    try:
        yield deadline
        deadline.remaining("finish " + name)
    except Exception as error:
        focused.command_notice(f"FAIL Counterorbit {name} after {time.monotonic() - started:.3f}s: {error}")
        raise
    focused.command_notice(f"END Counterorbit {name} after {time.monotonic() - started:.3f}s")


def stock_child(document):
    """Recover the approved prior graph without accessing the author generator."""
    source = document.source_text
    text = next(line for line in source.splitlines() if line.startswith("  param scene "))
    scene = json.loads(document.nodes["film"].params["scene"][0])
    need(len(scene["objects"]) == 15 and len([t for o in scene["objects"] for t in o.get("tracks", [])]) == 13,
         "authored actor or track inventory differs")
    for index, obj in enumerate(scene["objects"][9:]):
        keys = obj.pop("tracks")
        need(obj["id"] == f"outer_{index}" and [(t["channel"], len(t["keys"])) for t in keys] ==
             [("transform.position", 696), ("transform.rotation", 48)], "wrong authored outer box tracks")
    encoded = json.dumps(scene, separators=(",", ":"), ensure_ascii=False)
    before = source.replace(text, "  param scene " + json.dumps(encoded, ensure_ascii=False), 1)
    need(sha256(before.encode()).hexdigest() == STOCK, "source outside the twelve approved tracks differs")
    old, issues = compiler.parse_graph_text(before, source_name=document.source_name)
    need(not issues, "protected stock child did not reopen")
    return old


def source_controls(directory):
    import importlib.util

    for name, digest in PROTECTED.items():
        need(capture.filehash(directory / name) == digest, "protected master, peer or score changed: " + name)
    master = compiler.load_graph(directory / "theta.nwgraph")
    actual = compiler.load_graph(directory / "counterorbit.nwgraph")
    stock = stock_child(actual)
    spec = importlib.util.spec_from_file_location("theta_sample_verify", SAMPLE / "verify_source.py")
    witness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(witness)
    ledger = focused.read(directory / "timeline.json")
    reads = []
    program = composition.read(master, observe_source=reads.append)
    witness.check_source(program, master, ledger, reads)
    need(witness.negative_controls(program, master, ledger, reads) == 7, "missing Theta clock donor")
    need(len(program.clips) == 11 and program.end == program.score_end == 6010435
         and sha256(program.score).hexdigest() == CLOCK_SCORE, "pre-existing master clock or score differs")
    selected = program.clips[3]
    need((selected.target, selected.start, selected.end, selected.local_start) ==
         ("counterorbit.nwgraph", 1001740, 1335653, 0) and selected.graph == actual.source_text,
         "ordinary master does not reopen the exact Counterorbit child")
    edges = {1001739: "generation11.nwgraph", 1001740: "counterorbit.nwgraph",
             1335652: "counterorbit.nwgraph", 1335653: "grid_cascade.nwgraph"}
    for tick, child in edges.items():
        need([cue.target for cue in program.clips if cue.start <= tick < cue.end] == [child], "wrong cut-side owner")
    overlay, = [cue for cue in program.titles if cue.start <= selected.start < cue.end]
    need(overlay.end == 1085218 and overlay.node == "flash_cross_cut", "existing white fade differs")
    for local, master_tick in zip(TICKS["direct"], TICKS["linked"], strict=True):
        need(master_tick - selected.start == local and selected.start <= master_tick < selected.end
             and not any(t.start <= master_tick < t.end for t in program.titles), "comparison tick changed or is masked")
    pixel_sources(actual, stock)
    return actual, stock, master, program


def pixel_sources(actual, stock):
    current = film.FrameOracle(actual, actual.nodes["film"])
    original = film.FrameOracle(stock, stock.nodes["film"])
    seam = {}
    for tick, rows in PIXELS.items():
        for x, y, new_hit, old_hit, expected in rows:
            rgb = []
            seam_site = tick in SEAM_TICKS and (x, y) == SEAM_SITE
            radius = 2 if seam_site else 1
            for oracle, first_hit in ((current, new_hit), (original, old_hit)):
                hits = []
                trace = oracle.renderer.trace

                def check(*args, **kw):
                    result = trace(*args, **kw)
                    hits.append(result.object_id if result else None)
                    return result

                with patch.object(oracle.renderer, "trace", check):
                    rgba, _, _ = oracle.sample(tick, (x - radius, y - radius, x + radius + 1, y + radius + 1))
                footprint = (2 * radius + 1)**2
                need(hits == [first_hit] * footprint, f"noninterior or wrong first-hit cell at {tick}/{x}/{y}")
                center = 4 * (footprint // 2)
                rgb.append(rgba[center:center + 3])
                if seam_site and oracle is current:
                    seam[tick] = rgba[center:center + 4], (min(rgba[::4]), max(rgba[::4])), expected
            need(max(abs(a - b) for a, b in zip(rgb[0], expected, strict=True)) < .000001,
                 "predeclared CPU pixel value differs")
            if tick == 114782 or tick in SEAM_TICKS:
                need(max(abs(a - b) for a, b in zip(*rgb, strict=True)) > .15, "pixel cannot discriminate stock from motion")
    before, after = SEAM_TICKS
    need(seam[before][1][0] - seam[after][1][1] > 2 * RGB_TOLERANCE,
         "outer_3 seam neighborhoods do not separate the two native tick intervals")
    for wanted, donor in ((before, after), (after, before)):
        try:
            require_pixel(seam[donor][0], seam[wanted][2], wanted, *SEAM_SITE)
        except ValueError as error:
            need(str(error) == "Counterorbit observation: native interior pixel differs at "
                 f"{wanted}/{SEAM_SITE[0]}/{SEAM_SITE[1]}", "seam transplant rejected for an unrelated reason")
        else:
            raise ValueError(f"Counterorbit seam transplant from {donor} to {wanted} passed")


def require_pixel(rgba, expected, local_tick, x, y):
    rgb, alpha = rgba[:3], rgba[3]
    need(alpha == 1 and all(abs(seen - frozen) <= RGB_TOLERANCE for seen, frozen in zip(rgb, expected, strict=True)),
         f"native interior pixel differs at {local_tick}/{x}/{y}")
    return list(rgb)


def pixel_observation(path, local_tick):
    result = []
    with path.open("rb") as stream:
        for x, y, _, _, expected in PIXELS[local_tick]:
            stream.seek(16 * (y * EXTENT[0] + x))
            rgba = struct.unpack("<4f", stream.read(16))
            result.append(require_pixel(rgba, expected, local_tick, x, y))
    return result


def studio_roundtrip(source, scratch):
    from nw08_studio import GraphEditorSession

    session = GraphEditorSession.open(source)
    before = session.semantic_digest
    scene = json.loads(session.document.nodes["film"].params["scene"][0])
    key = scene["objects"][9]["tracks"][0]["keys"][5]
    key["value"][1] += .01
    edited = session.set_parameter("film", "scene", json.dumps(scene, separators=(",", ":")))
    need(edited.valid and edited.semantic_digest != before, "Studio did not apply the editable position key")
    saved = session.save(scratch / "studio-counterorbit.nwgraph")
    reopened = GraphEditorSession.open(saved)
    need(reopened.semantic_digest == edited.semantic_digest and
         json.loads(reopened.document.nodes["film"].params["scene"][0]) == scene,
         "Studio did not reopen the authored track edit")
    restored = session.undo()
    need(restored.valid and restored.semantic_digest == before, "Studio did not undo the track edit")
    return {"actor": "outer_0", "channel": "transform.position", "tick": key["tick"],
            "baseline": before, "edited": edited.semantic_digest, "reopened": reopened.semantic_digest,
            "undone": restored.semantic_digest}


def target_for(context):
    target, = (row for row in distribution.catalog(ROOT, context["source_sha"]) if row["id"] == "sample.theta")
    need(target["graph"] == "samples/theta/theta.nwgraph", "wrong shipping source owner")
    return target


def compile_packages(out, scratch, context, tools, deadline):
    run = partial(focused.setup_command, guard.Deadline(deadline.expires - 20, "Counterorbit package work"), deadline)
    helper, dxc = tools["nw02"], tools["dxc"]["path"]
    env = {**os.environ, "NW_CI_SHARED_DIGEST_HELPER": helper["path"], "NW_CI_SHARED_DIGEST_SHA256": helper["sha256"],
           "NW_CI_SHARED_DIGEST_SOURCE": context["source_sha"]}
    guard.verify_tools(tools, deadline)
    target = target_for(context)
    # Keep the canonical source copy in the private tree. Shared setup seals
    # the complete tracked source map, including the hidden attribute file.
    inputs = scratch / "shipping-inputs"
    inputs.mkdir()
    deadline.call("stage exact tracked editable source", distribution.stage_sources, ROOT, target, inputs)
    deadline.call("authenticate editable source", distribution.verify_sources, ROOT, target, inputs)
    linked_source = distribution.film_source(target, inputs)
    out_direct = out / "direct.nwp"
    entry = [sys.executable, ROOT / "tools/nodewerkc.py"]
    run([*entry, "compile-package", linked_source.with_name("counterorbit.nwgraph"), out_direct,
         "--report", out / "direct.json", "--dxc", dxc], cwd=ROOT, log=out / "direct.log", env=env)
    exe = scratch / "nodewerk-player.exe"
    run([*entry, "export", linked_source, exe, "--render-profile", "1080p", "--dxc", dxc,
         "--film-build-dir", scratch / "shared-film-build"], cwd=ROOT, log=out / "linked.log", env=env)
    proof = out / "FHD"
    proof.mkdir()
    for member in (exe, exe.with_suffix(".export") / "film.nwp", exe.with_suffix(".export") / "composition.json"):
        deadline.call("retain " + member.name, shutil.copyfile, member, proof / member.name)
    guard.verify_tools(tools, deadline)
    return {"direct": out_direct, "linked": proof / "film.nwp"}, linked_source.parent


def observe(out, scratch, tools, packages, source_dir, receipt, deadline):
    authentication = guard.Deadline(min(time.monotonic() + CAPTURE_SECONDS["authentication"], deadline.expires),
                                    "Counterorbit capture authentication")
    guard.verify_tools(tools, authentication)
    helper = Path(tools["nw02"]["path"])
    with compiler._verified_nw02_executable(helper, helper.parent, expected_hash=tools["nw02"]["sha256"]):
        authentication.call("verify source, clock and frozen first-hit controls", source_controls, source_dir)
        receipt["studio"] = authentication.call("edit, reopen and undo the ordinary position key", studio_roundtrip,
                                                source_dir / "counterorbit.nwgraph", scratch)
    package_identity = {arm: authentication.call("bind " + arm + " package", capture.filehash, path)
                        for arm, path in packages.items()}
    receipt["packages"] = package_identity
    direct_readback = out / "direct"
    for arm, ticks in TICKS.items():
        with stage("observe " + arm, deadline.remaining("before " + arm), deadline) as session:
            receipt["first_arm"] = arm

            def on_frame(tick, path, milliseconds, _stats):
                local = tick if arm == "direct" else tick - 1001740
                before = direct_readback / f"tick_{local}.rgba32f" if arm == "linked" else None
                receipt["first_pending"] = (path, before)
                data = capture.scan_frame(path, baseline=before)
                stats = path.parent / f"tick_{tick}.stats.json"
                shutil.copyfile(path.parent / "stats.json", stats)
                result = {**data, "elapsed_ms": milliseconds, "stats_sha256": capture.filehash(stats),
                          "pixels": pixel_observation(path, local)}
                focused.command_notice(f"Counterorbit {arm} tick {tick} readback verified")
                return result

            capture._capture_session(Path(tools["reader"]["path"]), packages[arm], ticks, out / arm, receipt, on_frame,
                frame_limit=FRAME_COUNT, deadline=session.expires, validation=True,
                startup_seconds=CAPTURE_SECONDS["startup"], frame_seconds=CAPTURE_SECONDS["frame"],
                shutdown_seconds=CAPTURE_SECONDS["shutdown"], cleanup_seconds=CAPTURE_SECONDS["cleanup"],
                graceful_quit_seconds=CAPTURE_SECONDS["graceful_quit"])
    receipt.pop("first_arm", None)
    need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAME_COUNT, "wrong native frame inventory")
    need(len({row["sha256"] for row in receipt["sessions"][0]["captures"]}) == len(TICKS["direct"]),
         "a direct readback was duplicated at a distinct tick")
    guard.verify_tools(tools, deadline)


def run(out):
    context = focused.focused_context(SELECTOR)
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR], "select the single reviewed test")
    need(out.resolve() == out and not out.exists(), "fresh ordinary evidence output required")
    out.mkdir(parents=True)
    total = guard.Deadline(time.monotonic() + TOTAL, "complete Counterorbit focused command")
    receipt = {"identity": context, "status": "failed", "limits": LIMITS, "capture_limits": CAPTURE_SECONDS,
               "sessions": [], "frames_submitted": 0, "frames_captured": 0}
    phase = "setup"
    try:
        with tempfile.TemporaryDirectory(prefix="theta-counterorbit-") as temporary:
            scratch = Path(temporary).resolve()
            with stage(phase, LIMITS[phase], total) as deadline:
                binding, _ = focused.build_reader(out / "setup", scratch, context, extra_inputs=EXTRA_INPUTS,
                                                  setup_seconds=LIMITS[phase], expires=deadline.expires)
            phase = "packages"
            with stage(phase, LIMITS[phase], total) as deadline:
                packages, source_dir = compile_packages(out, scratch, context, binding["tools"], deadline)
            phase = "capture"
            with stage(phase, LIMITS[phase], total) as deadline:
                observe(out, scratch, binding["tools"], packages, source_dir, receipt, deadline)
        phase = "seal"
        with stage(phase, LIMITS[phase], total) as deadline:
            receipt["status"] = "passed"
            guard.seal(out / "receipt.json", receipt, deadline)
            focused.seal(out, ROLE, context, deadline)
    except Exception as error:
        receipt.update(status="failed", first_phase=phase, failure=str(error))
        for field in ("stats", "stderr", "commands"):
            if field in receipt.get("failure_session", {}):
                receipt["failure_session"][field] = str(receipt["failure_session"][field])
        if "first_pending" in receipt:
            receipt["first_pending"] = [str(path) if path is not None else None for path in receipt["first_pending"]]
        try:
            (out / payload.FILE).unlink(missing_ok=True)
            guard.save_failure(out / "receipt.json", receipt)
        except OSError as lost:
            error.add_note(f"Could not retain first Counterorbit failure: {lost}")
        raise


def verify_sessions(out, receipt, packages, deadline):
    direct_readback = out / "direct"
    total = 0
    distinct = set()
    need(len(receipt["sessions"]) == len(TICKS), "wrong native session inventory")
    for (arm, ticks), session in zip(TICKS.items(), receipt["sessions"], strict=True):
        folder = out / arm
        need({p.name for p in folder.iterdir()} == {"stats.json", "stderr.log", *(
            name for tick in ticks for name in (f"tick_{tick}.rgba32f", f"tick_{tick}.stats.json"))},
             "wrong closed native session membership")
        package_sha = packages[arm]
        adapter = receipt["adapter"]
        need(set(session) == {"elapsed_ms", "stats", "events", "package_sha256", "captures"}
             and session["package_sha256"] == package_sha and 0 <= session["elapsed_ms"] < LIMITS["capture"] * 1000,
             "wrong native session package or elapsed time")
        actual_terminal = capture.readback_stats(folder / "stats.json", adapter, package_sha, len(ticks), extent=EXTENT)
        need(session["stats"] == actual_terminal and capture.reader_contract._events(
            session["events"], actual_terminal, ticks, package_sha, extent=EXTENT) == adapter,
             "wrong queried adapter, event, or final fence receipt")
        for count, (tick, recorded) in enumerate(zip(ticks, session["captures"], strict=True), 1):
            local = tick if arm == "direct" else tick - 1001740
            path = folder / f"tick_{tick}.rgba32f"
            stats = folder / f"tick_{tick}.stats.json"
            first = direct_readback / f"tick_{local}.rgba32f" if arm == "linked" else None
            measured = deadline.call("independently open exact frame", capture.scan_frame, path, baseline=first)
            if arm == "direct":
                need(measured["sha256"] not in distinct, "transplanted direct readback at a distinct tick")
                distinct.add(measured["sha256"])
            capture.readback_stats(stats, adapter, package_sha, count, extent=EXTENT)
            elapsed = recorded["elapsed_ms"]
            need(type(elapsed) is int and 0 <= elapsed <= session["elapsed_ms"]
                 and recorded == {"tick": tick, **measured, "elapsed_ms": elapsed,
                                  "stats_sha256": capture.filehash(stats), "pixels": pixel_observation(path, local)},
                 "received frame, stats or first-hit RGB controls differ")
            total += measured["bytes"]
    need(total == RAW_BYTES, "incomplete raw-frame inventory")
    return total


def direct_program(document, package):
    main, errors = compiler.lower_to_fused_hlsl(document)
    need(len(main) == 1 and not errors, "ordinary direct shader source differs")
    shader = replace(main[0], execution_order=2)
    expected = [shader, replace(shader, entry_point="FilmPrepare", specialization_id=shader.specialization_id + ".prepare",
                                execution_order=0),
                replace(shader, entry_point="FilmRefit", specialization_id=shader.specialization_id + ".refit",
                        execution_order=1)]
    _, dispatch, _ = film.admit_film(document, document.nodes["film"])
    slots = {source.specialization_key: {"blob": actual.blob}
             for source, actual in zip(expected, package.shaders, strict=True)}
    rebuilt = compiler._build_package(document, expected, slots, semantic_digest=document.semantic_identity().digest,
        dxc_version=PIN, dxc_identity="dxc:" + PIN, optimization="O2", film_dispatch=dispatch)
    need(rebuilt == package and dispatch.extent == EXTENT, "ordinary direct source, pipeline, schedule or NFS1 differs")
    return expected


def verify_programs(out, target, local, documents, packages, archive, deadline):
    actual, _, master, program = documents
    linked_extent = distribution.PROFILES[0]
    linked_player = out / "FHD/nodewerk-player.exe"
    deadline.call("retain exact finished FHD files for production receiving", shutil.copytree, out / "FHD", local / "FHD")
    row = {"role": distribution.FILM_ROLE, "extent": linked_extent["extent"], "shared_build": "shared-film-build",
           "inbox_imports": distribution.pe_imports(linked_player)}
    deadline.call("verify finished ordinary master, PE, and report", distribution.verify_film,
                  target, local, linked_extent, row, archive=archive)
    direct = packages["direct"]
    linked = packages["linked"]
    need(film_pe.embedded_package(linked_player.read_bytes()) == (out / "FHD/film.nwp").read_bytes(),
         "master readback did not use the received PE's embedded package")
    source = deadline.call("independently lower ordinary direct program", direct_program, actual, direct)
    atlas = whole.overlay_atlas(program, EXTENT)
    _, _, _, _, _, generated, _ = deadline.call("independently lower linked Counterorbit roles", whole.lower_program,
                                               master, program, atlas, EXTENT)
    used = [(i, s) for i, s in enumerate(generated, 1) if s.specialization_id.startswith("cue_03.")
            or s.entry_point == "FilmCompose"]
    need([shader.entry_point for _, shader in used] == ["CSMain", "FilmPrepare", "FilmRefit", "FilmCompose"],
         "wrong linked Counterorbit and compose source roles")
    with SolidSurfaceReplay(archive=archive, expires=deadline.expires) as pinned:
        replay = RasterShaderReplay(pinned)
        for model, selection in ((direct, enumerate(source, 1)), (linked, used)):
            for slot, shader in selection:
                replay.verify(hlsl=shader.hlsl, slot=slot, actual_dxil=model.shaders[slot - 1].blob,
                              entry_point=shader.entry_point, target=shader.target, thread_group=shader.thread_group,
                              family=shader.family)
        need(pinned.checked_slots == 7, "missing actual Windows program comparisons")
        return pinned.metrics()


def receive(out, context, archive, original_project, deadline):
    expected = {"setup", "FHD", "direct", "linked", "receipt.json", "direct.nwp", "direct.json", "direct.log",
                "linked.log", payload.FILE}
    need({p.name for p in out.iterdir()} == expected and {p.name for p in (out / "FHD").iterdir()} ==
         {"nodewerk-player.exe", "film.nwp", "composition.json"}, "wrong focused payload inventory")
    focused.verify_setup(out / "setup", context, extra_inputs=EXTRA_INPUTS, setup_seconds=LIMITS["setup"])
    receipt = focused.read(out / "receipt.json")
    need(set(receipt) == {"identity", "status", "limits", "capture_limits", "sessions", "adapter", "packages", "studio",
                         "frames_submitted", "frames_captured"}
         and receipt["identity"] == context and receipt["status"] == "passed" and receipt["limits"] == LIMITS
         and receipt["capture_limits"] == CAPTURE_SECONDS and receipt["frames_submitted"] ==
         receipt["frames_captured"] == FRAME_COUNT, "actual source, finite budgets or successful receipt differ")
    files = {"direct": out / "direct.nwp", "linked": out / "FHD/film.nwp"}
    packages = {key: nwp.decode_package(path.read_bytes(), allow_dev=False) for key, path in files.items()}
    identities = {key: capture.filehash(path) for key, path in files.items()}
    need(receipt["packages"] == identities and all(model.capability.toolchain_identity == "dxc:" + PIN
         for model in packages.values()), "packages changed or differ from pinned Windows compiler")
    target = target_for(context)
    with tempfile.TemporaryDirectory(prefix="theta-counterorbit-receive-") as name:
        local = Path(name)
        distribution.stage_sources(ROOT, target, local)
        distribution.verify_sources(ROOT, target, local)
        documents = deadline.call("authenticate all source, cuts and frozen controls", source_controls,
                                  distribution.film_source(target, local).parent)
        direct_source = distribution.film_source(target, local).with_name("counterorbit.nwgraph")
        need(receipt["studio"] == deadline.call("independently reopen the Studio edit", studio_roundtrip, direct_source, local),
             "received Studio edit, reopen or undo differs")
        direct_report = focused.read(out / "direct.json")
        need(direct_report["source_graph"]["sha256"] == capture.filehash(direct_source)
             and direct_report["toolchain"]["identity"] == "dxc:" + PIN, "foreign direct compiler report")
        program_proof = verify_programs(out, target, local, documents, packages, archive, deadline)
        source = deadline.call("decode exact pinned source cube, placement and motion records", pose.source_motion, original_project)
        stock = documents[1]
        geometry = {}
        for arm, model in packages.items():
            portable = arm == "linked"
            (_, recipes, bounds, scene, settings, _), *_ = film.admit_film(stock, stock.nodes["film"], portable_scene=portable)
            abi = film.packed_scene(scene, recipes, bounds, settings["rendering"]["epsilon"], portable_scene=portable)
            packed = pose.read_model_pose(model)
            pose.protected_rows(packed, abi)
            geometry[arm] = deadline.call("verify all packed poses in " + arm, pose.verify_poses, packed, source)
            if arm == "direct":
                geometry[arm]["negative_controls"] = pose.negative_controls(packed, abi, source)
        size = verify_sessions(out, receipt, identities, deadline)
    return {"identity": context, "programs": program_proof, "poses": geometry, "observed_frames": FRAME_COUNT,
            "observed_bytes": size, "adapter": receipt["adapter"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact_zip", type=Path)
    parser.add_argument("service_metadata", type=Path, help="original Actions get-artifact metadata for this exact ID")
    parser.add_argument("--artifact-id", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--attempt", required=True)
    parser.add_argument("--archive", type=Path, required=True, help="authenticated Linux DXC archive")
    parser.add_argument("--original-project", type=Path, default=pose.ORIGINAL)
    options = parser.parse_args(argv)
    deadline = guard.Deadline(time.monotonic() + 900, "independent Counterorbit custody and replay")
    metadata = focused.read(options.service_metadata)
    archive_digest = metadata["digest"]
    need(re.fullmatch(r"[1-9][0-9]{0,19}", options.artifact_id) and str(metadata["id"]) == options.artifact_id
         and str(metadata["workflow_run"]["id"]) == options.run and metadata["expired"] is False
         and re.fullmatch(r"sha256:[a-f0-9]{64}", archive_digest)
         and options.artifact_zip.stat().st_size == metadata["size_in_bytes"] <= MAX_BUNDLE_BYTES
         and "sha256:" + deadline.call("hash original service ZIP", capture.filehash, options.artifact_zip) == archive_digest,
         "foreign, modified or oversized original service ZIP")
    with tempfile.TemporaryDirectory(prefix="theta-counterorbit-archive-") as name:
        root = Path(name) / "unpacked"
        extract(options.artifact_zip, root, deadline, max_size=MAX_BUNDLE_BYTES)
        out = root / "evidence" / EVIDENCE
        receipt = root / "focused-receipt.json"
        need({p.name for p in root.iterdir()} == {"evidence", "focused-receipt.json"}
             and {p.name for p in out.parent.iterdir()} == {EVIDENCE}, "unexpected focused artifact role")
        expected = {"repository": options.repository, "base_sha": options.base,
                    "run_id": options.run, "run_attempt": options.attempt}
        context = focused.receive(out, receipt, ROLE, SELECTOR, expected)
        need(focused.read(receipt)["requested"] == focused.read(receipt)["collected"] == [SELECTOR]
             and metadata["name"] == f'focused-tests-{context["pr_number"]}-{context["source_sha"]}-{options.attempt}',
             "service artifact name or exact selected collection differs")
        checked = receive(out, context, options.archive, options.original_project, deadline)
    print(json.dumps({"artifact_id": options.artifact_id, "archive_sha256": archive_digest, **checked}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
