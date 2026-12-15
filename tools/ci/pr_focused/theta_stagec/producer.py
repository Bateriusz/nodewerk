"""One exact Windows focused route for the two ordinary Theta Grid frames."""

from dataclasses import asdict
from hashlib import file_digest
from pathlib import Path
from tempfile import mkdtemp
from threading import Event, Lock, Thread
import json
import os
import re
import shutil
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "tools/ci"))
import bounded_build as owned
import focused_native_setup as setup

SELECTOR = "tests/pr_focused/focused_theta_stagec_native.py::test_theta_stagec_ordinary_grid"
ROLE = "theta-grid-stagec-native-r1.v1"
MAIN = "1ddd6fe677d798e0b534ffde1fd9342dee2d1b98"
SHIPPING = "c8f15fe9eab0158d1cb485bac89e160fee8e0e50"
REVIEWED_PREDECESSOR = "c596552adc8752da47a1cbec8cc2a464faec9387"
FAILED_CHECKOUT_PREDECESSOR = "faacb480720355353a8e1d75d420296d82b26539"
FAILED_LINK_PREDECESSOR = "ca5f56d879032e9583556b4033f1bfa454e7da9c"
FAILED_OPERAND_PREDECESSOR = "f18b53db9bcbe0bf647d2e73a981a8d198f1950a"
DESIGN = "e94685b79577e50a9b5ae973e84bf992db44ccbf65d352bfe40f5c9bfc980b28"
INPUTS = {
    "v14": (1322288, "2816911161c2a1d81bf829bb1915c127720982f7eb6575e0a38affd86322bc32",
            "5d217016112aeef41f0ae0c05a42c71fd59102558505625d51a419ce8ed7f480"),
    "v15": (1563318, "7ac025c08f21dc37a32098e82759d42ebc7d886621e67d36ce256d8290ba3ff4",
            "620176adf6151e1bd1f9859d5659ccd9395dd9493f51685f9abf82409703362c"),
}
CONTROL = "9eeeaf7797793057ea33df63c51b3d505a1088376cf71219a09733194550789e"
AXIS_BYTES = 196608
PROOF_FILES = (
    "capture.cmake", "capture.cpp", "capture_contract.h", "counterexamples.json", "oracle.cpp",
    "producer.py", "operand_binding.h", "operands/v14.nwp", "operands/v15.nwp",
)
COPY_FIELDS = ("local_id", "row_pitch", "offset", "copy_bytes", "allocation_bytes", "alignment", "prior_state",
               "target_fence", "completed_fence", "width", "rows", "row_bytes", "live", "uploads",
               "descriptors", "heaps", "staging_heaps")
ALLOC_FIELDS = ("live", "uploads", "descriptors", "heaps", "cumulative", "calls", "descriptor_calls",
                "frames", "post_init_violation")
RAW_SIZE = {"scene.rgba8": 2097152, "merged.rgba8": 2097152, "output.rgba32f": 33177600}
PHASE_SECONDS = {"startup": 30, "render": 10, "scene.rgba8": 10, "merged.rgba8": 10,
                 "output.rgba32f": 10, "final_marker": 5, "shutdown": 10}
MEMORY_CAP = 256 * 1024**2
ANCILLARY_CAP = 4 * 1024**2
LOG_CAP = 512 * 1024
ZIP_CAP = 80 * 1024**2


def need(condition, reason):
    if not condition:
        raise ValueError("Theta Stage C " + reason)


def digest(path, expected_size=None):
    need(path.is_file() and not path.is_symlink(), "missing or linked operand/member " + path.name)
    size = path.stat().st_size
    if expected_size is not None:
        need(size == expected_size, "member byte length differs " + path.name)
    with path.open("rb") as file:
        return {"bytes": size, "sha256": file_digest(file, "sha256").hexdigest()}


def emit_record(record, path):
    with path.open("x", encoding="utf-8") as file:
        json.dump(record, file, indent=2, sort_keys=True)
        file.write("\n")


