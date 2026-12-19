"""Authenticated film-local inputs, offline Windows setup and independent Linux reopening."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from threading import Lock
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/"tools"),str(ROOT/"tools/ci")]
import candidate_receipt as service
import film_local as local
from film_local import need, sha, exact, read, save, remaining, shared
import production_distribution as production
from ci import runner_budget

REPOSITORY = "Bateriusz/nodewerk"
WORKFLOW = ".github/workflows/rtx-artifacts.yml"
DISTRIBUTION = ".github/workflows/production.yml"
INPUT = ROOT / "build/film-local-inputs"
PACKET = ROOT / "build/film-local-packet"
PUBLISHED = "Publish one independently verified three-resolution demo"
PLANNED = "Plan enrolled shipping demos at all three extents"
ATTACHMENTS = ("receipt.json", "FHD/film.nwp", "FHD/nodewerk-player.exe", "FHD/composition.json")
PRODUCTION_PLAN = "production-plan.json"
NATIVE_RETIRE_SECONDS = 20
PROBE_STREAM_BYTES = 64 * 1024
PREPARE_SECONDS = 1500
PREPARE_RECEIVE_SECONDS = 30
LINK_SECONDS = 240
COLD_LINK_SECONDS = 300
LINK_RECEIVE_SECONDS = 30
AUTHORITY_SECONDS = 30
CANDIDATE_HELPER_SECONDS = 120
CANDIDATE_PARENT_SECONDS = 60
# Four concurrent preparation chains followed by the worst serial lease tail.
CANDIDATE_WORK_SECONDS = (
    AUTHORITY_SECONDS + CANDIDATE_HELPER_SECONDS + PREPARE_SECONDS + PREPARE_RECEIVE_SECONDS
    + COLD_LINK_SECONDS + (len(local.SLUGS) - 1) * LINK_SECONDS
    + len(local.SLUGS) * LINK_RECEIVE_SECONDS + CANDIDATE_PARENT_SECONDS
)
CANDIDATE_HARD_SECONDS = CANDIDATE_WORK_SECONDS + NATIVE_RETIRE_SECONDS
PREPARED_ROLE = "film-local-prepared.v1"
RGT1_PR = "299"
RGT1_REF = "refs/heads/dot/nw295-rdl12-typed-geometry-tables"
# Generic whole-film linkage emits exactly these five members. These are
# transfer/admission ceilings, not new authored-film or compiler budgets.
PREPARED_LIMITS = {"film.nwp": 64 << 20, "film_assets.h": 4 << 20,
                   "film_assets.rc": 64 << 10, "composition.json": 4 << 20,
                   "film_profile_stats.json": 4 << 20}
SOURCE_MEMBER_LIMIT = 64 << 20
SOURCE_MEMBER_COUNT = 1024
SOURCE_METADATA_BYTES = 4 << 20
CHECKOUT_HASH_PATHS = 128
CHECKOUT_HASH_ARG_UNITS = 8192
METADATA_TRACE_BYTES = 1 << 20
METADATA_TRACE_COMMANDS = 512
METADATA_TRACE_PREFIX = "CI candidate metadata "
_METADATA_TRACE = ContextVar("film-local-metadata-trace", default=None)


def phase(name):
    print("START film-local",name, flush=True)
    return time.monotonic()


def stop(name, started, end):
    remaining(end)
    elapsed = time.monotonic()-started
    print(f"END film-local {name} seconds={elapsed:.3f}",flush=True)
    return elapsed


def native_owner(deadline, command_limit=float("inf"), *, clock=time.monotonic):
    work = deadline - NATIVE_RETIRE_SECONDS - clock()
    cap = min(work, command_limit)
    return runner_budget.OwnedBuilds(work, cap, cap, NATIVE_RETIRE_SECONDS,
                                     clock=clock, hard_end=deadline)


def setup_probe(owner, family, label, argv, *, cwd, timeout):
    stdout, stderr = bytearray(), bytearray()

    def collect(stream, chunk):
        need(len(stream) + len(chunk) <= PROBE_STREAM_BYTES, "setup probe output exceeds capture bound")
        stream.extend(chunk)

    args = list(map(str, argv))
    result = owner.call(f"film-local/setup/{label}", family, args, cwd=cwd,
                        env=runner_budget.child_environment(1), phase="source", timeout=timeout,
                        emit=lambda chunk: collect(stdout, chunk), emit_stderr=lambda chunk: collect(stderr, chunk))
    return subprocess.CompletedProcess(args, result.returncode, stdout.decode(), stderr.decode())


@contextmanager
def handoff_scratch(owns_children, *, retain_success=False):
    if not owns_children:
        with tempfile.TemporaryDirectory(prefix="nw114-") as directory:
            yield Path(directory).resolve()
        return
    scratch = production.owned_scratch_root(tempfile.mkdtemp(prefix="nw114-"))
    try:
        yield scratch
    except BaseException:
        print(f"Film-local owned work failed; retaining scratch: {scratch}", flush=True)
        raise
    else:
        if not retain_success:
            shutil.rmtree(scratch)


def context(plan):
    return dict(schema=local.SCHEMA,role="offline-handoff",repository=REPOSITORY,source=plan["revision"],
                tree=plan["tree"], plan_id=plan["id"], workflow=WORKFLOW, run=os.environ["GITHUB_RUN_ID"],
                attempt=os.environ["GITHUB_RUN_ATTEMPT"], pair=local.PAIR)


def required_run(api, ctx, production_id=None, *, branch="main"):
    push = production_id is not None
    run,attempt = production_id if push else (ctx["run"],ctx["attempt"])
    record = api.get("/actions/runs/"+run)
    need(exact(record["id"],int(run)) and exact(record["run_attempt"],int(attempt))
         and record["event"] == ("push" if push else "workflow_dispatch")
         and record["path"] == (DISTRIBUTION if push else WORKFLOW)
         and record["head_sha"] == ctx["source"] and record["head_branch"]==branch
         and record["head_repository"]["full_name"]==record["repository"]["full_name"]==ctx["repository"]
         and (not push or (record["status"]=="completed" and record["conclusion"]=="success")),
         "unqualified workflow, source or attempt")
    return record


def require_publisher(jobs, run, name, step):
    job, = [j for j in jobs if j["name"]==name]
    publication, = [s for s in job["steps"] if s["name"]==step]
    need(exact(job["run_id"],run["id"]) and exact(job["run_attempt"],run["run_attempt"])
         and job["head_sha"]==run["head_sha"] and job["status"]==publication["status"]=="completed"
         and job["conclusion"]==publication["conclusion"]=="success","missing qualified production publication")


def artifact(run, artifacts, name):
    created = service.time(run["run_started_at"])
    record, = [a for a in artifacts if a["name"]==name and service.time(a["created_at"])>=created]
    linked = record["workflow_run"]
    need(created.tzinfo is not None and record["expired"] is False
         and (run["status"]!="completed" or service.time(record["created_at"])<=service.time(run["updated_at"]))
         and exact(linked["id"],run["id"]) and linked["head_sha"]==run["head_sha"]
         and type(record["id"]) is int and record["id"]>0
         and type(record["size_in_bytes"]) is int and 0<record["size_in_bytes"]<=512<<20
         and service.DIGEST.fullmatch(record["digest"]),"expired or foreign artifact")
    return dict(name=name,id=record["id"],bytes=record["size_in_bytes"],sha256=record["digest"][7:])


def selected_production(api, ctx, identity, deadline):
    remaining(deadline)
    head = api.get("/git/commits/"+ctx["source"])
    need(head["sha"]==ctx["source"] and head["tree"]["sha"]==ctx["tree"],"wrong source tree")
    run = required_run(api,ctx,identity)
    run_id, attempt = identity
    jobs = api.all_items(f"/actions/runs/{run_id}/attempts/{attempt}/jobs","jobs")
    require_publisher(jobs,run,"plan",PLANNED)
    current = api.all_items(f"/actions/runs/{run_id}/artifacts","artifacts")
    selected = [artifact(run,current,f"production-plan-{run_id}-{attempt}")]
    for slug in local.SLUGS:
        identifier = "sample."+slug
        require_publisher(jobs,run,"demo-"+identifier+" / verify-and-publish",PUBLISHED)
        name = f"demo-{production.artifact_key(identifier)}-FHD-QHD-UHD-{ctx['source']}-attempt-{attempt}"
        selected.append(artifact(run,current,name))
    need(len({r["id"] for r in selected})==5,"duplicate Production IDs")
    remaining(deadline)
    return selected


def recheck(api,ctx,identity,deadline,*,selection=None):
    if selection is not None and "pr" in selection:
        candidate = service.verify_local_freshness(api,ctx["repository"],ctx["source"],selection)
        required_run(api,ctx,branch=candidate["source_ref"].removeprefix("refs/heads/"))
        head = api.get("/git/commits/"+ctx["source"])
        need(head["sha"]==ctx["source"] and head["tree"]["sha"]==ctx["tree"],"wrong candidate tree")
        # A PR candidate must include the current base. Otherwise its artifacts
        # are not the prospective integrated content; rebase and requalify.
        production.git(ROOT,"merge-base","--is-ancestor",candidate["base"],ctx["source"])
        remaining(deadline)
        return candidate
    required_run(api,ctx,identity)
    required_run(api,ctx)
    need(api.get("/git/ref/heads/main")["object"]["sha"]==ctx["source"],"superseded main")
    remaining(deadline)


def download(api, item, scratch, deadline):
    path = scratch / (str(item["id"])+".zip")
    digest = hashlib.sha256()
    start = phase("download "+item["name"])
    with api.open(f"/actions/artifacts/{item['id']}/zip") as stream, path.open("xb") as output:
        while block := stream.read(1<<20):
            remaining(deadline)
            need(output.tell()+len(block)<=item["bytes"], "oversize service download")
            digest.update(block)
            output.write(block)
    need(path.stat().st_size==item["bytes"] and digest.hexdigest()==item["sha256"],"wrong service archive bytes")
    dest = path.with_suffix("")
    local.extract(path,dest,deadline)
    stop("download "+item["name"],start,deadline)
    return dest


def attach(plan, slug, src, dest):
    """Use only the authenticated publisher's bytes. Retain the original build-input state."""
    from film_pe import embedded_package
    target = production.selected(plan,"sample."+slug)
    receipt = production.verify_delivery_inventory(plan,target,src,ROOT)
    need(target["kind"]=="sample" and target["shipping_role"]==production.FILM_ROLE
         and target["variant_roles"]==["common"], "unexpected demo role")
    image = src / "FHD" / local.PLAYER
    need(exact(receipt["profiles"]["FHD"],dict(role=production.FILM_ROLE,extent=[1920,1080],
             shared_build="shared-film-build",inbox_imports=production.pe_imports(image)))
         and embedded_package(image.read_bytes())==(src/"FHD/film.nwp").read_bytes(),
         "FHD role or embedded package differs")
    dest.mkdir()
    (dest/"FHD").mkdir()
    for path in ATTACHMENTS:
        shutil.copyfile(src/path,dest/path)
    return demo_row(dest,slug,target)


def demo_row(dest,slug,target):
    entry, = [item for item in target["inputs"].values() if item["role"]=="graph"]
    return local.demo(dest,slug,entry["blob"])


def inputs(api,ctx,identity,scratch,dest,deadline):
    start = phase("Production authentication")
    recheck(api,ctx,identity,deadline)
    records = selected_production(api,ctx,identity,deadline)
    folder = download(api,records[0],scratch,deadline)
    need([p.name for p in folder.iterdir()]==[PRODUCTION_PLAN],"ambiguous production plan")
    plan = read(folder/PRODUCTION_PLAN)
    run,attempt = identity
    push = dict(GITHUB_REPOSITORY=ctx["repository"],GITHUB_SHA=ctx["source"],GITHUB_RUN_ID=run,
                GITHUB_RUN_ATTEMPT=attempt,GITHUB_EVENT_NAME="push",GITHUB_REF="refs/heads/main")
    production.validate_plan(plan,ROOT,environ=push)
    dest.mkdir()
    shutil.copyfile(folder/PRODUCTION_PLAN,dest/PRODUCTION_PLAN)
    demos = []
    for slug,item in zip(local.SLUGS,records[1:],strict=True):
        demos.append(attach(plan,slug,download(api,item,scratch,deadline),dest/slug))
    production_info = dict(run=run,attempt=attempt,plan_id=plan["id"],artifacts=records)
    recheck(api,ctx,identity,deadline)
    stop("Production authentication",start,deadline)
    return {"production":production_info,"demos":demos}


def verify_native_tools(folder, release):
    """Treat generated compiler metadata as authoritative even without linker cache entries."""
    from release_inputs import cache_entries
    entries = cache_entries(folder)
    need(entries["CMAKE_BUILD_TYPE"][1]=="Release" and entries["CMAKE_GENERATOR"][1]=="Ninja"
         and sha(Path(entries["CMAKE_MAKE_PROGRAM"][1]))==release["tools"]["CMAKE_MAKE_PROGRAM"],
         "foreign reader or probe toolchain")
    compiler_file, = folder.glob("CMakeFiles/*/CMakeCXXCompiler.cmake")
    compiler = compiler_file.read_text(encoding="utf-8")
    cl, = re.findall(r'^set\(CMAKE_CXX_COMPILER "([^";]+)"\)$',compiler,re.M)
    linkers = re.findall(r'^set\(CMAKE_(?:CXX_COMPILER_)?LINKER "([^";]+)"\)$',compiler,re.M)
    linkers.extend(entries[k][1] for k in ("CMAKE_LINKER","CMAKE_CXX_COMPILER_LINKER") if k in entries)
    candidates = [cl] + ([entries["CMAKE_CXX_COMPILER"][1]] if "CMAKE_CXX_COMPILER" in entries else [])
    need(linkers and all(sha(Path(path))==release["tools"]["CMAKE_LINKER"] for path in linkers)
         and all(sha(Path(path))==release["tools"]["CMAKE_CXX_COMPILER"] for path in candidates),
         "wrong Release compiler or linker")
    return entries


