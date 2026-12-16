"""Literal Git transport, independent catalog interpretation and child lifetime."""
from io import BytesIO
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import catalog_blobs as blobs
import production_targets as targets
import release_samples as samples
from test_ci_production_target_cache import commit, git, tiny_repo, write


@pytest.fixture(autouse=True)
def isolated_views(monkeypatch):
    monkeypatch.delenv("GIT_REPLACE_REF_BASE", raising=False)
    monkeypatch.delenv("GIT_NO_REPLACE_OBJECTS", raising=False)
    targets._snapshots.clear()
    samples._catalog.cache_clear()
    yield
    targets._snapshots.clear()
    samples._catalog.cache_clear()


def sample_repo(path):
    path.mkdir()
    git(path, "init", "-q")
    folder = samples.folder(samples.FIXTURE)
    shutil.copytree(ROOT / folder, path / folder)
    commit(path)
    return path


def observe(monkeypatch):
    actual = subprocess.Popen
    calls = []
    def start(args, **options):
        child = actual(args, **options)
        calls.append((list(args), options, child))
        return child
    monkeypatch.setattr(subprocess, "Popen", start)
    return calls


def test_both_cold_catalogs_match_legacy_with_one_retired_stream_each(monkeypatch):
    tree = git(ROOT, "rev-parse", "HEAD^{tree}")
    expected_target = targets._resolve([], ROOT, tree)
    expected_sample = samples._catalog.__wrapped__(ROOT, tree)
    calls = observe(monkeypatch)
    assert targets.resolve([], ROOT) == expected_target
    assert samples.catalog(ROOT) == expected_sample
    batch = [c for c in calls if c[0][-2:] == ["cat-file", "--batch"]]
    assert len(batch) == 2
    assert not any("cat-file" in c[0] and "--batch" not in c[0] for c in calls)
    assert all(c[1]["stderr"] is None and c[2].returncode == 0
               and c[2].stdin.closed and c[2].stdout.closed for c in batch)
    before = len(calls)
    assert targets.resolve([], ROOT) == expected_target
    assert samples.catalog(ROOT) == expected_sample
    assert not any("cat-file" in c[0] for c in calls[before:])
    assert samples._catalog.cache_info().maxsize == 12
    assert samples.select(expected_sample, ["tools/ci/catalog_blobs.py"]) == expected_sample


def test_sample_literal_view_keeps_replacements_and_probe_race_separate(tmp_path, monkeypatch):
    root = sample_repo(tmp_path / "sample")
    expected = samples.catalog(root)
    path = samples.folder(samples.FIXTURE) + "delivery.json"
    oid = git(root, "rev-parse", "HEAD:" + path)
    changed = git(root, "hash-object", "-w", "--stdin", data=b'{"version":99}')
    for namespace in ("refs/replace/", "refs/neutral-replacements/"):
        git(root, "update-ref", namespace + oid, changed)
        if namespace != "refs/replace/":
            monkeypatch.setenv("GIT_REPLACE_REF_BASE", namespace)
        with pytest.raises(ValueError, match="release enrollment"):
            samples.catalog(root)
        assert samples._catalog.cache_info().currsize == 1  # Only the literal success.
        monkeypatch.delenv("GIT_REPLACE_REF_BASE", raising=False)
        git(root, "update-ref", "-d", namespace + oid)
    assert samples.catalog(root) == expected

    samples._catalog.cache_clear()
    eligible = blobs.literal_eligible
    inserted = []
    def racing_probe(path):
        result = eligible(path)
        if result and not inserted:
            git(root, "replace", oid, changed)
            inserted.append(True)
        return result
    monkeypatch.setattr(blobs, "literal_eligible", racing_probe)
    assert samples.catalog(root) == expected
    with pytest.raises(ValueError, match="release enrollment"):
        samples.catalog(root)


