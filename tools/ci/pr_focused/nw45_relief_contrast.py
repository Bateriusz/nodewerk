"""Disposable positive-baseline and matched-material native diagnostic."""
from functools import partial
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys
import time

import nw45_relief_native as proof
import nw45_relief_dred as dred
import nw45_relief_contrast_source as source

native, guard, focused = proof.native, proof.guard, proof.focused
compiler, whole, nwp, runner_budget = proof.compiler, proof.whole, proof.nwp, proof.runner_budget
ROOT, need = source.ROOT, source.need
ROLE, SELECTOR, ARMS = source.ROLE, source.SELECTOR, source.ARMS
EXTRA = (*proof.EXTRA, proof.DRED_SELECTOR.split("::")[0], SELECTOR.split("::")[0],
         source.legacy.ISOLATED_ROI_PATH)
LIMITS = dict(total=proof.TOTAL, setup=proof.SETUP, preparation=proof.PREPARE,
              capture=proof.CAPTURE, sealing=proof.SEAL, session_work=50,
              session_cleanup=10, stream_bytes=dred.LIMIT)


def frozen_history():
    need(native.git(ROOT, "merge-base", source.ANCESTOR, "HEAD") == source.ANCESTOR
         and set(native.git(ROOT, "diff", "--name-only", source.ANCESTOR, "HEAD").splitlines())
         == source.DISPOSABLE
         and not native.git(ROOT, "status", "--porcelain", "--untracked-files=no"),
         "contrast must retain frozen shipping source and change only its three disposable files")


def prepare_reader(packet):
    request = focused.read(packet)
    focused.build_reader(Path(request["out"]) / "reader", Path(request["scratch"]), request["context"],
                         extra_inputs=EXTRA, expires=request["expires"],
                         prepared_runtime=tuple(request["prepared_runtime"]))


def prepare_programs(packet):
    request = focused.read(packet)
    began = time.monotonic()
    out = Path(request["out"])
    programs = out / "programs"
    programs.mkdir()
    prepared = request["prepared_runtime"]
    dxc = Path(prepared[1]["files"]["dxc.exe"]["path"])
    helper = prepared[2]
    owner = proof.phase(proof.PREPARE, request["expires"])
    active = {"nw02": helper, "dxc": prepared[1]["files"]["dxc.exe"],
              **{name: prepared[1]["files"][name] for name in focused.DXC_FILES[1:]}}
    work = guard.Deadline(owner.work_end, "contrast compile custody")
    guard.verify_tools(active, work)
    scratch = Path(request["scratch"]) / "compile"
    scratch.mkdir()
    with compiler._verified_nw02_executable(Path(helper["path"]), Path(helper["path"]).parent,
                                           expected_hash=helper["sha256"]):
        lowered = source.build_lowerings(programs)
        unique = {proof.key(shader): shader for _, _, _, lower in lowered.values() for shader in lower[5]}
        need(len(unique) == 10, "contrast compile role inventory changed")
        tasks = []
        for index, shader in enumerate(unique.values()):
            label = "contrast-shader-" + str(index)
            def compile_owned(slots, family, *, label=label, shader=shader):
                return proof.compile_windows_source(shader, "program", scratch / label, dxc,
                    run=partial(proof.owned_arguments, owner, family, label, slots))
            tasks.append((label, "contrast-programs", compile_owned))
        launched = runner_budget.run_independent_owned(tasks, owner=owner)
        try:
            compiled = launched.require_success()
        except Exception as error:
            failed = [arm for arm in launched.arms if arm.status == "failed" and arm.fault is not None]
            if failed:
                first = min(failed, key=lambda arm: arm.fault.observed_at)
                log = scratch / first.name / "compile.log"
                if log.is_file():
                    with log.open("rb") as stream:
                        (out / "first-compile-failure.log").write_bytes(stream.read(proof.LOG_LIMIT))
            raise error
        cache_dir = scratch / "admitted-whole-cache"
        cache = compiler.ShaderCache(cache_dir)
        version = compiler.query_dxc_version(str(dxc))
        need(version == "1.8.2407.7", "contrast requires the original Windows DXC")
        for (code, entry, target), blob in zip(unique, compiled, strict=True):
            meta = {"whole_film_shader_cache": 1, "dxc": version, "optimization": "O2",
                    "hlsl": code, "entry": entry, "target": target}
            cache.store(sha256(nwp.canonical_json_bytes(meta)).hexdigest(), blob, meta)
        for arm, (doc, film, atlas, lower) in lowered.items():
            stage = scratch / arm
            stage.mkdir()
            stats = {}
            # Ordinary lowering is executed again by compile_whole. No shader,
            # semantic, package or film-reconstruction override is installed.
            raw, _, _, _ = whole.compile_whole(doc, film, atlas, dxc=str(dxc), cache_dir=cache_dir,
                optimization="O2", allow_unpinned_dxc=False, stage=stage, stats=stats,
                render_extent=source.EXTENT, observer=True)
            need(stats == {"shader_cache_hits": 4, "shader_dxil_compiles": 0, "unique_shader_sources": 4},
                 "ordinary assembly did not consume precisely the admitted source roles")
            model = proof.prior.verify_observer(raw, doc, film, atlas, lower)
            (programs / arm / "scene.nwp").write_bytes(raw)
            proof.save(programs / arm / "roles.json", proof.program_identity(model, lower))
            work.remaining("ordinary contrast assembly")
        checked, _ = source.verify_packages(programs, lowered)
    guard.verify_tools(active, work)
    checked.update(role=ROLE, identity=request["context"], unique_compiles=len(unique), shader_occurrences=12,
                   start_seconds=began-request["started"], finish_seconds=time.monotonic()-request["started"],
                   elapsed_seconds=time.monotonic()-began, preparation_limit_seconds=proof.PREPARE)
    guard.seal(out / "preparation.json", checked, work)


