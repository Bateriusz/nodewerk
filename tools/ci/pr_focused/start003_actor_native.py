"""Disposable Windows start003 FHD observer and immutable attempt receiver."""
from argparse import ArgumentParser
from copy import deepcopy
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

import start003_actor_controls as controls

import bunt_raster_native as native
import focused_native_setup as focused
import indexed_cage_native as indexed
from linux_owned import Command, LinuxOwner
import nw20_composition as composition
import nw20_whole_film as whole
from nw45_point_shadow_native import require_session
import nwp_package as nwp
import nwp_raster as ownership
import payload
from raster_shader_verify import RasterShaderReplay
from release_sample_delivery import raster_program_rows
import runner_budget
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive
from start004_focused import digest_environment

ROOT, HERE = controls.ROOT, Path(__file__).resolve()
SELECTOR = "tests/pr_focused/start003_actor_observation.py::test_start003_actor_windows"
ROLE = "focused-start003-actor.v1"
STOPPED_ROLE = "focused-start003-actor-stopped.v1"
EXTRA_INPUTS = ("samples/candytron", SELECTOR.split("::")[0])
PREFLIGHT_SECONDS = SETUP_SECONDS = 150
PREP_RETIRE_SECONDS = focused.CLEANUP_SECONDS
OUTER_SECONDS, AUTHORED_SECONDS, RETIRE_SECONDS = 420, 360, 30
SOURCE_SECONDS = 150
RECEIVE_SECONDS, TOOL_RESERVE = 600, 90
# Direct bodies have 66 and 50 records before ordinary export appends Present.
COUNTS = {controls.DIRECT: (57, 22, 16, 228, 67), controls.MASTER: (185, 69, 42, 650, 697),
          "room-baseline": (34, 15, 10, 131, 51)}


def need(ok, message):
    controls.source.need(ok, message)


def package_path(directory, name):
    return directory / "packages" / (name + ".nwp")


def release_package(path, name):
    model = nwp.decode_package(path.read_bytes(), allow_dev=False)
    flags = 1 | (nwp.AUDIO_EXTENSION_FLAG if name == controls.MASTER else 0)
    need(model.flags == flags and model.capability.toolchain_dxc_version == indexed.VERSION
         and model.capability.toolchain_identity == "dxc:" + indexed.VERSION,
         f"{name} has foreign flags or Windows DXC identity")
    counts = tuple(map(len, (model.shaders, model.resources, model.root_signatures, model.initialization, model.frame)))
    need(counts[0] == controls.ROLE_COUNTS[name] and counts == COUNTS.get(name, counts),
         f"{name} differed from the frozen package role and record inventory: {counts}")
    if name != controls.MASTER:
        present = [i for i, record in enumerate(model.frame) if record.opcode == "frame.present"]
        need(present == [len(model.frame) - 1], f"{name} needs exactly one terminal Present")
    return model


def preflight(directory, cutoff):
    revision, tree = controls.source.ROOM_REVISION, controls.source.ROOM_TREE
    work = focused.guard.Deadline(cutoff, "start003 historical preflight")
    terminal = focused.guard.Deadline(cutoff + PREP_RETIRE_SECONDS, "start003 preflight retirement")
    git = partial(native.git, ROOT)
    try:
        actual = work.call("locate immutable room", git, "rev-parse", "--verify", revision + "^{tree}")
    except subprocess.CalledProcessError:
        focused.setup_command(work, terminal, ["git", "fetch", "--no-tags", "--no-recurse-submodules",
                              "--depth=1", "origin", revision], cwd=ROOT, log=Path.cwd() / "room-fetch.log")
        actual = work.call("authenticate fetched room", git, "rev-parse", "--verify", revision + "^{tree}")
    need(actual == tree, "fetched historical room tree differs")
    work.call("authenticate immutable room bytes", controls.source.frozen_room)
    elapsed = (time.time() * 1000 - int(os.environ["NW_CI_FOCUSED_STARTED_MS"])) / 1000
    native.save(directory / "preflight.json", {"room_revision": revision, "room_tree": tree, "seconds": elapsed})


