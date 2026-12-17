"""Disposable, exact-source hosted offline compile witness for M4, not integration."""
from __future__ import annotations

import base64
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
import struct
import subprocess
import sys
import tempfile
from threading import Lock, Thread
import time
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile
import zlib

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / sub) for sub in ("tools", "tools/ci", "tests", ".")]
PATH = "tests/pr_focused/perlin15_dxc.py"
SELECTOR = PATH + "::test_two_neutral_fixed_row_join_arms_with_pinned_dxc"
ROLE = "nw42-perlin15-join-compile.v2"
ENVELOPE = "NW_M4_DISPOSABLE_PARENT_RECORD"
OBSERVED = "COMPILES_OBSERVED_PENDING_STOCK_RECEIPT"
CONTROL_PREFIX = b"NW_M4_DXC_EXIT "
REPOSITORY, PR, BRANCH = "Bateriusz/nodewerk", 330, "refs/heads/dot/nw42-perlin15-join"
BASE = "a59be7d06051c2f7518690aad82ddc34024566a8"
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


def transport(value):
    """Bounded internal data transfer; no pathname or command from the voter."""
    raw = encoded(value)
    require(0 < len(raw) <= 64 << 10, "internal envelope exceeds bounded JSON")
    token = base64.b64encode(zlib.compress(raw)).decode("ascii")
    require(len(token) <= 16384, "internal envelope exceeds bounded environment member")
    return token


def receive(value):
    require(type(value) is str and 0 < len(value) <= 16384, "missing bounded parent envelope")
    d = zlib.decompressobj()
    raw = d.decompress(base64.b64decode(value,validate=True), (64 << 10) + 1)
    require(d.eof and not d.unused_data and not d.unconsumed_tail and 0 < len(raw) <= 64 << 10,
            "noncanonical or oversized parent envelope")
    doc = unique_json(raw)
    require(encoded(doc) == raw, "parent envelope does not contain canonical evidence")
    return doc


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
        current.mkdir(exist_ok=True)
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


