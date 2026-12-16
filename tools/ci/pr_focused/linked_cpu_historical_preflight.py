"""One private CPU-only identity preflight for focused trial 169.

Run in a fresh isolated Linux interpreter (-I -S -B), with this package
imported from the caller checkout. The trial is a separate, clean checkout.
This module has no receiver entry point, helper, compiler or replay path.
"""

from contextlib import contextmanager
from hashlib import sha1
from importlib import import_module
from importlib.machinery import PathFinder, SourceFileLoader
from io import BytesIO
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from zipfile import ZipFile

from tools.ci import linked_cpu_historical_identity as historical


_PINS = dict(historical._CONTEXT)
_SOURCE = _PINS["source_sha"]
_SELECTOR = _PINS["selector"]
_RULES = "tools/nw01/tool-version-identities.json"
_BLOB = "dbee074b74cfa8b7a4e269e9aec92f6558b39a52"
_RECEIPT = "focused-receipt.json"
_OUT = "evidence/linked-cpu"
_SEAL = "ci-payload.json"
_MEMBERS = {
    _SEAL, "owner.json", "tools.json", "tracked.json", "golden.json", "A.json", "B.json",
    *(name + ".log" for name in ("setup", "configure", "build", "golden", "A", "B")),
    *(f"{arm}/{name}" for arm in "AB"
      for name in ("linked.nwp", "source.nwgraph", "compile.json", "roles.json")),
}
_NAMES = {_RECEIPT, *(f"{_OUT}/{name}" for name in _MEMBERS)}
_DIRS = {"evidence", _OUT, f"{_OUT}/A", f"{_OUT}/B"}
_VALIDATORS = {"linked_cpu", "focused_native_setup", "development", "payload"}
_GOLDEN = "fixtures/graphs/golden-field-digests.json"


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _members(artifact_id, raw):
    _require(type(artifact_id) is int and artifact_id == historical._ARTIFACT_ID
             and historical._raw_matches(raw, historical._ARCHIVE), "foreign focused upload")
    with ZipFile(BytesIO(raw)) as archive:
        rows = archive.infolist()
        _require(len(rows) == len(_NAMES) and {row.filename for row in rows} == _NAMES,
                 "unexpected or duplicate focused member")
        _require(sum(row.file_size for row in rows) <= 32 << 20, "oversized focused payload")
        for row in rows:
            _require(row.orig_filename == row.filename and not row.flag_bits & 1
                     and not row.external_attr & 0x410
                     and stat.S_IFMT(row.external_attr >> 16) in (0, stat.S_IFREG)
                     and row.file_size <= 8 << 20, "unsafe focused member")
        data = {row.filename: archive.read(row) for row in rows}
    _require(historical._raw_matches(data[_RECEIPT], historical._RECEIPT),
             "foreign focused receipt")
    return data


def _unchanged(folder, data):
    _require({p.relative_to(folder).as_posix() for p in folder.rglob("*")} == _NAMES | _DIRS,
             "private snapshot inventory changed")
    for name in ("", *_DIRS, *_NAMES):
        path = folder / name
        info = path.lstat()
        _require(not info.st_mode & 0o222, "writable private snapshot")
        if name in data:
            _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                     and info.st_size == len(data[name]) and path.read_bytes() == data[name],
                     "private snapshot member changed")
        else:
            _require(stat.S_ISDIR(info.st_mode), "private snapshot directory changed")


@contextmanager
def _snapshot(root, data):
    scratch = Path(tempfile.gettempdir()).resolve()
    _require(not scratch.is_relative_to(root), "scratch inside historical checkout")
    with tempfile.TemporaryDirectory(dir=scratch) as name:
        folder = Path(name)
        for key, raw in data.items():
            path = folder / key
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as target:
                target.write(raw)
            path.chmod(0o400)
        for key in (*_DIRS, ""):
            (folder / key).chmod(0o500)
        _unchanged(folder, data)
        yield folder
        _unchanged(folder, data)


def _git(root, *args):
    env = dict(PATH=os.defpath, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="",
               GIT_OPTIONAL_LOCKS="0")
    return subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args], cwd=root,
                          env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          timeout=20, check=True).stdout


