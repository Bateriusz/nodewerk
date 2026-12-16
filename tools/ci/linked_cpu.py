"""Temporary linked observer CPU selection and independent reception."""
from hashlib import sha256
from dataclasses import replace
from pathlib import PureWindowsPath
import json
import os
import re
import subprocess
from dataclasses import asdict
from pathlib import Path
import shutil
import sys
import tempfile
import time
from urllib.request import urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
SELECTOR = "tests/focused_windows_linked_package.py::test_linked_cpu_package"
ROLE = "linked-cpu.v1"
EXTENT = (160, 90)
HASHES = {
    "A": (4369, "0e1a6204254d179aaa6eaab6feee313a7170016e30ac79616bd256be0ee123bf"),
    "B": (4380, "fd3b2642ee5aefbd44970e3448b2107837842ccd94350ff5363746d9b9c4b142"),
}


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def adapt(arm, raw):
    for old, new in ((b"nw05_output_height 48", b"nw05_output_height 90"),
                     (b"nw05_output_width 64", b"nw05_output_width 160"),
                     (br'height\":48', br'height\":90'),
                     (br'width\":64', br'width\":160')):
        need(raw.count(old) == 1, "ambiguous extent")
        raw = raw.replace(old, new)
    need((len(raw), digest(raw)) == HASHES[arm], "wrong observer arm")
    return raw


def schedule(program, atlas, lowering, header):
    resources, params, init, frame, _, shaders, _ = lowering
    need((program.rate, program.end, program.score_end, program.width, program.height)
         == (48000, 2400, 2400, *EXTENT) and not program.titles and program.credit is None
         and len(program.clips) == 1 and program.clips[0].start == program.clips[0].local_start == 0
         and program.clips[0].end == 2400, "observer timing or extent")
    need(atlas == header.pack(0x31414643, 0, 2400, 2400, 0, *EXTENT), "nonempty atlas")
    need(tuple(map(len, (resources, params, init, frame, shaders))) == (5, 6, 13, 21, 4)
         and {s.entry_point for s in shaders} == {"FilmCompose", "FilmPrepare", "FilmRefit", "CSMain"},
         "observer schedule")


def bind(folder, arm, raw):
    graph = folder / "source.nwgraph"
    need(graph.resolve(strict=True) == graph.absolute() and graph.read_bytes() == raw
         and HASHES[arm] == (len(raw), digest(raw)), "stale or substituted graph")
    return graph


def capability(doc, program, atlas, lowering, nwp):
    resources, params, init, frame, root, shaders, _ = lowering
    identity = doc.semantic_identity()
    need(not identity.is_test, "canonical native identity required")
    version = "1.8.2407.7"
    keys = [(s.hlsl_sha256, s.entry_point, s.target) for s in shaders]
    fingerprint = dict(graph=identity.digest, dxil=version, optimization="O2",
                       scenes=[clip.sources for clip in program.clips], shaders=keys,
                       overlay_sha256=digest(atlas), score_sha256=digest(program.score))
    return fingerprint


def check_capability(model, fingerprint, lowering, nwp):
    resources, _, init, frame, root, shaders, _ = lowering
    version = fingerprint["dxil"]
    cap = nwp.CapabilityRecord(
        **nwp.derive_capability_requirements(resources, init, frame, model.shaders, [root]),
        toolchain_dxc_version=version, toolchain_identity="dxc:" + version,
        compiler_fingerprint="sha256:v1:" + digest(nwp.canonical_json_bytes(fingerprint)),
        emitted_shader_targets=tuple(sorted({s.target for s in shaders})),
        required_init_instructions=tuple(sorted({op.opcode for op in init})),
        required_frame_instructions=tuple(sorted({op.opcode for op in frame})))
    need(model.capability == replace(cap, profile_fingerprint=cap.computed_profile_fingerprint()),
         "observer CAPA or compiler fingerprint differs")


