"""Historical PR 237 FHD fade readback and independent source/program receiving.

Run from that proof's recorded source revision. The complete RDL7 Counterorbit
sample has separate full-source, direct/linked and subtract-join receipts.
"""

import argparse
from dataclasses import replace
from functools import partial
import json
import math
import os
from pathlib import Path
import shutil
import struct
import sys
from tempfile import mkdtemp
import time

import bunt_film_native as capture
import bunt_raster_native as native
from film_role_demand import authored_cues, known_material_markers, resolve_scene_block
import focused_native_setup as focused
from joint_material_native import FIXED_DXC_EXE
from linux_owned import Command, LinuxOwner
import nw03_compiler as compiler
import nw20_whole_film as whole
import nwp_package as nwp
import payload
from release_sample_delivery import raster_role_sources
import runner_budget
from screen_layer_subtract_native import owned_environment, verify_reader_inputs
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive
from theta_counterorbit_native import CAPTURE_SECONDS, LIMITS
import theta_subtract_source as source

ROOT, EXTENT, need = source.ROOT, source.EXTENT, source.need
SELECTOR = "tests/test_ci_theta_counterorbit_native.py::test_subtractive_fades_current_source_windows"
ROLE = "explicit-theta-subtractive-fades.v1"
EVIDENCE = "theta-subtractive-fades"
EXTRA_INPUTS = ("samples/theta",)
MASTER_TICKS = tuple(sorted(source.ACTIVE | source.NEUTRAL))
TICKS = {"before": MASTER_TICKS, "counterorbit": (302608,), "orbital_transit": (31304,), "linked": MASTER_TICKS}
FRAMES = sum(len(ticks) for ticks in TICKS.values())
FRAME_BYTES = EXTENT[0] * EXTENT[1] * 16
ARCHIVE_KEY = "packages"
RGB_TOLERANCE = 8 * 2**-24
PINNED = "1.8.2407.7"


def check_pixels(frames, probe):
    def image(arm, tick):
        raw = (frames / arm / f"tick_{tick}.rgba32f").read_bytes()
        need(len(raw) == FRAME_BYTES, "incomplete frame")
        return raw

    measurements = {}
    for tick in MASTER_TICKS:
        left, right = image("before", tick), image("linked", tick)
        factor = probe[str(tick)] / 255
        if tick in source.ACTIVE:
            child, local = source.ACTIVE[tick]
            need(right == image(child, local), "untitled direct and linked pixels differ")
        changed, peak = 0, 0.
        for before, after in zip(struct.iter_unpack("<4f", left), struct.iter_unpack("<4f", right), strict=True):
            actual = tuple(min(1., max(0., component)) for component in after[:3])
            stock = tuple(min(1., max(0., component)) for component in before[:3])
            expected = tuple(max(0., component - factor) for component in stock)
            delta = max(abs(a - b) for a, b in zip(expected, actual, strict=True))
            peak = max(peak, delta)
            changed += actual != stock
        need(peak <= RGB_TOLERANCE and (changed > 0 if factor else changed == 0),
             f"native displayed arithmetic differs at master tick {tick}")
        measurements[str(tick)] = {"changed_pixels": changed, "max_rgb_error": peak}
    return measurements


def frame_record(tick, path, elapsed, stats):
    copied = path.with_suffix(".stats.json")
    shutil.copyfile(path.parent / "stats.json", copied)
    measured = native.scan_capture(path, extent=EXTENT, linear_rgb=True)
    measured.pop("file")
    return {**measured, "elapsed_ms": elapsed, "stats_sha256": native.digest(copied)}


