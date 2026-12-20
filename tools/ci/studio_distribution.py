"""NW-57 portable Studio delivery through GitHub Actions artifacts.

The existing PR Focused Tests owner runs this producer on pinned Windows for
a PR-scoped candidate, and the main-only Production Demos job reuses it for
integrated main. Neither path has a write-capable credential, external
publication, demo build or GPU render. A package is retained only after ZIP
readback and packaged-interpreter GUI/compile smoke succeed. Independent Linux
verification of the main producer remains a separate job in studio_release.
"""
from __future__ import annotations

import argparse
import ast
from collections import deque
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import studio_runtime as runtime
from ci import studio_dependencies as dependencies

PYTHON_REPOSITORY = "astral-sh/python-build-standalone"
PYTHON_TAG = "20261210"
PYTHON_RELEASE = 477049381
PYTHON_ASSET = 861536607
PYTHON_SIZE = 47669915
PYTHON_NAME = "cpython-3.12.16+20261210-x86_64-pc-windows-msvc-install_only.tar.gz"
LICENSE_ASSET = 861536637
LICENSE_SIZE = 44120753
LICENSE_SHA256 = "94a457f11132c5e6d731a9074f0027fc8d7bc9f15c159b9f9d9b03747bef4b4a"
LICENSE_NAME = "cpython-3.12.16+20261210-x86_64-pc-windows-msvc-pgo-full.tar.zst"
DXC_URL = "https://github.com/microsoft/DirectXShaderCompiler/releases/download/v1.8.2407/dxc_2024_07_31.zip"
DXC_LICENSES = ("LICENSE-LLVM.txt", "LICENSE-MS.txt", "LICENSE-MIT.txt")
DXC_NOTICE = "ThirdPartyNotices.txt"
DXC_SOURCE = "416fab6b5c4ba956a320d9131102304da995edfc"
DXC_NOTICE_BLOB = "be895839bd6bb831214024a957120813e0b4c4d2"
DXC_NOTICE_SHA256 = "19512a5d0a015ef16d167272c164da49a604614a786206212a80ad486ed0be6d"
DXC_NOTICE_SIZE = 11256
DXC_NOTICE_URL = f"https://raw.githubusercontent.com/microsoft/DirectXShaderCompiler/{DXC_SOURCE}/{DXC_NOTICE}"
SOURCE_DATA = {
    "LICENSE", runtime.GRAPH, runtime.GOLDEN,
    "benchmarks/toolchain-manifest.v1.json", "benchmarks/dependency-inventory.v1.json",
    "benchmarks/nw07/canonical-production.v1.json", "tools/nw01/toolchain-sources.json",
}
MODULE_ROOTS = ("tools/studio_runtime.py", "tools/nw08_gui.py", "tools/nw08_studio.py")
REDIST_DOC = "https://learn.microsoft.com/visualstudio/releases/2026/redistribution"
MAX_ARCHIVE = 512 * 1024**2
MAX_EXPANDED = 1024**3
require = runtime.require
sha = runtime.sha


@contextmanager
def phase(name):
    start = time.monotonic()
    print("START CI studio/" + name, flush=True)
    try:
        yield
    except BaseException:
        print(f"FAIL CI studio/{name} elapsed={time.monotonic() - start:.3f}s", flush=True)
        raise
    print(f"END CI studio/{name} elapsed={time.monotonic() - start:.3f}s", flush=True)


