"""Disposable #300 ordinary Common producer. No player, default discovery or automatic dispatch.

After a separately released Windows singleton succeeds, independently check out that
exact selector commit on Linux and run this file as:
  python focused_rpt5_ordinary_topology_only.py receive RUN ATTEMPT ARTIFACT PINNED_LINUX_DXC
The optional GH_TOKEN is used only by the direct download process, never by the verifier.
Independent connector route: receive-original RUN ATTEMPT ARTIFACT PINNED_LINUX_DXC NEW_ABS_DIR
Use an owner-only parent. Only the independent receiver, never the producer, may capture the
provider inputs documented in ORIGINAL_FILES. Start the CLI BEFORE acquisition. After READY
stage unmodified responses and original provider ZIP in NEW_ABS_DIR/inbox; touch READY last.
The private inbox is removed by the receiver. Provider JSON/logs are not signed evidence.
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
ANCHOR = "89145ec0b91cb36966068da6f5551fdb7fc71807"
CARRY = "4f9a103200845505b7297c4d8fccf447fdf2080b"
PREDECESSOR = "bef30c86658a28bbfa3737a6ddd838d7ded1631e"
BASE = "0b7a95f95f756309aa50e6d4a1c6d2c1d47899f1"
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
    need(re.fullmatch(r"[a-f0-9]{40}", head) and git("show", "-s", "--format=%P", head) == PREDECESSOR
         and git("merge-base", CARRY, PREDECESSOR) == CARRY
         and git("rev-parse", CARRY+"^2") == ANCHOR and git("rev-parse", ANCHOR+"^2") == BASE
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
    # A pulls/300 snapshot can retain an old base while refs/heads/main advances.
    row = metadata("/pulls/300")
    ref = metadata("/git/ref/heads/main")
    require_draft(row, ref, head)


def require_draft(row, ref, head):
    need(ref["ref"] == "refs/heads/main" and ref["object"]["type"] == "commit"
         and ref["object"]["sha"] == BASE, "reviewed main ref moved")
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
    ctx = context()
    head, tree = candidate()
    need((head, tree) == (ctx["source_sha"], ctx["tree"]), "source changed")
    draft(head)
    from ci import bounded_build as b
    import focused_native_setup as setup
    from production_distribution import object_json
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
    draft(head)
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



# Independent trusted connector capture only. JSON/logs supplied by a producer or
# embedded in the archive do not authenticate anything. File names specify endpoints:
# main, branch, merge-ref: git/ref/{heads/main,heads/PR_BRANCH,pull/300/merge};
# pr: pulls/300; merge: git/commits/{observed synthetic} (prefetch this Git object into the detached receiver);
# run: actions/runs/RUN/attempts/ATTEMPT; jobs: that attempt's jobs?per_page=2;
# artifacts: actions/runs/RUN/artifacts?per_page=2; log: actions/jobs/JOB/logs;
# outer.zip: unchanged provider ZIP downloaded by the independently selected artifact ID.
ORIGINAL_FILES = {"main.json", "branch.json", "merge-ref.json", "pr.json", "merge.json", "run.json", "jobs.json",
                  "artifacts.json", "job.log", "outer.zip", "READY"}
UPLOAD_STEP = "Retain selected Windows collection and outcomes"
EXEC_STEP = "Execute only the explicitly selected Windows tests"
REPO_ID = 1451966100
LOG_CAP = 8 * 1024**2


def raw_input(path, cap, *, marker=False):
    # Reject symlinks, pipes, devices, hard links and oversized/replaced inputs.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as f:
        st = os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid == os.geteuid() and st.st_nlink == 1
             and (st.st_size == 0 if marker else 0 < st.st_size <= cap), "unsafe independent input")
        data = f.read(cap + 1)
        after = os.fstat(f.fileno())
        need(len(data) == st.st_size == after.st_size and st.st_mtime_ns == after.st_mtime_ns,
             "independent input changed")
        return data


def complete_step(steps, name):
    found = [step for step in steps if step["name"] == name]
    need(len(found) == 1 and found[0]["status"] == "completed" and found[0]["conclusion"] == "success",
         "missing, unsuccessful or duplicate stock step")
    return found[0]


def upload_log(raw, execution, upload, run, name, artifact, size, digest, selector=NODE):
    # GitHub REST step times have whole-second precision, the job log preserves fractions.
    # Require unique providers' summaries over the whole log, in execution/upload scopes.
    lines = []
    for line in raw.decode("utf-8-sig").splitlines():
        stamp, sep, body = line.partition(" ")
        # GitHub emits continuation lines for multiline shell/script prologues.
        # They carry no provider timestamp and cannot serve as authority.
        if sep and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z", stamp):
            lines.append((stamp, body))
    def inside(i, step):
        business = instant(lines[i][0])
        return instant(step["started_at"]) <= business < instant(step["completed_at"]) + 1
    def unique(prefix, expected, step):
        hits = [i for i, (_, body) in enumerate(lines) if prefix(body)]
        need(len(hits) == 1 and lines[hits[0]][1] == expected and inside(hits[0], step),
             "ambiguous or foreign upload log anchor")
        return hits[0]
    def group(marker, step):
        start = unique(lambda b: b == marker, marker, step)
        finish = next((i for i in range(start+1, len(lines)) if lines[i][1] == "##[endgroup]"), -1)
        need(start < finish and inside(finish, step), "unclosed stock group")
        return start, finish
    exe_start, exe_end = group('##[group]Run python tools/ci/development.py focused --tests-json '
                               '"$env:FOCUSED_TESTS_JSON" --output build/pr-focused', execution)
    selection = [body.strip().removeprefix("FOCUSED_TESTS_JSON: ") for _, body in lines[exe_start+1:exe_end]
                 if body.strip().startswith("FOCUSED_TESTS_JSON: ")]
    need(len(selection) == 1 and json.loads(selection[0]) == [selector], "wrong selected Windows node")
    start, group_end = group("##[group]Run actions/upload-artifact@v4", upload)
    names = [b.strip() for _, b in lines[start+1:group_end] if b.strip().startswith("name: ")]
    need(names == ["name: "+name], "wrong stock upload group name")
    expected = [(lambda b: b.startswith("SHA256 digest of uploaded artifact zip is "),
                 "SHA256 digest of uploaded artifact zip is "+digest),
                (lambda b: b.startswith("Artifact ") and " successfully finalized. Artifact ID " in b,
                 f"Artifact {name}.zip successfully finalized. Artifact ID {artifact}"),
                (lambda b: b.startswith("Artifact ") and " has been successfully uploaded! " in b,
                 f"Artifact {name} has been successfully uploaded! Final size is {size} bytes. Artifact ID is {artifact}"),
                (lambda b: b.startswith("Artifact download URL: "),
                 f"Artifact download URL: https://github.com/{REPO}/actions/runs/{run}/artifacts/{artifact}")]
    indices = [unique(prefix, body, upload) for prefix, body in expected]
    need(exe_end < start < group_end < indices[0] and indices == sorted(indices)
         and all(lines[i][0] <= lines[j][0] for i, j in zip(indices, indices[1:])), "unordered upload anchors")


def original_authority(records, log, *, head, tree, run, attempt, artifact, live):
    ref, pr, merge, row, jobs, arts = (records[k] for k in ("main", "pr", "merge", "run", "jobs", "artifacts"))
    require_draft(pr, ref, head)
    synthetic = pr["merge_commit_sha"]
    need(re.fullmatch(r"[a-f0-9]{40}", synthetic) and live == {"refs/heads/main": BASE,
         "refs/heads/"+BRANCH: head, "refs/pull/300/merge": synthetic}, "live Git refs differ")
    need(merge["sha"] == synthetic and [p["sha"] for p in merge["parents"]] == [BASE, head]
         and merge["tree"]["sha"] == tree, "wrong ordered synthetic/tree")
    for repo in (pr["head"]["repo"], pr["base"]["repo"], row["repository"], row["head_repository"]):
        need(repo["full_name"] == REPO and repo["id"] == REPO_ID, "foreign repository identity")
    need(str(row["id"]) == run and str(row["run_attempt"]) == attempt and row["event"] == "workflow_dispatch"
         and row["path"] == WORKFLOW and (row["status"],row["conclusion"]) == ("completed","success")
         and (row["head_branch"],row["head_sha"]) == (BRANCH,head), "wrong stock attempt")
    need(jobs["total_count"] == len(jobs["jobs"]) == 1, "ambiguous attempt job")
    jobrow, = jobs["jobs"]
    need(jobrow["name"] == "focused-tests" and str(jobrow["run_id"]) == run
         and str(jobrow["run_attempt"]) == attempt and jobrow["head_sha"] == head
         and jobrow["labels"] == ["windows-2025"] and (jobrow["status"],jobrow["conclusion"]) == ("completed","success")
         and jobrow["url"] == f"https://api.github.com/repos/{REPO}/actions/jobs/{jobrow['id']}"
         and valid_id(str(jobrow["id"])), "wrong Windows attempt job")
    execute, upload = (complete_step(jobrow["steps"], name) for name in (EXEC_STEP, UPLOAD_STEP))
    need(instant(jobrow["started_at"]) <= instant(execute["started_at"]) <= instant(execute["completed_at"])
         <= instant(upload["started_at"]) <= instant(upload["completed_at"]) <= instant(jobrow["completed_at"])
         and execute["number"] < upload["number"], "invalid attempt/step clock")
    # Inventory is bounded and complete. Previous attempts cannot be confused with the selected artifact.
    need(1 <= len(arts["artifacts"]) == arts["total_count"] <= 2, "truncated or oversized artifact inventory")
    name = f"focused-tests-300-{head}-{attempt}"
    hits = [a for a in arts["artifacts"] if str(a["id"]) == artifact or a["name"] == name]
    need(len(hits) == 1, "ambiguous provider artifact")
    art, = hits
    parent = art["workflow_run"]
    size = art["size_in_bytes"]
    need(str(art["id"]) == artifact and art["name"] == name and art["expired"] is False
         and type(size) is int and 0 < size < OUTER and re.fullmatch("sha256:[a-f0-9]{64}", art["digest"])
         and (str(parent["id"]), parent["repository_id"], parent["head_repository_id"], parent["head_branch"],
              parent["head_sha"]) == (run,REPO_ID,REPO_ID,BRANCH,head)
         and art["archive_download_url"] == f"https://api.github.com/repos/{REPO}/actions/artifacts/{artifact}/zip"
         and instant(upload["started_at"]) <= instant(art["created_at"]) < instant(upload["completed_at"])+1,
         "wrong provider artifact or upload interval")
    digest = art["digest"].removeprefix("sha256:")
    upload_log(log, execute, upload, run, name, artifact, size, digest)
    expected = dict(repository=REPO, pr_number=300, source_sha=head, head_sha=head, base_sha=BASE,
                    tree=tree, source_ref="refs/heads/"+BRANCH, run_id=run, run_attempt=attempt,
                    role="focused-tests", event="workflow_dispatch")
    return dict(expected=expected, job_started=jobrow["started_at"],
                artifact=dict(id=artifact, size=size, sha256=digest))



def admitted_original(folder, run, attempt, artifact):
    from production_distribution import object_json
    head, tree = candidate()
    sealed = folder / "original-records"
    records = {name[:-5]: object_json(raw_input(sealed/name, JSON_CAP)) for name in ORIGINAL_FILES if name.endswith(".json")}
    live = {}
    for key, name in (("main","refs/heads/main"),("branch","refs/heads/"+BRANCH),("merge-ref","refs/pull/300/merge")):
        row = records[key]
        need(row["ref"] == name and row["object"]["type"] == "commit"
             and re.fullmatch(r"[a-f0-9]{40}", row["object"]["sha"]), "missing independent live ref")
        live[name] = row["object"]["sha"]
    synthetic = live["refs/pull/300/merge"]
    # Detached source ancestry alone does not materialize GitHub's synthetic commit.
    # Require the separately prefetched exact Git object; do not lazy-fetch credentials or substitute a source ZIP.
    need(git("show","-s","--format=%H%n%P%n%T",synthetic).splitlines() ==
         [synthetic,BASE+" "+head,tree], "local synthetic order/tree disagrees with captured provider")
    return original_authority(records, raw_input(sealed/"job.log", LOG_CAP), head=head, tree=tree,
                              run=run, attempt=attempt, artifact=artifact, live=live)


def checked_outer(path, identity):
    data = raw_input(path, OUTER-1)
    need(len(data) == identity["size"] and sha(data) == identity["sha256"], "substituted provider ZIP")
    return data


def original_transfer(folder, run, attempt, artifact):
    inbox = folder / "inbox"
    while not (inbox / "READY").is_file():  # parent owns the transfer and retirement deadlines
        time.sleep(.05)
    need(not inbox.is_symlink() and inbox.stat().st_uid == os.geteuid() and not inbox.stat().st_mode & 0o077
         and {p.name for p in inbox.iterdir()} == ORIGINAL_FILES, "unclosed independent handoff")
    raw_input(inbox / "READY", 0, marker=True)
    # Retain exact independently acquired provider bytes. Do not construct or read a
    # substitute provider.json. The isolated verifier re-derives authority from these
    # same bytes with the actual detached checkout and captured live refs before it opens any archive member.
    sealed = folder / "original-records"
    sealed.mkdir(mode=0o700)
    for name in sorted(ORIGINAL_FILES - {"outer.zip", "READY"}):
        data = raw_input(inbox/name, LOG_CAP if name == "job.log" else JSON_CAP)
        with (sealed/name).open("xb") as target:
            target.write(data)
    auth = admitted_original(folder, run, attempt, artifact)
    outer = checked_outer(inbox/"outer.zip", auth["artifact"])
    with (folder/"outer.zip").open("xb") as target:
        target.write(outer)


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


def verify(folder, archive, end, original_ids=()):
    import focused_native_setup as setup
    from raster_mesh_topology_verify import ROLE as TOPOLOGY, validate_receipt
    from raster_subdivision_verify import receive_ordinary_zip
    auth = (admitted_original(folder, *original_ids) if original_ids else setup.read(folder / "provider.json"))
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
    proc = subprocess.Popen(args, cwd=ROOT, env=env, start_new_session=True, stdout=subprocess.DEVNULL)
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


def receive(run, attempt, artifact, archive, original=None):
    need(sys.platform == "linux" and all(valid_id(x) for x in (run, attempt, artifact)), "expected Linux and exact IDs")
    archive = Path(archive).resolve(strict=True)
    own_descendants()
    end = time.monotonic() + 90
    if original is None:
        folder = Path(tempfile.mkdtemp(prefix="nw300-receive-")).resolve()
    else:
        folder = Path(original)
        need(folder.is_absolute() and folder == folder.resolve() and not folder.is_relative_to(ROOT),
             "expected fresh absolute private receiver location outside checkout")
        owner = folder.parent.stat()
        need(owner.st_uid == os.geteuid() and stat.S_ISDIR(owner.st_mode) and not owner.st_mode & 0o077,
             "expected independent owner-only parent")
        folder.mkdir(mode=0o700, exist_ok=False)
    # Keep reclamation (including a separately retired process group) INSIDE
    # the current phase, even on failure. Never reclaim an unretired worker.
    cleanup_reserve = 15
    try:
        if original is not None:
            (folder / "inbox").mkdir(mode=0o700)
            print("NW300_INDEPENDENT_RECEIVER_READY: acquire original provider inputs now", file=sys.stderr, flush=True)
        for mode, extra in ((("_transfer" if original is None else "_original"), [run, attempt, artifact]),
                            (("_verify" if original is None else "_verify_original"), [archive])):
            if mode.startswith("_verify"):
                end = time.monotonic() + 180
            worker_end = end - cleanup_reserve
            env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "LANG", "LC_ALL"}}
            if original is not None:
                env.update(GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
            if mode == "_transfer" and os.environ.get("GH_TOKEN"):
                env["GH_TOKEN"] = os.environ["GH_TOKEN"]
            args = [sys.executable, "-IB", __file__, mode, folder, *extra]
            if mode.startswith("_verify"):
                args.append(str(worker_end - 5))
                if original is not None:
                    args.extend([run, attempt, artifact])
            run_owned(args, folder, env, worker_end)
        # Only the parent can report acceptance. Workers cannot publish a
        # success record on inherited stdout while retirement is still pending.
        candidate_json = read(folder / "candidate.json", JSON_CAP).decode("utf-8")
    except RetirementError:
        raise
    except BaseException:
        retire_scratch(folder, end)
        raise
    retire_scratch(folder, end)
    need(time.monotonic() <= end, "late receiver completion")
    print(candidate_json, flush=True)


def retire_scratch(folder, end):
    run_owned([sys.executable, "-IS", "-c", "import shutil,sys;shutil.rmtree(sys.argv[1])", folder],
              folder, {}, end)
    need(not folder.exists(), "receiver scratch was not removed")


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


def gate_controls():
    """Offline checks for a stale admission and for publication after final cleanup only."""
    from contextlib import redirect_stdout
    from io import StringIO
    from unittest.mock import patch
    this = sys.modules[__name__]
    head = "1" * 40
    ctx = dict(source_sha=head, tree="2" * 40)
    row = dict(number=300, state="open", draft=True,
               head=dict(repo=dict(full_name=REPO), ref=BRANCH, sha=head),
               base=dict(repo=dict(full_name=REPO), ref="main", sha=BASE))
    main = dict(ref="refs/heads/main", object=dict(type="commit", sha="3" * 40))
    records = {"/pulls/300": row, "/git/ref/heads/main": main}
    with patch.object(this, "metadata", side_effect=records.__getitem__), \
         patch.object(this, "context", return_value=ctx), \
         patch.object(this, "candidate", return_value=(head, ctx["tree"])), \
         patch.object(this, "allocation", side_effect=AssertionError("allocated stale work")) as alloc:
        try:
            test_rpt5_ordinary_topology_only()
        except ValueError as exc:
            need("reviewed main ref moved" in str(exc), "wrong stale-base rejection")
        else:
            raise AssertionError("accepted stale snapshot")
        alloc.assert_not_called()
        main["object"]["sha"] = BASE
        draft(head)  # matching live ref and snapshot remain admissible

    for outcome in ("pass", "late", "failed", "unretired"):
        with tempfile.TemporaryDirectory() as test_root:
            folder = Path(test_root) / "private"
            folder.mkdir()
            clock = [0.]
            output = StringIO()
            calls = []
            def worker(args, private, env, end):
                need(private == folder, "wrong control scratch")
                if "_transfer" in args:
                    calls.append("transfer")
                elif "_verify" in args:
                    (folder / "candidate.json").write_bytes(b'{"portable":true}')
                    calls.append("verify")
                    if outcome == "unretired":
                        raise RetirementError("control: unretired worker")
                else:
                    calls.append("cleanup")
                    need(end == 180 and output.getvalue() == "", "outside deadline or early publication")
                    if outcome == "failed":
                        raise ValueError("control: cleanup failed")
                    shutil.rmtree(folder)
                    if outcome == "late":
                        clock[0] = end + .1
            with patch.object(tempfile, "mkdtemp", return_value=str(folder)), \
                 patch.object(time, "monotonic", side_effect=lambda: clock[0]), \
                 patch.object(this, "run_owned", side_effect=worker), redirect_stdout(output):
                try:
                    receive("1", "1", "1", __file__)
                except (ValueError, RetirementError):
                    need(outcome != "pass", "valid receiver rejected")
                else:
                    need(outcome == "pass", "accepted failed terminal gate")
            need(calls == (["transfer", "verify"] if outcome == "unretired"
                           else ["transfer", "verify", "cleanup"]), "wrong retirement/cleanup order")
            need(output.getvalue() == ('{"portable":true}\n' if outcome == "pass" else ""),
                 "terminal verdict escaped before successful cleanup")



def original_controls():
    """Portable failure controls; these in-memory records are never accepted as field evidence."""
    from copy import deepcopy
    head, tree, merge = ("a"*40, "b"*40, "c"*40)
    name = f"focused-tests-300-{head}-1"
    end, exe = ("2026-01-02T03:04:06Z", "2026-01-02T03:04:05Z")
    upload = dict(name=UPLOAD_STEP, number=13, status="completed", conclusion="success",
                  started_at=end, completed_at=end)
    job = dict(id=9, name="focused-tests", run_id=7, run_attempt=1, head_sha=head, labels=["windows-2025"],
               status="completed", conclusion="success", started_at=exe, completed_at=end,
               url=f"https://api.github.com/repos/{REPO}/actions/jobs/9",
               steps=[dict(upload, name=EXEC_STEP, number=9, started_at=exe, completed_at=exe), upload])
    repo = dict(full_name=REPO,id=REPO_ID)
    digest = sha(b"original")
    art = dict(id=10, expired=False, name=name,size_in_bytes=8, created_at=end,digest="sha256:"+digest,
               archive_download_url=f"https://api.github.com/repos/{REPO}/actions/artifacts/10/zip",
               workflow_run=dict(id=7,repository_id=REPO_ID,head_repository_id=REPO_ID,head_branch=BRANCH,head_sha=head))
    records = dict(main=dict(ref="refs/heads/main",object=dict(type="commit",sha=BASE)),
                   pr=dict(number=300,state="open",draft=True,merge_commit_sha=merge,
                           head=dict(repo=repo,ref=BRANCH,sha=head),base=dict(repo=repo,ref="main",sha=BASE)),
                   merge=dict(sha=merge,parents=[dict(sha=BASE),dict(sha=head)],tree=dict(sha=tree)),
                   run=dict(id=7,run_attempt=1,event="workflow_dispatch",path=WORKFLOW,status="completed",
                            conclusion="success",head_branch=BRANCH,head_sha=head,repository=repo,head_repository=repo),
                   jobs=dict(total_count=1,jobs=[job]), artifacts=dict(total_count=1,artifacts=[art]))
    live = {"refs/heads/main":BASE, "refs/heads/"+BRANCH:head, "refs/pull/300/merge":merge}
    markers = [('05', '##[group]Run python tools/ci/development.py focused --tests-json '
                      '"$env:FOCUSED_TESTS_JSON" --output build/pr-focused'),
               ('05', "  FOCUSED_TESTS_JSON: "+json.dumps([NODE])), ('05',"##[endgroup]"),
               ('06',"##[group]Run actions/upload-artifact@v4"),('06',"  name: "+name),('06',"##[endgroup]"),
               ('06',"SHA256 digest of uploaded artifact zip is "+digest),
               ('06',f"Artifact {name}.zip successfully finalized. Artifact ID 10"),
               ('06',f"Artifact {name} has been successfully uploaded! Final size is 8 bytes. Artifact ID is 10"),
               ('06',f"Artifact download URL: https://github.com/{REPO}/actions/runs/7/artifacts/10")]
    log = ''.join(f'2026-01-02T03:04:{sec}.{i:03d}Z {line}\n' for i,(sec,line) in enumerate(markers)).encode()
    def proof(doc, data=log, refs=live):
        return original_authority(doc,data,head=head,tree=tree,run="7",attempt="1",artifact="10",live=refs)
    def reject(f):
        try:
            f()
        except (ValueError, KeyError, OSError):
            return
        raise AssertionError("an invalid original handoff was accepted")
    auth = proof(records)["artifact"]
    need(auth == dict(id="10",size=8,sha256=digest), "positive original control")
    for path, replacement in ((("main","object","sha"),head),(("pr","head","sha"),tree),
        (("merge","parents"),list(reversed(records["merge"]["parents"]))),(("merge","tree","sha"),head),
        (("run","run_attempt"),2),(("run","head_repository"),dict(repo,id=0)),
        (("jobs","jobs",0,"labels"),["ubuntu-latest"]),(("jobs","jobs",0,"steps",1,"conclusion"),"skipped"),
        (("artifacts","total_count"),3),(("artifacts","artifacts"),[art,art]),
        (("artifacts","artifacts",0,"size_in_bytes"),OUTER),
        (("artifacts","artifacts",0,"created_at"),"2026-01-02T03:04:08Z")):
        wrong = deepcopy(records)
        target = wrong
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = replacement
        reject(lambda: proof(wrong))
    reject(lambda: proof(records, refs={**live,"refs/heads/main":head}))
    for wronglog in (log+log.splitlines(keepends=True)[-1], log.replace(NODE.encode(), b"wrong"),
                     log.replace(b"03:04:06.008Z",b"03:04:08.008Z"),
                     log.replace(b"Artifact ID is 10",b"Artifact ID is 11"), log.replace(digest.encode(),b"d"*64)):
        reject(lambda: proof(records, wronglog))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        item = folder/"original.zip"
        item.write_bytes(b"original")
        need(checked_outer(item,auth) == b"original", "positive original bytes")
        item.write_bytes(b"changed!")
        reject(lambda: checked_outer(item,auth))
        link = folder/"link"
        link.symlink_to(item)
        reject(lambda: raw_input(link,1024))
        reject(lambda: raw_input(item,4))

    # Exercise exact raw custody -> private archive -> offline authority reconstruction.
    # No provider.json is created, and no stock evidence verifier or native tool is run.
    from unittest.mock import patch
    this = sys.modules[__name__]
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        inbox = folder/"inbox"
        inbox.mkdir(mode=0o700)
        complete = dict(records, branch=dict(ref="refs/heads/"+BRANCH,object=dict(type="commit",sha=head)),
                        **{"merge-ref":dict(ref="refs/pull/300/merge",object=dict(type="commit",sha=merge))})
        for key,value in complete.items():
            (inbox/(key+".json")).write_bytes(json.dumps(value).encode())
        (inbox/"outer.zip").write_bytes(b"original")
        (inbox/"job.log").write_bytes(log)
        (inbox/"READY").touch()
        def checked_git(*args):
            need(args == ("show","-s","--format=%H%n%P%n%T",merge), "unexpected fixture Git read")
            return "\n".join((merge,BASE+" "+head,tree))
        with patch.object(this,"candidate",return_value=(head,tree)), patch.object(this,"git",side_effect=checked_git):
            original_transfer(folder,"7","1","10")
            need((folder/"outer.zip").read_bytes() == b"original" and not (folder/"provider.json").exists()
                 and admitted_original(folder,"7","1","10")["artifact"] == auth,"failed raw custody round trip")
            (folder/"original-records"/"merge-ref.json").write_text(json.dumps(complete["branch"]))
            reject(lambda: admitted_original(folder,"7","1","10"))



if __name__ == "__main__":
    imports()
    mode, *args = sys.argv[1:]
    if mode == "check-original" and not args:
        original_controls()
    elif mode == "check-gates" and not args:
        gate_controls()
    elif mode == "check-retirement" and not args:
        stalled_child_control()
    elif mode == "receive" and len(args) == 4:
        receive(*args)
    elif mode == "receive-original" and len(args) == 5:
        receive(*args)
    elif mode == "_original" and len(args) == 4:
        original_transfer(Path(args[0]), *args[1:])
    elif mode == "_native" and len(args) == 2:
        native(Path(args[0]), float(args[1]))
    elif mode == "_transfer" and len(args) == 4:
        transfer(Path(args[0]), *args[1:])
    elif (mode == "_verify" and len(args) == 3) or (mode == "_verify_original" and len(args) == 6):
        folder = Path(args[0])
        data = json.dumps(verify(folder, Path(args[1]), float(args[2]), args[3:]), sort_keys=True,
                          allow_nan=False).encode("utf-8")
        need(0 < len(data) <= JSON_CAP, "oversized private verdict")
        with (folder / "candidate.json").open("xb") as f:
            f.write(data)
    else:
        raise SystemExit("usage: receive RUN ATTEMPT ARTIFACT PINNED_LINUX_DXC")

