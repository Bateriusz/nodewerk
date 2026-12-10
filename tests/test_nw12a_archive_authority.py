from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
import shutil
import subprocess

import pytest

from tools.ci.nw12a_archive_authority import EarlierUpload, archive_inventory, recheck_snapshot, snapshot_tree


_SOURCE = "a" * 40
_PLAN = "b" * 64
_PREFIX = "nodewerk-nw12a-demo-"
_NOW = "2026-12-10T18:20:00Z"


def _row(i, variant="windows", *, created="2026-12-10T18:14:00Z", attempt=2, **changes):
    name = f"{_PREFIX}{variant}-{_SOURCE}-{_PLAN}-attempt-{attempt}"
    return {"id": i, "name": name, "workflow_run": {"id": 47}, "created_at": created,
            "expired": False, "digest": "sha256:" + "c" * 64, **changes}


def _verify(rows, *, delivery="examples", expected=None, older=None, pages=None, max_pages=4):
    def fetch(page, page_size):
        if pages is not None:
            return pages(page, page_size)
        return {"total_count": len(rows), "artifacts": rows[(page - 1) * page_size:page * page_size]}

    return archive_inventory(fetch, run=47, attempt=2, attempt_started="2026-12-10T18:12:00Z",
                             attempt_observed=_NOW, source=_SOURCE, plan=_PLAN, delivery=delivery,
                             expected_ids=({"release": 11, "preview": 12} if delivery == "examples" else {})
                             if expected is None else expected,
                             older=older or {}, page_size=2, max_pages=max_pages)


def test_archive_inventory_binds_both_exact_ids_after_scanning_multiple_pages():
    rows = [
        _row(41, name="unrelated-nightly"),
        _row(12, "preview"),
        _row(61, name="nw09-examples-only", digest=None),
        _row(11),
    ]
    match = _verify(rows)
    assert [(role, match[role].id) for role in sorted(match)] == [("preview", 12), ("release", 11)]
    assert match["release"].digest == "c" * 64


def test_no_delivery_rejects_successfully_uploaded_but_unadvertised_side_zip():
    assert _verify([_row(41, name="nw09-examples-only")], delivery="none") == {}
    with pytest.raises(ValueError, match="unadvertised"):
        _verify([_row(11)], delivery="none")


@pytest.mark.parametrize("sibling", [
    _row(81),
    _row(81, "mystery"),
    _row(81, name="NodeWerk-NW12A-DEMO-preview"),
    _row(81, attempt=1),
])
def test_examples_refuse_unknown_duplicate_or_name_only_earlier_sibling(sibling):
    with pytest.raises(ValueError, match="unadvertised"):
        _verify([_row(11), _row(12, "preview"), sibling])


def test_older_sibling_requires_exact_authenticated_id_and_strict_window():
    old = _row(10, attempt=1, created="2026-12-10T18:09:00Z", expired=True)
    attribution = {10: EarlierUpload(1, "2026-12-10T18:00:00Z", "2026-12-10T18:10:00Z", old["name"])}
    assert _verify([old], delivery="none", older=attribution) == {}
    assert len(_verify([_row(11), old, _row(12, "preview")], older=attribution)) == 2
    with pytest.raises(ValueError, match="earlier"):
        _verify([_row(10, attempt=1)], delivery="none", older=attribution)
    with pytest.raises(ValueError, match="earlier"):
        _verify([{**old, "name": _row(10, "preview", attempt=1)["name"]}],
                delivery="none", older=attribution)
    with pytest.raises(ValueError, match="unadvertised"):
        _verify([old], delivery="none")
    with pytest.raises(ValueError, match="ambiguous"):
        _verify([old], delivery="none",
                older={10: EarlierUpload(1, "2026-12-10T18:00:00Z", "2026-12-10T18:12:00Z", old["name"])})


