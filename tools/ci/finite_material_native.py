"""Bounded Common material/shadow producer and independent focused receiver."""
from __future__ import annotations

import argparse
from dataclasses import asdict
from functools import partial
import inspect
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bunt_raster_native as native
import focused_native_setup as focused
import finite_material_pixels as pixels
from finite_material_pixels import need
import finite_material_source as source
import finite_material_receipt as proof
from finite_material_receipt import ARMS, CLEANUP, LIMITS, MIB, PHASES, bounded, quota
from joint_material_native import FIXED_DXC_EXE
import nw03_compiler as compiler
import payload
from point_shadow_native import same_structure
from point_shadow_reference import digest, encoded
import rebind_package
import runner_budget
from screen_layer_subtract_native import owned_environment, verify_reader_inputs
from solid_surface_shader_verify import ARCHIVE_SHA256, ARCHIVE_SIZE, shared_replay_archive, SolidSurfaceReplay

ROOT = source.ROOT
ROLE = "focused-finite-material.v1"
TEST = "tests/focused_windows_finite_material.py"
SELECTOR = TEST + "::test_finite_material_shadow_native"
INPUTS = (source.FIXTURE, TEST)
TOOLS = ("dxc", "dxcompiler.dll", "dxil.dll")
SCRIPT = Path(__file__).resolve()


def compiler_tools(prepared):
    return {"nw02": prepared["nw02"], **{key: prepared["tools"]["files"][name]
            for key, name in zip(TOOLS, focused.DXC_FILES, strict=True)}}


def context():
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR],
         "select the exact finite witness alone")
    return focused.focused_context(SELECTOR)


def export(stage, arm, tools, work):
    folder = stage / arm
    folder.mkdir()
    graph = folder / "source.nwgraph"
    graph.write_bytes(source.sources()[arm])
    helper = tools["nw02"]
    # The helper creates temporary digest inputs next to its executable.
    # Keep even these writes out of the prepared runtime shared by the reader.
    private = Path.cwd()
    exe = private / "nw_graph_cli.exe"
    shutil.copyfile(helper["path"], exe)
    with compiler._verified_nw02_executable(exe, exe.parent, expected_hash=helper["sha256"]):
        roles, record = work.call("freeze actual role sources", source.lower, arm)
        native.save(folder / "roles.json", record)
        for shader in roles:
            (folder / (shader.entry_point + ".hlsl")).write_bytes(shader.hlsl.encode())
        print(f"START finite export {arm} O2 {record['semantic']}", flush=True)
        # Compiler staging belongs to the worker, including after cancellation.
        work.call("ordinary export " + arm, compiler.compile_package, graph, private / "scene.nwp",
                  report_path=private / "build.json", dxc_executable=tools["dxc"]["path"], optimization="O2")
    work.call("check package, report and source", proof.arm_files, stage, arm, roles, record, exports=private)


def retain_export(private, folder):
    """Transfer the two finalized outputs after the worker's retirement."""
    proof.directory(folder)
    files = {name: bounded(private / name, 4 * MIB) for name in ("scene.nwp", "build.json")}
    for name, raw in files.items():
        target = folder / name
        need(raw and not target.exists() and not target.is_symlink(), "invalid finalized export: " + name)
    # Complete the copies on the same private volume before making either visible.
    with tempfile.TemporaryDirectory(prefix="retain-", dir=private) as transfer:
        staging = Path(transfer)
        for name, raw in files.items():
            with (staging / name).open("xb") as stream:
                need(stream.write(raw) == len(raw), "short finalized export write: " + name)
        for name in files:
            (staging / name).rename(folder / name)


def cold_session(stage, arm, reader, data, limit):
    folder = stage / ("frame-" + arm)
    try:
        session = native.capture_session(Path(reader), stage / arm / "scene.nwp", (0,), folder, data,
            limit, validation=True, warp_only=True, frame_budget=2, extent=pixels.EXTENT,
            record_stdout=True, memory_budget_bytes=proof.MEMORY)
    except BaseException as first:
        try:
            quota(stage)
            native.save(stage / "capture.json", data)
        except BaseException as secondary:
            first.add_note("partial capture receipt: " + repr(secondary))
        raise
    # The reader created these paths. Validate again after it exits and
    # before the first receipt write, transcript move or directory scan.
    quota(stage)
    native.save(stage / "capture.json", data)
    quota(folder)
    native.save(folder / "events.json", session["events"])
    (folder / "stdout.jsonl").rename(stage / (arm + ".jsonl"))
    quota(stage)
    return session