def canonical_json(record):
    return (json.dumps(record, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode()


def write_new(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, timeout=60)


def tracked_sources(root=ROOT):
    raw = subprocess.check_output(["git", "ls-files", "-s", "-z"], cwd=root, timeout=60)
    result = {}
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        header, name = entry.split(b"\t", 1)
        mode, digest, stage = header.decode("ascii").split()
        path = name.decode("utf-8")
        require(stage == "0" and path not in result, "unmerged tracked source")
        if mode in ("100644", "100755"):
            require(runtime.hex_string(digest, 40), "invalid tracked blob")
            result[path] = digest
    return result


def source_selection(root, tracked, *, blobs=None):
    """Closed source module graph plus explicit shader/schema/data categories."""
    blobs = {} if blobs is None else blobs
    pending = deque(MODULE_ROOTS)
    selected = set()
    for path in SOURCE_DATA:
        require(path in tracked, "missing required tracked Studio data: " + path)
    data = SOURCE_DATA | {p for p in tracked if
        (p.startswith("shaders/") and Path(p).suffix.lower() in {".hlsl", ".hlsli", ".json"}) or
        (p.startswith("schemas/") and p.endswith(".json")) or p in ("NOTICE", "NOTICE.txt")}
    # Resolve local imports without importing or executing candidate modules.
    # Include lazy imports and package ancestors. Never stage tests, arbitrary
    # source-tree files, build output, sample media or a Git checkout.
    def admit(name):
        parts = name.split(".")
        if not all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", p) for p in parts):
            return
        if parts[0] != "tools":
            parts.insert(0, "tools")
        for count in range(1, len(parts) + 1):
            prefix = "/".join(parts[:count])
            for path in (prefix + ".py", prefix + "/__init__.py"):
                if (path in tracked and path not in selected
                        and not any(part in {"tests", "__pycache__"} for part in Path(path).parts)
                        and not Path(path).name.startswith(("test_", "focused_"))):
                    pending.append(path)

    def valid_module(path):
        return (path in tracked and path.startswith("tools/") and path.endswith(".py")
                and not any(part in {"tests", "__pycache__"} for part in Path(path).parts)
                and not Path(path).name.startswith(("test_", "focused_")))

    while pending:
        path = pending.popleft()
        if path in selected:
            continue
        require(valid_module(path), "invalid Studio module closure: " + path)
        if path not in blobs:
            paths = [path, *(p for p in pending if p not in blobs and valid_module(p))]
            blobs.update(read_source_blobs(root, {p: tracked[p] for p in paths}))
        selected.add(path)
        tree = ast.parse(blobs[path], filename=path)
        package = ".".join(Path(path).parent.parts)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    admit(alias.name)
                    if "." not in alias.name:
                        admit(package + "." + alias.name)
            elif isinstance(node, ast.ImportFrom):
                name = node.module or ""
                if node.level:
                    name = importlib.util.resolve_name("." * node.level + name, package)
                if name:
                    admit(name)
                    if "." not in name:
                        admit(package + "." + name)
                    for alias in node.names:
                        if alias.name != "*":
                            admit(name + "." + alias.name)
            elif (isinstance(node, ast.Call) and node.args and
                    isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) and
                    ((isinstance(node.func, ast.Name) and node.func.id == "__import__") or
                     (isinstance(node.func, ast.Attribute) and node.func.attr == "import_module"))):
                admit(node.args[0].value)
    return {name: tracked[name] for name in sorted(selected | data)}


def read_source_blobs(root, sources):
    """Read only admitted paths by indexed object ID, not checkout files."""
    if not sources:
        return {}
    requests = ("\n".join(sources.values()) + "\n").encode("ascii")
    response = subprocess.run(["git", "cat-file", "--batch"], cwd=root, input=requests,
                              capture_output=True, check=True, timeout=90).stdout
    offset = 0
    blobs = {}
    for path, digest in sources.items():
        end = response.index(b"\n", offset)
        header = response[offset:end].decode("ascii").split()
        require(len(header) == 3 and header[:2] == [digest, "blob"], "foreign staged Git blob")
        size = int(header[2])
        start = end + 1
        raw = response[start:start + size]
        require(len(raw) == size and response[start + size:start + size + 1] == b"\n"
                and hashlib.sha1(f"blob {size}\0".encode() + raw).hexdigest() == digest,
                "Git blob bytes differ: " + path)
        offset = start + size + 1
        blobs[path] = raw
    require(offset == len(response), "unexpected extra Git batch response")
    return blobs


def stage_sources(stage):
    blobs = {}
    selected = source_selection(ROOT, tracked_sources(), blobs=blobs)
    blobs.update(read_source_blobs(ROOT, {p: d for p, d in selected.items() if p not in blobs}))
    origins = {}
    for path, digest in selected.items():
        runtime.safe_name(path)
        write_new(stage / path, blobs[path])
        origins[path] = {"kind": "source", "blob": digest}
    return origins


def request(url, accept=None):
    headers = {"User-Agent": "nodewerk-nw57-studio-candidate"}
    if accept:
        headers["Accept"] = accept
    response = urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30)
    require(response.geturl().startswith("https://"), "non-HTTPS runtime acquisition")
    return response


def api(url):
    with request(url, "application/vnd.github+json") as response:
        raw = response.read(8 * 1024**2 + 1)
    require(len(raw) <= 8 * 1024**2, "oversized upstream metadata")
    return runtime.read_json(raw)


def python_assets():
    url = f"https://api.github.com/repos/{PYTHON_REPOSITORY}/releases/{PYTHON_RELEASE}"
    release = api(url)
    require(release.get("id") == PYTHON_RELEASE and release.get("tag_name") == PYTHON_TAG
            and release.get("immutable") is True and not release.get("draft"),
            "Python runtime release is not the reviewed immutable release")
    result = []
    for asset_id, name, pinned, pinned_size in (
        (PYTHON_ASSET, PYTHON_NAME, runtime.PYTHON_SHA256, PYTHON_SIZE),
        (LICENSE_ASSET, LICENSE_NAME, LICENSE_SHA256, LICENSE_SIZE),
    ):
        # The full companion contributes only licensing and build metadata.
        # Its exact immutable asset ID, byte size and digest are reviewed.
        asset = next((a for a in release.get("assets", []) if a.get("id") == asset_id), None)
        require(asset is not None, "immutable Python release lacks selected asset")
        digest = str(asset.get("digest", "")).removeprefix("sha256:")
        expected_url = f"https://github.com/{PYTHON_REPOSITORY}/releases/download/{PYTHON_TAG}/{name}"
        from urllib.parse import unquote
        require(asset.get("name") == name and asset.get("state") == "uploaded"
                and unquote(str(asset.get("browser_download_url"))) == expected_url
                and runtime.hex_string(digest, 64)
                and type(asset.get("size")) is int and 0 < asset["size"] < MAX_ARCHIVE
                and (pinned is None or digest == pinned)
                and (pinned_size is None or asset["size"] == pinned_size),
                "foreign Python release asset: " + name)
        result.append({"release": PYTHON_RELEASE, "tag": PYTHON_TAG, "asset": asset_id,
                       "name": name, "url": asset["browser_download_url"],
                       "sha256": digest, "size": asset["size"]})
    return result


def download(url, destination, expected, size=None):
    require(url.startswith("https://") and runtime.hex_string(expected, 64), "unbound download")
    digest = hashlib.sha256()
    count = 0
    with request(url) as response, destination.open("xb") as target:
        while chunk := response.read(1024 * 1024):
            count += len(chunk)
            require(count <= (size or MAX_ARCHIVE), "oversized runtime download")
            digest.update(chunk)
            target.write(chunk)
    require((size is None or count == size) and digest.hexdigest() == expected,
            "downloaded runtime SHA-256 or size mismatch: " + destination.name)
    return destination


def keep_python_member(name):
    # The reviewed upstream runtime is the acquisition unit. Omit development
    # headers, import libraries, symbols, package installers and test suites;
    # all retained bytes are unmodified. Keep standard library, Tcl/Tk, DLLs
    # and upstream license files, not a runner installation.
    path = runtime.safe_name(name)
    require(path.parts[0] == "python", "foreign Python archive root")
    parts = tuple(p.casefold() for p in path.parts[1:])
    if not parts:
        return True
    if parts[0] in {"include", "libs", "scripts"} or name.lower().endswith((".pdb", ".lib", ".exp")):
        return False
    if parts[:2] in {("lib", "site-packages"), ("lib", "ensurepip"), ("lib", "test")}:
        return False
    if any(p in {"__pycache__", "tests", "idle_test", "testdata"} for p in parts[:-1]):
        return False
    return True