def _sources(root):
    # Read the pinned tree directly. Git's status, diff and index may all
    # overlook changes to worktree paths marked assume-unchanged.
    listing = _git(root, "ls-tree", "-r", "-z", "-l", _PINS["tree"], "--", "tools", _GOLDEN)
    sources = {}
    seen = set()
    for row in listing.rstrip(b"\0").split(b"\0"):
        header, name = row.split(b"\t", 1)
        name = name.decode()
        mode, kind, oid, size = header.split()
        path = root / name
        info = path.lstat()
        _require(mode in (b"100644", b"100755") and kind == b"blob"
                 and stat.S_ISREG(info.st_mode) and info.st_size == int(size)
                 and path.resolve() == path, "foreign historical source " + name)
        raw = path.read_bytes()
        # Git SHA-1 object identity includes the original length and NUL.
        _require(sha1(b"blob " + size + b"\0" + raw).hexdigest().encode() == oid,
                 "foreign historical source " + name)
        seen.add(name)
        if path.suffix == ".py":
            sources[path] = raw
    _require({_GOLDEN, _RULES, *(f"tools/ci/{name}.py" for name in _VALIDATORS)} <= seen,
             "missing historical source")
    return sources


class _PinnedLoader(SourceFileLoader):
    """Compile the checked bytes directly. Never reopen a source or bytecode cache."""

    def __init__(self, name, path, raw):
        super().__init__(name, path)
        self.raw = raw

    def get_code(self, fullname):
        return self.source_to_code(self.raw, self.path)


class _PinnedImports:
    def __init__(self, root, sources):
        self.root, self.sources = root, sources

    def find_spec(self, fullname, path=None, target=None):
        spec = PathFinder.find_spec(fullname, path, target)
        if spec is not None and spec.origin is not None:
            origin = Path(spec.origin)
            if origin.is_relative_to(self.root):
                _require(origin in self.sources and type(spec.loader) is SourceFileLoader,
                         "unpinned historical import " + fullname)
                spec.loader = _PinnedLoader(fullname, spec.origin, self.sources[origin])
            else:
                _require(origin.resolve().is_relative_to(Path(os.__file__).parent),
                         "foreign import " + fullname)
        return spec


def _checkout(root):
    _require(root.is_absolute() and root.resolve(strict=True) == root
             and not Path(__file__).resolve().is_relative_to(root), "separate historical root required")
    # Refuse local clean/smudge and external diff drivers before status or diff.
    keys = _git(root, "config", "--includes", "--null", "--name-only", "--list")
    _require(not any(k.startswith((b"filter.", b"diff.")) for k in keys.lower().split(b"\0")),
             "repository-defined Git driver")
    revisions = _git(root, "rev-parse", "--show-toplevel", "HEAD", "HEAD^{tree}", "HEAD:" + _RULES)
    _require(revisions.decode().splitlines() == [str(root), _SOURCE, _PINS["tree"], _BLOB]
             and not _git(root, "status", "--porcelain", "--untracked-files=all", "--ignored"),
             "dirty or foreign historical checkout")
    raw = _git(root, "cat-file", "blob", _BLOB)
    _require(historical._raw_matches(raw, historical._GIT_RULES)
             and (root / _RULES).read_bytes() == raw, "foreign historical rules")
    return raw, _sources(root)


def _origins(root, linked, focused):
    for name, module in (("linked_cpu", linked), ("focused_native_setup", focused),
                         ("development", focused.development), ("payload", focused.payload)):
        origin = root / "tools/ci" / (name + ".py")
        _require(Path(module.__file__).resolve() == origin and module.__spec__.origin == str(origin)
                 and sys.modules.get(name) is module, "foreign validator " + name)
    _require(linked.ROOT == focused.ROOT == focused.development.ROOT == root
             and linked.SELECTOR == _SELECTOR and linked.ROLE == "linked-cpu.v1"
             and focused.payload.FILE == _SEAL, "foreign validator root or contract")