def capture(stage, scratch, identity, bound, work):
    quota(stage)
    active = bound["tools"]
    focused.guard.verify_tools(active, work)
    inputs = stage / "reader-inputs"
    inputs.mkdir()
    for name in ("reader", "nw02"):
        path = Path(active[name]["path"])
        shutil.copyfile(path, inputs / path.name)
    for name in focused.RUNTIME_HEADERS:
        shutil.copyfile(scratch / "runtime/shaders/generated" / name, inputs / name)
    quota(inputs)
    verify_reader_inputs(inputs, bound)
    arms = {a: proof.arm_files(stage, a) for a in ARMS}
    source.census({a: arms[a][2] for a in ARMS})
    same_structure(*(arms[a][1] for a in ARMS))
    data = {"identity": identity, "reader_sha256": active["reader"]["sha256"],
            "frames_submitted": 0, "frames_captured": 0, "sessions": [], "seconds": {}}
    reader = active["reader"]["path"]
    points = {}
    for arm in ARMS:
        work.remaining("start cold " + arm)
        started = time.monotonic()
        limit = min(started + 50, work.expires)
        print("START cold finite readback " + arm, flush=True)
        session = cold_session(stage, arm, reader, data, limit)
        points[arm] = proof.session(stage, arm, session, data["adapter"], reader, str(scratch))
        data["seconds"][arm] = time.monotonic() - started
        need(time.monotonic() < limit, "cold readback deadline")
        print("PASS retired cold finite readback " + arm, flush=True)
    pixels.pair(*points.values())
    need(data["frames_submitted"] == data["frames_captured"] == 2, "wrong frame budget")
    focused.guard.verify_tools(active, work)
    native.save(stage / "capture.json", data)


def windows(name, scratch, cutoff):
    identity = context()
    stage, reader = scratch / "evidence", scratch / "evidence/reader"
    runtime = scratch / "runtime"
    native._command_deadline = cutoff
    work = focused.guard.Deadline(cutoff, "finite " + name)
    cleanup = focused.guard.Deadline(cutoff + CLEANUP, "retire finite " + name)
    if name == "runtime":
        start = time.monotonic()
        tools = focused.prepare_reader_runtime(reader, scratch, identity, work, cleanup, minimal=True)
        helper = runtime / "nw_graph_cli.exe"
        record = {"identity": identity, "started": start, "tools": tools,
                  "nw02": {"path": str(helper), "sha256": native.digest(helper)}}
        active = compiler_tools(record)
        need(active["dxc"]["sha256"] == FIXED_DXC_EXE, "foreign pinned compiler")
        focused.guard.verify_tools(active, work)
        with compiler._verified_nw02_executable(helper, runtime, expected_hash=record["nw02"]["sha256"]):
            work.remaining("golden vectors")
        native.save(stage / "runtime.json", record)
    elif name == "graphics":
        focused.prepare_graphics_tools(reader, work, cleanup)
    else:
        prepared = focused.read(stage / "runtime.json")
        need(prepared["identity"] == identity, "foreign predecessor")
        active = compiler_tools(prepared)
        focused.guard.verify_tools(active, work)
        if name == "reader":
            focused.build_reader(reader, scratch, identity, extra_inputs=INPUTS, expires=cutoff + CLEANUP,
                                 prepared_runtime=(prepared["started"], prepared["tools"], prepared["nw02"]))
        elif name in ARMS:
            export(stage, name, active, work)
        else:
            need(name == "capture", "unknown producer phase")
            quota(reader)
            bound, tools = focused.verify_setup(reader, identity, extra_inputs=INPUTS)
            need(prepared["tools"] == tools and all(bound["tools"][k] == v for k, v in active.items()),
                 "runtime predecessor changed")
            capture(stage, scratch, identity, bound, work)
        focused.guard.verify_tools(active, work)
    work.remaining("finish " + name)


def capacity():
    from ci.native_budget import host_sample
    available = host_sample().ram_available_bytes
    slots = runner_budget.hosted_build_slots()
    return dict(available=available, ordinary=slots, slots=proof.allocate(slots, available))


def environment(private, slots):
    env = owned_environment(private, slots)
    for key in ("PYTHONHOME", "PYTHONPATH"):
        env.pop(key, None)
    return env