def candidate_targets(ctx, slugs=local.SLUGS, *, deadline=None):
    """The same complete catalog authority; batch only the owned candidate checkout."""
    with candidate_metadata_stage("catalog"):
        catalog = {t["id"]: t for t in production.catalog(ROOT,ctx["source"])}
    targets = [catalog["sample."+slug] for slug in slugs]
    need(all(t["kind"]=="sample" and t["shipping_role"]==production.FILM_ROLE
             and t["variant_roles"]==["common"] for t in targets),"unexpected candidate film roles")
    with candidate_metadata_stage("checkout"):
        if deadline is None:
            production.verify_checkout_sources(ROOT,targets)
        else:
            candidate_checkout_sources(targets, deadline)
    return targets


def candidate_receipt(ctx,candidate,target,toolchain):
    return dict(version=1,role=service.LOCAL_PR_ROLE,state="unqualified-build-input",
                scope=production.SCOPE,candidate=candidate,plan=ctx["plan_id"],target=target,
                toolchain=toolchain,**{k:ctx[k] for k in ("source","tree","repository","run","attempt")})


def require_candidate_worker(ctx, candidate):
    import product_plan as pp

    plan = shared.json_object(os.environ["PLAN"].encode())
    with candidate_metadata_stage("plan"):
        pp.check(plan)
    selection = plan["film_local"]
    need(exact(ctx, context(plan)) and plan["delivery"] == "film-local"
         and os.environ["GITHUB_REPOSITORY"] == REPOSITORY
         and set(candidate) == {"role", "pr", "source_ref", "base"}
         and candidate["role"] == service.LOCAL_PR_ROLE and candidate["pr"] == selection.get("pr")
         and candidate["source_ref"] == selection.get("source_ref")
         and shared.HEX40.fullmatch(candidate["base"]), "foreign film-local worker candidate")
    with candidate_metadata_stage("ancestry"):
        production.git(ROOT, "merge-base", "--is-ancestor", candidate["base"], ctx["source"])


def qualification_rgt1(ctx, candidate):
    """Controller campaign gate; no role or payload can select it."""
    if type(candidate) is not dict or candidate.get("pr")!=RGT1_PR or candidate.get("source_ref")!=RGT1_REF:
        return False
    need(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("GITHUB_EVENT_NAME")=="workflow_dispatch"
         and os.environ.get("GITHUB_WORKFLOW_REF")==f"{REPOSITORY}/{WORKFLOW}@{RGT1_REF}"
         and os.environ.get("GITHUB_REF")==RGT1_REF and os.environ.get("GITHUB_SHA")==ctx["source"],
         "RGT1 requires exact hosted Film-local PR campaign")
    require_candidate_worker(ctx,candidate)
    return True


def worker_record_bytes(folder, name):
    member = production.members.member(folder, name)
    with member.open("rb") as stream:
        raw = stream.read((4 << 20) + 1)
    need(len(raw) <= 4 << 20, "oversize film-local worker record")
    return raw


def worker_record(folder, name):
    return shared.json_object(worker_record_bytes(folder, name))


def worker_record_sha(folder, name):
    return shared.digest(worker_record_bytes(folder, name))


def worker_deadline(deadline):
    need(type(deadline) in (float, int) and math.isfinite(deadline), "invalid film-local worker deadline")
    return remaining(deadline)


def candidate_call(owner, name, family, args, *, env, end, phase="build"):
    """Clip to the original absolute phase end, including floating-point reconstruction."""
    need(math.isfinite(end) and end <= owner.work_end, "invalid candidate stage cutoff")
    left = end - owner.clock()
    need(left > 0, "candidate stage deadline before operation admission")
    clipped = runner_budget.OwnedBuilds(left, left, left, owner.cleanup, clock=owner.clock,
        hard_end=min(owner.hard_end, end + owner.cleanup))
    # Cleanup addition/subtraction can round in either direction. Admission
    # already checked the original owner cutoff; retain that exact operand.
    clipped.work_end = end
    clipped.hard_end = min(owner.hard_end, end + owner.cleanup)
    try:
        clipped.call(name, family, args, cwd=ROOT, env=env, phase=phase)
    except runner_budget.BoundedCommandFailure as exc:
        # The owner already streams the bounded child log. Preserve its last
        # complete metadata observation in the failure summary as well.
        try:
            request = Path(args[-1])
            expected = worker_record_sha(request.parent, request.name)
            prefix = METADATA_TRACE_PREFIX.encode()
            for line in reversed(exc.result.tail.splitlines()):
                if line.startswith(prefix) and len(line) <= 1024:
                    row = shared.json_object(line[len(prefix):])
                    if row.get("request") == expected and row.get("mode") == args[3]:
                        _candidate_metadata_print("LAST observed " + line.decode("ascii"))
                        break
        except Exception:
            _candidate_metadata_print("Candidate metadata failure summary unavailable; original fault retained")
        raise
    # The primitive can report safe retirement in its cleanup interval.
    # The candidate counts retirement within each phase before any successor.
    accepted_at = owner.clock()
    if accepted_at >= end:
        detail = "command retirement reached candidate phase deadline"
        family.fail(name, "phase-retirement-deadline", detail)
        raise TimeoutError(f"{name}: {detail}")
    need(family.first_fault is None, "candidate family closed before phase acceptance")
    return accepted_at


def _candidate_metadata_print(message):
    try:
        print(message, flush=True)
        return True
    except Exception:
        return False  # Diagnostics cannot replace the original command outcome.


def _candidate_metadata_emit(trace, event, *, final=False):
    try:
        now = time.monotonic()
        row = dict(event=event, mode=trace["mode"], target=trace["target"], request=trace["request"],
                   stage=trace["stage"], seconds=round(now - trace["began"], 6), commands=trace["commands"],
                   truncated=trace["truncated"])
        if trace["last"] is not None:
            row["last_started_command"] = dict(trace["last"],
                seconds_ago=round(max(0, now - trace["last_at"]), 6))
        raw = METADATA_TRACE_PREFIX + json.dumps(row, sort_keys=True, separators=(",", ":"))
        size = len(raw.encode("ascii")) + 1
        if size > 1024 or (final and trace["terminal"] >= 2) or (
                not final and trace["bytes"] + size > METADATA_TRACE_BYTES):
            trace["truncated"] = True
            return
        if final:
            trace["terminal"] += 1
        else:
            trace["bytes"] += size
        if not _candidate_metadata_print(raw):
            trace["truncated"] = True
    except Exception:
        trace["truncated"] = True  # Never veto a child because telemetry failed.


def _candidate_metadata_command(args):
    """Closed diagnostic projection; never expose or execute the audit operands."""
    argv = args[1]
    form = "argv" if isinstance(argv, (list, tuple)) else "command-line" if isinstance(argv, str) else "other"
    if isinstance(argv, str):
        # Windows reports the serialized command line, often with executable=None.
        # Recognize only a bounded, roundtrippable list2cmdline spelling. Other
        # spellings still launch normally and receive an unknown diagnostic.
        if len(argv) > CHECKOUT_HASH_ARG_UNITS:
            argv = ()
        else:
            try:
                words = [word[1:-1] if word.startswith('"') and word.endswith('"') else word
                         for word in shlex.split(argv, posix=False)]
                argv = words if subprocess.list2cmdline(words) == argv else ()
            except ValueError:
                argv = ()
    if not isinstance(argv, (list, tuple)):
        argv = ()
    executable = args[0] if isinstance(args[0], str) else argv[0] if argv else None
    program = executable.replace("\\", "/").rsplit("/", 1)[-1].lower() if isinstance(executable, str) else ""
    verb, index = "other", 1
    verbs = {"rev-parse", "ls-tree", "cat-file", "hash-object", "merge-base", "rev-list", "show", "diff", "status"}
    if program in {"git", "git.exe"}:
        while index < min(len(argv), 32):
            word = argv[index]
            if not isinstance(word, str):
                break
            if word in {"-c", "-C", "--git-dir", "--work-tree"}:
                index += 2
            elif word in {"--no-pager", "--literal-pathspecs"}:
                index += 1
            else:
                verb = word if word in verbs else "other"
                break
    return dict(program="git" if program in {"git", "git.exe"} else "other", verb=verb,
                argc=len(argv) if argv else None, form=form)


@contextmanager
def candidate_metadata_stage(stage):
    trace = _METADATA_TRACE.get()
    if trace is None:
        yield
        return
    stage = stage if stage in {"plan", "ancestry", "catalog", "checkout", "source-roster", "historical-calibration",
                              "source-staging", "ordinary-export", "producer-seal"} else "other"
    previous = trace["stage"]
    trace["stage"] = stage
    try:
        _candidate_metadata_emit(trace, "stage-start")
        yield
        _candidate_metadata_emit(trace, "stage-end")
    except BaseException:
        try:
            _candidate_metadata_emit(trace, "stage-failed", final=True)
        except Exception:
            pass  # Never replace the original command/authority failure.
        raise
    finally:
        trace["stage"] = previous


@contextmanager
def candidate_metadata_diagnostics(mode, request):
    """Read-only audit observations in one worker; no command or environment replacement."""
    need(mode in {"candidate-authority", "prepare-candidate", "receive-prepared", "link-candidate", "receive-link"}
         and request.parent.name in {"candidate-authority", *local.SLUGS}, "invalid metadata diagnostic owner")
    trace = dict(mode=mode, target=request.parent.name,
                 request=worker_record_sha(request.parent, request.name), began=time.monotonic(),
                 stage=None, commands=0, bytes=0, terminal=0, truncated=False, last=None, last_at=0)
    token = _METADATA_TRACE.set(trace)

    def observe(event, args):
        if event != "subprocess.Popen" or _METADATA_TRACE.get() is not trace or trace["stage"] is None:
            return
        try:
            if trace["commands"] >= METADATA_TRACE_COMMANDS:
                trace["truncated"], trace["last"] = True, None
                return  # The bound limits observations, never permitted commands.
            trace["commands"] += 1
            trace["last"] = dict(stage=trace["stage"], **_candidate_metadata_command(args))
            trace["last_at"] = time.monotonic()
            _candidate_metadata_emit(trace, "command-start")  # Before the actual child starts.
        except Exception:
            trace["truncated"], trace["last"] = True, None

    try:
        try:
            sys.addaudithook(observe)
        except Exception:
            trace["truncated"] = True
        _candidate_metadata_emit(trace, "worker-start")
        yield
        _candidate_metadata_emit(trace, "worker-end", final=True)
    except BaseException:
        try:
            _candidate_metadata_emit(trace, "worker-failed", final=True)
        except Exception:
            pass
        raise
    finally:
        # Audit hooks cannot be removed. This one becomes inert after its scope.
        _METADATA_TRACE.reset(token)


def candidate_git_argv(args):
    tls = ["-c", "http.sslCAInfo=" + os.environ["SSL_CERT_FILE"]] if os.environ.get("SSL_CERT_FILE") else []
    return ["git", *tls, "-C", str(ROOT), *args]


