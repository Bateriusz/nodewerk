"""Disposable #332 compile-only observation; not collected by default."""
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
import time
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
REL = "tests/pr_focused/m5a_work_dxc.py"
SELECTOR = REL + "::test_m5a_emitted_work_with_pinned_dxc"
REPO = "Bateriusz/nodewerk"
BRANCH = "refs/heads/dot/nw42-m5a-ordered-work-suffix"
WORKFLOW = ".github/workflows/pr-focused-tests.yml"
BASE = "616d6c492dc837dddf10fd4381efc2c545b39ed2"
OLD_HEAD = "79b317376422902097b1933a851cd137aada6b6c"
OLD_SELECTOR = "11de5b2d300a6a7d7eb1d177dcc5db4db7835f54"
R3_BASE = "34de937cfa89534d8719828bd0e69a573189fa0b"
OLD_BASE = "bb7edcd6e2dfb41fdc521dd2cbfe1858e7c14453"
R2_HEAD = "352404f0c04fec7a9a4a6d5ec69b07e5d3c3f3f9"
R2_SELECTOR = "443f1c7571dae69607ff118e1de09a932dc6eac1"
ZERO_BLOB = "0" * 40
CARRY = "4bcceb32629c163de46d90a6e00c9944811ce392"
REPAIRED_HELPER = "0120a65977fc17bb4e7623880e5e0282c3d79ce8"
# Exact old/new Git blob IDs, not filesystem hashes or path-only admission.
REVIEWED_PRODUCT = {
    "docs/nw06-retained-images.md": ("ae8cd76c2014dcf699e74c57c4a21d0afebbac72", "b7c0a8fc31d48481db07a8baf741e4fefff4d54a"),
    "schemas/nw06-operator-contracts.schema.json": ("350399663f09d7cf4cbf203e3eadec2b57f84c52", "3601e95c974aca869378d57a2d3b4570ec2dd0dd"),
    "schemas/nw06-operator-contracts.v1.json": ("4b0971efc63e05b0a260f844e4c1361abf165f44", "3fb5eb1aa7c535a310a83beebed886c3c402c0c1"),
    "src/graph/nw_graph.cpp": ("fd117455a817ff5ea5281ffdde4891f49551fd0d", "c1d90c1329f0ee7269bfeb785f1c624074a78203"),
    "tests/test_nw06_perlin15.py": ("4d652419e34bb9feb89d870be7a3e2d07b00d99d", "0cfe362ccaede2c293ebe63b0d803eecd27fbc5c"),
    "tests/test_nw06_work_suffix15.py": ("0000000000000000000000000000000000000000", "872b9e3d9c50e4e7ca4dca86f5a96c0af3f022e3"),
    "tools/nw06_retained_contract.py": ("724c5bdfde5b6a62533c218ab68b543990dba963", "2129f3ce5dc832ac6fba5f60bf6e81765201dfba"),
    "tools/nw06_work_chain15.py": ("dbc0ac36cc75d4b5b4046e1f1a9b928456c1f5df", "6a5770cb78c2872f7091580b58ef1c8b4131a7e2"),
}
PRODUCT = "5c6ffe5bc2cbdf96e013bcb49b7ad7f4e8294cdf"
FIRST_HELPER = "d5df75337d406974afa12362ca134b6886f3b79e"
FAILED_HELPER = "1544b16b2286432f299035b3c7e0a06417eeb259"
MAIN_REF = "refs/heads/main"
ROLE = "nw42-m5a-work-compile.v1"
PROFILE = "nw.common.d3d12.fl12_0.sm6_0.v1"
ENTRY, TARGET, FAMILY = "RetainedImageWorkCS", "cs_6_0", "compute.nw06.retained_init.v3"
FLAGS = ("-T", TARGET, "-E", ENTRY, "-HV", "2021", "-O2", "-Qstrip_reflect", "-Qstrip_debug")
PINS, VERSIONS = "tools/nw01/toolchain-sources.json", "tools/nw01/tool-version-identities.json"
ARCHIVE = "e2627f004f0f9424d8c71ea1314d04f38c5a5096884ae9217f1f18bd320267b5"
TOOLS = ("dxc.exe", "dxcompiler.dll", "dxil.dll")
GRAPH_SHA = "dbee83c666a1dc7b18c7cba85ad6a2581ced9a77d6ee3af56bf870c9c09ba692"
WORK_SHA = "c0f5f6b44be0601addad7f6694178b5d70c14e99dbbf355556c5670fa535ed4a"
CRLF_SHA = "9366f71ba13ede0b23c7e03844f3485ccf079f6b6b8f1e183f93e337668ee71e"
HLSL_CAP, DXIL_CAP, ARCHIVE_CAP, LOG_CAP = 256 << 10, 8 << 20, 64 << 20, 8192
JOB, WORK, RETIRE, FINALIZE, UPLOAD = 1200, 120, 15, 15, 210
SHA = re.compile(r"[a-f0-9]{40}")
NUM = re.compile(r"[1-9][0-9]{0,19}")