def verify_sessions(out, receipt, packages):
    need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAMES
         and set(receipt["packages"]) == set(packages), "wrong readback inventory")
    for (arm, ticks), session in zip(TICKS.items(), receipt["sessions"], strict=True):
        folder = out / arm
        expected = {"stats.json", "stderr.log"} | {
            filename for tick in ticks for filename in (f"tick_{tick}.rgba32f", f"tick_{tick}.stats.json")}
        need({p.name for p in folder.iterdir()} == expected and
             session["package_sha256"] == packages[arm], "foreign native session")
        adapter = receipt["adapter"]
        terminal = capture.readback_stats(folder / "stats.json", adapter, packages[arm], len(ticks), extent=EXTENT)
        need(session["stats"] == terminal and
             capture.reader_contract._events(session["events"], terminal, ticks, packages[arm], extent=EXTENT) == adapter,
             "wrong adapter, event, or final fence")
        for count, (tick, recorded) in enumerate(zip(ticks, session["captures"], strict=True), 1):
            path = folder / f"tick_{tick}.rgba32f"
            stats = folder / f"tick_{tick}.stats.json"
            capture.readback_stats(stats, adapter, packages[arm], count, extent=EXTENT)
            measured = native.scan_capture(path, extent=EXTENT, linear_rgb=True)
            measured.pop("file")
            elapsed = recorded["elapsed_ms"]
            need(type(elapsed) is int and 0 <= elapsed <= session["elapsed_ms"]
                 and recorded == {"tick": tick, **measured, "elapsed_ms": elapsed, "stats_sha256": native.digest(stats)},
                 "native readback bytes or frame statistics differ")


def graph_helper(tools):
    helper = tools["nw02"]
    path = Path(helper["path"])
    return compiler._verified_nw02_executable(path, path.parent, expected_hash=helper["sha256"])


def compile_package(role, graph, output, cache, tools, context, working, deadline, cleanup):
    helper = tools["nw02"]
    focused.guard.verify_tools(tools, deadline)
    env = {**os.environ, "NW_CI_SHARED_DIGEST_HELPER": helper["path"], "NW_CI_SHARED_DIGEST_SHA256": helper["sha256"],
           "NW_CI_SHARED_DIGEST_SOURCE": context["source_sha"]}
    package = working / (role + ".nwp")
    command = [sys.executable, "-B", ROOT / "tools/nodewerkc.py", "export", graph, package,
               "--dxc", tools["dxc"]["path"], "--cache-dir", cache, "--render-profile", "1080p"]
    focused.setup_command(deadline, cleanup, command, cwd=working, log=working / "export.log", env=env,
                          timeout=LIMITS["packages"])
    model = nwp.decode_package(package.read_bytes(), allow_dev=False)
    need(model.capability.toolchain_dxc_version == PINNED, "unqualified package compiler: " + role)
    deadline.call("retain retired package " + role, shutil.copyfile, package, output)
    deadline.call("retain measured cache reuse " + role, shutil.copyfile,
                  package.with_suffix(".export") / "film_profile_stats.json", output.with_suffix(".stats.json"))


def package_phase(scratch, context, tools, deadline, cleanup):
    output = scratch / "evidence" / ARCHIVE_KEY
    output.mkdir()
    projects = source.stage(scratch / "inputs", context["source_sha"])
    with graph_helper(tools):
        numerical = source.check_sources(projects)
        for child in ("counterorbit", "orbital_transit"):
            projects[child] = source.direct_project(projects["linked"].with_name(child + ".nwgraph"),
                                                     scratch / (child + "-direct"))
    deadline.remaining("finish source replay with the prepared helper")
    seed = scratch / "shader-seed"
    baseline_work = scratch / "baseline-work"
    baseline_work.mkdir()
    compile_package("before", projects["before"], output / "before.nwp", seed,
                    tools, context, baseline_work, deadline, cleanup)

    # After the seed retires its contents have no writers. Each peer receives
    # a private cache and working directory and can compile its own misses.
    remaining = deadline.remaining("admit private exports")
    owner = runner_budget.OwnedBuilds(remaining, remaining, remaining, LIMITS["seal"], hard_end=cleanup.expires)

    def export(role, slots, family):
        work = scratch / (role + "-export")
        work.mkdir()
        argv = [sys.executable, "-B", __file__, "_export", role, str(scratch), str(owner.work_end)]
        owner.call("theta-subtract/" + role, family, argv, cwd=work, env=owned_environment(work, slots), phase="build")

    tasks = [(f"theta-subtract/{name}", ROLE, partial(export, name)) for name in TICKS if name != "before"]
    runner_budget.run_independent_owned(tasks, owner=owner, total=runner_budget.hosted_build_slots()).require_success()
    native.save(scratch / "proof.json", numerical)