def check_origin(data, work, arm, raw, count):
    root = PureWindowsPath(work)
    need(root.is_absolute() and ".." not in root.parts and
         data["path"] == str(root/"out"/arm/"source.nwgraph") and data["source"] == digest(raw),
         "foreign producer path or source")
    stats = data["stats"]
    need(data["unique"] == count == stats["unique_shader_sources"] and
         stats["shader_cache_hits"] == 0 and stats["shader_dxil_compiles"] == count,
         "unexpected cache or compile count")


def evaluate(folder, arm, raw, *, dxc=None, replay=None, work=None):
    import nw45_rounded_rect_native as observer
    import nw20_whole_film as whole
    import nwp_package as nwp
    need((dxc is None) != (replay is None), "select producer or receiver")
    graph = bind(folder, arm, raw)
    doc, program = observer.observer_source(graph)
    atlas = whole.overlay_atlas(program, EXTENT, observer=True)
    lowered = whole.lower_program(doc, program, atlas, EXTENT, observer=True)
    schedule(program, atlas, lowered, whole.ATLAS_HEADER)
    resources, params, init, frame, root, shaders, _ = lowered
    package = folder / "linked.nwp"
    if dxc is not None:
        stats = {}
        data, unique, count, _ = whole.compile_whole(
            doc, program, atlas, dxc=str(dxc), cache_dir=None, optimization="O2",
            allow_unpinned_dxc=False, stage=Path.cwd(), render_extent=EXTENT,
            observer=True, stats=stats)
        need(count == 4, "incomplete export")
        package.write_bytes(data)
        (folder / "compile.json").write_text(json.dumps(dict(stats=stats, unique=unique,
            path=str(graph), source=digest(raw))), encoding="utf8")
    data = package.read_bytes()
    model = nwp.decode_package(data, allow_dev=False)
    need(model.flags == 5 and not model.history and nwp.encode_package(model) == data
         and (list(model.resources), list(model.parameters), list(model.initialization),
              list(model.frame), list(model.root_signatures), model.audio_song)
         == (resources, params, init, frame, [root], program.score), "package schedule drift")
    fingerprint = capability(doc, program, atlas, lowered, nwp)
    check_capability(model, fingerprint, lowered, nwp)
    check_origin(json.loads((folder/"compile.json").read_bytes()), work, arm, raw,
                 len(set(fingerprint["shaders"])))
    records = []
    for i, (src, binary) in enumerate(zip(shaders, model.shaders, strict=True), 1):
        need(binary == nwp.ShaderRecord(i, src.entry_point, src.target, binary.blob, 1,
                                       whole.FAMILY, *src.thread_group), "shader mismatch")
        if replay is not None:
            params = dict(hlsl=src.hlsl, slot=i-1 + 4 * (arm == "B"), actual_dxil=binary.blob)
            if src.entry_point == "FilmCompose":
                replay.verify_layered_compositor(**params)
            else:
                replay.verify(**params, entry_point=src.entry_point)
        key = dict(whole_film_shader_cache=1, dxc=fingerprint["dxil"], optimization="O2",
                   hlsl=src.hlsl_sha256, entry=src.entry_point, target=src.target)
        records.append([i, src.entry_point, src.hlsl_sha256, digest(binary.blob),
                        digest(nwp.canonical_json_bytes(key))])
    bind(folder, arm, raw)
    return dict(records=records, package=digest(data), source=digest(raw))


def tools_check(archive, dxc=None):
    pin = json.loads((ROOT / "tools/nw01/toolchain-sources.json").read_bytes())["dxc"]
    need(digest(archive.read_bytes()) == pin["sha256"], "DXC archive")
    hashes = {}
    with zipfile.ZipFile(archive) as z:
        for name in ("dxc.exe", "dxcompiler.dll", "dxil.dll"):
            key = "bin/x64/" + name
            need(z.namelist().count(key) == 1 and (dxc is None or z.read(key) == (dxc.parent/name).read_bytes()),
                 "DXC archive member " + name)
            hashes[name] = digest(z.read(key))
    return hashes


CHAIN = ("setup", "configure", "build", "golden")
PHASES = (*CHAIN, *HASHES)
GOLDEN = "fixtures/graphs/golden-field-digests.json"
INPUTS = ("tests/finite_material.nwgraph", SELECTOR.split("::")[0], "tests/test_linked_cpu.py")
LOG_LIMIT = 8 << 20


