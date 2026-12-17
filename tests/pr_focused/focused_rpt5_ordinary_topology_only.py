"""Disposable #300 ordinary Common producer. No player, default discovery or automatic dispatch.

After a separately released Windows singleton succeeds, independently check out that
exact selector commit on Linux and run this file as:
  python focused_rpt5_ordinary_topology_only.py receive RUN ATTEMPT ARTIFACT PINNED_LINUX_DXC
The optional GH_TOKEN is used only by the download process, never by the verifier.
"""
from datetime import datetime
import hashlib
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
import time
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
PATH = "tests/pr_focused/focused_rpt5_ordinary_topology_only.py"
NODE = PATH + "::test_rpt5_ordinary_topology_only"
ANCHOR = "fe5f5cff3908c2ba46cb3b35cf8a94c982bf078a"
BASE = "5c322c3cc9f4fa7f7b9414e671630d875deb06c8"
REPO = "Bateriusz/nodewerk"
BRANCH = "dot/nw290-immutable-raster-mesh-topology"
WORKFLOW = ".github/workflows/pr-focused-tests.yml"
SOURCE = "9d5b414d12e25a6535b7853184fdb147369076c2cc86af45ddd4b6747d8af896"
SLUG = "rpt5-ordinary-topology-only"
ROLE = SLUG + ".v1"
PREFIX = "evidence/" + SLUG + "/"
WORK, RETIRE, FINALIZE, UPLOAD = 650, 20, 60, 180
OUTER, INNER, JSON_CAP = 34 * 1024**2, 32 * 1024**2, 256 * 1024
TOOLS = {"template", "nw02", "checker", "cache", "dxc.exe", "dxcompiler.dll", "dxil.dll"}


def imports():
    # Keep collection inert; script entry points also work under Python -I.
    for path in (ROOT / "tests", ROOT / "tools", ROOT / "tools/ci"):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))


def need(ok, why):
    if not ok:
        raise ValueError("ordinary topology: " + why)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path, cap):
    need(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= cap, "file extent")
    with path.open("rb") as f:
        data = f.read(cap + 1)
    need(0 < len(data) == path.stat().st_size <= cap, "file changed")
    return data


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, timeout=10).decode().strip()


def candidate():
    head = git("rev-parse", "HEAD")
    need(re.fullmatch(r"[a-f0-9]{40}", head) and git("show", "-s", "--format=%P", head) == "5b3b91db2e7c0789be1feba6bef14fcee862283e"
         and not git("status", "--porcelain", "--untracked-files=no")
         and git("diff-tree", "--no-commit-id", "--name-status", "-r", ANCHOR, head) == "A\t" + PATH
         and git("ls-tree", head, "--", PATH).startswith("100644 blob "), "wrong selector checkout/delta")
    return head, git("rev-parse", "HEAD^{tree}")


def graph():
    from offline_rpt5_sealed_linux import topology_only_source_text
    data = topology_only_source_text().encode("utf-8")
    need(len(data) == 8615 and sha(data) == SOURCE, "reviewed 96x96 topology-only graph changed")
    return data


def request(suffix, *, download_token=None, timeout=10):
    from urllib.request import build_opener, Request
    from delivery_receipt import BASE as API, NoCredentialRedirect
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "nodewerk-focused-ordinary"}
    if download_token:
        headers["Authorization"] = "Bearer " + download_token
    return build_opener(NoCredentialRedirect).open(Request(API + "/repos/" + REPO + suffix,
                                                    headers=headers), timeout=timeout)


def metadata(suffix):
    from production_distribution import object_json
    with request(suffix) as f:
        raw = f.read(JSON_CAP + 1)
    need(0 < len(raw) <= JSON_CAP, "provider metadata extent")
    return object_json(raw)