def prepared_tools(prepared):
    records = {key: prepared["tools"]["files"][file] for key, file in zip(
        ("dxc", "dxcompiler.dll", "dxil.dll"), focused.DXC_FILES, strict=True)}
    need(records["dxc"]["sha256"] == FIXED_DXC_EXE, "unexpected active DXC")
    return {**records, "nw02": prepared["nw02"]}


def windows_phase(name, scratch, cutoff):
    context = focused.focused_context(SELECTOR)
    deadline = focused.guard.Deadline(cutoff, "Theta subtract " + name)
    cleanup = focused.guard.Deadline(cutoff + LIMITS["seal"], "Theta subtract retirement")
    native._command_deadline = cutoff
    output = scratch / "evidence"
    reader = output / "reader"
    runtime = scratch / "runtime"
    request = scratch / "runtime.json"
    if name == "runtime":
        started = time.monotonic()
        tools = focused.prepare_reader_runtime(reader, scratch, context, deadline, cleanup, minimal=True)
        helper = runtime / "nw_graph_cli.exe"
        identity = {"path": str(helper), "sha256": native.digest(helper)}
        with compiler._verified_nw02_executable(helper, runtime, expected_hash=identity["sha256"]):
            deadline.remaining("authenticate graph helper")
        native.save(request, {"identity": context, "started": started, "tools": tools, "nw02": identity})
        return
    if name == "graphics":
        focused.prepare_graphics_tools(reader, deadline, cleanup)
        return
    prepared = focused.read(request)
    need(prepared["identity"] == context, "foreign shared runtime predecessor")
    if name == "reader":
        focused.build_reader(reader, scratch, context, extra_inputs=EXTRA_INPUTS,
                             expires=cleanup.expires, prepared_runtime=(prepared["started"], prepared["tools"], prepared["nw02"]))
        return
    if name == "prepare":
        package_phase(scratch, context, prepared_tools(prepared), deadline, cleanup)
        return
    need(name == "capture", "unknown Windows phase")
    authentication = focused.guard.Deadline(min(cutoff, time.monotonic() + CAPTURE_SECONDS["authentication"]),
                                            "Theta capture authentication")
    bound = focused.read(reader / "setup.json")
    need(bound["identity"] == context, "foreign native predecessor")
    focused.guard.verify_tools(bound["tools"], authentication)
    inputs = output / "reader-inputs"
    inputs.mkdir()
    for key in ("reader", "nw02"):
        item = Path(bound["tools"][key]["path"])
        authentication.call("retain " + key, shutil.copyfile, item, inputs / item.name)
    for header in focused.RUNTIME_HEADERS:
        authentication.call("retain " + header, shutil.copyfile, runtime / "shaders/generated" / header, inputs / header)
    authentication.call("authenticate reader and helper", verify_reader_inputs, inputs, bound)
    frames = output / "frames"
    frames.mkdir()
    receipt = {"identity": context, "reader_sha256": bound["tools"]["reader"]["sha256"],
               "sessions": [], "frames_submitted": 0, "frames_captured": 0, "packages": {}}
    for arm, ticks in TICKS.items():
        path = output / ARCHIVE_KEY / (arm + ".nwp")
        receipt["packages"][arm] = native.digest(path)
        capture._capture_session(Path(bound["tools"]["reader"]["path"]), path, ticks, frames / arm, receipt, frame_record,
            extent=EXTENT, validation=True, frame_limit=FRAMES,
            deadline=min(cleanup.expires, cutoff + CAPTURE_SECONDS["cleanup"]),
            startup_seconds=CAPTURE_SECONDS["startup"], frame_seconds=CAPTURE_SECONDS["frame"],
            shutdown_seconds=CAPTURE_SECONDS["shutdown"], cleanup_seconds=CAPTURE_SECONDS["cleanup"],
            graceful_quit_seconds=CAPTURE_SECONDS["graceful_quit"])
    numerical = focused.read(scratch / "proof.json")
    receipt["numerical"] = numerical
    receipt["comparison"] = deadline.call("compare full frame RGB", check_pixels, frames, numerical["probe_codes"])
    native.save(output / "receipt.json", receipt)


