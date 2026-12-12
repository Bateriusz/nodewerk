"""Isolated branch-dispatch start004 preview. Never an integration or release proof."""
from __future__ import annotations

import argparse
import hashlib
from io import BytesIO
import json
import os
import shutil
from pathlib import Path, PurePosixPath
import stat
import subprocess
import sys
import tempfile
import time
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED

from tools.ci import start004_small_contract as small


stock = small.stock
host, capture = stock.host, stock.capture
ROOT = small.ROOT
REPO = "Bateriusz/nodewerk"
REF = "refs/heads/ci/unified-adaptive"
FORMAT = "nodewerk.start004-small-native-preview.v1"
SEALED = "nodewerk.start004-small-native-preview-archive.v2"
READER = "nodewerk.start004-small-reader-only.v1"
WORK_SECONDS, CLEANUP_SECONDS, CAPTURE_SECONDS = 775, 25, 95
BYTE_LIMIT = 64 * 1024 * 1024
FILE_LIMIT = 48 * 1024 * 1024
COUNT_LIMIT = 128
ROLE_MAP = dict.fromkeys(small.ROLES, (small.TICK,))
ARCHIVE_NAME = "start004-preview-review.zip"


def require(ok, problem):
    if not ok:
        raise ValueError(problem)


def strict_json(raw):
    def pairs(items):
        row = dict(items)
        require(len(row) == len(items), "duplicate JSON name")
        return row
    return json.loads(raw, object_pairs_hook=pairs)


