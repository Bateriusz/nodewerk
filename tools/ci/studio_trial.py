"""One-purpose internal runner for the opt-in hosted Studio digest benchmark."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys

TOOLS = Path(__file__).resolve().parents[1]
REPO = TOOLS.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from ci import native_build, profile_command, release_inputs
from ci.profiling import stage
import nw03_compiler
import nw08_windows_integration as integration

PLAYER = REPO / "build/nw07-release" / release_inputs.MEMBERS[0]
PAYLOAD = REPO / "build/ci-release-template"
MAX_LEASE = 16_384
SHA256 = re.compile(r"[0-9a-f]{64}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def authority(env):
    require(env["GITHUB_ACTIONS"] == "true" and env["GITHUB_JOB"] == "windows-authoring"
            and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and env["GITHUB_WORKFLOW_REF"].split("@", 1)[0].casefold()
            == f"{env['GITHUB_REPOSITORY']}/.github/workflows/ci.yml".casefold(),
            "private Studio trial requires the direct ordinary CI authoring job")
    inputs = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8-sig")).get("inputs") or {}
    plan = json.loads(env["PLAN"])
    require(inputs.get("studio_digest_helper") == "pinned"
            and not any(inputs.get(name) for name in ("source", "delivery", "profile"))
            and plan["event"] == "workflow_dispatch" and plan["delivery"] == "none"
            and plan["groups"]["studio"] is True
            and plan["revision"] == env["CI_REVISION"] == env["GITHUB_SHA"],
            "private Studio trial requires the current ordinary exact plan and selected pinned helper")
    run, attempt = env["GITHUB_RUN_ID"], env["GITHUB_RUN_ATTEMPT"]
    require(all(re.fullmatch(r"[1-9][0-9]*", value) for value in (run, attempt))
            and all(re.fullmatch(r"[0-9a-f]{40}", plan[key]) for key in ("revision", "tree")),
            "invalid private Studio runner identity")
    return {"run": run, "attempt": attempt, "revision": plan["revision"], "tree": plan["tree"]}


def ordinary(path, *, directory=False):
    """Reject shortcuts, symlinks and other reparse objects at private path hops."""
    info = path.lstat()
    attrs = getattr(info, "st_file_attributes", 0)
    mode = stat.S_ISDIR if directory else stat.S_ISREG
    require(path.is_absolute() and mode(info.st_mode) and not path.is_symlink()
            and not (attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
            and (directory or info.st_nlink == 1) and path.resolve(strict=True) == path,
            "private Studio lease must use ordinary files/directories")
    return path


def private_directory(raw, temporary, prefix):
    path = Path(raw)
    require(path.parent == temporary and path.name.startswith(prefix),
            "Studio private directory lies outside this runner's scratch directory")
    return ordinary(path, directory=True)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def authenticated_reference(env):
    expected = env["NW18_STUDIO_RELEASE_DIGEST"]
    require(SHA256.fullmatch(expected) is not None, "missing authorized Studio release-template digest")
    require(Path.cwd().resolve() == REPO, "Studio trial must keep its original repository cwd")
    # Reuse the exact existing independent payload/plan check; this file is
    # not the mutable CMakeCache used by prior reconstruction/GUI exports.
    subprocess.run([sys.executable, str(TOOLS / "ci/payload.py"), "verify", "release-template",
                    str(PAYLOAD), "--expected", expected], check=True)
    signature = PAYLOAD / "release-signature.json"
    return json.loads(signature.read_bytes()), sha(signature)


def export_arguments(work, dxc, template):
    return ["export", str(work / "edited.nwgraph"), str(work / "cli-export"),
            "--dxc", dxc, "--player-template", template]


def require_activated_tools(dxc, template):
    require(Path(template).resolve(strict=True) == PLAYER.resolve(strict=True),
            "Studio trial requires its authenticated release template")
    activated_dxc = shutil.which("dxc.exe")
    require(activated_dxc and Path(dxc).resolve(strict=True) == Path(activated_dxc).resolve(),
            "Studio trial requires the activated pinned DXC")
    cache = release_inputs.cache_entries(PLAYER.parents[2])
    cmake = shutil.which("cmake.exe")
    require(cmake and Path(cache["CMAKE_COMMAND"][1]).resolve(strict=True) == Path(cmake).resolve(),
            "Studio trial requires the activated pinned CMake command")


@contextmanager
def hosted_scope(args, work):
    env = os.environ
    bound = authority(env)
    temporary = Path(env["RUNNER_TEMP"]).resolve(strict=True)
    work = private_directory(work, temporary, "nw08-integration-")
    require(args.execution_kind == "software_adapter" and args.preview_mode == "package-host"
            and args.allow_software_adapter and not args.allow_test_payloads and not args.embedded_preview
            and args.dxc and args.player_template and args.preview_executable,
            "Studio trial requires the real existing native software-adapter proof")
    require_activated_tools(args.dxc, args.player_template)
    reference, reference_hash = authenticated_reference(env)
    with ExitStack() as stack:
        with stage("studio.verify-shared-digest-helper"):
            # Scope the one real executable in this process only; CMake job
            # policies and the original export/runtime build roots do not change.
            executable, fingerprint = stack.enter_context(native_build.pinned_digest_helper(
                REPO, PLAYER, Path(args.dxc), temporary_root=temporary, reference=reference,
            ))
        exact = [sys.executable, str(TOOLS / "nodewerkc.py"), *export_arguments(work, args.dxc, args.player_template)]
        used = False

        def launch(command, *, capture_output, text, check):
            nonlocal used
            require(not used and command == exact, "private Studio lease is only for one existing nodewerkc export proof")
            used = True
            edited = ordinary(work / "edited.nwgraph")
            lease = json.dumps({
                "version": 1, **bound, "parent": os.getpid(),
                "directory": str(executable.parent.parent), "helper_sha256": fingerprint,
                "release_signature_sha256": reference_hash, "work": str(work), "edited_sha256": sha(edited),
                "dxc": args.dxc, "template": args.player_template,
            }, separators=(",", ":"))
            require(len(lease.encode("utf-8")) <= MAX_LEASE, "private Studio lease is too large")
            with stage("studio.pinned-cli-child"):
                return subprocess.run(
                    [sys.executable, str(Path(__file__).resolve()), "--export-child", *command[2:]],
                    input=lease, capture_output=capture_output, text=text, check=check,
                )

        print("[NW18] Studio helper trial: pinned private NW-02 helper (real separate CLI export)", flush=True)
        yield launch


def run_export_child(argv, stream, env):
    raw = stream.read(MAX_LEASE + 1)
    require(len(raw) <= MAX_LEASE, "private Studio lease exceeds the bounded input")
    record = json.loads(raw)
    bound = authority(env)
    fields = {"version", "parent", "directory", "helper_sha256", "release_signature_sha256",
              "work", "edited_sha256", "dxc", "template"}
    require(isinstance(record, dict) and set(record) == set(bound) | fields and record["version"] == 1
            and record["parent"] == os.getppid() and all(record[k] == v for k, v in bound.items())
            and all(isinstance(record[k], str) and SHA256.fullmatch(record[k])
                    for k in ("helper_sha256", "release_signature_sha256", "edited_sha256")),
            "foreign, stale or invalid private Studio lease")
    temporary = Path(env["RUNNER_TEMP"]).resolve(strict=True)
    directory = private_directory(record["directory"], temporary, "nw18-nw02-")
    work = private_directory(record["work"], temporary, "nw08-integration-")
    require(argv == export_arguments(work, record["dxc"], record["template"]),
            "private child admits only the original nodewerkc export argv")
    require(sha(ordinary(work / "edited.nwgraph")) == record["edited_sha256"],
            "private Studio authored graph changed before the real CLI export")
    try:
        (work / "cli-export").lstat()
    except FileNotFoundError:
        pass
    else:
        raise ValueError("private Studio output must not have been staged or linked")
    require_activated_tools(record["dxc"], record["template"])
    reference, reference_hash = authenticated_reference(env)
    build = ordinary(directory / "build", directory=True)
    ordinary(build / "CMakeCache.txt")
    executable = ordinary(build / "nw_graph_cli.exe")
    entries = release_inputs.cache_entries(build)
    require(reference_hash == record["release_signature_sha256"]
            and Path(entries["CMAKE_HOME_DIRECTORY"][1]).resolve() == REPO
            and release_inputs.configuration(build) == reference,
            "private Studio helper no longer matches authenticated build tools")
    with nw03_compiler._verified_nw02_executable(executable, directory, expected_hash=record["helper_sha256"]):
        try:
            # Same tracked script's __main__ with verbatim original arguments
            # and cwd in a separate process, with nested real link timings.
            return profile_command.main([str(TOOLS / "nodewerkc.py"), *argv])
        except SystemExit as result:
            # Defer the exact CLI status until the helper's exit check ran.
            return result.code


def main(args):
    if args and args[0] == "--export-child":
        return run_export_child(args[1:], sys.stdin.buffer, os.environ)
    authority(os.environ)
    return integration.main(args, hosted_scope=hosted_scope, hosted_work_root=Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