def candidate_checkout_sources(targets, deadline):
    """Retain Git normalization, with a complete precheck and bounded ordered queries."""
    entries = {}
    for target in targets:
        for path, entry in target["inputs"].items():
            need(isinstance(entry.get("blob"), str) and shared.HEX40.fullmatch(entry["blob"])
                 and (path not in entries or entries[path]["blob"] == entry["blob"]),
                 "invalid or conflicting candidate checkout source")
            entries[path] = entry
    need(0 < len(entries) <= SOURCE_MEMBER_COUNT * len(targets), "candidate checkout source count bound")
    root = Path(ROOT).resolve()
    for path in entries:
        worker_deadline(deadline)
        production.members.member(root, path)  # Check every regular/confined path before the first Git child.

    def fits(paths):
        argv = candidate_git_argv(["hash-object", "--", *paths])
        return (len(paths) <= CHECKOUT_HASH_PATHS and
                len(subprocess.list2cmdline(argv).encode("utf-16-le")) // 2 + 1 <= CHECKOUT_HASH_ARG_UNITS)

    batches, current = [], []
    for path in entries:
        if current and not fits([*current, path]):
            batches.append(current)
            current = []
        need(fits([path]), "candidate checkout command-line bound")
        current.append(path)
    if current:
        batches.append(current)
    for paths in batches:
        worker_deadline(deadline)
        raw = bytearray()
        ceiling = 42 * len(paths)  # Forty hex digits plus LF or CRLF per ordered result.
        def receive(chunk):
            need(len(raw) + len(chunk) <= ceiling, "candidate checkout hash output bound")
            raw.extend(chunk)
        actual = candidate_git_stream(["hash-object", "--", *paths], ceiling=ceiling,
                                      deadline=deadline, sink=receive)
        need(actual == len(raw), "candidate checkout hash byte count differs")
        try:
            records = bytes(raw).decode("ascii")
            hashes = records.splitlines()
        except UnicodeDecodeError:
            raise ValueError("candidate checkout returned invalid hashes") from None
        need(re.fullmatch(r"(?:[0-9a-f]{40}\r?\n)+", records) is not None and len(hashes) == len(paths),
             "candidate checkout returned invalid hash count or rows")
        for path, value in zip(paths, hashes, strict=True):
            need(value == entries[path]["blob"], "consumed checkout source differs from planned Git blob: " + path)
    worker_deadline(deadline)


def candidate_git_stream(args, *, ceiling, deadline, sink):
    """Stream only inside an owned candidate worker; its Job owns Git too.

    The parent's original phase cutoff also covers a blocked pipe/wait here.
    Never call this (or the command-bearing authority functions) from fan-in.
    """
    need(type(ceiling) is int and ceiling >= 0, "invalid candidate Git byte bound")
    worker_deadline(deadline)
    process = subprocess.Popen(candidate_git_argv(args), stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE)  # stderr stays live; no new process group/Job.
    size = 0
    try:
        while True:
            worker_deadline(deadline)
            chunk = process.stdout.read(min(1 << 20, ceiling - size + 1))
            if not chunk:
                break
            need(size + len(chunk) <= ceiling, "candidate Git transfer exceeds byte bound")
            sink(chunk)
            size += len(chunk)
        need(process.wait() == 0, "candidate Git transfer failed")
        worker_deadline(deadline)
        return size
    finally:
        process.stdout.close()
        if process.poll() is None:
            process.kill()
        # This is still the bounded worker, never the parent. The existing
        # owner retires the whole Job, including a stalled Git descendant.
        process.wait()


def candidate_source_roster(ctx, slugs, deadline):
    """Metadata only, before catalog reads or payload materialization."""
    need(isinstance(ctx, dict) and isinstance(ctx.get("source"), str) and shared.HEX40.fullmatch(ctx["source"])
         and slugs and len(set(slugs)) == len(slugs) and set(slugs) <= set(local.SLUGS),
         "invalid candidate source roster scope")
    prefixes = {slug: "samples/" + slug + "/" for slug in slugs}
    raw = bytearray()
    candidate_git_stream(["ls-tree", "-rlz", ctx["source"], "--", *(p[:-1] for p in prefixes.values())],
                         ceiling=SOURCE_METADATA_BYTES, deadline=deadline, sink=raw.extend)
    result = {slug: {} for slug in slugs}
    for row in filter(None, bytes(raw).split(b"\0")):
        meta, name = row.split(b"\t", 1)
        mode, kind, oid, size = meta.decode("ascii").split()
        name = name.decode("utf-8")
        matches = [slug for slug, prefix in prefixes.items() if name.startswith(prefix)]
        need(len(matches) == 1 and mode in ("100644", "100755") and kind == "blob"
             and shared.HEX40.fullmatch(oid) and re.fullmatch(r"[0-9]+", size),
             "non-file or foreign candidate source object")
        slug, = matches
        production.members.relative_name(name)
        need(name not in result[slug] and len(result[slug]) < SOURCE_MEMBER_COUNT,
             "invalid candidate source member count")
        size = int(size)
        need(size <= SOURCE_MEMBER_LIMIT, "candidate source exceeds byte bound before transfer")
        result[slug][name] = {"blob": oid, "bytes": size}
    need(all(result.values()), "missing candidate source roster")
    worker_deadline(deadline)
    return result


def check_source_roster(target, roster):
    """The catalog must classify exactly the already bounded selected tree."""
    inputs = target["inputs"]
    names = [entry["name"] for entry in inputs.values()]
    need(0 < len(inputs) <= SOURCE_MEMBER_COUNT and len(set(names)) == len(names)
         and len({name.casefold() for name in names}) == len(names), "invalid candidate source member count")
    need(set(inputs) == set(roster) and all(
        set(roster[path]) == {"blob", "bytes"} and roster[path]["blob"] == entry["blob"]
        and type(roster[path]["bytes"]) is int and 0 <= roster[path]["bytes"] <= SOURCE_MEMBER_LIMIT
        for path, entry in inputs.items()), "registered source roster/type/size differs")


def stage_candidate_sources(target, out, roster, deadline):
    """Admit every member before copying any; no whole-blob Python buffer."""
    check_source_roster(target, roster)
    for path, entry in target["inputs"].items():
        worker_deadline(deadline)
        size = roster[path]["bytes"]
        name = production.members.relative_name("source/" + entry["name"])
        destination = out / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        need(destination.parent.resolve() == destination.parent and not destination.is_symlink(),
             "linked candidate source destination")
        blob = hashlib.sha1(b"blob " + str(size).encode() + b"\0")
        with destination.open("xb") as stream:
            def receive(chunk):
                blob.update(chunk)
                stream.write(chunk)
            actual = candidate_git_stream(["cat-file", "blob", entry["blob"]], ceiling=size,
                                          deadline=deadline, sink=receive)
        need(actual == size and blob.hexdigest() == entry["blob"], "candidate source Git object identity differs")


def candidate_authority_worker(request):
    folder = production.ordinary_root(request.parent.absolute())
    need(folder.name == "candidate-authority" and request == folder / "request.json",
         "unexpected candidate authority request")
    row = worker_record(folder, request.name)
    need(set(row) == {"context", "candidate", "deadline"}, "invalid candidate authority request")
    worker_deadline(row["deadline"])
    # Bound selected tree entries before PLAN/catalog authentication reads its
    # enrollment/score metadata. No source payload is staged by this worker.
    with candidate_metadata_stage("source-roster"):
        rosters = candidate_source_roster(row["context"], local.SLUGS, row["deadline"])
    require_candidate_worker(row["context"], row["candidate"])
    with candidate_metadata_stage("historical-calibration"):
        calibration_preflight(lambda *args: local.native.git(ROOT, *args))
    info = worker_record(INPUT, "inputs.json")
    need(exact(info["context"], row["context"]) and exact(info["binding"]["production"], row["candidate"])
         and set(info) == {"context", "binding", "seconds"}, "candidate authority input changed")
    targets = candidate_targets(row["context"], deadline=row["deadline"])
    for slug, target in zip(local.SLUGS, targets, strict=True):
        check_source_roster(target, rosters[slug])
    worker_deadline(row["deadline"])
    production.write_new(folder, "result.json", production.encode(dict(row, targets=targets)))


def bounded_members(root, limits, *, git_blobs=False):
    """Closed regular-file namespace and streaming hashes, before any copy/use."""
    root = production.ordinary_root(root)
    directories = {p.as_posix() for name in limits for p in Path(name).parents if p != Path(".")}
    seen = set()
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        need(name not in seen and not path.is_symlink()
             and not getattr(path, "is_junction", lambda: False)(), "linked or aliased prepared input")
        seen.add(name)
        need(name in directories if path.is_dir() else name in limits, "unexpected prepared input: " + name)
    need(seen == set(limits) | directories, "missing prepared inputs")
    result = {}
    for name, ceiling in limits.items():
        path = production.members.member(root, name)
        before = path.stat()
        need((0 if git_blobs else 1) <= before.st_size <= ceiling, "prepared input exceeds byte bound: " + name)
        digest = hashlib.sha256()
        blob = hashlib.sha1(b"blob " + str(before.st_size).encode() + b"\0") if git_blobs else None
        size = 0
        with path.open("rb") as stream:
            while chunk := stream.read(1 << 20):
                size += len(chunk)
                need(size <= ceiling, "prepared input grew beyond byte bound: " + name)
                digest.update(chunk)
                if blob is not None:
                    blob.update(chunk)
        after = path.stat()
        stable = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
        need(size == before.st_size and stable(before) == stable(after), "prepared input changed while reading: " + name)
        result[name] = {"bytes": size, "sha256": digest.hexdigest()}
        if blob is not None:
            result[name]["blob"] = blob.hexdigest()
    return result


def candidate_request(request, *, deadline=None):
    folder = production.ordinary_root(request.parent.absolute())
    need(request == folder / "request.json", "unexpected film-local worker request path")
    row = worker_record(folder, request.name)
    need(set(row) == {"context", "candidate", "target", "profile", "helper_sha256", "slots",
                     "deadline", "prepare_deadline"}
         and folder.name in local.SLUGS and row["target"] == "sample." + folder.name
         and exact(row["profile"], production.PROFILES[0])
         and type(row["slots"]) is int and row["slots"] > 0
         and type(row["prepare_deadline"]) in (int, float) and math.isfinite(row["prepare_deadline"])
         and row["prepare_deadline"] <= row["deadline"], "invalid candidate preparation request")
    worker_deadline(row["deadline"])
    end = row["deadline"] if deadline is None else min(row["deadline"], deadline)
    ctx, candidate = row["context"], row["candidate"]
    with candidate_metadata_stage("source-roster"):
        rosters = candidate_source_roster(ctx, (folder.name,), end)
    require_candidate_worker(ctx, candidate)
    info = worker_record(INPUT, "inputs.json")
    need(exact(info["context"], ctx) and exact(info["binding"]["production"], candidate)
         and set(info) == {"context", "binding", "seconds"}, "candidate input changed before owned preparation")
    target, = candidate_targets(ctx, (folder.name,), deadline=end)
    need(target["id"] == row["target"] and target["slug"] == folder.name, "wrong registered preparation target")
    roster = rosters[folder.name]
    check_source_roster(target, roster)
    shared_helper = production.members.member(folder.parent / "nw02-predecessor", "nw_graph_cli.exe")
    private = production.members.member(folder, "nw_graph_cli.exe")
    need(sha(shared_helper) == sha(private) == row["helper_sha256"], "changed candidate preparation helper")
    for name in ("tmp", "shader-cache"):
        production.ordinary_root(folder / name)
    return row, target, folder, INPUT / "production" / folder.name, roster


def candidate_worker_environment(folder, row):
    need(os.environ.get("NW_CI_SHARED_DIGEST_HELPER") == str(folder.parent / "nw02-predecessor/nw_graph_cli.exe")
         and os.environ.get("NW_CI_SHARED_DIGEST_SHA256") == row["helper_sha256"]
         and os.environ.get("NW_CI_SHARED_DIGEST_SOURCE") == row["context"]["source"]
         and all(os.environ.get(k) == str(row["slots"]) for k in
                 (runner_budget.ENV, "CMAKE_BUILD_PARALLEL_LEVEL", "CTEST_PARALLEL_LEVEL"))
         and all(os.environ.get(k) == str(folder / "tmp") for k in ("TMPDIR", "TMP", "TEMP")),
         "foreign helper, mutable roots or candidate child quota")


def candidate_export_options():
    import nw05_export
    name = shutil.which("dxc.exe")
    need(name is not None, "pinned candidate DXC unavailable")
    dxc = Path(name).resolve(strict=True)
    production.members.member(dxc.parent, dxc.name)
    return dict(settings=nw05_export.ExportSettings(requirements_digest=""),
                dxc_executable=str(dxc), optimization="O2", composition_render_profile="1080p")


def admit_rgt1_export(request,document,output_directory):
    """Reopen authoritative Windows candidate input; no public export switch."""
    need(sys.platform=="win32", "RGT1 candidate publisher requires hosted Windows")
    original=worker_record(request.parent,request.name)
    end=original["prepare_deadline"]-PREPARE_RECEIVE_SECONDS
    row,target,folder,out,roster=candidate_request(request,deadline=end)
    need(qualification_rgt1(row["context"],row["candidate"]) and target["id"] == "sample.theta",
         "only the exact Theta request can use the RGT1 publisher")
    candidate_worker_environment(folder,row)
    graph=production.film_source(target,out)
    need(Path(document.source_name)==graph and Path(output_directory)==folder/"prepared",
         "foreign qualification graph or assets path")
    top=next((v for v in target["inputs"].values() if v["name"]==graph.name),None)
    need(top is not None, "qualification graph absent from exact source roster")
    payload=local._bounded_packet_member(out/"source",graph.name,SOURCE_MEMBER_LIMIT,end)
    from nw03_compiler import parse_graph_text
    checked,diagnostics=parse_graph_text(payload.decode("utf-8"),source_name=str(graph))
    need(production.blob(payload)==top["blob"] and checked==document
         and not any(row.get("severity")=="error" for row in diagnostics),
         "qualification graph differs from admitted source")
    worker_deadline(end)
    return candidate_export_options(),folder/"shader-cache"


def candidate_preparation(request, *, deadline=None):
    """Recompute authority; neither a child result nor a caller flag admits assets."""
    from dataclasses import asdict
    from release_sample_delivery import toolchain

    row, target, folder, out, roster = candidate_request(request, deadline=deadline)
    names = {entry["name"]: SOURCE_MEMBER_LIMIT for entry in target["inputs"].values()}
    need(0 < len(names) == len(target["inputs"]) <= SOURCE_MEMBER_COUNT, "invalid candidate source member count")
    sources = bounded_members(out / "source", names, git_blobs=True)
    need(all(sources[e["name"]]["blob"] == e["blob"] and sources[e["name"]]["bytes"] == roster[p]["bytes"]
             for p, e in target["inputs"].items()),
         "prepared source differs from registered Git blobs")
    graph = production.film_source(target, out)
    options = candidate_export_options()
    files = bounded_members(folder / "prepared", PREPARED_LIMITS)
    meta = worker_record(folder / "prepared", "composition.json")
    need(meta.get("delivery_state") == "whole-film-package" and meta.get("package_file") == "film.nwp"
         and meta.get("source") == graph.name and meta.get("target") == target["slug"]
         and meta.get("render_profile") == row["profile"]["render_profile"]
         and exact(meta.get("render_extent"), row["profile"]["extent"])
         and exact(meta.get("package_bytes"), files["film.nwp"]["bytes"])
         and meta.get("package_sha256") == files["film.nwp"]["sha256"]
         and meta.get("score_sha256") == target["score_sha256"]
         and exact(meta.get("score_end"), target["end"]) and exact(meta.get("presentation_end"), target["end"]),
         "wrong prepared source, profile, package or score identity")
    identity = dict(role=PREPARED_ROLE, request=row, request_sha256=sha(request), target=target, source_objects=roster,
                    source_files=sources, graph_sha256=sources[graph.name]["sha256"],
                    helper_source=row["context"]["source"], toolchain=toolchain(ROOT, row["context"]["source"]),
                    export_options=dict(settings=asdict(options["settings"]), generic_assets=True,
                        optimization=options["optimization"], render_profile=options["composition_render_profile"],
                        dxc={"path": options["dxc_executable"], "sha256": sha(Path(options["dxc_executable"]))}),
                    members=files)
    if qualification_rgt1(row["context"],row["candidate"]):
        identity["qualification"]=dict(role=local.CANDIDATE_CLOSURE,source=row["context"]["source"],
            tree=row["context"]["tree"],plan=row["context"]["plan_id"],profile="FHD",target=target["id"],
            graph_sha256=sources[graph.name]["sha256"],request_sha256=identity["request_sha256"])
    worker_deadline(row["deadline"])
    return identity, options


def check_preparation_result(request, *, deadline=None):
    record, options = candidate_preparation(request, deadline=deadline)
    need(exact(worker_record(request.parent, "prepared-result.json"), record),
         "foreign or incomplete preparation result")
    return record, options


def admit_candidate_prepared(request, *, graph, prepared, output, assets, build, options):
    """Internal linker gate for the actual candidate PLAN, never a main-event alias."""
    need(sys.platform == "win32" and os.environ.get("GITHUB_ACTIONS") == "true"
         and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch",
         "candidate prepared assets require the actual hosted candidate route")
    folder = production.ordinary_root(request.parent.absolute())
    need(request == folder / "link-request.json", "unexpected candidate link request path")
    row = worker_record(folder, request.name)
    need(set(row) == {"preparation", "receipt", "deadline"}, "invalid candidate link request")
    worker_deadline(row["deadline"])
    original = folder / "request.json"
    record, expected_options = check_preparation_result(original, deadline=row["deadline"])
    candidate_worker_environment(folder, record["request"])
    need(row["deadline"] <= record["request"]["deadline"] and row["preparation"] == sha(original)
         and row["receipt"] == sha(production.members.member(folder, "prepared-receipt.json"))
         and exact(worker_record(folder, "prepared-receipt.json"),
                   dict(state="owned-preparation-retired", preparation=record)),
         "unsealed, foreign or changed candidate preparation")
    out = INPUT / "production" / folder.name
    player = folder / "FHD/nodewerk-player.exe"
    need(Path(graph) == production.film_source(record["target"], out)
         and Path(prepared) == folder / "prepared" and Path(output) == player
         and Path(assets) == player.with_suffix(".export") and Path(build) == folder.parent / "shared-film-build"
         and options == expected_options, "foreign candidate link paths or ordinary export options")
    return record


def prepare_candidate_worker(request):
    from release_sample_delivery import composition_source_contract
    import nw03_compiler as compiler
    import nw05_export

    original = worker_record(request.parent, request.name)
    worker_deadline(original["prepare_deadline"])
    produce_end = original["prepare_deadline"] - PREPARE_RECEIVE_SECONDS
    worker_deadline(produce_end)
    row, target, folder, out, roster = candidate_request(request, deadline=produce_end)
    candidate_worker_environment(folder, row)
    worker_deadline(produce_end)
    with candidate_metadata_stage("source-staging"):
        out.mkdir()
        stage_candidate_sources(target, out, roster, produce_end)
    with candidate_metadata_stage("ordinary-export"):
        worker_deadline(produce_end)
        options = candidate_export_options()
        observe, validate = composition_source_contract(out / "source", target)
        # The ordinary read supplies dependency observations and the registered contract.
        with compiler._verified_nw02_executable(folder / "nw_graph_cli.exe", folder,
                                               expected_hash=row["helper_sha256"]):
            document = compiler.load_graph(production.film_source(target, out))
            if qualification_rgt1(row["context"],row["candidate"]) and target["id"] == "sample.theta":
                from nw20_whole_film import _export_film_local_candidate
                _export_film_local_candidate(request,document,folder/"prepared",
                                             observe_source=observe,validate_read=validate)
            else:
                nw05_export.export_film_composition(document, folder / "prepared", settings=options["settings"],
                    dxc_executable=options["dxc_executable"], optimization=options["optimization"],
                    render_profile=options["composition_render_profile"], generic_assets=True,
                    cache_dir=folder / "shader-cache", observe_source=observe, validate_read=validate)
    with candidate_metadata_stage("producer-seal"):
        record, _ = candidate_preparation(request, deadline=produce_end)
        worker_deadline(produce_end)
        # Only the parent promotes this record after independent reception and retirement.
        production.write_new(folder, "prepared-result.json", production.encode(record))
        worker_deadline(produce_end)


def receive_prepared_worker(request):
    """Reconstruct independently under the parent-owned preparation receiver window."""
    folder = production.ordinary_root(request.parent.absolute())
    row = worker_record(folder, "request.json")
    end = row["prepare_deadline"]
    record, _ = check_preparation_result(request, deadline=end)
    candidate_worker_environment(folder, row)
    worker_deadline(end)
    production.write_new(folder, "prepared-checked.json", production.encode(dict(
        request=worker_record_sha(folder, "request.json"), preparation=record,
        result=worker_record_sha(folder, "prepared-result.json"))))


def checked_preparation(request, row, target, end):
    """Parent comparison only, after BOTH preparation and receiver have retired."""
    folder = request.parent
    checked = worker_record(folder, "prepared-checked.json")
    record = worker_record(folder, "prepared-result.json")
    need(set(checked) == {"request", "preparation", "result"}
         and checked["request"] == worker_record_sha(folder, "request.json") == shared.digest(production.encode(row))
         and checked["result"] == worker_record_sha(folder, "prepared-result.json")
         and exact(checked["preparation"], record) and exact(record["request"], row)
         and exact(record["target"], target), "foreign or incomplete owned preparation reception")
    worker_deadline(end)
    return record


def link_candidate_worker(request):
    import film_executable
    from ci import release_inputs

    folder = production.ordinary_root(request.parent.absolute())
    link = worker_record(folder, request.name)
    row, target, _, out, _ = candidate_request(folder / "request.json", deadline=link["deadline"])
    candidate_worker_environment(folder, row)
    options = candidate_export_options()
    player = folder / "FHD/nodewerk-player.exe"
    build = folder.parent / "shared-film-build"
    film_executable.link(production.film_source(target, out), player, player.with_suffix(".export"),
                         build_directory=build, export_options=options, report_path=None,
                         _prepared_assets=folder / "prepared", _candidate_prepared_request=request)
    facts = release_inputs.configuration(build)
    production.write_new(folder, "link-result.json", production.encode(
        {"request": sha(request), "facts": facts, "player": sha(player)}))


@contextmanager
def candidate_link_lease(lock, owner, family, name, allowances):
    """Keep the first-fault transition inside the lease, including receiving."""
    acquired = False
    start = phase(name + " lease wait")
    try:
        while not acquired:
            need(family.first_fault is None, "candidate family closed before link lease")
            left = owner.work_end - owner.clock()
            need(left > 0, "candidate shared-tree lease deadline")
            acquired = lock.acquire(timeout=min(left, 0.1))
        need(family.first_fault is None, "candidate family closed while waiting for link lease")
        need(owner.clock() < owner.work_end, "candidate shared-tree lease deadline")
        stop(name + " lease wait", start, owner.work_end)
        seconds = next(allowances)
        end = min(owner.work_end, owner.clock() + seconds)
        print(f"LEASE CI {name} kind={'cold' if seconds == COLD_LINK_SECONDS else 'warm'} "
              f"allowance={seconds}s work_end={end:.6f} remaining={end-owner.clock():.3f}s", flush=True)
        yield end
    except BaseException as exc:
        family.fail(name, "link-receive" if acquired else "lease", str(exc))
        raise
    finally:
        if acquired:
            lock.release()


def receive_candidate_link(request, prepared, target, end):
    """Owned receiver child only; the parent keeps its lease until this Job retires."""
    from ci import release_inputs

    folder = request.parent
    actual, _ = check_preparation_result(folder / "request.json", deadline=end)
    need(exact(actual, prepared) and exact(worker_record(folder, "prepared-receipt.json"),
                dict(state="owned-preparation-retired", preparation=prepared)), "link changed sealed preparation")
    facts = release_inputs.configuration(folder.parent / "shared-film-build")
    row = prepared["request"]
    ctx, candidate = row["context"], row["candidate"]
    player = production.members.member(folder, "FHD/nodewerk-player.exe")
    need(exact(worker_record(folder, "link-result.json"),
               {"request": sha(request), "facts": facts, "player": sha(player)}), "foreign or incomplete owned link result")
    production.verify_build_facts(facts, ctx, ROOT)
    need(facts["tools"]["NW_DXC_EXECUTABLE"] == prepared["export_options"]["dxc"]["sha256"],
         "prepared and linked DXC identities differ")
    exported = player.with_suffix(".export")
    files = bounded_members(exported, PREPARED_LIMITS)
    need(all(files[name] == prepared["members"][name] for name in
             ("film.nwp", "film_assets.h", "film_profile_stats.json")), "linked assets differ from sealed preparation")
    original = worker_record(folder / "prepared", "composition.json")
    need(exact(worker_record(exported, "composition.json"), dict(original, delivery_state="whole-film-executable",
               executable_bytes=player.stat().st_size, executable_sha256=sha(player), native_assets_verified=True)),
         "incomplete candidate native asset verification")
    out = INPUT / "production" / folder.name
    profile = production._retain_film_profile(out, production.PROFILES[0], player)
    record = dict(candidate_receipt(ctx, candidate, target, prepared["toolchain"]),
                  profiles={"FHD": profile}, build_facts=facts, files=production.inventory(out))
    production.write_new(out, production.RECEIPT, production.encode(record))
    result = demo_row(out, folder.name, target)
    worker_deadline(end)
    return result


def receive_link_worker(request):
    folder = production.ordinary_root(request.parent.absolute())
    need(request == folder / "receive-link-request.json", "unexpected candidate link receiver request")
    receive_raw = worker_record_bytes(folder, request.name)
    receive_row = shared.json_object(receive_raw)
    need(set(receive_row) == {"link", "deadline"}, "invalid candidate link receiver request")
    end = receive_row["deadline"]
    worker_deadline(end)

    link_request = folder / "link-request.json"
    link_raw = worker_record_bytes(folder, link_request.name)
    link_digest = shared.digest(link_raw)
    need(receive_row["link"] == link_digest, "foreign original link request at receiving")
    link = shared.json_object(link_raw)
    sealed_raw = worker_record_bytes(folder, "prepared-receipt.json")
    prepared = shared.json_object(sealed_raw)
    need(set(link) == {"preparation", "receipt", "deadline"}
         and link["preparation"] == worker_record_sha(folder, "request.json")
         and link["receipt"] == shared.digest(sealed_raw)
         and set(prepared) == {"state", "preparation"}
         and prepared["state"] == "owned-preparation-retired", "unsealed preparation at link receiving")
    record = prepared["preparation"]
    need(end <= record["request"]["deadline"], "link receiver cutoff exceeds the candidate owner")
    candidate_worker_environment(folder, record["request"])
    result = receive_candidate_link(link_request, record, record["target"], end)
    out = INPUT / "production" / folder.name
    received = dict(request=link_digest, receive_request=shared.digest(receive_raw),
                    preparation=link["receipt"],
                    receipt=worker_record_sha(out, production.RECEIPT), demo=result)
    worker_deadline(end)
    production.write_new(folder, "link-checked.json", production.encode(received))


def checked_link(request, link, receive_request, receive_row, prepared, target):
    """Bounded parent fan-in, with no catalog/Git/toolchain reconstruction."""
    folder = request.parent
    out = INPUT / "production" / folder.name
    received = worker_record(folder, "link-checked.json")
    receipt = worker_record(out, production.RECEIPT)
    row = prepared["request"]
    expected = candidate_receipt(row["context"], row["candidate"], target, prepared["toolchain"])
    need(set(received) == {"request", "receive_request", "preparation", "receipt", "demo"}
         and received["request"] == worker_record_sha(folder, request.name) == shared.digest(production.encode(link))
         and received["request"] == receive_row["link"]
         and received["receive_request"] == worker_record_sha(folder, receive_request.name)
             == shared.digest(production.encode(receive_row))
         and received["preparation"] == worker_record_sha(folder, "prepared-receipt.json") == link["receipt"]
         and received["receipt"] == worker_record_sha(out, production.RECEIPT)
         and set(receipt) == {*expected, "profiles", "build_facts", "files"}
         and exact({key: receipt[key] for key in expected}, expected)
         and set(receipt["profiles"]) == {"FHD"}
         and received["demo"].get("target") == target["id"]
         and received["demo"].get("receipt") == received["receipt"], "foreign or incomplete owned link reception")
    worker_deadline(receive_row["deadline"])
    return received["demo"]


def build_candidate_films(ctx, selection, scratch, deadline):
    from independent_builds import prepare_shared_digest_for_checkout

    info = worker_record(INPUT, "inputs.json")
    candidate = info["binding"]["production"]
    need(exact(info["context"], ctx) and candidate["pr"] == selection["pr"]
         and candidate["source_ref"] == selection["source_ref"]
         and set(info) == {"context", "binding", "seconds"}, "wrong candidate input stage")
    need(sys.platform == "win32", "candidate export requires hosted Windows")
    owner = native_owner(deadline)
    slots = runner_budget.hosted_build_slots()
    authority = scratch / "candidate-authority"
    authority.mkdir()
    auth_end = min(owner.work_end, owner.clock() + AUTHORITY_SECONDS)
    auth_row = dict(context=ctx, candidate=candidate, deadline=auth_end)
    request = authority / "request.json"
    production.write_new(authority, request.name, production.encode(auth_row))
    env = runner_budget.child_environment(1)
    env.update(PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1")
    candidate_call(owner, "film-local/candidate-authority", owner.family(), worker_command("candidate-authority", request),
                   env=env, end=auth_end, phase="source")
    admitted = worker_record(authority, "result.json")
    need(set(admitted) == {*auth_row, "targets"} and exact({key: admitted[key] for key in auth_row}, auth_row)
         and [target["id"] for target in admitted["targets"]] == ["sample." + slug for slug in local.SLUGS],
         "foreign or incomplete candidate authority result")
    worker_deadline(auth_end)
    targets = admitted["targets"]
    dest = INPUT / "production"
    dest.mkdir()
    helper_end = min(owner.work_end, owner.clock() + CANDIDATE_HELPER_SECONDS)
    shared_env = prepare_shared_digest_for_checkout(
        scratch, (CANDIDATE_HELPER_SECONDS, NATIVE_RETIRE_SECONDS), ctx["source"], parent=owner)
    helper_sha = shared_env["NW_CI_SHARED_DIGEST_SHA256"]
    helper = production.members.member(scratch / "nw02-predecessor", "nw_graph_cli.exe")
    need(shared_env == {"NW_CI_SHARED_DIGEST_HELPER": str(helper), "NW_CI_SHARED_DIGEST_SHA256": sha(helper),
                        "NW_CI_SHARED_DIGEST_SOURCE": ctx["source"]}, "foreign candidate helper predecessor")
    worker_deadline(helper_end)
    lock, tasks = Lock(), []
    # This single iterator is consumed only while holding the tree lease.
    allowances = iter((COLD_LINK_SECONDS,) + (LINK_SECONDS,) * (len(local.SLUGS) - 1))
    for slug, target in zip(local.SLUGS, targets, strict=True):
        folder = scratch / slug
        folder.mkdir()
        for name in ("tmp", "shader-cache"):
            (folder / name).mkdir()
        shutil.copyfile(helper, folder / helper.name)
        name = f"film-local/FHD/{slug}"

        def arm(count, family, *, folder=folder, target=target, name=name):
            began = phase(name)
            try:
                prepare_end = min(owner.work_end, owner.clock() + PREPARE_SECONDS + PREPARE_RECEIVE_SECONDS)
                produce_end = prepare_end - PREPARE_RECEIVE_SECONDS
                worker_deadline(produce_end)
                row = dict(context=ctx, candidate=candidate, target=target["id"], profile=production.PROFILES[0],
                           helper_sha256=helper_sha, slots=count, deadline=owner.work_end, prepare_deadline=prepare_end)
                request = folder / "request.json"
                production.write_new(folder, request.name, production.encode(row))
                env = runner_budget.child_environment(count)
                env.update(shared_env, PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1",
                           TMP=str(folder / "tmp"), TEMP=str(folder / "tmp"), TMPDIR=str(folder / "tmp"))
                prepared_at = candidate_call(owner, name + "/prepare", family,
                                             worker_command("prepare-candidate", request), env=env, end=produce_end)
                receive_end = min(prepare_end, prepared_at + PREPARE_RECEIVE_SECONDS)
                candidate_call(owner, name + "/receive-prepared", family, worker_command("receive-prepared", request),
                               env=env, end=receive_end)
                prepared = checked_preparation(request, row, target, receive_end)
                production.write_new(folder, "prepared-receipt.json", production.encode(
                    dict(state="owned-preparation-retired", preparation=prepared)))
                worker_deadline(receive_end)
                print(f"RECEIVED CI {name}/prepare slots={count} remaining={remaining(owner.work_end):.3f}s", flush=True)
                worker_deadline(receive_end)
                with candidate_link_lease(lock, owner, family, name, allowances) as link_end:
                    link_started = phase(name + " link and receipt")
                    request = folder / "link-request.json"
                    link = dict(
                        preparation=sha(folder / "request.json"), receipt=sha(folder / "prepared-receipt.json"),
                        deadline=link_end)
                    production.write_new(folder, request.name, production.encode(link))
                    linked_at = candidate_call(owner, name + "/link", family,
                                               worker_command("link-candidate", request), env=env, end=link_end)
                    receive_end = min(owner.work_end, linked_at + LINK_RECEIVE_SECONDS)
                    receive_request = folder / "receive-link-request.json"
                    receive_row = dict(link=shared.digest(production.encode(link)), deadline=receive_end)
                    left = worker_deadline(receive_end)
                    print(f"LEASE RECEIVE CI {name} work_end={receive_end:.6f} remaining={left:.3f}s", flush=True)
                    production.write_new(folder, receive_request.name, production.encode(receive_row))
                    candidate_call(owner, name + "/receive-link", family,
                                   worker_command("receive-link", receive_request), env=env, end=receive_end)
                    result = checked_link(request, link, receive_request, receive_row, prepared, target)
                    # Completion and receipt construction still belong to the
                    # sole tree lease; even exit0 is not a release by itself.
                    stop(name + " link and receipt", link_started, receive_end)
                    stop(name, began, owner.work_end)
                    worker_deadline(receive_end)
                    return result
            except BaseException as exc:
                family.fail(name, "prepare-or-receive", str(exc))
                raise

        tasks.append((name, "candidate-four-films", arm))
    # One required family, at most four balanced owners, canonical result order.
    # Each first-ready arm can link while peers continue their private prepare.
    results = runner_budget.run_independent_owned(tasks, owner=owner, max_workers=4, total=slots).require_success()
    need(len(results) == len(local.SLUGS) and sha(helper) == helper_sha, "incomplete candidate preparation join")
    worker_deadline(owner.work_end)
    info["binding"]["demos"] = results
    info["files"] = local.files(dest, local.INDEX, owner.work_end)
    worker_deadline(owner.work_end)
    save(INPUT / "inputs.json", info)
    worker_deadline(owner.work_end)
    return owner.work_end


def _candidate_profile_authority(ctx,target_id,receipt_sha,artifact):
    authority = {key:ctx[key] for key in ("repository","source","tree","run","attempt")}
    authority.update(plan=ctx["plan_id"],target=target_id,profile="FHD",receipt_sha256=receipt_sha)
    if artifact is not None:
        authority["artifact"] = artifact
    return authority


def check_rgt1_replay(request,target,root,profile,authority,expires):
    """Reopen the trusted Linux worker's exact original-artifact request, never Windows scratch."""
    row=worker_record(request.parent,request.name)
    ctx,candidate=row["context"],row["candidate"]
    need(sys.platform=="linux" and os.getpgrp()==os.getpid() and request.name=="request.json"
         and qualification_rgt1(ctx,candidate) and row["role"]=="FHD" and row["deadline"]==expires
         and exact(profile,production.PROFILES[0]) and target["id"]=="sample."+row["target"],
         "not an owned authenticated Film-local candidate replay")
    worker_deadline(expires)
    packet=request.parent.parent.parent/row["artifact"]
    need(root==packet/"production"/row["target"], "foreign candidate replay root")
    idx=local._bounded_packet_member(packet,local.INDEX,16<<20,expires)
    doc=shared.json_object(idx)
    need(shared.digest(idx)==row["index"] and exact({key:doc[key] for key in ctx},ctx)
         and exact(doc["production"],candidate) and worker_record_sha(root,production.RECEIPT)==row["input"]
         and exact(authority,_candidate_profile_authority(ctx,target['id'],row["input"],
                 {"id":row["artifact"],"sha256":row["archive"],"index_sha256":row["index"]})),
         "candidate original archive, index or receipt authority differs")


def verify_candidate_film(ctx, candidate, folder, target, deadline, *, sampled_allowance=900, artifact=None,
                          qualification_request=None):
    from release_sample_delivery import toolchain

    started = phase("independent FHD " + target["slug"])
    folder = production.ordinary_root(folder)
    record = (worker_record(folder,production.RECEIPT) if qualification_request is not None
              else read(folder/production.RECEIPT))
    expected = candidate_receipt(ctx, candidate, target, toolchain(ROOT, ctx["source"]))
    need(set(record) == {*expected, "profiles", "build_facts", "files"}
         and exact({k: record[k] for k in expected}, expected), "wrong candidate film receipt")
    files = production.inventory(folder, excluded=(production.RECEIPT,))
    names = {"source/" + entry["name"] for entry in target["inputs"].values()}
    names.update(path for path in ATTACHMENTS if path != production.RECEIPT)
    need(set(files) == names and exact(files, record["files"]), "open or changed candidate film")
    production.verify_sources(ROOT, target, folder)
    production.verify_build_facts(record["build_facts"], ctx, ROOT)
    need(set(record["profiles"]) == {"FHD"}, "candidate must contain only FHD")
    authority=_candidate_profile_authority(ctx,target["id"],worker_record_sha(folder,production.RECEIPT),artifact)
    profile, profile_record=production.PROFILES[0], record["profiles"]["FHD"]
    if qualification_request is None:
        proof=production.verify_film(target,folder,profile,profile_record,
            sampled_remaining=min(sampled_allowance,remaining(deadline)),expires=deadline,replay_authority=authority)
    else:
        proof=_verify_campaign_fhd(target,folder,profile,profile_record,authority,qualification_request,
                                   deadline,sampled_allowance)
    demo = demo_row(folder, target["slug"], target)
    stop("independent FHD " + target["slug"], started, deadline)
    return demo, proof


def _verify_campaign_fhd(target,folder,profile,profile_record,authority,request,deadline,sampled_allowance):
    """One structural reopen in a private owned group, with a separate actual-program replay."""
    started=phase("source demand "+target["slug"])
    raw=worker_record_bytes(request.parent,request.name)
    opened=production._reopen_film_structure(target,folder,profile,profile_record,
        replay_authority=authority,expires=deadline,_film_local=request)
    demand=production._campaign_profile_demand(target,folder,profile,profile_record,authority,opened,deadline,request)
    packet=folder.parent.parent
    need(shared.digest(local._bounded_packet_member(packet,local.INDEX,16<<20,deadline))==
         authority["artifact"]["index_sha256"] and
         worker_record_sha(folder,production.RECEIPT)==authority["receipt_sha256"] and
         worker_record_bytes(request.parent,request.name)==raw,"sealed demand inputs changed")
    worker_deadline(deadline)
    production.seal_profile_stencil_demand(request.parent,raw,demand)
    del demand
    stop("source demand "+target["slug"],started,deadline)
    started=phase("actual replay "+target["slug"])
    proof=production._verify_reopened_film(target,folder,profile,opened,
        sampled_remaining=min(sampled_allowance,remaining(deadline)),expires=deadline,replay_authority=authority)
    stop("actual replay "+target["slug"],started,deadline)
    return proof


def verify_candidate_films(ctx, candidate, root, deadline, *, authenticated_artifact=None):
    """Direct offline replay. Typed roles require the original, caller-authenticated Actions identity.

    Pass the API-authenticated original archive ID and digest, not a local ZIP's
    self-asserted hash. Recheck that exact packet's sealed index and files here
    before and after opening any production profile.
    """
    need({p.name for p in root.iterdir()} == set(local.SLUGS), "wrong candidate film inventory")
    from raster_subdivision_verify import ROLE as STENCIL, artifact_identity
    from raster_mesh_topology_verify import ROLE as TOPOLOGY
    def check_packet():
        if authenticated_artifact is None:
            return
        artifact_identity(authenticated_artifact)
        need(set(authenticated_artifact) == {"id","sha256","index_sha256"}
             and root.name == "production" and root.parent.name == authenticated_artifact["id"],
             "direct verification requires the authenticated original packet root and index")
        doc = local.verify(root.parent,authenticated_artifact["index_sha256"],deadline)
        need(exact({k:doc[k] for k in ctx},ctx) and exact(doc["production"],candidate),
             "direct verification packet differs from the accepted source/run/attempt")
    check_packet()
    demos, checked = [], {}
    for target in candidate_targets(ctx):
        demo, proof = verify_candidate_film(ctx, candidate, root / target["slug"], target, deadline,
                                           artifact=authenticated_artifact)
        demos.append(demo)
        roles = production.program_replay_roles(proof)
        for role in (STENCIL,TOPOLOGY):
            if role in roles:
                checked.setdefault(role, {})[target["id"]] = roles[role]
    check_packet()
    return {"production": candidate, "demos": demos, **checked}


def worker_command(mode, request):
    return [sys.executable, "-u", str(Path(__file__).resolve()), mode, "--request", str(request)]


def version_rule_hashes(root):
    # This JSON has no eol attribute. Accept only the two exact checkouts of
    # the tracked blob (the Windows bootstrap hashes the raw active file).
    raw = production.git(root,"show","HEAD:tools/nw01/tool-version-identities.json")
    return {shared.digest(raw),shared.digest(raw.replace(b"\n",b"\r\n"))}


def calibration_preflight(query):
    """Fixed bytes and literal index/commit entry, inside the caller's owner."""
    local.source.calibration_source()
    path, blob = local.source.CALIBRATION, local.source.CALIBRATION_BLOB
    need(query("ls-files", "--stage", "--", path) == f"100644 {blob} 0\t{path}"
         and query("ls-tree", "HEAD", "--", path) == f"100644 blob {blob}\t{path}",
         "historical calibration is not the fixed tracked object")
    return local.source.calibration_identity()


def calibration_build_objects():
    import common_reader_transfer as reader
    import focused_native_setup as focused
    required = (local.source.SOURCE, local.source.CALIBRATION)
    names = focused.tracked_inputs(required)
    need(set(required) <= set(names), "missing gallery build source")
    objects = reader.source_objects(names)
    local.source.require_calibration_objects(objects)
    return objects


def build_tools(scratch, revision, deadline):
    """Build only the normal Release helper, fixed headers, reader and enumeration probe."""
    import common_reader_transfer as reader
    import focused_native_setup as focused
    import nw03_compiler as compiler
    import release_inputs
    from ci.native_budget import host_sample
    from functools import partial

    start = phase("Release setup")
    owner = native_owner(min(deadline, start + 480), 360)
    probe_command = partial(setup_probe, owner, owner.family())
    def query(*args):
        checked = probe_command("calibration-" + args[0], ["git", "-C", ROOT, *args], cwd=ROOT, timeout=20)
        need(checked.returncode == 0, "calibration Git probe failed")
        return checked.stdout.strip()
    calibration = calibration_preflight(query)
    host = host_sample()
    slots = runner_budget.hosted_build_slots()
    bootstrap = Path(os.environ["RUNNER_TEMP"])/"nw01-bootstrap-provenance.json"
    dxc = Path(shutil.which("dxc.exe")).resolve()
    tools = local.native.toolchain(ROOT, bootstrap, dxc, revision, probe=probe_command)
    runtime, probe, studio = (scratch/name for name in ("runtime","probe","studio"))
    toolchain = ROOT/"cmake/toolchains/msvc-x64.cmake"

    def compile_target(label, directory, configure, targets, count, family):
        env = runner_budget.child_environment(count)
        for step,argv in (("configure",configure),("build",["--build",directory,"--target",*targets,"--parallel",count])):
            owner.call(f"{label}/{step}", family, ["cmake", *map(str, argv)], cwd=ROOT, env=env, phase=step)

    def runtime_reader_build(count, family):
        compile_target("runtime-reader/runtime",runtime,["--preset","nw07-release","-B",runtime,"-DNW_ENFORCE_PINNED_TOOLCHAIN=ON"],
                       ["nw_graph_cli","nw_offline_shaders","nw_offline_display_shader"],count,family)
        # Studio only needs the already retired runtime tree, not the probe.
        compile_target("runtime-reader/reader",studio,["-S",ROOT/"src/studio","-B",studio,"-G","Ninja",
                       "-DCMAKE_BUILD_TYPE=Release","-DNW_BUILD_PROFILE=release","-DNW_CI_FAST_BUILD=OFF",
                       "-DNW_ENABLE_DLSS=OFF","-DCMAKE_TOOLCHAIN_FILE="+str(toolchain),"-DNW_STUDIO_ROOT="+str(ROOT),
                       "-DNW_STUDIO_RUNTIME_BUILD_DIR="+str(runtime)],["nodewerk-studio-preview"],count,family)

    def probe_build(count, family):
        compile_target("probe",probe,["-S",ROOT/"src/nw11","-B",probe,"-G","Ninja","-DCMAKE_BUILD_TYPE=Release",
                       "-DCMAKE_CXX_COMPILER="+shutil.which("cl.exe")],["nw11_capability_probe"],count,family)

    tasks = (("runtime-reader", "runtime-reader", runtime_reader_build), ("probe", "probe", probe_build))
    runner_budget.run_independent_owned(tasks, owner=owner, total=slots).require_success()
    release = release_inputs.configuration(runtime)
    verify_native_tools(probe,release)
    entries = verify_native_tools(studio,release)
    need(all(entries[k][1]==v for k,v in {"NW_BUILD_PROFILE":"release","NW_CI_FAST_BUILD":"OFF",
         "NW_ENABLE_DLSS":"OFF","NW_ACTIVE_TOOLCHAIN_ID":"msvc-ltcg"}.items()),"wrong Studio profile")
    executables = {local.device.READER:studio/local.device.READER,local.PROBE:probe/local.PROBE}
    helper = runtime/"nw_graph_cli.exe"
    active = {k:dict(path=str(path),sha256=sha(path)) for k,path in {
          "reader":executables[local.device.READER],"nw02":helper,"dxc":dxc,
          **{n:dxc.with_name(n) for n in focused.DXC_FILES[1:]}}.items()}
    focused.recorded_tools({"tools":active},tools)
    with compiler._verified_nw02_executable(helper,runtime,expected_hash=active["nw02"]["sha256"],
                                          command=probe_command):
        remaining(owner.work_end)
    facts = dict(release=release,bootstrap=tools["bootstrap_sha256"],tools=reader.comparable_tools(tools),
                 helper=sha(helper),headers={n:sha(runtime/"shaders/generated"/n) for n in focused.RUNTIME_HEADERS},
                 overlay={n:sha(studio/"generated/nw08-authoring-runtime"/n) for n in ("package_player.cpp","package_player.h")},
                 slots=slots,cpus=host.logical_cpus,ram=host.ram_total_bytes,available=host.ram_available_bytes,
                 objects=calibration_build_objects(), calibration=calibration)
    facts["setup_seconds"] = stop("Release setup",start,owner.work_end)
    return executables,active,facts


def prepare(scratch,tools,pair,deadline):
    import debris_retained_geometry as guard
    start = phase("prepare two ordinary packages")
    owner = native_owner(min(deadline, start + 120), 100)
    work = guard.Deadline(owner.work_end, "observer preparation")
    pair.mkdir()
    (pair/"end-gallery.nwgraph").write_bytes(local.source.calibration_source())
    request = scratch/"prepare.json"
    save(request,dict(output=str(pair),tools=tools,deadline=work.expires, source_mode=local.source.CALIBRATION_MODE))
    env = runner_budget.child_environment(runner_budget.hosted_build_slots())
    env.update(PYTHONUNBUFFERED="1", PYTHONPATH=os.pathsep.join(map(str,(ROOT/"tools",ROOT/"tools/ci"))))
    command = [sys.executable, ROOT/"tools/ci/nw45_point_shadow_native.py", "prepare", request]
    owner.call("film-local/prepare", owner.family(), list(map(str, command)), cwd=ROOT, env=env, phase="build")
    guard.verify_tools(tools,work)
    return stop("prepare two ordinary packages",start,work.expires)


def pair_replay(pair, deadline, *, archive=None):
    """Fresh five-source Linux replay of all eight actual slots. No hosted-device predicates."""
    import nw45_point_shadow_native as gallery
    calibration = local.source.calibration_source()
    variants = local.source.reduced_sources(calibration)
    oracle = gallery.encoded(gallery.reference(variants))
    need((pair/"end-gallery.nwgraph").read_bytes()==calibration and (pair/"oracle.json").read_bytes()==oracle
         and exact(read(pair/"prepared.json"), dict(producer_compiles=5,expected_compiles=5,
                         compared_slots=8,oracle_sha256=shared.digest(oracle))),"gallery authority differs")
    cache,models = {},[]
    with gallery.SolidSurfaceReplay(archive=archive,expires=deadline) as replay:
        for arm in local.pixels.ARMS:
            remaining(deadline)
            directory = pair/arm
            path = directory/(arm+".nwgraph")
            need(path.read_bytes()==variants[arm],"wrong source arm")
            roles = gallery.observer_roles(path)
            model = gallery.verify_observer((directory/"scene.nwp").read_bytes(),*roles)
            models.append(model)
            rows = []
            for slot,(shader,actual) in enumerate(zip(roles[3][5],model.shaders,strict=True),1):
                ordinal = cache.setdefault(gallery.role_key(shader),len(cache))
                args = dict(hlsl=shader.hlsl,slot=ordinal,actual_dxil=actual.blob)
                checked = (replay.verify_layered_compositor(**args) if shader.entry_point=="FilmCompose"
                           else replay.verify(**args,entry_point=shader.entry_point))
                rows.append(gallery.role_record(slot,shader,actual.blob,checked["canonical_ir_sha256"]))
            need(exact(gallery.read_records(directory/"programs.json"),rows),"source-selected role mismatch")
        metrics = replay.metrics()
    gallery.compare_packages(*models)
    need(metrics["distinct_compiles"]==5 and metrics["matched_slots"]==8,"incomplete role replay")
    remaining(deadline)
    print("END film-local Linux replay 5 fresh programs, 8 actual slots",flush=True)
    return metrics


def imports(packet,slugs=local.SLUGS):
    names = ["bin/"+local.device.READER,"bin/"+local.PROBE,
             *(f"production/{s}/FHD/{local.PLAYER}" for s in slugs)]
    return {name:production.pe_imports(packet/name) for name in names}


def tracked(*,qualification=False):
    names=(*local.HELPERS,local.CANDIDATE_HELPER) if qualification else local.HELPERS
    return {"run-local.ps1":"tools/run-local.ps1",**{"tools/"+p:"tools/"+p for p in names}}


def qualification_helper_roster(packet,revision,end,*,stage=False):
    """Bind bounded packet files to immutable Git blobs, in two bounded calls."""
    mapping=tracked(qualification=True)
    extra="tools/"+local.CANDIDATE_HELPER
    need(shared.HEX40.fullmatch(revision) and len(mapping)==len(local.HELPERS)+2<=100,
         "unexpected candidate helper roster")
    query="".join(f"{revision}:{mapping[name]}\n" for name in sorted(mapping)).encode("ascii")
    def batch(mode):
        return subprocess.run(candidate_git_argv(["cat-file",mode]),input=query,stdout=subprocess.PIPE,
                              check=True,timeout=remaining(end)).stdout
    info=batch("--batch-check").splitlines()
    need(len(info)==len(mapping), "candidate Git helper info incomplete")
    rows=[]
    for name,row in zip(sorted(mapping),info,strict=True):
        m=re.fullmatch(rb"([a-f0-9]{40}) blob ([1-9][0-9]{0,6})",row)
        need(m is not None, "invalid candidate Git helper metadata")
        size=int(m[2])
        need(size <= (local.CANDIDATE_HELPER_MAX if name==extra else 1<<20), "oversize candidate Git helper")
        rows.append((name,m[1].decode("ascii"),size,row))
    need(sum(size for _,_,size,_ in rows)<=8<<20, "oversize candidate Git helper roster")
    data=batch("--batch")
    offset=0
    manifest=[]
    for name,blob,size,header in rows:
        worker_deadline(end)
        start=offset+len(header)+1
        finish=start+size
        need(data[offset:start]==header+b"\n" and data[finish:finish+1]==b"\n",
             "invalid candidate Git helper envelope")
        member=data[start:finish]
        need(len(member)==size and production.blob(member)==blob, "candidate source Git helper differs")
        if stage:
            shared.copy_member(packet,name,member)
        else:
            need(local._bounded_packet_member(packet,name,size,end)==member,
                 "candidate installed helper differs from Git: "+name)
        manifest.append(dict(path=name,blob=blob,bytes=size,sha256=shared.digest(member)))
        offset=finish+1
    need(offset==len(data), "trailing Git helper material")
    return dict(helpers=dict(count=len(manifest),sha256=production.digest(manifest)),
                decoder=next(row for row in manifest if row["path"]==extra))


def stage_helpers(packet,scratch,revision,end,*,qualification=False):
    import nw11_pack_python_runtime as runtime
    closure=None
    if qualification:
        closure=qualification_helper_roster(packet,revision,end,stage=True)
    else:
        for target,source in tracked().items():
            shared.copy_member(packet,target,shared.source_bytes(ROOT,revision,source))
    archive = scratch/"runtime.zip"
    packed = runtime.pack(Path(sys.base_prefix),archive)
    local.extract(archive,packet/"python",end)
    items = local.files(packet/"python",local.INDEX,end)
    need(len(items)==packed["file_count"],"runtime packing differs")
    if qualification:
        local.candidate_startup_manifest(packet,end,staged=True)
        shared.copy_member(packet,local.CANDIDATE_PTH,local.CANDIDATE_PTH_BYTES)
        closure["runtime"]=local.candidate_startup_manifest(packet,end)
        items=local.files(packet/"python",local.INDEX,end)
        need(len(items)==packed["file_count"]+1,"foreign generated startup policy")
        packed["file_count"]=len(items)
        return dict(packed,manifest=production.digest(items)),closure
    return dict(packed,manifest=production.digest(items))


def powershell():
    return Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"


def smoke(packet, scratch, deadline, *, qualification=False):
    owner = native_owner(deadline, 120)
    path = scratch/"sealed release with spaces"
    shutil.copytree(packet,path)
    anchors = {"index":sha(packet/local.INDEX),"launcher":sha(packet/"run-local.ps1")}
    command = [powershell(),"-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass","-File",
               path/"run-local.ps1","-ExpectedIndex",anchors["index"],"-ExpectedArchive","0"*64,"-VerifyOnly"]
    if qualification:
        command.append("-RequireCandidateStartup")
    env = {k:v for k,v in os.environ.items() if k.upper() in
           ("SYSTEMROOT","WINDIR","TEMP","TMP","SYSTEMDRIVE","COMSPEC","USERPROFILE","LOCALAPPDATA","APPDATA")}
    env["PATH"] = str(powershell().parent)+os.pathsep+str(Path(os.environ["SystemRoot"])/"System32")
    owner.call("film-local/verify-only", owner.family(), list(map(str, command)), cwd=path, env=env, phase="build")
    need(sha(path/local.INDEX)==anchors["index"] and
         exact(local.files(path,local.INDEX,owner.work_end),read(packet/local.INDEX)["files"]),"smoked files changed")
    return anchors


def build(ctx,scratch,deadline):
    need(sys.platform=="win32" and sys.version_info[:2]==(3,12),"Windows Python 3.12 required")
    info = read(INPUT/"inputs.json")
    need(exact(info["context"],ctx),"wrong authenticated input stage")
    packet = scratch/"packet"
    packet.mkdir()
    executables,tools,facts = build_tools(scratch,ctx["source"],deadline)
    facts["observer_seconds"] = prepare(scratch,tools,packet/"pair",deadline)
    start = phase("stage, close and smoke packet")
    end = min(start+160,deadline)
    facts["transfer_seconds"] = info["seconds"]
    (packet/"bin").mkdir()
    for name,file in executables.items():
        shutil.copyfile(file,packet/"bin"/name)
    shutil.copytree(INPUT/"production",packet/"production")
    need(exact(local.files(packet/"production",local.INDEX,end),info["files"]),"staged Production input changed")
    facts["imports"] = imports(packet)
    candidate=info["binding"]["production"]
    qualification=qualification_rgt1(ctx,candidate)
    if qualification:
        facts["python"],facts["candidate_startup"]=stage_helpers(packet,scratch,ctx["source"],end,qualification=True)
    else:
        facts["python"] = stage_helpers(packet,scratch,ctx["source"],end)
    (packet/"provenance").mkdir()
    save(packet/"provenance/build.json",facts)
    doc = dict(ctx,**info["binding"],files=local.files(packet,local.INDEX,end),
               build=sha(packet/"provenance/build.json"))
    save(packet/local.INDEX,doc)
    anchors = smoke(packet,scratch,end,qualification=True) if qualification else smoke(packet,scratch,end)
    need(not PACKET.exists(),"refusing reused handoff directory")
    shutil.copytree(packet,PACKET)
    need(exact(local.files(PACKET,local.INDEX,end),doc["files"]) and sha(PACKET/local.INDEX)==anchors["index"],
         "post-smoke packet changed")
    if qualification:
        check_qualification_packet(PACKET,ctx,anchors["index"],end)
    stop("stage, close and smoke packet",start,end)
    return anchors


def verify_build(packet, facts, deadline, *, qualification=False):
    import focused_native_setup as focused
    import nw08_authoring_runtime_overlay as overlay
    import nw11_pack_python_runtime as runtime
    import release_inputs
    need(set(facts)=={"release","bootstrap","tools","helper","headers","overlay","slots","cpus","ram","available",
                      "objects","calibration","setup_seconds","observer_seconds","transfer_seconds","imports","python"}
         | ({"candidate_startup"} if qualification else set()),
         "wrong Release build facts")
    local.source.calibration_source()
    need(exact(facts["calibration"],local.source.calibration_identity()), "wrong historical calibration identity")
    local.source.require_calibration_objects(facts["objects"])
    need(facts["objects"]==calibration_build_objects()
         and exact(facts["imports"],imports(packet)), "unbound build source or PE imports")
    need(all(type(facts[k]) is int and facts[k]>0 for k in ("slots","cpus","ram","available"))
         and all(type(facts[k]) in (int,float) and 0<facts[k]<=cap for k,cap in
             (("setup_seconds",460),("observer_seconds",100),("transfer_seconds",160))),
         "invalid allocation or build deadline")
    need(set(facts["headers"])==set(focused.RUNTIME_HEADERS)
         and all(shared.HEX64.fullmatch(v) for v in (facts["bootstrap"],facts["helper"],*facts["headers"].values())),
         "unmeasured runtime or helper inputs")
    with tempfile.TemporaryDirectory() as name:
        dest = Path(name)
        overlay.generate(ROOT,dest)
        need(facts["overlay"]=={k:sha(dest/k) for k in ("package_player.cpp","package_player.h")},
             "generated authoring overlay differs from source")
    release = facts["release"]
    need(set(release)=={"effective","tools"} and all(release["effective"].get(k)==v for k,v in
         {**release_inputs.EXPECTED,"NW_CI_FAST_BUILD":"OFF"}.items()),"wrong production configure")
    binaries = release["tools"]
    tools = facts["tools"]
    need(set(tools)=={"dxc_banner","windows_sdk_version","identity_rules_sha256","files"}
         and set(tools["files"])=={"cmake.exe","ninja.exe","clang-cl.exe","lld-link.exe",*focused.DXC_FILES}
         and set(binaries)=={"CMAKE_CXX_COMPILER","CMAKE_LINKER","CMAKE_MAKE_PROGRAM","CMAKE_TOOLCHAIN_FILE","NW_DXC_EXECUTABLE"}
         and all(shared.HEX64.fullmatch(v) for v in (*binaries.values(),*tools["files"].values()))
         and tools["identity_rules_sha256"] in version_rule_hashes(ROOT)
         and tools["files"]["ninja.exe"]==binaries["CMAKE_MAKE_PROGRAM"]
         and tools["files"]["dxc.exe"]==binaries["NW_DXC_EXECUTABLE"]
         and binaries["CMAKE_TOOLCHAIN_FILE"]==sha(ROOT/"cmake/toolchains/msvc-x64.cmake"),
         "unverified release tools")
    version = read(ROOT/"tools/nw01/tool-version-identities.json")["dxc"]["1.8.2407"]["reported_banner"]
    need(tools["dxc_banner"]==version+" (416fab6b5); dxil.dll: 1.8(101.8.2407.12)" and
         re.fullmatch(r"10[.]0[.][0-9]+[.]0",tools["windows_sdk_version"]), "unqualified toolchain")
    python = packet/"python"
    items = local.files(python,local.INDEX,deadline)
    summary = facts["python"]
    need(set(summary)=={"manifest","format","version","python_version","file_count","archive_bytes"}
         and summary["format"]=="nw11-python-runtime" and exact(summary["version"],1)
         and re.fullmatch(r"3[.]12[.][0-9]+",summary["python_version"])
         and exact(summary["file_count"],len(items)) and summary["manifest"]==production.digest(items)
         and set(runtime._files(python))=={python/item["path"] for item in items},
         "wrong isolated Python runtime closure")


def check_qualification_packet(packet,ctx,index,deadline):
    index_raw=local._bounded_packet_member(packet,local.INDEX,16<<20,deadline)
    doc=shared.json_object(index_raw)
    facts_raw=local._bounded_packet_member(packet,"provenance/build.json",local.CANDIDATE_FACTS_MAX,deadline)
    facts=shared.json_object(facts_raw)
    need(shared.digest(index_raw)==index and shared.digest(facts_raw)==doc["build"]
         and exact({k:doc[k] for k in ctx},ctx), "foreign qualification runtime packet index")
    local.candidate_packet_facts(packet,doc,facts,deadline,expected=True)
    closure=qualification_helper_roster(packet,ctx["source"],deadline)
    need(exact({k:facts["candidate_startup"][k] for k in closure},closure),
         "candidate helper roster differs from authoritative Git")


def verify_packet_metadata(packet,ctx,binding,production_root,anchors,deadline,*,qualification=False):
    if qualification:
        check_qualification_packet(packet,ctx,anchors["index"],deadline)
    doc = local.verify(packet,anchors["index"],deadline,expected_candidate=True) if qualification else local.verify(packet,anchors["index"],deadline)
    need(sha(packet/"run-local.ps1")==anchors["launcher"]
         and exact({k:doc[k] for k in ctx},ctx)
         and exact({k:doc[k] for k in binding},binding), "wrong authenticated inputs")
    expected = {"bin/"+local.device.READER,"bin/"+local.PROBE,"provenance/build.json",*tracked(qualification=qualification),
                "pair/end-gallery.nwgraph","pair/oracle.json","pair/prepared.json"}
    for arm in local.pixels.ARMS:
        expected.update(f"pair/{arm}/{name}" for name in (arm+".nwgraph","scene.nwp","programs.json"))
    for path in local.files(production_root,local.INDEX,deadline):
        key = "production/"+path["path"]
        need(sha(packet/key)==path["sha256"],"different Production material")
        expected.add(key)
    expected.update("python/"+r["path"] for r in local.files(packet/"python",local.INDEX,deadline))
    need({r["path"] for r in doc["files"]}==expected,"open packet membership")
    if not qualification:
        for path,tracked_path in tracked().items():
            remaining(deadline)
            need((packet/path).read_bytes()==shared.source_bytes(ROOT,ctx["source"],tracked_path),
                 "collector or launcher bytes differ from Git: "+path)
    facts=read(packet/"provenance/build.json")
    if qualification:
        verify_build(packet,facts,deadline,qualification=True)
    else:
        verify_build(packet,facts,deadline)


def verify_packet(packet, ctx, binding, production_root, anchors, deadline):
    verify_packet_metadata(packet, ctx, binding, production_root, anchors, deadline)
    pair_replay(packet / "pair", deadline)


def gallery_inputs(doc):
    return [dict(row, path=row["path"].removeprefix("pair/")) for row in doc["files"]
            if row["path"].startswith("pair/")]


def verify_candidate_worker(request, *, prepare=False):
    import nw03_compiler as compiler
    from retained_sampling_shader_verify import account_sampled_replay
    from solid_surface_shader_verify import shared_replay_archive

    need(sys.platform == "linux" and os.getpgrp() == os.getpid(), "unowned film-local verifier")
    folder = production.ordinary_root(request.parent.absolute())
    need(request.name == "request.json", "unexpected film-local worker request path")
    request_raw = worker_record_bytes(folder,request.name)
    row = shared.json_object(request_raw)
    need(set(row) == {"context", "candidate", "target", "role", "artifact", "index", "archive", "input",
                      "helper_sha256", "deadline", "sampled_allowance"} and folder.name == row["target"]
         and (row["role"], row["target"]) in {("gallery", "gallery"), *(("FHD", slug) for slug in local.SLUGS)}
         and all(type(row[key]) is str and shared.HEX64.fullmatch(row[key])
                 for key in ("index", "archive", "input", "helper_sha256"))
         and type(row["artifact"]) is str and service.ACTION_ID.fullmatch(row["artifact"])
         and type(row["sampled_allowance"]) in (int, float) and math.isfinite(row["sampled_allowance"])
         and row["sampled_allowance"] > 0, "invalid verifier worker request")
    deadline = row["deadline"]
    worker_deadline(deadline)
    ctx, candidate = row["context"], row["candidate"]
    qualification=qualification_rgt1(ctx,candidate)
    require_candidate_worker(ctx, candidate)
    packet = production.ordinary_root(folder.parent.parent / row["artifact"])
    index = production.members.member(packet, local.INDEX)
    def read_index():
        return local._bounded_packet_member(packet,local.INDEX,16<<20,deadline)
    raw=read_index() if qualification else None
    doc=shared.json_object(raw) if qualification else worker_record(packet,local.INDEX)
    def index_hash():
        return shared.digest(read_index()) if qualification else sha(index)
    need((shared.digest(raw) if qualification else index_hash()) == row["index"]
         and exact({key: doc[key] for key in ctx}, ctx)
         and exact(doc["production"], candidate) and exact(doc["pair"], local.PAIR),
         "foreign verifier packet index")
    helper = production.members.member(folder, "nw_graph_cli")
    artifact = {"id":row["artifact"],"sha256":row["archive"],"index_sha256":row["index"]}
    if prepare:
        need(not qualification and row["role"] == "FHD", "only a noncampaign FHD arm has a separate source demand")
        slug = row["target"]
        target, = candidate_targets(ctx,(slug,),deadline=deadline)
        out = production.ordinary_root(packet / "production" / slug)
        receipt = production.members.member(out,production.RECEIPT)
        need(sha(receipt) == row["input"], "changed candidate demand receipt")
        production.verify_sources(ROOT,target,out)
        authority = _candidate_profile_authority(ctx,target["id"],row["input"],artifact)
        prepared = production._profile_stencil_demand(target,out,production.PROFILES[0],authority,
            helper_scope=lambda:compiler._verified_nw02_executable(helper,folder,expected_hash=row["helper_sha256"]))
        need(index_hash()==row["index"] and worker_record_sha(out,production.RECEIPT)==row["input"],
             "sealed demand inputs changed")
        worker_deadline(deadline)
        production.seal_profile_stencil_demand(folder,request_raw,prepared)
        return
    cache = folder.parent / "replay-dxc" / "official.tar.gz"
    accounts = [folder.parent / slug / "sampled-clock.json" for slug in local.SLUGS]
    with compiler._verified_nw02_executable(helper, folder, expected_hash=row["helper_sha256"]), \
            shared_replay_archive(cache, owned_group=True), account_sampled_replay(folder / "sampled-clock.json", accounts):
        if row["role"] == "gallery":
            pair = packet / "pair"
            entries = gallery_inputs(doc)
            need(row["input"] == production.digest(entries)
                 and exact(local.files(pair, local.INDEX, deadline), entries), "changed gallery inputs")
            observed = pair_replay(pair, deadline)
            demo = None
        else:
            slug = row["target"]
            target, = candidate_targets(ctx,(slug,),deadline=deadline if qualification else None)
            out = production.ordinary_root(packet / "production" / slug)
            receipt = production.members.member(out, production.RECEIPT)
            need(sha(receipt) == row["input"], "changed candidate receipt")
            campaign={"qualification_request":request} if qualification else {}
            demo, observed = verify_candidate_film(ctx, candidate, out, target, deadline,
                sampled_allowance=row["sampled_allowance"],artifact=artifact,**campaign)
            need(sha(receipt) == row["input"], "candidate receipt changed during replay")
    need(index_hash()==row["index"],"packet index changed during replay")
    worker_deadline(deadline)
    production.write_new(folder, "result.json", production.encode(dict(row, demo=demo, proof=observed)))


def check_worker_result(folder, row, accounts, *, prepared=None,qualification=False):
    from retained_sampling_shader_verify import sampled_usage

    result = worker_record(folder, "result.json")
    need(set(result) == {*row, "demo", "proof"} and exact({key: result[key] for key in row}, row),
         "foreign or incomplete film-local verifier result")
    proof = result["proof"]
    if row["role"] == "gallery":
        need(result["demo"] is None and isinstance(proof, dict)
             and proof.get("distinct_compiles") == 5 and proof.get("matched_slots") == 8,
             "incomplete gallery verifier result")
        return {"role":"gallery","input":row["input"],"programs":5,"slots":8} if qualification else None
    else:
        demo = result["demo"]
        need(isinstance(demo, dict) and demo.get("target") == "sample." + row["target"]
             and demo.get("receipt") == row["input"], "wrong FHD verifier result")
        from raster_subdivision_verify import ROLE as STENCIL
        from raster_mesh_topology_verify import ROLE as TOPOLOGY
        expected = _candidate_profile_authority(row["context"],demo["target"],row["input"],
            {"id":row["artifact"],"sha256":row["archive"],"index_sha256":row["index"]})
        need(prepared is not None and exact(prepared["authority"],expected), "foreign parent-authenticated FHD demand")
        if qualification:
            from retained_v12_delivery import ROLE as RGT1
            roles = production.join_profile_stencil_proof(prepared,proof,qualification=True,expires=row["deadline"])
            typed_roles = (STENCIL,TOPOLOGY,RGT1)
        else:
            production.join_profile_stencil_proof(prepared,proof)
            roles = production.program_replay_roles(proof)
            typed_roles = (STENCIL,TOPOLOGY)
        typed = {role:roles[role] for role in typed_roles if role in roles}
        sampled = roles.get(production.RETAINED_SAMPLING_PROGRAMS)
        account = folder / "sampled-clock.json"
        need(account in accounts, "unknown candidate replay clock")
        if sampled is None:
            need(not account.exists(), "unexpected candidate replay clock")
        else:
            spent, active = sampled_usage([account])
            need(account.is_file() and not active and spent == sampled["seconds"], "unbound candidate replay clock")
        return demo, typed


def _receive_campaign_fhd(folder,row,accounts,request_raw,authority):
    # This finish callback runs only after the actual owned group has retired.
    need(row["role"] == "FHD", "campaign source demand is only for a film")
    prepared = production.receive_profile_stencil_demand(folder,request_raw,authority,production.PROFILES[0],
                                                         qualification=True)
    return check_worker_result(folder,row,accounts,prepared=prepared,qualification=True)


def verify_candidate_packet(ctx, candidate, packet, anchors, scratch, end):
    import nw03_compiler as compiler
    from ci.linux_owned import Command, LinuxOwner
    from retained_sampling_shader_verify import check_sampled_usage

    need(sys.platform == "linux" and os.environ.get("GITHUB_ACTIONS") == "true",
         "owned film-local verification requires hosted Linux")
    require_candidate_worker(ctx, candidate)
    need(type(anchors.get("archive")) is str and shared.HEX64.fullmatch(anchors["archive"]),
         "missing authenticated candidate archive digest")
    packet_deadline, film_deadline = end - NATIVE_RETIRE_SECONDS, end - 260
    qualification=qualification_rgt1(ctx,candidate)
    if qualification:
        check_qualification_packet(packet,ctx,anchors["index"],packet_deadline)
        doc=local.verify(packet,anchors["index"],packet_deadline,expected_candidate=True)
    else:
        doc=local.verify(packet,anchors["index"],packet_deadline)
    need(exact({k: doc[k] for k in ctx}, ctx) and exact(doc["production"], candidate)
         and packet == scratch / anchors["id"], "wrong candidate packet identity")
    product_root = packet / "production"
    need({p.name for p in product_root.iterdir()} == set(local.SLUGS), "wrong candidate film inventory")
    owner = LinuxOwner(remaining(packet_deadline), NATIVE_RETIRE_SECONDS, hard_end=end)
    sampled_allowance = remaining(film_deadline)
    work = scratch / "candidate-verifier"
    work.mkdir()
    helper_dir = work / "digest-helper"
    helper_dir.mkdir()
    helper = helper_dir / "nw_graph_cli"
    cxx = compiler._nw02_digest_compiler()
    need(cxx is not None, "independent Linux NW-02 compiler unavailable")
    slots, ram = runner_budget.build_slots(), runner_budget.linux_available_memory()
    workers = runner_budget.production_verifier_workers(slots, ram, len(local.SLUGS) + 1)
    quota = max(1, slots // workers)
    print(f"Film-local Linux verification: CPU={slots} available_RAM={ram} workers={workers} slots_per_worker={quota}",
          flush=True)
    owner.run([Command("film-local/verify-helper",
                       [cxx, "-std=c++20", "-O2", *map(str, compiler._nw02_digest_sources()), "-o", str(helper)],
                       helper_dir, runner_budget.child_environment(slots), 120, deadline=film_deadline)], workers=1)
    helper_hash = sha(production.members.member(helper_dir, helper.name))
    (work / "replay-dxc").mkdir()
    accounts = [work / slug / "sampled-clock.json" for slug in local.SLUGS]
    tasks, preflight, demands = [], [], {}
    gallery_input = production.digest(gallery_inputs(doc))
    for slug in (*local.SLUGS, "gallery"):
        gallery = slug == "gallery"
        deadline = packet_deadline if gallery else film_deadline
        input_hash = (gallery_input if gallery else
                      sha(production.members.member(product_root / slug, production.RECEIPT)))
        row = dict(context=ctx, candidate=candidate, target=slug, role="gallery" if gallery else "FHD",
                   artifact=anchors["id"], index=anchors["index"], archive=anchors["archive"],
                   input=input_hash, helper_sha256=helper_hash, deadline=deadline, sampled_allowance=sampled_allowance)
        folder = work / slug
        folder.mkdir()
        private = folder / helper.name
        shutil.copyfile(helper, private)
        private.chmod(0o500)
        temporary = folder / "tmp"
        temporary.mkdir()
        env = runner_budget.child_environment(quota)
        env.update(TMPDIR=str(temporary), TMP=str(temporary), TEMP=str(temporary),
                   PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1")
        request = folder / "request.json"
        request_raw = production.encode(row)
        production.write_new(folder,request.name,request_raw)

        authority = None if gallery else _candidate_profile_authority(ctx,"sample."+slug,input_hash,
            {"id":anchors["id"],"sha256":anchors["archive"],"index_sha256":anchors["index"]})
        if not gallery and not qualification:
            def capture_demand(slug=slug, folder=folder, request_raw=request_raw, authority=authority):
                demands[slug] = production.receive_profile_stencil_demand(folder,request_raw,authority,production.PROFILES[0])
            preflight.append(Command("film-local/demand-" + slug,worker_command("prepare-candidate-demand",request),
                                     ROOT,env,remaining(deadline),capture_demand,deadline))

        def finish(folder=folder, row=row, slug=slug, request_raw=request_raw, authority=authority):
            if qualification and authority is not None:
                return _receive_campaign_fhd(folder,row,accounts,request_raw,authority)
            if qualification:
                return check_worker_result(folder,row,accounts,qualification=True)
            return check_worker_result(folder,row,accounts,prepared=demands.get(slug))

        tasks.append(Command("film-local/verify-" + slug, worker_command("verify-candidate", request),
                             ROOT, env, remaining(deadline), finish, deadline))
    if not qualification:
        owner.run(preflight,workers=workers)
        need(set(demands) == set(local.SLUGS), "incomplete owned film-local source demand")
    results = owner.run(tasks, workers=workers, check=lambda: check_sampled_usage(accounts, allowance=sampled_allowance))
    gallery_result = {"role":"gallery","input":gallery_input,"programs":5,"slots":8} if qualification else None
    need(len(results) == len(tasks) == len(local.SLUGS) + 1 and exact(results[-1],gallery_result) and
         all(isinstance(row,tuple) and len(row) == 2 and isinstance(row[0],dict) and isinstance(row[1],dict)
             for row in results[:-1]) and
         [row[0].get("target") for row in results[:-1]] == ["sample."+slug for slug in local.SLUGS] and
         sha(helper) == helper_hash, "incomplete verifier join")
    binding = {"production": candidate, "demos": [demo for demo, _ in results[:-1]]}
    from raster_subdivision_verify import ROLE as STENCIL
    typed = {}
    for demo,proofs in results[:-1]:
        for role,proof in proofs.items():
            typed.setdefault(role, {})[demo["target"]] = proof
    if qualification:
        from retained_v12_delivery import ROLE as RGT1
        need(set(typed.get(RGT1,{})) == {"sample.theta"}, "missing independently verified Theta FHD typed qualification roles")
        check_sampled_usage(accounts, allowance=sampled_allowance)
        verify_packet_metadata(packet,ctx,binding,product_root,anchors,packet_deadline,qualification=True)
    else:
        verify_packet_metadata(packet,ctx,binding,product_root,anchors,packet_deadline)
    if typed:
        print(production.encode(typed).decode().strip(), flush=True)
    return typed.get(STENCIL,{}) if typed.keys() <= {STENCIL} else typed


def receive(api,ctx,identity,scratch,started,*,selection=None):
    download_end = started+180
    candidate = None
    if selection is not None and "pr" in selection:
        candidate = recheck(api,ctx,identity,download_end,selection=selection)
    branch = candidate["source_ref"].removeprefix("refs/heads/") if candidate else "main"
    packet_run = required_run(api,ctx,branch=branch)
    items = api.all_items("/actions/runs/"+ctx["run"]+"/artifacts","artifacts")
    record = artifact(packet_run,items,f"film-local-{ctx['source']}-{ctx['run']}-{ctx['attempt']}")
    anchors = {key:os.environ["FILM_LOCAL_"+key.upper()] for key in ("id","archive","index","launcher")}
    need(str(record["id"])==anchors["id"] and record["sha256"]==anchors["archive"]
         and all(shared.HEX64.fullmatch(anchors[k]) for k in ("index","launcher")),"wrong uploaded packet")
    packet = download(api,record,scratch,download_end)
    if candidate is None:
        production_root = scratch/"production"
        binding = inputs(api,ctx,identity,scratch,production_root,download_end)
        stage = phase("independent Linux packet verification")
        end = min(started+420,stage+240)
    else:
        stage = phase("independent Linux packet verification")
        end = min(started+1180,stage+1000)
    api.expires = end
    if candidate is None:
        verify_packet(packet,ctx,binding,production_root,anchors,end-20)
    else:
        verify_candidate_packet(ctx, candidate, packet, anchors, scratch, end)
    need(exact(recheck(api,ctx,identity,end,selection=selection),candidate),"candidate changed during verification")
    stop("independent Linux packet verification",stage,end)
    return anchors


def dispatch(mode):
    # No subprocess (including Git and the receiving DXC child) inherits the API token.
    token = os.environ.pop("GH_TOKEN",None)
    os.environ.pop("GITHUB_TOKEN",None)
    start = phase(mode)
    import product_plan as pp
    plan = shared.json_object(os.environ["PLAN"].encode())
    # Candidate authority performs this exact check inside its bounded source
    # operation, before any helper/native admission. Other routes are unchanged.
    if mode != "candidate-films":
        pp.check(plan)
    ctx = context(plan)
    selection = plan["film_local"]
    need(plan["delivery"]=="film-local" and os.environ["GITHUB_REPOSITORY"]==REPOSITORY
         and selection["targets"]==["sample."+slug for slug in local.SLUGS],"wrong authenticated scope")
    is_candidate = "pr" in selection
    identity = None if is_candidate else (selection["production_run"],selection["production_attempt"])
    rechecking = os.environ.get("FILM_LOCAL_RECHECK")=="1"
    end = start+(20 if rechecking else {"inputs":160,"build":760,"receive":180,"candidate-films":CANDIDATE_HARD_SECONDS}[mode])
    if mode not in ("build","candidate-films"):
        need(token,"missing API credential")
        api = service.GitHubAPI(REPOSITORY,token,expires=end)
    del token
    if rechecking:
        need(mode=="inputs","invalid pre-upload caller")
        doc = read(PACKET/local.INDEX)
        need(exact({k:doc[k] for k in ctx},ctx),"wrong pre-upload source")
        candidate = recheck(api,ctx,identity,end,selection=selection)
        if is_candidate:
            need(exact(doc["production"],candidate),"wrong pre-upload candidate binding")
        else:
            need((doc["production"]["run"],doc["production"]["attempt"])==identity,
                 "wrong pre-upload Production binding")
        stop("pre-upload recheck",start,end)
        return
    if mode == "candidate-films":
        need(is_candidate,"candidate FHD build requires PR selection")
        with handoff_scratch(True, retain_success=True) as scratch:
            work_end = build_candidate_films(ctx,selection,scratch,end)
            print("Film-local candidate scratch retained for hosted runner disposal", flush=True)
            stop(mode,start,work_end)
        worker_deadline(work_end)
        return
    with handoff_scratch(mode == "build" or (mode == "receive" and is_candidate)) as scratch:
        if mode=="inputs":
            INPUT.mkdir(parents=True)
            if is_candidate:
                candidate = recheck(api,ctx,identity,end,selection=selection)
                save(INPUT/"inputs.json",dict(context=ctx,binding={"production":candidate},
                                             seconds=stop(mode,start,end)))
            else:
                binding = inputs(api,ctx,identity,scratch,INPUT/"production",end)
                table = local.files(INPUT/"production",local.INDEX,end)
                save(INPUT/"inputs.json",dict(context=ctx,binding=binding,files=table,seconds=stop(mode,start,end)))
            return
        if mode=="build":
            anchors = build(ctx,scratch,end)
        else:
            anchors = receive(api,ctx,identity,scratch,start,selection=selection)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a",encoding="utf-8") as file:
        for key,value in anchors.items():
            print(f"{key}={value}",file=file)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("inputs", "candidate-films", "build", "receive", "candidate-authority",
                                        "prepare-candidate", "receive-prepared", "link-candidate", "receive-link",
                                        "prepare-candidate-demand", "verify-candidate"))
    parser.add_argument("--request", type=Path)
    args = parser.parse_args()
    mode = args.mode
    try:
        workers = {"candidate-authority": candidate_authority_worker,
                   "prepare-candidate": prepare_candidate_worker, "receive-prepared": receive_prepared_worker,
                   "link-candidate": link_candidate_worker, "receive-link": receive_link_worker,
                   "verify-candidate": verify_candidate_worker, "prepare-candidate-demand": verify_candidate_worker}
        need((mode in workers) == (args.request is not None), "worker request is only valid for a verifier or film stage child")
        if mode in workers:
            need(not any(os.environ.get(key) for key in ("GH_TOKEN", "GITHUB_TOKEN")), "worker received API credentials")
            if mode in ("prepare-candidate-demand","verify-candidate"):
                workers[mode](args.request,prepare=mode == "prepare-candidate-demand")
            else:
                with candidate_metadata_diagnostics(mode, args.request):
                    workers[mode](args.request)
        else:
            dispatch(mode)
    except Exception:
        _candidate_metadata_print("FAIL film-local " + mode)
        raise


if __name__ == "__main__":
    # The ordinary linker imports ci.film_local_delivery for prepared-input
    # admission. Dispatch through that same module so nested gates share the
    # worker's scoped trace instead of a separate __main__ ContextVar.
    from ci.film_local_delivery import main
    main()
