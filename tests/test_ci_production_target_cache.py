"""Real Git identity and ownership controls for the empty target catalog cache."""
from pathlib import Path
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/ci"))
import production_targets as targets


def git(root, *args, data=None):
    tls = ["-c", "http.sslCAInfo=" + os.environ["SSL_CERT_FILE"]] if os.environ.get("SSL_CERT_FILE") else []
    return subprocess.check_output(["git", *tls, *args], cwd=root, input=data).decode().strip()


def write(root, name, value):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def commit(root):
    git(root, "add", "-A")
    git(root, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture")
    return git(root, "rev-parse", "HEAD")


def tiny_repo(root):
    root.mkdir()
    git(root, "init", "-q")
    native = {}
    for name in ("old", "new"):
        prefix = "productions/" + name
        record = dict(id=name, format="nw13.production", rendering={"work_profile": "production-v1"},
                      graph=prefix + ".nwgraph", song=prefix + ".song.json",
                      geometry=prefix + ".geometry.json", scene=prefix + ".scene.json")
        write(root, prefix + ".production.json", record)
        for field in ("graph", "song", "geometry", "scene"):
            write(root, record[field], {"neutral": field})
        native[name] = dict(manifest=prefix + ".production.json", graph_authority="imported")
    write(root, targets.REGISTRY, dict(version=1, current="old", native=native, reference_sources=[]))
    commit(root)
    return root


@pytest.fixture(autouse=True)
def isolated_cache(monkeypatch):
    monkeypatch.delenv("GIT_REPLACE_REF_BASE", raising=False)
    monkeypatch.delenv("GIT_NO_REPLACE_OBJECTS", raising=False)
    with targets._snapshot_lock:
        targets._snapshots.clear()
    yield
    with targets._snapshot_lock:
        targets._snapshots.clear()


def observe_resolver(monkeypatch):
    calls = []
    actual = targets._resolve
    def observe(paths, root, rev, **options):
        calls.append((tuple(paths), Path(root).resolve(), rev, options.get("literal", False)))
        return actual(paths, root, rev, **options)
    monkeypatch.setattr(targets, "_resolve", observe)
    return calls


def test_target_snapshot_tracks_real_consumers_refs_and_owned_results(monkeypatch):
    import product_plan as planner
    import production_distribution as distribution

    calls = observe_resolver(monkeypatch)
    queries = []
    literal = targets._literal_git
    def query(root, *args):
        queries.append(args)
        return literal(root, *args)
    monkeypatch.setattr(targets, "_literal_git", query)
    revision = git(ROOT, "rev-parse", "HEAD")
    tree = git(ROOT, "rev-parse", "HEAD^{tree}")
    first = targets.resolve([], ROOT, revision)
    expected = json.dumps([first[0], sorted(first[1]), first[2]], sort_keys=True)
    assert first[2] is not None
    first[0][0]["inputs"].clear()
    first[1].clear()
    first[2]["input_roles"].clear()
    second = targets.resolve([], ROOT, "HEAD")
    assert json.dumps([second[0], sorted(second[1]), second[2]], sort_keys=True) == expected
    assert all(a is not b for a, b in zip(first, second))
    selected = planner.film_local_selection("", "", pr="285", source_ref="refs/heads/neutral-cache")
    plan = planner.make("workflow_dispatch", [], revision, tree, None, "film-local", film_local=selected)
    catalog = distribution.catalog(ROOT, revision)
    assert plan["delivery"] == "film-local" and catalog
    assert planner.production_targets is distribution.production_targets is targets
    assert len(calls) == 1 and calls[0][0] == () and calls[0][3] is True
    assert len(queries) == 4 and all(args[:2] == ("rev-parse", "--verify") for args in queries)


def test_target_snapshot_bypasses_replacement_views_and_cold_read_race(tmp_path, monkeypatch):
    root = tiny_repo(tmp_path / "source")
    original = targets.resolve([], root)
    tree = git(root, "rev-parse", "HEAD^{tree}")
    blob = git(root, "rev-parse", "HEAD:" + targets.REGISTRY)
    replacement = git(root, "hash-object", "-w", "--stdin", data=b'{"version":2}')
    git(root, "replace", blob, replacement)
    assert git(root, "--no-replace-objects", "rev-parse", "HEAD^{tree}") == tree
    with pytest.raises(ValueError, match="registry version"):
        targets.resolve([], root)
    git(root, "replace", "-d", blob)
    assert targets.resolve([], root) == original

    namespace = "refs/neutral-replacements/"
    git(root, "update-ref", namespace + blob, replacement)
    monkeypatch.setenv("GIT_REPLACE_REF_BASE", namespace)
    with pytest.raises(ValueError, match="registry version"):
        targets.resolve([], root)
    monkeypatch.delenv("GIT_REPLACE_REF_BASE")
    git(root, "update-ref", "-d", namespace + blob)

    with targets._snapshot_lock:
        targets._snapshots.clear()
    eligible = targets._snapshot_eligible
    inserted = []
    def insert_after_check(path):
        result = eligible(path)
        if result and not inserted:
            git(root, "replace", blob, replacement)
            inserted.append(True)
        return result
    monkeypatch.setattr(targets, "_snapshot_eligible", insert_after_check)
    assert targets.resolve([], root) == original  # Every cold source read is literal.
    with pytest.raises(ValueError, match="registry version"):
        targets.resolve([], root)  # The later call observes the replacement.


def test_target_snapshot_keeps_nonempty_selection_and_repositories_separate(tmp_path, monkeypatch):
    left = tiny_repo(tmp_path / "left")
    right = tiny_repo(tmp_path / "right")
    assert git(left, "rev-parse", "HEAD^{tree}") == git(right, "rev-parse", "HEAD^{tree}")
    calls = observe_resolver(monkeypatch)
    assert targets.resolve([], left) == targets.resolve([], right)
    assert len(calls) == 2 and calls[0][1] != calls[1][1]
    for _ in range(2):
        chosen, _, _ = targets.resolve(["productions/new.nwgraph"], left)
        assert [row["id"] for row in chosen] == ["new"]
    assert len(calls) == 4 and all(not row[3] for row in calls[-2:])
    with pytest.raises(ValueError, match="unregistered authored"):
        targets.resolve(["productions/unknown.nwgraph"], left)
    with pytest.raises(ValueError, match="unregistered authored"):
        targets.resolve(["samples/unknown/missing.nwgraph"], left)
    assert len(calls) == 6 and all(not row[3] for row in calls[-2:])


def test_target_snapshot_failed_eligibility_and_resolution_never_supply_hits(tmp_path, monkeypatch):
    root = tiny_repo(tmp_path / "source")
    calls = observe_resolver(monkeypatch)
    expected = targets.resolve([], root)
    run = targets.subprocess.run
    for result in (SimpleNamespace(returncode=1, stdout=b"", stderr=b""),
                   SimpleNamespace(returncode=0, stdout=b"\n", stderr=b""),
                   SimpleNamespace(returncode=0, stdout=b"", stderr=b"warning")):
        def probe_only(arguments, **options):
            return result if "for-each-ref" in arguments else run(arguments, **options)
        monkeypatch.setattr(targets.subprocess, "run", probe_only)
        assert targets.resolve([], root) == expected
        assert calls[-1][3] is False
    monkeypatch.setattr(targets.subprocess, "run", run)
    old = git(root, "rev-parse", "HEAD")
    write(root, targets.REGISTRY, {"version": 2})
    commit(root)
    for _ in range(2):
        with pytest.raises(ValueError, match="registry version"):
            targets.resolve([], root)
    assert len(calls) == 6
    assert targets.resolve([], root, old) == expected
    assert len(calls) == 6
    with pytest.raises(subprocess.CalledProcessError):
        targets.resolve([], root, "missing-ref")


def test_target_snapshot_combined_key_value_budget_is_observational(tmp_path, monkeypatch):
    root = tiny_repo(tmp_path / "source")
    calls = observe_resolver(monkeypatch)
    expected = targets.resolve([], root)
    key, value = next(iter(targets._snapshots.items()))
    for ceiling in (len(key) - 1, len(value), len(key) + len(value) - 1):
        targets._snapshots.clear()
        monkeypatch.setattr(targets, "_SNAPSHOT_BYTES", ceiling)
        before = len(calls)
        assert targets.resolve([], root) == targets.resolve([], root) == expected
        assert len(calls) == before + 2 and not targets._snapshots
    monkeypatch.setattr(targets, "_SNAPSHOT_BYTES", len(key) + len(value))
    before = len(calls)
    assert targets.resolve([], root) == targets.resolve([], root) == expected
    assert len(calls) == before + 1 and len(targets._snapshots) == 1


def test_target_snapshot_evicts_only_complete_old_entries(tmp_path, monkeypatch):
    root = tiny_repo(tmp_path / "source")
    revisions = []
    for index in range(5):
        write(root, "docs/neutral.json", {"index": index})
        revisions.append(commit(root))
    calls = observe_resolver(monkeypatch)
    first = targets.resolve([], root, revisions[0])
    for revision in revisions[1:4]:
        assert targets.resolve([], root, revision) == first
    assert len(calls) == 4 and len(targets._snapshots) == 4
    assert targets.resolve([], root, revisions[0]) == first  # Promote the first.
    assert targets.resolve([], root, revisions[4]) == first
    assert len(calls) == 5 and len(targets._snapshots) == 4
    assert targets.resolve([], root, revisions[0]) == first
    assert len(calls) == 5
    assert targets.resolve([], root, revisions[1]) == first  # The old second was evicted.
    assert len(calls) == 6 and len(targets._snapshots) == 4


def test_target_snapshot_preserves_legacy_inputs_and_repository_views(tmp_path, monkeypatch):
    root = tiny_repo(tmp_path / "source")
    expected = targets.resolve([], root)  # Invalid inputs must not consume this hit.
    for paths in (None, 0, False):
        with pytest.raises(TypeError):
            targets.resolve(paths, root)
    calls = observe_resolver(monkeypatch)
    for paths in ("", (), set()):
        assert targets.resolve(paths, root) == expected
        assert calls[-1][3] is False
    assert targets.resolve([], root, "HEAD:") == expected
    assert targets.resolve([], root, b"HEAD") == expected
    assert len(calls) == 5 and all(not row[3] for row in calls)

    # The eligibility observation must use the exact normalized view later
    # used by the literal reads, even when the caller provides an alias.
    (root / "subdirectory").mkdir()
    alias = root / "subdirectory" / ".."
    eligible = targets._snapshot_eligible
    observations = []
    def observe_view(path):
        observations.append(path)
        assert path == root.resolve()
        return eligible(path)
    monkeypatch.setattr(targets, "_snapshot_eligible", observe_view)
    assert targets.resolve([], alias) == expected
    assert observations == [root.resolve()] and len(calls) == 5

    # An uncacheable object-ID form retains legacy acceptance rather than
    # becoming a new catalog capacity or format constraint.
    literal = targets._literal_git
    def unfamiliar_object_id(path, *args):
        return b"f" * 64 + b"\n" if args[:2] == ("rev-parse", "--verify") else literal(path, *args)
    monkeypatch.setattr(targets, "_literal_git", unfamiliar_object_id)
    assert targets.resolve([], root) == expected
    assert len(calls) == 6 and calls[-1][3] is False