def fixed_row_index(source, x, y, variant):
    """Independent index counterfactual from the frozen emitted table/operands."""
    from test_nw06_perlin15 import extract_work

    require(variant in ("actual", "truncate", "seed-x"), "unknown source-only counterfactual")
    _, tables, fields = extract_work(source)
    octaves, first = (int(fields[name][0]) for name in ("octaves","frequency"))
    seed = int(fields["seed0"][0])
    sx, sy = map(int, fields["shifts"])
    width, amp = (int(fields[name][0]) for name in ("width","amplitude"))
    fade = struct.unpack(">f", bytes.fromhex(fields["fadeoff"][0]))[0]
    F = lambda value: struct.unpack(">f", struct.pack(">f", value))[0]

    def down(value, bits):
        return math.trunc(value / (1 << bits)) if variant == "truncate" else value // (1 << bits)

    def packed(kind, index, slots, bits):
        return (tables[kind][index//slots] >> (index%slots*bits)) & ((1<<bits)-1)

    def edge(u, v):
        # The alternate X-axis hash changes only seed placement.
        a, b = (u^seed, v) if variant == "seed-x" else (u, v^seed)
        i = packed("Order", a + packed("Order", b, 4, 8), 4, 8)
        return tuple(j/32768 for j in struct.unpack("<hh", tables["Pairs"][i].to_bytes(4,"little")))

    total, weight = 0, 1
    for octave in range(octaves):
        i = first + octave
        U, V = x << (sx+i), y << (sy+i)
        wrap = (1<<i)-1
        u, v = (U>>16)&wrap, (V>>16)&wrap
        t = (V&65535)/65536
        q = F(F(F(t*t)*t)*F(10+F(t*F(F(6*t)-15))))
        c0, c1 = F(t*F(1-q)), F(F(t-1)*q)
        row = x%(width>>i)
        endpoints = []
        for offset in (0,1):
            ux = (u+offset)&wrap
            g0,g1 = edge(ux,v), edge(ux,(v+1)&wrap)
            h = F(g0[0]+F(F(g1[0]-g0[0])*q))
            vertical = F(F(g0[1]*c0)+F(g1[1]*c1))
            endpoints.append(round(F(F(vertical-offset*h)*65536)) + row*round(F(h*(1<<(sx+i)))))
        a,b = endpoints
        q14 = packed("Poly", row<<octave, 2, 16)
        n = a + down((b-a)*q14,14)
        total += down(n*round(F(weight*16384)),14)
        weight = F(weight*fade)
    return min(32767,max(0,down(total*amp,16)+16384))


def source_work(name):
    import nw06_retained as retained
    from nw06_perlin15 import packed_tables
    from nw06_retained_layout import V3_IMAGE_ROOT, V3_INIT, V3_TABLE_TYPE
    from test_nw06_perlin15 import max_rows, parsed, replay_hlsl, work_graph
    from test_nw06_work_chain15 import graph as left_graph

    arm = ARMS[name]
    rows = tuple(max_rows())
    if name == "small":
        graph = work_graph()
        # Independent neutral left-only admission for exactly the same 16x8
        # input; no choosing a baseline that skips rectangular Store or mips.
        small_rows = (("glow_rect15", {"cx":.75,"cy":.75,"rx":.125,"ry":.125,
                    "sx":0,"sy":0,"r":200,"g":55,"b":0,"a":255,"alpha":1,"power":1}),)
        colors = {f"{end}_{channel}":value for end in ("low","high")
                  for channel,value in zip("rgba",(101,219,170,171),strict=True)}
        baseline = left_graph(small_rows,width=16,height=8,origin_q15=0,step_x_q15=0,step_y_q15=0,**colors)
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
    old = retained.lower_program(parsed(baseline))
    stock = tuple(r for r in old.shaders if r.generated.entry_point.startswith("RetainedImage"))
    def role_identity(r):
        g = r.generated
        return r.shader_id, r.root_signature_id, g.entry_point, g.target, g.family, g.hlsl_sha256
    require(len(stock) == arm.stages and
            tuple(map(role_identity,stock[1:])) == tuple(map(role_identity,roles[1:])) and
            old.initialization == leaf.initialization, "same-extent stock Store/Mip/INIT changed")
    if name == "max":
        require(stock[0].generated.hlsl_sha256 ==
                "56b1d73a8ce1f90a2fe730fe1ff7b9d9dc3b619d487618f758a46bbb02fd7e03",
                "max standalone M3 Work changed")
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
        counterfactuals = {kind: fixed_row_index(shader.hlsl,1,1,kind)
                           for kind in ("actual","truncate","seed-x")}
        require(counterfactuals == {"actual":11652,"truncate":11654,"seed-x":15929},
                "signed-floor or wrong-X seed discriminator changed before compile")
    else:
        counterfactuals = {}
        require(replay_hlsl(shader.hlsl,1023,1023) ==
                ((12458,4526,18680,14816),16549,(32767,32767,32767,32767)),
                "maximum wrapped-row source witness changed")
    return shader, {"arm": name, "extent": list(arm.extent), "stages": arm.stages, "tables": list(arm.tables),
                    "graph_sha256": arm.graph, "hlsl_sha256": arm.source, "hlsl_bytes": arm.source_size,
                    "staged_hlsl_sha256": arm.staged, "staged_hlsl_bytes": arm.staged_size,
                    "group": [64,1,1], "init_dispatch": [groups,1,1,100], "shader_id": 100,
                    "root_signature_id": 53, "family": shader.family, "entry": ENTRY, "target": TARGET,
                    "specialization_key": shader.specialization_key,
                    "image_stage_sha256": [r.generated.hlsl_sha256 for r in roles],
                    "counterfactuals": counterfactuals, "stock_store_mip_roles_match": True}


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


def report_exit(token, phase, code, writer=None):
    if code == 0:
        return
    require(HEX.fullmatch(token) and phase in ("version","compile") and
            type(code) is int and -(1 << 31) <= code < 1 << 32, "invalid observed DXC exit")
    packet = CONTROL_PREFIX + f"{token} {phase} {code}\n".encode("ascii")
    # Independent outer stderr pipe, empty except for this one small
    # status record. This does not acquire a spool/diagnostic-output lock.
    writer = writer or (lambda data: os.write(sys.stderr.fileno(),data))
    require(writer(packet) == len(packet), "bounded DXC exit control write was incomplete")


class ExitControl:
    """Never performs file, console, compiler or cleanup work on this drain."""
    def __init__(self, token, arm, family):
        self.token, self.arm, self.family = token, arm, family
        self.fragment = b""
        self.overlong = False
        self.bad_frame = False
        self.first = None

    def feed(self, raw):
        # The stock separate stderr pipe has bufsize=0; a short packet can
        # arrive without process exit, stdout traffic or filesystem progress.
        for byte in raw:
            if byte != 10:
                if len(self.fragment) == 128:
                    self.overlong = True
                if not self.overlong:
                    self.fragment += bytes((byte,))
                continue
            line, overlong = self.fragment.removesuffix(b"\r"), self.overlong
            self.fragment, self.overlong = b"", False
            if not line.startswith(CONTROL_PREFIX):
                continue
            match = re.fullmatch(rb"([0-9a-f]{64}) (version|compile) (-?[0-9]{1,10})",
                                 line[len(CONTROL_PREFIX):])
            if overlong or not match or match[1].decode("ascii") != self.token or self.first is not None:
                self.bad_frame = True
                continue
            code = int(match[3])
            if code == 0 or not -(1 << 31) <= code < 1 << 32:
                self.bad_frame = True
                continue
            phase = match[2].decode("ascii")
            self.first = {"phase":phase,"code":code,"arm":self.arm}
            self.family.fail(self.arm+"/arm","dxc-exit",self.detail())

    def detail(self):
        return f'exact DXC {self.first["phase"]} exited {self.first["code"]}'


def live(argv, *, cwd, log_dir, phase, roots, observed=lambda _phase,_rc:None):
    # This subprocess inherits the caller's externally owned Windows Job.
    # A failed log sink must not stop draining the ordinary child pipe or
    # cause a broken-pipe exit that would mask the compiler's own exit.
    stdout, stderr = Capture(), Capture()
    errors = {}
    print_lock = Lock()

    def drain(stream, capture, lane):
        sent = 0
        try:
            while chunk := stream.read1(4096):
                capture.feed(chunk)
                if lane + "-spool" not in errors:
                    try:
                        save(log_dir / f"{phase}-{lane}.json", capture.summary(roots))
                    except Exception as exc:
                        errors[lane + "-spool"] = safe(exc, roots)
                # Retain clean, bounded live evidence through the outer Job
                # even if the private spool failed or the worker times out.
                if lane + "-emit" not in errors and (not sent or capture.total-sent >= (16 << 10)):
                    try:
                        with print_lock:
                            print(phase, lane, capture.summary(roots)["tail"], flush=True)
                        sent = capture.total
                    except Exception as exc:
                        errors[lane + "-emit"] = safe(exc, roots)
        except Exception as exc:
            errors.setdefault(lane, safe(exc, roots))
        finally:
            stream.close()
            if capture.total > sent and lane + "-emit" not in errors:
                try:
                    with print_lock:
                        print(phase, lane, capture.summary(roots)["tail"], flush=True)
                except Exception as exc:
                    errors.setdefault(lane, safe(exc, roots))

    with subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        threads = [Thread(target=drain, args=(stream, capture, lane))
                   for stream, capture, lane in ((proc.stdout, stdout, "stdout"), (proc.stderr, stderr, "stderr"))]
        for thread in threads:
            thread.start()
        code = proc.wait()
        # Persist an observed nonzero status to the independent owner
        # before either stream/spool can delay the worker indefinitely.
        observed(phase,code)
        for thread in threads:
            thread.join()
    return code, stdout, stderr, errors


def evidence_or_secondary(operation, report=print):
    """Report a secondary sink fault without changing the original cause."""
    try:
        operation()
        return None
    except Exception as secondary:
        detail = f"secondary evidence failure: {safe(secondary)}"
        try:
            report(detail, flush=True)
        except Exception:
            pass
        return detail


class Commands:
    def __init__(self, path, tool, facts, deadline, *, launch=live, admit=None, observed=lambda _p,_c:None):
        self.path, self.tool, self.facts, self.deadline = path, tool, facts, deadline
        self.exe = Path(tool["executable"])
        self.launch, self.observed = launch, observed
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
        rc, stdout, stderr, faults = self.launch(allowed, cwd=self.path if compiling else ROOT,
                                               log_dir=self.path, phase=step, roots=self.roots, observed=self.observed)
        row.update(code=rc, streams={lane: cap.summary(self.roots)
                                     for lane, cap in (("stdout", stdout), ("stderr", stderr))})
        if faults:
            row["secondary_stream_faults"] = faults
        if rc != 0:
            secondary = evidence_or_secondary(lambda: save(self.path / "command.json", row))
            reason = f"exact DXC {'compile failed (exit '+str(rc)+')' if compiling else 'version probe exited '+str(rc)}"
            if faults or secondary:
                reason += "; stream/evidence faults are secondary"
            raise ValueError(reason)
        save(self.path / "command.json", row)
        require(not faults, "zero-exit exact DXC command did not retire cleanly: live output sink failed")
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


def controlled_compile(name, folder, tool, cutoff, observed=lambda _p,_c:None):
    shader, facts = hard_io(cutoff,"ordinary source witnesses",source_work,name)
    command = Commands(folder, tool, facts, cutoff, observed=observed)
    return facts, command, ordinary_compile(shader,folder,tool["executable"],command)


def execute_arm(name):
    folder = ordinary_dir(Path.cwd())
    temp = ordinary_dir(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))
    private = ordinary_dir(folder.parent)
    require(folder.name == name and private.parent == temp, "worker scratch not directly below owned attempt")
    request = receive(os.environ.get(ENVELOPE))
    hint = request.get("cutoff")
    now = time.monotonic()
    require(type(hint) in (float, int) and math.isfinite(hint) and now < hint <= now + ARM_SECONDS,
            "missing bounded arm clock")
    identity, blobs = runtime_context(hint)
    tool = custody(identity)
    cutoff = checked_request(name, private, request, identity, blobs, tool)
    hard_io(cutoff,"typed arm request installation",save,folder/"request.json",request)
    token = sha(encoded(request))
    facts, command, output = controlled_compile(name, folder, tool, cutoff,
        observed=lambda phase,rc:report_exit(token,phase,rc))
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
             "entry": ENTRY, "target": TARGET, "stock_store_mip_roles_match": True,
             "counterfactuals": {"actual":11652,"truncate":11654,"seed-x":15929} if name == "small" else {}}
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