def snapshot(revision):
    import focused_native_setup as focused
    paths = (*focused.BASE_INPUTS, *INPUTS)

    def git(*args):
        return subprocess.check_output(["git", "-C", str(ROOT), *args], timeout=20)

    need(git("rev-parse", "HEAD").decode().strip() == revision, "changed checkout")
    need(not git("diff", "--name-only", revision, "--", *paths), "tracked changes")
    names = git("ls-files", "-z", "--", *paths).decode().split(chr(0))[:-1]
    need({*INPUTS, GOLDEN, "src/graph/nw_graph_cli.cpp", "src/graph/nw_graph.cpp",
          "src/graph/nw_graph.h"} <= set(names), "missing tracked inputs")
    values = {}
    for name in names:
        data = (ROOT/name).read_bytes()
        values[name] = digest(data if bytes([0]) in data else data.replace(b"\r\n", b"\n"))
    return digest(json.dumps(values, sort_keys=True).encode())


def check_worker(receipt, label, sha, inputs, work):
    root = PureWindowsPath(work)
    expected = str(root/label/"nw_graph_cli.exe")
    need(re.fullmatch("[0-9a-f]{64}", sha) and receipt == dict(
        worker=label, helper=expected, before=sha, after=sha, runtime=sha,
        golden=json.loads((ROOT/GOLDEN).read_bytes()), inputs_before=inputs, inputs_after=inputs),
        "worker custody " + label)


def inventory(out, seal=None):
    names = {"owner.json", "tools.json", "tracked.json", *(x+".log" for x in PHASES),
             *(x+".json" for x in ("golden", *HASHES)),
             *(x+"/"+name for x in HASHES for name in
               ("linked.nwp", "source.nwgraph", "compile.json", "roles.json"))}
    if seal:
        names.add(seal)
    need({p.relative_to(out).as_posix() for p in out.rglob("*")} == names | set(HASHES),
         "foreign inventory")
    for name in names:
        file = out/name
        need(file.is_file() and not file.is_symlink() and file.resolve() == file.absolute()
             and file.stat().st_size <= (LOG_LIMIT if name.endswith(".log") else 64 << 20),
             "invalid evidence member " + name)


def validate_owner(owner):
    records, slots, cap = owner["records"], owner["slots"], owner["cap"]
    retired(records, cap)
    start, elapsed, end = owner["start"], owner["elapsed"], owner["end"]
    need(0 <= elapsed <= 680 and end == start + min(480, 980-elapsed)
         and owner["work_end"] == end-60 and owner["hard_end"] == end-30,
         "changed owner bounds")
    need(type(slots) is int and slots > 0 and type(cap) is int and cap > 0
         and all(records[x]["slots"] == slots for x in CHAIN), "setup slots")
    for label, row in records.items():
        need(type(row["slots"]) is int and start <= row["start"] < end-60
             and row["work_end"] == end-60 and row["hard_end"] == end-30
             and row["end"] <= end-30 and row["end"] <= owner["seal_start"] < end
             and row["primary"] is None, "command bounds " + label)
    for left, right in zip(CHAIN, CHAIN[1:]):
        need(records[left]["end"] <= records[right]["start"], "out-of-order setup")
    need(all(records["golden"]["end"] <= records[x]["start"] for x in HASHES), "early arm")


def retain_errors(out, dest, records, faults, first, end):
    import payload
    (dest/payload.FILE).unlink(missing_ok=True)
    safe = all(row["safe_to_release"] for row in records.values())
    receipt = dict(first=str(first), records=records, faults=faults, quarantine=not safe,
                   scratch=str(out.parent), secondary=[])
    if safe:
        for label in records:
            try:
                need(time.monotonic() < end, "log copy deadline")
                log = out/(label+".log")
                need(log.resolve() == log.absolute() and log.stat().st_size <= LOG_LIMIT, "unsafe log")
                shutil.copyfile(log, dest/log.name)
            except Exception as secondary:
                receipt["secondary"].append(str(secondary))
    (dest/"failure.json").write_text(json.dumps(receipt), encoding="utf8")


