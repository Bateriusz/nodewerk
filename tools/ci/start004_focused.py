"""Explicit start004 Windows observations and independently received artifacts."""
from argparse import ArgumentParser
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
import os
import re
import shutil
import subprocess
import sys
import time

import bunt_film_native as capture
import focused_native_setup as setup
import native_wait_observation as waits
from screen_layer_subtract_native import owned_environment
import start004_actor_native as actor
import start004_projection_native as historical

ROOT = historical.ROOT
ACTOR_SELECTOR = "tests/test_ci_start004_actor_journal.py::test_live_start004_actor_windows"
STUDIO_SELECTOR = "tests/test_nw06_raster_spatial_source.py::test_real_windows_spatial_studio_export_and_native_reader"
ACTOR_ROLE = "focused-start004-actor.v1"
STUDIO_ROLE = "focused-start004-cage-fhd-pe.v2"
SOURCE_INPUTS = ("samples/candytron", "fixtures/nw06/section-surface",
                 "fixtures/nw06/raster-lighting/source-room-linked.nwgraph",
                 "fixtures/nw06/raster-spatial/source-filter.nwgraph",
                 "fixtures/whole_film/projection-translation", "fixtures/whole_film/candytron-start004-raster")
PREFLIGHT_SECONDS, SETUP_SECONDS, HISTORY_SECONDS, ACTOR_SECONDS = 150, 150, 390, 420
RELEASE_SETUP_SECONDS, STUDIO_SECONDS = 210, 690
HISTORY_BYTES, RETAINED_ACTOR_BYTES = 696827904, 100122624
ACTOR_RECEIVE_SECONDS, REPLAY_TOOL_SECONDS = 600, 90


def need(condition, message):
    if not condition:
        raise ValueError("start004 focused: " + message)


def selected_context(selector):
    need(setup.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [selector],
         "select exactly one authored start004 proof")
    return setup.focused_context(selector)


def evidence_root(name):
    directory = (ROOT / "build/pr-focused/evidence" / name).resolve()
    need(directory.is_relative_to(ROOT) and not directory.exists(), "expected a fresh focused evidence directory")
    directory.mkdir(parents=True)
    return directory


def preflight(out):
    raw = os.environ.get("NW_CI_FOCUSED_STARTED_MS", "")
    need(re.fullmatch(r"[0-9]{13}", raw) is not None, "missing focused job start")
    elapsed = time.time() - int(raw) / 1000
    need(0 <= elapsed < PREFLIGHT_SECONDS, "authenticated Windows preflight exceeded its limit")
    deadline = setup.guard.Deadline(time.monotonic() + PREFLIGHT_SECONDS - elapsed, "focused preflight")
    for revision, tree in ((historical.SOURCE_COMMIT, historical.SOURCE_TREE),
                           (historical.HISTORICAL_V3_COMMIT, historical.HISTORICAL_V3_TREE),
                           (actor.HISTORICAL_V4_COMMIT, actor.HISTORICAL_V4_TREE)):
        git = partial(setup.native.git, ROOT)
        try:
            actual = deadline.call("resolve historical authority", git, "rev-parse", "--verify", revision + "^{tree}")
        except subprocess.CalledProcessError:
            setup.setup_command(deadline, deadline, ["git", "fetch", "--no-tags", "--no-recurse-submodules",
                                "--depth=1", "origin", revision], cwd=ROOT, log=out / (revision[:8] + "-fetch.log"))
            actual = deadline.call("resolve fetched authority", git, "rev-parse", "--verify", revision + "^{tree}")
        need(actual == tree, "fetched historical tree differs")
    deadline.remaining("finish historical preflight")
    return time.time() - int(raw) / 1000


def digest_environment(identity, helper, digest):
    return {**os.environ, "NW_CI_SHARED_DIGEST_HELPER": str(helper), "NW_CI_SHARED_DIGEST_SHA256": digest,
            "NW_CI_SHARED_DIGEST_SOURCE": identity["source_sha"]}


def run_focused_command(work, terminal, arguments, *, log, env):
    setup.setup_command(work, terminal, arguments, cwd=ROOT, log=log, env=env,
                        timeout=work.remaining("launch " + log.stem))