class CompleteReceipt:
    """One bounded, complete JSON message; never infer authority from a tail."""
    LIMIT = 16384

    def __init__(self):
        self.body = bytearray()
        self.overflow = False

    def feed(self, raw):
        if len(self.body) + len(raw) > self.LIMIT:
            self.overflow = True
        self.body.extend(raw[:self.LIMIT-len(self.body)])

    def admitted(self, result, cutoff, clock=time.monotonic):
        require(result.safe_to_release and result.status == "succeeded" and result.returncode == 0 and clock() < cutoff,
                "parent receipt admission despite failed, late or unconfirmed worker retirement")
        require(not self.overflow and self.body, "parent receipt missing or exceeded its fixed bound")
        record = unique_json(self.body)
        require(clock() < cutoff, "parent receipt validation crossed the absolute cutoff")
        return record


def emit_receipt(record):
    raw = encoded(record)
    require(0 < len(raw) <= CompleteReceipt.LIMIT, "receipt exceeds bounded worker channel")
    sys.stdout.buffer.write(raw)
    sys.stdout.buffer.flush()


def hard_io(cutoff, operation, call, *args, clock=time.monotonic):
    require(clock() < cutoff, f"deadline before {operation}")
    result = call(*args)
    require(clock() < cutoff, f"deadline after {operation}")
    return result


def scratch_entry(temp, tag, identity):
    stem = f"p330-r{identity['run_id']}-a{identity['run_attempt']}-"
    require(re.fullmatch(re.escape(stem)+r"[_0-9a-z]+", tag), "attempt-private scratch identity changed")
    return ordinary_dir(temp / tag)


def verify_child(name):
    folder = ordinary_dir(Path.cwd())
    require(folder.name == name, "wrong verification directory")
    request = receive(os.environ.get(ENVELOPE))
    require(read_json(folder / "request.json") == request, "stored worker request was changed")
    end = request.get("cutoff")
    now = time.monotonic()
    require(type(end) in (float,int) and math.isfinite(end) and now < end <= now + ARM_SECONDS,
            "no time for bounded receipt verification")
    identity, blobs = runtime_context(end)
    temp = ordinary_dir(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))
    private = scratch_entry(temp,folder.parent.name,identity)
    require(private == folder.parent, "verified receipt escaped attempt scratch")
    tool = request["toolchain"]
    require(active_tools(Path(tool["executable"])) == tool["files"], "verified active tools changed")
    checked_request(name, private, request, identity, blobs, tool)
    result = verify_result(folder, name, request)
    require(time.monotonic() < end, "worker receipt verification crossed the absolute cutoff")
    emit_receipt(result)


def intake_child(limit):
    end = float(limit)
    now = time.monotonic()
    require(math.isfinite(end) and now < end <= now + ARM_SECONDS, "no remaining intake custody budget")
    identity, blobs = runtime_context(end)
    tool = custody(identity)
    temp = ordinary_dir(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))
    private = Path(tempfile.mkdtemp(prefix=f"p330-r{identity['run_id']}-a{identity['run_attempt']}-", dir=temp))
    for name in ARMS:
        (private / name).mkdir()
    batch = {"identity":identity,"source_blobs":blobs,"toolchain":tool,"private_tag":private.name}
    save(private/"batch.json",batch)
    require(time.monotonic() < end, "attempt-private intake completed after its cutoff")
    emit_receipt({"batch":batch,"private":str(private)})


def intake_tool(owner, gate):
    import runner_budget as budget
    emit = CompleteReceipt()
    env = budget.child_environment(1)
    end = min(owner.work_end,time.monotonic()+ARM_SECONDS)
    argv = [sys.executable,"-B",str(ROOT / PATH),"--intake",str(end)]
    result = owned_call("custody",lambda: owner.call(
        "custody",owner.family(),argv,cwd=ROOT,env=env,phase="build",timeout=end-time.monotonic(),
        emit=emit.feed,emit_stderr=lambda _:None),gate)
    observed = emit.admitted(result,end)
    batch, private = observed["batch"], Path(observed["private"])
    identity = batch["identity"]
    require(identity["base_sha"] == BASE and identity["source_sha"] == os.environ["GITHUB_SHA"] and
            identity["pr_number"] == PR and identity["repository"] == REPOSITORY and
            identity["source_ref"] == BRANCH and identity["run_id"] == os.environ["GITHUB_RUN_ID"] and
            identity["run_attempt"] == os.environ["GITHUB_RUN_ATTEMPT"] and
            batch["private_tag"] == private.name and private.is_absolute(),
            "intake receipt escaped the exact parent attempt")
    return batch, private


def finish_child(tag, limit, discard=False):
    end = float(limit)
    now = time.monotonic()
    allowed = RETIRE_SECONDS if discard else WORK_SECONDS
    require(math.isfinite(end) and now < end <= now + allowed, "no remaining finalization budget")
    identity, blobs = runtime_context(end)
    temp = ordinary_dir(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))
    folder = scratch_entry(temp,tag,identity)
    batch = read_json(folder / "batch.json")
    require(batch["identity"] == identity and batch["source_blobs"] == blobs and
            batch["private_tag"] == tag, "wrong attempt scratch for finalization")
    if not discard:
        require(custody(identity) == batch["toolchain"], "source or active tool custody changed across proof")
    hard_io(end, "retired scratch removal", shutil.rmtree, folder)
    emit_receipt({"private_tag":tag, "retired_scratch_removed":True, "discard":discard,
                  "batch_sha256":sha(encoded(batch))})