def worker(work, arm, sha, revision):
    import finite_material_source as source
    import bunt_raster_native as native
    import nw03_compiler as compiler
    inputs = snapshot(revision)
    dxc = Path(shutil.which("dxc.exe")).resolve()
    archive = work / "compiler.zip"
    if arm == "setup":
        pin = json.loads((ROOT / "tools/nw01/toolchain-sources.json").read_bytes())["dxc"]
        with urlopen(pin["url_template"].format(version="1.8.2407"), timeout=20) as r:
            archive.write_bytes(r.read(64 << 20))
        tools_check(archive, dxc)
        tools = native.toolchain(ROOT, Path(os.environ["RUNNER_TEMP"]) /
                                 "nw01-bootstrap-provenance.json", dxc, revision)
        need(inputs == snapshot(revision), "setup drift")
        (work/"out/tracked.json").write_text(json.dumps({"digest": inputs}), encoding="utf8")
        (work/"out/tools.json").write_text(json.dumps(tools), encoding="utf8")
        return
    tools_check(archive, dxc)
    tools = json.loads((work/"out/tools.json").read_bytes())
    need(str(dxc) == tools["files"]["dxc.exe"]["path"], "unbound compiler")
    helper = Path.cwd() / "nw_graph_cli.exe"
    shutil.copyfile(work/"runtime/nw_graph_cli.exe", helper)
    need(digest(helper.read_bytes()) == sha, "helper mismatch")
    record = dict(worker=arm, helper=str(helper), before=digest(helper.read_bytes()),
                  inputs_before=inputs)
    need(inputs == json.loads((work/"out/tracked.json").read_bytes())["digest"], "build changed inputs")

    def probe(name, args, **kwargs):
        need(name == "golden", "unexpected probe")
        result = subprocess.run(args, capture_output=True, text=True, check=True, **kwargs)
        record["golden"] = json.loads(result.stdout)
        return result

    with compiler._verified_nw02_executable(helper, helper.parent, expected_hash=sha, command=probe):
        if arm != "golden":
            folder = work / "out" / arm
            folder.mkdir()
            raw = adapt(arm, source.sources()[arm])
            (folder/"source.nwgraph").write_bytes(raw)
            result = evaluate(folder, arm, raw, dxc=dxc, work=work)
            (folder/"roles.json").write_text(json.dumps(result), encoding="utf8")
    tools_check(archive, dxc)
    record.update(after=digest(helper.read_bytes()), inputs_after=snapshot(revision),
                  runtime=digest((work/"runtime/nw_graph_cli.exe").read_bytes()))
    check_worker(record, arm, sha, inputs, work)
    (work/"out"/(arm+".json")).write_text(json.dumps(record), encoding="utf8")