def instant(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    need(dt.tzinfo is not None, "provider timestamp without zone")
    return dt.timestamp()


def draft(head):
    row = metadata("/pulls/300")
    need(row["number"] == 300 and row["state"] == "open" and row["draft"] is True
         and row["head"]["repo"]["full_name"] == row["base"]["repo"]["full_name"] == REPO
         and (row["head"]["ref"], row["head"]["sha"], row["base"]["ref"], row["base"]["sha"])
         == (BRANCH, head, "main", BASE), "stale or foreign PR")


def job(run, attempt, state, head):
    listing = metadata(f"/actions/runs/{run}/attempts/{attempt}/jobs?per_page=2")
    need(listing["total_count"] == 1 and len(listing["jobs"]) == 1, "not a singleton job")
    row, = listing["jobs"]
    need(row["name"] == "focused-tests" and str(row["run_id"]) == run and str(row["run_attempt"]) == attempt
         and row["head_sha"] == head and "windows-2025" in row["labels"] and row["status"] == state
         and row["conclusion"] == ("success" if state == "completed" else None), "wrong provider job")
    return row


def valid_id(value):
    return type(value) is str and re.fullmatch(r"[1-9][0-9]{0,19}", value)


def context():
    from start004_focused import selected_context
    from production_distribution import object_json
    ctx = selected_context(NODE)
    event = object_json(read(Path(os.environ["GITHUB_EVENT_PATH"]), JSON_CAP))
    inputs = event["inputs"]
    need(set(inputs) == {"source", "tests", "runner", "pr"} and inputs["pr"] == "300"
         and inputs["runner"] == "windows" and inputs["source"] == ctx["head_sha"]
         and json.loads(inputs["tests"]) == [NODE] and event["ref"] in (BRANCH, "refs/heads/"+BRANCH)
         and event["repository"]["full_name"] == REPO, "foreign or multiple original dispatch inputs")
    need(ctx["repository"] == REPO and ctx["pr_number"] == 300 and ctx["base_sha"] == BASE
         and ctx["source_ref"] == "refs/heads/" + BRANCH and os.environ.get("GITHUB_WORKFLOW_REF") ==
         REPO + "/" + WORKFLOW + "@" + ctx["source_ref"] and valid_id(ctx["run_id"])
         and valid_id(ctx["run_attempt"]), "wrong stock invocation")
    return ctx


def allocation():
    from ci import runner_budget as b
    from ci.native_budget import host_sample
    cpu = b.allocation()["workers"]
    need(all(os.environ.get(key) == str(cpu) for key in
             (b.ENV, "CMAKE_BUILD_PARALLEL_LEVEL", "CTEST_PARALLEL_LEVEL")), "stock CPU flags differ")
    h = host_sample()
    slots = b.hosted_build_slots()
    a = dict(cpu=cpu, total=h.ram_total_bytes, available=h.ram_available_bytes, slots=slots)
    check_allocation(a)
    return a


def check_allocation(a):
    from ci.runner_budget import memory_limited_slots
    need(set(a) == {"cpu", "slots", "available", "total"}
         and all(type(x) is int and x > 0 for x in a.values()) and a["available"] <= a["total"]
         and a["slots"] == memory_limited_slots(a["cpu"], a["total"], a["available"]), "CPU/RAM lease differs")


def environment(root, slots):
    # Only the activated toolchain, ordinary Windows system paths and stock
    # source identity cross the build boundary, not runner credentials or flags.
    names = """PATH PATHEXT SYSTEMROOT WINDIR SYSTEMDRIVE COMSPEC PROGRAMDATA PROGRAMFILES PROGRAMFILES(X86)
    PROGRAMW6432 USERPROFILE LOCALAPPDATA APPDATA INCLUDE LIB LIBPATH VCINSTALLDIR VCTOOLSINSTALLDIR
    VCTOOLSVERSION WINDOWSSDKDIR WINDOWSSDKVERSION WINDOWSSDKVERBINPATH UCRTVERSION UNIVERSALCRTSDKDIR
    PROCESSOR_ARCHITECTURE NUMBER_OF_PROCESSORS GITHUB_ACTIONS GITHUB_JOB GITHUB_EVENT_NAME GITHUB_EVENT_PATH GITHUB_SHA
    GITHUB_REF GITHUB_REPOSITORY GITHUB_RUN_ID GITHUB_RUN_ATTEMPT GITHUB_WORKFLOW_REF NW_CI_CONTEXT
    FOCUSED_TESTS_JSON RUNNER_TEMP""".split()
    env = {k: os.environ[k] for k in names if k in os.environ}
    for key in ("CL", "_CL_", "LINK", "_LINK_", "CMAKE_GENERATOR", "CMAKE_TOOLCHAIN_FILE"):
        need(not os.environ.get(key), "ambient build flag override")
    tmp = root / "tmp"
    tmp.mkdir()
    env.update(TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp), NW_CI_CPU_SLOTS=str(slots),
               CMAKE_BUILD_PARALLEL_LEVEL=str(slots), CTEST_PARALLEL_LEVEL=str(slots))
    return env