def run_phase(name, slots, family, *, cutoff, scratch, owner, records):
    private = scratch / ("worker-" + name)
    private.mkdir()
    if name in ARMS:
        slots, cutoff = 1, min(cutoff, time.monotonic() + 180)
    limit = proof.window(min(cutoff, owner.work_end), owner.hard_end)
    argv = [sys.executable, "-B", str(SCRIPT), "_windows", name, str(scratch), str(limit.work_end)]
    row = dict(slots=slots, argv=argv, start=time.monotonic(), work=limit.work_end,
               hard=limit.hard_end, safe_to_release=False)
    records[name] = row
    result = None
    try:
        log = scratch / "evidence" / (name + ".log")
        with log.open("xb", buffering=0) as stream:
            def emit(chunk):
                need(stream.tell() + len(chunk) <= 8*MIB and stream.write(chunk) == len(chunk), "owner log quota")
                print(chunk.decode("utf-8", "replace"), end="", flush=True)
            result = limit.call("finite/" + name, family, argv, cwd=private, phase="build",
                                env=environment(private, slots), emit=emit)
        if name in ARMS:
            # OwnedBuilds returns only a successful, fully retired result.
            promotion = focused.guard.Deadline(limit.work_end, "retain finite export " + name)
            promotion.call("copy finalized export", retain_export, private, scratch / "evidence" / name)
    except runner_budget.BoundedCommandFailure as exc:
        result = exc.result
        raise
    finally:
        row.update(end=time.monotonic())
        if result is not None:
            row.update(status=result.status, returncode=result.returncode, safe_to_release=result.safe_to_release,
                       tree_empty=result.tree_empty, output_retired=result.output_retired,
                       cleanup_faults=list(result.cleanup_faults),
                       primary=asdict(result.primary) if result.primary else None)


def produce():
    start = time.monotonic()
    elapsed, seconds = proof.budget(os.environ.get("NW_CI_FOCUSED_STARTED_MS"), time.time())
    owner = proof.window(start + seconds, start + seconds + CLEANUP)
    identity = context()
    need("memory_budget_bytes" in inspect.signature(native.capture_session).parameters,
         "reviewed Studio memory-budget adapter required")
    out = ROOT / "build/pr-focused/evidence/finite-material"
    for parent in reversed(out.parents):
        if parent.exists() or parent.is_symlink():
            proof.directory(parent)
    out.mkdir(parents=True, exist_ok=False)
    quota(out)
    scratch = Path(tempfile.mkdtemp(prefix="finite-", dir=os.environ["RUNNER_TEMP"])).absolute()
    proof.directory(scratch)
    need(not scratch.is_relative_to(ROOT), "external scratch required")
    stage = scratch / "evidence"
    (stage / "reader").mkdir(parents=True)
    records, host, timing = {}, {}, {}
    run = partial(run_phase, scratch=scratch, owner=owner, records=records)
    receipt = dict(identity=identity, elapsed=elapsed, seconds=seconds, start=start, work=owner.work_end,
                   hard=owner.hard_end, scratch=str(scratch), host=host, phases=timing, commands=records)
    phase = "runtime"
    try:
        native.save(stage / "controls.json", pixels.controls())
        for phase in ("runtime", "prepare", "capture"):
            quota(scratch, retained=False)
            quota(stage)
            host[phase] = capacity()
            slots = host[phase]["slots"]
            began = time.monotonic()
            reserve = 30 if phase == "capture" else 130
            cutoff = min(began + LIMITS[phase], owner.work_end - reserve)
            timing[phase] = dict(start=began, cutoff=cutoff)
            if phase == "prepare":
                jobs = [("finite/" + name, ROLE, partial(run, name, cutoff=cutoff))
                        for name in ("reader", "graphics", *ARMS)]
                runner_budget.run_independent_owned(jobs, owner=owner, total=slots).require_success()
            else:
                run(phase, 1 if phase == "capture" else slots, owner.family(), cutoff=cutoff)
            timing[phase]["end"] = time.monotonic()
            need(timing[phase]["end"] < cutoff, "phase deadline " + phase)
        phase = "seal"
        began = time.monotonic()
        terminal = focused.guard.Deadline(min(began + LIMITS[phase], owner.work_end), "finite seal")
        quota(scratch, retained=False)
        receipt["seal_start"] = began
        receipt["status"] = "passed"
        verify_owner(receipt)
        native.save(stage / "receipt.json", receipt)
        terminal.call("copy retired proof", proof.copy_retired, stage, out)
        focused.seal(out, ROLE, identity, terminal)
        terminal.call("check final inventory size", quota, out)
    except BaseException as first:
        safe = all(row["safe_to_release"] for row in records.values())
        receipt.update(status="stopped", first=str(first), phase=phase, quarantine=not safe)
        try:
            if safe and time.monotonic() < owner.work_end:
                quota(scratch, retained=False)
                proof.copy_retired(stage, out, if_empty=True)
        except Exception as copy_error:
            receipt["copy_error"] = str(copy_error)
        try:
            quota(out)
            (out / payload.FILE).unlink(missing_ok=True)
            focused.guard.save_failure(out / "receipt.json", receipt)
            quota(out)
        except Exception as error:
            first.add_note("failure receipt: " + str(error))
        raise