def extract_python(archive, stage):
    folded = set()
    expanded = 0
    with tarfile.open(archive, "r:gz") as source:
        for member in source:
            name = member.name.rstrip("/")
            runtime.safe_name(name)
            require(member.isfile() or member.isdir(), "linked/special Python tar member")
            require(name.casefold() not in folded, "duplicate Python tar path")
            folded.add(name.casefold())
            require(name == "python" or name.startswith("python/"), "foreign Python tar root")
            if member.isdir() or not keep_python_member(name):
                continue
            expanded += member.size
            require(0 <= member.size <= MAX_ARCHIVE and expanded <= MAX_EXPANDED,
                    "oversized Python runtime expansion")
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.extractfile(member) as stream, target.open("xb") as output:
                shutil.copyfileobj(stream, output)
            require(target.stat().st_size == member.size, "truncated Python archive member")
    require((stage / runtime.PYTHON).is_file() and (stage / "python/python312.dll").is_file(),
            "Python archive does not contain expected Windows x64 runtime")


def python_licenses(archive, stage):
    # Windows inbox bsdtar understands the zstd full-archive format. Stream
    # only the known metadata/license files to stdout; never extract its
    # unneeded native build objects or trust tar path resolution.
    if os.name == "nt":
        tar = Path(os.environ["SystemRoot"]) / "System32/tar.exe"
        require(tar.is_file(), "Windows inbox tar is required for Python license companion")
    else:
        # Independent Linux verifier re-acquires the same pinned bytes.
        tar = shutil.which("tar")
        require(tar, "Linux tar with zstd support is required for license verification")
    names = subprocess.check_output([str(tar), "-tf", str(archive)], timeout=45).decode("utf-8").splitlines()
    wanted = {"python/PYTHON.json"}
    for name in names:
        if name.startswith("python/licenses/") and not name.endswith("/"):
            runtime.safe_name(name)
            require(len(Path(name).parts) == 3, "unexpected nested upstream license")
            wanted.add(name)
    require("python/licenses/LICENSE.cpython.txt" in wanted and len(wanted) <= 200,
            "incomplete Python license companion")
    for name in sorted(wanted):
        require(names.count(name) == 1, "duplicate license archive member")
        raw = subprocess.check_output([str(tar), "-xOf", str(archive), name], timeout=45)
        require(0 < len(raw) <= 8 * 1024**2, "invalid upstream license member")
        write_new(stage / "licenses/python" / Path(name).name, raw)
    meta = runtime.read_json((stage / "licenses/python/PYTHON.json").read_bytes())
    require(meta.get("target_triple") == "x86_64-pc-windows-msvc"
            and meta.get("python_version") == "3.12.16" and meta.get("licenses"),
            "wrong Python companion metadata")
    def check_refs(value):
        if isinstance(value, dict):
            for key, row in value.items():
                if key in {"license_path", "license_paths"}:
                    for rel in ([row] if isinstance(row, str) else row or []):
                        require(isinstance(rel, str) and rel.startswith("licenses/")
                                and "python/" + rel in wanted, "missing upstream license reference")
                else:
                    check_refs(row)
        elif isinstance(value, list):
            for row in value:
                check_refs(row)
    check_refs(meta)
    return {"licenses": meta["licenses"], "crt_features": meta.get("crt_features", []),
            "metadata_sha256": sha(stage / "licenses/python/PYTHON.json")}


def source_dxc_notice():
    # The binary ZIP's three license files remain mandatory. If it does not
    # ship the consolidated notice, use the actual matching release source,
    # never a mutable main branch or a fabricated notice.
    with request(DXC_NOTICE_URL) as response:
        raw = response.read(DXC_NOTICE_SIZE + 1)
    require(len(raw) == DXC_NOTICE_SIZE and hashlib.sha256(raw).hexdigest() == DXC_NOTICE_SHA256
            and hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() == DXC_NOTICE_BLOB,
            "DXC source third-party notice differs from pinned release")
    return raw


def extract_dxc(archive, stage):
    required = {f"bin/x64/{n}": "dxc/" + n for n in ("dxc.exe", "dxcompiler.dll", "dxil.dll")}
    required.update({name: "licenses/dxc/" + name for name in DXC_LICENSES})
    with zipfile.ZipFile(archive) as source:
        # The pinned 1.8.2407 Windows distribution has these three root
        # license files (also consumed by SDL's exact same SHA-256 pin).
        # Windows paths are case-insensitive; reject duplicate aliases
        # rather than taking the first/last occurrence.
        available = {}
        for info in source.infolist():
            if not info.is_dir():
                name = runtime.safe_name(info.filename).as_posix()
                require(name.casefold() not in available, "case-aliased DXC archive member: " + name)
                available[name.casefold()] = info
        missing = [name for name in required if name.casefold() not in available]
        print("DXC required members: " + ", ".join(required), flush=True)
        print("DXC archive license/notice members: " + ", ".join(
            info.filename for info in available.values()
            if re.search(r"(?i)(license|notice)", Path(info.filename).name)), flush=True)
        require(not missing, "DXC archive missing required members: " + ", ".join(missing))
        members = dict(required)
        has_notice = DXC_NOTICE.casefold() in available
        if has_notice:
            members[DXC_NOTICE] = "licenses/dxc/" + DXC_NOTICE
        for name, target in members.items():
            info = available[name.casefold()]
            mode = stat.S_IFMT(info.external_attr >> 16)
            require(not info.is_dir() and mode in (0, stat.S_IFREG)
                    and not info.flag_bits & 1 and 0 < info.file_size < MAX_ARCHIVE,
                    "invalid pinned DXC member: " + name)
            write_new(stage / target, source.read(info))
        if has_notice:
            info = available[DXC_NOTICE.casefold()]
            notice = {"kind": "archive", "member": info.filename,
                      "sha256": sha(stage / "licenses/dxc" / DXC_NOTICE)}
        else:
            raw = source_dxc_notice()
            # Validate at the point of admission as well as transport.
            require(len(raw) == DXC_NOTICE_SIZE and hashlib.sha256(raw).hexdigest() == DXC_NOTICE_SHA256,
                    "DXC source third-party notice integrity failure")
            write_new(stage / "licenses/dxc" / DXC_NOTICE, raw)
            notice = {"kind": "upstream-source", "commit": DXC_SOURCE, "blob": DXC_NOTICE_BLOB,
                      "url": DXC_NOTICE_URL, "sha256": DXC_NOTICE_SHA256}
        print("DXC notices verified: " + notice["kind"], flush=True)
        return notice


