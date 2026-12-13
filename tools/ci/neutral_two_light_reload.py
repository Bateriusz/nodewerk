"""Observe and independently verify the current neutral two-light reload role.

The historical channels15 witness is unchanged. The caller must authenticate
the exact successful owner upload (ID and service digest) before invoking the
verifier and supply separate trusted digests for this receipt and the earlier
same-attempt spatial reader observation.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import sys
import tempfile
import time

import channels15_native as legacy
import common_reader_transfer as reader_proof
import debris_retained_geometry as guard
import nwp_package as nwp
import payload
import product_plan as pp
import rebind_package
from production_distribution import object_json

host, compiler, retained = legacy.host, legacy.compiler, legacy.retained
ROLE = "neutral-two-light-reload.v1"
RECEIPT = "receipt.json"
TICK = 6000
EXTENT = (96, 96)
DISPATCHES = 25
FRAMES = 3
SESSIONS = 2
# Existing channels15 per-command budget and capture cleanup reserve. These
# are provisional limits on this opt-in witness, not new shipping limits.
WORK_SECONDS = legacy.COMMAND_SECONDS
CLEANUP_SECONDS = host.CLEANUP_SECONDS
SOURCES = legacy.TWO_LIGHT_SOURCES
INPUTS = {name: legacy.TWO_LIGHT_HASHES[name] for name in
          (*(source + ".nwgraph" for source in SOURCES), "two-light-spec.json")}
ARM_NAMES = ("hot", "cold")
FRAME_PATHS = ("hot/before-edit.rgba32f", "hot/tick_6000.rgba32f", "cold/tick_6000.rgba32f")
SPATIAL_FILES = (*reader_proof.FILES, reader_proof.OBJECTS, "bootstrap-provenance.json")
EVIDENCE_FILES = {
    *INPUTS, *(f"spatial/{name}" for name in SPATIAL_FILES),
    *(source + suffix for source in SOURCES for suffix in (".nwp", "-compile.json")),
    *FRAME_PATHS, *(f"{arm}/{name}" for arm in ARM_NAMES for name in ("stats.json", "events.json")),
}


def need(condition, reason):
    if not condition:
        raise ValueError("neutral two-light reload: " + reason)


def sha256(value):
    need(type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value), "malformed evidence digest")
    return value


def file_bytes(path, maximum=16 * 1024**2):
    need(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= maximum,
         f"missing, linked or oversized evidence member {path.name}")
    return path.read_bytes()


def identity(plan):
    need(plan.get("neutral_two_light_reload") is True
         and plan.get("hosted_render_policy") == "bounded-v1",
         "plan does not select the current bounded neutral role")
    expected = reader_proof.spatial_identity(plan)
    need(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", expected["repository"]),
         "invalid repository identity")
    return {**expected, "role": ROLE, "owner": pp.NATIVE_RASTER_BASE}


def ready_adapter(event, package_sha):
    return guard.adapter_identity(event, package_sha, "ready")


def observed_adapter(spatial):
    # The earlier, independently bound receipt is an actual successful
    # observation of these exact reader bytes, not a producer-supplied label.
    need(type(spatial.get("sessions")) is list and len(spatial["sessions"]) == 3,
         "unexpected spatial reader session inventory")
    adapters = [ready_adapter(session["events"][0], sha256(session["package_sha256"]))
                for session in spatial["sessions"]]
    need(all(row == adapters[0] for row in adapters) and spatial["adapter"] == adapters[0],
         "inconsistent earlier queried WARP adapter")
    return adapters[0]


def spatial_binding(directory, spatial, tools, expected):
    bootstrap = file_bytes(directory / "bootstrap-provenance.json")
    # Windows PowerShell may emit a UTF-8 BOM in this upstream receipt.
    provenance = object_json(bootstrap.removeprefix(b"\xef\xbb\xbf"))
    need(legacy.sha(bootstrap) == spatial["bootstrap_sha256"] == tools["bootstrap_sha256"]
         and provenance["source_commit"] == expected["revision"] and provenance["schema_version"] == "1",
         "spatial reader bootstrap is foreign")
    return {
        "spatial_sha256": legacy.sha(file_bytes(directory / RECEIPT)),
        "reader_sha256": sha256(spatial["reader"]["sha256"]),
        "reader_profile": reader_proof.PROFILE,
        "toolchain_sha256": sha256(spatial["toolchain_sha256"]),
        "adapter": observed_adapter(spatial),
    }


def input_spec(folder):
    for name, expected in INPUTS.items():
        raw = file_bytes(folder / name)
        need(legacy.sha(raw) == expected
             and raw == file_bytes(legacy.FIXTURES / name),
             "wrong frozen neutral source or control: " + name)
    return object_json(file_bytes(folder / "two-light-spec.json"))


def package_pair(folder, *, rebind_work=None):
    """Lower from the checked-out fixtures, never producer expectations."""
    models, records = [], []
    for name in SOURCES:
        graph = folder / (name + ".nwgraph")
        document = compiler.load_graph(legacy.FIXTURES / graph.name)
        need(document.nodes["render"].version == "6.0.0" and retained.read(document).version == 5,
             "expected ordinary source6 to wire5 lowering")
        raw = file_bytes(folder / (name + ".nwp"))
        model = nwp.decode_package(raw, allow_dev=False)
        report = object_json(file_bytes(folder / (name + "-compile.json")))
        program = legacy.check_source_package(document, model, report, static=True, extent=EXTENT)
        need(len(model.resources) == 40 and len(model.root_signatures) == 10,
              "two-light source changed the fixed allocation")
        canonical = report["source_graph"]["canonical_semantic_digest"]
        if rebind_work is not None:
            checked = rebind_package.rebind_raster(legacy.FIXTURES / graph.name, raw, rebind_work / (name + ".nwp"))
            need(checked["canonical_semantic_digest"] == canonical
                 and checked["semantic_digest_test_identity"] is False,
                 "package does not reconstruct from independent canonical source")
        models.append((model, program))
        records.append({"package_sha256": legacy.sha(raw), "canonical_semantic_digest": canonical})
    (original, initial_program), (edited, edited_program) = models
    need(legacy.check_two_light_edit(original, edited, initial_program, edited_program) == DISPATCHES,
         "wrong full-bank reload inventory")
    return records


def path_matches(value, expected):
    # Windows path syntax must remain unambiguous when replayed on Linux.
    return (type(value) is str
            and PureWindowsPath(value).is_absolute()
            and PureWindowsPath(value) == PureWindowsPath(expected))


def replay(folder, receipt, packages, spatial, binding, spec):
    """Recheck raw observations, not the producer's claimed summaries."""
    need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAMES
         and all(type(receipt[k]) is int for k in ("frames_submitted", "frames_captured"))
         and type(receipt["sessions"]) is list and len(receipt["sessions"]) == SESSIONS,
         "expected exact 0 to 3 frames in two independent sessions")
    adapter = binding["adapter"]
    need(receipt["adapter"] == adapter, "sessions disagree with the earlier queried reader")
    initial, edited = (row["package_sha256"] for row in packages)
    run_dirs = []
    for index, (arm, session) in enumerate(zip(ARM_NAMES, receipt["sessions"], strict=True)):
        start_sha = initial if arm == "hot" else edited
        frames = FRAME_PATHS[:2] if arm == "hot" else FRAME_PATHS[2:]
        expected_name = SOURCES[index] + ".nwp"
        need(type(session["events"]) is list and len(session["events"]) == (5 if arm == "hot" else 3)
             and session["events"] == json.loads(file_bytes(folder / arm / "events.json"))
             and type(session["return_code"]) is int and session["return_code"] == 0
             and session["package_sha256"] == start_sha and session["d3d12_debug_layer_requested"] is True,
             "incorrect session identity, event inventory or process retirement")
        argv = session["command"]
        need(type(argv) is list and len(argv) == 16 and all(type(arg) is str for arg in argv),
             "wrong reader command shape")
        run_dir = PureWindowsPath(argv[12]).parent
        run_dirs.append(run_dir)
        need(path_matches(argv[0], spatial["reader"]["path"])
             and run_dir.name == "run"
             and path_matches(argv[2], run_dir.parent / "unsealed" / expected_name)
             and argv[1] == "--package" and argv[3:9] == [
                 "--session", "--allow-software-adapter", "--width", "96", "--height", "96"]
             and argv[9] == "--stats-json" and argv[11] == "--capture-dir"
             and PureWindowsPath(argv[12]).name == arm
             and path_matches(argv[10], PureWindowsPath(argv[12]) / "stats.json")
             and argv[13:] == ["--validation", "--software-adapter-only", "--observe-native-failure"],
             "wrong reader command, extent or capture role")
        events = session["events"]
        need(ready_adapter(events[0], start_sha) == adapter, "current reader queried another adapter")
        if arm == "hot":
            loaded = events[2]
            expected_load = {
                "event": "reload", "ok": True, "requires_device_recreation": False,
                "exit_code": 0, "package_sha256": edited,
                "executed_init_dispatches": DISPATCHES, "skipped_init_dispatches": 0,
            }
            need(session.get("reload") == loaded
                 and all(type(loaded.get(k)) is type(v) and loaded[k] == v for k, v in expected_load.items())
                 and type(loaded.get("reused_resources")) is int and loaded["reused_resources"] > 0,
                 "hot edit did not replay the exact full INIT bank without recreation")
            rendered = (events[1], events[3])
        else:
            need("reload" not in session, "cold load must start a new session")
            rendered = (events[1],)
        need(events[-1] == {"event": "shutdown", "ok": True, "fence_retired": True,
                             "session_renders": len(frames)}, "session did not retire its final fence")
        for event, path, capture in zip(rendered, frames, session["captures"], strict=True):
            host.check_rendered(event, TICK)
            expected_capture = host.scan_capture(folder / path, extent=EXTENT)
            claimed_path = PureWindowsPath(argv[12]) / PureWindowsPath(path).name
            need(path_matches(capture.get("file"), claimed_path)
                 and capture == {**expected_capture, "file": capture["file"], "tick": TICK},
                 "raw frame or capture-role identity differs")
        raw = file_bytes(folder / arm / "stats.json")
        stats = object_json(raw)
        need(legacy.sha(raw) == session["stats_sha256"]
             and guard.adapter_identity(stats, edited, None) == adapter
             and stats["fence_retired"] is True
             and stats["post_initialization_allocation_violation"] is False
             and (stats["width"], stats["height"]) == EXTENT
             and all(type(stats[k]) is int for k in ("width", "height", "session_renders", "frames_rendered"))
             and stats["session_renders"] == stats["frames_rendered"] == len(frames),
             "wrong package, counters, extent or retired readback")
    need(run_dirs[0] == run_dirs[1], "the two isolated sessions do not share one witnessed run")
    raw_frames = [file_bytes(folder / name) for name in FRAME_PATHS]
    pixels = {name: legacy.check_two_light(raw, spec, SOURCES[0 if index == 0 else 1])
              for index, (name, raw) in enumerate(zip(FRAME_PATHS, raw_frames, strict=True))}
    compared = legacy.check_reload(*raw_frames, frame_bytes=96 * 96 * 16)
    need(receipt["semantic_controls"] == pixels and receipt["edited_comparison"] == compared,
         "producer pixel or hot/cold summary disagrees with raw evidence")