def capture_packages(scratch, directory, cutoff, context, bound):
    native._command_deadline = cutoff
    inputs = directory / "reader-inputs"
    inputs.mkdir()
    for name in ("reader", "nw02"):
        path = Path(bound["tools"][name]["path"])
        shutil.copyfile(path, inputs / path.name)
    for name in focused.RUNTIME_HEADERS:
        shutil.copyfile(scratch / "runtime/shaders/generated" / name, inputs / name)
    indexed.verify_inputs(inputs, bound)
    frames = directory / "frames"
    frames.mkdir()
    packages = {name: native.digest(package_path(directory, name)) for name in controls.TICKS}
    receipt = {"identity": context, "reader_sha256": bound["tools"]["reader"]["sha256"], "sessions": [],
               "frames_submitted": 0, "frames_captured": 0, "packages": packages}
    for name, ticks in controls.TICKS.items():
        started = time.monotonic()
        label = f"start003 {name} ticks={ticks} package={packages[name]}"
        focused.command_notice(f"START capture {label}")
        try:
            native.capture_session(inputs / "nodewerk-studio-preview.exe", package_path(directory, name), ticks,
                                   frames / name, receipt, cutoff, validation=True, extent=controls.EXTENT,
                                   frame_budget=controls.FRAME_COUNT, warp_only=True)
            need(receipt["sessions"][-1]["return_code"] == 0, "reader failed to retire")
        except BaseException:
            try:
                native.save(scratch / "stopped-capture.json", receipt)
                focused.command_progress(frames / name / "stderr.log", name + "-stderr", 0)
            except Exception:
                pass  # Keep the first causal reader failure.
            focused.command_notice(f"FAIL capture {label} elapsed={time.monotonic() - started:.3f}s")
            raise
        focused.command_notice(f"END capture {label} elapsed={time.monotonic() - started:.3f}s")
    capture = directory / "capture.json"
    native.save(capture, receipt)
    try:
        receipt["comparison"] = compare_captures(directory, receipt)
    except Exception as first:
        try:
            receipt["comparison_failure"] = {"type": type(first).__name__,
                                             "reason": str(first)[:focused.COMMAND_TAIL_BYTES]}
            focused.guard.save_failure(capture, receipt)
        except Exception as secondary:
            first.add_note("comparison failure receipt: " + str(secondary))
        raise
    native.save(capture, receipt)


def compare_captures(directory, receipt, *, receiving=False):
    need(receipt["frames_submitted"] == receipt["frames_captured"] == controls.FRAME_COUNT,
         "wrong captured frame inventory")
    frames = directory / "frames"
    need({path.name for path in frames.iterdir()} == set(controls.TICKS) and receipt["adapter"]["adapter_is_software"],
         "wrong capture inventory or adapter")
    hashes = {}
    for (name, ticks), session in zip(controls.TICKS.items(), receipt["sessions"], strict=True):
        if receiving:
            digest = receipt["packages"][name]
            require_session(frames / name, session, original=digest, final=digest, extent=controls.EXTENT,
                            ticks=ticks, filenames=tuple(f"tick_{tick}.rgba32f" for tick in ticks),
                            adapter=receipt["adapter"])
        need(tuple(record["tick"] for record in session["captures"]) == ticks, f"{name} captured wrong ticks")
        hashes[name] = [record["sha256"] for record in session["captures"]]
    return controls.check_frames(frames, hashes)


def preserve_stopped_comparison(directory, output, evidence, first, deadline):
    capture = directory / "capture.json"
    if not (isinstance(first, runner_budget.BoundedCommandFailure) and first.result.safe_to_release
            and capture.is_file()):
        return
    receipt = deadline.call("read stopped comparison", focused.read, capture)
    failure = receipt.get("comparison_failure")
    if failure is None:
        return
    need(receipt["identity"] == evidence["identity"]
         and receipt["frames_submitted"] == receipt["frames_captured"] == controls.FRAME_COUNT
         and len(receipt["sessions"]) == len(controls.TICKS), "incomplete stopped comparison")
    first.add_note("native frame comparison: " + failure["reason"])
    stopped = {**evidence, "phase": "native frame comparison", "reason": failure["reason"],
               "worker_exit_code": first.result.returncode}
    deadline.call("write stopped comparison receipt", focused.guard.save_failure, directory / "receipt.json", stopped)
    focused.seal(directory, STOPPED_ROLE, evidence["identity"], deadline)
    deadline.call("install sealed stopped comparison evidence", directory.replace, output)


