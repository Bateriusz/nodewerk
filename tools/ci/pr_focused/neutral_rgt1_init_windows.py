"""The one disposable Windows Focused selector for the neutral INIT witness."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools/ci"))

import bounded_build
import debris_retained_geometry as guard
import development
import focused_native_setup as focused
import runner_budget
import neutral_rgt1_init as witness

SELECTOR = "tests/pr_focused/nw299_rgt1_init_windows.py::test_neutral_rgt1_init"
# Only the reviewed source base is locally admitted. A carry changes this
# disposable pin through review; exact head/run dispatch release is external.
REVIEWED_BASE = "7a67db77343a35adfe749f7ad0645f3328800a09"
SOURCE_REF = "refs/heads/dot/nw295-rdl12-typed-geometry-tables"
BYTE_CONTROL_SECONDS = 15
ENGINE_BUDGET = 128 * 1024**2
ROLE = "neutral-renderer16-rgt1-init-v1"
MAX_LOG = 64 * 1024
MAX_EVIDENCE = 16 * 1024**2
DIAGNOSTIC_PREFIX = 2048
FAILURE_MARKER = "NW299_RGT1_FAILURE="
OWNER_PHASES = frozenset(("admission", "command", "live-output", "exit", "work-deadline",
                          "descendants-after-exit", "retirement"))
NATIVE_MARKER = b"NW299_TYPED_INIT_FAILURE="
NATIVE_STAGES = frozenset((
    b"byte-admission", b"byte-control", b"initialize", b"adapter", b"vertices-readback",
    b"indices-readback", b"frame-count", b"shutdown", b"vertices-write", b"indices-write",
))
NATIVE_CODES = frozenset((
    b"typed_retained_init_contract", b"package_load", b"package_decode_limit", b"package_header_magic",
    b"package_release_flag_required", b"memory_budget_exceeded", b"compute_pso_failed", b"device_unavailable",
    b"d3d12_validation_error", b"device_removed", b"queue_signal_failed", b"fence_wait_failed",
    b"upload_resource_missing", b"invalid_immutable_payload", b"init_dispatch_unavailable",
    b"readback_buffer_missing", b"readback_before_initialize", b"readback_platform_unavailable",
    b"readback_source_missing", b"readback_allocation_query_failed", b"memory_budget_allocation_query_failed",
    b"readback_allocation_failed", b"readback_command_list_unavailable", b"readback_reset_failed",
    b"readback_close_failed", b"readback_signal_failed", b"readback_map_failed",
    b"capture-file-create", b"capture-file-write", b"capture-file-close", b"none",
))
NATIVE_OWNERS = frozenset(("actual authoring byte handoff without device",
                           "renderer16 INIT arm 9", "renderer16 INIT arm 11"))
WITNESS_CAUSES = {
    "wrong native capture lifecycle": "capture-lifecycle",
    "arm changed after its pre-device admission": "package-byte-admission",
    "actual byte admission control differs": "byte-handoff-control",
    "wrong readback-inclusive native allocation": "copy-allocation",
    "terminal evidence reservation expired": "terminal-deadline",
    "phase expired before owner spawn": "owner-admission-deadline",
    "retirement passed the phase deadline": "owner-retirement-deadline",
    "native output exceeds retained log budget": "output-overflow",
}
RAW_FILES = {"vertices.bin": witness.VERTEX_BYTES, "indices.bin": witness.INDEX_BYTES}
NATIVE_EVENT = {"event": "typed-retained-init", "vertices": 1920, "indices": 240,
                "frames_rendered": 0, "frames_presented": 0, "fence_retired": True}
SOURCE_FILES = (
    "tests/pr_focused/neutral_rgt1_init.nwgraph",
    "tests/pr_focused/nw299_rgt1_init_windows.py",
    "tools/ci/pr_focused/neutral_rgt1_init.py",
    "tools/ci/pr_focused/neutral_rgt1_init_windows.py",
)
need = witness.need


@dataclass(frozen=True)
class Clock:
    start_ms: int
    wall_at_entry: float
    mono_at_entry: float

    @classmethod
    def enter(cls):
        start = os.environ.get("NW_CI_FOCUSED_STARTED_MS", "")
        now_wall = time.time()
        now_mono = time.monotonic()
        need(re.fullmatch(r"[1-9][0-9]{12}", start) is not None, "authenticated workflow clock missing")
        need(0 <= now_wall - int(start) / 1000 < 680, "invalid or expired workflow clock")
        return cls(int(start), now_wall, now_mono)

    def end(self, seconds):
        return self.mono_at_entry + (self.start_ms / 1000 + seconds - self.wall_at_entry)

    def now(self):
        return max(time.monotonic(), self.mono_at_entry + time.time() - self.wall_at_entry)


def bounded_read(path, limit):
    need(path.is_file() and not path.is_symlink() and not path.is_junction(), "unexpected evidence object")
    with path.open("rb") as stream:
        contents = stream.read(limit + 1)
    need(len(contents) <= limit, "evidence member exceeds size limit")
    return contents


def tool_hashes(tools):
    for name, row in tools.items():
        p = Path(row["path"])
        need(p.is_absolute() and p.is_file() and not p.is_symlink() and not p.is_junction()
             and witness.digest(bounded_read(p, 128 * 1024**2)) == row["sha256"],
             "private tool bytes changed: " + name)


def code_key(role):
    shader = role.generated
    return (shader.hlsl, shader.entry_point, shader.target, shader.family, shader.thread_group)


def compile_roster(roles, directory, dxc, slots):
    directory.mkdir()
    unique = {code_key(role): role for role in roles}

    def compile_one(row):
        ordinal, (key, role) = row
        program = role.generated
        output = directory / f"role-{ordinal}.dxil"
        result = witness.compiler.compile_generated_shader(
            program, output, dxc_executable=str(dxc), pinned_dxc_version="1.8.2407.7",
            optimization="O2",
        )
        return key, result["blob"]

    with ThreadPoolExecutor(max_workers=slots) as executor:
        return dict(executor.map(compile_one, enumerate(unique.items())))


def prepare(request_path):
    """Child receives no run authority: builds and checks native bytes only."""
    request = json.loads(bounded_read(request_path, MAX_LOG))
    scratch, output = map(Path, (request["scratch"], request["output"]))
    tools = request["tools"]
    need(request["slots"] in (1, 2), "invalid nested build allocation")
    os.environ.pop("NODEWERK_NW03_TEST_DIGEST", None)
    tool_hashes(tools)
    dxc = Path(tools["dxc"]["path"])
    helper = Path(tools["nw02"]["path"])
    with witness.compiler._verified_nw02_executable(
            helper, helper.parent, expected_hash=tools["nw02"]["sha256"]):
        source = [witness.source_leaf(flags) for flags in (9, 11)]
        materialize = compile_roster([role for leaf in source for role in leaf.shaders],
                                     scratch / "compile", dxc, request["slots"])
        models = [witness.model_of(leaf, lambda role: materialize[code_key(role)], release=True)
                  for leaf in source]
        raw = tuple(witness.wire.encode_package(model) for model in models)

        # Reopen a separate source projection and independently regenerate
        # expected writer bytes; a producer compiler cache is not an oracle.
        demanded = [role for flags in (9, 11) for role in witness.source_leaf(flags).shaders
                    if role.shader_id in witness.GEOMETRY_WRITERS]
        expected = compile_roster(demanded, scratch / "independent-compile", dxc, request["slots"])
        select = lambda role: expected[code_key(role)]
        accepted = witness.admit_pair(*raw, select)

        # The genuine nonexecuted candidate differs only in peer 604's actual
        # bytes. Its release container, descriptor and NWP integrity still parse.
        shader = witness.roster(models[1].shaders, "shader_id")
        mutant = replace(models[1], shaders=tuple(replace(s, blob=shader[601].blob)
                         if s.shader_id == 604 else s for s in models[1].shaders))
        altered = witness.wire.encode_package(mutant)
        witness.actual_writers(witness.wire.decode_package(altered))
        try:
            witness.admit(11, altered, select)
        except ValueError as error:
            need(str(error) == "neutral RGT1 INIT: actual writer 604 differs",
                 "wrong peer negative failed at an unrelated gate")
        else:
            raise ValueError("neutral RGT1 INIT: wrong actual peer was admitted")
    tool_hashes(tools)
    for arm in accepted:
        (output / f"arm-{arm.flags}.nwp").write_bytes(arm.package_bytes)
    (output / "pre-device.json").write_bytes(guard.encoded({
        "packages": {str(arm.flags): {"bytes": len(arm.package_bytes), "sha256": arm.package_sha256,
                                      "writers": dict(arm.writer_sha256)} for arm in accepted},
        "nonexecuted_wrong_peer": 604,
        "source_sha256": witness.digest(bounded_read(witness.SOURCE, MAX_LOG)),
        "expected_replays": len(expected),
    }))


class OwnedFailure(ValueError):
    """First immutable owner cause, reduced to trusted labels for retention."""

    def __init__(self, phase, exit_code, diagnostic):
        super().__init__("neutral RGT1 INIT: owned process failed")
        self.phase = phase if phase in OWNER_PHASES else "unclassified"
        self.exit_code = (exit_code if self.phase == "exit" and type(exit_code) is int
                          and -(2**31) <= exit_code < 2**32 else None)
        self.diagnostic = diagnostic if self.phase == "exit" else None


def first_native_failure(prefix):
    for line in bytes(prefix).rpartition(b"\n")[0].splitlines():
        if not line.startswith(NATIVE_MARKER):
            continue
        boundary, bridge, code = line[len(NATIVE_MARKER):].partition(b":")
        if bridge and boundary in NATIVE_STAGES and code in NATIVE_CODES:
            return boundary.decode("ascii"), code.decode("ascii")
    return None


def retain_failure(context, stage, error):
    # Only structurally validated attempt identity and closed diagnostic
    # classes leave private staging; never echo stderr, paths, argv or payload.
    record = {"status": "failed", "stage": stage, "cause": "unclassified"}
    for key, pattern in (("source_sha", r"[0-9a-f]{40}"), ("base_sha", r"[0-9a-f]{40}"),
                         ("tree", r"[0-9a-f]{40}"), ("run_id", r"[1-9][0-9]{0,19}"),
                         ("run_attempt", r"[1-9][0-9]{0,19}")):
        value = context.get(key)
        if isinstance(value, str) and re.fullmatch(pattern, value):
            record[key] = value
    if isinstance(error, OwnedFailure):
        record.update(cause="owned-process", owner_phase=error.phase)
        if error.exit_code is not None:
            record["exit_code"] = error.exit_code
        if error.diagnostic is not None:
            record["native_boundary"], record["native_code"] = error.diagnostic
    elif isinstance(error, OSError):
        record["cause"] = "io"
        if type(error.errno) is int and 0 <= error.errno < 2**16:
            record["errno"] = error.errno
    elif isinstance(error, ValueError):
        message = error.args[0] if error.args else None
        name = message.removeprefix("neutral RGT1 INIT: ") if type(message) is str and len(message) <= 128 else ""
        record["cause"] = WITNESS_CAUSES.get(name, "validation")
    print(FAILURE_MARKER + json.dumps(record, sort_keys=True, separators=(",", ":")), flush=True)


def owned(family, label, argv, hard_end, cleanup, *, stdout, stderr):
    need(family.clock() < hard_end - cleanup, "phase expired before owner spawn")
    window = bounded_build.Window(hard_end - cleanup, hard_end, hard_end, cleanup)

    first_stderr = bytearray()

    def sink(path, prefix=None):
        count = 0

        def line(raw):
            nonlocal count
            if prefix is not None and len(prefix) < DIAGNOSTIC_PREFIX:
                prefix.extend(raw[:DIAGNOSTIC_PREFIX - len(prefix)])
            count += len(raw)
            need(count <= MAX_LOG, "native output exceeds retained log budget")
            with path.open("ab") as out:
                out.write(raw)
        return line

    for path in (stdout, stderr):
        with path.open("xb"):
            pass
    print(f"START {label} remaining={hard_end - family.clock():.3f}s", flush=True)
    result = bounded_build.run_command(label, argv, cwd=ROOT, env=dict(os.environ),
                                       family=family, window=window, emit=sink(stdout),
                                       emit_stderr=sink(stderr, first_stderr))
    if not (result.status == "succeeded" and result.returncode == 0 and result.safe_to_release):
        first = result.primary
        # A later exit or drain error cannot replace the first observed cause.
        # Only attach a code to a first process-exit fault, never to a timeout.
        native = first_native_failure(first_stderr) if label in NATIVE_OWNERS else None
        raise OwnedFailure(first.phase if first is not None else "retirement",
                           result.returncode, native)
    need(family.clock() <= hard_end, "retirement passed the phase deadline")
    print(f"END {label} process-tree and output retired", flush=True)


def authorize_selector():
    try:
        requested = json.loads(os.environ.get("FOCUSED_TESTS_JSON", ""))
    except ValueError as error:
        raise ValueError("neutral RGT1 INIT: exact singleton selector required") from error
    need(requested == [SELECTOR], "exact singleton selector required")
    context = focused.focused_context(SELECTOR)
    need(context["pr_number"] == 299 and context["repository"] == "Bateriusz/nodewerk"
         and context["source_ref"] == SOURCE_REF and context["selector"] == SELECTOR,
         "focused authority differs")
    need(context["base_sha"] == REVIEWED_BASE, "reviewed source base differs")
    return context


def preview_arguments(reader, package_path, capture, sha256):
    return [
        str(reader), "--package", str(package_path), "--width", "64", "--height", "64",
        "--allow-software-adapter", "--validation", "--memory-budget", str(ENGINE_BUDGET),
        "--capture-dir", str(capture), "--observe-typed-retained-init", sha256,
    ]


def byte_control(family, output, scratch, reader, arm, phase_end):
    hard_end = family.clock() + BYTE_CONTROL_SECONDS
    need(hard_end <= phase_end, "no-device byte-control retirement reservation unavailable")
    capture = scratch / "byte-control"
    capture.mkdir()
    out, err = output / "byte-control.stdout", output / "byte-control.stderr"
    argv = preview_arguments(reader, output / "arm-9.nwp", capture, arm["sha256"])
    owned(family, "actual authoring byte handoff without device", [
        *argv, "--typed-retained-byte-control",
    ], hard_end, 5, stdout=out, stderr=err)
    events = [json.loads(line) for line in bounded_read(out, MAX_LOG).splitlines()]
    need(events == [{
        "event": "typed-retained-byte-control", "wrong_before_initialize_calls": 0,
        "replaced_after_read_initialize_calls": 1, "device_opens": 0,
        "consumed_bytes": arm["bytes"], "consumed_sha256": arm["sha256"],
    }], "actual byte admission control differs")
    return events[0]


def copy_allocation(value, copied_bytes):
    names = {"resources", "upload", "descriptor_bytes", "swapchain", "readback", "projected"}
    need(type(value) is dict and set(value) == names
         and all(type(n) is int and n >= 0 for n in value.values())
         and value["resources"] > 0 and value["descriptor_bytes"] % 64 == 0
         and value["swapchain"] == 0 and value["readback"] >= copied_bytes
         and value["projected"] == sum(value[k] for k in names - {"projected"})
         and value["projected"] <= ENGINE_BUDGET, "wrong readback-inclusive native allocation")
    return value


def promote_evidence(staged, output, receipt, context, clock, end):
    """Only an already closed packet can enter the stock upload tree."""
    need(staged.parent == output.parent.parent and not output.exists(),
         "unexpected private evidence promotion path")
    need(sum(p.stat().st_size for p in staged.rglob("*") if p.is_file()) < MAX_EVIDENCE - MAX_LOG,
         "evidence exceeds capped retention")
    status = staged / "receipt.json"
    try:
        guard.seal(status, {**receipt, "status": "passed"}, end)
        focused.seal(staged, ROLE, context, end)
        need(clock.now() < end.expires, "terminal evidence reservation expired")
    except BaseException:
        # Even an incomplete staged packet is not an eligible success marker.
        # If removal itself fails, the directory is still outside the upload.
        try:
            status.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    # No post-publication failing operations: check the clock and seal first.
    # The independent receiver also checks actual stock validation/upload time.
    os.replace(staged, output)


def observe(clock, family, output, reader, flags, arm, later_seconds):
    package_path = output / f"arm-{flags}.nwp"
    raw = bounded_read(package_path, witness.MAX_PACKAGE)
    need(len(raw) == arm["bytes"] and witness.digest(raw) == arm["sha256"],
         "arm changed after its pre-device admission")
    capture = output / f"arm-{flags}"
    capture.mkdir()
    start = clock.now()
    hard_end = start + 60
    need(hard_end + later_seconds <= clock.end(680), "reserve for WARP arm and retirement unavailable")
    own_log, own_err = (output / f"arm-{flags}.{suffix}" for suffix in ("stdout", "stderr"))
    owned(family, f"renderer16 INIT arm {flags}",
          preview_arguments(reader, package_path, capture, arm["sha256"]),
          hard_end, 10, stdout=own_log, stderr=own_err)
    events = [json.loads(line) for line in bounded_read(own_log, MAX_LOG).splitlines()]
    need(len(events) == 2, "unexpected INIT/shutdown transcript")
    event = events[1]
    allocation = {
        "vertices": copy_allocation(event.pop("vertices_copy", None), witness.VERTEX_BYTES),
        "indices": copy_allocation(event.pop("indices_copy", None), witness.INDEX_BYTES),
    }
    need(event == NATIVE_EVENT, "wrong native capture lifecycle")
    adapter = guard.adapter_identity(events[0], arm["sha256"], "ready")
    need({p.name for p in capture.iterdir()} == RAW_FILES.keys(), "unexpected raw capture members")
    captured = {name: bounded_read(capture / name, size) for name, size in RAW_FILES.items()}
    need(all(len(captured[name]) == size for name, size in RAW_FILES.items()), "short capture")
    return adapter, captured, allocation


def run(destination):
    clock = Clock.enter()
    context = authorize_selector()
    stage = "admission"
    try:
        workflow = ".github/workflows/pr-focused-tests.yml"
        head_workflow = (ROOT / workflow).read_bytes()
        stock_workflow = development.git(ROOT, "rev-parse", context["base_sha"] + ":" + workflow)
        head_blob = development.git(ROOT, "hash-object", str(ROOT / workflow))
        need(head_blob == stock_workflow and len(head_workflow) < MAX_LOG, "nonstock focused workflow")
        need(destination.resolve() == destination and not destination.exists(), "evidence path must be new and private")
        destination.parent.mkdir(parents=True, exist_ok=True)
        # This staging sibling is not under the stock evidence upload selector.
        output = Path(tempfile.mkdtemp(prefix="nw299-evidence-", dir=destination.parent.parent))
        family = bounded_build.BuildFamily(clock=clock.now)
        starts = {"before_setup": clock.now()}
        receipt = {"identity": context, "auth_started_ms": clock.start_ms,
                   "bootstrap_elapsed_at_selector_s": max(0, clock.wall_at_entry - clock.start_ms / 1000)}
        scratch = Path(tempfile.mkdtemp(prefix="nw299-typed-init-")).resolve()

        stage = "setup"
        setup_end = min(clock.now() + 480, clock.end(680) - 240)
        need(clock.now() < setup_end - 20, "private setup and successor reservations unavailable")
        bound, _ = focused.build_reader(output / "reader", scratch, context,
                                         extra_inputs=SOURCE_FILES, expires=setup_end)
        tools = bound["tools"]
        starts["after_setup"] = clock.now()

        stage = "source-writers"
        preparation_end = min(clock.now() + 120, clock.end(680) - 120)
        request_path = scratch / "compile-request.json"
        request_path.write_bytes(guard.encoded({
            "scratch": str(scratch), "output": str(output), "tools": tools,
            "slots": min(2, runner_budget.build_slots()),
        }))
        owned(family, "typed INIT source, compile and actual writer closure",
              [sys.executable, str(Path(__file__).resolve()), "--prepare", str(request_path)],
              preparation_end - BYTE_CONTROL_SECONDS - 5, 10, stdout=output/"prepare.stdout", stderr=output/"prepare.stderr")
        starts["after_preparation"] = clock.now()
        preflight = json.loads(bounded_read(output / "pre-device.json", MAX_LOG))
        need(preflight["nonexecuted_wrong_peer"] == 604, "missing pre-device wrong peer negative")
        tool_hashes(tools)
        reader = Path(tools["reader"]["path"])

        stage = "byte-handoff"
        admission_control = byte_control(family, output, scratch, reader,
                                         preflight["packages"]["9"], preparation_end)
        starts["after_byte_control"] = clock.now()
        captures = {}
        adapters, allocations = {}, {}
        for flags, later in ((9, 60), (11, 0)):
            stage = {9: "arm-9", 11: "arm-11"}[flags]
            adapters[flags], captures[flags], allocations[flags] = observe(clock, family, output, reader, flags,
                                                       preflight["packages"][str(flags)], later)
            starts[f"retired_arm_{flags}"] = clock.now()

        stage = "verify-captures"
        need(adapters[9] == adapters[11], "A/B used different WARP adapter identities")
        witness.compare_captures(*(captures[arm][label] for arm in (9, 11)
                                   for label in ("vertices.bin", "indices.bin")))
        tool_hashes(tools)
        receipt.update(adapter=adapters[9], allocations=allocations, package_manifest=preflight,
                       byte_admission_control=admission_control,
                       captures={str(arm): {k: witness.digest(v) for k, v in files.items()}
                                 for arm, files in captures.items()},
                       normal_startup="NOT_RUN", physical="NOT_RUN", frames_rendered=0, frames_presented=0)
        # Never do fallible cleanup or private writes on the failure path
        # before retaining the first cause. An unretired owner stays private.
        stage = "retire"
        shutil.rmtree(scratch)
        receipt["phase_offsets_from_authorization_s"] = {
            key: round(value - clock.end(0), 6) for key, value in starts.items()}
        stage = "seal"
        end = guard.Deadline(clock.end(700), "typed INIT terminal evidence")
        promote_evidence(output, destination, receipt, context, clock, end)
    except Exception as error:
        retain_failure(context, stage, error)
        raise ValueError("neutral RGT1 INIT failed; see " + FAILURE_MARKER) from None


if __name__ == "__main__":
    need(len(sys.argv) == 3 and sys.argv[1] == "--prepare", "only owned preparation is callable")
    prepare(Path(sys.argv[2]))