def run_actor():
    context = selected_context(ACTOR_SELECTOR)
    out = evidence_root("start004-actor")
    record = {"identity": context, "status": "stopped", "phase": "preflight"}
    scratch = TemporaryDirectory(prefix="start004-actor-focused-", ignore_cleanup_errors=True)
    try:
        record["preflight_seconds"] = preflight(out)
        record["phase"] = "reader build"
        bound, _ = setup.build_reader(out / "reader", Path(scratch.name).resolve(), context,
                                      extra_inputs=SOURCE_INPUTS, setup_seconds=SETUP_SECONDS)
        tools = bound["tools"]
        env = digest_environment(context, tools["nw02"]["path"], tools["nw02"]["sha256"])
        common = ["--reader-receipt", out / "reader/setup.json", "--revision", context["source_sha"],
                  "--dxc", tools["dxc"]["path"]]
        for phase, module, limit, reserve, options in (
                ("historical", historical, HISTORY_SECONDS, 10,
                 ["--cache-dir", Path(scratch.name).resolve() / "historical-shaders"]),
                ("actor", actor, ACTOR_SECONDS, 30, ["--historical-receipt", out / "historical/receipt.json"])):
            record["phase"] = phase
            started = time.monotonic()
            terminal = setup.guard.Deadline(started + limit, phase + " focused retirement")
            work = setup.guard.Deadline(started + limit - reserve, phase + " focused command")
            args = [sys.executable, module.__file__, *common, *options, "--out", out / phase]
            run_focused_command(work, terminal, args, log=out / (phase + ".log"), env=env)
            receipt = setup.read(out / phase / "receipt.json")
            need(receipt["status"] == "passed" and receipt["actions"] == context, "failed or foreign " + phase)
            record[phase + "_seconds"] = time.monotonic() - started
        record["phase"] = "complete"
        record["status"] = "passed"
        terminal.call("retire focused build root", scratch.cleanup)
        need(not Path(scratch.name).exists(), "focused build root did not retire")
        setup.guard.seal(out / "receipt.json", record, terminal)
        setup.seal(out, ACTOR_ROLE, context, terminal)
    except BaseException as exc:
        record.update(status="stopped", reason=str(exc))
        setup.guard.save_failure(out / "receipt.json", record)
        raise
    finally:
        scratch.cleanup()


def retained_frames(folder, sessions, extent, expected_ticks):
    seen = set()
    for (name, ticks), session in zip(expected_ticks.items(), sessions, strict=True):
        need([item["tick"] for item in session["captures"]] == list(ticks), "wrong recorded tick sequence: " + name)
        for row in session["captures"]:
            path = folder / row["path"]
            file = path.resolve(strict=True)
            need(path == file and file.is_relative_to(folder / name) and file not in seen, "foreign or reused retained frame path")
            seen.add(file)
            measured = capture.scan_frame(file, width=extent[name][0], height=extent[name][1])
            need(all(row[key] == value for key, value in measured.items()), "changed retained frame bytes")
            yield row, file


def verify_actor_frames(root, receipt):
    reload, cold, direct, linked = receipt["sessions"]
    frames = list(retained_frames(root, iter((reload, cold, direct)),
        {"actor_neutral_reload": (96, 96), "actor_neutral_cold": (96, 96), "actor_direct": historical.FHD},
        {key: actor.SESSIONS[key] for key in ("actor_neutral_reload", "actor_neutral_cold", "actor_direct")}))
    need(sum(row["bytes"] for row, _ in frames) == RETAINED_ACTOR_BYTES, "wrong actor retained-frame budget")
    first, hot, restored, cold_pixels = (path.read_bytes() for _, path in frames[:4])
    for raw in (first, hot, restored, cold_pixels):
        actor.neutral_pixels(raw)
    need(first == restored and hot == cold_pixels and first != hot, "actor retained neutral comparison differs")
    event_dir = root / "actor_neutral_reload"
    snapshots = {index: (event_dir / f"{index}-{role}-stats.json", frames[index-1][1])
                 for index, role in enumerate(("a", "c", "a"), 1)}
    replayed = waits.validate_two_load_success((event_dir / "commands.jsonl").read_bytes(),
        (event_dir / "stdout.log").read_bytes(), snapshots, a_sha256=receipt["package_sha256"]["a"],
        c_sha256=receipt["package_sha256"]["c"], end_ns=reload["deadline_ns"],
        stderr_size=(event_dir / "stderr.log").stat().st_size)
    need(replayed == reload["journal"], "actor journal receipt differs from snapshots and original stream")
    for name, role, session in (("actor_neutral_cold", "c", cold), ("actor_direct", "actor_direct", direct),
                                ("actor_linked", "actor_linked", linked)):
        extent = (96, 96) if name == "actor_neutral_cold" else historical.FHD
        verify_session(root / name, session, actor.SESSIONS[name], receipt["adapter"],
                       receipt["package_sha256"][role], extent)
    by_tick = {row["tick"]: row for row, _ in frames[4:]}
    for expected_tick, row in zip(actor.LINKED_TICKS, linked["captures"], strict=True):
        direct_tick = actor.LIVE_TICKS[expected_tick]
        actual = by_tick[direct_tick]
        need(row["tick"] == expected_tick and row["compared_direct_tick"] == direct_tick and
             row["sha256"] == actual["sha256"] and row["bytes"] == actual["bytes"] and
             row["stats"]["fence_retired"] is True and
             row["stats"]["package_sha256"] == receipt["package_sha256"]["actor_linked"],
             "linked actor comparison differs from retained direct evidence")


