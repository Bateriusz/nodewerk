"""The one disposable Windows Focused selector for the neutral INIT witness."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import re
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
ROLE = "neutral-renderer16-rgt1-init-v1"
MAX_LOG = 64 * 1024
MAX_EVIDENCE = 16 * 1024**2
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


def owned(family, label, argv, hard_end, cleanup, *, stdout, stderr):
    need(family.clock() < hard_end - cleanup, "phase expired before owner spawn")
    window = bounded_build.Window(hard_end - cleanup, hard_end, hard_end, cleanup)

    def sink(path):
        count = 0

        def line(raw):
            nonlocal count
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
                                       emit_stderr=sink(stderr))
    need(result.status == "succeeded" and result.returncode == 0 and result.safe_to_release,
         f"{label} did not succeed and retire: {result.primary} {result.cleanup_faults}")
    need(family.clock() <= hard_end, "retirement passed the phase deadline")
    print(f"END {label} process-tree and output retired", flush=True)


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
    owned(family, f"renderer16 INIT arm {flags}", [
        str(reader), "--package", str(package_path), "--width", "64", "--height", "64",
        "--allow-software-adapter", "--validation", "--memory-budget", str(128 * 1024**2),
        "--capture-dir", str(capture), "--observe-typed-retained-init", arm["sha256"],
    ], hard_end, 10, stdout=own_log, stderr=own_err)
    events = [json.loads(line) for line in bounded_read(own_log, MAX_LOG).splitlines()]
    need(len(events) == 2, "unexpected INIT/shutdown transcript")
    event = events[1]
    allocation = event.pop("allocation", None)
    names = {"resources", "upload", "descriptors", "plan"}
    need(event == NATIVE_EVENT and type(allocation) is dict and set(allocation) == names
         and all(type(n) is int and n >= 0 for n in allocation.values())
         and 0 < allocation["resources"] + allocation["upload"] + 64 * allocation["descriptors"] <= 128 * 1024**2,
         "wrong measured native allocation or lifecycle")
    adapter = guard.adapter_identity(events[0], arm["sha256"], "ready")
    need({p.name for p in capture.iterdir()} == RAW_FILES.keys(), "unexpected raw capture members")
    captured = {name: bounded_read(capture / name, size) for name, size in RAW_FILES.items()}
    need(all(len(captured[name]) == size for name, size in RAW_FILES.items()), "short capture")
    return adapter, captured, allocation


def run(output):
    clock = Clock.enter()
    context = focused.focused_context(SELECTOR)
    need(context["pr_number"] == 299, "focused proof belongs to the scoped PR only")
    head_workflow = (ROOT / ".github/workflows/pr-focused-tests.yml").read_bytes()
    stock_workflow = development.git(ROOT, "rev-parse", context["base_sha"] + ":.github/workflows/pr-focused-tests.yml")
    head_blob = development.git(ROOT, "hash-object", str(ROOT / ".github/workflows/pr-focused-tests.yml"))
    need(head_blob == stock_workflow and len(head_workflow) < MAX_LOG, "nonstock focused workflow")
    need(output.resolve() == output and not output.exists(), "evidence root must be new and private")
    output.mkdir(parents=True)
    family = bounded_build.BuildFamily(clock=clock.now)
    starts = {"before_setup": clock.now()}
    receipt = {"identity": context, "status": "failed", "auth_started_ms": clock.start_ms,
               "bootstrap_elapsed_at_selector_s": max(0, clock.wall_at_entry - clock.start_ms / 1000)}
    failure = None
    scratch = Path(tempfile.mkdtemp(prefix="nw299-typed-init-")).resolve()
    try:
        setup_end = min(clock.now() + 480, clock.end(680) - 240)
        need(clock.now() < setup_end - 20, "private setup and successor reservations unavailable")
        bound, _ = focused.build_reader(output / "reader", scratch, context,
                                         extra_inputs=SOURCE_FILES, expires=setup_end)
        tools = bound["tools"]
        starts["after_setup"] = clock.now()
        preparation_end = min(clock.now() + 120, clock.end(680) - 120)
        request_path = scratch / "compile-request.json"
        request_path.write_bytes(guard.encoded({
            "scratch": str(scratch), "output": str(output), "tools": tools,
            "slots": min(2, runner_budget.build_slots()),
        }))
        owned(family, "typed INIT source, compile and actual writer closure",
              [sys.executable, str(Path(__file__).resolve()), "--prepare", str(request_path)],
              preparation_end, 10, stdout=output/"prepare.stdout", stderr=output/"prepare.stderr")
        starts["after_preparation"] = clock.now()
        preflight = json.loads(bounded_read(output / "pre-device.json", MAX_LOG))
        need(preflight["nonexecuted_wrong_peer"] == 604, "missing pre-device wrong peer negative")
        tool_hashes(tools)
        reader = Path(tools["reader"]["path"])
        captures = {}
        adapters, allocations = {}, {}
        for flags, later in ((9, 60), (11, 0)):
            adapters[flags], captures[flags], allocations[flags] = observe(clock, family, output, reader, flags,
                                                       preflight["packages"][str(flags)], later)
            starts[f"retired_arm_{flags}"] = clock.now()
        need(adapters[9] == adapters[11], "A/B used different WARP adapter identities")
        witness.compare_captures(*(captures[arm][label] for arm in (9, 11)
                                   for label in ("vertices.bin", "indices.bin")))
        tool_hashes(tools)
        receipt.update(adapter=adapters[9], allocations=allocations, package_manifest=preflight,
                       captures={str(arm): {k: witness.digest(v) for k, v in files.items()}
                                 for arm, files in captures.items()},
                       normal_startup="NOT_RUN", physical="NOT_RUN", frames_rendered=0, frames_presented=0)
    except Exception as error:
        failure = error
    finally:
        # A failed / unretired owned child is never released as success. The
        # stock runner owns final cleanup if this path cannot retire safely.
        if failure is None and family.first_fault is None:
            import shutil
            shutil.rmtree(scratch)
        receipt["phase_offsets_from_authorization_s"] = {
            key: round(value - clock.end(0), 6) for key, value in starts.items()}
        end = guard.Deadline(clock.end(700), "typed INIT terminal evidence")
        need(clock.now() < end.expires, "terminal evidence reservation expired")
        if failure is None:
            need(sum(p.stat().st_size for p in output.rglob("*") if p.is_file()) < MAX_EVIDENCE - MAX_LOG,
                 "evidence exceeds capped retention")
            receipt["status"] = "passed"
            guard.seal(output / "receipt.json", receipt, end)
            focused.seal(output, ROLE, context, end)
        else:
            receipt["failure"] = str(failure)[:MAX_LOG // 4]
            guard.seal(output / "receipt.json", receipt, end)
    if failure is not None:
        raise failure


if __name__ == "__main__":
    need(len(sys.argv) == 3 and sys.argv[1] == "--prepare", "only owned preparation is callable")
    prepare(Path(sys.argv[2]))