def native(root, work_end):
    import focused_native_setup as setup
    from start004_focused import release_setup, RELEASE_SETUP_SECONDS
    from ci import release_inputs
    import nw03_compiler as compiler
    import nw05_export as exporter
    import nwp_package as nwp
    from raster_subdivision_verify import stage_ordinary_zip

    ctx = context()
    slots = setup.runner_budget.build_slots()
    setup.native._command_deadline = min(work_end - 30, time.monotonic() + RELEASE_SETUP_SECONDS)
    print("NW300 phase: private release setup", flush=True)
    release_setup(root, root, ctx, setup.native._command_deadline - 20)
    record = setup.read(root / "release-setup.json")
    tools = record["tools"]
    need(record["identity"] == ctx and record["slots"] == slots and set(tools) == TOOLS,
         "unauthenticated release setup")
    cutoff = setup.guard.Deadline(work_end - 30, "private export")
    setup.guard.verify_tools(tools, cutoff)
    source, exported, specialized = (root / name for name in ("source.nwgraph", "export", "specialized"))
    source.write_bytes(graph())
    helper = Path(tools["nw02"]["path"])
    print("NW300 phase: ordinary Common export", flush=True)
    with compiler._verified_nw02_executable(helper, root, expected_hash=tools["nw02"]["sha256"]), \
            exporter.bounded_ci_native_build(slots):
        result = exporter.export_graph(source, exported, dxc_executable=tools["dxc.exe"]["path"],
                                       settings=exporter.ExportSettings(player_template=tools["template"]["path"],
                                                                        specialized_build_root=str(specialized)))
    need(set(result.artifacts) == {nwp.COMMON_PROFILE_ID}, "not one Common export")
    cache = release_inputs.cache_entries(specialized)
    need(cache["NW05_FROZEN_EMBEDDED_SPECIALIZATION"][1] == "OFF" and
         cache["NW_CI_SPECIALIZED_LINK_THREADS"][1] == str(slots), "specialized link flags differ")
    setup.guard.verify_tools(tools, cutoff)
    cutoff.remaining("leave 30 seconds for ordinary staging")
    zipped = root / "ordinary.zip"
    print("NW300 phase: staging four original files", flush=True)
    stage_ordinary_zip(source, exported, zipped, source_sha256=SOURCE, expires=work_end)
    inner = read(zipped, INNER-1)
    config = record["build"]
    keys = set(release_inputs.EXPECTED) | {"NW_BUILD_AUDIO", "NW_CI_FAST_BUILD"}
    build = dict(tools=config["tools"], effective={k:config["effective"].get(k, "OFF") for k in keys})
    pin = ROOT / "benchmarks/toolchain-manifest.v1.json"
    (root / "facts.json").write_text(json.dumps(dict(setup_seconds=record["seconds"], slots=slots,
        build=build, pins_sha256=sha(pin.read_bytes()),
        tools={k: v["sha256"] for k, v in tools.items()}, inner_size=len(inner), inner_sha256=sha(inner))))


