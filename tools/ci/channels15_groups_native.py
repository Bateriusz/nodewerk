"""Exact-source Windows sessions for the neutral two-group engine contract."""

import argparse
from functools import partial
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

import bunt_raster_native as host
import common_reader_transfer as reader_proof
import debris_retained_geometry as guard
from channels15_native import static_codes
import development
import payload
import product_plan as pp
import retained_geometry_native as spatial_proof
import runner_budget
from production_distribution import object_json

import channels15_group_shader_roles as shaders
import nw03_compiler as compiler


ROOT = host.ROOT
FIXTURES = ROOT / "fixtures/graphs/channels15"
SPEC = "two-group-lit-spec.json"
SPEC_HASH = "db34746378dc74c6d9e6e37de7985f341b2a11d9ce43ebd5ea810ccd8cf80f89"
SELECTOR = "tests/test_ci_channels15_groups.py::test_two_group_source_and_neutral_windows"
FOCUSED_ROLE = "explicit-two-group-source.v1"
WORK_SECONDS, CLEANUP_SECONDS = 340, 20
FOCUSED_SETUP_SECONDS = 480
COMMAND_POLL_SECONDS = 1
COMMAND_HEARTBEAT_SECONDS = 15
COMMAND_TAIL_BYTES = 2048
INPUTS = {
    "neutral": ("neutral-two-group", "dddc9a1a58eeb348416b73674cb176a16f50433c8e6e39ffb9517386cb3dd144", (96, 96)),
    "edited": ("neutral-two-group-edited", "50c513f41bd1632015056e5427ef4df73f8648898ffe9562f4e86f18a3ab302c", (96, 96)),
    "source": ("source-two-group", "d9c5360d8cc30ebd150b0ca36405178fb59319c8fc6b9967c698126f16a2db08", (256, 192)),
}
SESSIONS = (
    ("seek", "neutral", (6000, 21000, 6000)),
    ("reload", "neutral", (6000, 6000)),
    ("cold", "edited", (6000,)),
    ("source", "source", (85434, 114782)),
)


def require(condition, reason):
    if not condition:
        raise ValueError("two-group native: " + reason)


def hash_json(path):
    return object_json(spatial_proof.bounded_file(path, 4*1024**2))


def fixture(name, expected_hash):
    path = FIXTURES / name
    require(host.digest(path) == expected_hash, "pinned source or control differs: " + name)
    return path


def inputs(source):
    spec = hash_json(fixture(SPEC, SPEC_HASH))
    require([len(spec["groups"][f"neutral:{tick}"]["controls"]) for tick in (6000, 21000)] == [15, 18]
            and len(spec["hot_edit"]["controls"]) == 4, "frozen neutral control inventory differs")
    if source:
        require([len(spec["groups"][f"source:{tick}"]["controls"]) for tick in (85434, 114782)] == [20, 20],
                "frozen source control inventory differs")
    selected = tuple(INPUTS) if source else ("neutral", "edited")
    graphs = {mode: fixture(INPUTS[mode][0] + ".nwgraph", INPUTS[mode][1]) for mode in selected}
    return graphs, spec


def check_pixels(raw, spec, mode, tick):
    extent = INPUTS[mode][2]
    pixels = static_codes(raw, extent)
    looked_up = spec["hot_edit"]["controls"] if mode == "edited" else spec["groups"][f"{mode}:{tick}"]["controls"]
    expected = [item["after"] for item in looked_up] if mode == "edited" else looked_up
    observed = []
    for row in expected:
        x, y = row["pixel"]
        actual = pixels[x + extent[0]*y]
        require(all(abs(a-b) <= 2 for a, b in zip(actual, row["rgba8"], strict=True)),
                f"{mode} tick {tick} at ({x},{y}) differs: {actual}")
        observed.append({"pixel": [x, y], "rgba8": list(actual)})
    return observed


def compare_edit(before, edited, spec):
    before_codes = static_codes(before, INPUTS["neutral"][2])
    edited_codes = static_codes(edited, INPUTS["edited"][2])
    values = []
    for row in spec["hot_edit"]["controls"]:
        x, y = row["before"]["pixel"]
        source, target = before_codes[x + 96*y], edited_codes[x + 96*y]
        require(all(abs(a-b) <= 2 for a, b in zip(source, row["before"]["rgba8"], strict=True)),
                f"unedited control ({x},{y}) differs")
        observed = max(abs(a-b) for a, b in zip(source[:3], target[:3], strict=True))
        require(abs(observed - row["max_rgb_delta"]) <= 4, f"edited color did not change at ({x},{y})")
        values.append({"pixel": [x, y], "max_rgb_delta": observed})
    return values