def acquire(stage, work):
    stage.mkdir(exist_ok=True)
    work.mkdir(exist_ok=False)
    with phase("python-acquisition"):
        install, companion = python_assets()
        runtime_tar = download(install["url"], work / PYTHON_NAME, install["sha256"], install["size"])
        extract_python(runtime_tar, stage)
        full = download(companion["url"], work / LICENSE_NAME, companion["sha256"], companion["size"])
        licenses = python_licenses(full, stage)
    with phase("dxc-acquisition"):
        pin = runtime.read_json((ROOT / "tools/nw01/toolchain-sources.json").read_bytes())["dxc"]
        require(pin["sha256"] == runtime.DXC_SHA256 and pin["url_template"].format(version="1.8.2407") == DXC_URL,
                "Studio DXC pin differs from NW-01")
        cached = Path(os.environ["NW01_DOWNLOAD_CACHE"]) / "DXC.zip" if os.environ.get("NW01_DOWNLOAD_CACHE") else None
        if cached is not None and cached.exists():
            require(cached.is_file() and not runtime.linked(cached) and sha(cached) == runtime.DXC_SHA256,
                    "pinned DXC cache digest mismatch")
            archive = cached
        else:
            archive = download(DXC_URL, work / "DXC.zip", runtime.DXC_SHA256)
        notice = extract_dxc(archive, stage)
    write_new(work / "acquisition.json", canonical_json({
        "python": {**install, "version": "3.12.16", "license_companion": companion, **licenses},
        "dxc": {"version": "1.8.2407", "url": DXC_URL, "sha256": runtime.DXC_SHA256,
                "archive_bytes": archive.stat().st_size, "notice": notice},
    }))


def prepare_helper(work):
    import nw03_compiler as compiler
    for name in ("NODEWERK_NW03_TEST_DIGEST", "NW_CI_SHARED_DIGEST_HELPER",
                 "NW_CI_SHARED_DIGEST_SHA256", "NW_CI_SHARED_DIGEST_SOURCE"):
        require(name not in os.environ, "candidate helper requires actual developer toolchain")
    def command(name, argv, *, cwd, timeout):
        with phase("helper-" + name):
            result = subprocess.run(argv, cwd=cwd, timeout=timeout, text=True,
                                    errors="replace", capture_output=True)
            if result.stdout:
                print(result.stdout, end="", flush=True)
            if result.stderr:
                print(result.stderr, end="", flush=True)
            return result
    executable, digest = compiler._prepare_hosted_windows_nw02_digest_binary(work, command=command)
    require(sha(executable) == digest, "helper changed after golden vectors")
    write_new(work / "studio-helper.json", canonical_json({"sha256": digest, "golden_vectors": True}))


def prepare_native(work, stage):
    from ci.runner_budget import OwnedBuilds, child_environment, hosted_build_slots, run_independent_owned
    owner = OwnedBuilds(720, 150, 480, 20)
    total = hosted_build_slots()
    runtime_build = work / "headers"
    studio = work / "studio"
    helper = work / "helper"
    acquisition = work / "acquisition"
    toolchain = ROOT / "cmake/toolchains/msvc-x64.cmake"
    cmake = shutil.which("cmake")
    require(cmake, "pinned CMake is required on producer")
    script = str(Path(__file__).resolve())

    def call(name, argv, slots, family, phase_name, timeout=None, env=None, cwd=ROOT):
        child = child_environment(slots)
        child["PYTHONUNBUFFERED"] = "1"
        child["PYTHONDONTWRITEBYTECODE"] = "1"
        if env is not None:
            child = env
        return owner.call(name, family, list(map(str, argv)), cwd=cwd, env=child,
                          phase=phase_name, timeout=timeout)

    def host(slots, family):
        call("host/configure-headers", [cmake, "--preset", "nw07-release", "-B", runtime_build],
             slots, family, "configure")
        # Only the required generated headers, never the demo or release player.
        call("host/generated-headers", [cmake, "--build", runtime_build, "--target",
             "nw_offline_shaders", "nw_offline_display_shader", "--parallel", slots],
             slots, family, "build")
        call("host/configure-studio", [cmake, "-S", "src/studio", "-B", studio, "-G", "Ninja",
             "-DCMAKE_BUILD_TYPE=MinSizeRel", "-DNW_BUILD_PROFILE=release",
             "-DNW07_CAPTURE_CONTROLS=OFF", "-DNW_ENABLE_DLSS=OFF",
             "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON", f"-DCMAKE_TOOLCHAIN_FILE={toolchain}",
             f"-DNW_STUDIO_ROOT={ROOT}", f"-DNW_STUDIO_RUNTIME_BUILD_DIR={runtime_build}"],
             slots, family, "configure")
        call("host/build-studio", [cmake, "--build", studio, "--target", "nodewerk-studio-preview",
             "--parallel", slots], slots, family, "build")
        require((studio / "nodewerk-studio-preview.exe").is_file(), "missing release-CRT Studio host")

    def graph(slots, family):
        call("graph/build-helper", [sys.executable, "-B", script, "helper", "--work", helper],
             slots, family, "build", timeout=240)

    def inputs(slots, family):
        call("inputs/acquire", [sys.executable, "-B", script, "acquire", "--work", acquisition,
             "--stage", stage], slots, family, "build", timeout=360)

    run_independent_owned([("host", "studio-host", host), ("graph", "studio-graph", graph),
                           ("inputs", "studio-inputs", inputs)],
                          owner=owner, total=total).require_success()
    for source, target in ((studio / "nodewerk-studio-preview.exe", runtime.HOST),
                           (helper / "nw_graph_cli.exe", runtime.HELPER)):
        dest = stage / target
        dest.parent.mkdir(parents=True, exist_ok=True)
        require(not dest.exists() and source.is_file() and not runtime.linked(source),
                "missing or foreign native output")
        shutil.copyfile(source, dest)
    helper_record = runtime.read_json((helper / "studio-helper.json").read_bytes())
    require(helper_record == {"sha256": sha(stage / runtime.HELPER), "golden_vectors": True},
            "native helper differs from verified golden-vector output")
    acquisition_record = runtime.read_json((acquisition / "acquisition.json").read_bytes())
    return acquisition_record, {"profile": "release", "configuration": "MinSizeRel",
                                "authoring_runtime": True, "dlss": False, "slots": total,
                                "toolchain": {"msvc": os.environ.get("VCToolsVersion", ""),
                                              "sdk": os.environ.get("WindowsSDKVersion", "")},
                                "helper": helper_record}