def check_facts(facts):
    from ci import release_inputs
    from production_distribution import verify_build_facts
    need(set(facts) == {"setup_seconds", "slots", "tools", "inner_size", "inner_sha256", "build", "pins_sha256"}
         and type(facts["setup_seconds"]) in (int, float) and 0 < facts["setup_seconds"] <= 210
         and type(facts["slots"]) is int and facts["slots"] >= 1 and
         type(facts["inner_size"]) is int and 0 < facts["inner_size"] < INNER and
         re.fullmatch("[a-f0-9]{64}", facts["inner_sha256"]) and set(facts["tools"]) == TOOLS and
         all(re.fullmatch("[a-f0-9]{64}", d) for d in facts["tools"].values()), "invalid producer projection")
    need(set(facts["build"]["effective"]) == set(release_inputs.EXPECTED) | {"NW_BUILD_AUDIO", "NW_CI_FAST_BUILD"}
         and facts["pins_sha256"] == sha((ROOT / "benchmarks/toolchain-manifest.v1.json").read_bytes()),
         "foreign toolchain contract")
    verify_build_facts(facts["build"], {"source": ANCHOR}, ROOT, native=True)
    need(facts["build"]["tools"]["NW_DXC_EXECUTABLE"] == facts["tools"]["dxc.exe"], "two compiler identities")


def test_rpt5_ordinary_topology_only():
    imports()
    from ci import bounded_build as b
    import focused_native_setup as setup
    from production_distribution import object_json
    ctx = context()
    head, tree = candidate()
    need((head, tree) == (ctx["source_sha"], ctx["tree"]), "source changed")
    draft(head)
    provider = job(ctx["run_id"], ctx["run_attempt"], "in_progress", head)
    marker = os.environ["NW_CI_FOCUSED_STARTED_MS"]
    need(re.fullmatch(r"[0-9]{13}", marker), "invalid start marker")
    job_start = instant(provider["started_at"])
    now, mono = time.time(), time.monotonic()
    need(job_start <= int(marker)/1000 <= now, "inconsistent job clocks")
    job_end = mono + 1200 - (now - job_start)
    a = allocation()
    base = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    need(not base.is_relative_to(ROOT), "scratch inside checkout")
    name = f"nw300-{ctx['run_id']}-{ctx['run_attempt']}-"
    private = Path(tempfile.mkdtemp(prefix=name, dir=base))
    dst = ROOT / "build/pr-focused/evidence" / SLUG
    staging = ROOT / "build" / ("." + name + "staging")
    need(not any(dst.parents[1].glob("*")) and not dst.exists() and not staging.exists() and dst.resolve() == dst and staging.resolve() == staging,
         "unfresh evidence destination")
    try:
        env = environment(private, a["slots"])
        start = time.monotonic()
        need(start+WORK+RETIRE+FINALIZE+UPLOAD <= job_end, "insufficient stock 20-minute job budget")
        work_end = start + WORK
        win = b.Window(work_end, work_end+RETIRE, job_end-FINALIZE-UPLOAD, RETIRE)
        print(f"START #300 ordinary Common: slots={a['slots']} work={WORK}s retirement={RETIRE}s", flush=True)
        phases = {b"NW300 phase: " + name for name in
                  (b"private release setup", b"ordinary Common export", b"staging four original files")}
        def progress(raw):
            for line in raw.splitlines():
                if line in phases:
                    print(line.decode("ascii"), flush=True)
        result = b.run_command("ordinary-common", [sys.executable, "-IB", __file__, "_native", private, str(work_end)],
                               cwd=private, env=env, family=b.BuildFamily(), window=win, emit=progress)
        need(result.status == "succeeded" and result.returncode == 0 and result.safe_to_release,
             "owned export failed: " + (result.primary.phase if result.primary else result.status))
        print("END #300 owned export: exit=0, tree empty, streams retired", flush=True)
        retired = time.monotonic()
        cutoff = min(retired + RETIRE, win.effective_hard_end)
        facts = object_json(read(private / "facts.json", JSON_CAP))
        check_facts(facts)
        inner = read(private / "ordinary.zip", INNER-1)
        need(facts["slots"] == a["slots"] and len(inner) == facts["inner_size"]
             and sha(inner) == facts["inner_sha256"], "private staged bytes/lease differ")
        staging.mkdir(parents=True)
        (staging / "ordinary.zip").write_bytes(inner)
        # One bounded deletion of our own fresh root, only after empty Job and EOF.
        subprocess.run([sys.executable, "-IS", "-c", "import shutil,sys;shutil.rmtree(sys.argv[1])", private],
                       check=True, timeout=max(.001, cutoff-time.monotonic()))
        done = time.monotonic()
        need(not private.exists() and done <= cutoff, "private retirement incomplete")
        draft(head)
        deadline = setup.guard.Deadline(min(done+FINALIZE, job_end-UPLOAD), "focused seal")
        report = dict(source=SOURCE, allocation=a, facts=facts, job_start=job_start, marker=int(marker),
                      launch_offset=start-mono+now-job_start, work_seconds=retired-start,
                      cleanup_seconds=done-retired, exit=0, tree_empty=result.tree_empty,
                      output_retired=result.output_retired, scratch_removed=True)
        check_attestation(report, provider)
        setup.guard.seal(staging / "attestation.json", report, deadline)
        setup.seal(staging, ROLE, ctx, deadline)
        dst.parent.mkdir(parents=True, exist_ok=True)
        need(set(p.name for p in staging.iterdir()) == {"ordinary.zip", "attestation.json", "ci-payload.json"},
             "unclosed evidence roster")
        deadline.remaining("publish closed evidence")
        staging.rename(dst)
    finally:
        if staging.is_dir():
            shutil.rmtree(staging)
        # Unconfirmed native processes/files are quarantined in RUNNER_TEMP;
        # never publish or recursively reclaim a failed owner's private tree.