@pytest.mark.parametrize("changes", [
    {"workflow_run": {"id": 46}},
    {"digest": "sha256:wrong"},
    {"expired": True},
    {"created_at": "2026-12-10T18:21:00Z"},
    {"name": _PREFIX + "windows"},
])
def test_expected_artifact_does_not_override_invalid_api_row(changes):
    row = _row(11)
    row.update(changes)
    with pytest.raises(ValueError):
        _verify([row, _row(12, "preview")])


def test_short_changing_duplicate_and_over_cap_listings_fail():
    rows = [_row(11), _row(12, "preview"), _row(18, name="peer")]
    controls = [
        lambda page, _size: {"total_count": 3, "artifacts": rows[:2] if page == 1 else []},
        lambda page, _size: {"total_count": 3 if page == 1 else 2, "artifacts": rows[:2] if page == 1 else []},
        lambda page, _size: {"total_count": 3, "artifacts": rows[:2] if page == 1 else rows[:1]},
    ]
    for fetch in controls:
        with pytest.raises(ValueError, match="incomplete|duplicate"):
            _verify(rows, pages=fetch)
    with pytest.raises(ValueError, match="oversized"):
        _verify(rows, max_pages=1)
    with pytest.raises(ValueError, match="missing"):
        _verify([_row(11)])


_GIT = Path(shutil.which("git") or "").resolve()


def _git(repo, *args):
    return subprocess.check_output((str(_GIT), "-C", str(repo), *args), stderr=subprocess.PIPE).decode().strip()


@pytest.fixture
def local_git(tmp_path):
    if not _GIT.is_file():
        pytest.fail("Git is required for this source-custody test")
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    _git(checkout, "init", "-q")
    _git(checkout, "config", "user.name", "fixture")
    _git(checkout, "config", "user.email", "fixture@example.test")
    (checkout / "src").mkdir()
    (checkout / "data").mkdir()
    (checkout / "src/entry.py").write_bytes(b"reference entry\n")
    (checkout / "src/module.py").write_bytes(b"reference import\n")
    (checkout / "data/story.json").write_bytes(b'{"source":"reference"}\n')
    _git(checkout, "add", ".")
    _git(checkout, "commit", "-qm", "enrolled")
    revision, tree = _git(checkout, "rev-parse", "HEAD", "HEAD^{tree}").splitlines()
    destination = tmp_path / "snapshot"
    yield checkout, destination, revision, tree
    if destination.exists():
        for directory, _, filenames in os.walk(destination):
            Path(directory).chmod(0o700)
            for filename in filenames:
                member = Path(directory) / filename
                if not member.is_symlink():
                    member.chmod(0o600)


def _snapshot(context, *, paths=("src/entry.py", "src/module.py", "data/story.json"), **changes):
    checkout, destination, revision, tree = context
    kwargs = dict(git_executable=_GIT, object_directory=checkout / ".git/objects",
                  revision=revision, tree=tree, enrolled_paths=paths, destination=destination,
                  checkout_root=checkout, evidence_root=destination.parent / "evidence")
    kwargs.update(changes)
    return snapshot_tree(**kwargs)


def _recheck(context, receipt):
    _, destination, revision, tree = context
    recheck_snapshot(destination, receipt, revision=revision, tree=tree,
                     enrolled_paths=("src/entry.py", "src/module.py", "data/story.json"))


def test_snapshot_tracks_git_bytes_not_dirty_checkout_replacement_or_local_config(local_git, monkeypatch):
    checkout, destination, revision, tree = local_git
    entry_id = _git(checkout, "rev-parse", "HEAD:src/entry.py")
    (checkout / "src/entry.py").write_bytes(b"false entry\n")
    (checkout / "src/module.py").write_bytes(b"false imported module\n")
    (checkout / "src/module.pyc").write_bytes(b"false compiled shadow\n")
    (checkout / "data/story.json").write_bytes(b'{"source":"false"}\n')
    other = _git(checkout, "hash-object", "-w", "src/entry.py")
    _git(checkout, "replace", entry_id, other)
    assert _git(checkout, "cat-file", "blob", entry_id) == "false entry"
    _git(checkout, "config", "core.repositoryformatversion", "99")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "alias.cat-file")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "!false")
    monkeypatch.setenv("GIT_REPLACE_REF_BASE", "refs/replace/")
    monkeypatch.setenv("PYTHONPATH", str(checkout / "src"))
    receipt = _snapshot(local_git)
    assert receipt.revision == revision and receipt.tree == tree
    assert (destination / "src/entry.py").read_bytes() == b"reference entry\n"
    assert (destination / "src/module.py").read_bytes() == b"reference import\n"
    assert (destination / "data/story.json").read_bytes() == b'{"source":"reference"}\n'
    assert not (destination / "src/module.pyc").exists()
    _recheck(local_git, receipt)