def preflight(context):
    need(context["pr_number"] == 280 and context["base_sha"] == MAIN, "wrong PR or actual main")
    git = setup.development.git
    lineage = git(ROOT, "rev-parse", "HEAD^", "HEAD^^", "HEAD^^^", "HEAD^^^^", "HEAD^^^^^").splitlines()
    need(lineage == [FAILED_OPERAND_PREDECESSOR, FAILED_LINK_PREDECESSOR, FAILED_CHECKOUT_PREDECESSOR,
                     REVIEWED_PREDECESSOR, SHIPPING],
         "proof repair lineage differs from reviewed source")
    paths = [HERE.relative_to(ROOT).as_posix() + "/" + path for path in PROOF_FILES]
    paths.extend([".gitattributes", "src/player/package_player.cpp", "src/player/package_player.h",
                  "src/player/capability_requirements.cpp", "src/player/capability_requirements.h",
                  SELECTOR.split("::")[0]])
    changed = git(ROOT, "diff", "--no-renames", "--name-only", SHIPPING, "HEAD").splitlines()
    need(set(changed) == set(paths) and len(paths) == len(changed), "proof source roster differs")
    inputs = {}
    for alias, (size, expected, terminal) in INPUTS.items():
        measured = digest(HERE / "operands" / (alias + ".nwp"), size)
        need(measured["sha256"] == expected, "ordinary operand digest differs " + alias)
        inputs[alias] = {**measured, "terminal_dxil_sha256": terminal}
    need(digest(HERE / "counterexamples.json")["sha256"] == CONTROL, "source counterexamples digest differs")
    return {"shipping": SHIPPING, "repaired_predecessor": REVIEWED_PREDECESSOR,
            "failed_operand_predecessor": FAILED_OPERAND_PREDECESSOR,
            "failed_link_predecessor": FAILED_LINK_PREDECESSOR,
            "failed_checkout_predecessor": FAILED_CHECKOUT_PREDECESSOR, "current_main": MAIN,
            "r1_sha256": DESIGN, "tick": 166956,
            "master_tick": 1502609, "operands": inputs,
            "proof_files": {path: digest(ROOT / path) for path in sorted(paths)}}


def window(owner_end, work, reserve):
    start = time.monotonic()
    need(start + work + reserve + 0.001 < owner_end, f"next {work}s work plus {reserve}s cleanup does not fit")
    return owned.Window(start + work, start + work + reserve + 0.001, owner_end, reserve)


class Log:
    """Bound and preserve the original combined stream; only parse complete lines."""

    def __init__(self, path, callback=lambda line: None):
        self.path = path
        self.callback = callback
        self.size = 0
        self.pending = b""

    def __call__(self, chunk):
        need(self.size + len(chunk) <= LOG_CAP, "child output exceeded the bounded log")
        with self.path.open("ab") as file:
            file.write(chunk)
        self.size += len(chunk)
        lines = (self.pending + chunk).split(b"\n")
        self.pending = lines.pop()
        need(len(self.pending) <= 8192, "child output line exceeded protocol bound")
        for raw in lines:
            line = raw.rstrip(b"\r").decode("utf-8", errors="replace")
            self.callback(line)
            if line.startswith(("THETA_", "NODEWERK_SELECTED_ADAPTER_LUID=")):
                setup.command_notice(line)


