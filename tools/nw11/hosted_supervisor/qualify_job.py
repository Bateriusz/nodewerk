"""NW160: qualify the reviewed childless kernel test; no scout, stock or GPU run."""
from __future__ import annotations

import filecmp
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time

REPO = "Bateriusz/nodewerk"
NATIVE = "tools/nw11/hosted_supervisor/native"
TREE = "a994a6854af8c05fecea796ee17cab0d5324eb1c"
WORKFLOW = ".github/workflows/ci.yml"
HELPER = "tools/nw11/hosted_supervisor/qualify_job.py"
TEST = "tests/test_nw11_n3w_qualification.py"
MANIFEST = "benchmarks/toolchain-manifest.v1.json"
BRANCH = "dot/nw160-portable-tap-contract"
JOB = "windows-native-proofs"
MARKER = b"NW160_N3A_CHILDLESS_CHECKS=PASS"
TARGET = "nw160_check_empty_job"
CAPTURE_LIMIT = 4096
SHA = re.compile(r"[a-f0-9]{40}")


class Rejected(ValueError):
    """Only fixed field names and numeric results are exposed in the CI log."""


def need(test, field):
    if not test:
        raise Rejected(field)


def git(root, *args):
    result = subprocess.run(["git", "-C", root, *args], capture_output=True, timeout=20)
    need(result.returncode == 0, "git." + args[0])
    return result.stdout


