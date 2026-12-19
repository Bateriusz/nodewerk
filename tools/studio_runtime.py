"""Verified portable Studio entry point (NW-57 validation candidate).

No repository, Python installation or compiler discovery is used for launch.
The package manifest is a local integrity contract, not a signature of an
untrusted download. The separately published CI receipt identifies the ZIP.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "studio-runtime.v1.json"
ROLE = "nw57.studio-validation-candidate.v1"
MAIN_ROLE = "nw57.studio-main.v1"
PYTHON_VERSION = (3, 12, 16)
PYTHON_SHA256 = "837f8ea8a504336c523140a13ddb065572d31f7ed59098595b5dde1b549bc05d"
DXC_SHA256 = "e2627f004f0f9424d8c71ea1314d04f38c5a5096884ae9217f1f18bd320267b5"
GRAPH = "fixtures/nw07/production_loop.nwgraph"
GOLDEN = "fixtures/graphs/golden-field-digests.json"
HELPER = "bin/nw_graph_cli.exe"
HOST = "bin/nodewerk-studio-preview.exe"
PYTHON = "python/python.exe"
DXC = "dxc/dxc.exe"
REQUIRED = {
    "LICENSE", "README.txt", "Launch Nodewerk Studio.cmd", "tools/studio_runtime.py",
    "tools/nw08_gui.py", "tools/nw08_studio.py", "tools/nw03_compiler.py",
    "benchmarks/toolchain-manifest.v1.json", GRAPH, GOLDEN, HELPER, HOST, PYTHON,
    DXC, "dxc/dxcompiler.dll", "dxc/dxil.dll",
    "licenses/dxc/LICENSE-LLVM.txt", "licenses/dxc/LICENSE-MS.txt",
    "licenses/dxc/LICENSE-MIT.txt", "licenses/dxc/ThirdPartyNotices.txt",
    "licenses/python/PYTHON.json", "licenses/python/LICENSE.cpython.txt",
}
ORIGINS = {"source", "native", "python", "python-license", "dxc", "vc-runtime", "launcher"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def safe_name(name):
    """One regular portable Windows path, with no aliases or ADS."""
    require(isinstance(name, str) and 0 < len(name) <= 512 and "\\" not in name
            and not any(ord(c) < 32 or ord(c) == 127 for c in name),
            "invalid package path")
    path = PurePosixPath(name)
    require(bool(path.parts) and not path.is_absolute() and path.as_posix() == name
            and all(part not in ("", ".", "..") and not part.endswith((".", " "))
                    and not any(c in '<>:"|?*' for c in part)
                    and not PureWindowsPath(part).is_reserved() for part in path.parts),
            "unsafe package path: " + name)
    return path


def linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def ordinary_tree(root):
    """Return all regular members; never descend through a linked directory."""
    root = Path(root)
    require(root.is_dir() and not linked(root) and root.resolve() == root.absolute(),
            "invalid package root")
    found, folded = {}, set()
    for directory, folders, files in os.walk(root, followlinks=False):
        for name in sorted(folders + files):
            path = Path(directory) / name
            rel = path.relative_to(root).as_posix()
            safe_name(rel)
            require(not linked(path) and rel.casefold() not in folded,
                    "linked or case-aliased package member: " + rel)
            folded.add(rel.casefold())
            if name in folders:
                require(path.is_dir(), "nonregular package directory: " + rel)
            else:
                require(path.is_file() and stat.S_ISREG(path.stat().st_mode),
                        "nonregular package file: " + rel)
                found[rel] = path
    return found


def no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key: " + key)
        result[key] = value
    return result


def read_json(raw):
    return json.loads(raw, object_pairs_hook=no_duplicates)


def hex_string(value, length):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{" + str(length) + "}", value) is not None


def validate_identity(ident, role):
    require(isinstance(ident, dict)
            and hex_string(ident.get("source_sha"), 40) and hex_string(ident.get("tree"), 40)
            and ident.get("head_sha") == ident["source_sha"]
            and isinstance(ident.get("repository"), str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*", ident["repository"])
            and type(ident.get("pr_number")) is int
            and all(isinstance(ident.get(k), str) and re.fullmatch(r"[1-9][0-9]{0,19}", ident[k])
                    for k in ("run_id", "run_attempt")), "foreign Studio identity")
    if role == ROLE:
        require(ident.get("role") == "focused-tests" and ident.get("event") == "workflow_dispatch"
                and ident["pr_number"] > 0 and isinstance(ident.get("source_ref"), str)
                and ident["source_ref"].startswith("refs/heads/")
                and ident["source_ref"] != "refs/heads/main", "foreign Studio candidate identity")
    elif role == MAIN_ROLE:
        require(set(ident) == {"role", "event", "repository", "source_sha", "tree",
                               "source_ref", "head_sha", "pr_number", "run_id", "run_attempt"}
                and ident["role"] == "studio-main" and ident["event"] == "push"
                and ident["pr_number"] == 0 and ident["source_ref"] == "refs/heads/main",
                "foreign Studio main identity")
    else:
        raise ValueError("foreign Studio runtime role")
    return ident


def validate_manifest(record):
    require(isinstance(record, dict) and set(record) == {
        "schema", "role", "identity", "python", "dxc", "tcl", "tk", "native_digest",
        "build", "files",
    } and record["schema"] == 1 and record["role"] in (ROLE, MAIN_ROLE),
        "foreign Studio runtime role or schema")
    ident = validate_identity(record["identity"], record["role"])
    files = record["files"]
    require(isinstance(files, dict) and REQUIRED <= set(files) and MANIFEST not in files
            and 0 < len(files) <= 50000, "incomplete Studio runtime inventory")
    folded = set()
    for name, row in files.items():
        safe_name(name)
        require(name.casefold() not in folded, "case-aliased manifest path")
        folded.add(name.casefold())
        require(isinstance(row, dict) and set(row) == {"size", "sha256", "origin"}
                and type(row["size"]) is int and 0 <= row["size"] <= 512 * 1024**2
                and hex_string(row["sha256"], 64) and isinstance(row["origin"], dict)
                and row["origin"].get("kind") in ORIGINS,
                "invalid Studio file record: " + name)
        if row["origin"]["kind"] == "source":
            require(hex_string(row["origin"].get("blob"), 40), "missing source blob")
    require(isinstance(record["python"], dict) and isinstance(record["dxc"], dict)
            and isinstance(record["build"], dict), "malformed runtime/build pin")
    require(record["python"].get("version") == ".".join(map(str, PYTHON_VERSION))
            and record["python"].get("sha256") == PYTHON_SHA256
            and record["dxc"].get("sha256") == DXC_SHA256
            and record["dxc"].get("version") == "1.8.2407", "foreign runtime pin")
    for key, filename in (("tcl", "init.tcl"), ("tk", "tk.tcl")):
        path = record[key]
        safe_name(path)
        require(path.startswith("python/") and path + "/" + filename in files,
                "missing bundled Tcl/Tk resources")
    digest = record["native_digest"]
    require(digest == {
        "role": "nw57.portable-digest.v1", "source": ident["source_sha"], "tree": ident["tree"],
        "helper": {"path": HELPER, "sha256": files[HELPER]["sha256"]},
        "golden": {"path": GOLDEN, "sha256": files[GOLDEN]["sha256"]},
    }, "foreign portable NW-02 receipt")
    return record


def verify_install(root):
    root = Path(root).absolute()
    observed = ordinary_tree(root)
    require(MANIFEST in observed, "Studio runtime manifest is missing")
    record = validate_manifest(read_json(observed.pop(MANIFEST).read_bytes()))
    require(set(observed) == set(record["files"]), "Studio installation inventory differs")
    for name, path in observed.items():
        row = record["files"][name]
        require(path.stat().st_size == row["size"] and sha(path) == row["sha256"],
                "Studio installation SHA-256 mismatch: " + name)
    return record


def clean_path():
    root = Path(os.environ["SystemRoot"])
    require(root.is_absolute() and (root / "System32").is_dir(), "missing Windows system directory")
    # Windows system PowerShell is used by existing Studio adapter discovery.
    return os.pathsep.join(map(str, (root / "System32", root, root / "System32/WindowsPowerShell/v1.0")))


def workspace_for(record, override=None):
    if override is None:
        local = Path(os.environ["LOCALAPPDATA"])
        require(local.is_absolute(), "LOCALAPPDATA must be absolute")
        workspace = local / "Nodewerk" / "Studio" / record["identity"]["source_sha"][:12]
    else:
        workspace = Path(override).absolute()
    workspace = workspace.resolve()
    require(not workspace.is_relative_to(ROOT) and not ROOT.is_relative_to(workspace),
            "Studio workspace must be separate from installation")
    workspace.mkdir(parents=True, exist_ok=True)
    require(workspace.is_dir(), "Studio workspace is not a directory")
    return workspace


@contextmanager
def admitted(record, workspace):
    require(os.name == "nt" and sys.version_info[:3] == PYTHON_VERSION
            and sys.flags.isolated and sys.flags.dont_write_bytecode
            and Path(sys.executable).resolve() == (ROOT / PYTHON).resolve(),
            "launch with the exact bundled isolated interpreter")
    require(not any(k in os.environ for k in (
        "NODEWERK_NW03_TEST_DIGEST", "NW_CI_SHARED_DIGEST_HELPER",
        "NW_CI_SHARED_DIGEST_SHA256", "NW_CI_SHARED_DIGEST_SOURCE")),
        "Studio refuses test or CI helper injection")
    # Do not import authoring modules until the runtime and source files have
    # been checked. The package root and tools are the only added import roots.
    sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
    os.environ["PATH"] = clean_path()
    os.environ.pop("PYTHONPATH", None)
    os.environ.pop("PYTHONHOME", None)
    os.environ["TCL_LIBRARY"] = str(ROOT / record["tcl"])
    os.environ["TK_LIBRARY"] = str(ROOT / record["tk"])
    scratch = workspace / "scratch"
    scratch.mkdir(exist_ok=True)
    require(not linked(scratch) and scratch.resolve().is_relative_to(workspace),
            "invalid Studio scratch directory")
    os.environ["TEMP"] = os.environ["TMP"] = str(scratch)
    tempfile.tempdir = str(scratch)
    os.chdir(workspace)
    import nw03_compiler as compiler
    with compiler.portable_digest_runtime(ROOT, record["native_digest"], scratch_parent=scratch):
        yield


def default_graph(workspace):
    graph = workspace / "NW07-proof.nwgraph"
    if not graph.exists():
        with graph.open("xb") as stream:
            stream.write((ROOT / GRAPH).read_bytes())
    require(graph.is_file() and not linked(graph), "invalid writable proof graph")
    return graph


def smoke(record, workspace):
    """Actual packaged Tk/GUI, native entry point and real compile-only worker.

    This never initializes a D3D12 device or pretends to return a frame. Actual
    physical preview/readback is a distinct owner acceptance on a GPU host.
    """
    import tkinter as tk
    import nw03_compiler as compiler
    import nw08_editor
    import nw08_gui
    import nw08_preview
    import nw08_studio
    import nwp_package

    require(all(shutil.which(x) is None for x in ("git", "cl", "link", "cmake", "ninja", "dxc", "python")),
            "clean-environment tool discovery unexpectedly succeeded")
    require(not (ROOT / ".git").exists() and compiler._ensure_windows_nw02_digest_binary() is None,
            "stock developer helper discovery unexpectedly succeeded")
    help_result = subprocess.run([str(ROOT / HOST), "--help"], cwd=workspace,
                                 capture_output=True, text=True, timeout=30)
    require(help_result.returncode == 2 and "usage: nodewerk-studio-preview" in help_result.stderr + help_result.stdout,
            "native Studio host cannot start: " + help_result.stderr)
    dxc = str(ROOT / DXC)
    version = compiler.query_dxc_version(dxc)
    require("1.8.2407" in version, "bundled DXC did not report pinned version")

    graph = default_graph(workspace)
    session = nw08_editor.GraphEditorSession.open(graph)
    before = session.semantic_digest
    require(session.semantic_digest_canonical, str(session.semantic_digest_status))
    edit = session.set_parameter("material", "roughness", 0.61)
    require(edit.valid and session.semantic_digest_canonical and session.semantic_digest != before,
            "native material edit failed: " + str(session.semantic_digest_status))
    target = workspace / "edited.nwgraph"
    session.save(target)
    reopened = nw08_editor.GraphEditorSession.open(target)
    require(reopened.semantic_digest_canonical and reopened.semantic_digest == session.semantic_digest,
            "native save/reopen identity mismatch")

    class CompileOnlyBackend:
        bundle = None
        worker_digest = None

        def render(self, document, tick, *, width, height):
            require(compiler.portable_digest_active(), "worker lost runtime admission")
            self.worker_digest = document.semantic_identity().digest
            exporter = nw08_preview.RuntimePackageExporter(
                mode="package-host", dxc_executable=dxc, cache_dir=workspace / "shader-cache",
                allow_test_payloads=False)
            self.bundle = exporter.export(document, workspace / "worker-export", width=width, height=height)
            raise nw08_preview.PreviewError("NW-57 compile-only package validation; no GPU frame")

    # Verify the real backend's construction with the bundled host, without
    # asking the runner to render. Use the actual GUI with a compile-only
    # worker for the selected smoke; no synthetic image is produced.
    native = nw08_preview.create_preview_backend(
        ROOT / HOST, mode="package-host", dxc_executable=dxc, allow_test_payloads=False)
    require(isinstance(native, nw08_preview.WindowsRuntimePreviewBackend), "wrong preview backend")
    native.close()
    backend = CompileOnlyBackend()
    app = nw08_studio.StudioApplication.create(
        target, backend=backend, dxc_executable=dxc, allow_test_payloads=False)
    root = tk.Tk()
    root.withdraw()
    try:
        with nw08_gui._joined_hosted_preview_workers():
            window = nw08_gui.StudioWindow(root, app)
            root.update_idletasks()
            require(bool(root.title()), "real Studio Tk window failed to initialize")
            require(window.dispatcher.request(0) is not None, "preview request refused")
            window.dispatcher._thread.join(timeout=240)
            require(not window.dispatcher.busy, "compile-only preview worker did not retire")
            outcomes = window.dispatcher.drain()
            require(bool(outcomes) and not any(o.accepted for o in outcomes)
                    and backend.bundle is not None,
                    "compile-only worker failed: " + str([o.error for o in outcomes]))
            require(backend.worker_digest == reopened.semantic_digest, "foreign preview graph identity")
            bundle = backend.bundle
            require(sha(bundle.package_path) == bundle.package_sha256, "package identity differs")
            nwp_package.decode_package(bundle.package_path.read_bytes())
            result = {
                "role": record["role"], "source": record["identity"]["source_sha"],
                "python": sys.version.split()[0], "tcl": str(root.tk.call("info", "patchlevel")),
                "tk": str(root.tk.call("package", "provide", "Tk")),
                "dxc_version": version, "native_host_started": True, "actual_tk_window": True,
                "edited_digest": reopened.semantic_digest, "package_sha256": bundle.package_sha256,
                "shader_identity": bundle.shader_identity, "binding_identity": bundle.binding_identity,
                "actual_gpu_preview": False,
            }
    finally:
        root.destroy()
        app.close()
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--workspace", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    require(args.smoke == (args.workspace is not None), "workspace override is reserved for smoke")
    record = verify_install(ROOT)
    workspace = workspace_for(record, args.workspace)
    with admitted(record, workspace):
        if args.smoke:
            result = smoke(record, workspace)
        else:
            from nw08_gui import run_gui
            return run_gui(graph=default_graph(workspace), player_executable=ROOT / HOST,
                           preview_mode="package-host", dxc_executable=ROOT / DXC,
                           cache_dir=workspace / "shader-cache", allow_test_payloads=False)
    # Check that the ordinary GUI/worker lifecycle did not alter installation
    # files and the private admitted native helper has been retired.
    require(verify_install(ROOT) == record, "Studio installation was modified")
    require(not list((workspace / "scratch").glob("nw57-portable-digest-*")),
            "private NW-02 helper scratch leaked")
    print(json.dumps(result, sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        print("Nodewerk Studio startup failed: " + str(exc), file=sys.stderr, flush=True)
        raise SystemExit(1)