def verify_owner(report):
    """Check original endpoints, measured headroom and the complete owner tree."""
    start, elapsed = report["start"], report["elapsed"]
    work, hard = report["work"], report["hard"]
    seconds = min(480, 980 - elapsed)
    need(report["status"] == "passed" and elapsed >= 0 and seconds == report["seconds"] >= 300
         and start < work <= start + seconds and hard == work + CLEANUP, "invalid owner clock")
    commands, phases, host = report["commands"], report["phases"], report["host"]
    need(set(commands) == set(PHASES) and set(phases) == set(host) == {"runtime", "prepare", "capture"},
         "incomplete owner inventory")
    previous = start
    for name in ("runtime", "prepare", "capture"):
        row = phases[name]
        reserve = 30 if name == "capture" else 130
        need(previous <= row["start"] < row["end"] <= row["cutoff"]
             <= min(work - reserve, row["start"] + LIMITS[name]), "phase deadline " + name)
        previous = row["end"]
        cpu = host[name]
        need(cpu["slots"] == proof.allocate(cpu["ordinary"], cpu["available"]), "host admission")
    need(previous <= report["seal_start"] < work, "late seal")
    scratch = PureWindowsPath(report["scratch"])
    need(scratch.is_absolute(), "scratch identity")
    exe, _, script = commands["runtime"]["argv"][:3]
    need(PureWindowsPath(exe).is_absolute() and PureWindowsPath(script).is_absolute()
         and PureWindowsPath(script).parts[-3:] == ("tools", "ci", SCRIPT.name), "owner script")
    for name, row in commands.items():
        phase = name if name in phases else "prepare"
        when = phases[phase]
        need(when["start"] <= row["start"] < row["end"] <= row["work"] <= when["cutoff"]
             and row["hard"] == row["work"] + CLEANUP and row["hard"] <= hard
             and (name not in ARMS or row["work"] - row["start"] <= 180), "command cutoff " + name)
        need(row["argv"] == [exe, "-B", script, "_windows", name, str(scratch), str(row["work"])]
             and type(row["slots"]) is int and 1 <= row["slots"] <= host[phase]["slots"]
             and (name not in (*ARMS, "capture") or row["slots"] == 1), "command identity " + name)
        need(row["status"] == "succeeded" and row["returncode"] == 0 and row["primary"] is None
             and row["safe_to_release"] is row["tree_empty"] is row["output_retired"] is True
             and row["cleanup_faults"] == [], "unconfirmed retirement " + name)
    for task in ("reader", "graphics", *ARMS):
        t = commands[task]["start"]
        need(sum(row["slots"] for row in commands.values() if row["start"] <= t < row["end"])
             <= host["prepare"]["slots"], "concurrent CPU quota")