def prepare_fixture(out, tmp_path, context, started):
    scratch = tmp_path / "native"
    scratch.mkdir()
    prepared = proof.stage_tools(scratch, out / "reader", context, started)
    requests = tmp_path / "owners"
    requests.mkdir()
    setup_end, prepare_end = started + proof.SETUP, started + proof.SETUP + proof.PREPARE
    owner = runner_budget.OwnedBuilds(max(1, prepare_end-time.monotonic()-20), 120,
                                     max(1, prepare_end-time.monotonic()-20), 20, hard_end=prepare_end)
    common = dict(out=str(out), scratch=str(scratch), context=context, started=started,
                  prepared_runtime=(started, *prepared))
    tasks = []
    for name, deadline in (("reader", setup_end), ("programs", prepare_end)):
        packet = requests / (name + ".json")
        proof.save(packet, dict(common, expires=deadline))
        def launch(slots, family, *, name=name, packet=packet):
            return proof.process(owner, family, "contrast-" + name,
                [sys.executable, Path(__file__), name, packet], directory=ROOT, logs=None, slots=slots,
                timeout=proof.PREPARE if name == "programs" else None)
        tasks.append((name, "contrast-" + name, launch))
    runner_budget.run_independent_owned(tasks, owner=owner).require_success()
    bound, _ = focused.verify_setup(out / "reader", context, extra_inputs=EXTRA)
    need(bound["runtime_headers"] == dred.HEADERS and all(
        bound["tools"][name]["sha256"] == value for name, value in dred.TOOL_SHA.items()),
        "contrast runtime headers or pinned compiler differ")
    preparation = focused.read(out / "preparation.json")
    need(preparation["identity"] == context and preparation["role"] == ROLE,
         "foreign contrast preparation")
    (out / "frozen-wall-roi.json").write_bytes(source.frozen_roi()[0])
    return bound, preparation


def closed_streams(row):
    retirement = row.get("retirement", {})
    return all(retirement.get(k) is True for k in ("reaped", "stdout_eof", "stderr_eof", "pumps_joined"))