def read_pe(path):
    from dependency_check import parse_pe64_sections_and_imports
    info = parse_pe64_sections_and_imports(path.read_bytes())
    require(info["machine"] == 0x8664, "foreign native architecture")
    return {"imports": sorted({dll.lower() for dll in info["imports"]}),
            "delay_imports": sorted({dll.lower() for dll in info["delay_imports"]})}


def scan_pe(stage):
    """Scan every retained executable/library, without loading or running it."""
    images = {}
    errors = {}
    for name, path in sorted(runtime.ordinary_tree(stage).items()):
        if path.suffix.casefold() not in {".exe", ".dll", ".pyd", ".drv"}:
            continue
        try:
            images[name] = read_pe(path)
        except (OSError, ValueError, struct.error) as error:
            errors[name] = str(error)
    for name in sorted({runtime.HELPER, runtime.HOST, runtime.PYTHON, runtime.DXC,
                        "dxc/dxcompiler.dll", "dxc/dxil.dll"} - set(images) - set(errors)):
        errors[name] = "missing required PE root"
    return images, errors


def print_dependency_census(audit):
    print(f"Studio dependency census: {len(audit['images'])} PE images, "
          f"{len(audit['imports'])} import edges, "
          f"{len(audit['blockers'])} blocked imports, "
          f"{len(audit['scan_errors'])} scan errors, "
          f"{len(audit['missing_release_crt'])} missing release CRT members", flush=True)
    print("Studio required Windows system DLLs: " + ", ".join(audit["required_system_dlls"]), flush=True)
    print("Studio required Windows API sets: " + ", ".join(audit["required_api_sets"]), flush=True)
    if audit["missing_release_crt"]:
        print("Studio missing release CRT: " + ", ".join(audit["missing_release_crt"]), flush=True)


def system32_observations(audit):
    # Diagnostic only: a runner file is not proof of Windows 11 inbox status.
    # Never expand INBOX or copy a DLL based on this observation.
    if os.name != "nt":
        return {}
    system32 = Path(os.environ["SystemRoot"]) / "System32"
    names = set(audit["required_system_dlls"])
    names.update(row["dll"] for row in audit["blockers"]
                 if row["resolution"] == "unresolved"
                 and dependencies.IMPORT_NAME.fullmatch(row["dll"]))
    return {name: (system32 / name).is_file() for name in sorted(names)}


def redist_root():
    # Use only the approved release CRT redist subtree of the exact selected
    # Visual Studio installation, not System32, SDK or debug_nonredist.
    vc = Path(os.environ["VCINSTALLDIR"]).resolve(strict=True)
    base = vc / "Redist/MSVC"
    explicit = os.environ.get("VCToolsRedistDir")
    candidates = []
    if explicit:
        path = Path(explicit).resolve(strict=True)
        if path.is_relative_to(base.resolve()):
            candidates.append(path)
    if base.is_dir():
        candidates += sorted((p for p in base.iterdir() if p.is_dir()
                              and re.fullmatch(r"14\.44\.\d+", p.name)),
                             key=lambda p: tuple(map(int, p.name.split("."))), reverse=True)
    for path in candidates:
        candidate = path / "x64/Microsoft.VC143.CRT"
        if re.fullmatch(r"14\.44\.\d+", path.name) and candidate.is_dir() and not runtime.linked(candidate):
            return candidate.resolve()
    raise ValueError("pinned MSVC 14.44 x64 release redist directory is unavailable")