@pytest.mark.parametrize("component", ["src/entry.py", "src/module.py", "data/story.json"])
def test_snapshot_recheck_rejects_changed_entry_module_or_fixture_at_same_head(local_git, component):
    checkout, destination, revision, _ = local_git
    receipt = _snapshot(local_git)
    output = destination / component
    output.chmod(0o600)
    output.write_bytes(b"altered after snapshot")
    output.chmod(0o444)
    assert _git(checkout, "rev-parse", "HEAD") == revision
    with pytest.raises(ValueError, match="disagree"):
        _recheck(local_git, receipt)


@pytest.mark.parametrize("negative", ["bytecode", "unknown-module", "missing", "symlink", "empty-directory"])
def test_snapshot_recheck_refuses_short_or_shadow_inventory(local_git, negative):
    _, destination, _, _ = local_git
    receipt = _snapshot(local_git)
    src = destination / "src"
    src.chmod(0o755)
    try:
        if negative in ("bytecode", "unknown-module"):
            (src / ("entry.pyc" if negative == "bytecode" else "unexpected.py")).write_bytes(b"surprise")
        elif negative == "empty-directory":
            (src / "empty").mkdir()
        else:
            (src / "entry.py").unlink()
            if negative == "symlink":
                (src / "entry.py").symlink_to(src / "module.py")
    finally:
        src.chmod(0o555)
    with pytest.raises(ValueError, match="unexpected|incomplete|not a plain"):
        _recheck(local_git, receipt)


@pytest.mark.parametrize("paths", [
    ("src/entry.py", "src/not-tracked.py"),
    ("src/entry.py", "src/entry.py"),
    ("src/entry.py", "src/ENTRY.py"),
    ("../escape.py",),
    ("src/entry.pyc",),
])
def test_snapshot_refuses_invalid_enrollment_without_creating_output(local_git, paths):
    with pytest.raises(ValueError):
        _snapshot(local_git, paths=paths)
    assert not local_git[1].exists()


def test_snapshot_rejects_wrong_authority_existing_destination_and_alternates(local_git):
    checkout, destination, _, _ = local_git
    with pytest.raises(ValueError, match="overlaps"):
        _snapshot(local_git, destination=checkout / "not-isolated")
    with pytest.raises(ValueError, match="overlaps"):
        _snapshot(local_git, evidence_root=destination.parent)
    other_tree = _git(checkout, "hash-object", "-w", "-t", "tree", os.devnull)
    with pytest.raises(ValueError, match="does not bind"):
        _snapshot(local_git, tree=other_tree)
    destination.mkdir()
    with pytest.raises(ValueError, match="already exist"):
        _snapshot(local_git)
    destination.rmdir()
    with (checkout / ".git/objects/info/alternates").open("w") as stream:
        stream.write(str(checkout / ".git/objects") + "\n")
    with pytest.raises(ValueError, match="alternates"):
        _snapshot(local_git)

def test_short_but_self_consistent_snapshot_cannot_override_enrollment(local_git):
    _, destination, _, _ = local_git
    receipt = _snapshot(local_git)
    child = destination / "src"
    child.chmod(0o755)
    (child / "module.py").unlink()
    child.chmod(0o555)
    shortened = replace(receipt, files=tuple(row for row in receipt.files if row[0] != "src/module.py"))
    with pytest.raises(ValueError, match="independently enrolled"):
        _recheck(local_git, shortened)