def produce():
    import focused_native_setup as focused
    import finite_material_receipt as proof
    import runner_budget as budget
    start = time.monotonic()
    elapsed, seconds = proof.budget(os.environ.get("NW_CI_FOCUSED_STARTED_MS"), time.time())
    end = start + seconds
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR], "singleton")
    context = focused.focused_context(SELECTOR)
    owner = budget.OwnedBuilds(seconds-60, seconds-60, seconds-60, 30, hard_end=end-30)
    work = Path(tempfile.mkdtemp(dir=os.environ["RUNNER_TEMP"])).resolve()
    out = work/"out"
    out.mkdir()
    runtime = work/"runtime"
    slots = budget.hosted_build_slots()
    setup = owner.family()

    records, faults = {}, {}

    def run(label, command, family=setup, count=slots, phase="build", cwd=ROOT):
        row = dict(work_end=end-60, hard_end=end-30, slots=count, safe_to_release=False, start=time.monotonic())
        records[label] = row
        result = None
        try:
            with (out / (label + ".log")).open("xb", buffering=0) as log:
                def emit(chunk):
                    need(log.tell() + len(chunk) <= 8 << 20 and log.write(chunk) == len(chunk),
                         "bounded output exceeded")
                result = owner.call(label, family, list(map(str, command)), cwd=cwd,
                                    env=budget.child_environment(count), phase=phase, emit=emit)
        except budget.BoundedCommandFailure as exc:
            result = exc.result
            raise
        finally:
            row.update(end=time.monotonic())
            if result is not None:
                row.update(primary=asdict(result.primary) if result.primary else None, status=result.status, safe_to_release=result.safe_to_release,
                           cleanup_faults=list(result.cleanup_faults), tree_empty=result.tree_empty,
                           output_retired=result.output_retired, returncode=result.returncode)

    def invoke(arm, count, family, sha):
        private = work/arm
        private.mkdir()
        run(arm, [sys.executable, Path(__file__).resolve(), work, arm, sha,
                  context["source_sha"]], family, count, cwd=private)

    dest = ROOT/"build/pr-focused/evidence/linked-cpu"
    dest.mkdir(parents=True, exist_ok=False)
    try:
        invoke("setup", slots, setup, "-")
        run("configure", ["cmake", "--preset", "clang-cl-dev", "-B", runtime], phase="configure")
        run("build", ["cmake", "--build", runtime, "--target", "nw_graph_cli", "--parallel", slots])
        sha = digest((runtime/"nw_graph_cli.exe").read_bytes())
        invoke("golden", slots, setup, sha)
        cap = budget.hosted_build_slots()
        report = budget.run_independent_owned([
            (arm, arm, lambda count, family, arm=arm: invoke(arm, count, family, sha))
            for arm in HASHES], owner=owner, total=cap)
        for arm in report.arms:
            if arm.status != "succeeded":
                faults[arm.name] = dict(status=arm.status, error=str(arm.error),
                                        fault=asdict(arm.fault) if arm.fault else None)
        report.require_success()
        retired(records, cap)
        deadline = focused.guard.Deadline(end, "CPU seal")
        receipt = dict(helper=sha, slots=slots, cap=cap, work=str(work), records=records,
                       start=start, elapsed=elapsed, end=end, work_end=end-60, hard_end=end-30,
                       seal_start=time.monotonic())
        validate_owner(receipt)
        need(digest((runtime/"nw_graph_cli.exe").read_bytes()) == sha, "helper drift")
        (out/"owner.json").write_text(json.dumps(receipt), encoding="utf8")
        inventory(out)
        deadline.call("retired output", shutil.copytree, out, dest, dirs_exist_ok=True)
        focused.seal(dest, ROLE, context, deadline)
        deadline.call("scratch removal", shutil.rmtree, work)


    except BaseException as first:
        try:
            retain_errors(out, dest, records, faults, first, end)
        except Exception as secondary:
            first.add_note("failure receipt: " + str(secondary))
        raise


def retired(records, cap):
    need(set(records) == {"setup", "configure", "build", "golden", "A", "B"},
         "incomplete command inventory")
    for record in records.values():
        need(record["status"] == "succeeded" and record["returncode"] == 0
             and record["safe_to_release"] is True and record["tree_empty"] is True
             and record["output_retired"] is True and record["cleanup_faults"] == []
             and record["start"] <= record["end"], "unconfirmed retirement")
    a, b = records["A"], records["B"]
    parallel = max(a["start"], b["start"]) < min(a["end"], b["end"])
    need(min(a["slots"], b["slots"]) >= 1 and max(a["slots"], b["slots"]) <= cap
         and (not parallel or a["slots"] + b["slots"] <= cap), "CPU budget exceeded")


