"""Same-job custody for the hosted NW-01 BuildChecks artifact (not Full evidence)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
import zipfile

if __package__:
    from . import nw01_stat_custody as custody
else:
    import nw01_stat_custody as custody

ROLE = "BuildChecks"
_CONFIGURE_AUTHORITY = "current-source-v1"
PIN = "benchmarks/toolchain-manifest.v1.json"
DXC_IDENTITIES = "tools/nw01/tool-version-identities.json"
HOSTED_TOOLS = Path("C:/Tools")
ARCHIVE = "nw01-build-checks.zip"
MAX_DXC = 64 * 1024 * 1024
MAX_ARCHIVE = 8 * 1024 * 1024
# This child runs solely source-bound native BuildChecks. No Actions file
# commands, service credentials, git credential helpers or Python startup
# configuration are passed through by default.
NATIVE_ENV = frozenset("""
    PATH PATHEXT SYSTEMROOT WINDIR SYSTEMDRIVE COMSPEC PROGRAMFILES PROGRAMFILES(X86)
    PROGRAMW6432 PROGRAMDATA ALLUSERSPROFILE USERPROFILE APPDATA LOCALAPPDATA OS
    HOMEDRIVE HOMEPATH TEMP TMP NUMBER_OF_PROCESSORS PROCESSOR_ARCHITECTURE
    PROCESSOR_ARCHITEW6432 RUNNER_TRACKING_ID
    INCLUDE LIB LIBPATH VCINSTALLDIR VCTOOLSINSTALLDIR VCTOOLSVERSION
    WINDOWSSDKDIR WINDOWSSDKVERSION WINDOWSSDKVERBINPATH UCRTVERSION UNIVERSALCRTSDKDIR
""".split())
BOOTSTRAP = ("nw01-bootstrap-provenance.json", "nw01-bootstrap-idempotence.json")
REPORTS = tuple("measurements/" + stem + ".json" for stem in
                ("closure", "size", "clang-repro", "msvc-repro", "shader", "clang-pdb", "msvc-pdb",
                 "failure-recovery"))
REQUIRED = ("schemas", "dependency_closures", "offline_shader", "reproducibility_build",
            "msvc_ltcg_build", "clang_debug_symbols", "msvc_debug_symbols", "failure_recovery")
RECOVERY_REPORT = "measurements/failure-recovery.json"
CHILD_REPORTS = tuple(name for name in REPORTS if name != RECOVERY_REPORT)
CHILD_REQUIRED = REQUIRED[:-1]
CHILD_FIELDS = frozenset("""
    checks concrete_failures missing_prerequisites physical_fixture_execution_verified
    mode required_check_names missing_required_checks build_checks_passed full_baseline_passed
    gate_status source_commit invocation_context expected_context_sha256 observed_member_sha256