def setup(out, identity, report):
    quota(out)
    need({p.name for p in out.iterdir()} == {
        "reader", "reader-inputs", "capture.json", "runtime.json", "receipt.json", "controls.json",
        payload.FILE, *ARMS, "frame-A", "frame-B", "A.jsonl", "B.jsonl", *(p + ".log" for p in PHASES)},
        "unexpected evidence inventory")
    need(report["identity"] == identity and focused.read(out / "controls.json") == pixels.controls(),
         "controls or source identity changed")
    verify_owner(report)
    bound, tools = focused.verify_setup(out / "reader", identity, extra_inputs=INPUTS)
    prepared = focused.read(out / "runtime.json")
    verify_reader_inputs(out / "reader-inputs", bound)
    need(prepared["identity"] == identity and prepared["tools"] == tools
         and bound["slots"] == report["commands"]["reader"]["slots"]
         and all(bound["tools"][k] == v for k, v in compiler_tools(prepared).items()),
         "reader provenance or slots changed")
    rules = ROOT / "tools/nw01/tool-version-identities.json"
    banner = focused.read(rules)["dxc"]["1.8.2407"]["reported_banner"]
    need(tools["identity_rules_sha256"] == native.digest(rules)
         and tools["dxc_banner"] == banner + " (416fab6b5); dxil.dll: 1.8(101.8.2407.12)", "compiler pin")
    sources = focused.read(out / "reader/source-files.json")
    for name, sha in sources.items():
        raw = (ROOT / name).read_bytes()
        hashes = {digest(raw)}
        if b"\0" not in raw:
            hashes.add(digest(raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")))
        need(sha in hashes, "tracked source bytes changed " + name)
    return bound


def verify_frames(out, identity, bound, report):
    data = focused.read(out / "capture.json")
    reader = bound["tools"]["reader"]
    need(data["identity"] == identity and data["reader_sha256"] == reader["sha256"]
         and data["frames_submitted"] == data["frames_captured"] == 2 and len(data["sessions"]) == 2
         and set(data["seconds"]) == set(ARMS) and all(0 < v <= 50 for v in data["seconds"].values())
         and sum(data["seconds"].values()) <= report["commands"]["capture"]["end"]
         - report["commands"]["capture"]["start"], "foreign or incomplete capture")
    before, after = [proof.session(out, arm, saved, data["adapter"], reader["path"], report["scratch"])
                     for arm, saved in zip(ARMS, data["sessions"], strict=True)]
    pixels.pair(before, after)
    return dict(adapter=data["adapter"], reader=reader["sha256"],
                points={k: [[*p, *values] for p, values in row.items()]
                        for k, row in zip(ARMS, (before, after), strict=True)})


def verify_programs(out, scratch, archive, cutoff, bound, report):
    """One stable slot per exact compile input. Check every supplied DXIL."""
    commands, records, models, keys = {}, {}, [], {}
    tools = tuple(bound["tools"][k]["sha256"] for k in TOOLS)
    with shared_replay_archive(scratch / "archive.tar.gz", owned_group=True), SolidSurfaceReplay(
            archive=archive, expires=cutoff) as replay:
        for arm in ARMS:
            roles, records[arm] = source.lower(arm)
            raw, model, _, build = proof.arm_files(out, arm, roles, records[arm])
            graph = out / arm / "source.nwgraph"
            original = PureWindowsPath(report["scratch"]) / "evidence" / arm / graph.name
            need(build["source_graph"]["path"] == str(original), "foreign export graph path")
            rebuilt = rebind_package.rebind(graph, raw, scratch / (arm + ".nwp"), return_report=True)
            rebuilt["source_graph"]["path"] = str(original)
            need(encoded(rebuilt) == encoded(build), "full source rebind report differs " + arm)
            models.append(model)
            commands[arm] = {"package": digest(raw), "verified": []}
        source.census(records)
        same_structure(*models)
        for arm, model in zip(ARMS, models, strict=True):
            for shader, role in zip(model.shaders, records[arm]["roles"], strict=True):
                text = bounded(out / arm / (role["entry"] + ".hlsl"), 2*MIB)
                need(digest(text) == role["hlsl_sha256"], "changed role before replay")
                options = ("-T", shader.target, "-E", shader.entry_point, "-HV", "2021", "-O2",
                           "-Qstrip_reflect", "-Qstrip_debug")
                key = (text, shader.family, role["specialization"], options, tools, ARCHIVE_SHA256)
                index = keys.setdefault(key, len(keys))
                result = replay.verify(hlsl=text.decode(), slot=index, actual_dxil=shader.blob,
                                       entry_point=shader.entry_point)
                commands[arm]["verified"].append(dict(slot=shader.shader_id, ordinal=index,
                    options=options, tools=tools, role=role, **result))
        metrics = replay.metrics()
    need(metrics["distinct_compiles"] == len(keys) == 4 and metrics["matched_slots"] == 6, "IR census")
    return dict(arms=commands, metrics=metrics, archive=ARCHIVE_SHA256)


def authenticated_helper(args, scratch):
    """Require the independently received Linux build receipt and current inputs."""
    raw = bounded(args.helper_receipt, MIB)
    need(digest(raw) == args.receipt_sha256, "foreign Linux helper receipt")
    receipt = focused.object_json(raw)
    inputs = receipt["inputs_before"]
    required = {"src/graph/nw_graph.cpp", "src/graph/nw_graph_cli.cpp", "src/graph/nw_graph.h"}
    need(receipt["status"] == "PASS" and receipt["inputs_after"] == inputs
         and required <= inputs.keys() <= required | {"fixtures/graphs/golden-field-digests.json"}
         and all(native.digest(ROOT / p) == h for p, h in inputs.items()), "Linux helper inputs differ")
    helper = scratch / "nw_graph_cli"
    helper.write_bytes(bounded(args.helper, 16*MIB))
    helper.chmod(0o500)
    return compiler._verified_nw02_executable(helper, scratch, expected_hash=receipt["binary_sha256"])


def receive_worker(args):
    import resource
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30,) * 2)
    work = focused.guard.Deadline(args.cutoff, "finite Linux reception")
    out = args.evidence
    quota(out)
    need(digest(bounded(args.archive, ARCHIVE_SIZE)) == ARCHIVE_SHA256, "offline archive identity")
    selected = focused.object_json(bounded(args.receipt, 4*MIB))
    need(selected["requested"] == selected["collected"] == [SELECTOR], "exact original selector required")
    identity = focused.receive(out, args.receipt, ROLE, SELECTOR, args.expected)
    report = focused.read(out / "receipt.json")
    bound = work.call("validate setup and owner", setup, out, identity, report)
    observed = work.call("independent frame controls", verify_frames, out, identity, bound, report)
    with authenticated_helper(args, args.scratch):
        programs = work.call("rebind and verify all slots", verify_programs, out, args.scratch, args.archive,
                             args.cutoff, bound, report)
    quota(out)
    work.call("confirm unchanged sealed evidence", focused.receive, out, args.receipt, ROLE, SELECTOR, args.expected)
    native.save(args.scratch / "result.json", dict(identity=identity, status="passed",
                helper_receipt=args.receipt_sha256, observation=observed, programs=programs))