def close_pe_imports(stage, *, report_path=None, identity=None):
    """Resolve the complete staged native closure, then retain a census.

    A blocked dependency cannot be admitted just because the runner has it.
    Keep the complete report on failure as diagnostic evidence, not a Studio
    candidate. Reinspect only newly copied CRT images on subsequent passes.
    The ZIP readback independently scans the entire sealed archive again.
    """
    copied = {}
    history = []
    failure = None
    status = "failed"
    try:
        images, errors = scan_pe(stage)
        while True:
            audit = dependencies.classify(images, errors)
            history.append(audit)
            print_dependency_census(audit)
            require(not audit["blockers"] and not audit["scan_errors"],
                    dependencies.failure_message(audit))
            pending = audit["missing_release_crt"]
            if not pending:
                break
            redist = redist_root()
            planned = {}
            missing = []
            for name in pending:
                dll = Path(name).name
                target = stage / name
                source = redist / dll
                if not source.is_file() or runtime.linked(source) or target.exists():
                    missing.append(name)
                else:
                    planned[name] = (source, target)
            require(not missing, "unavailable exact release redist DLLs: " + ", ".join(missing))
            for name, (source, target) in planned.items():
                shutil.copyfile(source, target)
                copied[name] = {
                    "kind": "vc-runtime", "toolset": os.environ.get("VCToolsVersion", ""),
                    "redist_version": redist.parents[1].name,
                    "source": "Microsoft.VC143.CRT/" + source.name,
                    "redistribution_terms": REDIST_DOC, "sha256": sha(target),
                }
                try:
                    images[name] = read_pe(target)
                except (OSError, ValueError, struct.error) as error:
                    errors[name] = str(error)
        if copied:
            notice = ("Microsoft Visual C++ release CRT (x64), unmodified app-local DLLs.\n"
                      "Source: verified selected Visual Studio installation, Microsoft.VC143.CRT.\n"
                      "Redistribution is subject to the applicable Microsoft Software License Terms.\n"
                      "REDIST list: " + REDIST_DOC + "\n")
            write_new(stage / "licenses/vc-runtime/REDIST-NOTICE.txt", notice.encode("ascii"))
            copied["licenses/vc-runtime/REDIST-NOTICE.txt"] = {
                "kind": "vc-runtime", "redistribution_terms": REDIST_DOC,
            }
        status = "complete"
        return audit, copied
    except Exception as error:
        failure = str(error)
        raise
    finally:
        if report_path is not None:
            report = {
                "schema": "nw57.studio-dependency-audit.v1", "identity": identity,
                "status": status, "failure": failure, "passes": history,
                "app_local_redist": copied,
                "runner_system32_presence_diagnostic_only": system32_observations(history[-1]) if history else {},
                "claim": "native import census only; not a runnable Studio package or publication qualification",
            }
            write_new(Path(report_path), canonical_json(report))
            print("Studio native dependency audit retained: " + Path(report_path).name, flush=True)


def one_resource(stage, filename, prefix):
    candidates = [p for p in (stage / "python").rglob(filename) if p.parent.name.lower().startswith(prefix)]
    require(len(candidates) == 1, "missing/ambiguous bundled " + prefix + " resource")
    return candidates[0].parent.relative_to(stage).as_posix()


LAUNCHER = (
    "@echo off\r\n"
    "setlocal\r\n"
    'set "PYTHONHOME="\r\n'
    'set "PYTHONPATH="\r\n'
    '"%~dp0python\\python.exe" -I -B "%~dp0tools\\studio_runtime.py"\r\n'
    "if errorlevel 1 (\r\n"
    "  echo Nodewerk Studio failed to start. See the diagnostic above.\r\n"
    "  pause\r\n"
    "  exit /b 1\r\n"
    ")\r\n"
    "exit /b 0\r\n"
)


def readme(identity):
    candidate = identity["role"] == "focused-tests"
    heading = "PREMERGE VALIDATION CANDIDATE" if candidate else "MAIN DISTRIBUTION"
    source_label = f"PR #{identity['pr_number']}" if candidate else "Integrated main"
    return (
        f"NODEWERK STUDIO - Windows x64 - {heading}\r\n"
        f"{source_label} / {identity['source_sha']}\r\n"
        f"Actions run {identity['run_id']} attempt {identity['run_attempt']}\r\n\r\n"
        "1. Extract this ZIP to a new empty directory (not over another version).\r\n"
        "2. Double-click Launch Nodewerk Studio.cmd. No Python, MSVC, SDK, CMake,\r\n"
        "   Ninja or separate DXC installation is needed for editor/package preview.\r\n"
        "3. The editable NW-07 proof graph is copied to your local workspace:\r\n"
        "   %LOCALAPPDATA%\\Nodewerk\\Studio\\<source-prefix>.\r\n"
        "4. Use File > Open for other .nwgraph files, and Save As for edits.\r\n"
        "   Select a node, edit a parameter and request a Preview. Scrub the timeline.\r\n"
        "   For graphs with linked files, keep their authored companion files together.\r\n"
        "5. Preview requires a supported Windows 11 x64 D3D12 GPU/driver. This\r\n"
        "   package has not been physically qualified. No hosted GPU/WARP claim.\r\n\r\n"
        "Standalone EXE generation still requires the normal developer checkout\r\n"
        "and pinned developer toolchain. This package is the portable editor\r\n"
        "and native package-host preview, not a complete native build SDK.\r\n"
        "Optional DLSS/DLAA is not included in this Common host. No source artwork\r\n"
        "or sample media library is bundled apart from the neutral proof graph.\r\n"
        "Do not add files to or modify the installation directory; save in your workspace.\r\n"
        "The manifest checks extracted file integrity, not a signature of the ZIP.\r\n"
        "Verify the ZIP digest in the enclosing delivery receipt before extraction.\r\n"
        "Licenses and upstream metadata are under licenses/, LICENSE and any NOTICE file.\r\n"
    )


def seal(stage, identity, acquisition, build, source_origins, crt_origins):
    write_new(stage / "Launch Nodewerk Studio.cmd", LAUNCHER.encode("ascii"))
    write_new(stage / "README.txt", readme(identity).encode("ascii"))
    files = {}
    for name, path in runtime.ordinary_tree(stage).items():
        if name in source_origins:
            origin = source_origins[name]
        elif name in crt_origins:
            origin = crt_origins[name]
        elif name.startswith("python/"):
            origin = {"kind": "python", "asset": PYTHON_ASSET, "member": name}
        elif name.startswith("licenses/python/"):
            origin = {"kind": "python-license", "asset": LICENSE_ASSET}
        elif name == "licenses/dxc/" + DXC_NOTICE:
            origin = {"kind": "dxc", "notice": acquisition["dxc"]["notice"]}
        elif name.startswith(("dxc/", "licenses/dxc/")):
            origin = {"kind": "dxc", "archive_sha256": runtime.DXC_SHA256}
        elif name in (runtime.HELPER, runtime.HOST):
            origin = {"kind": "native", "source": identity["source_sha"]}
        elif name in ("README.txt", "Launch Nodewerk Studio.cmd"):
            origin = {"kind": "launcher"}
        else:
            raise ValueError("unclassified Studio archive member: " + name)
        files[name] = {"size": path.stat().st_size, "sha256": sha(path), "origin": origin}
    record = {
        "schema": 1, "role": delivery_role(identity), "identity": identity,
        "python": acquisition["python"], "dxc": acquisition["dxc"],
        "tcl": one_resource(stage, "init.tcl", "tcl"), "tk": one_resource(stage, "tk.tcl", "tk"),
        "native_digest": {"role": "nw57.portable-digest.v1", "source": identity["source_sha"],
                          "tree": identity["tree"],
                          "helper": {"path": runtime.HELPER, "sha256": files[runtime.HELPER]["sha256"]},
                          "golden": {"path": runtime.GOLDEN, "sha256": files[runtime.GOLDEN]["sha256"]}},
        "build": build, "files": files,
    }
    runtime.validate_manifest(record)
    write_new(stage / runtime.MANIFEST, canonical_json(record))
    require(runtime.verify_install(stage) == record, "sealed install differs")
    return record