def worker(phase, scratch, cutoff):
    context = focused.focused_context(SELECTOR)
    directory = scratch / "evidence"
    work = focused.guard.Deadline(cutoff, "start003 " + phase)
    if phase == "preflight":
        preflight(directory, cutoff)
        return
    if phase == "setup":
        focused.build_reader(directory / "reader", scratch, context, extra_inputs=EXTRA_INPUTS,
                             setup_seconds=SETUP_SECONDS, expires=cutoff + PREP_RETIRE_SECONDS)
        return
    bound = focused.read(directory / "reader" / "setup.json")
    need(bound["identity"] == context and bound["tools"]["dxc"]["sha256"] == indexed.FIXED_DXC_EXE,
         "wrong verified tool predecessor")
    work.call("authenticate checked setup tools", focused.guard.verify_tools, bound["tools"], work)
    helper, dxc = (bound["tools"][name] for name in ("nw02", "dxc"))
    env = digest_environment(context, helper["path"], helper["sha256"])
    if phase == "stage":
        os.environ.update(env)
        sources = work.call("stage exact source and controls", controls.prepare, scratch / "sources",
                            context["source_sha"], context["tree"])
        native.save(directory / "sources.json", sources)
        return
    if phase == "capture":
        capture_packages(scratch, directory, cutoff, context, bound)
        return
    source = controls.source_path(scratch / "sources", phase)
    output = Path.cwd() / "program.nwp"
    operation = "export" if phase == controls.MASTER else "compile-package"
    argv = [sys.executable, "-B", ROOT / "tools/nodewerkc.py", operation, source, output, "--dxc", dxc["path"]]
    terminal = focused.guard.Deadline(cutoff + RETIRE_SECONDS, phase + " export retirement")
    focused.setup_command(work, terminal, argv, cwd=Path.cwd(), env=env, log=Path.cwd() / "compiler.log",
                          timeout=SOURCE_SECONDS)
    work.call("verify release package inventory", release_package, output, phase)
    work.call("seal privately exported package", shutil.copyfile, output, package_path(directory, phase))