""".split())
MAX_JSON = 4 * 1024 * 1024
PREFIX = "nw01-buildchecks-"


_ISSUER_FAILURE_REASONS = frozenset({
    "DXC changed while being measured",
    "active DXC does not match the owned DXC",
    "aliased or relative path",
    "bootstrap evidence changed after preparation",
    "bootstrap evidence differs from selected source or pins",
    "bootstrap reports disagree with the owned DXC",
    "bound recovery executable changed",
    "changed expected context",
    "child may not supply failure recovery",
    "child process did not pass",
    "duplicate JSON member",
    "expected JSON object",
    "failed, foreign or already claimed child summary",
    "foreign expected invocation",
    "foreign invocation path relationship",
    "foreign plan or unselected role",
    "foreign workflow or job",
    "invalid DXC identity inventory",
    "invalid run identity",
    "linked or nonordinary parent",
    "linked or nonordinary path",
    "measured member does not match child receipt",
    "missing or ambiguous dxcompiler.dll version field",
    "nonfinite JSON scalar",
    "oversized evidence package",
    "parent BuildChecks phase did not pass",
    "parent recovery already attempted",
    "publication already exists",
    "publication contains a private path",
    "publication contains an owned path",
    "runner scratch overlaps source",
    "tracked DXC identity differs",
    "tracked pin bytes differ",
    "unapproved or malformed dxcompiler.dll binary identity",
    "unexpected child measurement inventory",
    "unexpected invocation output inventory",
    "unexpected or incomplete child check roster",
    "unexpected runner scratch",
    "wrong or dirty checkout",
})


def _safe_issuer_reason(reason):
    if type(reason) is str and reason in _ISSUER_FAILURE_REASONS:
        return "BuildChecks evidence: " + reason
    return "BuildChecks evidence: operation failed"


class _IssuerCheckError(ValueError):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(_safe_issuer_reason(reason))


def need(ok, reason):
    if not ok:
        raise _IssuerCheckError(reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def document(raw):
    def unique(rows):
        result = {}
        for key, value in rows:
            need(key not in result, "duplicate JSON member")
            result[key] = value
        return result

    def bad_constant(_):
        raise _IssuerCheckError("nonfinite JSON scalar")

    value = json.loads(raw, object_pairs_hook=unique, parse_constant=bad_constant)
    need(type(value) is dict, "expected JSON object")
    return value


def ordinary(path, *, directory=False):
    need(path.is_absolute() and ".." not in path.parts and
         (os.name != "nt" or not any(":" in part or part.endswith((".", " ")) or
                                    Path(part).is_reserved() for part in path.parts[1:])),
         "aliased or relative path")
    for parent in path.parents:
        status = parent.lstat()
        need(stat.S_ISDIR(status.st_mode) and not
             (getattr(status, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
             "linked or nonordinary parent")
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    need(kind(info.st_mode) and not
         (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
         and (directory or info.st_nlink == 1) and path.absolute() == path.resolve(strict=True),
         "linked or nonordinary path")
    return info


def snapshot(path, limit=MAX_JSON):
    def pathname():
        try:
            info = ordinary(path)
        except (OSError, ValueError, TypeError, AttributeError):
            raise custody.CustodyError(custody.Stage.PATH) from None
        return custody.signature(info, custody.Stage.PATH)

    original = pathname()
    if not 0 < original.size <= limit:
        raise custody.CustodyError(custody.Stage.LENGTH)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
        try:
            stream = os.fdopen(fd, "rb")
        except BaseException:
            os.close(fd)
            raise
    except (OSError, ValueError):
        raise custody.CustodyError(custody.Stage.HANDLE) from None

    def descriptor():
        try:
            info = os.fstat(stream.fileno())
        except (OSError, ValueError):
            raise custody.CustodyError(custody.Stage.HANDLE) from None
        return custody.signature(info, custody.Stage.HANDLE)

    with stream:
        before = descriptor()
        if not custody.cross_matches(original, before):
            raise custody.CustodyError(custody.Stage.IDENTITY)
        try:
            raw = stream.read(limit + 1)
        except (OSError, ValueError):
            raise custody.CustodyError(custody.Stage.LENGTH) from None
        after = descriptor()
        final = pathname()
        if before != after or original != final or not custody.cross_matches(final, after):
            raise custody.CustodyError(custody.Stage.IDENTITY)
        if len(raw) != original.size:
            raise custody.CustodyError(custody.Stage.LENGTH)
    return raw


def new_file(path, raw):
    with path.open("xb") as stream:
        stream.write(raw)


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.PIPE)


def runner_root(repo_root, temp_root):
    root = Path(temp_root).absolute()
    ordinary(root, directory=True)
    need(not root.is_relative_to(repo_root) and not repo_root.is_relative_to(root),
         "runner scratch overlaps source")
    return root


def identifiers(repo_root, env):
    plan = document(env["PLAN"])
    material = {key: value for key, value in plan.items() if key != "id"}
    need(plan.get("id") == sha(encoded(material)[:-1])
         and plan.get("groups", {}).get("core") is True
         and plan.get("jobs", {}).get("windows-native-proofs") is True, "foreign plan or unselected role")
    source = git(repo_root, "rev-parse", "HEAD").decode().strip()
    tree = git(repo_root, "rev-parse", "HEAD^{tree}").decode().strip()
    need(all(re.fullmatch("[0-9a-f]{40}", key) for key in (source, tree))
         and plan.get("revision") == env["CI_REVISION"] == source and plan.get("tree") == tree
         and not git(repo_root, "status", "--porcelain", "--untracked-files=normal"), "wrong or dirty checkout")
    actual_pin = snapshot(repo_root / PIN)
    need(actual_pin == git(repo_root, "show", f"{source}:{PIN}"), "tracked pin bytes differ")
    repo, workflow = env["GITHUB_REPOSITORY"], env["GITHUB_WORKFLOW_REF"]
    need(env["GITHUB_ACTIONS"] == "true" and env["GITHUB_JOB"] == "windows-native-proofs"
         and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo)
         and re.fullmatch(re.escape(repo) + r"/\.github/workflows/(ci|artifact-delivery)\.yml@refs/[^\s]+",
                          workflow), "foreign workflow or job")
    run, attempt = env["GITHUB_RUN_ID"], env["GITHUB_RUN_ATTEMPT"]
    need(all(re.fullmatch(r"[1-9][0-9]{0,19}", value) for value in (run, attempt)), "invalid run identity")
    return {"schema": 1, "role": ROLE, "source": source, "tree": tree, "pin_sha256": sha(actual_pin),
            "repository": repo, "workflow_ref": workflow, "job": env["GITHUB_JOB"],
            "run": int(run), "attempt": int(attempt), "plan_id": plan["id"]}, actual_pin


def bootstrap_members(temp, source, raw_pin):
    pin = document(raw_pin)
    deps = pin["pinned_dependencies"]
    expected = {"CMake": deps["cmake_version"], "Ninja": deps["ninja_version"], "DXC": deps["dxc_version"],
                "LLVM clang-cl/lld-link": next(row["compiler_version"] for row in pin["evaluated_toolchains"]
                                                   if row["toolchain_id"] == "clang-cl-lld")}
    msvc = next(row["compiler_version"] for row in pin["evaluated_toolchains"]
                if row["toolchain_id"] == "msvc-ltcg")
    expected["MSVC/Windows SDK"] = f'{msvc} / {deps["windows_sdk_version"]}'
    result = {}
    for name in BOOTSTRAP:
        raw = snapshot(temp / name)
        receipt = document(raw)
        need(receipt.get("schema_version") == "1" and receipt.get("source_commit") == source
             and receipt["visual_studio"]["windows_sdk_version"] == deps["windows_sdk_version"]
             and set(receipt["tools"]) == set(expected)
             and all(receipt["tools"][k].get("expected_version") == v
                     and type(receipt["tools"][k].get("executable")) is str
                     and receipt["tools"][k]["executable"] for k, v in expected.items()),
             "bootstrap evidence differs from selected source or pins")
        result[name] = raw
    return result


def native_environment(env):
    selected = {key: value for key, value in env.items() if key.upper() in NATIVE_ENV}
    return {**selected, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
            "PYTHONDONTWRITEBYTECODE": "1"}


def tracked(root, source, name):
    raw = snapshot(root / name)
    need(raw == git(root, "show", f"{source}:{name}"), "tracked DXC identity differs")
    return raw


def parse_dxc_binary_identity(stdout: str, stderr: str, allowed: frozenset[str]) -> str:
    """Select the compiler ProductVersion, never the validator or Git revision."""
    def compiler_fields(stream):
        return [field.strip() for field in re.split(r"[;\r\n]", stream)
                if re.match(r"\s*dxcompiler\.dll\b", field, re.IGNORECASE)]

    fields = compiler_fields(stdout)
    need(len(fields) == 1 and not compiler_fields(stderr), "missing or ambiguous dxcompiler.dll version field")
    match = re.fullmatch(
        r"dxcompiler\.dll:[ \t]+[0-9]+\.[0-9]+[ \t]+-[ \t]+([0-9]+(?:\.[0-9]+){3})"
        r"(?:[ \t]+\([0-9a-f]{7,40}\))?",
        fields[0], re.IGNORECASE | re.ASCII,
    )
    need(match is not None and match[1] in allowed, "unapproved or malformed dxcompiler.dll binary identity")
    return match[1]


def dxc_binary_version(path, env, cwd, allowed):
    result = subprocess.run([str(path), "--version"], env=native_environment(env), cwd=cwd,
                            capture_output=True, text=True, timeout=15, check=True)
    return parse_dxc_binary_identity(result.stdout, result.stderr, allowed)


def independent_dxc(repo_root, temp, source, pin, bootstrap, env):
    semantic = document(pin)["pinned_dependencies"]["dxc_version"]
    canonical = HOSTED_TOOLS / ("dxc-" + semantic) / "bin" / "x64" / "dxc.exe"
    original, repeat = (document(bootstrap[name])["tools"]["DXC"] for name in BOOTSTRAP)
    acquisition = original.get("source")
    owned = Path(original["executable"])
    need(acquisition in {"preinstalled-exact", "cached-pinned-artifact", "downloaded-pinned-artifact",
                         "runner-preinstalled-after-transient-download-failure"}
         and repeat.get("source") == "preinstalled-exact"
         and Path(repeat["executable"]) == owned and owned.is_absolute()
         and (os.name != "nt" or re.fullmatch(r"[A-Za-z]:", owned.drive))
         and owned.name.casefold() == "dxc.exe"
         and not owned.is_relative_to(repo_root) and not owned.is_relative_to(temp)
         and (acquisition not in {"cached-pinned-artifact", "downloaded-pinned-artifact"}
              or owned == canonical),
         "bootstrap reports disagree with the owned DXC")
    # Resolve only according to the already activated PATH, with the runner's
    # real environment. Neither the child nor a receipt chooses this path.
    active = shutil.which("dxc.exe", path=env["PATH"])
    need(active is not None and Path(active) == owned, "active DXC does not match the owned DXC")
    before = snapshot(owned, MAX_DXC)
    identities = document(tracked(repo_root, source, DXC_IDENTITIES))
    versions = identities["dxc"][semantic]["reported_versions"]
    numeric = re.escape(semantic) + r"\.(?:0|[1-9][0-9]*)"
    need(identities.get("schema_version") == "1" and type(versions) is list and versions
         and all(type(v) is str and re.fullmatch(numeric, v) for v in versions)
         and len(set(versions)) == len(versions), "invalid DXC identity inventory")
    measured = dxc_binary_version(owned, env, temp, frozenset(versions))
    need(snapshot(owned, MAX_DXC) == before, "DXC changed while being measured")
    return {"dxc_path": str(owned), "dxc_sha256": sha(before), "dxc_version": measured}


def public_context(context):
    return {key: value for key, value in context.items() if key != "dxc_path"}


def public_bootstrap(raw):
    receipt = document(raw)
    visual = receipt["visual_studio"]
    return encoded({"schema_version": receipt["schema_version"], "source_commit": receipt["source_commit"],
                    "visual_studio": {key: visual[key] for key in
                                      ("vcvars_version", "windows_sdk_version", "components")},
                    "tools": {tool: {key: row[key] for key in ("expected_version", "source")}
                              for tool, row in receipt["tools"].items()}})


def reject_private_paths(raw, prefixes):
    # Member formats contain relative identifiers; Windows paths and UNC
    # spellings, including when embedded in diagnostic strings, are never public.
    def walk(value):
        if isinstance(value, str):
            folded = value.replace("\\", "/").casefold()
            need(not any(prefix in folded for prefix in prefixes), "publication contains an owned path")
            need(not re.search(r"(?i)(?<![A-Z0-9])[A-Z]:[\\/]|\\\\|(?:^|[\s\x22\x27=(])(?:/{2}|/(?:home|tmp|workspace|Users|private|mnt|var)/)",
                               value), "publication contains a private path")
        elif isinstance(value, dict):
            for key, nested in value.items():
                walk(key)
                walk(nested)
        elif isinstance(value, list):
            for nested in value:
                walk(nested)
    walk(document(raw))


def prepare(repo_root, temp_root, env=None):
    env = os.environ if env is None else env
    repo_root = Path(repo_root).resolve(strict=True)
    temp = runner_root(repo_root, temp_root)
    need(temp == Path(env["RUNNER_TEMP"]).absolute(), "unexpected runner scratch")
    context, pin = identifiers(repo_root, env)
    bootstrap = bootstrap_members(temp, context["source"], pin)
    context.update(independent_dxc(repo_root, temp, context["source"], pin, bootstrap, env))
    token = uuid.uuid4().hex
    private = Path(tempfile.mkdtemp(prefix=PREFIX + token + "-", dir=temp))
    root = private / "outputs"
    root.mkdir()
    expected = private / "expected-context.json"
    raw = encoded({**context, "invocation_id": token})
    new_file(expected, raw)
    for name, contents in bootstrap.items():
        new_file(private / name, contents)
    return {"invocation_root": str(root), "expected_context": str(expected), "context_sha256": sha(raw)}


def validate_observations(root, context, context_sha256):
    ordinary(root, directory=True)
    need({p.name for p in root.iterdir()} == {"build-checks.json", "measurements", "work"},
         "unexpected invocation output inventory")
    ordinary(root / "work", directory=True)
    ordinary(root / "measurements", directory=True)
    need({p.name for p in (root / "measurements").iterdir()} == {Path(p).name for p in CHILD_REPORTS},
         "unexpected child measurement inventory")
    members = {name: snapshot(root / name) for name in ("build-checks.json", *CHILD_REPORTS)}
    summary = document(members["build-checks.json"])
    need(summary.keys() == CHILD_FIELDS and summary["mode"] == ROLE and summary["source_commit"] == context["source"]
         and encoded(summary["invocation_context"]) == encoded(public_context(context))
         and summary["expected_context_sha256"] == context_sha256
         and summary["build_checks_passed"] is False and summary["full_baseline_passed"] is False
         and summary["physical_fixture_execution_verified"] is False
         and summary["gate_status"] == "build_checks_ready_for_parent_recovery"
         and summary["required_check_names"] == list(CHILD_REQUIRED)
         and summary["missing_prerequisites"] == []
         and summary["concrete_failures"] == [] and summary["missing_required_checks"] == [],
         "failed, foreign or already claimed child summary")
    checks = summary["checks"]
    need(type(checks) is dict and checks.keys() == {*CHILD_REQUIRED, "size_ledgers"}
         and all(type(checks[name]) is dict and checks[name].get("passed") is True
                 for name in CHILD_REQUIRED)
         and type(checks["size_ledgers"]) is dict and checks["size_ledgers"].get("contracts_valid") is True,
         "unexpected or incomplete child check roster")
    need(summary["observed_member_sha256"] == {name: sha(members[name]) for name in CHILD_REPORTS},
         "measured member does not match child receipt")
    return members


def finalize_observations(root, members, target_sha256, env):
    """Consume the private invocation once and capture the five original cases in the parent."""
    from nw01_build_observations import verify_recovery_report
    from verify_nw01 import _finish_build_checks, run_failure_recovery_checks

    summary = document(members["build-checks.json"])
    need(RECOVERY_REPORT not in members and "failure_recovery" not in summary["checks"],
         "child may not supply failure recovery")
    arm = root / "work" / "clang-a"
    target = arm / "staging" / "empty_player" / "nw_empty_player.exe"

    def signature(info):
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    initial = signature(ordinary(target))

    def guard():
        need(signature(ordinary(target)) == initial
             and sha(snapshot(target, 32 * 1024 * 1024)) == target_sha256
             and signature(ordinary(target)) == initial, "bound recovery executable changed")
    guard()
    # The independent parent reserves this sibling after validating the exact
    # child work. A retry or race must not launch the original cases twice.
    scratch = root.parent / "parent-recovery"
    need(not os.path.lexists(scratch), "parent recovery already attempted")
    scratch.mkdir()
    ordinary(scratch, directory=True)
    (scratch / "failure-recovery").mkdir()
    recovery = run_failure_recovery_checks(
        arm, private_env={**native_environment(env), "TMPDIR": str(scratch)},
        private_target_check=guard,
    )
    guard()
    verify_recovery_report(recovery, target_sha256)
    finalized = dict(members)
    finalized[RECOVERY_REPORT] = encoded(recovery)
    summary["checks"]["failure_recovery"] = {"passed": True, "recorded_to": RECOVERY_REPORT}
    summary["observed_member_sha256"][RECOVERY_REPORT] = sha(finalized[RECOVERY_REPORT])
    code, summary = _finish_build_checks(summary)
    need(type(code) is int and code == 0 and summary["build_checks_passed"] is True,
         "parent BuildChecks phase did not pass")
    finalized["build-checks.json"] = encoded(summary)
    return finalized


def verify(repo_root, invocation_root, expected_context, context_sha256, returncode, env=None):
    env = os.environ if env is None else env
    need(type(returncode) is int and returncode == 0, "child process did not pass")
    repo_root = Path(repo_root).resolve(strict=True)
    temp = runner_root(repo_root, env["RUNNER_TEMP"])
    root = Path(invocation_root).absolute()
    expected = Path(expected_context).absolute()
    need(root.parent.parent == temp and root.name == "outputs"
         and expected == root.parent / "expected-context.json", "foreign invocation path relationship")
    ordinary(root.parent, directory=True)
    raw = snapshot(expected)
    need(sha(raw) == context_sha256, "changed expected context")
    context, pin = identifiers(repo_root, env)
    bootstrap = bootstrap_members(temp, context["source"], pin)
    need(all(snapshot(root.parent / name) == data for name, data in bootstrap.items()),
         "bootstrap evidence changed after preparation")
    context.update(independent_dxc(repo_root, temp, context["source"], pin, bootstrap, env))
    token = document(raw).get("invocation_id")
    need(type(token) is str and re.fullmatch("[0-9a-f]{32}", token)
         and root.parent.name.startswith(PREFIX + token + "-")
         and raw == encoded({**context, "invocation_id": token}), "foreign expected invocation")
    context = {**context, "invocation_id": token}
    members = validate_observations(root, context, context_sha256)
    from nw01_build_observations import verify_private_work
    target_sha256 = verify_private_work(repo_root, root, context, members)
    members = finalize_observations(root, members, target_sha256, env)
    members.update({name: public_bootstrap(data) for name, data in bootstrap.items()})
    members["toolchain-manifest.v1.json"] = pin
    manifest = encoded({"schema": 1, "role": "hosted-build-checks-nonphysical",
                        "context": public_context(context), "expected_context_sha256": context_sha256,
                        "members": {n: {"size": len(b), "sha256": sha(b)} for n, b in members.items()}})
    members["receipt.json"] = manifest
    prefixes = tuple(item.as_posix().casefold() for item in (repo_root, temp, Path(context["dxc_path"]).parent))
    for data in members.values():
        reject_private_paths(data, prefixes)
    need(sum(map(len, members.values())) <= MAX_ARCHIVE, "oversized evidence package")
    target = root.parent / ARCHIVE
    need(not os.path.lexists(target), "publication already exists")
    staging = root.parent / (ARCHIVE + ".pending")
    with zipfile.ZipFile(staging, "x", compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
        for name, contents in sorted(members.items()):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, contents)
    archive_bytes = snapshot(staging, MAX_ARCHIVE)
    need(not os.path.lexists(target), "publication already exists")
    staging.rename(target)
    return {"publication_archive": str(target), "receipt_sha256": sha(manifest),
            "inner_sha256": sha(archive_bytes)}


def run(repo_root, temp_root, env=None, *, authority):
    """Issue context and seal the native child without exposing Actions channels."""
    if type(authority) is not str or authority != _CONFIGURE_AUTHORITY:
        raise ValueError("Invalid hosted configure authority")
    env = os.environ if env is None else env
    repo = Path(repo_root).resolve(strict=True)
    ready = prepare(repo, temp_root, env)
    root = Path(ready["invocation_root"])
    outcome = subprocess.run(
        [sys.executable, "-E", "-s", "-B", str(repo / "tools/verify_nw01.py"), "--mode", ROLE,
         "--repo-root", str(repo), "--invocation-root", str(root),
         "--expected-context", ready["expected_context"], "--authority", _CONFIGURE_AUTHORITY,
         "--summary-json", str(root / "build-checks.json")],
        cwd=root.parent, env=native_environment(env), stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
    )
    return verify(repo, root, ready["expected_context"], ready["context_sha256"], outcome.returncode, env)


def _cli_failure_reason(exc):
    stage = custody.safe_stage(exc)
    if stage is not None:
        return "BuildChecks evidence: " + stage
    kind = type(exc)
    if kind is _IssuerCheckError:
        return _safe_issuer_reason(getattr(exc, "reason", None))
    # Exact built-in labels only; exception text can carry paths or identities.
    if any(kind is allowed for allowed in (
        OSError, ValueError, KeyError, TypeError, AttributeError,
        FileNotFoundError, PermissionError, subprocess.CalledProcessError, subprocess.TimeoutExpired,
    )):
        return kind.__name__
    return "BuildChecks evidence: operation failed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="command", required=True)
    start = modes.add_parser("prepare")
    start.add_argument("--repo-root", required=True)
    start.add_argument("--temp-root", required=True)
    whole = modes.add_parser("run", allow_abbrev=False)
    whole.add_argument("--authority", action="append", choices=(_CONFIGURE_AUTHORITY,), required=True)
    whole.add_argument("--repo-root", required=True)
    whole.add_argument("--temp-root", required=True)
    end = modes.add_parser("verify")
    end.add_argument("--repo-root", required=True)
    end.add_argument("--invocation-root", required=True)
    end.add_argument("--expected-context", required=True)
    end.add_argument("--context-sha256", required=True)
    end.add_argument("--returncode", required=True, type=int)
    args = vars(parser.parse_args())
    command = args.pop("command")
    if command == "run":
        if len(args["authority"]) != 1:
            whole.error("specify --authority exactly once")
        args["authority"] = args["authority"][0]
    operation = {"prepare": prepare, "verify": verify, "run": run}[command]
    try:
        print(json.dumps(operation(**args), sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"{_cli_failure_reason(exc)}\n")


if __name__ == "__main__":
    main()