def write_zip(stage, destination):
    with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=5, allowZip64=True) as archive:
        for name, path in sorted(runtime.ordinary_tree(stage).items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.file_size = path.stat().st_size
            with path.open("rb") as source, archive.open(info, "w") as target:
                shutil.copyfileobj(source, target)


def verify_zip(archive_path, destination, identity, sources):
    """Independent readback of bytes/paths and exact tracked source closure.

    This candidate readback is a distinct implementation path in the same
    focused job, not the independent cross-run verifier needed for publishing.
    """
    destination.mkdir(exist_ok=False)
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        names = set()
        total = 0
        for info in entries:
            name = info.filename
            runtime.safe_name(name)
            mode = stat.S_IFMT(info.external_attr >> 16)
            require(not info.is_dir() and mode in (0, stat.S_IFREG)
                    and not info.flag_bits & 1 and name.casefold() not in names,
                    "nonregular/encrypted/aliased Studio ZIP member")
            names.add(name.casefold())
            total += info.file_size
            require(info.file_size <= MAX_ARCHIVE and total <= MAX_EXPANDED,
                    "oversized Studio ZIP expansion")
        require(len(entries) <= 50001 and runtime.MANIFEST in archive.namelist(),
                "invalid Studio ZIP inventory")
        record = runtime.validate_manifest(runtime.read_json(archive.read(runtime.MANIFEST)))
        require(record["identity"] == identity and set(archive.namelist()) == set(record["files"]) | {runtime.MANIFEST},
                "foreign or incomplete Studio ZIP")
        require({name: row["origin"]["blob"] for name, row in record["files"].items()
                 if row["origin"]["kind"] == "source"} == sources,
                "Studio ZIP source closure differs from actual tracked selection")
        for info in entries:
            path = destination / info.filename
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, path.open("xb") as target:
                shutil.copyfileobj(source, target)
            if info.filename != runtime.MANIFEST:
                row = record["files"][info.filename]
                require(info.file_size == row["size"] and sha(path) == row["sha256"],
                        "Studio ZIP member bytes differ: " + info.filename)
                if row["origin"]["kind"] == "source":
                    raw = path.read_bytes()
                    require(hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() == sources[info.filename],
                            "Studio ZIP contains foreign source bytes")
    require(runtime.verify_install(destination) == record, "reopened Studio installation differs")
    images, errors = scan_pe(destination)
    audit = dependencies.classify(images, errors)
    require(not audit["blockers"] and not audit["scan_errors"] and not audit["missing_release_crt"],
            "reopened Studio PE dependency closure is incomplete")
    require(dependencies.combined_imports(audit) == record["build"]["pe_imports"]
            and audit == record["build"]["pe_dependency_closure"],
            "reopened PE import inventory or dependency resolution differs")
    return record


def clean_child_env(workspace):
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "USERPROFILE", "LOCALAPPDATA")
           if k in os.environ}
    env["PATH"] = runtime.clean_path()
    env["TEMP"] = env["TMP"] = str(workspace)
    return env


def run_smoke(install, workspace, *, role=runtime.ROLE):
    workspace.mkdir(exist_ok=False)
    from ci.runner_budget import OwnedBuilds
    owner = OwnedBuilds(330, 30, 300, 20)
    family = owner.family()
    log = bytearray()
    def emit(chunk):
        log.extend(chunk)
        sys.stdout.buffer.write(chunk)
        sys.stdout.buffer.flush()
    owner.call("studio/packaged-interpreter", family,
               [str(install / runtime.PYTHON), "-I", "-B", str(install / "tools/studio_runtime.py"),
                "--smoke", "--workspace", str(workspace)],
               cwd=workspace, env=clean_child_env(workspace), phase="build", emit=emit)
    rows = []
    for line in log.decode("utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("role") == role:
            rows.append(row)
    require(len(rows) == 1, "missing packaged-interpreter smoke receipt")
    return rows[0]


def delivery_role(identity):
    return runtime.MAIN_ROLE if identity.get("role") == "studio-main" else runtime.ROLE


def main_identity(root=ROOT, environ=None):
    """Bind the automatic producer/verifier to actual main push and Git tree.

    The caller additionally authenticates the live Actions run and associated
    merged PR before build or verification. Never reinterpret a PR receipt.
    """
    env = os.environ if environ is None else environ
    identity = {
        "role": "studio-main", "event": env.get("GITHUB_EVENT_NAME"),
        "repository": env.get("GITHUB_REPOSITORY"), "source_sha": env.get("GITHUB_SHA"),
        "source_ref": env.get("GITHUB_REF"), "head_sha": env.get("GITHUB_SHA"),
        "pr_number": 0, "run_id": env.get("GITHUB_RUN_ID"),
        "run_attempt": env.get("GITHUB_RUN_ATTEMPT"),
        "tree": subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=root,
                                       timeout=30, text=True).strip(),
    }
    runtime.validate_identity(identity, runtime.MAIN_ROLE)
    payload = runtime.read_json(Path(env["GITHUB_EVENT_PATH"]).read_bytes())
    require(payload.get("after") == identity["source_sha"] and payload.get("ref") == "refs/heads/main"
            and not payload.get("deleted") and payload.get("repository", {}).get("full_name") == identity["repository"],
            "Studio main event differs from exact push identity")
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True,
                                    timeout=30).strip() == identity["source_sha"]
            and not subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"],
                                            cwd=root, timeout=30),
            "Studio main checkout is foreign or modified")
    return identity