def receive(args):
    import finite_material_native as native
    import focused_native_setup as focused
    import finite_material_source as source
    out = args.evidence.resolve()
    receipt = focused.read(args.receipt)
    need(receipt["requested"] == receipt["collected"] == [SELECTOR], "foreign selector")
    focused.receive(out, args.receipt, ROLE, SELECTOR, args.expected)
    need(digest(args.archive.read_bytes()) == native.ARCHIVE_SHA256, "Linux archive")
    owner = focused.read(out/"owner.json")
    validate_owner(owner)
    import payload
    inventory(out, payload.FILE)
    inputs = snapshot(args.expected["source_sha"])
    need(focused.read(out/"tracked.json") == {"digest": inputs}, "tracked inputs changed")
    for label in ("golden", *HASHES):
        check_worker(focused.read(out/(label+".json")), label, owner["helper"], inputs, owner["work"])
    verified = {}
    tools = focused.read(out/"tools.json")
    rules = ROOT/"tools/nw01/tool-version-identities.json"
    banner = focused.read(rules)["dxc"]["1.8.2407"]["reported_banner"]
    need(tools["identity_rules_sha256"] == digest(rules.read_bytes()) and
         tools["dxc_banner"] == banner + " (416fab6b5); dxil.dll: 1.8(101.8.2407.12)", "compiler banner")
    files = tools["files"]
    compiler_path = PureWindowsPath(files["dxc.exe"]["path"])
    need(compiler_path.is_absolute(), "unbound DXC")
    for name, sha in tools_check(args.windows_archive).items():
        need(files[name]["sha256"] == sha and files[name]["path"] == str(compiler_path.with_name(name)),
             "unbound tool " + name)
    with native.authenticated_helper(args, args.scratch), native.shared_replay_archive(
            args.scratch/"archive.tar.gz", owned_group=True), native.SolidSurfaceReplay(
                archive=args.archive, expires=args.cutoff) as replay:
        for arm, original in source.sources().items():
            folder = out/arm
            actual = evaluate(folder, arm, adapt(arm, original), replay=replay, work=owner["work"])
            verified[arm] = actual
            need(actual == focused.read(folder/"roles.json"), "replay differs")
    focused.receive(out, args.receipt, ROLE, SELECTOR, args.expected)
    need(snapshot(args.expected["source_sha"]) == inputs, "receiver drift")
    result = dict(status="passed", identity=args.expected, helper=args.receipt_sha256,
                  windows_helper=owner["helper"], inputs=inputs, arms=verified,
                  manifest=digest((out/payload.FILE).read_bytes()), linux_archive=native.ARCHIVE_SHA256)
    (args.scratch/"verified.json").write_text(json.dumps(result), encoding="utf8")


def linux_main():
    import argparse
    import finite_material_native as native
    from linux_owned import Command, LinuxOwner
    need(sys.platform == "linux", "Linux receiver required")
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["receive", "_receive"])
    parser.add_argument("--result", type=Path)
    parser.add_argument("--scratch", type=Path)
    parser.add_argument("--cutoff", type=float)
    fields = ("evidence", "receipt", "archive", "helper", "helper_receipt", "windows_archive")
    for field in fields:
        parser.add_argument(field, type=Path)
    parser.add_argument("receipt_sha256")
    parser.add_argument("expected", type=json.loads)
    args = parser.parse_args()
    need(set(args.expected) == {"repository", "run_id", "run_attempt", "source_sha", "head_sha",
         "base_sha", "pr_number", "source_ref"} and args.expected["run_attempt"] == "1"
         and args.expected["source_sha"] == args.expected["head_sha"], "full original attempt required")
    if args.mode == "_receive":
        import resource
        os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
        resource.setrlimit(resource.RLIMIT_AS, (4 << 30,) * 2)
        receive(args)
        return
    need(args.result is not None and not args.result.resolve().is_relative_to(args.evidence.resolve()), "external --result required")
    scratch = Path(tempfile.mkdtemp(prefix="linked-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT), "external scratch required")
    owner = LinuxOwner(180, 30)
    argv = [sys.executable, "-B", str(Path(__file__).resolve()), "_receive", "--scratch",
            str(scratch), "--cutoff", str(owner.work_end),
            *(str(getattr(args, field).absolute()) for field in fields),
            args.receipt_sha256, json.dumps(args.expected)]
    owner.run([Command("linked-verify", argv, scratch, native.environment(scratch, 1), 180)], workers=1)
    with args.result.open("xb") as target:
        target.write((scratch/"verified.json").read_bytes())
    shutil.rmtree(scratch)
    print("verified eight linked shader slots")


if __name__ == "__main__":
    if sys.argv[1] in ("receive", "_receive"):
        linux_main()
    else:
        worker(Path(sys.argv[1]), *sys.argv[2:])