def test_sample_view_normalization_ref_movement_and_legacy_forms(tmp_path, monkeypatch):
    root = sample_repo(tmp_path / "sample")
    right = sample_repo(tmp_path / "right")
    before = git(root, "rev-parse", "HEAD")
    expected = samples.catalog(root)
    assert samples.catalog(right) == expected
    assert samples._catalog.cache_info().currsize == 2
    (root / "subdirectory").mkdir()
    eligible = blobs.literal_eligible
    seen = []
    def probe(path):
        assert path == root.resolve()
        seen.append(path)
        return eligible(path)
    monkeypatch.setattr(blobs, "literal_eligible", probe)
    assert samples.catalog(root / "subdirectory/..") == expected and seen
    # This resolver historically appends ^{tree} before ls-tree, unlike the
    # production resolver. Preserve Git's actual legacy colon-form outcome.
    try:
        legacy_tree = samples.git(root, "rev-parse", "--verify", "HEAD:^{tree}").decode().strip()
    except subprocess.CalledProcessError:
        with pytest.raises(subprocess.CalledProcessError):
            samples.catalog(root, "HEAD:")
    else:
        assert samples.catalog(root, "HEAD:") == samples._catalog(root, legacy_tree)
    with pytest.raises(TypeError):
        samples.catalog(root, b"HEAD")
    literal = blobs.literal_git
    def unsupported(path, *args):
        return b"f" * 64 + b"\n" if args[:2] == ("rev-parse", "--verify") else literal(path, *args)
    monkeypatch.setattr(blobs, "literal_git", unsupported)
    assert samples.catalog(root) == expected
    monkeypatch.setattr(blobs, "literal_git", literal)
    manifest = samples.folder(samples.FIXTURE) + "delivery.json"
    write(root, manifest, {"version": 2})
    commit(root)
    with pytest.raises(ValueError, match="release enrollment"):
        samples.catalog(root)
    assert samples.catalog(root, before) == expected


def test_failed_probes_and_bad_json_never_cache_literal_result(tmp_path, monkeypatch):
    root = sample_repo(tmp_path / "sample")
    expected = samples.catalog(root)
    run = subprocess.run
    calls = observe(monkeypatch)
    for result in (subprocess.CompletedProcess([], 1, b"", b""),
                   subprocess.CompletedProcess([], 0, b"\n", b""),
                   subprocess.CompletedProcess([], 0, b"", b"warning")):
        def inconclusive(args, **options):
            return result if "for-each-ref" in args else run(args, **options)
        monkeypatch.setattr(subprocess, "run", inconclusive)
        mark = len(calls)
        assert samples.catalog(root) == expected
        assert not any("--batch" in c[0] for c in calls[mark:])
    monkeypatch.setattr(subprocess, "run", run)
    target_root = tiny_repo(tmp_path / "target")
    failures = ((root, samples.folder(samples.FIXTURE) + "delivery.json",
                 b'{"version":1,"version":1}', samples.catalog, ValueError),
                (target_root, targets.REGISTRY, b'{', lambda r: targets.resolve([], r), json.JSONDecodeError))
    for location, name, raw, read, kind in failures:
        samples._catalog.cache_clear(); targets._snapshots.clear()
        (location / name).write_bytes(raw); commit(location)
        mark = len(calls)
        with pytest.raises(kind):
            read(location)
        children = [c[2] for c in calls[mark:] if "--batch" in c[0]]
        assert len(children) == 1 and children[0].poll() is not None
        assert children[0].stdin.closed and children[0].stdout.closed
        assert not targets._snapshots and samples._catalog.cache_info().currsize == 0