def regular(path):
    st = path.lstat()
    return stat.S_ISREG(st.st_mode) and not (
        getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def bound_file(root, revision, name):
    path = root / name
    # Check the effective checkout bytes including the repo's EOL filters.
    need(regular(path) and path.read_bytes() == git(
        root, "cat-file", "--filters", revision + ":" + name), "checkout." + name)


def directory(path):
    st = path.lstat()
    return stat.S_ISDIR(st.st_mode) and not (
        getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def check_directory_chain(path):
    path = path.absolute()
    need(all(directory(p) for p in (*reversed(path.parents), path)),
         "stage.directory_chain")


def entries(root, *args):
    raw = git(root, "ls-tree", "-z", *args)
    result = {}
    need(not raw or raw.endswith(b"\0"), "source.tree_encoding")
    for item in raw.split(b"\0")[:-1]:
        meta, name = item.decode("utf-8").split("\t", 1)
        mode, kind, oid = meta.split()
        need(mode == "100644" and kind == "blob" and SHA.fullmatch(oid)
             and name not in result, "source.tree_entry")
        result[name] = oid
    return result


def build_inputs(root, revision, head):
    need(git(root, "rev-parse", revision + ":" + NATIVE).decode().strip() == TREE
         and git(root, "rev-parse", head + ":" + NATIVE).decode().strip() == TREE,
         "source.native_tree")
    native = entries(root, TREE)
    need(len(native) == 5 and all(Path(name).name == name and "/" not in name
                                  and "\\" not in name for name in native),
         "source.native_inventory")
    manifest = entries(root, revision, "--", MANIFEST)
    need(set(manifest) == {MANIFEST} and manifest == entries(root, head, "--", MANIFEST),
         "source.manifest_blob")
    return {**{NATIVE + "/" + name: oid for name, oid in native.items()}, **manifest}


def blob_id(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


def validate_inputs(inputs):
    need(type(inputs) is dict and len(inputs) == 6 and MANIFEST in inputs,
         "stage.input_inventory")
    native_names = {"CMakeLists.txt", "README.md", "check_job.cpp",
                    "private_job.cpp", "private_job.hpp"}
    need(set(inputs) == {MANIFEST, *(NATIVE + "/" + name for name in native_names)}
         and all(type(oid) is str and SHA.fullmatch(oid) for oid in inputs.values()),
         "stage.input_inventory")


def verify_stage(stage, inputs):
    validate_inputs(inputs)
    dirs = {stage}
    for name in inputs:
        path = stage / name
        need(path.parent == stage / "benchmarks" if name == MANIFEST
             else path.parent == stage / NATIVE, "stage.input_path")
        dirs.update(p for p in path.parents if p == stage or stage in p.parents)
    for d in dirs:
        check_directory_chain(d)
    actual = {p.relative_to(stage).as_posix() for d in dirs for p in d.iterdir()}
    expected = set(inputs) | {d.relative_to(stage).as_posix() for d in dirs if d != stage}
    need(actual == expected, "stage.inventory")
    for name, oid in inputs.items():
        path = stage / name
        need(regular(path) and blob_id(path.read_bytes()) == oid, "stage.blob." + name)
    return dict(inputs)


def stage_inputs(root, stage, inputs):
    validate_inputs(inputs)
    check_directory_chain(stage.parent)
    stage.mkdir()  # No existing source root can be admitted.
    for name, oid in inputs.items():
        path = stage / name
        data = git(root, "cat-file", "blob", oid)
        need(blob_id(data) == oid, "source.git_blob")
        path.parent.mkdir(parents=True, exist_ok=True)
        check_directory_chain(path.parent)
        with path.open("xb") as stream:
            stream.write(data)
    return verify_stage(stage, inputs)


def source(root, event, env, plan):
    pr = event["pull_request"]
    need(env["GITHUB_ACTIONS"] == "true" and env["GITHUB_EVENT_NAME"] == "pull_request"
         and env["GITHUB_REF"] == "refs/pull/163/merge" and env["GITHUB_JOB"] == JOB
         and env["GITHUB_REPOSITORY"] == event["repository"]["full_name"] == REPO
         and event["number"] == pr["number"] == 163 and event["action"] != "labeled"
         and pr["base"]["ref"] == "main" and pr["head"]["ref"] == BRANCH
         and pr["base"]["repo"]["full_name"] == pr["head"]["repo"]["full_name"] == REPO,
         "source.event")
    revision = env["GITHUB_SHA"]
    head, base = pr["head"]["sha"], plan["base"]
    need(all(isinstance(v, str) and SHA.fullmatch(v) for v in (revision, head, base)),
         "source.id")
    # The ordinary product planner independently checks origin/main first-parent
    # continuity, including a stale event base, before accepting plan["base"].
    need(env["GITHUB_WORKFLOW_SHA"] == revision and
         env["GITHUB_WORKFLOW_REF"] == f"{REPO}/{WORKFLOW}@refs/pull/163/merge" and
         plan["revision"] == revision and plan["event"] == "pull_request" and
         plan["delivery"] == "none" and plan["jobs"].get(JOB) is True and
         plan["groups"].get("gpu") is True, "source.plan")
    need(git(root, "rev-parse", "HEAD").decode().strip() == revision and
         git(root, "rev-list", "--parents", "-n", "1", revision).decode().split()
         == [revision, base, head] and
         git(root, "rev-parse", "HEAD^{tree}").decode().strip() == plan["tree"],
         "source.checkout")
    inputs = build_inputs(root, revision, head)
    check_directory_chain(root / NATIVE)
    expected = {Path(name).name for name in inputs if name != MANIFEST}
    need({p.name for p in (root / NATIVE).iterdir()} == expected, "source.extra_file")
    for name in sorted(expected):
        bound_file(root, revision, NATIVE + "/" + name)
    blobs = {}
    for name in (WORKFLOW, HELPER, TEST):
        current = git(root, "rev-parse", revision + ":" + name).decode().strip()
        need(current == git(root, "rev-parse", head + ":" + name).decode().strip(),
             "source.candidate_blob:" + name)
        bound_file(root, revision, name)
        blobs[name] = current
    # The mutable NW-01 workspace manifest is neither a source nor an attestation.
    need(all(re.fullmatch(r"[1-9][0-9]{0,19}", env[k])
             for k in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT")), "source.run")
    return dict(revision=revision, tree=plan["tree"], base=base, head=head, plan=plan["id"],
                native_tree=TREE, candidate_blobs=blobs, input_blobs=inputs,
                manifest_blob=inputs[MANIFEST], run=env["GITHUB_RUN_ID"],
                attempt=env["GITHUB_RUN_ATTEMPT"], job=JOB)


def before(deadline, stage):
    need(time.monotonic() < deadline, stage + ".timeout")


def command(args, stage, cwd, *, timeout=100, limit=1024*1024, require_zero=True):
    # The absolute budget starts before capture creation and process spawn.
    # A terminal observation or capture/closure at the boundary is not a pass.
    deadline = time.monotonic() + timeout
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        before(deadline, stage)
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                              cwd=cwd) as child:
            try:
                before(deadline, stage)
                while child.poll() is None:
                    before(deadline, stage)
                    need(all(os.fstat(f.fileno()).st_size <= limit for f in (out, err)),
                         stage + ".output_limit")
                    time.sleep(.025)
                before(deadline, stage)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
            code = child.returncode
        before(deadline, stage)
        for stream in (out, err):
            need(os.fstat(stream.fileno()).st_size <= limit, stage + ".output_limit")
            stream.seek(0)
        stdout, stderr = out.read(limit + 1), err.read(limit + 1)
        need(len(stdout) <= limit and len(stderr) <= limit, stage + ".output_limit")
        before(deadline, stage)
    before(deadline, stage)
    if require_zero and code != 0:
        codes = sorted(set(re.findall(rb"\b(?:C|LNK|MSB)[0-9]{4}\b", stdout+stderr)))
        raise Rejected(f"{stage}.exit={code};codes="
                       + ",".join(c.decode() for c in codes[:5]))
    return code, stdout, stderr


def tools_for(root):
    pins = json.loads((root / MANIFEST).read_bytes())
    sel, deps = pins["selected_toolchain"], pins["pinned_dependencies"]
    expected = {"cl": sel["compiler_version"], "link": sel["linker_version"],
                "cmake": deps["cmake_version"], "ninja": deps["ninja_version"]}
    sdk = os.environ["WindowsSDKVersion"].rstrip("\\/")
    need(sdk == deps["windows_sdk_version"], "tools.sdk")
    paths, versions = {}, {"sdk": sdk}
    for name, version in expected.items():
        path = shutil.which(name + ".exe")
        need(path, "tools.missing." + name)
        paths[name] = Path(path).resolve(strict=True)
        # Compare the exact numeric token as in the repository's toolchain doctor.
        args = [] if name in ("cl", "link") else ["--version"]
        rc, out, err = command([paths[name], *args], "version." + name, root,
                               timeout=10, require_zero=bool(args))
        banner = (out + b"\n" + err).decode("ascii", "replace")
        matched = re.search(r"(?<![0-9.])" + re.escape(version) + r"(?![0-9.])", banner)
        need(matched is not None, "tools.version." + name)
        versions[name] = matched.group()
    return paths, versions


def check_config(build, tools):
    vals = {}
    for line in (build / "CMakeCache.txt").read_text(encoding="utf8").splitlines():
        hit = re.fullmatch(r"([^:#/=][^:=]*):[^=]+=(.*)", line)
        if hit:
            key, val = hit.groups()
            need(key not in vals, "build.duplicate_cache_entry")
            vals[key] = val
    for key, name in (("CMAKE_CXX_COMPILER", "cl"), ("CMAKE_LINKER", "link"),
                      ("CMAKE_MAKE_PROGRAM", "ninja"), ("CMAKE_COMMAND", "cmake")):
        need(Path(vals[key]).resolve(strict=True) == tools[name], "build.cache." + key)
    need(vals["CMAKE_GENERATOR"] == "Ninja" and vals["CMAKE_BUILD_TYPE"] == "Release",
         "build.profile")


def build_one(root, build, tools):
    build.mkdir()  # Never reuse an existing directory.
    cmake = tools["cmake"]
    command([cmake, "-S", root / NATIVE, "-B", build, "-G", "Ninja",
             "-DCMAKE_BUILD_TYPE=Release", f"-DCMAKE_CXX_COMPILER={tools['cl']}",
             f"-DCMAKE_LINKER={tools['link']}", f"-DCMAKE_MAKE_PROGRAM={tools['ninja']}"],
            "configure", root)
    check_config(build, tools)
    command([cmake, "--build", build, "--parallel", "2", "--target", TARGET], "build", root)
    return build / (TARGET + ".exe")


def pe(path):
    need(regular(path), "pe.file_type")
    with path.open("rb") as f:
        hdr = f.read(64)
        need(len(hdr) == 64 and hdr[:2] == b"MZ", "pe.dos")
        off, = struct.unpack_from("<I", hdr, 60)
        need(off >= 64, "pe.offset")
        f.seek(off)
        hdr = f.read(26)
        need(len(hdr) == 26 and hdr[:6] == b"PE\0\0\x64\x86" and
             struct.unpack_from("<H", hdr, 20)[0] >= 2 and
             hdr[24:26] == b"\x0b\x02", "pe.x64")
        flags = struct.unpack_from("<H", hdr, 22)[0]
        need(flags & 2 and not flags & 0x2000, "pe.not_executable")
        f.seek(0)
        return {"bytes": path.stat().st_size, "sha256": hashlib.file_digest(f, "sha256").hexdigest()}


def pair(a, b):
    need(not os.path.samefile(a, b), "pe.same_file")
    x, y = pe(a), pe(b)
    need(x == y and filecmp.cmp(a, b, shallow=False), "pe.rebuild_mismatch")
    return x, y


def verify_result(code, out, err):
    need(code == 0, f"check.exit={code}")
    need(out in (MARKER + b"\n", MARKER + b"\r\n") and not err, "check.output")


def main():
    root = Path.cwd()
    need(os.name == "nt" and os.environ["RUNNER_OS"] == "Windows" and
         os.environ["RUNNER_ARCH"] == "X64", "platform")
    env = os.environ
    rec = source(root, json.loads(Path(env["GITHUB_EVENT_PATH"]).read_bytes()), env,
                 json.loads(env["PLAN"]))
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="nw160-", dir=env["RUNNER_TEMP"]) as tmp:
        work = Path(tmp)
        stage = work / "source"
        stage_inputs(root, stage, rec["input_blobs"])
        outputs, build_receipts = [], {}
        for tag in ("A", "B"):
            # Recheck source and effective pinned tools independently per build.
            identities = verify_stage(stage, rec["input_blobs"])
            tools, versions = tools_for(stage)
            verify_stage(stage, rec["input_blobs"])
            outputs.append(build_one(stage, work / tag, tools))
            verify_stage(stage, rec["input_blobs"])
            build_receipts[tag] = dict(input_blobs=identities, toolchain=versions)
        need(build_receipts["A"] == build_receipts["B"], "build.identity_mismatch")
        rec["builds"] = build_receipts
        rec["toolchain"] = build_receipts["A"]["toolchain"]
        a, b = outputs
        rec["primary"], rec["independent"] = pair(a, b)
        need(pe(a) == rec["primary"], "pe.changed_before_launch")
        check_deadline = time.monotonic() + 30
        code, out, err = command([a], "check", a.parent, timeout=30, limit=CAPTURE_LIMIT,
                                 require_zero=False)
        verify_result(code, out, err)
        before(check_deadline, "check")
    rec.update(exit=code, stdout=MARKER.decode(), stderr_bytes=len(err),
               operation="childless_job_kernel_controls", elapsed_s=round(time.monotonic()-started,3))
    print("NW160_N3W_RECEIPT=" + json.dumps(rec, sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    try:
        main()
    except Rejected as exc:
        print("NW160_N3W_FAILED=" + str(exc), file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print("NW160_N3W_FAILED=" + type(exc).__name__, file=sys.stderr)
        sys.exit(1)