def classify(row):
    """Conclusive failed native work differs from missing/unsafe observations."""
    retirement = row["retirement"]
    if (not closed_streams(row) or retirement["cleanup_faults"]
        or any(retirement.get(k) is not False for k in
               ("stdout_truncated", "stderr_truncated", "stdout_partial_record"))
        or not row.get("transcript_complete") or not row.get("stderr_complete")
        or not row.get("within_deadline")
        or row.get("submitted") is not True or not row.get("adapter")):
        return "incomplete"
    events = row["stdout_events"]
    try:
        need(events and guard.adapter_identity(events[0], row["package_sha256"], "ready") == row["adapter"],
             "actual ready identity differs")
        commands = [item["command"] for item in row["commands"]]
        need(commands in ([f"render {row['tick']}"], [f"render {row['tick']}", "quit"]),
             "unexpected command sequence")
        need(len(events) <= 3, "extra native event")
        failure_event = False
        if len(events) >= 2:
            event = events[1]
            if event.get("event") == "render-failed":
                need(set(event) == {"event", "ok", "tick", "exit_code", "device_removed"}
                     and event["ok"] is False and type(event["tick"]) is int and event["tick"] == row["tick"]
                     and type(event["exit_code"]) is int and event["exit_code"] > 0
                     and type(event["device_removed"]) is bool and len(events) == 2 and len(commands) == 1,
                     "incomplete native failure record")
                failure_event = True
            else:
                native.check_rendered(event, row["tick"])
        if len(events) == 3:
            need(events[2] == dict(event="shutdown", ok=True, fence_retired=True, session_renders=1)
                 and commands[-1] == "quit", "unexpected shutdown record")
        need(all(row["start_seconds"] <= item["at_seconds"] <= row["work_deadline_seconds"]
                 for item in row["commands"]), "command outside work deadline")
    except (KeyError, TypeError, ValueError, IndexError):
        return "incomplete"
    if row["outcome"] == "frame_observed":
        if not (retirement["return_code"] == 0 and row.get("frame_sha256") and len(events) == 3
                and not row["telemetry"]["removal_hresult"] and row["events"] == events
                and (row["arm"] != ARMS[0] or row.get("baseline_check", {}).get("rejected_pixels") == [])):
            return "incomplete"
        return "passed"
    removal = row["telemetry"]["removal_hresult"]
    baseline_rejected = bool(row.get("baseline_check", {}).get("rejected_pixels"))
    if row.get("error") and (failure_event or removal is not None
                             or retirement["return_code"] != 0 or baseline_rejected):
        return "failed"
    return "incomplete"


def observe(arm, reader, programs, preparation, started, work_end, hard_end):
    _, _, _, tick = source.SOURCE[arm]
    directory = programs / arm
    package, folder = directory / "scene.nwp", directory / "capture"
    identity = preparation["packages"][arm]
    need(package.stat().st_size == identity["bytes"] and native.digest(package) == identity["sha256"]
         and native.digest(directory / source.SOURCE[arm][0]) == source.SOURCE[arm][2],
         "contrast input changed before native submission")
    began = time.monotonic()
    commands = []
    exchange = dred.reader_exchange(folder, tick, identity["sha256"])
    def timed_exchange(event, send, row):
        def recorded_send(command):
            send(command)
            commands.append(dict(command=command.decode("ascii"), at_seconds=time.monotonic()-started))
        try:
            exchange(event, recorded_send, row)
            if arm == ARMS[0]:
                row["baseline_check"] = source.baseline_pixels(folder / f"tick_{tick}.rgba32f")
                need(not row["baseline_check"]["rejected_pixels"], "current historical baseline RGB rejected")
        finally:
            row["work_seconds"] = time.monotonic()-began
            row["work_finish_seconds"] = time.monotonic()-started
    command = dred.reader_command(reader, package, folder)
    row = dred.observe_process(command, folder, work_end, hard_end, timed_exchange)
    finished = time.monotonic()
    row.update(arm=arm, tick=tick, package_sha256=identity["sha256"], commands=commands,
               start_seconds=began-started, finish_seconds=finished-started,
               work_deadline_seconds=work_end-started, hard_deadline_seconds=hard_end-started)
    cleanup_end = min(hard_end-started, row.get("work_finish_seconds", math.inf)+10)
    row["within_deadline"] = (finished-started <= cleanup_end and row.get("work_seconds", math.inf) <= 50
                              and row.get("work_finish_seconds", math.inf) <= work_end-started
                              and began <= work_end <= hard_end)
    raw = (folder / "stdout.jsonl").read_bytes() if (folder / "stdout.jsonl").is_file() else b""
    try:
        events = [json.loads(line) for line in raw.split(b"\n")[:-1]]
        row["transcript_complete"] = (raw.endswith(b"\n") and all(type(e) is dict for e in events)
                                      and row["events"] == events[:len(row["events"])])
        row["stdout_events"] = events
    except (ValueError, UnicodeError):
        row.update(transcript_complete=False, stdout_events=[])
    stderr = (folder / "stderr.log").read_bytes() if (folder / "stderr.log").is_file() else b""
    row["stderr_complete"] = not stderr or stderr.endswith(b"\n")
    row["native_outcome"] = classify(row)
    return row