def check_attestation(report, provider):
    need(set(report) == {"source", "allocation", "facts", "job_start", "marker", "launch_offset", "work_seconds",
                         "cleanup_seconds", "exit", "tree_empty", "output_retired", "scratch_removed"}
         and report["source"] == SOURCE and type(report["exit"]) is int and report["exit"] == 0
         and all(report[k] is True for k in ("tree_empty", "output_retired", "scratch_removed")),
         "unrecognized attestation or unretired owner")
    check_facts(report["facts"])
    check_allocation(report["allocation"])
    offset, work, cleanup = (report[k] for k in ("launch_offset", "work_seconds", "cleanup_seconds"))
    need(all(type(v) in (float, int) and math.isfinite(v) for v in (offset, work, cleanup))
         and report["job_start"] == instant(provider["started_at"]) and type(report["marker"]) is int
         and 0 <= report["marker"]/1000-report["job_start"] <= offset <= 1200-WORK-RETIRE-FINALIZE-UPLOAD
         and 0 < work <= WORK+RETIRE and 0 < cleanup <= RETIRE and work+cleanup <= WORK+RETIRE
         and report["facts"]["slots"] == report["allocation"]["slots"], "invalid timing/lease attestation")


def transfer(folder, run, attempt, artifact):
    head, tree = candidate()
    run_path = f"/actions/runs/{run}/attempts/{attempt}"
    row = metadata(run_path)
    need(str(row["id"]) == run and str(row["run_attempt"]) == attempt
         and row["repository"]["full_name"] == row["head_repository"]["full_name"] == REPO
         and row["path"] == WORKFLOW and row["event"] == "workflow_dispatch"
         and row["status"] == "completed" and row["conclusion"] == "success"
         and row["head_sha"] == head and row["head_branch"] == BRANCH, "wrong successful attempt")
    provider = job(run, attempt, "completed", head)
    address = f"/actions/artifacts/{artifact}"
    art = metadata(address)
    parent_run = art["workflow_run"]
    size = art["size_in_bytes"]
    need(str(art["id"]) == artifact and art["expired"] is False
         and art["name"] == f"focused-tests-300-{head}-{attempt}"
         and str(parent_run["id"]) == run and parent_run["head_sha"] == head and parent_run["head_branch"] == BRANCH
         and instant(provider["started_at"]) <= instant(art["created_at"]) <= instant(provider["completed_at"])
         and type(size) is int and 0 < size < OUTER and re.fullmatch("sha256:[a-f0-9]{64}", art["digest"]),
         "wrong provider artifact identity/attempt/size")
    with request(address + "/zip", download_token=os.environ.get("GH_TOKEN"), timeout=15) as f:
        length = f.headers.get("Content-Length")
        need(length is None or length == str(size), "provider HTTP size mismatch")
        with (folder / "outer.zip").open("xb") as target:
            left, h = size, hashlib.sha256()
            while left:
                chunk = f.read(min(1024**2, left))
                need(chunk, "truncated provider transfer")
                target.write(chunk)
                h.update(chunk)
                left -= len(chunk)
            need(not f.read(1) and art["digest"] == "sha256:"+h.hexdigest(), "provider archive digest or size")
    # Local private handoff; archive members cannot supply these provider facts.
    expected = dict(repository=REPO, pr_number=300, source_sha=head, head_sha=head, base_sha=BASE,
                    tree=tree, source_ref="refs/heads/"+BRANCH, run_id=run, run_attempt=attempt,
                    role="focused-tests", event="workflow_dispatch")
    (folder / "provider.json").write_text(json.dumps(dict(expected=expected, job_started=provider["started_at"],
        artifact=dict(id=artifact, size=size, sha256=h.hexdigest()))))