def run_owned(private, owner, identity, blobs, tool, evidence, gate, slots, roots):
    import runner_budget as budget

    def action(name, allocated, family):
        gate.before()
        end = min(owner.work_end, time.monotonic() + ARM_SECONDS)
        folder = private / name
        request = arm_request(private, name, identity, blobs, tool, end)
        env = budget.child_environment(allocated)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env[ENVELOPE] = transport(request)
        control = ExitControl(sha(encoded(request)),name,family)
        argv = [sys.executable, "-B", str(ROOT / PATH)]
        row = evidence[name] = {}
        def invoke(mode, capture=None):
            phase = mode.removeprefix("--")
            row["phase"] = phase
            try:
                result = owned_call(name, lambda: owner.call(
                    name + "/" + phase, family, [*argv, mode, name],
                    cwd=folder, env=env, phase="build", timeout=end-time.monotonic(),
                    emit=(lambda _: None) if capture is None else capture.feed,
                    emit_stderr=control.feed if mode=="--arm" else (lambda _:None)),gate)
            except Exception as exc:
                observed = getattr(exc, "result", None)
                if control.first is not None:
                    row["observed_dxc_exit"] = control.first
                    row["primary"] = control.detail()
                if control.bad_frame:
                    row["secondary_control_failure"] = "unexpected bounded exit frame"
                if observed is not None:
                    row["retirement"] = {"safe": observed.safe_to_release, "empty": observed.tree_empty,
                        "streams_retired": observed.output_retired,
                        "secondary": [safe(reason, roots) for reason in observed.cleanup_faults]}
                    row["first_observed_output"] = {"stdout":safe(observed.tail,roots),
                                                    "stderr":safe(observed.stderr_tail,roots)}
                raise
            require(not control.bad_frame and control.first is None,
                    "an invalid exit control cannot accompany a successful arm")
            row[phase + "_retirement"] = {"safe": result.safe_to_release, "empty": result.tree_empty,
                                          "streams_retired": result.output_retired}
            return result
        invoke("--arm")
        require(time.monotonic() < end, "arm compiler retired after the work cutoff")
        capture = CompleteReceipt()
        verification = invoke("--verify", capture)
        # Verification includes independent rehash/structural reading in the
        # owned command. No parent disk reads happen after its retirement.
        member = capture.admitted(verification, end)
        require(member.get("arm") == name and member.get("request_sha256") == sha(encoded(request)),
                "verified receipt escaped its exact arm request")
        require(time.monotonic() < end, "checked arm receipt is late")
        row["result"] = member
        return member

    def task(name):
        return name, name, lambda allocated, family: action(name, allocated, family)

    return budget.run_independent_owned(tuple(map(task, ARMS)), owner=owner, max_workers=2, total=slots)


def close_owned_scratch(private, owner, gate, batch, discard=False):
    import bounded_build
    import runner_budget as budget

    env = budget.child_environment(1)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    capture = CompleteReceipt()
    family = owner.family()
    if discard:
        # Work has failed. Only safely retired arms reach this cleanup lane;
        # reserve a final second for retirement within the original hard end.
        end = min(owner.hard_end - 1,time.monotonic()+RETIRE_SECONDS-1)
        until = end + 1
        require(time.monotonic() < end, "no retirement envelope for private scratch cleanup")
        argv = [sys.executable, "-B", str(ROOT / PATH), "--discard", private.name, str(end)]
        command = lambda: bounded_build.run_command("discard",argv,cwd=ROOT,env=env,family=family,
            window=bounded_build.Window(end,until,owner.hard_end,1),
            emit=capture.feed,emit_stderr=lambda _:None)
    else:
        end = min(owner.work_end,time.monotonic()+ARM_SECONDS)
        argv = [sys.executable, "-B", str(ROOT / PATH), "--finish", private.name, str(end)]
        command = lambda: owner.call("finalize",family,argv,cwd=ROOT,env=env,phase="build",
            timeout=end-time.monotonic(),emit=capture.feed,emit_stderr=lambda _:None)
        until = end
    retired = owned_call("finalize",command,gate)
    expected = {"private_tag":private.name,"retired_scratch_removed":True,"discard":discard,
                "batch_sha256":sha(encoded(batch))}
    require(retired.status == "succeeded" and capture.admitted(retired,until) == expected,
            "retired private scratch was not removed inside its budget")


def evidence_child(limit):
    from debris_retained_geometry import Deadline, save_failure, seal

    end = float(limit)
    now = time.monotonic()
    require(math.isfinite(end) and now < end <= now + ARM_SECONDS, "no remaining observation writer budget")
    record = receive(os.environ.get(ENVELOPE))
    identity, blobs = runtime_context(end)
    require(record.get("role") == ROLE and record.get("selector") == SELECTOR and
            record.get("identity") == identity and record.get("source_blobs") == blobs,
            "observation writer rejected foreign attempt or source inputs")
    path = evidence_dir()/"observation.json"
    if path.exists() or linked(path):
        previous = read_json(path)
        require(previous.get("identity") == identity and previous.get("role") == ROLE and
                record.get("status") == "FAILED", "observation writer will not replace a foreign or success candidate")
    if record.get("status") == OBSERVED:
        require(record.get("qualification_gate") ==
                "exact successful stock focused-receipt.json and successful run/job are required",
                "cannot independently seal success from a candidate observation")
        seal(path,record,Deadline(end,"M4 bounded candidate observation"))
    else:
        require(record.get("status") == "FAILED", "no other observation disposition is admitted")
        hard_io(end,"failed observation installation",save_failure,path,record)
    emit_receipt({"observation_sha256":sha(encoded(record)),"status":record["status"]})


def owned_observation(owner, gate, record, failed=False):
    import bounded_build
    import runner_budget as budget

    env = budget.child_environment(1)
    env[ENVELOPE] = transport(record)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    capture = CompleteReceipt()
    family = owner.family()
    if failed:
        # Never borrow from upload time to write a failure. The first
        # cause has already reached the parent log if this cannot run.
        end = min(owner.hard_end-1,time.monotonic()+RETIRE_SECONDS-1)
        retired_by = end+1
        require(time.monotonic()<end, "no bounded failure observation writer window")
        argv = [sys.executable,"-B",str(ROOT/PATH),"--observation",str(end)]
        command = lambda: bounded_build.run_command("failure-observation",argv,cwd=ROOT,env=env,
            family=family,window=bounded_build.Window(end,retired_by,owner.hard_end,1),
            emit=capture.feed,emit_stderr=lambda _:None)
    else:
        end = min(owner.work_end,time.monotonic()+ARM_SECONDS)
        retired_by = end
        argv = [sys.executable,"-B",str(ROOT/PATH),"--observation",str(end)]
        command = lambda: owner.call("candidate-observation",family,argv,cwd=ROOT,env=env,
            phase="build",timeout=end-time.monotonic(),emit=capture.feed,emit_stderr=lambda _:None)
    retired = owned_call("observation",command,gate)
    ack = capture.admitted(retired,retired_by)
    require(ack == {"observation_sha256":sha(encoded(record)),"status":record["status"]},
            "owned observation writer did not acknowledge the exact bounded record")


def preserve_primary(exc, record, roots, cleanup, write, report=print):
    # This log uses no evidence file or private scratch. It comes before
    # either failable filesystem lane and remains when observation is absent.
    first = record.get("first_arm_failure") or safe(exc,roots)
    record["failure"]["first"] = first
    detail = first["detail"] if type(first) is dict else first
    if type(first) is dict and "worker_cause" in first:
        detail += "; " + first["worker_cause"]
    try:
        report("M4 PRIMARY: "+safe(detail,roots),flush=True)
    except Exception:
        # Even failing external logging cannot replace the original work error.
        pass
    problem = evidence_or_secondary(cleanup,report)
    if problem:
        record["scratch_cleanup_error"] = safe(problem,roots)
    evidence_or_secondary(write,report)


