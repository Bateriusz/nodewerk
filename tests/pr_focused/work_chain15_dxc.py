"""Disposable, CPU-only M3 Work shader compilation witness. Never a required test."""
from dataclasses import asdict
from datetime import datetime
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from threading import Lock, Thread
import time
from unittest.mock import Mock, patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci"), str(ROOT / "tests"), str(ROOT)]
SELECTOR = "tests/pr_focused/work_chain15_dxc.py::test_two_neutral_work_arms_with_pinned_dxc"
ROLE = "nw42-packed15-work-compile.v1"
REPOSITORY, PR, BRANCH = "Bateriusz/nodewerk", 326, "refs/heads/dot/nw42-work-chain15"
WORKFLOW = ".github/workflows/pr-focused-tests.yml"
REVIEW_BASE = "bcd5931ebe51964e47a029c6d3a75b6a3017d785"
STOCK_PATHS = (WORKFLOW, ".github/actions/windows-build/action.yml",
               "tools/ci/development.py", "ci/focused-workloads.v1.json",
               "tools/ci/runner_budget.py", "tools/ci/bounded_build.py",
               "tools/ci/bunt_raster_native.py", "tools/ci/windows_provision.py",
               "benchmarks/toolchain-manifest.v1.json", "tools/nw01/bootstrap-windows.ps1",
               "tools/nw01/Nw01.Windows.psm1", "tools/nw01/enter-build-env.ps1",
               "tools/nw01/doctor.ps1", "tools/nw01/toolchain-sources.json",
               "tools/nw01/tool-version-identities.json")
ENTRY = "RetainedImageWorkCS"
TARGET = "cs_6_0"
FLAGS = ("-T", TARGET, "-E", ENTRY, "-HV", "2021", "-O2", "-Qstrip_reflect", "-Qstrip_debug")
TOOLS = ("dxc.exe", "dxcompiler.dll", "dxil.dll")
ARM = {"small": (4, 3, 4), "max": (1024, 17, 12)}
DONOR = ROOT / "fixtures/graphs/channels15/neutral-static-lit.nwgraph"
SOURCE_PATHS = (SELECTOR.split("::")[0], DONOR.relative_to(ROOT).as_posix(),
                "tests/test_nw06_work_chain15.py", "tests/test_nw06_ramp15.py",
                "tools/nw03_compiler.py", "tools/nw06_work_chain15.py", "tools/nw06_ramp15.py",
                "tools/nw06_static_retained.py", "tools/nw06_retained.py",
                "tools/nw06_multipart_images.py", "tools/offline_shader_pack.py")
HLSL_LIMIT, DXIL_LIMIT, ARCHIVE_LIMIT = 256 << 10, 8 << 20, 64 << 20
LOG_TAIL = 2048
HEX = re.compile(r"[a-f0-9]{64}")
SHA = re.compile(r"[a-f0-9]{40}")
NUMBER = re.compile(r"[1-9][0-9]*")
READ_CHUNK, LINE_LIMIT, BANNER_LIMIT = 4096, 4096, 512


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def member(path, limit):
    need(path.is_file() and not path.is_symlink() and
         0 < path.stat().st_size <= limit, f"invalid size or path for {path.name}")
    return path