def windows_export(role, scratch, cutoff):
    context = focused.focused_context(SELECTOR)
    prepared = focused.read(scratch / "runtime.json")
    need(prepared["identity"] == context and role in TICKS and role != "before", "foreign package arm")
    deadline = focused.guard.Deadline(cutoff, "Theta " + role)
    cleanup = focused.guard.Deadline(cutoff + LIMITS["seal"], "Theta package retirement")
    work = Path.cwd()
    cache = work / "cache"
    deadline.call("copy immutable shader seed", shutil.copytree, scratch / "shader-seed", cache)
    tools = prepared_tools(prepared)
    graph = (source.distribution.film_source(source.target(context["source_sha"]), scratch / "inputs/linked")
             if role == "linked" else scratch / (role + "-direct") / "direct.nwgraph")
    compile_package(role, graph, scratch / "evidence" / ARCHIVE_KEY / (role + ".nwp"), cache,
                    tools, context, work, deadline, cleanup)
    if role == "counterorbit":
        master = source.distribution.film_source(source.target(context["source_sha"]), scratch / "inputs/linked")
        with graph_helper(tools):
            selected = source.wrong_endpoint_program(master, work / "wrong-endpoint")
        deadline.remaining("finish wrong-endpoint source replay with the prepared helper")
        compiled = work / "wrong-endpoint.dxil"
        compiler.compile_generated_shader(selected, compiled,
            dxc_executable=tools["dxc"]["path"], optimization="O2",
            pinned_dxc_version=PINNED, allow_unpinned_dxc=False)
        deadline.call("retain valid wrong-endpoint shader", shutil.copyfile, compiled,
                      scratch / "evidence" / ARCHIVE_KEY / compiled.name)


def produce():
    context = focused.focused_context(SELECTOR)
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR], "select exactly the Theta fade proof")
    out = ROOT / "build/pr-focused/evidence" / EVIDENCE
    out.mkdir(parents=True)
    scratch = Path(mkdtemp(prefix=EVIDENCE + "-", dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT), "private proof storage is outside the checkout")
    (scratch / "evidence/reader").mkdir(parents=True)
    setup, packages, observe, seal = (LIMITS[key] for key in ("setup", "packages", "capture", "seal"))
    owner = runner_budget.OwnedBuilds(setup + packages + observe, setup, setup, seal)
    setup_end = owner.work_end - packages - observe
    phase = "shared graph and runtime"

    def run(name, slots, family, cutoff):
        work = scratch / (name + "-phase")
        work.mkdir()
        budget = cutoff - time.monotonic()
        need(budget > 0, "phase deadline before launch: " + name)
        window = runner_budget.OwnedBuilds(budget, budget, budget, seal, hard_end=cutoff + seal)
        args = [sys.executable, "-B", __file__, "_windows", name, str(scratch), str(window.work_end)]
        window.call("theta-subtract/" + name, family, args, cwd=work, env=owned_environment(work, slots), phase="build")

    try:
        started = time.monotonic()
        run("runtime", runner_budget.hosted_build_slots(), owner.family(), setup_end - seal)
        elapsed = {"runtime": time.monotonic() - started}
        phase = "reader and source packages"
        began = time.monotonic()
        package_end = min(began + packages, owner.work_end - observe)
        tasks = [("theta-subtract/" + name, ROLE, partial(run, name, cutoff=cutoff)) for name, cutoff in
                 (("reader", setup_end - seal), ("graphics", setup_end - seal), ("prepare", package_end))]
        runner_budget.run_independent_owned(tasks, owner=owner).require_success()
        elapsed["prepare"] = time.monotonic() - began
        phase = "serial direct and linked captures"
        began = time.monotonic()
        run("capture", 1, owner.family(), min(began + observe, owner.work_end))
        elapsed["capture"] = time.monotonic() - began
        phase = "seal retired evidence"
        stage = scratch / "evidence"
        receipt = focused.read(stage / "receipt.json")
        receipt.update(status="passed", elapsed=elapsed)
        native.save(stage / "receipt.json", receipt)
        terminal = focused.guard.Deadline(min(owner.hard_end, time.monotonic() + seal), "Theta evidence seal")
        terminal.call("copy retired evidence", shutil.copytree, stage, out, dirs_exist_ok=True)
        terminal.call("remove retired scratch", shutil.rmtree, scratch)
        focused.seal(out, ROLE, context, terminal)
    except BaseException as first:
        try:
            focused.guard.save_failure(out / "receipt.json", {"status": "stopped", "phase": phase,
                                       "reason": str(first), "scratch": str(scratch)})
        except Exception as secondary:
            first.add_note("failed receipt: " + str(secondary))
        raise