class Phases:
    def __init__(self, alias, family, started, clock=time.monotonic, first_record=None):
        self.alias, self.family, self.clock = alias, family, clock
        self.first_record = first_record
        self.roles = ["startup", "render", "scene.rgba8"]
        if alias == "v15":
            self.roles.append("merged.rgba8")
        self.roles.extend(["output.rgba32f", "final_marker", "shutdown"])
        self.index, self.active = 0, None
        self.expiry, self.phase_ceiling = started + 30, started + 30
        self.lock = Lock()
        self.stopped = Event()
        self.elapsed = {}

    def first_fault(self, phase, detail):
        observed = self.family.fail("capture-" + self.alias, phase, detail)
        if self.first_record and self.family.first_fault == observed and not self.first_record.exists():
            emit_record(asdict(observed), self.first_record)

    def poll(self):
        with self.lock:
            if self.expiry is not None and self.clock() >= self.expiry:
                self.first_fault(self.active or "phase boundary", "native phase expired before complete tagged receipt")

    def watchdog(self):
        while not self.stopped.wait(0.025):
            self.poll()

    def __call__(self, line):
        with self.lock:
            if line.startswith("THETA_QUARANTINE "):
                self.first_fault(self.active or "phase boundary", line)
                return
            if not line.startswith("THETA_PHASE "):
                return
            fields = line.split()
            if len(fields) != 3 or self.index >= len(self.roles) or fields[2] != self.roles[self.index]:
                self.first_fault("phase protocol", line)
                return
            action, role = fields[1:]
            now = self.clock()
            if self.expiry is None or now >= self.expiry:
                self.first_fault(role, "phase receipt arrived after its budget")
                return
            if action == "begin" and self.active is None:
                self.active, self.phase_begin = role, now
                self.expiry = min(self.phase_ceiling, now + PHASE_SECONDS[role])
            elif action == "end" and self.active == role:
                self.elapsed[role] = round(now - self.phase_begin, 6)
                self.index += 1
                self.active = None
                if self.index == len(self.roles):
                    self.expiry = None
                else:
                    self.phase_ceiling = now + PHASE_SECONDS[self.roles[self.index]]
                    self.expiry = self.phase_ceiling
            else:
                self.first_fault("phase protocol", line)

    def ready(self, result, partial, alias):
        if partial or self.index != len(self.roles) or self.active is not None:
            self.first_fault("phase protocol", "missing completion or partial final line")
        return admit_completed_arm(result, self.family, alias)


def admit_completed_arm(result, family, alias):
    if not (result.status == "succeeded" and result.returncode == 0 and result.safe_to_release):
        family.fail(alias, "process containment", "missing zero exit, Job empty or pipe EOF")
    return family.first_fault is None


def run_owned(alias, argv, family, work, log, *, containment):
    setup.command_notice(f"START Theta Stage C {alias} work_seconds={work.work_end - time.monotonic():.2f}")
    containment[alias] = {"status": "retirement_unconfirmed", "safe_to_release": False}
    result = owned.run_command(alias, argv, cwd=ROOT, env=os.environ.copy(), family=family, window=work, emit=log)
    containment[alias] = command_status(result)
    return result


def require_finished(result, family, name):
    need(admit_completed_arm(result, family, name), "bounded command stopped " + name)


def unique_tokens(lines, field, count):
    selected = [line.split()[1:] for line in lines if line.startswith(field + " ")]
    need(len(selected) == count, "native receipt cardinality differs " + field)
    return selected