def build_candidate(work, evidence):
    from ci.development import context
    require(os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true",
            "Studio validation package requires authenticated hosted Windows")
    identity = context(ROOT)
    runtime.validate_identity(identity, runtime.ROLE)
    return build_delivery(work, evidence, identity, lambda: context(ROOT))


def build_main(work, evidence):
    require(os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true",
            "Studio main producer requires hosted Windows")
    identity = main_identity()
    return build_delivery(work, evidence, identity, main_identity)


def build_delivery(work, evidence, identity, current_identity):
    role = delivery_role(identity)
    runtime.validate_identity(identity, role)
    work = Path(work).resolve()
    work.mkdir(exist_ok=False)
    stage = work / "staging"
    stage.mkdir()
    with phase("acquire-and-build"):
        acquisition, build = prepare_native(work, stage)
    with phase("source-and-dependency-closure"):
        source_origins = stage_sources(stage)
        audit, crt_origins = close_pe_imports(
            stage, report_path=Path(evidence) / "studio-dependency-audit.json", identity=identity)
        build["pe_imports"] = dependencies.combined_imports(audit)
        build["pe_dependency_closure"] = audit
        build["app_local_redist"] = crt_origins
        record = seal(stage, identity, acquisition, build, source_origins, crt_origins)
    with phase("zip-and-readback"):
        archive = work / "studio.zip"
        write_zip(stage, archive)
        install = work / "relocated Studio install"
        verify_zip(archive, install, identity, source_selection(ROOT, tracked_sources()))
        # Exercise the actual install admission against missing and changed
        # helper bytes before allowing the packaged interpreter to execute.
        helper = install / runtime.HELPER
        original = helper.read_bytes()
        def must_reject():
            try:
                runtime.verify_install(install)
            except ValueError:
                return
            raise ValueError("invalid extracted Studio installation was admitted")
        helper.unlink()
        try:
            must_reject()
            helper.write_bytes(original + b"changed")
            must_reject()
        finally:
            helper.write_bytes(original)
        require(runtime.verify_install(install) == record, "restored install differs")
        digest = sha(archive)
    with phase("packaged-runtime-smoke"):
        smoke = run_smoke(install, work / "writable Studio workspace", role=role)
        require(smoke.get("role") == role and smoke.get("source") == identity["source_sha"]
                and smoke.get("python") == "3.12.16"
                and smoke.get("actual_tk_window") is True and smoke.get("native_host_started") is True
                and smoke.get("actual_gpu_preview") is False
                and runtime.verify_install(install) == record, "foreign or failed Studio smoke")
        require(sha(archive) == digest, "Studio ZIP changed during smoke")
    # Only now expose ordinary files to the existing focused-test artifact
    # collector. No partial ZIP or failed package is ever marked downloadable.
    candidate = role == runtime.ROLE
    label = (f"nodewerk-studio-pr-{identity['pr_number']}-{identity['source_sha']}"
             f"-run-{identity['run_id']}-attempt-{identity['run_attempt']}" if candidate
             else f"nodewerk-studio-win-x64-{identity['source_sha']}-{digest}")
    out = work / "qualified-candidate"
    out.mkdir()
    filename = label + ".zip"
    target = out / filename
    shutil.move(archive, target)
    write_new(out / "SHA256SUMS.txt", (digest + "  " + filename + "\n").encode("ascii"))
    receipt_name = "studio-candidate-receipt.json" if candidate else "studio-main-receipt.json"
    write_new(out / receipt_name, canonical_json({
        "schema": 1, "role": role, "identity": identity, "archive": filename,
        "archive_sha256": digest, "archive_bytes": target.stat().st_size,
        "manifest_sha256": sha(install / runtime.MANIFEST), "smoke": smoke,
        "scope": "same-job ZIP readback and relocated packaged GUI/compile smoke; no GPU or public publication",
        "installation_negative_checks": ["missing-helper", "changed-helper"],
        "publication_readiness": False,
    }))
    require(current_identity() == identity, "checkout changed during Studio build")
    evidence = Path(evidence)
    evidence.mkdir(parents=True, exist_ok=True)
    destination = evidence / (label if candidate else "delivery")
    require(not destination.exists(), "Studio delivery evidence already exists")
    # Same-volume rename if possible; pytest work and repository may be on
    # different drives. Copy to a non-evidence staging directory first.
    upload_staging = evidence.parent / (label + ".pending")
    require(not upload_staging.exists(), "stale Studio upload staging")
    shutil.move(out, upload_staging)
    require(sha(upload_staging / filename) == digest, "candidate transfer changed archive")
    upload_staging.rename(destination)
    print(json.dumps({"candidate": str(destination), "archive_sha256": digest, "smoke": smoke},
                     sort_keys=True), flush=True)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    child = sub.add_parser("acquire")
    child.add_argument("--work", type=Path, required=True)
    child.add_argument("--stage", type=Path, required=True)
    helper = sub.add_parser("helper")
    helper.add_argument("--work", type=Path, required=True)
    producer = sub.add_parser("build-main")
    producer.add_argument("--work", type=Path, required=True)
    producer.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    require(os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true",
            "internal Studio producer requires hosted Windows")
    if args.command == "acquire":
        acquire(args.stage, args.work)
    elif args.command == "helper":
        prepare_helper(args.work)
    else:
        build_main(args.work, args.evidence)


if __name__ == "__main__":
    main()