def object_id(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


class CheckedOutput(BytesIO):
    def read(self, size=-1):
        assert 0 < size <= blobs.CHUNK
        return super().read(size)


class FakeGit:
    def __init__(self, output, *, code=0, cleanup_fault=False):
        self.stdin = BytesIO()
        self.stdout = CheckedOutput(output)
        self.code = code
        self.returncode = None
        self.killed = False
        self.waits = 0
        self.cleanup_fault = cleanup_fault
    def poll(self):
        return self.returncode
    def kill(self):
        self.killed = True
        self.returncode = -9
    def wait(self):
        self.waits += 1
        if self.cleanup_fault:
            raise RuntimeError("secondary wait fault")
        if self.returncode is None:
            self.returncode = self.code
        return self.returncode


def fake_child(monkeypatch, raw, *, output=None, code=0, cleanup_fault=False):
    oid = object_id(raw)
    if output is None:
        output = oid.encode() + b" blob " + str(len(raw)).encode() + b"\n" + raw + b"\n"
    child = FakeGit(output, code=code, cleanup_fault=cleanup_fault)
    starts = []
    def popen(args, **options):
        assert args == ["git", "--no-replace-objects", "cat-file", "--batch"]
        assert options["stderr"] is None
        starts.append(args)
        return child
    monkeypatch.setattr(blobs.subprocess, "Popen", popen)
    return oid, child, starts


def test_literal_stream_is_lazy_handles_empty_and_chunked_payloads(monkeypatch):
    for raw in (b"", b"a\n\xff" * (blobs.CHUNK // 3 + 7)):
        with monkeypatch.context() as patch:
            oid, child, starts = fake_child(patch, raw)
            with blobs.LiteralBlobs(ROOT) as read:
                assert not starts
                assert read(oid) == raw
                assert not child.stdin.closed and not child.stdout.closed
            assert len(starts) == 1 and child.waits == 1 and not child.killed
            assert child.stdin.closed and child.stdout.closed and child.returncode == 0
    with monkeypatch.context() as patch:
        _, _, starts = fake_child(patch, b"unused")
        with blobs.LiteralBlobs(ROOT):
            pass
        assert not starts


@pytest.mark.parametrize("mode", ["header", "oid", "type", "length", "short", "delimiter", "digest", "extra", "exit"])
def test_literal_stream_refuses_protocol_fault_and_retires(monkeypatch, mode):
    raw = b'{"x":1}\n'; oid = object_id(raw)
    header = oid.encode() + b" blob " + str(len(raw)).encode() + b"\n"
    outputs = {"header": b"x" * 128,
               "oid": b"0" * 40 + b" blob 8\n" + raw + b"\n",
               "type": oid.encode() + b" tree 8\n" + raw + b"\n",
               "length": oid.encode() + b" blob 08\n" + raw + b"\n",
               "short": header + raw[:2], "delimiter": header + raw + b"x",
               "digest": header + b"x" * len(raw) + b"\n",
               "extra": header + raw + b"\nx"}
    _, child, starts = fake_child(monkeypatch, raw, output=outputs.get(mode), code=1 if mode == "exit" else 0)
    with pytest.raises((ValueError, subprocess.CalledProcessError)):
        with blobs.LiteralBlobs(ROOT) as read:
            read(oid)
    assert len(starts) == 1 and child.waits and child.stdin.closed and child.stdout.closed
    assert child.poll() is not None


def test_parser_first_fault_survives_cleanup_and_failed_exit_never_caches(tmp_path, monkeypatch):
    first = ValueError("original parser fault")
    with monkeypatch.context() as patch:
        oid, child, _ = fake_child(patch, b"{}", cleanup_fault=True)
        with pytest.raises(ValueError) as observed:
            with blobs.LiteralBlobs(ROOT) as read:
                read(oid)
                raise first
        assert observed.value is first and child.killed and child.waits
        assert child.stdin.closed and child.stdout.closed
    root = tiny_repo(tmp_path / "target")
    sample = sample_repo(tmp_path / "sample")
    actual_exit = blobs.LiteralBlobs.__exit__
    def failed_exit(self, kind, value, tb):
        actual_exit(self, kind, value, tb)
        if kind is None:
            raise ValueError("failed transport completion")
        return False
    monkeypatch.setattr(blobs.LiteralBlobs, "__exit__", failed_exit)
    for read in (lambda: targets.resolve([], root), lambda: samples.catalog(sample)):
        with pytest.raises(ValueError, match="failed transport completion"):
            read()
        assert not targets._snapshots and samples._catalog.cache_info().currsize == 0


def test_catalog_helper_imports_through_script_and_package_routes():
    source = ("import sys; sys.path[:0]=" + repr([str(ROOT / "tools"), str(ROOT / "tools/ci")]) + "; "
              "import production_targets,release_samples; from ci import production_targets as p,release_samples as r; "
              "assert production_targets.catalog_blobs.__file__==p.catalog_blobs.__file__; "
              "assert release_samples.catalog_blobs.__file__==r.catalog_blobs.__file__; print('both imports')")
    assert subprocess.check_output([sys.executable, "-I", "-B", "-c", source], text=True).strip() == "both imports"
