"""Disposable, exact-source hosted offline compile witness for M4, not integration."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import hashlib
from io import BytesIO
import json
import math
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
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / sub) for sub in ("tools", "tools/ci", "tests", ".")]
PATH = "tests/pr_focused/perlin15_dxc.py"
SELECTOR = PATH + "::test_two_neutral_fixed_row_join_arms_with_pinned_dxc"
ROLE = "nw42-perlin15-join-compile.v1"
REPOSITORY, PR, BRANCH = "Bateriusz/nodewerk", 330, "refs/heads/dot/nw42-perlin15-join"
BASE = "81ee501308e0a25c966f41a3c2db25991dc01f9e"
PRODUCT = "343ad0c2c233fc65c8458ffdcb20d835048bc2d2"
WORKFLOW = ".github/workflows/pr-focused-tests.yml"
PRODUCT_PATHS = (
    "docs/nw06-retained-images.md", "schemas/nw06-operator-contracts.schema.json",
    "schemas/nw06-operator-contracts.v1.json", "src/graph/nw_graph.cpp",
    "tests/test_nw06_perlin15.py", "tools/nw03_compiler.py", "tools/nw06_perlin15.py",
    "tools/nw06_retained_contract.py", "tools/nw06_work_chain15.py",
)
SOURCES = (
    "fixtures/graphs/channels15/neutral-static-lit.nwgraph", "tests/test_nw06_ramp15.py",
    "tests/test_nw06_work_chain15.py", "tools/nw06_ramp15.py", "tools/nw06_retained.py",
    "tools/nw06_retained_layout.py", "tools/nw06_retained_shaders.py", "tools/nw06_static_retained.py",
    "tools/nw06_raster_noise.py", "tools/nw06_multipart_images.py", "tools/offline_shader_pack.py",
    "tools/film_convex_fields.py", "tools/film_point_shadow_casters.py",
)
PINS, VERSIONS = "tools/nw01/toolchain-sources.json", "tools/nw01/tool-version-identities.json"
STOCK = (
    WORKFLOW, ".github/actions/windows-build/action.yml", "ci/focused-workloads.v1.json",
    "ci/portable-pytest-requirements.txt", "tools/ci/development.py", "tools/ci/runner_budget.py",
    "tools/ci/bounded_build.py", "tools/ci/debris_retained_geometry.py",
    "tools/ci/windows_provision.py", "tools/ci/portable_cache_key.py",
    "benchmarks/toolchain-manifest.v1.json", "tools/nw01/bootstrap-windows.ps1",
    "tools/nw01/Nw01.Windows.psm1", "tools/nw01/enter-build-env.ps1",
    "tools/nw01/doctor.ps1", PINS, VERSIONS,
)
ENTRY, TARGET = "RetainedImageWorkCS", "cs_6_0"
FLAGS = ("-T", TARGET, "-E", ENTRY, "-HV", "2021", "-O2", "-Qstrip_reflect", "-Qstrip_debug")
TOOLS = ("dxc.exe", "dxcompiler.dll", "dxil.dll")
SHA = re.compile(r"[0-9a-f]{40}")
HEX = re.compile(r"[0-9a-f]{64}")
NUMBER = re.compile(r"[1-9][0-9]*")
HLSL_LIMIT, DXIL_LIMIT, ARCHIVE_LIMIT = 256 << 10, 8 << 20, 64 << 20
WORK_SECONDS, ARM_SECONDS, RETIRE_SECONDS, UPLOAD_RESERVE = 210, 90, 15, 210
JOB_SECONDS, TAIL, BANNER_LIMIT = 1200, 2048, 512
ARCHIVE_PIN = "e2627f004f0f9424d8c71ea1314d04f38c5a5096884ae9217f1f18bd320267b5"


@dataclass(frozen=True)
class Arm:
    extent: tuple[int, int]
    filters: int
    frequency: int
    octaves: int
    stages: int
    tables: tuple[int, int, int, int]
    graph: str
    source: str
    staged: str
    source_size: int
    staged_size: int


ARMS = {
    "small": Arm((16, 8), 1, 1, 2, 5, (128, 256, 4, 513),
                 "e35c6776d8c84e8027c34393f952c48cdd5e586991bb4cca7f55e36041616176",
                 "793ca1a7a4ffcc074f70299c5ca8348d6758993b72c6ca3266ec47b8af66a55e",
                 "e35a780646be52477969ab4f0375b2dbee7f20eefa69966298b0a740d9ff29d8", 22162, 22304),
    "max": Arm((1024, 1024), 17, 0, 4, 12, (128, 256, 512, 513),
               "2fa0d7baa3141bbe6f09220b0cc82bc19be91c95171e59e08d8955cc9e84dfd8",
               "892c8141a3be3092f646169095af5e6a45483bc9a17b6c0ac6f31f9df2c4bc03",
               "b0445d5fcc2cac4d9744edd7241cc2de00eb88c0b25916b33e43ed5f29c71201", 118694, 118888),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def read_bounded(path, limit):
    require(path.is_file() and not linked(path) and 0 < path.stat().st_size <= limit,
            f"missing or out-of-bound {path.name}")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    require(0 < len(raw) <= limit, f"out-of-bound {path.name}")
    return raw


def unique_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, "duplicate JSON identity field")
            result[key] = value
        return result
    def reject_constant(_):
        raise ValueError("nonfinite JSON identity value")
    doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pairs, parse_constant=reject_constant)
    require(type(doc) is dict, "identity JSON must be an object")
    return doc


def read_json(path, limit=65536):
    return unique_json(read_bounded(path, limit))


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def save(path, value):
    pending = path.with_suffix(".pending")
    with pending.open("xb") as stream:
        stream.write(encoded(value))
    os.replace(pending, path)


def ordinary_dir(path):
    require(path.is_dir() and not linked(path) and path == path.resolve(), "foreign or linked directory")
    return path


def evidence_dir():
    current = ROOT
    for part in ("build", "pr-focused", "evidence", "perlin15-dxc"):
        current = current / part
        current.mkdir(exist_ok=(part != "perlin15-dxc"))
        ordinary_dir(current)
    return current


def tracked(source, git):
    paths = (PATH, *PRODUCT_PATHS, *SOURCES, *STOCK)
    def members(ref, wanted):
        blobs = {}
        for entry in git("ls-tree", ref, "--", *wanted).splitlines():
            details, name = entry.split("\t", 1)
            mode, kind, oid = details.split()
            require(mode == "100644" and kind == "blob" and name not in blobs and SHA.fullmatch(oid),
                    "not a regular exact tracked proof input")
            blobs[name] = oid
        require(set(blobs) == set(wanted), "incomplete tracked proof input set")
        return blobs
    blobs = members(source, paths)
    require(blobs == (blobs | members(PRODUCT, PRODUCT_PATHS)), "reviewed product changed")
    require(blobs == (blobs | members(BASE, (*SOURCES, *STOCK))), "stock proof input changed")
    return blobs


def check_context(identity, event, env, git, workload, workspace=ROOT):
    source, tree = identity.get("source_sha", ""), identity.get("tree", "")
    require(all(type(value) is str and SHA.fullmatch(value) for value in (source, tree)) and
            identity.get("base_sha") == BASE and type(identity.get("pr_number")) is int and identity["pr_number"] == PR and
            identity.get("event") == "workflow_dispatch" and identity.get("role") == "focused-tests" and
            identity.get("repository") == env.get("GITHUB_REPOSITORY") == REPOSITORY and
            identity.get("source_ref") == env.get("GITHUB_REF") == BRANCH and
            env.get("GITHUB_JOB") == "focused-tests" and env.get("GITHUB_ACTIONS") == "true" and
            env.get("GITHUB_EVENT_NAME") == "workflow_dispatch" and
            env.get("GITHUB_WORKFLOW_REF") == f"{REPOSITORY}/{WORKFLOW}@{BRANCH}" and
            source == identity.get("head_sha") == env.get("GITHUB_SHA") == env.get("GITHUB_WORKFLOW_SHA") and
            all(type(identity.get(k)) is str and NUMBER.fullmatch(identity[k]) and identity[k] == env.get(v)
                for k, v in (("run_id", "GITHUB_RUN_ID"), ("run_attempt", "GITHUB_RUN_ATTEMPT"))) and
            Path(env["GITHUB_WORKSPACE"]).resolve(strict=True) == workspace,
            "foreign Focused checkout, repository, PR, base, ref, workflow or attempt")
    inputs = event.get("inputs")
    require(type(inputs) is dict and inputs == {"pr": str(PR), "source": source, "runner": "windows",
                                                "tests": env.get("FOCUSED_TESTS_JSON")} and
            json.loads(inputs["tests"]) == [SELECTOR] and workload == "native-serial",
            "not the stock selected singleton dispatch")
    require(git("rev-parse", "refs/remotes/origin/main") == BASE and
            git("merge-base", source, BASE) == BASE and
            git("merge-base", source, PRODUCT) == PRODUCT and
            git("rev-parse", "HEAD^{tree}") == tree,
            "current-main carry, source ancestry or checkout tree differs")
    changed = git("diff", "--name-only", "--no-renames", BASE, source).splitlines()
    require(len(changed) == len(PRODUCT_PATHS) + 1 and set(changed) == {PATH, *PRODUCT_PATHS},
            "source contains more than reviewed product and singleton")


def runtime_context(end):
    import development
    require(sys.platform == "win32", "proof compile is restricted to hosted Windows Focused")

    def bounded_git(root, *args):
        timeout = min(10, end - time.monotonic())
        require(timeout > 0, "deadline before checkout identity check")
        return subprocess.check_output(["git", *args], cwd=root, text=True, timeout=timeout).strip()

    with patch.object(development, "git", bounded_git):
        identity = development.context(ROOT)
        selectors = development.selectors(os.environ["FOCUSED_TESTS_JSON"], ROOT)
        workload = development.focused_workload(ROOT, identity, selectors, "windows")
    git = lambda *args: bounded_git(ROOT, *args)
    event = read_json(Path(os.environ["GITHUB_EVENT_PATH"]), 1 << 20)
    check_context(identity, event, os.environ, git, workload)
    return identity, tracked(identity["source_sha"], git)


def hard_cutoff(start, wall, monotonic):
    require(type(start) is str and re.fullmatch(r"[0-9]{13}", start), "missing authenticated Focused start")
    left = JOB_SECONDS - UPLOAD_RESERVE - (wall - int(start) / 1000)
    require(0 < left <= JOB_SECONDS - UPLOAD_RESERVE, "no Focused job budget before upload reserve")
    return monotonic + left


def check_archive(archive, pin, hashes):
    # The fingerprint and member checks consume exactly the same immutable bytes.
    snapshot = read_bounded(archive, ARCHIVE_LIMIT)
    require(pin == ARCHIVE_PIN and sha(snapshot) == pin, "stock DXC archive pin mismatch")
    wanted = {f"bin/x64/{n}": n for n in TOOLS}
    seen = set()
    with ZipFile(BytesIO(snapshot)) as bag:
        require(len(bag.infolist()) <= 1024, "stock archive member bound")
        for item in bag.infolist():
            name = wanted.get(item.filename.replace("\\", "/").casefold())
            if name is None:
                continue
            require(name not in seen and not stat.S_ISLNK(item.external_attr >> 16) and
                    not item.is_dir() and 0 < item.file_size <= ARCHIVE_LIMIT,
                    "ambiguous stock DXC archive member")
            with bag.open(item) as stream:
                require(hashlib.file_digest(stream, "sha256").hexdigest() == hashes.get(name),
                        f"active {name} differs from pinned archive")
            seen.add(name)
    require(seen == set(TOOLS), "missing pinned EXE or DLL member")


def active_tools(executable):
    return {name: sha(read_bounded(executable.parent / name, ARCHIVE_LIMIT)) for name in TOOLS}


def custody(identity, *, env=os.environ, workspace=ROOT, which=shutil.which):
    start = env["NW_CI_FOCUSED_STARTED_MS"]
    hard_cutoff(start, time.time(), time.monotonic())
    temp = ordinary_dir(Path(env["RUNNER_TEMP"]).resolve(strict=True))
    cache = ordinary_dir(temp / "nw01-download-cache")
    require(Path(env["NW01_DOWNLOAD_CACHE"]).resolve(strict=True) == cache,
            "not the stock bootstrap cache")
    archive = cache / "DXC.zip"
    require(archive.is_file() and not linked(archive),
            "original stock DXC archive unavailable; an exact installed banner is insufficient")
    path = which("dxc.exe")
    require(path is not None, "no active stock DXC")
    exe = Path(path)
    require(exe.is_absolute() and exe.name.casefold() == "dxc.exe" and not linked(exe),
            "invalid active stock executable")
    exe = exe.resolve(strict=True)
    raw = read_bounded(temp / "nw01-bootstrap-provenance.json", 65536)
    info = unique_json(raw)
    tool = info["tools"]["DXC"]
    declared = Path(tool["executable"])
    when = datetime.fromisoformat(info["generated_at_utc"])
    require(info.get("schema_version") == "1" and info.get("source_commit") == identity["source_sha"] and
            when.tzinfo is not None and int(start)/1000 <= when.timestamp() <= time.time() and
            tool.get("expected_version") == "1.8.2407" and declared.is_absolute() and
            not linked(declared) and declared.resolve(strict=True) == exe and
            info["visual_studio"]["windows_sdk_version"] == env["WindowsSDKVersion"].rstrip("\\/"),
            "foreign or stale stock bootstrap receipt")
    pin = read_json(workspace / PINS)["dxc"]["sha256"]
    rules = read_bounded(workspace / VERSIONS, 65536)
    banner = (unique_json(rules)["dxc"]["1.8.2407"]["reported_banner"] +
              " (416fab6b5); dxil.dll: 1.8(101.8.2407.12)")
    hashes = active_tools(exe)
    check_archive(archive, pin, hashes)
    return {"start_ms": start, "archive_sha256": pin, "bootstrap_sha256": sha(raw),
            "bootstrap_source": tool["source"], "executable": str(exe), "files": hashes,
            "banner": banner, "rules_sha256": sha(rules)}


def source_work(name):
    import nw06_retained as retained
    from nw06_perlin15 import packed_tables
    from nw06_retained_layout import V3_IMAGE_ROOT, V3_INIT, V3_TABLE_TYPE
    from test_nw06_perlin15 import max_rows, parsed, replay_hlsl, work_graph
    from test_nw06_work_chain15 import graph as left_graph

    arm = ARMS[name]
    rows = tuple(max_rows())
    if name == "small":
        graph, baseline = work_graph(), None
    else:
        graph = work_graph(rows=rows, width=1024, height=1024, frequency=0, octaves=4, fadeoff=1)
        baseline = left_graph(rows, width=1024, height=1024, origin_q15=-8192, step_x_q15=48, step_y_q15=24)
    require(sha(graph.encode()) == arm.graph, "neutral graph identity changed")
    document = parsed(graph)
    scene = retained.read(document)
    recipe = scene.image.perlin
    require(scene.version == 3 and (scene.width, scene.height) == (96, 96) and
            (recipe.width, recipe.height) == arm.extent and
            (scene.image.ramp.width, scene.image.ramp.height) == arm.extent and
            (len(scene.image.filters), recipe.frequency, recipe.octaves, recipe.seed) ==
                (arm.filters, arm.frequency, arm.octaves, 7) and
            tuple(map(len, packed_tables(recipe))) == arm.tables, "neutral owned Work topology changed")
    leaf = retained.lower_program(document)
    roles = tuple(r for r in leaf.shaders if r.generated.entry_point.startswith("RetainedImage"))
    names = (ENTRY, "RetainedImageStore15CS") + ("RetainedImageMip15CS",) * (arm.stages - 2)
    require(tuple(r.generated.entry_point for r in roles) == names and
            any(p.type == V3_TABLE_TYPE for p in leaf.parameters), "ordinary Work, Store or mip ordering changed")
    if baseline:
        old = retained.lower_program(parsed(baseline))
        left = tuple(r.generated.hlsl_sha256 for r in old.shaders
                     if r.generated.entry_point.startswith("RetainedImage"))
        require(left[0] == "56b1d73a8ce1f90a2fe730fe1ff7b9d9dc3b619d487618f758a46bbb02fd7e03" and
                left[1:] == tuple(r.generated.hlsl_sha256 for r in roles[1:]) and
                old.initialization == leaf.initialization, "unchanged stock Store/Mip/INIT not preserved")
    role = roles[0]
    shader = role.generated
    groups = (arm.extent[0]*arm.extent[1] + 63)//64
    init = [tuple(x.value for x in step.operands) for step in leaf.initialization
            if step.opcode == "init.dispatch" and step.operands[-1].value == 100]
    require((role.shader_id, role.root_signature_id, shader.family, tuple(shader.thread_group),
             shader.entry_point, shader.target) == (100, 53, V3_INIT, (64, 1, 1), ENTRY, TARGET) and
            V3_IMAGE_ROOT == 53 and init == [(groups, 1, 1, 100)], "not ordinary RDL3 INIT Work")
    source = shader.hlsl.encode()
    staged = source.replace(b"\n", b"\r\n")
    require(b"\r" not in source and 0 < len(source) <= HLSL_LIMIT and
            (len(source), sha(source), shader.hlsl_sha256, len(staged), sha(staged)) ==
                (arm.source_size, arm.source, arm.source, arm.staged_size, arm.staged),
            "normalized or Windows-staged HLSL differs from reviewed source")
    if name == "small":
        r, index, summed = replay_hlsl(shader.hlsl, 5, 7)
        left = (12976, 28140, 21844, 21972)
        early = min(255, (left[0] >> 7)+(r[0] >> 7))
        require((r, index, summed, summed[0] >> 7, early) ==
                    ((14306,5042,16144,16192),13544,(27282,32767,32767,32767),213,212) and
                replay_hlsl(shader.hlsl,1,1)[1] == 11652 and
                replay_hlsl(shader.hlsl,15,7)[1] == 19860, "signed/seed/Add emitted source witness changed")
    else:
        require(replay_hlsl(shader.hlsl,1023,1023) ==
                ((12458,4526,18680,14816),16549,(32767,32767,32767,32767)),
                "maximum wrapped-row source witness changed")
    return shader, {"arm": name, "extent": list(arm.extent), "stages": arm.stages, "tables": list(arm.tables),
                    "graph_sha256": arm.graph, "hlsl_sha256": arm.source, "hlsl_bytes": arm.source_size,
                    "staged_hlsl_sha256": arm.staged, "staged_hlsl_bytes": arm.staged_size,
                    "group": [64,1,1], "init_dispatch": [groups,1,1,100], "shader_id": 100,
                    "root_signature_id": 53, "family": shader.family, "entry": ENTRY, "target": TARGET,
                    "specialization_key": shader.specialization_key,
                    "image_stage_sha256": [r.generated.hlsl_sha256 for r in roles]}


def safe(value, roots=()):
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    value = str(value)
    for root in sorted(set(filter(None, map(str, roots))), key=len, reverse=True):
        for spelling in {root, root.replace("\\", "/")}:
            value = re.sub(re.escape(spelling), "<private>", value, flags=re.IGNORECASE)
    value = re.sub(r"(?:[a-zA-Z]:[\\/]|\\\\)[^\r\n\t\"()<>]*", "<path>", value)
    value = "".join(ch if ch >= " " or ch in "\t\r\n" else "?" for ch in value)
    return value[-TAIL:]


class Capture:
    def __init__(self):
        self.tail = b""
        self.total = 0
        self.digest = hashlib.sha256()

    def feed(self, chunk):
        self.total += len(chunk)
        self.digest.update(chunk)
        self.tail = (self.tail + chunk)[-TAIL:]

    def summary(self, roots):
        return {"bytes": self.total, "sha256": self.digest.hexdigest(),
                "truncated": self.total > len(self.tail), "tail": safe(self.tail, roots)}


def checked_banner(result, stdout, stderr, expected):
    require(result == 0, f"exact DXC version probe exited {result}; no compile")
    require(stdout.total + stderr.total <= BANNER_LIMIT and
            stdout.total == len(stdout.tail) and stderr.total == len(stderr.tail),
            "version output incomplete or exceeds the complete capture bound")
    out, err = (stream.tail.decode("ascii") for stream in (stdout, stderr))
    require((out + "\n" + err).strip() == expected, "complete DXC version banner differs")
    return out, err


def live(argv, *, cwd, log_dir, phase, roots):
    # This subprocess inherits the caller's externally owned Windows Job;
    # neither stream blocks other drainage, and neither is retained unbounded.
    stdout, stderr = Capture(), Capture()
    errors = []

    def drain(stream, capture, lane):
        try:
            while chunk := stream.read1(4096):
                capture.feed(chunk)
                save(log_dir / f"{phase}-{lane}.json", capture.summary(roots))
        except Exception as exc:
            errors.append(exc)
        finally:
            stream.close()

    with subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        threads = [Thread(target=drain, args=(stream, capture, lane))
                   for stream, capture, lane in ((proc.stdout, stdout, "stdout"), (proc.stderr, stderr, "stderr"))]
        for thread in threads:
            thread.start()
        code = proc.wait()
        for thread in threads:
            thread.join()
    require(not errors, "bounded live compiler output sink failed")
    return code, stdout, stderr


class Commands:
    def __init__(self, path, tool, facts, deadline, *, launch=live, admit=None):
        self.path, self.tool, self.facts, self.deadline = path, tool, facts, deadline
        self.exe = Path(tool["executable"])
        self.launch = launch
        self.admit = admit or (lambda: self.tool["files"] == active_tools(self.exe))
        self.rows = []
        self.version = None
        self.roots = (ROOT, path, os.environ.get("RUNNER_TEMP", ""), os.environ.get("USERPROFILE", ""))

    def __call__(self, argv, *, cwd=None, capture_output=False, text=False, check=False):
        require((capture_output, text, check) == (True, True, False) and
                len(self.rows) < 2 and time.monotonic() < self.deadline,
                "unexpected ordinary compile call or expired arm")
        compiling = bool(self.rows)
        step = "compile" if compiling else "version"
        allowed = ((str(self.exe), *FLAGS, "-Fo", "work.dxil", "work.hlsl") if compiling
                   else (str(self.exe), "--version"))
        require(tuple(argv) == allowed and (Path(cwd) == self.path if compiling and cwd else
                                            not compiling and cwd is None),
                "ordinary compiler argv escaped its exact role/private directory")
        if compiling:
            require(self.version is not None, "no complete accepted version capture before compile")
            staged = read_bounded(self.path / "work.hlsl", 2*HLSL_LIMIT)
            require((len(staged), sha(staged)) == (self.facts["staged_hlsl_bytes"],
                                                   self.facts["staged_hlsl_sha256"]),
                    "Windows staged source changed before compile")
            require(not (self.path / "work.dxil").exists(), "unexpected preexisting compiler output")
        require(self.admit() and time.monotonic() < self.deadline,
                "active tool custody or arm clock changed before launch")
        row = {"phase": step, "argv": ["dxc.exe", *allowed[1:]]}
        save(self.path / "command.json", row)
        require(time.monotonic() < self.deadline, "arm deadline before compiler admission")
        rc, stdout, stderr = self.launch(allowed, cwd=self.path if compiling else ROOT,
                                       log_dir=self.path, phase=step, roots=self.roots)
        row.update(code=rc, streams={lane: cap.summary(self.roots)
                                     for lane, cap in (("stdout", stdout), ("stderr", stderr))})
        save(self.path / "command.json", row)
        if compiling:
            out, err = row["streams"]["stdout"]["tail"], row["streams"]["stderr"]["tail"]
            if rc == 0:
                read_bounded(self.path / "work.dxil", DXIL_LIMIT)
        else:
            out, err = checked_banner(rc, stdout, stderr, self.tool["banner"])
            self.version = (out, err)
        self.rows.append(row)
        return subprocess.CompletedProcess(argv, rc, stdout=out, stderr=err)


def arm_request(private, name, identity, inputs, tool, cutoff):
    return {"role": ROLE, "selector": SELECTOR, "identity": identity, "source_blobs": inputs,
            "toolchain": tool, "private_tag": private.name, "arm": name, "cutoff": cutoff}


def checked_request(name, private, raw, identity, blobs, tool):
    now = time.monotonic()
    cutoff = raw.get("cutoff")
    require(type(cutoff) in (float, int) and math.isfinite(cutoff) and now < cutoff <= now + ARM_SECONDS and
            private.name.startswith(f"p330-r{identity['run_id']}-a{identity['run_attempt']}-") and
            raw == arm_request(private, name, identity, blobs, tool, cutoff),
            "arm request does not match exact attempt, base, sources, active custody or deadline")
    return cutoff


def ordinary_compile(shader, folder, executable, adapter):
    import nw03_compiler as compiler
    import offline_shader_pack as stock_pack

    # The imported version probe lives in stock_pack; guard both module
    # references without mutating the shared stdlib subprocess module.
    guarded = SimpleNamespace(run=adapter)
    with patch.object(compiler, "subprocess", guarded), patch.object(stock_pack, "subprocess", guarded):
        return compiler.compile_generated_shader(shader, folder / "work.dxil",
                    dxc_executable=executable, optimization="O2",
                    allow_unpinned_dxc=False, allow_test_payloads=False)


def execute_arm(name):
    folder = ordinary_dir(Path.cwd())
    temp = ordinary_dir(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))
    private = ordinary_dir(folder.parent)
    require(folder.name == name and private.parent == temp, "worker scratch not directly below owned attempt")
    request = read_json(folder / "request.json")
    hint = request.get("cutoff")
    now = time.monotonic()
    require(type(hint) in (float, int) and math.isfinite(hint) and now < hint <= now + ARM_SECONDS,
            "missing bounded arm clock")
    identity, blobs = runtime_context(hint)
    tool = custody(identity)
    cutoff = checked_request(name, private, request, identity, blobs, tool)
    save(folder / "phase.json", {"phase": "ordinary-work-source"})
    shader, facts = source_work(name)
    command = Commands(folder, tool, facts, cutoff)
    output = ordinary_compile(shader, folder, tool["executable"], command)
    require(time.monotonic() < cutoff and [r["code"] for r in command.rows] == [0,0] and
            output["dxc_flags"] == list(FLAGS) and output["hlsl_sha256"] == facts["hlsl_sha256"] and
            output["is_test_container"] is False and output["validation"]["shader_model"] == TARGET and
            active_tools(command.exe) == tool["files"], "ordinary signed-container proof did not complete")
    dxil = read_bounded(folder / "work.dxil", DXIL_LIMIT)
    require(dxil == output["blob"], "verified and staged DXIL differ")
    save(folder / "result.json", {**facts, "request_sha256": sha(encoded(request)),
            "flags": list(FLAGS), "version": command.rows[0], "compile": command.rows[1],
            "dxil_sha256": sha(dxil), "dxil_bytes": len(dxil),
            "validation": "stock stripped non-test cs_6_0 container accepted"})


def verify_result(folder, name, request):
    record = read_json(folder / "result.json")
    from offline_shader_pack import validate_dxil_container
    arm = ARMS[name]
    groups = (arm.extent[0]*arm.extent[1] + 63)//64
    exact = {"arm": name, "extent": list(arm.extent), "stages": arm.stages, "tables": list(arm.tables),
             "graph_sha256": arm.graph, "hlsl_sha256": arm.source, "hlsl_bytes": arm.source_size,
             "staged_hlsl_sha256": arm.staged, "staged_hlsl_bytes": arm.staged_size,
             "group": [64,1,1], "init_dispatch": [groups,1,1,100], "shader_id": 100,
             "root_signature_id": 53, "family": "compute.nw06.retained_init.v3",
             "entry": ENTRY, "target": TARGET}
    for key, value in exact.items():
        require(record.get(key) == value, f"arm receipt does not bind {key}")
    digest_list = record.get("image_stage_sha256", [])
    require(len(digest_list) == arm.stages and digest_list[0] == arm.source and
            all(HEX.fullmatch(d) for d in digest_list) and HEX.fullmatch(record["specialization_key"]),
            "malformed Work/Store/Mip stage identities")
    require(record.get("request_sha256") == sha(encoded(request)) and
            record.get("flags") == list(FLAGS) and
            record.get("validation") == "stock stripped non-test cs_6_0 container accepted" and
            record.get("compile", {}).get("argv") == ["dxc.exe", *FLAGS, "-Fo", "work.dxil", "work.hlsl"] and
            record["compile"].get("code") == 0, "not a completed exact compile role")
    version = record.get("version", {})
    require(version.get("argv") == ["dxc.exe", "--version"] and version.get("code") == 0,
            "missing accepted exact version command")
    captures = (Capture(), Capture())
    for lane, capture in zip(("stdout", "stderr"), captures, strict=True):
        stream = version["streams"][lane]
        capture.feed(stream["tail"].encode("ascii"))
        require(capture.summary(()) == stream, "version receipt incomplete or changed")
    checked_banner(version["code"], *captures, request["toolchain"]["banner"])
    staged = read_bounded(folder / "work.hlsl", 2*HLSL_LIMIT)
    dxil = read_bounded(folder / "work.dxil", DXIL_LIMIT)
    require(len(staged) == arm.staged_size and sha(staged) == arm.staged and
            sha(staged.replace(b"\r\n", b"\n")) == arm.source and
            sha(dxil) == record.get("dxil_sha256") and len(dxil) == record.get("dxil_bytes") and
            validate_dxil_container(dxil, allow_test_container=False, reject_debug_reflection=True)["shader_model"] == TARGET,
            "private staged bytes differ from successful receipt")
    return record


class Retirement:
    def __init__(self):
        self.lock = Lock()
        self.unknown = set()

    def before(self):
        with self.lock:
            require(not self.unknown, "earlier arm retirement is unconfirmed; queued arm barred")

    def mark(self, name):
        with self.lock:
            self.unknown.add(name)


def owned_call(name, action, gate):
    from runner_budget import BoundedCommandFailure
    gate.before()
    try:
        result = action()
    except BoundedCommandFailure as exc:
        if not exc.result.safe_to_release:
            gate.mark(name)
        raise
    except Exception:
        gate.mark(name)
        raise
    if not result.safe_to_release:
        gate.mark(name)
        raise ValueError("unconfirmed arm retirement")
    return result


def retain_first(folder, roots):
    facts = {}
    for p in ("phase", "command", "version-stdout", "version-stderr", "compile-stdout", "compile-stderr",
              "worker-failure"):
        try:
            row = read_json(folder / (p + ".json"), 16384)
        except (OSError, ValueError):
            continue
        # These are worker-written bounded receipts, already sanitized;
        # repeat from structured text before transferring.
        def scrub(value):
            if type(value) is str:
                return safe(value, roots)
            if type(value) is dict:
                return {k: scrub(v) for k, v in value.items()}
            if type(value) is list:
                return list(map(scrub, value))
            return value
        facts[p] = scrub(row)
    return facts


def run_owned(private, owner, identity, blobs, tool, evidence, gate, slots, roots):
    import runner_budget as budget

    def action(name, allocated, family):
        gate.before()
        end = min(owner.work_end, time.monotonic() + ARM_SECONDS)
        folder = private / name
        folder.mkdir()
        request = arm_request(private, name, identity, blobs, tool, end)
        save(folder / "request.json", request)
        env = budget.child_environment(allocated)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        argv = [sys.executable, "-B", str(ROOT / PATH), "--arm", name]
        try:
            result = owned_call(name, lambda: owner.call(
                name + "/work", family, argv, cwd=folder, env=env, phase="build",
                timeout=end-time.monotonic(), emit=lambda _: None, emit_stderr=lambda _: None), gate)
        except Exception as exc:
            observed = getattr(exc, "result", None)
            evidence[name] = {"failure": retain_first(folder, roots)}
            if observed is not None:
                evidence[name]["retirement"] = {"safe": observed.safe_to_release,
                    "empty": observed.tree_empty, "streams_retired": observed.output_retired,
                    "secondary": [safe(reason, roots) for reason in observed.cleanup_faults]}
            raise
        evidence[name] = {"retirement": {"safe": result.safe_to_release, "empty": result.tree_empty,
                                          "streams_retired": result.output_retired}}
        evidence[name]["result"] = verify_result(folder, name, request)
        return evidence[name]["result"]

    def task(name):
        return name, name, lambda allocated, family: action(name, allocated, family)

    return budget.run_independent_owned(tuple(map(task, ARMS)), owner=owner, max_workers=2, total=slots)


def test_two_neutral_fixed_row_join_arms_with_pinned_dxc():
    from debris_retained_geometry import Deadline, save_failure, seal
    import runner_budget as budget

    now = time.monotonic()
    outer = hard_cutoff(os.environ.get("NW_CI_FOCUSED_STARTED_MS"), time.time(), now)
    owner = budget.OwnedBuilds(WORK_SECONDS, 20, ARM_SECONDS, RETIRE_SECONDS,
                              hard_end=min(outer, now + WORK_SECONDS + RETIRE_SECONDS))
    identity, blobs = runtime_context(owner.work_end)
    target = evidence_dir() / "observation.json"
    private, gate = None, Retirement()
    record = {"role": ROLE, "selector": SELECTOR, "identity": identity, "status": "FAILED",
              "claim": "two ordinary Work compiles, no shader execution, rendering, PSO, runtime or hardware",
              "source_blobs": blobs, "ordered_arms": {}}
    temp = ordinary_dir(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))
    roots = ROOT, temp, os.environ.get("USERPROFILE", "")
    phase = "stock-custody"
    try:
        tool = custody(identity)
        record["toolchain"] = {k:v for k,v in tool.items() if k != "executable"}
        deadline = Deadline(owner.work_end, "M4 bounded compile")
        deadline.remaining(phase)
        slots = budget.hosted_build_slots()
        record["allocation"] = {"total_slots": slots, "workers": min(slots, 2)}
        private = Path(tempfile.mkdtemp(prefix=f"p330-r{identity['run_id']}-a{identity['run_attempt']}-", dir=temp))
        record["ordered_arms"] = evidence = {}
        phase = "owned-work-arms"
        result = run_owned(private, owner, identity, blobs, tool, evidence, gate, slots, roots)
        record["outcomes"] = {arm.name: arm.status for arm in result.arms}
        faults = [asdict(arm.fault) for arm in result.arms if arm.fault]
        if faults:
            first = min(faults, key=lambda fault: fault["observed_at"])
            first["detail"] = safe(first["detail"], roots)
            record["first_arm_failure"] = first
        result.require_success()
        require(not gate.unknown and len(evidence) == 2, "cannot seal unretired compile arms")
        phase = "end-of-proof-binding"
        require(runtime_context(owner.work_end) == (identity, blobs) and custody(identity) == tool,
                "source or active tool custody changed across proof")
        deadline.call(phase, shutil.rmtree, private)
        private = None
        record["status"] = "PASSED"
        phase = "seal"
        seal(target, record, deadline)
    except Exception as exc:
        record["status"] = "FAILED"
        record["failure"] = {"phase": phase, "first": record.get("first_arm_failure") or safe(exc, roots)}
        if private is not None:
            if gate.unknown or time.monotonic() >= owner.hard_end:
                record["scratch"] = {"state": "private-quarantine", "unconfirmed_arms": sorted(gate.unknown)}
            else:
                try:
                    shutil.rmtree(private)
                except OSError as cleanup:
                    record["scratch_cleanup_error"] = safe(cleanup, roots)
        save_failure(target, record)
        raise ValueError("M4 Work proof failed; inspect bounded observation and stock selected-test receipt") from None


def test_portable_neutral_sources_and_bounds():
    import pytest
    for name in ARMS:
        _, facts = source_work(name)
        assert facts["hlsl_bytes"] == ARMS[name].source_size
        assert facts["root_signature_id"] == 53
    now = 220.0
    assert hard_cutoff("1700000000000", 1700000100.0, now) == now + 890
    for wall in (1700000990.0, 1699999999.0):
        with pytest.raises(ValueError, match="job budget"):
            hard_cutoff("1700000000000", wall, now)


def test_portable_context_and_request_fail_closed(tmp_path):
    import pytest
    source, tree = "a"*40, "b"*40
    identity = {"source_sha": source, "tree": tree, "base_sha": BASE, "pr_number": PR, "head_sha": source,
                "event": "workflow_dispatch", "role": "focused-tests", "repository": REPOSITORY,
                "source_ref": BRANCH, "run_id": "42", "run_attempt": "1"}
    selection = json.dumps([SELECTOR])
    event = {"inputs": {"pr": str(PR), "source": source, "runner": "windows", "tests": selection}}
    env = {"GITHUB_REPOSITORY": REPOSITORY, "GITHUB_REF": BRANCH, "GITHUB_SHA": source,
           "GITHUB_WORKFLOW_REF": f"{REPOSITORY}/{WORKFLOW}@{BRANCH}", "GITHUB_EVENT_NAME": "workflow_dispatch",
           "GITHUB_WORKFLOW_SHA": source,"GITHUB_RUN_ID": "42","GITHUB_RUN_ATTEMPT":"1",
           "GITHUB_WORKSPACE": str(tmp_path), "GITHUB_ACTIONS":"true","GITHUB_JOB":"focused-tests",
           "FOCUSED_TESTS_JSON": selection}
    def git(*args):
        return {("rev-parse","refs/remotes/origin/main"): BASE, ("merge-base",source,BASE): BASE,
                ("merge-base",source,PRODUCT): PRODUCT, ("rev-parse","HEAD^{tree}"): tree,
                ("diff","--name-only","--no-renames",BASE,source):"\n".join((*PRODUCT_PATHS,PATH))}[args]
    check_context(identity,event,env,git,"native-serial",tmp_path)
    for wrong in ({"base_sha":"d"*40}, {"run_attempt":"2"}, {"source_ref":"refs/heads/main"}, {"pr_number":32}):
        with pytest.raises(ValueError,match="foreign"):
            check_context(identity|wrong,event,env,git,"native-serial",tmp_path)
    with pytest.raises(ValueError,match="singleton"):
        check_context(identity,event|{"inputs":event["inputs"]|{"tests":"[]"}},
                      env,git,"native-serial",tmp_path)
    private = tmp_path / "p330-r42-a1-isolated"
    tool, blobs = {"files":{"dxc.exe":"1"*64}}, {PATH:"4"*40}
    request = arm_request(private,"small",identity,blobs,tool,time.monotonic()+60)
    checked_request("small",private,request,identity,blobs,tool)
    for wrong in ({"identity":identity|{"base_sha":"c"*40}}, {"identity":identity|{"run_attempt":"2"}},
                  {"toolchain":{"files":{"dxc.exe":"2"*64}}}, {"arm":"max"}, {"cutoff":time.monotonic()-1}):
        with pytest.raises(ValueError,match="request does not match"):
            checked_request("small",private,request|wrong,identity,blobs,tool)


def test_portable_archive_same_snapshot_and_missing_cache(tmp_path, monkeypatch):
    from zipfile import ZIP_STORED
    import pytest
    original = tmp_path / "DXC.zip"
    changed = tmp_path / "replacement.zip"
    def zipped(path, marker):
        with ZipFile(path,"w",compression=ZIP_STORED) as out:
            for n in TOOLS:
                out.writestr("bin/x64/" + n, marker+n.encode())
    zipped(original,b"A")
    zipped(changed,b"B")
    raw = original.read_bytes()
    pin = sha(raw)
    monkeypatch.setattr(sys.modules[__name__], "ARCHIVE_PIN", pin)
    check_archive(original,pin,{n:sha(b"A"+n.encode()) for n in TOOLS})
    old_read = read_bounded
    def once(path, maximum):
        snapshot = old_read(path,maximum)
        changed.replace(original)
        return snapshot
    with patch.object(sys.modules[__name__],"read_bounded",once):
        with pytest.raises(ValueError,match="differs from pinned archive"):
            check_archive(original,pin,{n:sha(b"B"+n.encode()) for n in TOOLS})
    cache = tmp_path/"nw01-download-cache"
    cache.mkdir()
    with pytest.raises(ValueError,match="installed banner is insufficient"):
        custody({"source_sha":"1"*40}, env={"RUNNER_TEMP":str(tmp_path), "NW01_DOWNLOAD_CACHE":str(cache),
            "NW_CI_FOCUSED_STARTED_MS":str(int(time.time()*1000))}, which=lambda _: pytest.fail("probe entered"))


def test_portable_zero_compile_on_bad_banner_or_custody(tmp_path):
    import pytest
    for index, (rc, prefix, admitted, error) in enumerate((
            (1,b"",True,"exited 1"),(0,b"x"*8192,True,"incomplete"),
            (0,b"not-",True,"differs"),(0,b"",False,"custody"))):
        path = tmp_path/str(index)
        path.mkdir()
        calls = []
        tool = {"executable":str(path/"dxc.exe"),"banner":"exact pinned DXC"}
        def launch(argv, **kwargs):
            calls.append(argv)
            out, err = Capture(), Capture()
            out.feed(prefix + b"exact pinned DXC\n")
            return rc, out, err
        probe = Commands(path,tool,{},time.monotonic()+5,launch=launch,admit=lambda:admitted)
        with pytest.raises(ValueError,match=error):
            probe([tool["executable"],"--version"],capture_output=True,text=True,check=False)
        assert calls == ([(tool["executable"],"--version")] if admitted else [])
        assert probe.version is None
        assert not (path/"work.dxil").exists()
    path = tmp_path/"stale-stage"
    path.mkdir()
    tool = {"executable":str(path/"dxc.exe"),"banner":"exact pinned DXC"}
    rc,prefix = 0,b""
    calls.clear()
    observed = Commands(path,tool,{"staged_hlsl_sha256":"0"*64,"staged_hlsl_bytes":4},
                        time.monotonic()+5,launch=launch,admit=lambda:True)
    observed([tool["executable"],"--version"],capture_output=True,text=True,check=False)
    (path/"work.hlsl").write_bytes(b"bad!")
    with pytest.raises(ValueError,match="changed before compile"):
        observed([tool["executable"],*FLAGS,"-Fo","work.dxil","work.hlsl"],
                 cwd=str(path),capture_output=True,text=True,check=False)
    assert calls == [(tool["executable"],"--version")]


def test_portable_ordinary_tool_call_wiring(tmp_path):
    import pytest
    import nw03_compiler as compiler
    import offline_shader_pack as stock_pack

    shader, facts = source_work("small")
    good = "dxcompiler.dll: 1.8 - 1.8.2407.7 (416fab6b5); dxil.dll: 1.8(101.8.2407.12)"
    for index, (version_rc, wanted) in enumerate(((1, ("version",)), (0, ("version", "compile")))):
        folder = tmp_path/str(index)
        folder.mkdir()
        tool = {"executable":str(folder/"dxc.exe"),"banner":good}
        calls = []
        def fake(argv, *, cwd, log_dir, phase, roots):
            calls.append(phase)
            out, err = Capture(), Capture()
            if phase == "version":
                out.feed((good + "\n").encode())
                return version_rc,out,err
            assert Path(cwd) == folder and sha((folder/"work.hlsl").read_bytes()) == ARMS["small"].staged
            err.feed(b"deliberate portable stop before any actual DXC/container")
            return 7,out,err

        # Emulate only the stock Windows newline staging in this Linux
        # counterfactual. Both ordinary command sites must reach the adapter.
        orig_write = Path.write_text
        def put_text(path, data, *args, **kwargs):
            if path == folder/"work.hlsl":
                assert kwargs == {"encoding":"utf-8"}
                return path.write_bytes(data.replace("\n","\r\n").encode())
            return orig_write(path,data,*args,**kwargs)
        adapter = Commands(folder,tool,facts,time.monotonic()+15,launch=fake,admit=lambda:True)
        with patch.object(Path,"write_text",put_text), patch.object(subprocess,"run",side_effect=AssertionError(
                "must not invoke any real subprocess")):
            with pytest.raises((ValueError,compiler.CompilerError),match="exited 1|exit 7"):
                ordinary_compile(shader,folder,tool["executable"],adapter)
        assert tuple(calls) == wanted
        assert compiler.subprocess is stock_pack.subprocess is subprocess
        assert not (folder/"work.dxil").exists()


def test_portable_owned_retirement_and_bounded_streams(tmp_path):
    import pytest
    from bounded_build import Fault, Result
    from runner_budget import BoundedCommandFailure
    gate = Retirement()
    def fail(safe):
        result = Result("failed", 1, Fault("small/work","exit","first compiler failure",time.monotonic()),
                        () if safe else ("not retired",), safe, safe, b"")
        raise BoundedCommandFailure(result)
    with pytest.raises(BoundedCommandFailure,match="first compiler failure"):
        owned_call("small",lambda:fail(True),gate)
    assert not gate.unknown
    with pytest.raises(BoundedCommandFailure,match="first compiler failure"):
        owned_call("small",lambda:fail(False),gate)
    with pytest.raises(ValueError,match="queued arm barred"):
        owned_call("max",lambda:pytest.fail("sibling started without retirement"),gate)
    assert gate.unknown == {"small"}
    # For two independently admitted slots, both may be active; no
    # artificial serialization spreads a peer's private scratch/cause.
    from threading import Barrier
    from runner_budget import OwnedBuilds, run_independent_owned
    peer = Barrier(2,timeout=2)
    both = run_independent_owned(
        (("small","small",lambda _slots,_family: peer.wait()),
         ("max","max",lambda _slots,_family: peer.wait())),
        owner=OwnedBuilds(8,2,4,1), max_workers=2,total=2)
    assert sorted(both.require_success()) == [0,1]
    cap = Capture()
    for _ in range(128):
        cap.feed(b"x"*4096)
    cap.feed(b"\nFIRST DIAGNOSTIC")
    row = cap.summary(())
    assert row["bytes"] > 500000 and row["truncated"] and len(row["tail"]) <= TAIL
    assert row["tail"].endswith("FIRST DIAGNOSTIC")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--arm" or sys.argv[2] not in ARMS:
        raise SystemExit("not a supported exact Focused worker invocation")
    try:
        execute_arm(sys.argv[2])
    except Exception as error:
        # Worker failures stay in private scratch; only structured redacted
        # evidence is transferred after the bounded process owner observes exit.
        save(Path.cwd() / "worker-failure.json", {"detail": safe(error, (ROOT,Path.cwd(),
                os.environ.get("RUNNER_TEMP",""),os.environ.get("USERPROFILE","")))})
        raise SystemExit(1) from None