def test_two_neutral_fixed_row_join_arms_with_pinned_dxc():
    from debris_retained_geometry import Deadline
    import runner_budget as budget

    now = time.monotonic()
    outer = hard_cutoff(os.environ.get("NW_CI_FOCUSED_STARTED_MS"), time.time(), now)
    owner = budget.OwnedBuilds(WORK_SECONDS,20,ARM_SECONDS,RETIRE_SECONDS,
                              hard_end=min(outer,now+WORK_SECONDS+RETIRE_SECONDS))
    private, batch, gate = None, None, Retirement()
    record = {"role":ROLE,"selector":SELECTOR,"status":"FAILED",
              "claim":"two ordinary Work compiles, no shader execution, rendering, PSO, runtime or hardware",
              "ordered_arms":{}}
    roots = ROOT,os.environ.get("RUNNER_TEMP",""),os.environ.get("USERPROFILE","")
    phase = "stock-custody-and-private-intake"
    try:
        batch, private = intake_tool(owner,gate)
        identity, blobs, tool = (batch[key] for key in ("identity","source_blobs","toolchain"))
        record.update(identity=identity,source_blobs=blobs)
        record["toolchain"] = {k:v for k,v in tool.items() if k != "executable"}
        deadline = Deadline(owner.work_end,"M4 bounded compile")
        deadline.remaining(phase)
        slots = budget.hosted_build_slots()
        record["allocation"] = {"total_slots":slots,"workers":min(slots,2)}
        evidence = record["ordered_arms"]
        phase = "owned-work-arms"
        result = run_owned(private,owner,identity,blobs,tool,evidence,gate,slots,roots)
        record["outcomes"] = {arm.name:arm.status for arm in result.arms}
        faults = [asdict(arm.fault) for arm in result.arms if arm.fault]
        if faults:
            first = min(faults,key=lambda fault:fault["observed_at"])
            first["detail"] = safe(first["detail"],roots)
            arm_name = first["command"].split("/",1)[0]
            row = evidence.get(arm_name,{})
            if "observed_dxc_exit" in row:
                first["observed_dxc_exit"] = row["observed_dxc_exit"]
            fallback = row.get("first_observed_output",{}).get("stderr","")
            preserved = re.search(r"^first worker failure: ([^\r\n]+)",fallback,re.MULTILINE)
            if preserved:
                first["worker_cause"] = preserved[1]
            record["first_arm_failure"] = first
        result.require_success()
        require(not gate.unknown and len(evidence)==2, "cannot seal unretired compile arms")
        phase = "end-of-proof-binding"
        deadline.call(phase,close_owned_scratch,private,owner,gate,batch)
        private = None
        record["status"] = OBSERVED
        record["qualification_gate"] = "exact successful stock focused-receipt.json and successful run/job are required"
        phase = "owned-candidate-observation"
        deadline.call(phase,owned_observation,owner,gate,record)
    except Exception as exc:
        record["status"] = "FAILED"
        record["failure"] = {"phase":phase}
        def cleanup():
            if private is not None:
                if gate.unknown or batch is None or time.monotonic() >= owner.hard_end:
                    record["scratch"] = {"state":"private-quarantine","unconfirmed_arms":sorted(gate.unknown)}
                else:
                    try:
                        close_owned_scratch(private,owner,gate,batch,discard=True)
                    except Exception:
                        record["scratch"] = {"state":"private-quarantine","unconfirmed_arms":sorted(gate.unknown)}
                        raise
        def write():
            if batch is not None and not gate.unknown:
                owned_observation(owner,gate,record,failed=True)
        preserve_primary(exc,record,roots,cleanup,write)
        raise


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
            return rc, out, err, {}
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
        def fake(argv, *, cwd, log_dir, phase, roots, observed):
            calls.append(phase)
            out, err = Capture(), Capture()
            if phase == "version":
                out.feed((good + "\n").encode())
                return version_rc,out,err,{}
            assert Path(cwd) == folder and sha((folder/"work.hlsl").read_bytes()) == ARMS["small"].staged
            err.feed(b"deliberate portable stop before any actual DXC/container")
            return 7,out,err,{}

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


def test_portable_late_parent_receipt_never_admitted():
    import pytest
    from bounded_build import Result

    retired = Result("succeeded",0,None,(),True,True,b"")
    m = CompleteReceipt()
    m.feed(encoded({"arm":"small","good":True}))
    assert m.admitted(retired,90,clock=lambda:89.99)["good"] is True
    late = iter((89.99,90.01))
    with pytest.raises(ValueError,match="validation crossed"):
        m.admitted(retired,90,clock=lambda:next(late))
    with pytest.raises(ValueError,match="late or unconfirmed"):
        m.admitted(retired,90,clock=lambda:90.01)
    unsafe = Result("failed",0,None,("cleanup",),False,True,b"")
    with pytest.raises(ValueError,match="unconfirmed"):
        m.admitted(unsafe,90,clock=lambda:89.99)
    nonzero = Result("failed",17,None,(),True,True,b"")
    with pytest.raises(ValueError,match="failed, late"):
        m.admitted(nonzero,90,clock=lambda:89.99)
    flood = CompleteReceipt()
    flood.feed(b"Z"*(CompleteReceipt.LIMIT+1)+encoded({"arm":"small","good":True}))
    with pytest.raises(ValueError,match="fixed bound"):
        flood.admitted(retired,90,clock=lambda:89.99)
    late = iter((209.9,210.1))
    with pytest.raises(ValueError,match="deadline after retired scratch"):
        hard_io(210,"retired scratch removal",lambda:True,clock=lambda:next(late))


def test_portable_nonzero_compile_with_sink_and_evidence_errors(tmp_path, monkeypatch):
    import pytest

    class FakeProcess:
        def __init__(self):
            self.stdout = BytesIO(b"bounded out\n")
            self.stderr = BytesIO(b"first compiler diagnostic\n")
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass
        def wait(self):
            return 73

    original_save = save
    def sometimes_fails(path, value):
        if path.name.startswith("compile-") or value.get("code") == 73:
            raise OSError("injected snapshot failure")
        return original_save(path,value)
    monkeypatch.setattr(sys.modules[__name__],"save",sometimes_fails)
    with patch.object(subprocess,"Popen",return_value=FakeProcess()):
        rc,out,err,faults = live(("placeholder",),cwd=tmp_path,log_dir=tmp_path,phase="compile",roots=())
    assert rc == 73 and b"first compiler diagnostic" in err.tail
    assert set(faults) == {"stdout-spool","stderr-spool"}
    tool = {"executable":str(tmp_path/"dxc.exe"),"banner":"exact pinned DXC"}
    (tmp_path/"work.hlsl").write_bytes(b"case")
    c = Commands(tmp_path,tool,{"staged_hlsl_sha256":sha(b"case"),"staged_hlsl_bytes":4},
                 time.monotonic()+10,launch=lambda *args,**kw:(rc,out,err,faults),admit=lambda:True)
    c.version = ("exact pinned DXC","")
    c.rows = [{"code":0}]
    with pytest.raises(ValueError,match=r"compile failed \(exit 73\); stream/evidence faults are secondary"):
        c([tool["executable"],*FLAGS,"-Fo","work.dxil","work.hlsl"],
          cwd=str(tmp_path),capture_output=True,text=True,check=False)