def verify(folder, plan, expected_receipt, expected_spatial):
    expected = identity(plan)
    need(folder.resolve() == folder.absolute() and
         {p.relative_to(folder).as_posix() for p in folder.rglob("*")}
         == EVIDENCE_FILES | {RECEIPT, "spatial", *ARM_NAMES}, "wrong or incomplete role directory")
    raw = file_bytes(folder / RECEIPT)
    need(legacy.sha(raw) == sha256(expected_receipt), "receipt digest differs from the direct producer output")
    receipt = object_json(raw)
    need(all(receipt.get(k) == v for k, v in expected.items()) and receipt["status"] == "pass",
         "foreign, unselected or failed neutral two-light evidence")
    counts = receipt["counts_at_entry"]
    need(type(counts) is list and len(counts) == 3 and all(type(x) is int and x == 0 for x in counts),
         "neutral role inherited nonzero counters")
    times = receipt["times"]
    need(set(times) == {"prepare", "compile", "capture", "seal", "total"}
         and all(type(value) in (float, int) and math.isfinite(value) and 0 <= value <= WORK_SECONDS
                 for value in times.values())
         and abs(sum(times[key] for key in ("prepare", "compile", "capture", "seal")) - times["total"]) < 1e-5,
         "wrong or over-budget phase timings")
    members = {name: legacy.sha(file_bytes(folder / name)) for name in sorted(EVIDENCE_FILES | {RECEIPT})}
    need(members == {**receipt["files"], RECEIPT: expected_receipt}
         and set(receipt["files"]) == EVIDENCE_FILES, "wrong or incomplete sealed payload inventory")
    spatial_folder = folder / "spatial"
    need(legacy.sha(file_bytes(spatial_folder / RECEIPT)) == sha256(expected_spatial),
         "reader provenance differs from the prior successful spatial observation")
    spatial, tools = reader_proof.validate_spatial_provenance(spatial_folder,
          {k: v for k, v in expected.items() if k not in ("role", "owner")}, verify_sources=False)
    sources = object_json(file_bytes(spatial_folder / "source-files.json"))
    need(object_json(file_bytes(spatial_folder / reader_proof.OBJECTS)) == reader_proof.source_objects(sources),
         "reader source Git objects differ")
    binding = spatial_binding(spatial_folder, spatial, tools, expected)
    need(receipt["reader_binding"] == binding, "reader binding differs from the earlier successful observation")
    spec = input_spec(folder)
    with tempfile.TemporaryDirectory(prefix="neutral-two-light-replay-") as work:
        packages = package_pair(folder, rebind_work=Path(work))
    need(packages == receipt["packages"], "producer package identities differ from independent lowering")
    replay(folder, receipt, packages, spatial, binding, spec)