def check_edit(packages):
    before, original_roles, _ = packages["neutral"]
    after, edited_roles, _ = packages["edited"]
    require((before.resources, before.parameters, before.root_signatures, before.initialization, before.frame) ==
            (after.resources, after.parameters, after.root_signatures, after.initialization, after.frame),
            "edited image changed the retained bank or schedule")
    changed = [left.generated.entry_point for left, right in zip(original_roles, edited_roles, strict=True)
               if left.generated.hlsl != right.generated.hlsl]
    require(changed == ["RetainedImageWorkCS"], "edit did not affect exactly the auxiliary image role")


def ordinary_child(request_path):
    request = hash_json(request_path)
    mode, source = request["mode"], Path(request["source"])
    folder = request_path.parent
    require(host.digest(source) == INPUTS[mode][1], "ordinary compiler source changed")
    tools = request["tools"]
    guard.verify_tools(tools)
    helper = Path(tools["nw02"]["path"])
    dxc = tools["dxc"]["path"]
    compiled = compiler.compile_generated_shader
    with compiler._verified_nw02_executable(helper, helper.parent, expected_hash=tools["nw02"]["sha256"]), \
         patch.object(compiler, "compile_generated_shader", wraps=compiled) as calls:
        compiler.compile_package(source, folder / "package.nwp", dxc_executable=dxc, report_path=folder / "compile.json")
    host.save(folder / "producer.json", {"shader_requests": shaders.COUNTS[mode][0], "actual_compiles": calls.call_count})
    guard.verify_tools(tools)