def produce():
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR],
         "select exactly one authored start003 proof")
    context = focused.focused_context(SELECTOR)
    started = os.environ.get("NW_CI_FOCUSED_STARTED_MS", "")
    need(re.fullmatch(r"[0-9]{13}", started) is not None, "missing authenticated focused job start")
    elapsed = time.time() - int(started) / 1000
    need(0 <= elapsed < PREFLIGHT_SECONDS - PREP_RETIRE_SECONDS, "focused Windows preflight exceeded its limit")
    preflight_end = time.monotonic() + PREFLIGHT_SECONDS - elapsed - RETIRE_SECONDS
    output = ROOT / "build/pr-focused/evidence/start003-actor"
    need(not output.exists(), "proof output already exists")
    output.parent.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="start003-actor-", dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT), "private evidence must be outside checkout")
    directory = scratch / "evidence"
    (directory / "packages").mkdir(parents=True)
    evidence = {"identity": context, "status": "stopped", "phase": "setup and historical preflight"}

    def run(phase, slots, family, cutoff, reserve=RETIRE_SECONDS):
        private = scratch / ("worker-" + phase)
        private.mkdir()
        remaining = cutoff - time.monotonic()
        need(remaining > 0, f"{phase} expired before admission")
        owner = runner_budget.OwnedBuilds(remaining, remaining, remaining, reserve,
                                         hard_end=cutoff + reserve)
        owner.call("start003/" + phase, family, [sys.executable, "-B", HERE, "worker", phase, scratch, str(cutoff)],
                   cwd=private, env=indexed._environment(private, slots), phase="build")

    try:
        setup = runner_budget.OwnedBuilds(SETUP_SECONDS - PREP_RETIRE_SECONDS, SETUP_SECONDS - PREP_RETIRE_SECONDS,
                                         SETUP_SECONDS - PREP_RETIRE_SECONDS, PREP_RETIRE_SECONDS)
        prep = [("start003/" + phase, ROLE, partial(run, phase, cutoff=cutoff, reserve=PREP_RETIRE_SECONDS)) for phase, cutoff in
                (("setup", setup.work_end), ("preflight", min(preflight_end, setup.work_end)))]
        slots = runner_budget.hosted_build_slots()
        if slots == 1:
            prep.reverse()  # Both phases need a slot. Preflight has the earlier absolute deadline.
        runner_budget.run_independent_owned(prep, owner=setup, total=slots).require_success()
        outer_end = time.monotonic() + OUTER_SECONDS
        active = AUTHORED_SECONDS - RETIRE_SECONDS
        owner = runner_budget.OwnedBuilds(active, active, active, RETIRE_SECONDS)
        source_end = min(owner.work_end, time.monotonic() + SOURCE_SECONDS)
        began = time.monotonic()
        evidence["phase"] = "exact source and independent package exports"
        run("stage", slots, owner.family(), source_end)
        exports = [("start003/" + name, ROLE, partial(run, name, cutoff=source_end)) for name in controls.TICKS]
        runner_budget.run_independent_owned(exports, owner=owner, total=slots).require_success()
        evidence["source_seconds"] = time.monotonic() - began
        began = time.monotonic()
        evidence["phase"] = "serial WARP owner"
        run("capture", 1, owner.family(), owner.work_end)
        evidence["capture_seconds"] = time.monotonic() - began
        evidence["authored_seconds"] = AUTHORED_SECONDS - (owner.hard_end - time.monotonic())
        evidence.update(status="passed", phase="complete")
        terminal = focused.guard.Deadline(outer_end, "start003 outer retired evidence")
        terminal.call("write completed attempt receipt", native.save, directory / "receipt.json", evidence)
        terminal.call("move closed evidence", shutil.move, directory, output)
        terminal.call("remove retired private scratch", shutil.rmtree, scratch)
        focused.seal(output, ROLE, context, terminal)
    except BaseException as first:
        evidence.update(status="stopped", reason=str(first))
        stopped_sealed = False
        if evidence["phase"] == "serial WARP owner":
            evidence["capture_seconds"] = time.monotonic() - began
            terminal = focused.guard.Deadline(outer_end, "start003 stopped comparison evidence")
            try:
                preserve_stopped_comparison(directory, output, evidence, first, terminal)
                if output.is_dir():
                    terminal.call("remove retired stopped comparison scratch", shutil.rmtree, scratch)
            except Exception as secondary:
                first.add_note("stopped comparison evidence: " + str(secondary))
            stopped_sealed = output.is_dir()
        try:
            if not stopped_sealed:
                output.mkdir(parents=True, exist_ok=True)
                focused.guard.save_failure(output / "receipt.json", evidence)
                stopped = scratch / "stopped-capture.json"
                if stopped.is_file():
                    shutil.copyfile(stopped, output / stopped.name)
        except Exception as secondary:
            first.add_note("stopped evidence write failed: " + str(secondary))
        raise