def finished_capture(alias, directory, allocations, elapsed):
    lines = (directory / "child.log").read_text(encoding="utf-8", errors="replace").splitlines()
    package, = unique_tokens(lines, "THETA_PACKAGE", 1)
    size, expected, _ = INPUTS[alias]
    need(package == [alias[1:], str(size), expected, "166956"], "child package or tick differs " + alias)
    adapter, = unique_tokens(lines, "THETA_ADAPTER", 1)
    driver, = unique_tokens(lines, "THETA_DRIVER", 1)
    need(len(adapter) == 7 and len(driver) == 1 and re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", driver[0]),
         "software adapter capability/driver record differs")
    adapter = list(map(int, adapter))
    luid = f"{adapter[3] & 0xFFFFFFFF:08X}:{adapter[2]:08X}"
    need([line for line in lines if line.startswith("NODEWERK_SELECTED_ADAPTER_LUID=")] ==
         ["NODEWERK_SELECTED_ADAPTER_LUID=" + luid], "enumerated and actual adapter LUID differ")
    render = ["before_render", "after_render"]
    names = [name for name in RAW_SIZE if alias == "v15" or name != "merged.rgba8"]
    alloc = unique_tokens(lines, "THETA_ALLOC", 2 + len(names))
    need([row[0] for row in alloc] == render + names, "allocation scope differs")
    records = {row[0]: dict(zip(ALLOC_FIELDS, map(int, row[1:]), strict=True)) for row in alloc}
    stable = ("live", "uploads", "descriptors", "heaps", "descriptor_calls")
    first, after = (records[name] for name in render)
    need(first["frames"] == 0 and after["frames"] == 1 and after["calls"] == first["calls"] and
         all(first[k] == after[k] for k in stable), "ordinary render allocated or count differs")
    raw = unique_tokens(lines, "THETA_RAW", len(names))
    copy = unique_tokens(lines, "THETA_COPY", len(names))
    measured = {}
    fence = 0
    for name, copy_row, raw_row in zip(names, copy, raw, strict=True):
        row = dict(zip(COPY_FIELDS, map(int, copy_row), strict=True))
        packed = RAW_SIZE[name]
        need(raw_row[0] == name and int(raw_row[1]) == packed, "raw receipt identity differs")
        file = digest(directory / name, packed)
        need(file["sha256"] == raw_row[2], "raw receipt digest differs")
        want = 20 if name == "scene.rgba8" else 24 if name == "merged.rgba8" else 2
        need(row["local_id"] == want and row["target_fence"] > fence and
             row["target_fence"] <= row["completed_fence"] < 2**64 - 1, "readback fence or local id differs")
        fence = row["target_fence"]
        need(row["alignment"] > 0 and row["allocation_bytes"] >= row["copy_bytes"] >= packed,
             "readback allocation/footprint differs")
        if want != 2:
            need(row["width"] == 1024 and row["rows"] == 512 and row["row_bytes"] == 4096 and
                 row["row_pitch"] >= 4096 and row["row_pitch"] % 256 == 0 and row["offset"] % 512 == 0 and
                 row["offset"] + 511 * row["row_pitch"] + 4096 <= row["copy_bytes"],
                 "RGBA8 subresource footprint differs")
        retired = records[name]
        need(all(retired[k] == after[k] for k in stable) and not retired["post_init_violation"] and
             retired["calls"] == after["calls"] + 1 and retired["frames"] == 1 and
             retired["cumulative"] == after["cumulative"] + row["allocation_bytes"] and
             row["live"] == after["live"] + row["allocation_bytes"] and row["uploads"] == after["uploads"] and
             row["descriptors"] == after["descriptors"] and row["heaps"] == after["heaps"] and row["staging_heaps"] == 1 and
             row["live"] + row["uploads"] + 64 * row["descriptors"] <= MEMORY_CAP, "readback accounting differs")
        measured[name] = {**file, "copy": row, "before": after, "after": retired}
        after = retired
    signal, completed = map(int, unique_tokens(lines, "THETA_FINAL_FENCE", 1)[0])
    need(fence < signal <= completed < 2**64 - 1, "final owned queue retirement differs")
    need(unique_tokens(lines, "THETA_SHUTDOWN", 1) == [["1", "1", "1"]], "stock lifecycle receipt differs")
    return {"adapter": {"values": adapter, "luid": luid, "driver": driver[0]}, "raw": measured, "phases": elapsed,
            "final_queue_fence": [signal, completed], "process_containment": allocations}


def command_status(result):
    return {"status": result.status, "returncode": result.returncode, "job_empty": result.tree_empty,
            "pipe_eof": result.output_retired, "cleanup_faults": result.cleanup_faults,
            "safe_to_release": result.safe_to_release}