def test_portable_parent_retains_nonzero_with_blocked_sink_and_failed_observation(tmp_path, monkeypatch, capsys):
    import pytest
    from bounded_build import BuildFamily, Result
    import runner_budget as budget
    from threading import Event

    scope = sys.modules[__name__]
    identity = {"run_id":"42","run_attempt":"1"}
    batch = {"identity":identity,"source_blobs":{},"toolchain":{"files":{}},"private_tag":tmp_path.name}
    events = []
    enter_sink, release_sink, control_received = Event(), Event(), Event()
    emitted = []
    dummy_job = []
    class FakeProcess:
        def __init__(self):
            self.stdout = BytesIO(b"blocked compiler stdout spool")
            self.stderr = BytesIO(b"same compiler, independent stderr spool")
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass
        def wait(self):
            assert enter_sink.wait(1), "spool was not blocked at the observed exit"
            return 73

    def blocked_save(*_):
        enter_sink.set()
        assert release_sink.wait(3), "test must not leave the blocked sink alive"

    class FakeOwner:
        def __init__(self,*args,**kwargs):
            self.work_end = time.monotonic()+15
            self.hard_end = self.work_end+RETIRE_SECONDS
        @staticmethod
        def clock():
            return time.monotonic()
        def family(self):
            return BuildFamily()
        def call(self,name,family,argv,*,cwd,env,phase,timeout,emit,emit_stderr):
            assert argv[-2] == "--arm"
            if name.startswith("max/"):
                family.fail(name,"portable-negative","inert second arm")
                raise budget.BoundedCommandFailure(Result("failed",31,family.first_fault,(),True,True,b""))
            token = sha(encoded(receive(env[ENVELOPE])))
            def notify(phase,rc):
                assert not release_sink.is_set(), "spool must remain blocked before control"
                def pipe(data):
                    # Foreign and incomplete frames cannot latch the owner.
                    emit_stderr(CONTROL_PREFIX + b"0"*64 + b" compile 12\n")
                    assert not family.first_fault
                    emit_stderr(data[:29])
                    assert not family.first_fault
                    emit_stderr(data[29:])
                    first = family.first_fault
                    assert first.phase == "dxc-exit" and first.detail == "exact DXC compile exited 73"
                    emit_stderr(data.replace(b" 73",b" 77"))
                    assert family.first_fault is first
                    control_received.set()
                    return len(data)
                report_exit(token,phase,rc,writer=pipe)
            def inner():
                live(("inert-dxc",),cwd=tmp_path,log_dir=tmp_path,phase="compile",roots=(),observed=notify)

            # This isn't the real Windows Job; the test explicitly simulates
            # retirement only after proving control arrival while sinks block.
            with patch.object(subprocess,"Popen",return_value=FakeProcess()), patch.object(scope,"save",blocked_save):
                worker = Thread(target=inner,daemon=True)
                worker.start()
                try:
                    assert control_received.wait(2)
                    assert worker.is_alive() and not release_sink.is_set()
                    dummy_job.append("control before mocked tree retirement")
                finally:
                    release_sink.set()
                    worker.join(2)
                assert not worker.is_alive()
            raise budget.BoundedCommandFailure(Result("failed",None,family.first_fault,(),True,True,b""))

    def cleanup(*args,**kwargs):
        out = capsys.readouterr().out
        assert "M4 PRIMARY: exact DXC compile exited 73" in out
        emitted.append(out)
        events.append("cleanup")
    def unavailable(*args,**kwargs):
        events.append("failed-observation")
        raise OSError("observation write denied")
    monkeypatch.setattr(budget,"OwnedBuilds",FakeOwner)
    monkeypatch.setattr(budget,"hosted_build_slots",lambda:1)
    monkeypatch.setattr(scope,"intake_tool",lambda *_:(batch,tmp_path))
    monkeypatch.setattr(scope,"close_owned_scratch",cleanup)
    monkeypatch.setattr(scope,"owned_observation",unavailable)
    monkeypatch.setenv("NW_CI_FOCUSED_STARTED_MS",str(int(time.time()*1000)))
    with pytest.raises(RuntimeError,match="exact DXC compile exited 73"):
        test_two_neutral_fixed_row_join_arms_with_pinned_dxc()
    assert dummy_job == ["control before mocked tree retirement"]
    assert events == ["cleanup","failed-observation"]
    assert "secondary evidence failure: observation write denied" in capsys.readouterr().out
    assert emitted and not (tmp_path/"observation.json").exists()


def test_portable_owned_writer_blocked_or_late_is_not_qualification(monkeypatch):
    import pytest
    import bounded_build
    import runner_budget as budget

    state = {"now":400.0,"kind":"blocked"}
    monkeypatch.setattr(sys.modules[__name__].time,"monotonic",lambda:state["now"])
    record = {"identity":{"run_id":"42","run_attempt":"1"},"status":OBSERVED}
    assert receive(transport(record)) == record and OBSERVED != "PASSED"
    class Owner:
        work_end = 410.0
        hard_end = 425.0
        def family(self):
            return bounded_build.BuildFamily(clock=lambda:state["now"])
        def call(self,name,family,argv,*,cwd,env,phase,timeout,emit,emit_stderr):
            assert name == "candidate-observation" and argv[-2] == "--observation"
            assert argv[-1] == "410.0" and timeout == 10.0
            assert receive(env[ENVELOPE]) == record
            if state["kind"] == "blocked":
                family.fail(name,"work-deadline","observation filesystem writer blocked")
                raise budget.BoundedCommandFailure(
                    bounded_build.Result("failed",None,family.first_fault,(),True,True,b""))
            emit(encoded({"observation_sha256":sha(encoded(record)),"status":OBSERVED}))
            state["now"] = 410.01
            return bounded_build.Result("succeeded",0,None,(),True,True,b"")
    gate = Retirement()
    with pytest.raises(budget.BoundedCommandFailure,match="writer blocked"):
        owned_observation(Owner(),gate,record)
    assert not gate.unknown
    state["kind"] = "late"
    with pytest.raises(ValueError,match="late"):
        owned_observation(Owner(),gate,record)
    assert state["now"] < Owner.hard_end

    def fail_writer(name,argv,*,cwd,env,family,window,emit,emit_stderr):
        assert name == "failure-observation" and window.work_end <= Owner.hard_end-1
        assert window.effective_hard_end == Owner.hard_end
        assert receive(env[ENVELOPE])["status"] == "FAILED"
        family.fail(name,"retirement","writer retirement unconfirmed")
        return bounded_build.Result("failed",None,family.first_fault,("retirement",),False,True,b"")
    monkeypatch.setattr(bounded_build,"run_command",fail_writer)
    state["now"] = 415.0
    with pytest.raises(ValueError,match="unconfirmed"):
        owned_observation(Owner(),gate,record|{"status":"FAILED"},failed=True)
    assert gate.unknown == {"observation"}