def unpack(path, dst, original):
    outer = read(path, OUTER-1)
    need(len(outer) == original["size"] and sha(outer) == original["sha256"], "changed provider archive")
    from io import BytesIO
    roster = {"focused-receipt.json", *(PREFIX+x for x in ("ordinary.zip", "attestation.json", "ci-payload.json"))}
    with ZipFile(BytesIO(outer)) as z:
        seen, total = set(), 0
        for row in z.infolist():
            name = row.filename
            need(name == row.orig_filename and name not in seen and not row.flag_bits & 1, "unsafe outer member")
            seen.add(name)
            mode = stat.S_IFMT(row.external_attr >> 16)
            if row.is_dir():
                need(name in ("evidence/", PREFIX) and mode in (0, stat.S_IFDIR) and row.file_size == 0,
                     "unknown directory")
            else:
                need(name in roster and mode in (0, stat.S_IFREG) and
                     0 < row.file_size <= (INNER-1 if name == PREFIX+"ordinary.zip" else JSON_CAP),
                     "unexpected member/extent")
            total += row.file_size
        need(roster <= seen and total < OUTER, "unclosed/oversized outer inventory")
        for name in sorted(roster):
            row = z.getinfo(name)
            with z.open(row) as f:
                data = f.read(row.file_size+1)
            need(len(data) == row.file_size, "outer member extent differs")
            target = dst / name
            target.parent.mkdir(exist_ok=True, parents=True)
            with target.open("xb") as f:
                f.write(data)


def verify(folder, archive, end):
    import focused_native_setup as setup
    from raster_mesh_topology_verify import ROLE as TOPOLOGY, validate_receipt
    from raster_subdivision_verify import receive_ordinary_zip
    auth = setup.read(folder / "provider.json")
    expected = auth["expected"]
    head, tree = candidate()
    need((head, tree) == (expected["source_sha"], expected["tree"]), "unexpected verifier checkout")
    graph()
    root = folder / "received"
    unpack(folder / "outer.zip", root, auth["artifact"])
    packet = root / PREFIX
    receipt = root / "focused-receipt.json"
    rec = setup.read(receipt)
    need(rec["identity"] == expected and rec["requested"] == rec["collected"] == [NODE]
         and set(rec["results"]) == {NODE} and rec["collection_skips"] == [], "non-singleton or skipped receipt")
    setup.receive(packet, receipt, ROLE, NODE, expected)
    att = setup.read(packet / "attestation.json")
    check_attestation(att, {"started_at": auth["job_started"]})
    facts = att["facts"]
    inner = packet / "ordinary.zip"
    data = read(inner, INNER-1)
    need(len(data) == facts["inner_size"] and sha(data) == facts["inner_sha256"], "inner authority mismatch")
    inner_id = dict(id=auth["artifact"]["id"], size=len(data), sha256=sha(data))
    binding = dict(repository=REPO, source=head, tree=tree, run=expected["run_id"],
                   attempt=expected["run_attempt"], source_sha256=SOURCE, artifact=inner_id)
    from solid_surface_shader_verify import shared_replay_archive
    with shared_replay_archive(folder / "replay-cache", owned_group=True):
        proof = receive_ordinary_zip(inner, binding, archive=archive, expires=end)
    need(proof["format"] == "nodewerk.standalone-raster-replays" and set(proof["roles"]) == {TOPOLOGY},
         "unexpected stencil or missing topology")
    p = validate_receipt(proof["roles"][TOPOLOGY], mode="standalone", extent=(96, 96), binding=binding)
    need(p["matched_slots"] == p["distinct_compiles"] == 1, "not one actual topology slot and compile")
    return dict(provider=auth["artifact"], inner=inner_id, identity=expected, proof=proof)