def one_arm(alias, executable, out, owner_end, family, commands):
    directory = out / alias
    directory.mkdir()
    work = window(owner_end, 75 if alias == "v14" else 85, 15)
    phases = Phases(alias, family, time.monotonic(), first_record=directory / "first-child-failure.json")
    log = Log(directory / "child.log", phases)
    thread = Thread(target=phases.watchdog, name="theta-phase-owner", daemon=True)
    thread.start()
    try:
        result = run_owned("capture-" + alias, [executable, alias, HERE / "operands" / (alias + ".nwp"), directory],
                           family, work, log, containment=commands)
    finally:
        phases.stopped.set()
        thread.join(timeout=0.1)
    containment = command_status(result)
    if not phases.ready(result, log.pending, alias):
        emit_record(containment, directory / "containment.json")
        raise ValueError("Theta Stage C arm stopped " + alias)
    return finished_capture(alias, directory, containment, phases.elapsed)


def neutral_protocol():
    """Inject owner statuses into the same phase and inter-arm admission."""

    def case(action):
        now = [10.0]
        family = owned.BuildFamily(clock=lambda: now[0])
        phases = Phases("v14", family, now[0], lambda: now[0])
        phases("THETA_PHASE begin startup")
        action(phases, now)
        return family

    success = owned.Result("succeeded", 0, None, (), True, True, b"")
    for action in (lambda phases, _: phases("THETA_QUARANTINE initialize 36 test"),
                   lambda phases, _: phases("THETA_QUARANTINE present_signal 41 test"),
                   lambda phases, _: phases("THETA_QUARANTINE rgba8_wait 43 test"),
                   lambda phases, _: phases("THETA_QUARANTINE shutdown_drain 43 test"),
                   lambda phases, now: (now.__setitem__(0, 41), phases.poll()),
                   lambda phases, _: phases("THETA_PHASE end output.rgba32f")):
        need(not admit_completed_arm(success, case(action), "v15"), "neutral quarantine admitted second arm")
    need(not admit_completed_arm(owned.Result("succeeded", 0, None, (), False, True, b""),
                                 owned.BuildFamily(), "v15"), "neutral nonempty Job admitted second arm")
    missing = owned.BuildFamily()
    phases = Phases("v14", missing, time.monotonic())
    need(not phases.ready(success, b"", "v14"), "neutral missing lifecycle admitted second arm")
    good = owned.BuildFamily()
    phases = Phases("v15", good, time.monotonic())
    for item in phases.roles:
        phases("THETA_PHASE begin " + item)
        phases("THETA_PHASE end " + item)
    need(phases.ready(success, b"", "v15"), "neutral retired arm rejected")


def archive_budget(out):
    files = [path for path in out.rglob("*") if path.is_file()]
    raw = sum(path.stat().st_size for path in files if path.name in RAW_SIZE)
    aux = sum(path.stat().st_size for path in files) - raw
    overhead = sum(320 + 4*len(path.relative_to(out).as_posix()) for path in files) + 128*1024
    need(raw == 72646656 and aux + 256*1024 <= ANCILLARY_CAP and
         raw + aux + overhead + 256*1024 <= ZIP_CAP, "sealed raw or archive size differs")