def compile_ordinary(mode, source, out, tools, work, cleanup):
    # Capture sessions exclusively create their own directories under out.
    folder = out / ("compile-" + mode)
    folder.mkdir()
    request = folder / "request.json"
    host.save(request, {"mode": mode, "source": str(source), "tools": tools})
    process = None
    detail = {}
    with (folder / "command.log").open("w", encoding="utf-8") as log:
        try:
            work.remaining(f"launch ordinary {mode} compiler")
            process = subprocess.Popen([sys.executable, str(Path(__file__)), "--compile-arm", str(request)],
                                       cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            code = process.wait(timeout=work.remaining(f"finish ordinary {mode} compiler"))
            require(code == 0, f"ordinary {mode} compiler exited {code}")
            work.remaining(f"finish ordinary {mode} compiler")
        finally:
            guard.cleanup_process(process, cleanup, detail, tree=True)
    return folder


def bounded_command(work, arguments, *, cwd, log):
    stage = Path(log).stem
    host.command(arguments, cwd=cwd, log=log, timeout=work.remaining("run " + stage))
    work.remaining("finish " + stage)


def command_notice(message):
    try:
        print(message, flush=True)
    except (OSError, ValueError):
        # A closed console does not supersede the child result or evidence.
        pass


def command_progress(log, stage, offset):
    # Read a bounded tail without changing the child's original evidence stream.
    try:
        with log.open("rb") as file:
            end = file.seek(0, os.SEEK_END)
            if end <= offset:
                return offset
            start = max(offset, end - COMMAND_TAIL_BYTES)
            file.seek(start)
            tail = file.read(end - start).decode("utf-8", errors="replace")
    except OSError:
        return offset
    if start > offset:
        command_notice(f"PROGRESS focused {stage} omitted_console_bytes={start - offset}")
    for line in tail.splitlines():
        command_notice(f"[{stage}] {line}")
    return end


def setup_command(work, cleanup, arguments, *, cwd, log, timeout=360):
    log = Path(log)
    stage = log.stem
    process = None
    argv = [str(arg) for arg in arguments]
    command = json.dumps(argv)
    started = time.monotonic()
    offset = None
    try:
        remaining = work.remaining("launch " + stage)
        command_notice(f"START focused {stage} work_seconds={min(timeout, remaining):.3f} argv={command}")
        with log.open("w", encoding="utf-8") as file:
            file.write(command + "\n")
            file.flush()
            offset = file.buffer.tell()
            process = subprocess.Popen(argv, cwd=cwd, stdout=file, stderr=subprocess.STDOUT)
            expires = min(work.expires, time.monotonic() + timeout)
            heartbeat = started + COMMAND_HEARTBEAT_SECONDS
            while True:
                left = expires - time.monotonic()
                if left <= 0:
                    raise subprocess.TimeoutExpired(argv, min(timeout, remaining))
                try:
                    code = process.wait(timeout=min(left, COMMAND_POLL_SECONDS))
                    break
                except subprocess.TimeoutExpired:
                    offset = command_progress(log, stage, offset)
                    now = time.monotonic()
                    if now >= heartbeat:
                        command_notice(f"PROGRESS focused {stage} elapsed={now - started:.3f}s log_bytes={offset}")
                        heartbeat = now + COMMAND_HEARTBEAT_SECONDS
            offset = command_progress(log, stage, offset)
            require(code == 0, f"{stage} exited {code}")
            work.remaining("finish " + stage)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        status = "timeout" if isinstance(error, subprocess.TimeoutExpired) else str(error)
        code = process.poll() if process is not None else None
        command_notice(f"FAIL focused {stage} elapsed={time.monotonic() - started:.3f}s "
                       f"exit={code} reason={status} argv={command}")
        raise
    finally:
        guard.cleanup_process(process, cleanup, {}, tree=True)
        if offset is not None:
            command_progress(log, stage, offset)
    command_notice(f"END focused {stage} elapsed={time.monotonic() - started:.3f}s exit=0")


def frame_mode(session, base_mode, index):
    return "edited" if session == "reload" and index == 1 else base_mode


def check_sequence(mode, ticks, frames, results, spec):
    if mode == "seek":
        require(frames[0] == frames[-1] and frames[0] != frames[1], "A reentry or ordinary B motion differs")
    elif mode == "reload":
        require(frames[0] == results["seek"][0] and frames[0] != frames[1], "reload did not preserve first A")
        compare_edit(*frames, spec)
    elif mode == "cold":
        require(frames[0] == results["reload"][1], "hot C and cold C differ")
    require(len(frames) == len(ticks), "incomplete named session")


def capture_sessions(reader, packages, spec, scratch, evidence, work, receipt):
    selected = SESSIONS if "source" in packages else SESSIONS[:-1]
    results = {}
    frame_budget = sum(len(ticks) for _, _, ticks in selected)
    for session, mode, ticks in selected:
        work.remaining("start session " + session)
        print(f"START two-group {session} {ticks}", flush=True)
        started = time.monotonic()
        dest = evidence / session
        dest.mkdir()
        frames = []

        def capture(tick, path):
            work.remaining(f"verify {session} tick {tick}")
            index = len(frames)
            require(tick == ticks[index], "unexpected native tick order")
            raw = path.read_bytes()
            (dest / f"frame-{index}.rgba32f").write_bytes(raw)
            check_pixels(raw, spec, frame_mode(session, mode, index), tick)
            frames.append(raw)
            if len(frames) == len(ticks):
                check_sequence(session, ticks, frames, results, spec)
            work.remaining(f"retain {session} tick {tick}")

        run = scratch / session
        loaded = (packages["edited"], 37) if session == "reload" else None
        body = host.capture_session(reader, packages[mode], ticks, run, receipt, work.expires,
                                    validation=True, extent=INPUTS[mode][2], frame_budget=frame_budget,
                                    reload_after_first=loaded, observe_native_failure=True, on_frame=capture,
                                    warp_only=True)
        work.remaining("complete session " + session)
        require(body["return_code"] == 0, "native reader did not retire")
        for i, captured in enumerate(body["captures"]):
            captured["file"] = f"{session}/frame-{i}.rgba32f"
        shutil.copyfile(run / "stats.json", dest / "stats.json")
        results[session] = frames
        print(f"END two-group {session} ({time.monotonic() - started:.3f}s)", flush=True)
    require(receipt["frames_submitted"] == receipt["frames_captured"] == frame_budget,
            "wrong exact submitted and captured inventory")


def package_record(graphs, package_dir, tools, deadline=None):
    data = {}
    for mode, source in graphs.items():
        if deadline is not None:
            deadline.remaining("re-lower " + mode)
        folder = package_dir / mode
        raw = spatial_proof.bounded_file(folder / "package.nwp", 64*1024**2)
        model, roles, identity = shaders.source_package(source, raw, INPUTS[mode][2], mode)
        report = hash_json(folder / "compile.json")
        require(report["source_graph"]["canonical_semantic_digest"] == identity and
                report["source_graph"]["semantic_digest_test_identity"] is False,
                "ordinary compiler report differs from independently reopened source")
        version = model.capability.toolchain_dxc_version
        require(version in tools["dxc_banner"], "ordinary compiler version differs from pinned Windows tools")
        producer = hash_json(folder / "producer.json")
        unique = len({(role.generated.hlsl, role.generated.target, role.generated.entry_point) for role in roles})
        require(producer == {"shader_requests": len(roles), "actual_compiles": unique},
                "ordinary compile/cache accounting differs from source roles")
        data[mode] = model, roles, identity
    check_edit(data)
    return data


def retain_failure(out, scratch, deadline):
    candidates = [p for p in scratch.rglob("*")
                  if p.is_file() and not p.is_symlink() and p.stat().st_size <= 1024**2
                  and (p.suffix in (".log", ".rgba32f") or p.name in ("events.json", "stats.json", "dump.txt"))]
    latest = sorted(candidates, key=lambda p: p.stat().st_mtime_ns, reverse=True)[:12]
    for path in latest:
        target = out / "first-failure" / path.relative_to(scratch)
        deadline.call("create diagnostics directory", target.parent.mkdir, parents=True, exist_ok=True)
        deadline.call("retain first-failure evidence", shutil.copyfile, path, target)


def active_tools(bound, toolchain, deadline):
    observed = dict(bound["tools"])
    dxc = Path(observed["dxc"]["path"])
    require(observed["dxc"] == toolchain["files"]["dxc.exe"], "selected DXC differs from pinned toolchain")
    for name in shaders.DXC_FILES[1:]:
        registered = toolchain["files"][name]
        path = dxc.parent / name
        require(path.resolve() == Path(registered["path"]).resolve() and path.is_file() and not path.is_symlink(),
                "selected DXC library location differs: " + name)
        observed[name] = registered
    guard.verify_tools(observed, deadline)
    return observed


def seal_payload(out, context, plan, deadline):
    if plan is None:
        inventory = deadline.call("inventory focused payload", payload.inventory, out)
        record = {"role": FOCUSED_ROLE, "identity": context, "files": inventory}
    else:
        record = deadline.call("inventory neutral payload", payload.bind, out, plan, pp.RETAINED_GROUPS_ROLE)
    guard.seal(out / payload.FILE, record, deadline)
    if plan is not None:
        def output():
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
                print("digest=" + pp.digest(record), file=file)
        deadline.call("publish neutral payload digest", output)


def observe(out, scratch, bound, tools, context, *, source, started=None, plan=None):
    if started is None:
        started = time.monotonic()
    work = guard.Deadline(started + WORK_SECONDS, "two-group work")
    terminal = guard.Deadline(started + WORK_SECONDS + CLEANUP_SECONDS, "two-group cleanup and seal")
    previous_deadline = host._command_deadline
    host._command_deadline = work.expires
    receipt = {"status": "failed", "identity": context, "binding": bound,
               "frames_submitted": 0, "frames_captured": 0, "sessions": [],
               "work_seconds_limit": WORK_SECONDS, "cleanup_seconds_limit": CLEANUP_SECONDS}
    print("START two-group source, roles and native runs (340s work / 20s cleanup and seal)", flush=True)
    active_deadline = work
    try:
        graphs, spec = work.call("authenticate selected graphs and controls", inputs, source)
        observed = active_tools(bound, tools, work)
        # Bytes can share an ordinary producer cache within one package. The
        # expected cache below starts empty and never reads producer artifacts.
        package_dir = out / "packages"
        package_dir.mkdir()
        for mode, graph in graphs.items():
            print(f"START ordinary two-group {mode} package", flush=True)
            elapsed = time.monotonic()
            folder = compile_ordinary(mode, graph, scratch, observed, work, terminal)
            target = package_dir / mode
            target.mkdir()
            for name in ("package.nwp", "compile.json", "producer.json"):
                work.call("retain compiler evidence", shutil.copyfile, folder / name, target / name)
            print(f"END ordinary two-group {mode} package ({time.monotonic() - elapsed:.3f}s)", flush=True)
        helper = Path(bound["tools"]["nw02"]["path"])
        with compiler._verified_nw02_executable(helper, helper.parent, expected_hash=bound["tools"]["nw02"]["sha256"]):
            packages = work.call("bind ordinary packages to independent source", package_record,
                                 graphs, package_dir, tools, work)
        expected = out / "expected"
        expected.mkdir()
        replay = scratch / "replay"
        replay.mkdir()
        print("START two-group exact Windows shader slot comparisons", flush=True)
        replay_start = time.monotonic()
        guard.verify_tools(observed, work)
        def produce(shader, blob, token):
            return shaders.capture_expected_role(shader, blob, token, expected, replay,
                                                 bound["tools"]["dxc"]["path"], partial(bounded_command, work))
        receipt["roles"] = work.call("check all actual and resealed donor slots", shaders.compare_roles,
                                     packages, expected, tools, produce=produce)
        guard.verify_tools(observed, work)
        print(f"END two-group exact Windows shader slot comparisons ({time.monotonic() - replay_start:.3f}s)",
              flush=True)
        capture_sessions(Path(bound["tools"]["reader"]["path"]),
                         {mode: package_dir / mode / "package.nwp" for mode in graphs}, spec, scratch, out, work, receipt)
        guard.verify_tools(observed, work)
        work.remaining("finish native observations")
        receipt["work_seconds"] = time.monotonic() - started
        receipt["status"] = "passed"
        active_deadline = terminal
        guard.seal(out / "receipt.json", receipt, terminal)
        seal_payload(out, context, plan, terminal)
        print(f"END two-group proof ({time.monotonic() - started:.3f}s including receipt)", flush=True)
    except Exception as error:
        receipt.update(status="failed", failure=str(error), first_operation=active_deadline.operation)
        try:
            (out / payload.FILE).unlink(missing_ok=True)
            retain_failure(out, scratch, terminal)
        except Exception as secondary:
            receipt["secondary_failure"] = str(secondary)
        try:
            guard.save_failure(out / "receipt.json", receipt)
        except Exception as secondary:
            print(f"Secondary two-group receipt error: {secondary}", file=sys.stderr, flush=True)
        print(f"FAIL two-group {active_deadline.operation}: {error}", file=sys.stderr, flush=True)
        raise
    finally:
        host._command_deadline = previous_deadline


def hosted_context(plan):
    require(plan.get("retained_groups_pair") is True and plan.get("hosted_render_policy") == "bounded-v1",
            "plan does not select the bounded two-group proof")
    return {**reader_proof.spatial_identity(plan), "owner": pp.NATIVE_RASTER_BASE}


def stage_spatial(out, spatial, reader, plan):
    expected = reader_proof.spatial_identity(plan)
    receipt, tools = reader_proof.validate_observed_reader(spatial, reader, expected)
    proof = out / "reader"
    proof.mkdir()
    for name in spatial_proof.SPATIAL_FILES:
        if name != reader_proof.OBJECTS:
            shutil.copyfile(spatial / name, proof / name)
    sources = hash_json(proof / "source-files.json")
    host.save(proof / reader_proof.OBJECTS, reader_proof.source_objects(sources))
    bound = spatial_proof.binding(proof, receipt, tools, expected)
    require(Path(bound["tools"]["reader"]["path"]).resolve() == reader,
            "unexpected successfully observed reader path")
    return bound, tools


def hosted(out, spatial, plan):
    context = hosted_context(plan)
    require(sys.platform == "win32" and os.environ.get("GITHUB_JOB") == pp.NATIVE_RASTER_BASE,
            "selected Windows raster owner required")
    require(out.resolve() == out and not out.exists(), "fresh ordinary hosted evidence root required")
    started = time.monotonic()
    out.mkdir(parents=True)
    reader = spatial.parent / (spatial.name + "-reader-build") / reader_proof.READER
    with tempfile.TemporaryDirectory(prefix="groups-hosted-") as name:
        work = Path(name)
        try:
            bound, tools = stage_spatial(out, spatial, reader, plan)
            observe(out, work, bound, tools, context, source=False, started=started, plan=plan)
        except Exception as error:
            if not (out / "receipt.json").exists():
                host.save(out / "receipt.json", {"identity": context, "status": "failed", "failure": str(error)})
            raise


def verify_sessions(bundle, receipt, packages, spec):
    selected = SESSIONS if "source" in packages else SESSIONS[:-1]
    require(len(receipt["sessions"]) == len(selected), "wrong exact native session inventory")
    results = {}
    adapter = None
    bytes_checked = 0
    for (name, mode, ticks), body in zip(selected, receipt["sessions"], strict=True):
        directory = bundle / name
        expected = {"stats.json", *(f"frame-{i}.rgba32f" for i in range(len(ticks)))}
        require({p.name for p in directory.iterdir()} == expected, "native session has missing or extra evidence")
        input_sha = host.digest(bundle / "packages" / mode / "package.nwp")
        final_sha = host.digest(bundle / "packages" / frame_mode(name, mode, len(ticks)-1) / "package.nwp")
        require(body["package_sha256"] == input_sha and body["return_code"] == 0
                and body["d3d12_debug_layer_requested"] is True
                and isinstance(body["command"], list)
                and body["command"].count("--software-adapter-only") == 1, "wrong or unsuccessful WARP native session")
        events = body["events"]
        identity = guard.adapter_identity(events[0], input_sha, "ready")
        adapter = adapter or identity
        require(identity == adapter, "native WARP adapter changed between sessions")
        render_events = events[1:-1]
        if name == "reload":
            reload = render_events.pop(1)
            require(body["reload"] == reload and reload["event"] == "reload" and reload["ok"] is True and
                    reload["requires_device_recreation"] is False and reload["exit_code"] == 0 and
                    reload["package_sha256"] == final_sha and type(reload["reused_resources"]) is int and
                    reload["reused_resources"] > 0 and reload["executed_init_dispatches"] == 37 and
                    reload["skipped_init_dispatches"] == 0, "wrong hot-reload package or INIT replay")
        else:
            require("reload" not in body, "unexpected reload on an independent session")
        require(events[-1] == {"event": "shutdown", "ok": True, "fence_retired": True,
                               "session_renders": len(ticks)}, "native shutdown did not retire")
        frames = []
        width, height = INPUTS[mode][2]
        for i, (tick, event, capture) in enumerate(zip(ticks, render_events, body["captures"], strict=True)):
            host.check_rendered(event, tick)
            path = directory / f"frame-{i}.rgba32f"
            measured = host.scan_capture(path, extent=(width, height))
            measured["file"] = path.relative_to(bundle).as_posix()
            require(capture == {"tick": tick, **measured}, "native capture receipt differs from retained bytes")
            raw = spatial_proof.bounded_file(path)
            check_pixels(raw, spec, frame_mode(name, mode, i), tick)
            frames.append(raw)
            bytes_checked += len(raw)
        stats = object_json(spatial_proof.checked_bytes(directory / "stats.json", body["stats_sha256"]))
        require(guard.adapter_identity(stats, final_sha, None) == adapter and stats["fence_retired"] is True and
                stats["session_renders"] == stats["frames_rendered"] == len(ticks) and
                (stats["width"], stats["height"]) == (width, height) and
                stats["post_initialization_allocation_violation"] is False,
                "wrong final package, native stats or fence observation")
        check_sequence(name, ticks, frames, results, spec)
        results[name] = frames
    require(adapter is not None and receipt["adapter"] == adapter
            and bytes_checked == (2457600 if "source" in packages else 884736)
            and receipt["frames_submitted"] == receipt["frames_captured"] == sum(map(len, results.values())),
            "native retained bytes or stable adapter inventory differs")


def verify_observations(bundle, context, bound, tools, *, source):
    receipt = hash_json(bundle / "receipt.json")
    require(receipt["status"] == "passed" and receipt["identity"] == context and receipt["binding"] == bound
            and receipt["work_seconds_limit"] == WORK_SECONDS and receipt["cleanup_seconds_limit"] == CLEANUP_SECONDS
            and spatial_proof.elapsed(receipt["work_seconds"], WORK_SECONDS), "foreign, failed or expired proof")
    graphs, spec = inputs(source)
    packages = bundle / "packages"
    require({p.name for p in packages.iterdir()} == set(graphs), "wrong ordinary package inventory")
    for name in graphs:
        require({p.name for p in (packages / name).iterdir()} == {"compile.json", "producer.json", "package.nwp"},
                "wrong ordinary package evidence membership")
    models = package_record(graphs, packages, tools)
    require(receipt["roles"] == shaders.compare_roles(models, bundle / "expected", tools),
            "source-derived exact shader slots or negative comparisons differ")
    verify_sessions(bundle, receipt, models, spec)
    print("Independently checked two-group source, all shader slots, and native frame retirement.", flush=True)


def verify_hosted(bundle, plan):
    expected = hosted_context(plan)
    names = {"reader", "receipt.json", "packages", "expected", "ci-payload.json", "seek", "reload", "cold"}
    require({p.name for p in bundle.iterdir()} == names, "wrong neutral two-group proof inventory")
    proof = bundle / "reader"
    require({p.name for p in proof.iterdir()} == set(spatial_proof.SPATIAL_FILES), "wrong reader proof inventory")
    spatial = reader_proof.spatial_identity(plan)
    receipt, tools = reader_proof.validate_spatial_provenance(proof, spatial, verify_sources=False)
    sources = hash_json(proof / "source-files.json")
    require(hash_json(proof / reader_proof.OBJECTS) == reader_proof.source_objects(sources), "wrong reader Git objects")
    bound = spatial_proof.binding(proof, receipt, tools, spatial)
    verify_observations(bundle, expected, bound, tools, source=False)


def focused_identity():
    context = development.context()
    require(context["role"] == "focused-tests" and context["event"] == "workflow_dispatch"
            and context["source_sha"] == context["head_sha"] and re.fullmatch(r"[a-f0-9]{40}", context["base_sha"])
            and os.environ.get("GITHUB_JOB") == "focused-tests", "authenticated focused Windows source required")
    require(SELECTOR in development.selectors(os.environ["FOCUSED_TESTS_JSON"]), "exact source selector required")
    return {**context, "selector": SELECTOR}


def focused_reader(directory, scratch, context):
    started = time.monotonic()
    previous_deadline = host._command_deadline
    work = guard.Deadline(started + FOCUSED_SETUP_SECONDS - CLEANUP_SECONDS, "focused private reader setup")
    cleanup = guard.Deadline(started + FOCUSED_SETUP_SECONDS, "focused setup retirement")
    run = partial(setup_command, work, cleanup)
    host._command_deadline = work.expires
    print(f"START private focused reader setup ({FOCUSED_SETUP_SECONDS}s bounded)", flush=True)
    directory.mkdir()
    try:
        bootstrap = Path(os.environ["RUNNER_TEMP"]) / "nw01-bootstrap-provenance.json"
        selected_dxc = shutil.which("dxc.exe")
        require(selected_dxc is not None, "pinned Windows DXC is missing")
        dxc = Path(selected_dxc).resolve()
        tools = work.call("verify local pinned tools", host.toolchain, ROOT, bootstrap, dxc, context["source_sha"])
        powershell = (
            "$ErrorActionPreference = 'Stop'; "
            "$capability = Get-WindowsCapability -Online | "
            "Where-Object { $_.Name -like 'Tools.Graphics.DirectX*' } | Select-Object -First 1; "
            "if ($null -eq $capability) { throw 'Windows Graphics Tools unavailable' }; "
            "if ($capability.State -ne 'Installed') { Add-WindowsCapability -Online -Name $capability.Name }"
        )
        run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", powershell],
            cwd=ROOT, log=directory / "graphics-tools.log")
        slots = runner_budget.build_slots()
        runtime = scratch / "runtime"
        run(["cmake", "--preset", "clang-cl-dev", "-B", runtime], cwd=ROOT, log=directory / "runtime-configure.log")
        run(["cmake", "--build", runtime, "--target", "nw_package_player_fixture",
             "nw_graph_cli", "--parallel", str(slots)], cwd=ROOT, log=directory / "runtime-build.log")
        staging = scratch / "reader-evidence"
        staging.mkdir()
        try:
            reader = work.call("build one private proof reader", host.build_reader, ROOT, runtime, staging, tools,
                               build_slots=slots, run=run)
        finally:
            for name in ("reader-configure.log", "reader-build.log", "reader-CMakeCache.txt",
                         "reader-CMakeCXXCompiler.cmake"):
                if (staging / name).is_file():
                    shutil.copyfile(staging / name, directory / name)
        helper = runtime / "nw_graph_cli.exe"
        raw_tools = {name: {"path": str(path), "sha256": host.digest(path)}
                     for name, path in (("reader", reader), ("nw02", helper), ("dxc", dxc))}
        require(raw_tools["dxc"] == tools["files"]["dxc.exe"], "private proof compiler differs")
        with compiler._verified_nw02_executable(helper, runtime, expected_hash=raw_tools["nw02"]["sha256"]):
            work.remaining("verify existing private graph helper")
        host.save(directory / "toolchain.json", tools)
        shutil.copyfile(bootstrap, directory / "bootstrap-provenance.json")
        closure = ("CMakeLists.txt", "CMakePresets.json", "src", "tools", "schemas", "cmake", "shaders",
                   "fixtures/graphs/golden-field-digests.json", "fixtures/graphs/channels15")
        sources = {p: host.digest(ROOT / p) for p in host.git(ROOT, "ls-files", "--", *closure).splitlines()}
        host.save(directory / "source-files.json", sources)
        host.save(directory / reader_proof.OBJECTS, reader_proof.source_objects(sources))
        work.remaining("seal private reader setup evidence")
        bound = {"identity": context, "tools": raw_tools, "slots": slots,
                 "setup_seconds": time.monotonic() - started, "setup_seconds_limit": FOCUSED_SETUP_SECONDS,
                 "bootstrap_sha256": host.digest(directory / "bootstrap-provenance.json"),
                 "toolchain_sha256": host.digest(directory / "toolchain.json"),
                 "source_files_sha256": host.digest(directory / "source-files.json")}
        host.save(directory / "setup.json", bound)
        work.remaining("complete private reader setup")
        print(f"END private focused reader setup ({time.monotonic() - started:.3f}s)", flush=True)
        return bound, tools
    finally:
        host._command_deadline = previous_deadline