def replay_programs(directory, sources, tooling):
    models, roles, sources_by_slot = {}, {}, {}
    replay = RasterShaderReplay(tooling)
    for name in controls.TICKS:
        model = release_package(package_path(directory, name), name)
        graph = controls.compiler.load_graph(controls.source_path(sources, name))
        models[name] = model
        if name == controls.MASTER:
            film = composition.read(graph)
            controls.selected_joins(film)
            atlas = whole.overlay_atlas(film, controls.EXTENT)
            lowered = whole.lower_program(graph, film, atlas, controls.EXTENT)
            rows = raster_program_rows(graph, film, model, lowered)
            generated = lowered[5]
            controls.actor.current_linked_roles(model, rows, film)
            proof = ownership.parse_ownership(model)
            start003 = controls.actor.authored_bank(proof, rows, film, controls.source.OCCURRENCES,
                                                     controls.source.SOURCE_SHA256)
            start004 = controls.actor.authored_bank(proof, rows, film, (1, 7, 10), controls.actor.CURRENT_SOURCE_SHA256)
            for bank in (start003, start004):
                need(sum(tuple(model.frame[begin:end]) == bank.body for begin, end in proof.body_spans)
                     == (2 if bank is start003 else 3), "wrong authored bank re-entry count")
            need(all(a.resources.isdisjoint(b.resources) for i, a in enumerate(proof.banks) for b in proof.banks[i+1:]),
                 "linked raster passes share resource ownership")
            scratch_ids = {r.resource_id for r in model.resources if r.pass_family == ownership.SPATIAL}
            need(len(scratch_ids) == 4 and all(len(bank.resources & scratch_ids) == 2 for bank in (start003, start004)),
                 "the two actor banks do not own separate filter scratch")
            fingerprint = dict(graph=graph.semantic_identity().digest, dxil=indexed.VERSION, optimization="O2",
                               scenes=[clip.sources for clip in film.clips],
                               shaders=[(row.hlsl_sha256, row.entry_point, row.target) for row in generated],
                               overlay_sha256=controls.history.sha(atlas), score_sha256=controls.history.sha(film.score))
            need(model.capability.compiler_fingerprint == "sha256:v1:" +
                 controls.history.sha(nwp.canonical_json_bytes(fingerprint)), "foreign linked compiler fingerprint")
            sources_by_slot = [{"slot": row["slot"], "ordinal": row["ordinal"], "family": row["family"],
                                "entry": row["entry"], "occurrences": row["occurrences"]} for row in rows]
        else:
            generated = indexed._direct(graph, model)
            if name != "room-baseline":
                bank, = ownership.parse_ownership(model).banks
                pair = controls.actor.cage_pair(model, bank)
                need(tuple((len(raw), controls.history.sha(raw)) for raw in pair) == controls.source.CAGE,
                     f"{name} changed the live cage payload")
        roles[name] = [replay.verify(hlsl=source.hlsl, slot=shader.shader_id, actual_dxil=shader.blob,
                                     entry_point=source.entry_point, target=source.target, family=source.family,
                                     thread_group=source.thread_group)["canonical_ir_sha256"]
                       for shader, source in zip(model.shaders, generated, strict=True)]

    direct, master = models[controls.DIRECT], models[controls.MASTER]
    need(len(direct.shaders) == len(start003.shaders) == controls.source.ROLES, "wrong direct and linked start003 bank")
    target = next(row["slot"] for row in rows if row["slot"] in start003.shaders and row["entry"] == "RasterVS")
    donor = next(row["slot"] for row in rows if row["entry"] == "RasterVS" and
                 [occ[0] for occ in row["occurrences"]] == [0])
    expected = master.shaders[target - 1].blob
    wrong_donor = controls.history.reject_compiled_donor(master, target, donor,
        lambda changed: controls.history.require_role_bytes(expected, changed.shaders[target - 1].blob))
    swapped = deepcopy(rows)
    swapped[target - 1]["occurrences"][0][0] = 1
    try:
        controls.actor.current_linked_roles(master, swapped, film)
    except ValueError as error:
        need("restricted to its source occurrences" in str(error), "wrong occurrence negative failed for another reason")
    else:
        raise ValueError("source replay accepted the swapped start003 origin")
    return {"roles": roles, "linked_origins": sources_by_slot, "wrong_donor": wrong_donor, "swapped_origin_rejected": True}