def package_programs(folder, projects, replay):
    models, generated, plans = {}, {}, {}
    for name in TICKS:
        path = folder / (name + ".nwp")
        model = nwp.decode_package(path.read_bytes(), allow_dev=False)
        plan, lowered = source.lower(projects[name])
        resources, parameters, init, frame, selected, shaders, _ = lowered
        roots = whole.shader_root_ids(init)
        need((model.resources, model.parameters, model.initialization, model.frame, model.root_signatures, model.audio_song)
             == (resources, parameters, init, frame, whole.program_roots(selected), plan.score)
             and model.capability.toolchain_identity == "dxc:" + PINNED, "sealed package differs from source: " + name)
        for slot, (actual, expected) in enumerate(zip(model.shaders, shaders, strict=True), 1):
            need(actual == nwp.ShaderRecord(slot, expected.entry_point, expected.target, actual.blob, roots[slot],
                                           expected.family, *expected.thread_group), "sealed shader role differs: " + name)
        models[name], generated[name], plans[name] = model, shaders, (plan, frame)
    before, linked = models["before"], models["linked"]
    need((before.resources, before.parameters, before.initialization, before.frame, before.root_signatures, before.audio_song)
         == (linked.resources, linked.parameters, linked.initialization, linked.frame, linked.root_signatures, linked.audio_song),
         "subtractive authoring changed package data or commands")
    changed = [slot for slot, (old, new) in enumerate(zip(generated["before"], generated["linked"], strict=True), 1)
               if old != new]
    need(len(changed) == 18, "expected exactly six changed source translation triples")
    plan, frame = plans["linked"]
    children = {child + ".nwgraph" for _, child, *_ in source.WINDOWS}
    cues = {i: cue for i, cue in enumerate(plan.clips) if cue.target in children}
    starts = [i for i, op in enumerate(frame) if op.opcode == "frame.select_cue"] + [len(frame)]
    origins = raster_role_sources(plan, linked)
    owners = {}
    for (i, cue), demand in zip(cues.items(), authored_cues(replace(plan, clips=tuple(cues.values()))), strict=True):
        roles, _, _ = resolve_scene_block(i, demand, frame[starts[i]:starts[i+1]], generated["linked"],
                                         known_markers=known_material_markers())
        role, = (role for role in roles if role.entry == "CSMain" and any(
            feature.name == "screen_layers" and feature.version == 2 for feature in role.authored.features))
        need(all(origins[role.slot+offset] == [[i, source.sha256(cue.graph.encode()).hexdigest()]]
                 for offset in range(3)), "wrong mixed-film occurrence ownership")
        owners[role.slot] = cue.target
    need(set(owners.values()) == children
         and len(owners) == 6 and
         set(changed) == {slot + offset for slot in owners for offset in range(3)} and
         all(tuple(generated["linked"][slot+i-1].entry_point for i in range(3)) ==
             ("CSMain", "FilmPrepare", "FilmRefit") for slot in owners), "changed role ownership differs")
    for slot, (left, right) in enumerate(zip(before.shaders, linked.shaders, strict=True), 1):
        need(slot in changed or left.blob == right.blob, "unaffected compiled role changed")

    ordinals = {}

    def check(shader, blob):
        key = shader.hlsl_sha256, shader.entry_point
        ordinal = ordinals.setdefault(key, len(ordinals))
        if shader.entry_point == "FilmCompose":
            return replay.verify_layered_compositor(hlsl=shader.hlsl, slot=ordinal, actual_dxil=blob)
        return replay.verify(hlsl=shader.hlsl, slot=ordinal, actual_dxil=blob, entry_point=shader.entry_point)

    compiled_deltas = []
    for slot in changed:
        i = slot - 1
        check(generated["before"][i], before.shaders[i].blob)
        check(generated["linked"][i], linked.shaders[i].blob)
        if before.shaders[i].blob != linked.shaders[i].blob:
            compiled_deltas.append(slot)
    for name in ("counterorbit", "orbital_transit"):
        owner, = (slot for slot, child in owners.items() if child == name + ".nwgraph")
        for actual, expected, linked_role in zip(models[name].shaders[:3], generated[name][:3],
                                                linked.shaders[owner-1:owner+2], strict=True):
            check(expected, actual.blob)
            need(actual.blob == linked_role.blob, "direct and linked executable roles differ: " + name)
    for name in TICKS:
        composed, = ((shader, row.blob) for shader, row in zip(generated[name], models[name].shaders, strict=True)
                     if shader.entry_point == "FilmCompose")
        check(*composed)

    donor = (folder / "wrong-endpoint.dxil").read_bytes()
    owner, = (slot for slot, child in owners.items() if child == "counterorbit.nwgraph")
    donor_role = source.wrong_endpoint_program(projects["linked"], projects["counterorbit"].parent.parent / "donor")
    check(donor_role, donor)
    replaced = list(linked.shaders)
    replaced[owner-1] = replace(replaced[owner-1], blob=donor)
    decoded = nwp.decode_package(nwp.encode_package(replace(linked, shaders=replaced)), allow_dev=False)
    try:
        check(generated["linked"][owner-1], decoded.shaders[owner-1].blob)
    except ValueError as exc:
        need("differs from independently compiled program" in str(exc), "donor failed before exact program comparison")
    else:
        raise ValueError("Theta subtract: admitted source-valid 65536 donor")
    return {"source_translations_changed": changed, "screen_slots": owners, "compiled_slots_changed": compiled_deltas,
            "rejected_endpoint_donor_slot": owner, "replay": replay.metrics()}