@contextmanager
def _validators(root, sources):
    # The historical development.git has no timeout. Restrict its two calls
    # and linked_cpu.snapshot's three calls to the bound local Git reader.
    _require(sys.platform == "linux" and sys.flags.isolated and sys.flags.no_site
             and sys.dont_write_bytecode and sys.pycache_prefix is None,
             "fresh isolated Linux interpreter (-I -S -B) required")
    ci, tools = root / "tools/ci", root / "tools"
    _require(not any(p.stem in sys.modules for directory in (ci, tools)
                     for p in directory.glob("*.py") if p.stem != "__init__")
             and not any(k == "ci" or k.startswith("ci.") for k in sys.modules),
             "validator modules already loaded")
    old_path, old_meta, old_check = sys.path[:], sys.meta_path[:], subprocess.check_output
    snapshot_reads = ()

    def bounded(command, **kwargs):
        if command in (["git", "rev-parse", "HEAD"], ["git", "rev-parse", "HEAD^{tree}"]):
            _require(kwargs == {"cwd": root, "text": True}, "foreign Git root")
            return _git(root, *command[1:]).decode()
        _require(command[:3] == ["git", "-C", str(root)] and kwargs == {"timeout": 20}
                 and command[3:] in snapshot_reads, "unexpected validator command")
        return _git(root, *command[3:])

    try:
        # No cwd, current project or site-packages fallback for historical code.
        sys.path[:] = [str(ci), str(tools), *(p for p in old_path
                       if p and Path(p).resolve().is_relative_to(Path(os.__file__).parent.parent))]
        sys.meta_path[sys.meta_path.index(PathFinder)] = _PinnedImports(root, sources)
        subprocess.check_output = bounded
        linked = import_module("linked_cpu")
        focused = import_module("focused_native_setup")
        _origins(root, linked, focused)
        paths = (*focused.BASE_INPUTS, *linked.INPUTS)
        snapshot_reads = (["rev-parse", "HEAD"], ["diff", "--name-only", _SOURCE, "--", *paths],
                          ["ls-files", "-z", "--", *paths])
        yield linked, focused
        _origins(root, linked, focused)
    finally:
        subprocess.check_output = old_check
        sys.meta_path[:] = old_meta
        sys.path[:] = old_path


def _validate(folder, linked, focused):
    receipt, out = folder / _RECEIPT, folder / _OUT
    record = focused.read(receipt)
    phases = {"setup": "passed", "call": "passed", "teardown": "passed"}
    _require(record["schema"] == "nodewerk-focused-tests-v1"
             and record["requested"] == record["collected"] == [_SELECTOR]
             and record["collection_skips"] == [] and record["selection_failure"] is None
             and type(record["exit_code"]) is int and record["exit_code"] == 0
             and record["results"] == {_SELECTOR: phases}, "focused singleton did not pass")
    expected = {k: v for k, v in _PINS.items() if k not in ("selector", "tree", "role", "event")}
    context = focused.receive(out, receipt, linked.ROLE, _SELECTOR, expected)
    sealed = focused.read(out / _SEAL)["identity"]
    _require(type(context) is dict and context == _PINS
             and all(type(context[k]) is type(v) for k, v in _PINS.items())
             and sealed == context and type(sealed["pr_number"]) is int
             and record["identity"] == {k: v for k, v in context.items() if k != "selector"}
             and type(record["identity"]["pr_number"]) is int, "foreign focused context")
    owner = focused.read(out / "owner.json")
    linked.validate_owner(owner)
    linked.inventory(out, _SEAL)
    inputs = linked.snapshot(_SOURCE)
    _require(focused.read(out / "tracked.json") == {"digest": inputs}, "tracked inputs changed")
    for label in ("golden", "A", "B"):
        linked.check_worker(focused.read(out / (label + ".json")), label, owner["helper"],
                            inputs, owner["work"])
    return context, focused.read(out / "tools.json")


def preflight(root, artifact_id, artifact_zip):
    """Raise on refusal. The only success is historical identity agreement."""
    data = _members(artifact_id, artifact_zip)
    rules, sources = _checkout(root)
    with _snapshot(root, data) as folder, _validators(root, sources) as (linked, focused):
        context, tools = _validate(folder, linked, focused)
        _unchanged(folder, data)
        banner = focused.object_json(rules)["dxc"]["1.8.2407"]["reported_banner"]
        _require(tools["dxc_banner"] == banner + " (416fab6b5); dxil.dll: 1.8(101.8.2407.12)",
                 "foreign compiler banner")
        _require(historical.matches_historical_windows_rules(
            focused_context=context, artifact_id=artifact_id, artifact_zip=artifact_zip,
            focused_receipt=data[_RECEIPT], git_rules=rules,
            windows_rules_sha256=tools["identity_rules_sha256"], dxc_banner=tools["dxc_banner"]),
            "historical rules mismatch")
        _require(_checkout(root) == (rules, sources), "historical checkout changed")