def check_archive_candidate_join(candidate, focus, run, job):
    """Structural join only; caller authenticates the provider ZIP/API separately."""
    identity = candidate.get("identity",{})
    require(candidate.get("status") == OBSERVED and candidate.get("role") == ROLE and
            candidate.get("selector") == SELECTOR, "candidate observation was not completed")
    require(identity.get("role") == "focused-tests" and identity.get("event") == "workflow_dispatch" and
            identity.get("repository") == REPOSITORY and identity.get("pr_number") == PR and
            identity.get("base_sha") == BASE and identity.get("source_ref") == BRANCH and
            all(type(identity.get(k)) is str and SHA.fullmatch(identity[k])
                for k in ("head_sha","source_sha","tree")) and
            identity["head_sha"] == identity["source_sha"], "wrong observation attempt identity")
    stages = {"setup":"passed","call":"passed","teardown":"passed"}
    require(focus.get("schema") == "nodewerk-focused-tests-v1" and focus.get("identity") == identity and
            type(focus.get("exit_code")) is int and focus["exit_code"] == 0 and
            focus.get("selection_failure",False) is None and focus.get("requested") == [SELECTOR] and
            focus.get("collected") == [SELECTOR] and focus.get("collection_skips") == [] and
            focus.get("results") == {SELECTOR:stages}, "matching successful stock singleton receipt required")
    require(type(run.get("id")) is int and str(run["id"]) == identity.get("run_id") and
            type(run.get("run_attempt")) is int and str(run["run_attempt"]) == identity.get("run_attempt") and
            run.get("head_sha") == identity["head_sha"] and run.get("head_branch") == BRANCH.removeprefix("refs/heads/") and
            run.get("path") == WORKFLOW and run.get("repository",{}).get("full_name") == REPOSITORY and
            run.get("event") == "workflow_dispatch" and run.get("status") == "completed" and
            run.get("conclusion") == "success", "matching successful provider run attempt required")
    require(job.get("run_id") == run["id"] and job.get("run_attempt") == run["run_attempt"] and
            job.get("head_sha") == run["head_sha"] and job.get("name") == "focused-tests" and
            job.get("status") == "completed" and job.get("conclusion") == "success",
            "matching successful provider Focused job required")


def test_portable_candidate_archive_cannot_upgrade_failed_or_foreign_receipt():
    import pytest
    identity = {"role":"focused-tests","event":"workflow_dispatch","repository":REPOSITORY,
                "pr_number":PR,"run_id":"7801","run_attempt":"4","base_sha":BASE,"source_ref":BRANCH,
                "source_sha":"b"*40,"head_sha":"b"*40,"tree":"c"*40}
    candidate = {"role":ROLE,"selector":SELECTOR,"status":OBSERVED,"identity":identity}
    focus = {"schema":"nodewerk-focused-tests-v1","identity":identity,
             "requested":[SELECTOR],"collected":[SELECTOR],"results":{SELECTOR:
                {"setup":"passed","call":"passed","teardown":"passed"}},
             "collection_skips":[],"selection_failure":None,"exit_code":0}
    run = {"id":7801,"run_attempt":4,"head_sha":"b"*40,"path":WORKFLOW,"repository":{"full_name":REPOSITORY},
           "head_branch":BRANCH.removeprefix("refs/heads/"),"event":"workflow_dispatch",
           "status":"completed","conclusion":"success"}
    job = {"name":"focused-tests","run_id":7801,"run_attempt":4,"head_sha":"b"*40,
           "status":"completed","conclusion":"success"}
    def join(stock, hosted_run=run, hosted_job=job):
        # Exercise the actual two JSON archive members and the structural
        # predicate; this does not authenticate synthetic local ZIP bytes.
        buf = BytesIO()
        with ZipFile(buf,"w") as archive:
            archive.writestr("evidence/perlin15-dxc/observation.json",encoded(candidate))
            if stock is not None:
                archive.writestr("focused-receipt.json",encoded(stock))
        with ZipFile(BytesIO(buf.getvalue())) as archive:
            observed = unique_json(archive.read("evidence/perlin15-dxc/observation.json"))
            exists = "focused-receipt.json" in archive.namelist()
            read = unique_json(archive.read("focused-receipt.json")) if exists else {}
        check_archive_candidate_join(observed,read,hosted_run,hosted_job)
    join(focus)
    for wrong in (None,focus|{"exit_code":1},focus|{"collected":[]},
                  focus|{"identity":identity|{"base_sha":"d"*40}},
                  focus|{"identity":identity|{"run_attempt":"3"}}):
        with pytest.raises(ValueError,match="stock singleton"):
            join(wrong)
    with pytest.raises(ValueError,match="provider run attempt"):
        join(focus,run|{"run_attempt":3})
    with pytest.raises(ValueError,match="provider Focused job"):
        join(focus,hosted_job=job|{"conclusion":"failure"})