def receive_worker(evidence, focused_receipt, expected, scratch, archive, cutoff):
    deadline = focused.guard.Deadline(cutoff, "Theta independent receipt")
    context = focused.receive(evidence, focused_receipt, ROLE, SELECTOR, expected)
    need(type(context.get("pr_number")) is int and context["pr_number"] == expected["pr_number"],
         "foreign focused pull request identity")
    run = focused.read(focused_receipt)
    need(run["requested"] == run["collected"] == [SELECTOR], "not the singleton Theta proof")
    bound, _ = focused.verify_setup(evidence / "reader", context, extra_inputs=EXTRA_INPUTS)
    verify_reader_inputs(evidence / "reader-inputs", bound)
    need({p.name for p in evidence.iterdir()} == {payload.FILE, "reader", "reader-inputs", "packages", "frames", "receipt.json"}
         and {p.name for p in (evidence / "packages").iterdir()} ==
         {name + suffix for name in TICKS for suffix in (".nwp", ".stats.json")} | {"wrong-endpoint.dxil"}
         and {p.name for p in (evidence / "frames").iterdir()} == set(TICKS), "foreign native proof members")
    report = focused.read(evidence / "receipt.json")
    need(report["status"] == "passed" and report["identity"] == context
         and report["reader_sha256"] == bound["tools"]["reader"]["sha256"], "foreign producer receipt")
    elapsed = report["elapsed"]
    need(set(elapsed) == {"runtime", "prepare", "capture"}
         and all(type(v) in (float, int) and math.isfinite(v) and v > 0 for v in elapsed.values())
         and elapsed["runtime"] < LIMITS["setup"] and elapsed["prepare"] <= max(LIMITS["setup"], LIMITS["packages"])
         and elapsed["capture"] <= LIMITS["capture"], "foreign producer timing")
    projects = deadline.call("stage independent authored sources", source.stage, scratch / "inputs", context["source_sha"])
    numerical = deadline.call("verify all source event tracks", source.check_sources, projects)
    source_controls = deadline.call("reject valid timing and order substitutions", source.reject_source_donors, projects, scratch)
    for child in ("counterorbit", "orbital_transit"):
        projects[child] = source.direct_project(projects["linked"].with_name(child + ".nwgraph"), scratch / child)
    packages = {name: native.digest(evidence / "packages" / (name + ".nwp")) for name in TICKS}
    need(packages == report["packages"] and numerical == report["numerical"], "wrong package identity or authored phase")
    cache = {name: focused.read(evidence / "packages" / (name + ".stats.json")) for name in TICKS}
    for name, row in cache.items():
        hits, compiles, unique = (row[key] for key in ("shader_cache_hits", "shader_dxil_compiles", "unique_shader_sources"))
        need(all(type(v) is int and v >= 0 for v in (hits, compiles, unique)) and hits + compiles == unique
             and row["render_profile"] == "1080p" and (hits == 0 if name == "before" else hits > 0),
             "wrong immutable seed cache statistics: " + name)
    deadline.call("authenticate all native readbacks", verify_sessions, evidence / "frames", report, packages)
    comparison = deadline.call("independently compare native pixels", check_pixels, evidence / "frames", numerical["probe_codes"])
    need(comparison == report["comparison"], "native observation values differ")
    with shared_replay_archive(scratch / "dxc.tar.gz", owned_group=True), SolidSurfaceReplay(
            archive=Path(archive) if archive else None, expires=cutoff) as replay:
        programs = package_programs(evidence / "packages", projects, replay)
    deadline.call("save independent receipt", native.save, scratch / "result.json",
                  {"identity": context, "status": "passed", "packages": packages, "numerical": numerical,
                   "comparison": comparison, "programs": programs, "source_controls": source_controls,
                   "cache": cache})