INCOMING = {
    "CMakeLists.txt": ("345ca72cfc2e0de8cc1db1cb7c94f36aa9b79a8d", "c82cc30e6d6c4a6d8dab29b03bc89b846ffa4618"),
    "fixtures/nwp-frame-color-resolve/cross_reader.py": ("0000000000000000000000000000000000000000", "6e533282eb27f401be27232d5b6d5a8056adeb25"),
    "fixtures/nwp-frame-color-resolve/package_reader.cpp": ("0000000000000000000000000000000000000000", "f07adfeb7286518ad4d8bda114fd1ff6747c08ac"),
    "samples/candytron/README.md": ("58e984bdf03b33c8ba33b433a097d8062dd1f272", "caf55660c981985daf3852eb1f00a55b467cb61a"),
    "samples/candytron/SOURCE-MAP.md": ("7334bb2b97495b0fc65f4cb570b8b792339c0f69", "d3950643a1e4943b26f0374d16c19b9da6e86f3d"),
    "samples/candytron/blau_raum_fxs.nwgraph": ("2b6f80b09ee1e23867bdcca2782fd0e42bd46b09", "434c41d751d2699a085f1f6333c1656ab9014116"),
    "samples/candytron/rotate_josie_fx.nwgraph": ("b3f69a2c6f592ace5be4c878db9600b1c3b63e3e", "8ed7090157272cc80a9587db441fc34c86a64af1"),
    "samples/debris-village-study/README.md": ("a3a168c49a0bda2b16a7b41f3a3c810492f3ef6c", "c0e885b38e027f24f83944159046810ee4eb279a"),
    "samples/debris-village-study/greet-04.nwgraph": ("5e1d9d1fa42a3e8ed84b927505d44f9bad66dc39", "e8d9d9522f23564b7917caf76541655f6295431b"),
    "samples/nw45-stairwell/passage.nwgraph": ("15a8ff4f3af13498f504644b5c6a7e7fd45b0085", "1793eb3b2bdf4b3177d1ed65508cb1c3b473aa45"),
    "samples/nw45-stairwell/wood-side.nwgraph": ("552cedd681497efb4e67092cb78b395cf01dc7e8", "49502dafb00284ce2be93ad0403915a69777ce52"),
    "src/package/nwp_format.cpp": ("13c94996b4929580a1d1b023f292e4b0e9aabec1", "bea8c26f6bb6bd74d666759af493d3cc38897535"),
    "src/package/nwp_frame_color_digest.h": ("0000000000000000000000000000000000000000", "4ec6fa97c88388b9189a1cb63a4c04a178558565"),
    "src/package/nwp_frame_color_resolve.cpp": ("0000000000000000000000000000000000000000", "1cfca65dd533bdd270eb989ccd4208972d8a9df4"),
    "src/package/nwp_frame_color_resolve.h": ("0000000000000000000000000000000000000000", "9e456845b2ebeb7f3d2cd07caba0ce347813ef8d"),
    "tests/test_nw06_frame_color_resolve.py": ("0000000000000000000000000000000000000000", "4fcd8e0c902443c9fa692a4b9bda82d9797e7500"),
    "tools/nw11_build_bundle.py": ("baf121072cb6a6bdb0988e45d9fc339300770cdf", "cde68859d1b8d7050ef93373d54261cbcd60368c"),
    "tools/nw13_physical_film.py": ("1fbea808ae310458b233da33b576cf41357aff27", "b99e9841dc816dcc4d7840d240ab6caaa925625d"),
    "tools/nwp_frame_color_resolve.py": ("0000000000000000000000000000000000000000", "f2ddd59941ca413dced3084005f1718c44814957"),
    "tools/nwp_package.py": ("70121d1fb5e2d60249bfa9db963073951c3131b6", "aeea6ec7285e91442946e8e07ccba54abbbee158"),
}


def imports():
    for part in ("tools", "tools/ci", "tests"):
        path = str(ROOT / part)
        if path not in sys.path:
            sys.path.insert(0, path)


def require(ok, message):
    if not ok:
        raise ValueError(f"M5a compile proof: {message}")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def ordinary(path):
    return not path.is_symlink() and not getattr(path, "is_junction", lambda: False)()


def read(path, cap):
    require(ordinary(path) and path.is_file() and 0 < path.stat().st_size <= cap, "file extent or kind")
    with path.open("rb") as f:
        raw = f.read(cap + 1)
    require(0 < len(raw) == path.stat().st_size <= cap, "file extent changed")
    return raw


def json_file(path):
    from production_distribution import object_json
    return object_json(read(path, 256 << 10))


def source_work():
    from nw03_compiler import emit_semantic_graph_text, parse_graph_text
    from nw06_retained import lower_program
    from test_nw06_work_suffix15 import bgra, graph, table, work_at_neutral_origin

    text = emit_semantic_graph_text(graph())
    doc, diagnostics = parse_graph_text(text)
    require(not diagnostics and doc is not None and doc.profile_id == PROFILE and
            digest(text.encode("utf-8")) == GRAPH_SHA, "ordinary neutral graph changed")
    roles = tuple(r.generated for r in lower_program(doc).shaders
                  if r.generated.entry_point.startswith("RetainedImage"))
    require(tuple(s.entry_point for s in roles) ==
            (ENTRY, "RetainedImageStore15CS", *("RetainedImageMip15CS",) * 4),
            "ordinary Work/Store/mip role roster changed")
    shader = roles[0]
    raw = shader.hlsl.encode("utf-8")
    require((shader.target, shader.family, shader.thread_group) == (TARGET, FAMILY, (64, 1, 1)) and
            0 < len(raw) <= HLSL_CAP and b"\r" not in raw and shader.hlsl_sha256 == digest(raw) == WORK_SHA,
            "wrong exact Work target, family, source or extent")
    words = table(shader.hlsl, "ToneCurveSuffix")
    rgba, coverage = work_at_neutral_origin(shader.hlsl)
    require(words == tuple(16 * j for j in range(1025)) + tuple(40 * j for j in range(1025)) and
            (bgra(rgba), coverage) == ((3932, 3472, 2005, 32766), 3673), "dual-Tone Work witness changed")
    # Prove the emitted calls consume the distinct tables, not only that both
    # spans exist. These controls re-evaluate text on CPU; no substituted shader
    # is submitted to DXC.
    aliases = {}
    for operand, wrong, value in (("Pre", "Post", (5552, 4822, 3085, 32766)),
                                  ("Post", "Pre", (1573, 1389, 802, 32766))):
        target = f"c=ToneWork{operand}(c,65536u);"
        require(shader.hlsl.count(target) == 1, "unique Tone call required")
        found = work_at_neutral_origin(shader.hlsl.replace(target, f"c=ToneWork{wrong}(c,65536u);"))[0]
        require(bgra(found) == value, "wrong-table substitution did not discriminate")
        aliases[operand] = value
    return shader, text, {"profile": doc.profile_id, "entry": ENTRY, "target": TARGET,
                          "family": FAMILY, "thread_group": [64, 1, 1], "extent": [16, 16],
                          "tone_words": [1025, 1025], "texel_bgra15": list(bgra(rgba)),
                          "tone_alias_bgra15": aliases, "squared_distance_index_q15": coverage}