def receive(args):
    from linux_owned import Command, LinuxOwner
    need(sys.platform == "linux", "Linux receiver required")
    scratch = Path(tempfile.mkdtemp(prefix="finite-receive-")).absolute()
    need(not scratch.is_relative_to(ROOT), "external verifier scratch required")
    owner = LinuxOwner(180, CLEANUP)
    argv = [sys.executable, "-B", str(SCRIPT), "_receive", str(scratch), str(owner.work_end),
            *(str(p.absolute()) for p in (args.evidence, args.receipt, args.archive, args.helper, args.helper_receipt)),
            args.receipt_sha256, json.dumps(args.expected)]
    owner.run([Command("finite-receiver", argv, scratch, environment(scratch, 1), 180)], workers=1)
    result = focused.read(scratch / "result.json")
    shutil.rmtree(scratch)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    windows_parser = modes.add_parser("_windows")
    windows_parser.add_argument("phase", choices=PHASES)
    windows_parser.add_argument("scratch", type=Path)
    windows_parser.add_argument("cutoff", type=float)
    worker = modes.add_parser("_receive")
    worker.add_argument("scratch", type=Path)
    worker.add_argument("cutoff", type=float)
    verify = modes.add_parser("verify")
    for sub in (worker, verify):
        for name in ("evidence", "receipt", "archive", "helper", "helper_receipt"):
            sub.add_argument(name, type=Path)
        sub.add_argument("receipt_sha256")
        sub.add_argument("expected", type=json.loads)
    args = parser.parse_args()
    if args.mode == "_windows":
        windows(args.phase, args.scratch, args.cutoff)
    else:
        need(set(args.expected) == {"repository", "run_id", "run_attempt", "source_sha", "head_sha",
             "base_sha", "pr_number", "source_ref"} and args.expected["run_attempt"] == "1"
             and args.expected["source_sha"] == args.expected["head_sha"], "full original attempt identity required")
        if args.mode == "_receive":
            receive_worker(args)
        else:
            print(json.dumps(receive(args), sort_keys=True))


if __name__ == "__main__":
    main()