def receive(evidence, focused_receipt, expected, archive=None):
    scratch = Path(mkdtemp(prefix=EVIDENCE + "-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT), "private receiver files must be outside the checkout")
    owner = LinuxOwner(600, LIMITS["seal"])
    argv = [sys.executable, "-B", __file__, "_receive", str(evidence.resolve(strict=True)),
            str(focused_receipt.resolve(strict=True)), json.dumps(expected), str(scratch),
            str(archive.resolve(strict=True)) if archive else "", str(owner.work_end)]
    owner.run([Command(ROLE, argv, scratch, owned_environment(scratch, 1), 600)], workers=1)
    result = focused.read(scratch / "result.json")
    shutil.rmtree(scratch)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    worker = modes.add_parser("_windows")
    worker.add_argument("phase", choices=("runtime", "reader", "graphics", "prepare", "capture"))
    worker.add_argument("scratch", type=Path)
    worker.add_argument("cutoff", type=float)
    export = modes.add_parser("_export")
    export.add_argument("role", choices=("counterorbit", "orbital_transit", "linked"))
    export.add_argument("scratch", type=Path)
    export.add_argument("cutoff", type=float)
    receiver = modes.add_parser("_receive")
    receiver.add_argument("evidence", type=Path)
    receiver.add_argument("receipt", type=Path)
    receiver.add_argument("expected", type=json.loads)
    receiver.add_argument("scratch", type=Path)
    receiver.add_argument("archive")
    receiver.add_argument("cutoff", type=float)
    verify = modes.add_parser("verify")
    verify.add_argument("evidence", type=Path)
    verify.add_argument("receipt", type=Path)
    verify.add_argument("--archive", type=Path)
    for key in ("repository", "run", "attempt", "source", "base", "ref"):
        verify.add_argument("--" + key, required=True)
    verify.add_argument("--pr", required=True, type=int)
    args = parser.parse_args()
    if args.mode == "_windows":
        windows_phase(args.phase, args.scratch, args.cutoff)
    elif args.mode == "_export":
        windows_export(args.role, args.scratch, args.cutoff)
    elif args.mode == "_receive":
        receive_worker(args.evidence, args.receipt, args.expected, args.scratch, args.archive, args.cutoff)
    else:
        need(args.pr > 0, "positive exact PR required")
        expected = {"repository": args.repository, "run_id": args.run, "run_attempt": args.attempt,
                    "source_sha": args.source, "base_sha": args.base, "source_ref": args.ref, "pr_number": args.pr}
        print(json.dumps(receive(args.evidence, args.receipt, expected, archive=args.archive), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