def archive_custody(snapshot, hashes, expected_pin):
    require(expected_pin == ARCHIVE and digest(snapshot) == ARCHIVE, "stock DXC archive pin differs")
    expected = {f"bin/x64/{n}": n for n in TOOLS}
    seen = set()
    with ZipFile(BytesIO(snapshot)) as archive:
        require(len(archive.infolist()) <= 1024, "archive inventory bound")
        for item in archive.infolist():
            name = expected.get(item.filename.replace("\\", "/").casefold())
            if name is None:
                continue
            require(name not in seen and not stat.S_ISLNK(item.external_attr >> 16) and
                    not item.is_dir() and 0 < item.file_size <= ARCHIVE_CAP, "unsafe pinned archive member")
            with archive.open(item) as f:
                require(hashlib.file_digest(f, "sha256").hexdigest() == hashes.get(name), "active DXC member differs")
            seen.add(name)
    require(seen == set(TOOLS), "missing pinned DXC distribution members")


def stock_context(deadline):
    import development
    require(sys.platform == "win32" and os.environ.get("GITHUB_ACTIONS") == "true" and
            os.environ.get("GITHUB_JOB") == "focused-tests" and
            os.environ.get("GITHUB_WORKFLOW_REF") == f"{REPO}/{WORKFLOW}@{BRANCH}", "only exact Windows stock Focused")

    def git_output(root, *args):
        return subprocess.check_output(["git", *args], cwd=root, text=True,
                                       timeout=min(20, deadline.remaining("git " + args[0])))

    def git(root, *args):
        return git_output(root, *args).strip()

    with patch.object(development, "git", git):
        identity = development.context(ROOT)
        selectors = development.selectors(os.environ["FOCUSED_TESTS_JSON"], ROOT)
        require(development.focused_workload(ROOT, identity, selectors, "windows") == "native-serial",
                "stock singleton must use native-serial")
    source = identity["source_sha"]
    event = json_file(Path(os.environ["GITHUB_EVENT_PATH"]))
    require(identity["repository"] == REPO == event["repository"]["full_name"] and
            identity["role"] == "focused-tests" and identity["event"] == "workflow_dispatch" and
            identity["pr_number"] == 332 and identity["source_ref"] == BRANCH and
            identity["base_sha"] == BASE and source == identity["head_sha"] == os.environ.get("GITHUB_WORKFLOW_SHA") and
            all(NUM.fullmatch(identity[k]) for k in ("run_id", "run_attempt")) and
            SHA.fullmatch(identity["tree"]) and selectors == [SELECTOR] and
            event["inputs"] == {"pr": "332", "source": source, "runner": "windows",
                                "tests": os.environ["FOCUSED_TESTS_JSON"]}, "unexpected Focused identity or input")
    require(git(ROOT, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD",
            "expected detached Focused checkout")
    check_history_and_inventory(git, source)
    check_remote_refs(git_output, source)
    return {**identity, "selector": SELECTOR}


def nul_rows(raw):
    require(raw.endswith("\0"), "truncated Git roster")
    return raw[:-1].split("\0")


def raw_git_delta(git, before, after):
    raw = git(ROOT, "diff-tree", "--no-commit-id", "--raw", "--full-index", "--no-abbrev",
              "-r", "--no-renames", "-z", before, after)
    rows = nul_rows(raw)
    require(len(rows) % 2 == 0, "malformed raw Git delta")
    entries = {}
    for header, path in zip(rows[::2], rows[1::2]):
        match = re.fullmatch(r":([0-7]{6}) ([0-7]{6}) ([a-f0-9]{40}) ([a-f0-9]{40}) ([AM])", header)
        require(match and path and path not in entries, "invalid, renamed or duplicate raw Git delta row")
        entries[path] = match.groups()
    return entries


def regular_delta(old, new):
    return ("000000" if old == ZERO_BLOB else "100644", "100644",
            old, new, "A" if old == ZERO_BLOB else "M")


def check_raw_roster(delta, expected, helper_before, label):
    require(set(delta) == {REL, *expected}, f"wrong {label} raw path roster")
    require(all(delta[path] == regular_delta(old, new) for path, (old, new) in expected.items()),
            f"wrong {label} raw mode, object or status")
    helper_after = delta[REL][3]
    require(helper_after not in (ZERO_BLOB, R2_SELECTOR, OLD_SELECTOR) and
            delta[REL] == regular_delta(helper_before, helper_after), f"wrong {label} regular helper delta")
    return helper_after


def check_history_and_inventory(git, source):
    def parents(commit):
        return git(ROOT, "show", "-s", "--format=%P", commit)

    def changes(before, after):
        return git(ROOT, "diff-tree", "--no-commit-id", "--name-status", "-r", "--no-renames", before, after)

    require(parents(source) == f"{OLD_HEAD} {BASE}", "wrong exact Focused successor parents")
    require(parents(OLD_HEAD) == f"{R2_HEAD} {R3_BASE}", "wrong R3 parents")
    require(parents(R2_HEAD) == CARRY and parents(CARRY) == f"{REPAIRED_HELPER} {OLD_BASE}" and
            parents(REPAIRED_HELPER) == FAILED_HELPER and parents(FAILED_HELPER) == FIRST_HELPER and
            parents(FIRST_HELPER) == PRODUCT, "wrong historical helper parents")
    carried = changes(REPAIRED_HELPER, CARRY)
    require(changes(CARRY, R2_HEAD) == "M\t" + REL and carried and
            all(row.split("\t")[-1] != REL for row in carried.splitlines()) and
            changes(FAILED_HELPER, REPAIRED_HELPER) == "M\t" + REL and
            changes(FIRST_HELPER, FAILED_HELPER) == "M\t" + REL and
            changes(PRODUCT, FIRST_HELPER) == "A\t" + REL and
            changes(PRODUCT, REPAIRED_HELPER) == "A\t" + REL, "wrong disposable-only commit history")

    # The two raw comparisons have different preimages and independent closed
    # rosters. Both must identify the same new regular selector object.
    carry_helper = check_raw_roster(raw_git_delta(git, OLD_HEAD, source), INCOMING, OLD_SELECTOR, "carry")
    base_helper = check_raw_roster(raw_git_delta(git, BASE, source), REVIEWED_PRODUCT, ZERO_BLOB, "current-main")
    require(carry_helper == base_helper, "raw comparisons disagree on helper identity")

    expected = {REL: base_helper,
                **{path: pair[1] for path, pair in REVIEWED_PRODUCT.items()},
                **{path: pair[1] for path, pair in INCOMING.items()}}
    rows = nul_rows(git(ROOT, "ls-tree", "-r", "-z", source, "--", *expected))
    roster = {}
    for row in rows:
        meta, sep, path = row.partition("\t")
        require(sep and path in expected and path not in roster and
                re.fullmatch(r"100644 blob [a-f0-9]{40}", meta), "wrong regular Git blob type, mode or path")
        roster[path] = meta.removeprefix("100644 blob ")
    require(roster == expected, "wrong retained object identity or missing path")

def check_remote_refs(git_output, source):
    require(git_output(ROOT, "remote", "get-url", "origin").strip() in
            (f"https://github.com/{REPO}", f"https://github.com/{REPO}.git"),
            "unexpected authoritative remote")
    rows = git_output(ROOT, "ls-remote", "--exit-code", "--refs", "origin", MAIN_REF, BRANCH)
    # Compare both authoritative refs in a single bounded snapshot.
    expected = [BASE + "\t" + MAIN_REF, source + "\t" + BRANCH]
    require(sorted(rows.removesuffix("\n").split("\n")) == sorted(expected),
            "authoritative main or source ref moved, missing or ambiguous")


def check_precompile_refs(deadline, source):
    def git_output(root, *args):
        return subprocess.check_output(["git", *args], cwd=root, text=True,
                                       timeout=min(20, deadline.remaining("precompile " + args[0])))

    check_remote_refs(git_output, source)

def executable_custody(identity):
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    cache = temp / "nw01-download-cache"
    require(ordinary(cache) and cache == Path(os.environ["NW01_DOWNLOAD_CACHE"]).resolve(strict=True),
            "not the stock bootstrap download cache")
    exe = Path(shutil.which("dxc.exe") or "invalid")
    require(exe.is_absolute() and ordinary(exe) and exe.name.casefold() == "dxc.exe", "no active stock DXC")
    exe = exe.resolve(strict=True)
    path = temp / "nw01-bootstrap-provenance.json"
    provenance = json_file(path)
    tool = provenance["tools"]["DXC"]
    declared = Path(tool["executable"])
    when = datetime.fromisoformat(provenance["generated_at_utc"])
    require(provenance["schema_version"] == "1" and provenance["source_commit"] == identity["source_sha"] and
            tool["expected_version"] == "1.8.2407" and ordinary(declared) and declared.resolve(strict=True) == exe and
            when.tzinfo is not None and int(os.environ["NW_CI_FOCUSED_STARTED_MS"]) / 1000 <= when.timestamp() <= time.time(),
            "foreign stock bootstrap provenance")
    hashes = active_tools(exe)
    archive_custody(read(cache / "DXC.zip", ARCHIVE_CAP), hashes, json_file(ROOT / PINS)["dxc"]["sha256"])
    rules = json_file(ROOT / VERSIONS)
    banner = rules["dxc"]["1.8.2407"]["reported_banner"] + " (416fab6b5); dxil.dll: 1.8(101.8.2407.12)"
    return exe, banner, {"version": "1.8.2407", "archive_sha256": ARCHIVE, "members": hashes,
                         "bootstrap_sha256": digest(read(path, 256 << 10)), "banner": banner,
                         "pins_blob_bytes_sha256": digest(read(ROOT / PINS, 256 << 10)),
                         "identity_rules_sha256": digest(read(ROOT / VERSIONS, 256 << 10))}


def active_tools(exe):
    return {name: digest(read(exe.with_name(name), 32 << 20)) for name in TOOLS}


def ordinary_compile(shader, folder, executable, banner, deadline, run=subprocess.run, *, before_compile=None):
    import nw03_compiler as compiler
    import offline_shader_pack as stock_pack

    flags = [*FLAGS, "-Fo", "work.dxil", "work.hlsl"]
    records = []

    def observe(argv, *, cwd=None, **_kwargs):
        require(len(records) < 2, "unexpected ordinary compiler command")
        version = not records
        tail = ["--version"] if version else flags
        require(argv == [str(executable), *tail] and
                (cwd is None if version else Path(cwd).resolve() == folder),
                "ordinary compiler argv or cwd changed")
        if not version:
            require(digest(read(folder / "work.hlsl", HLSL_CAP)) == CRLF_SHA and
                    not (folder / "work.dxil").exists(), "staged Work changed or stale DXIL")
            if before_compile is not None:
                before_compile()
        phase = "version" if version else "compile"
        start = time.monotonic()
        print(f"START M5a DXC {phase}", flush=True)
        with tempfile.TemporaryFile(dir=folder) as out, tempfile.TemporaryFile(dir=folder) as err:
            result = run(argv, cwd=folder, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                         check=False, timeout=min(60, deadline.remaining(phase)))
            print(f"END M5a DXC {phase} exit={result.returncode}", flush=True)
            out.seek(0)
            err.seek(0)
            stdout, stderr = out.read(LOG_CAP+1), err.read(LOG_CAP+1)
        require(result.returncode == 0 and max(len(stdout), len(stderr)) <= LOG_CAP,
                f"DXC {phase} failed or exceeded its evidence bound (exit {result.returncode})")
        if version:
            require((stdout+b"\n"+stderr).decode().strip() == banner, "pinned DXC banner differs")
        else:
            require((folder / "work.dxil").stat().st_size <= DXIL_CAP, "DXIL extent before stock validation")
        records.append(dict(argv=[TOOLS[0], *tail], exit=0, elapsed=round(time.monotonic()-start, 3),
                            stdout_sha256=digest(stdout), stderr_sha256=digest(stderr)))
        return subprocess.CompletedProcess(argv, 0, stdout.decode(), stderr.decode())

    adapter = SimpleNamespace(run=observe)
    with patch.object(compiler, "subprocess", adapter), patch.object(stock_pack, "subprocess", adapter):
        result = compiler.compile_generated_shader(shader, folder / "work.dxil",
                    dxc_executable=str(executable), optimization="O2")
    require(len(records) == 2 and result["dxc_flags"] == list(FLAGS) and
            result["hlsl_sha256"] == WORK_SHA and result["is_test_container"] is False and
            result["validation"]["shader_model"] == TARGET and
            result["blob"] == read(folder / "work.dxil", DXIL_CAP), "real stripped stock Work validation differs")
    return records


def locations():
    run, attempt = (os.environ[k] for k in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    require(NUM.fullmatch(run) and NUM.fullmatch(attempt), "exact provider run and attempt required")
    root = ROOT / "build"
    out = root / "pr-focused/evidence"
    require(root.resolve() == root and out.resolve() == out and
            all(ordinary(p) for p in (root, out.parent, out)), "linked proof evidence area")
    return root / f"m5a-work-{run}-{attempt}.pending", out / "m5a-work-dxc"


def worker(expiry):
    from debris_retained_geometry import Deadline
    from focused_native_setup import seal

    now = time.monotonic()
    require(now < expiry <= now + WORK, "worker has no bounded parent window")
    deadline = Deadline(expiry, "M5a bounded Work")
    identity = stock_context(deadline)
    staged, destination = locations()
    require(not staged.exists() and not destination.exists(), "proof scratch and evidence must be fresh")
    staged.mkdir(parents=True, exist_ok=False)
    shader, graph, facts = source_work()
    exe, banner, tool = executable_custody(identity)
    commands = ordinary_compile(shader, staged, exe, banner, deadline,
                                before_compile=lambda: check_precompile_refs(deadline, identity["source_sha"]))
    require(active_tools(exe) == tool["members"], "compiler distribution moved after compile")
    require(digest(read(staged / "work.hlsl", HLSL_CAP)) == CRLF_SHA, "staged Work changed after compile")
    dxil = read(staged / "work.dxil", DXIL_CAP)
    (staged / "neutral.nwgraph").write_text(graph, encoding="utf-8", newline="\n")
    record = {**facts, "claim": "one real compile; no shader execution or device",
              "status": "COMPILE_OBSERVED_PENDING_STOCK_RECEIPT", "identity": identity,
              "product_head": PRODUCT, "graph_sha256": GRAPH_SHA, "hlsl_sha256": WORK_SHA,
              "staged_hlsl_sha256": CRLF_SHA, "dxil_sha256": digest(dxil),
              "dxil_bytes": len(dxil), "validated": "stock stripped non-test cs_6_0 DXIL",
              "toolchain": tool, "commands": commands}
    (staged / "compile-observation.json").write_text(json.dumps(record, sort_keys=True, allow_nan=False)+"\n",
                                                     encoding="utf-8", newline="\n")
    require(stock_context(deadline) == identity, "exact Focused identity moved before seal")
    seal(staged, ROLE, identity, deadline)


def test_m5a_emitted_work_with_pinned_dxc():
    imports()
    from ci import bounded_build as b
    from debris_retained_geometry import Deadline
    start = os.environ.get("NW_CI_FOCUSED_STARTED_MS", "")
    require(re.fullmatch(r"[0-9]{13}", start) and sys.platform == "win32", "stock Windows Focused clock required")
    now = time.monotonic()
    age = time.time() - int(start) / 1000
    require(0 <= age and age + WORK + RETIRE + FINALIZE + UPLOAD <= JOB, "insufficient stock job budget")
    staged, destination = locations()
    require(not staged.exists() and not destination.exists(), "fresh exact-attempt proof output required")
    # Only the stock Windows Job owner starts the proof. Its DXC children never
    # detach from that Job; stdout is not the success artifact.
    end = now + WORK
    window = b.Window(end, end + RETIRE, end + RETIRE, RETIRE)
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    result = b.run_command("m5a-work", [sys.executable, "-IB", __file__, "_worker", str(end)],
                           cwd=ROOT, env=env, family=b.BuildFamily(), window=window)
    require(result.status == "succeeded" and result.returncode == 0 and result.safe_to_release,
            f"compile observation not retired successfully ({result.status}, exit {result.returncode})")
    finalize = Deadline(window.effective_hard_end + FINALIZE, "M5a candidate finalization")
    required = {"work.hlsl", "work.dxil", "neutral.nwgraph", "compile-observation.json", "ci-payload.json"}
    names = finalize.call("inventory retired output", lambda: {p.name for p in staged.iterdir()})
    require(names == required and ordinary(staged), "retired evidence roster differs")
    finalize.call("prepare Focused evidence directory", destination.parent.mkdir, parents=True, exist_ok=True)
    finalize.call("publish retired candidate", staged.rename, destination)
    print("M5a Work compile candidate retained; exact successful stock receipt still required", flush=True)


def check_ref_guards(shader, graph, facts):
    import focused_native_setup
    source, tree = "a" * 40, "b" * 40
    base_row, head_row = BASE + "\t" + MAIN_REF, source + "\t" + BRANCH
    exact = head_row + "\n" + base_row + "\n"
    moved = "c" * 40 + "\t" + BRANCH + "\n" + base_row + "\n"
    registry = json.dumps({"schema": "nodewerk-focused-workloads-v1", "workloads": []})
    helper = "d" * 40
    history_cmd = ("diff-tree", "--no-commit-id", "--name-status", "-r", "--no-renames")
    raw_cmd = ("diff-tree", "--no-commit-id", "--raw", "--full-index", "--no-abbrev", "-r", "--no-renames", "-z")
    carry_delta, base_delta = (*raw_cmd, OLD_HEAD, source), (*raw_cmd, BASE, source)
    inventory = ("ls-tree", "-r", "-z", source, "--", REL, *REVIEWED_PRODUCT, *INCOMING)

    def fake_delta_row(path, before, after):
        if before == ZERO_BLOB:
            return f":000000 100644 {before} {after} A\0{path}\0"
        return f":100644 100644 {before} {after} M\0{path}\0"

    carry_helper = fake_delta_row(REL, OLD_SELECTOR, helper)
    base_helper = fake_delta_row(REL, ZERO_BLOB, helper)
    carry_rows = carry_helper + "".join(fake_delta_row(path, *pair) for path, pair in INCOMING.items())
    base_rows = base_helper + "".join(fake_delta_row(path, *pair) for path, pair in REVIEWED_PRODUCT.items())
    tree_rows = (
        f"100644 blob {helper}\t{REL}\0"
        + "".join(f"100644 blob {pair[1]}\t{path}\0"
                  for path, pair in {**REVIEWED_PRODUCT, **INCOMING}.items())
    )
    fixed_git = {("rev-parse", "HEAD"): source, ("rev-parse", "HEAD^{tree}"): tree,
                 ("rev-parse", "--abbrev-ref", "HEAD"): "HEAD",
                 ("status", "--porcelain", "--untracked-files=no"): "",
                 ("show", "HEAD:ci/focused-workloads.v1.json"): registry,
                 ("diff", "--name-only", "--no-renames", "-z", BASE, "HEAD"):
                     "\0".join((REL, *REVIEWED_PRODUCT)) + "\0",
                 ("show", "-s", "--format=%P", source): f"{OLD_HEAD} {BASE}",
                 ("show", "-s", "--format=%P", OLD_HEAD): f"{R2_HEAD} {R3_BASE}",
                 ("show", "-s", "--format=%P", R2_HEAD): CARRY,
                 ("show", "-s", "--format=%P", CARRY): f"{REPAIRED_HELPER} {OLD_BASE}",
                 ("show", "-s", "--format=%P", REPAIRED_HELPER): FAILED_HELPER,
                 ("show", "-s", "--format=%P", FAILED_HELPER): FIRST_HELPER,
                 ("show", "-s", "--format=%P", FIRST_HELPER): PRODUCT,
                 (*history_cmd, CARRY, R2_HEAD): "M\t" + REL,
                 (*history_cmd, REPAIRED_HELPER, CARRY): "M\tsamples/theta/long_runway.nwgraph",
                 (*history_cmd, FAILED_HELPER, REPAIRED_HELPER): "M\t" + REL,
                 (*history_cmd, FIRST_HELPER, FAILED_HELPER): "M\t" + REL,
                 (*history_cmd, PRODUCT, FIRST_HELPER): "A\t" + REL,
                 (*history_cmd, PRODUCT, REPAIRED_HELPER): "A\t" + REL,
                 carry_delta: carry_rows, base_delta: base_rows, inventory: tree_rows,
                 ("remote", "get-url", "origin"): f"https://github.com/{REPO}.git"}
    direct = ("show", "-s", "--format=%P", source)
    carry = ("show", "-s", "--format=%P", CARRY)
    historic = ("show", "-s", "--format=%P", REPAIRED_HELPER)
    incoming_old, incoming_new = INCOMING["CMakeLists.txt"]
    _, product_blob = REVIEWED_PRODUCT["src/graph/nw_graph.cpp"]
    overrides = {
        "wrong-r3-parents": (("show", "-s", "--format=%P", OLD_HEAD), f"{R3_BASE} {R2_HEAD}", "wrong R3 parents"),
        "wrong-parent": (direct, f"{REPAIRED_HELPER} {BASE}", "wrong exact Focused successor"),
        "reverse-parent": (direct, f"{BASE} {OLD_HEAD}", "wrong exact Focused successor"),
        "extra-parent": (direct, f"{OLD_HEAD} {BASE} {PRODUCT}", "wrong exact Focused successor"),
        "reverse-carry": (carry, f"{OLD_BASE} {REPAIRED_HELPER}", "wrong historical helper parents"),
        "wrong-carry-base": (carry, f"{REPAIRED_HELPER} {BASE}", "wrong historical helper parents"),
        "wrong-history": (historic, FIRST_HELPER, "wrong historical helper parents"),
        "extra-historical-path": ((*history_cmd, FIRST_HELPER, FAILED_HELPER),
                                  "M\t" + REL + "\nM\tother", "wrong disposable-only"),
        "extra-carry-path": (carry_delta, carry_rows + fake_delta_row("other", ZERO_BLOB, helper),
                             "wrong carry raw path roster"),
        "renamed-carry-path": (carry_delta, carry_rows.replace(" M\0", " R100\0", 1), "renamed or duplicate"),
        "duplicate-carry-path": (carry_delta, carry_rows + carry_helper, "renamed or duplicate"),
        "forged-incoming-preimage": (carry_delta, carry_rows.replace(incoming_old, "e" * 40), "wrong carry raw mode"),
        "forged-incoming-blob": (carry_delta, carry_rows.replace(incoming_new, "f" * 40), "wrong carry raw mode"),
        "forged-prior-helper": (carry_delta, carry_rows.replace(OLD_SELECTOR, "f" * 40), "wrong carry regular helper"),
        "nonregular-incoming": (carry_delta, carry_rows.replace(f"100644 {incoming_old}", f"120000 {incoming_old}"),
                                "wrong carry raw mode"),
        "truncated-base-roster": (base_delta, base_rows[:-1], "truncated Git roster"),
        "extra-current-main-path": (base_delta, base_rows + fake_delta_row("other", ZERO_BLOB, helper),
                                    "wrong current-main raw path roster"),
        "wrong-independent-helper": (base_delta, base_rows.replace(helper, "e" * 40),
                                     "raw comparisons disagree on helper identity"),
        "helper-mode": (base_delta, base_rows.replace(":000000 100644", ":000000 100755", 1),
                        "wrong current-main regular helper"),
        "product-status": (base_delta, base_rows.replace(f"{product_blob} M", f"{product_blob} A"),
                           "wrong current-main raw mode"),
        "product-blob": (base_delta, base_rows.replace(product_blob, "f" * 40), "wrong current-main raw mode"),
        "helper-type": (inventory, tree_rows.replace("100644 blob", "100644 tree", 1), "wrong regular Git blob"),
        "tree-product-hash": (inventory, tree_rows.replace(product_blob, "f" * 40), "wrong retained object identity"),
    }
    with tempfile.TemporaryDirectory(prefix="m5a-portable-refs-") as raw_dir:
        folder = Path(raw_dir).resolve()
        event = folder / "event.json"
        tests = json.dumps([SELECTOR])
        event.write_text(json.dumps({"repository": {"full_name": REPO},
                    "inputs": {"pr": "332", "source": source, "runner": "windows", "tests": tests}}),
                         encoding="utf-8")
        env = {"GITHUB_ACTIONS": "true", "GITHUB_JOB": "focused-tests", "GITHUB_SHA": source,
               "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_EVENT_PATH": str(event),
               "GITHUB_WORKFLOW_REF": f"{REPO}/{WORKFLOW}@{BRANCH}", "GITHUB_WORKFLOW_SHA": source,
               "GITHUB_REF": BRANCH, "GITHUB_REPOSITORY": REPO, "GITHUB_RUN_ID": "1",
               "GITHUB_RUN_ATTEMPT": "1", "FOCUSED_TESTS_JSON": tests,
               "NW_CI_CONTEXT": json.dumps({"source_sha": source, "head_sha": source, "base_sha": BASE,
                   "source_ref": BRANCH, "repository": REPO, "pr_number": 332, "run_id": "1",
                   "run_attempt": "1", "role": "focused-tests"})}
        bad_main = head_row + "\n" + "e" * 40 + "\t" + MAIN_REF + "\n"
        cases = (
            ("exact", (exact, exact, exact)),
            *((case, ()) for case in overrides),
            ("stale-head", (moved,)),
            ("missing-branch", (base_row + "\n",)), ("missing-main", (head_row + "\n",)),
            ("duplicate", (exact + head_row + "\n",)),
            ("extra", (exact + "e" * 40 + "\trefs/heads/extra\n",)),
            ("stale-main", (bad_main,)),
            ("stale-precompile-head", (exact, moved)),
            ("stale-precompile-main", (exact, bad_main)),
            ("stale-preseal-head", (exact, exact, moved)),
            ("stale-preseal-main", (exact, exact, bad_main)),
        )
        for index, (case, snapshots) in enumerate(cases):
            staged, destination = folder / f"pending-{index}", folder / f"evidence-{index}"
            observed, compile_calls = [], []

            def git(argv, *, cwd, text, timeout):
                require(argv[0] == "git" and cwd == ROOT and text and 0 < timeout <= 20,
                        "unbounded or foreign git command")
                args = tuple(argv[1:])
                if case in overrides and args == overrides[case][0]:
                    return overrides[case][1]
                if args[0] != "ls-remote":
                    return fixed_git[args]
                require(args == ("ls-remote", "--exit-code", "--refs", "origin", MAIN_REF, BRANCH),
                        "main and source must share one authoritative lookup")
                observed.append(args)
                return snapshots[len(observed)-1]

            def compile_fixture(_shader, output, *_args, before_compile):
                before_compile()
                compile_calls.append(output)
                require(len(observed) == 2, "compile without immediate ref recheck")
                (output / "work.hlsl").write_bytes(shader.hlsl.replace("\n", "\r\n").encode())
                (output / "work.dxil").write_bytes(b"fixture bytes, not a DXIL observation")
                return []

            expiry = time.monotonic() + 10
            with (patch.dict(os.environ, env, clear=True), patch.object(sys, "platform", "win32"),
                  patch.object(subprocess, "check_output", git),
                  patch.object(focused_native_setup, "seal") as seal_observed,
                  patch.dict(globals(), locations=lambda: (staged, destination),
                             source_work=lambda: (shader, graph, facts),
                             executable_custody=lambda _: (folder / "test-double", "fixture", {"members": {}}),
                             active_tools=lambda _: {}),
                  patch(__name__ + ".ordinary_compile", side_effect=compile_fixture) as compile_observed):
                # The substitute never invokes Git or a tool and its deliberately
                # non-DXIL files can never become success evidence.
                if case == "exact":
                    worker(expiry)
                else:
                    try:
                        worker(expiry)
                    except ValueError as exc:
                        reason = overrides[case][2] if case in overrides else "authoritative main or source ref"
                        require(reason in str(exc), "wrong ref failure boundary")
                    else:
                        raise AssertionError(f"{case} reported a success")
                require(len(observed) == len(snapshots) and
                        compile_observed.call_count == int(case == "exact" or case.startswith("stale-pre")) and
                        len(compile_calls) == int(case == "exact" or case.startswith("stale-preseal-")) and
                        staged.exists() == (case == "exact" or case.startswith(("stale-precompile-", "stale-preseal-"))) and
                        seal_observed.call_count == int(case == "exact") and
                        not (staged / "ci-payload.json").exists() and not destination.exists(),
                        f"{case} crossed the wrong proof boundary")
        return len(cases)

def check_portable():
    shader, graph, facts = source_work()
    require(digest(shader.hlsl.replace("\n", "\r\n").encode()) == CRLF_SHA and
            digest(graph.encode()) == GRAPH_SHA and facts["tone_words"] == [1025, 1025],
            "normalized/staged source identity differs")
    ref_controls = check_ref_guards(shader, graph, facts)
    # Small sealed archive and custody mutation; this never reaches DXC.
    mem = BytesIO()
    contents = {name: name.encode() for name in TOOLS}
    with ZipFile(mem, "w") as archive:
        for name, value in contents.items():
            archive.writestr("bin/x64/" + name, value)
    sample = mem.getvalue()
    pin = digest(sample)
    hashes = {name: digest(raw) for name, raw in contents.items()}
    with patch.dict(globals(), ARCHIVE=pin):
        archive_custody(sample, hashes, pin)
        for actual, stems, expected in ((sample, {**hashes, "dxil.dll": "0"*64}, "member"),
                                         (sample+b"x", hashes, "archive pin")):
            try:
                archive_custody(actual, stems, pin)
            except ValueError as exc:
                require(expected in str(exc), "wrong archive negative")
            else:
                raise AssertionError("incorrect archive passed")
    # Exercise the actual stock compiler-to-adapter path with a deliberately
    # failing test double before any result is reported. Emulate only Windows
    # text staging; no DXC binary is needed and the mock cannot certify a blob.
    from debris_retained_geometry import Deadline
    expected_banner = "fixture DXC 1.8.2407"
    with tempfile.TemporaryDirectory(prefix="m5a-portable-commands-") as raw_dir:
        folder = Path(raw_dir).resolve()
        tool = folder / "dxc.exe"
        write_text = Path.write_text

        def windows_stage(path, data, *args, **kwargs):
            if path == folder / "work.hlsl":
                kwargs["newline"] = "\r\n"
            return write_text(path, data, *args, **kwargs)

        for case in ("wrong-banner", "moved-after-version", "compile-failure"):
            observed = []

            def fail_compile(argv, *, stdout, **kwargs):
                observed.append(argv[1:])
                if argv[-1] == "--version":
                    stdout.write(("wrong" if case == "wrong-banner" else expected_banner).encode())
                    return subprocess.CompletedProcess(argv, 0)
                return subprocess.CompletedProcess(argv, 41)

            def check_before_process():
                require(case != "moved-after-version", "authoritative ref moved after staged Work and version")

            try:
                with patch.object(Path, "write_text", windows_stage):
                    ordinary_compile(shader, folder, tool, expected_banner,
                                     Deadline(time.monotonic()+10, "portable adapter"), run=fail_compile,
                                     before_compile=check_before_process)
            except ValueError as exc:
                requirement = {"wrong-banner": "banner differs", "moved-after-version": "ref moved",
                               "compile-failure": "exit 41"}[case]
                require(requirement in str(exc), "wrong command rejection")
            else:
                raise AssertionError("incorrect compile reported a success")
            expect = [["--version"]]
            if case == "compile-failure":
                expect.append([*FLAGS, "-Fo", "work.dxil", "work.hlsl"])
            require(observed == expect and not (folder / "work.dxil").exists(), "unexpected tool call")
        # A zero exit must reach the real baseline validator. The test-only
        # cs_6_0 payload must fail there for its signature, never an override.
        import nw03_compiler as compiler
        from nw04_fixture import make_dxil_container

        fixture = make_dxil_container()

        def synthetic_compile(argv, *, stdout, cwd, **kwargs):
            if argv[-1] == "--version":
                stdout.write(expected_banner.encode())
            else:
                (cwd / "work.dxil").write_bytes(fixture)
            return subprocess.CompletedProcess(argv, 0)

        with (patch.object(Path, "write_text", windows_stage),
              patch.object(compiler, "validate_dxil_container", wraps=compiler.validate_dxil_container) as validate):
            try:
                ordinary_compile(shader, folder, tool, expected_banner,
                                 Deadline(time.monotonic()+10, "portable validation"), run=synthetic_compile)
            except compiler.CompilerError as exc:
                require(isinstance(exc.__cause__, ValueError) and
                        "Rejected unit-test synthetic blake2s DXBC container" in str(exc.__cause__),
                        "wrong baseline DXIL rejection")
            else:
                raise AssertionError("synthetic DXIL passed the real compile path")
            validate.assert_called_once_with(fixture, allow_test_container=False, reject_debug_reflection=True)
    print(json.dumps({"profile": PROFILE, "entry": ENTRY, "target": TARGET, "flags": FLAGS,
                      "graph_sha256": GRAPH_SHA, "hlsl_sha256": WORK_SHA,
                      "staged_hlsl_sha256": CRLF_SHA, "facts": facts, "ref_controls": ref_controls}, sort_keys=True))


if __name__ == "__main__":
    imports()
    if sys.argv[1:] == ["check-portable"]:
        check_portable()
    elif len(sys.argv) == 3 and sys.argv[1] == "_worker":
        worker(float(sys.argv[2]))
    else:
        raise SystemExit("use the exact stock Focused selector")