def receive_worker(directory, focused_receipt, expected, scratch, archive, cutoff):
    required = {"repository", "pr_number", "source_sha", "tree", "base_sha", "run_id", "run_attempt"}
    need(required <= expected.keys(), "receiver needs exact repository, PR, source, tree, base, run and attempt")
    work = focused.guard.Deadline(cutoff, "start003 independent receiving")
    need(focused.read(focused_receipt)["requested"] == [SELECTOR], "foreign selected test set")
    context = work.call("authenticate original focused artifact", focused.receive, directory, focused_receipt,
                        ROLE, SELECTOR, expected)
    wrong_attempt = {**expected, "run_attempt": str(int(expected["run_attempt"]) + 1)}
    try:
        focused.receive(directory, focused_receipt, ROLE, SELECTOR, wrong_attempt)
    except ValueError as error:
        need("foreign focused source or attempt" in str(error), "wrong attempt negative failed for another reason")
    else:
        raise ValueError("receiver accepted a different attempt")
    need({p.name for p in directory.iterdir()} == {payload.FILE, "receipt.json", "preflight.json", "sources.json",
                                                 "capture.json", "reader", "reader-inputs", "packages", "frames"}
         and {p.name for p in (directory / "packages").iterdir()} == {name + ".nwp" for name in controls.TICKS},
         "wrong original evidence package inventory")
    bound, _ = work.call("verify private reader setup", focused.verify_setup, directory / "reader", context,
                         extra_inputs=EXTRA_INPUTS, setup_seconds=SETUP_SECONDS)
    work.call("verify original reader and tool inputs", indexed.verify_inputs, directory / "reader-inputs", bound)
    record, preflight_record, capture = (focused.read(directory / name)
                                        for name in ("receipt.json", "preflight.json", "capture.json"))
    need(record["identity"] == capture["identity"] == context and record["status"] == "passed"
         and record["phase"] == "complete" and 0 < record["source_seconds"] <= SOURCE_SECONDS
         and 0 < record["capture_seconds"] <= record["authored_seconds"] <= AUTHORED_SECONDS
         and preflight_record["room_revision"] == controls.source.ROOM_REVISION
         and preflight_record["room_tree"] == controls.source.ROOM_TREE
         and 0 < preflight_record["seconds"] < PREFLIGHT_SECONDS
         and capture["reader_sha256"] == bound["tools"]["reader"]["sha256"], "wrong observed identity or timing")
    sources = scratch / "sources"
    source_bytes = work.call("recreate ordinary editable source and controls", controls.prepare, sources,
                             context["source_sha"], context["tree"])
    need(source_bytes == focused.read(directory / "sources.json"), "staged source and controls differ")
    packages = {name: native.digest(package_path(directory, name)) for name in controls.TICKS}
    need(packages == capture["packages"], "retired reader used foreign package bytes")
    measured = work.call("independently scan retired native frames", compare_captures, directory, capture, receiving=True)
    need(measured == capture["comparison"], "source-bound RGB8 and exact joins differ from producer")
    with shared_replay_archive(scratch / "dxc.tar.gz", owned_group=True), SolidSurfaceReplay(
            archive=archive, expires=cutoff) as tooling:
        result = work.call("independently replay all ordinary source roles", replay_programs, directory, sources, tooling)
        metrics = tooling.metrics()
    need(metrics["matched_slots"] == sum(controls.ROLE_COUNTS.values()), "incomplete independent role inventory")
    native.save(scratch / "result.json", {"status": "passed", "identity": context, "packages": packages,
               "comparisons": measured, "replay": metrics, "wrong_attempt_rejected": True, **result})


def receive(directory, focused_receipt, expected, archive=None):
    scratch = Path(tempfile.mkdtemp(prefix="start003-focused-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT), "independent receiving requires external private scratch")
    owner = LinuxOwner(RECEIVE_SECONDS - TOOL_RESERVE, TOOL_RESERVE)
    argv = [sys.executable, "-B", str(HERE), "receive-worker", str(directory.resolve(strict=True)),
            str(focused_receipt.resolve(strict=True)), json.dumps(expected), str(scratch),
            str(archive.resolve(strict=True)) if archive else "", str(owner.work_end)]
    owner.run([Command("start003 independent receiver", argv, scratch, indexed._environment(scratch, 1),
                       RECEIVE_SECONDS - TOOL_RESERVE)], workers=1)
    result = focused.read(scratch / "result.json")
    shutil.rmtree(scratch)
    return result


def main():
    parser = ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    windows = sub.add_parser("worker")
    windows.add_argument("phase", choices=("preflight", "setup", "stage", "capture", *controls.TICKS))
    windows.add_argument("scratch", type=Path)
    windows.add_argument("cutoff", type=float)
    for command in ("receive", "receive-worker"):
        child = sub.add_parser(command)
        child.add_argument("directory", type=Path)
        child.add_argument("receipt", type=Path)
        child.add_argument("expected", type=json.loads)
        if command == "receive-worker":
            child.add_argument("scratch", type=Path)
        child.add_argument("archive", type=lambda value: Path(value) if value else None, nargs="?")
        if command == "receive-worker":
            child.add_argument("cutoff", type=float)
    args = parser.parse_args()
    if args.command == "worker":
        worker(args.phase, args.scratch, args.cutoff)
    elif args.command == "receive-worker":
        receive_worker(args.directory, args.receipt, args.expected, args.scratch, args.archive, args.cutoff)
    else:
        print(json.dumps(receive(args.directory, args.receipt, args.expected, args.archive), indent=2))


if __name__ == "__main__":
    main()