def produce():
    context = setup.focused_context(SELECTOR)
    need(setup.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR], "exact focused selector")
    start_ms = os.environ.get("NW_CI_FOCUSED_STARTED_MS", "")
    need(re.fullmatch(r"[0-9]{13}", start_ms), "missing authenticated runner deadline")
    start = time.monotonic()
    inherited = 20*60 - (time.time() - int(start_ms)/1000)
    need(0 < inherited <= 20*60, "exhausted or foreign runner time")
    owner_end = min(start + 600, start + inherited)
    out = ROOT / "build/pr-focused/evidence/theta-grid-stagec"
    out.mkdir(parents=True)
    family = owned.BuildFamily()
    receipt = {"identity": context, "status": "stopped", "stage": "preflight"}
    try:
        receipt["inputs"] = preflight(context)   # Before any gated subprocess is created.
        neutral_protocol()
        build_end = min(start + 240, owner_end)
        scratch = Path(mkdtemp(prefix="theta-grid-r1-", dir=os.environ["RUNNER_TEMP"]))
        # An unconfirmed Job or pipe may still own this tree. Leave the private
        # directory to runner teardown on every outcome, outside this controller.
        commands = {}
        receipt["scratch_containment"] = {"disposition": "deferred_to_runner_teardown", "commands": commands}
        cmake = shutil.which("cmake")
        need(cmake is not None, "pinned CMake unavailable")
        receipt["stage"] = "disposable build"
        for name, argv, cap in (
            ("configure", [cmake, "--preset", "clang-cl-dev", "-B", scratch,
                           "-DNW07_CAPTURE_CONTROLS=ON",
                           "-DCMAKE_PROJECT_INCLUDE=" + str(HERE / "capture.cmake")], 50),
            ("build", [cmake, "--build", scratch, "--target", "nw_theta_stagec_capture", "nw_theta_stagec_oracle"], 150),
            ("neutral", [scratch / "proof/nw_theta_stagec_oracle.exe", "--neutral"], 12),
            ("axis-bank", [scratch / "proof/nw_theta_stagec_oracle.exe", "--axis-bank", scratch / "axis.bin"], 5),
        ):
            work = window(build_end, cap, 5)
            result = run_owned(name, argv, family, work, Log(out / (name + ".log")), containment=commands)
            require_finished(result, family, name)
        axes = digest(scratch / "axis.bin", AXIS_BYTES)
        need(axes["sha256"] == "003fdf2912355c2e8ca08194ef5ffb811f2e69c366fe56a52193dc5144d519d6", "independent canonical axis bank differs")
        capture = scratch / "proof/nw_theta_stagec_capture.exe"
        oracle = scratch / "proof/nw_theta_stagec_oracle.exe"
        receipt["binaries"] = {"capture": digest(capture), "oracle": digest(oracle), "axis": axes}
        receipt["arms"] = {}
        for alias in INPUTS:
            receipt["stage"] = alias
            receipt["arms"][alias] = one_arm(alias, capture, out, owner_end, family, commands)
        need(receipt["arms"]["v14"]["adapter"] == receipt["arms"]["v15"]["adapter"], "native adapter identity differs")
        receipt["stage"] = "oracle"
        result = run_owned("oracle", [oracle, "--receive", out], family, window(owner_end, 120, 5),
                           Log(out / "oracle.log"), containment=commands)
        require_finished(result, family, "oracle")
        line = (out / "oracle.log").read_text(encoding="utf-8").strip()
        need(line.startswith("THETA_ORACLE PASS ") and "\n" not in line, "missing complete arithmetic receipt")
        receipt["oracle"] = dict((k, int(v)) for k, v in (w.split("=") for w in line.split()[2:]))
        need(receipt["oracle"]["changed_rgb"] > 0, "fixed native observation has no visible post delta")
        receipt.update(stage="seal", status="passed")
        archive = setup.guard.Deadline(min(time.monotonic() + 30, owner_end), "Theta Stage C seal")
        archive.call("check archive envelope", archive_budget, out)
        setup.guard.seal(out / "receipt.json", receipt, archive)
        setup.seal(out, ROLE, context, archive)
    except BaseException as exc:
        # Keep the first causal record before any extra hashing or sealing.
        fault = family.first_fault
        setup.guard.save_failure(out / "first-failure.json", {
            **receipt, "status": "stopped", "reason": str(exc),
            "first_owner_fault": asdict(fault) if fault else None,
        })
        raise

if __name__ == "__main__":
    if sys.argv[1:] == ["--neutral"]:
        neutral_protocol()
        print("THETA_PARENT_NEUTRAL PASS")
    else:
        raise SystemExit("use the authenticated focused selector")