def write(path, value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode() + b"\n"
    temp = path.with_suffix(path.suffix + ".new")
    temp.write_bytes(raw)
    temp.replace(path)


def scope_from_environment():
    scope = strict_json(os.environ["NW_START004_PREVIEW_SCOPE"])
    require(small.closed(scope, ("repository", "ref", "head", "base", "merge", "tree", "pr", "run", "attempt"))
            and scope["repository"] == REPO and scope["ref"] == REF and type(scope["pr"]) is int
            and 0 < scope["pr"] <= 9999999999 and all(small.matches(small.SHA, scope[k]) for k in ("head","base","merge","tree"))
            and len({scope[k] for k in ("head", "base", "merge")}) == 3
            and all(type(scope[k]) is str and scope[k].isascii() and scope[k].isdigit()
                    and not scope[k].startswith("0") and len(scope[k]) <= 20 for k in ("run", "attempt")),
            "invalid authenticated preview scope")
    required = {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "workflow_dispatch",
                "GITHUB_REPOSITORY": REPO, "GITHUB_REF": REF, "GITHUB_SHA": scope["head"],
                "GITHUB_RUN_ID": scope["run"], "GITHUB_RUN_ATTEMPT": scope["attempt"],
                "GITHUB_WORKFLOW_REF": REPO + "/.github/workflows/qualification-artifacts.yml@" + REF}
    require(all(os.environ.get(key) == value for key,value in required.items()),
            "preview scope disagrees with workflow environment")
    return scope


def scratch():
    directory = Path(os.environ["RUNNER_TEMP"])
    require(directory.is_absolute() and directory.resolve() == directory and directory.is_dir()
            and not directory.is_relative_to(ROOT), "invalid isolated runner scratch")
    return directory / "start004-small-preview"


def initial(scope):
    return {"format": FORMAT, "scope": scope, "status": "stopped", "phase": "pinned Windows setup",
            "limits": {"work_seconds": WORK_SECONDS, "native_seconds": CAPTURE_SECONDS,
                       "cleanup_seconds": CLEANUP_SECONDS, "fence_ms": small.FENCE_MS},
            "sessions": [], "frames_submitted": 0, "frames_captured": 0}


def arm_prepare(scope, area):
    small.authenticated_checkout(scope["head"], scope["tree"])
    area.mkdir(exist_ok=False)
    write(area / "receipt.json", initial(scope))


def deadline():
    now = time.monotonic()
    return now + WORK_SECONDS, now + WORK_SECONDS + CLEANUP_SECONDS


def shader_tool_prep(scope, dxc, area, work):
    """Build only the same NW04 dependencies and stock preview reader, not Bunt proof."""
    require(dxc.is_absolute() and dxc.resolve() == dxc and dxc.is_file(),
            "expected exact ordinary DXC path")
    bootstrap = area.parent / "nw01-bootstrap-provenance.json"
    tools = host.toolchain(ROOT, bootstrap, dxc, scope["head"])
    write(area / "toolchain.json", tools)
    shutil.copyfile(bootstrap, area / "bootstrap-provenance.json")
    runtime = work / "clang-cl-dev"
    host.command(["cmake", "--preset", "clang-cl-dev", "-B", runtime],
                 cwd=ROOT, log=area/"runtime-configure.log", timeout=180)
    host.command(["cmake", "--build", runtime, "--target", "nw_package_player_fixture",
                  "nodewerkc", "nw_graph_cli", "--parallel", "2"],
                 cwd=ROOT, log=area/"runtime-build.log", timeout=240)
    fixture = runtime / "staging/package_player/nw_package_player_fixture.exe"
    graph_candidates = list(runtime.rglob("nw_graph_cli.exe"))
    require(len(graph_candidates) == 1, "ambiguous pinned NW04 graph helper")
    graph = graph_candidates[0]
    headers = ("compute_fixture_dxil.h", "display_fixture_dxil.h")
    for name in headers:
        shutil.copyfile(runtime/"shaders/generated"/name, area/name)
    # The stock helper writes configure/build logs directly into its output
    # directory. Its raw build tree is a fresh private sibling (not archived).
    # Avoid a post-success copy, which loses logs when either command fails.
    reader = host.build_reader(ROOT, runtime, area, tools)
    # Never copy the build tree or issue a synthetic Bunt native proof.
    require(reader.stat().st_size <= FILE_LIMIT, "reader too large for bounded preview evidence")
    shutil.copyfile(reader, area/"preview-reader.exe")
    proof = {"format": READER, "scope": scope, "observer": "PackagePlayer.readbackPresentedOutput",
             "reader_sha256": host.digest(reader), "toolchain_sha256": host.digest(area/"toolchain.json"),
             "fixture_sha256": host.digest(fixture), "graph_cli_sha256": host.digest(graph),
             "runtime_headers": {name: host.digest(area/name) for name in headers}}
    write(area/"reader-provenance.json", proof)
    return reader, proof, graph


def ordinary_packages(scope, dxc, area, work):
    raw, source = small.source_payload({"revision": scope["head"], "tree": scope["tree"]})
    write(area/"sources.json", source)
    models, packages = {}, {}
    for role in small.ROLES:
        path = area/(role + ".nwgraph")
        path.write_bytes(raw[role])
        package = area/(role + ".nwp")
        host.command([sys.executable, ROOT/"tools/nodewerkc.py", "compile-package", path, package,
                      "--dxc", dxc, "--report", area/(role+"-compile.json"), "--cache-dir", work/"shader-cache"],
                     cwd=ROOT, log=area/(role+"-compile.log"), timeout=60)
        models[role] = stock.nwp.decode_package(package.read_bytes(), allow_dev=False)
        stock.direct_model(stock.compiler.load_graph(path), models[role])
        packages[role] = package
    stock.only_changed_role(models["neutral"], models["neutral-edited"], "RasterVS", compiled=True)
    # For this independent clock mutation the lowered window is verified in
    # the source manifest; package metadata outside the material shader is
    # identical, which keeps the stock compiled comparator strict.
    stock.only_changed_role(models["neutral-edited"], models["neutral-wrong-clock"], "RasterVS", compiled=True)
    return packages


def compare_frame(role, path, earlier):
    scan = capture.scan_frame(path, width=small.WIDTH, height=small.HEIGHT)
    color = stock.neutral_pixels(path, edited=(role == "neutral-edited"))
    result = scan | color
    if role == "neutral-wrong-clock":
        try:
            stock.neutral_pixels(path, edited=True)
        except ValueError as failure:
            cause = small.COLOR_FAILURE.fullmatch(str(failure))
            require(cause is not None, "wrong-clock negative failed for an unrelated cause")
        else:
            raise ValueError("valid wrong-clock capture passed red endpoint")
        offset = small.first_difference(path.read_bytes(), earlier.read_bytes())
        require(offset is not None, "wrong-clock and edited capture bytes were identical")
        result["negative"] = {"cause": "authored red endpoint color",
                              "first_rejected_pixel": int(cause[1]), "first_differing_byte": offset}
    return result


def observe(reader, packages, area, receipt, work_end, hard_end):
    # The capture helper reserves cleanup within its passed absolute deadline.
    capture_end = min(hard_end, work_end + CLEANUP_SECONDS, time.monotonic()+CAPTURE_SECONDS+CLEANUP_SECONDS)
    for role in small.ROLES:
        receipt["phase"] = "capture " + role
        write(area/"receipt.json", receipt)
        def received(tick, path, elapsed, stats):
            require(tick == small.TICK, "wrong preview capture tick")
            measured = compare_frame(role, path, area/"neutral-edited"/f"tick_{small.TICK}.rgba32f")
            return measured
        capture._capture_session(reader, packages[role], ROLE_MAP[role], area/role, receipt, received,
                                 frame_limit=3, extent=(small.WIDTH, small.HEIGHT), validation=True,
                                 offline_frame_wait_ms=small.FENCE_MS, observation_role=role,
                                 observation_roles=ROLE_MAP, deadline=capture_end,
                                 startup_seconds=12, frame_seconds=12, shutdown_seconds=10,
                                 cleanup_seconds=CLEANUP_SECONDS, graceful_quit_seconds=5)
    require(receipt["frames_submitted"] == receipt["frames_captured"] == 3, "incomplete preview capture inventory")


def record(scope, area, dxc):
    require(sys.platform == "win32", "preview needs real Windows D3D12")
    small.authenticated_checkout(scope["head"], scope["tree"])
    receipt = strict_json((area/"receipt.json").read_bytes())
    require(receipt == initial(scope), "preview scratch was not freshly initialized")
    old_limit = host._command_deadline
    work_end, hard_end = deadline()
    host._command_deadline = work_end
    try:
        # Process retirement is bounded by the stock helper. The VM owns
        # disposal of its private toolchain/build scratch after archive upload.
        work = Path(tempfile.mkdtemp(dir=area.parent, prefix="start004-preview-native-"))
        receipt["phase"] = "fresh stock reader and runtime"
        write(area/"receipt.json", receipt)
        reader, provenance, graph = shader_tool_prep(scope, dxc, area, work)
        os.environ["NW03_PREBUILT_DIGEST_CLI"] = str(graph)
        receipt.update(phase="ordinary compile", reader_sha256=provenance["reader_sha256"])
        write(area/"receipt.json", receipt)
        packages = ordinary_packages(scope, dxc, area, work)
        observe(reader, packages, area, receipt, work_end, hard_end)
        receipt.update(status="passed", phase="complete")
    except Exception as failure:
        receipt.update(status="stopped", failure_type=type(failure).__name__, reason=str(failure)[:2048])
    finally:
        host._command_deadline = old_limit
        write(area/"receipt.json", receipt)
    if receipt["status"] != "passed":
        raise ValueError(f"preview stopped in {receipt['phase']}: {receipt.get('reason', '')}")


ROOT_MEMBERS = {
    "receipt.json", "sources.json", "toolchain.json", "bootstrap-provenance.json", "reader-provenance.json",
    "preview-reader.exe", "runtime-configure.log", "runtime-build.log", "reader-configure.log",
    "reader-build.log", "reader-CMakeCache.txt", "reader-CMakeCXXCompiler.cmake",
    "compute_fixture_dxil.h", "display_fixture_dxil.h",
}
ROOT_MEMBERS.update(role+suffix for role in small.ROLES
                    for suffix in (".nwgraph", ".nwp", "-compile.json", "-compile.log"))
ROLE_MEMBERS = {f"tick_{small.TICK}.rgba32f", "commands.jsonl", "stderr.log", "stats.json"}


def allowed(name):
    parts = PurePosixPath(name).parts
    return (len(parts) == 1 and name in ROOT_MEMBERS
            or len(parts) == 2 and parts[0] in small.ROLES and parts[1] in ROLE_MEMBERS
            and name == f"{parts[0]}/{parts[1]}")


RAW_NAME = f"tick_{small.TICK}.rgba32f"
ALL_MEMBERS = ROOT_MEMBERS | {f"{role}/{name}" for role in small.ROLES for name in ROLE_MEMBERS}


def required_priority(receipt, observed):
    """Receipt, first raw and its failure context before ordinary evidence."""
    phase = receipt.get("phase")
    capture_role = next((r for r in small.ROLES if phase == "capture " + r), None)
    first_raw = [f"{capture_role}/{RAW_NAME}"] if capture_role is not None else []
    other_raw = [f"{r}/{RAW_NAME}" for r in small.ROLES
                 if r != capture_role and f"{r}/{RAW_NAME}" in observed]
    failure_context = ([
        f"{capture_role}/{name}" for name in ("commands.jsonl", "stderr.log", "stats.json")
        if f"{capture_role}/{name}" in observed
    ] if capture_role is not None else [])
    # These are the actual stock command logs, written before attempting
    # child launch. Among the command logs already produced, prioritize
    # the latest one for the failing phase; it carries the first error.
    command_logs = {
        "fresh stock reader and runtime": ["reader-build.log", "reader-configure.log",
                                          "runtime-build.log", "runtime-configure.log"],
        "ordinary compile": [r + "-compile.log" for r in reversed(small.ROLES)],
    }.get(phase, [])
    ordered = ["receipt.json", *first_raw, *other_raw, *failure_context,
               *(n for n in command_logs if n in observed)]
    if receipt.get("status") == "passed":
        ordered.extend(sorted(ALL_MEMBERS-set(ordered)))
    return ordered


def seal(scope, area, destination):
    require(not destination.exists() and destination.resolve() == destination,
            "preview archive must be fresh")
    receipt_raw = small.read_exact(area/"receipt.json", min(FILE_LIMIT, BYTE_LIMIT-65536))
    receipt = checked_receipt(scope, receipt_raw)
    observed = {name for name in ALL_MEMBERS if (area/name).exists() or (area/name).is_symlink()}
    priority = required_priority(receipt, observed)
    files = {}
    omitted = []
    used = 0
    with ZipFile(destination, "x", compression=ZIP_DEFLATED, compresslevel=3) as archive:
        for name in [*priority, *sorted(observed-set(priority))]:
            try:
                raw = receipt_raw if name == "receipt.json" else small.read_exact(
                    area/name, min(FILE_LIMIT, BYTE_LIMIT-used-65536))
            except (ValueError, OSError) as failure:
                omitted.append({"name": name, "required": name in priority,
                                "reason": ("not produced" if name not in observed else str(failure)[:256])})
                continue
            files[name] = small.sha(raw)
            used += len(raw)
            archive.writestr(name, raw)
        archive.writestr("manifest.json", small.canonical(
            {"format": SEALED, "scope": scope, "files": files, "omitted": omitted}) + b"\n")
    require(destination.stat().st_size <= BYTE_LIMIT+65536,
            "preview archive exceeds strict upload cap")


def zip_data(raw, *, cap, allow):
    require(0 < len(raw) <= cap, "preview ZIP byte limit exceeded")
    with ZipFile(BytesIO(raw)) as archive:
        members = archive.infolist()
        require(0 < len(members) <= COUNT_LIMIT and len({x.filename for x in members}) == len(members)
                and sum(x.file_size for x in members) <= cap
                and all(allow(x.filename) and not x.is_dir() and not x.flag_bits & 1
                        and stat.S_IFMT(x.external_attr >> 16) in (0, stat.S_IFREG)
                        for x in members), "unsafe or foreign preview archive members")
        return {x.filename: archive.read(x) for x in members}


def checked_receipt(scope, raw):
    receipt = strict_json(raw)
    require(type(receipt) is dict and receipt.get("format") == FORMAT and receipt.get("scope") == scope
            and receipt.get("limits") == initial(scope)["limits"]
            and receipt.get("status") in ("stopped", "passed")
            and receipt.get("phase") in (initial(scope)["phase"], "fresh stock reader and runtime",
                                        "ordinary compile", "complete", *("capture " + r for r in small.ROLES))
            and (receipt["status"] == "passed") == (receipt["phase"] == "complete")
            and type(receipt.get("frames_submitted")) is int and type(receipt.get("frames_captured")) is int
            and 0 <= receipt["frames_captured"] <= receipt["frames_submitted"] <= 3
            and type(receipt.get("sessions")) is list and len(receipt["sessions"]) <= 3,
            "invalid preview receipt identity or lifecycle")
    return receipt


def verify_archive(scope, sealed_content):
    data = zip_data(sealed_content, cap=BYTE_LIMIT+65536,
                    allow=lambda n: allowed(n) or n == "manifest.json")
    require("manifest.json" in data and "receipt.json" in data, "preview archive omitted its report")
    manifest = strict_json(data.pop("manifest.json"))
    require(small.closed(manifest, ("format", "scope", "files", "omitted"))
            and manifest["format"] == SEALED and manifest["scope"] == scope
            and manifest["files"] == {n: small.sha(raw) for n, raw in data.items()},
            "invalid preview payload custody")
    receipt = checked_receipt(scope, data["receipt.json"])
    omissions = manifest["omitted"]
    require(type(omissions) is list and all(
        small.closed(row, ("name", "required", "reason")) and type(row["name"]) is str
        and row["name"] in ALL_MEMBERS and row["name"] not in data and type(row["required"]) is bool
        and type(row["reason"]) is str and 0 < len(row["reason"]) <= 256 for row in omissions),
        "invalid preview omission records")
    absent = {row["name"] for row in omissions}
    priority = set(required_priority(receipt, set(data) | absent))
    require(len(absent) == len(omissions) and priority <= (set(data) | absent)
            and all(row["required"] == (row["name"] in priority) for row in omissions),
            "unclassified preview evidence omission")
    return data, receipt, omissions


def verify_stopped_payload(scope, sealed_content):
    data, receipt, omissions = verify_archive(scope, sealed_content)
    return {"scope": scope, "status": "stopped-unqualified", "verified": "archive-custody-only",
            "capture_phase": receipt["phase"], "receipt_status": receipt["status"],
            "payload_files": sorted(data), "omitted": omissions,
            "required_evidence_incomplete": any(row["required"] for row in omissions),
            "claim": "capture job failed; no raw endpoint, integration, full-suite or physical verdict"}


def verify_capture_payload(scope, sealed_content):
    data, receipt, omissions = verify_archive(scope, sealed_content)
    require(not omissions and receipt["status"] == "passed"
            and receipt["frames_submitted"] == receipt["frames_captured"] == len(receipt["sessions"]) == 3
            and not ({"failure_session", "first_pending", "failure_type", "reason"} & set(receipt)),
            "preview did not complete its three bounded native sessions")
    require(ALL_MEMBERS == set(data), "missing exact complete preview role inventory")
    source_bytes, source = small.source_payload({"revision": scope["head"], "tree": scope["tree"]})
    require(strict_json(data["sources.json"]) == source, "preview ordinary source scope differs")
    reader = strict_json(data["reader-provenance.json"])
    tools = strict_json(data["toolchain.json"])
    bootstrap = strict_json(data["bootstrap-provenance.json"])
    reader_sha = small.sha(data["preview-reader.exe"])
    require(small.closed(reader, ("format", "scope", "observer", "reader_sha256", "toolchain_sha256",
                                   "fixture_sha256", "graph_cli_sha256", "runtime_headers"))
            and reader["format"] == READER and reader["scope"] == scope
            and reader["observer"] == "PackagePlayer.readbackPresentedOutput"
            and receipt.get("reader_sha256") == reader["reader_sha256"] == reader_sha
            and reader["toolchain_sha256"] == small.sha(data["toolchain.json"])
            and bootstrap.get("schema_version") == "1" and bootstrap.get("source_commit") == scope["head"]
            and small.closed(tools.get("files"), ("cmake.exe", "ninja.exe", "dxc.exe", "clang-cl.exe",
                                                   "lld-link.exe", "dxcompiler.dll", "dxil.dll"))
            and all(small.closed(item, ("path", "sha256")) and small.matches(small.HASH, item["sha256"])
                    for item in tools["files"].values())
            and type(tools.get("dxc_banner")) is str and tools["dxc_banner"]
            and type(tools.get("windows_sdk_version")) is str and tools["windows_sdk_version"]
            and tools.get("bootstrap_sha256") == small.sha(data["bootstrap-provenance.json"])
            and all(small.matches(small.HASH, reader[k]) for k in ("fixture_sha256", "graph_cli_sha256"))
            and reader["runtime_headers"] == {k: small.sha(data[k]) for k in (
                "compute_fixture_dxil.h", "display_fixture_dxil.h")},
            "wrong reader-only toolchain/runtime/source proof")
    observed = verify_observations(data, receipt, source_bytes)
    return {"scope": scope, "status": "verified-preview-only", **observed,
            "claim": "only three neutral direct Windows observations; not integration, full-suite, or physical proof"}


def verify_observations(data, receipt, source_bytes):
    """Shared stock raw-byte, package, negative and lifecycle verifier."""
    models = []
    findings = {}
    adapter = None
    with tempfile.TemporaryDirectory(prefix="start004-verify-") as d:
        root = Path(d)
        for role, session in zip(small.ROLES, receipt["sessions"], strict=True):
            source_path = root/(role+".nwgraph")
            require(data[source_path.name] == source_bytes[role], "preview graph differs from exact ordinary source")
            source_path.write_bytes(data[source_path.name])
            package = data[role+".nwp"]
            model = stock.nwp.decode_package(package, allow_dev=False)
            stock.direct_model(stock.compiler.load_graph(source_path), model)
            models.append(model)
            package_sha = small.sha(package)
            ev = session.get("events")
            require(session.get("package_sha256") == package_sha and type(ev) is list and ev
                    and type(session.get("captures")) is list and len(session["captures"]) == 1
                    and type(session.get("elapsed_ms")) is int
                    and 0 < session["elapsed_ms"] <= (CAPTURE_SECONDS+CLEANUP_SECONDS)*1000,
                    "missing checked package, timing or ordered capture session")
            actual = capture.adapter_identity(ev[0], package_sha)
            require(actual == receipt.get("adapter") and (adapter is None or adapter == actual),
                    "preview adapter/driver differs across sessions")
            adapter = actual
            stats_path = root/"stats.json"
            stats_path.write_bytes(data[role+"/stats.json"])
            stats = capture.readback_stats(stats_path, adapter, package_sha, 1,
                                           offline_frame_wait_ms=small.FENCE_MS,
                                           extent=(small.WIDTH, small.HEIGHT))
            require(session.get("stats") == stats, "preview retired stats differ from actual retained stats")
            capture.reader_contract._events(ev, {k:v for k,v in stats.items() if k != "offline_frame_wait_ms"},
                                            (small.TICK,), package_sha, extent=(small.WIDTH, small.HEIGHT))
            journal = data[role+"/commands.jsonl"]
            pending, acks, submitted = capture.wait_observation._command_state(
                journal, ROLE_MAP, package_sha, len(data[role+"/stderr.log"]))
            entries = [strict_json(line) for line in journal.splitlines()]
            require(pending is None and acks == [small.TICK] and submitted == 1
                    and entries[0]["role"] == role and entries[-1] == {"event": "quit", "kind": "normal"}
                    and len(entries) == 4, "wrong preview command journal role/retirement")
            frame = root/(role+".rgba32f")
            frame.write_bytes(data[f"{role}/tick_{small.TICK}.rgba32f"])
            proof = compare_frame(role, frame, root/"neutral-edited.rgba32f")
            require(session["captures"][0] == {"tick": small.TICK, **proof},
                    "preview comparison receipt differs from raw frame")
            findings[role] = proof
    for left, right in zip(models, models[1:]):
        stock.only_changed_role(left, right, "RasterVS", compiled=True)
    return {"adapter": adapter, "captures": findings}


def artifact_metadata(scope, identifier, reported_digest, data):
    expected = f"start004-preview-{scope['head']}-{scope['run']}-{scope['attempt']}"
    run = data.get("workflow_run") or {}
    require(type(data.get("id")) is int and data["id"] == int(identifier)
            and data.get("name") == expected and data.get("expired") is False
            and data.get("digest") == "sha256:" + reported_digest
            and type(run.get("id")) is int and run["id"] == int(scope["run"])
            and run.get("head_sha") == scope["head"]
            and all(type(run.get(k)) is int and run[k] == 1451966100
                    for k in ("repository_id", "head_repository_id"))
            and type(data.get("size_in_bytes")) is int and 0 < data["size_in_bytes"] <= BYTE_LIMIT+131072,
            "missing, stale, wrong-identity or corrupt preview upload")


def verify_from_needs(scope):
    small.authenticated_checkout(scope["head"], scope["tree"])
    outcome = os.environ["PREVIEW_CAPTURE_RESULT"]
    require(outcome in ("success", "failure"), "unexpected capture job conclusion")
    identifier, digest = os.environ["PREVIEW_ID"], os.environ["PREVIEW_SHA"].removeprefix("sha256:")
    require(identifier.isascii() and identifier.isdigit() and 1 <= len(identifier) <= 20
            and not identifier.startswith("0") and small.matches(small.HASH, digest),
            "missing immutable producer upload outputs")
    endpoint = f"repos/{REPO}/actions/artifacts/{identifier}"
    metadata = strict_json(subprocess.check_output(["gh", "api", "--method", "GET", endpoint], timeout=45))
    artifact_metadata(scope, identifier, digest, metadata)
    with tempfile.TemporaryDirectory(prefix="start004-preview-zip-") as d:
        file = Path(d)/"outer.zip"
        with file.open("xb") as stream:
            subprocess.run(["gh", "api", "--method", "GET", endpoint+"/zip"], stdout=stream, check=True, timeout=90)
        raw = small.read_exact(file, BYTE_LIMIT+131072)
    require(hashlib.sha256(raw).hexdigest() == digest, "download differs from immutable archive digest")
    payload = zip_data(raw, cap=BYTE_LIMIT+131072, allow=lambda n: n == ARCHIVE_NAME)
    require(set(payload) == {ARCHIVE_NAME}, "preview artifact missing closed inner archive")
    verifier = verify_capture_payload if outcome == "success" else verify_stopped_payload
    return verifier(scope, payload[ARCHIVE_NAME])


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    for name in ("prepare", "record", "seal", "verify"):
        parser = commands.add_parser(name)
        if name == "record":
            parser.add_argument("--dxc", required=True, type=Path)
    args = cli.parse_args(argv)
    scope = scope_from_environment()
    if args.command == "verify":
        value = verify_from_needs(scope)
        print(small.canonical(value).decode("ascii"))
        return
    require(sys.platform == "win32", "preview capture worker requires standard Windows")
    area = scratch()
    if args.command == "prepare":
        arm_prepare(scope, area)
    elif args.command == "record":
        record(scope, area, args.dxc)
    else:
        seal(scope, area, area.parent / ARCHIVE_NAME)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, BadZipFile, subprocess.SubprocessError) as failure:
        raise SystemExit("start004 preview refused: " + str(failure))