def test_portable_stock_deadline_retires_real_fifo_blocked_observation_writer(tmp_path, monkeypatch):
    """Real process + real stage write; POSIX only substitutes stock OS handles."""
    import errno
    import signal
    from threading import Event
    import pytest
    import bounded_build
    import runner_budget as budget

    if sys.platform != "linux" or not hasattr(os,"mkfifo") or not Path("/proc/self/status").is_file():
        pytest.skip("portable FIFO and process-state probe require Linux")
    target = tmp_path/"observation.json"
    assert not target.exists()
    pending = tmp_path/".observation.json.pending"
    os.mkfifo(pending,0o600)
    # No reader is ever created; open(O_WRONLY) is deterministically blocked.
    with pytest.raises(OSError) as no_reader:
        os.open(pending,os.O_WRONLY|os.O_NONBLOCK)
    assert no_reader.value.errno == errno.ENXIO
    inherited = {"role":"focused-tests","base_sha":BASE}
    payload = {"role":ROLE,"selector":SELECTOR,"status":OBSERVED,"identity":inherited,"source_blobs":{},
               "qualification_gate":"exact successful stock focused-receipt.json and successful run/job are required"}
    program = """
import importlib.util
import os
from pathlib import Path
import sys
if os.read(0, 1) != b'G':
    raise SystemExit(125)
spec = importlib.util.spec_from_file_location('nw_m4_portable_fifo', sys.argv[1])
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)
from debris_retained_geometry import stage_receipt
import debris_retained_geometry as stock_seal
folder = Path(sys.argv[2])
def entered(path, record):
    if path != folder/".observation.json.pending" or not path.is_fifo():
        raise RuntimeError("not the exact unconsumed staging FIFO")
    os.write(2, b"inside stock stage_receipt: FIFO open is next\\n")
    stage_receipt(path, record)
    os.write(2, b"unexpected: blocked write returned\\n")
stock_seal.stage_receipt = entered
mod.runtime_context = lambda _end: ({"role":"focused-tests","base_sha":mod.BASE},{})
mod.evidence_dir = lambda: folder
mod.evidence_child(sys.argv[3])
"""
    started_write, observed_block, finished = Event(),Event(),Event()
    clocks, results, metrics = {},[],{}
    children = []

    class PosixChild:
        def __init__(self,argv,cwd,env):
            self.proc = subprocess.Popen([sys.executable,"-B","-c",program,argv[2],str(tmp_path),argv[-1]],
                cwd=cwd,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                close_fds=True,bufsize=0,start_new_session=True)
            self.output,self.error_output = self.proc.stdout,self.proc.stderr
            self.handle_closed = False
            children.append(self)
        def release_gate(self):
            assert self.proc.stdin.write(b"G") == 1
        def close_gate(self):
            self.proc.stdin.close()
        def poll(self):
            return self.proc.poll()
        def kill(self):
            self.proc.kill()
        def close_handle(self):
            assert self.proc.returncode is not None
            self.handle_closed = True

    class PosixJob:
        def assign(self,child):
            assert os.getpgid(child.proc.pid) == child.proc.pid
            self.child = child
        def active(self):
            self.child.poll()
            try:
                os.killpg(self.child.proc.pid,0)
            except ProcessLookupError:
                return 0
            return 1
        def terminate(self):
            try:
                os.killpg(self.child.proc.pid,signal.SIGKILL)
            except ProcessLookupError:
                pass
        def close(self):
            pass

    def observe():
        # The marker is emitted immediately inside stock seal's write
        # callback. Confirm the unique gated PID is in the Linux FIFO
        # wait channel, not merely about to call the staged write.
        if not started_write.wait(2):
            return
        proc = Path("/proc")/str(children[0].proc.pid)
        while not finished.is_set():
            try:
                waiting = (proc/"wchan").read_text().strip()
            except OSError:
                return
            if waiting in ("wait_for_partner","fifo_open"):
                clocks["blocked"] = time.monotonic()
                observed_block.set()
                return
            finished.wait(.005)

    raw_stderr = bytearray()
    def adapter(name,argv,*,cwd,env,family,window,emit,emit_stderr):
        assert name == "candidate-observation" and argv[-2] == "--observation"
        metrics["window"] = window
        def drain(raw):
            raw_stderr.extend(raw)
            if b"inside stock stage_receipt: FIFO open is next" in raw_stderr:
                clocks.setdefault("announced",time.monotonic())
                started_write.set()
            emit_stderr(raw)
        result = bounded_build._run(name,argv,cwd,env,family,window,emit,
                          job_factory=PosixJob,child_factory=PosixChild,emit_stderr=drain)
        results.append(result)
        return result

    # Exercise production OwnedBuilds.call + stock owner state machine and
    # the actual disposable writer/stock seal path. Only the host-specific
    # handles and exact authenticated Windows event are POSIX stand-ins.
    monkeypatch.setattr(budget.bounded_build,"run_command",adapter)
    watcher = Thread(target=observe,daemon=True)
    watcher.start()
    start = time.monotonic()
    owner = budget.OwnedBuilds(2.6,1,2.4,.8)
    gate = Retirement()
    try:
        with pytest.raises(budget.BoundedCommandFailure,match="work deadline"):
            owned_observation(owner,gate,payload)
        done = time.monotonic()
    finally:
        finished.set()
        watcher.join(1)
        for child in children:
            if child.proc.poll() is None:
                os.killpg(child.proc.pid,signal.SIGKILL)
                child.proc.wait(timeout=1)
    assert started_write.is_set() and observed_block.is_set(), (bytes(raw_stderr),clocks)
    result, window = results[0],metrics["window"]
    assert start <= clocks["announced"] <= clocks["blocked"] < window.work_end <= result.primary.observed_at
    assert result.primary.phase == "work-deadline" and done <= window.effective_hard_end
    assert result.returncode == -signal.SIGKILL and children[0].handle_closed
    assert result.tree_empty and result.output_retired and result.safe_to_release and not gate.unknown
    assert not target.exists() and pending.is_fifo()
    assert b"blocked write returned" not in raw_stderr
    print("POSIX FIFO owner: work cutoff %.3fs, retired %.3fs; no candidate observation" %
          (result.primary.observed_at-start,done-start),flush=True)


def test_portable_no_tool_for_drifted_counterfactual_or_stock_baseline(tmp_path, monkeypatch):
    import pytest
    import nw06_retained as retained
    from dataclasses import replace
    scope = sys.modules[__name__]
    with patch.object(scope,"ordinary_compile",side_effect=AssertionError("proof tool must not be called")):
        original = fixed_row_index
        for bad in ("seed-x","truncate"):
            monkeypatch.setattr(scope,"fixed_row_index",
                lambda source,x,y,variant: 11652 if variant == bad else original(source,x,y,variant))
            with pytest.raises(ValueError,match="discriminator changed"):
                controlled_compile("small",tmp_path,{},time.monotonic()+15)
        monkeypatch.setattr(scope,"fixed_row_index",original)
        lower = retained.lower_program
        def mutated(document):
            result = lower(document)
            if retained.read(document).image.perlin is None:
                roles = list(result.shaders)
                i = next(i for i,r in enumerate(roles) if r.generated.entry_point == "RetainedImageStore15CS")
                roles[i] = replace(roles[i],generated=replace(roles[i].generated, hlsl=roles[i].generated.hlsl+"\n// drift\n"))
                return replace(result,shaders=tuple(roles))
            return result
        monkeypatch.setattr(retained,"lower_program",mutated)
        with pytest.raises(ValueError,match="same-extent stock Store/Mip/INIT changed"):
            controlled_compile("small",tmp_path,{},time.monotonic()+15)


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[2] in ARMS and sys.argv[1] in ("--arm","--verify"):
            (execute_arm if sys.argv[1] == "--arm" else verify_child)(sys.argv[2])
        elif len(sys.argv) == 3 and sys.argv[1] in ("--intake","--observation"):
            (intake_child if sys.argv[1] == "--intake" else evidence_child)(sys.argv[2])
        elif len(sys.argv) == 4 and sys.argv[1] in ("--finish","--discard"):
            finish_child(sys.argv[2],sys.argv[3],discard=sys.argv[1] == "--discard")
        else:
            raise ValueError("not a supported exact Focused worker invocation")
    except Exception as error:
        # Keep the original stdout/stderr diagnostic in the outer Job pipe;
        # a private snapshot failure can add a note but never replace it.
        detail = safe(error, (ROOT,Path.cwd(),os.environ.get("RUNNER_TEMP",""),os.environ.get("USERPROFILE","")))
        if len(sys.argv) == 3 and sys.argv[1] == "--arm":
            evidence_or_secondary(lambda: save(Path.cwd()/"worker-failure.json",{"detail":detail}))
        print("first worker failure:",detail,file=sys.stderr,flush=True)
        raise SystemExit(1) from None