def verify_session(directory, session, ticks, adapter, package, extent):
    events = session["events"]
    need(session["package_sha256"] == package and capture.exact(capture.adapter_identity(events[0], package), adapter) and
         len(events) == len(ticks) + 2 and capture.exact(events[-1], {"event": "shutdown", "ok": True,
             "fence_retired": True, "session_renders": len(ticks)}), "wrong reader retirement transcript")
    for tick, event in zip(ticks, events[1:-1], strict=True):
        need(capture.exact(event, {"event": "rendered", "ok": True, "tick": tick, "capture": True, "stats": True,
                                   "exit_code": 0}), "wrong recorded actor render event")
    stats = capture.readback_stats(directory / "stats.json", adapter, package, len(ticks),
                                  offline_frame_wait_ms=5000, extent=extent)
    need(capture.exact(stats, session["stats"]), "wrong final reader stats")


def verify_historical_frames(directory, receipt):
    paths = {}
    comparisons = []
    extent = {name: historical.SMALL if name.startswith("neutral") else historical.FHD for name in historical.ROLES}
    size = 0
    for (name, ticks), session in zip(historical.ROLES.items(), receipt["sessions"], strict=True):
        verify_session(directory / name, session, ticks, receipt["adapter"], receipt["package_sha256"][name], extent[name])
        for ordinal, (row, path) in enumerate(retained_frames(directory, (session,), extent, {name: ticks})):
            tick = ticks[ordinal]
            need(row["ordinal"] == ordinal and row["nonblack_pixels"] > 0, "invalid historical capture ordinal or content")
            size += row["bytes"]
            tests = []
            if name in ("direct", "disabled") and ordinal % 2:
                tests.append((name, ordinal-1, name == "disabled", name + " occurrence " + str(ordinal//2)))
            if name == "disabled":
                tests.append(("direct", ordinal, False, "dynamic versus disabled"))
            if name == "linked":
                tests.append(("direct", ordinal if ordinal < 6 else 0, True, "direct versus linked"))
                if ordinal == 6:
                    tests.append(("linked", 0, True, "backward repeat"))
            if name.startswith("neutral"):
                pixels = historical.neutral_pixels(path, name == "neutral-edited")
                need(all(row[key] == value for key, value in pixels.items()), "wrong historical neutral pixel receipt")
                if name == "neutral-edited":
                    tests.append(("neutral", 0, False, "neutral endpoint edit"))
            if name == "actual-color":
                tests.append(("direct", 0, False, "actual color versus white (v3/v2 cross-version sanity)"))
            if name == "actual-color-linked":
                tests.append(("actual-color", 0, True, "actual-color direct versus current linked"))
            for reference, at, equal, predicate in tests:
                earlier = paths[reference, at]
                first = historical.compare_bytes(path, earlier, equal=equal, label=predicate)
                comparisons.append(dict(role=name, ordinal=ordinal, tick=tick, predicate=predicate, equal=equal,
                                        first_difference=first, bytes=row["bytes"], reference_sha256=capture.filehash(earlier)))
            paths[name, ordinal] = path
    need(size == HISTORY_BYTES and comparisons == receipt["comparisons"], "wrong historical retained-frame evidence")


def verify_actor_role(replay, ordinal, generated, actual, proof, slot, recorded):
    from raster_shader_verify import layout, program

    need(actual == (proof / f"raster-{slot}.dxil").read_bytes() == (proof / "actual.dxil").read_bytes(),
         "recorded Windows replay differs from exact package role")
    need((proof / f"raster-{slot}.hlsl").read_text(encoding="utf-8") == generated.hlsl, "replayed Windows HLSL differs")
    _, shader_digest = layout(actual, generated.target)
    dumped = (proof / "dump.txt").read_bytes().replace(b"\r\n", b"\n").split(b"\n", 1)[1]
    checked = program(dumped, "windows", shader_digest, entry=generated.entry_point, target=generated.target,
                      group=generated.thread_group, family=generated.family)
    need(recorded == {"hlsl_sha256": generated.hlsl_sha256, "windows_dxil_sha256": historical.sha(actual),
                      "checked_ir_sha256": historical.sha(checked), "entry": generated.entry_point,
                      "target": generated.target}, "wrong recorded Windows role receipt")
    independent = replay.verify(hlsl=generated.hlsl, slot=ordinal, actual_dxil=actual, entry_point=generated.entry_point,
                                target=generated.target, thread_group=generated.thread_group, family=generated.family)
    need(independent["windows_dxil_sha256"] == recorded["windows_dxil_sha256"] and
         independent["canonical_ir_sha256"] == recorded["checked_ir_sha256"],
         "independent actor program replay differs from the Windows role receipt")


def verify_actor_programs(root, previous, old, new, replay):
    originals = historical.authenticated_sources()
    frozen = actor.historical_v4_sources(originals)
    need(new["historical_v4_stage"] == {"commit": actor.HISTORICAL_V4_COMMIT, "tree": actor.HISTORICAL_V4_TREE,
                                      "sha256": {name: historical.sha(raw) for name, raw in frozen.items()}},
         "wrong historical actor companion identity")
    source = root / "source"
    live = historical.parse(frozen[historical.STOCK], historical.STOCK)
    ordinary = {"a": "actor-a.nwp", "c": "actor-c.nwp", "actor_direct": "actor_direct.nwp",
                "actor_linked": "actor_linked.nwp"}
    models = {role: historical.nwp.decode_package((root / name).read_bytes(), allow_dev=False)
              for role, name in ordinary.items()}
    need({role: capture.filehash(root / name) for role, name in ordinary.items()} == new["package_sha256"],
         "actor ordinary package inventory differs")
    leaves = {}
    for role, graph in zip(("a", "c"), actor.neutral_documents(live), strict=True):
        path = source / f"actor-{role}.nwgraph"
        need(path.read_bytes() == historical.compiler.emit_semantic_graph_text(graph).encode(), "wrong neutral source projection")
        leaves[role] = historical.direct_model(historical.compiler.load_graph(path), models[role])
    live_path = source / historical.STOCK
    need(live_path.read_bytes() == frozen[historical.STOCK], "wrong actor source authority")
    leaves["actor_direct"] = historical.direct_model(historical.compiler.load_graph(live_path), models["actor_direct"])
    old_path = previous / "actual-color-linked.nwp"
    need(capture.filehash(old_path) == old["package_sha256"]["actual-color-linked"], "wrong historical peer package")
    old_model = historical.nwp.decode_package(old_path.read_bytes(), allow_dev=False)
    old_master = historical.compiler.load_graph(source / "historical-v3-master" / historical.MASTER)
    historical.check_staged_master(old_master, historical.historical_v3_sources(originals))
    old_film = historical.canonical_linked_model(old_master, originals, old_model, historical.STOCK,
                                               historical.historical_v3_source())[1][5]
    live_master = historical.compiler.load_graph(source / "historical-v4-master" / historical.MASTER)
    historical.check_staged_master(live_master, frozen)
    live_model = models["actor_linked"]
    live_film = historical.canonical_linked_model(live_master, originals, live_model, historical.STOCK,
                                                frozen[historical.STOCK])[1][5]
    need(len(live_film) == actor.HISTORICAL_LINKED_ROLES, "wrong historical actor linked role inventory")
    direct_roles = tuple(role.generated for role in leaves["actor_direct"].shaders)
    need(actor.compare_roles(direct_roles, models["actor_direct"].shaders, live_film[28:86], live_model.shaders[28:86]) == 58
         and actor.compare_roles(old_film[:28] + old_film[62:], old_model.shaders[:28] + old_model.shaders[62:],
                                 live_film[:28] + live_film[86:], live_model.shaders[:28] + live_model.shaders[86:]) == 77,
         "actor linked role correspondence differs")
    changed, _ = actor.changed_role(leaves["a"], leaves["c"], "RasterSectionCS")
    ordinal = 0
    for role, folder, slots in (("a", "replay-a", range(1, 26)), ("c", "replay-c", (changed,)),
                                ("actor_direct", "replay-live", range(1, 59))):
        need(set(new["windows_roles"][role]) == {str(slot) for slot in slots}, "wrong fresh replay inventory")
        for slot in slots:
            generated = leaves[role].shaders[slot-1].generated
            proof = root / folder / f"role-{slot}"
            actual = models[role].shaders[slot-1].blob
            verify_actor_role(replay, ordinal, generated, actual, proof, slot, new["windows_roles"][role][str(slot)])
            ordinal += 1
    for slot, role in enumerate(leaves["a"].shaders, 1):
        if slot != changed:
            other = leaves["c"].shaders[slot-1]
            need(actor.shader_key(role.generated) == actor.shader_key(other.generated) and
                 models["a"].shaders[slot-1].blob == models["c"].shaders[slot-1].blob, "nonselected neutral role changed")


def receive_actor(root, focused_receipt, expected, archive):
    from raster_shader_verify import RasterShaderReplay
    from solid_surface_shader_verify import SolidSurfaceReplay

    started = time.monotonic()
    terminal = setup.guard.Deadline(started + ACTOR_RECEIVE_SECONDS, "independent focused actor receipt")
    root = root.resolve(strict=True)
    context = terminal.call("authenticate actor payload", setup.receive, root, focused_receipt,
                            ACTOR_ROLE, ACTOR_SELECTOR, expected)
    bound, _ = terminal.call("authenticate actor tools", setup.verify_setup, root / "reader", context,
                             extra_inputs=SOURCE_INPUTS, setup_seconds=SETUP_SECONDS)
    old, new = (setup.read(root / phase / "receipt.json") for phase in ("historical", "actor"))
    run = setup.read(root / "receipt.json")
    need(run["status"] == "passed" and run["identity"] == context and run["phase"] == "complete" and
         0 < run["preflight_seconds"] <= PREFLIGHT_SECONDS and 0 < run["historical_seconds"] <= HISTORY_SECONDS and
         0 < run["actor_seconds"] <= ACTOR_SECONDS, "wrong focused actor qualification receipt")
    for row, size in ((old, historical.FRAME_LIMIT), (new, actor.FRAME_LIMIT)):
        need(row["status"] == "passed" and row["actions"] == context and
             row["frames_submitted"] == row["frames_captured"] == size and
             row["reader_sha256"] == bound["tools"]["reader"]["sha256"] and
             row["dxc_sha256"] == bound["tools"]["dxc"]["sha256"], "foreign actor observation receipt")
    need(old["adapter"] == new["adapter"] and new["historical_receipt_sha256"] ==
         capture.filehash(root / "historical/receipt.json"), "historical/native observation handoff differs")
    terminal.call("recheck historical frames", verify_historical_frames, root / "historical", old)
    inventory = setup.read(root / "actor" / actor.INVENTORY)
    need(inventory["files"] == actor.evidence_inventory(root / "actor", min(terminal.expires, time.monotonic() + 120)),
         "wrong actor command evidence seal")
    terminal.call("recheck actor frames", verify_actor_frames, root / "actor", new)
    # The pinned replay tool retires each Linux child within 90 seconds.
    work = setup.guard.Deadline(terminal.expires - REPLAY_TOOL_SECONDS, "independent actor program replay")
    with SolidSurfaceReplay(archive=archive) as tooling:
        tooling._run = partial(work.call, "run pinned DXC or validator", tooling._run)
        work.call("replay 84 exact actor slots", verify_actor_programs, root / "actor", root / "historical",
                  old, new, RasterShaderReplay(tooling))
        metrics = tooling.metrics()
    need(metrics["matched_slots"] == 84, "wrong independent actor program inventory")
    terminal.remaining("finish independent actor replay")
    return {"identity": context, "status": "passed", "historical_frames": historical.FRAME_LIMIT,
            "actor_frames": actor.FRAME_LIMIT, "actor_replayed_roles": metrics["matched_slots"],
            "actor_expected_compiles": metrics["distinct_compiles"],
            "receive_seconds": time.monotonic() - started}


def release_setup(out, scratch, context, cutoff):
    from ci import release_inputs
    from production_distribution import verify_build_facts

    started = time.monotonic()
    terminal = setup.guard.Deadline(cutoff + 20, "private Studio release setup")
    work = setup.guard.Deadline(terminal.expires - 20, "private Studio release tools")
    run = partial(setup.setup_command, work, terminal, cwd=ROOT)
    requested = shutil.which("dxc.exe")
    need(requested is not None, "missing bootstrapped Studio compiler")
    dxc = Path(requested).resolve(strict=True)
    actual = work.call("authenticate Studio toolchain", setup.native.toolchain, ROOT,
                        Path(os.environ["RUNNER_TEMP"]) / "nw01-bootstrap-provenance.json", dxc,
                        context["source_sha"])
    slots = setup.runner_budget.build_slots()
    build = scratch / "nw07-release"
    run(["cmake", "--preset", "nw07-release", "-B", build, "-DNW_BUILD_AUDIO=OFF"],
        log=out / "release-configure.log")
    run(["cmake", "--build", build, "--target", "nw_procedural_image_player", "nw06_capability_check",
         "nw_graph_cli", "--parallel", str(slots)], log=out / "release-build.log")
    template = build / "staging/procedural_image_player/nw_procedural_image_player.exe"
    checker = build / "nw06_capability_check.exe"
    helper = build / "nw_graph_cli.exe"
    paths = {"template": template, "checker": checker, "nw02": helper, "cache": build / "CMakeCache.txt",
             **{name: dxc.with_name(name) for name in setup.DXC_FILES}}
    identities = {name: {"path": str(path), "sha256": work.call("hash " + name, capture.filehash, path)}
                  for name, path in paths.items()}
    need(all(identities[name] == actual["files"][name] for name in setup.DXC_FILES), "active Studio compiler changed")
    facts = work.call("verify Studio release configuration", release_inputs.configuration, build)
    verify_build_facts(facts, {"source": context["source_sha"]}, ROOT, native=True)
    setup.guard.seal(out / "release-setup.json", {"identity": context, "build": facts, "tools": identities,
                     "slots": slots, "seconds": time.monotonic()-started}, terminal)


def run_studio():
    context = selected_context(STUDIO_SELECTOR)
    out = evidence_root("start004-studio")
    record = {"identity": context, "status": "stopped", "phase": "preflight"}
    scratch = Path(mkdtemp(prefix="start004-studio-focused-", dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT), "private Studio scratch lies in the checkout")
    try:
        record["preflight_seconds"] = preflight(out)
        for phase, total in (("release", RELEASE_SETUP_SECONDS), ("export", STUDIO_SECONDS)):
            record["phase"] = phase
            started = time.monotonic()
            work = total - 20
            owner = setup.runner_budget.OwnedBuilds(work, work, work, 20)
            private = scratch / (phase + "-phase")
            private.mkdir()
            args = [sys.executable, "-B", __file__, "studio-phase", phase, out, scratch, str(owner.work_end)]
            owner.call("start004-studio/" + phase, owner.family(), args, cwd=private,
                       env=owned_environment(private, setup.runner_budget.hosted_build_slots()), phase="build")
        terminal = setup.guard.Deadline(owner.hard_end, "focused Studio retirement and seal")
        terminal.call("retire private release inputs", shutil.rmtree, scratch)
        record.update(status="passed", phase="complete", studio_seconds=time.monotonic()-started)
        setup.guard.seal(out / "receipt.json", record, terminal)
        setup.seal(out, STUDIO_ROLE, context, terminal)
    except BaseException as exc:
        record.update(status="stopped", reason=str(exc), scratch=str(scratch))
        try:
            setup.guard.save_failure(out / "receipt.json", record)
        except Exception as lost:
            exc.add_note("could not retain Studio first failure: " + str(lost))
        raise


def studio_phase(phase, out, scratch, cutoff):
    context = selected_context(STUDIO_SELECTOR)
    if phase == "release":
        release_setup(out, scratch, context, cutoff)
        return
    prepared = setup.read(out / "release-setup.json")
    need(prepared["identity"] == context, "foreign Studio release predecessor")
    tools = prepared["tools"]
    work = setup.guard.Deadline(cutoff, "focused Studio export")
    setup.guard.verify_tools(tools, work)
    os.environ.update(digest_environment(context, tools["nw02"]["path"], tools["nw02"]["sha256"]))
    os.environ.update(NW08A_PLAYER_TEMPLATE=tools["template"]["path"], NW08A_DXC_EXE=tools["dxc.exe"]["path"],
                      CMAKE_BUILD_PARALLEL_LEVEL=str(setup.runner_budget.build_slots()))
    work.call("edit, reopen and export the current Studio source", studio_child, scratch / "edit-and-export", out / "candidate")
    setup.guard.verify_tools(tools, work)


def studio_child(work, candidate):
    selected_context(STUDIO_SELECTOR)
    sys.path.insert(0, str(ROOT / "tests"))
    import pytest
    from test_nw06_raster_spatial_source import windows_actor_studio_export

    work.mkdir()
    with pytest.MonkeyPatch.context() as patches:
        windows_actor_studio_export(work, patches, candidate=candidate)


def studio_archive_binding(archive_zip, focused_receipt, root, artifact):
    """Match the original authenticated archive to the separately sealed evidence."""
    from hashlib import file_digest
    from stat import S_IFMT, S_IFREG
    from zipfile import ZipFile
    from raster_subdivision_verify import artifact_identity
    from production_distribution import members
    from payload import FILE

    artifact_identity(artifact)
    need(archive_zip is not None and archive_zip.is_file() and not archive_zip.is_symlink(),
         "missing original authenticated Studio Focused ZIP")
    evidence = {f"evidence/start004-studio/{name}":members.member(root, name)
                for name in setup.read(root / FILE)["files"]}
    evidence[f"evidence/start004-studio/{FILE}"] = members.member(root, FILE)
    evidence["focused-receipt.json"] = members.member(focused_receipt.parent, focused_receipt.name)
    with archive_zip.open("rb") as stream:
        need(file_digest(stream,"sha256").hexdigest() == artifact["sha256"],
             "Studio Focused ZIP digest differs from authenticated archive")
        stream.seek(0)
        with ZipFile(stream) as compressed:
            entries = compressed.infolist()
            by_name = {row.filename:row for row in entries}
            need(len(by_name) == len(entries) and evidence.keys() <= by_name.keys()
                 and all(row.orig_filename == row.filename for row in entries),
                 "missing, duplicate or noncanonical Studio archive member")
            for name,path in evidence.items():
                row = by_name[name]
                need(not row.is_dir() and not row.flag_bits & 1 and S_IFMT(row.external_attr >> 16) in (0,S_IFREG)
                     and row.file_size == path.stat().st_size, "invalid sealed Studio archive member")
                with compressed.open(row) as source:
                    need(file_digest(source,"sha256").hexdigest() == members.sha(path),
                         "Studio extracted member differs from authenticated archive")
    return root / FILE


def receive_studio(root, focused_receipt, expected, archive, *, focused_zip=None, artifact=None):
    from film_pe import embedded_package
    from production_distribution import PROFILES, film_source, pe_imports, verify_build_facts, verify_film
    from release_sample_delivery import replay_patterns
    from solid_surface_shader_verify import SolidSurfaceReplay

    root = root.resolve(strict=True)
    context = setup.receive(root, focused_receipt, STUDIO_ROLE, STUDIO_SELECTOR, expected)
    identity = {"source": context["source_sha"]}
    run = setup.read(root / "receipt.json")
    release = setup.read(root / "release-setup.json")
    need(run["status"] == "passed" and run["identity"] == context and run["phase"] == "complete" and
         0 < run["preflight_seconds"] <= PREFLIGHT_SECONDS and 0 < run["studio_seconds"] <= STUDIO_SECONDS and
         release["identity"] == context and 0 < release["seconds"] <= RELEASE_SETUP_SECONDS,
         "foreign or incomplete Studio proof receipt")
    verify_build_facts(release["build"], identity, ROOT, native=True)
    candidate = root / "candidate"
    target = actor.current_target(context["source_sha"], context["tree"])
    need({p.name for p in candidate.iterdir()} == {"FHD", "source", "candidate-facts.json"} and
         {p.name for p in (candidate / "FHD").iterdir()} == {"nodewerk-player.exe", "film.nwp", "composition.json"},
         "wrong finished artifact inventory")
    _, film = actor.current_film(target, candidate)
    profile, = [entry for entry in PROFILES if entry["name"] == "FHD"]
    facts = setup.read(candidate / "candidate-facts.json")
    verify_build_facts(facts["build"], identity, ROOT, native=False)
    need(facts["build"]["tools"] == release["build"]["tools"], "finished PE uses foreign tooling")
    player = candidate / "FHD/nodewerk-player.exe"
    package = candidate / "FHD/film.nwp"
    model = historical.nwp.decode_package(package.read_bytes(), allow_dev=False)
    from nwp_raster_grouped import stencil_fingerprints
    from nwp_raster_mesh_topology import fingerprints as topology_fingerprints
    from raster_subdivision_verify import ROLE
    from raster_mesh_topology_verify import ROLE as TOPOLOGY
    from production_distribution import program_replay_roles
    kwargs = {}
    inputs = (model.parameters,model.root_signatures,model.initialization)
    if stencil_fingerprints(*inputs) or topology_fingerprints(*inputs):
        sealed = studio_archive_binding(focused_zip,focused_receipt,root,artifact)
        kwargs = dict(archive=archive, sealed_receipt=sealed, replay_authority={
            "repository":context["repository"],"source":context["source_sha"],"tree":context["tree"],
            "run":context["run_id"],"attempt":context["run_attempt"],"target":target["id"],
            "profile":profile["name"],"receipt_sha256":capture.filehash(sealed),"artifact":artifact})
    proof = verify_film(target, candidate, profile, facts["row"], **kwargs)
    roles = program_replay_roles(proof)
    accepted, topology = roles.get(ROLE), roles.get(TOPOLOGY)
    need(facts["row"]["inbox_imports"] == pe_imports(player) and embedded_package(player.read_bytes()) == package.read_bytes(),
         "finished stored PE and package differ")
    with TemporaryDirectory(prefix="start004-fhd-replay-") as temporary, SolidSurfaceReplay(archive=archive) as replay:
        rows = replay_patterns(ROOT, identity, film_source(target, candidate), player, Path(temporary),
                               replay, "candytron", film, accepted_stencils=accepted, accepted_topology=topology)
        reused = sum(len(proof["records"]) for proof in (accepted,topology) if proof is not None)
        need(rows and replay.checked_slots + reused == len(rows) == len(model.shaders), "finished PE shader replay is incomplete")
        actor.current_linked_roles(model, rows, film)
    return {"identity": context, "status": "passed", "pe_sha256": capture.filehash(player),
            "package_sha256": capture.filehash(package), "actual_slots": len(rows)}


def main():
    import json

    parser = ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    child = modes.add_parser("studio-child")
    child.add_argument("work", type=Path)
    child.add_argument("candidate", type=Path)
    phase = modes.add_parser("studio-phase")
    phase.add_argument("phase", choices=("release", "export"))
    phase.add_argument("out", type=Path)
    phase.add_argument("scratch", type=Path)
    phase.add_argument("cutoff", type=float)
    for name in ("verify-actor", "verify-studio"):
        verify = modes.add_parser(name)
        verify.add_argument("evidence", type=Path)
        verify.add_argument("focused_receipt", type=Path)
        verify.add_argument("--repository", required=True)
        verify.add_argument("--run", required=True)
        verify.add_argument("--attempt", required=True)
        verify.add_argument("--source", required=True)
        verify.add_argument("--base", required=True)
        verify.add_argument("--pr", required=True, type=int)
        verify.add_argument("--ref", required=True)
        verify.add_argument("--dxc-archive", required=True, type=Path)
        if name == "verify-studio":
            verify.add_argument("--focused-zip", type=Path)
            verify.add_argument("--artifact-id")
            verify.add_argument("--artifact-sha256")
    args = parser.parse_args()
    if args.mode == "studio-child":
        studio_child(args.work, args.candidate)
        return
    if args.mode == "studio-phase":
        studio_phase(args.phase, args.out, args.scratch, args.cutoff)
        return
    identity = {"repository": args.repository, "run_id": args.run, "run_attempt": args.attempt,
                "source_sha": args.source, "head_sha": args.source, "base_sha": args.base,
                "pr_number": args.pr, "source_ref": args.ref}
    if args.mode == "verify-actor":
        receipt = receive_actor(args.evidence, args.focused_receipt, identity, args.dxc_archive)
    else:
        receipt = receive_studio(args.evidence, args.focused_receipt, identity, args.dxc_archive,
            focused_zip=args.focused_zip,
            artifact={"id":args.artifact_id,"sha256":args.artifact_sha256})
    print(json.dumps(receipt, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