def file_hash(path, limit):
    with member(path, limit).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def json_bytes(doc):
    return (json.dumps(doc, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def store_json(path, value):
    scratch = path.with_suffix(".pending")
    with scratch.open("xb") as stream:
        stream.write(json_bytes(value))
    os.replace(scratch, path)


def load_json(path, limit, *, encoding="utf-8"):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            need(key not in result, f"ambiguous member in {path.name}")
            result[key] = value
        return result

    with member(path, limit).open("r", encoding=encoding) as stream:
        answer = json.load(stream, object_pairs_hook=unique)
    need(type(answer) is dict, f"expected object in {path.name}")
    return answer


def check_arm_shader(role, limit=HLSL_LIMIT):
    from nw06_retained_layout import V3_IMAGE_ROOT, V3_INIT

    shader = role.generated
    actual = (role.shader_id, role.root_signature_id, shader.entry_point, shader.target,
              shader.family, tuple(shader.thread_group))
    need(actual == (100, V3_IMAGE_ROOT, ENTRY, TARGET, V3_INIT, (64, 1, 1)),
         "not the stock RDL3 INIT Work role")
    raw = shader.hlsl.encode("utf-8")
    need(0 < len(raw) <= limit and b"\r" not in raw and shader.hlsl_sha256 == digest(raw),
         "generated Work HLSL exceeds its extent or disagrees with role identity")
    return shader, raw


def arm_graph(arm):
    from test_nw06_work_chain15 import graph, max_rows

    need(arm in ARM, "unknown Work arm")
    return graph() if arm == "small" else graph(tuple(max_rows()), width=1024, height=1024,
                                                origin_q15=-8192, step_x_q15=48, step_y_q15=24)


def prepare_work(arm):
    import nw03_compiler as compiler
    import nw06_retained as retained
    from nw06_work_chain15 import Chain
    from nw06_retained_layout import V3_TABLE_TYPE

    graph = arm_graph(arm)
    document, diagnostics = compiler.parse_graph_text(graph)
    need(document is not None and not diagnostics, "neutral Work source admission failed")
    scene = retained.read(document)
    size, fcount, dispatches = ARM[arm]
    need(scene.version == 3 and (scene.width, scene.height) == (96, 96) and
         isinstance(scene.image, Chain) and len(scene.image.filters) == fcount and
         (scene.image.ramp.width, scene.image.ramp.height) == (size, size),
         "fixture does not match the reviewed neutral topology and extent")
    leaf = retained.lower_program(document)
    roles = tuple(role for role in leaf.shaders if role.generated.entry_point.startswith("RetainedImage"))
    names = (ENTRY, "RetainedImageStore15CS") + ("RetainedImageMip15CS",) * (dispatches - 2)
    need(tuple(x.generated.entry_point for x in roles) == names and
         any(x.type == V3_TABLE_TYPE for x in leaf.parameters),
         "ordinary RDL3 lowering did not retain the exact image stage sequence")
    init = [tuple(x.value for x in step.operands) for step in leaf.initialization
            if step.opcode == "init.dispatch" and step.operands[-1].value == roles[0].shader_id]
    need(init == [((size*size + 63)//64, 1, 1, 100)], "work did not bind the exact RDL3 INIT dispatch")
    shader, raw = check_arm_shader(roles[0])
    return shader, raw, {"arm": arm, "graph_sha256": digest(graph.encode()),
                         "donor_sha256": file_hash(DONOR, HLSL_LIMIT), "hlsl_sha256": shader.hlsl_sha256,
                         "hlsl_bytes": len(raw), "extent": size, "stages": dispatches,
                         "shader_id": roles[0].shader_id, "root_signature_id": roles[0].root_signature_id,
                         "group": list(shader.thread_group), "specialization_key": shader.specialization_key,
                         "entry": ENTRY, "target": TARGET}


def archive_custody(path, pin, hashes):
    # A path is not a custody identity: a second open could see a different
    # archive. Pin and inspect the same bounded immutable byte snapshot.
    with member(path, ARCHIVE_LIMIT).open("rb") as stream:
        snapshot = stream.read(ARCHIVE_LIMIT + 1)
    need(type(pin) is str and HEX.fullmatch(pin) and 0 < len(snapshot) <= ARCHIVE_LIMIT and digest(snapshot) == pin,
         "stock bootstrap DXC archive does not match the reviewed pin")
    wanted = {f"bin/x64/{n}": n for n in TOOLS}
    seen = set()
    with ZipFile(BytesIO(snapshot)) as archive:
        need(len(archive.infolist()) <= 1024, "DXC archive has too many members")
        for info in archive.infolist():
            label = wanted.get(info.filename.replace("\\", "/").casefold())
            if label is None:
                continue
            need(label not in seen and not stat.S_ISLNK(info.external_attr >> 16) and
                 0 < info.file_size <= ARCHIVE_LIMIT and not info.is_dir(), "ambiguous DXC archive member")
            with archive.open(info) as raw:
                need(hashlib.file_digest(raw, "sha256").hexdigest() == hashes.get(label),
                     f"active {label} differs from pinned archive")
            seen.add(label)
    need(seen == set(TOOLS), "missing x64 DXC/DLL distribution members")


def guard_windows():
    need(sys.platform == "win32" and os.environ.get("GITHUB_ACTIONS") == "true" and
         os.environ.get("GITHUB_JOB") == "focused-tests" and
         os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch",
         "exact authenticated Windows Focused route required")



def admitted_context(identity, event, env, workspace, git, workload):
    source, base, tree = (identity.get(k) for k in ("source_sha", "base_sha", "tree"))
    need(all(type(v) is str and SHA.fullmatch(v) for v in (source, base, tree)) and
         identity.get("role") == "focused-tests" and identity.get("event") == "workflow_dispatch" and
         identity.get("repository") == REPOSITORY == env.get("GITHUB_REPOSITORY") and
         type(identity.get("pr_number")) is int and identity["pr_number"] == PR and
         identity.get("source_ref") == BRANCH == env.get("GITHUB_REF") and
         source == identity.get("head_sha") == env.get("GITHUB_SHA") == env.get("GITHUB_WORKFLOW_SHA") and
         env.get("GITHUB_WORKFLOW_REF") == f"{REPOSITORY}/{WORKFLOW}@{BRANCH}" and
         all(type(identity.get(k)) is str and NUMBER.fullmatch(identity[k]) and
             identity[k] == env.get(v) for k, v in
             (("run_id", "GITHUB_RUN_ID"), ("run_attempt", "GITHUB_RUN_ATTEMPT"))) and
         Path(env["GITHUB_WORKSPACE"]).resolve(strict=True) == workspace,
         "foreign Focused repository, PR, ref, workflow, source or attempt")
    inputs = event.get("inputs")
    expected = {"pr": str(PR), "source": source, "runner": "windows"}
    need(type(inputs) is dict and set(inputs) == {*expected, "tests"} and
         all(inputs[k] == v for k, v in expected.items()) and
         inputs["tests"] == env.get("FOCUSED_TESTS_JSON") and json.loads(inputs["tests"]) == [SELECTOR] and
         workload == "native-serial", "foreign Focused dispatch or non-singleton selector")
    # Full stock checkout fetches refs/remotes/origin/main. Abort if main moved
    # after authorization, or if the reviewed candidate has not carried it.
    need(base == REVIEW_BASE, "not the exact reviewed main base")
    need(git("rev-parse", "refs/remotes/origin/main") == base and
         git("merge-base", source, base) == base and git("rev-parse", "HEAD^{tree}") == tree,
         "reviewed base moved or is absent from the source checkout")
    for path in STOCK_PATHS:
        need(git("rev-parse", f"{source}:{path}") == git("rev-parse", f"{base}:{path}"),
             f"not the stock workflow/tool custody input: {path}")
    return identity


def context():
    import development

    guard_windows()
    identity = development.context()
    git = lambda *args: development.git(ROOT, *args)
    selectors = development.selectors(os.environ["FOCUSED_TESTS_JSON"])
    workload = development.focused_workload(ROOT, identity, selectors, "windows")
    event = load_json(Path(os.environ["GITHUB_EVENT_PATH"]), 1 << 20)
    return admitted_context(identity, event, os.environ, ROOT, git, workload)


def source_blobs(source):
    import development

    paths = (*SOURCE_PATHS, *STOCK_PATHS)
    members = {}
    for entry in development.git(ROOT, "ls-tree", source, "--", *paths).splitlines():
        metadata, name = entry.split("\t", 1)
        mode, kind, oid = metadata.split()
        need(mode == "100644" and kind == "blob" and name not in members and SHA.fullmatch(oid),
             "untracked/nonregular Focused source input")
        members[name] = oid
    need(set(members) == set(paths), "selector or emitter input not tracked at the authenticated head")
    return members


def ordinary_executable():
    active = shutil.which("dxc.exe")
    need(active is not None, "stock Windows DXC unavailable")
    path = Path(active)
    need(path.is_absolute() and not path.is_symlink() and path.name.casefold() == "dxc.exe" and
         path.is_file(), "not the stock Windows DXC executable")
    return path.resolve(strict=True)


def stock_custody(workspace, temp, identity, env, executable):
    start_ms = env.get("NW_CI_FOCUSED_STARTED_MS")
    clip_deadline(start_ms, time.time(), time.monotonic())
    cache = temp / "nw01-download-cache"
    need(not cache.is_symlink() and not cache.is_junction() and
         Path(env["NW01_DOWNLOAD_CACHE"]).resolve(strict=True) == cache, "unexpected stock archive cache")
    archive = cache / "DXC.zip"
    need(archive.is_file(), "stock pinned DXC archive unavailable; an exact preinstalled banner is insufficient")
    bootstrap = temp / "nw01-bootstrap-provenance.json"
    provenance = load_json(bootstrap, 65536, encoding="utf-8-sig")
    tool = provenance["tools"]["DXC"]
    declared = Path(tool["executable"])
    observed = datetime.fromisoformat(provenance["generated_at_utc"])
    need(provenance.get("schema_version") == "1" and provenance.get("source_commit") == identity["source_sha"] and
         observed.tzinfo is not None and int(start_ms) / 1000 <= observed.timestamp() <= time.time() and
         tool["expected_version"] == "1.8.2407" and declared.is_absolute() and
         not declared.is_symlink() and declared.resolve(strict=True) == executable,
         "foreign or stale stock bootstrap receipt or inactive DXC")
    pins = load_json(workspace / "tools/nw01/toolchain-sources.json", 65536)
    rules = workspace / "tools/nw01/tool-version-identities.json"
    versions = load_json(rules, 65536)
    pin = pins["dxc"]["sha256"]
    hashes = tool_hashes(executable)
    archive_custody(archive, pin, hashes)
    return {"focused_started_ms": start_ms, "bootstrap_sha256": file_hash(bootstrap, 65536), "archive_sha256": pin,
            "bootstrap_source": tool["source"], "executable": str(executable), "tool_hashes": hashes,
            "identity_rules_sha256": file_hash(rules, 65536),
            "dxc_banner": versions["dxc"]["1.8.2407"]["reported_banner"] +
                          " (416fab6b5); dxil.dll: 1.8(101.8.2407.12)"}


def active_custody(identity):
    return stock_custody(ROOT, Path(os.environ["RUNNER_TEMP"]).resolve(strict=True),
                         identity, os.environ, ordinary_executable())


def private_prefix(identity):
    return f"work15-{identity['run_id']}-{identity['run_attempt']}-"


def request_binding(folder, arm, identity, members, custody):
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    need(folder.name == arm and folder.parent.parent == temp and
         folder.parent.name.startswith(private_prefix(identity)) and
         not folder.is_symlink() and not folder.is_junction() and
         not folder.parent.is_symlink() and not folder.parent.is_junction() and
         folder.resolve(strict=True) == folder,
         "compile arm scratch is not private to this attempt")
    expected = {"arm": arm, "identity": identity, "source_blobs": members, "toolchain": custody}
    need(load_json(folder / "request.json", 32768) == expected,
         "foreign arm request, checked source, attempt, base, or stock tool custody")
    return expected

def clip_deadline(start_ms, wall_now, clock_now):
    need(type(start_ms) is str and bool(re.fullmatch(r"[0-9]{13}", start_ms)), "missing authenticated Focused start")
    elapsed = wall_now - int(start_ms) / 1000
    # Root job is 20m. Keep 3m upload plus 30s for evidence verification/finalization.
    need(0 <= elapsed < 990, "Focused job budget not available")
    return clock_now + 990 - elapsed


def sanitize(value, roots):
    for path in roots:
        text = str(path)
        if text:
            value = re.sub(re.escape(text), "<private>", value, flags=re.IGNORECASE)
            value = re.sub(re.escape(text.replace("\\","/")), "<private>", value, flags=re.IGNORECASE)
    return "".join(c if c.isprintable() or c in "\n\t" else "?" for c in value)[-LOG_TAIL:]


def guard_process(argv, cwd, folder, executable, call_count):
    expected = ([str(executable), "--version"] if call_count == 0 else
                [str(executable), *FLAGS, "-Fo", "work.dxil", "work.hlsl"])
    need(call_count in (0,1) and argv == expected and
         (cwd is None if call_count == 0 else Path(cwd).resolve() == folder),
         "ordinary compile emitted an unexpected command")
    return expected[1:]


def tool_hashes(executable):
    return {name: file_hash(executable.with_name(name), ARCHIVE_LIMIT) for name in TOOLS}



class FullBanner:
    """One exact bounded version line, not a match against a diagnostic tail."""

    def __init__(self):
        self.buffers = {lane: b"" for lane in ("stdout", "stderr")}
        self.counts = {lane: 0 for lane in self.buffers}

    def feed(self, lane, raw):
        # The two pipes have independent pump threads. Each writes only its
        # own lane; admission reads after both pipes have retired.
        self.counts[lane] += len(raw)
        available = BANNER_LIMIT - len(self.buffers[lane])
        self.buffers[lane] += raw[:available]

    def summary(self):
        return {"bytes": dict(self.counts),
                "truncated": any(self.counts[k] != len(v) for k, v in self.buffers.items())}

    def require(self, expected):
        need(not self.summary()["truncated"], "truncated pinned DXC version output before compile")
        stdout, stderr = self.buffers["stdout"], self.buffers["stderr"]
        line = expected.encode("ascii")
        lines = (line, line+b"\n", line+b"\r\n")
        need((stdout in lines and not stderr) or (stderr in lines and not stdout),
             "unexpected complete pinned DXC/validator banner before compile")
        return stdout.decode("ascii"), stderr.decode("ascii")


def parent_version_probe(owner, name, args, cwd, timeout, expected, evidence):
    from types import SimpleNamespace

    intake = FullBanner()
    try:
        result = owner.call("toolchain/" + name, owner.family(), args, cwd=cwd,
                            env=child_env(1), phase="source", timeout=timeout,
                            emit=lambda raw: intake.feed("stdout", raw),
                            emit_stderr=lambda raw: intake.feed("stderr", raw))
        evidence["code"] = result.returncode
        need(result.safe_to_release, "unconfirmed parent toolchain probe retirement")
        need(result.returncode == 0, f"parent pinned DXC version probe exited {result.returncode} before compile")
        stdout, stderr = intake.require(expected)
        need(result.tail == stdout.encode("ascii") and result.stderr_tail == stderr.encode("ascii"),
             "parent version pipe retirement did not bind the full output")
        return SimpleNamespace(returncode=result.returncode, stdout=stdout, stderr=stderr)
    finally:
        evidence["full_capture"] = intake.summary()

class LiveTail:
    """Bound memory and file size independently of process output volume."""

    def __init__(self, path, roots):
        self.path, self.roots = path, roots
        self.partial = b""
        self.text = ""
        self.dropping = False
        self.discarded = 0

    def snapshot(self):
        store_json(self.path, {"text": self.text, "overlong_lines": self.discarded})

    def consume(self, chunk):
        need(len(chunk) <= READ_CHUNK, "unbounded log read")
        parts = chunk.split(b"\n")
        for index, part in enumerate(parts):
            if not self.dropping:
                if len(self.partial) + len(part) > LINE_LIMIT:
                    self.dropping = True
                    self.partial = b""
                    self.discarded += 1
                else:
                    self.partial += part
            if index != len(parts)-1:
                self.line(terminated=True)
        self.snapshot()

    def line(self, *, terminated=False):
        if not self.dropping:
            # Redact a complete line before applying the aggregate tail cap.
            # An overlong partial line never reaches an evidence file.
            line = sanitize(self.partial.rstrip(b"\r").decode("utf-8", errors="replace"), self.roots)
            self.text = (self.text + line + ("\n" if terminated else ""))[-LOG_TAIL:]
        self.partial = b""
        self.dropping = False

    def close(self):
        self.line()
        self.snapshot()


def run_live(argv, *, cwd, folder, phase, roots):
    # No capture_output/communicate buffer. The already-admitted arm worker
    # owns this ordinary descendant, inherits the outer Windows Job Object,
    # and never detaches it or asks it to break away.
    tails = {k: LiveTail(folder / f"{phase}-{k}.json", roots) for k in ("stdout", "stderr")}
    for lane in tails.values():
        lane.snapshot()
    errors = []
    banner = FullBanner() if phase == "dxc-version" else None

    def drain(stream, lane, capture):
        try:
            while chunk := stream.read1(READ_CHUNK):
                if banner is not None:
                    banner.feed(lane, chunk)
                capture.consume(chunk)
            capture.close()
        except Exception as exc:
            errors.append(exc)
        finally:
            stream.close()

    with subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        threads = [Thread(target=drain, args=(getattr(proc, k), k, lane)) for k, lane in tails.items()]
        for thread in threads:
            thread.start()
        code = proc.wait()
        for thread in threads:
            thread.join()
    if errors:
        raise RuntimeError("live compiler log sink failed") from errors[0]
    result = subprocess.CompletedProcess(argv, code, stdout=tails["stdout"].text, stderr=tails["stderr"].text)
    if banner is not None:
        result.banner_capture = banner
    return result


def require_arm_probe(result, expected):
    need(result.returncode == 0, f"pinned DXC version probe exited {result.returncode} before compile")
    intake = getattr(result, "banner_capture", None)
    need(isinstance(intake, FullBanner), "missing full per-arm version capture")
    return intake.require(expected)


class ObservedCommands:
    def __init__(self, folder, custody, facts, roots, runner=run_live):
        self.folder, self.custody, self.facts, self.roots = folder, custody, facts, roots
        self.executable = Path(custody["executable"])
        self.runner, self.calls = runner, []
        self.phase_path = folder / "first-command.json"

    def __call__(self, argv, *, cwd=None, capture_output=False, text=False, check=False):
        need(capture_output is True and text is True and check is False,
             "ordinary compile emitted unsupported subprocess options")
        index = len(self.calls)
        command = guard_process(argv, cwd, self.folder, self.executable, index)
        phase = "dxc-version" if index == 0 else "dxc-compile"
        record = {"phase": phase, "argv": ["dxc.exe", *command], "input": self.facts}
        if index:
            require_arm_probe(self.calls[0]["result"], self.custody["dxc_banner"])
        store_json(self.phase_path, record)
        result = self.runner(argv, cwd=cwd, folder=self.folder, phase=phase, roots=self.roots)
        record.update(code=result.returncode, stdout=result.stdout, stderr=result.stderr)
        if not index and getattr(result, "banner_capture", None) is not None:
            record["full_capture"] = result.banner_capture.summary()
        store_json(self.phase_path, record)
        self.calls.append({"receipt": record, "result": result})
        if not index:
            # The stock parser tolerates a nonzero exit if it can match a
            # version token. Admit only complete raw output and a zero exit
            # before it returns control to the ordinary compile path.
            result.stdout, result.stderr = require_arm_probe(result, self.custody["dxc_banner"])
            record.update(stdout=result.stdout, stderr=result.stderr)
            store_json(self.phase_path, record)
        elif result.returncode == 0:
            try:
                member(self.folder / "work.dxil", DXIL_LIMIT)
            except ValueError as exc:
                record.update(phase="dxc-output-limit", detail=str(exc))
                store_json(self.phase_path, record)
                raise
        return result


def worker(arm):
    import nw03_compiler as compiler

    folder = Path.cwd()
    start = time.monotonic()
    identity = context()
    members = source_blobs(identity["source_sha"])
    custody = active_custody(identity)
    request = request_binding(folder, arm, identity, members, custody)
    phase_path = folder / "first-command.json"
    store_json(phase_path, {"phase": "ordinary-retained-source"})
    shader, raw, facts = prepare_work(arm)
    store_json(phase_path, {"phase": "ordinary-retained-source", "identity": facts})
    executable = Path(custody["executable"])
    observer = ObservedCommands(folder, custody, facts,
                                 (folder, ROOT, executable.parent, os.environ.get("USERPROFILE", "")))
    with patch.object(compiler.subprocess, "run", observer):
        output = compiler.compile_generated_shader(shader, folder / "work.dxil",
                    dxc_executable=str(executable), optimization="O2",
                    allow_unpinned_dxc=False, allow_test_payloads=False)
    calls = [row["receipt"] for row in observer.calls]
    need(len(calls) == 2 and calls[0]["code"] == calls[1]["code"] == 0 and
         tuple(output["dxc_flags"]) == FLAGS and not output["is_test_container"] and
         output["validation"].get("shader_model") == TARGET and
         output["hlsl_sha256"] == digest(raw), "missing signed exact Work compile")
    staged = member(folder / "work.hlsl", HLSL_LIMIT * 2).read_bytes()
    need(staged == shader.hlsl.replace("\n", os.linesep).encode(), "staged Work changed before DXC")
    blob = output["blob"]
    need(0 < len(blob) <= DXIL_LIMIT and file_hash(folder / "work.dxil", DXIL_LIMIT) == digest(blob),
         "compiled blob exceeds bounds or does not bind to accepted container")
    store_json(folder / "work-result.json", {**facts, "request_sha256": digest(json_bytes(request)),
               "staged_hlsl_sha256": digest(staged), "staged_hlsl_bytes": len(staged),
               "dxil_sha256": digest(blob), "dxil_bytes": len(blob), "flags": list(FLAGS),
               "validation": "stock signed SM6.0 container accepted",
               "version_probe": calls[0], "command": calls[1],
               "worker_elapsed_seconds": round(time.monotonic()-start,3)})


def verify_result(folder, arm, request):
    receipt = load_json(folder / "work-result.json", 16384)
    size, _, stages = ARM[arm]
    need(receipt.get("arm") == arm and receipt.get("request_sha256") == digest(json_bytes(request)) and
         (receipt.get("extent"), receipt.get("stages")) == (size, stages) and
         receipt.get("graph_sha256") == digest(arm_graph(arm).encode()) and
         receipt.get("donor_sha256") == file_hash(DONOR, HLSL_LIMIT),
         "arm receipt differs from the admitted attempt, graph and source")
    hlsl = member(folder / "work.hlsl", 2*HLSL_LIMIT).read_bytes()
    need(digest(hlsl) == receipt.get("staged_hlsl_sha256") and len(hlsl) == receipt.get("staged_hlsl_bytes") and
         digest(hlsl.replace(b"\r\n",b"\n")) == receipt.get("hlsl_sha256") and
         0 < len(hlsl.replace(b"\r\n",b"\n")) == receipt.get("hlsl_bytes") <= HLSL_LIMIT,
         "unstaged or changed HLSL evidence")
    dxil = member(folder / "work.dxil", DXIL_LIMIT)
    need(receipt.get("dxil_sha256") == file_hash(dxil,DXIL_LIMIT) and receipt.get("dxil_bytes") == dxil.stat().st_size
         and receipt.get("flags") == list(FLAGS) and receipt.get("entry") == ENTRY and receipt.get("target") == TARGET
         and receipt.get("validation") == "stock signed SM6.0 container accepted" and
         receipt.get("command",{}).get("code") == 0, "missing or changed validated DXIL evidence")
    version = receipt["version_probe"]
    version_result = subprocess.CompletedProcess([], version["code"], version["stdout"], version["stderr"])
    version_result.banner_capture = FullBanner()
    for lane in ("stdout", "stderr"):
        version_result.banner_capture.feed(lane, version[lane].encode("ascii"))
    need(version.get("full_capture") == version_result.banner_capture.summary(),
         "per-arm receipt does not bind the complete version capture")
    require_arm_probe(version_result, request["toolchain"]["dxc_banner"])
    return receipt


def retain_first_command(folder):
    stage = load_json(folder / "first-command.json", 16384)
    phase = stage["phase"]
    if phase == "dxc-output-limit":
        phase = "dxc-compile"
    if phase in ("dxc-version", "dxc-compile"):
        stage["live_tail"] = {}
        for lane in ("stdout", "stderr"):
            p = folder / f"{phase}-{lane}.json"
            if p.is_file():
                stage["live_tail"][lane] = load_json(p, 16384)
    return stage


class RetirementGate:
    def __init__(self):
        self.lock = Lock()
        self.unknown = None

    def admit(self, arm):
        with self.lock:
            need(self.unknown is None, f"{arm} not admitted after unconfirmed retirement of {self.unknown}")

    def retire(self, arm, result):
        if result is None or not result.safe_to_release:
            with self.lock:
                if self.unknown is None:
                    self.unknown = arm
            return False
        return True

    def releasable(self):
        with self.lock:
            return self.unknown is None


def run_arms(base, request_for, owner, total, stages, gate, roots, needs_time, run_batch):
    def task(arm):
        def run(slots, family):
            # The callback can be invoked after the common scheduler releases
            # a slot. Admit only if this proof still owns all retired capacity.
            try:
                gate.admit(arm)
            except ValueError as exc:
                stages[arm] = {"admission": "not-admitted", "reason": str(exc)}
                raise
            folder = base / arm
            folder.mkdir()
            request = request_for(arm)
            store_json(folder / "request.json", request)
            attempt = {"allocated_slots": slots, "python_phase": "offline-compile-worker"}
            stages[arm] = attempt
            began = time.monotonic()
            result = None
            try:
                result = owner.call(arm + "/worker", family,
                             [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--work15-worker", arm],
                             cwd=folder, env=child_env(slots), phase="build",
                             emit=lambda _: None, emit_stderr=lambda _: None)
                need(result.safe_to_release, "worker returned without a confirmed retirement")
                proof = verify_result(folder, arm, request)
                need(time.monotonic() <= began + 90, "arm proof exceeded its cold-work deadline")
                needs_time(arm+"/proof")
                attempt["result"] = proof
            except BaseException as exc:
                result = getattr(exc, "result", result)
                gate.retire(arm, result)
                attempt["failure"] = sanitize(str(exc), roots)
                if (folder / "first-command.json").is_file():
                    try:
                        attempt["first_command"] = retain_first_command(folder)
                    except (OSError, ValueError) as evidence_error:
                        attempt["secondary_evidence_error"] = sanitize(str(evidence_error), roots)
                raise
            finally:
                attempt["elapsed_seconds"] = round(time.monotonic()-began, 3)
                if result is not None:
                    fault = None if result.primary is None else asdict(result.primary)
                    if fault:
                        fault["detail"] = sanitize(fault["detail"], roots)
                    attempt["retirement"] = {"code": result.returncode, "status": result.status,
                        "tree_empty": result.tree_empty, "output_retired": result.output_retired,
                        "primary": fault, "cleanup_faults": [sanitize(x, roots) for x in result.cleanup_faults],
                        "stdout": sanitize(result.tail.decode(errors="replace"), roots),
                        "stderr": sanitize(result.stderr_tail.decode(errors="replace"), roots)}
        return run
    return run_batch([(arm, arm, task(arm)) for arm in ARM], owner=owner, max_workers=2, total=total)


def child_env(slots):
    from runner_budget import child_environment
    return child_environment(slots)


def test_two_neutral_work_arms_with_pinned_dxc():
    import bunt_raster_native as stock_native
    from debris_retained_geometry import Deadline, save_failure, seal
    import runner_budget as budget

    identity = context()
    source = identity["source_sha"]
    members = source_blobs(source)
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    evidence = ROOT / "build/pr-focused/evidence"
    target = evidence / "work-chain15-dxc"
    for parent in (evidence, evidence.parent, evidence.parent.parent):
        need(not parent.is_symlink() and not parent.is_junction() and parent.resolve() == parent,
             "linked Focused evidence root")
    target.mkdir(parents=True, exist_ok=False)
    record = {"role": ROLE, "identity": identity, "selector": SELECTOR, "status": "FAILED",
              "source_blobs": members, "stages": {},
              "coverage": "offline Work compile only; no rendering, runtime, NWP/PE or hardware"}
    roots = (ROOT, temp, os.environ.get("USERPROFILE", ""))
    def needs_time(stage):
        need(time.monotonic() < owner.work_end, f"M3 work deadline: {stage}")

    def probe(name, args, *, cwd, timeout):
        proofs = record.setdefault("parent_version_probes", {})
        need(current_phase not in proofs, "repeated parent toolchain version probe")
        row = proofs[current_phase] = {}
        return parent_version_probe(owner, name, args, cwd, timeout, custody["dxc_banner"], row)

    current_phase, base = "job-budget", None
    gate = RetirementGate()
    try:
        outer_end = clip_deadline(os.environ.get("NW_CI_FOCUSED_STARTED_MS"), time.time(), time.monotonic())
        owner = budget.OwnedBuilds(210, 20, 90, 15, hard_end=outer_end)
        current_phase = "stock-archive"
        custody = active_custody(identity)
        current_phase = "stock-bootstrap"
        executable = Path(custody["executable"])
        bootstrap = temp / "nw01-bootstrap-provenance.json"
        first = stock_native.toolchain(ROOT, bootstrap, executable, source, probe=probe)
        known = {name:first["files"][name]["sha256"] for name in TOOLS}
        need((first["bootstrap_sha256"], first["identity_rules_sha256"], first["dxc_banner"], known) ==
             (custody["bootstrap_sha256"], custody["identity_rules_sha256"], custody["dxc_banner"], custody["tool_hashes"]),
             "stock banner evidence differs from the archive-bound attempt")
        needs_time(current_phase)
        record["toolchain"] = {key: value for key, value in custody.items() if key != "executable"}
        current_phase = "compile-arms"
        base = Path(tempfile.mkdtemp(prefix=private_prefix(identity), dir=temp))
        total = budget.hosted_build_slots()
        record["allocation"] = {"total_slots": total, "workers": min(total, 2)}
        def request_for(arm):
            return {"arm": arm, "identity": identity, "source_blobs": members, "toolchain": custody}
        outcome = run_arms(base, request_for, owner, total, record["stages"], gate, roots,
                           needs_time, budget.run_independent_owned)
        record["outcomes"] = {item.name: record["stages"].get(item.name, {}).get("admission", item.status)
                              for item in outcome.arms}
        faults = [asdict(item.fault) for item in outcome.arms if item.fault]
        if faults:
            first_fault = min(faults, key=lambda v: v["observed_at"])
            first_fault["detail"] = sanitize(first_fault["detail"], roots)
            record["first_arm_failure"] = first_fault
        outcome.require_success()
        need(gate.releasable(), "unconfirmed retirement cannot seal evidence")
        current_phase = "post-toolchain"
        after = stock_native.toolchain(ROOT, bootstrap, executable, source, probe=probe)
        need(after == first and context() == identity and active_custody(identity) == custody,
             "checkout or bootstrapped inputs changed across the proof")
        current_phase = "retired-scratch-cleanup"
        shutil.rmtree(base)
        base = None
        needs_time("retired proof")
        current_phase = "seal-retired-evidence"
        record["status"] = "PASSED"
        seal(target / "observation.json", record, Deadline(owner.work_end,"M3 retired proof"))
    except BaseException as exc:
        record["status"] = "FAILED"
        record["failure"] = {"phase":current_phase,"first":sanitize(str(exc),roots)}
        if "first_arm_failure" in record:
            record["failure"]["first"] = record["first_arm_failure"]
            record["failure"]["retirement_or_parent_detail"] = sanitize(str(exc), roots)
        result = getattr(exc, "result", None)
        if result is not None and "first_arm_failure" not in record:
            record["failure"]["command"] = None if result.primary is None else result.primary.command
            record["failure"]["code"] = result.returncode
            record["failure"]["stdout"] = sanitize(result.tail.decode(errors="replace"), roots)
            record["failure"]["stderr"] = sanitize(result.stderr_tail.decode(errors="replace"), roots)
            record["failure"]["cleanup_faults"] = [sanitize(x, roots) for x in result.cleanup_faults]
        if base is not None:
            if gate.releasable():
                try:
                    shutil.rmtree(base)
                except OSError as cleanup:
                    record["scratch_cleanup_error"] = sanitize(str(cleanup), roots)
            else:
                record["scratch"] = {"state": "private-quarantine", "unconfirmed_arm": gate.unknown}
        try:
            save_failure(target / "observation.json", record)
        except (OSError, ValueError) as evidence_error:
            print("M3 evidence write secondary: "+sanitize(str(evidence_error), roots), flush=True)
        raise


def test_portable_work_source_and_boundary():
    from dataclasses import replace
    import pytest
    import nw06_retained as retained
    import nw03_compiler as compiler
    import development

    assert development.selectors(json.dumps([SELECTOR])) == [SELECTOR]
    assert development.focused_workload(ROOT,{"base_sha":development.git(ROOT,"rev-parse","HEAD")},
                                       [SELECTOR],"windows") == "native-serial"
    if sys.platform != "win32":
        with pytest.raises(ValueError,match="authenticated Windows"):
            guard_windows()
    for arm, expected_bytes in (("small",20433),("max",99073)):
        shader, raw, facts = prepare_work(arm)
        assert len(raw) == facts["hlsl_bytes"] == expected_bytes
        assert shader.entry_point == ENTRY and shader.hlsl_sha256 == digest(raw)
    with pytest.raises(ValueError,match="unknown"):
        arm_graph("foreign")
    scene, diagnostics = compiler.parse_graph_text(arm_graph("small"))
    assert not diagnostics
    role, = (r for r in retained.lower_program(scene).shaders if r.generated.entry_point == ENTRY)
    with pytest.raises(ValueError,match="stock RDL3"):
        check_arm_shader(replace(role,root_signature_id=99))
    with pytest.raises(ValueError,match="HLSL exceeds"):
        check_arm_shader(role,limit=1)


def test_portable_exact_archive_binding_and_deadline(tmp_path):
    import pytest

    good = tmp_path / "synthetic.zip"
    payloads = {name:("NOT A TOOL/"+name).encode() for name in TOOLS}
    with ZipFile(good,"w") as archive:
        for name, raw in payloads.items():
            archive.writestr("bin/x64/"+name,raw)
    pin = file_hash(good,ARCHIVE_LIMIT)
    hashes = {k:digest(v) for k,v in payloads.items()}
    archive_custody(good,pin,hashes)
    with pytest.raises(ValueError,match="archive does not match"):
        archive_custody(good,"00"*32,hashes)
    with pytest.raises(ValueError,match="differs from pinned archive"):
        archive_custody(good,pin,hashes | {"dxil.dll":"00"*32})
    with ZipFile(good,"a") as archive:
        archive.writestr("BIN/X64/DXC.EXE",b"NOT A TOOL")
    with pytest.raises(ValueError,match="ambiguous"):
        archive_custody(good,file_hash(good,ARCHIVE_LIMIT),hashes)
    with pytest.raises(ValueError,match="missing authenticated"):
        clip_deadline("",1770000000,200)
    with pytest.raises(ValueError,match="budget not available"):
        clip_deadline("1770000000000",1770000991,200)
    assert clip_deadline("1770000000000",1770000060,200) == 1130
    exe = tmp_path / "dxc.exe"
    assert guard_process([str(exe),"--version"],None,tmp_path,exe,0) == ["--version"]
    with pytest.raises(ValueError,match="unexpected command"):
        guard_process([str(exe),*FLAGS,"-Fo","work.dxil","foreign.hlsl"],tmp_path,tmp_path,exe,1)
    assert sanitize(str(tmp_path)+"\\work.hlsl",(tmp_path,)) == "<private>\\work.hlsl"



def test_portable_foreign_context_request_and_no_archive(tmp_path, monkeypatch):
    import pytest
    now = str(int(time.time()*1000))
    sha, base, tree = "a"*40, REVIEW_BASE, "c"*40
    root = tmp_path / "workspace"
    root.mkdir()
    temp = tmp_path / "temp"
    temp.mkdir()
    cache = temp / "nw01-download-cache"
    cache.mkdir()
    env = {"GITHUB_REPOSITORY": REPOSITORY, "GITHUB_REF": BRANCH, "GITHUB_SHA": sha,
           "GITHUB_WORKFLOW_REF": f"{REPOSITORY}/{WORKFLOW}@{BRANCH}", "GITHUB_WORKFLOW_SHA": sha,
           "GITHUB_WORKSPACE": str(root), "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1",
           "FOCUSED_TESTS_JSON": json.dumps([SELECTOR]), "RUNNER_TEMP": str(temp),
           "NW01_DOWNLOAD_CACHE": str(cache), "NW_CI_FOCUSED_STARTED_MS": now}
    identity = {"role": "focused-tests", "event": "workflow_dispatch", "repository": REPOSITORY,
                "pr_number": PR, "source_ref": BRANCH, "source_sha": sha, "head_sha": sha,
                "base_sha": base, "tree": tree, "run_id": "123", "run_attempt": "1"}
    event = {"inputs": {"pr": str(PR), "source": sha, "runner": "windows", "tests": env["FOCUSED_TESTS_JSON"]}}

    def git(*args):
        return {("rev-parse","refs/remotes/origin/main"): base, ("merge-base",sha,base): base,
                ("rev-parse","HEAD^{tree}"): tree}.get(args, "d"*40)

    assert admitted_context(identity, event, env, root, git, "native-serial") == identity
    for field in ("repository", "pr_number", "source_ref", "head_sha", "run_id", "run_attempt"):
        with pytest.raises(ValueError, match="foreign Focused"):
            admitted_context(identity | {field: "foreign"}, event, env, root, git, "native-serial")
    with pytest.raises(ValueError, match="foreign Focused"):
        admitted_context(identity, event, env | {"GITHUB_WORKFLOW_SHA": base}, root, git, "native-serial")
    with pytest.raises(ValueError, match="non-singleton"):
        admitted_context(identity, event | {"inputs": event["inputs"] | {"runner": "ubuntu"}},
                         env, root, git, "native-serial")
    with pytest.raises(ValueError, match="exact reviewed main"):
        admitted_context(identity | {"base_sha":"db052e54387190f24882cc6f9c977aee6350acde"}, event, env, root, git, "native-serial")
    with pytest.raises(ValueError, match="moved"):
        admitted_context(identity, event, env, root,
                         lambda *args: sha if args[-1] == "refs/remotes/origin/main" else git(*args),
                         "native-serial")
    with pytest.raises(ValueError, match="moved"):
        admitted_context(identity, event, env, root,
                         lambda *args: sha if args[0] == "merge-base" else git(*args), "native-serial")
    with pytest.raises(ValueError, match="stock workflow"):
        admitted_context(identity, event, env, root,
                         lambda *args: sha if args[-1] == f"{sha}:{WORKFLOW}" else git(*args), "native-serial")
    executable = temp / "dxc.exe"
    receipts = {"tools":{"DXC":{"executable": str(executable), "source": "preinstalled-exact",
                                 "expected_version": "1.8.2407"}},
                "source_commit": sha, "schema_version": "1", "generated_at_utc": datetime.now().astimezone().isoformat()}
    bootstrap = temp / "nw01-bootstrap-provenance.json"
    store_json(bootstrap, receipts)
    with pytest.raises(ValueError, match="archive unavailable"):
        stock_custody(root, temp, identity, env, executable)
    with ZipFile(cache / "DXC.zip","w") as archive:
        for name in TOOLS:
            archive.writestr("bin/x64/" + name, ("synthetic " + name).encode())
            (temp / name).write_bytes(("synthetic " + name).encode())
    tools = root / "tools/nw01"
    tools.mkdir(parents=True)
    store_json(tools / "toolchain-sources.json", {"dxc":{"sha256": file_hash(cache / "DXC.zip", ARCHIVE_LIMIT)}})
    store_json(tools / "tool-version-identities.json", {"dxc":{"1.8.2407":{"reported_banner":"synthetic"}}})
    custody = stock_custody(root, temp, identity, env, executable)
    store_json(bootstrap, receipts | {"source_commit":base})
    with pytest.raises(ValueError, match="foreign or stale"):
        stock_custody(root, temp, identity, env, executable)
    store_json(bootstrap, receipts | {"generated_at_utc":"2020-01-01T00:00:00Z"})
    with pytest.raises(ValueError, match="foreign or stale"):
        stock_custody(root, temp, identity, env, executable)
    store_json(bootstrap, receipts)
    (temp / "dxil.dll").write_bytes(b"synthetic mismatch")
    with pytest.raises(ValueError, match="active dxil.dll differs"):
        stock_custody(root, temp, identity, env, executable)
    folder = temp / (private_prefix(identity) + "synthetic") / "small"
    folder.mkdir(parents=True)
    monkeypatch.setenv("RUNNER_TEMP",str(temp))
    members = {SELECTOR.split("::")[0]:"d"*40}
    request = {"arm":"small", "identity":identity, "source_blobs":members, "toolchain":custody}
    store_json(folder / "request.json", request)
    assert request_binding(folder, "small", identity, members, custody) == request
    for alteration in ({"identity": identity | {"run_attempt":"2"}},
                       {"identity": identity | {"base_sha":sha}},
                       {"source_blobs": {k:"e"*40 for k in members}},
                       {"toolchain": custody | {"bootstrap_sha256":"0"*64}},
                       {"toolchain": custody | {"executable": str(temp / "fake.exe")}}):
        store_json(folder / "request.json", request | alteration)
        with pytest.raises(ValueError, match="foreign arm request"):
            request_binding(folder, "small", identity, members, custody)
    # Exercise the actual worker entrance with its private request replayed
    # from another attempt. Supply only synthetic preflight inputs, not a tool.
    monkeypatch.chdir(folder)
    store_json(folder / "request.json", request | {"identity": identity | {"run_attempt":"2"}})
    with patch.dict(globals(), {"context": lambda: identity,
                                "source_blobs": lambda _: members,
                                "active_custody": lambda _: custody}), patch.dict(globals(), {"prepare_work": Mock()}):
        with pytest.raises(ValueError, match="foreign arm request"):
            worker("small")
        prepare_work.assert_not_called()


def test_portable_nonzero_version_never_starts_compile(tmp_path):
    import pytest

    banner = "Pinned synthetic test banner"
    exe = str(tmp_path / "dxc.exe")
    started = []

    def runner(argv, **kwargs):
        started.append(kwargs["phase"])
        return subprocess.CompletedProcess(argv, 29, stdout=banner, stderr="")

    commands = ObservedCommands(tmp_path, {"executable":exe,"dxc_banner":banner}, {}, (), runner=runner)
    with pytest.raises(ValueError, match="exited 29 before compile"):
        commands([exe, "--version"], capture_output=True, text=True)
    # Even if the caller incorrectly tried to continue after the raised probe,
    # no second command can start.
    with pytest.raises(ValueError, match="exited 29 before compile"):
        commands([exe, *FLAGS, "-Fo", "work.dxil", "work.hlsl"], cwd=tmp_path, capture_output=True, text=True)
    assert started == ["dxc-version"]
    # In the real ordinary caller the exception aborts before it requests the
    # second command; exercise that path without a synthetic DXIL payload.
    import nw03_compiler as compiler
    seen = []
    def checked(argv, **kw):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 29, stdout=banner, stderr="")
    commands = ObservedCommands(tmp_path, {"executable":exe,"dxc_banner":banner}, {}, (), runner=checked)
    shader, _, _ = prepare_work("small")
    with patch.object(compiler.subprocess, "run", commands):
        with pytest.raises(ValueError, match="exited 29 before compile"):
            compiler.compile_generated_shader(shader, tmp_path / "work.dxil", dxc_executable=exe)
    assert seen == [[exe, "--version"]]
    report = load_json(tmp_path / "first-command.json", 16384)
    assert report["phase"] == "dxc-version" and report["code"] == 29 and report["stdout"] == banner
    assert not (tmp_path / "work.hlsl").exists()


def test_portable_output_flood_survives_timeout(tmp_path):
    import pytest

    # A finite local Python child emits >4 MiB on each pipe then waits.
    # Its harness timeout kills the synthetic producer after observing the
    # running snapshots. There is no DXC or shader execution.
    script = """import sys,time
for stream in (sys.stdout.buffer,sys.stderr.buffer):
    stream.write((b'x'*131072+b'\\n')*33)
    stream.write((sys.argv[1] + '/marker done\\n').encode())
    stream.flush()
time.sleep(30)
"""
    capsule = """import importlib.util,sys
from pathlib import Path
spec=importlib.util.spec_from_file_location('probe',sys.argv[1])
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
p=Path(sys.argv[2])
m.run_live([sys.executable,'-I','-c',sys.argv[3],str(p)],cwd=p,folder=p,phase='dxc-compile',roots=(p,))
"""
    store_json(tmp_path / "first-command.json", {"phase":"dxc-compile","argv":["synthetic"]})
    command = [sys.executable, "-I", "-B", "-c", capsule, str(Path(__file__).resolve()), str(tmp_path), script]
    options = dict(stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if os.name == "posix":
        options["start_new_session"] = True
    else:
        pytest.skip("portable timeout surrogate requires the local POSIX process group")
    import signal

    with subprocess.Popen(command, **options) as probe:
        try:
            stop = time.monotonic() + 8
            while time.monotonic() < stop:
                tails = retain_first_command(tmp_path).get("live_tail", {})
                if len(tails) == 2 and all("marker done" in row["text"] for row in tails.values()):
                    break
                assert probe.poll() is None
                time.sleep(.025)
            assert all(row["text"] == "<private>/marker done\n" and row["overlong_lines"] == 33
                       for row in tails.values()) and len(tails) == 2
            with pytest.raises(subprocess.TimeoutExpired):
                probe.wait(timeout=.1)
        finally:
            os.killpg(probe.pid, signal.SIGKILL)
            probe.wait(timeout=2)
    assert retain_first_command(tmp_path)["live_tail"] == tails
    assert all(f.stat().st_size < 4096 for f in tmp_path.glob("*-std*.json"))


def test_portable_retirement_gate_preserves_first_failure_and_parallelism(tmp_path, monkeypatch):
    from runner_budget import OwnedBuilds, BoundedCommandFailure, run_independent_owned
    from ci.bounded_build import Fault, Result
    from threading import Barrier

    owner = OwnedBuilds(10, 2, 2, 1)
    gate, stages, issued = RetirementGate(), {}, []

    def unknown(name, family, args, **kw):
        issued.append(name)
        folder = kw["cwd"]
        store_json(folder / "first-command.json", {"phase":"dxc-compile","argv":["synthetic"]})
        store_json(folder / "dxc-compile-stdout.json", {"text":"first marker","overlong_lines":0})
        fault = family.fail(name, "timeout", "original compile timeout")
        raise BoundedCommandFailure(Result("failed", None, fault, ("unconfirmed",), False, False, b""))

    with monkeypatch.context() as mp:
        mp.setattr(owner,"call",unknown)
        failed = run_arms(tmp_path, lambda arm:{"arm":arm}, owner, 1, stages,
                          gate, (), lambda _: None, run_independent_owned)
    assert [arm.status for arm in failed.arms] == ["failed","failed"]
    assert issued == ["small/worker"] and not (tmp_path/"max").exists()
    assert stages["max"]["admission"] == "not-admitted"
    assert not gate.releasable() and gate.unknown == "small"
    assert stages["small"]["first_command"]["live_tail"]["stdout"]["text"] == "first marker"
    assert min((a.fault for a in failed.arms), key=lambda f:f.observed_at).detail == "original compile timeout"
    assert (tmp_path/"small"/"request.json").exists()

    peer = tmp_path / "parallel"
    peer.mkdir()
    gate, stages, issued = RetirementGate(), {}, []
    both = Barrier(2, timeout=3)

    def complete(name, family, args, **kw):
        issued.append(name)
        both.wait()
        return Result("succeeded", 0, None, (), True, True, b"")

    with monkeypatch.context() as mp:
        mp.setattr(owner,"call",complete)
        mp.setitem(globals(),"verify_result",lambda *a, **k: {"synthetic": True})
        healthy = run_arms(peer, lambda arm:{"arm":arm}, owner, 2, stages, gate, (),
                           lambda _:None, run_independent_owned)
    healthy.require_success()
    assert sorted(issued) == ["max/worker","small/worker"]
    assert gate.releasable() and all(row["retirement"]["tree_empty"] for row in stages.values())


def test_portable_pinned_archive_path_swap_does_not_change_bound_members(tmp_path):
    import pytest
    pinned, replacement = tmp_path / "DXC.zip", tmp_path / "replacement.zip"
    original_zip = ZipFile
    good_members = {name: ("only replacement matches " + name).encode() for name in TOOLS}
    for path, prefix in ((pinned, b"wrong pinned member/"), (replacement, b"")):
        with original_zip(path, "w") as archive:
            for name, value in good_members.items():
                archive.writestr("bin/x64/" + name, prefix + value)
    hashes = {name: digest(raw) for name, raw in good_members.items()}
    pin, replaced_pin = (file_hash(p, ARCHIVE_LIMIT) for p in (pinned, replacement))
    parsed = []

    def swap_before_members(snapshot):
        replacement.replace(pinned)
        parsed.append(True)
        return original_zip(snapshot)

    with patch.dict(globals(), {"ZipFile": swap_before_members}):
        with pytest.raises(ValueError, match="active .* differs from pinned archive"):
            archive_custody(pinned, pin, hashes)
    assert parsed == [True] and file_hash(pinned, ARCHIVE_LIMIT) == replaced_pin != pin
    archive_custody(pinned, replaced_pin, hashes)


def test_portable_zero_version_exit_rejects_correct_suffix_after_dropped_bytes(tmp_path):
    import pytest
    from types import SimpleNamespace

    expected = "Pinned synthetic complete compiler and validator banner"
    line = expected.encode("ascii") + b"\r\n"
    huge = b"x"*(LINE_LIMIT+1) + b"\n" + line

    class ProbeOwner:
        def __init__(self, stdout, stderr=b""):
            self.stdout, self.stderr = stdout, stderr

        def family(self):
            return object()

        def call(self, *args, emit, emit_stderr, **kwargs):
            for raw, deliver in ((self.stdout, emit), (self.stderr, emit_stderr)):
                for offset in range(0, len(raw), READ_CHUNK):
                    deliver(raw[offset:offset+READ_CHUNK])
            return SimpleNamespace(returncode=0, safe_to_release=True,
                                   tail=self.stdout[-LOG_TAIL:], stderr_tail=self.stderr[-LOG_TAIL:])

    proof = {}
    ok = parent_version_probe(ProbeOwner(line), "dxc-version", [], tmp_path, 2, expected, proof)
    assert ok.stdout.encode("ascii") == line and not ok.stderr
    assert proof["full_capture"] == {"bytes":{"stdout":len(line),"stderr":0},"truncated":False}
    proof = {}
    with pytest.raises(ValueError, match="truncated"):
        parent_version_probe(ProbeOwner(huge), "dxc-version", [], tmp_path, 2, expected, proof)
    assert proof == {"code": 0,"full_capture":{"bytes":{"stdout":len(huge),"stderr":0},"truncated":True}}
    for stdout, stderr in ((b" "+line,b""), (line,b"extra"), (b"\xff"+line,b""),
                           (b"\n"+line,b""), (line+b"\n",b"")):
        with pytest.raises(ValueError, match="unexpected complete"):
            parent_version_probe(ProbeOwner(stdout,stderr), "dxc-version", [], tmp_path, 2, expected, {})

    exe = str(tmp_path / "dxc.exe")
    seen = []

    def runner(argv, **kwargs):
        seen.append(kwargs["phase"])
        return run_live([sys.executable, "-I", "-B", "-c",
                         f"import sys; sys.stdout.buffer.write({huge!r})"], **kwargs)

    from nw03_compiler import compile_generated_shader
    shader, _, _ = prepare_work("small")
    observer = ObservedCommands(tmp_path, {"executable":exe,"dxc_banner":expected}, {}, (), runner=runner)
    with patch("nw03_compiler.subprocess.run", observer):
        with pytest.raises(ValueError, match="truncated"):
            compile_generated_shader(shader, tmp_path / "work.dxil", dxc_executable=exe)
    assert seen == ["dxc-version"] and not (tmp_path / "work.hlsl").exists()
    phase = retain_first_command(tmp_path)
    assert phase["phase"] == "dxc-version" and phase["code"] == 0
    assert phase["stdout"].strip() == expected and phase["full_capture"]["truncated"]
    assert phase["live_tail"]["stdout"]["overlong_lines"] == 1

if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--work15-worker" or sys.argv[2] not in ARM:
        raise SystemExit("closed internal Work compile worker; launch through the authenticated selector")
    worker(sys.argv[2])