def build(out, spatial_dir, dxc, runtime, plan):
    started = time.monotonic()
    work_end = started + WORK_SECONDS
    expected = identity(plan)
    need(sys.platform == "win32" and os.environ.get("GITHUB_JOB") == expected["owner"],
         "actual Windows raster-owner execution required")
    need(out.resolve() == out and not out.exists(), "fresh ordinary evidence output required")
    reader = spatial_dir.parent / (spatial_dir.name + "-reader-build") / reader_proof.READER
    foreign = {k: v for k, v in expected.items() if k not in ("role", "owner")}
    spatial, tools = reader_proof.validate_observed_reader(spatial_dir, reader, foreign)
    binding = spatial_binding(spatial_dir, spatial, tools, expected)
    need(Path(spatial["reader"]["path"]).resolve() == reader
         and Path(tools["files"]["dxc.exe"]["path"]).resolve() == dxc,
         "reader or DXC is outside the completed spatial observation")
    executables = {"reader": {"path": str(reader), "sha256": binding["reader_sha256"]}}
    for name in ("dxc.exe", "dxcompiler.dll", "dxil.dll"):
        executables[name] = tools["files"][name]
        need(Path(executables[name]["path"]).resolve() == dxc.parent / name, "foreign DXC distribution")
    guard.verify_tools(executables)
    scratch, stage = out / "run", out / "unsealed"
    scratch.mkdir(parents=True)
    stage.mkdir()
    receipt = {**expected, "status": "stopped", "counts_at_entry": [0, 0, 0],
               "frames_submitted": 0, "frames_captured": 0, "sessions": [], "semantic_controls": {}}
    print("START neutral two-light reload: two builds, three 96x96 frames, two WARP sessions", flush=True)
    try:
        for name in INPUTS:
            shutil.copyfile(legacy.FIXTURES / name, stage / name)
        spec = input_spec(stage)
        proof = stage / "spatial"
        proof.mkdir()
        for name in SPATIAL_FILES:
            if name != reader_proof.OBJECTS:
                shutil.copyfile(spatial_dir / name, proof / name)
        sources = object_json(file_bytes(proof / "source-files.json"))
        (proof / reader_proof.OBJECTS).write_bytes(guard.encoded(reader_proof.source_objects(sources)))
        prepared = time.monotonic()
        print("START neutral two-light package compilation", flush=True)
        with compiler._verified_nw02_executable(runtime / "nw_graph_cli.exe", runtime) as (helper, helper_sha):
            env = {**os.environ, "NW_CI_SHARED_DIGEST_HELPER": str(helper), "NW_CI_SHARED_DIGEST_SHA256": helper_sha,
                   "NW_CI_SHARED_DIGEST_SOURCE": expected["revision"]}
            for name in SOURCES:
                host.command([sys.executable, host.ROOT / "tools/nodewerkc.py", "compile-package",
                              stage / (name + ".nwgraph"), stage / (name + ".nwp"),
                              "--dxc", dxc, "--report", stage / (name + "-compile.json")],
                             cwd=host.ROOT, log=scratch / (name + "-compile.log"),
                             timeout=legacy.remaining(work_end), env=env)
        receipt["packages"] = packages = package_pair(stage)
        compiled = time.monotonic()
        print(f"END neutral two-light package compilation ({compiled - prepared:.2f} s)", flush=True)
        edit = stage / (SOURCES[1] + ".nwp")
        receipt["adapter"] = binding["adapter"]
        for index, arm in enumerate(ARM_NAMES):
            print("START neutral two-light " + arm, flush=True)
            folder = scratch / arm
            host.capture_session(
                reader, stage / (SOURCES[index] + ".nwp"),
                (TICK, TICK) if arm == "hot" else (TICK,), folder, receipt, work_end,
                extent=EXTENT, frame_budget=FRAMES, reload_after_first=(edit, DISPATCHES) if arm == "hot" else None,
                validation=True, warp_only=True, observe_native_failure=True,
                on_frame=lambda tick, path: legacy.check_two_light(
                    file_bytes(path), spec, SOURCES[0 if path.name == "before-edit.rgba32f" else 1]))
            legacy.remaining(work_end)
            target = stage / arm
            target.mkdir()
            for name in ("events.json", "stats.json", f"tick_{TICK}.rgba32f",
                         *(("before-edit.rgba32f",) if arm == "hot" else ())):
                shutil.copyfile(folder / name, target / name)
            print("END neutral two-light " + arm, flush=True)
        captured = time.monotonic()
        raw_frames = [file_bytes(stage / name) for name in FRAME_PATHS]
        receipt["semantic_controls"] = {
            name: legacy.check_two_light(raw, spec, SOURCES[0 if index == 0 else 1])
            for index, (name, raw) in enumerate(zip(FRAME_PATHS, raw_frames, strict=True))}
        receipt["edited_comparison"] = legacy.check_reload(*raw_frames, frame_bytes=96 * 96 * 16)
        replay(stage, receipt, packages, spatial, binding, spec)
        guard.verify_tools(executables)
        input_spec(stage)
        need(spatial_binding(proof, spatial, tools, expected) == binding,
             "staged spatial provenance differs from the earlier observation")
        receipt["reader_binding"] = binding
        receipt["files"] = payload.inventory(stage)
        need(set(receipt["files"]) == EVIDENCE_FILES, "wrong sealed role inventory")
        end = time.monotonic()
        receipt["times"] = {"prepare": prepared - started, "compile": compiled - prepared,
                            "capture": captured - compiled, "seal": end - captured, "total": end - started}
        receipt["status"] = "pass"
        legacy.remaining(work_end)
        encoded = guard.encoded(receipt)
        (stage / RECEIPT).write_bytes(encoded)
        legacy.remaining(work_end)
        stage.rename(out / "evidence")
        try:
            legacy.remaining(work_end)
        except Exception:
            (out / "evidence" / RECEIPT).unlink(missing_ok=True)
            raise
        print("END neutral two-light: verified three captures, two retired sessions and full 25/0 INIT reload", flush=True)
        return legacy.sha(encoded)
    except Exception as error:
        receipt.update(status="stopped", reason=str(error))
        try:
            host.save(scratch / "failure.json", receipt)
        except OSError:
            pass
        print(f"FAIL neutral two-light: {error}", file=sys.stderr, flush=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("build", "verify"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--spatial", type=Path)
    parser.add_argument("--dxc", type=Path)
    parser.add_argument("--runtime-build", type=Path, default=host.ROOT / "build/clang-cl-dev")
    parser.add_argument("--expected-receipt")
    parser.add_argument("--expected-spatial-receipt")
    args = parser.parse_args()
    plan = json.loads(os.environ["PLAN"])
    pp.check(plan)
    if args.mode == "build":
        if args.spatial is None or args.dxc is None:
            parser.error("build requires --spatial and --dxc")
        digest = build(args.directory.absolute(), args.spatial.resolve(), args.dxc.resolve(),
                       args.runtime_build.resolve(), plan)
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as outputs:
            print("digest=" + digest, file=outputs)
    else:
        if not args.expected_receipt or not args.expected_spatial_receipt:
            parser.error("verify requires both trusted producer and prior spatial receipt digests")
        verify(args.directory.absolute(), plan, args.expected_receipt, args.expected_spatial_receipt)
        print("Verified exact neutral two-light source, same-host reader, 25/0 INIT, and raw equality.", flush=True)


if __name__ == "__main__":
    main()