def own_descendants():
    # This dedicated Linux CLI must also reap orphaned grandchildren in containers.
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(36, 1, 0, 0, 0):  # PR_SET_CHILD_SUBREAPER
        raise OSError(ctypes.get_errno(), "cannot own receiver descendants")


class RetirementError(RuntimeError):
    pass


def run_owned(args, folder, env, end):
    import signal
    work = end - 5
    need(time.monotonic() < work, "no worker budget")
    env = dict(env, TMPDIR=str(folder))
    proc = subprocess.Popen(args, cwd=ROOT, env=env, start_new_session=True)
    try:
        code = proc.wait(timeout=max(0, work-time.monotonic()))
        need(code == 0 and time.monotonic() <= work, "receiver worker failed or late")
    finally:
        try:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=max(0, end-time.monotonic()))
            while True:
                need(time.monotonic() < end, "retirement deadline")
                try:
                    if os.waitpid(-proc.pid, os.WNOHANG)[0]:
                        continue
                except ChildProcessError:
                    pass
                try:
                    os.killpg(proc.pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(.01)
        except BaseException as exc:
            raise RetirementError(f"unconfirmed retirement, retain {folder}") from exc


def receive(run, attempt, artifact, archive):
    need(sys.platform == "linux" and all(valid_id(x) for x in (run, attempt, artifact)), "expected Linux and exact IDs")
    archive = Path(archive).resolve(strict=True)
    own_descendants()
    folder = Path(tempfile.mkdtemp(prefix="nw300-receive-")).resolve()
    try:
        for mode, seconds, extra in (("_transfer", 90, [run, attempt, artifact]), ("_verify", 180, [archive])):
            end = time.monotonic() + seconds
            env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "LANG", "LC_ALL"}}
            if mode == "_transfer" and os.environ.get("GH_TOKEN"):
                env["GH_TOKEN"] = os.environ["GH_TOKEN"]
            args = [sys.executable, "-IB", __file__, mode, folder, *extra]
            if mode == "_verify":
                args.append(str(end - 5))
            run_owned(args, folder, env, end)
    except RetirementError:
        folder = None
        raise
    finally:
        if folder is not None:
            shutil.rmtree(folder)


def stalled_child_control():
    own_descendants()
    folder = Path(tempfile.mkdtemp(prefix="nw300-control-")).resolve()
    child = """import os, time, tempfile, pathlib
pathlib.Path(tempfile.gettempdir(), 'child').write_text(str(os.getpid()))
time.sleep(60)
"""
    worker = """import subprocess, sys
subprocess.run([sys.executable, '-IB', '-c', sys.argv[1]], check=True)
"""
    try:
        run_owned([sys.executable, "-IB", "-c", worker, child], folder, {}, time.monotonic()+7)
    except subprocess.TimeoutExpired:
        pid = int((folder / "child").read_text())
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            shutil.rmtree(folder)
            return
    raise AssertionError(f"stalled child was not retired, inspect {folder}")


if __name__ == "__main__":
    imports()
    mode, *args = sys.argv[1:]
    if mode == "check-retirement" and not args:
        stalled_child_control()
    elif mode == "receive" and len(args) == 4:
        receive(*args)
    elif mode == "_native" and len(args) == 2:
        native(Path(args[0]), float(args[1]))
    elif mode == "_transfer" and len(args) == 4:
        transfer(Path(args[0]), *args[1:])
    elif mode == "_verify" and len(args) == 3:
        print(json.dumps(verify(Path(args[0]), Path(args[1]), float(args[2])), sort_keys=True))
    else:
        raise SystemExit("usage: receive RUN ATTEMPT ARTIFACT PINNED_LINUX_DXC")