def serial(rows, deadline, observation, *, clock=time.monotonic):
    """Only eligible, completely retired evidence can admit the next arm."""
    for arm in ARMS:
        start = clock()
        need(deadline-start >= 60, "insufficient time for a complete contrast session")
        row = observation(arm, start+50, start+60)
        rows.append(row)
        need(clock() <= start+60, "contrast session crossed its cleanup deadline")
        row["native_outcome"] = classify(row)
        if row["native_outcome"] == "incomplete":
            return "stopped", "contrast observation or retirement incomplete: " + arm
        if arm == ARMS[0] and row["native_outcome"] != "passed":
            return "baseline-failed", "current historical baseline did not pass"
        if row.get("adapter") != rows[0].get("adapter"):
            return "stopped", "current contrast adapter changed"
    return "collection-complete", None


def produce(tmp_path):
    started = time.monotonic()
    context = focused.focused_context(SELECTOR)
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR],
         "select this diagnostic alone")
    frozen_history()
    out = ROOT / "build/pr-focused/evidence/nw45-relief-contrast"
    out.mkdir(parents=True)
    rows = []
    report = dict(role=ROLE, identity=context, ancestor=source.ANCESTOR, status="stopped", limits=LIMITS,
                  requested_arms=list(ARMS), attempts=rows, collection_complete=False)
    failure, prepared = None, False
    try:
        bound, preparation = prepare_fixture(out, tmp_path, context, started)
        report["reader"] = bound["tools"]["reader"]["sha256"]
        report["preparation_sha256"] = native.digest(out / "preparation.json")
        prepared = True
        reader = Path(bound["tools"]["reader"]["path"])
        capture_start = time.monotonic()
        capture_end = min(capture_start+proof.CAPTURE, started+proof.TOTAL-proof.SEAL)
        report.update(capture_start_seconds=capture_start-started,
                      capture_deadline_seconds=capture_end-started)
        def operation(arm, work_end, hard_end):
            guard.verify_tools(bound["tools"], guard.Deadline(work_end, "contrast launch custody"))
            focused.command_notice(f"START NW-45 contrast {arm} tick={source.SOURCE[arm][3]}")
            row = observe(arm, reader, out / "programs", preparation, started, work_end, hard_end)
            focused.command_notice(f"END NW-45 contrast {arm} native={row['native_outcome']} "
                                   f"elapsed={row['finish_seconds']-row['start_seconds']:.3f}s")
            return row
        report["status"], reason = serial(rows, capture_end, operation)
        report["capture_finish_seconds"] = time.monotonic()-started
        report["collection_complete"] = report["status"] == "collection-complete"
        if reason:
            report["error"] = reason
            failure = ValueError(reason)
    except Exception as error:
        failure = error
        report.update(status="stopped", collection_complete=False, error=str(error))
        if "capture_start_seconds" in report:
            report["capture_finish_seconds"] = time.monotonic()-started
    adapters = [row.get("adapter") for row in rows]
    report["same_adapter"] = bool(adapters) and adapters[0] is not None and all(a == adapters[0] for a in adapters)
    report["native_outcomes"] = {row["arm"]: row["native_outcome"] for row in rows}
    report["elapsed_before_sealing_seconds"] = time.monotonic()-started
    try:
        need(prepared and all(closed_streams(row) for row in rows),
             "unconfirmed preparation/process/stream ownership prevents a closed payload")
        deadline = guard.Deadline(min(time.monotonic()+proof.SEAL, started+proof.TOTAL), "contrast sealing")
        guard.verify_tools(bound["tools"], deadline)
        frozen_history()
        guard.seal(out / "receipt.json", report, deadline)
        focused.seal(out, ROLE, context, deadline)
        deadline.remaining("complete contrast sealing")
    except Exception as error:
        if failure is None:
            failure = error
            report.update(status="stopped", collection_complete=False, error=str(error))
        else:
            report.setdefault("secondary_errors", []).append(str(error))
        (out / "ci-payload.json").unlink(missing_ok=True)
        guard.save_failure(out / "receipt.json", report)
    if failure is not None:
        raise failure


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in {"reader", "programs"}:
        (prepare_reader if sys.argv[1] == "reader" else prepare_programs)(Path(sys.argv[2]))
    else:
        raise SystemExit("expected the owned reader/programs request")