def focused_source(out):
    require(sys.platform == "win32", "explicit source qualification requires Windows")
    context = focused_identity()
    require(out.resolve() == out and not out.exists(), "fresh focused evidence root required")
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="groups-focused-") as name:
        try:
            # Windows TEMP can spell a parent with an 8.3 alias. The digest
            # helper verifies containment against the canonical private root.
            scratch = Path(name).resolve(strict=True)
            bound, tools = focused_reader(out / "reader", scratch, context)
            observe(out, scratch, bound, tools, context, source=True)
        except Exception as error:
            if not (out / "receipt.json").exists():
                host.save(out / "receipt.json", {"identity": context, "status": "failed", "failure": str(error)})
                print(f"FAIL private focused reader setup: {error}", file=sys.stderr, flush=True)
            raise


def verify_focused(bundle, focused_receipt):
    run = hash_json(focused_receipt)
    require(run["schema"] == "nodewerk-focused-tests-v1" and run["exit_code"] == 0
            and run["selection_failure"] is None and SELECTOR in run["requested"]
            and SELECTOR in run["collected"] and run["results"][SELECTOR] ==
            {"setup": "passed", "call": "passed", "teardown": "passed"},
            "focused runner did not complete the exact source selector")
    context = {**run["identity"], "selector": SELECTOR}
    require(context["role"] == "focused-tests" and context["event"] == "workflow_dispatch" and
            context["source_sha"] == context["head_sha"] == host.git(ROOT, "rev-parse", "HEAD") and
            context["tree"] == host.git(ROOT, "rev-parse", "HEAD^{tree}") and
            re.fullmatch(r"[a-f0-9]{40}", context["base_sha"]) and
            all(re.fullmatch(r"[1-9][0-9]{0,19}", context[key]) for key in ("run_id", "run_attempt")),
            "focused receipt belongs to a different source or attempt")
    require({p.name for p in bundle.iterdir()} ==
            {"reader", "receipt.json", "packages", "expected", payload.FILE, *[row[0] for row in SESSIONS]},
            "wrong exact source payload inventory")
    require(hash_json(bundle / payload.FILE) ==
            {"role": FOCUSED_ROLE, "identity": context, "files": payload.inventory(bundle)},
            "focused payload source, attempt, or bytes differ")
    reader = bundle / "reader"
    require({p.name for p in reader.iterdir()} == {
        "bootstrap-provenance.json", "toolchain.json", "source-files.json", reader_proof.OBJECTS, "setup.json",
        "graphics-tools.log", "runtime-configure.log", "runtime-build.log", "reader-configure.log",
        "reader-build.log", "reader-CMakeCache.txt", "reader-CMakeCXXCompiler.cmake",
    }, "wrong focused reader setup evidence membership")
    bound = hash_json(reader / "setup.json")
    require(bound["identity"] == context and bound["setup_seconds_limit"] == FOCUSED_SETUP_SECONDS and
            spatial_proof.elapsed(bound["setup_seconds"], FOCUSED_SETUP_SECONDS - CLEANUP_SECONDS)
            and type(bound["slots"]) is int and bound["slots"] > 0, "focused reader setup identity or limit differs")
    for member, field in (("toolchain.json", "toolchain_sha256"), ("source-files.json", "source_files_sha256"),
                          ("bootstrap-provenance.json", "bootstrap_sha256")):
        require(host.digest(reader / member) == bound[field], "focused reader provenance bytes differ")
    sources = hash_json(reader / "source-files.json")
    require(hash_json(reader / reader_proof.OBJECTS) == reader_proof.source_objects(sources),
            "focused reader source Git objects differ")
    bootstrap = hash_json(reader / "bootstrap-provenance.json")
    tools = hash_json(reader / "toolchain.json")
    require(bootstrap["source_commit"] == context["source_sha"]
            and tools["bootstrap_sha256"] == bound["bootstrap_sha256"]
            and bound["tools"]["dxc"] == tools["files"]["dxc.exe"], "focused bootstrap or DXC binding differs")
    for row in bound["tools"].values():
        spatial_proof.require_hash(row["sha256"])
    verify_observations(bundle, context, bound, tools, source=True)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) == 2 and args[0] == "--compile-arm":
        ordinary_child(Path(args[1]))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("hosted", "verify-hosted", "verify-focused"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--spatial", type=Path)
    parser.add_argument("--focused-receipt", type=Path)
    options = parser.parse_args(args)
    if options.mode == "verify-focused":
        if options.focused_receipt is None:
            parser.error("verify-focused requires --focused-receipt")
        verify_focused(options.directory, options.focused_receipt)
        return
    plan = json.loads(os.environ["PLAN"])
    pp.check(plan)
    if options.mode == "hosted":
        if options.spatial is None:
            parser.error("hosted requires --spatial")
        hosted(options.directory.absolute(), options.spatial.resolve(), plan)
    else:
        verify_hosted(options.directory, plan)


if __name__ == "__main__":
    main()
